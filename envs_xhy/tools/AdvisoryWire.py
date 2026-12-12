"""AdvisoryWire — the advisory editor's versioned notice registry and returned-reference subscription service."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Any, Dict, List, Literal, Optional, Tuple, get_args

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Closed catalogs
# --------------------------------------------------------------------------- #

NoticeCategory = Literal[
    "entry_rule_change",
    "documentary_requirement",
    "financial_means_threshold",
    "travel_medical_insurance",
    "consular_fee_change",
    "processing_time_change",
    "appointment_or_lodgement_procedure",
    "consulate_closure_or_disruption",
]
Severity = Literal["information", "action_required", "urgent"]
RequiredActionCode = Literal[
    "no_action",
    "supply_additional_evidence",
    "recheck_entry_rules",
    "review_new_departure_dates",
    "pay_additional_consular_fee",
    "obtain_new_insurance",
    "rebook_appointment",
    "contact_office",
]
NoticeStatus = Literal["open", "withdrawn"]
VersionStatus = Literal["published", "superseded", "withdrawn"]
DraftStatus = Literal["staged", "published", "discarded"]
SubscriptionState = Literal["active", "paused"]
AlertStatus = Literal[
    "queued",
    "delivered",
    "delivery_failed",
    "suppressed_paused",
    "notice_withdrawn",
]
ActorRole = Literal["traveler", "coordinator", "office_staff"]
Channel = Literal["traveler_portal", "coordinator_desk", "advisory_editor"]
MatchBasis = Literal["rule_version", "destination_wide"]
ChangeReasonCode = Literal[
    "initial_publication",
    "consulate_instruction_updated",
    "wrong_effective_window",
    "wrong_rule_version",
    "wrong_destination",
    "duplicate_publication",
    "superseded_by_rule_change",
]
WithdrawalReasonCode = Literal[
    "published_in_error",
    "wrong_rule_version",
    "wrong_effective_window",
    "wrong_destination",
    "duplicate_publication",
    "consulate_instruction_updated",
    "superseded_by_rule_change",
]
CorrectionReasonCode = Literal[
    "returned_reference_corrected",
    "rule_repin",
    "traveler_name_correction",
    "destination_correction",
    "transcription_error",
]
DiscardReasonCode = Literal["abandoned", "superseded_before_publication"]
EventType = Literal[
    "draft_created",
    "draft_updated",
    "draft_discarded",
    "version_published",
    "version_withdrawn",
    "subscription_registered",
    "subscription_corrected",
    "subscription_state_changed",
    "alert_delivery_recorded",
]

NOTICE_CATEGORIES: List[str] = list(get_args(NoticeCategory))
SEVERITIES: List[str] = list(get_args(Severity))
ACTION_CODES: List[str] = list(get_args(RequiredActionCode))
NOTICE_STATUSES: List[str] = list(get_args(NoticeStatus))
VERSION_STATUSES: List[str] = list(get_args(VersionStatus))
DRAFT_STATUSES: List[str] = list(get_args(DraftStatus))
SUBSCRIPTION_STATES: List[str] = list(get_args(SubscriptionState))
ALERT_STATUSES: List[str] = list(get_args(AlertStatus))
ACTOR_ROLES: List[str] = list(get_args(ActorRole))
CHANNELS: List[str] = list(get_args(Channel))
MATCH_BASES: List[str] = list(get_args(MatchBasis))
CHANGE_REASON_CODES: List[str] = list(get_args(ChangeReasonCode))
WITHDRAWAL_REASON_CODES: List[str] = list(get_args(WithdrawalReasonCode))
CORRECTION_REASON_CODES: List[str] = list(get_args(CorrectionReasonCode))
DISCARD_REASON_CODES: List[str] = list(get_args(DiscardReasonCode))
EVENT_TYPES: List[str] = list(get_args(EventType))

REFERENCE_CATALOGS: Dict[str, List[str]] = {
    "notice_categories": NOTICE_CATEGORIES,
    "severities": SEVERITIES,
    "required_action_codes": ACTION_CODES,
    "notice_statuses": NOTICE_STATUSES,
    "notice_version_statuses": VERSION_STATUSES,
    "draft_statuses": DRAFT_STATUSES,
    "subscription_states": SUBSCRIPTION_STATES,
    "alert_statuses": ALERT_STATUSES,
    "actor_roles": ACTOR_ROLES,
    "channels": CHANNELS,
    "match_bases": MATCH_BASES,
    "change_reason_codes": CHANGE_REASON_CODES,
    "withdrawal_reason_codes": WITHDRAWAL_REASON_CODES,
    "subscription_correction_reason_codes": CORRECTION_REASON_CODES,
    "discard_reason_codes": DISCARD_REASON_CODES,
    "event_types": EVENT_TYPES,
}

SERVED_DESTINATION = "PT"
DESTINATION_RE = re.compile(r"^[A-Z]{2}$")
Instant = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

VERSION_DIGEST_FIELDS: Tuple[str, ...] = (
    "title",
    "summary",
    "notice_category",
    "severity",
    "destination_country",
    "affected_rule_set_code",
    "affected_rule_version",
    "required_action_code",
    "required_action_text",
    "action_due_local_date",
    "effective_from_local_date",
    "effective_to_local_date",
    "source_citation",
    "change_reason_code",
    "change_note",
)


# --------------------------------------------------------------------------- #
# Deterministic time / id helpers
# --------------------------------------------------------------------------- #


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    body: Dict[str, Any] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _parse_instant(value: Any) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00") if text.endswith("Z") else text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_local_date(value: Any) -> Optional[date]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        return None
    if parsed.isoformat() != text:
        return None
    return parsed


def _last_sunday_0100_utc(year: int, month: int) -> datetime:
    if month == 12:
        day = date(year, 12, 31)
    else:
        day = date(year, month + 1, 1) - timedelta(days=1)
    while day.weekday() != 6:
        day -= timedelta(days=1)
    return datetime(day.year, day.month, day.day, 1, 0, tzinfo=timezone.utc)


def _london_offset(moment: datetime) -> timezone:
    start = _last_sunday_0100_utc(moment.year, 3)
    end = _last_sunday_0100_utc(moment.year, 10)
    if start <= moment < end:
        return timezone(timedelta(hours=1))
    return timezone.utc


def _to_local_iso(moment: datetime) -> str:
    return moment.astimezone(_london_offset(moment)).isoformat()


def _local_date_of(moment: datetime) -> str:
    return moment.astimezone(_london_offset(moment)).date().isoformat()


def _version_digest(content: Dict[str, Any]) -> str:
    payload = {key: content.get(key) for key in VERSION_DIGEST_FIELDS}
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #


class ValidationFinding(BaseModel):
    code: str
    field: str
    message: str


class ValidationFindings(BaseModel):
    blocking: List[ValidationFinding] = Field(default_factory=list)
    warnings: List[ValidationFinding] = Field(default_factory=list)


class DraftContent(BaseModel):
    title: str
    summary: str
    internal_note: Optional[str] = None
    notice_category: NoticeCategory
    severity: Severity
    destination_country: str
    affected_rule_set_code: Optional[str] = None
    affected_rule_version: Optional[int] = None
    required_action_code: RequiredActionCode
    required_action_text: Optional[str] = None
    action_due_local_date: Optional[str] = None
    effective_from_local_date: str
    effective_to_local_date: Optional[str] = None
    source_citation: str
    change_reason_code: ChangeReasonCode = "initial_publication"
    change_note: Optional[str] = None


class Notice(BaseModel):
    notice_reference: str
    destination_country: str
    notice_category: NoticeCategory
    severity: Severity
    affected_rule_set_code: Optional[str] = None
    affected_rule_version: Optional[int] = None
    status: NoticeStatus = "open"
    current_version: int
    created_at: str
    updated_at: str


class NoticeVersion(BaseModel):
    version_key: str
    notice_reference: str
    version_no: int
    status: VersionStatus = "published"
    title: str
    summary: str
    internal_note: Optional[str] = None
    notice_category: NoticeCategory
    severity: Severity
    destination_country: str
    affected_rule_set_code: Optional[str] = None
    affected_rule_version: Optional[int] = None
    required_action_code: RequiredActionCode
    required_action_text: Optional[str] = None
    action_due_local_date: Optional[str] = None
    effective_from_local_date: str
    effective_to_local_date: Optional[str] = None
    source_citation: str
    change_reason_code: ChangeReasonCode = "initial_publication"
    change_note: Optional[str] = None
    published_at: str
    published_at_local: str
    published_by: str = "advisory_editor"
    draft_reference: str
    supersedes_version: Optional[int] = None
    superseded_by: Optional[int] = None
    withdrawn_at: Optional[str] = None
    withdrawal_reason_code: Optional[WithdrawalReasonCode] = None
    withdrawal_note: Optional[str] = None
    replacement_notice_reference: Optional[str] = None
    replacement_version: Optional[int] = None
    content_sha256: str


class NoticeDraft(BaseModel):
    draft_reference: str
    notice_reference: Optional[str] = None
    base_version: Optional[int] = None
    status: DraftStatus = "staged"
    material_content: DraftContent
    validation_findings: ValidationFindings = Field(default_factory=ValidationFindings)
    staged_by: str = "advisory_editor"
    created_at: str
    updated_at: str
    published_version_no: Optional[int] = None
    discard_reason_code: Optional[DiscardReasonCode] = None


class PriorReturnedReference(BaseModel):
    reference: str
    superseded_at: str
    correction_reason_code: CorrectionReasonCode


class PriorRulePin(BaseModel):
    rule_set_code: str
    rule_version: int
    superseded_at: str
    correction_reason_code: CorrectionReasonCode


class Subscription(BaseModel):
    subscription_reference: str
    consulate_returned_reference: str
    prior_returned_references: List[PriorReturnedReference] = Field(default_factory=list)
    application_reference: str
    submission_reference: Optional[str] = None
    traveler_display_name: str
    destination_country: str
    followed_rule_set_code: str
    followed_rule_version: int
    prior_followed_rule_versions: List[PriorRulePin] = Field(default_factory=list)
    state: SubscriptionState = "active"
    subscribed_at: str
    subscribed_by_role: ActorRole = "coordinator"
    state_changed_at: str
    state_changed_by_role: ActorRole = "coordinator"
    last_corrected_at: Optional[str] = None


class SubscriptionStateChange(BaseModel):
    change_key: str
    subscription_reference: str
    change_seq: int
    from_state: SubscriptionState
    to_state: SubscriptionState
    actor_role: ActorRole
    channel: Channel
    occurred_at: str
    occurred_at_local: str
    reason_note: Optional[str] = None


class SubscriptionAlert(BaseModel):
    alert_reference: str
    subscription_reference: str
    returned_reference_at_match: str
    notice_reference: str
    notice_version: int
    match_basis: MatchBasis
    matched_at: str
    matched_at_local: str
    alert_status: AlertStatus = "queued"
    prior_alert_status: Optional[AlertStatus] = None
    suppression_reason: Optional[str] = None
    delivery_recorded_at: Optional[str] = None
    delivery_note: Optional[str] = None


class NoticeEvent(BaseModel):
    event_id: str
    event_type: EventType
    notice_reference: Optional[str] = None
    notice_version: Optional[int] = None
    draft_reference: Optional[str] = None
    subscription_reference: Optional[str] = None
    at: str
    at_local: str
    actor_role: ActorRole = "office_staff"
    reason_code: Optional[str] = None
    note: Optional[str] = None


# --------------------------------------------------------------------------- #
# Opening fixtures (published notices, no subscription, no alert)
# --------------------------------------------------------------------------- #

_OPENING_SPECS: List[Dict[str, Any]] = [
    {
        "notice_reference": "NT-2026-0001",
        "draft_reference": "DRF-2026-0001",
        "published_at": "2026-07-06T09:30:00Z",
        "title": "Portugal requires travel medical insurance cover of EUR 30,000",
        "summary": "Travel medical insurance covering at least EUR 30,000 is required for entry to Portugal for the whole trip.",
        "internal_note": "Consulate circular 14/2026, filed by the advisory editor.",
        "notice_category": "travel_medical_insurance",
        "severity": "action_required",
        "required_action_code": "obtain_new_insurance",
        "required_action_text": "Buy a travel medical policy covering at least EUR 30,000 for the whole trip.",
        "action_due_local_date": "2026-08-05",
        "effective_from_local_date": "2026-07-01",
        "effective_to_local_date": "2026-09-30",
        "source_citation": "Consulate circular 14/2026",
        "change_note": None,
    },
    {
        "notice_reference": "NT-2026-0002",
        "draft_reference": "DRF-2026-0002",
        "published_at": "2026-07-13T08:15:00Z",
        "title": "Portugal consulate lodgement counter hours change from 15 June",
        "summary": "The consulate lodgement counter closes at 12:30 on Fridays; travellers should book a morning slot.",
        "internal_note": "Consulate notice 09/2026, transcribed by the advisory editor.",
        "notice_category": "appointment_or_lodgement_procedure",
        "severity": "information",
        "required_action_code": "no_action",
        "required_action_text": None,
        "action_due_local_date": None,
        "effective_from_local_date": "2026-06-15",
        "effective_to_local_date": None,
        "source_citation": "Consulate notice 09/2026",
        "change_note": None,
    },
]


def _opening_data() -> Dict[str, Dict[str, Any]]:
    notices: Dict[str, Notice] = {}
    versions: Dict[str, NoticeVersion] = {}
    drafts: Dict[str, NoticeDraft] = {}
    for spec in _OPENING_SPECS:
        nref = spec["notice_reference"]
        published_at = spec["published_at"]
        published_dt = _parse_instant(published_at)
        content: Dict[str, Any] = {key: spec[key] for key in VERSION_DIGEST_FIELDS if key in spec}
        content["destination_country"] = SERVED_DESTINATION
        content["affected_rule_set_code"] = None
        content["affected_rule_version"] = None
        content["change_reason_code"] = "initial_publication"
        digest = _version_digest(content)
        version = NoticeVersion(
            version_key=f"{nref}:1",
            notice_reference=nref,
            version_no=1,
            status="published",
            title=spec["title"],
            summary=spec["summary"],
            internal_note=spec["internal_note"],
            notice_category=spec["notice_category"],
            severity=spec["severity"],
            destination_country=SERVED_DESTINATION,
            affected_rule_set_code=None,
            affected_rule_version=None,
            required_action_code=spec["required_action_code"],
            required_action_text=spec["required_action_text"],
            action_due_local_date=spec["action_due_local_date"],
            effective_from_local_date=spec["effective_from_local_date"],
            effective_to_local_date=spec["effective_to_local_date"],
            source_citation=spec["source_citation"],
            change_reason_code="initial_publication",
            change_note=None,
            published_at=published_at,
            published_at_local=_to_local_iso(published_dt),
            published_by="advisory_editor",
            draft_reference=spec["draft_reference"],
            content_sha256=digest,
        )
        versions[version.version_key] = version
        notices[nref] = Notice(
            notice_reference=nref,
            destination_country=SERVED_DESTINATION,
            notice_category=spec["notice_category"],
            severity=spec["severity"],
            affected_rule_set_code=None,
            affected_rule_version=None,
            status="open",
            current_version=1,
            created_at=published_at,
            updated_at=published_at,
        )
        drafts[spec["draft_reference"]] = NoticeDraft(
            draft_reference=spec["draft_reference"],
            notice_reference=None,
            base_version=None,
            status="published",
            material_content=DraftContent(
                title=spec["title"],
                summary=spec["summary"],
                internal_note=spec["internal_note"],
                notice_category=spec["notice_category"],
                severity=spec["severity"],
                destination_country=SERVED_DESTINATION,
                affected_rule_set_code=None,
                affected_rule_version=None,
                required_action_code=spec["required_action_code"],
                required_action_text=spec["required_action_text"],
                action_due_local_date=spec["action_due_local_date"],
                effective_from_local_date=spec["effective_from_local_date"],
                effective_to_local_date=spec["effective_to_local_date"],
                source_citation=spec["source_citation"],
                change_reason_code="initial_publication",
                change_note=None,
            ),
            validation_findings=ValidationFindings(),
            staged_by="advisory_editor",
            created_at=published_at,
            updated_at=published_at,
            published_version_no=1,
            discard_reason_code=None,
        )
    return {"notices": notices, "notice_versions": versions, "drafts": drafts}


# --------------------------------------------------------------------------- #
# State model
# --------------------------------------------------------------------------- #


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    notices: Dict[str, Notice] = Field(default_factory=lambda: _opening_data()["notices"])
    notice_versions: Dict[str, NoticeVersion] = Field(
        default_factory=lambda: _opening_data()["notice_versions"]
    )
    drafts: Dict[str, NoticeDraft] = Field(default_factory=lambda: _opening_data()["drafts"])
    subscriptions: Dict[str, Subscription] = Field(default_factory=dict)
    state_changes: Dict[str, SubscriptionStateChange] = Field(default_factory=dict)
    alerts: Dict[str, SubscriptionAlert] = Field(default_factory=dict)
    events: Dict[str, NoticeEvent] = Field(default_factory=dict)


AUTHORING_POLICY: Dict[str, Any] = {
    "seed": ["/notices", "/notice_versions", "/drafts"],
    "advance": [],
    "protected": [
        "/notices/*/notice_reference",
        "/notice_versions/*/version_key",
        "/notice_versions/*/notice_reference",
        "/notice_versions/*/version_no",
        "/notice_versions/*/content_sha256",
        "/notice_versions/*/published_at",
        "/drafts/*/draft_reference",
    ],
    "collections": {
        "/notices": {"key": "notice_reference"},
        "/notice_versions": {"key": "version_key"},
        "/drafts": {"key": "draft_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot check: links between notices, versions, subscriptions, alerts."""
    notices = after.get("notices") or {}
    versions = after.get("notice_versions") or {}
    subscriptions = after.get("subscriptions") or {}
    alerts = after.get("alerts") or {}
    changes = after.get("state_changes") or {}

    for key, version in versions.items():
        nref = version.get("notice_reference")
        if nref not in notices:
            raise ValueError(
                f"notice_versions[{key}].notice_reference '{nref}' does not exist in /notices; "
                "use an existing notice reference or add the notice row first"
            )
        expected = f"{nref}:{version.get('version_no')}"
        if key != expected:
            raise ValueError(
                f"notice_versions key '{key}' must equal '{expected}' (notice_reference:version_no)"
            )

    for nref, notice in notices.items():
        current = notice.get("current_version")
        key = f"{nref}:{current}"
        if key not in versions:
            raise ValueError(
                f"notices[{nref}].current_version {current} has no row in /notice_versions "
                f"(expected key '{key}')"
            )
        if notice.get("status") == "open" and versions[key].get("status") == "withdrawn":
            raise ValueError(
                f"notices[{nref}].status 'open' conflicts with withdrawn current version {current}"
            )

    seen: Dict[str, str] = {}
    for sref, sub in subscriptions.items():
        if sub.get("subscription_reference") != sref:
            raise ValueError(
                f"subscriptions key '{sref}' must equal subscription_reference "
                f"'{sub.get('subscription_reference')}'"
            )
        keys = [sub.get("consulate_returned_reference")]
        keys.extend(item.get("reference") for item in sub.get("prior_returned_references") or [])
        for reference in keys:
            if reference in seen and seen[reference] != sref:
                raise ValueError(
                    f"consulate returned reference '{reference}' is used by subscriptions "
                    f"{seen[reference]} and {sref}; each returned reference follows one trip"
                )
            seen[reference] = sref
        if sub.get("consulate_returned_reference") in (
            sub.get("application_reference"),
            sub.get("submission_reference"),
        ):
            raise ValueError(
                f"subscriptions[{sref}].consulate_returned_reference must differ from the "
                "application and submission references"
            )

    for aref, alert in alerts.items():
        sref = alert.get("subscription_reference")
        if sref not in subscriptions:
            raise ValueError(
                f"alerts[{aref}].subscription_reference '{sref}' does not exist in /subscriptions"
            )
        key = f"{alert.get('notice_reference')}:{alert.get('notice_version')}"
        if key not in versions:
            raise ValueError(
                f"alerts[{aref}] points at notice version '{key}' which is not in /notice_versions"
            )

    for cref, change in changes.items():
        sref = change.get("subscription_reference")
        if sref not in subscriptions:
            raise ValueError(
                f"state_changes[{cref}].subscription_reference '{sref}' does not exist in /subscriptions"
            )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class AdvisoryWire:
    """Advisory editor's notice registry, subscription service and alert ledger."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------- internals ---------------------------- #

    def _now(self) -> datetime:
        moment = _parse_instant(self.config.current_time)
        if moment is None:
            moment = datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
        return moment

    def _now_text(self) -> str:
        return self.config.current_time

    def _today_local(self) -> str:
        return _local_date_of(self._now())

    def _alloc(self, prefix: str, width: int, keys: Any) -> str:
        pattern = re.compile("^" + re.escape(prefix) + r"(\d+)$")
        best = 0
        for key in list(keys):
            match = pattern.match(key)
            if match:
                best = max(best, int(match.group(1)))
        number = best + 1
        candidate = f"{prefix}{number:0{width}d}"
        while candidate in keys:
            number += 1
            candidate = f"{prefix}{number:0{width}d}"
        return candidate

    def _event(
        self,
        event_type: str,
        *,
        notice_reference: Optional[str] = None,
        notice_version: Optional[int] = None,
        draft_reference: Optional[str] = None,
        subscription_reference: Optional[str] = None,
        actor_role: str = "office_staff",
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
    ) -> NoticeEvent:
        moment = self._now()
        event = NoticeEvent(
            event_id=self._alloc("EVT-", 6, self.config.events.keys()),
            event_type=event_type,
            notice_reference=notice_reference,
            notice_version=notice_version,
            draft_reference=draft_reference,
            subscription_reference=subscription_reference,
            at=self._now_text(),
            at_local=_to_local_iso(moment),
            actor_role=actor_role,
            reason_code=reason_code,
            note=note,
        )
        self.config.events[event.event_id] = event
        return event

    def _page_args(
        self, page: Optional[int], page_size: Optional[int]
    ) -> Tuple[int, int, Optional[dict]]:
        if page is not None and (not isinstance(page, int) or isinstance(page, bool)):
            return 1, 20, _err("invalid_parameter", "page must be an integer.", "page")
        if page_size is not None and (not isinstance(page_size, int) or isinstance(page_size, bool)):
            return 1, 20, _err("invalid_parameter", "page_size must be an integer.", "page_size")
        current_page = 1 if page is None else max(1, page)
        size = 20 if page_size is None else page_size
        size = max(1, min(100, size))
        return current_page, size, None

    def _make_content(self, raw: Dict[str, Any]) -> Tuple[Optional[DraftContent], Optional[dict]]:
        def bad(field: str, message: str, code: str = "invalid_parameter"):
            return None, _err(code, message, field)

        title = raw.get("title")
        if not isinstance(title, str) or not title.strip():
            return bad("title", "title must be a non-empty string.")
        summary = raw.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            return bad("summary", "summary must be a non-empty string.")
        internal_note = raw.get("internal_note")
        if internal_note is not None and not isinstance(internal_note, str):
            return bad("summary_note", "summary_note must be a string when supplied.")
        category = raw.get("notice_category")
        if not isinstance(category, str) or category not in NOTICE_CATEGORIES:
            return bad("notice_category", "notice_category must be one of the published notice categories.")
        severity = raw.get("severity")
        if not isinstance(severity, str) or severity not in SEVERITIES:
            return bad("severity", "severity must be information, action_required or urgent.")
        destination = raw.get("destination_country")
        if not isinstance(destination, str) or not DESTINATION_RE.match(destination):
            return bad(
                "destination_country",
                "destination_country must be an uppercase ISO 3166-1 alpha-2 code.",
            )
        if destination != SERVED_DESTINATION:
            return bad(
                "destination_country",
                f"This office publishes notices for {SERVED_DESTINATION} only.",
                "unsupported_destination",
            )
        rule_set = raw.get("affected_rule_set_code")
        if rule_set is not None and (not isinstance(rule_set, str) or not rule_set.strip()):
            return bad(
                "affected_rule_set_code",
                "affected_rule_set_code must be a non-empty string when supplied.",
            )
        rule_version = raw.get("affected_rule_version")
        if rule_version is not None and (
            not isinstance(rule_version, int) or isinstance(rule_version, bool) or rule_version < 1
        ):
            return bad(
                "affected_rule_version",
                "affected_rule_version must be a positive integer when supplied.",
            )
        action_code = raw.get("required_action_code")
        if not isinstance(action_code, str) or action_code not in ACTION_CODES:
            return bad(
                "required_action_code",
                "required_action_code must be one of the published required-action codes.",
            )
        action_text = raw.get("required_action_text")
        if action_text is not None and not isinstance(action_text, str):
            return bad("required_action_text", "required_action_text must be a string when supplied.")
        parsed: Dict[str, Optional[str]] = {}
        for field_name, required in (
            ("effective_from_local_date", True),
            ("effective_to_local_date", False),
            ("action_due_local_date", False),
        ):
            value = raw.get(field_name)
            if value is None:
                if required:
                    return bad(
                        field_name,
                        f"{field_name} is required as a YYYY-MM-DD Europe/London local date.",
                    )
                parsed[field_name] = None
                continue
            as_date = _parse_local_date(value)
            if as_date is None:
                return bad(
                    field_name,
                    f"{field_name} must be a YYYY-MM-DD Europe/London local date.",
                )
            parsed[field_name] = as_date.isoformat()
        citation = raw.get("source_citation")
        if not isinstance(citation, str) or not citation.strip():
            return bad("source_citation", "source_citation must be a non-empty string.")
        reason = raw.get("change_reason_code")
        if reason is None:
            reason = "initial_publication"
        if not isinstance(reason, str) or reason not in CHANGE_REASON_CODES:
            return bad(
                "change_reason_code",
                "change_reason_code must be one of the published change-reason codes.",
            )
        change_note = raw.get("change_note")
        if change_note is not None and not isinstance(change_note, str):
            return bad("change_note", "change_note must be a string when supplied.")
        content = DraftContent(
            title=title,
            summary=summary,
            internal_note=internal_note,
            notice_category=category,
            severity=severity,
            destination_country=destination,
            affected_rule_set_code=rule_set,
            affected_rule_version=rule_version,
            required_action_code=action_code,
            required_action_text=action_text,
            action_due_local_date=parsed["action_due_local_date"],
            effective_from_local_date=parsed["effective_from_local_date"] or "",
            effective_to_local_date=parsed["effective_to_local_date"],
            source_citation=citation,
            change_reason_code=reason,
            change_note=change_note,
        )
        return content, None

    def _findings(self, content: DraftContent, is_revision: bool) -> ValidationFindings:
        blocking: List[ValidationFinding] = []
        warnings: List[ValidationFinding] = []
        start = content.effective_from_local_date
        end = content.effective_to_local_date
        due = content.action_due_local_date
        if end is not None and start is not None and end < start:
            blocking.append(
                ValidationFinding(
                    code="effective_to_before_from",
                    field="effective_to_local_date",
                    message=(
                        f"effective_to_local_date {end} must not precede effective_from_local_date "
                        f"{start}; use an end date on or after the start date or omit it for open-ended."
                    ),
                )
            )
        if (content.affected_rule_set_code is None) != (content.affected_rule_version is None):
            blocking.append(
                ValidationFinding(
                    code="rule_binding_incomplete",
                    field="affected_rule_version",
                    message=(
                        "affected_rule_set_code and affected_rule_version must both be supplied for a "
                        "rule-bound notice, or both omitted for a destination-wide notice."
                    ),
                )
            )
        if content.required_action_code != "no_action":
            if not (content.required_action_text or "").strip():
                blocking.append(
                    ValidationFinding(
                        code="action_text_required",
                        field="required_action_text",
                        message=(
                            f"required_action_text is mandatory when required_action_code is "
                            f"'{content.required_action_code}'."
                        ),
                    )
                )
            if due is not None and end is not None and due > end:
                blocking.append(
                    ValidationFinding(
                        code="action_due_after_effective_to",
                        field="action_due_local_date",
                        message=(
                            f"action_due_local_date {due} must not fall after effective_to_local_date "
                            f"{end}; move the due date inside the effective window or omit the end date."
                        ),
                    )
                )
        if is_revision and not (content.change_note or "").strip():
            blocking.append(
                ValidationFinding(
                    code="change_note_required",
                    field="change_note",
                    message="change_note is mandatory when revising an existing notice.",
                )
            )
        if due is not None and start is not None and due < start:
            warnings.append(
                ValidationFinding(
                    code="action_due_before_effective_from",
                    field="action_due_local_date",
                    message=(
                        f"The action due date {due} precedes the effective date {start}; confirm the "
                        "consulate's deadline."
                    ),
                )
            )
        if due is not None and due < self._today_local():
            warnings.append(
                ValidationFinding(
                    code="action_due_in_past",
                    field="action_due_local_date",
                    message=f"The action due date {due} is already in the past in Europe/London.",
                )
            )
        if content.severity in ("action_required", "urgent") and content.required_action_code == "no_action":
            warnings.append(
                ValidationFinding(
                    code="severity_without_action",
                    field="required_action_code",
                    message=(
                        f"severity '{content.severity}' normally carries a required action; "
                        "required_action_code is no_action."
                    ),
                )
            )
        return ValidationFindings(blocking=blocking, warnings=warnings)

    def _version(self, notice_reference: str, version_no: int) -> Optional[NoticeVersion]:
        return self.config.notice_versions.get(f"{notice_reference}:{version_no}")

    def _resolve_subscription(
        self, subscription_reference: Optional[str], consulate_returned_reference: Optional[str]
    ) -> Tuple[Optional[Subscription], Optional[dict]]:
        if subscription_reference is None and consulate_returned_reference is None:
            return None, _err(
                "missing_parameter",
                "Supply subscription_reference or consulate_returned_reference.",
                "subscription_reference",
            )
        if subscription_reference is not None and consulate_returned_reference is not None:
            return None, _err(
                "conflicting_arguments",
                "Supply either subscription_reference or consulate_returned_reference, not both.",
                "consulate_returned_reference",
            )
        if subscription_reference is not None:
            if not isinstance(subscription_reference, str):
                return None, _err(
                    "invalid_parameter", "subscription_reference must be a string.", "subscription_reference"
                )
            found = self.config.subscriptions.get(subscription_reference)
            if found is None:
                return None, _err(
                    "unknown_subscription",
                    f"Subscription {subscription_reference} was not found.",
                    "subscription_reference",
                )
            return found, None
        if not isinstance(consulate_returned_reference, str) or not consulate_returned_reference.strip():
            return None, _err(
                "invalid_parameter",
                "consulate_returned_reference must be a non-empty string.",
                "consulate_returned_reference",
            )
        for sub in self.config.subscriptions.values():
            if sub.consulate_returned_reference == consulate_returned_reference:
                return sub, None
        for sub in self.config.subscriptions.values():
            for prior in sub.prior_returned_references:
                if prior.reference == consulate_returned_reference:
                    return sub, None
        return None, _err(
            "unknown_subscription",
            f"No subscription follows returned reference {consulate_returned_reference}.",
            "consulate_returned_reference",
        )

    def _alerts_for(self, subscription_reference: str) -> List[SubscriptionAlert]:
        rows = [
            alert
            for alert in self.config.alerts.values()
            if alert.subscription_reference == subscription_reference
        ]
        rows.sort(key=lambda item: (item.matched_at, item.alert_reference))
        return rows

    def _action_status(self, version: NoticeVersion) -> str:
        if version.status == "withdrawn":
            return "withdrawn"
        if version.required_action_code == "no_action":
            return "none"
        due = version.action_due_local_date
        if due is not None and due < self._today_local():
            return "overdue"
        return "outstanding"

    def _actions_for(self, subscription_reference: str) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        for alert in self._alerts_for(subscription_reference):
            version = self._version(alert.notice_reference, alert.notice_version)
            if version is None or version.status == "withdrawn":
                continue
            if version.required_action_code == "no_action":
                continue
            rows.append(
                {
                    "notice_reference": version.notice_reference,
                    "notice_version": version.version_no,
                    "required_action_code": version.required_action_code,
                    "required_action_text": version.required_action_text,
                    "action_due_local_date": version.action_due_local_date,
                    "action_status": self._action_status(version),
                }
            )
        return rows

    def _version_staff_dict(self, version: NoticeVersion) -> Dict[str, Any]:
        payload = version.model_dump()
        payload.pop("version_key", None)
        payload["matched_alert_count"] = sum(
            1
            for alert in self.config.alerts.values()
            if alert.notice_reference == version.notice_reference
            and alert.notice_version == version.version_no
        )
        return payload

    def _draft_dict(self, draft: NoticeDraft) -> Dict[str, Any]:
        return draft.model_dump()

    def _subscription_dict(self, sub: Subscription) -> Dict[str, Any]:
        payload = sub.model_dump()
        alerts = self._alerts_for(sub.subscription_reference)
        payload["alerts"] = [alert.model_dump() for alert in alerts]
        changes = [
            change
            for change in self.config.state_changes.values()
            if change.subscription_reference == sub.subscription_reference
        ]
        changes.sort(key=lambda item: item.change_seq)
        payload["state_changes"] = [change.model_dump() for change in changes]
        payload["actions"] = self._actions_for(sub.subscription_reference)
        return payload

    # ===== public tools ===== #

    @tool
    def get_reference_data(self, catalog: Optional[str] = None) -> dict:
        """Return every closed catalog, format and matching-policy value AdvisoryWire enforces.

        Args:
            catalog: Optional single catalog key (for example notice_categories,
                required_action_codes, alert_statuses, withdrawal_reason_codes); omit to
                return every catalog plus the format and policy block.

        Returns:
            A dict holding the requested catalog under its own key, or all catalogs plus
            `formats` and `policy` when no key is given.
        """
        if catalog is not None:
            if not isinstance(catalog, str) or catalog not in REFERENCE_CATALOGS:
                return _err(
                    "unknown_catalog",
                    f"Catalog {catalog!r} is not part of the reference data.",
                    "catalog",
                )
            return {catalog: list(REFERENCE_CATALOGS[catalog])}
        payload: Dict[str, Any] = {
            key: list(value) for key, value in REFERENCE_CATALOGS.items()
        }
        payload["formats"] = {
            "destination_country": "ISO 3166-1 alpha-2",
            "local_date": "YYYY-MM-DD Europe/London",
            "instant": "ISO 8601 UTC with local_rendering",
            "notice_reference": "NT-YYYY-NNNN",
            "draft_reference": "DRF-YYYY-NNNN",
            "subscription_reference": "SUB-YYYY-NNNN",
            "alert_reference": "ALR-YYYY-NNNN",
            "event_id": "EVT-NNNNNN",
        }
        payload["policy"] = {
            "matching": (
                "destination equality AND (destination-wide OR affected_rule_version equals "
                "followed_rule_version)"
            ),
            "matching_time": "publication only, no retroactive backfill",
            "subscriptions_per_returned_reference": "one",
            "pause_authority": "only actor_role traveler may pause or resume",
            "served_destinations": [SERVED_DESTINATION],
            "currency": "notices quote published EUR figures as text only; no conversion",
        }
        return payload

    @tool
    def search_notices(
        self,
        destination_country: Optional[str] = None,
        notice_category: Optional[str] = None,
        severity: Optional[str] = None,
        status: Optional[str] = None,
        affected_rule_version: Optional[int] = None,
        destination_wide_only: bool = False,
        required_action_code: Optional[str] = None,
        window_from_local_date: Optional[str] = None,
        window_to_local_date: Optional[str] = None,
        published_from: Optional[Instant] = None,
        published_to: Optional[Instant] = None,
        query: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Search published notices by destination, category, status, rule binding, window or text.

        Args:
            destination_country: ISO 3166-1 alpha-2 destination, for example PT.
            notice_category: A notice_category code from get_reference_data.
            severity: information, action_required or urgent.
            status: open or withdrawn.
            affected_rule_version: Only notices whose current version is bound to this rule version.
            destination_wide_only: When true, only notices whose current version has no rule binding.
            required_action_code: Only notices whose current version carries this action code.
            window_from_local_date: YYYY-MM-DD Europe/London start of the effective-overlap range.
            window_to_local_date: YYYY-MM-DD Europe/London inclusive end of the overlap range.
            published_from: UTC ISO 8601 instant; keep notices with a version published at/after it.
            published_to: UTC ISO 8601 instant; keep notices with a version published at/before it.
            query: Case-insensitive substring of the current version title or summary.
            page: 1-based page number, default 1.
            page_size: Rows per page, default 20, maximum 100.

        Returns:
            A dict with page, page_size, total and items; each item summarises a notice with its
            current version, effective window, required action and status, newest updated first.
        """
        current_page, size, page_err = self._page_args(page, page_size)
        if page_err is not None:
            return page_err
        for value, name, catalog in (
            (notice_category, "notice_category", NOTICE_CATEGORIES),
            (severity, "severity", SEVERITIES),
            (status, "status", NOTICE_STATUSES),
            (required_action_code, "required_action_code", ACTION_CODES),
        ):
            if value is not None and (not isinstance(value, str) or value not in catalog):
                return _err("invalid_parameter", f"{name} is not a published value.", name)
        if affected_rule_version is not None and (
            not isinstance(affected_rule_version, int)
            or isinstance(affected_rule_version, bool)
            or affected_rule_version < 1
        ):
            return _err(
                "invalid_parameter",
                "affected_rule_version must be a positive integer.",
                "affected_rule_version",
            )
        if destination_country is not None and (
            not isinstance(destination_country, str) or not DESTINATION_RE.match(destination_country)
        ):
            return _err(
                "invalid_parameter",
                "destination_country must be an uppercase ISO 3166-1 alpha-2 code.",
                "destination_country",
            )
        if not isinstance(destination_wide_only, bool):
            return _err(
                "invalid_parameter",
                "destination_wide_only must be a boolean.",
                "destination_wide_only",
            )
        bounds: Dict[str, Optional[date]] = {}
        for value, name in (
            (window_from_local_date, "window_from_local_date"),
            (window_to_local_date, "window_to_local_date"),
        ):
            if value is None:
                bounds[name] = None
                continue
            parsed = _parse_local_date(value)
            if parsed is None:
                return _err(
                    "invalid_parameter",
                    f"{name} must be a YYYY-MM-DD Europe/London local date.",
                    name,
                )
            bounds[name] = parsed
        if (
            bounds["window_from_local_date"] is not None
            and bounds["window_to_local_date"] is not None
            and bounds["window_to_local_date"] < bounds["window_from_local_date"]
        ):
            return _err(
                "invalid_filter",
                "window_to_local_date must not be before window_from_local_date.",
                "window_to_local_date",
            )
        instants: Dict[str, Optional[datetime]] = {}
        for value, name in ((published_from, "published_from"), (published_to, "published_to")):
            if value is None:
                instants[name] = None
                continue
            parsed_instant = _parse_instant(value)
            if parsed_instant is None:
                return _err(
                    "invalid_parameter",
                    f"{name} must be an ISO 8601 date-time instant.",
                    name,
                )
            instants[name] = parsed_instant
        if (
            instants["published_from"] is not None
            and instants["published_to"] is not None
            and instants["published_to"] < instants["published_from"]
        ):
            return _err(
                "invalid_filter",
                "published_to must not precede published_from.",
                "published_to",
            )
        needle = query.lower() if isinstance(query, str) and query.strip() else None

        rows: List[Tuple[str, Dict[str, Any]]] = []
        for notice in self.config.notices.values():
            version = self._version(notice.notice_reference, notice.current_version)
            if version is None:
                continue
            if destination_country is not None and notice.destination_country != destination_country:
                continue
            if notice_category is not None and notice.notice_category != notice_category:
                continue
            if severity is not None and notice.severity != severity:
                continue
            if status is not None and notice.status != status:
                continue
            if affected_rule_version is not None and notice.affected_rule_version != affected_rule_version:
                continue
            if destination_wide_only and notice.affected_rule_version is not None:
                continue
            if required_action_code is not None and version.required_action_code != required_action_code:
                continue
            if bounds["window_from_local_date"] is not None and version.effective_to_local_date is not None:
                if version.effective_to_local_date < bounds["window_from_local_date"].isoformat():
                    continue
            if bounds["window_to_local_date"] is not None:
                if version.effective_from_local_date > bounds["window_to_local_date"].isoformat():
                    continue
            if instants["published_from"] is not None or instants["published_to"] is not None:
                matched_publish = False
                for candidate in self.config.notice_versions.values():
                    if candidate.notice_reference != notice.notice_reference:
                        continue
                    moment = _parse_instant(candidate.published_at)
                    if moment is None:
                        continue
                    if instants["published_from"] is not None and moment < instants["published_from"]:
                        continue
                    if instants["published_to"] is not None and moment > instants["published_to"]:
                        continue
                    matched_publish = True
                    break
                if not matched_publish:
                    continue
            if needle is not None:
                haystack = f"{version.title}\n{version.summary}".lower()
                if needle not in haystack:
                    continue
            rows.append(
                (
                    notice.notice_reference,
                    {
                        "notice_reference": notice.notice_reference,
                        "current_version": notice.current_version,
                        "title": version.title,
                        "notice_category": notice.notice_category,
                        "severity": notice.severity,
                        "destination_country": notice.destination_country,
                        "affected_rule_set_code": notice.affected_rule_set_code,
                        "affected_rule_version": notice.affected_rule_version,
                        "required_action_code": version.required_action_code,
                        "effective_from_local_date": version.effective_from_local_date,
                        "effective_to_local_date": version.effective_to_local_date,
                        "status": notice.status,
                        "published_at": version.published_at,
                        "updated_at": notice.updated_at,
                    },
                )
            )
        rows.sort(key=lambda pair: (pair[1]["updated_at"], pair[0]), reverse=True)
        total = len(rows)
        start = (current_page - 1) * size
        return {
            "page": current_page,
            "page_size": size,
            "total": total,
            "items": [row for _, row in rows[start : start + size]],
        }

    @tool
    def get_notice(self, notice_reference: str) -> dict:
        """Read one notice with every immutable version, supersession pointers and alert counts.

        Args:
            notice_reference: Notice identity NT-YYYY-NNNN from search_notices or a publication result.

        Returns:
            A dict with the notice header, current_version and a versions array ordered by version_no,
            each carrying its full staff fields plus matched_alert_count.
        """
        if not isinstance(notice_reference, str) or not notice_reference.strip():
            return _err(
                "invalid_parameter",
                "notice_reference must be a non-empty string.",
                "notice_reference",
            )
        notice = self.config.notices.get(notice_reference)
        if notice is None:
            return _err(
                "unknown_notice_reference",
                f"Notice {notice_reference} was not found.",
                "notice_reference",
            )
        versions = [
            version
            for version in self.config.notice_versions.values()
            if version.notice_reference == notice.notice_reference
        ]
        versions.sort(key=lambda item: item.version_no)
        payload = notice.model_dump()
        payload["versions"] = [self._version_staff_dict(version) for version in versions]
        return payload

    @tool
    def create_notice_draft(
        self,
        title: str,
        summary: str,
        notice_category: str,
        severity: str,
        destination_country: str,
        required_action_code: str,
        effective_from_local_date: str,
        source_citation: str,
        summary_note: Optional[str] = None,
        affected_rule_set_code: Optional[str] = None,
        affected_rule_version: Optional[int] = None,
        required_action_text: Optional[str] = None,
        action_due_local_date: Optional[str] = None,
        effective_to_local_date: Optional[str] = None,
        change_reason_code: Optional[str] = None,
        change_note: Optional[str] = None,
        notice_reference: Optional[str] = None,
        base_version: Optional[int] = None,
    ) -> dict:
        """Stage a new notice draft or a revision of an existing notice, with validation findings.

        Args:
            title: Short headline of the change.
            summary: Traveler-safe wording; the only prose the traveler window read exposes.
            notice_category: A notice_category code from get_reference_data.
            severity: information, action_required or urgent.
            destination_country: Uppercase ISO 3166-1 alpha-2 destination; PT is served here.
            required_action_code: A required_action_code from get_reference_data.
            effective_from_local_date: YYYY-MM-DD Europe/London date the change applies from.
            source_citation: Free text naming the consulate instruction or rule instrument.
            summary_note: Optional staff-only internal note; never shown to travelers.
            affected_rule_set_code: Rule set code, supplied together with affected_rule_version.
            affected_rule_version: Rule version, supplied together with affected_rule_set_code.
            required_action_text: Action wording; mandatory when the action code is not no_action.
            action_due_local_date: YYYY-MM-DD Europe/London action deadline, or omit for none.
            effective_to_local_date: YYYY-MM-DD inclusive end date, or omit for open-ended.
            change_reason_code: Defaults to initial_publication; a revision needs another code.
            change_note: What changed against the base version; mandatory when revising.
            notice_reference: Existing notice being revised; omit to stage a new notice.
            base_version: The notice's current version being revised; required with notice_reference.

        Returns:
            The staged draft with draft_reference and validation_findings.blocking/warnings; blocking
            findings must be fixed by update_notice_draft before publication.
        """
        if (notice_reference is None) != (base_version is None):
            return _err(
                "invalid_parameter",
                "notice_reference and base_version must be supplied together for a revision.",
                "base_version" if notice_reference is not None else "notice_reference",
            )
        if base_version is not None and (
            not isinstance(base_version, int) or isinstance(base_version, bool) or base_version < 1
        ):
            return _err("invalid_parameter", "base_version must be a positive integer.", "base_version")
        is_revision = notice_reference is not None
        if is_revision:
            if not isinstance(notice_reference, str) or notice_reference not in self.config.notices:
                return _err(
                    "unknown_notice_reference",
                    f"Notice {notice_reference} was not found.",
                    "notice_reference",
                )
            notice = self.config.notices[notice_reference]
            if notice.status != "open":
                return _err(
                    "notice_not_open",
                    f"Notice {notice_reference} is {notice.status}; republish the change as a new notice.",
                    "notice_reference",
                )
            if base_version != notice.current_version:
                return _err(
                    "base_version_stale",
                    f"Notice {notice_reference} is now at version {notice.current_version}; "
                    "re-stage the draft against the current version.",
                    "base_version",
                )
        raw = {
            "title": title,
            "summary": summary,
            "internal_note": summary_note,
            "notice_category": notice_category,
            "severity": severity,
            "destination_country": destination_country,
            "affected_rule_set_code": affected_rule_set_code,
            "affected_rule_version": affected_rule_version,
            "required_action_code": required_action_code,
            "required_action_text": required_action_text,
            "action_due_local_date": action_due_local_date,
            "effective_from_local_date": effective_from_local_date,
            "effective_to_local_date": effective_to_local_date,
            "source_citation": source_citation,
            "change_reason_code": change_reason_code,
            "change_note": change_note,
        }
        content, content_err = self._make_content(raw)
        if content_err is not None:
            return content_err
        assert content is not None
        findings = self._findings(content, is_revision)
        draft_reference = self._alloc(
            f"DRF-{self._today_local()[:4]}-", 4, self.config.drafts.keys()
        )
        draft = NoticeDraft(
            draft_reference=draft_reference,
            notice_reference=notice_reference,
            base_version=base_version,
            status="staged",
            material_content=content,
            validation_findings=findings,
            staged_by="advisory_editor",
            created_at=self._now_text(),
            updated_at=self._now_text(),
        )
        self.config.drafts[draft_reference] = draft
        self._event(
            "draft_created",
            notice_reference=notice_reference,
            draft_reference=draft_reference,
            actor_role="office_staff",
            reason_code=content.change_reason_code,
            note=(
                f"Draft staged for {'revision of ' + notice_reference if is_revision else 'a new notice'}"
                f"; {len(findings.blocking)} blocking findings."
            ),
        )
        return self._draft_dict(draft)

    @tool
    def update_notice_draft(
        self,
        draft_reference: str,
        title: str,
        summary: str,
        notice_category: str,
        severity: str,
        destination_country: str,
        required_action_code: str,
        effective_from_local_date: str,
        source_citation: str,
        summary_note: Optional[str] = None,
        affected_rule_set_code: Optional[str] = None,
        affected_rule_version: Optional[int] = None,
        required_action_text: Optional[str] = None,
        action_due_local_date: Optional[str] = None,
        effective_to_local_date: Optional[str] = None,
        change_reason_code: Optional[str] = None,
        change_note: Optional[str] = None,
        notice_reference: Optional[str] = None,
        base_version: Optional[int] = None,
    ) -> dict:
        """Replace a staged draft's material content wholesale and re-validate it.

        Args:
            draft_reference: Staged draft to replace, from create_notice_draft or list_notice_drafts.
            title: Short headline of the change.
            summary: Traveler-safe wording of the change.
            notice_category: A notice_category code from get_reference_data.
            severity: information, action_required or urgent.
            destination_country: Uppercase ISO 3166-1 alpha-2 destination; PT is served here.
            required_action_code: A required_action_code from get_reference_data.
            effective_from_local_date: YYYY-MM-DD Europe/London date the change applies from.
            source_citation: Free text naming the consulate instruction or rule instrument.
            summary_note: Optional staff-only note; omit to clear it.
            affected_rule_set_code: Rule set code, supplied with affected_rule_version.
            affected_rule_version: Rule version, supplied with affected_rule_set_code.
            required_action_text: Action wording; mandatory when the action code is not no_action.
            action_due_local_date: YYYY-MM-DD Europe/London due date, or omit for none.
            effective_to_local_date: YYYY-MM-DD inclusive end date, or omit for open-ended.
            change_reason_code: A change_reason_code; defaults to initial_publication.
            change_note: What changed against the base version; mandatory when revising.
            notice_reference: Revision target notice; omit to make the draft a new notice.
            base_version: Revision target's current version; required with notice_reference.

        Returns:
            The replaced draft with draft_reference, updated_at and recomputed
            validation_findings.blocking/warnings; blocking findings stop publication.
        """
        if not isinstance(draft_reference, str) or draft_reference not in self.config.drafts:
            return _err(
                "unknown_draft_reference",
                f"Draft {draft_reference} was not found.",
                "draft_reference",
            )
        draft = self.config.drafts[draft_reference]
        if draft.status != "staged":
            return _err(
                "draft_not_staged",
                f"Draft {draft_reference} is {draft.status} and can no longer be changed.",
                "draft_reference",
            )
        if (notice_reference is None) != (base_version is None):
            return _err(
                "invalid_parameter",
                "notice_reference and base_version must be supplied together for a revision.",
                "base_version" if notice_reference is not None else "notice_reference",
            )
        is_revision = notice_reference is not None
        if is_revision:
            if not isinstance(notice_reference, str) or notice_reference not in self.config.notices:
                return _err(
                    "unknown_notice_reference",
                    f"Notice {notice_reference} was not found.",
                    "notice_reference",
                )
            target = self.config.notices[notice_reference]
            if target.status != "open":
                return _err(
                    "notice_not_open",
                    f"Notice {notice_reference} is {target.status}; republish the change as a new notice.",
                    "notice_reference",
                )
            if not isinstance(base_version, int) or isinstance(base_version, bool):
                return _err(
                    "invalid_parameter", "base_version must be a positive integer.", "base_version"
                )
            if base_version != target.current_version:
                return _err(
                    "base_version_stale",
                    f"Notice {notice_reference} is now at version {target.current_version}; "
                    "re-stage the draft against the current version.",
                    "base_version",
                )
        raw = {
            "title": title,
            "summary": summary,
            "internal_note": summary_note,
            "notice_category": notice_category,
            "severity": severity,
            "destination_country": destination_country,
            "affected_rule_set_code": affected_rule_set_code,
            "affected_rule_version": affected_rule_version,
            "required_action_code": required_action_code,
            "required_action_text": required_action_text,
            "action_due_local_date": action_due_local_date,
            "effective_from_local_date": effective_from_local_date,
            "effective_to_local_date": effective_to_local_date,
            "source_citation": source_citation,
            "change_reason_code": change_reason_code,
            "change_note": change_note,
        }
        content, content_err = self._make_content(raw)
        if content_err is not None:
            return content_err
        assert content is not None
        findings = self._findings(content, is_revision)
        before = draft.material_content.model_dump()
        after = content.model_dump()
        changed = sorted(key for key in after if before.get(key) != after[key])
        draft.material_content = content
        draft.notice_reference = notice_reference
        draft.base_version = base_version
        draft.validation_findings = findings
        draft.updated_at = self._now_text()
        self.config.drafts[draft_reference] = draft
        self._event(
            "draft_updated",
            notice_reference=notice_reference,
            draft_reference=draft_reference,
            actor_role="office_staff",
            reason_code=content.change_reason_code,
            note=(
                "Draft content replaced; changed fields: "
                + (", ".join(changed) if changed else "none")
                + f"; {len(findings.blocking)} blocking findings."
            ),
        )
        return self._draft_dict(draft)

    @tool
    def list_notice_drafts(
        self,
        status: Optional[str] = None,
        notice_reference: Optional[str] = None,
        has_blocking_findings: Optional[bool] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """List notice drafts by status, revision target or blocking findings, newest updated first.

        Args:
            status: staged, published or discarded; omit for all.
            notice_reference: Only drafts staged as revisions of this notice.
            has_blocking_findings: true for drafts with blocking findings, false for clean drafts.
            page: 1-based page number, default 1.
            page_size: Rows per page, default 20, maximum 100.

        Returns:
            A dict with page, page_size, total and items; each item carries draft_reference, status,
            title, revision target and finding counts so a draft can be previewed or published.
        """
        current_page, size, page_err = self._page_args(page, page_size)
        if page_err is not None:
            return page_err
        if status is not None and (not isinstance(status, str) or status not in DRAFT_STATUSES):
            return _err(
                "invalid_parameter",
                "status must be one of staged, published, discarded.",
                "status",
            )
        if has_blocking_findings is not None and not isinstance(has_blocking_findings, bool):
            return _err(
                "invalid_parameter",
                "has_blocking_findings must be a boolean.",
                "has_blocking_findings",
            )
        rows: List[Tuple[str, Dict[str, Any]]] = []
        for draft in self.config.drafts.values():
            if status is not None and draft.status != status:
                continue
            if notice_reference is not None and draft.notice_reference != notice_reference:
                continue
            blocking_count = len(draft.validation_findings.blocking)
            if has_blocking_findings is True and blocking_count == 0:
                continue
            if has_blocking_findings is False and blocking_count > 0:
                continue
            rows.append(
                (
                    draft.draft_reference,
                    {
                        "draft_reference": draft.draft_reference,
                        "notice_reference": draft.notice_reference,
                        "base_version": draft.base_version,
                        "status": draft.status,
                        "title": draft.material_content.title,
                        "destination_country": draft.material_content.destination_country,
                        "effective_from_local_date": draft.material_content.effective_from_local_date,
                        "blocking_finding_count": blocking_count,
                        "warning_count": len(draft.validation_findings.warnings),
                        "staged_by": draft.staged_by,
                        "created_at": draft.created_at,
                        "updated_at": draft.updated_at,
                        "published_version_no": draft.published_version_no,
                        "discard_reason_code": draft.discard_reason_code,
                    },
                )
            )
        rows.sort(key=lambda pair: (pair[1]["updated_at"], pair[0]), reverse=True)
        total = len(rows)
        start = (current_page - 1) * size
        return {
            "page": current_page,
            "page_size": size,
            "total": total,
            "items": [row for _, row in rows[start : start + size]],
        }

    @tool
    def discard_notice_draft(self, draft_reference: str, discard_reason_code: str) -> dict:
        """Abandon a staged draft with a reason; no version number is consumed.

        Args:
            draft_reference: Staged draft to abandon, from create_notice_draft or list_notice_drafts.
            discard_reason_code: abandoned or superseded_before_publication.

        Returns:
            The discarded draft summary with draft_reference, status, discard_reason_code and
            updated_at; no notice reference or version is minted and no alert is created.
        """
        if not isinstance(draft_reference, str) or draft_reference not in self.config.drafts:
            return _err(
                "unknown_draft_reference",
                f"Draft {draft_reference} was not found.",
                "draft_reference",
            )
        if (
            not isinstance(discard_reason_code, str)
            or discard_reason_code not in DISCARD_REASON_CODES
        ):
            return _err(
                "invalid_parameter",
                "discard_reason_code must be abandoned or superseded_before_publication.",
                "discard_reason_code",
            )
        draft = self.config.drafts[draft_reference]
        if draft.status != "staged":
            return _err(
                "draft_not_staged",
                f"Draft {draft_reference} is {draft.status} and cannot be discarded.",
                "draft_reference",
            )
        draft.status = "discarded"
        draft.discard_reason_code = discard_reason_code
        draft.updated_at = self._now_text()
        self.config.drafts[draft_reference] = draft
        self._event(
            "draft_discarded",
            notice_reference=draft.notice_reference,
            draft_reference=draft_reference,
            actor_role="office_staff",
            reason_code=discard_reason_code,
            note="Draft discarded; no version number consumed.",
        )
        return {
            "draft_reference": draft.draft_reference,
            "status": draft.status,
            "discard_reason_code": draft.discard_reason_code,
            "notice_reference": draft.notice_reference,
            "published_version_no": draft.published_version_no,
            "updated_at": draft.updated_at,
        }

    @tool
    def preview_notice_match(
        self,
        draft_reference: Optional[str] = None,
        destination_country: Optional[str] = None,
        affected_rule_set_code: Optional[str] = None,
        affected_rule_version: Optional[int] = None,
    ) -> dict:
        """Dry-run publication matching: who would be alerted, who is paused, who is skipped.

        Args:
            draft_reference: Staged draft whose stored destination and rule binding are previewed.
            destination_country: ISO 3166-1 alpha-2 destination for an ad-hoc preview.
            affected_rule_set_code: Rule set code for a rule-bound ad-hoc preview.
            affected_rule_version: Rule version for a rule-bound ad-hoc preview.

        Returns:
            A dict of previewed_from, blocking_findings, matched, suppressed_paused and unmatched
            entries with the compared values and would-be alert status; nothing is written.
        """
        if draft_reference is not None:
            if (
                destination_country is not None
                or affected_rule_set_code is not None
                or affected_rule_version is not None
            ):
                return _err(
                    "conflicting_arguments",
                    "Supply either draft_reference or destination_country, not both.",
                    "destination_country",
                )
            if not isinstance(draft_reference, str) or draft_reference not in self.config.drafts:
                return _err(
                    "unknown_draft_reference",
                    f"Draft {draft_reference} was not found.",
                    "draft_reference",
                )
            draft = self.config.drafts[draft_reference]
            content = draft.material_content
            previewed_from = {
                "draft_reference": draft.draft_reference,
                "destination_country": content.destination_country,
                "affected_rule_set_code": content.affected_rule_set_code,
                "affected_rule_version": content.affected_rule_version,
                "destination_wide": content.affected_rule_version is None,
            }
            blocking = [finding.model_dump() for finding in draft.validation_findings.blocking]
        else:
            if destination_country is None:
                return _err(
                    "missing_parameter",
                    "Supply draft_reference or destination_country for a preview.",
                    "destination_country",
                )
            if not isinstance(destination_country, str) or not DESTINATION_RE.match(destination_country):
                return _err(
                    "invalid_parameter",
                    "destination_country must be an uppercase ISO 3166-1 alpha-2 code.",
                    "destination_country",
                )
            if (affected_rule_set_code is None) != (affected_rule_version is None):
                return _err(
                    "invalid_parameter",
                    "affected_rule_set_code and affected_rule_version must be supplied together or omitted.",
                    "affected_rule_version",
                )
            if affected_rule_version is not None and (
                not isinstance(affected_rule_version, int)
                or isinstance(affected_rule_version, bool)
                or affected_rule_version < 1
            ):
                return _err(
                    "invalid_parameter",
                    "affected_rule_version must be a positive integer.",
                    "affected_rule_version",
                )
            previewed_from = {
                "draft_reference": None,
                "destination_country": destination_country,
                "affected_rule_set_code": affected_rule_set_code,
                "affected_rule_version": affected_rule_version,
                "destination_wide": affected_rule_version is None,
            }
            blocking = []

        notice_destination = previewed_from["destination_country"]
        notice_rule_version = previewed_from["affected_rule_version"]
        matched: List[Dict[str, Any]] = []
        suppressed: List[Dict[str, Any]] = []
        unmatched: List[Dict[str, Any]] = []
        subs = sorted(
            self.config.subscriptions.values(), key=lambda item: item.subscription_reference
        )
        for sub in subs:
            if sub.destination_country != notice_destination:
                unmatched.append(
                    {
                        "subscription_reference": sub.subscription_reference,
                        "consulate_returned_reference": sub.consulate_returned_reference,
                        "reason": "destination_mismatch",
                        "subscription_destination_country": sub.destination_country,
                        "notice_destination_country": notice_destination,
                    }
                )
                continue
            if notice_rule_version is not None and sub.followed_rule_version != notice_rule_version:
                unmatched.append(
                    {
                        "subscription_reference": sub.subscription_reference,
                        "consulate_returned_reference": sub.consulate_returned_reference,
                        "reason": "rule_version_mismatch",
                        "subscription_followed_rule_version": sub.followed_rule_version,
                        "notice_affected_rule_version": notice_rule_version,
                    }
                )
                continue
            basis = "destination_wide" if notice_rule_version is None else "rule_version"
            row = {
                "subscription_reference": sub.subscription_reference,
                "consulate_returned_reference": sub.consulate_returned_reference,
                "traveler_display_name": sub.traveler_display_name,
                "state": sub.state,
                "match_basis": basis,
                "would_be_alert_status": "queued" if sub.state == "active" else "suppressed_paused",
            }
            if sub.state == "active":
                matched.append(row)
            else:
                suppressed.append(row)
        return {
            "previewed_from": previewed_from,
            "blocking_findings": blocking,
            "matched": matched,
            "suppressed_paused": suppressed,
            "unmatched": unmatched,
        }
    @tool
    def publish_notice_version(self, draft_reference: str) -> dict:
        """Publish a validated draft as the next immutable numbered version and match subscriptions.

        Args:
            draft_reference: Staged draft with no blocking findings, from create_notice_draft or
                list_notice_drafts.

        Returns:
            The new version with notice_reference, version_no, supersession pointers, the publication
            instant, content_sha256 and alert_summary counts; alerts are created once, at publication.
        """
        if not isinstance(draft_reference, str) or draft_reference not in self.config.drafts:
            return _err(
                "unknown_draft_reference",
                f"Draft {draft_reference} was not found.",
                "draft_reference",
            )
        draft = self.config.drafts[draft_reference]
        if draft.status != "staged":
            return _err(
                "draft_not_staged",
                f"Draft {draft_reference} is {draft.status} and cannot be published.",
                "draft_reference",
            )
        if draft.validation_findings.blocking:
            return _err(
                "draft_has_blocking_findings",
                "Draft has blocking validation findings: "
                + "; ".join(
                    f"{finding.field}: {finding.message}"
                    for finding in draft.validation_findings.blocking
                )
                + ". Fix them with update_notice_draft before publishing.",
                draft.validation_findings.blocking[0].field,
            )
        content = draft.material_content
        moment = self._now()
        published_at = self._now_text()
        if draft.notice_reference is not None:
            notice = self.config.notices.get(draft.notice_reference)
            if notice is None:
                return _err(
                    "unknown_notice_reference",
                    f"Notice {draft.notice_reference} was not found.",
                    "notice_reference",
                )
            if notice.status != "open":
                return _err(
                    "notice_not_open",
                    f"Notice {notice.notice_reference} is {notice.status}; republish the change "
                    "as a new notice.",
                    "notice_reference",
                )
            if draft.base_version != notice.current_version:
                return _err(
                    "base_version_stale",
                    f"Notice {notice.notice_reference} is now at version {notice.current_version}; "
                    "re-stage the draft against the current version.",
                    "base_version",
                )
            notice_reference = notice.notice_reference
            version_no = notice.current_version + 1
            supersedes = notice.current_version
            previous = self._version(notice_reference, supersedes)
        else:
            notice_reference = self._alloc(
                f"NT-{self._today_local()[:4]}-", 4, self.config.notices.keys()
            )
            version_no = 1
            supersedes = None
            previous = None
        content_map = content.model_dump()
        version = NoticeVersion(
            version_key=f"{notice_reference}:{version_no}",
            notice_reference=notice_reference,
            version_no=version_no,
            status="published",
            title=content.title,
            summary=content.summary,
            internal_note=content.internal_note,
            notice_category=content.notice_category,
            severity=content.severity,
            destination_country=content.destination_country,
            affected_rule_set_code=content.affected_rule_set_code,
            affected_rule_version=content.affected_rule_version,
            required_action_code=content.required_action_code,
            required_action_text=content.required_action_text,
            action_due_local_date=content.action_due_local_date,
            effective_from_local_date=content.effective_from_local_date,
            effective_to_local_date=content.effective_to_local_date,
            source_citation=content.source_citation,
            change_reason_code=content.change_reason_code,
            change_note=content.change_note,
            published_at=published_at,
            published_at_local=_to_local_iso(moment),
            published_by="advisory_editor",
            draft_reference=draft.draft_reference,
            supersedes_version=supersedes,
            superseded_by=None,
            content_sha256=_version_digest(content_map),
        )
        if previous is not None:
            previous.superseded_by = version_no
            if previous.status == "published":
                previous.status = "superseded"
            self.config.notice_versions[previous.version_key] = previous

        if notice_reference in self.config.notices:
            notice = self.config.notices[notice_reference]
            notice.destination_country = version.destination_country
            notice.notice_category = version.notice_category
            notice.severity = version.severity
            notice.affected_rule_set_code = version.affected_rule_set_code
            notice.affected_rule_version = version.affected_rule_version
            notice.current_version = version_no
            notice.updated_at = published_at
            self.config.notices[notice_reference] = notice
        else:
            self.config.notices[notice_reference] = Notice(
                notice_reference=notice_reference,
                destination_country=version.destination_country,
                notice_category=version.notice_category,
                severity=version.severity,
                affected_rule_set_code=version.affected_rule_set_code,
                affected_rule_version=version.affected_rule_version,
                status="open",
                current_version=version_no,
                created_at=published_at,
                updated_at=published_at,
            )
        self.config.notice_versions[version.version_key] = version

        created = 0
        queued = 0
        suppressed = 0
        unmatched = 0
        subs = sorted(
            self.config.subscriptions.values(), key=lambda item: item.subscription_reference
        )
        for sub in subs:
            if sub.destination_country != version.destination_country:
                unmatched += 1
                continue
            if version.affected_rule_version is not None:
                if sub.followed_rule_version != version.affected_rule_version:
                    unmatched += 1
                    continue
                basis = "rule_version"
            else:
                basis = "destination_wide"
            alert_reference = self._alloc(
                f"ALR-{self._today_local()[:4]}-", 4, self.config.alerts.keys()
            )
            if sub.state == "active":
                status_value = "queued"
                suppression = None
                queued += 1
            else:
                status_value = "suppressed_paused"
                suppression = "subscription_paused"
                suppressed += 1
            alert = SubscriptionAlert(
                alert_reference=alert_reference,
                subscription_reference=sub.subscription_reference,
                returned_reference_at_match=sub.consulate_returned_reference,
                notice_reference=version.notice_reference,
                notice_version=version.version_no,
                match_basis=basis,
                matched_at=published_at,
                matched_at_local=_to_local_iso(moment),
                alert_status=status_value,
                suppression_reason=suppression,
            )
            self.config.alerts[alert_reference] = alert
            created += 1

        draft.status = "published"
        draft.published_version_no = version_no
        draft.notice_reference = notice_reference
        draft.updated_at = published_at
        self.config.drafts[draft.draft_reference] = draft

        self._event(
            "version_published",
            notice_reference=notice_reference,
            notice_version=version_no,
            draft_reference=draft.draft_reference,
            actor_role="office_staff",
            reason_code=version.change_reason_code,
            note=(
                f"Published version {version_no} "
                + (f"superseding version {supersedes}" if supersedes else "as the first version")
                + f"; {created} alerts created."
            ),
        )
        return {
            "notice_reference": notice_reference,
            "version_no": version_no,
            "status": version.status,
            "current_version": version_no,
            "notice_status": "open",
            "title": version.title,
            "destination_country": version.destination_country,
            "affected_rule_set_code": version.affected_rule_set_code,
            "affected_rule_version": version.affected_rule_version,
            "required_action_code": version.required_action_code,
            "action_due_local_date": version.action_due_local_date,
            "effective_from_local_date": version.effective_from_local_date,
            "effective_to_local_date": version.effective_to_local_date,
            "published_at": version.published_at,
            "published_at_local": version.published_at_local,
            "published_by": version.published_by,
            "supersedes_version": version.supersedes_version,
            "superseded_by": version.superseded_by,
            "draft_reference": draft.draft_reference,
            "content_sha256": version.content_sha256,
            "alert_summary": {
                "created": created,
                "queued": queued,
                "suppressed_paused": suppressed,
                "unmatched": unmatched,
            },
        }

    @tool
    def withdraw_notice_version(
        self,
        notice_reference: str,
        version_no: int,
        withdrawal_reason_code: str,
        withdrawal_note: str,
        replacement_notice_reference: Optional[str] = None,
        replacement_version: Optional[int] = None,
    ) -> dict:
        """Withdraw a published version, flipping its alerts to notice_withdrawn without deleting them.

        Args:
            notice_reference: Notice identity NT-YYYY-NNNN.
            version_no: Version number to withdraw; it must not already be withdrawn.
            withdrawal_reason_code: A withdrawal_reason_code from get_reference_data.
            withdrawal_note: Editor's explanation of the withdrawal.
            replacement_notice_reference: Notice carrying the change instead; optional.
            replacement_version: Version within the replacement notice; required with it.

        Returns:
            The withdrawn version with notice status, current version, reason, replacement pointers and
            alerts_updated; a withdrawn current version ends publication against that notice.
        """
        if not isinstance(notice_reference, str) or notice_reference not in self.config.notices:
            return _err(
                "unknown_notice_reference",
                f"Notice {notice_reference} was not found.",
                "notice_reference",
            )
        if not isinstance(version_no, int) or isinstance(version_no, bool) or version_no < 1:
            return _err(
                "invalid_parameter", "version_no must be a positive integer.", "version_no"
            )
        if (
            not isinstance(withdrawal_reason_code, str)
            or withdrawal_reason_code not in WITHDRAWAL_REASON_CODES
        ):
            return _err(
                "invalid_parameter",
                "withdrawal_reason_code is not a published withdrawal reason code.",
                "withdrawal_reason_code",
            )
        if not isinstance(withdrawal_note, str) or not withdrawal_note.strip():
            return _err(
                "invalid_parameter",
                "withdrawal_note must be a non-empty string.",
                "withdrawal_note",
            )
        version = self._version(notice_reference, version_no)
        if version is None:
            return _err(
                "unknown_version",
                f"Notice {notice_reference} has no version {version_no}.",
                "version_no",
            )
        if version.status == "withdrawn":
            return _err(
                "version_already_withdrawn",
                f"Version {version_no} of {notice_reference} is already withdrawn.",
                "version_no",
            )
        if (replacement_notice_reference is None) != (replacement_version is None):
            return _err(
                "invalid_parameter",
                "replacement_notice_reference and replacement_version must be supplied together.",
                "replacement_version",
            )
        if replacement_notice_reference is not None:
            replacement = self._version(replacement_notice_reference, replacement_version or 0)
            if replacement is None:
                return _err(
                    "unknown_version",
                    f"Replacement {replacement_notice_reference} version "
                    f"{replacement_version} was not found.",
                    "replacement_version",
                )
            if replacement.status == "withdrawn":
                return _err(
                    "replacement_withdrawn",
                    f"Replacement {replacement_notice_reference} version "
                    f"{replacement_version} is withdrawn.",
                    "replacement_version",
                )
        notice = self.config.notices[notice_reference]
        moment = self._now()
        withdrawn_at = self._now_text()
        version.status = "withdrawn"
        version.withdrawn_at = withdrawn_at
        version.withdrawal_reason_code = withdrawal_reason_code
        version.withdrawal_note = withdrawal_note
        version.replacement_notice_reference = replacement_notice_reference
        version.replacement_version = replacement_version
        self.config.notice_versions[version.version_key] = version
        if notice.current_version == version_no:
            notice.status = "withdrawn"
        notice.updated_at = withdrawn_at
        self.config.notices[notice_reference] = notice
        updated = 0
        for alert in sorted(
            self.config.alerts.values(), key=lambda item: item.alert_reference
        ):
            if (
                alert.notice_reference != notice_reference
                or alert.notice_version != version_no
            ):
                continue
            alert.prior_alert_status = alert.alert_status
            alert.alert_status = "notice_withdrawn"
            self.config.alerts[alert.alert_reference] = alert
            updated += 1
        self._event(
            "version_withdrawn",
            notice_reference=notice_reference,
            notice_version=version_no,
            actor_role="office_staff",
            reason_code=withdrawal_reason_code,
            note=(
                f"Version {version_no} withdrawn; {updated} alerts marked notice_withdrawn."
                + (
                    f" Replacement {replacement_notice_reference} version {replacement_version}."
                    if replacement_notice_reference
                    else ""
                )
            ),
        )
        return {
            "notice_reference": notice_reference,
            "version_no": version_no,
            "version_status": version.status,
            "notice_status": notice.status,
            "current_version": notice.current_version,
            "withdrawn_at": withdrawn_at,
            "withdrawn_at_local": _to_local_iso(moment),
            "withdrawal_reason_code": withdrawal_reason_code,
            "withdrawal_note": withdrawal_note,
            "replacement_notice_reference": replacement_notice_reference,
            "replacement_version": replacement_version,
            "alerts_updated": updated,
        }

    @tool
    def register_subscription(
        self,
        consulate_returned_reference: str,
        application_reference: str,
        traveler_display_name: str,
        destination_country: str,
        followed_rule_set_code: str,
        followed_rule_version: int,
        submission_reference: Optional[str] = None,
    ) -> dict:
        """Register the coordinator's subscription for a submitted trip, keyed by returned reference.

        Args:
            consulate_returned_reference: Returned consulate reference read from SubmissionDesk; the key.
            application_reference: TripCase application reference for the same case, kept distinct.
            traveler_display_name: Traveler name shown in subscription reads.
            destination_country: Uppercase ISO 3166-1 alpha-2 destination the trip was submitted for.
            followed_rule_set_code: EntryRules rule set code of the version pinned on the case.
            followed_rule_version: EntryRules rule version pinned on the case; notices bound to it match.
            submission_reference: Optional SubmissionDesk submission reference for the same case.

        Returns:
            The new subscription with subscription_reference, state active and empty alerts; registration
            never backfills alerts for notices published earlier.
        """
        for value, name in (
            (consulate_returned_reference, "consulate_returned_reference"),
            (application_reference, "application_reference"),
            (traveler_display_name, "traveler_display_name"),
            (followed_rule_set_code, "followed_rule_set_code"),
        ):
            if not isinstance(value, str) or not value.strip():
                return _err(
                    "invalid_parameter", f"{name} must be a non-empty string.", name
                )
        if submission_reference is not None and (
            not isinstance(submission_reference, str) or not submission_reference.strip()
        ):
            return _err(
                "invalid_parameter",
                "submission_reference must be a non-empty string when supplied.",
                "submission_reference",
            )
        if not isinstance(destination_country, str) or not DESTINATION_RE.match(destination_country):
            return _err(
                "invalid_parameter",
                "destination_country must be an uppercase ISO 3166-1 alpha-2 code.",
                "destination_country",
            )
        if not isinstance(followed_rule_version, int) or isinstance(followed_rule_version, bool) or followed_rule_version < 1:
            return _err(
                "invalid_parameter",
                "followed_rule_version must be a positive integer.",
                "followed_rule_version",
            )
        if consulate_returned_reference in (application_reference, submission_reference):
            return _err(
                "reference_not_distinct",
                "The consulate returned reference must differ from the application and submission "
                "references; these identifiers are never interchangeable.",
                "consulate_returned_reference",
            )
        for sub in self.config.subscriptions.values():
            if sub.consulate_returned_reference == consulate_returned_reference:
                return _err(
                    "reference_already_subscribed",
                    f"Returned reference {consulate_returned_reference} is already followed by "
                    f"subscription {sub.subscription_reference}.",
                    "consulate_returned_reference",
                )
            for prior in sub.prior_returned_references:
                if prior.reference == consulate_returned_reference:
                    return _err(
                        "reference_already_subscribed",
                        f"Returned reference {consulate_returned_reference} was superseded on "
                        f"subscription {sub.subscription_reference} and cannot be reused.",
                        "consulate_returned_reference",
                    )
        subscription_reference = self._alloc(
            f"SUB-{self._today_local()[:4]}-", 4, self.config.subscriptions.keys()
        )
        sub = Subscription(
            subscription_reference=subscription_reference,
            consulate_returned_reference=consulate_returned_reference,
            application_reference=application_reference,
            submission_reference=submission_reference,
            traveler_display_name=traveler_display_name,
            destination_country=destination_country,
            followed_rule_set_code=followed_rule_set_code,
            followed_rule_version=followed_rule_version,
            state="active",
            subscribed_at=self._now_text(),
            subscribed_by_role="coordinator",
            state_changed_at=self._now_text(),
            state_changed_by_role="coordinator",
        )
        self.config.subscriptions[subscription_reference] = sub
        self._event(
            "subscription_registered",
            subscription_reference=subscription_reference,
            actor_role="coordinator",
            note=(
                f"Subscribed returned reference {consulate_returned_reference} for "
                f"application {application_reference}; no alerts backfilled."
            ),
        )
        return self._subscription_dict(sub)
    @tool
    def list_subscriptions(
        self,
        consulate_returned_reference: Optional[str] = None,
        application_reference: Optional[str] = None,
        query: Optional[str] = None,
        destination_country: Optional[str] = None,
        followed_rule_version: Optional[int] = None,
        state: Optional[str] = None,
        subscribed_from: Optional[Instant] = None,
        subscribed_to: Optional[Instant] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Find subscriptions by returned reference, application reference, name, rule pin or state.

        Args:
            consulate_returned_reference: Match the current or a prior returned reference exactly.
            application_reference: Match the transcribed TripCase application reference exactly.
            query: Case-insensitive substring over traveler name, references and application reference.
            destination_country: Uppercase ISO 3166-1 alpha-2 destination.
            followed_rule_version: Only subscriptions currently pinned to this EntryRules rule version.
            state: active or paused.
            subscribed_from: UTC ISO 8601 instant; keep subscriptions registered at or after it.
            subscribed_to: UTC ISO 8601 instant; keep subscriptions registered at or before it.
            page: 1-based page number, default 1.
            page_size: Rows per page, default 20, maximum 100.

        Returns:
            A dict with page, page_size, total and items; each item carries subscription_reference,
            returned reference, state, rule pin, alert_count and outstanding_action_count, newest first.
        """
        current_page, size, page_err = self._page_args(page, page_size)
        if page_err is not None:
            return page_err
        if state is not None and (not isinstance(state, str) or state not in SUBSCRIPTION_STATES):
            return _err(
                "invalid_parameter", "state must be active or paused.", "state"
            )
        if destination_country is not None and (
            not isinstance(destination_country, str) or not DESTINATION_RE.match(destination_country)
        ):
            return _err(
                "invalid_parameter",
                "destination_country must be an uppercase ISO 3166-1 alpha-2 code.",
                "destination_country",
            )
        if followed_rule_version is not None and (
            not isinstance(followed_rule_version, int)
            or isinstance(followed_rule_version, bool)
            or followed_rule_version < 1
        ):
            return _err(
                "invalid_parameter",
                "followed_rule_version must be a positive integer.",
                "followed_rule_version",
            )
        bounds: Dict[str, Optional[datetime]] = {}
        for value, name in ((subscribed_from, "subscribed_from"), (subscribed_to, "subscribed_to")):
            if value is None:
                bounds[name] = None
                continue
            parsed = _parse_instant(value)
            if parsed is None:
                return _err(
                    "invalid_parameter",
                    f"{name} must be an ISO 8601 date-time instant.",
                    name,
                )
            bounds[name] = parsed
        if (
            bounds["subscribed_from"] is not None
            and bounds["subscribed_to"] is not None
            and bounds["subscribed_to"] < bounds["subscribed_from"]
        ):
            return _err(
                "invalid_filter", "subscribed_to must not precede subscribed_from.", "subscribed_to"
            )
        needle = query.lower() if isinstance(query, str) and query.strip() else None
        rows: List[Tuple[str, Dict[str, Any]]] = []
        for sub in self.config.subscriptions.values():
            if consulate_returned_reference is not None:
                keys = [sub.consulate_returned_reference]
                keys.extend(item.reference for item in sub.prior_returned_references)
                if consulate_returned_reference not in keys:
                    continue
            if application_reference is not None and sub.application_reference != application_reference:
                continue
            if destination_country is not None and sub.destination_country != destination_country:
                continue
            if followed_rule_version is not None and sub.followed_rule_version != followed_rule_version:
                continue
            if state is not None and sub.state != state:
                continue
            moment = _parse_instant(sub.subscribed_at)
            if bounds["subscribed_from"] is not None and (
                moment is None or moment < bounds["subscribed_from"]
            ):
                continue
            if bounds["subscribed_to"] is not None and (
                moment is None or moment > bounds["subscribed_to"]
            ):
                continue
            if needle is not None:
                parts = [
                    sub.traveler_display_name,
                    sub.consulate_returned_reference,
                    sub.application_reference,
                    sub.submission_reference or "",
                ]
                parts.extend(item.reference for item in sub.prior_returned_references)
                if not any(needle in part.lower() for part in parts):
                    continue
            actions = self._actions_for(sub.subscription_reference)
            outstanding = sum(
                1 for action in actions if action["action_status"] in ("outstanding", "overdue")
            )
            rows.append(
                (
                    sub.subscription_reference,
                    {
                        "subscription_reference": sub.subscription_reference,
                        "consulate_returned_reference": sub.consulate_returned_reference,
                        "application_reference": sub.application_reference,
                        "submission_reference": sub.submission_reference,
                        "traveler_display_name": sub.traveler_display_name,
                        "destination_country": sub.destination_country,
                        "followed_rule_set_code": sub.followed_rule_set_code,
                        "followed_rule_version": sub.followed_rule_version,
                        "state": sub.state,
                        "subscribed_at": sub.subscribed_at,
                        "alert_count": len(self._alerts_for(sub.subscription_reference)),
                        "outstanding_action_count": outstanding,
                    },
                )
            )
        rows.sort(key=lambda pair: (pair[1]["subscribed_at"], pair[0]), reverse=True)
        total = len(rows)
        start = (current_page - 1) * size
        return {
            "page": current_page,
            "page_size": size,
            "total": total,
            "items": [row for _, row in rows[start : start + size]],
        }

    @tool
    def get_subscription(
        self,
        subscription_reference: Optional[str] = None,
        consulate_returned_reference: Optional[str] = None,
    ) -> dict:
        """Read one subscription with its reference history, state trail, alerts and open actions.

        Args:
            subscription_reference: Subscription identity SUB-YYYY-NNNN; supply instead of the
                returned reference.
            consulate_returned_reference: Current or prior returned reference; supply instead of
                subscription_reference.

        Returns:
            The subscription with prior references and rule pins, state_changes, alerts (status and
            delivery outcome) and derived actions flagged outstanding or overdue.
        """
        sub, sub_err = self._resolve_subscription(subscription_reference, consulate_returned_reference)
        if sub_err is not None:
            return sub_err
        assert sub is not None
        return self._subscription_dict(sub)

    @tool
    def correct_subscription(
        self,
        subscription_reference: str,
        correction_reason_code: str,
        new_returned_reference: Optional[str] = None,
        new_followed_rule_set_code: Optional[str] = None,
        new_followed_rule_version: Optional[int] = None,
        new_traveler_display_name: Optional[str] = None,
        new_destination_country: Optional[str] = None,
        new_application_reference: Optional[str] = None,
        new_submission_reference: Optional[str] = None,
        correction_note: Optional[str] = None,
    ) -> dict:
        """Correct a subscription's key facts, keeping the replaced values readable in its history.

        Args:
            subscription_reference: Subscription to correct, SUB-YYYY-NNNN.
            correction_reason_code: A subscription correction reason code that matches the fields changed.
            new_returned_reference: Corrected returned reference reported by SubmissionDesk.
            new_followed_rule_set_code: Corrected EntryRules rule set code, with the rule version.
            new_followed_rule_version: Corrected EntryRules rule version the trip is pinned to.
            new_traveler_display_name: Corrected traveler name.
            new_destination_country: Corrected uppercase ISO 3166-1 alpha-2 destination.
            new_application_reference: Corrected transcribed TripCase application reference.
            new_submission_reference: Corrected transcribed SubmissionDesk submission reference.
            correction_note: Optional explanation stored on the audit event.

        Returns:
            The updated subscription with prior references and rule pins retained and alerts_unchanged;
            later publications match the corrected destination and rule version.
        """
        if not isinstance(subscription_reference, str) or subscription_reference not in self.config.subscriptions:
            return _err(
                "unknown_subscription",
                f"Subscription {subscription_reference} was not found.",
                "subscription_reference",
            )
        if (
            not isinstance(correction_reason_code, str)
            or correction_reason_code not in CORRECTION_REASON_CODES
        ):
            return _err(
                "invalid_parameter",
                "correction_reason_code is not a published subscription correction reason code.",
                "correction_reason_code",
            )
        sub = self.config.subscriptions[subscription_reference]
        supplied = {
            "returned_reference": new_returned_reference is not None,
            "rule_pin": new_followed_rule_set_code is not None or new_followed_rule_version is not None,
            "traveler_name": new_traveler_display_name is not None,
            "destination": new_destination_country is not None,
            "cross_reference": new_application_reference is not None
            or new_submission_reference is not None,
        }
        if not any(supplied.values()):
            return _err(
                "invalid_parameter",
                "Supply at least one corrected value.",
                "correction_reason_code",
            )
        if supplied["rule_pin"] and (
            new_followed_rule_set_code is None or new_followed_rule_version is None
        ):
            return _err(
                "invalid_parameter",
                "new_followed_rule_set_code and new_followed_rule_version must be supplied together.",
                "new_followed_rule_version",
            )
        if supplied["returned_reference"] and correction_reason_code != "returned_reference_corrected":
            return _err(
                "reason_mismatch",
                "A new returned reference requires correction_reason_code returned_reference_corrected.",
                "correction_reason_code",
            )
        if supplied["rule_pin"] and correction_reason_code != "rule_repin":
            return _err(
                "reason_mismatch",
                "A new rule pin requires correction_reason_code rule_repin.",
                "correction_reason_code",
            )
        if supplied["traveler_name"] and correction_reason_code not in (
            "traveler_name_correction",
            "transcription_error",
        ):
            return _err(
                "reason_mismatch",
                "A corrected traveler name requires traveler_name_correction or transcription_error.",
                "correction_reason_code",
            )
        if supplied["destination"] and correction_reason_code not in (
            "destination_correction",
            "transcription_error",
        ):
            return _err(
                "reason_mismatch",
                "A corrected destination requires destination_correction or transcription_error.",
                "correction_reason_code",
            )
        if supplied["cross_reference"] and correction_reason_code != "transcription_error":
            return _err(
                "reason_mismatch",
                "A corrected application or submission reference requires transcription_error.",
                "correction_reason_code",
            )
        if new_returned_reference is not None:
            if not isinstance(new_returned_reference, str) or not new_returned_reference.strip():
                return _err(
                    "invalid_parameter",
                    "new_returned_reference must be a non-empty string.",
                    "new_returned_reference",
                )
            if new_returned_reference == sub.consulate_returned_reference:
                return _err(
                    "invalid_parameter",
                    "new_returned_reference equals the current returned reference.",
                    "new_returned_reference",
                )
            if new_returned_reference in (sub.application_reference, sub.submission_reference):
                return _err(
                    "reference_not_distinct",
                    "The returned reference must differ from the application and submission references.",
                    "new_returned_reference",
                )
            for other in self.config.subscriptions.values():
                if other.subscription_reference == sub.subscription_reference:
                    continue
                other_keys = [other.consulate_returned_reference]
                other_keys.extend(item.reference for item in other.prior_returned_references)
                if new_returned_reference in other_keys:
                    return _err(
                        "reference_already_in_use",
                        f"Returned reference {new_returned_reference} belongs to subscription "
                        f"{other.subscription_reference}.",
                        "new_returned_reference",
                    )
        if new_followed_rule_version is not None and (
            not isinstance(new_followed_rule_version, int)
            or isinstance(new_followed_rule_version, bool)
            or new_followed_rule_version < 1
        ):
            return _err(
                "invalid_parameter",
                "new_followed_rule_version must be a positive integer.",
                "new_followed_rule_version",
            )
        if new_followed_rule_set_code is not None and (
            not isinstance(new_followed_rule_set_code, str)
            or not new_followed_rule_set_code.strip()
        ):
            return _err(
                "invalid_parameter",
                "new_followed_rule_set_code must be a non-empty string.",
                "new_followed_rule_set_code",
            )
        if new_traveler_display_name is not None and (
            not isinstance(new_traveler_display_name, str) or not new_traveler_display_name.strip()
        ):
            return _err(
                "invalid_parameter",
                "new_traveler_display_name must be a non-empty string.",
                "new_traveler_display_name",
            )
        if new_destination_country is not None and (
            not isinstance(new_destination_country, str)
            or not DESTINATION_RE.match(new_destination_country)
        ):
            return _err(
                "invalid_parameter",
                "new_destination_country must be an uppercase ISO 3166-1 alpha-2 code.",
                "new_destination_country",
            )
        for value, name in (
            (new_application_reference, "new_application_reference"),
            (new_submission_reference, "new_submission_reference"),
        ):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                return _err(
                    "invalid_parameter", f"{name} must be a non-empty string.", name
                )
        if correction_note is not None and not isinstance(correction_note, str):
            return _err(
                "invalid_parameter",
                "correction_note must be a string when supplied.",
                "correction_note",
            )
        if (
            new_returned_reference is None
            and new_followed_rule_set_code is None
            and new_traveler_display_name is None
            and new_destination_country is None
            and new_application_reference is None
            and new_submission_reference is None
        ):
            return _err(
                "invalid_parameter",
                "Supply at least one corrected value.",
                "correction_reason_code",
            )
        moment_text = self._now_text()
        changed: List[str] = []
        if new_returned_reference is not None:
            sub.prior_returned_references.append(
                PriorReturnedReference(
                    reference=sub.consulate_returned_reference,
                    superseded_at=moment_text,
                    correction_reason_code=correction_reason_code,
                )
            )
            sub.consulate_returned_reference = new_returned_reference
            changed.append("consulate_returned_reference")
        if new_followed_rule_set_code is not None and new_followed_rule_version is not None:
            if (
                new_followed_rule_set_code == sub.followed_rule_set_code
                and new_followed_rule_version == sub.followed_rule_version
            ):
                return _err(
                    "invalid_parameter",
                    "The supplied rule pin equals the current pin.",
                    "new_followed_rule_version",
                )
            sub.prior_followed_rule_versions.append(
                PriorRulePin(
                    rule_set_code=sub.followed_rule_set_code,
                    rule_version=sub.followed_rule_version,
                    superseded_at=moment_text,
                    correction_reason_code=correction_reason_code,
                )
            )
            sub.followed_rule_set_code = new_followed_rule_set_code
            sub.followed_rule_version = new_followed_rule_version
            changed.append("followed_rule_version")
        if new_traveler_display_name is not None:
            sub.traveler_display_name = new_traveler_display_name
            changed.append("traveler_display_name")
        if new_destination_country is not None:
            sub.destination_country = new_destination_country
            changed.append("destination_country")
        if new_application_reference is not None:
            sub.application_reference = new_application_reference
            changed.append("application_reference")
        if new_submission_reference is not None:
            sub.submission_reference = new_submission_reference
            changed.append("submission_reference")
        sub.last_corrected_at = moment_text
        self.config.subscriptions[subscription_reference] = sub
        alert_count = len(self._alerts_for(subscription_reference))
        self._event(
            "subscription_corrected",
            subscription_reference=subscription_reference,
            actor_role="office_staff",
            reason_code=correction_reason_code,
            note=(
                "Corrected fields: "
                + ", ".join(changed)
                + (f"; {correction_note}" if correction_note else "")
            ),
        )
        payload = self._subscription_dict(sub)
        payload.pop("alerts", None)
        payload.pop("state_changes", None)
        payload.pop("actions", None)
        payload["alerts_unchanged"] = alert_count
        payload["changed_fields"] = changed
        return payload
    @tool
    def record_subscription_state_change(
        self,
        subscription_reference: str,
        target_state: str,
        actor_role: str,
        channel: str,
        reason_note: Optional[str] = None,
    ) -> dict:
        """Record the traveler's pause or resume of the advisory subscription in an append-only trail.

        Args:
            subscription_reference: Subscription whose switch changes, SUB-YYYY-NNNN.
            target_state: active to resume alerts, paused to suppress new alerts.
            actor_role: Must be traveler; coordinator and office_staff are refused.
            channel: traveler_portal, coordinator_desk or advisory_editor; recorded on the change.
            reason_note: Optional traveler note explaining the switch.

        Returns:
            The subscription's new state, when and by which role it changed, the appended
            state_change row and alerts_unchanged; existing alerts and notices are untouched.
        """
        if not isinstance(subscription_reference, str) or subscription_reference not in self.config.subscriptions:
            return _err(
                "unknown_subscription",
                f"Subscription {subscription_reference} was not found.",
                "subscription_reference",
            )
        if not isinstance(target_state, str) or target_state not in SUBSCRIPTION_STATES:
            return _err(
                "invalid_parameter",
                "target_state must be active or paused.",
                "target_state",
            )
        if not isinstance(actor_role, str) or actor_role not in ACTOR_ROLES:
            return _err(
                "invalid_parameter",
                "actor_role must be traveler, coordinator or office_staff.",
                "actor_role",
            )
        if actor_role != "traveler":
            return _err(
                "actor_not_permitted",
                "Only the traveler may pause or resume this subscription.",
                "actor_role",
            )
        if not isinstance(channel, str) or channel not in CHANNELS:
            return _err(
                "invalid_parameter",
                "channel must be traveler_portal, coordinator_desk or advisory_editor.",
                "channel",
            )
        if reason_note is not None and not isinstance(reason_note, str):
            return _err(
                "invalid_parameter",
                "reason_note must be a string when supplied.",
                "reason_note",
            )
        sub = self.config.subscriptions[subscription_reference]
        if sub.state == target_state:
            return _err(
                "no_state_change",
                f"Subscription {subscription_reference} is already {target_state}.",
                "target_state",
            )
        moment = self._now()
        moment_text = self._now_text()
        existing = [
            change
            for change in self.config.state_changes.values()
            if change.subscription_reference == subscription_reference
        ]
        change_seq = len(existing) + 1
        change_key = f"{subscription_reference}:{change_seq}"
        while change_key in self.config.state_changes:
            change_seq += 1
            change_key = f"{subscription_reference}:{change_seq}"
        change = SubscriptionStateChange(
            change_key=change_key,
            subscription_reference=subscription_reference,
            change_seq=change_seq,
            from_state=sub.state,
            to_state=target_state,
            actor_role=actor_role,
            channel=channel,
            occurred_at=moment_text,
            occurred_at_local=_to_local_iso(moment),
            reason_note=reason_note,
        )
        self.config.state_changes[change_key] = change
        sub.state = target_state
        sub.state_changed_at = moment_text
        sub.state_changed_by_role = actor_role
        self.config.subscriptions[subscription_reference] = sub
        alert_count = len(self._alerts_for(subscription_reference))
        self._event(
            "subscription_state_changed",
            subscription_reference=subscription_reference,
            actor_role=actor_role,
            reason_code=None,
            note=(
                f"State changed from {change.from_state} to {change.to_state} via {channel}"
                + (f"; {reason_note}" if reason_note else "")
            ),
        )
        return {
            "subscription_reference": subscription_reference,
            "state": sub.state,
            "state_changed_at": sub.state_changed_at,
            "state_changed_by_role": sub.state_changed_by_role,
            "state_change": change.model_dump(),
            "alerts_unchanged": alert_count,
        }

    @tool
    def read_notice_window(
        self,
        window_from: Instant,
        window_to: Instant,
        subscription_reference: Optional[str] = None,
        consulate_returned_reference: Optional[str] = None,
        outstanding_action_only: bool = False,
    ) -> dict:
        """Traveler-safe read of the notices that arrived for one subscription inside a chosen window.

        Args:
            window_from: UTC ISO 8601 instant, inclusive start of the arrival window.
            window_to: UTC ISO 8601 instant, inclusive end of the arrival window.
            subscription_reference: Subscription to read; supply instead of the returned reference.
            consulate_returned_reference: The traveler's own returned reference (current or prior).
            outstanding_action_only: When true, keep only entries whose version is not withdrawn and
                requires an action other than no_action.

        Returns:
            A dict with subscription identity, the window rendered in Europe/London, total and entries
            (title, summary, effective window, required action, action_status, arrival, alert_status);
            staff-only notes are never included and suppressed or withdrawn entries are listed.
        """
        sub, sub_err = self._resolve_subscription(subscription_reference, consulate_returned_reference)
        if sub_err is not None:
            return sub_err
        assert sub is not None
        start = _parse_instant(window_from)
        if start is None:
            return _err(
                "invalid_parameter",
                "window_from must be an ISO 8601 date-time instant.",
                "window_from",
            )
        end = _parse_instant(window_to)
        if end is None:
            return _err(
                "invalid_parameter",
                "window_to must be an ISO 8601 date-time instant.",
                "window_to",
            )
        if end < start:
            return _err("invalid_window", "window_to must not precede window_from.", "window_to")
        if not isinstance(outstanding_action_only, bool):
            return _err(
                "invalid_parameter",
                "outstanding_action_only must be a boolean.",
                "outstanding_action_only",
            )
        entries: List[Dict[str, Any]] = []
        for alert in self._alerts_for(sub.subscription_reference):
            moment = _parse_instant(alert.matched_at)
            if moment is None or moment < start or moment > end:
                continue
            version = self._version(alert.notice_reference, alert.notice_version)
            if version is None:
                continue
            action_status = self._action_status(version)
            if outstanding_action_only and action_status not in ("outstanding", "overdue"):
                continue
            entries.append(
                {
                    "alert_reference": alert.alert_reference,
                    "notice_reference": version.notice_reference,
                    "notice_version": version.version_no,
                    "version_status": version.status,
                    "title": version.title,
                    "summary": version.summary,
                    "notice_category": version.notice_category,
                    "severity": version.severity,
                    "effective_from_local_date": version.effective_from_local_date,
                    "effective_to_local_date": version.effective_to_local_date,
                    "required_action_code": version.required_action_code,
                    "required_action_text": version.required_action_text,
                    "action_due_local_date": version.action_due_local_date,
                    "action_status": action_status,
                    "arrived_at": alert.matched_at,
                    "arrived_at_local": alert.matched_at_local,
                    "alert_status": alert.alert_status,
                    "suppression_reason": alert.suppression_reason,
                }
            )
        return {
            "subscription_reference": sub.subscription_reference,
            "consulate_returned_reference": sub.consulate_returned_reference,
            "traveler_display_name": sub.traveler_display_name,
            "destination_country": sub.destination_country,
            "subscription_state": sub.state,
            "window_from": window_from,
            "window_to": window_to,
            "window_from_local": _to_local_iso(start),
            "window_to_local": _to_local_iso(end),
            "total": len(entries),
            "entries": entries,
        }

    @tool
    def record_alert_delivery_result(
        self, alert_reference: str, result: str, delivery_note: Optional[str] = None
    ) -> dict:
        """Record the dispatch outcome on one alert so the coordinator and traveler see what was sent.

        Args:
            alert_reference: Alert to settle, ALR-YYYY-NNNN, from get_subscription or read_notice_window.
            result: delivered or delivery_failed.
            delivery_note: Optional note describing the dispatch or the failure cause.

        Returns:
            The alert with its new alert_status, prior_alert_status, suppression_reason,
            delivery_recorded_at and delivery_note; suppressed or withdrawn alerts are refused.
        """
        if not isinstance(alert_reference, str) or alert_reference not in self.config.alerts:
            return _err(
                "unknown_alert",
                f"Alert {alert_reference} was not found.",
                "alert_reference",
            )
        if not isinstance(result, str) or result not in ("delivered", "delivery_failed"):
            return _err(
                "invalid_parameter",
                "result must be delivered or delivery_failed.",
                "result",
            )
        if delivery_note is not None and not isinstance(delivery_note, str):
            return _err(
                "invalid_parameter",
                "delivery_note must be a string when supplied.",
                "delivery_note",
            )
        alert = self.config.alerts[alert_reference]
        if alert.alert_status == "suppressed_paused":
            return _err(
                "alert_not_dispatchable",
                f"Alert {alert_reference} was suppressed because the subscription was paused and "
                "cannot be dispatched; a later resume does not re-dispatch it.",
                "alert_reference",
            )
        if alert.alert_status == "notice_withdrawn":
            return _err(
                "alert_not_dispatchable",
                f"Alert {alert_reference} belongs to a withdrawn notice version and cannot be dispatched.",
                "alert_reference",
            )
        if alert.alert_status == result:
            return _err(
                "no_change",
                f"Alert {alert_reference} already records the result {result}.",
                "result",
            )
        prior = alert.alert_status
        alert.prior_alert_status = prior
        alert.alert_status = result
        alert.delivery_recorded_at = self._now_text()
        alert.delivery_note = delivery_note
        self.config.alerts[alert_reference] = alert
        self._event(
            "alert_delivery_recorded",
            notice_reference=alert.notice_reference,
            notice_version=alert.notice_version,
            subscription_reference=alert.subscription_reference,
            actor_role="office_staff",
            reason_code=None,
            note=(
                f"Alert {alert_reference} recorded as {result}"
                + (f"; {delivery_note}" if delivery_note else "")
            ),
        )
        return alert.model_dump()

    @tool
    def list_notice_events(
        self,
        notice_reference: Optional[str] = None,
        subscription_reference: Optional[str] = None,
        draft_reference: Optional[str] = None,
        event_type: Optional[str] = None,
        occurred_from: Optional[Instant] = None,
        occurred_to: Optional[Instant] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Read the append-only audit trail of drafts, publications, withdrawals and subscriptions.

        Args:
            notice_reference: Only events for this notice.
            subscription_reference: Only events for this subscription.
            draft_reference: Only events for this draft.
            event_type: One event_type code from get_reference_data.
            occurred_from: UTC ISO 8601 instant; keep events at or after it.
            occurred_to: UTC ISO 8601 instant; keep events at or before it.
            page: 1-based page number, default 1.
            page_size: Rows per page, default 20, maximum 100.

        Returns:
            A dict with page, page_size, total and items; each item carries event_id, event_type,
            the references involved, the UTC and Europe/London instants, actor role and reason.
        """
        current_page, size, page_err = self._page_args(page, page_size)
        if page_err is not None:
            return page_err
        if event_type is not None and (
            not isinstance(event_type, str) or event_type not in EVENT_TYPES
        ):
            return _err(
                "invalid_parameter",
                "event_type must be one of the published event types.",
                "event_type",
            )
        bounds: Dict[str, Optional[datetime]] = {}
        for value, name in ((occurred_from, "occurred_from"), (occurred_to, "occurred_to")):
            if value is None:
                bounds[name] = None
                continue
            parsed = _parse_instant(value)
            if parsed is None:
                return _err(
                    "invalid_parameter",
                    f"{name} must be an ISO 8601 date-time instant.",
                    name,
                )
            bounds[name] = parsed
        if (
            bounds["occurred_from"] is not None
            and bounds["occurred_to"] is not None
            and bounds["occurred_to"] < bounds["occurred_from"]
        ):
            return _err(
                "invalid_filter", "occurred_to must not precede occurred_from.", "occurred_to"
            )
        rows: List[Tuple[str, Dict[str, Any]]] = []
        for event in self.config.events.values():
            if notice_reference is not None and event.notice_reference != notice_reference:
                continue
            if subscription_reference is not None and event.subscription_reference != subscription_reference:
                continue
            if draft_reference is not None and event.draft_reference != draft_reference:
                continue
            if event_type is not None and event.event_type != event_type:
                continue
            moment = _parse_instant(event.at)
            if bounds["occurred_from"] is not None and (
                moment is None or moment < bounds["occurred_from"]
            ):
                continue
            if bounds["occurred_to"] is not None and (
                moment is None or moment > bounds["occurred_to"]
            ):
                continue
            rows.append((event.event_id, event.model_dump()))
        rows.sort(key=lambda pair: pair[0], reverse=True)
        total = len(rows)
        start = (current_page - 1) * size
        return {
            "page": current_page,
            "page_size": size,
            "total": total,
            "items": [row for _, row in rows[start : start + size]],
        }


DATABASE_SCHEMA = [
    ValidationFinding,
    ValidationFindings,
    DraftContent,
    Notice,
    NoticeVersion,
    NoticeDraft,
    PriorReturnedReference,
    PriorRulePin,
    Subscription,
    SubscriptionStateChange,
    SubscriptionAlert,
    NoticeEvent,
    MainModel,
]

TOOL_CLASS = AdvisoryWire
