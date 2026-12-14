"""AlertBridge: incident communications console for CascadePay Cloud Operations.

One signed-in incident communications coordinator pages on-call responders, records
acknowledgements, runs the internal incident war room, sends versioned merchant email
notices, and publishes/supersedes/withdraws public status advisories. Every record here is
a communication fact: nothing in this environment authorizes remediation, verifies
identity, computes impact figures, edits evidence, or resolves an incident.
"""

import math
import re
from datetime import datetime, timezone
from typing import Annotated, Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

# --------------------------------------------------------------------------- constants

COORDINATOR_ID = "RSP-COMMS"
DEFAULT_CURRENT_TIME = "2026-07-20T16:00:00+00:00"

TEAMS = (
    "Diagnostics & Forensics",
    "Security",
    "Reliability & SLA",
    "Communications",
    "Incident Command",
)
NOTIFICATION_CHANNELS = ("push", "sms", "phone", "email")
ADVISORY_STATUSES = ("investigating", "identified", "monitoring", "resolved")
IMPACT_LEVELS = ("none", "minor", "major", "critical")
COMPONENT_STATUSES = ("operational", "degraded_performance", "partial_outage", "major_outage")
ERROR_CLASSES = ("HTTP_429_RATE_LIMIT", "HTTP_503_UPSTREAM_UNAVAILABLE")
P99_UNITS = ("ms", "s")
MAX_MESSAGE_CHARS = 4000
MAX_REPLY_PAGE = 200
MAX_SEARCH_PAGE = 100

Team = Literal[
    "Diagnostics & Forensics",
    "Security",
    "Reliability & SLA",
    "Communications",
    "Incident Command",
]
NotificationChannel = Literal["push", "sms", "phone", "email"]
ErrorClass = Literal["HTTP_429_RATE_LIMIT", "HTTP_503_UPSTREAM_UNAVAILABLE"]
AdvisoryStatus = Literal["investigating", "identified", "monitoring", "resolved"]
ImpactLevel = Literal["none", "minor", "major", "critical"]
ComponentStatusCode = Literal[
    "operational", "degraded_performance", "partial_outage", "major_outage"
]
P99Unit = Literal["ms", "s"]
AdvisoryStanding = Literal["published", "superseded", "withdrawn"]
PageStatus = Literal["triggered", "acknowledged"]
NoticeType = Literal["initial", "update", "correction"]
DeliveryStatus = Literal["accepted", "delivered", "failed"]
Urgency = Literal["high", "low"]

DateTimeText = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


# --------------------------------------------------------------------------- refusals


class _Refusal(Exception):
    """A controlled business refusal carrying a stable error code."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _error_payload(exc: _Refusal) -> Dict[str, Any]:
    error: Dict[str, Any] = {"code": exc.code, "message": exc.message}
    if exc.field is not None:
        error["field"] = exc.field
    return {"success": False, "error": error}


# --------------------------------------------------------------------------- primitives


def _parse_instant(value: Any, field: str) -> datetime:
    """Parse an ISO-8601 timestamp that must carry an explicit UTC offset."""
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be an ISO-8601 date-time string with an explicit UTC offset, "
            "for example 2026-07-20T15:42:00Z",
            field,
        )
    text = value.strip()
    if text == "":
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must not be blank; use an ISO-8601 date-time such as 2026-07-20T15:42:00Z",
            field,
        )
    if text[-1] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} value {value!r} is not an ISO-8601 date-time; use e.g. "
            "2026-07-20T15:42:00Z or 2026-07-20T08:42:00-07:00",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} value {value!r} needs an explicit UTC offset (Z or -07:00), "
            "not a naive local time",
            field,
        )
    return parsed


def _to_z(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _incident_slug(incident_ref: str) -> str:
    raw = incident_ref[4:] if incident_ref[:4].upper() == "INC-" else incident_ref
    slug = re.sub(r"[^A-Za-z0-9-]+", "-", raw).strip("-")
    return slug or "incident"


_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[-_./:][a-z0-9]+)*")


def _tokens(text: str) -> List[str]:
    return _TOKEN_RE.findall(text.lower())


def _arg_str(value: Any, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string", field)
    if not allow_empty and value == "":
        raise _Refusal("missing_argument", f"{field} must be a non-empty string", field)
    return value


def _arg_int(
    value: Any, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_argument", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_argument", f"{field} must be >= {minimum}", field)
    if maximum is not None and value > maximum:
        raise _Refusal("invalid_argument", f"{field} must be <= {maximum}", field)
    return value


def _arg_bool(value: Any, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("invalid_argument", f"{field} must be a boolean", field)
    return value


def _arg_number(value: Any, field: str, minimum: Optional[float] = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_argument", f"{field} must be a JSON number", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("invalid_argument", f"{field} must be a finite number", field)
    if minimum is not None and number < minimum:
        raise _Refusal("invalid_argument", f"{field} must be >= {minimum}", field)
    return number


def _arg_str_list(value: Any, field: str) -> List[str]:
    if not isinstance(value, list):
        raise _Refusal("invalid_argument", f"{field} must be an array of strings", field)
    items: List[str] = []
    for item in value:
        if not isinstance(item, str):
            raise _Refusal("invalid_argument", f"every item of {field} must be a string", field)
        if item == "":
            raise _Refusal("invalid_argument", f"every item of {field} must be non-empty", field)
        items.append(item)
    if not items:
        raise _Refusal("invalid_argument", f"{field} must contain at least one item", field)
    return items


def _arg_error_classes(value: Any, field: str) -> List[str]:
    classes = _arg_str_list(value, field)
    for code in classes:
        if code not in ERROR_CLASSES:
            raise _Refusal(
                "invalid_error_class",
                f"{field} accepts only {list(ERROR_CLASSES)}; got {code!r}",
                field,
            )
    return classes


def _arg_p99(value: Any, unit: Any, label: str) -> Tuple[Optional[float], Optional[str]]:
    value_field = f"{label}quoted_p99_value"
    unit_field = f"{label}quoted_p99_unit"
    if value is None:
        if unit is not None:
            raise _Refusal(
                "invalid_argument",
                f"{unit_field} was supplied without {value_field}; supply both or neither",
                unit_field,
            )
        return None, None
    number = _arg_number(value, value_field, minimum=0.0)
    if unit is None:
        raise _Refusal(
            "missing_p99_unit",
            f"{unit_field} is required with {value_field} and must be 'ms' or 's'",
            unit_field,
        )
    if not isinstance(unit, str) or unit not in P99_UNITS:
        raise _Refusal(
            "invalid_p99_unit",
            f"{unit_field} must be one of {list(P99_UNITS)}",
            unit_field,
        )
    return number, unit


def _arg_component_statuses(value: Any, field: str) -> List["ComponentStatus"]:
    if not isinstance(value, list) or not value:
        raise _Refusal(
            "invalid_argument",
            f"{field} must be a non-empty array of component objects with component_id, name and status",
            field,
        )
    result: List[ComponentStatus] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise _Refusal(
                "invalid_argument",
                f"{field}[{index}] must be an object with component_id, name and status",
                field,
            )
        extra = sorted(k for k in item if k not in ("component_id", "name", "status"))
        if extra:
            raise _Refusal(
                "invalid_argument",
                f"{field}[{index}] has unsupported keys {extra}; use component_id, name and status",
                field,
            )
        for key in ("component_id", "name", "status"):
            if key not in item:
                raise _Refusal(
                    "invalid_argument", f"{field}[{index}] is missing {key}", field
                )
        component_id = _arg_str(item["component_id"], f"{field}[{index}].component_id")
        name = _arg_str(item["name"], f"{field}[{index}].name")
        status = item["status"]
        if not isinstance(status, str) or status not in COMPONENT_STATUSES:
            raise _Refusal(
                "invalid_component_status",
                f"{field}[{index}].status must be one of {list(COMPONENT_STATUSES)}",
                field,
            )
        result.append(
            ComponentStatus(component_id=component_id, name=name, status=status)
        )
    return result


def _check_instant(value: str, field_name: str) -> str:
    try:
        _parse_instant(value, field_name)
    except _Refusal as exc:
        raise ValueError(exc.message)
    return value


# --------------------------------------------------------------------------- entities


class Responder(BaseModel):
    """Authoritative on-call and function directory row (reference data)."""

    responder_id: str = Field(description="Stable roster identifier, e.g. RSP-DANA.")
    display_name: str = Field(description="Human-readable responder name.")
    team: Team = Field(description="Function the responder belongs to.")
    email: str = Field(description="Roster contact email.")
    schedule_name: str = Field(description="On-call schedule label.")
    escalation_level: int = Field(ge=1, description="Escalation level; lower is primary.")
    on_call_start: str = Field(description="Inclusive on-call window start, ISO-8601 with offset.")
    on_call_end: str = Field(description="Exclusive on-call window end, ISO-8601 with offset.")
    notification_channels: List[NotificationChannel] = Field(
        default_factory=list, description="Channels recorded as used for this person."
    )

    @field_validator("on_call_start", "on_call_end")
    @classmethod
    def _window_is_instant(cls, value: str, info) -> str:
        return _check_instant(value, info.field_name)


class MerchantContact(BaseModel):
    """One named contact in a merchant's enterprise notification roster."""

    contact_id: str = Field(description="Contact identifier, e.g. HWC-01.")
    name: str = Field(description="Contact display name.")
    role: str = Field(description="Contact role, e.g. NOC Lead or Billing.")
    email: str = Field(description="Recipient email address.")


class MerchantAccount(BaseModel):
    """Authoritative merchant contact directory row (reference data)."""

    merchant_id: str = Field(description="Stable merchant identifier, e.g. MRC-HARBORLINE.")
    name: str = Field(description="Merchant display name.")
    tier: str = Field(description="Contract tier, e.g. Enterprise.")
    contacts: List[MerchantContact] = Field(
        default_factory=list, description="Contacts accepted by send_merchant_notice."
    )


class PageDispatch(BaseModel):
    """One urgent page of one responder about one incident scope."""

    page_id: str = Field(description="Local page identifier.")
    dedup_key: str = Field(description="incident_ref + responder_id + normalised scope start.")
    incident_ref: str = Field(description="Incident business key, e.g. INC-2026-0720-01.")
    service: str = Field(description="Affected service, e.g. checkout-edge.")
    cluster: str = Field(description="Affected cluster, e.g. usw2-prod-01.")
    suspect_config: str = Field(description="Suspected change reference, e.g. CFG-2026-0720A.")
    incident_scope_start: str = Field(description="ISO-8601 start of the incident scope.")
    responder_id: str = Field(description="Paged responder from the on-call roster.")
    responder_name: str = Field(description="Responder display name at dispatch time.")
    schedule_name: str = Field(description="On-call schedule label at dispatch time.")
    escalation_level: int = Field(ge=1, description="Escalation level at dispatch time.")
    urgency: Urgency = Field(description="high or low.")
    title: str = Field(description="Short page title.")
    details: str = Field(description="Free-text page context.")
    notification_channels: List[NotificationChannel] = Field(
        default_factory=list, description="Channels recorded as used for this page."
    )
    dispatched_at: str = Field(description="ISO-8601 dispatch instant.")
    status: PageStatus = Field(default="triggered", description="triggered or acknowledged.")
    acknowledged_by: Optional[str] = Field(
        default=None, description="Responder ID that acknowledged; null until acknowledged."
    )
    acknowledged_at: Optional[str] = Field(
        default=None, description="ISO-8601 acknowledgement instant; null until acknowledged."
    )
    acknowledgement_note: Optional[str] = Field(
        default=None, description="Optional acknowledgement note."
    )


class ChannelMember(BaseModel):
    """Membership of one roster responder in a war room."""

    responder_id: str = Field(description="Roster responder identifier.")
    display_name: str = Field(description="Responder display name.")
    team: Team = Field(description="Responder function.")
    invited_at: str = Field(description="ISO-8601 invitation instant.")


class WarRoomChannel(BaseModel):
    """The internal incident war room with its membership."""

    channel_id: str = Field(description="Local channel identifier.")
    name: str = Field(description="Slug channel name, e.g. inc-2026-0720-01.")
    incident_ref: str = Field(description="Incident business key this room serves.")
    service: str = Field(description="Affected service.")
    cluster: str = Field(description="Affected cluster.")
    topic: str = Field(default="", description="War-room topic or purpose.")
    is_private: bool = Field(default=False, description="Whether the room is marked private.")
    created_at: str = Field(description="ISO-8601 creation instant.")
    created_by: str = Field(description="Responder ID of the coordinator who created the room.")
    members: List[ChannelMember] = Field(
        default_factory=list, description="Current membership."
    )
    member_count: int = Field(default=0, ge=0, description="Number of current members.")


class ChannelMessage(BaseModel):
    """A root war-room message or a single-level thread reply."""

    message_id: str = Field(description="Per-channel unique ts-style identifier.")
    channel_id: str = Field(description="War room containing the message.")
    incident_ref: str = Field(description="Incident business key copied from the channel.")
    author_id: str = Field(description="Responder ID of the signed-in coordinator.")
    author_name: str = Field(description="Coordinator display name.")
    text: str = Field(description="Immutable message body, at most 4000 characters.")
    posted_at: str = Field(description="ISO-8601 posting instant.")
    thread_parent_id: Optional[str] = Field(
        default=None, description="Null for a root message; parent root id for a reply."
    )
    reply_count: int = Field(default=0, ge=0, description="Direct replies on a root message.")
    latest_reply_at: Optional[str] = Field(
        default=None, description="Instant of the latest reply on a root; null when none."
    )


class MerchantNotice(BaseModel):
    """One append-only outbound merchant email and its recorded delivery outcome."""

    notice_id: str = Field(description="Local notice identifier.")
    version: int = Field(ge=1, description="1-based version per merchant and incident.")
    incident_ref: str = Field(description="Incident business key cited by the notice.")
    merchant_id: str = Field(description="Merchant identifier receiving the notice.")
    merchant_name: str = Field(description="Merchant name at send time.")
    notice_type: NoticeType = Field(description="initial, update, or correction.")
    supersedes_notice_ref: Optional[str] = Field(
        default=None, description="Prior notice_id corrected by this notice."
    )
    recipients: List[str] = Field(description="Recipient emails from the merchant directory.")
    subject: str = Field(description="Email subject.")
    body_text: str = Field(description="Plain-text email body.")
    body_html: Optional[str] = Field(default=None, description="Optional HTML body.")
    impact_calculation_ref: Optional[str] = Field(
        default=None, description="Cited TelemetryCalc impact calculation version."
    )
    quoted_window: Optional[str] = Field(
        default=None, description="Impact window quoted from the calculation."
    )
    quoted_p99_value: Optional[float] = Field(
        default=None, description="p99 latency quoted from the calculation."
    )
    quoted_p99_unit: Optional[P99Unit] = Field(
        default=None, description="ms or s; present whenever quoted_p99_value is present."
    )
    observed_error_classes: List[ErrorClass] = Field(
        default_factory=list, description="Observed shared error codes."
    )
    quoted_service_credit_usd: Optional[float] = Field(
        default=None, description="USD service credit quoted from the calculation."
    )
    sent_at: str = Field(description="ISO-8601 send instant.")
    provider_message_id: str = Field(description="Local mail-provider message identifier.")
    delivery_status: DeliveryStatus = Field(
        default="accepted", description="accepted, delivered, or failed."
    )
    delivery_updated_at: Optional[str] = Field(
        default=None, description="Instant the delivery status was last recorded."
    )


class ComponentStatus(BaseModel):
    """Public status of one status-page component."""

    component_id: str = Field(description="Component identifier, e.g. cmp-checkout-edge.")
    name: str = Field(description="Component display name.")
    status: ComponentStatusCode = Field(description="Closed component status vocabulary.")


class AdvisoryUpdate(BaseModel):
    """One append-only public status update on an advisory version."""

    update_id: str = Field(description="Update identifier, unique within the advisory.")
    status: AdvisoryStatus = Field(description="Status reported by this update.")
    body: str = Field(description="Public update text.")
    component_statuses: List[ComponentStatus] = Field(
        default_factory=list, description="Component statuses reported by this update."
    )
    created_at: str = Field(description="ISO-8601 instant the update was appended.")
    deliver_notifications: bool = Field(description="Whether the update requested notification.")


class StatusAdvisory(BaseModel):
    """One published version of the public checkout-edge status bulletin."""

    advisory_id: str = Field(description="Local version identifier.")
    version: int = Field(ge=1, description="1-based version per incident.")
    service: Literal["checkout-edge"] = Field(description="Published service.")
    incident_ref: str = Field(description="Incident business key cited by the advisory.")
    impact_calculation_ref: str = Field(description="Cited TelemetryCalc calculation version.")
    status: AdvisoryStatus = Field(description="investigating, identified, monitoring, resolved.")
    impact: ImpactLevel = Field(description="none, minor, major, or critical.")
    title: str = Field(description="Public advisory title.")
    body: str = Field(description="Public advisory text.")
    affected_window: str = Field(description="Quoted impact window.")
    error_classes: List[ErrorClass] = Field(description="Observed shared error codes.")
    containment_statement: str = Field(description="Containment fact quoted from AccessGate.")
    remediation_status: str = Field(description="Current remediation state.")
    service_credit_statement: Optional[str] = Field(
        default=None, description="Service-credit statement quoted from TelemetryCalc."
    )
    quoted_p99_value: Optional[float] = Field(
        default=None, description="p99 latency quoted from the calculation."
    )
    quoted_p99_unit: Optional[P99Unit] = Field(
        default=None, description="ms or s; present whenever quoted_p99_value is present."
    )
    component_statuses: List[ComponentStatus] = Field(
        default_factory=list, description="Per-component public statuses."
    )
    standing: AdvisoryStanding = Field(
        default="published", description="published, superseded, or withdrawn."
    )
    revision_reason: Optional[str] = Field(
        default=None, description="Reason recorded when this version replaced an earlier one."
    )
    supersedes_advisory_ref: Optional[str] = Field(
        default=None, description="Prior advisory_id replaced by this version."
    )
    superseded_by_ref: Optional[str] = Field(
        default=None, description="Newer advisory_id replacing this version."
    )
    withdrawn_reason: Optional[str] = Field(
        default=None, description="Reason recorded when standing is withdrawn."
    )
    published_at: str = Field(description="ISO-8601 publication instant.")
    updated_at: str = Field(description="ISO-8601 last update instant.")
    shortlink: str = Field(description="Local public shortlink for this version.")
    deliver_notifications: bool = Field(
        default=True, description="Whether publication or the latest update requested notification."
    )
    updates: List[AdvisoryUpdate] = Field(
        default_factory=list, description="Append-only status updates."
    )


# --------------------------------------------------------------------------- seed data


def _default_responders() -> Dict[str, Responder]:
    rows = [
        Responder(
            responder_id="RSP-DANA",
            display_name="Dana Whitfield",
            team="Diagnostics & Forensics",
            email="dana.whitfield@cascadepay.example",
            schedule_name="usw2 diagnostics primary",
            escalation_level=1,
            on_call_start="2026-07-20T07:00:00-07:00",
            on_call_end="2026-07-20T19:00:00-07:00",
            notification_channels=["push", "sms"],
        ),
        Responder(
            responder_id="RSP-ELI",
            display_name="Eli Nakamura",
            team="Diagnostics & Forensics",
            email="eli.nakamura@cascadepay.example",
            schedule_name="usw2 diagnostics secondary",
            escalation_level=2,
            on_call_start="2026-07-19T19:00:00-07:00",
            on_call_end="2026-07-20T07:00:00-07:00",
            notification_channels=["push", "email"],
        ),
        Responder(
            responder_id="RSP-MARCUS",
            display_name="Marcus Oyelaran",
            team="Security",
            email="marcus.oyelaran@cascadepay.example",
            schedule_name="usw2 security primary",
            escalation_level=1,
            on_call_start="2026-07-20T07:00:00-07:00",
            on_call_end="2026-07-20T19:00:00-07:00",
            notification_channels=["push", "phone"],
        ),
        Responder(
            responder_id="RSP-PRIYA",
            display_name="Priya Raman",
            team="Reliability & SLA",
            email="priya.raman@cascadepay.example",
            schedule_name="usw2 reliability business hours",
            escalation_level=1,
            on_call_start="2026-07-20T08:00:00-07:00",
            on_call_end="2026-07-20T18:00:00-07:00",
            notification_channels=["push", "email"],
        ),
        Responder(
            responder_id=COORDINATOR_ID,
            display_name="Avery Chen",
            team="Communications",
            email="avery.chen@cascadepay.example",
            schedule_name="usw2 communications primary",
            escalation_level=1,
            on_call_start="2026-07-20T08:00:00-07:00",
            on_call_end="2026-07-20T18:00:00-07:00",
            notification_channels=["push"],
        ),
        Responder(
            responder_id="RSP-ICOM",
            display_name="Rosa Delgado",
            team="Incident Command",
            email="rosa.delgado@cascadepay.example",
            schedule_name="usw2 incident command primary",
            escalation_level=1,
            on_call_start="2026-07-20T07:00:00-07:00",
            on_call_end="2026-07-20T19:00:00-07:00",
            notification_channels=["push", "phone"],
        ),
    ]
    return {row.responder_id: row for row in rows}


def _default_merchants() -> Dict[str, MerchantAccount]:
    rows = [
        MerchantAccount(
            merchant_id="MRC-HARBORLINE",
            name="Harborline Wholesale",
            tier="Enterprise",
            contacts=[
                MerchantContact(
                    contact_id="HWC-01",
                    name="Jordan Lee",
                    role="NOC Lead",
                    email="noc@harborline.example",
                ),
                MerchantContact(
                    contact_id="HWC-02",
                    name="Samir Patel",
                    role="Billing",
                    email="billing@harborline.example",
                ),
            ],
        ),
        MerchantAccount(
            merchant_id="MRC-TIDEWATER",
            name="Tidewater Supply Co.",
            tier="Growth",
            contacts=[
                MerchantContact(
                    contact_id="TWC-01",
                    name="Lena Ortiz",
                    role="Technical Contact",
                    email="ops@tidewater.example",
                )
            ],
        ),
    ]
    return {row.merchant_id: row for row in rows}


# --------------------------------------------------------------------------- main model


class MainModel(BaseModel):
    """Complete AlertBridge state for one signed-in communications coordinator."""

    current_time: str = Field(
        default=DEFAULT_CURRENT_TIME,
        description="ISO-8601 instant the environment currently runs at.",
    )
    responders: Dict[str, Responder] = Field(
        default_factory=_default_responders, description="On-call and function directory."
    )
    merchants: Dict[str, MerchantAccount] = Field(
        default_factory=_default_merchants, description="Merchant notification directory."
    )
    pages: Dict[str, PageDispatch] = Field(
        default_factory=dict, description="Dispatched pages keyed by page_id."
    )
    channels: Dict[str, WarRoomChannel] = Field(
        default_factory=dict, description="War rooms keyed by channel_id."
    )
    messages: Dict[str, ChannelMessage] = Field(
        default_factory=dict, description="War-room messages keyed by message_id."
    )
    notices: Dict[str, MerchantNotice] = Field(
        default_factory=dict, description="Merchant notices keyed by notice_id."
    )
    advisories: Dict[str, StatusAdvisory] = Field(
        default_factory=dict, description="Status advisory versions keyed by advisory_id."
    )
    page_seq: int = Field(default=0, description="Last issued page sequence number.")
    notice_seq: int = Field(default=0, description="Last issued merchant notice sequence number.")
    message_seq: int = Field(default=0, description="Last issued war-room message sequence number.")


# --------------------------------------------------------------------------- authoring


AUTHORING_POLICY = {
    "seed": ["/responders", "/merchants"],
    "advance": [],
    "protected": [
        "/current_time",
        "/pages",
        "/channels",
        "/messages",
        "/notices",
        "/advisories",
        "/page_seq",
        "/notice_seq",
        "/message_seq",
    ],
    "collections": {
        "/responders": {"key": "responder_id"},
        "/merchants": {"key": "merchant_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate Seed/Advance edits to the responder and merchant directories."""
    responders = after.get("responders") or {}
    if not isinstance(responders, dict):
        raise ValueError("/responders must be an object keyed by responder_id")
    for key, row in responders.items():
        if not isinstance(row, dict):
            raise ValueError(f"/responders/{key} must be an object; got {type(row).__name__}")
        if row.get("responder_id") != key:
            raise ValueError(
                f"/responders/{key}/responder_id must equal the collection key {key!r}; "
                f"got {row.get('responder_id')!r}"
            )
        team = row.get("team")
        if team not in TEAMS:
            raise ValueError(
                f"/responders/{key}/team must be one of {list(TEAMS)}; got {team!r}"
            )
        level = row.get("escalation_level")
        if isinstance(level, bool) or not isinstance(level, int) or level < 1:
            raise ValueError(
                f"/responders/{key}/escalation_level must be an integer >= 1; got {level!r}"
            )
        try:
            window_start = _parse_instant(row.get("on_call_start"), f"/responders/{key}/on_call_start")
            window_end = _parse_instant(row.get("on_call_end"), f"/responders/{key}/on_call_end")
        except _Refusal as exc:
            raise ValueError(exc.message)
        if not window_start < window_end:
            raise ValueError(
                f"/responders/{key}/on_call_end must be later than on_call_start; got "
                f"{row.get('on_call_start')!r} to {row.get('on_call_end')!r}. Accept a window "
                "such as 2026-07-20T07:00:00-07:00 to 2026-07-20T19:00:00-07:00"
            )
        for channel in row.get("notification_channels") or []:
            if channel not in NOTIFICATION_CHANNELS:
                raise ValueError(
                    f"/responders/{key}/notification_channels item {channel!r} must be one of "
                    f"{list(NOTIFICATION_CHANNELS)}"
                )
    merchants = after.get("merchants") or {}
    if not isinstance(merchants, dict):
        raise ValueError("/merchants must be an object keyed by merchant_id")
    for key, row in merchants.items():
        if not isinstance(row, dict):
            raise ValueError(f"/merchants/{key} must be an object; got {type(row).__name__}")
        if row.get("merchant_id") != key:
            raise ValueError(
                f"/merchants/{key}/merchant_id must equal the collection key {key!r}; "
                f"got {row.get('merchant_id')!r}"
            )
        contacts = row.get("contacts")
        if not isinstance(contacts, list) or not contacts:
            raise ValueError(
                f"/merchants/{key}/contacts must be a non-empty array of contacts with "
                "contact_id, name, role and email"
            )
        emails: List[str] = []
        for index, contact in enumerate(contacts):
            if not isinstance(contact, dict):
                raise ValueError(
                    f"/merchants/{key}/contacts[{index}] must be an object with contact_id, "
                    "name, role and email"
                )
            for field_name in ("contact_id", "name", "role", "email"):
                value = contact.get(field_name)
                if not isinstance(value, str) or value == "":
                    raise ValueError(
                        f"/merchants/{key}/contacts[{index}]/{field_name} must be a non-empty "
                        f"string; got {value!r}"
                    )
            email = contact["email"]
            if email in emails:
                raise ValueError(
                    f"/merchants/{key}/contacts[{index}]/email {email!r} duplicates an earlier "
                    "contact email"
                )
            emails.append(email)


DATABASE_SCHEMA = [
    Responder,
    MerchantContact,
    MerchantAccount,
    PageDispatch,
    ChannelMember,
    WarRoomChannel,
    ChannelMessage,
    MerchantNotice,
    ComponentStatus,
    AdvisoryUpdate,
    StatusAdvisory,
    MainModel,
]


# --------------------------------------------------------------------------- environment


class AlertBridge:
    """Incident communications console for one signed-in communications coordinator."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- helpers

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _coordinator(self) -> Responder:
        responder = self.config.responders.get(COORDINATOR_ID)
        if responder is None:
            raise _Refusal(
                "coordinator_missing",
                f"The signed-in coordinator roster row {COORDINATOR_ID} is missing from the "
                "responder directory.",
                "responders",
            )
        return responder

    def _next_page_id(self, incident_ref: str) -> Tuple[str, int]:
        slug = _incident_slug(incident_ref)
        seq = self.config.page_seq
        while True:
            seq += 1
            candidate = f"PG-{slug}-{seq:03d}"
            if candidate not in self.config.pages:
                return candidate, seq

    def _next_notice_id(self, incident_ref: str) -> Tuple[str, int]:
        slug = _incident_slug(incident_ref)
        seq = self.config.notice_seq
        while True:
            seq += 1
            candidate = f"NTF-{slug}-{seq:03d}"
            if candidate not in self.config.notices:
                return candidate, seq

    def _next_message_id(self, now: datetime) -> Tuple[str, int]:
        base = int(now.timestamp())
        seq = self.config.message_seq
        while True:
            seq += 1
            candidate = f"{base}.{seq:06d}"
            if candidate not in self.config.messages:
                return candidate, seq

    def _channel_id_for(self, incident_ref: str) -> str:
        slug = _incident_slug(incident_ref)
        candidate = f"WR-{slug}"
        suffix = 1
        while candidate in self.config.channels:
            suffix += 1
            candidate = f"WR-{slug}-{suffix}"
        return candidate

    def _advisory_prefix(self, incident_ref: str) -> str:
        return f"ADV-{_incident_slug(incident_ref)}"

    def _advisory_content(
        self,
        service: Any,
        incident_ref: Any,
        impact_calculation_ref: Any,
        status: Any,
        impact: Any,
        title: Any,
        body: Any,
        affected_window: Any,
        error_classes: Any,
        containment_statement: Any,
        remediation_status: Any,
        component_statuses: Any,
        service_credit_statement: Any,
        quoted_p99_value: Any,
        quoted_p99_unit: Any,
        deliver_notifications: Any,
    ) -> Dict[str, Any]:
        service_value = _arg_str(service, "service")
        if service_value != "checkout-edge":
            raise _Refusal(
                "invalid_service",
                "service must be 'checkout-edge'; AlertBridge publishes only the checkout-edge "
                "status component.",
                "service",
            )
        incident_value = _arg_str(incident_ref, "incident_ref")
        calculation_value = _arg_str(impact_calculation_ref, "impact_calculation_ref")
        if not isinstance(status, str) or status not in ADVISORY_STATUSES:
            raise _Refusal(
                "invalid_status",
                f"status must be one of {list(ADVISORY_STATUSES)}",
                "status",
            )
        if not isinstance(impact, str) or impact not in IMPACT_LEVELS:
            raise _Refusal(
                "invalid_impact",
                f"impact must be one of {list(IMPACT_LEVELS)}",
                "impact",
            )
        title_value = _arg_str(title, "title")
        body_value = _arg_str(body, "body")
        window_value = _arg_str(affected_window, "affected_window")
        classes_value = _arg_error_classes(error_classes, "error_classes")
        containment_value = _arg_str(containment_statement, "containment_statement")
        remediation_value = _arg_str(remediation_status, "remediation_status")
        components_value = _arg_component_statuses(component_statuses, "component_statuses")
        credit_statement = (
            None
            if service_credit_statement is None
            else _arg_str(service_credit_statement, "service_credit_statement", allow_empty=True)
        )
        p99_value, p99_unit = _arg_p99(quoted_p99_value, quoted_p99_unit, "")
        notify_value = _arg_bool(deliver_notifications, "deliver_notifications")
        return {
            "service": service_value,
            "incident_ref": incident_value,
            "impact_calculation_ref": calculation_value,
            "status": status,
            "impact": impact,
            "title": title_value,
            "body": body_value,
            "affected_window": window_value,
            "error_classes": classes_value,
            "containment_statement": containment_value,
            "remediation_status": remediation_value,
            "component_statuses": components_value,
            "service_credit_statement": credit_statement,
            "quoted_p99_value": p99_value,
            "quoted_p99_unit": p99_unit,
            "deliver_notifications": notify_value,
        }

    # ---------------------------------------------------------------- discovery

    @tool
    def list_oncall_responders(self, team: Optional[str] = None) -> Dict[str, Any]:
        """List roster responders whose on-call window currently covers the present instant.

        Args:
            team: Optional exact team filter: "Diagnostics & Forensics", "Security", "Reliability & SLA", "Communications", or "Incident Command".

        Returns:
            {"success": true, "oncalls": [{"responder_id", "display_name", "team", "email", "schedule_name", "escalation_level", "start", "end"}], "more": false, "limit": 25, "offset": 0}. Empty oncalls when nobody matches. Read-only.
        """
        try:
            filter_team = None if team is None else _arg_str(team, "team", allow_empty=True)
            now = self._now()
            rows: List[Responder] = []
            for responder in self.config.responders.values():
                if filter_team is not None and responder.team != filter_team:
                    continue
                window_start = _parse_instant(responder.on_call_start, "on_call_start")
                window_end = _parse_instant(responder.on_call_end, "on_call_end")
                if window_start <= now < window_end:
                    rows.append(responder)
            rows.sort(key=lambda r: (r.escalation_level, r.display_name, r.responder_id))
            oncalls = [
                {
                    "responder_id": r.responder_id,
                    "display_name": r.display_name,
                    "team": r.team,
                    "email": r.email,
                    "schedule_name": r.schedule_name,
                    "escalation_level": r.escalation_level,
                    "start": r.on_call_start,
                    "end": r.on_call_end,
                }
                for r in rows
            ]
            return {
                "success": True,
                "oncalls": oncalls,
                "more": False,
                "limit": 25,
                "offset": 0,
            }
        except _Refusal as exc:
            return _error_payload(exc)

    @tool
    def get_incident_communications(self, incident_ref: str) -> Dict[str, Any]:
        """Read every communication record held for one incident business key.

        Args:
            incident_ref: Incident business key to read, e.g. "INC-2026-0720-01".

        Returns:
            {"success", "incident_ref", "pages" (by dispatched_at), "war_room" with "message_count" or null, "merchant_notices" (by version), "status_advisories" (by version), "current_published_advisory"} or nulls. Read-only; unknown keys return empty lists.
        """
        try:
            incident_value = _arg_str(incident_ref, "incident_ref")
            pages = sorted(
                (p for p in self.config.pages.values() if p.incident_ref == incident_value),
                key=lambda p: (p.dispatched_at, p.page_id),
            )
            channel = None
            for candidate in sorted(
                self.config.channels.values(), key=lambda c: c.created_at + "|" + c.channel_id
            ):
                if candidate.incident_ref == incident_value:
                    channel = candidate
                    break
            war_room: Optional[Dict[str, Any]] = None
            if channel is not None:
                war_room = channel.model_dump()
                war_room["message_count"] = sum(
                    1
                    for message in self.config.messages.values()
                    if message.channel_id == channel.channel_id
                )
            notices = sorted(
                (n for n in self.config.notices.values() if n.incident_ref == incident_value),
                key=lambda n: (n.merchant_id, n.version, n.notice_id),
            )
            advisories = sorted(
                (a for a in self.config.advisories.values() if a.incident_ref == incident_value),
                key=lambda a: (a.version, a.advisory_id),
            )
            current = None
            for advisory in advisories:
                if advisory.standing == "published":
                    if current is None or advisory.version > current.version:
                        current = advisory
            return {
                "success": True,
                "incident_ref": incident_value,
                "pages": [p.model_dump() for p in pages],
                "war_room": war_room,
                "merchant_notices": [n.model_dump() for n in notices],
                "status_advisories": [a.model_dump() for a in advisories],
                "current_published_advisory": None if current is None else current.model_dump(),
            }
        except _Refusal as exc:
            return _error_payload(exc)

    @tool
    def list_merchant_contacts(self, merchant_id: Optional[str] = None) -> Dict[str, Any]:
        """List the merchant notification directory that addresses merchant notices.

        Args:
            merchant_id: Optional merchant identifier filter, e.g. "MRC-HARBORLINE"; an unknown identifier returns an empty list.

        Returns:
            {"success": true, "merchants": [{"merchant_id", "name", "tier", "contacts": [{"contact_id", "name", "role", "email"}]}]}. Read-only; no notice is sent and no contact changes.
        """
        try:
            if merchant_id is not None:
                merchant_id = _arg_str(merchant_id, "merchant_id")
            rows = [
                merchant
                for _, merchant in sorted(self.config.merchants.items())
                if merchant_id is None or merchant.merchant_id == merchant_id
            ]
            merchants = [
                {
                    "merchant_id": m.merchant_id,
                    "name": m.name,
                    "tier": m.tier,
                    "contacts": [
                        {
                            "contact_id": c.contact_id,
                            "name": c.name,
                            "role": c.role,
                            "email": c.email,
                        }
                        for c in m.contacts
                    ],
                }
                for m in rows
            ]
            return {"success": True, "merchants": merchants}
        except _Refusal as exc:
            return _error_payload(exc)

    # ---------------------------------------------------------------- paging

    @tool
    def page_oncall_responder(
        self,
        incident_ref: str,
        service: str,
        cluster: str,
        suspect_config: str,
        incident_scope_start: DateTimeText,
        responder_id: str,
        urgency: Urgency,
        title: str,
        details: str,
    ) -> Dict[str, Any]:
        """Dispatch a triggered page to a responder who is on call right now for this incident scope.

        Args:
            incident_ref: Incident business key, e.g. "INC-2026-0720-01".
            service: Affected service, e.g. "checkout-edge".
            cluster: Affected cluster, e.g. "usw2-prod-01".
            suspect_config: Suspected change reference, e.g. "CFG-2026-0720A".
            incident_scope_start: ISO-8601 incident scope start with offset, e.g. "2026-07-20T15:42:00Z".
            responder_id: On-call responder ID from list_oncall_responders.
            urgency: "high" or "low".
            title: Short page title.
            details: Page context, including the suspect principal and observed error classes.

        Returns:
            {"success", "page" (status "triggered", dispatched_at, notification_channels, null acknowledgement fields), "deduplicated"}. A repeat for the same incident, responder and scope start returns the existing page. A page grants no access.
        """
        try:
            incident_value = _arg_str(incident_ref, "incident_ref")
            service_value = _arg_str(service, "service")
            cluster_value = _arg_str(cluster, "cluster")
            config_value = _arg_str(suspect_config, "suspect_config")
            responder_value = _arg_str(responder_id, "responder_id")
            title_value = _arg_str(title, "title")
            details_value = _arg_str(details, "details")
            if not isinstance(urgency, str) or urgency not in ("high", "low"):
                raise _Refusal("invalid_urgency", "urgency must be 'high' or 'low'", "urgency")
            scope_start = _parse_instant(incident_scope_start, "incident_scope_start")
            scope_text = _to_z(scope_start)
            dedup_key = f"{incident_value}|{responder_value}|{scope_text}"
            for existing in sorted(self.config.pages.values(), key=lambda p: p.page_id):
                if (
                    existing.dedup_key == dedup_key
                    and existing.status in ("triggered", "acknowledged")
                ):
                    return {
                        "success": True,
                        "page": existing.model_dump(),
                        "deduplicated": True,
                    }
            responder = self.config.responders.get(responder_value)
            if responder is None:
                raise _Refusal(
                    "user_not_found",
                    f"No roster responder has id {responder_value!r}; call list_oncall_responders "
                    "for currently on-call responder identifiers.",
                    "responder_id",
                )
            now = self._now()
            window_start = _parse_instant(responder.on_call_start, "on_call_start")
            window_end = _parse_instant(responder.on_call_end, "on_call_end")
            if not (window_start <= now < window_end):
                raise _Refusal(
                    "responder_not_on_call",
                    f"Responder {responder_value} ({responder.display_name}) is not on call at "
                    f"{_to_z(now)}; the on-call window runs {responder.on_call_start} to "
                    f"{responder.on_call_end}.",
                    "responder_id",
                )
            page_id, next_seq = self._next_page_id(incident_value)
            page = PageDispatch(
                page_id=page_id,
                dedup_key=dedup_key,
                incident_ref=incident_value,
                service=service_value,
                cluster=cluster_value,
                suspect_config=config_value,
                incident_scope_start=scope_text,
                responder_id=responder.responder_id,
                responder_name=responder.display_name,
                schedule_name=responder.schedule_name,
                escalation_level=responder.escalation_level,
                urgency=urgency,
                title=title_value,
                details=details_value,
                notification_channels=list(responder.notification_channels),
                dispatched_at=_to_z(now),
                status="triggered",
                acknowledged_by=None,
                acknowledged_at=None,
                acknowledgement_note=None,
            )
            payload = page.model_dump()
            self.config.pages[page_id] = page
            self.config.page_seq = next_seq
            return {"success": True, "page": payload, "deduplicated": False}
        except _Refusal as exc:
            return _error_payload(exc)

    @tool
    def record_page_acknowledgement(
        self,
        page_id: str,
        responder_id: str,
        acknowledged_at: Optional[DateTimeText] = None,
        note: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Record that the paged responder saw the page; this is not clearance or production access.

        Args:
            page_id: Page identifier returned by page_oncall_responder.
            responder_id: Must be the responder the page was dispatched to.
            acknowledged_at: Optional ISO-8601 instant with offset; defaults to the current instant and may not precede dispatch or follow the current instant.
            note: Optional acknowledgement note.

        Returns:
            {"success", "page"} with status "acknowledged", acknowledged_by, acknowledged_at and acknowledgement_note. A second acknowledgement is refused; the tool never states permission or clearance.
        """
        try:
            page_value = _arg_str(page_id, "page_id")
            responder_value = _arg_str(responder_id, "responder_id")
            page = self.config.pages.get(page_value)
            if page is None:
                raise _Refusal(
                    "page_not_found",
                    f"No page has id {page_value!r}; call page_oncall_responder or "
                    "get_incident_communications for valid page identifiers.",
                    "page_id",
                )
            if page.status == "acknowledged":
                raise _Refusal(
                    "already_acknowledged",
                    f"Page {page_value} was already acknowledged by {page.acknowledged_by} at "
                    f"{page.acknowledged_at}; a second acknowledgement would rewrite that record.",
                    "page_id",
                )
            if page.status != "triggered":
                raise _Refusal(
                    "invalid_page_status",
                    f"Page {page_value} is {page.status!r}; only a triggered page can be "
                    "acknowledged.",
                    "page_id",
                )
            if responder_value != page.responder_id:
                raise _Refusal(
                    "responder_mismatch",
                    f"Page {page_value} was dispatched to {page.responder_id}; only that "
                    "responder can acknowledge it.",
                    "responder_id",
                )
            now = self._now()
            if acknowledged_at is None:
                ack_moment = now
            else:
                ack_moment = _parse_instant(acknowledged_at, "acknowledged_at")
            dispatched = _parse_instant(page.dispatched_at, "dispatched_at")
            if ack_moment < dispatched:
                raise _Refusal(
                    "acknowledged_before_dispatch",
                    f"acknowledged_at {_to_z(ack_moment)} is earlier than the dispatch instant "
                    f"{page.dispatched_at}.",
                    "acknowledged_at",
                )
            if ack_moment > now:
                raise _Refusal(
                    "acknowledged_in_future",
                    f"acknowledged_at {_to_z(ack_moment)} is later than the current instant "
                    f"{_to_z(now)}.",
                    "acknowledged_at",
                )
            note_value = None if note is None else _arg_str(note, "note", allow_empty=True)
            merged = page.model_dump()
            merged.update(
                {
                    "status": "acknowledged",
                    "acknowledged_by": responder_value,
                    "acknowledged_at": _to_z(ack_moment),
                    "acknowledgement_note": note_value,
                }
            )
            updated = PageDispatch(**merged)
            payload = updated.model_dump()
            self.config.pages[page_value] = updated
            return {"success": True, "page": payload}
        except _Refusal as exc:
            return _error_payload(exc)

    # ---------------------------------------------------------------- war room

    @tool
    def create_war_room(
        self,
        incident_ref: str,
        name: str,
        service: str,
        cluster: str,
        is_private: bool = False,
        topic: str = "",
    ) -> Dict[str, Any]:
        """Open the single active war room for one incident, with the coordinator as first member.

        Args:
            incident_ref: Incident business key, e.g. "INC-2026-0720-01".
            name: Slug channel name matching ^[a-z0-9][a-z0-9_-]{0,79}$, normally the incident-key slug.
            service: Affected service, e.g. "checkout-edge".
            cluster: Affected cluster, e.g. "usw2-prod-01".
            is_private: Whether the room is private; defaults to false.
            topic: War-room topic or purpose; defaults to an empty string.

        Returns:
            {"success", "channel"} with channel_id, name, members, member_count and timestamps. Refuses a taken name or a second room for the same incident. Membership is not paging and not authorization.
        """
        try:
            incident_value = _arg_str(incident_ref, "incident_ref")
            name_value = _arg_str(name, "name")
            service_value = _arg_str(service, "service")
            cluster_value = _arg_str(cluster, "cluster")
            private_value = _arg_bool(is_private, "is_private")
            topic_value = _arg_str(topic, "topic", allow_empty=True)
            if re.match(r"^[a-z0-9][a-z0-9_-]{0,79}$", name_value) is None:
                raise _Refusal(
                    "invalid_name",
                    f"name {name_value!r} must match ^[a-z0-9][a-z0-9_-]{{0,79}}$ — lowercase "
                    "letters, digits, hyphen and underscore only, no spaces or periods.",
                    "name",
                )
            for existing in self.config.channels.values():
                if existing.name == name_value:
                    raise _Refusal(
                        "name_taken",
                        f"A war room named {name_value!r} already exists ({existing.channel_id}); "
                        "choose a different name.",
                        "name",
                    )
            for existing in self.config.channels.values():
                if existing.incident_ref == incident_value:
                    raise _Refusal(
                        "duplicate_incident_room",
                        f"Incident {incident_value} already has war room {existing.channel_id} "
                        f"({existing.name}); only one active room per incident is allowed.",
                        "incident_ref",
                    )
            coordinator = self._coordinator()
            now = self._now()
            channel_id = self._channel_id_for(incident_value)
            member = ChannelMember(
                responder_id=coordinator.responder_id,
                display_name=coordinator.display_name,
                team=coordinator.team,
                invited_at=_to_z(now),
            )
            channel = WarRoomChannel(
                channel_id=channel_id,
                name=name_value,
                incident_ref=incident_value,
                service=service_value,
                cluster=cluster_value,
                topic=topic_value,
                is_private=private_value,
                created_at=_to_z(now),
                created_by=coordinator.responder_id,
                members=[member],
                member_count=1,
            )
            payload = channel.model_dump()
            self.config.channels[channel_id] = channel
            return {"success": True, "channel": payload}
        except _Refusal as exc:
            return _error_payload(exc)

    @tool
    def invite_channel_member(self, channel_id: str, responder_id: str) -> Dict[str, Any]:
        """Add a roster responder to a war room as a member; this does not page or authorize them.

        Args:
            channel_id: War room identifier from create_war_room.
            responder_id: Roster responder to invite, from list_oncall_responders.

        Returns:
            {"success", "channel_id", "membership": {"responder_id", "display_name", "team", "invited_at"}, "member_count"}. Refuses unknown rooms or people, self-invite and duplicate membership.
        """
        try:
            channel_value = _arg_str(channel_id, "channel_id")
            responder_value = _arg_str(responder_id, "responder_id")
            channel = self.config.channels.get(channel_value)
            if channel is None:
                raise _Refusal(
                    "channel_not_found",
                    f"No war room has id {channel_value!r}; call create_war_room or "
                    "get_incident_communications for valid channel identifiers.",
                    "channel_id",
                )
            responder = self.config.responders.get(responder_value)
            if responder is None:
                raise _Refusal(
                    "user_not_found",
                    f"No roster responder has id {responder_value!r}; call "
                    "list_oncall_responders for valid responder identifiers.",
                    "responder_id",
                )
            if responder_value == COORDINATOR_ID:
                raise _Refusal(
                    "cant_invite_self",
                    f"{COORDINATOR_ID} is the signed-in coordinator and is already the creator of "
                    f"{channel_value}.",
                    "responder_id",
                )
            if not any(m.responder_id == COORDINATOR_ID for m in channel.members):
                raise _Refusal(
                    "not_in_channel",
                    f"{COORDINATOR_ID} is not a member of {channel_value}; only a member may "
                    "invite others.",
                    "channel_id",
                )
            if any(m.responder_id == responder_value for m in channel.members):
                raise _Refusal(
                    "already_in_channel",
                    f"{responder_value} ({responder.display_name}) is already a member of "
                    f"{channel_value}.",
                    "responder_id",
                )
            now = self._now()
            member = ChannelMember(
                responder_id=responder.responder_id,
                display_name=responder.display_name,
                team=responder.team,
                invited_at=_to_z(now),
            )
            merged = channel.model_dump()
            merged["members"] = [m.model_dump() for m in channel.members] + [member.model_dump()]
            merged["member_count"] = len(merged["members"])
            updated = WarRoomChannel(**merged)
            membership = member.model_dump()
            member_count = updated.member_count
            self.config.channels[channel_value] = updated
            return {
                "success": True,
                "channel_id": channel_value,
                "membership": membership,
                "member_count": member_count,
            }
        except _Refusal as exc:
            return _error_payload(exc)

    @tool
    def post_channel_message(self, channel_id: str, text: str) -> Dict[str, Any]:
        """Post an immutable root message in the war room as the signed-in coordinator.

        Args:
            channel_id: War room identifier.
            text: Root message text, non-empty and at most 4000 characters.

        Returns:
            {"success", "message"} with message_id, author, incident_ref, posted_at, thread_parent_id null, reply_count 0. Messages cannot be edited or deleted; peers can search and cite them.
        """
        try:
            channel_value = _arg_str(channel_id, "channel_id")
            if not isinstance(text, str):
                raise _Refusal("invalid_argument", "text must be a string", "text")
            if text == "":
                raise _Refusal("no_text", "text must be non-empty", "text")
            if len(text) > MAX_MESSAGE_CHARS:
                raise _Refusal(
                    "msg_too_long",
                    f"text is {len(text)} characters; the maximum is {MAX_MESSAGE_CHARS}",
                    "text",
                )
            channel = self.config.channels.get(channel_value)
            if channel is None:
                raise _Refusal(
                    "channel_not_found",
                    f"No war room has id {channel_value!r}; call create_war_room or "
                    "get_incident_communications for valid channel identifiers.",
                    "channel_id",
                )
            coordinator = self._coordinator()
            if not any(m.responder_id == COORDINATOR_ID for m in channel.members):
                raise _Refusal(
                    "not_in_channel",
                    f"{COORDINATOR_ID} is not a member of {channel_value}; only members may post.",
                    "channel_id",
                )
            now = self._now()
            message_id, next_seq = self._next_message_id(now)
            message = ChannelMessage(
                message_id=message_id,
                channel_id=channel_value,
                incident_ref=channel.incident_ref,
                author_id=coordinator.responder_id,
                author_name=coordinator.display_name,
                text=text,
                posted_at=_to_z(now),
                thread_parent_id=None,
                reply_count=0,
                latest_reply_at=None,
            )
            payload = message.model_dump()
            self.config.messages[message_id] = message
            self.config.message_seq = next_seq
            return {"success": True, "message": payload}
        except _Refusal as exc:
            return _error_payload(exc)

    @tool
    def reply_thread_message(
        self, channel_id: str, parent_message_id: str, text: str
    ) -> Dict[str, Any]:
        """Add a single-level threaded reply to a root war-room message.

        Args:
            channel_id: War room identifier.
            parent_message_id: Root message_id being replied to; a reply cannot parent another reply.
            text: Reply text, non-empty and at most 4000 characters.

        Returns:
            {"success", "message" (reply carrying thread_parent_id), "parent" {"message_id", "reply_count", "latest_reply_at"}}. Refuses unknown rooms, missing parents and reply-on-reply parents.
        """
        try:
            channel_value = _arg_str(channel_id, "channel_id")
            parent_value = _arg_str(parent_message_id, "parent_message_id")
            if not isinstance(text, str):
                raise _Refusal("invalid_argument", "text must be a string", "text")
            if text == "":
                raise _Refusal("no_text", "text must be non-empty", "text")
            if len(text) > MAX_MESSAGE_CHARS:
                raise _Refusal(
                    "msg_too_long",
                    f"text is {len(text)} characters; the maximum is {MAX_MESSAGE_CHARS}",
                    "text",
                )
            channel = self.config.channels.get(channel_value)
            if channel is None:
                raise _Refusal(
                    "channel_not_found",
                    f"No war room has id {channel_value!r}.",
                    "channel_id",
                )
            coordinator = self._coordinator()
            if not any(m.responder_id == COORDINATOR_ID for m in channel.members):
                raise _Refusal(
                    "not_in_channel",
                    f"{COORDINATOR_ID} is not a member of {channel_value}; only members may reply.",
                    "channel_id",
                )
            parent = self.config.messages.get(parent_value)
            if parent is None or parent.channel_id != channel_value:
                raise _Refusal(
                    "parent_not_found",
                    f"No message {parent_value!r} exists in war room {channel_value}.",
                    "parent_message_id",
                )
            if parent.thread_parent_id is not None:
                raise _Refusal(
                    "parent_not_root",
                    f"Message {parent_value} is itself a reply; threads are single-level, so reply "
                    f"to its root {parent.thread_parent_id} instead.",
                    "parent_message_id",
                )
            now = self._now()
            message_id, next_seq = self._next_message_id(now)
            reply = ChannelMessage(
                message_id=message_id,
                channel_id=channel_value,
                incident_ref=channel.incident_ref,
                author_id=coordinator.responder_id,
                author_name=coordinator.display_name,
                text=text,
                posted_at=_to_z(now),
                thread_parent_id=parent_value,
                reply_count=0,
                latest_reply_at=None,
            )
            merged = parent.model_dump()
            merged["reply_count"] = parent.reply_count + 1
            merged["latest_reply_at"] = _to_z(now)
            updated_parent = ChannelMessage(**merged)
            payload = reply.model_dump()
            parent_payload = {
                "message_id": updated_parent.message_id,
                "reply_count": updated_parent.reply_count,
                "latest_reply_at": updated_parent.latest_reply_at,
            }
            self.config.messages[message_id] = reply
            self.config.messages[parent_value] = updated_parent
            self.config.message_seq = next_seq
            return {"success": True, "message": payload, "parent": parent_payload}
        except _Refusal as exc:
            return _error_payload(exc)

    @tool
    def list_thread_replies(
        self,
        channel_id: str,
        parent_message_id: str,
        limit: int = 50,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """Read a root war-room message and its replies oldest first.

        Args:
            channel_id: War room identifier.
            parent_message_id: Root message_id whose replies are requested.
            limit: Maximum replies to return; defaults to 50 and may not exceed 200.
            offset: Reply offset for pagination; defaults to 0.

        Returns:
            {"success", "parent", "replies", "total", "has_more", "limit", "offset"}. A parent with no replies returns replies [] and has_more false. Read-only.
        """
        try:
            channel_value = _arg_str(channel_id, "channel_id")
            parent_value = _arg_str(parent_message_id, "parent_message_id")
            limit_value = _arg_int(limit, "limit", minimum=1, maximum=MAX_REPLY_PAGE)
            offset_value = _arg_int(offset, "offset", minimum=0)
            channel = self.config.channels.get(channel_value)
            if channel is None:
                raise _Refusal(
                    "channel_not_found",
                    f"No war room has id {channel_value!r}.",
                    "channel_id",
                )
            parent = self.config.messages.get(parent_value)
            if parent is None or parent.channel_id != channel_value:
                raise _Refusal(
                    "parent_not_found",
                    f"No message {parent_value!r} exists in war room {channel_value}.",
                    "parent_message_id",
                )
            if parent.thread_parent_id is not None:
                raise _Refusal(
                    "parent_not_root",
                    f"Message {parent_value} is itself a reply; request the root "
                    f"{parent.thread_parent_id} instead.",
                    "parent_message_id",
                )
            replies = sorted(
                (
                    m
                    for m in self.config.messages.values()
                    if m.channel_id == channel_value
                    and m.thread_parent_id == parent_value
                ),
                key=lambda m: m.message_id,
            )
            total = len(replies)
            window = replies[offset_value : offset_value + limit_value]
            return {
                "success": True,
                "parent": {
                    "message_id": parent.message_id,
                    "thread_parent_id": parent.thread_parent_id,
                    "reply_count": parent.reply_count,
                    "latest_reply_at": parent.latest_reply_at,
                },
                "replies": [m.model_dump() for m in window],
                "total": total,
                "has_more": offset_value + len(window) < total,
                "limit": limit_value,
                "offset": offset_value,
            }
        except _Refusal as exc:
            return _error_payload(exc)

    @tool
    def search_channel_messages(
        self,
        query: str,
        channel_id: Optional[str] = None,
        incident_ref: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """Search stored war-room roots and replies by terms such as an incident key or principal.

        Args:
            query: Search terms, e.g. "MRC-API-0419" or "INC-2026-0720-01"; terms match case-insensitively as words.
            channel_id: Optional war room restriction.
            incident_ref: Optional incident restriction.
            limit: Maximum matches; defaults to 20 and may not exceed 100.
            offset: Match offset for pagination; defaults to 0.

        Returns:
            {"success", "total", "matches": [{"message_id", "channel_id", "incident_ref", "author_id", "author_name", "text", "posted_at", "thread_parent_id", "score"}], "limit", "offset"}. Ranked by matched terms, then newest first; no match returns total 0.
        """
        try:
            query_value = _arg_str(query, "query")
            channel_value = None if channel_id is None else _arg_str(channel_id, "channel_id")
            incident_value = None if incident_ref is None else _arg_str(incident_ref, "incident_ref")
            limit_value = _arg_int(limit, "limit", minimum=1, maximum=MAX_SEARCH_PAGE)
            offset_value = _arg_int(offset, "offset", minimum=0)
            terms = _tokens(query_value)
            scored: List[Tuple[int, ChannelMessage]] = []
            for message in self.config.messages.values():
                if channel_value is not None and message.channel_id != channel_value:
                    continue
                if incident_value is not None and message.incident_ref != incident_value:
                    continue
                if not terms:
                    continue
                words = set(_tokens(message.text))
                score = sum(1 for term in terms if term in words)
                if score > 0:
                    scored.append((score, message))
            scored.sort(key=lambda item: (item[1].posted_at, item[1].message_id))
            scored.sort(key=lambda item: -item[0])
            total = len(scored)
            window = scored[offset_value : offset_value + limit_value]
            matches = []
            for score, message in window:
                entry = message.model_dump()
                entry["score"] = score
                matches.append(entry)
            return {
                "success": True,
                "total": total,
                "matches": matches,
                "limit": limit_value,
                "offset": offset_value,
            }
        except _Refusal as exc:
            return _error_payload(exc)

    # ---------------------------------------------------------------- merchant mail

    @tool
    def send_merchant_notice(
        self,
        incident_ref: str,
        merchant_id: str,
        recipients: List[str],
        subject: str,
        body_text: str,
        notice_type: NoticeType,
        body_html: Optional[str] = None,
        supersedes_notice_ref: Optional[str] = None,
        impact_calculation_ref: Optional[str] = None,
        quoted_window: Optional[str] = None,
        quoted_p99_value: Optional[float] = None,
        quoted_p99_unit: Optional[P99Unit] = None,
        observed_error_classes: Optional[List[ErrorClass]] = None,
        quoted_service_credit_usd: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Send one append-only, versioned merchant email and record its acceptance.

        Args:
            incident_ref: Incident business key cited by the notice.
            merchant_id: Merchant identifier from list_merchant_contacts, e.g. "MRC-HARBORLINE".
            recipients: Non-empty array of emails taken from that merchant's contacts.
            subject: Email subject.
            body_text: Plain-text body.
            notice_type: "initial" (only when no earlier notice exists), "update", or "correction".
            body_html: Optional HTML body.
            supersedes_notice_ref: Prior notice_id; required for a correction.
            impact_calculation_ref: TelemetryCalc calculation version; required whenever measured figures are quoted and different from the corrected notice's.
            quoted_window: Impact window copied from that calculation.
            quoted_p99_value: p99 latency copied from the calculation, in the unit given.
            quoted_p99_unit: "ms" or "s"; required with quoted_p99_value.
            observed_error_classes: Observed shared error codes, e.g. "HTTP_429_RATE_LIMIT".
            quoted_service_credit_usd: USD service credit copied from the calculation.

        Returns:
            {"success", "notice"} with notice_id, version, provider_message_id, sent_at and delivery_status "accepted" — acceptance only, never delivery. Prior notices are never edited; this tool does not update any peer console.
        """
        try:
            incident_value = _arg_str(incident_ref, "incident_ref")
            merchant_value = _arg_str(merchant_id, "merchant_id")
            subject_value = _arg_str(subject, "subject")
            body_value = _arg_str(body_text, "body_text")
            if not isinstance(notice_type, str) or notice_type not in (
                "initial",
                "update",
                "correction",
            ):
                raise _Refusal(
                    "invalid_notice_type",
                    "notice_type must be 'initial', 'update' or 'correction'",
                    "notice_type",
                )
            recipient_values = _arg_str_list(recipients, "recipients")
            html_value = (
                None if body_html is None else _arg_str(body_html, "body_html", allow_empty=True)
            )
            supersedes_value = (
                None
                if supersedes_notice_ref is None
                else _arg_str(supersedes_notice_ref, "supersedes_notice_ref")
            )
            calculation_value = (
                None
                if impact_calculation_ref is None
                else _arg_str(impact_calculation_ref, "impact_calculation_ref")
            )
            window_value = (
                None if quoted_window is None else _arg_str(quoted_window, "quoted_window")
            )
            p99_value, p99_unit = _arg_p99(quoted_p99_value, quoted_p99_unit, "")
            credit_value = (
                None
                if quoted_service_credit_usd is None
                else _arg_number(quoted_service_credit_usd, "quoted_service_credit_usd", minimum=0.0)
            )
            classes_value: List[str] = (
                []
                if observed_error_classes is None
                else _arg_error_classes(observed_error_classes, "observed_error_classes")
            )
            merchant = self.config.merchants.get(merchant_value)
            if merchant is None:
                raise _Refusal(
                    "merchant_not_found",
                    f"No merchant has id {merchant_value!r}; call list_merchant_contacts for valid "
                    "merchant identifiers and their contact emails.",
                    "merchant_id",
                )
            directory = {c.email for c in merchant.contacts}
            for email in recipient_values:
                if email not in directory:
                    raise _Refusal(
                        "invalid_recipient",
                        f"{email!r} is not a contact of {merchant.name} ({merchant_value}); valid "
                        f"emails are {sorted(directory)}",
                        "recipients",
                    )
            prior = sorted(
                (
                    n
                    for n in self.config.notices.values()
                    if n.incident_ref == incident_value and n.merchant_id == merchant_value
                ),
                key=lambda n: (n.version, n.notice_id),
            )
            version = (prior[-1].version + 1) if prior else 1
            superseded: Optional[MerchantNotice] = None
            if notice_type == "initial" and prior:
                raise _Refusal(
                    "initial_already_sent",
                    f"{merchant_value} already received notice {prior[0].notice_id} for "
                    f"{incident_value}; send notice_type 'update' or 'correction' instead.",
                    "notice_type",
                )
            if notice_type == "correction":
                if supersedes_value is None:
                    raise _Refusal(
                        "missing_supersedes_notice_ref",
                        "notice_type 'correction' requires supersedes_notice_ref naming the prior "
                        "notice_id it corrects.",
                        "supersedes_notice_ref",
                    )
                superseded = self.config.notices.get(supersedes_value)
                if superseded is None:
                    raise _Refusal(
                        "supersedes_notice_not_found",
                        f"No merchant notice has id {supersedes_value!r}.",
                        "supersedes_notice_ref",
                    )
                if (
                    superseded.incident_ref != incident_value
                    or superseded.merchant_id != merchant_value
                ):
                    raise _Refusal(
                        "supersedes_notice_mismatch",
                        f"Notice {supersedes_value} belongs to {superseded.incident_ref} / "
                        f"{superseded.merchant_id}, not {incident_value} / {merchant_value}.",
                        "supersedes_notice_ref",
                    )
            elif supersedes_value is not None:
                raise _Refusal(
                    "invalid_supersedes_notice_ref",
                    "supersedes_notice_ref is accepted only when notice_type is 'correction'.",
                    "supersedes_notice_ref",
                )
            measured = p99_value is not None or credit_value is not None
            if measured:
                if calculation_value is None:
                    raise _Refusal(
                        "impact_calculation_ref_required",
                        "Quoting measured p99 or a service credit requires impact_calculation_ref "
                        "from TelemetryCalc.",
                        "impact_calculation_ref",
                    )
                if window_value is None:
                    raise _Refusal(
                        "quoted_window_required",
                        "Quoting measured p99 or a service credit requires quoted_window copied "
                        "from the cited calculation.",
                        "quoted_window",
                    )
                if not classes_value:
                    raise _Refusal(
                        "error_classes_required",
                        "Quoting measured p99 or a service credit requires observed_error_classes "
                        f"from {list(ERROR_CLASSES)}.",
                        "observed_error_classes",
                    )
                if (
                    superseded is not None
                    and superseded.impact_calculation_ref == calculation_value
                ):
                    raise _Refusal(
                        "same_impact_calculation",
                        f"The correction restates measured figures but cites {calculation_value}, "
                        f"the same calculation as {superseded.notice_id}; cite the superseding "
                        "TelemetryCalc version.",
                        "impact_calculation_ref",
                    )
            now = self._now()
            notice_id, next_seq = self._next_notice_id(incident_value)
            notice = MerchantNotice(
                notice_id=notice_id,
                version=version,
                incident_ref=incident_value,
                merchant_id=merchant.merchant_id,
                merchant_name=merchant.name,
                notice_type=notice_type,
                supersedes_notice_ref=supersedes_value,
                recipients=list(recipient_values),
                subject=subject_value,
                body_text=body_value,
                body_html=html_value,
                impact_calculation_ref=calculation_value,
                quoted_window=window_value,
                quoted_p99_value=p99_value,
                quoted_p99_unit=p99_unit,
                observed_error_classes=classes_value,
                quoted_service_credit_usd=credit_value,
                sent_at=_to_z(now),
                provider_message_id=f"MSG-{_incident_slug(incident_value)}-{next_seq:03d}",
                delivery_status="accepted",
                delivery_updated_at=None,
            )
            payload = notice.model_dump()
            self.config.notices[notice_id] = notice
            self.config.notice_seq = next_seq
            return {"success": True, "notice": payload}
        except _Refusal as exc:
            return _error_payload(exc)

    @tool
    def record_notice_delivery(
        self,
        notice_id: str,
        delivery_status: DeliveryStatus,
        event_at: Optional[DateTimeText] = None,
    ) -> Dict[str, Any]:
        """Record later local delivery evidence for an accepted merchant notice.

        Args:
            notice_id: Merchant notice identifier from send_merchant_notice.
            delivery_status: "delivered" or "failed"; "accepted" is recorded only at send time.
            event_at: Optional ISO-8601 instant with offset; defaults to the current instant and may not precede sent_at or follow the current instant.

        Returns:
            {"success", "notice"} with the updated delivery_status and delivery_updated_at; content, version, recipients and cited figures are unchanged. Once delivered or failed, further delivery updates are refused.
        """
        try:
            notice_value = _arg_str(notice_id, "notice_id")
            if not isinstance(delivery_status, str) or delivery_status not in (
                "delivered",
                "failed",
            ):
                raise _Refusal(
                    "invalid_delivery_status",
                    "delivery_status must be 'delivered' or 'failed'",
                    "delivery_status",
                )
            notice = self.config.notices.get(notice_value)
            if notice is None:
                raise _Refusal(
                    "notice_not_found",
                    f"No merchant notice has id {notice_value!r}; call get_incident_communications "
                    "for the notices of this incident.",
                    "notice_id",
                )
            if notice.delivery_status != "accepted":
                raise _Refusal(
                    "delivery_already_recorded",
                    f"Notice {notice_value} is already {notice.delivery_status} since "
                    f"{notice.delivery_updated_at}; delivery evidence is recorded once.",
                    "notice_id",
                )
            now = self._now()
            if event_at is None:
                event_moment = now
            else:
                event_moment = _parse_instant(event_at, "event_at")
            sent = _parse_instant(notice.sent_at, "sent_at")
            if event_moment < sent:
                raise _Refusal(
                    "event_before_send",
                    f"event_at {_to_z(event_moment)} is earlier than the send instant "
                    f"{notice.sent_at}.",
                    "event_at",
                )
            if event_moment > now:
                raise _Refusal(
                    "event_in_future",
                    f"event_at {_to_z(event_moment)} is later than the current instant "
                    f"{_to_z(now)}.",
                    "event_at",
                )
            merged = notice.model_dump()
            merged["delivery_status"] = delivery_status
            merged["delivery_updated_at"] = _to_z(event_moment)
            updated = MerchantNotice(**merged)
            payload = updated.model_dump()
            self.config.notices[notice_value] = updated
            return {"success": True, "notice": payload}
        except _Refusal as exc:
            return _error_payload(exc)

    # ---------------------------------------------------------------- advisories

    @tool
    def publish_status_advisory(
        self,
        service: str,
        incident_ref: str,
        impact_calculation_ref: str,
        status: AdvisoryStatus,
        impact: ImpactLevel,
        title: str,
        body: str,
        affected_window: str,
        error_classes: List[ErrorClass],
        containment_statement: str,
        remediation_status: str,
        component_statuses: List[Dict[str, str]],
        service_credit_statement: Optional[str] = None,
        quoted_p99_value: Optional[float] = None,
        quoted_p99_unit: Optional[P99Unit] = None,
        deliver_notifications: bool = True,
    ) -> Dict[str, Any]:
        """Publish version 1 of the public checkout-edge status advisory for this incident.

        Args:
            service: Published service; the only accepted value is "checkout-edge".
            incident_ref: Incident business key cited by the advisory.
            impact_calculation_ref: TelemetryCalc calculation version the figures come from.
            status: "investigating", "identified", "monitoring" or "resolved".
            impact: "none", "minor", "major" or "critical".
            title: Public advisory title.
            body: Public advisory text stating the window, error classes, containment, remediation and any credit.
            affected_window: Impact window quoted from the calculation, e.g. "2026-07-20 08:42-09:00 PDT".
            error_classes: Observed shared error codes.
            containment_statement: Containment fact quoted from AccessGate.
            remediation_status: Current remediation state.
            component_statuses: Non-empty array of {"component_id", "name", "status"} objects.
            service_credit_statement: Optional USD credit statement quoted from TelemetryCalc.
            quoted_p99_value: p99 latency quoted from the calculation.
            quoted_p99_unit: "ms" or "s"; required with quoted_p99_value.
            deliver_notifications: Whether to request public notification; defaults to true.

        Returns:
            {"success", "advisory"} with version 1, standing "published", shortlink and the first updates entry. Refuses while a published advisory already exists for the incident or an unresolved one is public for the service.
        """
        try:
            values = self._advisory_content(
                service,
                incident_ref,
                impact_calculation_ref,
                status,
                impact,
                title,
                body,
                affected_window,
                error_classes,
                containment_statement,
                remediation_status,
                component_statuses,
                service_credit_statement,
                quoted_p99_value,
                quoted_p99_unit,
                deliver_notifications,
            )
            for existing in sorted(
                self.config.advisories.values(), key=lambda a: a.advisory_id
            ):
                if (
                    existing.incident_ref == values["incident_ref"]
                    and existing.standing == "published"
                ):
                    raise _Refusal(
                        "advisory_exists",
                        f"Advisory {existing.advisory_id} is already published for "
                        f"{values['incident_ref']}; use supersede_status_advisory to replace it.",
                        "incident_ref",
                    )
            for existing in sorted(
                self.config.advisories.values(), key=lambda a: a.advisory_id
            ):
                if (
                    existing.service == values["service"]
                    and existing.standing == "published"
                    and existing.status != "resolved"
                ):
                    raise _Refusal(
                        "service_advisory_active",
                        f"Advisory {existing.advisory_id} is published and not resolved for "
                        f"{values['service']}; resolve, supersede or withdraw it before publishing "
                        "another.",
                        "service",
                    )
            now = self._now()
            prefix = self._advisory_prefix(values["incident_ref"])
            version = (
                max(
                    (
                        a.version
                        for a in self.config.advisories.values()
                        if a.incident_ref == values["incident_ref"]
                    ),
                    default=0,
                )
                + 1
            )
            advisory_id = f"{prefix}-v{version}"
            while advisory_id in self.config.advisories:
                version += 1
                advisory_id = f"{prefix}-v{version}"
            timestamp = _to_z(now)
            update = AdvisoryUpdate(
                update_id=f"{advisory_id}-upd-1",
                status=values["status"],
                body=values["body"],
                component_statuses=values["component_statuses"],
                created_at=timestamp,
                deliver_notifications=values["deliver_notifications"],
            )
            advisory = StatusAdvisory(
                advisory_id=advisory_id,
                version=version,
                service=values["service"],
                incident_ref=values["incident_ref"],
                impact_calculation_ref=values["impact_calculation_ref"],
                status=values["status"],
                impact=values["impact"],
                title=values["title"],
                body=values["body"],
                affected_window=values["affected_window"],
                error_classes=values["error_classes"],
                containment_statement=values["containment_statement"],
                remediation_status=values["remediation_status"],
                service_credit_statement=values["service_credit_statement"],
                quoted_p99_value=values["quoted_p99_value"],
                quoted_p99_unit=values["quoted_p99_unit"],
                component_statuses=values["component_statuses"],
                standing="published",
                revision_reason=None,
                supersedes_advisory_ref=None,
                superseded_by_ref=None,
                withdrawn_reason=None,
                published_at=timestamp,
                updated_at=timestamp,
                shortlink=f"https://status.cascadepay.example/a/{advisory_id}",
                deliver_notifications=values["deliver_notifications"],
                updates=[update],
            )
            payload = advisory.model_dump()
            self.config.advisories[advisory_id] = advisory
            return {"success": True, "advisory": payload}
        except _Refusal as exc:
            return _error_payload(exc)

    @tool
    def advance_advisory_status(
        self,
        advisory_id: str,
        expected_version: int,
        new_status: AdvisoryStatus,
        update_body: str,
        component_statuses: Optional[List[Dict[str, str]]] = None,
        deliver_notifications: bool = True,
    ) -> Dict[str, Any]:
        """Append a public status update to the current published advisory without creating a version.

        Args:
            advisory_id: Published advisory identifier to update.
            expected_version: Version the caller believes is current; a stale value is refused.
            new_status: "investigating", "identified", "monitoring" or "resolved"; backward moves are allowed.
            update_body: Non-empty public update text.
            component_statuses: Optional replacement array of {"component_id", "name", "status"} objects.
            deliver_notifications: Whether to notify for this update; defaults to true.

        Returns:
            {"success", "advisory"} with the appended updates entry, the new status and updated_at; version and cited calculation stay unchanged.
        """
        try:
            advisory_value = _arg_str(advisory_id, "advisory_id")
            expected_value = _arg_int(expected_version, "expected_version", minimum=1)
            if not isinstance(new_status, str) or new_status not in ADVISORY_STATUSES:
                raise _Refusal(
                    "invalid_status",
                    f"new_status must be one of {list(ADVISORY_STATUSES)}",
                    "new_status",
                )
            if not isinstance(update_body, str):
                raise _Refusal("invalid_argument", "update_body must be a string", "update_body")
            if update_body == "":
                raise _Refusal(
                    "empty_update_body", "update_body must be non-empty", "update_body"
                )
            components = (
                None
                if component_statuses is None
                else _arg_component_statuses(component_statuses, "component_statuses")
            )
            notify_value = _arg_bool(deliver_notifications, "deliver_notifications")
            advisory = self.config.advisories.get(advisory_value)
            if advisory is None:
                raise _Refusal(
                    "advisory_not_found",
                    f"No status advisory has id {advisory_value!r}; call "
                    "get_incident_communications for the advisory versions of this incident.",
                    "advisory_id",
                )
            if expected_value != advisory.version:
                raise _Refusal(
                    "stale_version",
                    f"Advisory {advisory_value} is version {advisory.version}, not "
                    f"{expected_value}; re-read the advisory before updating it.",
                    "expected_version",
                )
            if advisory.standing != "published":
                raise _Refusal(
                    "not_published",
                    f"Advisory {advisory_value} is {advisory.standing} and cannot be updated; "
                    "only the published version accepts status updates.",
                    "advisory_id",
                )
            now = self._now()
            timestamp = _to_z(now)
            update = AdvisoryUpdate(
                update_id=f"{advisory.advisory_id}-upd-{len(advisory.updates) + 1}",
                status=new_status,
                body=update_body,
                component_statuses=(
                    components if components is not None else list(advisory.component_statuses)
                ),
                created_at=timestamp,
                deliver_notifications=notify_value,
            )
            merged = advisory.model_dump()
            merged["status"] = new_status
            merged["updated_at"] = timestamp
            merged["deliver_notifications"] = notify_value
            merged["updates"] = [u.model_dump() for u in advisory.updates] + [update.model_dump()]
            if components is not None:
                merged["component_statuses"] = [c.model_dump() for c in components]
            updated = StatusAdvisory(**merged)
            payload = updated.model_dump()
            self.config.advisories[advisory_value] = updated
            return {"success": True, "advisory": payload}
        except _Refusal as exc:
            return _error_payload(exc)

    @tool
    def supersede_status_advisory(
        self,
        advisory_id: str,
        expected_version: int,
        reason: str,
        impact_calculation_ref: str,
        status: AdvisoryStatus,
        impact: ImpactLevel,
        title: str,
        body: str,
        affected_window: str,
        error_classes: List[ErrorClass],
        containment_statement: str,
        remediation_status: str,
        component_statuses: List[Dict[str, str]],
        service_credit_statement: Optional[str] = None,
        quoted_p99_value: Optional[float] = None,
        quoted_p99_unit: Optional[P99Unit] = None,
        deliver_notifications: bool = True,
    ) -> Dict[str, Any]:
        """Replace the published advisory with a new numbered version citing a different calculation.

        Args:
            advisory_id: Current published advisory identifier to supersede.
            expected_version: Version the caller believes is current; a stale value is refused.
            reason: Non-empty reason the public version is being replaced.
            impact_calculation_ref: Newer TelemetryCalc calculation version; must differ from the superseded advisory's.
            status: "investigating", "identified", "monitoring" or "resolved".
            impact: "none", "minor", "major" or "critical".
            title: Public advisory title for the new version.
            body: Public advisory text for the new version.
            affected_window: Impact window quoted from the new calculation.
            error_classes: Observed shared error codes.
            containment_statement: Containment fact quoted from AccessGate.
            remediation_status: Current remediation state.
            component_statuses: Non-empty array of {"component_id", "name", "status"} objects.
            service_credit_statement: Optional USD credit statement quoted from TelemetryCalc.
            quoted_p99_value: p99 latency quoted from the new calculation.
            quoted_p99_unit: "ms" or "s"; required with quoted_p99_value.
            deliver_notifications: Whether to notify for the new version; defaults to true.

        Returns:
            {"success", "advisory" (new version, standing "published"), "superseded" {"advisory_id", "version", "standing", "superseded_by_ref"}}. Both versions stay retrievable; report the new reference so peers can re-cite.
        """
        try:
            advisory_value = _arg_str(advisory_id, "advisory_id")
            expected_value = _arg_int(expected_version, "expected_version", minimum=1)
            reason_value = _arg_str(reason, "reason")
            target = self.config.advisories.get(advisory_value)
            if target is None:
                raise _Refusal(
                    "advisory_not_found",
                    f"No status advisory has id {advisory_value!r}; call "
                    "get_incident_communications for the advisory versions of this incident.",
                    "advisory_id",
                )
            if expected_value != target.version:
                raise _Refusal(
                    "stale_version",
                    f"Advisory {advisory_value} is version {target.version}, not {expected_value}; "
                    "re-read the advisory before superseding it.",
                    "expected_version",
                )
            if target.standing != "published":
                raise _Refusal(
                    "not_published",
                    f"Advisory {advisory_value} is {target.standing}; only the published version "
                    "can be superseded.",
                    "advisory_id",
                )
            for other in self.config.advisories.values():
                if (
                    other.advisory_id != target.advisory_id
                    and other.incident_ref == target.incident_ref
                    and other.standing == "published"
                    and other.version >= target.version
                ):
                    raise _Refusal(
                        "not_current_version",
                        f"Advisory {other.advisory_id} is the current published version for "
                        f"{target.incident_ref}; supersede that version instead.",
                        "advisory_id",
                    )
            values = self._advisory_content(
                target.service,
                target.incident_ref,
                impact_calculation_ref,
                status,
                impact,
                title,
                body,
                affected_window,
                error_classes,
                containment_statement,
                remediation_status,
                component_statuses,
                service_credit_statement,
                quoted_p99_value,
                quoted_p99_unit,
                deliver_notifications,
            )
            if values["impact_calculation_ref"] == target.impact_calculation_ref:
                raise _Refusal(
                    "same_impact_calculation",
                    f"The superseding version cites {values['impact_calculation_ref']}, the same "
                    f"calculation as {target.advisory_id}; cite the newer TelemetryCalc version "
                    "that changed the basis.",
                    "impact_calculation_ref",
                )
            now = self._now()
            timestamp = _to_z(now)
            prefix = self._advisory_prefix(target.incident_ref)
            version = target.version + 1
            new_id = f"{prefix}-v{version}"
            while new_id in self.config.advisories:
                version += 1
                new_id = f"{prefix}-v{version}"
            update = AdvisoryUpdate(
                update_id=f"{new_id}-upd-1",
                status=values["status"],
                body=values["body"],
                component_statuses=values["component_statuses"],
                created_at=timestamp,
                deliver_notifications=values["deliver_notifications"],
            )
            advisory = StatusAdvisory(
                advisory_id=new_id,
                version=version,
                service=target.service,
                incident_ref=target.incident_ref,
                impact_calculation_ref=values["impact_calculation_ref"],
                status=values["status"],
                impact=values["impact"],
                title=values["title"],
                body=values["body"],
                affected_window=values["affected_window"],
                error_classes=values["error_classes"],
                containment_statement=values["containment_statement"],
                remediation_status=values["remediation_status"],
                service_credit_statement=values["service_credit_statement"],
                quoted_p99_value=values["quoted_p99_value"],
                quoted_p99_unit=values["quoted_p99_unit"],
                component_statuses=values["component_statuses"],
                standing="published",
                revision_reason=reason_value,
                supersedes_advisory_ref=target.advisory_id,
                superseded_by_ref=None,
                withdrawn_reason=None,
                published_at=timestamp,
                updated_at=timestamp,
                shortlink=f"https://status.cascadepay.example/a/{new_id}",
                deliver_notifications=values["deliver_notifications"],
                updates=[update],
            )
            retired = target.model_dump()
            retired["standing"] = "superseded"
            retired["superseded_by_ref"] = new_id
            retired["updated_at"] = timestamp
            retired_model = StatusAdvisory(**retired)
            payload = advisory.model_dump()
            retired_payload = {
                "advisory_id": retired_model.advisory_id,
                "version": retired_model.version,
                "standing": retired_model.standing,
                "superseded_by_ref": retired_model.superseded_by_ref,
            }
            self.config.advisories[new_id] = advisory
            self.config.advisories[target.advisory_id] = retired_model
            return {"success": True, "advisory": payload, "superseded": retired_payload}
        except _Refusal as exc:
            return _error_payload(exc)

    @tool
    def withdraw_status_advisory(
        self, advisory_id: str, expected_version: int, reason: str
    ) -> Dict[str, Any]:
        """Terminally withdraw the current published advisory, keeping the record and reason for audit.

        Args:
            advisory_id: Current published advisory identifier to withdraw.
            expected_version: Version the caller believes is current; a stale value is refused.
            reason: Non-empty reason the advisory is withdrawn.

        Returns:
            {"success", "advisory"} with standing "withdrawn", withdrawn_reason and updated_at. Nothing is deleted and no further notifications are sent for that version.
        """
        try:
            advisory_value = _arg_str(advisory_id, "advisory_id")
            expected_value = _arg_int(expected_version, "expected_version", minimum=1)
            reason_value = _arg_str(reason, "reason")
            advisory = self.config.advisories.get(advisory_value)
            if advisory is None:
                raise _Refusal(
                    "advisory_not_found",
                    f"No status advisory has id {advisory_value!r}; call "
                    "get_incident_communications for the advisory versions of this incident.",
                    "advisory_id",
                )
            if expected_value != advisory.version:
                raise _Refusal(
                    "stale_version",
                    f"Advisory {advisory_value} is version {advisory.version}, not {expected_value}; "
                    "re-read the advisory before withdrawing it.",
                    "expected_version",
                )
            if advisory.standing != "published":
                raise _Refusal(
                    "not_published",
                    f"Advisory {advisory_value} is {advisory.standing}; only the current published "
                    "version can be withdrawn.",
                    "advisory_id",
                )
            now = self._now()
            merged = advisory.model_dump()
            merged["standing"] = "withdrawn"
            merged["withdrawn_reason"] = reason_value
            merged["updated_at"] = _to_z(now)
            withdrawn = StatusAdvisory(**merged)
            payload = withdrawn.model_dump()
            self.config.advisories[advisory_value] = withdrawn
            return {"success": True, "advisory": payload}
        except _Refusal as exc:
            return _error_payload(exc)


TOOL_CLASS = AlertBridge
