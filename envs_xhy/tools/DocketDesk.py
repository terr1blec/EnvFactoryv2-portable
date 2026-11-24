"""DocketDesk - the Clearwater Community Legal Clinic filing-deadline calendar desk."""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata may be unavailable in a bare image
    from zoneinfo import ZoneInfo

    NY_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    NY_TZ = timezone(timedelta(hours=-4))

CASE_NUMBER_PATTERN = re.compile(r"^\d{2}-\d{6}-[A-Za-z0-9]{1,8}$")

COURT_NAMES: Dict[str, str] = {
    "PINELLAS-COUNTY": "Pinellas County Court, Sixth Judicial Circuit",
    "PINELLAS-CIRCUIT": "Pinellas County Circuit Court, Sixth Judicial Circuit",
}

TRIGGER_EVENT_TYPES: List[str] = [
    "service_of_summons_and_complaint",
    "service_of_notice_of_hearing",
    "service_of_order",
    "entry_of_order",
    "service_of_motion",
]

LEGAL_HOLIDAYS_2026: Dict[str, str] = {
    "2026-01-01": "New Year's Day",
    "2026-01-19": "Martin Luther King, Jr. Day",
    "2026-02-16": "Washington's Birthday",
    "2026-05-25": "Memorial Day",
    "2026-07-03": "Independence Day (observed)",
    "2026-07-04": "Independence Day",
    "2026-09-07": "Labor Day",
    "2026-10-12": "Columbus Day",
    "2026-11-11": "Veterans' Day",
    "2026-11-26": "Thanksgiving Day",
    "2026-12-25": "Christmas Day",
}

COUNTING_METHODS: List[Dict[str, object]] = [
    {
        "code": "calendar_days_exclude_trigger",
        "definition": (
            "Exclude the trigger day, count every intermediate day including weekends and legal "
            "holidays, and roll the last day forward off a Saturday, Sunday or legal holiday."
        ),
        "governing_source": "Fla. R. Jud. Admin. 2.514(a)(1); Fla. R. Civ. P. 1.090",
        "allowed_for_anchors": ["/83.60/1", "/83.56/3", "/83.56/2/b", "/2.514/a/1"],
    },
    {
        "code": "short_period_exclude_intermediate_nonbusiness",
        "definition": (
            "Period under 7 days: exclude the trigger day and intermediate Saturdays, Sundays and "
            "legal holidays, count the rest, and roll the last day forward off a non-business day."
        ),
        "governing_source": "Fla. R. Jud. Admin. 2.514(a)(1)",
        "allowed_for_anchors": ["/83.60/1", "/83.56/3", "/83.56/2/b", "/2.514/a/1"],
    },
    {
        "code": "plus_mail_service_days",
        "definition": (
            "Add 5 days after the period would otherwise expire; permitted only when service was by mail."
        ),
        "governing_source": "Fla. R. Jud. Admin. 2.514(b)",
        "allowed_for_anchors": ["/83.60/1", "/83.56/3", "/83.56/2/b", "/2.514/b"],
    },
]

COUNTING_METHOD_CODES: List[str] = [str(row["code"]) for row in COUNTING_METHODS]
METHOD_CITATIONS: Dict[str, str] = {str(row["code"]): str(row["governing_source"]) for row in COUNTING_METHODS}

ANCHOR_METHODS: Dict[str, List[str]] = {}
for _row in COUNTING_METHODS:
    for _anchor in _row["allowed_for_anchors"]:  # type: ignore[union-attr]
        ANCHOR_METHODS.setdefault(str(_anchor), []).append(str(_row["code"]))

SERVICE_METHODS: List[str] = ["personal", "mail", "not_applicable"]

HOLD_REASON_CODES: List[str] = [
    "packet_version_no_longer_current",
    "verification_lapsed",
    "packet_version_withdrawn",
    "trigger_event_corrected",
    "matter_header_corrected",
    "counting_method_contested",
]
CORRECTION_REASON_CODES: List[str] = [
    "mis_keyed_method",
    "mis_keyed_period",
    "mis_keyed_service_method",
    "mis_keyed_rule_anchor",
    "mis_keyed_date",
]
WITHDRAWAL_REASON_CODES: List[str] = ["wrong_matter", "wrong_packet_version", "recorded_in_error"]
OVERDUE_ACK_CODES: List[str] = ["papers_received_after_period_expired", "clerk_correction_of_backlog"]

_HOLIDAY_DATES: Dict[date, str] = {date.fromisoformat(k): v for k, v in LEGAL_HOLIDAYS_2026.items()}

CourtCode = Literal["PINELLAS-COUNTY", "PINELLAS-CIRCUIT"]
TriggerEventType = Literal[
    "service_of_summons_and_complaint",
    "service_of_notice_of_hearing",
    "service_of_order",
    "entry_of_order",
    "service_of_motion",
]
CountingMethodCode = Literal[
    "calendar_days_exclude_trigger",
    "short_period_exclude_intermediate_nonbusiness",
    "plus_mail_service_days",
]
ServiceMethodCode = Literal["personal", "mail", "not_applicable"]
DeadlineStatus = Literal["calendared", "held", "replaced", "withdrawn"]
HoldReasonCode = Literal[
    "packet_version_no_longer_current",
    "verification_lapsed",
    "packet_version_withdrawn",
    "trigger_event_corrected",
    "matter_header_corrected",
    "counting_method_contested",
]
CorrectionReasonCode = Literal[
    "mis_keyed_method",
    "mis_keyed_period",
    "mis_keyed_service_method",
    "mis_keyed_rule_anchor",
    "mis_keyed_date",
]


def _parse_date(value: str) -> Optional[date]:
    """Parse an exact ISO calendar date (YYYY-MM-DD) or return None."""
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _parse_instant(value: str) -> Optional[datetime]:
    """Parse an ISO 8601 instant that carries a UTC offset, or return None."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _holiday_label(day: date) -> Optional[str]:
    return _HOLIDAY_DATES.get(day)


def _is_nonbusiness(day: date) -> bool:
    return day.weekday() >= 5 or _holiday_label(day) is not None


def _day_reason(day: date) -> Optional[str]:
    if day.weekday() == 5:
        return "saturday"
    if day.weekday() == 6:
        return "sunday"
    if _holiday_label(day) is not None:
        return "legal_holiday"
    return None


def _count_base(trigger: date, period_days: int, method: str):
    """Count a base period from the day after the trigger; return (expiry, counted, excluded)."""
    counted: List[Dict[str, object]] = []
    excluded: List[Dict[str, object]] = []
    if method == "short_period_exclude_intermediate_nonbusiness":
        cursor = trigger + timedelta(days=1)
        while len(counted) < period_days:
            reason = _day_reason(cursor)
            if reason is not None:
                excluded.append(
                    {"date": cursor.isoformat(), "reason": reason, "holiday_label": _holiday_label(cursor)}
                )
            else:
                counted.append({"date": cursor.isoformat(), "ordinal": len(counted) + 1})
            cursor = cursor + timedelta(days=1)
    else:
        for offset in range(1, period_days + 1):
            day = trigger + timedelta(days=offset)
            counted.append({"date": day.isoformat(), "ordinal": offset})
    expiry = date.fromisoformat(str(counted[-1]["date"]))
    return expiry, counted, excluded


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


class CountedDay(BaseModel):
    date: str = Field(description="Local calendar date counted, YYYY-MM-DD.")
    ordinal: int = Field(ge=1, description="1-based position of the counted day in the period.")


class ExcludedDate(BaseModel):
    date: str = Field(description="Local calendar date skipped by the counting method.")
    reason: str = Field(description="saturday, sunday or legal_holiday.")
    holiday_label: Optional[str] = Field(default=None, description="Legal-holiday name when applicable.")


class RollForward(BaseModel):
    from_date: str = Field(description="Last day the period would otherwise have ended.")
    to_date: str = Field(description="Next day that is neither Saturday, Sunday nor a legal holiday.")
    reason: str = Field(description="Why the roll-forward happened.")
    holiday_label: Optional[str] = Field(default=None, description="Legal-holiday name when applicable.")


class ComputationTrail(BaseModel):
    governing_citation: str = Field(description="Rule provision the counting method rests on.")
    counted_days: List[CountedDay] = Field(default_factory=list)
    excluded_dates: List[ExcludedDate] = Field(default_factory=list)
    base_expiry_date: str = Field(description="Local date the base period expired.")
    additional_days_applied: int = Field(default=0, ge=0)
    roll_forward: Optional[RollForward] = None


class DocketBasisMirror(BaseModel):
    read_id: str
    matter_reference: str
    court_code: CourtCode
    court_name: str
    case_number: str
    trigger_event_type: TriggerEventType
    trigger_event_date: str
    attached_packet_reference: str
    attached_packet_version_number: int = Field(ge=1)
    packet_currency_date: str
    packet_is_current: bool
    read_at: str
    recorded_business_date: str
    is_latest: bool = True
    superseded_by_read_id: Optional[str] = None


class DeadlineBasisMirror(BaseModel):
    read_id: str
    packet_reference: str
    version_number: int = Field(ge=1)
    matter_reference: str
    rule_source_identifier: str
    rule_version_number: int = Field(ge=1)
    rule_anchor_path: str
    verification_reference: str
    basis_note: Optional[str] = None
    packet_currency_date: str
    packet_is_current: bool
    read_at: str
    recorded_business_date: str
    is_latest: bool = True
    superseded_by_read_id: Optional[str] = None


class DeadlineEntry(BaseModel):
    deadline_reference: str
    matter_reference: str
    court_code: CourtCode
    case_number: str
    trigger_event_type: TriggerEventType
    trigger_event_date: str
    packet_reference: str
    packet_version_number: int = Field(ge=1)
    packet_currency_date: str
    rule_source_identifier: str
    rule_version_number: int = Field(ge=1)
    rule_anchor_path: str
    verification_reference: str
    period_days: int = Field(ge=1, le=365)
    counting_method: CountingMethodCode
    service_method: ServiceMethodCode
    additional_days: int = Field(ge=0)
    deadline_date: str
    appointment_date: Optional[str] = None
    computation_trail: ComputationTrail
    status: DeadlineStatus = "calendared"
    replaces_deadline_reference: Optional[str] = None
    replaced_by_deadline_reference: Optional[str] = None
    current_hold_reference: Optional[str] = None
    overdue_acknowledgement_code: Optional[str] = None
    note: Optional[str] = None
    recorded_business_date: str
    recorded_at: str
    revision_number: int = Field(default=0, ge=0)


class DeadlineHold(BaseModel):
    hold_reference: str
    deadline_reference: str
    reason_code: HoldReasonCode
    reason_note: str
    held_business_date: str
    held_at: str
    released_business_date: Optional[str] = None
    released_at: Optional[str] = None
    release_note: Optional[str] = None


class RevisionValues(BaseModel):
    period_days: Optional[int] = None
    counting_method: Optional[str] = None
    service_method: Optional[str] = None
    additional_days: Optional[int] = None
    deadline_date: Optional[str] = None
    appointment_date: Optional[str] = None
    note: Optional[str] = None


class DeadlineRevision(BaseModel):
    revision_id: str
    deadline_reference: str
    revision_number: int = Field(ge=1)
    changed_fields: List[str] = Field(default_factory=list)
    previous_values: RevisionValues
    new_values: RevisionValues
    reason_code: CorrectionReasonCode
    reason_note: str
    recorded_business_date: str
    recorded_at: str


class EventDetails(BaseModel):
    from_status: Optional[str] = None
    to_status: Optional[str] = None
    reason_code: Optional[str] = None
    reason_note: Optional[str] = None
    packet_version_number: Optional[int] = None
    replaced_by_deadline_reference: Optional[str] = None


class DeadlineEvent(BaseModel):
    event_id: str
    subject_type: Literal["deadline_entry", "deadline_hold", "docket_basis_read", "deadline_basis_read"]
    subject_reference: str
    event_type: Literal[
        "calendared",
        "held",
        "released",
        "corrected",
        "replaced",
        "withdrawn",
        "basis_recorded",
        "basis_superseded",
    ]
    business_date: str
    occurred_at: str
    details: EventDetails = Field(default_factory=EventDetails)


class DocketDeskState(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    docket_basis_seq: int = 0
    deadline_basis_seq: int = 0
    deadline_seq: int = 0
    hold_seq: int = 0
    revision_seq: int = 0
    event_seq: int = 0
    docket_bases: Dict[str, DocketBasisMirror] = Field(default_factory=dict)
    deadline_bases: Dict[str, DeadlineBasisMirror] = Field(default_factory=dict)
    deadlines: Dict[str, DeadlineEntry] = Field(default_factory=dict)
    holds: Dict[str, DeadlineHold] = Field(default_factory=dict)
    revisions: Dict[str, DeadlineRevision] = Field(default_factory=dict)
    events: Dict[str, DeadlineEvent] = Field(default_factory=dict)


AUTHORING_POLICY = {
    "seed": [
        "/docket_bases",
        "/deadline_bases",
        "/deadlines",
        "/holds",
        "/revisions",
        "/events",
    ],
    "advance": [],
    "protected": [
        "/docket_basis_seq",
        "/deadline_basis_seq",
        "/deadline_seq",
        "/hold_seq",
        "/revision_seq",
        "/event_seq",
        "/docket_bases/*/read_id",
        "/deadline_bases/*/read_id",
        "/deadlines/*/deadline_reference",
        "/holds/*/hold_reference",
        "/revisions/*/revision_id",
        "/events/*/event_id",
    ],
    "collections": {
        "/docket_bases": {
            "key": "read_id",
            "counter": "/docket_basis_seq",
            "counter_pattern": r"^DBR-\d{4}-(\d+)$",
            "counter_offset": 0,
        },
        "/deadline_bases": {
            "key": "read_id",
            "counter": "/deadline_basis_seq",
            "counter_pattern": r"^DLB-\d{4}-(\d+)$",
            "counter_offset": 0,
        },
        "/deadlines": {
            "key": "deadline_reference",
            "counter": "/deadline_seq",
            "counter_pattern": r"^DD-\d{4}-(\d+)$",
            "counter_offset": 0,
        },
        "/holds": {
            "key": "hold_reference",
            "counter": "/hold_seq",
            "counter_pattern": r"^HLD-\d{4}-(\d+)$",
            "counter_offset": 0,
        },
        "/revisions": {
            "key": "revision_id",
            "counter": "/revision_seq",
            "counter_pattern": r"^REV-\d{4}-(\d+)$",
            "counter_offset": 0,
        },
        "/events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_pattern": r"^EVT-\d{4}-(\d+)$",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain links and immutable copies that Seed or Advance could break."""
    dockets = after.get("docket_bases") or {}
    bases = after.get("deadline_bases") or {}
    deadlines = after.get("deadlines") or {}
    holds = after.get("holds") or {}
    revisions = after.get("revisions") or {}
    events = after.get("events") or {}

    matter_by_read: Dict[str, str] = {}
    latest_docket_matters: Dict[str, int] = {}
    for read_id, row in dockets.items():
        matter = row.get("matter_reference")
        if not isinstance(matter, str) or matter == "":
            raise ValueError(f"docket_bases[{read_id}].matter_reference must be a non-empty string.")
        matter_by_read[read_id] = matter
        if row.get("is_latest"):
            latest_docket_matters[matter] = latest_docket_matters.get(matter, 0) + 1
        superseded = row.get("superseded_by_read_id")
        if superseded is not None and superseded not in dockets:
            raise ValueError(
                f"docket_bases[{read_id}].superseded_by_read_id={superseded!r} does not name a recorded read; "
                "use an existing read_id or null."
            )
    for matter, count in latest_docket_matters.items():
        if count > 1:
            raise ValueError(
                f"docket_bases holds {count} latest reads for matter {matter!r}; exactly one row per matter "
                "may have is_latest true."
            )

    packet_versions: List[str] = []
    latest_basis_keys: Dict[str, int] = {}
    for read_id, row in bases.items():
        packet = row.get("packet_reference")
        version = row.get("version_number")
        matter = row.get("matter_reference")
        if not isinstance(packet, str) or packet == "":
            raise ValueError(f"deadline_bases[{read_id}].packet_reference must be a non-empty string.")
        if not _is_int(version) or int(version) < 1:
            raise ValueError(f"deadline_bases[{read_id}].version_number must be an integer >= 1.")
        if not isinstance(matter, str) or matter == "":
            raise ValueError(f"deadline_bases[{read_id}].matter_reference must be a non-empty string.")
        key = f"{packet}#{int(version)}"
        packet_versions.append(key)
        if row.get("is_latest"):
            latest_basis_keys[key] = latest_basis_keys.get(key, 0) + 1
        superseded = row.get("superseded_by_read_id")
        if superseded is not None and superseded not in bases:
            raise ValueError(
                f"deadline_bases[{read_id}].superseded_by_read_id={superseded!r} does not name a recorded read; "
                "use an existing read_id or null."
            )
    for key, count in latest_basis_keys.items():
        if count > 1:
            raise ValueError(
                f"deadline_bases holds {count} latest reads for packet {key!r}; exactly one row per packet "
                "version may have is_latest true."
            )

    for reference, row in deadlines.items():
        matter = row.get("matter_reference")
        if matter not in matter_by_read.values():
            raise ValueError(
                f"deadlines[{reference}].matter_reference={matter!r} has no recorded docket basis; "
                "record the MatterDesk read for that matter first."
            )
        key = f"{row.get('packet_reference')}#{int(row.get('packet_version_number') or 0)}"
        if key not in packet_versions:
            raise ValueError(
                f"deadlines[{reference}] cites packet {key!r}, which has no recorded deadline basis; "
                "record the PacketDesk read for that packet version first."
            )
        if row.get("status") not in ("calendared", "held", "replaced", "withdrawn"):
            raise ValueError(
                f"deadlines[{reference}].status={row.get('status')!r} is not one of calendared, held, "
                "replaced, withdrawn."
            )
        if _parse_date(str(row.get("deadline_date"))) is None:
            raise ValueError(
                f"deadlines[{reference}].deadline_date must be an ISO calendar date YYYY-MM-DD; "
                f"got {row.get('deadline_date')!r}."
            )
        for field_name in ("replaces_deadline_reference", "replaced_by_deadline_reference"):
            target = row.get(field_name)
            if target is not None and target not in deadlines:
                raise ValueError(
                    f"deadlines[{reference}].{field_name}={target!r} does not name a recorded deadline; "
                    "use an existing deadline_reference or null."
                )
        hold_reference = row.get("current_hold_reference")
        if hold_reference is not None and hold_reference not in holds:
            raise ValueError(
                f"deadlines[{reference}].current_hold_reference={hold_reference!r} does not name a recorded "
                "hold; use an existing hold_reference or null."
            )

    for reference, row in holds.items():
        if row.get("deadline_reference") not in deadlines:
            raise ValueError(
                f"holds[{reference}].deadline_reference={row.get('deadline_reference')!r} does not name a "
                "recorded deadline; use an existing deadline_reference."
            )
    for reference, row in revisions.items():
        if row.get("deadline_reference") not in deadlines:
            raise ValueError(
                f"revisions[{reference}].deadline_reference={row.get('deadline_reference')!r} does not name a "
                "recorded deadline; use an existing deadline_reference."
            )
    for reference, row in events.items():
        subject_type = row.get("subject_type")
        subject = row.get("subject_reference")
        pool = {
            "deadline_entry": deadlines,
            "deadline_hold": holds,
            "docket_basis_read": dockets,
            "deadline_basis_read": bases,
        }.get(str(subject_type))
        if pool is None:
            raise ValueError(
                f"events[{reference}].subject_type={subject_type!r} is not one of deadline_entry, "
                "deadline_hold, docket_basis_read, deadline_basis_read."
            )
        if subject not in pool:
            raise ValueError(
                f"events[{reference}].subject_reference={subject!r} does not name a recorded {subject_type}; "
                "use an existing reference."
            )


class DocketDesk:
    """The docketing clerk's filing-deadline calendar for the Clearwater clinic."""

    def __init__(self, config: dict):
        self.config = DocketDeskState(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
        return parsed

    def _business_date(self) -> date:
        local = self._now().astimezone(NY_TZ)
        day = local.date()
        if local.hour >= 16:
            day = day + timedelta(days=1)
        while _is_nonbusiness(day):
            day = day + timedelta(days=1)
        return day

    @staticmethod
    def _err(code: str, message: str, field: Optional[str] = None) -> dict:
        return {"success": False, "error": {"code": code, "message": message, "field": field}}

    def _mint(self, prefix: str, seq_field: str, taken_ids: List[str], business_date: date) -> str:
        seq = int(getattr(self.config, seq_field))
        while True:
            seq += 1
            candidate = "{0}-{1}-{2:04d}".format(prefix, business_date.year, seq)
            if candidate not in taken_ids:
                break
        setattr(self.config, seq_field, seq)
        return candidate

    def _record_event(
        self,
        subject_type: str,
        subject_reference: str,
        event_type: str,
        details: EventDetails,
        business_date: date,
    ) -> str:
        event_id = self._mint("EVT", "event_seq", list(self.config.events.keys()), business_date)
        self.config.events[event_id] = DeadlineEvent(
            event_id=event_id,
            subject_type=subject_type,
            subject_reference=subject_reference,
            event_type=event_type,
            business_date=business_date.isoformat(),
            occurred_at=self.config.current_time,
            details=details,
        )
        return event_id

    def _latest_docket_basis(self, matter_reference: str) -> Optional[DocketBasisMirror]:
        rows = [
            row
            for row in self.config.docket_bases.values()
            if row.matter_reference == matter_reference and row.is_latest
        ]
        rows.sort(key=lambda row: row.read_id)
        return rows[-1] if rows else None

    def _latest_deadline_basis(
        self, packet_reference: str, version_number: int
    ) -> Optional[DeadlineBasisMirror]:
        rows = [
            row
            for row in self.config.deadline_bases.values()
            if row.packet_reference == packet_reference
            and row.version_number == version_number
            and row.is_latest
        ]
        rows.sort(key=lambda row: row.read_id)
        return rows[-1] if rows else None

    def _resolve_bases(self, matter_reference: str, packet_reference: str, version_number: int):
        docket = self._latest_docket_basis(matter_reference)
        if docket is None:
            return None, None, self._err(
                "no_recorded_docket_basis",
                "No recorded docket basis exists for that matter reference; record the MatterDesk read first.",
                "matter_reference",
            )
        basis = self._latest_deadline_basis(packet_reference, version_number)
        if basis is None:
            return None, None, self._err(
                "no_recorded_deadline_basis",
                "No recorded deadline basis exists for that packet reference and version; record the "
                "PacketDesk read first.",
                "packet_version_number",
            )
        if basis.matter_reference != matter_reference:
            return None, None, self._err(
                "matter_reference_mismatch",
                "The recorded deadline basis names matter {0!r}, not {1!r}.".format(
                    basis.matter_reference, matter_reference
                ),
                "matter_reference",
            )
        return docket, basis, None

    def _currency_error(self, docket, basis, packet_reference: str, version_number: int):
        attached = (
            docket.attached_packet_reference == packet_reference
            and docket.attached_packet_version_number == version_number
            and docket.packet_is_current
        )
        if not attached:
            return self._err(
                "packet_version_not_current",
                "The recorded docket basis does not show packet {0} version {1} attached and current; re-record "
                "the MatterDesk read, or hold the existing entry instead of computing from it.".format(
                    packet_reference, version_number
                ),
                "packet_version_number",
            )
        if not basis.packet_is_current:
            return self._err(
                "packet_version_not_current",
                "The recorded deadline basis shows packet {0} version {1} as no longer current; hold the existing "
                "entry instead of computing from it.".format(packet_reference, version_number),
                "packet_version_number",
            )
        return None

    def _validate_computation(
        self, period_days, counting_method, service_method, anchor: str
    ):
        if not _is_int(period_days) or int(period_days) < 1 or int(period_days) > 365:
            return self._err("period_out_of_range", "period_days must be an integer from 1 to 365.", "period_days")
        if not isinstance(counting_method, str) or counting_method not in COUNTING_METHOD_CODES:
            return self._err(
                "invalid_counting_method",
                "counting_method must be one of the listed counting methods.",
                "counting_method",
            )
        if not isinstance(service_method, str) or service_method not in SERVICE_METHODS:
            return self._err(
                "invalid_service_method",
                "service_method must be personal, mail or not_applicable.",
                "service_method",
            )
        allowed = ANCHOR_METHODS.get(anchor, [])
        if counting_method not in allowed:
            return self._err(
                "method_not_stated_by_anchor",
                "The recorded rule anchor {0} does not state {1}; it states: {2}.".format(
                    anchor, counting_method, ", ".join(allowed) if allowed else "no catalogued method"
                ),
                "counting_method",
            )
        if counting_method == "plus_mail_service_days" and service_method != "mail":
            return self._err(
                "service_method_conflict",
                "plus_mail_service_days requires service_method mail.",
                "service_method",
            )
        if counting_method != "plus_mail_service_days" and service_method == "mail":
            return self._err(
                "service_method_conflict",
                "service_method mail requires counting_method plus_mail_service_days so the 5-day addition is "
                "recorded separately from the base period.",
                "counting_method",
            )
        return None

    def _compute(self, trigger: date, period_days: int, counting_method: str):
        if counting_method == "plus_mail_service_days":
            base_method = (
                "short_period_exclude_intermediate_nonbusiness"
                if period_days < 7
                else "calendar_days_exclude_trigger"
            )
            additional = 5
        else:
            base_method = counting_method
            additional = 0
        base_expiry, counted, excluded = _count_base(trigger, period_days, base_method)
        candidate = base_expiry + timedelta(days=additional)
        final = candidate
        while _is_nonbusiness(final):
            final = final + timedelta(days=1)
        roll = None
        if final != candidate:
            roll = RollForward(
                from_date=candidate.isoformat(),
                to_date=final.isoformat(),
                reason=_day_reason(candidate) or "nonbusiness",
                holiday_label=_holiday_label(candidate),
            )
        trail = ComputationTrail(
            governing_citation=METHOD_CITATIONS[counting_method],
            counted_days=[CountedDay(date=str(row["date"]), ordinal=int(row["ordinal"])) for row in counted],
            excluded_dates=[
                ExcludedDate(
                    date=str(row["date"]),
                    reason=str(row["reason"]),
                    holiday_label=row["holiday_label"] if isinstance(row["holiday_label"], str) else None,
                )
                for row in excluded
            ],
            base_expiry_date=base_expiry.isoformat(),
            additional_days_applied=additional,
            roll_forward=roll,
        )
        return final, trail, additional

    def _standing_row(self, entry: DeadlineEntry) -> dict:
        docket = self._latest_docket_basis(entry.matter_reference)
        basis = self._latest_deadline_basis(entry.packet_reference, entry.packet_version_number)
        attached = bool(
            docket is not None
            and docket.attached_packet_reference == entry.packet_reference
            and docket.attached_packet_version_number == entry.packet_version_number
        )
        still_current = bool(attached and docket.packet_is_current and basis is not None and basis.packet_is_current)
        trigger_unchanged = bool(
            docket is not None
            and docket.trigger_event_date == entry.trigger_event_date
            and docket.trigger_event_type == entry.trigger_event_type
        )
        reasons: List[str] = []
        if docket is None or basis is None:
            reasons.append("basis_currency_unknown")
        elif not attached or not still_current:
            reasons.append("packet_version_no_longer_current")
        if docket is not None and not trigger_unchanged:
            reasons.append("trigger_event_corrected")

        if entry.status in ("withdrawn", "replaced"):
            action = "none"
        elif entry.status == "calendared":
            if docket is None or basis is None:
                action = "rerecord_basis"
            elif not attached or not still_current or not trigger_unchanged:
                action = "hold_and_replace"
            else:
                action = "none"
        else:  # held
            if docket is None or basis is None:
                action = "rerecord_basis"
            elif attached and still_current and trigger_unchanged:
                action = "release_hold"
            elif not attached and docket.attached_packet_version_number > entry.packet_version_number:
                action = "replace_entry"
            elif not trigger_unchanged and attached:
                action = "replace_entry"
            else:
                action = "none"

        return {
            "deadline_reference": entry.deadline_reference,
            "matter_reference": entry.matter_reference,
            "packet_reference": entry.packet_reference,
            "packet_version_number": entry.packet_version_number,
            "deadline_date": entry.deadline_date,
            "status": entry.status,
            "is_operative": entry.status == "calendared" and not reasons,
            "packet_version_still_attached": attached,
            "packet_version_still_current": still_current,
            "trigger_event_unchanged": trigger_unchanged,
            "reasons": reasons,
            "recommended_action": action,
        }

    def _events_for_deadline(self, entry: DeadlineEntry) -> List[dict]:
        subjects = {entry.deadline_reference}
        for hold in self.config.holds.values():
            if hold.deadline_reference == entry.deadline_reference:
                subjects.add(hold.hold_reference)
        rows = [
            row
            for row in self.config.events.values()
            if row.subject_reference in subjects and row.subject_type in ("deadline_entry", "deadline_hold")
        ]
        rows.sort(key=lambda row: row.event_id)
        return [row.model_dump() for row in rows]

    # --- discovery / mirroring ---

    @tool
    def record_docket_basis(
        self,
        matter_reference: str,
        court_code: CourtCode,
        case_number: str,
        trigger_event_type: TriggerEventType,
        trigger_event_date: str,
        attached_packet_reference: str,
        attached_packet_version_number: int,
        packet_currency_date: str,
        packet_is_current: bool,
        read_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Records the clerk's read of MatterDesk's docket basis for one matter, appending a new latest mirror row.

        Copies the matter's court, case number, triggering event and attached packet version so later
        computations never retype them. The matter's previous read stays readable but is no longer latest.

        Args:
            matter_reference: Clinic matter reference read from MatterDesk, e.g. CCLC-2026-0412.
            court_code: PINELLAS-COUNTY or PINELLAS-CIRCUIT; the court name is derived, never supplied.
            case_number: Court case number exactly as printed, format YY-NNNNNN-SUFFIX, e.g. 26-004512-CO.
            trigger_event_type: One of the five listed triggering event types.
            trigger_event_date: Local calendar date YYYY-MM-DD of the triggering event, not after today.
            attached_packet_reference: Packet reference MatterDesk shows attached to the matter.
            attached_packet_version_number: Version number of that attached packet, 1 or higher.
            packet_currency_date: Currency date YYYY-MM-DD the peer stated for that version.
            packet_is_current: Whether MatterDesk still shows that packet version as current.
            read_at: Instant the peer read was taken, ISO 8601 with offset; defaults to the clinic clock.

        Returns:
            The stored mirror row with read_id, court_name, is_latest and recorded_business_date; refusals
            return success false with an error code and message.
        """
        if not isinstance(matter_reference, str) or matter_reference.strip() == "":
            return self._err("invalid_matter_reference", "matter_reference must be a non-empty string.", "matter_reference")
        if not isinstance(court_code, str) or court_code not in COURT_NAMES:
            return self._err(
                "invalid_court_code",
                "court_code must be PINELLAS-COUNTY or PINELLAS-CIRCUIT.",
                "court_code",
            )
        if not isinstance(case_number, str) or CASE_NUMBER_PATTERN.match(case_number) is None:
            return self._err(
                "invalid_case_number",
                "case_number must match YY-NNNNNN-SUFFIX as printed on the court papers.",
                "case_number",
            )
        if not isinstance(trigger_event_type, str) or trigger_event_type not in TRIGGER_EVENT_TYPES:
            return self._err(
                "invalid_trigger_event_type",
                "trigger_event_type must be one of the listed triggering event types.",
                "trigger_event_type",
            )
        trigger_date = _parse_date(trigger_event_date)
        if trigger_date is None:
            return self._err(
                "invalid_trigger_event_date",
                "trigger_event_date must be an ISO calendar date YYYY-MM-DD.",
                "trigger_event_date",
            )
        business_date = self._business_date()
        if trigger_date > business_date:
            return self._err(
                "trigger_date_in_future",
                "trigger_event_date {0} is later than the clinic business date {1}; a triggering event cannot be "
                "recorded before it occurs.".format(trigger_date.isoformat(), business_date.isoformat()),
                "trigger_event_date",
            )
        if not isinstance(attached_packet_reference, str) or attached_packet_reference.strip() == "":
            return self._err(
                "invalid_attached_packet_reference",
                "attached_packet_reference must be a non-empty string.",
                "attached_packet_reference",
            )
        if not _is_int(attached_packet_version_number) or int(attached_packet_version_number) < 1:
            return self._err(
                "invalid_packet_version_number",
                "attached_packet_version_number must be an integer of 1 or higher.",
                "attached_packet_version_number",
            )
        if _parse_date(packet_currency_date) is None:
            return self._err(
                "invalid_packet_currency_date",
                "packet_currency_date must be an ISO calendar date YYYY-MM-DD.",
                "packet_currency_date",
            )
        if not isinstance(packet_is_current, bool):
            return self._err(
                "invalid_packet_is_current",
                "packet_is_current must be a boolean.",
                "packet_is_current",
            )
        if read_at is None:
            stamp = self.config.current_time
        else:
            if _parse_instant(read_at) is None:
                return self._err(
                    "invalid_read_at",
                    "read_at must be an ISO 8601 instant carrying a UTC offset.",
                    "read_at",
                )
            stamp = read_at

        read_id = self._mint("DBR", "docket_basis_seq", list(self.config.docket_bases.keys()), business_date)
        row = DocketBasisMirror(
            read_id=read_id,
            matter_reference=matter_reference,
            court_code=court_code,
            court_name=COURT_NAMES[court_code],
            case_number=case_number,
            trigger_event_type=trigger_event_type,
            trigger_event_date=trigger_date.isoformat(),
            attached_packet_reference=attached_packet_reference,
            attached_packet_version_number=int(attached_packet_version_number),
            packet_currency_date=packet_currency_date,
            packet_is_current=packet_is_current,
            read_at=stamp,
            recorded_business_date=business_date.isoformat(),
            is_latest=True,
            superseded_by_read_id=None,
        )

        for prior in list(self.config.docket_bases.values()):
            if prior.matter_reference == matter_reference and prior.is_latest:
                prior.is_latest = False
                prior.superseded_by_read_id = read_id
                self._record_event(
                    "docket_basis_read",
                    prior.read_id,
                    "basis_superseded",
                    EventDetails(reason_note="superseded by {0}".format(read_id)),
                    business_date,
                )
        self.config.docket_bases[read_id] = row
        self._record_event(
            "docket_basis_read",
            read_id,
            "basis_recorded",
            EventDetails(reason_note="MatterDesk docket basis read for {0}".format(matter_reference)),
            business_date,
        )
        return row.model_dump()

    @tool
    def record_deadline_basis(
        self,
        packet_reference: str,
        version_number: int,
        matter_reference: str,
        rule_source_identifier: str,
        rule_version_number: int,
        rule_anchor_path: str,
        verification_reference: str,
        packet_currency_date: str,
        packet_is_current: bool,
        basis_note: Optional[str] = None,
        read_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Records the clerk's read of PacketDesk's deadline basis for one packet version.

        The packet version must be the one the matter's latest recorded docket basis shows attached. One row
        per read is appended; the previous read of the same packet version is superseded but stays readable.

        Args:
            packet_reference: Packet reference read from PacketDesk, e.g. PKT-2026-0412.
            version_number: Packet version number, 1 or higher, attached in the matter.
            matter_reference: Matter reference the packet states; must match the recorded docket basis.
            rule_source_identifier: Cited source identifier copied verbatim, e.g. FL-STAT-83.60.
            rule_version_number: Version of that source the packet cites, 1 or higher.
            rule_anchor_path: Section or paragraph anchor exactly as PacketDesk stated it, e.g. /83.60/1.
            verification_reference: AuthorityDesk verification behind the basis, carried for traceability.
            packet_currency_date: Currency date YYYY-MM-DD PacketDesk stated for this version.
            packet_is_current: Whether PacketDesk still shows this packet version as current.
            basis_note: PacketDesk's own note on the basis; stored and returned with the entry.
            read_at: Instant the peer read was taken, ISO 8601 with offset; defaults to the clinic clock.

        Returns:
            The stored basis row with read_id, is_latest and recorded_business_date; refusals return success
            false with an error code and message.
        """
        if not isinstance(packet_reference, str) or packet_reference.strip() == "":
            return self._err("invalid_packet_reference", "packet_reference must be a non-empty string.", "packet_reference")
        if not _is_int(version_number) or int(version_number) < 1:
            return self._err("invalid_packet_version_number", "version_number must be an integer of 1 or higher.", "version_number")
        if not isinstance(matter_reference, str) or matter_reference.strip() == "":
            return self._err("invalid_matter_reference", "matter_reference must be a non-empty string.", "matter_reference")
        for name, value in (
            ("rule_source_identifier", rule_source_identifier),
            ("rule_anchor_path", rule_anchor_path),
            ("verification_reference", verification_reference),
        ):
            if not isinstance(value, str) or value.strip() == "":
                return self._err("invalid_{0}".format(name), "{0} must be a non-empty string.".format(name), name)
        if not _is_int(rule_version_number) or int(rule_version_number) < 1:
            return self._err("invalid_rule_version_number", "rule_version_number must be an integer of 1 or higher.", "rule_version_number")
        if _parse_date(packet_currency_date) is None:
            return self._err(
                "invalid_packet_currency_date",
                "packet_currency_date must be an ISO calendar date YYYY-MM-DD.",
                "packet_currency_date",
            )
        if not isinstance(packet_is_current, bool):
            return self._err("invalid_packet_is_current", "packet_is_current must be a boolean.", "packet_is_current")
        if basis_note is not None and not isinstance(basis_note, str):
            return self._err("invalid_basis_note", "basis_note must be a string when supplied.", "basis_note")
        if read_at is None:
            stamp = self.config.current_time
        else:
            if _parse_instant(read_at) is None:
                return self._err("invalid_read_at", "read_at must be an ISO 8601 instant carrying a UTC offset.", "read_at")
            stamp = read_at

        docket = self._latest_docket_basis(matter_reference)
        if docket is None:
            return self._err(
                "no_recorded_docket_basis",
                "No recorded docket basis exists for that matter reference; record the MatterDesk read first.",
                "matter_reference",
            )
        if (
            docket.attached_packet_reference != packet_reference
            or docket.attached_packet_version_number != int(version_number)
        ):
            return self._err(
                "packet_version_not_attached_in_matter",
                "The latest docket basis for this matter does not show that packet version attached; it shows "
                "{0} version {1}.".format(
                    docket.attached_packet_reference, docket.attached_packet_version_number
                ),
                "version_number",
            )

        business_date = self._business_date()
        read_id = self._mint("DLB", "deadline_basis_seq", list(self.config.deadline_bases.keys()), business_date)
        row = DeadlineBasisMirror(
            read_id=read_id,
            packet_reference=packet_reference,
            version_number=int(version_number),
            matter_reference=matter_reference,
            rule_source_identifier=rule_source_identifier,
            rule_version_number=int(rule_version_number),
            rule_anchor_path=rule_anchor_path,
            verification_reference=verification_reference,
            basis_note=basis_note,
            packet_currency_date=packet_currency_date,
            packet_is_current=packet_is_current,
            read_at=stamp,
            recorded_business_date=business_date.isoformat(),
            is_latest=True,
            superseded_by_read_id=None,
        )

        for prior in list(self.config.deadline_bases.values()):
            if (
                prior.packet_reference == packet_reference
                and prior.version_number == int(version_number)
                and prior.is_latest
            ):
                prior.is_latest = False
                prior.superseded_by_read_id = read_id
                self._record_event(
                    "deadline_basis_read",
                    prior.read_id,
                    "basis_superseded",
                    EventDetails(reason_note="superseded by {0}".format(read_id)),
                    business_date,
                )
        self.config.deadline_bases[read_id] = row
        self._record_event(
            "deadline_basis_read",
            read_id,
            "basis_recorded",
            EventDetails(
                reason_note="PacketDesk deadline basis read for {0} version {1}".format(
                    packet_reference, int(version_number)
                )
            ),
            business_date,
        )
        return row.model_dump()

    @tool
    def get_reference_data(
        self,
        section: Optional[
            Literal[
                "counting_methods",
                "legal_holidays",
                "courts",
                "trigger_event_types",
                "reason_codes",
                "clinic",
            ]
        ] = None,
    ) -> dict:
        """Serves the closed reference data every computation and write depends on.

        Args:
            section: Optional single section to return: counting_methods, legal_holidays, courts,
                trigger_event_types, reason_codes or clinic; omit to return every section.

        Returns:
            The requested section (or all sections) including counting methods with governing citations, the
            2026 legal-holiday list, court codes, trigger types, reason codes and the clinic clock and cut-off.
        """
        sections: Dict[str, object] = {
            "counting_methods": COUNTING_METHODS,
            "legal_holidays": [
                {"date": day.isoformat(), "holiday": label, "year": 2026}
                for day, label in sorted(_HOLIDAY_DATES.items())
            ],
            "courts": [
                {"court_code": code, "court_name": name, "circuit": "Sixth Judicial Circuit"}
                for code, name in COURT_NAMES.items()
            ],
            "trigger_event_types": TRIGGER_EVENT_TYPES,
            "reason_codes": {
                "holds": HOLD_REASON_CODES,
                "corrections": CORRECTION_REASON_CODES,
                "withdrawals": WITHDRAWAL_REASON_CODES,
                "overdue_acknowledgements": OVERDUE_ACK_CODES,
            },
            "clinic": {
                "time_zone": "America/New_York",
                "business_hours": "09:00-17:00 local, Monday-Friday",
                "appointment_window": "Tuesday and Thursday 13:00-16:30 local",
                "docketing_cutoff_local": "16:00",
                "current_time": self.config.current_time,
                "current_business_date": self._business_date().isoformat(),
                "service_methods": SERVICE_METHODS,
                "deadline_statuses": ["calendared", "held", "replaced", "withdrawn"],
            },
        }
        if section is None:
            payload: Dict[str, object] = {"section": "all"}
            payload.update(sections)
            return payload
        if not isinstance(section, str) or section not in sections:
            return self._err(
                "invalid_section",
                "section must be one of counting_methods, legal_holidays, courts, trigger_event_types, "
                "reason_codes or clinic.",
                "section",
            )
        return {"section": section, section: sections[section]}

    @tool
    def compute_deadline(
        self,
        matter_reference: str,
        packet_reference: str,
        packet_version_number: int,
        period_days: int,
        counting_method: CountingMethodCode,
        service_method: ServiceMethodCode,
        as_of_date: Optional[str] = None,
    ) -> dict:
        """Previews a filing deadline from the recorded bases without writing anything.

        The trigger day is never counted; periods under 7 days skip intermediate Saturdays, Sundays and the
        listed 2026 legal holidays; the last day rolls forward to the next date that is neither. Mail service
        adds exactly 5 days after base expiry.

        Args:
            matter_reference: Clinic matter reference whose latest docket basis supplies the trigger date.
            packet_reference: Packet reference whose latest deadline basis supplies the rule source and anchor.
            packet_version_number: Packet version the computation would rest on; must be shown current.
            period_days: Period length in days transcribed from the cited section, 1 to 365.
            counting_method: calendar_days_exclude_trigger, short_period_exclude_intermediate_nonbusiness or
                plus_mail_service_days; must be a method the recorded anchor states.
            service_method: personal, mail or not_applicable; plus_mail_service_days requires mail.
            as_of_date: Local date used only for the period_already_expired advisory; defaults to today.

        Returns:
            deadline_date as a local calendar date plus computation_trail (counted days, excluded dates, base
            expiry, additional days, roll-forward, citation) and advisories; nothing is stored.
        """
        for name, value in (
            ("matter_reference", matter_reference),
            ("packet_reference", packet_reference),
        ):
            if not isinstance(value, str) or value.strip() == "":
                return self._err("invalid_{0}".format(name), "{0} must be a non-empty string.".format(name), name)
        if not _is_int(packet_version_number) or int(packet_version_number) < 1:
            return self._err("invalid_packet_version_number", "packet_version_number must be an integer of 1 or higher.", "packet_version_number")
        if as_of_date is None:
            as_of = self._business_date()
        else:
            as_of = _parse_date(as_of_date)
            if as_of is None:
                return self._err("invalid_as_of_date", "as_of_date must be an ISO calendar date YYYY-MM-DD.", "as_of_date")

        docket, basis, error = self._resolve_bases(
            matter_reference, packet_reference, int(packet_version_number)
        )
        if error is not None:
            return error
        currency_error = self._currency_error(docket, basis, packet_reference, int(packet_version_number))
        if currency_error is not None:
            return currency_error
        validation_error = self._validate_computation(
            period_days, counting_method, service_method, basis.rule_anchor_path
        )
        if validation_error is not None:
            return validation_error

        trigger = date.fromisoformat(docket.trigger_event_date)
        deadline_date, trail, additional = self._compute(trigger, int(period_days), counting_method)
        advisories: List[str] = []
        if deadline_date <= as_of:
            advisories.append("period_already_expired")
        if int(period_days) < 7 and counting_method == "calendar_days_exclude_trigger":
            advisories.append("short_period_rule_applies")
        return {
            "matter_reference": matter_reference,
            "packet_reference": packet_reference,
            "packet_version_number": int(packet_version_number),
            "rule_source_identifier": basis.rule_source_identifier,
            "rule_version_number": basis.rule_version_number,
            "rule_anchor_path": basis.rule_anchor_path,
            "period_days": int(period_days),
            "counting_method": counting_method,
            "service_method": service_method,
            "additional_days": additional,
            "trigger_event_type": docket.trigger_event_type,
            "trigger_event_date": docket.trigger_event_date,
            "deadline_date": deadline_date.isoformat(),
            "computation_trail": trail.model_dump(),
            "advisories": advisories,
        }

    @tool
    def calendar_deadline(
        self,
        matter_reference: str,
        packet_reference: str,
        packet_version_number: int,
        period_days: int,
        counting_method: CountingMethodCode,
        service_method: ServiceMethodCode,
        appointment_date: Optional[str] = None,
        replaces_deadline_reference: Optional[str] = None,
        overdue_acknowledgement_code: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Calendars the filing deadline as a local calendar date resting on one packet version.

        Court, case number, trigger event, rule source, anchor and verification are copied from the recorded
        reads, never supplied here. The cited packet version must be shown attached and current by both reads;
        a stale version is refused so the existing entry can be held first.

        Args:
            matter_reference: Clinic matter reference whose latest docket basis supplies the trigger date.
            packet_reference: Packet reference the deadline rests on.
            packet_version_number: Packet version the deadline rests on; must be current in both recorded reads
                and higher than the held entry it replaces.
            period_days: Period length in days transcribed from the cited section, 1 to 365.
            counting_method: calendar_days_exclude_trigger, short_period_exclude_intermediate_nonbusiness or
                plus_mail_service_days; must be a method the recorded anchor states.
            service_method: personal, mail or not_applicable; plus_mail_service_days requires mail.
            appointment_date: Local appointment date YYYY-MM-DD read from MatterDesk; a link only, may be null.
            replaces_deadline_reference: Reference of the held entry this deadline replaces, from list_deadlines.
            overdue_acknowledgement_code: papers_received_after_period_expired or clerk_correction_of_backlog;
                required only when the computed date is on or before the recording business date.
            note: Clerk's note stored with the entry.

        Returns:
            The calendared entry with deadline_reference, deadline_date, computation_trail and status, plus its
            replacement links; refusals store nothing.
        """
        for name, value in (
            ("matter_reference", matter_reference),
            ("packet_reference", packet_reference),
        ):
            if not isinstance(value, str) or value.strip() == "":
                return self._err("invalid_{0}".format(name), "{0} must be a non-empty string.".format(name), name)
        if not _is_int(packet_version_number) or int(packet_version_number) < 1:
            return self._err(
                "invalid_packet_version_number",
                "packet_version_number must be an integer of 1 or higher.",
                "packet_version_number",
            )
        if appointment_date is not None:
            if _parse_date(appointment_date) is None:
                return self._err(
                    "invalid_appointment_date",
                    "appointment_date must be an ISO calendar date YYYY-MM-DD.",
                    "appointment_date",
                )
        if note is not None and not isinstance(note, str):
            return self._err("invalid_note", "note must be a string when supplied.", "note")
        if overdue_acknowledgement_code is not None:
            if (
                not isinstance(overdue_acknowledgement_code, str)
                or overdue_acknowledgement_code not in OVERDUE_ACK_CODES
            ):
                return self._err(
                    "invalid_overdue_acknowledgement_code",
                    "overdue_acknowledgement_code must be papers_received_after_period_expired or "
                    "clerk_correction_of_backlog.",
                    "overdue_acknowledgement_code",
                )
        if replaces_deadline_reference is not None:
            if not isinstance(replaces_deadline_reference, str) or replaces_deadline_reference.strip() == "":
                return self._err(
                    "invalid_replaces_deadline_reference",
                    "replaces_deadline_reference must be a non-empty string when supplied.",
                    "replaces_deadline_reference",
                )

        docket, basis, error = self._resolve_bases(
            matter_reference, packet_reference, int(packet_version_number)
        )
        if error is not None:
            return error
        currency_error = self._currency_error(docket, basis, packet_reference, int(packet_version_number))
        if currency_error is not None:
            return currency_error
        validation_error = self._validate_computation(
            period_days, counting_method, service_method, basis.rule_anchor_path
        )
        if validation_error is not None:
            return validation_error

        trigger = date.fromisoformat(docket.trigger_event_date)
        deadline_date, trail, additional = self._compute(trigger, int(period_days), counting_method)
        business_date = self._business_date()
        if deadline_date <= business_date and overdue_acknowledgement_code is None:
            return self._err(
                "overdue_acknowledgement_required",
                "The computed deadline date {0} is not after the recording business date {1}; supply an "
                "overdue_acknowledgement_code.".format(deadline_date.isoformat(), business_date.isoformat()),
                "overdue_acknowledgement_code",
            )

        for existing in self.config.deadlines.values():
            if (
                existing.status == "calendared"
                and existing.matter_reference == matter_reference
                and existing.packet_version_number == int(packet_version_number)
                and existing.rule_anchor_path == basis.rule_anchor_path
            ):
                return self._err(
                    "duplicate_active_entry",
                    "Entry {0} is already calendared for this matter, packet version and rule anchor; correct "
                    "it or hold and replace it instead.".format(existing.deadline_reference),
                    "packet_version_number",
                )

        target = None
        if replaces_deadline_reference is not None:
            target = self.config.deadlines.get(replaces_deadline_reference)
            if target is None:
                return self._err(
                    "unknown_replaces_deadline_reference",
                    "No deadline entry has that reference.",
                    "replaces_deadline_reference",
                )
            if target.matter_reference != matter_reference:
                return self._err(
                    "replacement_target_other_matter",
                    "Entry {0} belongs to matter {1!r}, not {2!r}.".format(
                        target.deadline_reference, target.matter_reference, matter_reference
                    ),
                    "replaces_deadline_reference",
                )
            if target.status != "held":
                return self._err(
                    "replacement_target_not_held",
                    "Entry {0} has status {1!r}; hold it before calendaring a replacement.".format(
                        target.deadline_reference, target.status
                    ),
                    "replaces_deadline_reference",
                )
            if target.packet_version_number >= int(packet_version_number):
                return self._err(
                    "replacement_version_not_higher",
                    "A replacement must name a higher packet version than the held entry's version {0}.".format(
                        target.packet_version_number
                    ),
                    "packet_version_number",
                )

        reference = self._mint("DD", "deadline_seq", list(self.config.deadlines.keys()), business_date)
        entry = DeadlineEntry(
            deadline_reference=reference,
            matter_reference=matter_reference,
            court_code=docket.court_code,
            case_number=docket.case_number,
            trigger_event_type=docket.trigger_event_type,
            trigger_event_date=docket.trigger_event_date,
            packet_reference=packet_reference,
            packet_version_number=int(packet_version_number),
            packet_currency_date=basis.packet_currency_date,
            rule_source_identifier=basis.rule_source_identifier,
            rule_version_number=basis.rule_version_number,
            rule_anchor_path=basis.rule_anchor_path,
            verification_reference=basis.verification_reference,
            period_days=int(period_days),
            counting_method=counting_method,
            service_method=service_method,
            additional_days=additional,
            deadline_date=deadline_date.isoformat(),
            appointment_date=appointment_date,
            computation_trail=trail,
            status="calendared",
            replaces_deadline_reference=replaces_deadline_reference,
            replaced_by_deadline_reference=None,
            current_hold_reference=None,
            overdue_acknowledgement_code=overdue_acknowledgement_code,
            note=note,
            recorded_business_date=business_date.isoformat(),
            recorded_at=self.config.current_time,
            revision_number=0,
        )

        self.config.deadlines[reference] = entry
        if target is not None:
            target.status = "replaced"
            target.replaced_by_deadline_reference = reference
            if target.current_hold_reference is not None:
                hold = self.config.holds.get(target.current_hold_reference)
                if hold is not None and hold.released_at is None:
                    hold.released_business_date = business_date.isoformat()
                    hold.released_at = self.config.current_time
                    hold.release_note = "entry replaced by {0}".format(reference)
                    self._record_event(
                        "deadline_hold",
                        hold.hold_reference,
                        "released",
                        EventDetails(
                            from_status="held",
                            to_status="replaced",
                            reason_code=hold.reason_code,
                            reason_note=hold.release_note,
                        ),
                        business_date,
                    )
                target.current_hold_reference = None
            self._record_event(
                "deadline_entry",
                target.deadline_reference,
                "replaced",
                EventDetails(
                    from_status="held",
                    to_status="replaced",
                    packet_version_number=target.packet_version_number,
                    replaced_by_deadline_reference=reference,
                ),
                business_date,
            )
        self._record_event(
            "deadline_entry",
            reference,
            "calendared",
            EventDetails(
                from_status=None,
                to_status="calendared",
                packet_version_number=int(packet_version_number),
                reason_note=note,
            ),
            business_date,
        )
        return entry.model_dump()

    @tool
    def check_deadline_standing(
        self,
        matter_reference: Optional[str] = None,
        deadline_reference: Optional[str] = None,
    ) -> dict:
        """Sweeps one entry or a whole matter against the latest recorded peer reads.

        Compares each entry's stored packet version and trigger event with the latest recorded docket and
        deadline bases and reports whether it is operative and what action is needed.

        Args:
            matter_reference: Clinic matter reference whose entries are swept; use instead of
                deadline_reference.
            deadline_reference: One entry to assess, e.g. DD-2026-0014; use instead of matter_reference.

        Returns:
            as_of_business_date and one row per entry with is_operative, packet_version_still_current,
            trigger_event_unchanged, reasons and recommended_action; nothing is stored.
        """
        if (matter_reference is None) == (deadline_reference is None):
            return self._err(
                "invalid_selector",
                "Supply exactly one of matter_reference or deadline_reference.",
                "matter_reference",
            )
        if deadline_reference is not None:
            if not isinstance(deadline_reference, str) or deadline_reference.strip() == "":
                return self._err(
                    "invalid_deadline_reference",
                    "deadline_reference must be a non-empty string.",
                    "deadline_reference",
                )
            entry = self.config.deadlines.get(deadline_reference)
            if entry is None:
                return self._err(
                    "unknown_deadline_reference",
                    "No deadline entry has that reference.",
                    "deadline_reference",
                )
            entries = [entry]
        else:
            if not isinstance(matter_reference, str) or matter_reference.strip() == "":
                return self._err(
                    "invalid_matter_reference",
                    "matter_reference must be a non-empty string.",
                    "matter_reference",
                )
            if self._latest_docket_basis(matter_reference) is None:
                return self._err(
                    "unknown_matter_reference",
                    "No recorded docket basis exists for that matter reference.",
                    "matter_reference",
                )
            entries = [
                row for row in self.config.deadlines.values() if row.matter_reference == matter_reference
            ]
            entries.sort(key=lambda row: row.deadline_reference)
        return {
            "as_of_business_date": self._business_date().isoformat(),
            "rows": [self._standing_row(row) for row in entries],
        }

    @tool
    def hold_deadline(
        self,
        deadline_reference: str,
        reason_code: HoldReasonCode,
        reason_note: str,
    ) -> dict:
        """Holds one calendared entry so it stops being the operative date, keeping its date and trail.

        The recorded reads must support the hold: a packet-currency reason needs the cited version shown
        non-current or no longer attached, a trigger correction needs a changed trigger event, and a header
        correction needs a changed case number or court.

        Args:
            deadline_reference: Entry to hold, from list_deadlines or read_matter_docket.
            reason_code: packet_version_no_longer_current, verification_lapsed, packet_version_withdrawn,
                trigger_event_corrected, matter_header_corrected or counting_method_contested.
            reason_note: The clerk's explanation, stored on the hold and readable after release.

        Returns:
            The updated entry with status held and its open hold record; refusals store nothing.
        """
        if not isinstance(deadline_reference, str) or deadline_reference.strip() == "":
            return self._err(
                "invalid_deadline_reference", "deadline_reference must be a non-empty string.", "deadline_reference"
            )
        entry = self.config.deadlines.get(deadline_reference)
        if entry is None:
            return self._err(
                "unknown_deadline_reference", "No deadline entry has that reference.", "deadline_reference"
            )
        if not isinstance(reason_code, str) or reason_code not in HOLD_REASON_CODES:
            return self._err(
                "invalid_hold_reason_code",
                "reason_code must be one of the listed hold reason codes.",
                "reason_code",
            )
        if not isinstance(reason_note, str) or reason_note.strip() == "":
            return self._err("invalid_reason_note", "reason_note must be a non-empty string.", "reason_note")
        if entry.status != "calendared":
            return self._err(
                "entry_not_holdable",
                "Entry {0} has status {1!r}; only a calendared entry can be held.".format(
                    entry.deadline_reference, entry.status
                ),
                "deadline_reference",
            )

        docket = self._latest_docket_basis(entry.matter_reference)
        basis = self._latest_deadline_basis(entry.packet_reference, entry.packet_version_number)
        attached = bool(
            docket is not None
            and docket.attached_packet_reference == entry.packet_reference
            and docket.attached_packet_version_number == entry.packet_version_number
        )
        if reason_code in ("packet_version_no_longer_current", "verification_lapsed", "packet_version_withdrawn"):
            supported = bool(
                not attached or basis is None or not basis.packet_is_current or not docket.packet_is_current
            )
        elif reason_code == "trigger_event_corrected":
            supported = bool(
                docket is not None
                and (
                    docket.trigger_event_date != entry.trigger_event_date
                    or docket.trigger_event_type != entry.trigger_event_type
                )
            )
        elif reason_code == "matter_header_corrected":
            supported = bool(
                docket is not None
                and (docket.case_number != entry.case_number or docket.court_code != entry.court_code)
            )
        else:
            supported = True
        if not supported:
            return self._err(
                "hold_reason_not_supported_by_recorded_basis",
                "The recorded reads still show this packet version attached and current with the same trigger "
                "event; re-record the peer bases before holding.",
                "reason_code",
            )

        business_date = self._business_date()
        hold_reference = self._mint("HLD", "hold_seq", list(self.config.holds.keys()), business_date)
        hold = DeadlineHold(
            hold_reference=hold_reference,
            deadline_reference=entry.deadline_reference,
            reason_code=reason_code,
            reason_note=reason_note,
            held_business_date=business_date.isoformat(),
            held_at=self.config.current_time,
        )
        self.config.holds[hold_reference] = hold
        entry.status = "held"
        entry.current_hold_reference = hold_reference
        self._record_event(
            "deadline_hold",
            hold_reference,
            "held",
            EventDetails(
                from_status="calendared",
                to_status="held",
                reason_code=reason_code,
                reason_note=reason_note,
                packet_version_number=entry.packet_version_number,
            ),
            business_date,
        )
        self._record_event(
            "deadline_entry",
            entry.deadline_reference,
            "held",
            EventDetails(
                from_status="calendared",
                to_status="held",
                reason_code=reason_code,
                reason_note=reason_note,
            ),
            business_date,
        )
        payload = entry.model_dump()
        payload["hold"] = hold.model_dump()
        return payload

    @tool
    def release_deadline_hold(self, hold_reference: str, release_note: str) -> dict:
        """Releases an open hold when the re-recorded bases show the cited packet version current again.

        The trigger event must be unchanged too. An entry whose newer packet version is now attached must be
        replaced rather than released.

        Args:
            hold_reference: Open hold reference, from read_deadline or read_matter_docket.
            release_note: Why the hold is lifted, e.g. the notice was withdrawn and the basis re-recorded.

        Returns:
            The entry back in status calendared with its unchanged deadline_date and the closed hold; refusals
            store nothing.
        """
        if not isinstance(hold_reference, str) or hold_reference.strip() == "":
            return self._err(
                "invalid_hold_reference", "hold_reference must be a non-empty string.", "hold_reference"
            )
        hold = self.config.holds.get(hold_reference)
        if hold is None:
            return self._err("unknown_hold_reference", "No deadline hold has that reference.", "hold_reference")
        if not isinstance(release_note, str) or release_note.strip() == "":
            return self._err("invalid_release_note", "release_note must be a non-empty string.", "release_note")
        if hold.released_at is not None:
            return self._err(
                "hold_already_released",
                "Hold {0} was already released on {1}.".format(hold_reference, hold.released_business_date),
                "hold_reference",
            )
        entry = self.config.deadlines.get(hold.deadline_reference)
        if entry is None:
            return self._err(
                "unknown_deadline_reference",
                "The hold's deadline entry is no longer recorded.",
                "hold_reference",
            )
        if entry.replaced_by_deadline_reference is not None or entry.status == "replaced":
            return self._err(
                "entry_replaced",
                "Entry {0} was replaced by {1}; a replaced entry cannot be released.".format(
                    entry.deadline_reference, entry.replaced_by_deadline_reference
                ),
                "hold_reference",
            )
        if entry.status != "held" or entry.current_hold_reference != hold_reference:
            return self._err(
                "hold_not_open",
                "Entry {0} is not currently held by that hold record.".format(entry.deadline_reference),
                "hold_reference",
            )

        docket = self._latest_docket_basis(entry.matter_reference)
        basis = self._latest_deadline_basis(entry.packet_reference, entry.packet_version_number)
        cleared = bool(
            docket is not None
            and basis is not None
            and docket.attached_packet_reference == entry.packet_reference
            and docket.attached_packet_version_number == entry.packet_version_number
            and docket.packet_is_current
            and basis.packet_is_current
            and docket.trigger_event_date == entry.trigger_event_date
            and docket.trigger_event_type == entry.trigger_event_type
        )
        if not cleared:
            return self._err(
                "hold_clearance_not_established",
                "The recorded reads still show the packet version non-current, no longer attached, or the "
                "trigger event changed; re-record the peer bases or replace the entry instead.",
                "hold_reference",
            )

        business_date = self._business_date()
        hold.released_business_date = business_date.isoformat()
        hold.released_at = self.config.current_time
        hold.release_note = release_note
        entry.status = "calendared"
        entry.current_hold_reference = None
        self._record_event(
            "deadline_hold",
            hold_reference,
            "released",
            EventDetails(
                from_status="held",
                to_status="calendared",
                reason_code=hold.reason_code,
                reason_note=release_note,
            ),
            business_date,
        )
        self._record_event(
            "deadline_entry",
            entry.deadline_reference,
            "released",
            EventDetails(from_status="held", to_status="calendared", reason_note=release_note),
            business_date,
        )
        payload = entry.model_dump()
        payload["hold"] = hold.model_dump()
        return payload

    @tool
    def correct_deadline(
        self,
        deadline_reference: str,
        reason_code: CorrectionReasonCode,
        reason_note: str,
        period_days: Optional[int] = None,
        counting_method: Optional[CountingMethodCode] = None,
        service_method: Optional[ServiceMethodCode] = None,
        rule_anchor_path: Optional[str] = None,
        appointment_date: Optional[str] = None,
        note: Optional[str] = None,
        overdue_acknowledgement_code: Optional[str] = None,
    ) -> dict:
        """Corrects a mis-keyed entry through an append-only revision that recomputes the calendar date.

        The date is always recomputed from the stored trigger date and the recorded anchor; a supplied
        rule_anchor_path may only re-transcribe the anchor the recorded packet read now states. Replaced and
        withdrawn entries are terminal and must be replaced instead.

        Args:
            deadline_reference: Entry to correct, from list_deadlines or read_deadline.
            reason_code: mis_keyed_method, mis_keyed_period, mis_keyed_service_method, mis_keyed_rule_anchor
                or mis_keyed_date.
            reason_note: The clerk's explanation of what was mis-keyed and against which source it was checked.
            period_days: Corrected period length in days, 1 to 365; omitted keeps the stored value.
            counting_method: Corrected method; omitted keeps the stored value.
            service_method: Corrected service method; omitted keeps the stored value.
            rule_anchor_path: Corrected anchor, which must equal the anchor the latest recorded packet read
                states; omitted keeps the stored value.
            appointment_date: Corrected local appointment date YYYY-MM-DD; omitted keeps the stored value.
            note: Replacement clerk note; omitted keeps the stored note.
            overdue_acknowledgement_code: papers_received_after_period_expired or clerk_correction_of_backlog;
                required only when the recomputed date is on or before the recording business date.

        Returns:
            The corrected entry with its recomputed deadline_date, new revision_number and the appended
            revision record; refusals store nothing.
        """
        if not isinstance(deadline_reference, str) or deadline_reference.strip() == "":
            return self._err(
                "invalid_deadline_reference", "deadline_reference must be a non-empty string.", "deadline_reference"
            )
        entry = self.config.deadlines.get(deadline_reference)
        if entry is None:
            return self._err(
                "unknown_deadline_reference", "No deadline entry has that reference.", "deadline_reference"
            )
        if not isinstance(reason_code, str) or reason_code not in CORRECTION_REASON_CODES:
            return self._err(
                "invalid_correction_reason_code",
                "reason_code must be one of the listed correction reason codes.",
                "reason_code",
            )
        if not isinstance(reason_note, str) or reason_note.strip() == "":
            return self._err("invalid_reason_note", "reason_note must be a non-empty string.", "reason_note")
        if entry.status in ("replaced", "withdrawn"):
            return self._err(
                "correction_on_terminal_entry",
                "Entry {0} has status {1!r}; replaced and withdrawn entries cannot be corrected, so calendar a "
                "fresh entry instead.".format(entry.deadline_reference, entry.status),
                "deadline_reference",
            )
        if note is not None and not isinstance(note, str):
            return self._err("invalid_note", "note must be a string when supplied.", "note")
        if appointment_date is not None and _parse_date(appointment_date) is None:
            return self._err(
                "invalid_appointment_date",
                "appointment_date must be an ISO calendar date YYYY-MM-DD.",
                "appointment_date",
            )
        if overdue_acknowledgement_code is not None:
            if (
                not isinstance(overdue_acknowledgement_code, str)
                or overdue_acknowledgement_code not in OVERDUE_ACK_CODES
            ):
                return self._err(
                    "invalid_overdue_acknowledgement_code",
                    "overdue_acknowledgement_code must be papers_received_after_period_expired or "
                    "clerk_correction_of_backlog.",
                    "overdue_acknowledgement_code",
                )

        basis = self._latest_deadline_basis(entry.packet_reference, entry.packet_version_number)
        new_anchor = entry.rule_anchor_path
        if rule_anchor_path is not None:
            if not isinstance(rule_anchor_path, str) or rule_anchor_path.strip() == "":
                return self._err(
                    "invalid_rule_anchor_path",
                    "rule_anchor_path must be a non-empty string when supplied.",
                    "rule_anchor_path",
                )
            if basis is None or basis.rule_anchor_path != rule_anchor_path:
                return self._err(
                    "rule_anchor_not_supported_by_recorded_basis",
                    "The latest recorded packet read for {0} version {1} states anchor {2!r}, not {3!r}; re-record "
                    "the PacketDesk read instead of retyping the anchor.".format(
                        entry.packet_reference,
                        entry.packet_version_number,
                        basis.rule_anchor_path if basis is not None else None,
                        rule_anchor_path,
                    ),
                    "rule_anchor_path",
                )
            new_anchor = rule_anchor_path

        new_period = entry.period_days if period_days is None else period_days
        new_method = entry.counting_method if counting_method is None else counting_method
        new_service = entry.service_method if service_method is None else service_method
        new_appointment = entry.appointment_date if appointment_date is None else appointment_date
        new_note = entry.note if note is None else note

        validation_error = self._validate_computation(new_period, new_method, new_service, new_anchor)
        if validation_error is not None:
            return validation_error

        previous = RevisionValues(
            period_days=entry.period_days,
            counting_method=entry.counting_method,
            service_method=entry.service_method,
            additional_days=entry.additional_days,
            deadline_date=entry.deadline_date,
            appointment_date=entry.appointment_date,
            note=entry.note,
        )
        previous_anchor = entry.rule_anchor_path

        trigger = date.fromisoformat(entry.trigger_event_date)
        deadline_date, trail, additional = self._compute(trigger, int(new_period), new_method)
        business_date = self._business_date()
        if deadline_date <= business_date and overdue_acknowledgement_code is None:
            return self._err(
                "overdue_acknowledgement_required",
                "The recomputed deadline date {0} is not after the recording business date {1}; supply an "
                "overdue_acknowledgement_code.".format(deadline_date.isoformat(), business_date.isoformat()),
                "overdue_acknowledgement_code",
            )

        changed: List[str] = []
        new_values = RevisionValues(
            period_days=int(new_period),
            counting_method=new_method,
            service_method=new_service,
            additional_days=additional,
            deadline_date=deadline_date.isoformat(),
            appointment_date=new_appointment,
            note=new_note,
        )
        if int(new_period) != entry.period_days:
            changed.append("period_days")
        if new_method != entry.counting_method:
            changed.append("counting_method")
        if new_service != entry.service_method:
            changed.append("service_method")
        if additional != entry.additional_days:
            changed.append("additional_days")
        if deadline_date.isoformat() != entry.deadline_date:
            changed.append("deadline_date")
        if new_appointment != entry.appointment_date:
            changed.append("appointment_date")
        if new_note != entry.note:
            changed.append("note")
        if new_anchor != previous_anchor:
            changed.append("rule_anchor_path")
        if not changed:
            return self._err(
                "no_changed_fields",
                "The supplied values match the stored entry, so there is nothing to correct.",
                "deadline_reference",
            )

        revision_id = self._mint("REV", "revision_seq", list(self.config.revisions.keys()), business_date)
        revision_number = entry.revision_number + 1
        revision = DeadlineRevision(
            revision_id=revision_id,
            deadline_reference=entry.deadline_reference,
            revision_number=revision_number,
            changed_fields=changed,
            previous_values=previous,
            new_values=new_values,
            reason_code=reason_code,
            reason_note=reason_note,
            recorded_business_date=business_date.isoformat(),
            recorded_at=self.config.current_time,
        )
        self.config.revisions[revision_id] = revision
        entry.period_days = int(new_period)
        entry.counting_method = new_method
        entry.service_method = new_service
        entry.additional_days = additional
        entry.deadline_date = deadline_date.isoformat()
        entry.appointment_date = new_appointment
        entry.note = new_note
        entry.rule_anchor_path = new_anchor
        entry.computation_trail = trail
        entry.revision_number = revision_number
        if overdue_acknowledgement_code is not None:
            entry.overdue_acknowledgement_code = overdue_acknowledgement_code
        self._record_event(
            "deadline_entry",
            entry.deadline_reference,
            "corrected",
            EventDetails(
                from_status=entry.status,
                to_status=entry.status,
                reason_code=reason_code,
                reason_note=reason_note,
            ),
            business_date,
        )
        payload = entry.model_dump()
        payload["revision"] = revision.model_dump()
        return payload

    @tool
    def withdraw_deadline(
        self,
        deadline_reference: str,
        reason_code: Literal["wrong_matter", "wrong_packet_version", "recorded_in_error"],
        reason_note: str,
    ) -> dict:
        """Terminally withdraws an entry recorded against the wrong matter or packet version or in error.

        The entry, its date, its computation trail and its holds stay readable; recovery is a fresh entry, never
        reinstatement. Any open hold is closed with the withdrawal.

        Args:
            deadline_reference: Entry to withdraw, from list_deadlines or read_deadline.
            reason_code: wrong_matter, wrong_packet_version or recorded_in_error.
            reason_note: The clerk's explanation, stored and returned with the withdrawn entry.

        Returns:
            The withdrawn entry with its withdrawal block and any closed hold; refusals store nothing.
        """
        if not isinstance(deadline_reference, str) or deadline_reference.strip() == "":
            return self._err(
                "invalid_deadline_reference", "deadline_reference must be a non-empty string.", "deadline_reference"
            )
        entry = self.config.deadlines.get(deadline_reference)
        if entry is None:
            return self._err(
                "unknown_deadline_reference", "No deadline entry has that reference.", "deadline_reference"
            )
        if not isinstance(reason_code, str) or reason_code not in WITHDRAWAL_REASON_CODES:
            return self._err(
                "invalid_withdrawal_reason_code",
                "reason_code must be wrong_matter, wrong_packet_version or recorded_in_error.",
                "reason_code",
            )
        if not isinstance(reason_note, str) or reason_note.strip() == "":
            return self._err("invalid_reason_note", "reason_note must be a non-empty string.", "reason_note")
        if entry.status == "withdrawn":
            return self._err(
                "entry_already_withdrawn",
                "Entry {0} is already withdrawn.".format(entry.deadline_reference),
                "deadline_reference",
            )
        if entry.status == "replaced" or entry.replaced_by_deadline_reference is not None:
            return self._err(
                "entry_already_replaced",
                "A replaced entry is already superseded and cannot be withdrawn.",
                "deadline_reference",
            )

        business_date = self._business_date()
        closed_hold = None
        if entry.current_hold_reference is not None:
            hold = self.config.holds.get(entry.current_hold_reference)
            if hold is not None and hold.released_at is None:
                hold.released_business_date = business_date.isoformat()
                hold.released_at = self.config.current_time
                hold.release_note = "entry withdrawn"
                self._record_event(
                    "deadline_hold",
                    hold.hold_reference,
                    "released",
                    EventDetails(
                        from_status="held",
                        to_status="withdrawn",
                        reason_code=hold.reason_code,
                        reason_note="entry withdrawn",
                    ),
                    business_date,
                )
                closed_hold = hold.model_dump()
        from_status = entry.status
        entry.status = "withdrawn"
        entry.current_hold_reference = None
        self._record_event(
            "deadline_entry",
            entry.deadline_reference,
            "withdrawn",
            EventDetails(
                from_status=from_status,
                to_status="withdrawn",
                reason_code=reason_code,
                reason_note=reason_note,
            ),
            business_date,
        )
        payload = entry.model_dump()
        payload["withdrawal"] = {
            "reason_code": reason_code,
            "reason_note": reason_note,
            "recorded_business_date": business_date.isoformat(),
            "recorded_at": self.config.current_time,
        }
        payload["closed_hold"] = closed_hold
        return payload

    @tool
    def list_docket_bases(
        self,
        matter_reference: Optional[str] = None,
        court_code: Optional[CourtCode] = None,
        case_number_fragment: Optional[str] = None,
        packet_is_current: Optional[bool] = None,
        has_active_deadline: Optional[bool] = None,
        recorded_business_date_from: Optional[str] = None,
        recorded_business_date_to: Optional[str] = None,
        include_superseded: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Lists recorded MatterDesk reads: the clerk's queue of matters and their attached packet versions.

        Args:
            matter_reference: Exact clinic matter reference to filter; omit for all matters.
            court_code: PINELLAS-COUNTY or PINELLAS-CIRCUIT; omit for both.
            case_number_fragment: Case-insensitive substring of the court case number, e.g. 004512.
            packet_is_current: true keeps matters whose recorded attached packet is current; false the stale.
            has_active_deadline: true keeps matters with at least one calendared entry; false the rest.
            recorded_business_date_from: Earliest recorded business date YYYY-MM-DD, inclusive.
            recorded_business_date_to: Latest recorded business date YYYY-MM-DD, inclusive.
            include_superseded: true returns every recorded read instead of each matter's latest; default false.
            page: 1-based page number; default 1.
            page_size: Rows per page, 1 to 50; default 20.

        Returns:
            page, page_size, total_count, has_more and rows of recorded reads with active_deadline_count,
            held_entry_count and latest_deadline_date; nothing is stored.
        """
        if matter_reference is not None and (
            not isinstance(matter_reference, str) or matter_reference.strip() == ""
        ):
            return self._err(
                "invalid_matter_reference", "matter_reference must be a non-empty string.", "matter_reference"
            )
        if court_code is not None and (not isinstance(court_code, str) or court_code not in COURT_NAMES):
            return self._err(
                "invalid_court_code", "court_code must be PINELLAS-COUNTY or PINELLAS-CIRCUIT.", "court_code"
            )
        if case_number_fragment is not None and not isinstance(case_number_fragment, str):
            return self._err(
                "invalid_case_number_fragment",
                "case_number_fragment must be a string when supplied.",
                "case_number_fragment",
            )
        for name, value in (("packet_is_current", packet_is_current), ("has_active_deadline", has_active_deadline)):
            if value is not None and not isinstance(value, bool):
                return self._err("invalid_{0}".format(name), "{0} must be a boolean when supplied.".format(name), name)
        if not isinstance(include_superseded, bool):
            return self._err(
                "invalid_include_superseded",
                "include_superseded must be a boolean.",
                "include_superseded",
            )
        date_from = None
        date_to = None
        if recorded_business_date_from is not None:
            date_from = _parse_date(recorded_business_date_from)
            if date_from is None:
                return self._err(
                    "invalid_recorded_business_date_from",
                    "recorded_business_date_from must be an ISO calendar date YYYY-MM-DD.",
                    "recorded_business_date_from",
                )
        if recorded_business_date_to is not None:
            date_to = _parse_date(recorded_business_date_to)
            if date_to is None:
                return self._err(
                    "invalid_recorded_business_date_to",
                    "recorded_business_date_to must be an ISO calendar date YYYY-MM-DD.",
                    "recorded_business_date_to",
                )
        if date_from is not None and date_to is not None and date_from > date_to:
            return self._err(
                "invalid_date_range",
                "recorded_business_date_from must not be after recorded_business_date_to.",
                "recorded_business_date_from",
            )
        if not _is_int(page) or int(page) < 1:
            return self._err("invalid_page", "page must be an integer of 1 or higher.", "page")
        if not _is_int(page_size) or int(page_size) < 1 or int(page_size) > 50:
            return self._err("invalid_page_size", "page_size must be an integer from 1 to 50.", "page_size")

        rows: List[Dict[str, object]] = []
        for row in self.config.docket_bases.values():
            if not include_superseded and not row.is_latest:
                continue
            if matter_reference is not None and row.matter_reference != matter_reference:
                continue
            if court_code is not None and row.court_code != court_code:
                continue
            if (
                case_number_fragment is not None
                and case_number_fragment.lower() not in row.case_number.lower()
            ):
                continue
            if packet_is_current is not None and row.packet_is_current != packet_is_current:
                continue
            row_date = date.fromisoformat(row.recorded_business_date)
            if date_from is not None and row_date < date_from:
                continue
            if date_to is not None and row_date > date_to:
                continue
            entries = [
                entry for entry in self.config.deadlines.values() if entry.matter_reference == row.matter_reference
            ]
            active = [entry for entry in entries if entry.status == "calendared"]
            if has_active_deadline is not None and (len(active) > 0) != has_active_deadline:
                continue
            held = [entry for entry in entries if entry.status == "held"]
            dates = sorted(entry.deadline_date for entry in entries)
            rows.append(
                {
                    "read_id": row.read_id,
                    "matter_reference": row.matter_reference,
                    "court_code": row.court_code,
                    "court_name": row.court_name,
                    "case_number": row.case_number,
                    "trigger_event_type": row.trigger_event_type,
                    "trigger_event_date": row.trigger_event_date,
                    "attached_packet_reference": row.attached_packet_reference,
                    "attached_packet_version_number": row.attached_packet_version_number,
                    "packet_currency_date": row.packet_currency_date,
                    "packet_is_current": row.packet_is_current,
                    "recorded_business_date": row.recorded_business_date,
                    "read_at": row.read_at,
                    "is_latest": row.is_latest,
                    "active_deadline_count": len(active),
                    "held_entry_count": len(held),
                    "latest_deadline_date": dates[-1] if dates else None,
                }
            )
        rows.sort(key=lambda row: (str(row["recorded_business_date"]), str(row["read_id"])), reverse=True)
        total = len(rows)
        start = (int(page) - 1) * int(page_size)
        window = rows[start : start + int(page_size)]
        return {
            "page": int(page),
            "page_size": int(page_size),
            "total_count": total,
            "has_more": start + int(page_size) < total,
            "rows": window,
        }

    @tool
    def read_matter_docket(self, matter_reference: str) -> dict:
        """Reads one matter's whole docketing picture, including which date is operative.

        Args:
            matter_reference: Clinic matter reference to read, e.g. CCLC-2026-0412.

        Returns:
            The latest docket basis, its superseded reads, the latest deadline basis per packet version, every
            deadline entry with its open hold, and separate operative and held lists; nothing is stored.
        """
        if not isinstance(matter_reference, str) or matter_reference.strip() == "":
            return self._err(
                "invalid_matter_reference", "matter_reference must be a non-empty string.", "matter_reference"
            )
        latest = self._latest_docket_basis(matter_reference)
        if latest is None:
            return self._err(
                "unknown_matter_reference",
                "No recorded docket basis exists for that matter reference.",
                "matter_reference",
            )
        superseded = [
            row.model_dump()
            for row in self.config.docket_bases.values()
            if row.matter_reference == matter_reference and not row.is_latest
        ]
        superseded.sort(key=lambda row: str(row["read_id"]), reverse=True)
        bases = [
            row
            for row in self.config.deadline_bases.values()
            if row.matter_reference == matter_reference and row.is_latest
        ]
        bases.sort(key=lambda row: (row.packet_reference, row.version_number))
        entries = [
            entry for entry in self.config.deadlines.values() if entry.matter_reference == matter_reference
        ]
        entries.sort(key=lambda entry: (entry.recorded_at, entry.deadline_reference))
        deadlines: List[Dict[str, object]] = []
        operative: List[Dict[str, object]] = []
        held: List[Dict[str, object]] = []
        for entry in entries:
            hold = None
            if entry.current_hold_reference is not None:
                hold_row = self.config.holds.get(entry.current_hold_reference)
                hold = hold_row.model_dump() if hold_row is not None else None
            deadlines.append(
                {
                    "deadline_reference": entry.deadline_reference,
                    "packet_reference": entry.packet_reference,
                    "packet_version_number": entry.packet_version_number,
                    "packet_currency_date": entry.packet_currency_date,
                    "rule_source_identifier": entry.rule_source_identifier,
                    "rule_anchor_path": entry.rule_anchor_path,
                    "counting_method": entry.counting_method,
                    "period_days": entry.period_days,
                    "service_method": entry.service_method,
                    "additional_days": entry.additional_days,
                    "deadline_date": entry.deadline_date,
                    "appointment_date": entry.appointment_date,
                    "status": entry.status,
                    "replaces_deadline_reference": entry.replaces_deadline_reference,
                    "replaced_by_deadline_reference": entry.replaced_by_deadline_reference,
                    "open_hold": hold,
                }
            )
            if entry.status == "calendared":
                operative.append(
                    {
                        "deadline_reference": entry.deadline_reference,
                        "deadline_date": entry.deadline_date,
                        "packet_reference": entry.packet_reference,
                        "packet_version_number": entry.packet_version_number,
                        "rule_anchor_path": entry.rule_anchor_path,
                        "counting_method": entry.counting_method,
                        "appointment_date": entry.appointment_date,
                    }
                )
            elif entry.status == "held":
                held.append(
                    {
                        "deadline_reference": entry.deadline_reference,
                        "deadline_date": entry.deadline_date,
                        "packet_reference": entry.packet_reference,
                        "packet_version_number": entry.packet_version_number,
                        "reason_code": hold["reason_code"] if hold else None,
                        "reason_note": hold["reason_note"] if hold else None,
                    }
                )
        return {
            "matter_reference": matter_reference,
            "latest_docket_basis": latest.model_dump(),
            "superseded_docket_bases": superseded,
            "deadline_bases": [row.model_dump() for row in bases],
            "deadlines": deadlines,
            "operative_deadlines": operative,
            "held_deadlines": held,
        }

    @tool
    def read_deadline(self, deadline_reference: str) -> dict:
        """Reads one deadline entry in full: trail, holds, revisions, events and current standing.

        Args:
            deadline_reference: Entry to read, e.g. DD-2026-0014, from list_deadlines or read_matter_docket.

        Returns:
            The complete entry with computation_trail, holds newest first, revisions newest first, its event
            trail and a standing block with is_operative and recommended_action; nothing is stored.
        """
        if not isinstance(deadline_reference, str) or deadline_reference.strip() == "":
            return self._err(
                "invalid_deadline_reference", "deadline_reference must be a non-empty string.", "deadline_reference"
            )
        entry = self.config.deadlines.get(deadline_reference)
        if entry is None:
            return self._err(
                "unknown_deadline_reference", "No deadline entry has that reference.", "deadline_reference"
            )
        holds = [
            row.model_dump()
            for row in self.config.holds.values()
            if row.deadline_reference == deadline_reference
        ]
        holds.sort(key=lambda row: str(row["hold_reference"]), reverse=True)
        revisions = [
            row.model_dump()
            for row in self.config.revisions.values()
            if row.deadline_reference == deadline_reference
        ]
        revisions.sort(key=lambda row: int(row["revision_number"]), reverse=True)
        payload = entry.model_dump()
        payload["holds"] = holds
        payload["revisions"] = revisions
        payload["events"] = self._events_for_deadline(entry)
        payload["standing"] = self._standing_row(entry)
        return payload

    @tool
    def list_deadlines(
        self,
        deadline_date_from: Optional[str] = None,
        deadline_date_to: Optional[str] = None,
        status: Optional[DeadlineStatus] = None,
        court_code: Optional[CourtCode] = None,
        matter_reference: Optional[str] = None,
        packet_reference: Optional[str] = None,
        packet_version_number: Optional[int] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Lists deadline entries by date window, status, court, matter or packet version.

        Args:
            deadline_date_from: Earliest local deadline date YYYY-MM-DD to include, inclusive.
            deadline_date_to: Latest local deadline date YYYY-MM-DD to include, inclusive.
            status: calendared, held, replaced or withdrawn; omit for every status.
            court_code: PINELLAS-COUNTY or PINELLAS-CIRCUIT; omit for both.
            matter_reference: Exact clinic matter reference to filter.
            packet_reference: Packet reference to filter, optionally narrowed by packet_version_number.
            packet_version_number: Packet version number to filter; use with packet_reference.
            page: 1-based page number; default 1.
            page_size: Rows per page, 1 to 50; default 20.

        Returns:
            page, page_size, total_count, has_more and rows ordered by deadline date, each naming the packet
            version, rule anchor, counting method and replacement links; nothing is stored.
        """
        if status is not None and (
            not isinstance(status, str) or status not in ("calendared", "held", "replaced", "withdrawn")
        ):
            return self._err(
                "invalid_status",
                "status must be calendared, held, replaced or withdrawn.",
                "status",
            )
        if court_code is not None and (not isinstance(court_code, str) or court_code not in COURT_NAMES):
            return self._err(
                "invalid_court_code", "court_code must be PINELLAS-COUNTY or PINELLAS-CIRCUIT.", "court_code"
            )
        date_from = None
        date_to = None
        if deadline_date_from is not None:
            date_from = _parse_date(deadline_date_from)
            if date_from is None:
                return self._err(
                    "invalid_deadline_date_from",
                    "deadline_date_from must be an ISO calendar date YYYY-MM-DD.",
                    "deadline_date_from",
                )
        if deadline_date_to is not None:
            date_to = _parse_date(deadline_date_to)
            if date_to is None:
                return self._err(
                    "invalid_deadline_date_to",
                    "deadline_date_to must be an ISO calendar date YYYY-MM-DD.",
                    "deadline_date_to",
                )
        if date_from is not None and date_to is not None and date_from > date_to:
            return self._err(
                "invalid_date_range",
                "deadline_date_from must not be after deadline_date_to.",
                "deadline_date_from",
            )
        if packet_version_number is not None and (
            not _is_int(packet_version_number) or int(packet_version_number) < 1
        ):
            return self._err(
                "invalid_packet_version_number",
                "packet_version_number must be an integer of 1 or higher.",
                "packet_version_number",
            )
        if not _is_int(page) or int(page) < 1:
            return self._err("invalid_page", "page must be an integer of 1 or higher.", "page")
        if not _is_int(page_size) or int(page_size) < 1 or int(page_size) > 50:
            return self._err("invalid_page_size", "page_size must be an integer from 1 to 50.", "page_size")

        rows: List[Dict[str, object]] = []
        for entry in self.config.deadlines.values():
            entry_date = date.fromisoformat(entry.deadline_date)
            if date_from is not None and entry_date < date_from:
                continue
            if date_to is not None and entry_date > date_to:
                continue
            if status is not None and entry.status != status:
                continue
            if court_code is not None and entry.court_code != court_code:
                continue
            if matter_reference is not None and entry.matter_reference != matter_reference:
                continue
            if packet_reference is not None and entry.packet_reference != packet_reference:
                continue
            if packet_version_number is not None and entry.packet_version_number != int(packet_version_number):
                continue
            rows.append(
                {
                    "deadline_reference": entry.deadline_reference,
                    "matter_reference": entry.matter_reference,
                    "court_code": entry.court_code,
                    "case_number": entry.case_number,
                    "trigger_event_type": entry.trigger_event_type,
                    "trigger_event_date": entry.trigger_event_date,
                    "packet_reference": entry.packet_reference,
                    "packet_version_number": entry.packet_version_number,
                    "packet_currency_date": entry.packet_currency_date,
                    "rule_source_identifier": entry.rule_source_identifier,
                    "rule_anchor_path": entry.rule_anchor_path,
                    "counting_method": entry.counting_method,
                    "period_days": entry.period_days,
                    "service_method": entry.service_method,
                    "deadline_date": entry.deadline_date,
                    "appointment_date": entry.appointment_date,
                    "status": entry.status,
                    "replaces_deadline_reference": entry.replaces_deadline_reference,
                    "replaced_by_deadline_reference": entry.replaced_by_deadline_reference,
                    "current_hold_reference": entry.current_hold_reference,
                }
            )
        rows.sort(key=lambda row: (str(row["deadline_date"]), str(row["deadline_reference"])))
        total = len(rows)
        start = (int(page) - 1) * int(page_size)
        return {
            "page": int(page),
            "page_size": int(page_size),
            "total_count": total,
            "has_more": start + int(page_size) < total,
            "rows": rows[start : start + int(page_size)],
        }

    @tool
    def read_docket_calendar(
        self,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        court_code: Optional[CourtCode] = None,
        matter_reference: Optional[str] = None,
    ) -> dict:
        """The completion read: operative local filing-deadline dates in a window, with held entries aside.

        Each operative entry names the matter, case number, packet reference and version, rule anchor and
        counting method it rests on.

        Args:
            from_date: First local calendar date YYYY-MM-DD in the window; defaults to the business date.
            to_date: Last local calendar date YYYY-MM-DD in the window; defaults to 30 days after from_date.
            court_code: PINELLAS-COUNTY or PINELLAS-CIRCUIT; omit for both.
            matter_reference: Exact clinic matter reference to filter.

        Returns:
            as_of_business_date, the window, operative_entries, held_entries with their hold reasons, and
            overdue_calendared_count; nothing is stored.
        """
        business_date = self._business_date()
        if from_date is None:
            window_from = business_date
        else:
            window_from = _parse_date(from_date)
            if window_from is None:
                return self._err("invalid_from_date", "from_date must be an ISO calendar date YYYY-MM-DD.", "from_date")
        if to_date is None:
            window_to = window_from + timedelta(days=30)
        else:
            window_to = _parse_date(to_date)
            if window_to is None:
                return self._err("invalid_to_date", "to_date must be an ISO calendar date YYYY-MM-DD.", "to_date")
        if window_from > window_to:
            return self._err("invalid_date_range", "from_date must not be after to_date.", "from_date")
        if court_code is not None and (not isinstance(court_code, str) or court_code not in COURT_NAMES):
            return self._err(
                "invalid_court_code", "court_code must be PINELLAS-COUNTY or PINELLAS-CIRCUIT.", "court_code"
            )

        operative: List[Dict[str, object]] = []
        held: List[Dict[str, object]] = []
        overdue = 0
        for entry in self.config.deadlines.values():
            if court_code is not None and entry.court_code != court_code:
                continue
            if matter_reference is not None and entry.matter_reference != matter_reference:
                continue
            entry_date = date.fromisoformat(entry.deadline_date)
            if entry.status == "calendared" and entry_date < business_date:
                overdue += 1
            if entry_date < window_from or entry_date > window_to:
                continue
            if entry.status == "calendared":
                operative.append(
                    {
                        "deadline_date": entry.deadline_date,
                        "deadline_reference": entry.deadline_reference,
                        "matter_reference": entry.matter_reference,
                        "court_code": entry.court_code,
                        "case_number": entry.case_number,
                        "packet_reference": entry.packet_reference,
                        "packet_version_number": entry.packet_version_number,
                        "packet_currency_date": entry.packet_currency_date,
                        "rule_source_identifier": entry.rule_source_identifier,
                        "rule_anchor_path": entry.rule_anchor_path,
                        "counting_method": entry.counting_method,
                        "appointment_date": entry.appointment_date,
                        "note": entry.note,
                    }
                )
            elif entry.status == "held":
                hold_row = (
                    self.config.holds.get(entry.current_hold_reference)
                    if entry.current_hold_reference is not None
                    else None
                )
                held.append(
                    {
                        "deadline_date": entry.deadline_date,
                        "deadline_reference": entry.deadline_reference,
                        "matter_reference": entry.matter_reference,
                        "court_code": entry.court_code,
                        "case_number": entry.case_number,
                        "packet_reference": entry.packet_reference,
                        "packet_version_number": entry.packet_version_number,
                        "rule_anchor_path": entry.rule_anchor_path,
                        "reason_code": hold_row.reason_code if hold_row is not None else None,
                        "reason_note": hold_row.reason_note if hold_row is not None else None,
                        "held_business_date": hold_row.held_business_date if hold_row is not None else None,
                    }
                )
        operative.sort(key=lambda row: (str(row["deadline_date"]), str(row["matter_reference"])))
        held.sort(key=lambda row: (str(row["deadline_date"]), str(row["matter_reference"])))
        return {
            "as_of_business_date": business_date.isoformat(),
            "from_date": window_from.isoformat(),
            "to_date": window_to.isoformat(),
            "time_zone": "America/New_York",
            "operative_entries": operative,
            "held_entries": held,
            "overdue_calendared_count": overdue,
        }


DATABASE_SCHEMA = [
    CountedDay,
    ExcludedDate,
    RollForward,
    ComputationTrail,
    DocketBasisMirror,
    DeadlineBasisMirror,
    DeadlineEntry,
    DeadlineHold,
    RevisionValues,
    DeadlineRevision,
    EventDetails,
    DeadlineEvent,
    DocketDeskState,
]

TOOL_CLASS = DocketDesk
