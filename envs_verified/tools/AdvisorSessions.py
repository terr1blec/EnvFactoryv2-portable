"""AdvisorSessions — the review coordinator's meeting-record desk at Fernwell Partners.

One meeting record per client review: attendees, reference-only agenda lines from the
summary / restriction / tag desks, typed decisions, dated commitments with open or
closed state, pointer-only follow-up evidence, and a cold readback. The desk never
stores a restriction value, unit-bearing limit, verdict, headroom, holding, balance or
summary text.
"""

import math
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, create_model

from src.utils.decorator import tool

DEFAULT_TIME = "2026-07-20T15:00:00+00:00"

ATTENDEE_ROLES = (
    "chair",
    "lead_advisor",
    "client",
    "review_coordinator",
    "summary_steward",
    "restrictions_officer",
    "compliance_analyst",
    "other",
)
PARTSTATS = ("needs_action", "accepted", "declined", "tentative")
RESTRICTION_KEYS = (
    "single_issuer_cap",
    "sector_cap_utilities",
    "liquidity_floor",
    "leveraged_borrowing",
    "excluded_issuers",
)
ACCOUNT_SCOPES = ("household", "taxable brokerage", "traditional IRA")
AGENDA_SOURCES = ("AdvisorDigest", "AdvisorLimits", "AdvisorTags")
EVIDENCE_SYSTEMS = ("AdvisorDigest", "AdvisorLimits", "AdvisorTags", "AdvisorChecks")
DECISION_TYPES = (
    "durable_change",
    "exception_granted",
    "exception_declined",
    "exception_kept",
    "revocation",
    "no_change",
)
COMMITMENT_ACTIONS = (
    "trim_position",
    "confirm_restriction",
    "provide_document",
    "obtain_advice",
)
TARGET_OPERATORS = ("at_most", "at_least", "exactly", "none")
TARGET_UNITS = ("percent_of_account_market_value", "usd_amount", "none")
COMMITMENT_STATES = ("open", "satisfied", "waived", "superseded", "cancelled")
SESSION_STATES = ("draft", "held", "cancelled")

Role = Literal[
    "chair",
    "lead_advisor",
    "client",
    "review_coordinator",
    "summary_steward",
    "restrictions_officer",
    "compliance_analyst",
    "other",
]
PartStat = Literal["needs_action", "accepted", "declined", "tentative"]
RestrictionKey = Literal[
    "single_issuer_cap",
    "sector_cap_utilities",
    "liquidity_floor",
    "leveraged_borrowing",
    "excluded_issuers",
]
AccountScope = Literal["household", "taxable brokerage", "traditional IRA"]
AgendaSource = Literal["AdvisorDigest", "AdvisorLimits", "AdvisorTags"]
EvidenceSystem = Literal["AdvisorDigest", "AdvisorLimits", "AdvisorTags", "AdvisorChecks"]
DecisionType = Literal[
    "durable_change",
    "exception_granted",
    "exception_declined",
    "exception_kept",
    "revocation",
    "no_change",
]
CommitmentAction = Literal[
    "trim_position", "confirm_restriction", "provide_document", "obtain_advice"
]
TargetOperator = Literal["at_most", "at_least", "exactly", "none"]
TargetUnit = Literal["percent_of_account_market_value", "usd_amount", "none"]
CommitmentState = Literal["open", "satisfied", "waived", "superseded", "cancelled"]
SessionState = Literal["draft", "held", "cancelled"]
Scalar = Union[str, int, float, bool, None]


# --------------------------------------------------------------------------- helpers
_PACIFIC_STD = timezone(timedelta(hours=-8))
_PACIFIC_DST = timezone(timedelta(hours=-7))
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _pacific(dt: datetime) -> datetime:
    utc = dt.astimezone(timezone.utc)
    start = datetime.combine(_nth_sunday(utc.year, 3, 2), time(10, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(utc.year, 11, 1), time(9, 0), tzinfo=timezone.utc)
    zone = _PACIFIC_DST if start <= utc < end else _PACIFIC_STD
    return utc.astimezone(zone)


def _la_date(dt: datetime) -> date:
    return _pacific(dt).date()


def _parse_instant(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            "%s must be an RFC 3339 timestamp string with a UTC offset, for example "
            "2026-07-21T10:00:00-07:00." % field
        )
    try:
        parsed = datetime.fromisoformat(value.strip())
    except Exception:
        raise ValueError(
            "%s %r is not a valid RFC 3339 timestamp; use an offset-qualified form such as "
            "2026-07-21T10:00:00-07:00." % (field, value)
        )
    if parsed.tzinfo is None:
        raise ValueError(
            "%s %r has no UTC offset; use an offset-qualified form such as "
            "2026-07-21T10:00:00-07:00." % (field, value)
        )
    return parsed


def _parse_date(value: object, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise ValueError(
            "%s must be a calendar date in YYYY-MM-DD form, for example 2026-09-30; got %r."
            % (field, value)
        )
    try:
        parsed = date.fromisoformat(value)
    except Exception:
        raise ValueError("%s %r is not a real calendar date." % (field, value))
    if parsed.isoformat() != value:
        raise ValueError(
            "%s must be a zero-padded calendar date in YYYY-MM-DD form; got %r."
            % (field, value)
        )
    return parsed


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field:
        error["field"] = field
    return {"error": error}


def _blank(value: object) -> bool:
    return not isinstance(value, str) or value.strip() == ""


def _household_token(label: str) -> str:
    parts = [p for p in re.split(r"[^0-9A-Za-z]+", label) if p]
    if len(parts) > 1 and parts[-1].lower() == "household":
        parts = parts[:-1]
    token = "".join(parts).upper()
    return token or "HOUSEHOLD"


def _decided_on(session: "ReviewSession") -> str:
    return _la_date(_parse_instant(session.scheduled_at, "scheduled_at")).isoformat()


def _next_ref(prefix: str, taken) -> str:
    n = 1
    while True:
        candidate = "%s-%02d" % (prefix, n)
        if candidate not in taken:
            return candidate
        n += 1


# ----------------------------------------------------------------------------- models
class Attendee(BaseModel):
    name: str = Field(description="Participant full name, unique within the session.")
    role: Role = Field(description="Practice role carried at the meeting.")
    partstat: PartStat = Field(
        default="needs_action", description="RFC 5545 PARTSTAT adaptation."
    )
    attendance_note: Optional[str] = Field(
        default=None, description="Coordinator's short attendance remark."
    )


class EvidenceRef(BaseModel):
    system: EvidenceSystem = Field(description="Desk that owns the pointed-at record.")
    record_ref: str = Field(description="Opaque peer identifier, stored verbatim.")


# The correction log keeps the contract's literal keys (`from`, `to`, `changed_on`,
# `reason`) as the stored field names, so the schema, the authored state and the
# readback all agree. `from` is a Python keyword, hence create_model.
DueDateChange = create_model(
    "DueDateChange",
    **{
        "from": (
            Optional[str],
            Field(
                default=None,
                description="Previous due date; null on the first correction.",
            ),
        ),
        "to": (str, Field(description="Corrected due date.")),
        "changed_on": (
            str,
            Field(description="Calendar date the correction was recorded."),
        ),
        "reason": (str, Field(description="Why the due date moved.")),
    },
)
DueDateChange.__doc__ = "One append-only due-date correction on a commitment."


class ReviewSession(BaseModel):
    session_ref: str = Field(description="Published stable id SES-<HOUSEHOLD>-<YYYY-MM-DD>.")
    household_label: str = Field(description='Household label, e.g. "Okonkwo household".')
    client_name: str = Field(description='Client full name, e.g. "Nadia Okonkwo".')
    review_cycle: str = Field(description='Review cycle label, e.g. "Q3 2026".')
    scheduled_at: str = Field(description="RFC 3339 offset instant of the planned meeting.")
    state: SessionState = Field(description="draft | held | cancelled.")
    held_at: Optional[str] = Field(default=None, description="RFC 3339 instant closed as held.")
    cancelled_at: Optional[str] = Field(default=None, description="RFC 3339 instant cancelled.")
    cancellation_reason: Optional[str] = Field(
        default=None, description="Coordinator's reason for cancelling."
    )
    chair_name: str = Field(description="Name of the single chair attendee.")
    recorded_at: str = Field(description="RFC 3339 instant the record was opened.")
    attendees: List[Attendee] = Field(description="Invited participants and their partstat.")


class AgendaItem(BaseModel):
    item_ref: str = Field(description="Local id AGD-<HOUSEHOLD>-<YYYY-MM-DD>-NN.")
    session_ref: str = Field(description="Draft session this line belongs to.")
    sequence: int = Field(description="1-based display order within the session.")
    source_system: AgendaSource = Field(description="Desk that owns the cited record.")
    owner_record_ref: str = Field(description="Opaque peer identifier, stored verbatim.")
    restriction_key: Optional[RestrictionKey] = Field(default=None)
    account_scope: Optional[AccountScope] = Field(default=None)
    cited_effective_date: Optional[str] = Field(default=None)
    cited_expiry_date: Optional[str] = Field(default=None)
    note: Optional[str] = Field(default=None, description="Coordinator's own framing.")
    state: Literal["active", "retired"] = Field(description="active | retired.")
    supersedes_item_ref: Optional[str] = Field(default=None)


class Decision(BaseModel):
    decision_ref: str = Field(description="Published citable id DEC-<HOUSEHOLD>-<YYYY-MM-DD>-NN.")
    session_ref: str = Field(description="Session whose meeting produced the decision.")
    sequence: int = Field(description="1-based order within the session.")
    decision_type: DecisionType = Field(description="Typed decision kind.")
    restriction_key: Optional[RestrictionKey] = Field(default=None)
    account_scope: AccountScope = Field(description="Accounts the decision governs.")
    effective_date: Optional[str] = Field(default=None)
    expiry_date: Optional[str] = Field(default=None)
    minute_wording: str = Field(description="Coordinator's non-authoritative minute.")
    evidence_refs: List[EvidenceRef] = Field(default_factory=list)
    decided_on: str = Field(description="Meeting calendar date derived from scheduled_at.")
    recorded_at: str = Field(description="RFC 3339 instant the decision was recorded.")
    state: Literal["active", "superseded"] = Field(description="active | superseded.")
    corrects_decision_ref: Optional[str] = Field(default=None)
    superseded_by_decision_ref: Optional[str] = Field(default=None)
    superseded_on: Optional[str] = Field(default=None)
    commitment_ref: Optional[str] = Field(default=None)


class Commitment(BaseModel):
    commitment_ref: str = Field(description="Published id CMT-<HOUSEHOLD>-<YYYY-MM-DD>-NN.")
    session_ref: str = Field(description="Session that produced the undertaking.")
    decision_ref: str = Field(description="Decision that created the undertaking.")
    action: CommitmentAction = Field(description="Kind of undertaking.")
    subject_label: str = Field(description="What the undertaking is about.")
    account_scope: AccountScope = Field(description="Scope the undertaking applies to.")
    target_operator: TargetOperator = Field(default="none")
    target_value: Optional[Union[int, float]] = Field(default=None)
    target_unit: TargetUnit = Field(default="none")
    due_date: str = Field(description="Calendar date by which the undertaking is owed.")
    owner_name: str = Field(description="Person accountable for the undertaking.")
    owner_role: str = Field(description="That person's role at the practice.")
    state: CommitmentState = Field(description="open | satisfied | waived | superseded | cancelled.")
    settled_on: Optional[str] = Field(default=None)
    outcome_note: Optional[str] = Field(default=None)
    evidence_refs: List[EvidenceRef] = Field(default_factory=list)
    due_date_history: List[DueDateChange] = Field(default_factory=list)


class FollowUp(BaseModel):
    follow_up_ref: str = Field(description="Local id FUP-<HOUSEHOLD>-<YYYY-MM-DD>-NN.")
    session_ref: str = Field(description="Held session the evidence is attached to.")
    evidence_system: EvidenceSystem = Field(description="Desk that owns the pointed-at record.")
    evidence_record_ref: str = Field(description="Opaque peer identifier, stored verbatim.")
    attaches_to_ref: str = Field(description="Session, decision or commitment the evidence supports.")
    note: Optional[str] = Field(default=None, description="Coordinator's prose, non-authoritative.")
    attached_at: str = Field(description="RFC 3339 instant the pointer was attached.")
    state: Literal["active", "retracted"] = Field(description="active | retracted.")
    supersedes_follow_up_ref: Optional[str] = Field(default=None)


# ---------------------------------------------------------------------------- fixtures
def _seed_sessions() -> Dict[str, "ReviewSession"]:
    rows = [
        ReviewSession(
            session_ref="SES-OKONKWO-2025-08-05",
            household_label="Okonkwo household",
            client_name="Nadia Okonkwo",
            review_cycle="Q3 2025",
            scheduled_at="2025-08-05T10:00:00-07:00",
            state="held",
            held_at="2025-08-05T18:00:00+00:00",
            chair_name="Dante Ferraro",
            recorded_at="2025-08-05T16:40:00+00:00",
            attendees=[
                Attendee(name="Dante Ferraro", role="chair", partstat="accepted"),
                Attendee(name="Rowan Whitfield", role="lead_advisor", partstat="accepted"),
                Attendee(name="Nadia Okonkwo", role="client", partstat="accepted"),
            ],
        ),
        ReviewSession(
            session_ref="SES-OKONKWO-2025-11-12",
            household_label="Okonkwo household",
            client_name="Nadia Okonkwo",
            review_cycle="Q4 2025",
            scheduled_at="2025-11-12T10:00:00-08:00",
            state="held",
            held_at="2025-11-12T19:00:00+00:00",
            chair_name="Dante Ferraro",
            recorded_at="2025-11-12T17:30:00+00:00",
            attendees=[
                Attendee(name="Dante Ferraro", role="chair", partstat="accepted"),
                Attendee(name="Rowan Whitfield", role="lead_advisor", partstat="accepted"),
                Attendee(name="Nadia Okonkwo", role="client", partstat="accepted"),
            ],
        ),
        ReviewSession(
            session_ref="SES-OKONKWO-2026-04-14",
            household_label="Okonkwo household",
            client_name="Nadia Okonkwo",
            review_cycle="Q2 2026",
            scheduled_at="2026-04-14T10:00:00-07:00",
            state="held",
            held_at="2026-04-14T18:00:00+00:00",
            chair_name="Dante Ferraro",
            recorded_at="2026-04-14T16:45:00+00:00",
            attendees=[
                Attendee(name="Dante Ferraro", role="chair", partstat="accepted"),
                Attendee(name="Rowan Whitfield", role="lead_advisor", partstat="accepted"),
                Attendee(name="Nadia Okonkwo", role="client", partstat="accepted"),
                Attendee(
                    name="Ines Halloran",
                    role="compliance_analyst",
                    partstat="accepted",
                ),
            ],
        ),
        ReviewSession(
            session_ref="SES-OKONKWO-2026-06-18",
            household_label="Okonkwo household",
            client_name="Nadia Okonkwo",
            review_cycle="Q2 2026",
            scheduled_at="2026-06-18T10:00:00-07:00",
            state="held",
            held_at="2026-06-18T17:20:00+00:00",
            chair_name="Dante Ferraro",
            recorded_at="2026-06-18T16:30:00+00:00",
            attendees=[
                Attendee(name="Dante Ferraro", role="chair", partstat="accepted"),
                Attendee(name="Rowan Whitfield", role="lead_advisor", partstat="accepted"),
                Attendee(name="Nadia Okonkwo", role="client", partstat="accepted"),
            ],
        ),
    ]
    return {row.session_ref: row for row in rows}


def _seed_agenda_items() -> Dict[str, "AgendaItem"]:
    rows = [
        AgendaItem(
            item_ref="AGD-OKONKWO-2025-08-05-01",
            session_ref="SES-OKONKWO-2025-08-05",
            sequence=1,
            source_system="AdvisorTags",
            owner_record_ref="TAG-OKONKWO-MARGIN",
            restriction_key="leveraged_borrowing",
            account_scope="traditional IRA",
            note="Client paraphrase about borrowing against the retirement account.",
            state="active",
        ),
        AgendaItem(
            item_ref="AGD-OKONKWO-2025-11-12-01",
            session_ref="SES-OKONKWO-2025-11-12",
            sequence=1,
            source_system="AdvisorTags",
            owner_record_ref="TAG-OKONKWO-TOBACCO",
            restriction_key="excluded_issuers",
            account_scope="household",
            note="Client paraphrase about tobacco, nicotine and sin stocks.",
            state="active",
        ),
        AgendaItem(
            item_ref="AGD-OKONKWO-2026-04-14-01",
            session_ref="SES-OKONKWO-2026-04-14",
            sequence=1,
            source_system="AdvisorDigest",
            owner_record_ref="DIG-OKONKWO-REV-38",
            note="Accepted summary revision and its capacity readback.",
            state="active",
        ),
        AgendaItem(
            item_ref="AGD-OKONKWO-2026-04-14-02",
            session_ref="SES-OKONKWO-2026-04-14",
            sequence=2,
            source_system="AdvisorLimits",
            owner_record_ref="LIM-OKONKWO-SIC-2025-09-30",
            restriction_key="single_issuer_cap",
            account_scope="household",
            cited_effective_date="2025-09-30",
            note="Earlier single-issuer entry superseded at this meeting.",
            state="active",
        ),
        AgendaItem(
            item_ref="AGD-OKONKWO-2026-06-18-01",
            session_ref="SES-OKONKWO-2026-06-18",
            sequence=1,
            source_system="AdvisorLimits",
            owner_record_ref="LIM-OKONKWO-SIC-2026-04-14",
            restriction_key="single_issuer_cap",
            account_scope="traditional IRA",
            cited_effective_date="2026-04-14",
            note="Durable single-issuer cap cited when the IRA exception was requested.",
            state="active",
        ),
    ]
    return {row.item_ref: row for row in rows}


def _seed_decisions() -> Dict[str, "Decision"]:
    rows = [
        Decision(
            decision_ref="DEC-OKONKWO-2025-08-05-01",
            session_ref="SES-OKONKWO-2025-08-05",
            sequence=1,
            decision_type="durable_change",
            restriction_key="leveraged_borrowing",
            account_scope="traditional IRA",
            effective_date="2025-08-05",
            minute_wording=(
                "Client instructed that nothing may be borrowed against the traditional "
                "IRA; margin and leverage are prohibited in that account from today."
            ),
            evidence_refs=[EvidenceRef(system="AdvisorTags", record_ref="TAG-OKONKWO-MARGIN")],
            decided_on="2025-08-05",
            recorded_at="2025-08-05T18:00:00+00:00",
            state="active",
        ),
        Decision(
            decision_ref="DEC-OKONKWO-2025-11-12-01",
            session_ref="SES-OKONKWO-2025-11-12",
            sequence=1,
            decision_type="durable_change",
            restriction_key="excluded_issuers",
            account_scope="household",
            effective_date="2025-11-12",
            minute_wording=(
                "Client will not hold tobacco, nicotine or sin-stock issuers in either "
                "account; recorded as a durable exclusion."
            ),
            evidence_refs=[EvidenceRef(system="AdvisorTags", record_ref="TAG-OKONKWO-TOBACCO")],
            decided_on="2025-11-12",
            recorded_at="2025-11-12T19:00:00+00:00",
            state="active",
        ),
        Decision(
            decision_ref="DEC-OKONKWO-2026-04-14-01",
            session_ref="SES-OKONKWO-2026-04-14",
            sequence=1,
            decision_type="durable_change",
            restriction_key="single_issuer_cap",
            account_scope="household",
            effective_date="2026-04-14",
            minute_wording=(
                "Client set the single-issuer ceiling at 8% of each account's market "
                "value, superseding the earlier 12% level."
            ),
            evidence_refs=[
                EvidenceRef(system="AdvisorLimits", record_ref="LIM-OKONKWO-SIC-2025-09-30")
            ],
            decided_on="2026-04-14",
            recorded_at="2026-04-14T18:00:00+00:00",
            state="active",
        ),
        Decision(
            decision_ref="DEC-OKONKWO-2026-06-18-01",
            session_ref="SES-OKONKWO-2026-06-18",
            sequence=1,
            decision_type="exception_granted",
            restriction_key="single_issuer_cap",
            account_scope="traditional IRA",
            effective_date="2026-06-18",
            expiry_date="2026-09-30",
            minute_wording=(
                "Client accepted a temporary single-issuer ceiling of 11% for the "
                "traditional IRA only, lapsing on 2026-09-30 with no further action."
            ),
            evidence_refs=[
                EvidenceRef(system="AdvisorLimits", record_ref="LIM-OKONKWO-SIC-2026-04-14")
            ],
            decided_on="2026-06-18",
            recorded_at="2026-06-18T17:20:00+00:00",
            state="active",
        ),
    ]
    return {row.decision_ref: row for row in rows}


class MainModel(BaseModel):
    current_time: str = Field(
        default=DEFAULT_TIME, description="Runtime clock, ISO-8601 with offset."
    )
    sessions: Dict[str, ReviewSession] = Field(
        default_factory=_seed_sessions, description="Review sessions keyed by session_ref."
    )
    agenda_items: Dict[str, AgendaItem] = Field(
        default_factory=_seed_agenda_items, description="Agenda lines keyed by item_ref."
    )
    decisions: Dict[str, Decision] = Field(
        default_factory=_seed_decisions, description="Decisions keyed by decision_ref."
    )
    commitments: Dict[str, Commitment] = Field(
        default_factory=dict, description="Commitments keyed by commitment_ref."
    )
    follow_ups: Dict[str, FollowUp] = Field(
        default_factory=dict, description="Follow-up pointers keyed by follow_up_ref."
    )


AUTHORING_POLICY = {
    "seed": ["/sessions", "/agenda_items", "/decisions", "/commitments", "/follow_ups"],
    "advance": [],
    "protected": [
        "/current_time",
        "/sessions/*/session_ref",
        "/sessions/*/recorded_at",
        "/sessions/*/chair_name",
        "/decisions/*/decision_ref",
        "/decisions/*/decided_on",
        "/decisions/*/recorded_at",
        "/commitments/*/commitment_ref",
        "/follow_ups/*/follow_up_ref",
    ],
    "collections": {
        "/sessions": {"key": "session_ref"},
        "/agenda_items": {"key": "item_ref"},
        "/decisions": {"key": "decision_ref"},
        "/commitments": {"key": "commitment_ref"},
        "/follow_ups": {"key": "follow_up_ref"},
    },
}


# --------------------------------------------------------------------- serialization
def _attendee_out(a: Attendee) -> dict:
    return {
        "name": a.name,
        "role": a.role,
        "partstat": a.partstat,
        "attendance_note": a.attendance_note,
    }


def _header(s: ReviewSession) -> dict:
    return {
        "session_ref": s.session_ref,
        "household_label": s.household_label,
        "client_name": s.client_name,
        "review_cycle": s.review_cycle,
        "scheduled_at": s.scheduled_at,
        "state": s.state,
        "held_at": s.held_at,
        "cancelled_at": s.cancelled_at,
        "cancellation_reason": s.cancellation_reason,
        "chair_name": s.chair_name,
        "recorded_at": s.recorded_at,
        "attendees": [_attendee_out(a) for a in s.attendees],
    }


def _open_commitment_count(cfg: MainModel, session_ref: str, session_state: str) -> int:
    if session_state != "held":
        return 0
    return sum(
        1
        for c in cfg.commitments.values()
        if c.session_ref == session_ref and c.state == "open"
    )


def _citable_decision_refs(cfg: MainModel, session_ref: str, session_state: str) -> List[str]:
    if session_state != "held":
        return []
    rows = [
        d
        for d in cfg.decisions.values()
        if d.session_ref == session_ref and d.state == "active"
    ]
    rows.sort(key=lambda d: (d.sequence, d.decision_ref))
    return [d.decision_ref for d in rows]


def _evidence_out(refs: List[EvidenceRef]) -> List[dict]:
    return [{"system": e.system, "record_ref": e.record_ref} for e in refs]


def _agenda_out(i: AgendaItem) -> dict:
    return {
        "item_ref": i.item_ref,
        "session_ref": i.session_ref,
        "sequence": i.sequence,
        "source_system": i.source_system,
        "owner_record_ref": i.owner_record_ref,
        "restriction_key": i.restriction_key,
        "account_scope": i.account_scope,
        "cited_effective_date": i.cited_effective_date,
        "cited_expiry_date": i.cited_expiry_date,
        "note": i.note,
        "state": i.state,
        "supersedes_item_ref": i.supersedes_item_ref,
    }


def _decision_out(d: Decision, session_state: str) -> dict:
    return {
        "decision_ref": d.decision_ref,
        "session_ref": d.session_ref,
        "sequence": d.sequence,
        "decision_type": d.decision_type,
        "restriction_key": d.restriction_key,
        "account_scope": d.account_scope,
        "effective_date": d.effective_date,
        "expiry_date": d.expiry_date,
        "minute_wording": d.minute_wording,
        "evidence_refs": _evidence_out(d.evidence_refs),
        "decided_on": d.decided_on,
        "recorded_at": d.recorded_at,
        "state": d.state,
        "corrects_decision_ref": d.corrects_decision_ref,
        "superseded_by_decision_ref": d.superseded_by_decision_ref,
        "superseded_on": d.superseded_on,
        "commitment_ref": d.commitment_ref,
        "citable": d.state == "active" and session_state == "held",
    }


def _commitment_out(c: Commitment) -> dict:
    return {
        "commitment_ref": c.commitment_ref,
        "session_ref": c.session_ref,
        "decision_ref": c.decision_ref,
        "action": c.action,
        "subject_label": c.subject_label,
        "account_scope": c.account_scope,
        "target_operator": c.target_operator,
        "target_value": c.target_value,
        "target_unit": c.target_unit,
        "due_date": c.due_date,
        "owner_name": c.owner_name,
        "owner_role": c.owner_role,
        "state": c.state,
        "settled_on": c.settled_on,
        "outcome_note": c.outcome_note,
        "evidence_refs": _evidence_out(c.evidence_refs),
        "due_date_history": [
            {
                "from": getattr(h, "from"),
                "to": h.to,
                "changed_on": h.changed_on,
                "reason": h.reason,
            }
            for h in c.due_date_history
        ],
    }


def _follow_up_out(f: FollowUp) -> dict:
    return {
        "follow_up_ref": f.follow_up_ref,
        "session_ref": f.session_ref,
        "evidence_system": f.evidence_system,
        "evidence_record_ref": f.evidence_record_ref,
        "attaches_to_ref": f.attaches_to_ref,
        "note": f.note,
        "attached_at": f.attached_at,
        "state": f.state,
        "supersedes_follow_up_ref": f.supersedes_follow_up_ref,
    }


# ------------------------------------------------------------------- authoring rules
def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance: links between rows, typed decision contracts
    and terminal states. Path permissions and the clock belong to the host."""
    sessions = after.get("sessions") or {}
    items = after.get("agenda_items") or {}
    decisions = after.get("decisions") or {}
    commitments = after.get("commitments") or {}
    follow_ups = after.get("follow_ups") or {}

    for ref, s in sessions.items():
        if s["session_ref"] != ref:
            raise ValueError(
                "sessions[%s].session_ref is %r; a session row must be stored under its "
                "own session_ref." % (ref, s["session_ref"])
            )
        names = [a["name"] for a in s["attendees"]]
        if len(names) != len(set(names)):
            raise ValueError(
                "sessions[%s].attendees: attendee names must be unique within the session; "
                "got %r." % (ref, names)
            )
        chairs = [a["name"] for a in s["attendees"] if a["role"] == "chair"]
        if len(chairs) != 1:
            raise ValueError(
                "sessions[%s].attendees: exactly one attendee must have role 'chair'; "
                "found %d. Accepted roles: %s." % (ref, len(chairs), ", ".join(ATTENDEE_ROLES))
            )
        if s["chair_name"] != chairs[0]:
            raise ValueError(
                "sessions[%s].chair_name must name the chair attendee %r; got %r."
                % (ref, chairs[0], s["chair_name"])
            )
        state = s["state"]
        if state == "held" and not s["held_at"]:
            raise ValueError(
                "sessions[%s].held_at must carry the RFC 3339 instant a held session was "
                "closed; it is null." % ref
            )
        if state == "cancelled" and not (s["cancelled_at"] and (s["cancellation_reason"] or "").strip()):
            raise ValueError(
                "sessions[%s] is cancelled so cancelled_at and a non-blank "
                "cancellation_reason are required." % ref
            )
        if state == "draft" and (s["held_at"] or s["cancelled_at"]):
            raise ValueError(
                "sessions[%s] is draft so held_at and cancelled_at must be null." % ref
            )

    for ref, i in items.items():
        if i["item_ref"] != ref:
            raise ValueError("agenda_items[%s].item_ref does not match its key." % ref)
        if i["session_ref"] not in sessions:
            raise ValueError(
                "agenda_items[%s].session_ref %r does not resolve to a stored session."
                % (ref, i["session_ref"])
            )
        if i["cited_effective_date"] and i["cited_expiry_date"]:
            if i["cited_expiry_date"] <= i["cited_effective_date"]:
                raise ValueError(
                    "agenda_items[%s].cited_expiry_date must be strictly after "
                    "cited_effective_date (%s); got %s."
                    % (ref, i["cited_effective_date"], i["cited_expiry_date"])
                )
        if i["supersedes_item_ref"]:
            prev = items.get(i["supersedes_item_ref"])
            if prev is None or prev["session_ref"] != i["session_ref"]:
                raise ValueError(
                    "agenda_items[%s].supersedes_item_ref %r must name an agenda line of the "
                    "same session." % (ref, i["supersedes_item_ref"])
                )
            if prev["state"] != "retired":
                raise ValueError(
                    "agenda_items[%s].supersedes_item_ref %r must be retired when a later "
                    "line supersedes it; it is %r."
                    % (ref, i["supersedes_item_ref"], prev["state"])
                )

    for ref, d in decisions.items():
        if d["decision_ref"] != ref:
            raise ValueError("decisions[%s].decision_ref does not match its key." % ref)
        session = sessions.get(d["session_ref"])
        if session is None:
            raise ValueError(
                "decisions[%s].session_ref %r does not resolve to a stored session."
                % (ref, d["session_ref"])
            )
        if session["state"] == "cancelled":
            raise ValueError(
                "decisions[%s] belongs to cancelled session %s; a cancelled session accepts "
                "no decisions." % (ref, d["session_ref"])
            )
        expected_day = _la_date(
            _parse_instant(session["scheduled_at"], "sessions[%s].scheduled_at" % d["session_ref"])
        ).isoformat()
        if d["decided_on"] != expected_day:
            raise ValueError(
                "decisions[%s].decided_on must be %s, the America/Los_Angeles date of the "
                "session's scheduled_at; got %r." % (ref, expected_day, d["decided_on"])
            )
        kind = d["decision_type"]
        if kind == "durable_change":
            if not d["effective_date"] or d["expiry_date"]:
                raise ValueError(
                    "decisions[%s] is durable_change so effective_date is required and "
                    "expiry_date is forbidden; got effective_date=%r expiry_date=%r."
                    % (ref, d["effective_date"], d["expiry_date"])
                )
        elif kind == "exception_granted":
            if not d["effective_date"] or not d["expiry_date"]:
                raise ValueError(
                    "decisions[%s] is exception_granted so both effective_date and "
                    "expiry_date are required." % ref
                )
            if d["expiry_date"] <= d["effective_date"]:
                raise ValueError(
                    "decisions[%s].expiry_date must be strictly after effective_date (%s); "
                    "got %s." % (ref, d["effective_date"], d["expiry_date"])
                )
            if d["account_scope"] == "household":
                raise ValueError(
                    "decisions[%s] is exception_granted so account_scope must be a single "
                    "account (%s); got 'household'."
                    % (ref, " or ".join(ACCOUNT_SCOPES[1:]))
                )
        elif kind == "no_change":
            if d["restriction_key"]:
                raise ValueError(
                    "decisions[%s] is no_change so restriction_key must be null." % ref
                )
        if kind != "no_change" and not d["restriction_key"]:
            raise ValueError(
                "decisions[%s] is %s so restriction_key is required; accepted values: %s."
                % (ref, kind, ", ".join(RESTRICTION_KEYS))
            )
        if d["effective_date"] and d["expiry_date"] and d["expiry_date"] <= d["effective_date"]:
            raise ValueError(
                "decisions[%s].expiry_date must be strictly after effective_date (%s); got %s."
                % (ref, d["effective_date"], d["expiry_date"])
            )
        if d["state"] == "superseded":
            replacement = decisions.get(d["superseded_by_decision_ref"] or "")
            if replacement is None or replacement["session_ref"] != d["session_ref"]:
                raise ValueError(
                    "decisions[%s] is superseded so superseded_by_decision_ref must name a "
                    "decision of the same session; got %r."
                    % (ref, d["superseded_by_decision_ref"])
                )
            if replacement["state"] != "active":
                raise ValueError(
                    "decisions[%s].superseded_by_decision_ref %r must itself be active."
                    % (ref, replacement["decision_ref"])
                )
            if not d["superseded_on"]:
                raise ValueError(
                    "decisions[%s] is superseded so superseded_on is required." % ref
                )
        if d["corrects_decision_ref"]:
            original = decisions.get(d["corrects_decision_ref"])
            if original is None or original["session_ref"] != d["session_ref"]:
                raise ValueError(
                    "decisions[%s].corrects_decision_ref %r must name a decision of the same "
                    "session." % (ref, d["corrects_decision_ref"])
                )
            if original["superseded_by_decision_ref"] != ref:
                raise ValueError(
                    "decisions[%s] corrects %r, which must record superseded_by_decision_ref "
                    "= %r." % (ref, d["corrects_decision_ref"], ref)
                )
        if d["commitment_ref"]:
            commitment = commitments.get(d["commitment_ref"])
            if commitment is None or commitment["decision_ref"] != ref:
                raise ValueError(
                    "decisions[%s].commitment_ref %r must name a commitment whose decision_ref "
                    "is this decision." % (ref, d["commitment_ref"])
                )

    for ref, c in commitments.items():
        if c["commitment_ref"] != ref:
            raise ValueError("commitments[%s].commitment_ref does not match its key." % ref)
        decision = decisions.get(c["decision_ref"])
        if decision is None:
            raise ValueError(
                "commitments[%s].decision_ref %r does not resolve to a stored decision."
                % (ref, c["decision_ref"])
            )
        if decision["session_ref"] != c["session_ref"]:
            raise ValueError(
                "commitments[%s].session_ref %r must match its decision's session %r."
                % (ref, c["session_ref"], decision["session_ref"])
            )
        if decision["commitment_ref"] != ref:
            raise ValueError(
                "commitments[%s]: decision %s must record commitment_ref = %r."
                % (ref, decision["decision_ref"], ref)
            )
        if c["due_date"] < decision["decided_on"]:
            raise ValueError(
                "commitments[%s].due_date %s must be at or after the decision's decided_on %s."
                % (ref, c["due_date"], decision["decided_on"])
            )
        if c["state"] == "open" and c["settled_on"]:
            raise ValueError(
                "commitments[%s] is open so settled_on must be null; got %r."
                % (ref, c["settled_on"])
            )
        if c["state"] != "open" and not c["settled_on"]:
            raise ValueError(
                "commitments[%s] is %s so settled_on must record the calendar date it left "
                "the open state." % (ref, c["state"])
            )
        if c["state"] == "satisfied" and not c["evidence_refs"]:
            raise ValueError(
                "commitments[%s] is satisfied so at least one evidence_refs pointer is "
                "required." % ref
            )
        if c["target_operator"] == "none" and c["target_value"] is not None:
            raise ValueError(
                "commitments[%s].target_value is only allowed when target_operator is "
                "at_most, at_least or exactly; operator is 'none'."
                % ref
            )
        if c["target_operator"] != "none" and c["target_value"] is None:
            raise ValueError(
                "commitments[%s].target_value is required when target_operator is %r."
                % (ref, c["target_operator"])
            )
        for entry in c["due_date_history"]:
            if entry["to"] < decision["decided_on"]:
                raise ValueError(
                    "commitments[%s].due_date_history to=%s must be at or after the decision's "
                    "decided_on %s." % (ref, entry["to"], decision["decided_on"])
                )
            if entry["changed_on"] < decision["decided_on"]:
                raise ValueError(
                    "commitments[%s].due_date_history changed_on=%s must be at or after the "
                    "decision's decided_on %s."
                    % (ref, entry["changed_on"], decision["decided_on"])
                )

    for ref, f in follow_ups.items():
        if f["follow_up_ref"] != ref:
            raise ValueError("follow_ups[%s].follow_up_ref does not match its key." % ref)
        session = sessions.get(f["session_ref"])
        if session is None:
            raise ValueError(
                "follow_ups[%s].session_ref %r does not resolve to a stored session."
                % (ref, f["session_ref"])
            )
        if session["state"] != "held":
            raise ValueError(
                "follow_ups[%s] points at session %s which is %r; follow-ups may only be "
                "attached to a held session." % (ref, f["session_ref"], session["state"])
            )
        target = f["attaches_to_ref"]
        if target != session["session_ref"]:
            owner_decision = decisions.get(target)
            owner_commitment = commitments.get(target)
            if owner_decision is not None:
                if owner_decision["session_ref"] != session["session_ref"]:
                    raise ValueError(
                        "follow_ups[%s].attaches_to_ref %r belongs to a different session." % (ref, target)
                    )
            elif owner_commitment is not None:
                if owner_commitment["session_ref"] != session["session_ref"]:
                    raise ValueError(
                        "follow_ups[%s].attaches_to_ref %r belongs to a different session." % (ref, target)
                    )
            else:
                raise ValueError(
                    "follow_ups[%s].attaches_to_ref %r must be the session_ref, a decision_ref "
                    "or a commitment_ref of that session." % (ref, target)
                )

    active_pairs = []
    for f in follow_ups.values():
        if f["state"] != "active":
            continue
        key = (f["session_ref"], f["evidence_system"], f["evidence_record_ref"])
        if key in active_pairs:
            raise ValueError(
                "follow_ups: %s record %r is attached more than once to session %s; attach a "
                "single active pointer per evidence record."
                % (f["evidence_system"], f["evidence_record_ref"], f["session_ref"])
            )
        active_pairs.append(key)

    for ref, prev in (before.get("sessions") or {}).items():
        row = sessions.get(ref)
        if row is None:
            continue
        for field in ("household_label", "client_name", "review_cycle", "scheduled_at", "chair_name", "recorded_at"):
            if prev[field] != row[field]:
                raise ValueError(
                    "sessions[%s].%s is immutable once the record exists; %r cannot become %r."
                    % (ref, field, prev[field], row[field])
                )
        if prev["state"] != "draft" and row["state"] != prev["state"]:
            raise ValueError(
                "sessions[%s] is %s and terminal; it cannot become %r."
                % (ref, prev["state"], row["state"])
            )

    for ref, prev in (before.get("decisions") or {}).items():
        row = decisions.get(ref)
        if row is None:
            continue
        for field in ("session_ref", "sequence", "decided_on", "recorded_at"):
            if prev[field] != row[field]:
                raise ValueError(
                    "decisions[%s].%s is immutable; %r cannot become %r."
                    % (ref, field, prev[field], row[field])
                )
        if prev["state"] == "superseded" and row["state"] != "superseded":
            raise ValueError(
                "decisions[%s] was superseded and has no path back to 'active'; record a new "
                "decision instead." % ref
            )

    for ref, prev in (before.get("commitments") or {}).items():
        row = commitments.get(ref)
        if row is None:
            continue
        if prev["state"] != "open" and row["state"] != prev["state"]:
            raise ValueError(
                "commitments[%s] is %s and terminal; it cannot become %r."
                % (ref, prev["state"], row["state"])
            )


DATABASE_SCHEMA = [
    Attendee,
    EvidenceRef,
    DueDateChange,
    ReviewSession,
    AgendaItem,
    Decision,
    Commitment,
    FollowUp,
    MainModel,
]


class AdvisorSessions:
    """Review coordinator's meeting-record desk for Fernwell Partners."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ internals
    def _session_or_error(self, cand: MainModel, session_ref: object):
        if _blank(session_ref):
            return None, _err(
                "invalid_argument",
                "session_ref must be a non-blank string such as SES-OKONKWO-2026-07-21; use "
                "list_review_sessions with client_query to find it.",
                "session_ref",
            )
        session = cand.sessions.get(session_ref)
        if session is None:
            return None, _err(
                "session_not_found",
                "No review session with session_ref %r; use list_review_sessions with "
                "client_query to find the household's records." % (session_ref,),
                "session_ref",
            )
        return session, None

    def _install(self, cand: MainModel) -> Optional[dict]:
        try:
            checked = MainModel(**cand.model_dump())
        except Exception as exc:
            return _err("invalid_state", "The resulting record would be invalid: %s" % exc)
        self.config = checked
        return None

    # ---------------------------------------------------------------------- tools
    @tool
    def open_review_session(
        self,
        household_label: str,
        client_name: str,
        review_cycle: str,
        scheduled_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        attendees: List[Dict[str, Optional[str]]],
    ) -> dict:
        """Open one quarterly client review record for a household in state draft.

        Creates the meeting record other desks cite: it returns the published
        session_ref derived from the household token and the America/Los_Angeles
        calendar date of scheduled_at. The record is editable and non-citable until
        close_review_session. No restriction value, limit, verdict, holding or summary
        text is accepted or stored.

        Args:
            household_label: Household name, e.g. "Okonkwo household"; households are
                matched by this label because the desks share no identifier scheme.
            client_name: Client full name, e.g. "Nadia Okonkwo", kept for discovery and
                cold readback.
            review_cycle: Cycle label, e.g. "Q3 2026"; only one draft session per
                household label and cycle may exist at a time.
            scheduled_at: RFC 3339 timestamp with a UTC offset giving the planned meeting
                instant, e.g. 2026-07-21T10:00:00-07:00; its Pacific calendar date becomes
                the decided_on of the session's decisions and part of session_ref.
            attendees: Non-empty list of {name, role, partstat?, attendance_note?}
                objects. role is one of chair, lead_advisor, client, review_coordinator,
                summary_steward, restrictions_officer, compliance_analyst, other; partstat
                is needs_action (default), accepted, declined or tentative; exactly one
                attendee must carry role chair.

        Returns:
            The draft session header with session_ref, state, chair_name, recorded_at and
            the attendee list with partstat; pass session_ref to record_agenda_item,
            record_decision and get_review_session.
        """
        for value, field in (
            (household_label, "household_label"),
            (client_name, "client_name"),
            (review_cycle, "review_cycle"),
        ):
            if _blank(value):
                return _err(
                    "invalid_argument",
                    "%s must be a non-blank string; got %r." % (field, value),
                    field,
                )
        try:
            scheduled = _parse_instant(scheduled_at, "scheduled_at")
        except ValueError as exc:
            return _err("invalid_timestamp", str(exc), "scheduled_at")

        if not isinstance(attendees, list) or not attendees:
            return _err(
                "attendees_required",
                "attendees must be a non-empty list of {name, role, partstat?, "
                "attendance_note?} objects; at least one attendee with role chair is "
                "required.",
                "attendees",
            )
        parsed_attendees: List[Attendee] = []
        names: List[str] = []
        allowed_keys = ("name", "role", "partstat", "attendance_note")
        for index, raw in enumerate(attendees):
            if not isinstance(raw, dict):
                return _err(
                    "invalid_attendee",
                    "attendees[%d] must be an object with keys %s."
                    % (index, ", ".join(allowed_keys)),
                    "attendees",
                )
            unknown = sorted(k for k in raw.keys() if k not in allowed_keys)
            if unknown:
                return _err(
                    "invalid_attendee",
                    "attendees[%d] carries unsupported keys %s; accepted keys are %s."
                    % (index, ", ".join(unknown), ", ".join(allowed_keys)),
                    "attendees",
                )
            name = raw.get("name")
            if _blank(name):
                return _err(
                    "invalid_attendee",
                    "attendees[%d].name must be a non-blank string; got %r." % (index, name),
                    "attendees",
                )
            if name in names:
                return _err(
                    "invalid_attendee",
                    "attendees[%d].name %r is listed twice; attendee names must be unique "
                    "within the session." % (index, name),
                    "attendees",
                )
            names.append(name)
            role = raw.get("role")
            if role not in ATTENDEE_ROLES:
                return _err(
                    "invalid_attendee",
                    "attendees[%d].role %r is not accepted; use one of %s."
                    % (index, role, ", ".join(ATTENDEE_ROLES)),
                    "attendees",
                )
            partstat = raw.get("partstat", "needs_action")
            if partstat not in PARTSTATS:
                return _err(
                    "invalid_attendee",
                    "attendees[%d].partstat %r is not accepted; use one of %s."
                    % (index, partstat, ", ".join(PARTSTATS)),
                    "attendees",
                )
            note = raw.get("attendance_note")
            if note is not None and not isinstance(note, str):
                return _err(
                    "invalid_attendee",
                    "attendees[%d].attendance_note must be a string or null." % index,
                    "attendees",
                )
            parsed_attendees.append(
                Attendee(name=name, role=role, partstat=partstat, attendance_note=note)
            )

        chairs = [a.name for a in parsed_attendees if a.role == "chair"]
        if len(chairs) != 1:
            return _err(
                "invalid_chair",
                "Exactly one attendee must carry role chair; found %d (%s). Cancelling a "
                "wrong record and opening the right one is the recovery path."
                % (len(chairs), ", ".join(chairs) or "none"),
                "attendees",
            )

        cand = self.config.model_copy(deep=True)
        wanted = (household_label.strip().casefold(), review_cycle.strip().casefold())
        for existing in cand.sessions.values():
            if existing.state != "draft":
                continue
            if (
                existing.household_label.strip().casefold(),
                existing.review_cycle.strip().casefold(),
            ) == wanted:
                return _err(
                    "session_exists",
                    "A draft session already exists for %s in %s: %s. Continue with it, or "
                    "cancel it and open a new one."
                    % (existing.household_label, existing.review_cycle, existing.session_ref),
                    "review_cycle",
                )

        base = "SES-%s-%s" % (
            _household_token(household_label),
            _la_date(scheduled).isoformat(),
        )
        session_ref = base
        suffix = 2
        while session_ref in cand.sessions:
            session_ref = "%s-%d" % (base, suffix)
            suffix += 1

        cand.sessions[session_ref] = ReviewSession(
            session_ref=session_ref,
            household_label=household_label,
            client_name=client_name,
            review_cycle=review_cycle,
            scheduled_at=scheduled_at,
            state="draft",
            chair_name=chairs[0],
            recorded_at=self.config.current_time,
            attendees=parsed_attendees,
        )
        failure = self._install(cand)
        if failure is not None:
            return failure
        return _header(self.config.sessions[session_ref])

    @tool
    def record_agenda_item(
        self,
        session_ref: str,
        source_system: AgendaSource,
        owner_record_ref: str,
        restriction_key: Optional[RestrictionKey] = None,
        account_scope: Optional[AccountScope] = None,
        cited_effective_date: Optional[str] = None,
        cited_expiry_date: Optional[str] = None,
        note: Optional[str] = None,
        supersedes_item_ref: Optional[str] = None,
    ) -> dict:
        """Append one reference-only agenda line to a draft review session.

        The line cites a record another desk owns by opaque id instead of copying it, so
        the agenda shows what was relied on without becoming a second copy of that
        content. The agenda freezes when the record closes: after close_review_session a
        late correction must be a follow-up or a corrected decision.

        Args:
            session_ref: Draft session, e.g. SES-OKONKWO-2026-07-21.
            source_system: Owning desk of the cited record: AdvisorDigest, AdvisorLimits
                or AdvisorTags. AdvisorChecks results are attached later as follow-ups.
            owner_record_ref: Opaque id at that desk (a digest revision id, a limits entry
                id or a tag pointer ref); stored verbatim and never dereferenced.
            restriction_key: Optional shared key the line is about: single_issuer_cap,
                sector_cap_utilities, liquidity_floor, leveraged_borrowing or
                excluded_issuers.
            account_scope: Optional shared account label: household, taxable brokerage or
                traditional IRA.
            cited_effective_date: Optional YYYY-MM-DD calendar date the cited entry takes
                effect, e.g. 2026-04-14.
            cited_expiry_date: Optional YYYY-MM-DD calendar date the cited entry lapses,
                e.g. 2026-09-30 for the IRA single-issuer exception; must be strictly after
                cited_effective_date when both are given.
            note: Optional coordinator framing of why the line is on the agenda; human
                prose, never a machine input to a peer.
            supersedes_item_ref: Optional item_ref of an active line on this same session
                that cited the wrong record; that line becomes retired and stays readable.

        Returns:
            The agenda line with item_ref, sequence, state and supersedes_item_ref; use
            item_ref with a later record_agenda_item to retire it.
        """
        cand = self.config.model_copy(deep=True)
        session, failure = self._session_or_error(cand, session_ref)
        if failure is not None:
            return failure
        if session.state != "draft":
            return _err(
                "agenda_locked",
                "Agenda items can only be recorded while the session is draft; %s is %s. "
                "Attach a follow-up or record a corrected decision instead."
                % (session.session_ref, session.state),
                "session_ref",
            )
        if source_system not in AGENDA_SOURCES:
            return _err(
                "invalid_argument",
                "source_system %r is not accepted; use one of %s."
                % (source_system, ", ".join(AGENDA_SOURCES)),
                "source_system",
            )
        if _blank(owner_record_ref):
            return _err(
                "invalid_argument",
                "owner_record_ref must be a non-blank string naming the peer record, e.g. "
                "LIM-OKONKWO-SIC-2026-06-18; got %r." % (owner_record_ref,),
                "owner_record_ref",
            )
        if restriction_key is not None and restriction_key not in RESTRICTION_KEYS:
            return _err(
                "invalid_argument",
                "restriction_key %r is not accepted; use one of %s."
                % (restriction_key, ", ".join(RESTRICTION_KEYS)),
                "restriction_key",
            )
        if account_scope is not None and account_scope not in ACCOUNT_SCOPES:
            return _err(
                "invalid_argument",
                "account_scope %r is not accepted; use one of %s."
                % (account_scope, ", ".join(ACCOUNT_SCOPES)),
                "account_scope",
            )
        try:
            if cited_effective_date is not None:
                _parse_date(cited_effective_date, "cited_effective_date")
            if cited_expiry_date is not None:
                _parse_date(cited_expiry_date, "cited_expiry_date")
        except ValueError as exc:
            return _err("invalid_date", str(exc), "cited_expiry_date")
        if cited_effective_date is not None and cited_expiry_date is not None:
            if cited_expiry_date <= cited_effective_date:
                return _err(
                    "invalid_argument",
                    "cited_expiry_date %s must be strictly after cited_effective_date %s."
                    % (cited_expiry_date, cited_effective_date),
                    "cited_expiry_date",
                )
        if note is not None and not isinstance(note, str):
            return _err(
                "invalid_argument", "note must be a string or null.", "note"
            )

        retired_ref = None
        if supersedes_item_ref is not None:
            previous = cand.agenda_items.get(supersedes_item_ref)
            if previous is None or previous.session_ref != session.session_ref:
                return _err(
                    "item_not_found",
                    "supersedes_item_ref %r must name an agenda line of session %s."
                    % (supersedes_item_ref, session.session_ref),
                    "supersedes_item_ref",
                )
            if previous.state != "active":
                return _err(
                    "item_not_active",
                    "supersedes_item_ref %r is already %r and cannot be superseded again; "
                    "name the active line that cited the wrong record."
                    % (supersedes_item_ref, previous.state),
                    "supersedes_item_ref",
                )
            retired_ref = supersedes_item_ref

        siblings = [i for i in cand.agenda_items.values() if i.session_ref == session.session_ref]
        sequence = max([i.sequence for i in siblings], default=0) + 1
        item_ref = _next_ref(
            "AGD-%s-%s"
            % (
                _household_token(session.household_label),
                _decided_on(session).replace("-", "-"),
            ),
            cand.agenda_items.keys(),
        )

        if retired_ref is not None:
            previous = cand.agenda_items[retired_ref]
            retired = previous.model_copy(deep=True)
            retired.state = "retired"
            cand.agenda_items[retired_ref] = retired

        cand.agenda_items[item_ref] = AgendaItem(
            item_ref=item_ref,
            session_ref=session.session_ref,
            sequence=sequence,
            source_system=source_system,
            owner_record_ref=owner_record_ref,
            restriction_key=restriction_key,
            account_scope=account_scope,
            cited_effective_date=cited_effective_date,
            cited_expiry_date=cited_expiry_date,
            note=note,
            state="active",
            supersedes_item_ref=retired_ref,
        )
        failure = self._install(cand)
        if failure is not None:
            return failure
        return _agenda_out(self.config.agenda_items[item_ref])

    @tool
    def record_decision(
        self,
        session_ref: str,
        decision_type: DecisionType,
        account_scope: AccountScope,
        minute_wording: str,
        restriction_key: Optional[RestrictionKey] = None,
        effective_date: Optional[str] = None,
        expiry_date: Optional[str] = None,
        evidence_refs: Optional[List[Dict[str, str]]] = None,
        corrects_decision_ref: Optional[str] = None,
        commitment: Optional[Dict[str, Scalar]] = None,
    ) -> dict:
        """Record one typed decision the client took, optionally with its dated commitment.

        Durable changes and one-meeting exceptions stay typed apart: a durable_change
        carries an effective_date and never an expiry_date, while an exception_granted
        carries both with expiry strictly after effective and a single account scope, so
        the exception lapses by date at the restriction register with no further session.
        The decision is citable by peers only once its session is held.

        Args:
            session_ref: Session that produced the decision; must be draft or held.
            decision_type: durable_change, exception_granted, exception_declined,
                exception_kept, revocation or no_change.
            account_scope: household, taxable brokerage or traditional IRA;
                exception_granted must name a single account, never household.
            minute_wording: The coordinator's minute, which may quote spoken figures; kept
                for attribution only and never an authoritative limit or verdict.
            restriction_key: Shared key: single_issuer_cap, sector_cap_utilities,
                liquidity_floor, leveraged_borrowing or excluded_issuers. Required for every
                type except no_change, where it must be omitted.
            effective_date: YYYY-MM-DD calendar date the decision takes effect; required for
                durable_change and exception_granted.
            expiry_date: YYYY-MM-DD calendar date a one-meeting exception lapses; required
                for exception_granted and forbidden for durable_change.
            evidence_refs: Optional opaque pointers relied on, each {system, record_ref}
                with system AdvisoryDigest, AdvisorLimits, AdvisorTags or AdvisorChecks.
            corrects_decision_ref: Optional active decision_ref of the same session that this
                decision replaces; the original becomes superseded and its open commitment
                is superseded, while every other row is untouched.
            commitment: Optional undertaking created by this decision: {action,
                subject_label, account_scope?, target_operator?, target_value?, target_unit?,
                due_date, owner_name, owner_role}. action is trim_position,
                confirm_restriction, provide_document or obtain_advice; target_operator is
                at_most, at_least, exactly or none; target_unit is
                percent_of_account_market_value, usd_amount or none; due_date is a YYYY-MM-DD
                date at or after the meeting date.

        Returns:
            The decision with decision_ref, sequence, decided_on, state, citable and
            commitment_ref, plus the created commitment object when one was supplied; cite
            decision_ref as the source of an amendment.
        """
        cand = self.config.model_copy(deep=True)
        session, failure = self._session_or_error(cand, session_ref)
        if failure is not None:
            return failure
        if session.state == "cancelled":
            return _err(
                "session_cancelled",
                "Session %s is cancelled and accepts no decisions; open a new session for the "
                "household instead." % session.session_ref,
                "session_ref",
            )
        if decision_type not in DECISION_TYPES:
            return _err(
                "invalid_argument",
                "decision_type %r is not accepted; use one of %s."
                % (decision_type, ", ".join(DECISION_TYPES)),
                "decision_type",
            )
        if account_scope not in ACCOUNT_SCOPES:
            return _err(
                "invalid_argument",
                "account_scope %r is not accepted; use one of %s."
                % (account_scope, ", ".join(ACCOUNT_SCOPES)),
                "account_scope",
            )
        if not isinstance(minute_wording, str):
            return _err(
                "invalid_argument", "minute_wording must be a string.", "minute_wording"
            )
        if restriction_key is not None and restriction_key not in RESTRICTION_KEYS:
            return _err(
                "invalid_argument",
                "restriction_key %r is not accepted; use one of %s."
                % (restriction_key, ", ".join(RESTRICTION_KEYS)),
                "restriction_key",
            )
        if decision_type == "no_change":
            if restriction_key is not None:
                return _err(
                    "invalid_argument",
                    "no_change records an explicit non-decision, so restriction_key must be "
                    "omitted; got %r." % (restriction_key,),
                    "restriction_key",
                )
        elif restriction_key is None:
            return _err(
                "invalid_argument",
                "restriction_key is required for %s; use one of %s."
                % (decision_type, ", ".join(RESTRICTION_KEYS)),
                "restriction_key",
            )
        try:
            if effective_date is not None:
                _parse_date(effective_date, "effective_date")
            if expiry_date is not None:
                _parse_date(expiry_date, "expiry_date")
        except ValueError as exc:
            return _err("invalid_date", str(exc), "expiry_date")
        if decision_type == "durable_change" and expiry_date is not None:
            return _err(
                "invalid_durable_change",
                "durable_change governs until amended, so expiry_date must be omitted; record "
                "a dated window as exception_granted instead.",
                "expiry_date",
            )
        if decision_type == "durable_change" and effective_date is None:
            return _err(
                "invalid_durable_change",
                "durable_change requires effective_date, the YYYY-MM-DD date the new value "
                "governs from.",
                "effective_date",
            )
        if decision_type == "exception_granted":
            if effective_date is None or expiry_date is None:
                return _err(
                    "invalid_exception_window",
                    "exception_granted requires expiry_date strictly after effective_date and a "
                    "single account scope.",
                    "expiry_date",
                )
            if expiry_date <= effective_date:
                return _err(
                    "invalid_exception_window",
                    "exception_granted requires expiry_date strictly after effective_date and a "
                    "single account scope; got effective %s and expiry %s."
                    % (effective_date, expiry_date),
                    "expiry_date",
                )
            if account_scope == "household":
                return _err(
                    "invalid_exception_window",
                    "exception_granted requires expiry_date strictly after effective_date and a "
                    "single account scope; household is not accepted.",
                    "account_scope",
                )
        if effective_date is not None and expiry_date is not None:
            if expiry_date <= effective_date:
                return _err(
                    "invalid_exception_window",
                    "expiry_date %s must be strictly after effective_date %s."
                    % (expiry_date, effective_date),
                    "expiry_date",
                )

        parsed_evidence: List[EvidenceRef] = []
        if evidence_refs is not None:
            if not isinstance(evidence_refs, list):
                return _err(
                    "invalid_evidence",
                    "evidence_refs must be a list of {system, record_ref} objects.",
                    "evidence_refs",
                )
            for index, raw in enumerate(evidence_refs):
                if not isinstance(raw, dict) or sorted(raw.keys()) != ["record_ref", "system"]:
                    return _err(
                        "invalid_evidence",
                        "evidence_refs[%d] must be exactly {system, record_ref}." % index,
                        "evidence_refs",
                    )
                if raw["system"] not in EVIDENCE_SYSTEMS:
                    return _err(
                        "invalid_evidence",
                        "evidence_refs[%d].system %r is not accepted; use one of %s."
                        % (index, raw["system"], ", ".join(EVIDENCE_SYSTEMS)),
                        "evidence_refs",
                    )
                if _blank(raw["record_ref"]):
                    return _err(
                        "invalid_evidence",
                        "evidence_refs[%d].record_ref must be a non-blank opaque id." % index,
                        "evidence_refs",
                    )
                parsed_evidence.append(
                    EvidenceRef(system=raw["system"], record_ref=raw["record_ref"])
                )

        original = None
        if corrects_decision_ref is not None:
            original = cand.decisions.get(corrects_decision_ref)
            if original is None or original.session_ref != session.session_ref:
                return _err(
                    "decision_not_found",
                    "corrects_decision_ref %r must name a decision of session %s."
                    % (corrects_decision_ref, session.session_ref),
                    "corrects_decision_ref",
                )
            if original.state != "active":
                return _err(
                    "decision_not_active",
                    "corrects_decision_ref %r is already %r; correct the active replacement "
                    "instead." % (corrects_decision_ref, original.state),
                    "corrects_decision_ref",
                )

        decided_on = _decided_on(session)
        token = _household_token(session.household_label)

        parsed_commitment = None
        if commitment is not None:
            if not isinstance(commitment, dict):
                return _err(
                    "invalid_commitment",
                    "commitment must be an object with action, subject_label, due_date, "
                    "owner_name and owner_role.",
                    "commitment",
                )
            allowed = (
                "action",
                "subject_label",
                "account_scope",
                "target_operator",
                "target_value",
                "target_unit",
                "due_date",
                "owner_name",
                "owner_role",
            )
            unknown = sorted(k for k in commitment.keys() if k not in allowed)
            if unknown:
                return _err(
                    "invalid_commitment",
                    "commitment carries unsupported keys %s; accepted keys are %s."
                    % (", ".join(unknown), ", ".join(allowed)),
                    "commitment",
                )
            action = commitment.get("action")
            if action not in COMMITMENT_ACTIONS:
                return _err(
                    "invalid_commitment",
                    "commitment.action %r is not accepted; use one of %s."
                    % (action, ", ".join(COMMITMENT_ACTIONS)),
                    "commitment",
                )
            if _blank(commitment.get("subject_label")):
                return _err(
                    "invalid_commitment",
                    "commitment.subject_label must be a non-blank string, e.g. "
                    "\"Alder Ridge Utilities\".",
                    "commitment",
                )
            scope = commitment.get("account_scope", account_scope)
            if scope not in ACCOUNT_SCOPES:
                return _err(
                    "invalid_commitment",
                    "commitment.account_scope %r is not accepted; use one of %s."
                    % (scope, ", ".join(ACCOUNT_SCOPES)),
                    "commitment",
                )
            operator = commitment.get("target_operator", "none")
            if operator not in TARGET_OPERATORS:
                return _err(
                    "invalid_commitment",
                    "commitment.target_operator %r is not accepted; use one of %s."
                    % (operator, ", ".join(TARGET_OPERATORS)),
                    "commitment",
                )
            unit = commitment.get("target_unit", "none")
            if unit not in TARGET_UNITS:
                return _err(
                    "invalid_commitment",
                    "commitment.target_unit %r is not accepted; use one of %s."
                    % (unit, ", ".join(TARGET_UNITS)),
                    "commitment",
                )
            target_value = commitment.get("target_value")
            if target_value is not None:
                if isinstance(target_value, bool) or not isinstance(target_value, (int, float)):
                    return _err(
                        "invalid_commitment",
                        "commitment.target_value must be a finite number; got %r."
                        % (target_value,),
                        "commitment",
                    )
                if isinstance(target_value, float) and not math.isfinite(target_value):
                    return _err(
                        "invalid_commitment",
                        "commitment.target_value must be a finite number; got %r."
                        % (target_value,),
                        "commitment",
                    )
            if operator == "none" and target_value is not None:
                return _err(
                    "invalid_commitment",
                    "commitment.target_value is only allowed when target_operator is at_most, "
                    "at_least or exactly.",
                    "commitment",
                )
            if operator != "none" and target_value is None:
                return _err(
                    "invalid_commitment",
                    "commitment.target_value is required when target_operator is %r."
                    % (operator,),
                    "commitment",
                )
            if operator != "none" and unit == "none":
                return _err(
                    "invalid_commitment",
                    "commitment.target_unit is required when target_operator is %r; use "
                    "percent_of_account_market_value or usd_amount." % (operator,),
                    "commitment",
                )
            if operator == "none" and unit != "none":
                return _err(
                    "invalid_commitment",
                    "commitment.target_unit is only meaningful with a target_operator; set the "
                    "operator to at_most, at_least or exactly.",
                    "commitment",
                )
            try:
                due = _parse_date(commitment.get("due_date"), "commitment.due_date")
            except ValueError as exc:
                return _err("invalid_date", str(exc), "commitment")
            if due.isoformat() < decided_on:
                return _err(
                    "invalid_commitment",
                    "commitment.due_date %s must be at or after the meeting date %s."
                    % (due.isoformat(), decided_on),
                    "commitment",
                )
            if _blank(commitment.get("owner_name")) or _blank(commitment.get("owner_role")):
                return _err(
                    "invalid_commitment",
                    "commitment.owner_name and commitment.owner_role must be non-blank strings.",
                    "commitment",
                )
            parsed_commitment = Commitment(
                commitment_ref="pending",
                session_ref=session.session_ref,
                decision_ref="pending",
                action=action,
                subject_label=commitment["subject_label"],
                account_scope=scope,
                target_operator=operator,
                target_value=target_value,
                target_unit=unit,
                due_date=due.isoformat(),
                owner_name=commitment["owner_name"],
                owner_role=commitment["owner_role"],
                state="open",
            )

        decision_ref = _next_ref(
            "DEC-%s-%s" % (token, decided_on), cand.decisions.keys()
        )
        siblings = [d for d in cand.decisions.values() if d.session_ref == session.session_ref]
        sequence = max([d.sequence for d in siblings], default=0) + 1

        commitment_ref = None
        if parsed_commitment is not None:
            commitment_ref = _next_ref(
                "CMT-%s-%s" % (token, decided_on), cand.commitments.keys()
            )

        if original is not None:
            correction_on = _la_date(
                _parse_instant(self.config.current_time, "current_time")
            ).isoformat()
            replacement = original.model_copy(deep=True)
            replacement.state = "superseded"
            replacement.superseded_by_decision_ref = decision_ref
            replacement.superseded_on = correction_on
            cand.decisions[original.decision_ref] = replacement
            if original.commitment_ref:
                prior = cand.commitments.get(original.commitment_ref)
                if prior is not None and prior.state == "open":
                    closed = prior.model_copy(deep=True)
                    closed.state = "superseded"
                    closed.settled_on = correction_on
                    closed.outcome_note = (
                        "Superseded by corrected decision %s." % decision_ref
                    )
                    cand.commitments[closed.commitment_ref] = closed

        if parsed_commitment is not None:
            parsed_commitment.commitment_ref = commitment_ref
            parsed_commitment.decision_ref = decision_ref
            cand.commitments[commitment_ref] = parsed_commitment

        cand.decisions[decision_ref] = Decision(
            decision_ref=decision_ref,
            session_ref=session.session_ref,
            sequence=sequence,
            decision_type=decision_type,
            restriction_key=restriction_key,
            account_scope=account_scope,
            effective_date=effective_date,
            expiry_date=expiry_date,
            minute_wording=minute_wording,
            evidence_refs=parsed_evidence,
            decided_on=decided_on,
            recorded_at=self.config.current_time,
            state="active",
            corrects_decision_ref=corrects_decision_ref,
            commitment_ref=commitment_ref,
        )
        failure = self._install(cand)
        if failure is not None:
            return failure

        fresh = self.config.decisions[decision_ref]
        out = _decision_out(fresh, self.config.sessions[fresh.session_ref].state)
        out["commitment"] = (
            _commitment_out(self.config.commitments[commitment_ref])
            if commitment_ref
            else None
        )
        return out

    @tool
    def close_review_session(
        self,
        session_ref: str,
        outcome: Literal["held", "cancelled"],
        held_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        cancellation_reason: Optional[str] = None,
        attendance_updates: Optional[List[Dict[str, Optional[str]]]] = None,
    ) -> dict:
        """Terminally close a draft review session as held or cancelled.

        Closing as held records the final attendance and is the only operation that makes
        the session's active decisions citable, so a peer can cite a decision_ref as the
        source of a restriction amendment. Closing as cancelled needs a reason and is never
        citable; the record stays readable as history. No later call reopens either.

        Args:
            session_ref: Draft session to close, e.g. SES-OKONKWO-2026-07-21.
            outcome: held when the meeting happened, cancelled when the record is void.
            held_at: Optional RFC 3339 offset instant the meeting ended; defaults to the
                current clock. It must be at or after scheduled_at and never after the
                current clock. Ignored for cancelled.
            cancellation_reason: Why the session is cancelled, e.g. "Draft opened against
                the wrong household label"; required for outcome cancelled.
            attendance_updates: Optional final attendance, each {name, partstat,
                attendance_note?}; name must match an attendee of this session and partstat
                is needs_action, accepted, declined or tentative. Attendees not listed keep
                their current partstat.

        Returns:
            The closed session header with state, held_at or cancelled_at, final attendees,
            citable_decision_refs and open_commitment_count; peers cite the listed
            decision_refs.
        """
        cand = self.config.model_copy(deep=True)
        session, failure = self._session_or_error(cand, session_ref)
        if failure is not None:
            return failure
        if session.state != "draft":
            return _err(
                "session_already_closed",
                "Session %s is already %s and is terminal; open a new session instead of "
                "reopening it." % (session.session_ref, session.state),
                "session_ref",
            )
        if outcome not in ("held", "cancelled"):
            return _err(
                "invalid_argument",
                "outcome %r is not accepted; use held or cancelled." % (outcome,),
                "outcome",
            )

        updated = session.model_copy(deep=True)
        if attendance_updates is not None:
            if not isinstance(attendance_updates, list):
                return _err(
                    "invalid_attendance",
                    "attendance_updates must be a list of {name, partstat, attendance_note?} "
                    "objects.",
                    "attendance_updates",
                )
            allowed = ("name", "partstat", "attendance_note")
            for index, raw in enumerate(attendance_updates):
                if not isinstance(raw, dict):
                    return _err(
                        "invalid_attendance",
                        "attendance_updates[%d] must be an object with keys %s."
                        % (index, ", ".join(allowed)),
                        "attendance_updates",
                    )
                unknown = sorted(k for k in raw.keys() if k not in allowed)
                if unknown:
                    return _err(
                        "invalid_attendance",
                        "attendance_updates[%d] carries unsupported keys %s; accepted keys are "
                        "%s." % (index, ", ".join(unknown), ", ".join(allowed)),
                        "attendance_updates",
                    )
                if raw.get("partstat") not in PARTSTATS:
                    return _err(
                        "invalid_attendance",
                        "attendance_updates[%d].partstat %r is not accepted; use one of %s."
                        % (index, raw.get("partstat"), ", ".join(PARTSTATS)),
                        "attendance_updates",
                    )
                note = raw.get("attendance_note")
                if note is not None and not isinstance(note, str):
                    return _err(
                        "invalid_attendance",
                        "attendance_updates[%d].attendance_note must be a string or null."
                        % index,
                        "attendance_updates",
                    )
                match = None
                for attendee in updated.attendees:
                    if attendee.name == raw.get("name"):
                        match = attendee
                        break
                if match is None:
                    return _err(
                        "attendee_not_found",
                        "attendance_updates[%d].name %r is not an attendee of %s; invited "
                        "names are %s."
                        % (
                            index,
                            raw.get("name"),
                            session.session_ref,
                            ", ".join(a.name for a in session.attendees),
                        ),
                        "attendance_updates",
                    )
                match.partstat = raw["partstat"]
                if note is not None:
                    match.attendance_note = note

        if outcome == "held":
            active_items = [
                i
                for i in cand.agenda_items.values()
                if i.session_ref == session.session_ref and i.state == "active"
            ]
            active_decisions = [
                d
                for d in cand.decisions.values()
                if d.session_ref == session.session_ref and d.state == "active"
            ]
            if not active_items or not active_decisions:
                return _err(
                    "empty_record",
                    "Session %s cannot be closed as held: it needs at least one active agenda "
                    "item and one active decision (agenda %d, decisions %d). Record them "
                    "while the session is draft."
                    % (session.session_ref, len(active_items), len(active_decisions)),
                    "session_ref",
                )
            reference = held_at if held_at is not None else self.config.current_time
            try:
                closed_at = _parse_instant(reference, "held_at")
                scheduled = _parse_instant(session.scheduled_at, "scheduled_at")
                clock = _parse_instant(self.config.current_time, "current_time")
            except ValueError as exc:
                return _err("invalid_timestamp", str(exc), "held_at")
            if closed_at < scheduled or closed_at > clock:
                return _err(
                    "held_at_out_of_range",
                    "held_at %s must be at or after scheduled_at %s and not after the current "
                    "clock %s; the record can only be closed as held once the meeting is due."
                    % (reference, session.scheduled_at, self.config.current_time),
                    "held_at",
                )
            updated.state = "held"
            updated.held_at = reference
        else:
            if _blank(cancellation_reason):
                return _err(
                    "cancellation_reason_required",
                    "outcome cancelled requires a non-blank cancellation_reason, e.g. "
                    "\"Draft opened against the wrong household label\".",
                    "cancellation_reason",
                )
            updated.state = "cancelled"
            updated.cancelled_at = self.config.current_time
            updated.cancellation_reason = cancellation_reason

        cand.sessions[session.session_ref] = updated
        failure = self._install(cand)
        if failure is not None:
            return failure

        fresh = self.config.sessions[session.session_ref]
        out = _header(fresh)
        out["citable_decision_refs"] = _citable_decision_refs(
            self.config, fresh.session_ref, fresh.state
        )
        out["open_commitment_count"] = _open_commitment_count(
            self.config, fresh.session_ref, fresh.state
        )
        return out

    @tool
    def attach_follow_up(
        self,
        session_ref: str,
        evidence_system: EvidenceSystem,
        evidence_record_ref: str,
        attaches_to_ref: str,
        note: Optional[str] = None,
        supersedes_follow_up_ref: Optional[str] = None,
    ) -> dict:
        """Attach a peer's post-meeting result to a held session as an opaque pointer.

        The pointer keeps a check result, accepted summary revision or register entry
        attached to the session, a decision or a commitment without this desk copying a
        verdict, limit or summary text. A wrong pointer is replaced by a new follow-up that
        names supersedes_follow_up_ref; the earlier one becomes retracted and is never
        citable.

        Args:
            session_ref: Held session receiving the evidence, e.g. SES-OKONKWO-2026-07-21.
            evidence_system: Desk that owns the pointed-at record: AdvisorChecks,
                AdvisorDigest, AdvisorLimits or AdvisorTags.
            evidence_record_ref: Opaque id at that desk, e.g. "CHK-OKONKWO-2026-07-17" for a
                per-key check result; stored verbatim and confirmed at the owning desk.
            attaches_to_ref: The session_ref itself, or a decision_ref or commitment_ref of
                this same session that the evidence supports.
            note: Optional coordinator prose about why the result matters;
                non-authoritative and never a machine input to a peer.
            supersedes_follow_up_ref: Optional follow_up_ref of an active pointer on this
                session that named the wrong record; it becomes retracted.

        Returns:
            The follow-up pointer with follow_up_ref, attaches_to_ref, attached_at and
            state; a later attach_follow_up can retract it by that ref.
        """
        cand = self.config.model_copy(deep=True)
        session, failure = self._session_or_error(cand, session_ref)
        if failure is not None:
            return failure
        if session.state != "held":
            return _err(
                "session_not_held",
                "Follow-ups may only be attached to a held session; %s is %s. Close it with "
                "close_review_session first." % (session.session_ref, session.state),
                "session_ref",
            )
        if evidence_system not in EVIDENCE_SYSTEMS:
            return _err(
                "invalid_argument",
                "evidence_system %r is not accepted; use one of %s."
                % (evidence_system, ", ".join(EVIDENCE_SYSTEMS)),
                "evidence_system",
            )
        if _blank(evidence_record_ref):
            return _err(
                "invalid_argument",
                "evidence_record_ref must be a non-blank opaque id at the owning desk; got "
                "%r." % (evidence_record_ref,),
                "evidence_record_ref",
            )
        if note is not None and not isinstance(note, str):
            return _err("invalid_argument", "note must be a string or null.", "note")

        if _blank(attaches_to_ref):
            return _err(
                "attaches_to_not_found",
                "attaches_to_ref must be this session_ref, one of its decision_refs or one of "
                "its commitment_refs.",
                "attaches_to_ref",
            )
        if attaches_to_ref != session.session_ref:
            target_decision = cand.decisions.get(attaches_to_ref)
            target_commitment = cand.commitments.get(attaches_to_ref)
            if target_decision is not None:
                if target_decision.session_ref != session.session_ref:
                    return _err(
                        "attaches_to_not_found",
                        "attaches_to_ref %r belongs to session %s, not %s."
                        % (
                            attaches_to_ref,
                            target_decision.session_ref,
                            session.session_ref,
                        ),
                        "attaches_to_ref",
                    )
            elif target_commitment is not None:
                if target_commitment.session_ref != session.session_ref:
                    return _err(
                        "attaches_to_not_found",
                        "attaches_to_ref %r belongs to session %s, not %s."
                        % (
                            attaches_to_ref,
                            target_commitment.session_ref,
                            session.session_ref,
                        ),
                        "attaches_to_ref",
                    )
            else:
                return _err(
                    "attaches_to_not_found",
                    "attaches_to_ref %r is neither session %s, a decision_ref nor a "
                    "commitment_ref of it; read the record with get_review_session."
                    % (attaches_to_ref, session.session_ref),
                    "attaches_to_ref",
                )

        if supersedes_follow_up_ref is not None:
            previous = cand.follow_ups.get(supersedes_follow_up_ref)
            if previous is None or previous.session_ref != session.session_ref:
                return _err(
                    "follow_up_not_found",
                    "supersedes_follow_up_ref %r must name a follow-up of session %s."
                    % (supersedes_follow_up_ref, session.session_ref),
                    "supersedes_follow_up_ref",
                )
            if previous.state != "active":
                return _err(
                    "follow_up_not_active",
                    "supersedes_follow_up_ref %r is already %r; name the active pointer that "
                    "recorded the wrong evidence."
                    % (supersedes_follow_up_ref, previous.state),
                    "supersedes_follow_up_ref",
                )
            retired = previous.model_copy(deep=True)
            retired.state = "retracted"
            cand.follow_ups[retired.follow_up_ref] = retired

        for existing in cand.follow_ups.values():
            if existing.session_ref != session.session_ref or existing.state != "active":
                continue
            if (
                existing.evidence_system == evidence_system
                and existing.evidence_record_ref == evidence_record_ref
            ):
                return _err(
                    "evidence_already_attached",
                    "%s record %r is already attached to this session as %s; retract that "
                    "pointer first if it named the wrong record."
                    % (evidence_system, evidence_record_ref, existing.follow_up_ref),
                    "evidence_record_ref",
                )

        follow_up_ref = _next_ref(
            "FUP-%s-%s"
            % (_household_token(session.household_label), _decided_on(session)),
            cand.follow_ups.keys(),
        )
        cand.follow_ups[follow_up_ref] = FollowUp(
            follow_up_ref=follow_up_ref,
            session_ref=session.session_ref,
            evidence_system=evidence_system,
            evidence_record_ref=evidence_record_ref,
            attaches_to_ref=attaches_to_ref,
            note=note,
            attached_at=self.config.current_time,
            state="active",
            supersedes_follow_up_ref=supersedes_follow_up_ref,
        )
        failure = self._install(cand)
        if failure is not None:
            return failure
        return _follow_up_out(self.config.follow_ups[follow_up_ref])

    @tool
    def amend_commitment(
        self,
        commitment_ref: str,
        state: Optional[
            Literal["satisfied", "waived", "superseded", "cancelled"]
        ] = None,
        due_date: Optional[str] = None,
        reason: Optional[str] = None,
        outcome_note: Optional[str] = None,
        evidence_ref: Optional[Dict[str, str]] = None,
    ) -> dict:
        """Settle or correct a dated client undertaking; unaffected rows are untouched.

        Only an open commitment of a session held and already met on the current date can be
        settled or re-dated: an obligation from a future meeting is refused with
        commitment_not_live. A non-open commitment is terminal and never reopened. Marking a
        commitment satisfied requires an opaque evidence pointer, because the proof itself
        stays at the owning desk. A due-date correction appends a history entry and does not
        change the open or closed state.

        Args:
            commitment_ref: Commitment to amend, e.g. CMT-OKONKWO-2026-07-21-01, read from a
                session record.
            state: Optional terminal state: satisfied, waived, superseded or cancelled.
            due_date: Optional corrected YYYY-MM-DD due date, at or after the meeting date of
                the decision that created the undertaking.
            reason: Required when due_date is corrected; recorded in due_date_history next to
                the old and new dates.
            outcome_note: Optional explanation of the settlement, e.g. "IRA Alder Ridge
                trimmed to the committed level; check result attached".
            evidence_ref: Required for state satisfied: {system, record_ref} pointing at the
                proof, with system AdvisorChecks, AdvisorDigest, AdvisorLimits or
                AdvisorTags.

        Returns:
            The commitment with state, settled_on, outcome_note, evidence_refs and the full
            due_date_history; the session's other decisions and commitments are unchanged.
        """
        cand = self.config.model_copy(deep=True)
        if _blank(commitment_ref):
            return _err(
                "invalid_argument",
                "commitment_ref must be a non-blank string such as "
                "CMT-OKONKWO-2026-07-21-01; read it with get_review_session.",
                "commitment_ref",
            )
        commitment = cand.commitments.get(commitment_ref)
        if commitment is None:
            return _err(
                "commitment_not_found",
                "No commitment with commitment_ref %r; read the session record with "
                "get_review_session to list its commitments." % (commitment_ref,),
                "commitment_ref",
            )
        if state is None and due_date is None:
            return _err(
                "nothing_to_amend",
                "Supply state, due_date or both; nothing was requested for %s."
                % commitment.commitment_ref,
                "state",
            )
        if state is not None and state not in COMMITMENT_STATES:
            return _err(
                "invalid_argument",
                "state %r is not accepted; use one of satisfied, waived, superseded or "
                "cancelled." % (state,),
                "state",
            )
        if state is not None and state == "open":
            return _err(
                "invalid_argument", "An open commitment cannot be reopened.", "state"
            )
        decision = cand.decisions.get(commitment.decision_ref)
        if decision is None:
            return _err(
                "decision_not_found",
                "Commitment %s references decision %r which is not stored."
                % (commitment.commitment_ref, commitment.decision_ref),
                "commitment_ref",
            )
        if commitment.state != "open":
            return _err(
                "commitment_not_open",
                "%s is %s and cannot be reopened or re-settled; record a new decision with a "
                "new commitment instead."
                % (commitment.commitment_ref, commitment.state),
                "state" if state is not None else "due_date",
            )
        owning_session = cand.sessions.get(decision.session_ref)
        today = _la_date(
            _parse_instant(self.config.current_time, "current_time")
        ).isoformat()
        if owning_session is None or owning_session.state != "held":
            return _err(
                "commitment_not_live",
                "%s was created by decision %s on session %s, which is %s; an undertaking "
                "becomes a live obligation only once its session is held. Close the session "
                "with close_review_session first."
                % (
                    commitment.commitment_ref,
                    decision.decision_ref,
                    decision.session_ref,
                    owning_session.state if owning_session is not None else "missing",
                ),
                "commitment_ref",
            )
        if today < decision.decided_on:
            return _err(
                "commitment_not_live",
                "%s arises from the meeting on %s but the current date is %s; an obligation "
                "cannot be settled or re-dated before the meeting that created it."
                % (commitment.commitment_ref, decision.decided_on, today),
                "commitment_ref",
            )

        parsed_evidence = None
        if evidence_ref is not None:
            if not isinstance(evidence_ref, dict) or sorted(evidence_ref.keys()) != [
                "record_ref",
                "system",
            ]:
                return _err(
                    "invalid_evidence",
                    "evidence_ref must be exactly {system, record_ref}.",
                    "evidence_ref",
                )
            if evidence_ref["system"] not in EVIDENCE_SYSTEMS:
                return _err(
                    "invalid_evidence",
                    "evidence_ref.system %r is not accepted; use one of %s."
                    % (evidence_ref["system"], ", ".join(EVIDENCE_SYSTEMS)),
                    "evidence_ref",
                )
            if _blank(evidence_ref["record_ref"]):
                return _err(
                    "invalid_evidence",
                    "evidence_ref.record_ref must be a non-blank opaque id at the owning desk.",
                    "evidence_ref",
                )
            parsed_evidence = EvidenceRef(
                system=evidence_ref["system"], record_ref=evidence_ref["record_ref"]
            )
        if state == "satisfied" and parsed_evidence is None:
            return _err(
                "evidence_required",
                "state satisfied requires an evidence_ref pointer to the proof at the owning "
                "desk, e.g. {system: \"AdvisorChecks\", record_ref: "
                "\"CHK-OKONKWO-2026-09-14\".",
                "evidence_ref",
            )

        corrected = None
        if due_date is not None:
            try:
                parsed_due = _parse_date(due_date, "due_date")
            except ValueError as exc:
                return _err("invalid_date", str(exc), "due_date")
            if parsed_due.isoformat() < decision.decided_on:
                return _err(
                    "invalid_date",
                    "due_date %s must be at or after the meeting date %s of decision %s."
                    % (parsed_due.isoformat(), decision.decided_on, decision.decision_ref),
                    "due_date",
                )
            if _blank(reason):
                return _err(
                    "reason_required",
                    "A due-date correction requires a non-blank reason; it is recorded in "
                    "due_date_history.",
                    "reason",
                )
            corrected = parsed_due.isoformat()

        if outcome_note is not None and not isinstance(outcome_note, str):
            return _err(
                "invalid_argument", "outcome_note must be a string or null.", "outcome_note"
            )

        updated = commitment.model_copy(deep=True)
        if corrected is not None:
            updated.due_date_history = list(updated.due_date_history) + [
                DueDateChange(
                    **{
                        "from": updated.due_date,
                        "to": corrected,
                        "changed_on": today,
                        "reason": reason,
                    }
                )
            ]
            updated.due_date = corrected
        if state is not None:
            updated.state = state
            updated.settled_on = today
            if outcome_note is not None:
                updated.outcome_note = outcome_note
            if parsed_evidence is not None:
                updated.evidence_refs = list(updated.evidence_refs) + [parsed_evidence]

        cand.commitments[commitment.commitment_ref] = updated
        failure = self._install(cand)
        if failure is not None:
            return failure
        return _commitment_out(self.config.commitments[commitment.commitment_ref])

    @tool
    def get_review_session(self, session_ref: str) -> dict:
        """Cold readback of one review session by session_ref, with no prior dialogue.

        Returns the meeting header and state, attendees with partstat, active and retired
        agenda lines, active and superseded decisions, commitments with state and due-date
        history, follow-up pointers, the open-commitment count and the decision refs a peer
        may cite. Agenda lines and follow-ups expose opaque peer ids only; minute wording is
        non-authoritative prose and no restriction value, verdict, holding or summary text is
        returned. Superseded, retired and retracted rows stay visible as history.

        Args:
            session_ref: Session to read, e.g. SES-OKONKWO-2026-07-21, found with
                list_review_sessions or published by open_review_session.

        Returns:
            An object with session, agenda_items, decisions, commitments, follow_ups,
            open_commitment_count and citable_decision_refs; citable_decision_refs is empty
            unless the session is held.
        """
        session, failure = self._session_or_error(self.config, session_ref)
        if failure is not None:
            return failure

        agenda = [
            i
            for i in self.config.agenda_items.values()
            if i.session_ref == session.session_ref
        ]
        agenda.sort(key=lambda i: (i.sequence, i.item_ref))
        decisions = [
            d for d in self.config.decisions.values() if d.session_ref == session.session_ref
        ]
        decisions.sort(key=lambda d: (d.sequence, d.decision_ref))
        commitments = [
            c for c in self.config.commitments.values() if c.session_ref == session.session_ref
        ]
        commitments.sort(key=lambda c: c.commitment_ref)
        follow_ups = [
            f for f in self.config.follow_ups.values() if f.session_ref == session.session_ref
        ]
        follow_ups.sort(key=lambda f: f.follow_up_ref)

        return {
            "session": _header(session),
            "agenda_items": [_agenda_out(i) for i in agenda],
            "decisions": [_decision_out(d, session.state) for d in decisions],
            "commitments": [_commitment_out(c) for c in commitments],
            "follow_ups": [_follow_up_out(f) for f in follow_ups],
            "open_commitment_count": _open_commitment_count(
                self.config, session.session_ref, session.state
            ),
            "citable_decision_refs": _citable_decision_refs(
                self.config, session.session_ref, session.state
            ),
        }

    @tool
    def list_review_sessions(
        self,
        client_query: Optional[str] = None,
        review_cycle: Optional[str] = None,
        state: Optional[SessionState] = None,
        open_commitments_only: bool = False,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Find a household's review sessions and page through them by scheduled date.

        Discovery for an operator with no prior conversation: match a household label or
        client name, narrow by cycle or state, or surface only held sessions that still carry
        an open commitment, then follow session_ref into get_review_session. Only session
        summaries are returned, never attendees, decisions or peer content.

        Args:
            client_query: Optional case-insensitive substring matched against household_label
                or client_name, e.g. "Okonkwo".
            review_cycle: Optional exact cycle label, e.g. "Q3 2026".
            state: Optional state filter: draft, held or cancelled.
            open_commitments_only: When true, keep only held sessions with at least one
                commitment still open. Defaults to false.
            limit: Page size from 1 to 100. Defaults to 20.
            offset: Number of matching sessions to skip, for paging. Defaults to 0.

        Returns:
            An object with sessions (session_ref, household_label, client_name,
            review_cycle, scheduled_at, state, held_at, open_commitment_count,
            active_decision_count), total before paging, limit and offset.
        """
        if isinstance(limit, bool) or not isinstance(limit, int):
            return _err(
                "invalid_page",
                "limit must be between 1 and 100 and offset must be zero or greater.",
                "limit",
            )
        if isinstance(offset, bool) or not isinstance(offset, int):
            return _err(
                "invalid_page",
                "limit must be between 1 and 100 and offset must be zero or greater.",
                "offset",
            )
        if limit < 1 or limit > 100 or offset < 0:
            return _err(
                "invalid_page",
                "limit must be between 1 and 100 and offset must be zero or greater; got "
                "limit=%r offset=%r." % (limit, offset),
                "limit",
            )
        if state is not None and state not in SESSION_STATES:
            return _err(
                "invalid_argument",
                "state %r is not accepted; use one of %s."
                % (state, ", ".join(SESSION_STATES)),
                "state",
            )
        if not isinstance(open_commitments_only, bool):
            return _err(
                "invalid_argument",
                "open_commitments_only must be a boolean.",
                "open_commitments_only",
            )
        if client_query is not None and not isinstance(client_query, str):
            return _err(
                "invalid_argument", "client_query must be a string or null.", "client_query"
            )
        if review_cycle is not None and not isinstance(review_cycle, str):
            return _err(
                "invalid_argument", "review_cycle must be a string or null.", "review_cycle"
            )

        needle = client_query.strip().casefold() if client_query else None
        matched = []
        for session in self.config.sessions.values():
            if needle is not None:
                haystack = (session.household_label + "\n" + session.client_name).casefold()
                if needle not in haystack:
                    continue
            if review_cycle is not None and session.review_cycle != review_cycle:
                continue
            if state is not None and session.state != state:
                continue
            open_count = _open_commitment_count(
                self.config, session.session_ref, session.state
            )
            if open_commitments_only and open_count == 0:
                continue
            matched.append((session, open_count))

        def order(pair):
            session = pair[0]
            try:
                instant = _parse_instant(session.scheduled_at, "scheduled_at")
            except ValueError:
                instant = datetime.min.replace(tzinfo=timezone.utc)
            return (instant, session.session_ref)

        matched.sort(key=order)
        total = len(matched)
        page = matched[offset : offset + limit]

        rows = []
        for session, open_count in page:
            active = sum(
                1
                for d in self.config.decisions.values()
                if d.session_ref == session.session_ref and d.state == "active"
            )
            rows.append(
                {
                    "session_ref": session.session_ref,
                    "household_label": session.household_label,
                    "client_name": session.client_name,
                    "review_cycle": session.review_cycle,
                    "scheduled_at": session.scheduled_at,
                    "state": session.state,
                    "held_at": session.held_at,
                    "open_commitment_count": open_count,
                    "active_decision_count": active,
                }
            )
        return {
            "sessions": rows,
            "total": total,
            "limit": limit,
            "offset": offset,
        }


TOOL_CLASS = AdvisorSessions

__all__ = [
    "AdvisorSessions",
    "AUTHORING_POLICY",
    "DATABASE_SCHEMA",
    "TOOL_CLASS",
    "validate_authoring",
]

