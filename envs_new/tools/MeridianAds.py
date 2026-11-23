"""MeridianAds ad-operations environment for the CBL-0142 Close Faster campaign.

MeridianAds receives Cobalt Ledger audience-segment versions and Lantern Studio
media-order versions, activates and serves qualifying versions, records delivery-day
evidence and lead-form submissions, and exports versioned delivery reports and one-way
lead records.
"""

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo data is normally present
    from zoneinfo import ZoneInfo

    _NY = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _NY = timezone(timedelta(hours=-5), "America/New_York")

INITIAL_TIME = "2026-08-24T13:00:00+00:00"
CENT = Decimal("0.01")

CHANNELS = ("PAID_SEARCH", "PAID_SOCIAL")
ASSET_TYPES = ("PAID_SOCIAL_IMAGE", "PAID_SEARCH_RESPONSIVE")
CONSENT_BASES = ("LEGITIMATE_INTEREST_B2B", "CONSENT", "CONTRACT")
LEAD_SOURCES = ("PAID_SOCIAL_LEAD_FORM", "PAID_SEARCH_LEAD_FORM")
REGIONS = ("US-NE",)
CHANNEL_ASSET_TYPE = {
    "PAID_SEARCH": "PAID_SEARCH_RESPONSIVE",
    "PAID_SOCIAL": "PAID_SOCIAL_IMAGE",
}
LEAD_SOURCE_CHANNEL = {
    "PAID_SOCIAL_LEAD_FORM": "PAID_SOCIAL",
    "PAID_SEARCH_LEAD_FORM": "PAID_SEARCH",
}

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
class _Refusal(Exception):
    """Internal control-flow object carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None, **extra):
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message}}
        if field:
            self.payload["error"]["field"] = field
        for key, value in extra.items():
            self.payload["error"][key] = value


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _as_str(value, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", "%s must be a string." % field, field)
    if not allow_empty and not value.strip():
        raise _Refusal("INVALID_ARGUMENT", "%s must be a non-empty string." % field, field)
    return value


def _as_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", "%s must be an integer." % field, field)
    if minimum is not None and value < minimum:
        raise _Refusal(
            "INVALID_ARGUMENT", "%s must be an integer >= %d." % (field, minimum), field
        )
    return value


def _as_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_ARGUMENT", "%s must be a boolean." % field, field)
    return value


def _as_amount(value, field: str, minimum: Decimal = Decimal("0")) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_ARGUMENT", "%s must be a number." % field, field)
    if not math.isfinite(float(value)):
        raise _Refusal("INVALID_ARGUMENT", "%s must be a finite number." % field, field)
    amount = _dec(value)
    if amount.quantize(CENT, rounding=ROUND_HALF_UP) != amount:
        raise _Refusal(
            "INVALID_ARGUMENT",
            "%s must be a USD amount with at most two fraction digits; received %s."
            % (field, value),
            field,
        )
    if amount < minimum:
        raise _Refusal(
            "INVALID_ARGUMENT", "%s must be >= %s." % (field, minimum), field
        )
    return amount


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", "%s must be a YYYY-MM-DD date string." % field, field)
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise _Refusal(
            "INVALID_ARGUMENT",
            "%s must be a valid YYYY-MM-DD calendar date; received %r." % (field, value),
            field,
        )


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal(
            "INVALID_ARGUMENT", "%s must be a timezone-aware ISO 8601 instant." % field, field
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "INVALID_ARGUMENT",
            "%s must be a timezone-aware ISO 8601 instant; received %r." % (field, value),
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "INVALID_ARGUMENT",
            "%s must include a timezone offset; received %r." % (field, value),
            field,
        )
    return parsed


def _local_date(instant: datetime) -> date:
    return instant.astimezone(_NY).date()


def _seg_key(segment_id: str, version: int) -> str:
    return "%s:v%d" % (segment_id, version)


def _order_key(media_order_id: str, version: int) -> str:
    return "%s:v%d" % (media_order_id, version)


def _day_key(media_order_id: str, version: int, service_date: str, revision: int) -> str:
    return "%s:v%d:%s:r%d" % (media_order_id, version, service_date, revision)


def _report_key(report_id: str, version: int) -> str:
    return "%s:v%d" % (report_id, version)


def _keynum(key: str) -> int:
    digits = "".join(ch for ch in key.rsplit("-", 1)[-1] if ch.isdigit())
    return int(digits) if digits else 0


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------
class ServingAccount(BaseModel):
    account_id: str = Field(
        default="MADS-CBL-0142", description="MeridianAds serving account identifier."
    )
    account_name: str = Field(default="MeridianAds", description="Serving account name.")
    client_id: str = Field(default="CBL-0142", description="Client served by the account.")
    campaign_id: str = Field(
        default="CL-2026-Q4", description="Campaign reference identifier."
    )
    campaign_name: str = Field(
        default="Close Faster Demand Campaign", description="Campaign reference name."
    )
    currency: str = Field(
        default="USD", description="Reporting currency; all amounts are two-decimal USD."
    )
    time_zone: str = Field(
        default="America/New_York", description="Reporting calendar IANA time zone."
    )
    flight_start: str = Field(
        default="2026-09-08", description="Inclusive campaign reference flight start date."
    )
    flight_end: str = Field(
        default="2026-11-20", description="Inclusive campaign reference flight end date."
    )
    channels: List[Literal["PAID_SEARCH", "PAID_SOCIAL"]] = Field(
        default_factory=lambda: ["PAID_SEARCH", "PAID_SOCIAL"],
        description="Closed channel catalog.",
    )
    asset_types: List[Literal["PAID_SOCIAL_IMAGE", "PAID_SEARCH_RESPONSIVE"]] = Field(
        default_factory=lambda: ["PAID_SOCIAL_IMAGE", "PAID_SEARCH_RESPONSIVE"],
        description="Closed creative asset-type catalog.",
    )
    consent_bases: List[Literal["LEGITIMATE_INTEREST_B2B", "CONSENT", "CONTRACT"]] = Field(
        default_factory=lambda: ["LEGITIMATE_INTEREST_B2B", "CONSENT", "CONTRACT"],
        description="Closed consent-basis catalog echoed from client segments.",
    )
    regions: List[Literal["US-NE"]] = Field(
        default_factory=lambda: ["US-NE"], description="Closed region catalog."
    )
    lead_sources: List[Literal["PAID_SOCIAL_LEAD_FORM", "PAID_SEARCH_LEAD_FORM"]] = Field(
        default_factory=lambda: ["PAID_SOCIAL_LEAD_FORM", "PAID_SEARCH_LEAD_FORM"],
        description="Closed lead-source catalog; the paid-search label is a local extension.",
    )
    known_segment_id: str = Field(
        default="AUD-NE-MFG-01",
        description="Static segment lookup; display only, never a received segment.",
    )
    known_creative_package_id: str = Field(
        default="CP-2026-0914",
        description="Static creative-package lookup; display only, never a clearance record.",
    )
    known_media_order_id: str = Field(
        default="MO-2026-0902",
        description="Static media-order lookup; display only, never a received order.",
    )


class ReceivedAudienceSegmentVersion(BaseModel):
    record_key: str = Field(description="Local custody key '<segment_id>:v<version>'.")
    segment_id: str = Field(description="Stable audience-segment business identifier.")
    segment_version: int = Field(ge=1, description="Positive integer segment version.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Prior version; null only at version 1."
    )
    client_id: str = Field(description="Client identifier echoed from the wire.")
    segment_name: str = Field(description="Audience name echoed from the wire.")
    region: Literal["US-NE"] = Field(description="Region echoed from the wire.")
    included_account_count: int = Field(ge=0, description="Non-negative included account count.")
    consent_basis: Literal["LEGITIMATE_INTEREST_B2B", "CONSENT", "CONTRACT"] = Field(
        description="Consent basis echoed from the wire."
    )
    suppression_list_id: str = Field(description="Suppression-list identifier from the wire.")
    effective_start: str = Field(description="Inclusive effective start date YYYY-MM-DD.")
    effective_end: str = Field(description="Inclusive effective end date YYYY-MM-DD.")
    status: Literal["ACTIVE", "PAUSED", "EXPIRED", "WITHDRAWN"] = Field(
        description="Segment status as received."
    )
    exported_at: str = Field(description="Timezone-aware ISO 8601 export instant.")


class OrderLine(BaseModel):
    channel: Literal["PAID_SEARCH", "PAID_SOCIAL"] = Field(description="Ordered channel.")
    budget: float = Field(ge=0, description="Two-decimal USD channel budget.")
    daily_cap: float = Field(ge=0, description="USD daily cap for the channel.")


class ManifestAsset(BaseModel):
    asset_id: str = Field(description="Creative asset identifier.")
    asset_type: Literal["PAID_SOCIAL_IMAGE", "PAID_SEARCH_RESPONSIVE"] = Field(
        description="Creative asset type."
    )
    file_name: str = Field(description="Asset file name.")
    asset_url: str = Field(description="Asset delivery URL.")


class ReceivedMediaOrderVersion(BaseModel):
    record_key: str = Field(description="Local custody key '<media_order_id>:v<version>'.")
    media_order_id: str = Field(description="Stable media-order business identifier.")
    media_order_version: int = Field(ge=1, description="Positive integer order version.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Prior version; null only at version 1."
    )
    campaign_id: str = Field(description="Campaign identifier echoed from the wire.")
    plan_id: str = Field(description="Plan identifier echoed from the wire.")
    plan_version: int = Field(ge=1, description="Plan version echoed from the wire.")
    client_id: str = Field(description="Client identifier echoed from the wire.")
    segment_id: str = Field(description="Exact audience-segment identifier the order names.")
    segment_version: int = Field(ge=1, description="Exact audience-segment version the order names.")
    creative_package_id: str = Field(description="Creative-package identifier from the wire.")
    creative_package_version: int = Field(
        ge=1, description="Creative-package version from the wire."
    )
    flight_start: str = Field(description="Inclusive flight start date YYYY-MM-DD.")
    flight_end: str = Field(description="Inclusive flight end date YYYY-MM-DD.")
    currency: str = Field(description="Currency echoed from the wire; USD for this account.")
    total_budget: float = Field(ge=0, description="Two-decimal USD total budget.")
    lines: List[OrderLine] = Field(default_factory=list, description="Per-channel budget lines.")
    asset_manifest: List[ManifestAsset] = Field(
        default_factory=list, description="Approved creative asset manifest."
    )
    status: Literal["ACTIVE", "PAUSED", "ENDED", "WITHDRAWN"] = Field(
        description="Order status as received."
    )
    submitted_at: str = Field(description="Timezone-aware ISO 8601 submission instant.")


class ServingRecord(BaseModel):
    record_key: str = Field(description="Local key '<media_order_id>:v<version>'.")
    media_order_id: str = Field(description="Activated media-order identifier.")
    media_order_version: int = Field(ge=1, description="Exact activated order version.")
    segment_id: str = Field(description="Segment identifier named by the activated order.")
    segment_version: int = Field(ge=1, description="Segment version named by the activated order.")
    activation_decision: Literal["ACTIVATED"] = Field(
        default="ACTIVATED", description="Local activation decision."
    )
    activated_at: str = Field(description="Timezone-aware activation instant.")
    local_suspension_reason: Optional[str] = Field(
        default=None, description="Reason supplied to pause_serving; null when not paused locally."
    )
    suspended_at: Optional[str] = Field(
        default=None, description="Instant of the current local suspension."
    )
    superseded_at: Optional[str] = Field(
        default=None, description="Instant a higher order version superseded this one."
    )


class DeliveryChannelMetric(BaseModel):
    channel: Literal["PAID_SEARCH", "PAID_SOCIAL"] = Field(description="Delivering channel.")
    impressions: int = Field(ge=0, description="Non-negative impressions.")
    clicks: int = Field(ge=0, description="Non-negative clicks.")
    spend: float = Field(ge=0, description="Two-decimal USD spend.")
    leads: int = Field(ge=0, description="Non-negative lead count.")


class DeliveryDayRecord(BaseModel):
    record_key: str = Field(description="Local key '<order>:v<version>:<date>:r<revision>'.")
    media_order_id: str = Field(description="Order identifier for the delivery day.")
    media_order_version: int = Field(ge=1, description="Exact order version that served.")
    service_date: str = Field(description="Inclusive America/New_York service date YYYY-MM-DD.")
    revision: int = Field(ge=1, description="Positive local revision starting at 1.")
    predecessor_revision: Optional[int] = Field(
        default=None, description="Prior local revision; null at revision 1."
    )
    channels: List[DeliveryChannelMetric] = Field(
        default_factory=list, description="One metric object per order line."
    )


class DeliveryReportVersion(BaseModel):
    record_key: str = Field(description="Local key '<report_id>:v<version>'.")
    report_id: str = Field(description="Stable report-lineage identifier.")
    report_version: int = Field(ge=1, description="Positive integer report version.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Prior report version; null only at version 1."
    )
    campaign_id: str = Field(description="Campaign identifier from the received order.")
    media_order_id: str = Field(description="Order identifier that served the period.")
    media_order_version: int = Field(ge=1, description="Exact order version that served the period.")
    period_start: str = Field(description="Inclusive period start date YYYY-MM-DD.")
    period_end: str = Field(description="Inclusive period end date YYYY-MM-DD.")
    currency: str = Field(description="Reporting currency; USD.")
    impressions: int = Field(ge=0, description="Total impressions.")
    clicks: int = Field(ge=0, description="Total clicks.")
    spend: float = Field(ge=0, description="Two-decimal USD total spend.")
    leads: int = Field(ge=0, description="Total leads delivered in the period.")
    status: Literal["FINAL", "CORRECTED"] = Field(description="FINAL at version 1, CORRECTED later.")
    generated_at: str = Field(description="Timezone-aware export instant.")


class LeadRecord(BaseModel):
    record_key: str = Field(description="Local record key allocated by MeridianAds.")
    lead_id: str = Field(description="Platform form-submission identifier.")
    campaign_id: str = Field(description="Campaign identifier derived from the order.")
    media_order_id: str = Field(description="Order identifier that produced the lead.")
    media_order_version: int = Field(ge=1, description="Exact order version that produced the lead.")
    segment_id: str = Field(description="Segment identifier named by the order.")
    segment_version: int = Field(ge=1, description="Segment version named by the order.")
    lead_source: Literal["PAID_SOCIAL_LEAD_FORM", "PAID_SEARCH_LEAD_FORM"] = Field(
        description="Lead-form source."
    )
    company_name: str = Field(description="Submitted company name.")
    contact_name: str = Field(description="Submitted contact name.")
    job_title: str = Field(description="Submitted job title.")
    email: str = Field(description="Submitted email address.")
    region: Literal["US-NE"] = Field(description="Region derived from the received segment.")
    consent_basis: Literal["LEGITIMATE_INTEREST_B2B", "CONSENT", "CONTRACT"] = Field(
        description="Consent basis derived from the received segment."
    )
    captured_at: str = Field(description="Timezone-aware form-submission instant.")
    status: Literal["NEW"] = Field(default="NEW", description="Lead status at capture.")
    record_state: Literal["UNEXPORTED", "EXPORTED", "VOID"] = Field(
        default="UNEXPORTED", description="Local custody state of the record."
    )
    void_reason: Optional[str] = Field(
        default=None, description="Required reason when record_state is VOID."
    )


class MeridianAdsState(BaseModel):
    current_time: str = Field(
        default=INITIAL_TIME, description="Current instant in state, advanced by the runtime."
    )
    serving_account: ServingAccount = Field(
        default_factory=ServingAccount, description="Static serving account and catalogs."
    )
    audience_segments: Dict[str, ReceivedAudienceSegmentVersion] = Field(
        default_factory=dict, description="Received audience-segment versions by record key."
    )
    media_orders: Dict[str, ReceivedMediaOrderVersion] = Field(
        default_factory=dict, description="Received media-order versions by record key."
    )
    serving_records: Dict[str, ServingRecord] = Field(
        default_factory=dict, description="Local activation records by order version key."
    )
    delivery_days: Dict[str, DeliveryDayRecord] = Field(
        default_factory=dict, description="Delivery-day revisions by record key."
    )
    delivery_reports: Dict[str, DeliveryReportVersion] = Field(
        default_factory=dict, description="Exported delivery-report versions by record key."
    )
    lead_seq: int = Field(default=0, ge=0, description="Local allocator for lead record keys.")
    leads: Dict[str, LeadRecord] = Field(
        default_factory=dict, description="Local lead records by record key."
    )


DATABASE_SCHEMA = [
    ServingAccount,
    ReceivedAudienceSegmentVersion,
    OrderLine,
    ManifestAsset,
    ReceivedMediaOrderVersion,
    ServingRecord,
    DeliveryChannelMetric,
    DeliveryDayRecord,
    DeliveryReportVersion,
    LeadRecord,
    MeridianAdsState,
]


AUTHORING_POLICY = {
    "seed": ["/serving_account", "/audience_segments", "/media_orders"],
    "advance": ["/delivery_days", "/leads"],
    "protected": [
        "/serving_account/account_id",
        "/serving_account/client_id",
        "/serving_account/campaign_id",
        "/serving_account/currency",
        "/serving_account/time_zone",
    ],
    "collections": {
        "/audience_segments": {"key": "record_key"},
        "/media_orders": {"key": "record_key"},
        "/delivery_days": {"key": "record_key"},
        "/leads": {"key": "record_key", "counter": "/lead_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed and Advance authoring; never mutates its inputs."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance', received %r." % (mode,))

    segments = after.get("audience_segments") or {}
    orders = after.get("media_orders") or {}

    if mode == "seed":
        for key, seg in segments.items():
            expected = _seg_key(seg["segment_id"], seg["segment_version"])
            if key != expected:
                raise ValueError(
                    "/audience_segments/%s: record_key must equal %r." % (key, expected)
                )
            version = seg["segment_version"]
            want = None if version == 1 else version - 1
            if seg.get("predecessor_version") != want:
                raise ValueError(
                    "/audience_segments/%s: predecessor_version must be %r for version %d."
                    % (key, want, version)
                )
            if seg["effective_start"] > seg["effective_end"]:
                raise ValueError(
                    "/audience_segments/%s: effective_start %s must not be after effective_end %s."
                    % (key, seg["effective_start"], seg["effective_end"])
                )
        for key, order in orders.items():
            expected = _order_key(order["media_order_id"], order["media_order_version"])
            if key != expected:
                raise ValueError("/media_orders/%s: record_key must equal %r." % (key, expected))
            version = order["media_order_version"]
            want = None if version == 1 else version - 1
            if order.get("predecessor_version") != want:
                raise ValueError(
                    "/media_orders/%s: predecessor_version must be %r for version %d."
                    % (key, want, version)
                )
            if order["flight_start"] > order["flight_end"]:
                raise ValueError(
                    "/media_orders/%s: flight_start %s must not be after flight_end %s."
                    % (key, order["flight_start"], order["flight_end"])
                )

    if mode == "advance":
        days = after.get("delivery_days") or {}
        current = {}
        for key, day in days.items():
            base = (day["media_order_id"], day["media_order_version"], day["service_date"])
            if base not in current or day["revision"] > current[base]["revision"]:
                current[base] = day
        spend_by_version = {}
        for base, day in current.items():
            okey = _order_key(base[0], base[1])
            order = orders.get(okey)
            if order is None:
                raise ValueError(
                    "/delivery_days/%s: media order %s has not been received; import it first."
                    % (day["record_key"], okey)
                )
            lines = {line["channel"]: line for line in order.get("lines") or []}
            day_channels = [item["channel"] for item in day.get("channels") or []]
            if sorted(day_channels) != sorted(lines):
                raise ValueError(
                    "/delivery_days/%s: channels %s must list exactly the order lines %s."
                    % (day["record_key"], day_channels, sorted(lines))
                )
            total = spend_by_version.get(okey, Decimal("0"))
            for item in day.get("channels") or []:
                spend = _dec(item["spend"])
                cap = _dec(lines[item["channel"]]["daily_cap"])
                if spend > cap:
                    raise ValueError(
                        "/delivery_days/%s: %s spend %s exceeds its daily cap %s."
                        % (day["record_key"], item["channel"], spend, cap)
                    )
                total += spend
            spend_by_version[okey] = total
        for okey, total in spend_by_version.items():
            budget = _dec(orders[okey]["total_budget"])
            if total > budget:
                raise ValueError(
                    "/delivery_days: cumulative spend %s for %s exceeds total_budget %s."
                    % (total, okey, budget)
                )

        seen_ids = {}
        for key, lead in (after.get("leads") or {}).items():
            okey = _order_key(lead["media_order_id"], lead["media_order_version"])
            if okey not in orders:
                raise ValueError(
                    "/leads/%s: media order %s has not been received." % (key, okey)
                )
            skey = _seg_key(lead["segment_id"], lead["segment_version"])
            if skey not in segments:
                raise ValueError(
                    "/leads/%s: audience segment %s has not been received." % (key, skey)
                )
            if lead.get("record_state") == "VOID":
                if not lead.get("void_reason"):
                    raise ValueError(
                        "/leads/%s: record_state VOID requires a non-empty void_reason." % key
                    )
            else:
                if lead.get("void_reason") is not None:
                    raise ValueError(
                        "/leads/%s: void_reason must be null unless record_state is VOID." % key
                    )
                if lead["lead_id"] in seen_ids:
                    raise ValueError(
                        "/leads/%s: lead_id %s duplicates /leads/%s; void the duplicate first."
                        % (key, lead["lead_id"], seen_ids[lead["lead_id"]])
                    )
                seen_ids[lead["lead_id"]] = key

    for name in ("audience_segments", "media_orders", "serving_records", "delivery_reports"):
        prior = before.get(name) or {}
        current_rows = after.get(name) or {}
        for key, value in prior.items():
            if key not in current_rows:
                raise ValueError("/%s/%s: committed records cannot be deleted." % (name, key))
            if current_rows[key] != value:
                raise ValueError(
                    "/%s/%s: received wire and export records are immutable; send a new version."
                    % (name, key)
                )

    for key, value in (before.get("delivery_days") or {}).items():
        rows = after.get("delivery_days") or {}
        if key not in rows:
            raise ValueError("/delivery_days/%s: delivery revisions cannot be deleted." % key)
        if rows[key] != value:
            raise ValueError(
                "/delivery_days/%s: existing revisions are immutable; add a higher revision."
                % key
            )

    for key, value in (before.get("leads") or {}).items():
        rows = after.get("leads") or {}
        if key not in rows:
            raise ValueError("/leads/%s: lead records cannot be deleted." % key)
        if rows[key] != value and value.get("record_state") != "UNEXPORTED":
            raise ValueError(
                "/leads/%s: exported or void lead records are immutable." % key
            )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class MeridianAds:
    """Ad-operations console for MeridianAds' CBL-0142 Close Faster campaign."""

    def __init__(self, config: dict):
        self.config = MeridianAdsState(**config)

    # ------------------------------------------------------------------
    # primitives
    # ------------------------------------------------------------------
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _today(self) -> date:
        return _local_date(self._now())

    def _segment(self, segment_id: str, version: int) -> Optional[ReceivedAudienceSegmentVersion]:
        return self.config.audience_segments.get(_seg_key(segment_id, version))

    def _order(self, media_order_id: str, version: int) -> Optional[ReceivedMediaOrderVersion]:
        return self.config.media_orders.get(_order_key(media_order_id, version))

    def _segment_versions(self, segment_id: str) -> List[ReceivedAudienceSegmentVersion]:
        rows = [
            seg
            for seg in self.config.audience_segments.values()
            if seg.segment_id == segment_id
        ]
        return sorted(rows, key=lambda seg: seg.segment_version)

    def _order_versions(self, media_order_id: str) -> List[ReceivedMediaOrderVersion]:
        rows = [
            order
            for order in self.config.media_orders.values()
            if order.media_order_id == media_order_id
        ]
        return sorted(rows, key=lambda order: order.media_order_version)

    def _current_segment(self, segment_id: str) -> Optional[ReceivedAudienceSegmentVersion]:
        versions = self._segment_versions(segment_id)
        return versions[-1] if versions else None

    def _current_order(self, media_order_id: str) -> Optional[ReceivedMediaOrderVersion]:
        versions = self._order_versions(media_order_id)
        return versions[-1] if versions else None

    def _current_day_map(self, media_order_id: str, version: int) -> Dict[str, DeliveryDayRecord]:
        latest: Dict[str, DeliveryDayRecord] = {}
        for rec in self.config.delivery_days.values():
            if rec.media_order_id != media_order_id or rec.media_order_version != version:
                continue
            held = latest.get(rec.service_date)
            if held is None or rec.revision > held.revision:
                latest[rec.service_date] = rec
        return latest

    def _current_days(self, media_order_id: str, version: int) -> List[DeliveryDayRecord]:
        latest = self._current_day_map(media_order_id, version)
        return [latest[key] for key in sorted(latest)]

    def _spend_total(
        self, media_order_id: str, version: int, exclude_key: Optional[str] = None
    ) -> Decimal:
        total = Decimal("0")
        for rec in self._current_days(media_order_id, version):
            if exclude_key is not None and rec.record_key == exclude_key:
                continue
            for item in rec.channels:
                total += _dec(item.spend)
        return total

    def _budget_exhausted(self, order: ReceivedMediaOrderVersion) -> bool:
        return self._spend_total(order.media_order_id, order.media_order_version) >= _dec(
            order.total_budget
        )

    def _period_totals(
        self, media_order_id: str, version: int, start: date, end: date
    ) -> tuple:
        impressions = 0
        clicks = 0
        leads = 0
        spend = Decimal("0")
        for rec in self._current_days(media_order_id, version):
            service = _parse_date(rec.service_date, "service_date")
            if not (start <= service <= end):
                continue
            for item in rec.channels:
                impressions += item.impressions
                clicks += item.clicks
                leads += item.leads
                spend += _dec(item.spend)
        return impressions, clicks, spend, leads

    def _lead_count_in_period(
        self, media_order_id: str, version: int, start: date, end: date
    ) -> int:
        count = 0
        for lead in self.config.leads.values():
            if lead.media_order_id != media_order_id:
                continue
            if lead.media_order_version != version:
                continue
            if lead.record_state == "VOID":
                continue
            captured = _local_date(_parse_instant(lead.captured_at, "captured_at"))
            if start <= captured <= end:
                count += 1
        return count

    def _paginate(self, items: List[dict], limit: int, offset: int) -> dict:
        lim = _as_int(limit, "limit", 0)
        off = _as_int(offset, "offset", 0)
        return {"items": items[off : off + lim], "total": len(items)}

    # ------------------------------------------------------------------
    # serializers
    # ------------------------------------------------------------------
    def _segment_wire(self, seg: ReceivedAudienceSegmentVersion) -> dict:
        return {
            "segment_id": seg.segment_id,
            "segment_version": seg.segment_version,
            "predecessor_version": seg.predecessor_version,
            "client_id": seg.client_id,
            "segment_name": seg.segment_name,
            "region": seg.region,
            "included_account_count": seg.included_account_count,
            "consent_basis": seg.consent_basis,
            "suppression_list_id": seg.suppression_list_id,
            "effective_start": seg.effective_start,
            "effective_end": seg.effective_end,
            "status": seg.status,
            "exported_at": seg.exported_at,
        }

    def _order_wire(self, order: ReceivedMediaOrderVersion) -> dict:
        return {
            "media_order_id": order.media_order_id,
            "media_order_version": order.media_order_version,
            "predecessor_version": order.predecessor_version,
            "campaign_id": order.campaign_id,
            "plan_id": order.plan_id,
            "plan_version": order.plan_version,
            "client_id": order.client_id,
            "segment_id": order.segment_id,
            "segment_version": order.segment_version,
            "creative_package_id": order.creative_package_id,
            "creative_package_version": order.creative_package_version,
            "flight_start": order.flight_start,
            "flight_end": order.flight_end,
            "currency": order.currency,
            "total_budget": order.total_budget,
            "lines": [
                {
                    "channel": line.channel,
                    "budget": line.budget,
                    "daily_cap": line.daily_cap,
                }
                for line in order.lines
            ],
            "asset_manifest": [
                {
                    "asset_id": asset.asset_id,
                    "asset_type": asset.asset_type,
                    "file_name": asset.file_name,
                    "asset_url": asset.asset_url,
                }
                for asset in order.asset_manifest
            ],
            "status": order.status,
            "submitted_at": order.submitted_at,
        }

    def _day_view(self, rec: DeliveryDayRecord, is_current: bool) -> dict:
        return {
            "media_order_id": rec.media_order_id,
            "media_order_version": rec.media_order_version,
            "service_date": rec.service_date,
            "revision": rec.revision,
            "predecessor_revision": rec.predecessor_revision,
            "is_current": is_current,
            "channels": [
                {
                    "channel": item.channel,
                    "impressions": item.impressions,
                    "clicks": item.clicks,
                    "spend": item.spend,
                    "leads": item.leads,
                }
                for item in rec.channels
            ],
        }

    def _report_wire(self, rep: DeliveryReportVersion) -> dict:
        return {
            "report_id": rep.report_id,
            "report_version": rep.report_version,
            "predecessor_version": rep.predecessor_version,
            "campaign_id": rep.campaign_id,
            "media_order_id": rep.media_order_id,
            "media_order_version": rep.media_order_version,
            "period_start": rep.period_start,
            "period_end": rep.period_end,
            "currency": rep.currency,
            "impressions": rep.impressions,
            "clicks": rep.clicks,
            "spend": rep.spend,
            "leads": rep.leads,
            "status": rep.status,
            "generated_at": rep.generated_at,
        }

    def _lead_wire(self, lead: LeadRecord) -> dict:
        return {
            "lead_id": lead.lead_id,
            "campaign_id": lead.campaign_id,
            "media_order_id": lead.media_order_id,
            "media_order_version": lead.media_order_version,
            "segment_id": lead.segment_id,
            "segment_version": lead.segment_version,
            "lead_source": lead.lead_source,
            "company_name": lead.company_name,
            "contact_name": lead.contact_name,
            "job_title": lead.job_title,
            "email": lead.email,
            "region": lead.region,
            "consent_basis": lead.consent_basis,
            "captured_at": lead.captured_at,
            "status": lead.status,
        }

    def _lead_local_view(self, lead: LeadRecord) -> dict:
        view = self._lead_wire(lead)
        view["record_state"] = lead.record_state
        view["void_reason"] = lead.void_reason
        return view

    def _lead_rows(self, lead_id: str) -> List[LeadRecord]:
        rows = [lead for lead in self.config.leads.values() if lead.lead_id == lead_id]
        return sorted(rows, key=lambda lead: _keynum(lead.record_key))

    def _live_lead(self, lead_id: str) -> Optional[LeadRecord]:
        for lead in self._lead_rows(lead_id):
            if lead.record_state != "VOID":
                return lead
        return None

    # ------------------------------------------------------------------
    # activation gate and serving derivation
    # ------------------------------------------------------------------
    def _gate(self, media_order_id: str, media_order_version: int) -> tuple:
        reasons: List[str] = []
        order = self._order(media_order_id, media_order_version)
        if order is None:
            return ["ORDER_NOT_FOUND"], None, None

        account = self.config.serving_account
        current_order = self._current_order(media_order_id)
        if current_order is not None and current_order.status in ("ENDED", "WITHDRAWN"):
            reasons.append("ORDER_TERMINAL")
        if current_order is None or current_order.media_order_version != media_order_version:
            reasons.append("ORDER_NOT_CURRENT")
        if order.status != "ACTIVE":
            reasons.append("ORDER_NOT_ACTIVE")
        if order.client_id != account.client_id:
            reasons.append("ORDER_CLIENT_MISMATCH")
        if order.campaign_id != account.campaign_id:
            reasons.append("ORDER_CAMPAIGN_MISMATCH")

        today = self._today()
        flight_start = _parse_date(order.flight_start, "flight_start")
        flight_end = _parse_date(order.flight_end, "flight_end")

        segment = self._segment(order.segment_id, order.segment_version)
        if segment is None:
            reasons.append("SEGMENT_VERSION_NOT_RECEIVED")
        else:
            if segment.status != "ACTIVE":
                reasons.append("SEGMENT_VERSION_NOT_ACTIVE")
            if segment.client_id != account.client_id:
                reasons.append("SEGMENT_CLIENT_MISMATCH")

        current_segment = self._current_segment(order.segment_id)
        if current_segment is None:
            if "SEGMENT_VERSION_NOT_RECEIVED" not in reasons:
                reasons.append("SEGMENT_VERSION_NOT_RECEIVED")
        else:
            if current_segment.status != "ACTIVE":
                reasons.append("SEGMENT_CURRENT_NOT_ACTIVE")
            if current_segment.client_id != account.client_id:
                reasons.append("SEGMENT_CLIENT_MISMATCH")
            relevant = flight_start if today < flight_start else today
            window_start = _parse_date(current_segment.effective_start, "effective_start")
            window_end = _parse_date(current_segment.effective_end, "effective_end")
            if not (window_start <= relevant <= window_end):
                reasons.append("SEGMENT_CURRENT_WINDOW")

        if flight_start > flight_end:
            reasons.append("FLIGHT_INVALID")
        if segment is not None:
            window_start = _parse_date(segment.effective_start, "effective_start")
            window_end = _parse_date(segment.effective_end, "effective_end")
            if not (window_start <= flight_start and flight_end <= window_end):
                reasons.append("FLIGHT_OUTSIDE_SEGMENT")
        if today > flight_end:
            reasons.append("FLIGHT_ENDED")

        if not order.asset_manifest:
            reasons.append("MANIFEST_EMPTY")
        else:
            blank = any(
                not asset.asset_id.strip()
                or not asset.file_name.strip()
                or not asset.asset_url.strip()
                for asset in order.asset_manifest
            )
            if blank:
                reasons.append("MANIFEST_INVALID")
            else:
                present = [asset.asset_type for asset in order.asset_manifest]
                for line in order.lines:
                    if CHANNEL_ASSET_TYPE[line.channel] not in present:
                        reasons.append("CHANNEL_ASSET_MISSING")
                        break

        channels = [line.channel for line in order.lines]
        if (
            not order.lines
            or len(set(channels)) != len(channels)
            or any(line.daily_cap <= 0 for line in order.lines)
            or order.currency != account.currency
        ):
            reasons.append("LINES_INVALID")
        line_total = sum((_dec(line.budget) for line in order.lines), Decimal("0"))
        if line_total != _dec(order.total_budget):
            reasons.append("LINES_BUDGET_MISMATCH")

        ordered: List[str] = []
        for reason in reasons:
            if reason not in ordered:
                ordered.append(reason)
        return (
            ordered,
            None if current_segment is None else current_segment.segment_version,
            None if current_segment is None else current_segment.status,
        )

    def _serving_extras(self, order: ReceivedMediaOrderVersion) -> dict:
        rec = self.config.serving_records.get(
            _order_key(order.media_order_id, order.media_order_version)
        )
        return {
            "local_suspension_reason": None if rec is None else rec.local_suspension_reason,
            "suspended_at": None if rec is None else rec.suspended_at,
            "superseded_at": None if rec is None else rec.superseded_at,
        }

    def _serving_view(self, order: ReceivedMediaOrderVersion) -> tuple:
        rec = self.config.serving_records.get(
            _order_key(order.media_order_id, order.media_order_version)
        )
        if rec is None:
            return None, [], None

        today = self._today()
        flight_start = _parse_date(order.flight_start, "flight_start")
        flight_end = _parse_date(order.flight_end, "flight_end")
        if rec.superseded_at is not None:
            return "SUPERSEDED", ["ORDER_SUPERSEDED"], rec.activated_at
        if order.status in ("ENDED", "WITHDRAWN"):
            code = "ORDER_ENDED" if order.status == "ENDED" else "ORDER_WITHDRAWN"
            return "ENDED", [code], rec.activated_at
        if self._budget_exhausted(order):
            return "ENDED", ["BUDGET_EXHAUSTED"], rec.activated_at
        if today > flight_end:
            return "ENDED", ["FLIGHT_ENDED"], rec.activated_at
        if order.status == "PAUSED":
            return "BLOCKED", ["ORDER_PAUSED"], rec.activated_at
        current_segment = self._current_segment(order.segment_id)
        if current_segment is None or current_segment.status != "ACTIVE":
            return "BLOCKED", ["SEGMENT_CURRENT_NOT_ACTIVE"], rec.activated_at
        relevant = flight_start if today < flight_start else today
        window_start = _parse_date(current_segment.effective_start, "effective_start")
        window_end = _parse_date(current_segment.effective_end, "effective_end")
        if not (window_start <= relevant <= window_end):
            return "BLOCKED", ["SEGMENT_CURRENT_WINDOW"], rec.activated_at
        if rec.local_suspension_reason is not None:
            return "PAUSED", [], rec.activated_at
        if today < flight_start:
            return "SCHEDULED", [], rec.activated_at
        return "SERVING", [], rec.activated_at

    def _check_service_date(
        self, order: ReceivedMediaOrderVersion, rec: ServingRecord, service: date
    ) -> None:
        account = self.config.serving_account
        flight_start = _parse_date(order.flight_start, "flight_start")
        flight_end = _parse_date(order.flight_end, "flight_end")
        if not (flight_start <= service <= flight_end):
            raise _Refusal(
                "SERVICE_DATE_OUTSIDE_FLIGHT",
                "service_date %s must lie inside the media order flight %s..%s."
                % (service.isoformat(), order.flight_start, order.flight_end),
                "service_date",
            )
        segment = self._segment(order.segment_id, order.segment_version)
        if segment is None:
            raise _Refusal(
                "SEGMENT_VERSION_NOT_RECEIVED",
                "Audience segment %s v%d named by media order %s v%d has not been received."
                % (
                    order.segment_id,
                    order.segment_version,
                    order.media_order_id,
                    order.media_order_version,
                ),
                "service_date",
            )
        window_start = _parse_date(segment.effective_start, "effective_start")
        window_end = _parse_date(segment.effective_end, "effective_end")
        if not (window_start <= service <= window_end):
            raise _Refusal(
                "SERVICE_DATE_OUTSIDE_SEGMENT",
                "service_date %s must lie inside the audience segment window %s..%s."
                % (service.isoformat(), segment.effective_start, segment.effective_end),
                "service_date",
            )
        activated_on = _local_date(_parse_instant(rec.activated_at, "activated_at"))
        if service < activated_on:
            raise _Refusal(
                "SERVICE_DATE_BEFORE_ACTIVATION",
                "service_date %s is before the activation date %s; activate first."
                % (service.isoformat(), activated_on.isoformat()),
                "service_date",
            )
        if rec.superseded_at is not None:
            superseded_on = _local_date(_parse_instant(rec.superseded_at, "superseded_at"))
            if service > superseded_on:
                raise _Refusal(
                    "SERVICE_DATE_AFTER_SUPERSESSION",
                    "Media order %s v%d was superseded on %s; service_date %s is after that date."
                    % (
                        order.media_order_id,
                        order.media_order_version,
                        superseded_on.isoformat(),
                        service.isoformat(),
                    ),
                    "service_date",
                )
        today = self._today()
        if service > today:
            raise _Refusal(
                "SERVICE_DATE_IN_FUTURE",
                "service_date %s is after today %s in %s."
                % (service.isoformat(), today.isoformat(), account.time_zone),
                "service_date",
            )
        current_segment = self._current_segment(order.segment_id)
        if current_segment is None or current_segment.status != "ACTIVE":
            raise _Refusal(
                "SEGMENT_CURRENT_NOT_ACTIVE",
                "The current audience segment version for %s is not ACTIVE." % order.segment_id,
                "service_date",
            )
        current_start = _parse_date(current_segment.effective_start, "effective_start")
        current_end = _parse_date(current_segment.effective_end, "effective_end")
        if not (current_start <= service <= current_end):
            raise _Refusal(
                "SEGMENT_CURRENT_WINDOW",
                "Current audience segment version %s v%d does not cover service_date %s."
                % (order.segment_id, current_segment.segment_version, service.isoformat()),
                "service_date",
            )

    def _validate_metrics(
        self, order: ReceivedMediaOrderVersion, channels
    ) -> List[DeliveryChannelMetric]:
        if not isinstance(channels, list) or not channels:
            raise _Refusal(
                "INVALID_ARGUMENT",
                "channels must be a non-empty list holding exactly one object per order line.",
                "channels",
            )
        lines = {line.channel: line for line in order.lines}
        found: Dict[str, tuple] = {}
        for item in channels:
            if not isinstance(item, dict):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "Each channels entry must be an object with channel, impressions, clicks, spend and leads.",
                    "channels",
                )
            channel = _as_str(item.get("channel"), "channels.channel")
            if channel in found:
                raise _Refusal(
                    "INVALID_ARGUMENT", "Channel %s appears more than once." % channel, "channels"
                )
            if channel not in lines:
                raise _Refusal(
                    "CHANNEL_NOT_IN_ORDER",
                    "Channel %s is not a line of media order %s v%d."
                    % (channel, order.media_order_id, order.media_order_version),
                    "channels",
                )
            impressions = _as_int(item.get("impressions"), "channels.%s.impressions" % channel, 0)
            clicks = _as_int(item.get("clicks"), "channels.%s.clicks" % channel, 0)
            leads = _as_int(item.get("leads"), "channels.%s.leads" % channel, 0)
            spend = _as_amount(item.get("spend"), "channels.%s.spend" % channel, Decimal("0"))
            if clicks > impressions:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "clicks (%d) must not exceed impressions (%d) for channel %s."
                    % (clicks, impressions, channel),
                    "clicks",
                )
            if leads > clicks:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "leads (%d) must not exceed clicks (%d) for channel %s."
                    % (leads, clicks, channel),
                    "leads",
                )
            found[channel] = (impressions, clicks, leads, spend)
        missing = [line.channel for line in order.lines if line.channel not in found]
        if missing:
            raise _Refusal(
                "CHANNELS_INCOMPLETE",
                "channels must hold one entry for every order line; missing %s."
                % ", ".join(missing),
                "channels",
            )
        metrics: List[DeliveryChannelMetric] = []
        for line in order.lines:
            impressions, clicks, leads, spend = found[line.channel]
            metrics.append(
                DeliveryChannelMetric(
                    channel=line.channel,
                    impressions=impressions,
                    clicks=clicks,
                    spend=float(spend),
                    leads=leads,
                )
            )
        return metrics

    def _check_caps(
        self,
        order: ReceivedMediaOrderVersion,
        metrics: List[DeliveryChannelMetric],
        exclude_key: Optional[str] = None,
    ) -> None:
        lines = {line.channel: line for line in order.lines}
        for item in metrics:
            cap = _dec(lines[item.channel].daily_cap)
            if _dec(item.spend) > cap:
                raise _Refusal(
                    "DAILY_CAP_EXCEEDED",
                    "Channel %s spend %s exceeds its daily cap %s."
                    % (item.channel, _dec(item.spend).quantize(CENT), cap),
                    "spend",
                )
        spent = self._spend_total(
            order.media_order_id, order.media_order_version, exclude_key=exclude_key
        )
        day_total = sum((_dec(item.spend) for item in metrics), Decimal("0"))
        budget = _dec(order.total_budget)
        if spent + day_total > budget:
            raise _Refusal(
                "BUDGET_EXCEEDED",
                "Cumulative spend %s would exceed the total budget %s for media order %s v%d."
                % (
                    (spent + day_total).quantize(CENT),
                    budget.quantize(CENT),
                    order.media_order_id,
                    order.media_order_version,
                ),
                "spend",
            )

    def _parse_lines(self, raw) -> List[OrderLine]:
        if not isinstance(raw, list) or not raw:
            raise _Refusal(
                "INVALID_ARGUMENT",
                "lines must be a non-empty list of line objects with channel, budget and daily_cap.",
                "lines",
            )
        parsed: List[OrderLine] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "lines[%d] must be an object with channel, budget and daily_cap." % index,
                    "lines",
                )
            channel = _as_str(item.get("channel"), "lines[%d].channel" % index)
            if channel not in CHANNELS:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "lines[%d].channel must be one of %s." % (index, ", ".join(CHANNELS)),
                    "lines",
                )
            budget = _as_amount(item.get("budget"), "lines[%d].budget" % index, Decimal("0"))
            cap = _as_amount(item.get("daily_cap"), "lines[%d].daily_cap" % index, Decimal("0"))
            parsed.append(
                OrderLine(channel=channel, budget=float(budget), daily_cap=float(cap))
            )
        return parsed

    def _parse_manifest(self, raw) -> List[ManifestAsset]:
        if not isinstance(raw, list):
            raise _Refusal(
                "INVALID_ARGUMENT",
                "asset_manifest must be a list of asset objects; an empty list is stored but cannot activate.",
                "asset_manifest",
            )
        parsed: List[ManifestAsset] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "asset_manifest[%d] must be an object with asset_id, asset_type, file_name and asset_url."
                    % index,
                    "asset_manifest",
                )
            for key in ("asset_id", "asset_type", "file_name", "asset_url"):
                if not isinstance(item.get(key), str):
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "asset_manifest[%d].%s must be a string." % (index, key),
                        "asset_manifest",
                    )
            if item["asset_type"] not in ASSET_TYPES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "asset_manifest[%d].asset_type must be one of %s."
                    % (index, ", ".join(ASSET_TYPES)),
                    "asset_manifest",
                )
            parsed.append(
                ManifestAsset(
                    asset_id=item["asset_id"],
                    asset_type=item["asset_type"],
                    file_name=item["file_name"],
                    asset_url=item["asset_url"],
                )
            )
        return parsed

    # ------------------------------------------------------------------
    # imports
    # ------------------------------------------------------------------
    @tool
    def import_audience_segment(
        self,
        segment_id: str,
        segment_version: int,
        predecessor_version: Optional[int],
        client_id: str,
        segment_name: str,
        region: Literal["US-NE"],
        included_account_count: int,
        consent_basis: Literal["LEGITIMATE_INTEREST_B2B", "CONSENT", "CONTRACT"],
        suppression_list_id: str,
        effective_start: DateStr,
        effective_end: DateStr,
        status: Literal["ACTIVE", "PAUSED", "EXPIRED", "WITHDRAWN"],
        exported_at: DateTimeStr,
    ) -> dict:
        """Receive one Cobalt Ledger audience-segment version as an immutable custody copy.

        Stores every wire value verbatim; the highest received version of a segment becomes
        current and gates activation and lead eligibility. A client_id other than CBL-0142 is
        stored and readable but never usable by this account. Importing never activates,
        pauses or rewrites a media order.

        Args:
            segment_id: Stable audience-segment identifier from the wire.
            segment_version: Positive integer version; the highest version is current.
            predecessor_version: Prior version; null only for version 1, otherwise
                segment_version - 1.
            client_id: Client identifier echoed from the wire; CBL-0142 is required for use.
            segment_name: Audience name echoed from the wire.
            region: Region echoed from the wire; US-NE is the catalog value.
            included_account_count: Non-negative included account count.
            consent_basis: LEGITIMATE_INTEREST_B2B, CONSENT or CONTRACT.
            suppression_list_id: Suppression-list identifier echoed from the wire.
            effective_start: Inclusive America/New_York start date, YYYY-MM-DD.
            effective_end: Inclusive America/New_York end date, YYYY-MM-DD.
            status: ACTIVE, PAUSED, EXPIRED or WITHDRAWN.
            exported_at: Timezone-aware ISO 8601 export instant.

        Returns:
            Receipt with segment_id, segment_version, status and is_current; an error envelope
            with code DUPLICATE_IMPORT when that (segment_id, segment_version) is already held.
        """
        try:
            sid = _as_str(segment_id, "segment_id")
            version = _as_int(segment_version, "segment_version", 1)
            if version == 1:
                if predecessor_version is not None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "predecessor_version must be null for segment_version 1.",
                        "predecessor_version",
                    )
                predecessor = None
            else:
                predecessor = _as_int(predecessor_version, "predecessor_version", 1)
                if predecessor != version - 1:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "predecessor_version must equal %d for segment_version %d."
                        % (version - 1, version),
                        "predecessor_version",
                    )
            client = _as_str(client_id, "client_id")
            name = _as_str(segment_name, "segment_name", allow_empty=True)
            if region not in REGIONS:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "region must be one of %s." % ", ".join(REGIONS),
                    "region",
                )
            included = _as_int(included_account_count, "included_account_count", 0)
            if consent_basis not in CONSENT_BASES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "consent_basis must be one of %s." % ", ".join(CONSENT_BASES),
                    "consent_basis",
                )
            suppression = _as_str(suppression_list_id, "suppression_list_id", allow_empty=True)
            start = _parse_date(effective_start, "effective_start")
            end = _parse_date(effective_end, "effective_end")
            if start > end:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "effective_start %s must not be after effective_end %s."
                    % (start.isoformat(), end.isoformat()),
                    "effective_start",
                )
            if status not in ("ACTIVE", "PAUSED", "EXPIRED", "WITHDRAWN"):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "status must be ACTIVE, PAUSED, EXPIRED or WITHDRAWN.",
                    "status",
                )
            _parse_instant(exported_at, "exported_at")

            key = _seg_key(sid, version)
            if key in self.config.audience_segments:
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    "Audience segment %s v%d has already been received; a sent version is immutable."
                    % (sid, version),
                    "segment_version",
                )

            record = ReceivedAudienceSegmentVersion(
                record_key=key,
                segment_id=sid,
                segment_version=version,
                predecessor_version=predecessor,
                client_id=client,
                segment_name=name,
                region=region,
                included_account_count=included,
                consent_basis=consent_basis,
                suppression_list_id=suppression,
                effective_start=start.isoformat(),
                effective_end=end.isoformat(),
                status=status,
                exported_at=exported_at,
            )
            self.config.audience_segments[key] = record
            current = self._current_segment(sid)
            return {
                "segment_id": record.segment_id,
                "segment_version": record.segment_version,
                "status": record.status,
                "is_current": current is not None
                and current.segment_version == record.segment_version,
            }
        except _Refusal as exc:
            return exc.payload
        except ValidationError as exc:
            return {
                "error": {
                    "code": "INVALID_ARGUMENT",
                    "message": "Audience segment wire could not be stored: %s" % exc.errors()[0]["msg"],
                }
            }

    @tool
    def import_media_order(
        self,
        media_order_id: str,
        media_order_version: int,
        predecessor_version: Optional[int],
        campaign_id: str,
        plan_id: str,
        plan_version: int,
        client_id: str,
        segment_id: str,
        segment_version: int,
        creative_package_id: str,
        creative_package_version: int,
        flight_start: DateStr,
        flight_end: DateStr,
        currency: str,
        total_budget: float,
        lines: list,
        asset_manifest: list,
        status: Literal["ACTIVE", "PAUSED", "ENDED", "WITHDRAWN"],
        submitted_at: DateTimeStr,
    ) -> dict:
        """Receive one Lantern Studio media-order version as immutable custody evidence.

        The highest received version becomes current and immediately supersedes serving of
        older versions without auto-activating the new one. Structural problems that the
        activation gate reports (budget/line mismatch, empty manifest, incoherent flight) are
        stored as received. An ENDED or WITHDRAWN lineage refuses any later version.

        Args:
            media_order_id: Stable media-order identifier from the wire.
            media_order_version: Positive integer version; the highest version is current.
            predecessor_version: Prior version; null only for version 1, otherwise
                media_order_version - 1.
            campaign_id: Campaign identifier echoed from the wire (CL-2026-Q4 for this account).
            plan_id: Plan identifier echoed from the wire.
            plan_version: Plan version echoed from the wire.
            client_id: Client identifier echoed from the wire (CBL-0142 for activation).
            segment_id: Exact audience-segment identifier the order authorizes against.
            segment_version: Exact audience-segment version the order authorizes against.
            creative_package_id: Creative-package identifier echoed from the wire.
            creative_package_version: Creative-package version echoed from the wire.
            flight_start: Inclusive flight start date, YYYY-MM-DD in America/New_York.
            flight_end: Inclusive flight end date, YYYY-MM-DD in America/New_York.
            currency: Currency echoed from the wire (USD).
            total_budget: Two-decimal USD total budget.
            lines: List of objects with channel (PAID_SEARCH or PAID_SOCIAL), budget and
                daily_cap.
            asset_manifest: List of objects with asset_id, asset_type
                (PAID_SOCIAL_IMAGE or PAID_SEARCH_RESPONSIVE), file_name and asset_url.
            status: ACTIVE, PAUSED, ENDED or WITHDRAWN.
            submitted_at: Timezone-aware ISO 8601 submission instant.

        Returns:
            Receipt with media_order_id, media_order_version, status and is_current; an error
            envelope with code DUPLICATE_IMPORT or ORDER_TERMINAL when the import is refused.
        """
        try:
            oid = _as_str(media_order_id, "media_order_id")
            version = _as_int(media_order_version, "media_order_version", 1)
            if version == 1:
                if predecessor_version is not None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "predecessor_version must be null for media_order_version 1.",
                        "predecessor_version",
                    )
                predecessor = None
            else:
                predecessor = _as_int(predecessor_version, "predecessor_version", 1)
                if predecessor != version - 1:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "predecessor_version must equal %d for media_order_version %d."
                        % (version - 1, version),
                        "predecessor_version",
                    )
            campaign = _as_str(campaign_id, "campaign_id")
            plan = _as_str(plan_id, "plan_id")
            plan_ver = _as_int(plan_version, "plan_version", 1)
            client = _as_str(client_id, "client_id")
            sid = _as_str(segment_id, "segment_id")
            seg_ver = _as_int(segment_version, "segment_version", 1)
            package = _as_str(creative_package_id, "creative_package_id")
            package_ver = _as_int(creative_package_version, "creative_package_version", 1)
            start = _parse_date(flight_start, "flight_start")
            end = _parse_date(flight_end, "flight_end")
            currency_value = _as_str(currency, "currency")
            budget = _as_amount(total_budget, "total_budget", Decimal("0"))
            parsed_lines = self._parse_lines(lines)
            manifest = self._parse_manifest(asset_manifest)
            if status not in ("ACTIVE", "PAUSED", "ENDED", "WITHDRAWN"):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "status must be ACTIVE, PAUSED, ENDED or WITHDRAWN.",
                    "status",
                )
            _parse_instant(submitted_at, "submitted_at")

            key = _order_key(oid, version)
            if key in self.config.media_orders:
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    "Media order %s v%d has already been received; a sent version is immutable."
                    % (oid, version),
                    "media_order_version",
                )
            current_order = self._current_order(oid)
            if current_order is not None and current_order.status in ("ENDED", "WITHDRAWN"):
                raise _Refusal(
                    "ORDER_TERMINAL",
                    "Media order %s v%d is %s; that lineage is terminal and accepts no new versions."
                    % (oid, current_order.media_order_version, current_order.status),
                    "media_order_id",
                )

            record = ReceivedMediaOrderVersion(
                record_key=key,
                media_order_id=oid,
                media_order_version=version,
                predecessor_version=predecessor,
                campaign_id=campaign,
                plan_id=plan,
                plan_version=plan_ver,
                client_id=client,
                segment_id=sid,
                segment_version=seg_ver,
                creative_package_id=package,
                creative_package_version=package_ver,
                flight_start=start.isoformat(),
                flight_end=end.isoformat(),
                currency=currency_value,
                total_budget=float(budget),
                lines=parsed_lines,
                asset_manifest=manifest,
                status=status,
                submitted_at=submitted_at,
            )
            self.config.media_orders[key] = record
            for serving in self.config.serving_records.values():
                if serving.media_order_id != oid:
                    continue
                if serving.media_order_version >= version:
                    continue
                if serving.superseded_at is None:
                    self.config.serving_records[serving.record_key] = serving.model_copy(
                        update={"superseded_at": self.config.current_time}
                    )
            current_order = self._current_order(oid)
            return {
                "media_order_id": record.media_order_id,
                "media_order_version": record.media_order_version,
                "status": record.status,
                "is_current": current_order is not None
                and current_order.media_order_version == record.media_order_version,
            }
        except _Refusal as exc:
            return exc.payload
        except ValidationError as exc:
            return {
                "error": {
                    "code": "INVALID_ARGUMENT",
                    "message": "Media order wire could not be stored: %s" % exc.errors()[0]["msg"],
                }
            }

    # ------------------------------------------------------------------
    # reads
    # ------------------------------------------------------------------
    @tool
    def list_audience_segments(
        self,
        segment_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received audience-segment versions, newest version first, with currentness.

        Each item reproduces every received wire field and adds is_current, true only for the
        highest received version of that segment_id. Date-times keep their instant and may read
        back with an equivalent offset. This read never mutates state.

        Args:
            segment_id: Optional exact segment identifier filter; omit to include all segments.
            limit: Maximum rows to return; default 50.
            offset: Rows to skip; default 0.

        Returns:
            Object with items (received versions with wire fields plus is_current) and total,
            the number of matching records before paging.
        """
        try:
            if segment_id is not None:
                wanted = _as_str(segment_id, "segment_id")
            else:
                wanted = None
            rows: List[dict] = []
            for seg in sorted(
                self.config.audience_segments.values(),
                key=lambda seg: (seg.segment_id, -seg.segment_version),
            ):
                if wanted is not None and seg.segment_id != wanted:
                    continue
                item = self._segment_wire(seg)
                current = self._current_segment(seg.segment_id)
                item["is_current"] = (
                    current is not None and current.segment_version == seg.segment_version
                )
                rows.append(item)
            return self._paginate(rows, limit, offset)
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_media_orders(
        self,
        media_order_id: Optional[str] = None,
        media_order_version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received media-order versions with currentness, received status and serving state.

        Each item reproduces every received wire field, including lines and asset_manifest, and
        adds is_current plus the computed serving_state (SCHEDULED, SERVING, PAUSED, BLOCKED,
        ENDED, SUPERSEDED or null when never activated), blocking_reasons, activated_at and the
        local serving audit fields local_suspension_reason, suspended_at and superseded_at (null
        when the version has no serving record). The status field stays the received order
        status. This read never mutates state.

        Args:
            media_order_id: Optional exact media-order identifier filter.
            media_order_version: Optional exact version filter within the selected order.
            limit: Maximum rows to return; default 50.
            offset: Rows to skip; default 0.

        Returns:
            Object with items (received wire versions plus is_current, serving_state,
            blocking_reasons, activated_at, local_suspension_reason, suspended_at and
            superseded_at) and total, the number of matching records before paging.
        """
        try:
            wanted = None if media_order_id is None else _as_str(media_order_id, "media_order_id")
            wanted_version = (
                None
                if media_order_version is None
                else _as_int(media_order_version, "media_order_version", 1)
            )
            rows: List[dict] = []
            for order in sorted(
                self.config.media_orders.values(),
                key=lambda order: (order.media_order_id, -order.media_order_version),
            ):
                if wanted is not None and order.media_order_id != wanted:
                    continue
                if wanted_version is not None and order.media_order_version != wanted_version:
                    continue
                item = self._order_wire(order)
                current = self._current_order(order.media_order_id)
                item["is_current"] = (
                    current is not None
                    and current.media_order_version == order.media_order_version
                )
                state, reasons, activated_at = self._serving_view(order)
                item["serving_state"] = state
                item["blocking_reasons"] = reasons
                item["activated_at"] = activated_at
                item.update(self._serving_extras(order))
                rows.append(item)
            return self._paginate(rows, limit, offset)
        except _Refusal as exc:
            return exc.payload

    @tool
    def preflight_activation(self, media_order_id: str, media_order_version: int) -> dict:
        """Evaluate the activation gate for one received order version without writing state.

        Reports every blocker: ORDER_NOT_FOUND, ORDER_NOT_CURRENT, ORDER_NOT_ACTIVE,
        ORDER_TERMINAL, ORDER_CLIENT_MISMATCH, ORDER_CAMPAIGN_MISMATCH,
        SEGMENT_VERSION_NOT_RECEIVED, SEGMENT_VERSION_NOT_ACTIVE, SEGMENT_CURRENT_NOT_ACTIVE,
        SEGMENT_CLIENT_MISMATCH, SEGMENT_CURRENT_WINDOW, FLIGHT_INVALID,
        FLIGHT_OUTSIDE_SEGMENT, FLIGHT_ENDED, MANIFEST_EMPTY, MANIFEST_INVALID,
        CHANNEL_ASSET_MISSING, LINES_INVALID or LINES_BUDGET_MISMATCH. Never reserves or writes.

        Args:
            media_order_id: Media-order identifier to evaluate.
            media_order_version: Exact received version to evaluate.

        Returns:
            Object with eligible, the reasons list (empty when eligible),
            current_segment_version and current_segment_status for the highest received
            segment version of the order's segment.
        """
        try:
            oid = _as_str(media_order_id, "media_order_id")
            version = _as_int(media_order_version, "media_order_version", 1)
            reasons, seg_version, seg_status = self._gate(oid, version)
            return {
                "media_order_id": oid,
                "media_order_version": version,
                "eligible": not reasons,
                "reasons": reasons,
                "current_segment_version": seg_version,
                "current_segment_status": seg_status,
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_delivery_days(
        self,
        media_order_id: Optional[str] = None,
        media_order_version: Optional[int] = None,
        service_date: Optional[DateStr] = None,
        include_superseded: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List delivery-day revisions with per-channel metrics and currentness.

        Only current revisions are returned unless include_superseded is true, in which case
        earlier revisions are also returned with is_current false. This read never mutates
        state.

        Args:
            media_order_id: Optional exact media-order identifier filter.
            media_order_version: Optional exact version filter.
            service_date: Optional exact America/New_York service date filter, YYYY-MM-DD.
            include_superseded: Include earlier revisions when true; default false.
            limit: Maximum rows to return; default 50.
            offset: Rows to skip; default 0.

        Returns:
            Object with items (media_order_id, media_order_version, service_date, revision,
            predecessor_revision, is_current, channels) and total, the matching record count.
        """
        try:
            wanted = None if media_order_id is None else _as_str(media_order_id, "media_order_id")
            wanted_version = (
                None
                if media_order_version is None
                else _as_int(media_order_version, "media_order_version", 1)
            )
            wanted_date = (
                None
                if service_date is None
                else _parse_date(service_date, "service_date").isoformat()
            )
            include_all = _as_bool(include_superseded, "include_superseded")
            latest: Dict[tuple, str] = {}
            for rec in self.config.delivery_days.values():
                base = (rec.media_order_id, rec.media_order_version, rec.service_date)
                held = latest.get(base)
                if held is None:
                    latest[base] = rec.record_key
                    continue
                if rec.revision > self.config.delivery_days[held].revision:
                    latest[base] = rec.record_key
            rows: List[dict] = []
            for rec in sorted(
                self.config.delivery_days.values(),
                key=lambda rec: (
                    rec.media_order_id,
                    rec.media_order_version,
                    rec.service_date,
                    rec.revision,
                ),
            ):
                if wanted is not None and rec.media_order_id != wanted:
                    continue
                if wanted_version is not None and rec.media_order_version != wanted_version:
                    continue
                if wanted_date is not None and rec.service_date != wanted_date:
                    continue
                is_current = latest.get(
                    (rec.media_order_id, rec.media_order_version, rec.service_date)
                ) == rec.record_key
                if not is_current and not include_all:
                    continue
                rows.append(self._day_view(rec, is_current))
            return self._paginate(rows, limit, offset)
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_delivery_reports(
        self,
        report_id: Optional[str] = None,
        media_order_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List delivery-report versions, highest version first, with currentness flags.

        Each item reproduces every wire field and adds is_current (highest version of the
        report_id) and evidence_current, which is true only when recomputed current
        delivery-day and non-voided lead evidence still equals this version's impressions,
        clicks, spend and leads. This read never mutates state.

        Args:
            report_id: Optional exact report-lineage identifier filter.
            media_order_id: Optional exact media-order identifier filter.
            limit: Maximum rows to return; default 50.
            offset: Rows to skip; default 0.

        Returns:
            Object with items (report wire fields plus is_current and evidence_current) and
            total, the matching record count.
        """
        try:
            wanted_report = None if report_id is None else _as_str(report_id, "report_id")
            wanted_order = (
                None if media_order_id is None else _as_str(media_order_id, "media_order_id")
            )
            latest: Dict[str, int] = {}
            for rep in self.config.delivery_reports.values():
                held = latest.get(rep.report_id)
                if held is None or rep.report_version > held:
                    latest[rep.report_id] = rep.report_version
            rows: List[dict] = []
            for rep in sorted(
                self.config.delivery_reports.values(),
                key=lambda rep: (rep.report_id, -rep.report_version),
            ):
                if wanted_report is not None and rep.report_id != wanted_report:
                    continue
                if wanted_order is not None and rep.media_order_id != wanted_order:
                    continue
                item = self._report_wire(rep)
                item["is_current"] = latest.get(rep.report_id) == rep.report_version
                item["evidence_current"] = self._evidence_current(rep)
                rows.append(item)
            return self._paginate(rows, limit, offset)
        except _Refusal as exc:
            return exc.payload

    def _evidence_current(self, rep: DeliveryReportVersion) -> bool:
        start = _parse_date(rep.period_start, "period_start")
        end = _parse_date(rep.period_end, "period_end")
        impressions, clicks, spend, leads = self._period_totals(
            rep.media_order_id, rep.media_order_version, start, end
        )
        if leads != self._lead_count_in_period(
            rep.media_order_id, rep.media_order_version, start, end
        ):
            return False
        return (
            impressions == rep.impressions
            and clicks == rep.clicks
            and leads == rep.leads
            and spend == _dec(rep.spend)
        )

    @tool
    def list_leads(
        self,
        lead_id: Optional[str] = None,
        media_order_id: Optional[str] = None,
        record_state: Optional[Literal["UNEXPORTED", "EXPORTED", "VOID"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List local lead records with their wire values plus local export or void state.

        Voided records remain readable. Date-times keep their instant and may read back with an
        equivalent offset. This read never mutates state.

        Args:
            lead_id: Optional exact lead identifier filter.
            media_order_id: Optional exact media-order identifier filter.
            record_state: Optional UNEXPORTED, EXPORTED or VOID filter.
            limit: Maximum rows to return; default 50.
            offset: Rows to skip; default 0.

        Returns:
            Object with items (lead wire fields plus record_state and void_reason) and total,
            the matching record count before paging.
        """
        try:
            wanted_lead = None if lead_id is None else _as_str(lead_id, "lead_id")
            wanted_order = (
                None if media_order_id is None else _as_str(media_order_id, "media_order_id")
            )
            if record_state is not None and record_state not in (
                "UNEXPORTED",
                "EXPORTED",
                "VOID",
            ):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "record_state must be UNEXPORTED, EXPORTED or VOID.",
                    "record_state",
                )
            rows: List[dict] = []
            for lead in sorted(
                self.config.leads.values(), key=lambda lead: _keynum(lead.record_key)
            ):
                if wanted_lead is not None and lead.lead_id != wanted_lead:
                    continue
                if wanted_order is not None and lead.media_order_id != wanted_order:
                    continue
                if record_state is not None and lead.record_state != record_state:
                    continue
                rows.append(self._lead_local_view(lead))
            return self._paginate(rows, limit, offset)
        except _Refusal as exc:
            return exc.payload

    @tool
    def get_serving_account(self) -> dict:
        """Read the static MeridianAds account, campaign reference and closed catalogs.

        Reference rows are display lookups only: they never qualify an activation, a delivery
        day, a report or a lead by themselves.

        Returns:
            Object with account_id, account_name, client_id, campaign_id, campaign_name,
            currency, time_zone, flight_start, flight_end, the closed channels, asset_types,
            consent_bases, regions and lead_sources catalogs, and the static
            known_segment_id, known_creative_package_id and known_media_order_id lookups.
        """
        account = self.config.serving_account
        return {
            "account_id": account.account_id,
            "account_name": account.account_name,
            "client_id": account.client_id,
            "campaign_id": account.campaign_id,
            "campaign_name": account.campaign_name,
            "currency": account.currency,
            "time_zone": account.time_zone,
            "flight_start": account.flight_start,
            "flight_end": account.flight_end,
            "channels": list(account.channels),
            "asset_types": list(account.asset_types),
            "consent_bases": list(account.consent_bases),
            "regions": list(account.regions),
            "lead_sources": list(account.lead_sources),
            "known_segment_id": account.known_segment_id,
            "known_creative_package_id": account.known_creative_package_id,
            "known_media_order_id": account.known_media_order_id,
        }

    # ------------------------------------------------------------------
    # activation and local serving control
    # ------------------------------------------------------------------
    @tool
    def activate_media_order(self, media_order_id: str, media_order_version: int) -> dict:
        """Activate one current media-order version after the activation gate passes.

        Runs the same gate as preflight_activation and refuses with the same reasons when any
        check fails, leaving state unchanged. An already activated version, a superseded or
        non-current version, or a version whose received status is not ACTIVE is refused. The
        received order status is never rewritten.

        Args:
            media_order_id: Media-order identifier to activate.
            media_order_version: Exact received version to activate.

        Returns:
            Object with activation_decision ACTIVATED, activated_at and the computed
            serving_state (SCHEDULED before the flight start date, otherwise SERVING).
        """
        try:
            oid = _as_str(media_order_id, "media_order_id")
            version = _as_int(media_order_version, "media_order_version", 1)
            key = _order_key(oid, version)
            existing = self.config.serving_records.get(key)
            if existing is not None:
                raise _Refusal(
                    "ALREADY_ACTIVATED",
                    "Media order %s v%d already has a serving record%s."
                    % (
                        oid,
                        version,
                        " that was superseded on %s" % existing.superseded_at
                        if existing.superseded_at
                        else "",
                    ),
                    "media_order_version",
                )
            reasons, _seg_version, _seg_status = self._gate(oid, version)
            if reasons:
                raise _Refusal(
                    "ACTIVATION_BLOCKED",
                    "Media order %s v%d does not pass the activation gate." % (oid, version),
                    "media_order_version",
                    reasons=reasons,
                )
            order = self._order(oid, version)
            record = ServingRecord(
                record_key=key,
                media_order_id=oid,
                media_order_version=version,
                segment_id=order.segment_id,
                segment_version=order.segment_version,
                activation_decision="ACTIVATED",
                activated_at=self.config.current_time,
                local_suspension_reason=None,
                suspended_at=None,
                superseded_at=None,
            )
            self.config.serving_records[key] = record
            state, _reasons, _activated = self._serving_view(order)
            return {
                "media_order_id": oid,
                "media_order_version": version,
                "activation_decision": record.activation_decision,
                "activated_at": record.activated_at,
                "serving_state": state,
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def pause_serving(self, media_order_id: str, media_order_version: int, reason: str) -> dict:
        """Suspend local delivery for an activated order version for an ad-ops reason.

        Refuses when there is no serving record, when it is already locally paused or
        superseded, when the received order status is PAUSED, ENDED or WITHDRAWN, when the
        current audience-segment version is not ACTIVE or does not cover the serving date,
        when the flight is over, or when the budget is exhausted. The received order, delivery
        days, reports and leads are not changed.

        Args:
            media_order_id: Activated media-order identifier.
            media_order_version: Exact activated version.
            reason: Ad-ops reason for the local suspension; retained until resume_serving.

        Returns:
            Object with serving_state PAUSED, local_suspension_reason and suspended_at; a
            refusal leaves state unchanged and lists blocking reasons where relevant.
        """
        try:
            oid = _as_str(media_order_id, "media_order_id")
            version = _as_int(media_order_version, "media_order_version", 1)
            why = _as_str(reason, "reason")
            key = _order_key(oid, version)
            record = self.config.serving_records.get(key)
            if record is None:
                raise _Refusal(
                    "ORDER_NOT_ACTIVATED",
                    "Media order %s v%d has no serving record; activate it first." % (oid, version),
                    "media_order_version",
                )
            if record.superseded_at is not None:
                raise _Refusal(
                    "ORDER_SUPERSEDED",
                    "Media order %s v%d was superseded on %s."
                    % (oid, version, record.superseded_at),
                    "media_order_version",
                )
            if record.local_suspension_reason is not None:
                raise _Refusal(
                    "ALREADY_PAUSED",
                    "Media order %s v%d is already locally paused." % (oid, version),
                    "media_order_version",
                )
            order = self._order(oid, version)
            reasons: List[str] = []
            if order.status == "PAUSED":
                reasons.append("ORDER_PAUSED")
            elif order.status == "ENDED":
                reasons.append("ORDER_ENDED")
            elif order.status == "WITHDRAWN":
                reasons.append("ORDER_WITHDRAWN")
            current_segment = self._current_segment(order.segment_id)
            if current_segment is None or current_segment.status != "ACTIVE":
                reasons.append("SEGMENT_CURRENT_NOT_ACTIVE")
            today = self._today()
            flight_start = _parse_date(order.flight_start, "flight_start")
            flight_end = _parse_date(order.flight_end, "flight_end")
            if current_segment is not None:
                relevant = flight_start if today < flight_start else today
                window_start = _parse_date(current_segment.effective_start, "effective_start")
                window_end = _parse_date(current_segment.effective_end, "effective_end")
                if not (window_start <= relevant <= window_end):
                    reasons.append("SEGMENT_CURRENT_WINDOW")
            if today > flight_end:
                reasons.append("FLIGHT_ENDED")
            if self._budget_exhausted(order):
                reasons.append("BUDGET_EXHAUSTED")
            if reasons:
                raise _Refusal(
                    "PAUSE_REFUSED",
                    "Media order %s v%d cannot be paused in its current state." % (oid, version),
                    "media_order_version",
                    reasons=reasons,
                )
            updated = record.model_copy(
                update={
                    "local_suspension_reason": why,
                    "suspended_at": self.config.current_time,
                }
            )
            self.config.serving_records[key] = updated
            state, _blocking, _activated = self._serving_view(order)
            return {
                "media_order_id": oid,
                "media_order_version": version,
                "serving_state": state,
                "local_suspension_reason": updated.local_suspension_reason,
                "suspended_at": updated.suspended_at,
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def resume_serving(self, media_order_id: str, media_order_version: int) -> dict:
        """Clear a local serving suspension when the activation gate evidence still passes.

        Re-checks that the version is the highest received version and ACTIVE, that the highest
        received audience-segment version is ACTIVE and covers the serving date, that the flight
        has not ended and that the budget is not exhausted. Refusals leave state unchanged.

        Args:
            media_order_id: Activated media-order identifier.
            media_order_version: Exact locally paused version.

        Returns:
            Object with the recomputed serving_state (SCHEDULED before the flight start date,
            otherwise SERVING) and an empty blocking_reasons list.
        """
        try:
            oid = _as_str(media_order_id, "media_order_id")
            version = _as_int(media_order_version, "media_order_version", 1)
            key = _order_key(oid, version)
            record = self.config.serving_records.get(key)
            if record is None:
                raise _Refusal(
                    "ORDER_NOT_ACTIVATED",
                    "Media order %s v%d has no serving record; activate it first." % (oid, version),
                    "media_order_version",
                )
            if record.local_suspension_reason is None:
                raise _Refusal(
                    "NOT_PAUSED",
                    "Media order %s v%d has no local suspension to clear." % (oid, version),
                    "media_order_version",
                )
            if record.superseded_at is not None:
                raise _Refusal(
                    "ORDER_SUPERSEDED",
                    "Media order %s v%d was superseded on %s."
                    % (oid, version, record.superseded_at),
                    "media_order_version",
                )
            order = self._order(oid, version)
            reasons: List[str] = []
            current_order = self._current_order(oid)
            if current_order is None or current_order.media_order_version != version:
                reasons.append("ORDER_NOT_CURRENT")
            if order.status != "ACTIVE":
                reasons.append("ORDER_NOT_ACTIVE")
            current_segment = self._current_segment(order.segment_id)
            if current_segment is None or current_segment.status != "ACTIVE":
                reasons.append("SEGMENT_CURRENT_NOT_ACTIVE")
            today = self._today()
            flight_start = _parse_date(order.flight_start, "flight_start")
            flight_end = _parse_date(order.flight_end, "flight_end")
            if current_segment is not None:
                relevant = flight_start if today < flight_start else today
                window_start = _parse_date(current_segment.effective_start, "effective_start")
                window_end = _parse_date(current_segment.effective_end, "effective_end")
                if not (window_start <= relevant <= window_end):
                    reasons.append("SEGMENT_CURRENT_WINDOW")
            if today > flight_end:
                reasons.append("FLIGHT_ENDED")
            if self._budget_exhausted(order):
                reasons.append("BUDGET_EXHAUSTED")
            if reasons:
                raise _Refusal(
                    "RESUME_REFUSED",
                    "Media order %s v%d cannot resume serving." % (oid, version),
                    "media_order_version",
                    reasons=reasons,
                )
            updated = record.model_copy(
                update={"local_suspension_reason": None, "suspended_at": None}
            )
            self.config.serving_records[key] = updated
            state, blocking, _activated = self._serving_view(order)
            return {
                "media_order_id": oid,
                "media_order_version": version,
                "serving_state": state,
                "blocking_reasons": blocking,
            }
        except _Refusal as exc:
            return exc.payload

    # ------------------------------------------------------------------
    # delivery evidence
    # ------------------------------------------------------------------
    @tool
    def record_delivery_day(
        self,
        media_order_id: str,
        media_order_version: int,
        service_date: DateStr,
        channels: list,
    ) -> dict:
        """Record one America/New_York service date of delivery evidence for an activated version.

        The service date must lie inside the order flight and the named segment window, on or
        after the activation date in America/New_York, not after the supersession date, and not
        after today. The highest received audience-segment version must be ACTIVE and cover the
        date. channels must hold exactly one object per order line; each spend must not exceed
        that channel's daily cap and cumulative spend must stay within total_budget.

        Args:
            media_order_id: Activated media-order identifier.
            media_order_version: Exact activated version.
            service_date: Inclusive America/New_York service date, YYYY-MM-DD.
            channels: List of objects with channel (PAID_SEARCH or PAID_SOCIAL), impressions,
                clicks, spend (two-decimal USD) and leads.

        Returns:
            Current delivery day with revision 1, predecessor_revision null, is_current true
            and the per-channel metrics; a refusal uses code DUPLICATE_SERVICE_DATE,
            SERVICE_DATE_* , DAILY_CAP_EXCEEDED or BUDGET_EXCEEDED and writes nothing.
        """
        try:
            oid = _as_str(media_order_id, "media_order_id")
            version = _as_int(media_order_version, "media_order_version", 1)
            service = _parse_date(service_date, "service_date")
            order = self._order(oid, version)
            if order is None:
                raise _Refusal(
                    "ORDER_NOT_FOUND",
                    "Media order %s v%d has not been received." % (oid, version),
                    "media_order_version",
                )
            record = self.config.serving_records.get(_order_key(oid, version))
            if record is None:
                raise _Refusal(
                    "ORDER_NOT_ACTIVATED",
                    "Media order %s v%d has no serving record; activate it before recording delivery."
                    % (oid, version),
                    "media_order_version",
                )
            if service.isoformat() in self._current_day_map(oid, version):
                raise _Refusal(
                    "DUPLICATE_SERVICE_DATE",
                    "A current delivery day for media order %s v%d on %s already exists; use correct_delivery_day."
                    % (oid, version, service.isoformat()),
                    "service_date",
                )
            self._check_service_date(order, record, service)
            metrics = self._validate_metrics(order, channels)
            self._check_caps(order, metrics, exclude_key=None)
            key = _day_key(oid, version, service.isoformat(), 1)
            day = DeliveryDayRecord(
                record_key=key,
                media_order_id=oid,
                media_order_version=version,
                service_date=service.isoformat(),
                revision=1,
                predecessor_revision=None,
                channels=metrics,
            )
            self.config.delivery_days[key] = day
            return self._day_view(day, True)
        except _Refusal as exc:
            return exc.payload

    @tool
    def correct_delivery_day(
        self,
        media_order_id: str,
        media_order_version: int,
        service_date: DateStr,
        channels: list,
    ) -> dict:
        """Replace a current delivery day with a new revision, retaining the prior evidence.

        The prior revision stays readable but is no longer current, and any exported report that
        used it keeps reading back with evidence_current false until a CORRECTED report version
        is exported. The replacement is revalidated with the same date, channel, integer,
        daily-cap and lifetime-budget rules, excluding the replaced revision from the
        cumulative spend check.

        Args:
            media_order_id: Activated media-order identifier.
            media_order_version: Exact activated version.
            service_date: Inclusive America/New_York service date, YYYY-MM-DD.
            channels: Replacement objects, exactly one per order line, with channel,
                impressions, clicks, spend (two-decimal USD) and leads.

        Returns:
            New current delivery day with revision equal to the prior revision plus 1 and
            predecessor_revision naming the prior revision; a refusal writes nothing.
        """
        try:
            oid = _as_str(media_order_id, "media_order_id")
            version = _as_int(media_order_version, "media_order_version", 1)
            service = _parse_date(service_date, "service_date")
            order = self._order(oid, version)
            if order is None:
                raise _Refusal(
                    "ORDER_NOT_FOUND",
                    "Media order %s v%d has not been received." % (oid, version),
                    "media_order_version",
                )
            record = self.config.serving_records.get(_order_key(oid, version))
            if record is None:
                raise _Refusal(
                    "ORDER_NOT_ACTIVATED",
                    "Media order %s v%d has no serving record; activate it first." % (oid, version),
                    "media_order_version",
                )
            prior = self._current_day_map(oid, version).get(service.isoformat())
            if prior is None:
                raise _Refusal(
                    "DELIVERY_DAY_NOT_FOUND",
                    "No current delivery day exists for media order %s v%d on %s; use record_delivery_day."
                    % (oid, version, service.isoformat()),
                    "service_date",
                )
            self._check_service_date(order, record, service)
            metrics = self._validate_metrics(order, channels)
            self._check_caps(order, metrics, exclude_key=prior.record_key)
            key = _day_key(oid, version, service.isoformat(), prior.revision + 1)
            day = DeliveryDayRecord(
                record_key=key,
                media_order_id=oid,
                media_order_version=version,
                service_date=service.isoformat(),
                revision=prior.revision + 1,
                predecessor_revision=prior.revision,
                channels=metrics,
            )
            self.config.delivery_days[key] = day
            return self._day_view(day, True)
        except _Refusal as exc:
            return exc.payload

    # ------------------------------------------------------------------
    # delivery reports
    # ------------------------------------------------------------------
    @tool
    def export_delivery_report(
        self,
        report_id: str,
        media_order_id: str,
        media_order_version: int,
        period_start: DateStr,
        period_end: DateStr,
        predecessor_version: Optional[int],
    ) -> dict:
        """Export the immutable delivery and spend report version consumed by Lantern Studio.

        A new report_id starts a lineage (report_version 1, status FINAL) and its period must not
        overlap an existing lineage for the same media-order version. An existing report_id
        exports a CORRECTED version: predecessor_version must equal the current highest version
        and the media-order version and period must be restated exactly. Every date in the
        period must have a current delivery day, and totals are recomputed from current
        revisions and must reconcile to non-voided local lead records for that period.

        Args:
            report_id: Stable report-lineage identifier; a new value starts a new lineage.
            media_order_id: Media-order identifier whose delivery days the report covers.
            media_order_version: Exact version that actually served the period.
            period_start: Inclusive America/New_York period start date, YYYY-MM-DD.
            period_end: Inclusive America/New_York period end date, YYYY-MM-DD.
            predecessor_version: Null for a new report lineage; for a correction, the current
                highest report_version of report_id.

        Returns:
            Exactly the delivery-report wire object (report_id, report_version,
            predecessor_version, campaign_id, media_order_id, media_order_version,
            period_start, period_end, currency, impressions, clicks, spend, leads, status,
            generated_at); sent versions are immutable.
        """
        try:
            rid = _as_str(report_id, "report_id")
            oid = _as_str(media_order_id, "media_order_id")
            version = _as_int(media_order_version, "media_order_version", 1)
            start = _parse_date(period_start, "period_start")
            end = _parse_date(period_end, "period_end")
            predecessor = (
                None
                if predecessor_version is None
                else _as_int(predecessor_version, "predecessor_version", 1)
            )
            order = self._order(oid, version)
            if order is None:
                raise _Refusal(
                    "ORDER_NOT_FOUND",
                    "Media order %s v%d has not been received." % (oid, version),
                    "media_order_version",
                )
            if start > end:
                raise _Refusal(
                    "PERIOD_INVALID",
                    "period_start %s must not be after period_end %s."
                    % (start.isoformat(), end.isoformat()),
                    "period_start",
                )
            flight_start = _parse_date(order.flight_start, "flight_start")
            flight_end = _parse_date(order.flight_end, "flight_end")
            if start < flight_start or end > flight_end:
                raise _Refusal(
                    "PERIOD_OUTSIDE_FLIGHT",
                    "Period %s..%s must lie inside the media order flight %s..%s."
                    % (start.isoformat(), end.isoformat(), order.flight_start, order.flight_end),
                    "period_start",
                )

            existing: List[DeliveryReportVersion] = sorted(
                [
                    rep
                    for rep in self.config.delivery_reports.values()
                    if rep.report_id == rid
                ],
                key=lambda rep: rep.report_version,
            )
            if existing:
                latest = existing[-1]
                if predecessor is None:
                    raise _Refusal(
                        "REPORT_EXISTS",
                        "Report %s already exists at version %d; supply predecessor_version %d for a correction."
                        % (rid, latest.report_version, latest.report_version),
                        "predecessor_version",
                    )
                if predecessor != latest.report_version:
                    raise _Refusal(
                        "PREDECESSOR_MISMATCH",
                        "predecessor_version must equal the current highest report_version %d of %s."
                        % (latest.report_version, rid),
                        "predecessor_version",
                    )
                if (
                    latest.media_order_id != oid
                    or latest.media_order_version != version
                    or latest.period_start != start.isoformat()
                    or latest.period_end != end.isoformat()
                ):
                    raise _Refusal(
                        "REPORT_SCOPE_MISMATCH",
                        "A CORRECTED version must restate the same period %s..%s for media order %s v%d; use a new report_id for another scope."
                        % (
                            latest.period_start,
                            latest.period_end,
                            latest.media_order_id,
                            latest.media_order_version,
                        ),
                        "report_id",
                    )
                next_version = latest.report_version + 1
                status = "CORRECTED"
            else:
                if predecessor is not None:
                    raise _Refusal(
                        "PREDECESSOR_MISMATCH",
                        "A new report lineage requires predecessor_version null.",
                        "predecessor_version",
                    )
                for rep in self.config.delivery_reports.values():
                    if rep.media_order_id != oid or rep.media_order_version != version:
                        continue
                    held_start = _parse_date(rep.period_start, "period_start")
                    held_end = _parse_date(rep.period_end, "period_end")
                    if start <= held_end and held_start <= end:
                        raise _Refusal(
                            "PERIOD_OVERLAP",
                            "Period %s..%s overlaps report %s v%d (%s..%s) for the same media order version; correct that lineage instead."
                            % (
                                start.isoformat(),
                                end.isoformat(),
                                rep.report_id,
                                rep.report_version,
                                rep.period_start,
                                rep.period_end,
                            ),
                            "period_start",
                        )
                next_version = 1
                status = "FINAL"

            cursor = start
            while cursor <= end:
                if cursor.isoformat() not in self._current_day_map(oid, version):
                    raise _Refusal(
                        "MISSING_DELIVERY_EVIDENCE",
                        "No current delivery day exists for media order %s v%d on %s."
                        % (oid, version, cursor.isoformat()),
                        "period_start",
                    )
                cursor = cursor + timedelta(days=1)

            impressions, clicks, spend, leads = self._period_totals(oid, version, start, end)
            if impressions < clicks:
                raise _Refusal(
                    "REPORT_INTEGRITY",
                    "Totalled impressions %d must not be below totalled clicks %d."
                    % (impressions, clicks),
                    "impressions",
                )
            if clicks < leads:
                raise _Refusal(
                    "REPORT_INTEGRITY",
                    "Totalled clicks %d must not be below totalled leads %d." % (clicks, leads),
                    "clicks",
                )
            local_leads = self._lead_count_in_period(oid, version, start, end)
            if local_leads != leads:
                raise _Refusal(
                    "LEAD_COUNT_MISMATCH",
                    "Delivery-day leads %d for %s..%s do not reconcile to %d non-voided local lead records for media order %s v%d."
                    % (
                        leads,
                        start.isoformat(),
                        end.isoformat(),
                        local_leads,
                        oid,
                        version,
                    ),
                    "leads",
                )

            key = _report_key(rid, next_version)
            report = DeliveryReportVersion(
                record_key=key,
                report_id=rid,
                report_version=next_version,
                predecessor_version=predecessor,
                campaign_id=order.campaign_id,
                media_order_id=oid,
                media_order_version=version,
                period_start=start.isoformat(),
                period_end=end.isoformat(),
                currency=order.currency,
                impressions=impressions,
                clicks=clicks,
                spend=float(spend.quantize(CENT, rounding=ROUND_HALF_UP)),
                leads=leads,
                status=status,
                generated_at=self.config.current_time,
            )
            self.config.delivery_reports[key] = report
            return self._report_wire(report)
        except _Refusal as exc:
            return exc.payload

    # ------------------------------------------------------------------
    # leads
    # ------------------------------------------------------------------
    @tool
    def record_lead(
        self,
        lead_id: str,
        media_order_id: str,
        media_order_version: int,
        lead_source: Literal["PAID_SOCIAL_LEAD_FORM", "PAID_SEARCH_LEAD_FORM"],
        company_name: str,
        contact_name: str,
        job_title: str,
        email: str,
        captured_at: DateTimeStr,
    ) -> dict:
        """Capture a simulated lead-form submission as a local NEW lead record.

        The cited order version must be the highest received version with status ACTIVE and must
        already have a serving record; the segment version it names and the highest received
        segment version must both be ACTIVE and cover the captured local date. captured_at must
        lie inside the order flight and must not be after the current state time. Campaign,
        segment, region and consent basis are derived from the received wires.

        Args:
            lead_id: Platform form-submission identifier; must be unique among active and
                exported local records (a voided record does not block reuse).
            media_order_id: Order identifier that produced the lead.
            media_order_version: Exact order version that produced the lead.
            lead_source: PAID_SOCIAL_LEAD_FORM or PAID_SEARCH_LEAD_FORM; the paid-search label
                is a simulator-local extension.
            company_name: Submitted company name.
            contact_name: Submitted contact name.
            job_title: Submitted job title.
            email: Submitted email address.
            captured_at: Timezone-aware ISO 8601 form-submission instant.

        Returns:
            The local lead record with status NEW, record_state UNEXPORTED and void_reason null;
            use export_lead_record to send it to Cobalt CRM.
        """
        try:
            lid = _as_str(lead_id, "lead_id")
            oid = _as_str(media_order_id, "media_order_id")
            version = _as_int(media_order_version, "media_order_version", 1)
            if lead_source not in LEAD_SOURCES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "lead_source must be one of %s." % ", ".join(LEAD_SOURCES),
                    "lead_source",
                )
            company = _as_str(company_name, "company_name", allow_empty=True)
            contact = _as_str(contact_name, "contact_name", allow_empty=True)
            title = _as_str(job_title, "job_title", allow_empty=True)
            mail = _as_str(email, "email", allow_empty=True)
            captured = _parse_instant(captured_at, "captured_at")

            if self._live_lead(lid) is not None:
                raise _Refusal(
                    "LEAD_ID_EXISTS",
                    "Lead %s already exists locally and is not voided." % lid,
                    "lead_id",
                )
            order = self._order(oid, version)
            if order is None:
                raise _Refusal(
                    "ORDER_NOT_FOUND",
                    "Media order %s v%d has not been received." % (oid, version),
                    "media_order_version",
                )
            current_order = self._current_order(oid)
            if current_order is None or current_order.media_order_version != version:
                raise _Refusal(
                    "ORDER_NOT_CURRENT",
                    "Media order %s v%d is not the highest received version; leads may only be recorded for the current version."
                    % (oid, version),
                    "media_order_version",
                )
            if order.status != "ACTIVE":
                raise _Refusal(
                    "ORDER_NOT_ACTIVE",
                    "Media order %s v%d is %s, so it cannot produce leads."
                    % (oid, version, order.status),
                    "media_order_version",
                )
            if _order_key(oid, version) not in self.config.serving_records:
                raise _Refusal(
                    "ORDER_NOT_ACTIVATED",
                    "Media order %s v%d has no serving record; activate it before capturing leads."
                    % (oid, version),
                    "media_order_version",
                )
            if LEAD_SOURCE_CHANNEL[lead_source] not in [line.channel for line in order.lines]:
                raise _Refusal(
                    "LEAD_SOURCE_CHANNEL_MISMATCH",
                    "lead_source %s requires a %s line on media order %s v%d."
                    % (lead_source, LEAD_SOURCE_CHANNEL[lead_source], oid, version),
                    "lead_source",
                )
            segment = self._segment(order.segment_id, order.segment_version)
            if segment is None:
                raise _Refusal(
                    "SEGMENT_VERSION_NOT_RECEIVED",
                    "Audience segment %s v%d named by media order %s v%d has not been received."
                    % (order.segment_id, order.segment_version, oid, version),
                    "media_order_version",
                )
            if segment.status != "ACTIVE":
                raise _Refusal(
                    "SEGMENT_VERSION_NOT_ACTIVE",
                    "Audience segment %s v%d is %s."
                    % (segment.segment_id, segment.segment_version, segment.status),
                    "media_order_version",
                )
            current_segment = self._current_segment(order.segment_id)
            if current_segment is None or current_segment.status != "ACTIVE":
                raise _Refusal(
                    "SEGMENT_CURRENT_NOT_ACTIVE",
                    "The current audience segment version for %s is not ACTIVE." % order.segment_id,
                    "media_order_version",
                )
            captured_local = _local_date(captured)
            flight_start = _parse_date(order.flight_start, "flight_start")
            flight_end = _parse_date(order.flight_end, "flight_end")
            if not (flight_start <= captured_local <= flight_end):
                raise _Refusal(
                    "CAPTURED_OUTSIDE_FLIGHT",
                    "captured_at is %s in America/New_York, outside the media order flight %s..%s."
                    % (captured_local.isoformat(), order.flight_start, order.flight_end),
                    "captured_at",
                )
            seg_start = _parse_date(segment.effective_start, "effective_start")
            seg_end = _parse_date(segment.effective_end, "effective_end")
            if not (seg_start <= captured_local <= seg_end):
                raise _Refusal(
                    "CAPTURED_OUTSIDE_SEGMENT",
                    "captured_at is %s in America/New_York, outside the audience segment window %s..%s."
                    % (captured_local.isoformat(), segment.effective_start, segment.effective_end),
                    "captured_at",
                )
            current_start = _parse_date(current_segment.effective_start, "effective_start")
            current_end = _parse_date(current_segment.effective_end, "effective_end")
            if not (current_start <= captured_local <= current_end):
                raise _Refusal(
                    "SEGMENT_CURRENT_WINDOW",
                    "Current audience segment version %s v%d does not cover %s."
                    % (order.segment_id, current_segment.segment_version, captured_local.isoformat()),
                    "captured_at",
                )
            if captured > self._now():
                raise _Refusal(
                    "CAPTURED_IN_FUTURE",
                    "captured_at %s is after the current state time %s."
                    % (captured_at, self.config.current_time),
                    "captured_at",
                )

            seq = self.config.lead_seq
            key = None
            while True:
                seq += 1
                candidate = "LR-%d" % seq
                if candidate not in self.config.leads:
                    key = candidate
                    break
            lead = LeadRecord(
                record_key=key,
                lead_id=lid,
                campaign_id=order.campaign_id,
                media_order_id=oid,
                media_order_version=version,
                segment_id=order.segment_id,
                segment_version=order.segment_version,
                lead_source=lead_source,
                company_name=company,
                contact_name=contact,
                job_title=title,
                email=mail,
                region=segment.region,
                consent_basis=segment.consent_basis,
                captured_at=captured_at,
                status="NEW",
                record_state="UNEXPORTED",
                void_reason=None,
            )
            self.config.leads[key] = lead
            self.config.lead_seq = seq
            return self._lead_local_view(lead)
        except _Refusal as exc:
            return exc.payload
        except ValidationError as exc:
            return {
                "error": {
                    "code": "INVALID_ARGUMENT",
                    "message": "Lead could not be stored: %s" % exc.errors()[0]["msg"],
                }
            }

    @tool
    def correct_lead_record(
        self,
        lead_id: str,
        new_lead_id: Optional[str] = None,
        media_order_id: Optional[str] = None,
        media_order_version: Optional[int] = None,
        lead_source: Optional[Literal["PAID_SOCIAL_LEAD_FORM", "PAID_SEARCH_LEAD_FORM"]] = None,
        company_name: Optional[str] = None,
        contact_name: Optional[str] = None,
        job_title: Optional[str] = None,
        email: Optional[str] = None,
        captured_at: Optional[DateTimeStr] = None,
    ) -> dict:
        """Repair an unexported, non-voided lead record before it is sent to Cobalt CRM.

        Omitted fields keep their values; at least one replacement must be supplied. The
        complete resulting record is revalidated against the selected received order version and
        the audience segment it names: captured_at must lie inside that order flight and that
        segment window and must not be after the current state time. Order and segment versions
        need not still be current, so transcription repair stays available after supersession.

        Args:
            lead_id: Current lead_id of the unexported local record to correct.
            new_lead_id: Replacement platform identifier when the current one was mistyped.
            media_order_id: Replacement received media-order identifier.
            media_order_version: Replacement received version of that order lineage.
            lead_source: Replacement PAID_SOCIAL_LEAD_FORM or PAID_SEARCH_LEAD_FORM.
            company_name: Replacement submitted company name.
            contact_name: Replacement submitted contact name.
            job_title: Replacement submitted job title.
            email: Replacement submitted email address.
            captured_at: Replacement timezone-aware ISO 8601 submission instant.

        Returns:
            The corrected local record with its record_state and void_reason; exported and
            voided records cannot be changed and are refused.
        """
        try:
            lid = _as_str(lead_id, "lead_id")
            lead = self._live_lead(lid)
            if lead is None:
                voided = [row for row in self._lead_rows(lid) if row.record_state == "VOID"]
                if voided:
                    raise _Refusal(
                        "LEAD_VOIDED",
                        "Lead %s is voided and cannot be corrected." % lid,
                        "lead_id",
                    )
                raise _Refusal(
                    "LEAD_NOT_FOUND", "No local lead record with lead_id %s." % lid, "lead_id"
                )
            if lead.record_state == "EXPORTED":
                raise _Refusal(
                    "LEAD_IMMUTABLE",
                    "Lead %s has been exported to Cobalt CRM and cannot be changed." % lid,
                    "lead_id",
                )
            supplied = [
                new_lead_id,
                media_order_id,
                media_order_version,
                lead_source,
                company_name,
                contact_name,
                job_title,
                email,
                captured_at,
            ]
            if all(value is None for value in supplied):
                raise _Refusal(
                    "NO_CHANGES",
                    "Supply at least one replacement value to correct the lead record.",
                    "lead_id",
                )
            new_id = lead.lead_id if new_lead_id is None else _as_str(new_lead_id, "new_lead_id")
            oid = (
                lead.media_order_id
                if media_order_id is None
                else _as_str(media_order_id, "media_order_id")
            )
            version = (
                lead.media_order_version
                if media_order_version is None
                else _as_int(media_order_version, "media_order_version", 1)
            )
            source = lead.lead_source if lead_source is None else lead_source
            if source not in LEAD_SOURCES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "lead_source must be one of %s." % ", ".join(LEAD_SOURCES),
                    "lead_source",
                )
            company = (
                lead.company_name
                if company_name is None
                else _as_str(company_name, "company_name", allow_empty=True)
            )
            contact = (
                lead.contact_name
                if contact_name is None
                else _as_str(contact_name, "contact_name", allow_empty=True)
            )
            title = (
                lead.job_title
                if job_title is None
                else _as_str(job_title, "job_title", allow_empty=True)
            )
            mail = lead.email if email is None else _as_str(email, "email", allow_empty=True)
            captured_value = lead.captured_at if captured_at is None else captured_at
            captured = _parse_instant(captured_value, "captured_at")

            if new_id != lead.lead_id:
                other = self._live_lead(new_id)
                if other is not None and other.record_key != lead.record_key:
                    raise _Refusal(
                        "LEAD_ID_EXISTS",
                        "Lead %s already exists locally and is not voided." % new_id,
                        "new_lead_id",
                    )
            order = self._order(oid, version)
            if order is None:
                raise _Refusal(
                    "ORDER_NOT_FOUND",
                    "Media order %s v%d has not been received." % (oid, version),
                    "media_order_version",
                )
            segment = self._segment(order.segment_id, order.segment_version)
            if segment is None:
                raise _Refusal(
                    "SEGMENT_VERSION_NOT_RECEIVED",
                    "Audience segment %s v%d named by media order %s v%d has not been received."
                    % (order.segment_id, order.segment_version, oid, version),
                    "media_order_version",
                )
            captured_local = _local_date(captured)
            flight_start = _parse_date(order.flight_start, "flight_start")
            flight_end = _parse_date(order.flight_end, "flight_end")
            if not (flight_start <= captured_local <= flight_end):
                raise _Refusal(
                    "CAPTURED_OUTSIDE_FLIGHT",
                    "captured_at is %s in America/New_York, outside the media order flight %s..%s."
                    % (captured_local.isoformat(), order.flight_start, order.flight_end),
                    "captured_at",
                )
            seg_start = _parse_date(segment.effective_start, "effective_start")
            seg_end = _parse_date(segment.effective_end, "effective_end")
            if not (seg_start <= captured_local <= seg_end):
                raise _Refusal(
                    "CAPTURED_OUTSIDE_SEGMENT",
                    "captured_at is %s in America/New_York, outside the audience segment window %s..%s."
                    % (captured_local.isoformat(), segment.effective_start, segment.effective_end),
                    "captured_at",
                )
            if captured > self._now():
                raise _Refusal(
                    "CAPTURED_IN_FUTURE",
                    "captured_at %s is after the current state time %s."
                    % (captured_value, self.config.current_time),
                    "captured_at",
                )

            updated = lead.model_copy(
                update={
                    "lead_id": new_id,
                    "campaign_id": order.campaign_id,
                    "media_order_id": oid,
                    "media_order_version": version,
                    "segment_id": order.segment_id,
                    "segment_version": order.segment_version,
                    "lead_source": source,
                    "company_name": company,
                    "contact_name": contact,
                    "job_title": title,
                    "email": mail,
                    "region": segment.region,
                    "consent_basis": segment.consent_basis,
                    "captured_at": captured_value,
                }
            )
            self.config.leads[lead.record_key] = updated
            return self._lead_local_view(updated)
        except _Refusal as exc:
            return exc.payload
        except ValidationError as exc:
            return {
                "error": {
                    "code": "INVALID_ARGUMENT",
                    "message": "Lead could not be corrected: %s" % exc.errors()[0]["msg"],
                }
            }

    @tool
    def void_lead_record(self, lead_id: str, void_reason: str) -> dict:
        """Void an unexported lead record so a mistaken submission is never sent to Cobalt CRM.

        The record stays readable with all original values, its lead_id no longer blocks a new
        record_lead, and no delivery day or report is rewritten. An exported or already voided
        record is refused.

        Args:
            lead_id: Current lead_id of the unexported local record to void.
            void_reason: Required reason retained on the voided record.

        Returns:
            Object with lead_id, record_state VOID, the stored void_reason and status NEW.
        """
        try:
            lid = _as_str(lead_id, "lead_id")
            why = _as_str(void_reason, "void_reason")
            lead = self._live_lead(lid)
            if lead is None:
                if [row for row in self._lead_rows(lid) if row.record_state == "VOID"]:
                    raise _Refusal(
                        "ALREADY_VOID",
                        "Lead %s is already voided." % lid,
                        "lead_id",
                    )
                raise _Refusal(
                    "LEAD_NOT_FOUND", "No local lead record with lead_id %s." % lid, "lead_id"
                )
            if lead.record_state == "EXPORTED":
                raise _Refusal(
                    "LEAD_IMMUTABLE",
                    "Lead %s has been exported to Cobalt CRM and cannot be voided." % lid,
                    "lead_id",
                )
            updated = lead.model_copy(update={"record_state": "VOID", "void_reason": why})
            self.config.leads[lead.record_key] = updated
            return {
                "lead_id": updated.lead_id,
                "record_state": updated.record_state,
                "void_reason": updated.void_reason,
                "status": updated.status,
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def export_lead_record(self, lead_id: str) -> dict:
        """Send one local lead record to Cobalt CRM exactly once as the shared lead wire.

        A recorded, unexported lead may be exported even if its media-order version is no longer
        current, so historical leads are not stranded. Re-export, export of a voided record and
        export of an unknown lead_id are refused with no write. There is no lead version: later
        customer-data corrections exist only in Cobalt CRM outcome-report versions.

        Args:
            lead_id: Local lead_id to export; must be unexported and not voided.

        Returns:
            Exactly the lead-record wire object (lead_id, campaign_id, media_order_id,
            media_order_version, segment_id, segment_version, lead_source, company_name,
            contact_name, job_title, email, region, consent_basis, captured_at, status); the
            local record becomes immutable EXPORTED custody evidence.
        """
        try:
            lid = _as_str(lead_id, "lead_id")
            lead = self._live_lead(lid)
            if lead is None:
                if [row for row in self._lead_rows(lid) if row.record_state == "VOID"]:
                    raise _Refusal(
                        "LEAD_VOIDED", "Lead %s is voided and cannot be exported." % lid, "lead_id"
                    )
                raise _Refusal(
                    "LEAD_NOT_FOUND", "No local lead record with lead_id %s." % lid, "lead_id"
                )
            if lead.record_state == "EXPORTED":
                raise _Refusal(
                    "ALREADY_EXPORTED",
                    "Lead %s has already been exported to Cobalt CRM." % lid,
                    "lead_id",
                )
            if lead.status != "NEW":
                raise _Refusal(
                    "LEAD_IMMUTABLE",
                    "Only NEW lead records can be exported; %s is %s." % (lid, lead.status),
                    "lead_id",
                )
            payload = self._lead_wire(lead)
            self.config.leads[lead.record_key] = lead.model_copy(
                update={"record_state": "EXPORTED"}
            )
            return payload
        except _Refusal as exc:
            return exc.payload


TOOL_CLASS = MeridianAds
