"""ShiftLog: shift-handover log for the Millbrook Community Advice telephone advice line."""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

LEAD_STAFF_ID = "SL-01"
LEAD_NAME = "A. Whitfield"
TIME_ZONE = "Europe/London"
INITIAL_TIME = "2026-07-20T14:00:00+00:00"
OPENING_WINDOW_DAYS_BACK = 13
OBSERVATION_STALENESS_HOURS = 24

ShiftCode = Literal["MORNING", "AFTERNOON"]
SummaryState = Literal["draft", "published", "cleared"]
EntryState = Literal["active", "cleared"]
Category = Literal["referral", "appointment", "callback", "message", "general"]
ReferenceType = Literal["REFERRAL", "PERSON", "HOUSEHOLD", "APPOINTMENT", "CALLBACK", "MESSAGE"]
ObservedStatus = Literal[
    "ACTIVE", "WITHDRAWN", "UNRESOLVED",
    "BOOKED", "RESCHEDULED", "CANCELLED", "COMPLETED", "NO_ATTEND",
    "REQUESTED", "PENDING", "DELIVERED", "FAILED",
    "QUEUED", "SENT",
]
CorrectionReason = Literal["WRONG_REFERENCE", "WRONG_CATEGORY", "WRONG_STATUS", "WRONG_TIME", "WRONG_NOTE", "OTHER"]
EntryClearReason = Literal["RESOLVED", "SUPERSEDED", "WITHDRAWN_UPSTREAM", "RAISED_IN_ERROR", "STALE"]
SummaryClearReason = Literal["RAISED_IN_ERROR", "WRONG_SHIFT", "DUPLICATE", "NO_HANDOVER"]
EventType = Literal[
    "summary_opened", "summary_updated", "entry_added", "entry_updated", "entry_discarded",
    "summary_published", "summary_amended", "entry_corrected", "entry_cleared", "entry_restored",
    "summary_cleared", "summary_acknowledged",
]

SHIFT_CATALOGUE: Dict[str, Tuple[str, str]] = {"MORNING": ("09:00", "13:00"), "AFTERNOON": ("13:00", "17:00")}
CATEGORY_REFERENCE_TYPES: Dict[str, List[str]] = {
    "referral": ["REFERRAL", "PERSON", "HOUSEHOLD"],
    "appointment": ["APPOINTMENT", "REFERRAL"],
    "callback": ["CALLBACK", "PERSON"],
    "message": ["MESSAGE", "PERSON"],
    "general": [],
}
CATEGORY_STATUSES: Dict[str, List[str]] = {
    "referral": ["ACTIVE", "WITHDRAWN", "UNRESOLVED"],
    "appointment": ["BOOKED", "RESCHEDULED", "CANCELLED", "COMPLETED", "NO_ATTEND"],
    "callback": ["REQUESTED", "PENDING", "DELIVERED", "FAILED", "CANCELLED"],
    "message": ["QUEUED", "SENT", "DELIVERED", "FAILED"],
    "general": [],
}
CORRECTION_REASON_CODES = ["WRONG_REFERENCE", "WRONG_CATEGORY", "WRONG_STATUS", "WRONG_TIME", "WRONG_NOTE", "OTHER"]
ENTRY_CLEAR_REASON_CODES = ["RESOLVED", "SUPERSEDED", "WITHDRAWN_UPSTREAM", "RAISED_IN_ERROR", "STALE"]
SUMMARY_CLEAR_REASON_CODES = ["RAISED_IN_ERROR", "WRONG_SHIFT", "DUPLICATE", "NO_HANDOVER"]
EVENT_TYPES = [
    "summary_opened", "summary_updated", "entry_added", "entry_updated", "entry_discarded",
    "summary_published", "summary_amended", "entry_corrected", "entry_cleared", "entry_restored",
    "summary_cleared", "summary_acknowledged",
]

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_DIGIT_RUN_RE = re.compile(r"\d{6,}")
_UK_PHONE_RE = re.compile(r"(?<!\d)0\d{2,4}[ \-]?\d{3,4}[ \-]?\d{3,4}(?!\d)")

ValueMap = Dict[str, Union[str, bool, int, float, None]]


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _content_guard_hit(text: str) -> Optional[str]:
    if _EMAIL_RE.search(text):
        return "an email-like address"
    if _DIGIT_RUN_RE.search(text):
        return "a run of six or more consecutive digits"
    if _UK_PHONE_RE.search(text):
        return "a UK phone-shaped group of digits"
    return None


try:  # pragma: no cover - zoneinfo is present on supported runtimes
    from zoneinfo import ZoneInfo

    _LONDON_TZ = ZoneInfo("Europe/London")
except Exception:  # pragma: no cover
    _LONDON_TZ = None


def _last_sunday(year: int, month: int) -> int:
    day = date(year, month, 31)
    while day.weekday() != 6:
        day = date(year, month, day.day - 1)
    return day.day


def _bst_offset_hours(instant_utc: datetime) -> int:
    year = instant_utc.year
    start = datetime(year, 3, _last_sunday(year, 3), 1, 0, tzinfo=timezone.utc)
    end = datetime(year, 10, _last_sunday(year, 10), 1, 0, tzinfo=timezone.utc)
    return 1 if start <= instant_utc < end else 0


def _to_local(instant: datetime) -> datetime:
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    instant = instant.astimezone(timezone.utc)
    if _LONDON_TZ is not None:
        return instant.astimezone(_LONDON_TZ)
    return instant.astimezone(timezone(timedelta(hours=_bst_offset_hours(instant))))


def _local_to_utc(naive_local: datetime) -> datetime:
    if _LONDON_TZ is not None:
        return naive_local.replace(tzinfo=_LONDON_TZ).astimezone(timezone.utc)
    offset = _bst_offset_hours(naive_local.replace(tzinfo=timezone.utc))
    return (naive_local - timedelta(hours=offset)).replace(tzinfo=timezone.utc)


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


def _fmt_utc(instant: datetime) -> str:
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    return instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fmt_local(instant: datetime) -> str:
    return _to_local(instant).isoformat(timespec="seconds")


def _parse_local_date(text: str) -> date:
    parsed = date.fromisoformat(text)
    if parsed.isoformat() != text:
        raise ValueError("date must be YYYY-MM-DD")
    return parsed


def _slot_start_utc(shift_date: date, shift_code: str) -> datetime:
    hour = 9 if shift_code == "MORNING" else 13
    return _local_to_utc(datetime(shift_date.year, shift_date.month, shift_date.day, hour, 0, 0))


def _slot_end_utc(shift_date: date, shift_code: str) -> datetime:
    hour = 13 if shift_code == "MORNING" else 17
    return _local_to_utc(datetime(shift_date.year, shift_date.month, shift_date.day, hour, 0, 0))


class CorrectionRecord(BaseModel):
    """One append-only correction of summary or entry text and values."""

    corrected_at: str = Field(description="UTC instant of the correction.")
    corrected_by: str = Field(description="Staff id that made the correction.")
    reason_code: str = Field(description="Reason code supplied with the correction.")
    reason_note: str = Field(description="Reason note supplied with the correction.")
    changed_fields: List[str] = Field(default_factory=list, description="Names of the changed fields.")
    prior_values: ValueMap = Field(default_factory=dict, description="Values before the correction.")
    new_values: ValueMap = Field(default_factory=dict, description="Values after the correction.")


class ShiftSummary(BaseModel):
    """The handover record for one shift slot."""

    shift_summary_id: str = Field(description="Local identifier, e.g. SS-0001.")
    shift_date: str = Field(description="Local Europe/London shift date, YYYY-MM-DD.")
    shift_code: ShiftCode = Field(description="MORNING or AFTERNOON.")
    shift_start_local: str = Field(description="Offset-aware local shift start.")
    shift_end_local: str = Field(description="Offset-aware local shift end and publication deadline.")
    state: SummaryState = Field(default="draft", description="draft, published or cleared.")
    revision: int = Field(default=0, ge=0, description="Summary revision counter.")
    lead_staff_id: str = Field(description="Owning shift lead staff id.")
    lead_name: str = Field(description="Owning shift lead display name.")
    overview_text: str = Field(default="", description="Short SBAR-style situation/background narrative.")
    next_shift_actions: str = Field(default="", description="Short narrative of actions for the incoming shift.")
    created_at: str = Field(description="UTC instant the draft was opened.")
    created_by: str = Field(description="Staff id that opened the draft.")
    updated_at: str = Field(description="UTC instant of the most recent change.")
    published_at: Optional[str] = Field(default=None, description="UTC instant of publication.")
    published_by: Optional[str] = Field(default=None, description="Staff id that published the summary.")
    publication_late: bool = Field(default=False, description="True when published after the shift end.")
    minutes_late: int = Field(default=0, ge=0, description="Whole minutes past the shift end, 0 when on time.")
    cleared_at: Optional[str] = Field(default=None, description="UTC instant the summary was cleared.")
    cleared_by: Optional[str] = Field(default=None, description="Staff id that cleared the summary.")
    clear_reason_code: Optional[SummaryClearReason] = Field(default=None, description="Summary clear reason code.")
    clear_note: Optional[str] = Field(default=None, description="Summary clear explanation.")
    acknowledged_at: Optional[str] = Field(default=None, description="UTC instant of the incoming lead's read-back.")
    acknowledged_by: Optional[str] = Field(default=None, description="Staff id that acknowledged the handover.")
    corrections: List[CorrectionRecord] = Field(default_factory=list, description="Append-only amendment history.")


class HandoverEntry(BaseModel):
    """One status line handed over by opaque peer reference."""

    entry_id: str = Field(description="Local identifier, e.g. HE-0001.")
    shift_summary_id: str = Field(description="Owning summary identifier.")
    category: Category = Field(description="referral, appointment, callback, message or general.")
    reference_type: Optional[ReferenceType] = Field(default=None, description="Opaque peer reference type.")
    reference_value: Optional[str] = Field(default=None, description="Opaque peer reference value, stored verbatim.")
    peer_status_observed: Optional[ObservedStatus] = Field(default=None, description="Observation label read from the peer.")
    status_observed_at: Optional[str] = Field(default=None, description="UTC instant the peer status was read.")
    carry_forward: bool = Field(default=False, description="True when the next shift must pick the item up.")
    next_step: str = Field(default="", description="Short action for the incoming shift.")
    note: str = Field(default="", description="Short status narrative.")
    state: EntryState = Field(default="active", description="active or cleared.")
    revision: int = Field(default=1, ge=1, description="Entry revision counter.")
    added_after_publication: bool = Field(default=False, description="True when appended to a published summary.")
    created_by: str = Field(description="Staff id that appended the entry.")
    created_at: str = Field(description="UTC instant the entry was appended.")
    updated_at: str = Field(description="UTC instant of the most recent change to the entry.")
    corrections: List[CorrectionRecord] = Field(default_factory=list, description="Append-only correction history.")
    cleared_at: Optional[str] = Field(default=None, description="UTC instant the entry was cleared.")
    cleared_by: Optional[str] = Field(default=None, description="Staff id that cleared the entry.")
    clear_reason_code: Optional[EntryClearReason] = Field(default=None, description="Entry clear reason code.")
    clear_note: Optional[str] = Field(default=None, description="Entry clear explanation.")
    restored_at: Optional[str] = Field(default=None, description="UTC instant a mistaken clear was undone.")
    restored_by: Optional[str] = Field(default=None, description="Staff id that restored the entry.")
    restore_note: Optional[str] = Field(default=None, description="Restore explanation.")


class HandoverEvent(BaseModel):
    """One append-only audit event."""

    event_id: str = Field(description="Local identifier, e.g. EV-0001.")
    shift_summary_id: str = Field(description="Summary the event belongs to.")
    entry_id: Optional[str] = Field(default=None, description="Entry the event belongs to, if any.")
    event_type: EventType = Field(description="Event type.")
    occurred_at: str = Field(description="UTC instant of the action.")
    actor_staff_id: str = Field(description="Staff id that performed the action.")
    reason_code: Optional[str] = Field(default=None, description="Reason code supplied with the action.")
    reason_note: Optional[str] = Field(default=None, description="Reason note supplied with the action.")
    changed_fields: List[str] = Field(default_factory=list, description="Names of the fields the action changed.")
    prior_values: ValueMap = Field(default_factory=dict, description="Values before the action.")
    new_values: ValueMap = Field(default_factory=dict, description="Values after the action.")


class MainModel(BaseModel):
    """Complete ShiftLog state."""

    current_time: str = Field(default=INITIAL_TIME, description="Current instant, ISO-8601.")
    shift_seq: int = Field(default=0, ge=0, description="Shift summary id counter.")
    entry_seq: int = Field(default=0, ge=0, description="Handover entry id counter.")
    event_seq: int = Field(default=0, ge=0, description="Handover event id counter.")
    shift_summaries: Dict[str, ShiftSummary] = Field(default_factory=dict, description="Summaries keyed by shift_summary_id.")
    handover_entries: Dict[str, HandoverEntry] = Field(default_factory=dict, description="Entries keyed by entry_id.")
    handover_events: Dict[str, HandoverEvent] = Field(default_factory=dict, description="Audit events keyed by event_id.")


DATABASE_SCHEMA = [CorrectionRecord, ShiftSummary, HandoverEntry, HandoverEvent, MainModel]

AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": ["/current_time", "/shift_seq", "/entry_seq", "/event_seq"],
    "collections": {
        "/shift_summaries": {
            "key": "shift_summary_id",
            "counter": "/shift_seq",
            "counter_prefix": "SS-",
            "counter_base": 10,
            "counter_offset": 1,
        },
        "/handover_entries": {
            "key": "entry_id",
            "counter": "/entry_seq",
            "counter_prefix": "HE-",
            "counter_base": 10,
            "counter_offset": 1,
        },
        "/handover_events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "EV-",
            "counter_base": 10,
            "counter_offset": 1,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored ShiftLog state."""

    try:
        state = MainModel(**after)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"Authored ShiftLog state is not valid: {exc}") from exc

    occupied: Dict[Tuple[str, str], str] = {}
    for summary_id, summary in state.shift_summaries.items():
        if summary.shift_summary_id != summary_id:
            raise ValueError(
                f"ShiftSummary {summary_id} carries shift_summary_id {summary.shift_summary_id!r}; "
                f"the key and the field must agree."
            )
        if summary.state in ("draft", "published"):
            slot = (summary.shift_date, summary.shift_code)
            if slot in occupied:
                raise ValueError(
                    f"Slot {summary.shift_date} {summary.shift_code} already holds live summary "
                    f"{occupied[slot]}; only one draft or published summary may occupy a slot."
                )
            occupied[slot] = summary_id

    seen_references: Dict[Tuple[str, str], str] = {}
    for entry_id, entry in state.handover_entries.items():
        if entry.entry_id != entry_id:
            raise ValueError(
                f"HandoverEntry {entry_id} carries entry_id {entry.entry_id!r}; the key and the field must agree."
            )
        if entry.shift_summary_id not in state.shift_summaries:
            raise ValueError(
                f"HandoverEntry {entry_id} cites unknown shift_summary_id {entry.shift_summary_id!r}; "
                f"add the summary first or correct the entry."
            )
        if entry.state == "active" and entry.reference_value:
            key = (entry.shift_summary_id, entry.reference_value)
            if key in seen_references:
                raise ValueError(
                    f"HandoverEntry {entry_id} and {seen_references[key]} both cite reference "
                    f"{entry.reference_value!r} as active in summary {entry.shift_summary_id}; "
                    f"keep at most one active entry per reference."
                )
            seen_references[key] = entry_id

    for event_id, event in state.handover_events.items():
        if event.event_id != event_id:
            raise ValueError(
                f"HandoverEvent {event_id} carries event_id {event.event_id!r}; the key and the field must agree."
            )
        if event.shift_summary_id not in state.shift_summaries:
            raise ValueError(
                f"HandoverEvent {event_id} cites unknown shift_summary_id {event.shift_summary_id!r}."
            )


class ShiftLog:
    """Shift-handover log for the Millbrook Community Advice advice line."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers

    def _now(self) -> datetime:
        try:
            instant = _parse_instant(self.config.current_time)
        except Exception:  # noqa: BLE001
            instant = datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
        if instant.tzinfo is None:
            instant = instant.replace(tzinfo=timezone.utc)
        return instant.astimezone(timezone.utc)

    def _now_iso(self) -> str:
        return _fmt_utc(self._now())

    def _local_today(self) -> date:
        return _to_local(self._now()).date()

    def _allocate(self, counter_field: str, prefix: str, existing: dict) -> str:
        number = getattr(self.config, counter_field)
        while True:
            number += 1
            candidate = f"{prefix}-{number:04d}"
            if candidate not in existing:
                break
        setattr(self.config, counter_field, number)
        return candidate

    def _summary(self, shift_summary_id) -> Optional[ShiftSummary]:
        if not isinstance(shift_summary_id, str):
            return None
        return self.config.shift_summaries.get(shift_summary_id)

    def _entry(self, entry_id) -> Optional[HandoverEntry]:
        if not isinstance(entry_id, str):
            return None
        return self.config.handover_entries.get(entry_id)

    def _record_event(self, summary_id, entry_id, event_type, reason_code=None, reason_note=None,
                      changed_fields=None, prior=None, new=None) -> HandoverEvent:
        event_id = self._allocate("event_seq", "EV", self.config.handover_events)
        event = HandoverEvent(
            event_id=event_id,
            shift_summary_id=summary_id,
            entry_id=entry_id,
            event_type=event_type,
            occurred_at=self._now_iso(),
            actor_staff_id=LEAD_STAFF_ID,
            reason_code=reason_code,
            reason_note=reason_note,
            changed_fields=list(changed_fields or []),
            prior_values=dict(prior or {}),
            new_values=dict(new or {}),
        )
        self.config.handover_events[event_id] = event
        return event

    def _touch(self, summary: ShiftSummary) -> None:
        summary.revision += 1
        summary.updated_at = self._now_iso()

    def _entries_of(self, summary_id: str) -> List[HandoverEntry]:
        return [e for e in self.config.handover_entries.values() if e.shift_summary_id == summary_id]

    def _ordered_entries(self, summary_id: str) -> List[HandoverEntry]:
        entries = self._entries_of(summary_id)
        entries.sort(key=lambda e: (0 if e.state == "active" else 1,
                                    0 if e.carry_forward else 1,
                                    e.entry_id))
        return entries

    def _entry_detail(self, entry: HandoverEntry) -> dict:
        return {
            "entry_id": entry.entry_id,
            "shift_summary_id": entry.shift_summary_id,
            "category": entry.category,
            "reference_type": entry.reference_type,
            "reference_value": entry.reference_value,
            "peer_status_observed": entry.peer_status_observed,
            "status_observed_at": entry.status_observed_at,
            "carry_forward": entry.carry_forward,
            "next_step": entry.next_step,
            "note": entry.note,
            "state": entry.state,
            "revision": entry.revision,
            "added_after_publication": entry.added_after_publication,
            "created_by": entry.created_by,
            "created_at": entry.created_at,
            "updated_at": entry.updated_at,
            "corrections": [c.model_dump() for c in entry.corrections],
            "cleared_at": entry.cleared_at,
            "cleared_by": entry.cleared_by,
            "clear_reason_code": entry.clear_reason_code,
            "clear_note": entry.clear_note,
            "restored_at": entry.restored_at,
            "restored_by": entry.restored_by,
            "restore_note": entry.restore_note,
        }

    def _summary_detail(self, summary: ShiftSummary) -> dict:
        return {
            "shift_summary_id": summary.shift_summary_id,
            "shift_date": summary.shift_date,
            "shift_code": summary.shift_code,
            "state": summary.state,
            "revision": summary.revision,
            "lead_staff_id": summary.lead_staff_id,
            "lead_name": summary.lead_name,
            "shift_start_local": summary.shift_start_local,
            "shift_end_local": summary.shift_end_local,
            "overview_text": summary.overview_text,
            "next_shift_actions": summary.next_shift_actions,
            "created_at": summary.created_at,
            "created_by": summary.created_by,
            "updated_at": summary.updated_at,
            "published_at": summary.published_at,
            "published_by": summary.published_by,
            "publication_late": summary.publication_late,
            "minutes_late": summary.minutes_late,
            "acknowledged_at": summary.acknowledged_at,
            "acknowledged_by": summary.acknowledged_by,
            "cleared_at": summary.cleared_at,
            "cleared_by": summary.cleared_by,
            "clear_reason_code": summary.clear_reason_code,
            "clear_note": summary.clear_note,
            "corrections": [c.model_dump() for c in summary.corrections],
            "entries": [self._entry_detail(e) for e in self._ordered_entries(summary.shift_summary_id)],
        }

    def _summary_header(self, summary: ShiftSummary) -> dict:
        entries = self._entries_of(summary.shift_summary_id)
        active = [e for e in entries if e.state == "active"]
        return {
            "shift_summary_id": summary.shift_summary_id,
            "shift_date": summary.shift_date,
            "shift_code": summary.shift_code,
            "state": summary.state,
            "revision": summary.revision,
            "lead_staff_id": summary.lead_staff_id,
            "lead_name": summary.lead_name,
            "shift_start_local": summary.shift_start_local,
            "shift_end_local": summary.shift_end_local,
            "published_at": summary.published_at,
            "publication_late": summary.publication_late,
            "active_entries": len(active),
            "carry_forward_entries": len([e for e in active if e.carry_forward]),
            "cleared_entries": len([e for e in entries if e.state == "cleared"]),
        }

    def _check_page(self, page, page_size, max_size: int):
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            return None, _err("INVALID_PAGINATION", "page must be an integer of at least 1.", "page")
        if isinstance(page_size, bool) or not isinstance(page_size, int) or page_size < 1 or page_size > max_size:
            return None, _err("INVALID_PAGINATION", f"page_size must be an integer between 1 and {max_size}.", "page_size")
        return (page, page_size), None

    def _check_text(self, field: str, text, limit: int):
        if not isinstance(text, str):
            return _err("INVALID_ARGUMENT", f"{field} must be a string.", field)
        if len(text) > limit:
            return _err("TEXT_TOO_LONG", f"{field} must be at most {limit} characters.", field)
        hit = _content_guard_hit(text)
        if hit:
            return _err(
                "CONTENT_GUARD",
                f"{field} contains {hit}; hand over the opaque reference instead of case content.",
                field,
            )
        return None

    def _build_entry_values(self, summary: ShiftSummary, category, reference_type, reference_value,
                            peer_status_observed, status_observed_at, carry_forward, next_step, note,
                            exclude_entry_id: Optional[str] = None):
        if not isinstance(category, str) or category not in CATEGORY_REFERENCE_TYPES:
            return None, _err(
                "INVALID_CATEGORY",
                "category must be one of referral, appointment, callback, message or general.",
                "category",
            )
        if not isinstance(carry_forward, bool):
            return None, _err("INVALID_ARGUMENT", "carry_forward must be a boolean.", "carry_forward")
        if next_step is None:
            next_step = ""
        if note is None:
            note = ""

        if category == "general":
            for name, value in (
                ("reference_type", reference_type),
                ("reference_value", reference_value),
                ("peer_status_observed", peer_status_observed),
                ("status_observed_at", status_observed_at),
            ):
                if value is not None:
                    return None, _err(
                        "REFERENCE_NOT_ALLOWED",
                        f"A general entry must not carry {name}; omit it.",
                        name,
                    )
            ref_type = None
            ref_value = None
            status = None
            observed_iso = None
        else:
            allowed_types = CATEGORY_REFERENCE_TYPES[category]
            if not isinstance(reference_type, str) or reference_type not in allowed_types:
                return None, _err(
                    "INVALID_REFERENCE_TYPE",
                    f"{category} entries accept reference_type from: {', '.join(allowed_types)}.",
                    "reference_type",
                )
            if not isinstance(reference_value, str) or reference_value == "":
                return None, _err(
                    "REFERENCE_VALUE_REQUIRED",
                    f"A non-empty reference_value issued by the owning member is required for a {category} entry.",
                    "reference_value",
                )
            statuses = CATEGORY_STATUSES[category]
            if not isinstance(peer_status_observed, str) or peer_status_observed not in statuses:
                return None, _err(
                    "INVALID_OBSERVED_STATUS",
                    f"{category} entries accept peer_status_observed from: {', '.join(statuses)}.",
                    "peer_status_observed",
                )
            if not isinstance(status_observed_at, str):
                return None, _err(
                    "STATUS_OBSERVED_AT_REQUIRED",
                    f"A {category} entry requires status_observed_at, the instant the status was read.",
                    "status_observed_at",
                )
            try:
                observed = _parse_instant(status_observed_at)
            except Exception:  # noqa: BLE001
                return None, _err(
                    "INVALID_TIMESTAMP",
                    "status_observed_at is not a valid ISO-8601 instant.",
                    "status_observed_at",
                )
            if observed.tzinfo is None:
                observed = observed.replace(tzinfo=timezone.utc)
            observed = observed.astimezone(timezone.utc)
            if observed > self._now():
                return None, _err(
                    "FUTURE_OBSERVATION",
                    "status_observed_at must not be later than the current instant.",
                    "status_observed_at",
                )
            shift_start = _parse_instant(summary.shift_start_local)
            if observed < shift_start - timedelta(hours=OBSERVATION_STALENESS_HOURS):
                return None, _err(
                    "STALE_OBSERVATION",
                    "status_observed_at is earlier than 24 hours before the shift start; "
                    "re-read the status from the owning member before handing it over.",
                    "status_observed_at",
                )
            ref_type = reference_type
            ref_value = reference_value
            status = peer_status_observed
            observed_iso = _fmt_utc(observed)

        step_error = self._check_text("next_step", next_step, 300)
        if step_error:
            return None, step_error
        note_error = self._check_text("note", note, 500)
        if note_error:
            return None, note_error

        if ref_value is not None:
            for other in self._entries_of(summary.shift_summary_id):
                if other.state != "active":
                    continue
                if exclude_entry_id is not None and other.entry_id == exclude_entry_id:
                    continue
                if other.reference_value == ref_value:
                    return None, _err(
                        "DUPLICATE_ACTIVE_REFERENCE",
                        f"An active entry in this summary already cites that reference "
                        f"(entry_id {other.entry_id}); correct that entry instead of appending a second line.",
                        "reference_value",
                    )

        return {
            "category": category,
            "reference_type": ref_type,
            "reference_value": ref_value,
            "peer_status_observed": status,
            "status_observed_at": observed_iso,
            "carry_forward": carry_forward,
            "next_step": next_step,
            "note": note,
        }, None

    # -------------------------------------------------------------- tools below

    def _as_of_instant(self, as_of_local):
        if as_of_local is None:
            return self._now(), None
        if not isinstance(as_of_local, str):
            return None, _err("INVALID_TIMESTAMP", "as_of_local is not a valid ISO-8601 instant.", "as_of_local")
        try:
            instant = _parse_instant(as_of_local)
        except Exception:  # noqa: BLE001
            return None, _err("INVALID_TIMESTAMP", "as_of_local is not a valid ISO-8601 instant.", "as_of_local")
        if instant.tzinfo is None:
            instant = _local_to_utc(instant)
        return instant.astimezone(timezone.utc), None

    def _slot_of_summary(self, summary: ShiftSummary):
        return _parse_local_date(summary.shift_date), summary.shift_code

    @tool
    def get_reference_data(self) -> dict:
        """Read every closed catalogue and static setting ShiftLog validates against.

        Returns the shift catalogue with local wall-clock boundaries, the entry categories
        with their accepted reference types and observation labels, the correction and clear
        reason codes, the Europe/London time zone, the current instant in UTC and local time,
        the advice-line hours, the publication-deadline rule, the 24-hour observation
        staleness window, the opening window and the content guard. It never returns caller
        or case data.
        """
        now = self._now()
        return {
            "time_zone": TIME_ZONE,
            "current_time_utc": _fmt_utc(now),
            "current_time_local": _fmt_local(now),
            "advice_line_hours": {"open_local": "09:00", "close_local": "17:00"},
            "publication_deadline_rule": (
                "Publishing after shift_end_local is recorded as publication_late with "
                "minutes_late, never refused."
            ),
            "observation_staleness_hours": OBSERVATION_STALENESS_HOURS,
            "opening_window_days_back": OPENING_WINDOW_DAYS_BACK,
            "shifts": [
                {"shift_code": code, "start_local": bounds[0], "end_local": bounds[1]}
                for code, bounds in SHIFT_CATALOGUE.items()
            ],
            "entry_categories": {
                category: {
                    "reference_types": list(CATEGORY_REFERENCE_TYPES[category]),
                    "observation_statuses": list(CATEGORY_STATUSES[category]),
                }
                for category in CATEGORY_REFERENCE_TYPES
            },
            "correction_reason_codes": list(CORRECTION_REASON_CODES),
            "entry_clear_reason_codes": list(ENTRY_CLEAR_REASON_CODES),
            "summary_clear_reason_codes": list(SUMMARY_CLEAR_REASON_CODES),
            "content_guard": (
                "overview_text, next_shift_actions, next_step and note must not contain an "
                "email-like address, a run of six or more consecutive digits, or a UK "
                "phone-shaped group of digits; cite an opaque reference instead."
            ),
        }

    @tool
    def list_shift_summaries(self, from_local_date: Optional[str] = None, to_local_date: Optional[str] = None,
                             shift_code: Optional[ShiftCode] = None, state: Optional[SummaryState] = None,
                             lead_staff_id: Optional[str] = None, page: Optional[int] = None,
                             page_size: Optional[int] = None) -> dict:
        """List shift summaries by local date range, shift, state and owning lead.

        Args:
            from_local_date: Earliest local shift date, YYYY-MM-DD; defaults to the current local date.
            to_local_date: Latest local shift date, YYYY-MM-DD; defaults to the current local date.
            shift_code: Restrict to MORNING or AFTERNOON.
            state: Restrict to draft, published or cleared; omitted lists draft and published only.
            lead_staff_id: Restrict to summaries owned by this staff id.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1-50; defaults to 20.

        Returns:
            An object with items (summary headers plus active, carry-forward and cleared entry
            counts), page, page_size and total. Use shift_summary_id with the read and write tools.
        """
        if shift_code is not None and shift_code not in SHIFT_CATALOGUE:
            return _err("INVALID_SHIFT_CODE", "shift_code must be MORNING or AFTERNOON.", "shift_code")
        if state is not None and state not in ("draft", "published", "cleared"):
            return _err("INVALID_STATE", "state must be draft, published or cleared.", "state")
        pagination, error = self._check_page(1 if page is None else page, 20 if page_size is None else page_size, 50)
        if error:
            return error
        page_no, size = pagination
        today = self._local_today()
        try:
            start = _parse_local_date(from_local_date) if from_local_date is not None else today
            end = _parse_local_date(to_local_date) if to_local_date is not None else today
        except Exception:  # noqa: BLE001
            return _err("INVALID_DATE", "Dates must be real calendar dates in YYYY-MM-DD form.", "from_local_date")
        if start > end:
            return _err("INVALID_DATE_RANGE", "from_local_date must not be later than to_local_date.", "from_local_date")

        rows = []
        for summary in self.config.shift_summaries.values():
            slot_date, code = self._slot_of_summary(summary)
            if slot_date < start or slot_date > end:
                continue
            if shift_code is not None and summary.shift_code != shift_code:
                continue
            if state is None:
                if summary.state == "cleared":
                    continue
            elif summary.state != state:
                continue
            if lead_staff_id is not None and summary.lead_staff_id != lead_staff_id:
                continue
            rows.append(summary)

        rows.sort(key=lambda s: (-_parse_local_date(s.shift_date).toordinal(),
                                 0 if s.shift_code == "MORNING" else 1))
        total = len(rows)
        offset = (page_no - 1) * size
        return {
            "items": [self._summary_header(s) for s in rows[offset:offset + size]],
            "page": page_no,
            "page_size": size,
            "total": total,
        }

    @tool
    def get_shift_summary(self, shift_summary_id: str, include_cleared: Optional[bool] = None) -> dict:
        """Read one shift summary in full, including every entry and correction history.

        Args:
            shift_summary_id: Identifier from open_shift_summary or list_shift_summaries.
            include_cleared: When true, a cleared summary is returned instead of refused; defaults to false.

        Returns:
            The summary header, publication, acknowledgement and clear metadata, and all entries
            (active first, carry-forward first) with their corrections and clear/restore records.
        """
        summary = self._summary(shift_summary_id)
        if summary is None:
            return _err("SUMMARY_NOT_FOUND", "No summary exists with that shift_summary_id.", "shift_summary_id")
        if summary.state == "cleared" and include_cleared is not True:
            return _err(
                "SUMMARY_CLEARED",
                "This summary was cleared and is retained for audit only; repeat with include_cleared=true to read it.",
                "include_cleared",
            )
        return self._summary_detail(summary)

    @tool
    def read_current_handover(self, as_of_local: Optional[DateTimeStr] = None) -> dict:
        """Read the handover in force at a local instant, with references and a gap indicator.

        Args:
            as_of_local: Local instant to read as of, e.g. 2026-07-20T17:05:00+01:00; interpreted in
                Europe/London when no offset is given. Defaults to the current instant.

        Returns:
            as_of_local, the latest published uncleared summary with its active entries
            (carry-forward first), references_to_follow for CaseLink, AppointmentDesk and ContactHub,
            and gap.has_gap with gap.missing_slots naming any finished shift without a handover.
        """
        instant, error = self._as_of_instant(as_of_local)
        if error:
            return error

        published = [s for s in self.config.shift_summaries.values() if s.state == "published"]
        published.sort(key=lambda s: (_parse_instant(s.shift_start_local), s.shift_summary_id))
        chosen = None
        for summary in published:
            if _parse_instant(summary.shift_start_local) <= instant:
                chosen = summary

        window_start = _to_local(instant).date() - timedelta(days=OPENING_WINDOW_DAYS_BACK)
        by_slot = {}
        for summary in self.config.shift_summaries.values():
            slot_date, code = self._slot_of_summary(summary)
            by_slot.setdefault((slot_date, code), []).append(summary)

        chosen_start = _parse_instant(chosen.shift_start_local) if chosen is not None else None
        missing = []
        day = window_start
        end_date = _to_local(instant).date()
        while day <= end_date:
            for code in ("MORNING", "AFTERNOON"):
                slot_end = _slot_end_utc(day, code)
                slot_start = _slot_start_utc(day, code)
                if slot_end > instant:
                    continue
                if chosen_start is not None and slot_start <= chosen_start:
                    continue
                rows = by_slot.get((day, code), [])
                live = [s for s in rows if s.state == "published"]
                if live:
                    continue
                cleared = [s for s in rows if s.state == "cleared"]
                missing.append({
                    "shift_date": day.isoformat(),
                    "shift_code": code,
                    "shift_start_local": _fmt_local(slot_start),
                    "shift_end_local": _fmt_local(slot_end),
                    "reason": "cleared" if cleared else "no_summary",
                    "cleared_shift_summary_id": cleared[0].shift_summary_id if cleared else None,
                })
            day += timedelta(days=1)
        missing.sort(key=lambda m: (m["shift_start_local"], m["shift_code"]))

        result = {
            "as_of_local": _fmt_local(instant),
            "summary": None,
            "references_to_follow": [],
            "gap": {"has_gap": bool(missing), "missing_slots": missing},
        }
        if chosen is not None:
            entries = [e for e in self._ordered_entries(chosen.shift_summary_id) if e.state == "active"]
            result["summary"] = {
                "shift_summary_id": chosen.shift_summary_id,
                "shift_date": chosen.shift_date,
                "shift_code": chosen.shift_code,
                "state": chosen.state,
                "revision": chosen.revision,
                "lead_name": chosen.lead_name,
                "published_at": chosen.published_at,
                "publication_late": chosen.publication_late,
                "minutes_late": chosen.minutes_late,
                "acknowledged_at": chosen.acknowledged_at,
                "acknowledged_by": chosen.acknowledged_by,
                "overview_text": chosen.overview_text,
                "next_shift_actions": chosen.next_shift_actions,
                "entries": [
                    {
                        "entry_id": e.entry_id,
                        "category": e.category,
                        "reference_type": e.reference_type,
                        "reference_value": e.reference_value,
                        "peer_status_observed": e.peer_status_observed,
                        "status_observed_at": e.status_observed_at,
                        "carry_forward": e.carry_forward,
                        "next_step": e.next_step,
                        "note": e.note,
                    }
                    for e in entries
                ],
            }
            result["references_to_follow"] = [
                {
                    "entry_id": e.entry_id,
                    "category": e.category,
                    "reference_type": e.reference_type,
                    "reference_value": e.reference_value,
                    "carry_forward": e.carry_forward,
                }
                for e in entries
                if e.reference_value is not None
            ]
        return result

    @tool
    def open_shift_summary(self, shift_date: str, shift_code: ShiftCode,
                           overview_text: Optional[str] = None) -> dict:
        """Open the draft handover summary for one shift slot.

        Args:
            shift_date: Local Europe/London shift date, YYYY-MM-DD; between 13 days before the current
                local date and the current local date inclusive, and the shift must have started.
            shift_code: MORNING (09:00-13:00 local) or AFTERNOON (13:00-17:00 local).
            overview_text: Short SBAR-style narrative, at most 2000 characters; defaults to empty.
                Cite opaque references, never caller names, numbers or case content.

        Returns:
            The created draft summary in the get_shift_summary shape with an empty entries list, or a
            refusal naming the existing shift_summary_id when the slot is already occupied.
        """
        if shift_code not in SHIFT_CATALOGUE:
            return _err("INVALID_SHIFT_CODE", "shift_code must be MORNING or AFTERNOON.", "shift_code")
        try:
            slot_date = _parse_local_date(shift_date) if isinstance(shift_date, str) else None
        except Exception:  # noqa: BLE001
            slot_date = None
        if slot_date is None:
            return _err("INVALID_DATE", "shift_date must be a real calendar date in YYYY-MM-DD form.", "shift_date")
        if overview_text is None:
            overview_text = ""
        text_error = self._check_text("overview_text", overview_text, 2000)
        if text_error:
            return text_error

        now = self._now()
        today = self._local_today()
        if slot_date > today:
            return _err("SHIFT_NOT_STARTED", "shift_date is later than the current local date.", "shift_date")
        if slot_date < today - timedelta(days=OPENING_WINDOW_DAYS_BACK):
            return _err(
                "OUTSIDE_OPENING_WINDOW",
                f"shift_date is more than {OPENING_WINDOW_DAYS_BACK} days before the current local date.",
                "shift_date",
            )
        if _slot_start_utc(slot_date, shift_code) > now:
            return _err(
                "SHIFT_NOT_STARTED",
                f"The {shift_date} {shift_code} shift starts later than the current instant.",
                "shift_code",
            )
        for existing in self.config.shift_summaries.values():
            if existing.shift_date == shift_date and existing.shift_code == shift_code \
                    and existing.state in ("draft", "published"):
                return _err(
                    "SHIFT_SUMMARY_EXISTS",
                    f"A {existing.state} summary already exists for {shift_date} {shift_code} "
                    f"(shift_summary_id {existing.shift_summary_id}); clear it first to re-use the slot.",
                    "shift_code",
                )

        summary_id = self._allocate("shift_seq", "SS", self.config.shift_summaries)
        stamp = _fmt_utc(now)
        summary = ShiftSummary(
            shift_summary_id=summary_id,
            shift_date=shift_date,
            shift_code=shift_code,
            shift_start_local=_fmt_local(_slot_start_utc(slot_date, shift_code)),
            shift_end_local=_fmt_local(_slot_end_utc(slot_date, shift_code)),
            state="draft",
            revision=0,
            lead_staff_id=LEAD_STAFF_ID,
            lead_name=LEAD_NAME,
            overview_text=overview_text,
            next_shift_actions="",
            created_at=stamp,
            created_by=LEAD_STAFF_ID,
            updated_at=stamp,
        )
        self.config.shift_summaries[summary_id] = summary
        self._record_event(summary_id, None, "summary_opened")
        return self._summary_detail(summary)

    @tool
    def update_shift_summary(self, shift_summary_id: str, expected_revision: int,
                             overview_text: Optional[str] = None,
                             next_shift_actions: Optional[str] = None) -> dict:
        """Edit the handover narrative of a draft summary before publication.

        Args:
            shift_summary_id: Draft summary from open_shift_summary or list_shift_summaries.
            expected_revision: Revision the lead last read; the update is refused when it no longer matches.
            overview_text: Replacement overview narrative, at most 2000 characters; omit to leave unchanged.
            next_shift_actions: Replacement next-shift actions, at most 1000 characters; omit to leave unchanged.

        Returns:
            shift_summary_id, state, revision, overview_text, next_shift_actions and updated_at after the change.
        """
        summary = self._summary(shift_summary_id)
        if summary is None:
            return _err("SUMMARY_NOT_FOUND", "No summary exists with that shift_summary_id.", "shift_summary_id")
        if summary.state == "cleared":
            return _err("SUMMARY_CLEARED", "This summary is cleared and read-only.", "shift_summary_id")
        if summary.state == "published":
            return _err(
                "SUMMARY_NOT_EDITABLE",
                "This summary is published; use amend_shift_summary to correct published text.",
                "shift_summary_id",
            )
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int):
            return _err("INVALID_ARGUMENT", "expected_revision must be an integer.", "expected_revision")
        if expected_revision != summary.revision:
            return _err(
                "STALE_REVISION",
                f"expected_revision {expected_revision} does not match the current revision "
                f"{summary.revision}; re-read the summary.",
                "expected_revision",
            )
        if overview_text is None and next_shift_actions is None:
            return _err("NO_FIELDS", "Supply overview_text and/or next_shift_actions.", "overview_text")
        prior: ValueMap = {}
        new: ValueMap = {}
        if overview_text is not None:
            text_error = self._check_text("overview_text", overview_text, 2000)
            if text_error:
                return text_error
            prior["overview_text"] = summary.overview_text
            new["overview_text"] = overview_text
            summary.overview_text = overview_text
        if next_shift_actions is not None:
            text_error = self._check_text("next_shift_actions", next_shift_actions, 1000)
            if text_error:
                return text_error
            prior["next_shift_actions"] = summary.next_shift_actions
            new["next_shift_actions"] = next_shift_actions
            summary.next_shift_actions = next_shift_actions

        self._touch(summary)
        self._record_event(
            summary.shift_summary_id, None, "summary_updated",
            changed_fields=list(new.keys()), prior=prior, new=new,
        )
        return {
            "shift_summary_id": summary.shift_summary_id,
            "state": summary.state,
            "revision": summary.revision,
            "overview_text": summary.overview_text,
            "next_shift_actions": summary.next_shift_actions,
            "updated_at": summary.updated_at,
        }

    @tool
    def add_handover_entry(self, shift_summary_id: str, category: Category,
                           reference_type: Optional[ReferenceType] = None,
                           reference_value: Optional[str] = None,
                           peer_status_observed: Optional[ObservedStatus] = None,
                           status_observed_at: Optional[DateTimeStr] = None,
                           carry_forward: Optional[bool] = None,
                           next_step: Optional[str] = None,
                           note: Optional[str] = None) -> dict:
        """Append one status line by reference to a draft or published summary.

        Args:
            shift_summary_id: Draft or published summary to append to.
            category: referral, appointment, callback, message or general.
            reference_type: REFERRAL/PERSON/HOUSEHOLD for referral; APPOINTMENT/REFERRAL for appointment;
                CALLBACK/PERSON for callback; MESSAGE/PERSON for message; absent for general.
            reference_value: Opaque reference string exactly as issued by the owning member; absent for general.
            peer_status_observed: Observation label legal for the category; absent for general.
            status_observed_at: Instant the status was read, ISO-8601 with offset; not later than now and not
                earlier than 24 hours before the shift start; absent for general.
            carry_forward: True when the next shift must pick the item up; defaults to false.
            next_step: Short action for the incoming shift, at most 300 characters.
            note: Short status narrative, at most 500 characters.

        Returns:
            The created entry with its entry_id, revision 1, added_after_publication flag and the new
            summary_revision, or a refusal naming the rule that refused.
        """
        summary = self._summary(shift_summary_id)
        if summary is None:
            return _err("SUMMARY_NOT_FOUND", "No summary exists with that shift_summary_id.", "shift_summary_id")
        if summary.state == "cleared":
            return _err("SUMMARY_CLEARED", "This summary is cleared and read-only.", "shift_summary_id")

        values, error = self._build_entry_values(
            summary, category, reference_type, reference_value, peer_status_observed,
            status_observed_at, False if carry_forward is None else carry_forward, next_step, note,
        )
        if error:
            return error

        entry_id = self._allocate("entry_seq", "HE", self.config.handover_entries)
        stamp = _fmt_utc(self._now())
        entry = HandoverEntry(
            entry_id=entry_id,
            shift_summary_id=summary.shift_summary_id,
            created_by=LEAD_STAFF_ID,
            created_at=stamp,
            updated_at=stamp,
            added_after_publication=(summary.state == "published"),
            **values,
        )
        self.config.handover_entries[entry_id] = entry
        self._touch(summary)
        self._record_event(
            summary.shift_summary_id, entry_id, "entry_added",
            changed_fields=list(values.keys()), new=dict(values),
        )
        result = self._entry_detail(entry)
        result["summary_revision"] = summary.revision
        return result

    @tool
    def update_handover_entry(self, entry_id: str,
                              category: Optional[Category] = None,
                              reference_type: Optional[ReferenceType] = None,
                              reference_value: Optional[str] = None,
                              peer_status_observed: Optional[ObservedStatus] = None,
                              status_observed_at: Optional[DateTimeStr] = None,
                              carry_forward: Optional[bool] = None,
                              next_step: Optional[str] = None,
                              note: Optional[str] = None) -> dict:
        """Amend an active entry while its summary is still a draft.

        Args:
            entry_id: Draft entry from add_handover_entry or get_shift_summary.
            category: Replacement category; omit to keep the current one.
            reference_type: Replacement reference type legal for the resulting category.
            reference_value: Replacement opaque reference, stored verbatim.
            peer_status_observed: Replacement observation label legal for the resulting category.
            status_observed_at: Replacement instant the status was read; must satisfy the 24-hour window.
            carry_forward: Replacement carry-forward flag.
            next_step: Replacement next step, at most 300 characters.
            note: Replacement note, at most 500 characters.

        Returns:
            The updated entry with its new revision, updated_at, corrections and summary_revision.
        """
        entry = self._entry(entry_id)
        if entry is None:
            return _err("ENTRY_NOT_FOUND", "No entry exists with that entry_id.", "entry_id")
        summary = self._summary(entry.shift_summary_id)
        if summary is None:
            return _err("SUMMARY_NOT_FOUND", "The owning summary no longer exists.", "entry_id")
        if summary.state == "cleared":
            return _err("SUMMARY_CLEARED", "The owning summary is cleared and read-only.", "entry_id")
        if summary.state == "published":
            return _err(
                "ENTRY_NOT_EDITABLE",
                "This summary is published; correct the entry with correct_handover_entry instead.",
                "entry_id",
            )
        if entry.state != "active":
            return _err("ENTRY_CLEARED", "This entry is cleared; restore it first.", "entry_id")

        supplied = {
            "category": category,
            "reference_type": reference_type,
            "reference_value": reference_value,
            "peer_status_observed": peer_status_observed,
            "status_observed_at": status_observed_at,
            "carry_forward": carry_forward,
            "next_step": next_step,
            "note": note,
        }
        if all(value is None for value in supplied.values()):
            return _err("NO_FIELDS", "Supply at least one field to change.", "entry_id")

        merged = {
            "category": entry.category,
            "reference_type": entry.reference_type,
            "reference_value": entry.reference_value,
            "peer_status_observed": entry.peer_status_observed,
            "status_observed_at": entry.status_observed_at,
            "carry_forward": entry.carry_forward,
            "next_step": entry.next_step,
            "note": entry.note,
        }
        for name, value in supplied.items():
            if value is not None:
                merged[name] = value
        if merged["category"] == "general":
            for name in ("reference_type", "reference_value", "peer_status_observed", "status_observed_at"):
                if supplied[name] is None:
                    merged[name] = None

        values, error = self._build_entry_values(
            summary, merged["category"], merged["reference_type"], merged["reference_value"],
            merged["peer_status_observed"], merged["status_observed_at"], merged["carry_forward"],
            merged["next_step"], merged["note"], exclude_entry_id=entry.entry_id,
        )
        if error:
            return error

        changed = [name for name in values if getattr(entry, name) != values[name]]
        if not changed:
            return _err("NO_CHANGE", "The supplied values match the current entry.", "entry_id")
        prior = {name: getattr(entry, name) for name in changed}
        for name in changed:
            setattr(entry, name, values[name])
        entry.revision += 1
        entry.updated_at = _fmt_utc(self._now())
        self._touch(summary)
        self._record_event(
            summary.shift_summary_id, entry.entry_id, "entry_updated",
            changed_fields=changed, prior=prior, new={name: values[name] for name in changed},
        )
        result = self._entry_detail(entry)
        result["summary_revision"] = summary.revision
        return result

    @tool
    def discard_handover_entry(self, entry_id: str) -> dict:
        """Hard-delete an unsent draft entry, leaving only its audit event.

        Args:
            entry_id: Draft entry from add_handover_entry or get_shift_summary.

        Returns:
            entry_id, shift_summary_id, discarded, summary_revision and discarded_at.
        """
        entry = self._entry(entry_id)
        if entry is None:
            return _err("ENTRY_NOT_FOUND", "No entry exists with that entry_id.", "entry_id")
        summary = self._summary(entry.shift_summary_id)
        if summary is None:
            return _err("SUMMARY_NOT_FOUND", "The owning summary no longer exists.", "entry_id")
        if summary.state == "cleared":
            return _err("SUMMARY_CLEARED", "The owning summary is cleared and read-only.", "entry_id")
        if summary.state == "published":
            return _err(
                "ENTRY_NOT_DISCARDABLE",
                "The summary is published; use clear_handover_entry so the observed status stays readable.",
                "entry_id",
            )
        if entry.state != "active":
            return _err("ENTRY_CLEARED", "This entry is already cleared and cannot be discarded.", "entry_id")

        snapshot: ValueMap = {
            "category": entry.category,
            "reference_type": entry.reference_type,
            "reference_value": entry.reference_value,
            "peer_status_observed": entry.peer_status_observed,
            "status_observed_at": entry.status_observed_at,
            "carry_forward": entry.carry_forward,
            "next_step": entry.next_step,
            "note": entry.note,
            "state": entry.state,
            "revision": entry.revision,
            "added_after_publication": entry.added_after_publication,
            "created_by": entry.created_by,
            "created_at": entry.created_at,
            "updated_at": entry.updated_at,
            "corrections_count": len(entry.corrections),
        }
        del self.config.handover_entries[entry_id]
        self._touch(summary)
        self._record_event(
            summary.shift_summary_id, entry_id, "entry_discarded",
            changed_fields=["discarded"], prior=snapshot,
        )
        return {
            "entry_id": entry_id,
            "shift_summary_id": summary.shift_summary_id,
            "discarded": True,
            "summary_revision": summary.revision,
            "discarded_at": summary.updated_at,
        }

    @tool
    def publish_shift_summary(self, shift_summary_id: str, expected_revision: int) -> dict:
        """Publish a draft handover so read_current_handover returns it to the incoming shift.

        Args:
            shift_summary_id: Draft summary from open_shift_summary or list_shift_summaries.
            expected_revision: Revision the lead last read; publication is refused when it no longer matches.

        Returns:
            shift_summary_id, state, revision, published_at, published_by, shift_end_local,
            publication_late, minutes_late and the active and carry-forward entry counts.
        """
        summary = self._summary(shift_summary_id)
        if summary is None:
            return _err("SUMMARY_NOT_FOUND", "No summary exists with that shift_summary_id.", "shift_summary_id")
        if summary.state == "cleared":
            return _err("SUMMARY_CLEARED", "This summary is cleared and cannot be published.", "shift_summary_id")
        if summary.state == "published":
            return _err("SUMMARY_ALREADY_PUBLISHED", "This summary is already published.", "shift_summary_id")
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int):
            return _err("INVALID_ARGUMENT", "expected_revision must be an integer.", "expected_revision")
        if expected_revision != summary.revision:
            return _err(
                "STALE_REVISION",
                f"expected_revision {expected_revision} does not match the current revision "
                f"{summary.revision}; re-read the summary.",
                "expected_revision",
            )
        now = self._now()
        if _parse_instant(summary.shift_start_local) > now:
            return _err("SHIFT_NOT_STARTED", "The shift has not started yet.", "shift_summary_id")
        active = [e for e in self._entries_of(summary.shift_summary_id) if e.state == "active"]
        if not active and summary.overview_text.strip() == "":
            return _err(
                "EMPTY_HANDOVER",
                "Add at least one active entry or a non-empty overview_text before publishing.",
                "overview_text",
            )

        shift_end = _parse_instant(summary.shift_end_local)
        late = now > shift_end
        minutes_late = int((now - shift_end).total_seconds() // 60) if late else 0
        summary.state = "published"
        summary.published_at = _fmt_utc(now)
        summary.published_by = LEAD_STAFF_ID
        summary.publication_late = late
        summary.minutes_late = minutes_late
        self._touch(summary)
        self._record_event(
            summary.shift_summary_id, None, "summary_published",
            changed_fields=["state", "published_at", "publication_late", "minutes_late"],
            prior={"state": "draft", "published_at": None},
            new={"state": "published", "published_at": summary.published_at,
                 "publication_late": late, "minutes_late": minutes_late},
        )
        return {
            "shift_summary_id": summary.shift_summary_id,
            "state": summary.state,
            "revision": summary.revision,
            "published_at": summary.published_at,
            "published_by": summary.published_by,
            "shift_end_local": summary.shift_end_local,
            "publication_late": summary.publication_late,
            "minutes_late": summary.minutes_late,
            "active_entries": len(active),
            "carry_forward_entries": len([e for e in active if e.carry_forward]),
        }

    @tool
    def amend_shift_summary(self, shift_summary_id: str, reason_code: CorrectionReason, reason_note: str,
                            overview_text: Optional[str] = None,
                            next_shift_actions: Optional[str] = None) -> dict:
        """Correct the published handover narrative as a new revision, retaining prior values.

        Args:
            shift_summary_id: Published summary from publish_shift_summary or list_shift_summaries.
            reason_code: WRONG_REFERENCE, WRONG_CATEGORY, WRONG_STATUS, WRONG_TIME, WRONG_NOTE or OTHER.
            reason_note: Short mandatory explanation, at most 500 characters.
            overview_text: Corrected overview narrative, at most 2000 characters; omit to leave unchanged.
            next_shift_actions: Corrected next-shift actions, at most 1000 characters; omit to leave unchanged.

        Returns:
            shift_summary_id, state, revision, the current texts, updated_at and the full corrections list.
        """
        summary = self._summary(shift_summary_id)
        if summary is None:
            return _err("SUMMARY_NOT_FOUND", "No summary exists with that shift_summary_id.", "shift_summary_id")
        if summary.state == "cleared":
            return _err("SUMMARY_CLEARED", "This summary is cleared and read-only.", "shift_summary_id")
        if summary.state == "draft":
            return _err(
                "SUMMARY_NOT_PUBLISHED",
                "This summary is still a draft; use update_shift_summary instead.",
                "shift_summary_id",
            )
        if reason_code not in CORRECTION_REASON_CODES:
            return _err(
                "INVALID_REASON_CODE",
                f"reason_code must be one of: {', '.join(CORRECTION_REASON_CODES)}.",
                "reason_code",
            )
        if not isinstance(reason_note, str) or reason_note.strip() == "":
            return _err(
                "REASON_NOTE_REQUIRED",
                "A reason_note is required to amend a published summary.",
                "reason_note",
            )
        if len(reason_note) > 500:
            return _err("TEXT_TOO_LONG", "reason_note must be at most 500 characters.", "reason_note")
        if overview_text is None and next_shift_actions is None:
            return _err("NO_FIELDS", "Supply overview_text and/or next_shift_actions.", "overview_text")

        prior: ValueMap = {}
        new: ValueMap = {}
        if overview_text is not None:
            text_error = self._check_text("overview_text", overview_text, 2000)
            if text_error:
                return text_error
            prior["overview_text"] = summary.overview_text
            new["overview_text"] = overview_text
        if next_shift_actions is not None:
            text_error = self._check_text("next_shift_actions", next_shift_actions, 1000)
            if text_error:
                return text_error
            prior["next_shift_actions"] = summary.next_shift_actions
            new["next_shift_actions"] = next_shift_actions

        summary.overview_text = overview_text if overview_text is not None else summary.overview_text
        if next_shift_actions is not None:
            summary.next_shift_actions = next_shift_actions
        summary.corrections.append(CorrectionRecord(
            corrected_at=_fmt_utc(self._now()),
            corrected_by=LEAD_STAFF_ID,
            reason_code=reason_code,
            reason_note=reason_note,
            changed_fields=list(new.keys()),
            prior_values=prior,
            new_values=new,
        ))
        self._touch(summary)
        self._record_event(
            summary.shift_summary_id, None, "summary_amended",
            reason_code=reason_code, reason_note=reason_note,
            changed_fields=list(new.keys()), prior=prior, new=new,
        )
        return {
            "shift_summary_id": summary.shift_summary_id,
            "state": summary.state,
            "revision": summary.revision,
            "overview_text": summary.overview_text,
            "next_shift_actions": summary.next_shift_actions,
            "updated_at": summary.updated_at,
            "corrections": [c.model_dump() for c in summary.corrections],
        }

    @tool
    def correct_handover_entry(self, entry_id: str, reason_code: CorrectionReason, reason_note: str,
                               category: Optional[Category] = None,
                               reference_type: Optional[ReferenceType] = None,
                               reference_value: Optional[str] = None,
                               peer_status_observed: Optional[ObservedStatus] = None,
                               status_observed_at: Optional[DateTimeStr] = None,
                               carry_forward: Optional[bool] = None,
                               next_step: Optional[str] = None,
                               note: Optional[str] = None) -> dict:
        """Correct an active entry after publication, keeping the wrong values in the history.

        Args:
            entry_id: Active entry from get_shift_summary or read_current_handover.
            reason_code: WRONG_REFERENCE, WRONG_CATEGORY, WRONG_STATUS, WRONG_TIME, WRONG_NOTE or OTHER.
            reason_note: Short mandatory explanation, at most 500 characters; say so when the next shift
                already read the old value.
            category: Replacement category.
            reference_type: Replacement reference type legal for the resulting category.
            reference_value: Replacement opaque reference exactly as issued by the owning member.
            peer_status_observed: Replacement observation label legal for the resulting category.
            status_observed_at: Replacement instant the status was read; must satisfy the 24-hour window.
            carry_forward: Replacement carry-forward flag.
            next_step: Replacement next step, at most 300 characters.
            note: Replacement note, at most 500 characters.

        Returns:
            The corrected entry with its new revision, summary_revision and the corrections history that
            retains the prior reference and status.
        """
        entry = self._entry(entry_id)
        if entry is None:
            return _err("ENTRY_NOT_FOUND", "No entry exists with that entry_id.", "entry_id")
        summary = self._summary(entry.shift_summary_id)
        if summary is None:
            return _err("SUMMARY_NOT_FOUND", "The owning summary no longer exists.", "entry_id")
        if summary.state == "cleared":
            return _err("SUMMARY_CLEARED", "The owning summary is cleared and read-only.", "entry_id")
        if entry.state != "active":
            return _err("ENTRY_CLEARED", "This entry is cleared; restore it first.", "entry_id")
        if reason_code not in CORRECTION_REASON_CODES:
            return _err(
                "INVALID_REASON_CODE",
                f"reason_code must be one of: {', '.join(CORRECTION_REASON_CODES)}.",
                "reason_code",
            )
        if not isinstance(reason_note, str) or reason_note.strip() == "":
            return _err(
                "REASON_NOTE_REQUIRED",
                "A reason_note is required to correct a handover entry.",
                "reason_note",
            )
        if len(reason_note) > 500:
            return _err("TEXT_TOO_LONG", "reason_note must be at most 500 characters.", "reason_note")

        supplied = {
            "category": category,
            "reference_type": reference_type,
            "reference_value": reference_value,
            "peer_status_observed": peer_status_observed,
            "status_observed_at": status_observed_at,
            "carry_forward": carry_forward,
            "next_step": next_step,
            "note": note,
        }
        if all(value is None for value in supplied.values()):
            return _err("NO_FIELDS", "Supply at least one field to change.", "entry_id")

        merged = {
            "category": entry.category,
            "reference_type": entry.reference_type,
            "reference_value": entry.reference_value,
            "peer_status_observed": entry.peer_status_observed,
            "status_observed_at": entry.status_observed_at,
            "carry_forward": entry.carry_forward,
            "next_step": entry.next_step,
            "note": entry.note,
        }
        for name, value in supplied.items():
            if value is not None:
                merged[name] = value
        if category == "general":
            for name in ("reference_type", "reference_value", "peer_status_observed", "status_observed_at"):
                if supplied[name] is None:
                    merged[name] = None

        values, error = self._build_entry_values(
            summary, merged["category"], merged["reference_type"], merged["reference_value"],
            merged["peer_status_observed"], merged["status_observed_at"], merged["carry_forward"],
            merged["next_step"], merged["note"], exclude_entry_id=entry.entry_id,
        )
        if error:
            return error

        changed = [name for name in values if getattr(entry, name) != values[name]]
        if not changed:
            return _err("NO_CHANGE", "The supplied values match the current entry.", "entry_id")
        prior = {name: getattr(entry, name) for name in changed}
        new = {name: values[name] for name in changed}
        for name in changed:
            setattr(entry, name, values[name])
        entry.revision += 1
        entry.updated_at = _fmt_utc(self._now())
        entry.corrections.append(CorrectionRecord(
            corrected_at=entry.updated_at,
            corrected_by=LEAD_STAFF_ID,
            reason_code=reason_code,
            reason_note=reason_note,
            changed_fields=changed,
            prior_values=prior,
            new_values=new,
        ))
        self._touch(summary)
        self._record_event(
            summary.shift_summary_id, entry.entry_id, "entry_corrected",
            reason_code=reason_code, reason_note=reason_note,
            changed_fields=changed, prior=prior, new=new,
        )
        result = self._entry_detail(entry)
        result["summary_revision"] = summary.revision
        return result

    @tool
    def clear_handover_entry(self, entry_id: str, reason_code: EntryClearReason, reason_note: str) -> dict:
        """Mark an entry no longer actionable so it leaves the incoming shift's current read.

        Args:
            entry_id: Active entry from get_shift_summary or read_current_handover.
            reason_code: RESOLVED, SUPERSEDED, WITHDRAWN_UPSTREAM, RAISED_IN_ERROR or STALE.
            reason_note: Short mandatory explanation, at most 500 characters, retained with the entry.

        Returns:
            entry_id, shift_summary_id, state cleared, revision, cleared_at, cleared_by, the clear reason,
            the retained peer_status_observed and status_observed_at, and summary_revision.
        """
        entry = self._entry(entry_id)
        if entry is None:
            return _err("ENTRY_NOT_FOUND", "No entry exists with that entry_id.", "entry_id")
        summary = self._summary(entry.shift_summary_id)
        if summary is None:
            return _err("SUMMARY_NOT_FOUND", "The owning summary no longer exists.", "entry_id")
        if summary.state == "cleared":
            return _err("SUMMARY_CLEARED", "The owning summary is cleared and read-only.", "entry_id")
        if entry.state == "cleared":
            return _err(
                "ENTRY_ALREADY_CLEARED",
                f"Entry {entry.entry_id} is already cleared; use restore_handover_entry if the clear was mistaken.",
                "entry_id",
            )
        if reason_code not in ENTRY_CLEAR_REASON_CODES:
            return _err(
                "INVALID_REASON_CODE",
                f"reason_code must be one of: {', '.join(ENTRY_CLEAR_REASON_CODES)}.",
                "reason_code",
            )
        if not isinstance(reason_note, str) or reason_note.strip() == "":
            return _err("REASON_NOTE_REQUIRED", "A reason_note is required to clear an entry.", "reason_note")
        if len(reason_note) > 500:
            return _err("TEXT_TOO_LONG", "reason_note must be at most 500 characters.", "reason_note")

        stamp = _fmt_utc(self._now())
        entry.state = "cleared"
        entry.cleared_at = stamp
        entry.cleared_by = LEAD_STAFF_ID
        entry.clear_reason_code = reason_code
        entry.clear_note = reason_note
        entry.revision += 1
        entry.updated_at = stamp
        self._touch(summary)
        self._record_event(
            summary.shift_summary_id, entry.entry_id, "entry_cleared",
            reason_code=reason_code, reason_note=reason_note,
            changed_fields=["state", "cleared_at", "clear_reason_code"],
            prior={"state": "active"}, new={"state": "cleared"},
        )
        return {
            "entry_id": entry.entry_id,
            "shift_summary_id": summary.shift_summary_id,
            "state": entry.state,
            "revision": entry.revision,
            "cleared_at": entry.cleared_at,
            "cleared_by": entry.cleared_by,
            "clear_reason_code": entry.clear_reason_code,
            "clear_note": entry.clear_note,
            "peer_status_observed": entry.peer_status_observed,
            "status_observed_at": entry.status_observed_at,
            "summary_revision": summary.revision,
        }

    @tool
    def restore_handover_entry(self, entry_id: str, reason_note: str) -> dict:
        """Undo a mistaken clear so a genuinely actionable item is visible again.

        Args:
            entry_id: Cleared entry from get_shift_summary.
            reason_note: Short mandatory explanation of why the clear was mistaken, at most 500 characters.

        Returns:
            entry_id, shift_summary_id, state active, revision, restored_at, restored_by, restore_note,
            the retained cleared_at and clear_reason_code, and summary_revision.
        """
        entry = self._entry(entry_id)
        if entry is None:
            return _err("ENTRY_NOT_FOUND", "No entry exists with that entry_id.", "entry_id")
        summary = self._summary(entry.shift_summary_id)
        if summary is None:
            return _err("SUMMARY_NOT_FOUND", "The owning summary no longer exists.", "entry_id")
        if summary.state == "cleared":
            return _err("SUMMARY_CLEARED", "The owning summary is cleared and read-only.", "entry_id")
        if entry.state != "cleared":
            return _err("ENTRY_NOT_CLEARED", "This entry is not cleared, so there is nothing to restore.", "entry_id")
        if not isinstance(reason_note, str) or reason_note.strip() == "":
            return _err("REASON_NOTE_REQUIRED", "A reason_note is required to restore an entry.", "reason_note")
        if len(reason_note) > 500:
            return _err("TEXT_TOO_LONG", "reason_note must be at most 500 characters.", "reason_note")
        if entry.reference_value is not None:
            for other in self._entries_of(summary.shift_summary_id):
                if other.entry_id == entry.entry_id or other.state != "active":
                    continue
                if other.reference_value == entry.reference_value:
                    return _err(
                        "DUPLICATE_ACTIVE_REFERENCE",
                        f"Active entry {other.entry_id} already cites that reference, so this older entry "
                        f"cannot be restored.",
                        "entry_id",
                    )

        stamp = _fmt_utc(self._now())
        entry.state = "active"
        entry.restored_at = stamp
        entry.restored_by = LEAD_STAFF_ID
        entry.restore_note = reason_note
        entry.revision += 1
        entry.updated_at = stamp
        self._touch(summary)
        self._record_event(
            summary.shift_summary_id, entry.entry_id, "entry_restored",
            reason_note=reason_note,
            changed_fields=["state", "restored_at"],
            prior={"state": "cleared"}, new={"state": "active"},
        )
        return {
            "entry_id": entry.entry_id,
            "shift_summary_id": summary.shift_summary_id,
            "state": entry.state,
            "revision": entry.revision,
            "restored_at": entry.restored_at,
            "restored_by": entry.restored_by,
            "restore_note": entry.restore_note,
            "cleared_at": entry.cleared_at,
            "clear_reason_code": entry.clear_reason_code,
            "summary_revision": summary.revision,
        }

    @tool
    def clear_shift_summary(self, shift_summary_id: str, reason_code: SummaryClearReason, reason_note: str) -> dict:
        """Clear a draft or published summary, releasing the shift slot for a replacement.

        Args:
            shift_summary_id: Summary from list_shift_summaries or get_shift_summary.
            reason_code: RAISED_IN_ERROR, WRONG_SHIFT, DUPLICATE or NO_HANDOVER.
            reason_note: Short mandatory explanation, at most 500 characters, retained read-only.

        Returns:
            shift_summary_id, state cleared, revision, cleared_at, cleared_by, the clear reason,
            slot_released true and the released shift_date and shift_code.
        """
        summary = self._summary(shift_summary_id)
        if summary is None:
            return _err("SUMMARY_NOT_FOUND", "No summary exists with that shift_summary_id.", "shift_summary_id")
        if summary.state == "cleared":
            return _err(
                "SUMMARY_ALREADY_CLEARED",
                f"Summary {summary.shift_summary_id} is already cleared.",
                "shift_summary_id",
            )
        if reason_code not in SUMMARY_CLEAR_REASON_CODES:
            return _err(
                "INVALID_REASON_CODE",
                f"reason_code must be one of: {', '.join(SUMMARY_CLEAR_REASON_CODES)}.",
                "reason_code",
            )
        if not isinstance(reason_note, str) or reason_note.strip() == "":
            return _err("REASON_NOTE_REQUIRED", "A reason_note is required to clear a summary.", "reason_note")
        if len(reason_note) > 500:
            return _err("TEXT_TOO_LONG", "reason_note must be at most 500 characters.", "reason_note")

        stamp = _fmt_utc(self._now())
        prior_state = summary.state
        summary.state = "cleared"
        summary.cleared_at = stamp
        summary.cleared_by = LEAD_STAFF_ID
        summary.clear_reason_code = reason_code
        summary.clear_note = reason_note
        self._touch(summary)
        self._record_event(
            summary.shift_summary_id, None, "summary_cleared",
            reason_code=reason_code, reason_note=reason_note,
            changed_fields=["state", "cleared_at", "clear_reason_code"],
            prior={"state": prior_state}, new={"state": "cleared"},
        )
        return {
            "shift_summary_id": summary.shift_summary_id,
            "state": summary.state,
            "revision": summary.revision,
            "cleared_at": summary.cleared_at,
            "cleared_by": summary.cleared_by,
            "clear_reason_code": summary.clear_reason_code,
            "clear_note": summary.clear_note,
            "slot_released": True,
            "shift_date": summary.shift_date,
            "shift_code": summary.shift_code,
        }

    @tool
    def acknowledge_handover(self, shift_summary_id: str) -> dict:
        """Record the incoming shift lead's read-back of a published handover.

        Args:
            shift_summary_id: Published summary from read_current_handover or list_shift_summaries.

        Returns:
            shift_summary_id, state, revision, acknowledged_at, acknowledged_by and the number of
            carry-forward entries acknowledged.
        """
        summary = self._summary(shift_summary_id)
        if summary is None:
            return _err("SUMMARY_NOT_FOUND", "No summary exists with that shift_summary_id.", "shift_summary_id")
        if summary.state == "cleared":
            return _err("SUMMARY_CLEARED", "This summary is cleared and cannot be acknowledged.", "shift_summary_id")
        if summary.state != "published":
            return _err(
                "SUMMARY_NOT_PUBLISHED",
                "Only a published summary can be acknowledged.",
                "shift_summary_id",
            )
        if summary.acknowledged_at is not None:
            return _err(
                "SUMMARY_ALREADY_ACKNOWLEDGED",
                f"Summary {summary.shift_summary_id} was already acknowledged at {summary.acknowledged_at}.",
                "shift_summary_id",
            )
        stamp = _fmt_utc(self._now())
        summary.acknowledged_at = stamp
        summary.acknowledged_by = LEAD_STAFF_ID
        self._touch(summary)
        self._record_event(
            summary.shift_summary_id, None, "summary_acknowledged",
            changed_fields=["acknowledged_at", "acknowledged_by"],
            new={"acknowledged_at": stamp, "acknowledged_by": LEAD_STAFF_ID},
        )
        active = [e for e in self._entries_of(summary.shift_summary_id) if e.state == "active"]
        return {
            "shift_summary_id": summary.shift_summary_id,
            "state": summary.state,
            "revision": summary.revision,
            "acknowledged_at": summary.acknowledged_at,
            "acknowledged_by": summary.acknowledged_by,
            "carry_forward_entries_acknowledged": len([e for e in active if e.carry_forward]),
        }

    @tool
    def list_handover_events(self, shift_summary_id: str, entry_id: Optional[str] = None,
                             occurred_from: Optional[DateTimeStr] = None,
                             occurred_to: Optional[DateTimeStr] = None,
                             event_types: Optional[List[EventType]] = None,
                             page: Optional[int] = None, page_size: Optional[int] = None) -> dict:
        """Read the append-only audit trail of a summary, newest first.

        Args:
            shift_summary_id: Summary whose audit trail is being read.
            entry_id: Restrict to events for one entry, including discarded or cleared history.
            occurred_from: Earliest event instant to include, ISO-8601 with offset.
            occurred_to: Latest event instant to include, ISO-8601 with offset.
            event_types: Restrict to these event types, e.g. entry_corrected, entry_cleared, summary_published.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1-100; defaults to 50.

        Returns:
            An object with items (each event's id, type, time, actor, reason, changed fields and prior/new
            values), page, page_size and total.
        """
        summary = self._summary(shift_summary_id)
        if summary is None:
            return _err("SUMMARY_NOT_FOUND", "No summary exists with that shift_summary_id.", "shift_summary_id")
        pagination, error = self._check_page(1 if page is None else page, 50 if page_size is None else page_size, 100)
        if error:
            return error
        page_no, size = pagination

        start, stop = None, None
        if occurred_from is not None:
            try:
                start = _parse_instant(occurred_from).astimezone(timezone.utc)
            except Exception:  # noqa: BLE001
                return _err("INVALID_TIMESTAMP", "occurred_from is not a valid ISO-8601 instant.", "occurred_from")
        if occurred_to is not None:
            try:
                stop = _parse_instant(occurred_to).astimezone(timezone.utc)
            except Exception:  # noqa: BLE001
                return _err("INVALID_TIMESTAMP", "occurred_to is not a valid ISO-8601 instant.", "occurred_to")
        if start is not None and stop is not None and start > stop:
            return _err("INVALID_TIME_RANGE", "occurred_from must not be later than occurred_to.", "occurred_from")
        wanted = None
        if event_types is not None:
            if not isinstance(event_types, list) or not event_types:
                return _err("INVALID_EVENT_TYPES", "event_types must be a non-empty list of event types.", "event_types")
            for value in event_types:
                if value not in EVENT_TYPES:
                    return _err(
                        "INVALID_EVENT_TYPES",
                        f"Unknown event type {value!r}; accepted values are: {', '.join(EVENT_TYPES)}.",
                        "event_types",
                    )
            wanted = list(event_types)

        rows = []
        for event in self.config.handover_events.values():
            if event.shift_summary_id != shift_summary_id:
                continue
            if entry_id is not None and event.entry_id != entry_id:
                continue
            if wanted is not None and event.event_type not in wanted:
                continue
            occurred = _parse_instant(event.occurred_at).astimezone(timezone.utc)
            if start is not None and occurred < start:
                continue
            if stop is not None and occurred > stop:
                continue
            rows.append(event)

        def _order(event: HandoverEvent):
            suffix = event.event_id.rsplit("-", 1)[-1]
            number = int(suffix) if suffix.isdigit() else 0
            return (event.occurred_at, number)

        rows.sort(key=_order, reverse=True)
        total = len(rows)
        offset = (page_no - 1) * size
        return {
            "items": [
                {
                    "event_id": e.event_id,
                    "shift_summary_id": e.shift_summary_id,
                    "entry_id": e.entry_id,
                    "event_type": e.event_type,
                    "occurred_at": e.occurred_at,
                    "actor_staff_id": e.actor_staff_id,
                    "reason_code": e.reason_code,
                    "reason_note": e.reason_note,
                    "changed_fields": list(e.changed_fields),
                    "prior_values": dict(e.prior_values),
                    "new_values": dict(e.new_values),
                }
                for e in rows[offset:offset + size]
            ],
            "page": page_no,
            "page_size": size,
            "total": total,
        }


TOOL_CLASS = ShiftLog
