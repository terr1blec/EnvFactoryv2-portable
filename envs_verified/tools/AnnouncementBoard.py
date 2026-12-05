"""AnnouncementBoard: employer hiring-communications console inside HiringOffice."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


TIME_ZONE = "America/Boise"
AUDIENCE_CODES = ["public_job_seeker", "agency_recruiter", "employer_staff"]
CHANNEL_CODES = ["job_board", "social_post", "in_store_poster", "email"]
ANNOUNCEMENT_STATUSES = ["draft", "published", "withdrawn", "expired", "superseded"]
ORIGIN_CODES = ["authored_here", "located_external"]
WITHDRAWAL_REASON_CODES = [
    "terms_changed",
    "requisition_closed",
    "employer_request",
    "published_in_error",
    "replaced_by_successor",
]
REVISION_REASON_CODES = [
    "terms_changed",
    "copy_correction",
    "window_change",
    "audience_change",
    "employer_correction",
    "observation_corrected",
]
ALIGNMENT_RESULT_CODES = ["matched", "mismatched", "unknown"]
EMPLOYMENT_TYPES = [
    "FULL_TIME",
    "PART_TIME",
    "CONTRACTOR",
    "TEMPORARY",
    "INTERN",
    "VOLUNTEER",
    "PER_DIEM",
    "OTHER",
]
PAY_UNITS = ["HOUR"]
REQUISITION_STATUSES = ["open", "closed", "filled_pending_start"]
EVENT_TYPES = [
    "created",
    "updated",
    "linked",
    "relinked",
    "published",
    "revised",
    "withdrawn",
    "alignment_checked",
    "located",
]

AudienceCode = Literal["public_job_seeker", "agency_recruiter", "employer_staff"]
ChannelCode = Literal["job_board", "social_post", "in_store_poster", "email"]
EmploymentType = Literal[
    "FULL_TIME",
    "PART_TIME",
    "CONTRACTOR",
    "TEMPORARY",
    "INTERN",
    "VOLUNTEER",
    "PER_DIEM",
    "OTHER",
]
PayUnit = Literal["HOUR"]
RequisitionStatus = Literal["open", "closed", "filled_pending_start"]
SnapshotStatus = Literal["current", "superseded"]
OriginCode = Literal["authored_here", "located_external"]
StoredStatus = Literal["draft", "published", "withdrawn", "superseded"]
VersionStatus = Literal["published", "superseded", "withdrawn"]
AlignmentResult = Literal["matched", "mismatched", "unknown"]
WithdrawalReason = Literal[
    "terms_changed",
    "requisition_closed",
    "employer_request",
    "published_in_error",
    "replaced_by_successor",
]
RevisionReason = Literal[
    "terms_changed",
    "copy_correction",
    "window_change",
    "audience_change",
    "employer_correction",
    "observation_corrected",
]
EventType = Literal[
    "created",
    "updated",
    "linked",
    "relinked",
    "published",
    "revised",
    "withdrawn",
    "alignment_checked",
    "located",
]


# --------------------------------------------------------------------------- #
# State models
# --------------------------------------------------------------------------- #


class RequisitionSnapshot(BaseModel):
    """Read-only cited copy of one RequisitionDesk handoff."""

    snapshot_id: str = Field(
        description="Key of this cited snapshot, '<requisition_reference>#<snapshot_number>'."
    )
    requisition_reference: str = Field(description="Peer-owned requisition identifier.")
    snapshot_number: int = Field(ge=1, description="1-based order of this cited snapshot.")
    snapshot_status: SnapshotStatus = Field(
        default="current", description="'current' for the newest snapshot, else 'superseded'."
    )
    employer_name: str
    job_title: str
    shift_text: str
    pay_min: float
    pay_max: float
    pay_unit: PayUnit = "HOUR"
    location_locality: str
    location_region: str
    location_country: str
    experience_months: Optional[int] = Field(default=None, ge=0)
    requirements_text: Optional[str] = None
    application_close_date: str
    start_date: str
    requisition_status: RequisitionStatus
    requisition_version_label: Optional[str] = None
    received_at: str


class ContentFields(BaseModel):
    """Copy, declared terms, window, audience and channels of an announcement."""

    headline: str
    body: str
    job_title: str
    shift_text: str
    pay_min: float
    pay_max: float
    pay_unit: PayUnit = "HOUR"
    employment_type: Optional[EmploymentType] = None
    location_locality: str
    location_region: str
    location_country: str
    experience_months: Optional[int] = None
    start_date: Optional[str] = None
    application_instructions: Optional[str] = None
    starts_at: str
    ends_at: str
    audience_codes: List[AudienceCode] = Field(default_factory=list)
    channel_codes: List[ChannelCode] = Field(default_factory=list)


class DraftContent(ContentFields):
    """Unpublished working copy of an authored announcement."""


class AnnouncementVersion(ContentFields):
    """Immutable numbered snapshot of published (or observed) copy."""

    version_id: str
    announcement_reference: str
    version_number: int = Field(ge=1)
    version_status: VersionStatus
    revision_reason: Optional[RevisionReason] = None
    supersedes_version_number: Optional[int] = None
    external_reference: Optional[str] = None
    observed_at: Optional[str] = None
    created_at: str


class Announcement(BaseModel):
    """The employer message of record: one stable reference, one requisition link."""

    announcement_reference: str
    origin: OriginCode
    status: StoredStatus
    employer_name: str
    current_version_number: Optional[int] = None
    draft: Optional[DraftContent] = None
    linked_requisition_reference: Optional[str] = None
    cited_requisition_snapshot_number: Optional[int] = None
    linked_at: Optional[str] = None
    alignment_checked_at: Optional[str] = None
    alignment_checked_version: Optional[int] = None
    alignment_result: Optional[AlignmentResult] = None
    external_reference: Optional[str] = None
    link_pending: bool = False
    withdrawn_at: Optional[str] = None
    withdrawal_reason: Optional[WithdrawalReason] = None
    created_at: str
    updated_at: str


class AnnouncementEvent(BaseModel):
    """Append-only audit row for one announcement action."""

    event_id: str
    announcement_reference: str
    event_type: EventType
    version_number: Optional[int] = None
    requisition_reference: Optional[str] = None
    occurred_at: str
    status_after: str


# --------------------------------------------------------------------------- #
# Opening fixtures (fixed by the shared opening facts)
# --------------------------------------------------------------------------- #

_OPENING_SNAPSHOTS: Dict[str, dict] = {
    "REQ-26-0142#1": {
        "snapshot_id": "REQ-26-0142#1",
        "requisition_reference": "REQ-26-0142",
        "snapshot_number": 1,
        "snapshot_status": "current",
        "employer_name": "Cedar Bench Kitchen",
        "job_title": "Evening Line Cook",
        "shift_text": "15:00-23:00, evenings",
        "pay_min": 21.0,
        "pay_max": 24.0,
        "pay_unit": "HOUR",
        "location_locality": "Boise",
        "location_region": "ID",
        "location_country": "US",
        "experience_months": 24,
        "requirements_text": "Current food-handler card; two years line-cook experience",
        "application_close_date": "2026-08-03",
        "start_date": "2026-08-17",
        "requisition_status": "open",
        "requisition_version_label": "v1",
        "received_at": "2026-07-20T07:30:00-06:00",
    }
}

_OPENING_ANNOUNCEMENTS: Dict[str, dict] = {
    "ANN-26-0031": {
        "announcement_reference": "ANN-26-0031",
        "origin": "authored_here",
        "status": "published",
        "employer_name": "Cedar Bench Kitchen",
        "current_version_number": 1,
        "draft": None,
        "linked_requisition_reference": "REQ-26-0142",
        "cited_requisition_snapshot_number": 1,
        "linked_at": "2026-07-20T07:45:00-06:00",
        "alignment_checked_at": "2026-07-20T07:58:00-06:00",
        "alignment_checked_version": 1,
        "alignment_result": "matched",
        "external_reference": None,
        "link_pending": False,
        "withdrawn_at": None,
        "withdrawal_reason": None,
        "created_at": "2026-07-20T07:40:00-06:00",
        "updated_at": "2026-07-20T07:58:00-06:00",
    }
}

_OPENING_VERSIONS: Dict[str, dict] = {
    "ANN-26-0031#v1": {
        "version_id": "ANN-26-0031#v1",
        "announcement_reference": "ANN-26-0031",
        "version_number": 1,
        "version_status": "published",
        "headline": "Evening line cooks wanted",
        "body": (
            "<p>Evening line cook, 15:00-23:00. USD 21.00-24.00/hour. "
            "Food handler card required.</p>"
        ),
        "job_title": "Evening Line Cook",
        "shift_text": "15:00-23:00, evenings",
        "pay_min": 21.0,
        "pay_max": 24.0,
        "pay_unit": "HOUR",
        "employment_type": "FULL_TIME",
        "location_locality": "Boise",
        "location_region": "ID",
        "location_country": "US",
        "experience_months": 24,
        "start_date": "2026-08-17",
        "application_instructions": "Apply through the OpeningBoard listing.",
        "starts_at": "2026-07-20T08:00:00-06:00",
        "ends_at": "2026-08-03T23:59:59-06:00",
        "audience_codes": ["public_job_seeker", "agency_recruiter"],
        "channel_codes": ["job_board"],
        "revision_reason": None,
        "supersedes_version_number": None,
        "external_reference": None,
        "observed_at": None,
        "created_at": "2026-07-20T07:55:00-06:00",
    }
}

_OPENING_EVENTS: Dict[str, dict] = {
    "EVT-0001": {
        "event_id": "EVT-0001",
        "announcement_reference": "ANN-26-0031",
        "event_type": "linked",
        "version_number": None,
        "requisition_reference": "REQ-26-0142",
        "occurred_at": "2026-07-20T07:45:00-06:00",
        "status_after": "draft",
    },
    "EVT-0002": {
        "event_id": "EVT-0002",
        "announcement_reference": "ANN-26-0031",
        "event_type": "published",
        "version_number": 1,
        "requisition_reference": "REQ-26-0142",
        "occurred_at": "2026-07-20T07:55:00-06:00",
        "status_after": "published",
    },
    "EVT-0003": {
        "event_id": "EVT-0003",
        "announcement_reference": "ANN-26-0031",
        "event_type": "alignment_checked",
        "version_number": 1,
        "requisition_reference": "REQ-26-0142",
        "occurred_at": "2026-07-20T07:58:00-06:00",
        "status_after": "published",
    },
}


def _fixture_snapshots() -> Dict[str, RequisitionSnapshot]:
    return {key: RequisitionSnapshot(**value) for key, value in _OPENING_SNAPSHOTS.items()}


def _fixture_announcements() -> Dict[str, Announcement]:
    return {key: Announcement(**value) for key, value in _OPENING_ANNOUNCEMENTS.items()}


def _fixture_versions() -> Dict[str, AnnouncementVersion]:
    return {key: AnnouncementVersion(**value) for key, value in _OPENING_VERSIONS.items()}


def _fixture_events() -> Dict[str, AnnouncementEvent]:
    return {key: AnnouncementEvent(**value) for key, value in _OPENING_EVENTS.items()}


AUTHORING_POLICY = {
    "seed": [
        "/requisition_snapshots",
        "/announcements",
        "/announcement_versions",
        "/announcement_events",
    ],
    "advance": [
        "/requisition_snapshots",
        "/announcements",
        "/announcement_versions",
        "/announcement_events",
    ],
    "protected": ["/current_time", "/time_zone", "/announcement_seq", "/event_seq"],
    "collections": {
        "/requisition_snapshots": {"key": "snapshot_id"},
        "/announcements": {
            "key": "announcement_reference",
            "counter": "/announcement_seq",
            "counter_prefix": "ANN-26-",
            "counter_offset": 0,
        },
        "/announcement_versions": {"key": "version_id"},
        "/announcement_events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "EVT-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot check: immutable history and resolvable links."""
    before_anns = before.get("announcements") or {}
    after_anns = after.get("announcements") or {}
    before_versions = before.get("announcement_versions") or {}
    after_versions = after.get("announcement_versions") or {}
    before_events = before.get("announcement_events") or {}
    after_events = after.get("announcement_events") or {}
    after_snaps = after.get("requisition_snapshots") or {}

    for version_id, row in before_versions.items():
        current = after_versions.get(version_id)
        if current is None:
            raise ValueError(
                f"announcement_versions[{version_id}]: stored versions cannot be removed; "
                "publish a new version instead."
            )
        for key, value in row.items():
            if key == "version_status":
                continue
            if current.get(key) != value:
                raise ValueError(
                    f"announcement_versions[{version_id}].{key}: stored versions are immutable; "
                    f"expected {value!r}, got {current.get(key)!r}."
                )

    for event_id, row in before_events.items():
        if after_events.get(event_id) != row:
            raise ValueError(
                f"announcement_events[{event_id}]: the event log is append-only; existing events "
                "cannot be changed or removed."
            )

    for reference, row in before_anns.items():
        if reference in after_anns:
            new = after_anns[reference]
            for key in ("origin", "created_at"):
                if new.get(key) != row.get(key):
                    raise ValueError(
                        f"announcements[{reference}].{key}: identity is immutable; "
                        f"expected {row.get(key)!r}, got {new.get(key)!r}."
                    )
            continue
        if row.get("status") != "draft" or row.get("current_version_number") is not None:
            raise ValueError(
                f"announcements[{reference}]: only a never-published draft can be removed; "
                "published announcements must be withdrawn instead."
            )

    for reference, ann in after_anns.items():
        linked = ann.get("linked_requisition_reference")
        cited = ann.get("cited_requisition_snapshot_number")
        if linked is None:
            if cited is not None:
                raise ValueError(
                    f"announcements[{reference}].cited_requisition_snapshot_number: may only be "
                    "set together with linked_requisition_reference."
                )
            continue
        rows = [s for s in after_snaps.values() if s.get("requisition_reference") == linked]
        if not rows:
            raise ValueError(
                f"announcements[{reference}].linked_requisition_reference: {linked!r} has no "
                "recorded requisition snapshot."
            )
        if cited is not None and not any(s.get("snapshot_number") == cited for s in rows):
            raise ValueError(
                f"announcements[{reference}].cited_requisition_snapshot_number: {linked!r} has no "
                f"snapshot {cited!r}."
            )
        version_number = ann.get("current_version_number")
        if version_number is not None and f"{reference}#v{version_number}" not in after_versions:
            raise ValueError(
                f"announcements[{reference}].current_version_number: version {version_number} is "
                "missing from announcement_versions."
            )

    for version_id, version in after_versions.items():
        if version.get("announcement_reference") not in after_anns:
            raise ValueError(
                f"announcement_versions[{version_id}].announcement_reference: "
                f"{version.get('announcement_reference')!r} does not exist in announcements."
            )

    grouped: Dict[str, List[int]] = {}
    for snap in after_snaps.values():
        grouped.setdefault(snap.get("requisition_reference"), []).append(snap.get("snapshot_number"))
    for reference, numbers in grouped.items():
        ordered = sorted(n for n in numbers if isinstance(n, int))
        if ordered != list(range(1, len(ordered) + 1)):
            raise ValueError(
                f"requisition_snapshots[{reference}].snapshot_number: snapshots must be numbered "
                f"1..{len(ordered)} without gaps or duplicates."
            )
        currents = [
            s
            for s in after_snaps.values()
            if s.get("requisition_reference") == reference and s.get("snapshot_status") == "current"
        ]
        if len(currents) != 1 or currents[0].get("snapshot_number") != ordered[-1]:
            raise ValueError(
                f"requisition_snapshots[{reference}].snapshot_status: exactly the newest snapshot "
                f"(number {ordered[-1]}) must be 'current'."
            )


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _refuse(code: str, message: str, field: Optional[str] = None) -> None:
    raise _Refusal(code, message, field)


def _as_text(value, field: str, allow_empty: bool = True) -> str:
    if not isinstance(value, str):
        _refuse("invalid_parameter", f"{field} must be a string.", field)
    if not allow_empty and value == "":
        _refuse("invalid_parameter", f"{field} must not be empty.", field)
    return value


def _opt_text(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _as_text(value, field)


def _as_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _refuse("invalid_parameter", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        _refuse("invalid_parameter", f"{field} must be at least {minimum}.", field)
    return value


def _as_money(value, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _refuse("invalid_parameter", f"{field} must be a number.", field)
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        _refuse("invalid_pay_amount", f"{field} must be a finite amount.", field)
    if not amount.is_finite():
        _refuse("invalid_pay_amount", f"{field} must be a finite amount.", field)
    if amount < 0:
        _refuse("invalid_pay_amount", f"{field} must not be negative.", field)
    if amount != amount.quantize(Decimal("0.01")):
        _refuse("invalid_pay_amount", f"{field} must have at most two decimal places.", field)
    return amount


def _as_date(value, field: str) -> str:
    text = _as_text(value, field, allow_empty=False)
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        _refuse("invalid_date", f"{field} must be a real calendar date written YYYY-MM-DD.", field)
    if parsed.isoformat() != text:
        _refuse("invalid_date", f"{field} must be a real calendar date written YYYY-MM-DD.", field)
    return text


def _as_instant(value, field: str):
    text = _as_text(value, field, allow_empty=False)
    raw = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        _refuse(
            "invalid_instant",
            f"{field} must be an ISO-8601 instant with an explicit UTC offset.",
            field,
        )
    if parsed.tzinfo is None:
        _refuse(
            "invalid_instant",
            f"{field} must carry an explicit UTC offset.",
            field,
        )
    return text, parsed


def _to_boise(moment: datetime) -> datetime:
    try:
        from zoneinfo import ZoneInfo

        return moment.astimezone(ZoneInfo(TIME_ZONE))
    except Exception:
        return moment.astimezone(timezone(timedelta(hours=-6)))


def _stamp(moment: datetime) -> str:
    return _to_boise(moment).isoformat(timespec="seconds")


def _page(total: int, limit: int, offset: int, items: List[dict]) -> dict:
    return {"total": total, "limit": limit, "offset": offset, "items": items}


def _paging(limit, offset) -> tuple:
    limit_value = 20 if limit is None else _as_int(limit, "limit")
    offset_value = 0 if offset is None else _as_int(offset, "offset", minimum=0)
    if limit_value < 1 or limit_value > 100:
        _refuse("invalid_parameter", "limit must be between 1 and 100.", "limit")
    return limit_value, offset_value


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class MainModel(BaseModel):
    """Complete AnnouncementBoard state."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Clock used by every read and write; owned by the runtime.",
    )
    time_zone: str = Field(default=TIME_ZONE, description="Console time zone, America/Boise.")
    announcement_seq: int = Field(default=31, ge=0)
    event_seq: int = Field(default=3, ge=0)
    requisition_snapshots: Dict[str, RequisitionSnapshot] = Field(
        default_factory=_fixture_snapshots
    )
    announcements: Dict[str, Announcement] = Field(default_factory=_fixture_announcements)
    announcement_versions: Dict[str, AnnouncementVersion] = Field(
        default_factory=_fixture_versions
    )
    announcement_events: Dict[str, AnnouncementEvent] = Field(default_factory=_fixture_events)


class AnnouncementBoard:
    """Employer hiring-communications console for Cedar Bench Kitchen."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- clock ------------------------------------------------------------- #

    def _now(self) -> datetime:
        _, moment = _as_instant(self.config.current_time, "current_time")
        return moment

    def _now_stamp(self) -> str:
        return _stamp(self._now())

    # -- lookups ----------------------------------------------------------- #

    def _require_announcement(self, reference) -> str:
        reference = _as_text(reference, "announcement_reference", allow_empty=False)
        if reference not in self.config.announcements:
            _refuse(
                "announcement_not_found",
                f"No announcement {reference} exists.",
                "announcement_reference",
            )
        return reference

    def _require_requisition(self, reference) -> str:
        reference = _as_text(reference, "requisition_reference", allow_empty=False)
        if not any(
            snap.requisition_reference == reference
            for snap in self.config.requisition_snapshots.values()
        ):
            _refuse(
                "requisition_reference_not_found",
                f"No snapshot is recorded for {reference}.",
                "requisition_reference",
            )
        return reference

    def _snapshots_for(self, reference: str) -> List[RequisitionSnapshot]:
        rows = [
            snap
            for snap in self.config.requisition_snapshots.values()
            if snap.requisition_reference == reference
        ]
        rows.sort(key=lambda snap: snap.snapshot_number)
        return rows

    def _current_snapshot(self, reference: Optional[str]) -> Optional[RequisitionSnapshot]:
        if reference is None:
            return None
        rows = self._snapshots_for(reference)
        if not rows:
            return None
        return rows[-1]

    def _current_snapshot_number(self, reference: Optional[str]) -> Optional[int]:
        snap = self._current_snapshot(reference)
        return None if snap is None else snap.snapshot_number

    def _current_version(self, ann: Announcement) -> Optional[AnnouncementVersion]:
        if ann.current_version_number is None:
            return None
        return self.config.announcement_versions.get(
            f"{ann.announcement_reference}#v{ann.current_version_number}"
        )

    def _version_at(self, reference: str, number: int) -> Optional[AnnouncementVersion]:
        return self.config.announcement_versions.get(f"{reference}#v{number}")

    # -- derived state ----------------------------------------------------- #

    def _effective_status(self, ann: Announcement) -> str:
        if ann.status == "draft":
            return "draft"
        if ann.status in ("withdrawn", "superseded"):
            return ann.status
        version = self._current_version(ann)
        if version is None:
            return ann.status
        _, ends_at = _as_instant(version.ends_at, "ends_at")
        if self._now() >= ends_at:
            return "expired"
        return "published"

    def _publicly_live(self, ann: Announcement) -> bool:
        if self._effective_status(ann) != "published":
            return False
        version = self._current_version(ann)
        if version is None:
            return False
        _, starts_at = _as_instant(version.starts_at, "starts_at")
        _, ends_at = _as_instant(version.ends_at, "ends_at")
        now = self._now()
        return starts_at <= now < ends_at

    def _stale_reasons(self, ann: Announcement) -> List[str]:
        reasons: List[str] = []
        cited = ann.cited_requisition_snapshot_number
        current = self._current_snapshot_number(ann.linked_requisition_reference)
        if cited is not None and current is not None and current > cited:
            reasons.append("cited_requisition_snapshot_replaced")
        if (
            ann.alignment_result == "mismatched"
            and ann.alignment_checked_version is not None
            and ann.current_version_number is not None
            and ann.alignment_checked_version == ann.current_version_number
        ):
            reasons.append("alignment_mismatch")
        return reasons

    # -- serializers ------------------------------------------------------- #

    def _version_payload(self, version: Optional[AnnouncementVersion]) -> Optional[dict]:
        if version is None:
            return None
        return {
            "version_number": version.version_number,
            "version_status": version.version_status,
            "headline": version.headline,
            "body": version.body,
            "job_title": version.job_title,
            "shift_text": version.shift_text,
            "pay_min": version.pay_min,
            "pay_max": version.pay_max,
            "pay_unit": version.pay_unit,
            "employment_type": version.employment_type,
            "location_locality": version.location_locality,
            "location_region": version.location_region,
            "location_country": version.location_country,
            "experience_months": version.experience_months,
            "start_date": version.start_date,
            "application_instructions": version.application_instructions,
            "starts_at": version.starts_at,
            "ends_at": version.ends_at,
            "audience_codes": list(version.audience_codes),
            "channel_codes": list(version.channel_codes),
            "revision_reason": version.revision_reason,
            "supersedes_version_number": version.supersedes_version_number,
            "external_reference": version.external_reference,
            "observed_at": version.observed_at,
            "created_at": version.created_at,
        }

    def _content_payload(self, content) -> dict:
        return {
            "headline": content.headline,
            "body": content.body,
            "job_title": content.job_title,
            "shift_text": content.shift_text,
            "pay_min": content.pay_min,
            "pay_max": content.pay_max,
            "pay_unit": content.pay_unit,
            "employment_type": content.employment_type,
            "location_locality": content.location_locality,
            "location_region": content.location_region,
            "location_country": content.location_country,
            "experience_months": content.experience_months,
            "start_date": content.start_date,
            "application_instructions": content.application_instructions,
            "starts_at": content.starts_at,
            "ends_at": content.ends_at,
            "audience_codes": list(content.audience_codes),
            "channel_codes": list(content.channel_codes),
        }

    def _announcement_payload(self, ann: Announcement) -> dict:
        version = self._current_version(ann)
        reasons = self._stale_reasons(ann)
        return {
            "announcement_reference": ann.announcement_reference,
            "origin": ann.origin,
            "status": ann.status,
            "effective_status": self._effective_status(ann),
            "publicly_live": self._publicly_live(ann),
            "employer_name": ann.employer_name,
            "current_version_number": ann.current_version_number,
            "linked_requisition_reference": ann.linked_requisition_reference,
            "cited_requisition_snapshot_number": ann.cited_requisition_snapshot_number,
            "linked_at": ann.linked_at,
            "alignment_checked_at": ann.alignment_checked_at,
            "alignment_checked_version": ann.alignment_checked_version,
            "alignment_result": ann.alignment_result,
            "external_reference": ann.external_reference,
            "link_pending": ann.link_pending,
            "withdrawn_at": ann.withdrawn_at,
            "withdrawal_reason": ann.withdrawal_reason,
            "stale": bool(reasons),
            "stale_reasons": reasons,
            "current_version": self._version_payload(version),
            "draft": None if ann.draft is None else self._content_payload(ann.draft),
            "created_at": ann.created_at,
            "updated_at": ann.updated_at,
        }

    # -- write plumbing ---------------------------------------------------- #

    def _commit(self, data: dict) -> None:
        self.config = MainModel(**data)

    def _append_event(
        self,
        data: dict,
        reference: str,
        event_type: str,
        version_number: Optional[int],
        requisition_reference: Optional[str],
        status_after: str,
    ) -> str:
        number = int(data.get("event_seq") or 0) + 1
        event_id = f"EVT-{number:04d}"
        while event_id in data["announcement_events"]:
            number += 1
            event_id = f"EVT-{number:04d}"
        data["event_seq"] = number
        data["announcement_events"][event_id] = {
            "event_id": event_id,
            "announcement_reference": reference,
            "event_type": event_type,
            "version_number": version_number,
            "requisition_reference": requisition_reference,
            "occurred_at": _stamp(self._now()),
            "status_after": status_after,
        }
        return event_id

    def _allocate_reference(self, data: dict) -> str:
        number = int(data.get("announcement_seq") or 0) + 1
        reference = f"ANN-26-{number:04d}"
        while reference in data["announcements"]:
            number += 1
            reference = f"ANN-26-{number:04d}"
        data["announcement_seq"] = number
        return reference

    # -- content validation ------------------------------------------------ #

    def _content_text(
        self,
        raw: dict,
        key: str,
        allow_empty: bool = True,
        code: str = "invalid_parameter",
    ) -> str:
        value = raw.get(key)
        if not isinstance(value, str):
            _refuse("invalid_parameter", f"{key} must be a string.", key)
        if not allow_empty and value == "":
            _refuse(code, f"{key} must not be empty.", key)
        return value

    def _codes(
        self, value, field: str, allowed: List[str], minimum: int
    ) -> List[str]:
        if not isinstance(value, list):
            _refuse("invalid_parameter", f"{field} must be a list of strings.", field)
        code = "invalid_audience_code" if field == "audience_codes" else "invalid_channel_code"
        picked: List[str] = []
        for item in value:
            if not isinstance(item, str):
                _refuse("invalid_parameter", f"{field} must contain only strings.", field)
            if item not in allowed:
                _refuse(code, f"{field} may only contain {', '.join(allowed)}.", field)
            if item not in picked:
                picked.append(item)
        if len(picked) < minimum:
            _refuse(
                "missing_audience" if field == "audience_codes" else "invalid_parameter",
                f"{field} must name at least {minimum} code(s).",
                field,
            )
        return picked

    def _validate_content(self, raw: dict) -> dict:
        out: dict = {}
        out["headline"] = self._content_text(
            raw, "headline", allow_empty=False, code="missing_public_copy"
        )
        out["body"] = self._content_text(
            raw, "body", allow_empty=False, code="missing_public_copy"
        )
        out["job_title"] = self._content_text(
            raw, "job_title", allow_empty=False, code="missing_declared_terms"
        )
        out["shift_text"] = self._content_text(
            raw, "shift_text", allow_empty=False, code="missing_declared_terms"
        )
        pay_min = _as_money(raw.get("pay_min"), "pay_min")
        pay_max = _as_money(raw.get("pay_max"), "pay_max")
        if pay_min > pay_max:
            _refuse(
                "invalid_pay_range",
                "pay_min must not be greater than pay_max.",
                "pay_min",
            )
        out["pay_min"] = float(pay_min)
        out["pay_max"] = float(pay_max)
        pay_unit = raw.get("pay_unit")
        if pay_unit is None:
            pay_unit = "HOUR"
        if not isinstance(pay_unit, str) or pay_unit not in PAY_UNITS:
            _refuse("invalid_pay_unit", "pay_unit may only be HOUR.", "pay_unit")
        out["pay_unit"] = pay_unit
        employment_type = raw.get("employment_type")
        if employment_type is not None:
            if (
                not isinstance(employment_type, str)
                or employment_type not in EMPLOYMENT_TYPES
            ):
                _refuse(
                    "invalid_employment_type",
                    f"employment_type must be one of {', '.join(EMPLOYMENT_TYPES)}.",
                    "employment_type",
                )
        out["employment_type"] = employment_type
        for key in ("location_locality", "location_region", "location_country"):
            out[key] = self._content_text(
                raw, key, allow_empty=False, code="missing_declared_terms"
            )
        experience = raw.get("experience_months")
        out["experience_months"] = (
            None if experience is None else _as_int(experience, "experience_months", minimum=0)
        )
        start_date = raw.get("start_date")
        out["start_date"] = None if start_date is None else _as_date(start_date, "start_date")
        instructions = raw.get("application_instructions")
        out["application_instructions"] = (
            None if instructions is None else _as_text(instructions, "application_instructions")
        )
        starts_text, starts_at = _as_instant(raw.get("starts_at"), "starts_at")
        ends_text, ends_at = _as_instant(raw.get("ends_at"), "ends_at")
        if ends_at <= starts_at:
            _refuse("invalid_window", "ends_at must be after starts_at.", "ends_at")
        out["starts_at"] = starts_text
        out["ends_at"] = ends_text
        out["audience_codes"] = self._codes(
            raw.get("audience_codes"), "audience_codes", AUDIENCE_CODES, 1
        )
        channels = raw.get("channel_codes")
        out["channel_codes"] = (
            [] if channels is None else self._codes(channels, "channel_codes", CHANNEL_CODES, 0)
        )
        return out

    def _merged_content(self, base: dict, overrides: dict) -> dict:
        merged = dict(base)
        for key, value in overrides.items():
            if value is not None:
                merged[key] = value
        return self._validate_content(merged)

    def _snapshot_payload(self, snap: RequisitionSnapshot) -> dict:
        return {
            "requisition_reference": snap.requisition_reference,
            "snapshot_number": snap.snapshot_number,
            "snapshot_status": snap.snapshot_status,
            "employer_name": snap.employer_name,
            "job_title": snap.job_title,
            "shift_text": snap.shift_text,
            "pay_min": snap.pay_min,
            "pay_max": snap.pay_max,
            "pay_unit": snap.pay_unit,
            "location_locality": snap.location_locality,
            "location_region": snap.location_region,
            "location_country": snap.location_country,
            "experience_months": snap.experience_months,
            "requirements_text": snap.requirements_text,
            "application_close_date": snap.application_close_date,
            "start_date": snap.start_date,
            "requisition_status": snap.requisition_status,
            "requisition_version_label": snap.requisition_version_label,
            "received_at": snap.received_at,
        }

    def _snapshot_summary(self, snap: RequisitionSnapshot) -> dict:
        return {
            "snapshot_number": snap.snapshot_number,
            "snapshot_status": snap.snapshot_status,
            "employer_name": snap.employer_name,
            "job_title": snap.job_title,
            "shift_text": snap.shift_text,
            "pay_min": snap.pay_min,
            "pay_max": snap.pay_max,
            "pay_unit": snap.pay_unit,
            "requisition_status": snap.requisition_status,
            "application_close_date": snap.application_close_date,
            "start_date": snap.start_date,
        }

    # ------------------------------------------------------------------ #
    # Reference data
    # ------------------------------------------------------------------ #

    @tool
    def get_reference_data(self) -> dict:
        """Return every closed catalog and vocabulary this console uses.

        Read-only. Call it before writing so audience, channel, status, reason and
        employment-type values are drawn from the published lists rather than guessed.

        Returns:
            The console time zone and clock instant plus the audience, channel,
            announcement-status, origin, withdrawal-reason, revision-reason,
            alignment-result, employment-type, pay-unit and requisition-status catalogs.
        """
        try:
            return {
                "time_zone": self.config.time_zone,
                "as_of": self._now_stamp(),
                "audience_codes": list(AUDIENCE_CODES),
                "channel_codes": list(CHANNEL_CODES),
                "announcement_statuses": list(ANNOUNCEMENT_STATUSES),
                "origin_codes": list(ORIGIN_CODES),
                "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
                "revision_reason_codes": list(REVISION_REASON_CODES),
                "alignment_result_codes": list(ALIGNMENT_RESULT_CODES),
                "employment_types": list(EMPLOYMENT_TYPES),
                "pay_units": list(PAY_UNITS),
                "requisition_statuses": list(REQUISITION_STATUSES),
                "event_types": list(EVENT_TYPES),
            }
        except _Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------ #
    # Requisition citations (read-only peer handoffs)
    # ------------------------------------------------------------------ #

    @tool
    def record_requisition_reference(
        self,
        requisition_reference: str,
        employer_name: str,
        job_title: str,
        shift_text: str,
        pay_min: float,
        pay_max: float,
        location_locality: str,
        location_region: str,
        location_country: str,
        application_close_date: str,
        start_date: str,
        requisition_status: Literal["open", "closed", "filled_pending_start"],
        pay_unit: Optional[Literal["HOUR"]] = None,
        experience_months: Optional[int] = None,
        requirements_text: Optional[str] = None,
        requisition_version_label: Optional[str] = None,
    ) -> dict:
        """Record the RequisitionDesk handoff as a cited, read-only requisition snapshot.

        A first supply stores snapshot 1; re-supplying the same reference with any
        different term or status appends the next snapshot as current and marks the
        earlier one superseded. An identical re-supply is refused. Announcements citing
        an older snapshot read stale; nothing is propagated to them.

        Args:
            requisition_reference: Peer-owned identifier, e.g. "REQ-26-0142".
            employer_name: Hiring organization named on the requisition.
            job_title: Requisition job title.
            shift_text: Requisition shift wording.
            pay_min: Lower hourly bound in USD, at most two decimals.
            pay_max: Upper hourly bound in USD; must be at least pay_min.
            location_locality: Work city, e.g. "Boise".
            location_region: Region code, e.g. "ID".
            location_country: ISO country code, e.g. "US".
            application_close_date: Last application date, YYYY-MM-DD.
            start_date: Target employment start date, YYYY-MM-DD.
            requisition_status: open, closed or filled_pending_start.
            pay_unit: Pay unit; only "HOUR" is accepted, default HOUR.
            experience_months: Required months of experience when stated.
            requirements_text: Free-text requirement summary when stated.
            requisition_version_label: Version label cited as evidence only; null when none.

        Returns:
            The stored snapshot with its number, status, terms and received_at, plus
            superseded_snapshot_number when it replaced an earlier snapshot.
        """
        try:
            reference = _as_text(requisition_reference, "requisition_reference", allow_empty=False)
            employer = _as_text(employer_name, "employer_name", allow_empty=False)
            title = _as_text(job_title, "job_title", allow_empty=False)
            shift = _as_text(shift_text, "shift_text", allow_empty=False)
            low = _as_money(pay_min, "pay_min")
            high = _as_money(pay_max, "pay_max")
            if low > high:
                _refuse("invalid_pay_range", "pay_min must not be greater than pay_max.", "pay_min")
            locality = _as_text(location_locality, "location_locality", allow_empty=False)
            region = _as_text(location_region, "location_region", allow_empty=False)
            country = _as_text(location_country, "location_country", allow_empty=False)
            close_date = _as_date(application_close_date, "application_close_date")
            target_start = _as_date(start_date, "start_date")
            unit = "HOUR" if pay_unit is None else pay_unit
            if unit not in PAY_UNITS:
                _refuse("invalid_pay_unit", "pay_unit may only be HOUR.", "pay_unit")
            months = (
                None
                if experience_months is None
                else _as_int(experience_months, "experience_months", minimum=0)
            )
            requirements = _opt_text(requirements_text, "requirements_text")
            label = _opt_text(requisition_version_label, "requisition_version_label")
            if requisition_status not in REQUISITION_STATUSES:
                _refuse(
                    "invalid_parameter",
                    f"requisition_status must be one of {', '.join(REQUISITION_STATUSES)}.",
                    "requisition_status",
                )

            data = self.config.model_dump()
            rows = self._snapshots_for(reference)
            candidate = {
                "employer_name": employer,
                "job_title": title,
                "shift_text": shift,
                "pay_min": float(low),
                "pay_max": float(high),
                "pay_unit": unit,
                "location_locality": locality,
                "location_region": region,
                "location_country": country,
                "experience_months": months,
                "requirements_text": requirements,
                "application_close_date": close_date,
                "start_date": target_start,
                "requisition_status": requisition_status,
                "requisition_version_label": label,
            }

            superseded_number = None
            if rows:
                current = rows[-1]
                identical = all(
                    getattr(current, key) == value for key, value in candidate.items()
                )
                if identical:
                    _refuse(
                        "requisition_snapshot_unchanged",
                        f"Requisition {reference} already has an identical current "
                        f"snapshot ({current.snapshot_number}).",
                        "requisition_reference",
                    )
                superseded_number = current.snapshot_number
                previous = data["requisition_snapshots"][current.snapshot_id]
                previous["snapshot_status"] = "superseded"
                number = superseded_number + 1
            else:
                number = 1

            snapshot_id = f"{reference}#{number}"
            record = {
                "snapshot_id": snapshot_id,
                "requisition_reference": reference,
                "snapshot_number": number,
                "snapshot_status": "current",
                "received_at": _stamp(self._now()),
            }
            record.update(candidate)
            data["requisition_snapshots"][snapshot_id] = record
            self._commit(data)

            snap = self.config.requisition_snapshots[snapshot_id]
            payload = self._snapshot_payload(snap)
            payload["superseded_snapshot_number"] = superseded_number
            return payload
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_requisition_references(
        self,
        requisition_status: Optional[Literal["open", "closed", "filled_pending_start"]] = None,
        employer_name: Optional[str] = None,
        snapshot: Optional[Literal["current", "all"]] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List the requisition references available to link an announcement to.

        Read-only. Rows are ordered by requisition reference then snapshot number and
        carry the cited terms of the selected snapshots.

        Args:
            requisition_status: Keep only references whose current snapshot has this status.
            employer_name: Keep only this employer, case-insensitive exact match.
            snapshot: "current" (default) for one row per reference, or "all" for every
                stored snapshot.
            limit: Page size 1-100, default 20.
            offset: Rows to skip, default 0.

        Returns:
            total (before paging), limit, offset and items holding each snapshot's
            reference, number, employer, terms, dates and requisition status.
        """
        try:
            limit_value, offset_value = _paging(limit, offset)
            scope = "current" if snapshot is None else snapshot
            if scope not in ("current", "all"):
                _refuse("invalid_parameter", "snapshot must be current or all.", "snapshot")
            rows = list(self.config.requisition_snapshots.values())
            if scope == "current":
                rows = [row for row in rows if row.snapshot_status == "current"]
            if requisition_status is not None:
                if requisition_status not in REQUISITION_STATUSES:
                    _refuse(
                        "invalid_parameter",
                        f"requisition_status must be one of {', '.join(REQUISITION_STATUSES)}.",
                        "requisition_status",
                    )
                rows = [row for row in rows if row.requisition_status == requisition_status]
            if employer_name is not None:
                wanted = _as_text(employer_name, "employer_name").strip().casefold()
                rows = [row for row in rows if row.employer_name.strip().casefold() == wanted]
            rows.sort(key=lambda row: (row.requisition_reference, row.snapshot_number))
            total = len(rows)
            window = rows[offset_value : offset_value + limit_value]
            items = []
            for row in window:
                items.append(
                    {
                        "requisition_reference": row.requisition_reference,
                        "snapshot_number": row.snapshot_number,
                        "snapshot_status": row.snapshot_status,
                        "employer_name": row.employer_name,
                        "job_title": row.job_title,
                        "shift_text": row.shift_text,
                        "pay_min": row.pay_min,
                        "pay_max": row.pay_max,
                        "pay_unit": row.pay_unit,
                        "location_locality": row.location_locality,
                        "location_region": row.location_region,
                        "location_country": row.location_country,
                        "application_close_date": row.application_close_date,
                        "start_date": row.start_date,
                        "requisition_status": row.requisition_status,
                        "received_at": row.received_at,
                    }
                )
            return _page(total, limit_value, offset_value, items)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_requisition_reference(self, requisition_reference: str) -> dict:
        """Read one cited requisition reference with its full snapshot history.

        Read-only. Use it to see which snapshot an announcement cited and what changed
        when RequisitionDesk re-supplied the terms.

        Args:
            requisition_reference: Identifier recorded via record_requisition_reference.

        Returns:
            The reference, its current_snapshot in full and snapshots newest first with
            number, status, pay, requisition status and received_at.
        """
        try:
            reference = self._require_requisition(requisition_reference)
            rows = self._snapshots_for(reference)
            current = rows[-1]
            history = []
            for row in reversed(rows):
                history.append(
                    {
                        "snapshot_number": row.snapshot_number,
                        "snapshot_status": row.snapshot_status,
                        "pay_min": row.pay_min,
                        "pay_max": row.pay_max,
                        "requisition_status": row.requisition_status,
                        "received_at": row.received_at,
                    }
                )
            return {
                "requisition_reference": reference,
                "current_snapshot": self._snapshot_payload(current),
                "snapshots": history,
            }
        except _Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------ #
    # Draft lifecycle
    # ------------------------------------------------------------------ #

    @tool
    def create_announcement_draft(
        self,
        employer_name: str,
        headline: str,
        body: str,
        job_title: str,
        shift_text: str,
        pay_min: float,
        pay_max: float,
        location_locality: str,
        location_region: str,
        location_country: str,
        starts_at: str,
        ends_at: str,
        audience_codes: List[str],
        pay_unit: Optional[Literal["HOUR"]] = None,
        employment_type: Optional[str] = None,
        experience_months: Optional[int] = None,
        start_date: Optional[str] = None,
        application_instructions: Optional[str] = None,
        channel_codes: Optional[List[str]] = None,
    ) -> dict:
        """Start an unpublished employer announcement and allocate its stable reference.

        The draft has no version and no public projection, so nothing downstream can see
        it until it is linked and published. Invalid values are refused and nothing is
        stored.

        Args:
            employer_name: Hiring organization shown to the public, never the agency.
            headline: Short public title, e.g. "Evening line cooks wanted".
            body: Public job copy covering duties, shift, pay wording and how to apply.
            job_title: Declared job title as the public should read it.
            shift_text: Declared shift wording, e.g. "15:00-23:00, evenings".
            pay_min: Declared lower hourly pay bound in USD, at most two decimals.
            pay_max: Declared upper hourly pay bound in USD; must be at least pay_min.
            location_locality: Declared work city, e.g. "Boise".
            location_region: Declared region code, e.g. "ID".
            location_country: Declared ISO country code, e.g. "US".
            starts_at: Window start as an ISO-8601 instant with an offset, e.g.
                "2026-07-20T08:00:00-06:00"; copy is not live before it.
            ends_at: Window end as an ISO-8601 instant with an offset; must be after
                starts_at, and the announcement reads expired from that instant.
            audience_codes: One or more of public_job_seeker, agency_recruiter,
                employer_staff.
            pay_unit: Pay unit; only "HOUR" is accepted, default HOUR.
            employment_type: schema.org employment type, e.g. FULL_TIME.
            experience_months: Declared months of required experience when stated.
            start_date: Declared employment start date YYYY-MM-DD when stated.
            application_instructions: How a reader applies, when stated.
            channel_codes: job_board, social_post, in_store_poster or email; omit when
                not yet decided.

        Returns:
            The draft announcement: announcement_reference, status, employer_name,
            draft content and created_at; pass the reference to
            link_announcement_to_requisition and then publish_announcement.
        """
        try:
            employer = _as_text(employer_name, "employer_name", allow_empty=False)
            content = self._validate_content(
                {
                    "headline": headline,
                    "body": body,
                    "job_title": job_title,
                    "shift_text": shift_text,
                    "pay_min": pay_min,
                    "pay_max": pay_max,
                    "pay_unit": pay_unit,
                    "employment_type": employment_type,
                    "location_locality": location_locality,
                    "location_region": location_region,
                    "location_country": location_country,
                    "experience_months": experience_months,
                    "start_date": start_date,
                    "application_instructions": application_instructions,
                    "starts_at": starts_at,
                    "ends_at": ends_at,
                    "audience_codes": audience_codes,
                    "channel_codes": channel_codes,
                }
            )
            data = self.config.model_dump()
            reference = self._allocate_reference(data)
            stamp = _stamp(self._now())
            data["announcements"][reference] = {
                "announcement_reference": reference,
                "origin": "authored_here",
                "status": "draft",
                "employer_name": employer,
                "current_version_number": None,
                "draft": dict(content),
                "linked_requisition_reference": None,
                "cited_requisition_snapshot_number": None,
                "linked_at": None,
                "alignment_checked_at": None,
                "alignment_checked_version": None,
                "alignment_result": None,
                "external_reference": None,
                "link_pending": False,
                "withdrawn_at": None,
                "withdrawal_reason": None,
                "created_at": stamp,
                "updated_at": stamp,
            }
            self._append_event(data, reference, "created", None, None, "draft")
            self._commit(data)
            return self._announcement_payload(self.config.announcements[reference])
        except _Refusal as exc:
            return exc.payload()

    @tool
    def update_announcement_draft(
        self,
        announcement_reference: str,
        employer_name: Optional[str] = None,
        headline: Optional[str] = None,
        body: Optional[str] = None,
        job_title: Optional[str] = None,
        shift_text: Optional[str] = None,
        pay_min: Optional[float] = None,
        pay_max: Optional[float] = None,
        pay_unit: Optional[Literal["HOUR"]] = None,
        employment_type: Optional[str] = None,
        location_locality: Optional[str] = None,
        location_region: Optional[str] = None,
        location_country: Optional[str] = None,
        experience_months: Optional[int] = None,
        start_date: Optional[str] = None,
        application_instructions: Optional[str] = None,
        starts_at: Optional[str] = None,
        ends_at: Optional[str] = None,
        audience_codes: Optional[List[str]] = None,
        channel_codes: Optional[List[str]] = None,
    ) -> dict:
        """Correct an unpublished draft's copy, terms, window or audience before it goes live.

        Only supplied fields change; the resulting draft is re-validated as a whole.
        Published or withdrawn announcements are refused and must be corrected through
        revise_announcement; a located observation is refused as immutable.

        Args:
            announcement_reference: Reference from create_announcement_draft.
            employer_name: Replacement hiring organization.
            headline: Replacement public title.
            body: Replacement public job copy.
            job_title: Replacement declared job title.
            shift_text: Replacement declared shift wording.
            pay_min: Replacement lower hourly bound in USD.
            pay_max: Replacement upper hourly bound in USD.
            pay_unit: Replacement pay unit; only "HOUR".
            employment_type: Replacement schema.org employment type.
            location_locality: Replacement work city.
            location_region: Replacement region code.
            location_country: Replacement country code.
            experience_months: Replacement required months of experience.
            start_date: Replacement employment start date YYYY-MM-DD.
            application_instructions: Replacement application instructions.
            starts_at: Replacement window start instant with offset.
            ends_at: Replacement window end instant with offset.
            audience_codes: Replacement audience segments.
            channel_codes: Replacement placement channels.

        Returns:
            The updated draft with its announcement_reference, status, employer_name,
            full draft content and updated_at.
        """
        try:
            reference = self._require_announcement(announcement_reference)
            ann = self.config.announcements[reference]
            if ann.origin == "located_external":
                _refuse(
                    "located_announcement_immutable",
                    f"{reference} is a located external observation; record a new observation "
                    "instead of editing it.",
                    "announcement_reference",
                )
            if ann.status != "draft" or ann.draft is None:
                _refuse(
                    "announcement_not_draft",
                    f"{reference} is {ann.status}; use revise_announcement to correct "
                    "published copy.",
                    "announcement_reference",
                )
            overrides = {
                "headline": headline,
                "body": body,
                "job_title": job_title,
                "shift_text": shift_text,
                "pay_min": pay_min,
                "pay_max": pay_max,
                "pay_unit": pay_unit,
                "employment_type": employment_type,
                "location_locality": location_locality,
                "location_region": location_region,
                "location_country": location_country,
                "experience_months": experience_months,
                "start_date": start_date,
                "application_instructions": application_instructions,
                "starts_at": starts_at,
                "ends_at": ends_at,
                "audience_codes": audience_codes,
                "channel_codes": channel_codes,
            }
            content = self._merged_content(self._content_payload(ann.draft), overrides)
            employer = ann.employer_name if employer_name is None else _as_text(
                employer_name, "employer_name", allow_empty=False
            )

            data = self.config.model_dump()
            data["announcements"][reference]["draft"] = content
            data["announcements"][reference]["employer_name"] = employer
            data["announcements"][reference]["updated_at"] = _stamp(self._now())
            self._append_event(data, reference, "updated", None, None, "draft")
            self._commit(data)
            return self._announcement_payload(self.config.announcements[reference])
        except _Refusal as exc:
            return exc.payload()

    @tool
    def discard_announcement_draft(self, announcement_reference: str) -> dict:
        """Delete a never-published draft so a mistaken start leaves no trace.

        Only a draft with no published version can be discarded, and its events are
        removed with it. Once any version exists the record is history and must be
        withdrawn instead.

        Args:
            announcement_reference: Draft reference to delete.

        Returns:
            announcement_reference, discarded true and discarded_at, confirming the
            reference no longer resolves.
        """
        try:
            reference = self._require_announcement(announcement_reference)
            ann = self.config.announcements[reference]
            if ann.current_version_number is not None or ann.status != "draft":
                _refuse(
                    "announcement_already_published",
                    f"{reference} has a published version and cannot be discarded; withdraw it "
                    "instead.",
                    "announcement_reference",
                )
            data = self.config.model_dump()
            stamp = _stamp(self._now())
            del data["announcements"][reference]
            for event_id in [
                key
                for key, row in data["announcement_events"].items()
                if row.get("announcement_reference") == reference
            ]:
                del data["announcement_events"][event_id]
            self._commit(data)
            return {
                "announcement_reference": reference,
                "discarded": True,
                "discarded_at": stamp,
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def link_announcement_to_requisition(
        self, announcement_reference: str, requisition_reference: str
    ) -> dict:
        """Attach an announcement to exactly one requisition reference, citing its snapshot.

        The current snapshot number of the requisition is captured at link time and is
        what later staleness is measured against. A draft may be relinked to a different
        reference; re-supplying the same reference is refused. Published, withdrawn and
        superseded announcements cannot be relinked, and a located observation accepts a
        link only once.

        Args:
            announcement_reference: Announcement to link.
            requisition_reference: Reference recorded via record_requisition_reference.

        Returns:
            The announcement_reference and status with a link object (requisition
            reference, cited snapshot number, linked_at, replaced reference) and the
            cited snapshot's terms for comparison.
        """
        try:
            reference = self._require_announcement(announcement_reference)
            target = self._require_requisition(requisition_reference)
            ann = self.config.announcements[reference]
            located = ann.origin == "located_external"
            if located:
                if ann.linked_requisition_reference is not None:
                    _refuse(
                        "located_announcement_immutable",
                        f"{reference} is a located observation already linked to "
                        f"{ann.linked_requisition_reference}; record a new observation instead.",
                        "announcement_reference",
                    )
            elif ann.status != "draft":
                _refuse(
                    "announcement_not_draft",
                    f"{reference} is {ann.status}; withdraw it and publish a successor to change "
                    "its requisition link.",
                    "announcement_reference",
                )
            if ann.linked_requisition_reference == target:
                _refuse(
                    "requisition_already_linked",
                    f"{reference} is already linked to {target}.",
                    "requisition_reference",
                )
            current = self._current_snapshot(target)
            if current is None:
                _refuse(
                    "requisition_reference_not_found",
                    f"No snapshot is recorded for {target}.",
                    "requisition_reference",
                )
            replaced = ann.linked_requisition_reference
            data = self.config.model_dump()
            row = data["announcements"][reference]
            row["linked_requisition_reference"] = target
            row["cited_requisition_snapshot_number"] = current.snapshot_number
            row["linked_at"] = _stamp(self._now())
            row["alignment_checked_at"] = None
            row["alignment_checked_version"] = None
            row["alignment_result"] = None
            row["link_pending"] = False
            row["updated_at"] = row["linked_at"]
            self._append_event(
                data,
                reference,
                "relinked" if replaced is not None else "linked",
                None,
                target,
                row["status"],
            )
            self._commit(data)
            ann = self.config.announcements[reference]
            snap = self._current_snapshot(target)
            return {
                "announcement_reference": reference,
                "status": ann.status,
                "link": {
                    "requisition_reference": target,
                    "cited_requisition_snapshot_number": ann.cited_requisition_snapshot_number,
                    "linked_at": ann.linked_at,
                    "replaced_requisition_reference": replaced,
                },
                "cited_requisition_snapshot": self._snapshot_summary(snap),
            }
        except _Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------ #
    # Publication lifecycle
    # ------------------------------------------------------------------ #

    def _require_open_linked_requisition(self, ann: Announcement) -> RequisitionSnapshot:
        if ann.linked_requisition_reference is None:
            _refuse(
                "requisition_not_open",
                f"{ann.announcement_reference} is not linked to a requisition reference.",
                "linked_requisition_reference",
            )
        snapshot = self._current_snapshot(ann.linked_requisition_reference)
        if snapshot is None or snapshot.requisition_status != "open":
            status = "unrecorded" if snapshot is None else snapshot.requisition_status
            _refuse(
                "requisition_not_open",
                f"{ann.linked_requisition_reference} is {status}; only an open requisition can be "
                "announced.",
                "linked_requisition_reference",
            )
        return snapshot

    @tool
    def publish_announcement(self, announcement_reference: str) -> dict:
        """Freeze a completed draft into version 1 and make the employer message live.

        All preconditions are checked before anything is stored: the announcement must
        still be a draft, its employer must equal the linked requisition's employer, the
        copy and declared terms must be complete, the linked requisition must be open,
        at least one audience must be named and the window must end after it starts and
        after the current clock, so a publication that could never be live is refused. A
        future window start is accepted and the copy stays non-live until that instant.

        Args:
            announcement_reference: Draft announcement to publish.

        Returns:
            The published announcement with status, effective_status, publicly_live,
            current_version_number 1, the linked requisition reference and the frozen
            version's window and audience.
        """
        try:
            reference = self._require_announcement(announcement_reference)
            ann = self.config.announcements[reference]
            if ann.origin == "located_external":
                _refuse(
                    "located_announcement_immutable",
                    f"{reference} is a located observation; record a new observation instead.",
                    "announcement_reference",
                )
            if ann.status != "draft" or ann.draft is None:
                _refuse(
                    "announcement_not_draft",
                    f"{reference} is {ann.status}; only a draft can be published.",
                    "announcement_reference",
                )
            draft = self._content_payload(ann.draft)
            if not isinstance(ann.employer_name, str) or ann.employer_name == "":
                _refuse(
                    "employer_mismatch",
                    "An employer name is required before publication.",
                    "employer_name",
                )
            if not draft.get("headline") or not draft.get("body"):
                _refuse(
                    "missing_public_copy",
                    "headline and body must both be non-empty before publication.",
                    "headline",
                )
            for key in (
                "job_title",
                "location_locality",
                "location_region",
                "location_country",
            ):
                if not draft.get(key):
                    _refuse(
                        "missing_declared_terms",
                        f"{key} must be stated before publication.",
                        key,
                    )
            if draft.get("pay_min") is None or draft.get("pay_max") is None:
                _refuse(
                    "missing_declared_terms",
                    "pay_min and pay_max must be stated before publication.",
                    "pay_min",
                )
            snapshot = self._require_open_linked_requisition(ann)
            if snapshot.employer_name != ann.employer_name:
                _refuse(
                    "employer_mismatch",
                    f"The announcement names {ann.employer_name!r} but "
                    f"{ann.linked_requisition_reference} names {snapshot.employer_name!r}.",
                    "employer_name",
                )
            if not draft.get("audience_codes"):
                _refuse(
                    "missing_audience",
                    "At least one audience code is required before publication.",
                    "audience_codes",
                )
            starts_text, starts_at = _as_instant(draft.get("starts_at"), "starts_at")
            ends_text, ends_at = _as_instant(draft.get("ends_at"), "ends_at")
            if ends_at <= starts_at:
                _refuse("invalid_window", "ends_at must be after starts_at.", "ends_at")
            if ends_at <= self._now():
                _refuse(
                    "window_in_past",
                    "ends_at would already have passed at the current clock; a publication "
                    "window must still be open. Move the window forward before publishing.",
                    "ends_at",
                )

            data = self.config.model_dump()
            stamp = _stamp(self._now())
            version = dict(draft)
            version["version_id"] = f"{reference}#v1"
            version["announcement_reference"] = reference
            version["version_number"] = 1
            version["version_status"] = "published"
            version["revision_reason"] = None
            version["supersedes_version_number"] = None
            version["external_reference"] = None
            version["observed_at"] = None
            version["created_at"] = stamp
            data["announcement_versions"][version["version_id"]] = version
            row = data["announcements"][reference]
            row["status"] = "published"
            row["current_version_number"] = 1
            row["draft"] = None
            row["updated_at"] = stamp
            self._append_event(
                data, reference, "published", 1, ann.linked_requisition_reference, "published"
            )
            self._commit(data)
            return self._announcement_payload(self.config.announcements[reference])
        except _Refusal as exc:
            return exc.payload()

    @tool
    def revise_announcement(
        self,
        announcement_reference: str,
        revision_reason: Literal[
            "terms_changed",
            "copy_correction",
            "window_change",
            "audience_change",
            "employer_correction",
            "observation_corrected",
        ],
        headline: Optional[str] = None,
        body: Optional[str] = None,
        job_title: Optional[str] = None,
        shift_text: Optional[str] = None,
        pay_min: Optional[float] = None,
        pay_max: Optional[float] = None,
        pay_unit: Optional[Literal["HOUR"]] = None,
        employment_type: Optional[str] = None,
        location_locality: Optional[str] = None,
        location_region: Optional[str] = None,
        location_country: Optional[str] = None,
        experience_months: Optional[int] = None,
        start_date: Optional[str] = None,
        application_instructions: Optional[str] = None,
        starts_at: Optional[str] = None,
        ends_at: Optional[str] = None,
        audience_codes: Optional[List[str]] = None,
        channel_codes: Optional[List[str]] = None,
    ) -> dict:
        """Freeze a corrected version n+1 of a published announcement, superseding version n.

        Only supplied fields change; the resulting version is re-validated as a whole,
        the employer must match the linked requisition's current snapshot and that
        requisition must still be open. The previous version stays readable. A window
        that would already have ended is refused, because ending early requires
        withdraw_announcement. Revision re-cites the requisition's current snapshot and
        clears the recorded alignment readback.

        Args:
            announcement_reference: Published announcement to revise.
            revision_reason: terms_changed, copy_correction, window_change,
                audience_change, employer_correction or observation_corrected.
            headline: Replacement public title.
            body: Replacement public job copy.
            job_title: Replacement declared job title.
            shift_text: Replacement declared shift wording.
            pay_min: Replacement lower hourly bound in USD.
            pay_max: Replacement upper hourly bound in USD.
            pay_unit: Replacement pay unit; only "HOUR".
            employment_type: Replacement schema.org employment type.
            location_locality: Replacement work city.
            location_region: Replacement region code.
            location_country: Replacement country code.
            experience_months: Replacement required months of experience.
            start_date: Replacement employment start date YYYY-MM-DD.
            application_instructions: Replacement application instructions.
            starts_at: Replacement window start instant with offset.
            ends_at: Replacement window end instant with offset; must be after the clock.
            audience_codes: Replacement audience segments.
            channel_codes: Replacement placement channels.

        Returns:
            The announcement with status, effective_status, publicly_live, the new
            current_version_number, the linked requisition reference and the new version.
        """
        try:
            reference = self._require_announcement(announcement_reference)
            ann = self.config.announcements[reference]
            if ann.origin == "located_external":
                _refuse(
                    "located_announcement_immutable",
                    f"{reference} is a located observation; record a new observation instead.",
                    "announcement_reference",
                )
            if ann.status in ("withdrawn", "superseded"):
                _refuse(
                    "announcement_withdrawn",
                    f"{reference} is {ann.status}; publish a successor announcement instead of "
                    "revising it.",
                    "announcement_reference",
                )
            current = self._current_version(ann)
            if current is None:
                _refuse(
                    "announcement_not_published",
                    f"{reference} has no published version; use publish_announcement.",
                    "announcement_reference",
                )
            if revision_reason not in REVISION_REASON_CODES:
                _refuse(
                    "invalid_parameter",
                    f"revision_reason must be one of {', '.join(REVISION_REASON_CODES)}.",
                    "revision_reason",
                )
            overrides = {
                "headline": headline,
                "body": body,
                "job_title": job_title,
                "shift_text": shift_text,
                "pay_min": pay_min,
                "pay_max": pay_max,
                "pay_unit": pay_unit,
                "employment_type": employment_type,
                "location_locality": location_locality,
                "location_region": location_region,
                "location_country": location_country,
                "experience_months": experience_months,
                "start_date": start_date,
                "application_instructions": application_instructions,
                "starts_at": starts_at,
                "ends_at": ends_at,
                "audience_codes": audience_codes,
                "channel_codes": channel_codes,
            }
            content = self._merged_content(self._version_payload(current), overrides)
            snapshot = self._require_open_linked_requisition(ann)
            if snapshot.employer_name != ann.employer_name:
                _refuse(
                    "employer_mismatch",
                    f"The announcement names {ann.employer_name!r} but "
                    f"{ann.linked_requisition_reference} names {snapshot.employer_name!r}.",
                    "employer_name",
                )
            _, ends_at = _as_instant(content["ends_at"], "ends_at")
            if ends_at <= self._now():
                _refuse(
                    "window_in_past",
                    "ends_at would already have passed; withdraw_announcement ends a window "
                    "early instead of a revision.",
                    "ends_at",
                )
            number = ann.current_version_number + 1
            data = self.config.model_dump()
            stamp = _stamp(self._now())
            version = dict(content)
            version["version_id"] = f"{reference}#v{number}"
            version["announcement_reference"] = reference
            version["version_number"] = number
            version["version_status"] = "published"
            version["revision_reason"] = revision_reason
            version["supersedes_version_number"] = ann.current_version_number
            version["external_reference"] = current.external_reference
            version["observed_at"] = current.observed_at
            version["created_at"] = stamp
            data["announcement_versions"][version["version_id"]] = version
            previous = data["announcement_versions"][current.version_id]
            previous["version_status"] = "superseded"
            row = data["announcements"][reference]
            row["current_version_number"] = number
            row["cited_requisition_snapshot_number"] = snapshot.snapshot_number
            row["alignment_checked_at"] = None
            row["alignment_checked_version"] = None
            row["alignment_result"] = None
            row["updated_at"] = stamp
            self._append_event(
                data, reference, "revised", number, ann.linked_requisition_reference, row["status"]
            )
            self._commit(data)
            return self._announcement_payload(self.config.announcements[reference])
        except _Refusal as exc:
            return exc.payload()

    @tool
    def withdraw_announcement(
        self,
        announcement_reference: str,
        reason: Literal[
            "terms_changed",
            "requisition_closed",
            "employer_request",
            "published_in_error",
            "replaced_by_successor",
        ],
        effective_at: Optional[str] = None,
    ) -> dict:
        """End an announcement's publication early with a coded reason.

        The live version becomes withdrawn and the record keeps every version readable,
        but the announcement no longer reads as live copy. The effective instant may be
        now or earlier, never later. Reason replaced_by_successor stores the announcement
        as superseded. A withdrawn announcement cannot be republished or relinked.

        Args:
            announcement_reference: Published announcement to withdraw.
            reason: terms_changed, requisition_closed, employer_request,
                published_in_error or replaced_by_successor.
            effective_at: Offset-bearing instant the withdrawal takes effect; defaults to
                the current clock and may not be in the future.

        Returns:
            The announcement_reference with status, effective_status, publicly_live
            false, withdrawal_reason, withdrawn_at and withdrawn_version_number.
        """
        try:
            reference = self._require_announcement(announcement_reference)
            ann = self.config.announcements[reference]
            if ann.origin == "located_external" and ann.status in ("withdrawn", "superseded"):
                _refuse(
                    "already_withdrawn",
                    f"{reference} was withdrawn on {ann.withdrawn_at}.",
                    "announcement_reference",
                )
            if reason not in WITHDRAWAL_REASON_CODES:
                _refuse(
                    "invalid_parameter",
                    f"reason must be one of {', '.join(WITHDRAWAL_REASON_CODES)}.",
                    "reason",
                )
            current = self._current_version(ann)
            if current is None or ann.status != "published":
                _refuse(
                    "announcement_not_published",
                    f"{reference} is {ann.status} with no live published version to withdraw.",
                    "announcement_reference",
                )
            now = self._now()
            if effective_at is None:
                stamp = _stamp(now)
            else:
                _, moment = _as_instant(effective_at, "effective_at")
                if moment > now:
                    _refuse(
                        "effective_at_in_future",
                        "effective_at cannot be later than the current clock.",
                        "effective_at",
                    )
                stamp = _stamp(moment)
            new_status = "superseded" if reason == "replaced_by_successor" else "withdrawn"
            data = self.config.model_dump()
            data["announcement_versions"][current.version_id]["version_status"] = "withdrawn"
            row = data["announcements"][reference]
            row["status"] = new_status
            row["withdrawn_at"] = stamp
            row["withdrawal_reason"] = reason
            row["updated_at"] = _stamp(now)
            self._append_event(
                data, reference, "withdrawn", current.version_number, ann.linked_requisition_reference, new_status
            )
            self._commit(data)
            ann = self.config.announcements[reference]
            return {
                "announcement_reference": reference,
                "status": ann.status,
                "effective_status": self._effective_status(ann),
                "publicly_live": self._publicly_live(ann),
                "withdrawal_reason": ann.withdrawal_reason,
                "withdrawn_at": ann.withdrawn_at,
                "withdrawn_version_number": current.version_number,
                "current_version_number": ann.current_version_number,
                "linked_requisition_reference": ann.linked_requisition_reference,
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def record_located_announcement(
        self,
        employer_name: str,
        headline: str,
        body: str,
        job_title: str,
        shift_text: str,
        pay_min: float,
        pay_max: float,
        location_locality: str,
        location_region: str,
        location_country: str,
        starts_at: str,
        ends_at: str,
        audience_codes: List[str],
        external_reference: str,
        observed_at: str,
        requisition_reference: Optional[str] = None,
        pay_unit: Optional[Literal["HOUR"]] = None,
        employment_type: Optional[str] = None,
        experience_months: Optional[int] = None,
        start_date: Optional[str] = None,
        application_instructions: Optional[str] = None,
        channel_codes: Optional[List[str]] = None,
    ) -> dict:
        """Register an announcement the employer already published elsewhere as an observation.

        A new external_reference creates a located announcement with version 1; a known
        external_reference appends a corrected observation as the next version, keeping
        every earlier one readable. Located copy is never edited in place. The observed
        instant may not be later than the clock or earlier than the prior observation.

        Args:
            employer_name: Hiring organization named on the external announcement.
            headline: Headline observed on the external announcement.
            body: Public copy observed on the external announcement.
            job_title: Job title stated in the observed announcement.
            shift_text: Shift wording stated in the observed announcement.
            pay_min: Lower hourly bound stated, USD, at most two decimals.
            pay_max: Upper hourly bound stated, USD; must be at least pay_min.
            location_locality: Work city stated.
            location_region: Region code stated.
            location_country: Country code stated.
            starts_at: Observed publication start instant with offset.
            ends_at: Observed publication end instant with offset; must be after starts_at.
            audience_codes: Audience segments the posting was aimed at.
            external_reference: Source URL or reference; a known value records a correction.
            observed_at: Offset-bearing instant the posting was observed.
            requisition_reference: Reference already recorded here to link to; omit when the
                target is not yet known, then link_announcement_to_requisition may attach it
                once. On a correction the link captured at creation is kept, and a different
                reference is refused because a located observation cannot be rebound.
            pay_unit: Pay unit stated; only "HOUR", default HOUR.
            employment_type: schema.org employment type stated, when given.
            experience_months: Months of experience stated, when given.
            start_date: Employment start date stated YYYY-MM-DD, when given.
            application_instructions: Application instructions stated, when given.
            channel_codes: Channels the external posting appeared on, when given.

        Returns:
            The located announcement with announcement_reference, version number, link
            state and window; corrections return the same reference at the next version.
        """
        try:
            employer = _as_text(employer_name, "employer_name", allow_empty=False)
            source = _as_text(external_reference, "external_reference", allow_empty=False)
            observed_text, observed_moment = _as_instant(observed_at, "observed_at")
            now = self._now()
            if observed_moment > now:
                _refuse(
                    "observed_at_in_future",
                    "observed_at cannot be later than the current clock.",
                    "observed_at",
                )
            content = self._validate_content(
                {
                    "headline": headline,
                    "body": body,
                    "job_title": job_title,
                    "shift_text": shift_text,
                    "pay_min": pay_min,
                    "pay_max": pay_max,
                    "pay_unit": pay_unit,
                    "employment_type": employment_type,
                    "location_locality": location_locality,
                    "location_region": location_region,
                    "location_country": location_country,
                    "experience_months": experience_months,
                    "start_date": start_date,
                    "application_instructions": application_instructions,
                    "starts_at": starts_at,
                    "ends_at": ends_at,
                    "audience_codes": audience_codes,
                    "channel_codes": channel_codes,
                }
            )
            target = None
            if requisition_reference is not None:
                target = self._require_requisition(requisition_reference)
            existing = [
                ann
                for ann in self.config.announcements.values()
                if ann.origin == "located_external" and ann.external_reference == source
            ]
            data = self.config.model_dump()
            stamp = _stamp(now)
            if existing:
                ann = existing[0]
                prior = self._current_version(ann)
                if prior is None:
                    _refuse(
                        "announcement_not_published",
                        f"{ann.announcement_reference} has no observable version.",
                        "external_reference",
                    )
                _, prior_observed = _as_instant(prior.observed_at, "observed_at")
                if observed_moment < prior_observed:
                    _refuse(
                        "observed_at_before_previous",
                        f"observed_at cannot precede the prior observation at {prior.observed_at}.",
                        "observed_at",
                    )
                kept_link = ann.linked_requisition_reference
                if target is not None and kept_link is not None and target != kept_link:
                    _refuse(
                        "located_announcement_immutable",
                        f"{ann.announcement_reference} is already linked to {kept_link}; a "
                        "located observation keeps the link captured at creation, so a "
                        "different requisition needs a distinct announcement.",
                        "requisition_reference",
                    )
                number = ann.current_version_number + 1
                version = dict(content)
                version["version_id"] = f"{ann.announcement_reference}#v{number}"
                version["announcement_reference"] = ann.announcement_reference
                version["version_number"] = number
                version["version_status"] = "published"
                version["revision_reason"] = "observation_corrected"
                version["supersedes_version_number"] = ann.current_version_number
                version["external_reference"] = source
                version["observed_at"] = observed_text
                version["created_at"] = stamp
                data["announcement_versions"][version["version_id"]] = version
                data["announcement_versions"][prior.version_id]["version_status"] = "superseded"
                row = data["announcements"][ann.announcement_reference]
                row["current_version_number"] = number
                row["employer_name"] = employer
                row["updated_at"] = stamp
                if kept_link is None and target is not None:
                    snap = self._current_snapshot(target)
                    row["linked_requisition_reference"] = target
                    row["cited_requisition_snapshot_number"] = (
                        None if snap is None else snap.snapshot_number
                    )
                    row["linked_at"] = stamp
                    row["link_pending"] = False
                self._append_event(
                    data,
                    ann.announcement_reference,
                    "located",
                    number,
                    row["linked_requisition_reference"],
                    row["status"],
                )
                self._commit(data)
                return self._announcement_payload(
                    self.config.announcements[ann.announcement_reference]
                )

            reference = self._allocate_reference(data)
            data["announcements"][reference] = {
                "announcement_reference": reference,
                "origin": "located_external",
                "status": "published",
                "employer_name": employer,
                "current_version_number": 1,
                "draft": None,
                "linked_requisition_reference": target,
                "cited_requisition_snapshot_number": None,
                "linked_at": stamp if target is not None else None,
                "alignment_checked_at": None,
                "alignment_checked_version": None,
                "alignment_result": None,
                "external_reference": source,
                "link_pending": target is None,
                "withdrawn_at": None,
                "withdrawal_reason": None,
                "created_at": stamp,
                "updated_at": stamp,
            }
            if target is not None:
                snap = self._current_snapshot(target)
                data["announcements"][reference]["cited_requisition_snapshot_number"] = (
                    None if snap is None else snap.snapshot_number
                )
            version = dict(content)
            version["version_id"] = f"{reference}#v1"
            version["announcement_reference"] = reference
            version["version_number"] = 1
            version["version_status"] = "published"
            version["revision_reason"] = None
            version["supersedes_version_number"] = None
            version["external_reference"] = source
            version["observed_at"] = observed_text
            version["created_at"] = stamp
            data["announcement_versions"][version["version_id"]] = version
            self._append_event(data, reference, "located", 1, target, "published")
            self._commit(data)
            return self._announcement_payload(self.config.announcements[reference])
        except _Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------ #
    # Reads
    # ------------------------------------------------------------------ #

    @tool
    def list_announcements(
        self,
        status: Optional[
            Literal["draft", "published", "expired", "withdrawn", "superseded"]
        ] = None,
        requisition_reference: Optional[str] = None,
        audience_code: Optional[
            Literal["public_job_seeker", "agency_recruiter", "employer_staff"]
        ] = None,
        employer_name: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List this console's announcements with their status, window, audience and link.

        Read-only. Rows are newest-updated first and carry both the stored status and the
        effective status computed at the clock, so an announcement past its window shows
        as expired without any write.

        Args:
            status: Keep only this effective status: draft, published, expired, withdrawn
                or superseded.
            requisition_reference: Keep only announcements linked to this reference.
            audience_code: Keep only announcements whose current version targets this
                audience segment.
            employer_name: Keep only this employer, case-insensitive exact match.
            limit: Page size 1-100, default 20.
            offset: Rows to skip, default 0.

        Returns:
            total (before paging), limit, offset and items with announcement_reference,
            statuses, liveness, headline, version number, link and staleness.
        """
        try:
            limit_value, offset_value = _paging(limit, offset)
            if status is not None and status not in ANNOUNCEMENT_STATUSES:
                _refuse(
                    "invalid_parameter",
                    f"status must be one of {', '.join(ANNOUNCEMENT_STATUSES)}.",
                    "status",
                )
            if audience_code is not None and audience_code not in AUDIENCE_CODES:
                _refuse(
                    "invalid_parameter",
                    f"audience_code must be one of {', '.join(AUDIENCE_CODES)}.",
                    "audience_code",
                )
            rows = []
            for ann in self.config.announcements.values():
                if status is not None and self._effective_status(ann) != status:
                    continue
                if (
                    requisition_reference is not None
                    and ann.linked_requisition_reference != requisition_reference
                ):
                    continue
                version = self._current_version(ann)
                if audience_code is not None:
                    codes = [] if version is None else list(version.audience_codes)
                    if audience_code not in codes:
                        continue
                if employer_name is not None:
                    wanted = _as_text(employer_name, "employer_name").strip().casefold()
                    if ann.employer_name.strip().casefold() != wanted:
                        continue
                rows.append(ann)
            rows.sort(key=lambda row: row.announcement_reference)
            rows.sort(key=lambda row: row.updated_at, reverse=True)
            total = len(rows)
            window = rows[offset_value : offset_value + limit_value]
            items = []
            for ann in window:
                version = self._current_version(ann)
                reasons = self._stale_reasons(ann)
                items.append(
                    {
                        "announcement_reference": ann.announcement_reference,
                        "origin": ann.origin,
                        "status": ann.status,
                        "effective_status": self._effective_status(ann),
                        "publicly_live": self._publicly_live(ann),
                        "employer_name": ann.employer_name,
                        "headline": None if version is None else version.headline,
                        "current_version_number": ann.current_version_number,
                        "linked_requisition_reference": ann.linked_requisition_reference,
                        "starts_at": None if version is None else version.starts_at,
                        "ends_at": None if version is None else version.ends_at,
                        "audience_codes": [] if version is None else list(version.audience_codes),
                        "stale": bool(reasons),
                        "stale_reasons": reasons,
                        "updated_at": ann.updated_at,
                    }
                )
            return _page(total, limit_value, offset_value, items)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_announcement(self, announcement_reference: str) -> dict:
        """Read one announcement in operator view with its link, staleness and readback.

        Read-only. Use it to decide whether to revise, withdraw or leave an announcement
        alone after a requisition re-supply or an alignment mismatch.

        Args:
            announcement_reference: Announcement to read, e.g. "ANN-26-0031".

        Returns:
            The announcement with stored and effective status, publicly_live, employer,
            version pointer, link, alignment summary, stale_reasons and current_version
            (plus draft content while unpublished).
        """
        try:
            reference = self._require_announcement(announcement_reference)
            return self._announcement_payload(self.config.announcements[reference])
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_public_announcement(self, announcement_reference: str) -> dict:
        """Read the public-safe projection a recruiter or the candidate board uses.

        Read-only and public data only: it never returns internal notes, the event log,
        alignment results or requisition terms. A draft is refused; a future window or an
        ended or withdrawn announcement returns its copy as history with publicly_live
        false, so a reader never mistakes it for an open posting.

        Args:
            announcement_reference: Public announcement reference shown with the opening.

        Returns:
            The headline, body, declared public terms, job_location, date_posted,
            valid_through, audience, channels, employer, version_number, status and
            withdrawal_reason with publicly_live.
        """
        try:
            reference = self._require_announcement(announcement_reference)
            ann = self.config.announcements[reference]
            version = self._current_version(ann)
            if ann.status == "draft" or version is None:
                _refuse(
                    "announcement_not_public",
                    f"{reference} is still a draft and has no public text.",
                    "announcement_reference",
                )
            return {
                "announcement_reference": ann.announcement_reference,
                "version_number": version.version_number,
                "origin": ann.origin,
                "employer_name": ann.employer_name,
                "headline": version.headline,
                "body": version.body,
                "job_title": version.job_title,
                "shift_text": version.shift_text,
                "pay_min": version.pay_min,
                "pay_max": version.pay_max,
                "pay_unit": version.pay_unit,
                "employment_type": version.employment_type,
                "job_location": {
                    "address_locality": version.location_locality,
                    "address_region": version.location_region,
                    "address_country": version.location_country,
                },
                "experience_months": version.experience_months,
                "start_date": version.start_date,
                "application_instructions": version.application_instructions,
                "date_posted": version.starts_at,
                "valid_through": version.ends_at,
                "audience_codes": list(version.audience_codes),
                "channel_codes": list(version.channel_codes),
                "status": self._effective_status(ann),
                "withdrawal_reason": ann.withdrawal_reason,
                "publicly_live": self._publicly_live(ann),
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_announcement_versions(
        self, announcement_reference: str, version_number: Optional[int] = None
    ) -> dict:
        """List the immutable version chain of one announcement, newest first.

        Read-only. Every published or observed version is returned with its status, so a
        reader can see exactly what the public saw at each point and which version
        superseded which. A draft has no versions.

        Args:
            announcement_reference: Announcement whose versions to list.
            version_number: Return only this version; omit to list them all.

        Returns:
            announcement_reference, total and items holding each version's number, status,
            copy, terms, window, audience, channels, revision_reason and created_at.
        """
        try:
            reference = self._require_announcement(announcement_reference)
            rows = [
                version
                for version in self.config.announcement_versions.values()
                if version.announcement_reference == reference
            ]
            rows.sort(key=lambda row: row.version_number, reverse=True)
            if version_number is not None:
                wanted = _as_int(version_number, "version_number", minimum=1)
                rows = [row for row in rows if row.version_number == wanted]
                if not rows:
                    _refuse(
                        "version_not_found",
                        f"{reference} has no version {wanted}.",
                        "version_number",
                    )
            return {
                "announcement_reference": reference,
                "total": len(rows),
                "items": [self._version_payload(row) for row in rows],
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_announcement_events(
        self,
        announcement_reference: str,
        event_type: Optional[
            Literal[
                "created",
                "updated",
                "linked",
                "relinked",
                "published",
                "revised",
                "withdrawn",
                "alignment_checked",
                "located",
            ]
        ] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List the append-only action trail of one announcement, oldest first.

        Read-only. Each row is a dated action with the version and requisition concerned,
        so a handoff or a mismatch report can be traced to what the operator did.

        Args:
            announcement_reference: Announcement whose trail to read.
            event_type: created, updated, linked, relinked, published, revised, withdrawn,
                alignment_checked or located; omit for all.
            limit: Page size 1-100, default 50.
            offset: Rows to skip, default 0.

        Returns:
            announcement_reference, total (before paging) and items with event_id,
            event_type, version_number, requisition_reference, occurred_at and
            status_after.
        """
        try:
            reference = self._require_announcement(announcement_reference)
            if event_type is not None and event_type not in EVENT_TYPES:
                _refuse(
                    "invalid_parameter",
                    f"event_type must be one of {', '.join(EVENT_TYPES)}.",
                    "event_type",
                )
            limit_value = 50 if limit is None else _as_int(limit, "limit")
            offset_value = 0 if offset is None else _as_int(offset, "offset", minimum=0)
            if limit_value < 1 or limit_value > 100:
                _refuse("invalid_parameter", "limit must be between 1 and 100.", "limit")
            rows = [
                row
                for row in self.config.announcement_events.values()
                if row.announcement_reference == reference
            ]
            if event_type is not None:
                rows = [row for row in rows if row.event_type == event_type]
            rows.sort(key=lambda row: row.event_id)
            total = len(rows)
            window = rows[offset_value : offset_value + limit_value]
            items = []
            for row in window:
                items.append(
                    {
                        "event_id": row.event_id,
                        "event_type": row.event_type,
                        "version_number": row.version_number,
                        "requisition_reference": row.requisition_reference,
                        "occurred_at": row.occurred_at,
                        "status_after": row.status_after,
                    }
                )
            return {"announcement_reference": reference, "total": total, "items": items}
        except _Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------ #
    # Alignment readback
    # ------------------------------------------------------------------ #

    def _compare(self, field: str, announcement_value, requisition_value) -> dict:
        if announcement_value is None or requisition_value is None:
            result = "unknown"
        elif announcement_value == requisition_value:
            result = "matched"
        else:
            result = "mismatched"
        return {
            "field": field,
            "announcement_value": announcement_value,
            "requisition_value": requisition_value,
            "result": result,
        }

    @tool
    def check_announcement_alignment(self, announcement_reference: str) -> dict:
        """Compare a published announcement field by field against its cited requisition.

        The readback is computed, not authoritative: it compares the current version with
        the requisition's current snapshot and records only that check on the announcement
        and the event log. It never edits copy, terms or status and never approves a match;
        a recorded mismatch keeps the announcement flagged stale until a revision clears
        it. A field either side leaves unstated is 'unknown', never 'matched'.

        Args:
            announcement_reference: Published announcement to compare.

        Returns:
            version_number, the cited and current snapshot numbers, overall_result,
            checked_at, stale with stale_reasons, and the per-field list of
            announcement_value, requisition_value and result.
        """
        try:
            reference = self._require_announcement(announcement_reference)
            ann = self.config.announcements[reference]
            version = self._current_version(ann)
            if version is None:
                _refuse(
                    "announcement_not_published",
                    f"{reference} has no published version to compare.",
                    "announcement_reference",
                )
            if ann.linked_requisition_reference is None:
                _refuse(
                    "announcement_not_linked",
                    f"{reference} is not linked to a requisition reference.",
                    "announcement_reference",
                )
            snapshot = self._current_snapshot(ann.linked_requisition_reference)
            if snapshot is None:
                _refuse(
                    "requisition_reference_not_found",
                    f"No snapshot is recorded for {ann.linked_requisition_reference}.",
                    "linked_requisition_reference",
                )
            _, ends_at = _as_instant(version.ends_at, "ends_at")
            window_end_date = _to_boise(ends_at).date().isoformat()
            fields = [
                self._compare("employer_name", ann.employer_name, snapshot.employer_name),
                self._compare("job_title", version.job_title, snapshot.job_title),
                self._compare("shift_text", version.shift_text, snapshot.shift_text),
                self._compare("pay_min", version.pay_min, snapshot.pay_min),
                self._compare("pay_max", version.pay_max, snapshot.pay_max),
                self._compare(
                    "location_locality", version.location_locality, snapshot.location_locality
                ),
                self._compare("location_region", version.location_region, snapshot.location_region),
                self._compare(
                    "location_country", version.location_country, snapshot.location_country
                ),
                self._compare(
                    "experience_months", version.experience_months, snapshot.experience_months
                ),
                self._compare("start_date", version.start_date, snapshot.start_date),
                self._compare(
                    "window_end_date", window_end_date, snapshot.application_close_date
                ),
            ]
            results = [row["result"] for row in fields]
            if "mismatched" in results:
                overall = "mismatched"
            elif all(result == "matched" for result in results):
                overall = "matched"
            else:
                overall = "unknown"
            stamp = _stamp(self._now())
            data = self.config.model_dump()
            row = data["announcements"][reference]
            row["alignment_checked_at"] = stamp
            row["alignment_checked_version"] = version.version_number
            row["alignment_result"] = overall
            row["updated_at"] = stamp
            self._append_event(
                data,
                reference,
                "alignment_checked",
                version.version_number,
                ann.linked_requisition_reference,
                row["status"],
            )
            self._commit(data)
            updated = self.config.announcements[reference]
            reasons = self._stale_reasons(updated)
            return {
                "announcement_reference": reference,
                "version_number": version.version_number,
                "requisition_reference": ann.linked_requisition_reference,
                "cited_requisition_snapshot_number": ann.cited_requisition_snapshot_number,
                "current_requisition_snapshot_number": snapshot.snapshot_number,
                "overall_result": overall,
                "checked_at": stamp,
                "stale": bool(reasons),
                "stale_reasons": reasons,
                "fields": fields,
            }
        except _Refusal as exc:
            return exc.payload()


DATABASE_SCHEMA = [
    RequisitionSnapshot,
    ContentFields,
    DraftContent,
    AnnouncementVersion,
    Announcement,
    AnnouncementEvent,
    MainModel,
]

TOOL_CLASS = AnnouncementBoard
