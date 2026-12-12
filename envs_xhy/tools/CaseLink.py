"""CaseLink — identity-and-referral system of record for Millbrook Community Advice.

Case coordinators resolve repeat callers to stable person and household
references, open and revise referrals, and set the referral status that decides
whether the appointment desk may book.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Catalogs (closed vocabularies)
# ---------------------------------------------------------------------------

ADVICE_AREAS: List[str] = [
    "housing",
    "welfare_benefits",
    "debt",
    "employment",
    "consumer",
    "family",
    "immigration",
]

MATCH_KEYS: List[str] = [
    "surname",
    "first_name",
    "phone",
    "postcode",
    "date_of_birth",
]

REFERRAL_STATUSES: List[str] = ["unresolved", "active", "withdrawn", "closed"]

STATUS_BOOKABLE: Dict[str, bool] = {
    "unresolved": False,
    "active": True,
    "withdrawn": False,
    "closed": False,
}

STATUS_TERMINAL: Dict[str, bool] = {
    "unresolved": False,
    "active": False,
    "withdrawn": False,
    "closed": True,
}

ALLOWED_TRANSITIONS: Dict[str, List[str]] = {
    "unresolved": ["active", "withdrawn"],
    "active": ["withdrawn", "closed"],
    "withdrawn": ["active"],
    "closed": [],
}

WITHDRAWAL_REASONS: Dict[str, str] = {
    "caller_declined": "Caller declined advice",
    "duplicate_referral": "Duplicate of another referral",
    "outside_service_scope": "Outside Millbrook service scope",
    "referred_elsewhere": "Referred to another agency",
    "no_contact": "Caller could not be contacted",
    "advice_not_required": "Advice no longer required",
}

CLOSURE_REASONS: Dict[str, str] = {
    "advice_given": "Advice given",
    "case_completed": "Case completed",
    "transferred": "Transferred elsewhere",
}

REOPEN_REASONS: Dict[str, str] = {
    "caller_returned": "Caller returned",
    "referred_again": "Referred again",
}

PERSON_STATUSES: List[str] = ["active", "merged"]
MATCH_STATUSES: List[str] = ["current", "superseded", "void"]
MATCH_DECISIONS: List[str] = ["matched_existing", "created_new"]
MERGE_STATUSES: List[str] = ["current", "split"]

LONDON = timezone(timedelta(hours=1))

AUTHORING_POLICY = {
    "seed": [
        "/persons",
        "/households",
        "/referrals",
        "/identity_matches",
        "/merge_records",
    ],
    "advance": [],
    "protected": [
        "/person_seq",
        "/household_seq",
        "/referral_seq",
        "/match_seq",
        "/merge_seq",
        "/search_seq",
        "/referrals/*/status_history",
        "/referrals/*/revisions",
        "/referrals/*/corrections",
        "/persons/*/value_history",
        "/persons/*/household_links",
    ],
    "collections": {
        "/persons": {"key": "person_reference", "counter": "/person_seq"},
        "/households": {"key": "household_reference", "counter": "/household_seq"},
        "/referrals": {"key": "referral_reference", "counter": "/referral_seq"},
        "/identity_matches": {"key": "match_reference", "counter": "/match_seq"},
        "/merge_records": {"key": "merge_reference", "counter": "/merge_seq"},
    },
}


# ---------------------------------------------------------------------------
# Nested value objects
# ---------------------------------------------------------------------------


class NameVariant(BaseModel):
    name: str
    first_recorded_at: str


class StatedContactNumber(BaseModel):
    number: str
    label: Optional[str] = None
    first_recorded_at: str
    source_call_reference: Optional[str] = None


class HouseholdLink(BaseModel):
    household_reference: str
    linked_at: str
    unlinked_at: Optional[str] = None


class ValueHistoryEntry(BaseModel):
    field: str
    previous_value: Optional[str] = None
    new_value: Optional[str] = None
    reason: str
    recorded_at: str


class CandidateConsidered(BaseModel):
    person_reference: str
    matched_keys: List[str] = Field(default_factory=list)


class StatusHistoryEntry(BaseModel):
    sequence: int
    from_status: Optional[str] = None
    to_status: str
    reason_code: Optional[str] = None
    effective_at: str
    note: Optional[str] = None
    recorded_at: str
    corrected: bool = False
    corrected_reason_code: Optional[str] = None
    corrected_effective_at: Optional[str] = None


class RevisionEntry(BaseModel):
    revision: int
    subject: str
    advice_area: str
    summary: Optional[str] = None
    recorded_at: str


class StatusCorrection(BaseModel):
    status_sequence: int
    field: str
    previous_value: Optional[str] = None
    new_value: Optional[str] = None
    reason: str
    recorded_at: str


class MovedReferral(BaseModel):
    referral_reference: str
    previous_person_reference: str
    previous_household_reference: Optional[str] = None


class PreviousHouseholdLink(BaseModel):
    person_reference: str
    household_reference: Optional[str] = None


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------


class Person(BaseModel):
    person_reference: str
    display_name: str
    name_variants: List[NameVariant] = Field(default_factory=list)
    date_of_birth: Optional[str] = None
    stated_contact_numbers: List[StatedContactNumber] = Field(default_factory=list)
    postcode: Optional[str] = None
    household_reference: Optional[str] = None
    household_links: List[HouseholdLink] = Field(default_factory=list)
    record_status: Literal["active", "merged"] = "active"
    merged_into: Optional[str] = None
    value_history: List[ValueHistoryEntry] = Field(default_factory=list)
    created_at: str
    updated_at: str


class Household(BaseModel):
    household_reference: str
    address_line1: str
    address_line2: Optional[str] = None
    town: str = "Millbrook"
    postcode: str
    member_references: List[str] = Field(default_factory=list)
    created_at: str
    updated_at: str


class Referral(BaseModel):
    referral_reference: str
    person_reference: str
    household_reference: Optional[str] = None
    advice_area: str
    subject: str
    summary: Optional[str] = None
    revision_sequence: int = 1
    revisions: List[RevisionEntry] = Field(default_factory=list)
    status: Literal["unresolved", "active", "withdrawn", "closed"] = "unresolved"
    status_reason_code: Optional[str] = None
    status_effective_at: str
    status_sequence: int = 1
    status_history: List[StatusHistoryEntry] = Field(default_factory=list)
    corrections: List[StatusCorrection] = Field(default_factory=list)
    replaced_by_referral_reference: Optional[str] = None
    source_call_reference: Optional[str] = None
    opened_at: str
    updated_at: str


class IdentityMatch(BaseModel):
    match_reference: str
    call_reference: str
    person_reference: str
    household_reference: Optional[str] = None
    stated_name: str
    stated_phone_numbers: List[str] = Field(default_factory=list)
    stated_postcode: Optional[str] = None
    stated_date_of_birth: Optional[str] = None
    matched_keys: List[str] = Field(default_factory=list)
    candidates_considered: List[CandidateConsidered] = Field(default_factory=list)
    decision: Literal["matched_existing", "created_new"] = "matched_existing"
    distinct_person_justification: Optional[str] = None
    note: Optional[str] = None
    record_status: Literal["current", "superseded", "void"] = "current"
    superseded_by: Optional[str] = None
    correction_reason: Optional[str] = None
    recorded_at: str


class MergeRecord(BaseModel):
    merge_reference: str
    master_person_reference: str
    merged_person_references: List[str] = Field(default_factory=list)
    moved_referrals: List[MovedReferral] = Field(default_factory=list)
    previous_household_links: List[PreviousHouseholdLink] = Field(default_factory=list)
    reason: str
    merged_at: str
    record_status: Literal["current", "split"] = "current"
    split_at: Optional[str] = None
    split_reason: Optional[str] = None


class SearchRun(BaseModel):
    search_reference: str
    name_fragment: str
    phone: Optional[str] = None
    postcode: Optional[str] = None
    include_merged: bool = False
    candidate_references: List[str] = Field(default_factory=list)
    run_at: str


# ---------------------------------------------------------------------------
# Main model
# ---------------------------------------------------------------------------


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    person_seq: int = 0
    household_seq: int = 0
    referral_seq: int = 0
    match_seq: int = 0
    merge_seq: int = 0
    search_seq: int = 0
    persons: Dict[str, Person] = Field(default_factory=dict)
    households: Dict[str, Household] = Field(default_factory=dict)
    referrals: Dict[str, Referral] = Field(default_factory=dict)
    identity_matches: Dict[str, IdentityMatch] = Field(default_factory=dict)
    merge_records: Dict[str, MergeRecord] = Field(default_factory=dict)
    search_runs: Dict[str, SearchRun] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    NameVariant,
    StatedContactNumber,
    HouseholdLink,
    ValueHistoryEntry,
    CandidateConsidered,
    StatusHistoryEntry,
    RevisionEntry,
    StatusCorrection,
    MovedReferral,
    PreviousHouseholdLink,
    Person,
    Household,
    Referral,
    IdentityMatch,
    MergeRecord,
    SearchRun,
    MainModel,
]


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------


def _opening_state() -> MainModel:
    state = MainModel()

    state.persons["PER-000123"] = Person(
        person_reference="PER-000123",
        display_name="Nadia Okonkwo",
        name_variants=[
            NameVariant(
                name="Nadia Okonkwo", first_recorded_at="2026-05-04T10:12:00+01:00"
            )
        ],
        date_of_birth="1987-03-02",
        stated_contact_numbers=[
            StatedContactNumber(
                number="07700900412",
                label="mobile",
                first_recorded_at="2026-05-04T10:12:00+01:00",
                source_call_reference="CALL-2026-0504-0011",
            )
        ],
        postcode="MR1 4TQ",
        household_reference="HH-000045",
        household_links=[
            HouseholdLink(
                household_reference="HH-000045",
                linked_at="2026-05-04T10:14:00+01:00",
                unlinked_at=None,
            )
        ],
        record_status="active",
        merged_into=None,
        value_history=[],
        created_at="2026-05-04T10:12:00+01:00",
        updated_at="2026-07-06T10:15:00+01:00",
    )

    state.persons["PER-000124"] = Person(
        person_reference="PER-000124",
        display_name="Tomasz Okonkwo",
        name_variants=[
            NameVariant(
                name="Tomasz Okonkwo", first_recorded_at="2026-05-04T10:16:00+01:00"
            )
        ],
        date_of_birth="1985-11-20",
        stated_contact_numbers=[
            StatedContactNumber(
                number="07700900418",
                label="mobile",
                first_recorded_at="2026-05-04T10:16:00+01:00",
                source_call_reference="CALL-2026-0504-0013",
            )
        ],
        postcode="MR1 4TQ",
        household_reference="HH-000045",
        household_links=[
            HouseholdLink(
                household_reference="HH-000045",
                linked_at="2026-05-04T10:16:00+01:00",
                unlinked_at=None,
            )
        ],
        record_status="active",
        merged_into=None,
        value_history=[],
        created_at="2026-05-04T10:16:00+01:00",
        updated_at="2026-07-17T11:40:00+01:00",
    )

    state.persons["PER-000131"] = Person(
        person_reference="PER-000131",
        display_name="N. Okonkwo",
        name_variants=[
            NameVariant(name="N. Okonkwo", first_recorded_at="2026-06-02T09:41:00+01:00")
        ],
        date_of_birth=None,
        stated_contact_numbers=[
            StatedContactNumber(
                number="07700900412",
                label="mobile",
                first_recorded_at="2026-06-02T09:41:00+01:00",
                source_call_reference="CALL-2026-0602-0007",
            )
        ],
        postcode="MR1 4TQ",
        household_reference=None,
        household_links=[
            HouseholdLink(
                household_reference="HH-000045",
                linked_at="2026-06-02T09:43:00+01:00",
                unlinked_at="2026-07-14T09:20:00+01:00",
            )
        ],
        record_status="merged",
        merged_into="PER-000123",
        value_history=[],
        created_at="2026-06-02T09:41:00+01:00",
        updated_at="2026-07-14T09:20:00+01:00",
    )

    state.persons["PER-000137"] = Person(
        person_reference="PER-000137",
        display_name="Aisha Rahman",
        name_variants=[
            NameVariant(name="Aisha Rahman", first_recorded_at="2026-06-18T13:05:00+01:00")
        ],
        date_of_birth="1992-08-14",
        stated_contact_numbers=[
            StatedContactNumber(
                number="07700900466",
                label="mobile",
                first_recorded_at="2026-06-18T13:05:00+01:00",
                source_call_reference="CALL-2026-0618-0022",
            )
        ],
        postcode="MR2 1XQ",
        household_reference="HH-000046",
        household_links=[
            HouseholdLink(
                household_reference="HH-000046",
                linked_at="2026-06-18T13:06:00+01:00",
                unlinked_at=None,
            )
        ],
        record_status="active",
        merged_into=None,
        value_history=[],
        created_at="2026-06-18T13:05:00+01:00",
        updated_at="2026-06-18T13:06:00+01:00",
    )

    state.households["HH-000045"] = Household(
        household_reference="HH-000045",
        address_line1="12 Ashcombe Row",
        address_line2=None,
        town="Millbrook",
        postcode="MR1 4TQ",
        member_references=["PER-000123", "PER-000124"],
        created_at="2026-05-04T10:14:00+01:00",
        updated_at="2026-07-14T09:20:00+01:00",
    )

    state.households["HH-000046"] = Household(
        household_reference="HH-000046",
        address_line1="4 Bellamy Court",
        address_line2=None,
        town="Millbrook",
        postcode="MR2 1XQ",
        member_references=["PER-000137"],
        created_at="2026-06-18T13:06:00+01:00",
        updated_at="2026-06-18T13:06:00+01:00",
    )

    state.referrals["REF-000781"] = Referral(
        referral_reference="REF-000781",
        person_reference="PER-000123",
        household_reference="HH-000045",
        advice_area="housing",
        subject="Damp in bedroom, landlord not repairing",
        summary="Escalation requested after two months without repair",
        revision_sequence=1,
        revisions=[
            RevisionEntry(
                revision=1,
                subject="Damp in bedroom, landlord not repairing",
                advice_area="housing",
                summary="Escalation requested after two months without repair",
                recorded_at="2026-06-20T10:05:00+01:00",
            )
        ],
        status="active",
        status_reason_code="caller_returned",
        status_effective_at="2026-07-06T10:15:00+01:00",
        status_sequence=3,
        status_history=[
            StatusHistoryEntry(
                sequence=1,
                from_status=None,
                to_status="unresolved",
                reason_code=None,
                effective_at="2026-06-20T10:05:00+01:00",
                note=None,
                recorded_at="2026-06-20T10:05:00+01:00",
            ),
            StatusHistoryEntry(
                sequence=2,
                from_status="unresolved",
                to_status="withdrawn",
                reason_code="referred_elsewhere",
                effective_at="2026-07-01T14:30:00+01:00",
                note="Caller referred to the council housing team",
                recorded_at="2026-07-01T14:30:00+01:00",
            ),
            StatusHistoryEntry(
                sequence=3,
                from_status="withdrawn",
                to_status="active",
                reason_code="caller_returned",
                effective_at="2026-07-06T10:15:00+01:00",
                note="Council did not act; caller returned",
                recorded_at="2026-07-06T10:15:00+01:00",
            ),
        ],
        corrections=[],
        replaced_by_referral_reference=None,
        source_call_reference="CALL-2026-0620-0003",
        opened_at="2026-06-20T10:05:00+01:00",
        updated_at="2026-07-06T10:15:00+01:00",
    )

    state.referrals["REF-000764"] = Referral(
        referral_reference="REF-000764",
        person_reference="PER-000123",
        household_reference="HH-000045",
        advice_area="housing",
        subject="Bedroom damp, duplicate of housing case",
        summary=None,
        revision_sequence=1,
        revisions=[
            RevisionEntry(
                revision=1,
                subject="Bedroom damp, duplicate of housing case",
                advice_area="housing",
                summary=None,
                recorded_at="2026-06-30T11:05:00+01:00",
            )
        ],
        status="withdrawn",
        status_reason_code="duplicate_referral",
        status_effective_at="2026-07-06T10:12:00+01:00",
        status_sequence=2,
        status_history=[
            StatusHistoryEntry(
                sequence=1,
                from_status=None,
                to_status="unresolved",
                reason_code=None,
                effective_at="2026-06-30T11:05:00+01:00",
                note=None,
                recorded_at="2026-06-30T11:05:00+01:00",
            ),
            StatusHistoryEntry(
                sequence=2,
                from_status="unresolved",
                to_status="withdrawn",
                reason_code="duplicate_referral",
                effective_at="2026-07-06T10:12:00+01:00",
                note="Duplicate of the earlier housing referral",
                recorded_at="2026-07-06T10:12:00+01:00",
            ),
        ],
        corrections=[],
        replaced_by_referral_reference="REF-000781",
        source_call_reference="CALL-2026-0630-0009",
        opened_at="2026-06-30T11:05:00+01:00",
        updated_at="2026-07-06T10:12:00+01:00",
    )

    state.referrals["REF-000790"] = Referral(
        referral_reference="REF-000790",
        person_reference="PER-000124",
        household_reference="HH-000045",
        advice_area="welfare_benefits",
        subject="Universal Credit migration notice",
        summary=None,
        revision_sequence=1,
        revisions=[
            RevisionEntry(
                revision=1,
                subject="Universal Credit migration notice",
                advice_area="welfare_benefits",
                summary=None,
                recorded_at="2026-07-17T11:40:00+01:00",
            )
        ],
        status="unresolved",
        status_reason_code=None,
        status_effective_at="2026-07-17T11:40:00+01:00",
        status_sequence=1,
        status_history=[
            StatusHistoryEntry(
                sequence=1,
                from_status=None,
                to_status="unresolved",
                reason_code=None,
                effective_at="2026-07-17T11:40:00+01:00",
                note=None,
                recorded_at="2026-07-17T11:40:00+01:00",
            )
        ],
        corrections=[],
        replaced_by_referral_reference=None,
        source_call_reference="CALL-2026-0717-0031",
        opened_at="2026-07-17T11:40:00+01:00",
        updated_at="2026-07-17T11:40:00+01:00",
    )

    state.referrals["REF-000745"] = Referral(
        referral_reference="REF-000745",
        person_reference="PER-000123",
        household_reference="HH-000045",
        advice_area="debt",
        subject="Energy arrears repayment plan",
        summary="Repayment plan agreed with the supplier",
        revision_sequence=1,
        revisions=[
            RevisionEntry(
                revision=1,
                subject="Energy arrears repayment plan",
                advice_area="debt",
                summary="Repayment plan agreed with the supplier",
                recorded_at="2026-05-19T09:50:00+01:00",
            )
        ],
        status="closed",
        status_reason_code="advice_given",
        status_effective_at="2026-06-10T15:20:00+01:00",
        status_sequence=2,
        status_history=[
            StatusHistoryEntry(
                sequence=1,
                from_status=None,
                to_status="unresolved",
                reason_code=None,
                effective_at="2026-05-19T09:50:00+01:00",
                note=None,
                recorded_at="2026-05-19T09:50:00+01:00",
            ),
            StatusHistoryEntry(
                sequence=2,
                from_status="unresolved",
                to_status="closed",
                reason_code="advice_given",
                effective_at="2026-06-10T15:20:00+01:00",
                note="Plan confirmed in writing",
                recorded_at="2026-06-10T15:20:00+01:00",
            ),
        ],
        corrections=[],
        replaced_by_referral_reference=None,
        source_call_reference="CALL-2026-0519-0004",
        opened_at="2026-05-19T09:50:00+01:00",
        updated_at="2026-07-14T09:20:00+01:00",
    )

    state.identity_matches["MAT-000312"] = IdentityMatch(
        match_reference="MAT-000312",
        call_reference="CALL-2026-0715-0044",
        person_reference="PER-000123",
        household_reference="HH-000045",
        stated_name="Nadia Okonkwo",
        stated_phone_numbers=["07700900412"],
        stated_postcode="MR1 4TQ",
        stated_date_of_birth=None,
        matched_keys=["surname", "phone"],
        candidates_considered=[],
        decision="matched_existing",
        distinct_person_justification=None,
        note=None,
        record_status="current",
        superseded_by=None,
        correction_reason=None,
        recorded_at="2026-07-15T15:23:00+01:00",
    )

    state.merge_records["MRG-000001"] = MergeRecord(
        merge_reference="MRG-000001",
        master_person_reference="PER-000123",
        merged_person_references=["PER-000131"],
        moved_referrals=[
            MovedReferral(
                referral_reference="REF-000745",
                previous_person_reference="PER-000131",
                previous_household_reference="HH-000045",
            )
        ],
        previous_household_links=[
            PreviousHouseholdLink(
                person_reference="PER-000131", household_reference="HH-000045"
            )
        ],
        reason="Same caller recorded twice from two spellings",
        merged_at="2026-07-14T09:20:00+01:00",
        record_status="current",
        split_at=None,
        split_reason=None,
    )

    state.person_seq = 137
    state.household_seq = 46
    state.referral_seq = 790
    state.match_seq = 312
    state.merge_seq = 1
    state.search_seq = 0

    return state


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled business refusal carrying the public error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


def _london(moment: datetime) -> datetime:
    """Express an instant in the Europe/London offset in force."""
    try:
        from zoneinfo import ZoneInfo

        return moment.astimezone(ZoneInfo("Europe/London"))
    except Exception:
        return moment.astimezone(timezone(timedelta(hours=1)))


def _surname(name: str) -> str:
    tokens = str(name).split()
    return tokens[-1] if tokens else ""


def _first_name(name: str) -> str:
    tokens = str(name).split()
    return tokens[0] if tokens else ""


def _neg_instant(value: str) -> float:
    """Sort key that orders instants newest first."""
    try:
        return -datetime.fromisoformat(str(value)).timestamp()
    except (ValueError, TypeError):
        return 0.0


class CaseLink:
    """Identity-and-referral system of record for the Millbrook advice line."""

    def __init__(self, config: dict):
        base = _opening_state().model_dump()
        if config:
            base.update(config)
        self.config = MainModel(**base)
        # Searches are reads: their run log lives in session memory only so the
        # caller's state is never mutated by search_people.
        self._session_search_runs: List[SearchRun] = []
        self._session_search_seq: int = 0

    # -- internal utilities -------------------------------------------------

    @staticmethod
    def _require_text(value, field: str, allow_blank: bool = False) -> str:
        if not isinstance(value, str):
            raise _Refusal("invalid_request", f"{field} must be a string", field)
        if not allow_blank and not value.strip():
            raise _Refusal("invalid_request", f"{field} must not be blank", field)
        return value

    @staticmethod
    def _require_bool(value, field: str) -> bool:
        if not isinstance(value, bool):
            raise _Refusal("invalid_request", f"{field} must be a boolean", field)
        return value

    @staticmethod
    def _require_int(value, field: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refusal("invalid_request", f"{field} must be an integer", field)
        return value

    @staticmethod
    def _digits(value) -> str:
        return "".join(ch for ch in str(value) if ch.isdigit())

    @classmethod
    def _norm_postcode(cls, value) -> Optional[str]:
        if value is None:
            return None
        raw = "".join(ch for ch in str(value).upper() if ch.isalnum())
        if not raw:
            return None
        if len(raw) <= 3:
            return raw
        return raw[:-3] + " " + raw[-3:]

    @classmethod
    def _parse_date(cls, value, field: str) -> str:
        if not isinstance(value, str):
            raise _Refusal("invalid_request", f"{field} must be a YYYY-MM-DD date", field)
        text = value.strip()
        try:
            parsed = datetime.strptime(text, "%Y-%m-%d").date()
        except ValueError:
            raise _Refusal(
                "invalid_request", f"{field} must be a calendar date in YYYY-MM-DD form", field
            )
        if parsed.isoformat() != text:
            raise _Refusal(
                "invalid_request", f"{field} must be a calendar date in YYYY-MM-DD form", field
            )
        return text

    @staticmethod
    def _parse_instant(value, field: str) -> datetime:
        if not isinstance(value, str) or not value.strip():
            raise _Refusal("invalid_request", f"{field} must be an ISO 8601 instant", field)
        try:
            parsed = datetime.fromisoformat(value.strip())
        except ValueError:
            raise _Refusal("invalid_request", f"{field} must be an ISO 8601 instant", field)
        if parsed.tzinfo is None:
            raise _Refusal(
                "invalid_request",
                f"{field} must carry a UTC offset, for example 2026-07-20T15:25:00+01:00",
                field,
            )
        return _london(parsed)

    def _now_dt(self) -> datetime:
        return self._parse_instant(self.config.current_time, "current_time")

    def _now(self) -> str:
        return self._now_dt().isoformat()

    def _allocate(self, prefix: str, counter_attr: str, existing) -> str:
        counter = getattr(self.config, counter_attr)
        while True:
            counter += 1
            reference = f"{prefix}-{counter:06d}"
            if reference not in existing:
                break
        setattr(self.config, counter_attr, counter)
        return reference

    def _person(self, reference, field: str = "person_reference") -> Person:
        person = self.config.persons.get(reference) if isinstance(reference, str) else None
        if person is None:
            raise _Refusal("not_found", f"No person with reference {reference}", field)
        return person

    def _household(self, reference, field: str = "household_reference") -> Household:
        household = self.config.households.get(reference) if isinstance(reference, str) else None
        if household is None:
            raise _Refusal("not_found", f"No household with reference {reference}", field)
        return household

    def _referral(self, reference, field: str = "referral_reference") -> Referral:
        referral = self.config.referrals.get(reference) if isinstance(reference, str) else None
        if referral is None:
            raise _Refusal("not_found", f"No referral with reference {reference}", field)
        return referral

    @staticmethod
    def _require_active(person: Person, field: str = "person_reference") -> None:
        if person.record_status == "merged":
            raise _Refusal(
                "merged_person",
                f"{person.person_reference} is merged into {person.merged_into}; "
                "resolve the caller to the master person",
                field,
            )

    @staticmethod
    def _name_pairs(person: Person) -> List[List[str]]:
        names = [person.display_name] + [variant.name for variant in person.name_variants]
        pairs = []
        for name in names:
            tokens = name.split()
            if tokens:
                pairs.append([tokens[0].lower(), tokens[-1].lower()])
        return pairs

    def _agreeing_keys(
        self,
        person: Person,
        stated_name: Optional[str],
        phones: List[str],
        postcode: Optional[str],
        date_of_birth: Optional[str],
    ) -> List[str]:
        keys: List[str] = []
        pairs = self._name_pairs(person)
        if stated_name and stated_name.split():
            first = _first_name(stated_name).lower()
            last = _surname(stated_name).lower()
            if any(pair[1] == last for pair in pairs):
                keys.append("surname")
            if any(pair[0] == first for pair in pairs):
                keys.append("first_name")
        stored = {self._digits(entry.number) for entry in person.stated_contact_numbers}
        for number in phones or []:
            digits = self._digits(number)
            if digits and digits in stored:
                keys.append("phone")
                break
        if postcode and person.postcode:
            if self._norm_postcode(postcode) == self._norm_postcode(person.postcode):
                keys.append("postcode")
        if date_of_birth and person.date_of_birth and date_of_birth == person.date_of_birth:
            keys.append("date_of_birth")
        return keys

    def _candidates(
        self,
        stated_name: Optional[str],
        phones: List[str],
        postcode: Optional[str],
        date_of_birth: Optional[str],
        exclude: List[str],
    ) -> List[CandidateConsidered]:
        found: List[CandidateConsidered] = []
        for reference in sorted(self.config.persons):
            person = self.config.persons[reference]
            if person.record_status != "active" or reference in exclude:
                continue
            keys = self._agreeing_keys(person, stated_name, phones, postcode, date_of_birth)
            if keys:
                found.append(CandidateConsidered(person_reference=reference, matched_keys=keys))
        return found

    @staticmethod
    def _unique(values: List[str]) -> List[str]:
        seen: List[str] = []
        for value in values:
            if value not in seen:
                seen.append(value)
        return seen

    def _covering_search_run(
        self, full_name: str, phones: List[str], postcode: Optional[str]
    ) -> Optional[SearchRun]:
        """Return a logged search run whose criteria cover the stated details, if any."""
        needle = full_name.strip().lower()
        runs: List[SearchRun] = [
            self.config.search_runs[reference]
            for reference in sorted(self.config.search_runs)
        ]
        runs.extend(self._session_search_runs)
        for run in runs:
            fragment = (run.name_fragment or "").strip().lower()
            if not fragment or fragment not in needle:
                continue
            if run.phone is not None and run.phone not in phones:
                continue
            if run.postcode is not None and run.postcode != postcode:
                continue
            return run
        return None

    @contextmanager
    def _transaction(self):
        """Apply a mutation atomically: validate the whole state or roll it back."""
        snapshot = self.config.model_dump()
        try:
            yield
            self.config = MainModel(**self.config.model_dump())
        except Exception:
            self.config = MainModel(**snapshot)
            raise

    def _phones_in(self, values, field: str) -> List[StatedContactNumber]:
        """Normalize a stated-number list into records with digits-only numbers."""
        if values is None:
            return []
        if not isinstance(values, list):
            raise _Refusal("invalid_request", f"{field} must be a list", field)
        records: List[StatedContactNumber] = []
        now = self._now()
        for item in values:
            if isinstance(item, str):
                number, label = item, None
            elif isinstance(item, dict):
                if "number" not in item:
                    raise _Refusal(
                        "invalid_request",
                        f"each {field} item needs a number",
                        field,
                    )
                number = item.get("number")
                label = item.get("label")
                if label is not None and not isinstance(label, str):
                    raise _Refusal("invalid_request", f"{field} label must be a string", field)
            else:
                raise _Refusal(
                    "invalid_request",
                    f"each {field} item must be a number string or an object with number",
                    field,
                )
            digits = self._digits(self._require_text(number, field))
            if not digits:
                raise _Refusal("invalid_request", f"{field} must contain digits", field)
            records.append(
                StatedContactNumber(
                    number=digits,
                    label=label,
                    first_recorded_at=now,
                    source_call_reference=None,
                )
            )
        return records

    def _resolve_household(
        self,
        household_reference: Optional[str],
        address_line1: Optional[str],
        address_line2: Optional[str],
        town: str,
        postcode: Optional[str],
    ) -> tuple:
        """Return (household, created) reusing an existing household where possible."""
        if household_reference is not None:
            return self._household(household_reference), False
        if address_line1 is None and postcode is None:
            raise _Refusal(
                "invalid_request",
                "Supply either household_reference or address_line1 with postcode",
                "household_reference",
            )
        if address_line1 is None or postcode is None:
            raise _Refusal(
                "invalid_request",
                "A new household needs both address_line1 and postcode",
                "address_line1" if address_line1 is None else "postcode",
            )
        line1 = self._require_text(address_line1, "address_line1")
        norm = self._norm_postcode(self._require_text(postcode, "postcode"))
        if norm is None:
            raise _Refusal("invalid_request", "postcode must not be blank", "postcode")
        for existing in sorted(self.config.households.values(), key=lambda h: h.household_reference):
            if (
                self._norm_postcode(existing.postcode) == norm
                and existing.address_line1.strip().lower() == line1.strip().lower()
            ):
                return existing, False
        now = self._now()
        reference = self._allocate("HH", "household_seq", self.config.households)
        household = Household(
            household_reference=reference,
            address_line1=line1,
            address_line2=address_line2,
            town=town,
            postcode=norm,
            member_references=[],
            created_at=now,
            updated_at=now,
        )
        self.config.households[reference] = household
        return household, True

    def _attach_person_to_household(self, person: Person, household: Household) -> None:
        now = self._now()
        if person.household_reference is not None and person.household_reference != household.household_reference:
            previous = self.config.households.get(person.household_reference)
            if previous is not None and person.person_reference in previous.member_references:
                previous.member_references = [
                    r for r in previous.member_references if r != person.person_reference
                ]
                previous.updated_at = now
            for link in person.household_links:
                if link.unlinked_at is None:
                    link.unlinked_at = now
        elif person.household_reference == household.household_reference:
            if person.person_reference not in household.member_references:
                household.member_references.append(person.person_reference)
                household.updated_at = now
            person.updated_at = now
            return
        person.household_reference = household.household_reference
        person.household_links.append(
            HouseholdLink(
                household_reference=household.household_reference,
                linked_at=now,
                unlinked_at=None,
            )
        )
        if person.person_reference not in household.member_references:
            household.member_references.append(person.person_reference)
        household.updated_at = now
        person.updated_at = now

    # -- serializers -------------------------------------------------------

    @staticmethod
    def _number_public(entry: StatedContactNumber) -> dict:
        return {
            "number": entry.number,
            "label": entry.label,
            "first_recorded_at": entry.first_recorded_at,
            "source_call_reference": entry.source_call_reference,
        }

    @staticmethod
    def _link_public(entry: HouseholdLink) -> dict:
        return {
            "household_reference": entry.household_reference,
            "linked_at": entry.linked_at,
            "unlinked_at": entry.unlinked_at,
        }

    @classmethod
    def _person_public(cls, person: Person) -> dict:
        return {
            "person_reference": person.person_reference,
            "display_name": person.display_name,
            "name_variants": [
                {"name": v.name, "first_recorded_at": v.first_recorded_at}
                for v in person.name_variants
            ],
            "date_of_birth": person.date_of_birth,
            "stated_contact_numbers": [
                cls._number_public(n) for n in person.stated_contact_numbers
            ],
            "postcode": person.postcode,
            "household_reference": person.household_reference,
            "household_links": [cls._link_public(link) for link in person.household_links],
            "record_status": person.record_status,
            "merged_into": person.merged_into,
            "value_history": [
                {
                    "field": v.field,
                    "previous_value": v.previous_value,
                    "new_value": v.new_value,
                    "reason": v.reason,
                    "recorded_at": v.recorded_at,
                }
                for v in person.value_history
            ],
            "created_at": person.created_at,
            "updated_at": person.updated_at,
        }

    @staticmethod
    def _household_public(household: Household) -> dict:
        return {
            "household_reference": household.household_reference,
            "address_line1": household.address_line1,
            "address_line2": household.address_line2,
            "town": household.town,
            "postcode": household.postcode,
            "member_references": list(household.member_references),
            "created_at": household.created_at,
            "updated_at": household.updated_at,
        }

    @staticmethod
    def _history_public(entry: StatusHistoryEntry) -> dict:
        return {
            "sequence": entry.sequence,
            "from_status": entry.from_status,
            "to_status": entry.to_status,
            "reason_code": entry.reason_code,
            "effective_at": entry.effective_at,
            "note": entry.note,
            "recorded_at": entry.recorded_at,
            "corrected": entry.corrected,
            "corrected_reason_code": entry.corrected_reason_code,
            "corrected_effective_at": entry.corrected_effective_at,
        }

    @classmethod
    def _referral_public(cls, referral: Referral) -> dict:
        return {
            "referral_reference": referral.referral_reference,
            "person_reference": referral.person_reference,
            "household_reference": referral.household_reference,
            "advice_area": referral.advice_area,
            "subject": referral.subject,
            "summary": referral.summary,
            "revision_sequence": referral.revision_sequence,
            "revisions": [
                {
                    "revision": r.revision,
                    "subject": r.subject,
                    "advice_area": r.advice_area,
                    "summary": r.summary,
                    "recorded_at": r.recorded_at,
                }
                for r in referral.revisions
            ],
            "status": referral.status,
            "status_reason_code": referral.status_reason_code,
            "status_effective_at": referral.status_effective_at,
            "status_sequence": referral.status_sequence,
            "status_history": [cls._history_public(h) for h in referral.status_history],
            "corrections": [
                {
                    "status_sequence": c.status_sequence,
                    "field": c.field,
                    "previous_value": c.previous_value,
                    "new_value": c.new_value,
                    "reason": c.reason,
                    "recorded_at": c.recorded_at,
                }
                for c in referral.corrections
            ],
            "replaced_by_referral_reference": referral.replaced_by_referral_reference,
            "source_call_reference": referral.source_call_reference,
            "opened_at": referral.opened_at,
            "updated_at": referral.updated_at,
        }

    @staticmethod
    def _referral_row(referral: Referral) -> dict:
        return {
            "referral_reference": referral.referral_reference,
            "person_reference": referral.person_reference,
            "household_reference": referral.household_reference,
            "advice_area": referral.advice_area,
            "subject": referral.subject,
            "status": referral.status,
            "status_sequence": referral.status_sequence,
            "status_effective_at": referral.status_effective_at,
            "status_reason_code": referral.status_reason_code,
            "bookable": STATUS_BOOKABLE[referral.status],
        }

    @staticmethod
    def _eligibility_public(referral: Referral) -> dict:
        return {
            "referral_reference": referral.referral_reference,
            "person_reference": referral.person_reference,
            "household_reference": referral.household_reference,
            "status": referral.status,
            "status_sequence": referral.status_sequence,
            "status_effective_at": referral.status_effective_at,
            "status_reason_code": referral.status_reason_code,
            "replaced_by_referral_reference": referral.replaced_by_referral_reference,
            "bookable": STATUS_BOOKABLE[referral.status],
        }

    @staticmethod
    def _match_public(match: IdentityMatch, include_stated: bool = False) -> dict:
        payload = {
            "match_reference": match.match_reference,
            "call_reference": match.call_reference,
            "person_reference": match.person_reference,
            "household_reference": match.household_reference,
            "matched_keys": list(match.matched_keys),
            "candidates_considered": [
                {
                    "person_reference": c.person_reference,
                    "matched_keys": list(c.matched_keys),
                }
                for c in match.candidates_considered
            ],
            "decision": match.decision,
            "distinct_person_justification": match.distinct_person_justification,
            "note": match.note,
            "record_status": match.record_status,
            "superseded_by": match.superseded_by,
            "correction_reason": match.correction_reason,
            "recorded_at": match.recorded_at,
        }
        if include_stated:
            payload["stated_name"] = match.stated_name
            payload["stated_phone_numbers"] = list(match.stated_phone_numbers)
            payload["stated_postcode"] = match.stated_postcode
            payload["stated_date_of_birth"] = match.stated_date_of_birth
        return payload

    @staticmethod
    def _merge_public(record: MergeRecord) -> dict:
        return {
            "merge_reference": record.merge_reference,
            "master_person_reference": record.master_person_reference,
            "merged_person_references": list(record.merged_person_references),
            "moved_referrals": [
                {
                    "referral_reference": m.referral_reference,
                    "previous_person_reference": m.previous_person_reference,
                    "previous_household_reference": m.previous_household_reference,
                }
                for m in record.moved_referrals
            ],
            "previous_household_links": [
                {
                    "person_reference": p.person_reference,
                    "household_reference": p.household_reference,
                }
                for p in record.previous_household_links
            ],
            "reason": record.reason,
            "merged_at": record.merged_at,
            "record_status": record.record_status,
            "split_at": record.split_at,
            "split_reason": record.split_reason,
        }

    # -- discovery and readback --------------------------------------------

    @tool
    def search_people(
        self,
        name_fragment: str,
        phone: Optional[str] = None,
        postcode: Optional[str] = None,
        include_merged: bool = False,
        limit: int = 25,
    ) -> dict:
        """Search resolved people by a stated name fragment plus optional number and postcode.

        Run it before create_person: create_person refuses with search_required until a
        covering search of the stated name, number and postcode has been run. Searching
        changes no stored record. Each candidate reports which match keys agreed so the
        coordinator can judge whether a match is safe.

        Args:
            name_fragment: At least 2 characters of the caller's stated name, matched
                case-insensitively against the display name and every recorded variant.
            phone: Optional stated number; digits are compared with the end of each
                stored stated number.
            postcode: Optional stated postcode; normalized to uppercase with a single
                space before the final three characters before comparison.
            include_merged: Include people with record_status merged, which report
                merged_into. Defaults to false.
            limit: Maximum rows to return, 1-100. Defaults to 25.

        Returns:
            total_size, returned and records; each record carries person_reference,
            display_name, name_variants, stated_contact_numbers, postcode,
            household_reference, record_status, merged_into and matched_keys. An empty
            result is a success with total_size 0.
        """
        try:
            fragment = self._require_text(name_fragment, "name_fragment")
            if len(fragment.strip()) < 2:
                raise _Refusal(
                    "invalid_request",
                    "name_fragment must be at least 2 characters",
                    "name_fragment",
                )
            include_merged = self._require_bool(include_merged, "include_merged")
            limit = self._require_int(limit, "limit")
            if limit < 1 or limit > 100:
                raise _Refusal("invalid_request", "limit must be between 1 and 100", "limit")
            phone_digits = None
            if phone is not None:
                phone_digits = self._digits(self._require_text(phone, "phone"))
                if not phone_digits:
                    raise _Refusal("invalid_request", "phone must contain digits", "phone")
            pc_norm = None
            if postcode is not None:
                pc_norm = self._norm_postcode(self._require_text(postcode, "postcode"))
                if pc_norm is None:
                    raise _Refusal("invalid_request", "postcode must not be blank", "postcode")
            needle = fragment.strip().lower()
            pc_compact = pc_norm.replace(" ", "") if pc_norm else None

            rows = []
            for reference in sorted(self.config.persons):
                person = self.config.persons[reference]
                if person.record_status == "merged" and not include_merged:
                    continue
                names = [person.display_name] + [v.name for v in person.name_variants]
                lowered = [n.lower() for n in names]
                name_hit = any(needle in n for n in lowered)
                keys: List[str] = []
                if any(needle in n.split()[-1] for n in lowered if n.split()):
                    keys.append("surname")
                if any(needle in n.split()[0] for n in lowered if n.split()):
                    keys.append("first_name")
                phone_hit = False
                if phone_digits:
                    for entry in person.stated_contact_numbers:
                        if self._digits(entry.number).endswith(phone_digits):
                            phone_hit = True
                            break
                    if phone_hit:
                        keys.append("phone")
                pc_hit = False
                if pc_compact and person.postcode:
                    stored = self._norm_postcode(person.postcode).replace(" ", "")
                    if stored == pc_compact or stored.startswith(pc_compact):
                        pc_hit = True
                        keys.append("postcode")
                if not (name_hit or phone_hit or pc_hit):
                    continue
                rows.append(
                    {
                        "person_reference": person.person_reference,
                        "display_name": person.display_name,
                        "name_variants": [
                            {"name": v.name, "first_recorded_at": v.first_recorded_at}
                            for v in person.name_variants
                        ],
                        "stated_contact_numbers": [
                            self._number_public(n) for n in person.stated_contact_numbers
                        ],
                        "postcode": person.postcode,
                        "household_reference": person.household_reference,
                        "record_status": person.record_status,
                        "merged_into": person.merged_into,
                        "matched_keys": keys,
                    }
                )

            rows.sort(
                key=lambda row: (
                    0 if row["record_status"] == "active" else 1,
                    -len(row["matched_keys"]),
                    row["person_reference"],
                )
            )

            # A search never writes caller state: the run is kept in session memory
            # so create_person can still verify that a covering search happened.
            self._session_search_seq += 1
            self._session_search_runs.append(
                SearchRun(
                    search_reference=f"SRCH-{self._session_search_seq:06d}",
                    name_fragment=fragment,
                    phone=phone_digits,
                    postcode=pc_norm,
                    include_merged=include_merged,
                    candidate_references=[
                        row["person_reference"] for row in rows[:limit]
                    ],
                    run_at=self._now(),
                )
            )

            return {
                "total_size": len(rows),
                "returned": len(rows[:limit]),
                "records": rows[:limit],
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_person(self, person_reference: str) -> dict:
        """Read one person with their referrals, identity-match history and merge manifests.

        A merged person is still fully readable and reports merged_into so the caller
        can switch to the master.

        Args:
            person_reference: Person reference such as PER-000123, from search_people,
                get_household members, a referral or a create_person result.

        Returns:
            person, referrals ordered by opened_at descending, identity_matches ordered
            by recorded_at descending, merges naming this person, and value_history.
        """
        try:
            person = self._person(person_reference)
            referrals = [
                r for r in self.config.referrals.values()
                if r.person_reference == person.person_reference
            ]
            referrals.sort(key=lambda r: (_neg_instant(r.opened_at), r.referral_reference))
            matches = [
                m for m in self.config.identity_matches.values()
                if m.person_reference == person.person_reference
            ]
            matches.sort(key=lambda m: (_neg_instant(m.recorded_at), m.match_reference))
            merges = [
                record for record in self.config.merge_records.values()
                if record.master_person_reference == person.person_reference
                or person.person_reference in record.merged_person_references
            ]
            merges.sort(key=lambda m: m.merge_reference)
            return {
                "person": self._person_public(person),
                "referrals": [
                    {
                        "referral_reference": r.referral_reference,
                        "person_reference": r.person_reference,
                        "household_reference": r.household_reference,
                        "advice_area": r.advice_area,
                        "subject": r.subject,
                        "status": r.status,
                        "status_sequence": r.status_sequence,
                        "status_effective_at": r.status_effective_at,
                        "status_reason_code": r.status_reason_code,
                        "bookable": STATUS_BOOKABLE[r.status],
                        "opened_at": r.opened_at,
                    }
                    for r in referrals
                ],
                "identity_matches": [
                    self._match_public(m, include_stated=True) for m in matches
                ],
                "merges": [self._merge_public(m) for m in merges],
                "value_history": self._person_public(person)["value_history"],
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_household(self, household_reference: str) -> dict:
        """Read a household address, its current members and the state of their referrals.

        Args:
            household_reference: Household reference such as HH-000045, from get_person,
                a referral, or a create_person result.

        Returns:
            household, open_referrals (status unresolved or active, each with bookable)
            and referral_count covering every status raised against the household or its
            current members.
        """
        try:
            household = self._household(household_reference)
            members = set(household.member_references)
            related = [
                r for r in self.config.referrals.values()
                if r.household_reference == household.household_reference
                or r.person_reference in members
            ]
            related.sort(key=lambda r: (_neg_instant(r.opened_at), r.referral_reference))
            open_referrals = [
                {
                    "referral_reference": r.referral_reference,
                    "person_reference": r.person_reference,
                    "advice_area": r.advice_area,
                    "status": r.status,
                    "status_sequence": r.status_sequence,
                    "status_effective_at": r.status_effective_at,
                    "bookable": STATUS_BOOKABLE[r.status],
                }
                for r in related
                if r.status in ("unresolved", "active")
            ]
            return {
                "household": self._household_public(household),
                "open_referrals": open_referrals,
                "referral_count": len(related),
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_referral(self, referral_reference: str) -> dict:
        """Read one referral in full, including status history, corrections and revisions.

        Withdrawn and closed referrals stay fully readable with their reason and
        effective instant.

        Args:
            referral_reference: Referral reference such as REF-000781, from open_referral,
                list_referrals, get_person or a peer member's citation.

        Returns:
            referral with every stored field: content revisions, status, reason code,
            effective instant, status_sequence, status_history entries with their
            correction markers, corrections, replaced_by_referral_reference and dates.
        """
        try:
            return {"referral": self._referral_public(self._referral(referral_reference))}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_referral_eligibility(self, referral_reference: str) -> dict:
        """Answer whether one referral is bookable right now, from its current status.

        This is the single eligibility read downstream members use. It never caches,
        persists or expires anything, and it always reflects the latest accepted status
        or status correction.

        Args:
            referral_reference: Referral reference such as REF-000781, from open_referral,
                list_referrals or a peer member's citation.

        Returns:
            referral_reference, person_reference, household_reference, status,
            status_sequence, status_effective_at, status_reason_code,
            replaced_by_referral_reference and bookable, which is true only for active.
        """
        try:
            referral = self._referral(referral_reference)
            return self._eligibility_public(referral)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_referrals(
        self,
        person_reference: Optional[str] = None,
        household_reference: Optional[str] = None,
        status: Optional[Literal["unresolved", "active", "withdrawn", "closed"]] = None,
        advice_area: Optional[
            Literal[
                "housing",
                "welfare_benefits",
                "debt",
                "employment",
                "consumer",
                "family",
                "immigration",
            ]
        ] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List referrals filtered by person, household, status or advice area.

        All filters are optional and combine with AND; with no filters every referral
        is listed. Use it to find the case a caller is talking about, or to check for an
        existing open referral before opening another.

        Args:
            person_reference: Restrict to referrals raised for this person reference.
            household_reference: Restrict to referrals raised against this household.
            status: One of unresolved, active, withdrawn, closed.
            advice_area: One of housing, welfare_benefits, debt, employment, consumer,
                family, immigration.
            limit: Maximum rows to return, 1-100. Defaults to 25.
            offset: Rows to skip for pagination. Defaults to 0.

        Returns:
            total_size, returned and records ordered by opened_at descending then
            referral_reference; each row carries referral_reference, person_reference,
            household_reference, advice_area, subject, status, status_sequence,
            status_effective_at, status_reason_code and bookable.
        """
        try:
            limit = self._require_int(limit, "limit")
            offset = self._require_int(offset, "offset")
            if limit < 1 or limit > 100:
                raise _Refusal("invalid_request", "limit must be between 1 and 100", "limit")
            if offset < 0:
                raise _Refusal("invalid_request", "offset must be 0 or greater", "offset")
            if status is not None and status not in REFERRAL_STATUSES:
                raise _Refusal(
                    "invalid_request",
                    "status must be one of unresolved, active, withdrawn, closed",
                    "status",
                )
            if advice_area is not None and advice_area not in ADVICE_AREAS:
                raise _Refusal(
                    "invalid_request",
                    "advice_area must be one of " + ", ".join(ADVICE_AREAS),
                    "advice_area",
                )
            rows = []
            for referral in self.config.referrals.values():
                if person_reference is not None and referral.person_reference != person_reference:
                    continue
                if (
                    household_reference is not None
                    and referral.household_reference != household_reference
                ):
                    continue
                if status is not None and referral.status != status:
                    continue
                if advice_area is not None and referral.advice_area != advice_area:
                    continue
                rows.append(referral)
            rows.sort(key=lambda r: (_neg_instant(r.opened_at), r.referral_reference))
            window = rows[offset: offset + limit]
            return {
                "total_size": len(rows),
                "returned": len(window),
                "records": [self._referral_row(r) for r in window],
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_reference_data(
        self,
        catalog: Optional[
            Literal[
                "referral_status",
                "status_reason",
                "advice_area",
                "match_key",
                "allowed_status_transitions",
            ]
        ] = None,
    ) -> dict:
        """Return the closed catalogs every write is validated against.

        Args:
            catalog: Optional single catalog to return: referral_status,
                status_reason, advice_area, match_key or allowed_status_transitions;
                omit for all of them.

        Returns:
            catalogs holding referral_status entries with bookable and terminal flags,
            status_reason grouped by withdrawal, closure and reopen, the advice_area and
            match_key code lists, and allowed_status_transitions.
        """
        try:
            available = {
                "referral_status": [
                    {
                        "code": code,
                        "bookable": STATUS_BOOKABLE[code],
                        "terminal": STATUS_TERMINAL[code],
                    }
                    for code in REFERRAL_STATUSES
                ],
                "status_reason": {
                    "withdrawal": [
                        {"code": code, "label": label}
                        for code, label in WITHDRAWAL_REASONS.items()
                    ],
                    "closure": [
                        {"code": code, "label": label}
                        for code, label in CLOSURE_REASONS.items()
                    ],
                    "reopen": [
                        {"code": code, "label": label}
                        for code, label in REOPEN_REASONS.items()
                    ],
                },
                "advice_area": list(ADVICE_AREAS),
                "match_key": list(MATCH_KEYS),
                "allowed_status_transitions": {
                    code: list(targets) for code, targets in ALLOWED_TRANSITIONS.items()
                },
            }
            if catalog is None:
                return {"catalogs": available}
            if catalog not in available:
                raise _Refusal(
                    "invalid_request",
                    "catalog must be one of " + ", ".join(available.keys()),
                    "catalog",
                )
            return {"catalogs": {catalog: available[catalog]}}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_call_resolution(self, call_reference: str) -> dict:
        """Resolve a CallDesk call reference to the person and household already bound to it.

        Use it to recognise a repeat call before recording any new match, and to find
        the current match when a correction is needed.

        Args:
            call_reference: Opaque CallDesk call reference as supplied by the handling
                adviser, for example CALL-2026-0720-0051.

        Returns:
            resolved, call_reference, identity_match (the current match or null) with
            person, household, matched_keys and candidates_considered, the person's
            display_name and record_status, and history listing superseded or void
            matches for the same call.
        """
        try:
            call = self._require_text(call_reference, "call_reference")
            for_call = [
                m for m in self.config.identity_matches.values() if m.call_reference == call
            ]
            current = [m for m in for_call if m.record_status == "current"]
            history = [m for m in for_call if m.record_status != "current"]
            history.sort(key=lambda m: (_neg_instant(m.recorded_at), m.match_reference))
            if not current:
                return {
                    "resolved": False,
                    "call_reference": call,
                    "identity_match": None,
                    "person": None,
                    "history": [self._match_public(m, include_stated=True) for m in history],
                }
            match = current[0]
            person = self.config.persons.get(match.person_reference)
            return {
                "resolved": True,
                "call_reference": call,
                "identity_match": self._match_public(match, include_stated=True),
                "person": (
                    {
                        "person_reference": person.person_reference,
                        "display_name": person.display_name,
                        "record_status": person.record_status,
                        "merged_into": person.merged_into,
                    }
                    if person is not None
                    else None
                ),
                "history": [self._match_public(m, include_stated=True) for m in history],
            }
        except _Refusal as exc:
            return exc.payload()

    # -- identity writes ----------------------------------------------------

    @tool
    def record_identity_match(
        self,
        call_reference: str,
        person_reference: str,
        matched_keys: List[str],
        stated_name: str,
        stated_phone_numbers: Optional[List[str]] = None,
        stated_postcode: Optional[str] = None,
        stated_date_of_birth: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Bind a CallDesk call reference to an existing active person after a search.

        Every key in matched_keys must actually agree with the stored person record;
        matched_keys must contain surname and at least two distinct keys. The candidate
        list is derived from the stated details, never supplied by the caller. Refuses a
        merged person, an unknown person, a call that already carries a current match,
        or a key that disagrees.

        Args:
            call_reference: Opaque CallDesk call reference, stored as-is.
            person_reference: The active person this call is resolved to.
            matched_keys: At least two of surname, first_name, phone, postcode,
                date_of_birth, always including surname.
            stated_name: Full name as stated on the call, verbatim and unverified.
            stated_phone_numbers: Numbers stated on the call, digits-only strings or
                objects with number and label; may be empty.
            stated_postcode: Postcode stated on the call, normalized before comparison.
            stated_date_of_birth: Date of birth stated on the call as YYYY-MM-DD.
            note: Optional short note kept on the match.

        Returns:
            match with match_reference, call_reference, person_reference,
            household_reference, the stated values, matched_keys,
            candidates_considered, decision, record_status and recorded_at.
        """
        try:
            with self._transaction():
                call = self._require_text(call_reference, "call_reference")
                name = self._require_text(stated_name, "stated_name")
                person = self._person(person_reference)
                self._require_active(person)
                if not isinstance(matched_keys, list):
                    raise _Refusal(
                        "invalid_request", "matched_keys must be a list", "matched_keys"
                    )
                keys: List[str] = []
                for key in matched_keys:
                    if not isinstance(key, str) or key not in MATCH_KEYS:
                        raise _Refusal(
                            "invalid_request",
                            "matched_keys items must be one of " + ", ".join(MATCH_KEYS),
                            "matched_keys",
                        )
                    if key not in keys:
                        keys.append(key)
                if "surname" not in keys:
                    raise _Refusal(
                        "match_key_disagrees",
                        "surname must be one of the matched keys; a name alone is not identity",
                        "matched_keys",
                    )
                if len(keys) < 2:
                    raise _Refusal(
                        "insufficient_match_keys",
                        "at least two agreeing keys are required, including surname",
                        "matched_keys",
                    )
                phones = [r.number for r in self._phones_in(stated_phone_numbers, "stated_phone_numbers")]
                pc = self._norm_postcode(stated_postcode) if stated_postcode is not None else None
                dob = (
                    self._parse_date(stated_date_of_birth, "stated_date_of_birth")
                    if stated_date_of_birth is not None
                    else None
                )
                for existing in self.config.identity_matches.values():
                    if existing.call_reference == call and existing.record_status == "current":
                        raise _Refusal(
                            "duplicate_call_reference",
                            f"{call} already resolves to {existing.person_reference} via "
                            f"{existing.match_reference}; use correct_identity_match",
                            "call_reference",
                        )
                agreeing = self._agreeing_keys(person, name, phones, pc, dob)
                for key in keys:
                    if key not in agreeing:
                        raise _Refusal(
                            "match_key_disagrees",
                            f"{key} does not agree with the stored record for "
                            f"{person.person_reference}",
                            "matched_keys",
                        )
                candidates = self._candidates(
                    name, phones, pc, dob, exclude=[person.person_reference]
                )
                reference = self._allocate(
                    "MAT", "match_seq", self.config.identity_matches
                )
                match = IdentityMatch(
                    match_reference=reference,
                    call_reference=call,
                    person_reference=person.person_reference,
                    household_reference=person.household_reference,
                    stated_name=name,
                    stated_phone_numbers=phones,
                    stated_postcode=pc,
                    stated_date_of_birth=dob,
                    matched_keys=keys,
                    candidates_considered=candidates,
                    decision="matched_existing",
                    distinct_person_justification=None,
                    note=note,
                    record_status="current",
                    superseded_by=None,
                    correction_reason=None,
                    recorded_at=self._now(),
                )
                self.config.identity_matches[reference] = match
                return {"match": self._match_public(match, include_stated=True)}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def create_person(
        self,
        full_name: str,
        no_safe_match_confirmed: bool,
        date_of_birth: Optional[str] = None,
        stated_phone_numbers: Optional[List[Union[str, dict]]] = None,
        postcode: Optional[str] = None,
        household_reference: Optional[str] = None,
        address_line1: Optional[str] = None,
        address_line2: Optional[str] = None,
        town: str = "Millbrook",
        source_call_reference: Optional[str] = None,
        distinct_person_justification: Optional[str] = None,
    ) -> dict:
        """Mint a new person reference after a completed search shows no safe match.

        Requires no_safe_match_confirmed true, the coordinator's attestation that
        search_people found no safe match, and a logged search_people run whose name
        fragment occurs in full_name and whose number and postcode criteria are absent or
        equal to the stated values; without one the call is refused with search_required.
        If an active person agrees on two or more keys, creation is refused with
        duplicates_detected unless distinct_person_justification is supplied; the
        candidate stays in candidates_considered either way. Supply either an existing
        household_reference or address_line1 with postcode.

        Args:
            full_name: The caller's full name as stated, unverified; the last token is
                the surname used for duplicate testing.
            no_safe_match_confirmed: Must be true, confirming that search_people found
                no safe match for the caller.
            date_of_birth: Stated date of birth as YYYY-MM-DD.
            stated_phone_numbers: Stated numbers, digits-only strings or objects with
                number and label.
            postcode: Stated postcode, normalized to uppercase with a single space
                before the final three characters.
            household_reference: Existing household to link to, instead of an address.
            address_line1: First address line when creating or reusing a household.
            address_line2: Second address line, if any.
            town: Town for a new household. Defaults to Millbrook.
            source_call_reference: Opaque CallDesk call reference for the creating call.
            distinct_person_justification: Verbatim reason for overriding a two-key
                duplicate candidate.

        Returns:
            person, household and identity_match; the match carries decision created_new
            plus matched_keys and candidates_considered. Later calls resolve through
            person_reference and household_reference.
        """
        try:
            with self._transaction():
                name = self._require_text(full_name, "full_name")
                confirmed = self._require_bool(
                    no_safe_match_confirmed, "no_safe_match_confirmed"
                )
                if not confirmed:
                    raise _Refusal(
                        "search_required",
                        "no_safe_match_confirmed must be true after running search_people",
                        "no_safe_match_confirmed",
                    )
                if not name.split():
                    raise _Refusal("invalid_request", "full_name must not be blank", "full_name")
                phone_records = self._phones_in(stated_phone_numbers, "stated_phone_numbers")
                phones = [record.number for record in phone_records]
                pc = self._norm_postcode(postcode) if postcode is not None else None
                dob = (
                    self._parse_date(date_of_birth, "date_of_birth")
                    if date_of_birth is not None
                    else None
                )
                if not isinstance(town, str) or not town.strip():
                    raise _Refusal("invalid_request", "town must not be blank", "town")
                if self._covering_search_run(name, phones, pc) is None:
                    raise _Refusal(
                        "search_required",
                        "no_safe_match_confirmed needs a logged search_people run whose "
                        f"name fragment occurs in {name.strip()} and whose number and "
                        "postcode criteria are absent or equal to the stated values; run "
                        "search_people first",
                        "no_safe_match_confirmed",
                    )
                candidates = self._candidates(name, phones, pc, dob, exclude=[])
                blocking = [c for c in candidates if len(c.matched_keys) >= 2]
                if blocking and distinct_person_justification is None:
                    listed = ", ".join(
                        f"{c.person_reference} on {len(c.matched_keys)} keys" for c in blocking
                    )
                    raise _Refusal(
                        "duplicates_detected",
                        f"Candidate agrees on 2 or more keys ({listed}); supply "
                        "distinct_person_justification or match the existing person",
                        "no_safe_match_confirmed",
                    )
                if distinct_person_justification is not None:
                    self._require_text(
                        distinct_person_justification, "distinct_person_justification"
                    )
                household, _created = self._resolve_household(
                    household_reference, address_line1, address_line2, town, pc
                )
                target_pc = pc if pc is not None else self._norm_postcode(household.postcode)
                now = self._now()
                reference = self._allocate("PER", "person_seq", self.config.persons)
                numbers: List[StatedContactNumber] = []
                for record in phone_records:
                    record.source_call_reference = source_call_reference
                    numbers.append(record)
                person = Person(
                    person_reference=reference,
                    display_name=name,
                    name_variants=[NameVariant(name=name, first_recorded_at=now)],
                    date_of_birth=dob,
                    stated_contact_numbers=numbers,
                    postcode=target_pc,
                    household_reference=household.household_reference,
                    household_links=[
                        HouseholdLink(
                            household_reference=household.household_reference,
                            linked_at=now,
                            unlinked_at=None,
                        )
                    ],
                    record_status="active",
                    merged_into=None,
                    value_history=[],
                    created_at=now,
                    updated_at=now,
                )
                self.config.persons[reference] = person
                if reference not in household.member_references:
                    household.member_references.append(reference)
                    household.updated_at = now
                agreeing = self._agreeing_keys(person, name, phones, pc, dob)
                if "surname" not in agreeing:
                    agreeing = ["surname"] + agreeing
                match_reference = self._allocate(
                    "MAT", "match_seq", self.config.identity_matches
                )
                match = IdentityMatch(
                    match_reference=match_reference,
                    call_reference=(
                        source_call_reference
                        if source_call_reference
                        else f"CALL-UNSPECIFIED-{reference}"
                    ),
                    person_reference=reference,
                    household_reference=household.household_reference,
                    stated_name=name,
                    stated_phone_numbers=phones,
                    stated_postcode=pc,
                    stated_date_of_birth=dob,
                    matched_keys=self._unique(agreeing),
                    candidates_considered=candidates,
                    decision="created_new",
                    distinct_person_justification=distinct_person_justification,
                    note=None,
                    record_status="current",
                    superseded_by=None,
                    correction_reason=None,
                    recorded_at=now,
                )
                self.config.identity_matches[match_reference] = match
                return {
                    "person": self._person_public(person),
                    "household": self._household_public(household),
                    "identity_match": self._match_public(match, include_stated=True),
                }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def correct_person_details(
        self,
        person_reference: str,
        reason: str,
        display_name: Optional[str] = None,
        date_of_birth: Optional[str] = None,
        stated_phone: Optional[dict] = None,
        postcode: Optional[str] = None,
    ) -> dict:
        """Correct a stated person detail, appending the change instead of overwriting it.

        At least one of display_name, date_of_birth, stated_phone, postcode must be
        supplied and must differ from the stored value, otherwise the call is refused.
        A new display name becomes current and is added to name_variants; a stated phone
        is appended when the digits are not already present. Refuses a merged person.

        Args:
            person_reference: Person to correct, from search_people or get_person.
            reason: Why the detail is being corrected; stored on every history entry.
            display_name: Corrected full name as now stated.
            date_of_birth: Corrected date of birth as YYYY-MM-DD.
            stated_phone: A further stated number as an object with number and optional
                label, for example {"number": "07700900412", "label": "mobile"}.
            postcode: Corrected postcode, normalized before storage.

        Returns:
            person with its full append-only value_history, plus the value_history
            entries this call appended, each naming the field, previous and new value.
        """
        try:
            with self._transaction():
                person = self._person(person_reference)
                self._require_active(person)
                why = self._require_text(reason, "reason")
                if (
                    display_name is None
                    and date_of_birth is None
                    and stated_phone is None
                    and postcode is None
                ):
                    raise _Refusal(
                        "empty_change_set",
                        "Supply at least one of display_name, date_of_birth, "
                        "stated_phone, postcode",
                        "display_name",
                    )
                now = self._now()
                appended: List[ValueHistoryEntry] = []

                def record(field: str, previous, new) -> None:
                    appended.append(
                        ValueHistoryEntry(
                            field=field,
                            previous_value=None if previous is None else str(previous),
                            new_value=None if new is None else str(new),
                            reason=why,
                            recorded_at=now,
                        )
                    )

                if display_name is not None:
                    new_name = self._require_text(display_name, "display_name")
                    if new_name != person.display_name:
                        record("display_name", person.display_name, new_name)
                        person.display_name = new_name
                        if not any(v.name == new_name for v in person.name_variants):
                            person.name_variants.append(
                                NameVariant(name=new_name, first_recorded_at=now)
                            )
                if date_of_birth is not None:
                    new_dob = self._parse_date(date_of_birth, "date_of_birth")
                    if new_dob != person.date_of_birth:
                        record("date_of_birth", person.date_of_birth, new_dob)
                        person.date_of_birth = new_dob
                if postcode is not None:
                    new_pc = self._norm_postcode(self._require_text(postcode, "postcode"))
                    if new_pc is None:
                        raise _Refusal("invalid_request", "postcode must not be blank", "postcode")
                    if new_pc != person.postcode:
                        record("postcode", person.postcode, new_pc)
                        person.postcode = new_pc
                if stated_phone is not None:
                    if not isinstance(stated_phone, dict) or "number" not in stated_phone:
                        raise _Refusal(
                            "invalid_request",
                            "stated_phone must be an object with a number",
                            "stated_phone",
                        )
                    label = stated_phone.get("label")
                    if label is not None and not isinstance(label, str):
                        raise _Refusal(
                            "invalid_request", "stated_phone label must be a string",
                            "stated_phone",
                        )
                    digits = self._digits(
                        self._require_text(stated_phone.get("number"), "stated_phone")
                    )
                    if not digits:
                        raise _Refusal(
                            "invalid_request", "stated_phone number must contain digits",
                            "stated_phone",
                        )
                    if not any(e.number == digits for e in person.stated_contact_numbers):
                        record("stated_contact_numbers", None, digits)
                        person.stated_contact_numbers.append(
                            StatedContactNumber(
                                number=digits,
                                label=label,
                                first_recorded_at=now,
                                source_call_reference=None,
                            )
                        )
                if not appended:
                    raise _Refusal(
                        "no_change",
                        f"Nothing differs from the stored record for {person.person_reference}",
                        "display_name",
                    )
                person.value_history.extend(appended)
                person.updated_at = now
                return {
                    "person": self._person_public(person),
                    "value_history": [
                        {
                            "field": e.field,
                            "previous_value": e.previous_value,
                            "new_value": e.new_value,
                            "reason": e.reason,
                            "recorded_at": e.recorded_at,
                        }
                        for e in appended
                    ],
                }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def move_person_to_household(
        self,
        person_reference: str,
        reason: str,
        household_reference: Optional[str] = None,
        address_line1: Optional[str] = None,
        address_line2: Optional[str] = None,
        town: str = "Millbrook",
        postcode: Optional[str] = None,
    ) -> dict:
        """Relink an active person to another household, keeping the earlier link in history.

        Supply either an existing household_reference or address_line1 with postcode for a
        newly stated address. Referrals already opened keep their original household; only
        the person's current link moves. Refuses a no-op move and a merged person.

        Args:
            person_reference: Person to relink, from search_people or get_person.
            reason: Why the link is changing; stored on the postcode value-history entry.
            household_reference: Existing household to move to.
            address_line1: First line of a newly stated address.
            address_line2: Second line of a newly stated address, if any.
            town: Town for a newly created household. Defaults to Millbrook.
            postcode: Postcode of a newly stated address, required with address_line1.

        Returns:
            person with its household_links history, previous_household (or null) and the
            household now linked, each with reference, address and members.
        """
        try:
            with self._transaction():
                person = self._person(person_reference)
                self._require_active(person)
                why = self._require_text(reason, "reason")
                if household_reference is None and address_line1 is None and postcode is None:
                    raise _Refusal(
                        "empty_change_set",
                        "Supply either household_reference or address_line1 with postcode",
                        "household_reference",
                    )
                if not isinstance(town, str) or not town.strip():
                    raise _Refusal("invalid_request", "town must not be blank", "town")
                if household_reference is not None:
                    target = self._household(household_reference)
                else:
                    if address_line1 is None or postcode is None:
                        raise _Refusal(
                            "invalid_request",
                            "A newly stated address needs both address_line1 and postcode",
                            "address_line1" if address_line1 is None else "postcode",
                        )
                    existing = None
                    norm = self._norm_postcode(postcode)
                    for candidate in self.config.households.values():
                        if (
                            self._norm_postcode(candidate.postcode) == norm
                            and candidate.address_line1.strip().lower()
                            == address_line1.strip().lower()
                        ):
                            existing = candidate
                            break
                    if existing is not None:
                        target = existing
                    else:
                        target, _created = self._resolve_household(
                            None, address_line1, address_line2, town, postcode
                        )
                if person.household_reference == target.household_reference:
                    raise _Refusal(
                        "no_change",
                        f"{person.person_reference} is already linked to "
                        f"{target.household_reference}",
                        "household_reference",
                    )
                now = self._now()
                previous = None
                if person.household_reference is not None:
                    previous = self.config.households.get(person.household_reference)
                self._attach_person_to_household(person, target)
                new_pc = self._norm_postcode(target.postcode)
                if new_pc != person.postcode:
                    person.value_history.append(
                        ValueHistoryEntry(
                            field="postcode",
                            previous_value=person.postcode,
                            new_value=new_pc,
                            reason=why,
                            recorded_at=now,
                        )
                    )
                    person.postcode = new_pc
                return {
                    "person": self._person_public(person),
                    "previous_household": (
                        self._household_public(previous) if previous is not None else None
                    ),
                    "household": self._household_public(target),
                }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def merge_people(
        self,
        master_person_reference: str,
        merged_person_references: List[str],
        reason: str,
    ) -> dict:
        """Fold duplicate person records into one master and write a merge manifest.

        Each merged person becomes read-only with merged_into set; their referrals and
        household links move to the master, and their name variants and stated numbers
        are copied to the master where new. Identity-match history is not rewritten.
        Refuses a self-merge, a repeat, or any person already merged.

        Args:
            master_person_reference: The active person that survives the merge.
            merged_person_references: One or more distinct active PER- references to fold
                into the master.
            reason: Why the records are merged, stored verbatim on the manifest.

        Returns:
            merge (the manifest with moved_referrals and previous_household_links),
            master_person and merged_people; keep merge_reference for a later split.
        """
        try:
            with self._transaction():
                master = self._person(master_person_reference)
                self._require_active(master)
                why = self._require_text(reason, "reason")
                if not isinstance(merged_person_references, list) or not merged_person_references:
                    raise _Refusal(
                        "invalid_merge",
                        "merged_person_references must list at least one person",
                        "merged_person_references",
                    )
                merged: List[Person] = []
                for reference in merged_person_references:
                    if not isinstance(reference, str) or not reference.strip():
                        raise _Refusal(
                            "invalid_request",
                            "merged_person_references items must be PER- references",
                            "merged_person_references",
                        )
                    if reference == master.person_reference:
                        raise _Refusal(
                            "invalid_merge",
                            f"{reference} cannot be merged into itself",
                            "merged_person_references",
                        )
                    if any(p.person_reference == reference for p in merged):
                        raise _Refusal(
                            "invalid_merge",
                            f"{reference} is listed more than once",
                            "merged_person_references",
                        )
                    person = self._person(reference, "merged_person_references")
                    if person.record_status == "merged":
                        raise _Refusal(
                            "merged_person",
                            f"{person.person_reference} is already merged into "
                            f"{person.merged_into}",
                            "merged_person_references",
                        )
                    merged.append(person)
                now = self._now()
                moved: List[MovedReferral] = []
                links: List[PreviousHouseholdLink] = []
                for person in merged:
                    links.append(
                        PreviousHouseholdLink(
                            person_reference=person.person_reference,
                            household_reference=person.household_reference,
                        )
                    )
                    for referral in sorted(
                        self.config.referrals.values(), key=lambda r: r.referral_reference
                    ):
                        if referral.person_reference != person.person_reference:
                            continue
                        moved.append(
                            MovedReferral(
                                referral_reference=referral.referral_reference,
                                previous_person_reference=person.person_reference,
                                previous_household_reference=referral.household_reference,
                            )
                        )
                        referral.person_reference = master.person_reference
                        referral.household_reference = master.household_reference
                        referral.updated_at = now
                    if person.household_reference is not None:
                        household = self.config.households.get(person.household_reference)
                        if household is not None:
                            household.member_references = [
                                r for r in household.member_references
                                if r != person.person_reference
                            ]
                            household.updated_at = now
                    for link in person.household_links:
                        if link.unlinked_at is None:
                            link.unlinked_at = now
                    person.household_reference = None
                    person.record_status = "merged"
                    person.merged_into = master.person_reference
                    person.updated_at = now
                    for variant in person.name_variants:
                        if not any(v.name == variant.name for v in master.name_variants):
                            master.name_variants.append(variant)
                    for number in person.stated_contact_numbers:
                        if not any(
                            e.number == number.number for e in master.stated_contact_numbers
                        ):
                            master.stated_contact_numbers.append(number)
                master.updated_at = now
                reference = self._allocate("MRG", "merge_seq", self.config.merge_records)
                manifest = MergeRecord(
                    merge_reference=reference,
                    master_person_reference=master.person_reference,
                    merged_person_references=[p.person_reference for p in merged],
                    moved_referrals=moved,
                    previous_household_links=links,
                    reason=why,
                    merged_at=now,
                    record_status="current",
                    split_at=None,
                    split_reason=None,
                )
                self.config.merge_records[reference] = manifest
                return {
                    "merge": self._merge_public(manifest),
                    "master_person": {
                        "person_reference": master.person_reference,
                        "display_name": master.display_name,
                        "record_status": master.record_status,
                        "merged_into": master.merged_into,
                        "updated_at": master.updated_at,
                    },
                    "merged_people": [
                        {
                            "person_reference": p.person_reference,
                            "record_status": p.record_status,
                            "merged_into": p.merged_into,
                        }
                        for p in merged
                    ],
                }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def split_merged_person(self, merge_reference: str, reason: str) -> dict:
        """Reverse a mistaken merge, restoring exactly what the manifest recorded.

        The merged person becomes active again with their previous household link
        reopened, and only the referrals listed in moved_referrals return to them.
        Referrals opened against the master after merged_at stay with the master.

        Args:
            merge_reference: Manifest to reverse, from merge_people or get_person.
            reason: Why the merge is being reversed, stored as split_reason.

        Returns:
            merge with record_status split, split_at and split_reason,
            restored_people with their household links, and restored_referrals.
        """
        try:
            with self._transaction():
                manifest = (
                    self.config.merge_records.get(merge_reference)
                    if isinstance(merge_reference, str)
                    else None
                )
                if manifest is None:
                    raise _Refusal(
                        "not_found",
                        f"No merge with reference {merge_reference}",
                        "merge_reference",
                    )
                why = self._require_text(reason, "reason")
                if manifest.record_status == "split":
                    raise _Refusal(
                        "already_split",
                        f"{manifest.merge_reference} was already split at {manifest.split_at}",
                        "merge_reference",
                    )
                for link in manifest.previous_household_links:
                    if link.household_reference is None:
                        continue
                    if link.household_reference not in self.config.households:
                        raise _Refusal(
                            "not_found",
                            f"Household {link.household_reference} recorded on "
                            f"{manifest.merge_reference} no longer exists",
                            "merge_reference",
                        )
                now = self._now()
                restored_people = []
                for link in manifest.previous_household_links:
                    person = self.config.persons.get(link.person_reference)
                    if person is None or person.merged_into != manifest.master_person_reference:
                        continue
                    person.record_status = "active"
                    person.merged_into = None
                    person.updated_at = now
                    if link.household_reference is not None:
                        household = self.config.households[link.household_reference]
                        person.household_reference = link.household_reference
                        for entry in person.household_links:
                            if (
                                entry.household_reference == link.household_reference
                                and entry.unlinked_at is not None
                            ):
                                entry.unlinked_at = None
                                break
                        else:
                            person.household_links.append(
                                HouseholdLink(
                                    household_reference=link.household_reference,
                                    linked_at=now,
                                    unlinked_at=None,
                                )
                            )
                        if person.person_reference not in household.member_references:
                            household.member_references.append(person.person_reference)
                            household.updated_at = now
                        person.postcode = self._norm_postcode(household.postcode)
                    restored_people.append(
                        {
                            "person_reference": person.person_reference,
                            "record_status": person.record_status,
                            "merged_into": person.merged_into,
                            "household_reference": person.household_reference,
                        }
                    )
                restored_referrals = []
                for moved in manifest.moved_referrals:
                    referral = self.config.referrals.get(moved.referral_reference)
                    if referral is None:
                        continue
                    if referral.person_reference != manifest.master_person_reference:
                        continue
                    referral.person_reference = moved.previous_person_reference
                    referral.household_reference = moved.previous_household_reference
                    referral.updated_at = now
                    restored_referrals.append(
                        {
                            "referral_reference": referral.referral_reference,
                            "person_reference": referral.person_reference,
                            "household_reference": referral.household_reference,
                        }
                    )
                manifest.record_status = "split"
                manifest.split_at = now
                manifest.split_reason = why
                return {
                    "merge": self._merge_public(manifest),
                    "restored_people": restored_people,
                    "restored_referrals": restored_referrals,
                }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def correct_identity_match(
        self,
        match_reference: str,
        reason: str,
        person_reference: Optional[str] = None,
    ) -> dict:
        """Repair a mistaken identity match by superseding it or voiding the call.

        Supply person_reference to record the corrected resolution; the call's stated
        details must still agree with that person on surname plus one other key. Omit it
        to void the call so it resolves to nobody. Only referrals whose
        source_call_reference equals this call's reference are re-pointed.

        Args:
            match_reference: The current match to correct, from get_person or
                get_call_resolution.
            reason: Why the match is wrong, stored as correction_reason on the old match.
            person_reference: The correct active person for this call, or omitted to void.

        Returns:
            superseded_match, replacement_match (or null when voided) and
            repointed_referral_references; the call then resolves to the replacement.
        """
        try:
            with self._transaction():
                match = (
                    self.config.identity_matches.get(match_reference)
                    if isinstance(match_reference, str)
                    else None
                )
                if match is None:
                    raise _Refusal(
                        "not_found",
                        f"No identity match with reference {match_reference}",
                        "match_reference",
                    )
                why = self._require_text(reason, "reason")
                if match.record_status != "current":
                    raise _Refusal(
                        "match_not_current",
                        f"{match.match_reference} is {match.record_status} and cannot be corrected",
                        "match_reference",
                    )
                now = self._now()
                replacement: Optional[IdentityMatch] = None
                repointed: List[str] = []
                if person_reference is None:
                    match.record_status = "void"
                    match.superseded_by = None
                    match.correction_reason = why
                else:
                    person = self._person(person_reference)
                    self._require_active(person)
                    agreeing = self._agreeing_keys(
                        person,
                        match.stated_name,
                        list(match.stated_phone_numbers),
                        match.stated_postcode,
                        match.stated_date_of_birth,
                    )
                    if "surname" not in agreeing or len(agreeing) < 2:
                        raise _Refusal(
                            "match_key_disagrees",
                            f"the stated details agree with {person.person_reference} on "
                            f"{', '.join(agreeing) if agreeing else 'no keys'}; a correction "
                            "must agree on surname and one other key",
                            "person_reference",
                        )
                    candidates = self._candidates(
                        match.stated_name,
                        list(match.stated_phone_numbers),
                        match.stated_postcode,
                        match.stated_date_of_birth,
                        exclude=[person.person_reference],
                    )
                    new_reference = self._allocate(
                        "MAT", "match_seq", self.config.identity_matches
                    )
                    replacement = IdentityMatch(
                        match_reference=new_reference,
                        call_reference=match.call_reference,
                        person_reference=person.person_reference,
                        household_reference=person.household_reference,
                        stated_name=match.stated_name,
                        stated_phone_numbers=list(match.stated_phone_numbers),
                        stated_postcode=match.stated_postcode,
                        stated_date_of_birth=match.stated_date_of_birth,
                        matched_keys=self._unique(agreeing),
                        candidates_considered=candidates,
                        decision="matched_existing",
                        distinct_person_justification=None,
                        note=match.note,
                        record_status="current",
                        superseded_by=None,
                        correction_reason=None,
                        recorded_at=now,
                    )
                    self.config.identity_matches[new_reference] = replacement
                    match.record_status = "superseded"
                    match.superseded_by = new_reference
                    match.correction_reason = why
                    for referral in sorted(
                        self.config.referrals.values(), key=lambda r: r.referral_reference
                    ):
                        if referral.source_call_reference != match.call_reference:
                            continue
                        referral.person_reference = person.person_reference
                        referral.household_reference = person.household_reference
                        referral.updated_at = now
                        repointed.append(referral.referral_reference)
                return {
                    "superseded_match": self._match_public(match),
                    "replacement_match": (
                        self._match_public(replacement) if replacement is not None else None
                    ),
                    "repointed_referral_references": repointed,
                }
        except _Refusal as exc:
            return exc.payload()

    # -- referral writes ----------------------------------------------------

    @tool
    def open_referral(
        self,
        person_reference: str,
        advice_area: Literal[
            "housing",
            "welfare_benefits",
            "debt",
            "employment",
            "consumer",
            "family",
            "immigration",
        ],
        subject: str,
        summary: Optional[str] = None,
        source_call_reference: Optional[str] = None,
    ) -> dict:
        """Open the shared case key other AdviceLine members cite, starting unresolved.

        The referral is not bookable until set_referral_status activates it. Refuses a
        merged person, a person with no current household link, an unknown advice area or
        a subject outside 1-200 characters.

        Args:
            person_reference: Active person the referral is raised for.
            advice_area: One of housing, welfare_benefits, debt, employment, consumer,
                family, immigration.
            subject: Short case subject of 1-200 characters.
            summary: Optional short case summary, revisable through update_referral.
            source_call_reference: Opaque CallDesk call reference the referral arose
                from; the only basis for a later identity-match re-pointing.

        Returns:
            referral with referral_reference, person and household references, status
            unresolved, status_sequence 1, its first status_history and revision entries,
            opened_at and source_call_reference.
        """
        try:
            with self._transaction():
                person = self._person(person_reference)
                self._require_active(person)
                if advice_area not in ADVICE_AREAS:
                    raise _Refusal(
                        "invalid_request",
                        "advice_area must be one of " + ", ".join(ADVICE_AREAS),
                        "advice_area",
                    )
                text = self._require_text(subject, "subject")
                if len(text) > 200:
                    raise _Refusal(
                        "invalid_request", "subject must be at most 200 characters", "subject"
                    )
                if summary is not None and not isinstance(summary, str):
                    raise _Refusal("invalid_request", "summary must be a string", "summary")
                if source_call_reference is not None:
                    self._require_text(source_call_reference, "source_call_reference")
                if person.household_reference is None:
                    raise _Refusal(
                        "no_household",
                        f"{person.person_reference} has no current household link",
                        "person_reference",
                    )
                now = self._now()
                reference = self._allocate("REF", "referral_seq", self.config.referrals)
                referral = Referral(
                    referral_reference=reference,
                    person_reference=person.person_reference,
                    household_reference=person.household_reference,
                    advice_area=advice_area,
                    subject=text,
                    summary=summary,
                    revision_sequence=1,
                    revisions=[
                        RevisionEntry(
                            revision=1,
                            subject=text,
                            advice_area=advice_area,
                            summary=summary,
                            recorded_at=now,
                        )
                    ],
                    status="unresolved",
                    status_reason_code=None,
                    status_effective_at=now,
                    status_sequence=1,
                    status_history=[
                        StatusHistoryEntry(
                            sequence=1,
                            from_status=None,
                            to_status="unresolved",
                            reason_code=None,
                            effective_at=now,
                            note=None,
                            recorded_at=now,
                        )
                    ],
                    corrections=[],
                    replaced_by_referral_reference=None,
                    source_call_reference=source_call_reference,
                    opened_at=now,
                    updated_at=now,
                )
                self.config.referrals[reference] = referral
                return {"referral": self._referral_public(referral)}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def update_referral(
        self,
        referral_reference: str,
        subject: Optional[str] = None,
        advice_area: Optional[
            Literal[
                "housing",
                "welfare_benefits",
                "debt",
                "employment",
                "consumer",
                "family",
                "immigration",
            ]
        ] = None,
        summary: Optional[str] = None,
    ) -> dict:
        """Revise a referral's subject, advice area or summary as a recorded revision.

        Any status may be revised, including withdrawn and closed, because wording fixes
        remain legitimate after a terminal outcome. At least one supplied value must
        differ from the stored one. Person, household, status and eligibility are
        untouched.

        Args:
            referral_reference: Referral to revise, from open_referral or list_referrals.
            subject: New subject of 1-200 characters.
            advice_area: New advice area from the catalog.
            summary: New short summary; an empty string clears it.

        Returns:
            referral with revision_sequence incremented, the current subject, advice_area
            and summary, and the full append-only revisions array.
        """
        try:
            with self._transaction():
                referral = self._referral(referral_reference)
                if subject is None and advice_area is None and summary is None:
                    raise _Refusal(
                        "empty_change_set",
                        "Supply at least one of subject, advice_area, summary with a new "
                        "value",
                        "subject",
                    )
                new_subject = referral.subject
                if subject is not None:
                    new_subject = self._require_text(subject, "subject")
                    if len(new_subject) > 200:
                        raise _Refusal(
                            "invalid_request",
                            "subject must be at most 200 characters",
                            "subject",
                        )
                new_area = referral.advice_area
                if advice_area is not None:
                    if advice_area not in ADVICE_AREAS:
                        raise _Refusal(
                            "invalid_request",
                            "advice_area must be one of " + ", ".join(ADVICE_AREAS),
                            "advice_area",
                        )
                    new_area = advice_area
                new_summary = referral.summary
                if summary is not None:
                    if not isinstance(summary, str):
                        raise _Refusal(
                            "invalid_request", "summary must be a string", "summary"
                        )
                    new_summary = summary if summary != "" else None
                if (
                    new_subject == referral.subject
                    and new_area == referral.advice_area
                    and new_summary == referral.summary
                ):
                    raise _Refusal(
                        "empty_change_set",
                        "Supply at least one of subject, advice_area, summary with a new "
                        "value",
                        "subject",
                    )
                now = self._now()
                referral.subject = new_subject
                referral.advice_area = new_area
                referral.summary = new_summary
                referral.revision_sequence += 1
                referral.revisions.append(
                    RevisionEntry(
                        revision=referral.revision_sequence,
                        subject=new_subject,
                        advice_area=new_area,
                        summary=new_summary,
                        recorded_at=now,
                    )
                )
                referral.updated_at = now
                return {"referral": self._referral_public(referral)}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def set_referral_status(
        self,
        referral_reference: str,
        status: Literal["active", "withdrawn", "closed"],
        reason_code: Optional[str] = None,
        effective_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        replaced_by_referral_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Move a referral to a new status and thereby decide the eligibility answer.

        Legal moves are unresolved to active or withdrawn, active to withdrawn or closed,
        and withdrawn to active (reopen); nothing leaves closed. Withdrawal, closure and
        reopen require a catalog reason_code, and duplicate_referral additionally requires
        replaced_by_referral_reference naming another existing referral. The effective
        instant defaults to now, may not be in the future and may not precede opened_at.

        Args:
            referral_reference: Referral whose status changes.
            status: Target status: active, withdrawn or closed.
            reason_code: Withdrawal codes caller_declined, duplicate_referral,
                outside_service_scope, referred_elsewhere, no_contact,
                advice_not_required; closure codes advice_given, case_completed,
                transferred; reopen codes caller_returned, referred_again.
            effective_at: ISO 8601 instant with the Europe/London offset, for example
                2026-07-20T15:25:00+01:00. Defaults to the current instant.
            replaced_by_referral_reference: Successor referral, required only when
                reason_code is duplicate_referral.
            note: Optional short note stored on the history entry.

        Returns:
            referral with the new status, status_sequence, status_reason_code,
            status_effective_at and the appended status_history entry.
        """
        try:
            with self._transaction():
                referral = self._referral(referral_reference)
                if status not in REFERRAL_STATUSES:
                    raise _Refusal(
                        "invalid_request",
                        "status must be one of active, withdrawn, closed",
                        "status",
                    )
                if status == "unresolved":
                    raise _Refusal(
                        "invalid_request",
                        "unresolved is only set when a referral is opened",
                        "status",
                    )
                current = referral.status
                allowed = ALLOWED_TRANSITIONS.get(current, [])
                if status not in allowed:
                    if current == "closed":
                        raise _Refusal(
                            "illegal_transition",
                            "closed is terminal; open a new referral instead",
                            "status",
                        )
                    raise _Refusal(
                        "illegal_transition",
                        f"{current} cannot move to {status}; allowed targets are "
                        + (", ".join(allowed) if allowed else "none"),
                        "status",
                    )
                now = self._now()
                if effective_at is not None:
                    moment = self._parse_instant(effective_at, "effective_at")
                    if moment > self._now_dt():
                        raise _Refusal(
                            "future_effective_at",
                            f"effective_at {moment.isoformat()} is later than the current "
                            f"instant {self._now()}",
                            "effective_at",
                        )
                    opened = self._parse_instant(referral.opened_at, "opened_at")
                    if moment < opened:
                        raise _Refusal(
                            "effective_at_before_opening",
                            f"effective_at {moment.isoformat()} precedes opened_at "
                            f"{referral.opened_at}",
                            "effective_at",
                        )
                    effective = moment.isoformat()
                else:
                    effective = now
                if status == "active" and current == "unresolved":
                    person = self.config.persons.get(referral.person_reference)
                    if person is None or person.record_status != "active":
                        raise _Refusal(
                            "merged_person",
                            f"{referral.person_reference} is not an active person; resolve "
                            "the caller to the master person",
                            "referral_reference",
                        )
                    if not referral.household_reference or (
                        referral.household_reference not in self.config.households
                    ):
                        raise _Refusal(
                            "no_household",
                            f"{referral.referral_reference} has no household to activate "
                            "against",
                            "referral_reference",
                        )
                    if not referral.advice_area or not referral.subject:
                        raise _Refusal(
                            "invalid_request",
                            f"{referral.referral_reference} needs an advice_area and a "
                            "subject before activation",
                            "referral_reference",
                        )
                if status == "withdrawn":
                    catalog = WITHDRAWAL_REASONS
                    group = "withdrawal"
                elif status == "closed":
                    catalog = CLOSURE_REASONS
                    group = "closure"
                elif current == "withdrawn":
                    catalog = REOPEN_REASONS
                    group = "reopen"
                else:
                    catalog = None
                    group = "activation"
                if catalog is None:
                    if reason_code is not None:
                        raise _Refusal(
                            "invalid_reason_code",
                            f"activating {referral.referral_reference} takes no reason code",
                            "reason_code",
                        )
                else:
                    if reason_code is None:
                        raise _Refusal(
                            "invalid_reason_code",
                            f"a {group} reason code is required: "
                            + ", ".join(catalog.keys()),
                            "reason_code",
                        )
                    if not isinstance(reason_code, str) or reason_code not in catalog:
                        raise _Refusal(
                            "invalid_reason_code",
                            f"{reason_code} is not a {group} reason; use one of "
                            + ", ".join(catalog.keys()),
                            "reason_code",
                        )
                successor = None
                if reason_code == "duplicate_referral":
                    if replaced_by_referral_reference is None:
                        raise _Refusal(
                            "invalid_request",
                            "duplicate_referral requires replaced_by_referral_reference "
                            "naming the successor referral",
                            "replaced_by_referral_reference",
                        )
                    if replaced_by_referral_reference == referral.referral_reference:
                        raise _Refusal(
                            "invalid_request",
                            "a referral cannot be replaced by itself",
                            "replaced_by_referral_reference",
                        )
                    self._referral(
                        replaced_by_referral_reference, "replaced_by_referral_reference"
                    )
                    successor = replaced_by_referral_reference
                elif replaced_by_referral_reference is not None:
                    raise _Refusal(
                        "invalid_request",
                        "replaced_by_referral_reference applies only to the "
                        "duplicate_referral reason",
                        "replaced_by_referral_reference",
                    )
                sequence = referral.status_sequence + 1
                referral.status_history.append(
                    StatusHistoryEntry(
                        sequence=sequence,
                        from_status=current,
                        to_status=status,
                        reason_code=reason_code,
                        effective_at=effective,
                        note=note,
                        recorded_at=now,
                    )
                )
                referral.status = status
                referral.status_reason_code = reason_code
                referral.status_effective_at = effective
                referral.status_sequence = sequence
                referral.replaced_by_referral_reference = successor
                referral.updated_at = now
                return {"referral": self._referral_public(referral)}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def correct_referral_status(
        self,
        referral_reference: str,
        status_sequence: int,
        reason: str,
        corrected_reason_code: Optional[str] = None,
        corrected_effective_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
    ) -> dict:
        """Correct the reason code or effective instant of a recorded status entry.

        The original values stay readable; the entry gains a corrected flag and the
        replacement values, one corrections entry is appended, and the eligibility read
        reflects the corrected instant. status_sequence does not change. A replacement
        reason must be legal for the entry's target status; a replacement instant may not
        be in the future or precede opened_at. When the current entry's reason stops being
        duplicate_referral, the successor referral pointer is cleared, because a successor
        applies only to that reason.

        Args:
            referral_reference: Referral whose history entry is corrected.
            status_sequence: The history entry to correct, from get_referral.
            reason: Why the entry is being corrected, stored on the correction entry.
            corrected_reason_code: Replacement reason code, legal for the entry's target
                status.
            corrected_effective_at: Replacement ISO 8601 instant with the Europe/London
                offset, not in the future and not before opened_at.

        Returns:
            referral with the corrected history entry and current reason and instant,
            plus the appended correction naming the field, previous and new value.
        """
        try:
            with self._transaction():
                referral = self._referral(referral_reference)
                seq = self._require_int(status_sequence, "status_sequence")
                why = self._require_text(reason, "reason")
                entry = None
                for candidate in referral.status_history:
                    if candidate.sequence == seq:
                        entry = candidate
                        break
                if entry is None:
                    raise _Refusal(
                        "not_found",
                        f"{referral.referral_reference} has no status history entry "
                        f"{status_sequence}",
                        "status_sequence",
                    )
                if corrected_reason_code is None and corrected_effective_at is None:
                    raise _Refusal(
                        "empty_change_set",
                        "Supply corrected_reason_code or corrected_effective_at",
                        "corrected_reason_code",
                    )
                now = self._now()
                corrections: List[StatusCorrection] = []
                if corrected_reason_code is not None:
                    target = entry.to_status
                    if target == "withdrawn":
                        catalog = WITHDRAWAL_REASONS
                        group = "withdrawal"
                    elif target == "closed":
                        catalog = CLOSURE_REASONS
                        group = "closure"
                    elif entry.from_status == "withdrawn" and target == "active":
                        catalog = REOPEN_REASONS
                        group = "reopen"
                    else:
                        raise _Refusal(
                            "invalid_reason_code",
                            f"status {target} was reached without a reason code and cannot "
                            "carry one",
                            "corrected_reason_code",
                        )
                    if (
                        not isinstance(corrected_reason_code, str)
                        or corrected_reason_code not in catalog
                    ):
                        raise _Refusal(
                            "invalid_reason_code",
                            f"{corrected_reason_code} is not a {group} reason; use one of "
                            + ", ".join(catalog.keys()),
                            "corrected_reason_code",
                        )
                    current_value = (
                        entry.corrected_reason_code
                        if entry.corrected_reason_code is not None
                        else entry.reason_code
                    )
                    if corrected_reason_code == current_value:
                        raise _Refusal(
                            "empty_change_set",
                            f"reason_code is already {corrected_reason_code}",
                            "corrected_reason_code",
                        )
                    entry.corrected = True
                    entry.corrected_reason_code = corrected_reason_code
                    corrections.append(
                        StatusCorrection(
                            status_sequence=seq,
                            field="reason_code",
                            previous_value=current_value,
                            new_value=corrected_reason_code,
                            reason=why,
                            recorded_at=now,
                        )
                    )
                if corrected_effective_at is not None:
                    moment = self._parse_instant(corrected_effective_at, "corrected_effective_at")
                    if moment > self._now_dt():
                        raise _Refusal(
                            "future_effective_at",
                            f"corrected_effective_at {moment.isoformat()} is later than the "
                            f"current instant {self._now()}",
                            "corrected_effective_at",
                        )
                    opened = self._parse_instant(referral.opened_at, "opened_at")
                    if moment < opened:
                        raise _Refusal(
                            "effective_at_before_opening",
                            f"corrected_effective_at {moment.isoformat()} precedes "
                            f"opened_at {referral.opened_at}",
                            "corrected_effective_at",
                        )
                    current_value = (
                        entry.corrected_effective_at
                        if entry.corrected_effective_at is not None
                        else entry.effective_at
                    )
                    if moment.isoformat() == current_value:
                        raise _Refusal(
                            "empty_change_set",
                            f"effective_at is already {current_value}",
                            "corrected_effective_at",
                        )
                    entry.corrected = True
                    entry.corrected_effective_at = moment.isoformat()
                    corrections.append(
                        StatusCorrection(
                            status_sequence=seq,
                            field="effective_at",
                            previous_value=current_value,
                            new_value=moment.isoformat(),
                            reason=why,
                            recorded_at=now,
                        )
                    )
                referral.corrections.extend(corrections)
                latest = referral.status_history[-1]
                if latest.sequence == seq:
                    effective_reason = (
                        latest.corrected_reason_code
                        if latest.corrected_reason_code is not None
                        else latest.reason_code
                    )
                    if effective_reason == "duplicate_referral":
                        if referral.replaced_by_referral_reference is None:
                            raise _Refusal(
                                "invalid_reason_code",
                                "duplicate_referral needs "
                                "replaced_by_referral_reference naming the successor "
                                "referral; record the duplicate through "
                                "set_referral_status instead",
                                "corrected_reason_code",
                            )
                    else:
                        referral.replaced_by_referral_reference = None
                    referral.status_reason_code = effective_reason
                    referral.status_effective_at = (
                        latest.corrected_effective_at
                        if latest.corrected_effective_at is not None
                        else latest.effective_at
                    )
                referral.updated_at = now
                return {
                    "referral": self._referral_public(referral),
                    "correction": {
                        "status_sequence": corrections[0].status_sequence,
                        "field": corrections[0].field,
                        "previous_value": corrections[0].previous_value,
                        "new_value": corrections[0].new_value,
                        "reason": corrections[0].reason,
                        "recorded_at": corrections[0].recorded_at,
                    },
                }
        except _Refusal as exc:
            return exc.payload()


# ---------------------------------------------------------------------------
# Runtime advance hook
# ---------------------------------------------------------------------------


def advance(state: dict, new_time: str) -> dict:
    """Advance the CaseLink clock; CaseLink itself has no scheduled effects."""
    moment = datetime.fromisoformat(new_time)
    state["current_time"] = _london(moment).isoformat()
    return state


# ---------------------------------------------------------------------------
# Authoring validation
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants a Seed or Advance edit could break."""
    persons = after.get("persons", {})
    households = after.get("households", {})
    referrals = after.get("referrals", {})
    matches = after.get("identity_matches", {})
    merges = after.get("merge_records", {})

    for key, person in persons.items():
        if person.get("person_reference") != key:
            raise ValueError(
                f"person {key}: person_reference must equal its key, got "
                f"{person.get('person_reference')}"
            )
        household_reference = person.get("household_reference")
        if household_reference is not None:
            household = households.get(household_reference)
            if household is None:
                raise ValueError(
                    f"person {key}: household_reference {household_reference} does not "
                    "exist; use an existing household reference or null"
                )
            if key not in household.get("member_references", []):
                raise ValueError(
                    f"household {household_reference}: member_references must list {key}, "
                    "which names it as its current household"
                )
        if person.get("record_status") == "merged":
            master = person.get("merged_into")
            if not master or master not in persons:
                raise ValueError(
                    f"person {key}: a merged person needs merged_into naming an existing "
                    f"master person, got {master}"
                )
            if master == key:
                raise ValueError(f"person {key}: merged_into cannot be itself")
        elif person.get("merged_into") is not None:
            raise ValueError(
                f"person {key}: merged_into must be null while record_status is active"
            )

    for key, household in households.items():
        if household.get("household_reference") != key:
            raise ValueError(
                f"household {key}: household_reference must equal its key, got "
                f"{household.get('household_reference')}"
            )
        for member in household.get("member_references", []):
            person = persons.get(member)
            if person is None:
                raise ValueError(
                    f"household {key}: member_references names unknown person {member}"
                )
            if person.get("household_reference") != key:
                raise ValueError(
                    f"household {key}: member_references names {member}, whose current "
                    f"household_reference is {person.get('household_reference')}"
                )

    for key, referral in referrals.items():
        if referral.get("referral_reference") != key:
            raise ValueError(
                f"referral {key}: referral_reference must equal its key, got "
                f"{referral.get('referral_reference')}"
            )
        person = persons.get(referral.get("person_reference"))
        if person is None:
            raise ValueError(
                f"referral {key}: person_reference "
                f"{referral.get('person_reference')} does not exist"
            )
        household_reference = referral.get("household_reference")
        if household_reference is not None and household_reference not in households:
            raise ValueError(
                f"referral {key}: household_reference {household_reference} does not exist"
            )
        if referral.get("advice_area") not in ADVICE_AREAS:
            raise ValueError(
                f"referral {key}: advice_area {referral.get('advice_area')} must be one "
                "of " + ", ".join(ADVICE_AREAS)
            )
        status = referral.get("status")
        if status not in REFERRAL_STATUSES:
            raise ValueError(
                f"referral {key}: status {status} must be one of "
                + ", ".join(REFERRAL_STATUSES)
            )
        sequence = referral.get("status_sequence", 1)
        history = referral.get("status_history", [])
        if len(history) != sequence:
            raise ValueError(
                f"referral {key}: status_sequence {sequence} must equal the number of "
                f"status_history entries ({len(history)})"
            )
        if history and history[-1].get("to_status") != status:
            raise ValueError(
                f"referral {key}: the last status_history entry ends at "
                f"{history[-1].get('to_status')} but status is {status}"
            )
        opened = datetime.fromisoformat(referral.get("opened_at"))
        effective = datetime.fromisoformat(referral.get("status_effective_at"))
        if effective < opened:
            raise ValueError(
                f"referral {key}: status_effective_at {referral.get('status_effective_at')} "
                f"precedes opened_at {referral.get('opened_at')}"
            )
        reason = referral.get("status_reason_code")
        if reason is not None and status == "withdrawn" and reason not in WITHDRAWAL_REASONS:
            raise ValueError(
                f"referral {key}: status_reason_code {reason} is not a withdrawal reason"
            )
        if reason is not None and status == "closed" and reason not in CLOSURE_REASONS:
            raise ValueError(
                f"referral {key}: status_reason_code {reason} is not a closure reason"
            )
        successor = referral.get("replaced_by_referral_reference")
        if reason == "duplicate_referral":
            if not successor or successor not in referrals:
                raise ValueError(
                    f"referral {key}: reason duplicate_referral needs "
                    f"replaced_by_referral_reference naming an existing referral, got "
                    f"{successor}"
                )
            if successor == key:
                raise ValueError(
                    f"referral {key}: replaced_by_referral_reference cannot be itself"
                )
        elif successor is not None:
            raise ValueError(
                f"referral {key}: replaced_by_referral_reference applies only to the "
                "duplicate_referral reason"
            )
        if status == "active" and person.get("record_status") == "merged":
            raise ValueError(
                f"referral {key}: person {person.get('person_reference')} is merged into "
                f"{person.get('merged_into')}; an active referral must name the master"
            )

    for key, match in matches.items():
        if match.get("match_reference") != key:
            raise ValueError(
                f"identity match {key}: match_reference must equal its key, got "
                f"{match.get('match_reference')}"
            )
        if match.get("person_reference") not in persons:
            raise ValueError(
                f"identity match {key}: person_reference "
                f"{match.get('person_reference')} does not exist"
            )
        if match.get("record_status") not in MATCH_STATUSES:
            raise ValueError(
                f"identity match {key}: record_status {match.get('record_status')} must "
                "be one of " + ", ".join(MATCH_STATUSES)
            )
        if match.get("decision") not in MATCH_DECISIONS:
            raise ValueError(
                f"identity match {key}: decision {match.get('decision')} must be one of "
                + ", ".join(MATCH_DECISIONS)
            )
        keys = match.get("matched_keys", [])
        for key_name in keys:
            if key_name not in MATCH_KEYS:
                raise ValueError(
                    f"identity match {key}: matched_keys item {key_name} must be one of "
                    + ", ".join(MATCH_KEYS)
                )
        if match.get("record_status") == "current" and keys:
            if "surname" not in keys or len(keys) < 2:
                raise ValueError(
                    f"identity match {key}: a current match needs surname plus at least "
                    f"one other key, got {keys}"
                )
        if match.get("record_status") == "superseded" and not match.get("superseded_by"):
            raise ValueError(
                f"identity match {key}: a superseded match needs superseded_by naming the "
                "replacement match"
            )

    for key, manifest in merges.items():
        if manifest.get("merge_reference") != key:
            raise ValueError(
                f"merge {key}: merge_reference must equal its key, got "
                f"{manifest.get('merge_reference')}"
            )
        if manifest.get("master_person_reference") not in persons:
            raise ValueError(
                f"merge {key}: master_person_reference "
                f"{manifest.get('master_person_reference')} does not exist"
            )
        if manifest.get("record_status") not in MERGE_STATUSES:
            raise ValueError(
                f"merge {key}: record_status {manifest.get('record_status')} must be one "
                "of " + ", ".join(MERGE_STATUSES)
            )
        if manifest.get("record_status") == "split" and not manifest.get("split_at"):
            raise ValueError(f"merge {key}: a split manifest needs split_at")
        for moved in manifest.get("moved_referrals", []):
            if moved.get("referral_reference") not in referrals:
                raise ValueError(
                    f"merge {key}: moved_referrals names unknown referral "
                    f"{moved.get('referral_reference')}"
                )


TOOL_CLASS = CaseLink

