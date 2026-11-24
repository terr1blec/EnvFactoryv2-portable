"""MemberDesk - membership eligibility and protection-plan system of record.

Alder Commons car-sharing cooperative, Tacoma, Washington, USA.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PACIFIC_OFFSET = timezone(timedelta(hours=-7))
OPENING_TIME = "2026-07-24T16:00:00-07:00"
MINIMUM_AGE = 21
FRESHNESS_DAYS = 30
LOOKBACK_YEARS = 3
SERVICE_AREA_CITY = "tacoma"
SERVICE_AREA_POSTAL_PREFIX = "984"

MEMBERSHIP_STATUSES = (
    "pending_verification",
    "active",
    "suspended",
    "expired",
    "closed",
)

INELIGIBLE_CODES = (
    "MEMBERSHIP_CLOSED",
    "MEMBERSHIP_EXPIRED",
    "MEMBERSHIP_SUSPENDED",
    "MEMBERSHIP_PENDING",
    "AGE_BELOW_MINIMUM",
    "LICENSE_MISSING",
    "LICENSE_EXPIRED",
    "LICENSE_CLASS_NOT_ACCEPTED",
    "DRIVING_RECORD_MAJOR_VIOLATION",
    "DRIVING_RECORD_MINOR_VIOLATIONS",
    "IDENTITY_UNVERIFIED",
    "OUTSIDE_SERVICE_AREA",
    "SERVICE_DATE_OUTSIDE_VALIDITY",
)

PENDING_CODES = (
    "LICENSE_NOT_VERIFIED",
    "DRIVING_RECORD_MISSING",
    "DRIVING_RECORD_STALE",
    "IDENTITY_PENDING",
)

PROTECTION_OPTIONS = [
    {
        "protection_option_code": "BASIC",
        "label": "Standard protection",
        "coverage_description": (
            "Member responsible for the full damage fee stated in the rental terms"
        ),
    },
    {
        "protection_option_code": "DAMAGE_WAIVER",
        "label": "Damage fee waiver",
        "coverage_description": (
            "Damage fee reduced to the waiver deductible stated in the rental terms"
        ),
    },
]

PROTECTION_BY_CODE = {row["protection_option_code"]: row for row in PROTECTION_OPTIONS}

MembershipStatus = Literal[
    "pending_verification", "active", "suspended", "expired", "closed"
]
CredentialStatus = Literal[
    "pending_verification", "verified", "expired", "superseded"
]
EligibilityOutcome = Literal["eligible", "ineligible", "pending_evidence"]


def _parse_date(value: str) -> date:
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError(value)
    return parsed


def _parse_dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError(value)
    return parsed


def _minus_years(value: date, years: int) -> date:
    try:
        return value.replace(year=value.year - years)
    except ValueError:
        return value.replace(year=value.year - years, day=28)


def _add_years(value: date, years: int) -> date:
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        return value.replace(year=value.year + years, day=28)


def _age_on(date_of_birth: date, on: date) -> int:
    return (
        on.year
        - date_of_birth.year
        - ((on.month, on.day) < (date_of_birth.month, date_of_birth.day))
    )


def _dedup(values: List[str]) -> List[str]:
    seen: List[str] = []
    for value in values:
        if value not in seen:
            seen.append(value)
    return seen


class Address(BaseModel):
    street: str = Field(description="Residential street address line.")
    city: str = Field(description="Residential city; drives the service-area rule.")
    state: str = Field(description="Two-letter US state code of the residence.")
    postal_code: str = Field(description="Residential postal code; drives the service-area rule.")


class Member(BaseModel):
    membership_reference: str = Field(description="Opaque member reference mem_####.")
    first_name: str = Field(description="Member legal first name.")
    last_name: str = Field(description="Member legal family name.")
    date_of_birth: str = Field(description="ISO date of birth used by the age rule.")
    email: str = Field(description="Contact email address.")
    phone: str = Field(description="Mobile phone number.")
    address: Address = Field(description="Residential address.")
    membership_status: MembershipStatus = Field(description="Closed membership status vocabulary.")
    membership_started_on: str = Field(description="ISO date the membership was enrolled.")
    membership_term_ends_on: str = Field(description="ISO date the membership term ends.")
    created_at: str = Field(description="Pacific timestamp of enrollment.")
    updated_at: str = Field(description="Pacific timestamp of the last change.")


class DrivingCredential(BaseModel):
    credential_reference: str = Field(description="Opaque credential reference cred_####.")
    membership_reference: str = Field(description="Owning member reference.")
    license_number: str = Field(description="License/customer id (AAMVA DAQ).")
    issuing_jurisdiction: str = Field(description="Two-letter US state that issued the license.")
    vehicle_class: str = Field(description="AAMVA jurisdiction-specific vehicle class (DCA).")
    restrictions: Optional[str] = Field(default=None, description="AAMVA restrictions (DCB) or null.")
    endorsements: Optional[str] = Field(default=None, description="AAMVA endorsements (DCD) or null.")
    expires_on: str = Field(description="ISO date the license expires (DBA).")
    verification_method: Optional[str] = Field(default=None, description="How the license was verified.")
    verified_at: Optional[str] = Field(default=None, description="Pacific timestamp of verification.")
    status: CredentialStatus = Field(description="pending_verification | verified | expired | superseded.")
    recorded_at: str = Field(description="Pacific timestamp the record was created.")


class Violation(BaseModel):
    severity: Literal["major", "minor"] = Field(description="Violation severity.")
    offense_code: str = Field(description="Offense code from the driving record.")
    description: str = Field(description="Offense description.")
    occurred_on: str = Field(description="ISO date the offense occurred.")
    jurisdiction: str = Field(description="Two-letter jurisdiction of the offense.")


class DrivingRecordCheck(BaseModel):
    check_reference: str = Field(description="Opaque check reference mvr_####.")
    membership_reference: str = Field(description="Owning member reference.")
    issuing_jurisdiction: str = Field(description="Two-letter state whose record was reviewed.")
    performed_at: str = Field(description="Pacific timestamp the check was performed.")
    valid_until: str = Field(description="ISO date the evidence remains valid through.")
    outcome: Literal["clear", "minor_violations", "major_violation"] = Field(
        description="Driving record outcome."
    )
    violations: List[Violation] = Field(default_factory=list, description="Violations reported.")
    reporting_source: Literal["state_mvr", "authorized_vendor"] = Field(
        description="Source of the record."
    )
    recorded_at: str = Field(description="Pacific timestamp the record was stored.")


class IdentityError(BaseModel):
    code: str = Field(description="Machine-readable failure code.")
    reason: str = Field(description="Human-readable failure reason.")


class IdentityCheck(BaseModel):
    verification_reference: str = Field(description="Opaque identity reference idv_####.")
    membership_reference: str = Field(description="Owning member reference.")
    status: Literal["requires_input", "processing", "verified", "canceled"] = Field(
        description="Vendor status vocabulary."
    )
    document_type: str = Field(description="Document presented, e.g. drivers_license.")
    verified_at: Optional[str] = Field(default=None, description="Pacific timestamp of verification.")
    last_error: Optional[IdentityError] = Field(default=None, description="Failure detail or null.")
    vendor_session_id: Optional[str] = Field(default=None, description="External session id or null.")
    recorded_at: str = Field(description="Pacific timestamp the session was stored.")


class EvidenceSnapshot(BaseModel):
    credential_reference: Optional[str] = Field(default=None, description="Credential consumed.")
    credential_expires_on: Optional[str] = Field(default=None, description="Credential expiry consumed.")
    driving_record_check_reference: Optional[str] = Field(default=None, description="Check consumed.")
    driving_record_valid_until: Optional[str] = Field(default=None, description="Check horizon consumed.")
    identity_check_reference: Optional[str] = Field(default=None, description="Identity session consumed.")
    identity_status: Optional[str] = Field(default=None, description="Identity status consumed.")
    membership_term_ends_on: Optional[str] = Field(default=None, description="Term end consumed.")
    address_city: Optional[str] = Field(default=None, description="Residential city consumed.")
    address_postal_code: Optional[str] = Field(default=None, description="Residential postal code consumed.")


class EligibilityEvaluation(BaseModel):
    eligibility_reference: str = Field(description="Opaque evaluation reference elg_####.")
    membership_reference: str = Field(description="Member this evaluation covers.")
    evaluated_at: str = Field(description="Pacific timestamp the evaluation ran.")
    outcome: EligibilityOutcome = Field(description="eligible | ineligible | pending_evidence.")
    reason_codes: List[str] = Field(default_factory=list, description="Closed reason codes triggered.")
    valid_through: Optional[str] = Field(default=None, description="ISO date horizon of the evidence.")
    service_date_checked: Optional[str] = Field(default=None, description="ISO service date covered, or null.")
    evidence_snapshot: EvidenceSnapshot = Field(description="Evidence consumed by this evaluation.")
    supersedes: Optional[str] = Field(default=None, description="Evaluation this one replaced.")
    superseded_by: Optional[str] = Field(default=None, description="Evaluation that replaced this one.")
    superseded_reason: Optional[str] = Field(default=None, description="Why this record stopped being current.")
    is_current: bool = Field(description="True only while no newer evidence superseded it.")


class ProtectionElection(BaseModel):
    election_reference: str = Field(description="Opaque election reference prot_####.")
    membership_reference: str = Field(description="Owning member reference.")
    protection_option_code: Literal["BASIC", "DAMAGE_WAIVER"] = Field(description="Catalog option code.")
    elected_at: str = Field(description="Pacific timestamp the election was recorded.")
    effective_from: str = Field(description="ISO date the option takes effect.")
    status: Literal["scheduled", "active", "superseded"] = Field(description="Election status.")
    supersedes: Optional[str] = Field(default=None, description="Election this one replaced.")
    superseded_by: Optional[str] = Field(default=None, description="Election that replaced this one.")


class MembershipHold(BaseModel):
    hold_reference: str = Field(description="Opaque hold reference hold_####.")
    membership_reference: str = Field(description="Member the hold blocks.")
    reason_code: str = Field(description="Short coordinator reason code.")
    note: str = Field(description="Coordinator note explaining the block.")
    opened_at: str = Field(description="Pacific timestamp the hold took effect.")
    prior_membership_status: MembershipStatus = Field(description="Status captured when the hold opened.")
    resolved_at: Optional[str] = Field(default=None, description="Pacific timestamp of resolution or null.")
    resolution_note: Optional[str] = Field(default=None, description="How the hold was cleared or null.")
    status: Literal["open", "resolved"] = Field(description="open | resolved.")


class AuditChange(BaseModel):
    field: str = Field(description="Dotted field name that changed.")
    previous: Optional[str] = Field(default=None, description="Previous value or null on creation.")
    new: Optional[str] = Field(default=None, description="New value.")


class AuditEntry(BaseModel):
    audit_reference: str = Field(description="Opaque audit reference aud_####.")
    membership_reference: str = Field(description="Member the entry belongs to.")
    action: str = Field(description="Tool that wrote the change.")
    occurred_at: str = Field(description="Pacific timestamp of the write.")
    reason: Optional[str] = Field(default=None, description="Coordinator reason where required.")
    changes: List[AuditChange] = Field(default_factory=list, description="Field changes recorded.")


def _opening_members() -> Dict[str, Member]:
    return {
        "mem_1001": Member(
            membership_reference="mem_1001",
            first_name="Morgan",
            last_name="Ellis",
            date_of_birth="1994-05-12",
            email="morgan.ellis@example.com",
            phone="+1-253-555-0142",
            address=Address(
                street="1420 N Pearl St",
                city="Tacoma",
                state="WA",
                postal_code="98406",
            ),
            membership_status="active",
            membership_started_on="2025-02-01",
            membership_term_ends_on="2027-02-01",
            created_at="2025-02-01T09:00:00-07:00",
            updated_at="2026-07-23T11:40:00-07:00",
        )
    }


def _opening_credentials() -> Dict[str, DrivingCredential]:
    return {
        "cred_2001": DrivingCredential(
            credential_reference="cred_2001",
            membership_reference="mem_1001",
            license_number="WDL-4471902",
            issuing_jurisdiction="WA",
            vehicle_class="D",
            restrictions=None,
            endorsements=None,
            expires_on="2028-03-14",
            verification_method="barcode_scan",
            verified_at="2025-02-03T10:12:00-07:00",
            status="verified",
            recorded_at="2025-02-01T09:05:00-07:00",
        )
    }


def _opening_driving_record_checks() -> Dict[str, DrivingRecordCheck]:
    return {
        "mvr_3001": DrivingRecordCheck(
            check_reference="mvr_3001",
            membership_reference="mem_1001",
            issuing_jurisdiction="WA",
            performed_at="2026-07-20T09:05:00-07:00",
            valid_until="2026-08-19",
            outcome="clear",
            violations=[],
            reporting_source="state_mvr",
            recorded_at="2026-07-20T09:05:00-07:00",
        )
    }


def _opening_identity_checks() -> Dict[str, IdentityCheck]:
    return {
        "idv_4001": IdentityCheck(
            verification_reference="idv_4001",
            membership_reference="mem_1001",
            status="verified",
            document_type="drivers_license",
            verified_at="2025-02-03T10:20:00-07:00",
            last_error=None,
            vendor_session_id=None,
            recorded_at="2025-02-03T10:20:00-07:00",
        )
    }


def _opening_evaluations() -> Dict[str, EligibilityEvaluation]:
    return {
        "elg_5001": EligibilityEvaluation(
            eligibility_reference="elg_5001",
            membership_reference="mem_1001",
            evaluated_at="2026-07-23T11:40:00-07:00",
            outcome="eligible",
            reason_codes=[],
            valid_through="2026-08-19",
            service_date_checked="2026-07-25",
            evidence_snapshot=EvidenceSnapshot(
                credential_reference="cred_2001",
                credential_expires_on="2028-03-14",
                driving_record_check_reference="mvr_3001",
                driving_record_valid_until="2026-08-19",
                identity_check_reference="idv_4001",
                identity_status="verified",
                membership_term_ends_on="2027-02-01",
                address_city="Tacoma",
                address_postal_code="98406",
            ),
            supersedes=None,
            superseded_by=None,
            superseded_reason=None,
            is_current=True,
        )
    }


def _opening_elections() -> Dict[str, ProtectionElection]:
    return {
        "prot_6001": ProtectionElection(
            election_reference="prot_6001",
            membership_reference="mem_1001",
            protection_option_code="DAMAGE_WAIVER",
            elected_at="2026-07-23T11:30:00-07:00",
            effective_from="2026-07-23",
            status="active",
            supersedes=None,
            superseded_by=None,
        )
    }


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Pacific timestamp used as now.")
    members: Dict[str, Member] = Field(default_factory=_opening_members, description="Memberships by reference.")
    credentials: Dict[str, DrivingCredential] = Field(
        default_factory=_opening_credentials, description="Driving credentials by reference."
    )
    driving_record_checks: Dict[str, DrivingRecordCheck] = Field(
        default_factory=_opening_driving_record_checks, description="Driving record checks by reference."
    )
    identity_checks: Dict[str, IdentityCheck] = Field(
        default_factory=_opening_identity_checks, description="Identity sessions by reference."
    )
    eligibility_evaluations: Dict[str, EligibilityEvaluation] = Field(
        default_factory=_opening_evaluations, description="Eligibility evaluations by reference."
    )
    protection_elections: Dict[str, ProtectionElection] = Field(
        default_factory=_opening_elections, description="Protection elections by reference."
    )
    membership_holds: Dict[str, MembershipHold] = Field(
        default_factory=dict, description="Membership holds by reference."
    )
    audit_entries: Dict[str, AuditEntry] = Field(
        default_factory=dict, description="Append-only audit entries by reference."
    )
    member_seq: int = Field(default=1001, description="Last issued member number.")
    credential_seq: int = Field(default=2001, description="Last issued credential number.")
    mvr_seq: int = Field(default=3001, description="Last issued driving-record-check number.")
    idv_seq: int = Field(default=4001, description="Last issued identity-session number.")
    eligibility_seq: int = Field(default=5001, description="Last issued evaluation number.")
    protection_seq: int = Field(default=6001, description="Last issued election number.")
    hold_seq: int = Field(default=8000, description="Last issued hold number.")
    audit_seq: int = Field(default=7000, description="Last issued audit number.")


AUTHORING_POLICY = {
    "seed": [
        "/members",
        "/credentials",
        "/driving_record_checks",
        "/identity_checks",
        "/eligibility_evaluations",
        "/protection_elections",
        "/membership_holds",
    ],
    "advance": [
        "/members",
        "/credentials",
        "/protection_elections",
        "/eligibility_evaluations",
    ],
    "protected": [
        "/members/*/membership_reference",
        "/members/*/membership_started_on",
        "/members/*/created_at",
        "/credentials/*/credential_reference",
        "/credentials/*/license_number",
        "/credentials/*/issuing_jurisdiction",
        "/credentials/*/expires_on",
        "/driving_record_checks/*/check_reference",
        "/driving_record_checks/*/performed_at",
        "/driving_record_checks/*/outcome",
        "/driving_record_checks/*/violations",
        "/identity_checks/*/verification_reference",
        "/eligibility_evaluations/*/eligibility_reference",
        "/eligibility_evaluations/*/outcome",
        "/eligibility_evaluations/*/evaluated_at",
        "/eligibility_evaluations/*/reason_codes",
        "/eligibility_evaluations/*/evidence_snapshot",
        "/protection_elections/*/election_reference",
        "/protection_elections/*/protection_option_code",
        "/audit_entries",
    ],
    "collections": {
        "/members": {"key": "membership_reference", "counter": "/member_seq", "counter_prefix": "mem_", "counter_offset": 0},
        "/credentials": {"key": "credential_reference", "counter": "/credential_seq", "counter_prefix": "cred_", "counter_offset": 0},
        "/driving_record_checks": {"key": "check_reference", "counter": "/mvr_seq", "counter_prefix": "mvr_", "counter_offset": 0},
        "/identity_checks": {"key": "verification_reference", "counter": "/idv_seq", "counter_prefix": "idv_", "counter_offset": 0},
        "/eligibility_evaluations": {"key": "eligibility_reference", "counter": "/eligibility_seq", "counter_prefix": "elg_", "counter_offset": 0},
        "/protection_elections": {"key": "election_reference", "counter": "/protection_seq", "counter_prefix": "prot_", "counter_offset": 0},
        "/membership_holds": {"key": "hold_reference", "counter": "/hold_seq", "counter_prefix": "hold_", "counter_offset": 0},
    },
}

DATABASE_SCHEMA = [
    Address,
    Member,
    DrivingCredential,
    Violation,
    DrivingRecordCheck,
    IdentityError,
    IdentityCheck,
    EvidenceSnapshot,
    EligibilityEvaluation,
    ProtectionElection,
    MembershipHold,
    AuditChange,
    AuditEntry,
    MainModel,
]


class MemberDesk:
    """Membership coordinator environment for the Alder Commons cooperative."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- clock
    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return _parse_dt(self.config.current_time)

    def _today(self) -> date:
        return self._now_dt().date()

    # --------------------------------------------------------------- errors
    @staticmethod
    def _err(code: str, message: str, field: Optional[str] = None) -> dict:
        body = {"code": code, "message": message}
        if field is not None:
            body["field"] = field
        return {"error": body}

    def _need_str(self, value, field: str) -> Optional[dict]:
        if not isinstance(value, str) or not value.strip():
            return self._err(
                "invalid_parameter",
                f"{field} is required and must be a non-empty string.",
                field,
            )
        return None

    def _need_date(self, value, field: str):
        if not isinstance(value, str):
            return None, self._err(
                "invalid_parameter", f"{field} must be an ISO date YYYY-MM-DD.", field
            )
        try:
            return _parse_date(value), None
        except ValueError:
            return None, self._err(
                "invalid_parameter",
                f"{field} must be a calendar date written as YYYY-MM-DD; got {value!r}.",
                field,
            )

    def _need_dt(self, value, field: str):
        if not isinstance(value, str):
            return None, self._err(
                "invalid_parameter",
                f"{field} must be an ISO-8601 timestamp with a UTC offset.",
                field,
            )
        try:
            parsed = _parse_dt(value)
        except ValueError:
            return None, self._err(
                "invalid_parameter",
                f"{field} must be an ISO-8601 timestamp with a UTC offset; got {value!r}.",
                field,
            )
        return parsed, None

    def _member(self, reference):
        if not isinstance(reference, str) or not reference.strip():
            return None, self._err(
                "invalid_parameter",
                "membership_reference is required and must be a non-empty string.",
                "membership_reference",
            )
        member = self.config.members.get(reference)
        if member is None:
            return None, self._err(
                "member_not_found",
                f"No membership with reference {reference}.",
                "membership_reference",
            )
        return member, None

    def _pagination(self, page, per_page):
        if isinstance(page, bool) or not isinstance(page, int):
            return None, self._err("invalid_parameter", "page must be an integer.", "page")
        if isinstance(per_page, bool) or not isinstance(per_page, int):
            return None, self._err(
                "invalid_parameter", "per_page must be an integer.", "per_page"
            )
        if page < 1:
            return None, self._err(
                "invalid_parameter", "page must be 1 or greater.", "page"
            )
        if per_page < 1 or per_page > 100:
            return None, self._err(
                "invalid_parameter", "per_page must be between 1 and 100.", "per_page"
            )
        return (page, per_page), None

    # ------------------------------------------------------------- lookups
    def _credentials(self, reference: str) -> List[DrivingCredential]:
        rows = [
            row
            for row in self.config.credentials.values()
            if row.membership_reference == reference
        ]
        rows.sort(key=lambda row: (row.recorded_at, row.credential_reference), reverse=True)
        return rows

    def _active_credential(self, reference: str) -> Optional[DrivingCredential]:
        for row in self._credentials(reference):
            if row.status != "superseded":
                return row
        return None

    def _record_checks(self, reference: str) -> List[DrivingRecordCheck]:
        rows = [
            row
            for row in self.config.driving_record_checks.values()
            if row.membership_reference == reference
        ]
        rows.sort(key=lambda row: (row.performed_at, row.check_reference), reverse=True)
        return rows

    def _newest_record_check(self, reference: str) -> Optional[DrivingRecordCheck]:
        rows = self._record_checks(reference)
        return rows[0] if rows else None

    def _identity_checks(self, reference: str) -> List[IdentityCheck]:
        rows = [
            row
            for row in self.config.identity_checks.values()
            if row.membership_reference == reference
        ]
        rows.sort(key=lambda row: (row.recorded_at, row.verification_reference), reverse=True)
        return rows

    def _newest_identity(self, reference: str) -> Optional[IdentityCheck]:
        rows = self._identity_checks(reference)
        return rows[0] if rows else None

    def _evaluations(self, reference: str) -> List[EligibilityEvaluation]:
        rows = [
            row
            for row in self.config.eligibility_evaluations.values()
            if row.membership_reference == reference
        ]
        rows.sort(key=lambda row: (row.evaluated_at, row.eligibility_reference), reverse=True)
        return rows

    def _newest_evaluation(self, reference: str) -> Optional[EligibilityEvaluation]:
        rows = self._evaluations(reference)
        return rows[0] if rows else None

    def _elections(self, reference: str) -> List[ProtectionElection]:
        rows = [
            row
            for row in self.config.protection_elections.values()
            if row.membership_reference == reference
        ]
        rows.sort(key=lambda row: (row.effective_from, row.election_reference), reverse=True)
        return rows

    def _active_election(self, reference: str) -> Optional[ProtectionElection]:
        for row in self._elections(reference):
            if row.status == "active":
                return row
        return None

    def _scheduled_election(self, reference: str) -> Optional[ProtectionElection]:
        for row in self._elections(reference):
            if row.status == "scheduled":
                return row
        return None

    def _holds(self, reference: str) -> List[MembershipHold]:
        rows = [
            row
            for row in self.config.membership_holds.values()
            if row.membership_reference == reference
        ]
        rows.sort(key=lambda row: (row.opened_at, row.hold_reference), reverse=True)
        return rows

    def _open_hold(self, reference: str) -> Optional[MembershipHold]:
        for row in self._holds(reference):
            if row.status == "open":
                return row
        return None

    # ------------------------------------------------------------ mutations
    def _next_reference(self, counter_field: str, prefix: str, collection) -> str:
        number = getattr(self.config, counter_field)
        while True:
            number += 1
            candidate = f"{prefix}{number:04d}"
            if candidate not in collection:
                break
        setattr(self.config, counter_field, number)
        return candidate

    def _invalidate(self, reference: str, reason: str) -> Optional[str]:
        current = [
            row
            for row in self.config.eligibility_evaluations.values()
            if row.membership_reference == reference and row.is_current
        ]
        if not current:
            return None
        current.sort(key=lambda row: (row.evaluated_at, row.eligibility_reference), reverse=True)
        for row in current:
            row.is_current = False
            row.superseded_reason = reason
        return current[0].eligibility_reference

    @staticmethod
    def _change(field: str, previous, new) -> dict:
        return {
            "field": field,
            "previous": None if previous is None else str(previous),
            "new": None if new is None else str(new),
        }

    def _audit(self, reference: str, action: str, reason: Optional[str], changes: List[dict]) -> str:
        audit_reference = self._next_reference(
            "audit_seq", "aud_", self.config.audit_entries
        )
        self.config.audit_entries[audit_reference] = AuditEntry(
            audit_reference=audit_reference,
            membership_reference=reference,
            action=action,
            occurred_at=self._now(),
            reason=reason,
            changes=[AuditChange(**row) for row in changes],
        )
        return audit_reference

    def _maybe_activate(self, member: Member) -> None:
        if member.membership_status != "pending_verification":
            return
        credential = self._active_credential(member.membership_reference)
        identity = self._newest_identity(member.membership_reference)
        has_check = self._newest_record_check(member.membership_reference) is not None
        if (
            credential is not None
            and credential.status == "verified"
            and identity is not None
            and identity.status == "verified"
            and has_check
        ):
            member.membership_status = "active"
            member.updated_at = self._now()

    # --------------------------------------------------------- serializers
    @staticmethod
    def _credential_view(row: DrivingCredential) -> dict:
        return {
            "credential_reference": row.credential_reference,
            "license_number": row.license_number,
            "issuing_jurisdiction": row.issuing_jurisdiction,
            "vehicle_class": row.vehicle_class,
            "restrictions": row.restrictions,
            "endorsements": row.endorsements,
            "expires_on": row.expires_on,
            "verification_method": row.verification_method,
            "verified_at": row.verified_at,
            "status": row.status,
        }

    @staticmethod
    def _identity_view(row: Optional[IdentityCheck]) -> Optional[dict]:
        if row is None:
            return None
        return {
            "verification_reference": row.verification_reference,
            "status": row.status,
            "document_type": row.document_type,
            "verified_at": row.verified_at,
            "last_error": (
                None
                if row.last_error is None
                else {"code": row.last_error.code, "reason": row.last_error.reason}
            ),
        }

    @staticmethod
    def _check_view(row: DrivingRecordCheck) -> dict:
        return {
            "check_reference": row.check_reference,
            "issuing_jurisdiction": row.issuing_jurisdiction,
            "performed_at": row.performed_at,
            "valid_until": row.valid_until,
            "outcome": row.outcome,
            "violations": [
                {
                    "severity": item.severity,
                    "offense_code": item.offense_code,
                    "description": item.description,
                    "occurred_on": item.occurred_on,
                    "jurisdiction": item.jurisdiction,
                }
                for item in row.violations
            ],
            "reporting_source": row.reporting_source,
        }

    @staticmethod
    def _snapshot_view(row: EvidenceSnapshot) -> dict:
        return {
            "credential_reference": row.credential_reference,
            "credential_expires_on": row.credential_expires_on,
            "driving_record_check_reference": row.driving_record_check_reference,
            "driving_record_valid_until": row.driving_record_valid_until,
            "identity_check_reference": row.identity_check_reference,
            "identity_status": row.identity_status,
            "membership_term_ends_on": row.membership_term_ends_on,
            "address_city": row.address_city,
            "address_postal_code": row.address_postal_code,
        }

    def _evaluation_view(self, row: EligibilityEvaluation, full: bool) -> dict:
        view = {
            "eligibility_reference": row.eligibility_reference,
            "outcome": row.outcome,
            "reason_codes": list(row.reason_codes),
            "valid_through": row.valid_through,
            "evaluated_at": row.evaluated_at,
            "service_date_checked": row.service_date_checked,
            "supersedes": row.supersedes,
            "superseded_by": row.superseded_by,
            "superseded_reason": row.superseded_reason,
            "is_current": row.is_current,
        }
        if full:
            view["evidence_snapshot"] = self._snapshot_view(row.evidence_snapshot)
        return view

    @staticmethod
    def _election_view(row: ProtectionElection, with_coverage: bool = True) -> dict:
        catalog = PROTECTION_BY_CODE[row.protection_option_code]
        view = {
            "election_reference": row.election_reference,
            "protection_option_code": row.protection_option_code,
            "label": catalog["label"],
            "effective_from": row.effective_from,
            "status": row.status,
        }
        if with_coverage:
            view["coverage_description"] = catalog["coverage_description"]
        return view

    @staticmethod
    def _election_history_view(row: ProtectionElection) -> dict:
        catalog = PROTECTION_BY_CODE[row.protection_option_code]
        return {
            "election_reference": row.election_reference,
            "protection_option_code": row.protection_option_code,
            "label": catalog["label"],
            "coverage_description": catalog["coverage_description"],
            "elected_at": row.elected_at,
            "effective_from": row.effective_from,
            "status": row.status,
            "supersedes": row.supersedes,
            "superseded_by": row.superseded_by,
        }

    @staticmethod
    def _hold_view(row: MembershipHold) -> dict:
        return {
            "hold_reference": row.hold_reference,
            "reason_code": row.reason_code,
            "note": row.note,
            "opened_at": row.opened_at,
            "prior_membership_status": row.prior_membership_status,
            "status": row.status,
            "resolved_at": row.resolved_at,
            "resolution_note": row.resolution_note,
        }

    # --------------------------------------------------------------- reads
    @tool
    def search_members(
        self,
        name: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        membership_status: Optional[
            Literal[
                "pending_verification", "active", "suspended", "expired", "closed"
            ]
        ] = None,
        membership_reference: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Search cooperative memberships to identify the right person before acting.

        Filters combine with AND: name matches a case-insensitive fragment of the legal
        first or last name, email and phone match the stored values exactly, and
        membership_status and membership_reference must match exactly.

        Args:
            name: Case-insensitive fragment of the first or last name.
            email: Exact stored contact email.
            phone: Exact stored mobile phone, e.g. +1-253-555-0142.
            membership_status: pending_verification, active, suspended, expired or closed.
            membership_reference: Exact member reference such as mem_1001.
            page: 1-based page number; defaults to 1.
            per_page: Page size 1-100; defaults to 20.

        Returns:
            {members, page, per_page, total}. Each member carries membership_reference,
            name, date_of_birth, city, membership_status and its newest eligibility
            summary (or null) for disambiguation.
        """
        paging, error = self._pagination(page, per_page)
        if error:
            return error
        page, per_page = paging
        for value, field in ((name, "name"), (email, "email"), (phone, "phone"),
                             (membership_reference, "membership_reference")):
            if value is not None and not isinstance(value, str):
                return self._err(
                    "invalid_parameter", f"{field} must be a string.", field
                )
        if membership_status is not None and membership_status not in MEMBERSHIP_STATUSES:
            return self._err(
                "invalid_parameter",
                "membership_status must be one of " + ", ".join(MEMBERSHIP_STATUSES) + ".",
                "membership_status",
            )

        rows = list(self.config.members.values())
        rows.sort(key=lambda row: (row.created_at, row.membership_reference))
        matched: List[Member] = []
        for row in rows:
            if membership_reference is not None and row.membership_reference != membership_reference:
                continue
            if email is not None and row.email != email:
                continue
            if phone is not None and row.phone != phone:
                continue
            if membership_status is not None and row.membership_status != membership_status:
                continue
            if name is not None:
                needle = name.strip().lower()
                haystack = (row.first_name + " " + row.last_name).lower()
                if needle not in haystack and needle not in row.first_name.lower() and needle not in row.last_name.lower():
                    continue
            matched.append(row)

        start = (page - 1) * per_page
        window = matched[start : start + per_page]
        members = []
        for row in window:
            newest = self._newest_evaluation(row.membership_reference)
            members.append(
                {
                    "membership_reference": row.membership_reference,
                    "first_name": row.first_name,
                    "last_name": row.last_name,
                    "date_of_birth": row.date_of_birth,
                    "city": row.address.city,
                    "membership_status": row.membership_status,
                    "current_eligibility": (
                        None
                        if newest is None
                        else {
                            "eligibility_reference": newest.eligibility_reference,
                            "outcome": newest.outcome,
                            "valid_through": newest.valid_through,
                            "is_current": newest.is_current,
                        }
                    ),
                }
            )
        return {
            "members": members,
            "page": page,
            "per_page": per_page,
            "total": len(matched),
        }

    @tool
    def get_member(self, membership_reference: str) -> dict:
        """Read one membership in full: profile, evidence, holds, eligibility and protection.

        Args:
            membership_reference: Cooperative member reference from search_members or
                create_member, e.g. mem_1001.

        Returns:
            The member profile plus active_credential, credential_history, identity_check,
            identity_check_history, driving_record_checks, open_holds, resolved_holds,
            current_eligibility and current_protection_election with scheduled_election and
            superseded_elections (retained terms of replaced elections); identifiers a
            coordinator quotes downstream are top level.
        """
        member, error = self._member(membership_reference)
        if error:
            return error
        reference = member.membership_reference
        active = self._active_credential(reference)
        newest_eval = self._newest_evaluation(reference)
        active_election = self._active_election(reference)
        scheduled = self._scheduled_election(reference)
        holds = self._holds(reference)
        return {
            "membership_reference": member.membership_reference,
            "first_name": member.first_name,
            "last_name": member.last_name,
            "date_of_birth": member.date_of_birth,
            "email": member.email,
            "phone": member.phone,
            "address": {
                "street": member.address.street,
                "city": member.address.city,
                "state": member.address.state,
                "postal_code": member.address.postal_code,
            },
            "membership_status": member.membership_status,
            "membership_started_on": member.membership_started_on,
            "membership_term_ends_on": member.membership_term_ends_on,
            "active_credential": None if active is None else self._credential_view(active),
            "credential_history": [
                {
                    "credential_reference": row.credential_reference,
                    "status": row.status,
                    "expires_on": row.expires_on,
                }
                for row in self._credentials(reference)
            ],
            "identity_check": self._identity_view(self._newest_identity(reference)),
            "identity_check_history": [
                {
                    **(self._identity_view(row) or {}),
                    "vendor_session_id": row.vendor_session_id,
                    "recorded_at": row.recorded_at,
                }
                for row in self._identity_checks(reference)
            ],
            "driving_record_checks": [
                self._check_view(row) for row in self._record_checks(reference)
            ],
            "open_holds": [self._hold_view(row) for row in holds if row.status == "open"],
            "resolved_holds": [
                self._hold_view(row) for row in holds if row.status == "resolved"
            ],
            "current_eligibility": (
                None
                if newest_eval is None
                else {
                    "eligibility_reference": newest_eval.eligibility_reference,
                    "outcome": newest_eval.outcome,
                    "reason_codes": list(newest_eval.reason_codes),
                    "valid_through": newest_eval.valid_through,
                    "evaluated_at": newest_eval.evaluated_at,
                    "is_current": newest_eval.is_current,
                    "superseded_reason": newest_eval.superseded_reason,
                }
            ),
            "current_protection_election": (
                None if active_election is None else self._election_view(active_election)
            ),
            "scheduled_election": (
                None if scheduled is None else self._election_view(scheduled)
            ),
            "superseded_elections": [
                self._election_history_view(row)
                for row in self._elections(reference)
                if row.status == "superseded"
            ],
        }

    @tool
    def get_eligibility(self, membership_reference: str) -> dict:
        """Read the stored eligibility result handed to BookingBoard, without re-evaluating.

        Args:
            membership_reference: Cooperative member reference, e.g. mem_1001.

        Returns:
            {membership_reference, eligibility} with outcome, reason_codes, valid_through,
            evaluated_at, service_date_checked, evidence_snapshot, supersedes,
            superseded_by, is_current and superseded_reason. When is_current is false the
            coordinator must call evaluate_eligibility before relying on it.
        """
        member, error = self._member(membership_reference)
        if error:
            return error
        newest = self._newest_evaluation(member.membership_reference)
        if newest is None:
            return self._err(
                "no_eligibility_on_file",
                f"Member {member.membership_reference} has no eligibility evaluation; run evaluate_eligibility first.",
                "membership_reference",
            )
        return {
            "membership_reference": member.membership_reference,
            "eligibility": self._evaluation_view(newest, full=True),
        }

    @tool
    def list_eligibility_evaluations(
        self,
        membership_reference: str,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """List a member's eligibility evaluations newest first, including superseded ones.

        Args:
            membership_reference: Cooperative member reference, e.g. mem_1001.
            page: 1-based page number; defaults to 1.
            per_page: Page size 1-100; defaults to 20.

        Returns:
            {membership_reference, evaluations, page, per_page, total}; each evaluation
            carries its outcome, reason_codes, valid_through, evaluated_at, service date,
            evidence snapshot and supersession links.
        """
        member, error = self._member(membership_reference)
        if error:
            return error
        paging, error = self._pagination(page, per_page)
        if error:
            return error
        page, per_page = paging
        rows = self._evaluations(member.membership_reference)
        start = (page - 1) * per_page
        return {
            "membership_reference": member.membership_reference,
            "evaluations": [
                self._evaluation_view(row, full=True) for row in rows[start : start + per_page]
            ],
            "page": page,
            "per_page": per_page,
            "total": len(rows),
        }

    @tool
    def list_protection_options(self) -> dict:
        """List the closed protection-option catalog with codes, labels and coverage text.

        Returns:
            {protection_options} in code order, each with protection_option_code, label and
            coverage_description. No USD amounts appear here; RateBoard prices the options.
        """
        return {
            "protection_options": [dict(row) for row in PROTECTION_OPTIONS]
        }

    @tool
    def list_protection_elections(
        self,
        membership_reference: str,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """List every protection election for a member, newest effective date first.

        Superseded elections are returned with the terms they carried when they were
        replaced, so a booking that snapshotted those terms can still be verified.

        Args:
            membership_reference: Cooperative member reference, e.g. mem_1001.
            page: 1-based page number; defaults to 1.
            per_page: Page size 1-100; defaults to 20.

        Returns:
            {membership_reference, elections, page, per_page, total}; each election carries
            election_reference, protection_option_code, label, coverage_description,
            elected_at, effective_from, status, supersedes and superseded_by.
        """
        member, error = self._member(membership_reference)
        if error:
            return error
        paging, error = self._pagination(page, per_page)
        if error:
            return error
        page, per_page = paging
        rows = self._elections(member.membership_reference)
        start = (page - 1) * per_page
        return {
            "membership_reference": member.membership_reference,
            "elections": [
                self._election_history_view(row)
                for row in rows[start : start + per_page]
            ],
            "page": page,
            "per_page": per_page,
            "total": len(rows),
        }

    @tool
    def list_member_history(
        self,
        membership_reference: str,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """List the append-only audit history of one membership, newest first.

        Args:
            membership_reference: Cooperative member reference, e.g. mem_1001.
            page: 1-based page number; defaults to 1.
            per_page: Page size 1-100; defaults to 20.

        Returns:
            {membership_reference, entries, page, per_page, total}; each entry carries
            audit_reference, action, occurred_at, reason and the field/previous/new changes.
        """
        member, error = self._member(membership_reference)
        if error:
            return error
        paging, error = self._pagination(page, per_page)
        if error:
            return error
        page, per_page = paging
        rows = [
            row
            for row in self.config.audit_entries.values()
            if row.membership_reference == member.membership_reference
        ]
        rows.sort(key=lambda row: (row.occurred_at, row.audit_reference), reverse=True)
        start = (page - 1) * per_page
        entries = []
        for row in rows[start : start + per_page]:
            entries.append(
                {
                    "audit_reference": row.audit_reference,
                    "action": row.action,
                    "occurred_at": row.occurred_at,
                    "reason": row.reason,
                    "changes": [
                        {
                            "field": item.field,
                            "previous": item.previous,
                            "new": item.new,
                        }
                        for item in row.changes
                    ],
                }
            )
        return {
            "membership_reference": member.membership_reference,
            "entries": entries,
            "page": page,
            "per_page": per_page,
            "total": len(rows),
        }

    # -------------------------------------------------------------- writes
    def _credential_holder(self, license_number: str, jurisdiction: str, exclude: str) -> Optional[Member]:
        for credential in self.config.credentials.values():
            if credential.status == "superseded":
                continue
            if (
                credential.license_number == license_number
                and credential.issuing_jurisdiction == jurisdiction
                and credential.membership_reference != exclude
            ):
                holder = self.config.members.get(credential.membership_reference)
                if holder is not None and holder.membership_status != "closed":
                    return holder
        return None

    def _two_letter(self, value, field: str) -> Optional[dict]:
        if not isinstance(value, str) or len(value.strip()) != 2 or not value.strip().isalpha():
            return self._err(
                "invalid_parameter",
                f"{field} must be a two-letter US state code such as WA.",
                field,
            )
        return None

    @tool
    def create_member(
        self,
        first_name: str,
        last_name: str,
        date_of_birth: str,
        email: str,
        phone: str,
        street: str,
        city: str,
        state: str,
        postal_code: str,
        license_number: str,
        issuing_jurisdiction: str,
        vehicle_class: str,
        expires_on: str,
        restrictions: Optional[str] = None,
        endorsements: Optional[str] = None,
    ) -> dict:
        """Enroll an applicant and issue the cooperative membership reference.

        The new membership starts as pending_verification with a 12-month term, no
        eligibility and no protection election; the initial driving credential is stored
        pending_verification. Refuses an applicant under 21 today, missing mandatory
        fields, an already-expired license, or a license already held by another
        non-closed member (a refusal stores nothing and issues no reference).

        Args:
            first_name: Member legal first name.
            last_name: Member legal family name.
            date_of_birth: ISO date YYYY-MM-DD implying age 21 or older today.
            email: Contact email address.
            phone: Mobile phone, e.g. +1-253-555-0188.
            street: Residential street address line.
            city: Residential city, e.g. Tacoma.
            state: Two-letter US state code of the residence.
            postal_code: Residential postal code, e.g. 98405.
            license_number: Driver license number (AAMVA DAQ).
            issuing_jurisdiction: Two-letter state that issued the license.
            vehicle_class: AAMVA vehicle class (DCA); D is the accepted passenger class.
            expires_on: ISO date the license expires; must be after today.
            restrictions: AAMVA restrictions (DCB) as printed; omit when none.
            endorsements: AAMVA endorsements (DCD) as printed; omit when none.

        Returns:
            The new member summary with membership_reference, status, term dates and the
            pending driving_credential, plus current_eligibility (null until evaluated).
        """
        for value, field in (
            (first_name, "first_name"),
            (last_name, "last_name"),
            (email, "email"),
            (phone, "phone"),
            (street, "street"),
            (city, "city"),
            (state, "state"),
            (postal_code, "postal_code"),
            (license_number, "license_number"),
            (issuing_jurisdiction, "issuing_jurisdiction"),
            (vehicle_class, "vehicle_class"),
        ):
            error = self._need_str(value, field)
            if error:
                return error
        error = self._two_letter(state, "state")
        if error:
            return error
        error = self._two_letter(issuing_jurisdiction, "issuing_jurisdiction")
        if error:
            return error
        for value, field in ((restrictions, "restrictions"), (endorsements, "endorsements")):
            if value is not None and not isinstance(value, str):
                return self._err("invalid_parameter", f"{field} must be a string.", field)

        birth, error = self._need_date(date_of_birth, "date_of_birth")
        if error:
            return error
        expiry, error = self._need_date(expires_on, "expires_on")
        if error:
            return error
        today = self._today()
        if _age_on(birth, today) < MINIMUM_AGE:
            return self._err(
                "age_below_minimum",
                f"date_of_birth {date_of_birth} implies an age below the minimum of {MINIMUM_AGE}; no membership was created.",
                "date_of_birth",
            )
        if expiry <= today:
            return self._err(
                "credential_expired_on_record",
                f"expires_on must be after {today.isoformat()}.",
                "expires_on",
            )
        holder = self._credential_holder(license_number, issuing_jurisdiction, "")
        if holder is not None:
            return self._err(
                "duplicate_member",
                f"A membership already exists for license {license_number} issued by {issuing_jurisdiction} ({holder.membership_reference}).",
                "license_number",
            )

        now = self._now()
        member_reference = self._next_reference("member_seq", "mem_", self.config.members)
        credential_reference = self._next_reference(
            "credential_seq", "cred_", self.config.credentials
        )
        member = Member(
            membership_reference=member_reference,
            first_name=first_name,
            last_name=last_name,
            date_of_birth=date_of_birth,
            email=email,
            phone=phone,
            address=Address(
                street=street, city=city, state=state, postal_code=postal_code
            ),
            membership_status="pending_verification",
            membership_started_on=today.isoformat(),
            membership_term_ends_on=_add_years(today, 1).isoformat(),
            created_at=now,
            updated_at=now,
        )
        credential = DrivingCredential(
            credential_reference=credential_reference,
            membership_reference=member_reference,
            license_number=license_number,
            issuing_jurisdiction=issuing_jurisdiction,
            vehicle_class=vehicle_class,
            restrictions=restrictions,
            endorsements=endorsements,
            expires_on=expires_on,
            verification_method=None,
            verified_at=None,
            status="pending_verification",
            recorded_at=now,
        )
        self.config.members[member_reference] = member
        self.config.credentials[credential_reference] = credential
        audit_reference = self._audit(
            member_reference,
            "create_member",
            None,
            [
                self._change("membership_status", None, "pending_verification"),
                self._change("first_name", None, first_name),
                self._change("last_name", None, last_name),
                self._change("date_of_birth", None, date_of_birth),
                self._change("email", None, email),
                self._change("phone", None, phone),
                self._change("address.street", None, street),
                self._change("address.city", None, city),
                self._change("address.state", None, state),
                self._change("address.postal_code", None, postal_code),
                self._change("membership_term_ends_on", None, member.membership_term_ends_on),
                self._change("credential_reference", None, credential_reference),
            ],
        )
        return {
            "membership_reference": member.membership_reference,
            "first_name": member.first_name,
            "last_name": member.last_name,
            "date_of_birth": member.date_of_birth,
            "email": member.email,
            "phone": member.phone,
            "address": {
                "street": member.address.street,
                "city": member.address.city,
                "state": member.address.state,
                "postal_code": member.address.postal_code,
            },
            "membership_status": member.membership_status,
            "membership_started_on": member.membership_started_on,
            "membership_term_ends_on": member.membership_term_ends_on,
            "created_at": member.created_at,
            "driving_credential": self._credential_view(credential),
            "current_eligibility": None,
            "audit_reference": audit_reference,
        }

    @tool
    def update_member_profile(
        self,
        membership_reference: str,
        reason: str,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        date_of_birth: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        street: Optional[str] = None,
        city: Optional[str] = None,
        state: Optional[str] = None,
        postal_code: Optional[str] = None,
    ) -> dict:
        """Correct profile facts with a mandatory reason, keeping prior values in the audit trail.

        Only supplied fields change. Correcting a name, date of birth or any address
        component immediately marks the current eligibility non-current (PROFILE_CORRECTED),
        so the coordinator must re-evaluate; email and phone changes do not. License number
        and expiry corrections belong to record_driving_credential.

        Args:
            membership_reference: Member to correct, e.g. mem_1001.
            reason: Why the correction is made; stored on the audit entry.
            first_name: Corrected legal first name.
            last_name: Corrected legal family name.
            date_of_birth: Corrected ISO date of birth; must imply age 21 or older today.
            email: Corrected contact email.
            phone: Corrected mobile phone.
            street: Corrected residential street line.
            city: Corrected residential city.
            state: Corrected two-letter state code.
            postal_code: Corrected residential postal code.

        Returns:
            The updated profile with updated_at, invalidated_eligibility_reference (the
            evaluation that stopped being current, or null) and audit_reference.
        """
        member, error = self._member(membership_reference)
        if error:
            return error
        if member.membership_status == "closed":
            return self._err(
                "member_closed",
                f"Membership {member.membership_reference} is closed and cannot be updated.",
                "membership_reference",
            )
        error = self._need_str(reason, "reason")
        if error:
            return error
        supplied = {
            "first_name": first_name,
            "last_name": last_name,
            "date_of_birth": date_of_birth,
            "email": email,
            "phone": phone,
            "street": street,
            "city": city,
            "state": state,
            "postal_code": postal_code,
        }
        changed = {key: value for key, value in supplied.items() if value is not None}
        if not changed:
            return self._err(
                "no_changes",
                "Supply at least one of first_name, last_name, date_of_birth, email, phone, street, city, state or postal_code.",
                "membership_reference",
            )
        for key, value in changed.items():
            if key == "date_of_birth":
                continue
            error = self._need_str(value, key)
            if error:
                return error
        if "state" in changed:
            error = self._two_letter(changed["state"], "state")
            if error:
                return error
        if "date_of_birth" in changed:
            birth, error = self._need_date(changed["date_of_birth"], "date_of_birth")
            if error:
                return error
            if _age_on(birth, self._today()) < MINIMUM_AGE:
                return self._err(
                    "age_below_minimum",
                    f"date_of_birth {changed['date_of_birth']} implies an age below the minimum of {MINIMUM_AGE}.",
                    "date_of_birth",
                )

        changes: List[dict] = []
        invalidating = False
        for key in (
            "first_name",
            "last_name",
            "date_of_birth",
            "email",
            "phone",
            "street",
            "city",
            "state",
            "postal_code",
        ):
            if key not in changed:
                continue
            if key in ("street", "city", "state", "postal_code"):
                previous = getattr(member.address, key)
                if previous == changed[key]:
                    continue
                setattr(member.address, key, changed[key])
                changes.append(self._change(f"address.{key}", previous, changed[key]))
                invalidating = True
            else:
                previous = getattr(member, key)
                if previous == changed[key]:
                    continue
                setattr(member, key, changed[key])
                changes.append(self._change(key, previous, changed[key]))
                if key in ("first_name", "last_name", "date_of_birth"):
                    invalidating = True
        if not changes:
            return self._err(
                "no_changes",
                "The supplied values match the stored profile; nothing to correct.",
                "membership_reference",
            )
        member.updated_at = self._now()
        invalidated = self._invalidate(member.membership_reference, "PROFILE_CORRECTED") if invalidating else None
        audit_reference = self._audit(
            member.membership_reference, "update_member_profile", reason, changes
        )
        return {
            "membership_reference": member.membership_reference,
            "first_name": member.first_name,
            "last_name": member.last_name,
            "date_of_birth": member.date_of_birth,
            "email": member.email,
            "phone": member.phone,
            "address": {
                "street": member.address.street,
                "city": member.address.city,
                "state": member.address.state,
                "postal_code": member.address.postal_code,
            },
            "membership_status": member.membership_status,
            "membership_term_ends_on": member.membership_term_ends_on,
            "updated_at": member.updated_at,
            "invalidated_eligibility_reference": invalidated,
            "audit_reference": audit_reference,
        }

    @tool
    def record_driving_credential(
        self,
        membership_reference: str,
        license_number: str,
        issuing_jurisdiction: str,
        vehicle_class: str,
        expires_on: str,
        restrictions: Optional[str] = None,
        endorsements: Optional[str] = None,
    ) -> dict:
        """Add or replace the member's driver license as a new pending credential record.

        A replacement supersedes the previously active credential, which stays readable in
        get_member, and resets verification to pending_verification. The current eligibility
        is marked non-current with CREDENTIAL_RECORDED so it must be re-evaluated.

        Args:
            membership_reference: Member whose license is recorded, e.g. mem_1001.
            license_number: Driver license number (AAMVA DAQ).
            issuing_jurisdiction: Two-letter state that issued the license.
            vehicle_class: AAMVA vehicle class (DCA); D is the accepted passenger class.
            expires_on: ISO date the license expires; must be after today.
            restrictions: AAMVA restrictions (DCB) as printed; omit when none.
            endorsements: AAMVA endorsements (DCD) as printed; omit when none.

        Returns:
            {membership_reference, driving_credential, superseded_credential_reference,
            invalidated_eligibility_reference, audit_reference}. The new credential is
            pending verification.
        """
        member, error = self._member(membership_reference)
        if error:
            return error
        if member.membership_status == "closed":
            return self._err(
                "member_closed",
                f"Membership {member.membership_reference} is closed and cannot be updated.",
                "membership_reference",
            )
        for value, field in (
            (license_number, "license_number"),
            (issuing_jurisdiction, "issuing_jurisdiction"),
            (vehicle_class, "vehicle_class"),
        ):
            error = self._need_str(value, field)
            if error:
                return error
        error = self._two_letter(issuing_jurisdiction, "issuing_jurisdiction")
        if error:
            return error
        for value, field in ((restrictions, "restrictions"), (endorsements, "endorsements")):
            if value is not None and not isinstance(value, str):
                return self._err("invalid_parameter", f"{field} must be a string.", field)
        expiry, error = self._need_date(expires_on, "expires_on")
        if error:
            return error
        today = self._today()
        if expiry <= today:
            return self._err(
                "credential_expired_on_record",
                f"expires_on must be after {today.isoformat()}.",
                "expires_on",
            )
        holder = self._credential_holder(
            license_number, issuing_jurisdiction, member.membership_reference
        )
        if holder is not None:
            return self._err(
                "duplicate_credential",
                f"License {license_number} issued by {issuing_jurisdiction} is already held by member {holder.membership_reference}.",
                "license_number",
            )

        previous = self._active_credential(member.membership_reference)
        credential_reference = self._next_reference(
            "credential_seq", "cred_", self.config.credentials
        )
        credential = DrivingCredential(
            credential_reference=credential_reference,
            membership_reference=member.membership_reference,
            license_number=license_number,
            issuing_jurisdiction=issuing_jurisdiction,
            vehicle_class=vehicle_class,
            restrictions=restrictions,
            endorsements=endorsements,
            expires_on=expires_on,
            verification_method=None,
            verified_at=None,
            status="pending_verification",
            recorded_at=self._now(),
        )
        if previous is not None:
            previous.status = "superseded"
        self.config.credentials[credential_reference] = credential
        invalidated = self._invalidate(member.membership_reference, "CREDENTIAL_RECORDED")
        member.updated_at = self._now()
        changes = [
            self._change(
                "credential_reference",
                None if previous is None else previous.credential_reference,
                credential_reference,
            ),
            self._change("license_number", None if previous is None else previous.license_number, license_number),
            self._change("expires_on", None if previous is None else previous.expires_on, expires_on),
            self._change("credential_status", None, "pending_verification"),
        ]
        audit_reference = self._audit(
            member.membership_reference, "record_driving_credential", None, changes
        )
        return {
            "membership_reference": member.membership_reference,
            "driving_credential": {
                **self._credential_view(credential),
                "recorded_at": credential.recorded_at,
            },
            "superseded_credential_reference": (
                None if previous is None else previous.credential_reference
            ),
            "invalidated_eligibility_reference": invalidated,
            "audit_reference": audit_reference,
        }

    @tool
    def verify_driving_credential(
        self,
        membership_reference: str,
        verification_method: Literal[
            "barcode_scan", "document_review", "state_or_vendor_verification"
        ],
    ) -> dict:
        """Mark the member's active driving credential verified by the given method.

        Refuses when no credential exists or when the active credential has expired on or
        before today. Marks the current eligibility non-current with CREDENTIAL_VERIFIED
        and promotes a pending_verification membership to active when the newest identity
        session is verified and a driving-record check exists.

        Args:
            membership_reference: Member whose credential is verified, e.g. mem_1002.
            verification_method: barcode_scan, document_review or state_or_vendor_verification.

        Returns:
            {membership_reference, membership_status, driving_credential,
            invalidated_eligibility_reference, audit_reference}.
        """
        member, error = self._member(membership_reference)
        if error:
            return error
        if verification_method not in (
            "barcode_scan",
            "document_review",
            "state_or_vendor_verification",
        ):
            return self._err(
                "invalid_verification_method",
                "verification_method must be barcode_scan, document_review or state_or_vendor_verification.",
                "verification_method",
            )
        if member.membership_status == "closed":
            return self._err(
                "member_closed",
                f"Membership {member.membership_reference} is closed and cannot be updated.",
                "membership_reference",
            )
        credential = self._active_credential(member.membership_reference)
        if credential is None:
            return self._err(
                "credential_missing",
                f"Member {member.membership_reference} has no driving credential on file; record one first.",
                "membership_reference",
            )
        today = self._today()
        if _parse_date(credential.expires_on) <= today:
            return self._err(
                "credential_expired",
                f"The active credential {credential.credential_reference} expired on {credential.expires_on} and cannot be verified.",
                "membership_reference",
            )
        credential.status = "verified"
        credential.verification_method = verification_method
        credential.verified_at = self._now()
        invalidated = self._invalidate(member.membership_reference, "CREDENTIAL_VERIFIED")
        self._maybe_activate(member)
        member.updated_at = self._now()
        audit_reference = self._audit(
            member.membership_reference,
            "verify_driving_credential",
            None,
            [
                self._change("credential_status", "pending_verification", "verified"),
                self._change("verification_method", None, verification_method),
                self._change("verified_at", None, credential.verified_at),
            ],
        )
        return {
            "membership_reference": member.membership_reference,
            "membership_status": member.membership_status,
            "driving_credential": self._credential_view(credential),
            "invalidated_eligibility_reference": invalidated,
            "audit_reference": audit_reference,
        }

    @tool
    def record_driving_record_check(
        self,
        membership_reference: str,
        issuing_jurisdiction: str,
        performed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        valid_until: str,
        outcome: Literal["clear", "minor_violations", "major_violation"],
        reporting_source: Literal["state_mvr", "authorized_vendor"],
        violations: Optional[List[Dict[str, str]]] = None,
    ) -> dict:
        """Record an immutable motor-vehicle-record review with its validity horizon.

        A re-check is always a new record; older checks stay readable in get_member. The
        performed_at instant cannot be later than the current time and valid_until cannot
        precede that check's Pacific date. The outcome must agree with the violations
        supplied: clear needs none, minor_violations needs only minor entries, and
        major_violation needs at least one major entry. Marks the current eligibility
        non-current with NEW_DRIVING_RECORD_CHECK.

        Args:
            membership_reference: Member whose record is reviewed, e.g. mem_1001.
            issuing_jurisdiction: Two-letter state whose driving record was reviewed.
            performed_at: ISO-8601 timestamp with offset, not after the current time.
            valid_until: ISO date YYYY-MM-DD the evidence remains valid through.
            outcome: clear, minor_violations or major_violation.
            reporting_source: state_mvr or authorized_vendor.
            violations: List of objects with severity (major|minor), offense_code,
                description, occurred_on (ISO date) and jurisdiction; omit or [] when clear.

        Returns:
            {membership_reference, driving_record_check, invalidated_eligibility_reference,
            audit_reference}; the stored check carries check_reference and recorded_at.
        """
        member, error = self._member(membership_reference)
        if error:
            return error
        if member.membership_status == "closed":
            return self._err(
                "member_closed",
                f"Membership {member.membership_reference} is closed and cannot be updated.",
                "membership_reference",
            )
        error = self._two_letter(issuing_jurisdiction, "issuing_jurisdiction")
        if error:
            return error
        performed, error = self._need_dt(performed_at, "performed_at")
        if error:
            return error
        if performed > self._now_dt():
            return self._err(
                "check_in_future",
                f"performed_at {performed_at} is later than the current time {self._now()}.",
                "performed_at",
            )
        horizon, error = self._need_date(valid_until, "valid_until")
        if error:
            return error
        performed_date = performed.astimezone(PACIFIC_OFFSET).date()
        if horizon < performed_date:
            return self._err(
                "invalid_validity_window",
                f"valid_until {valid_until} precedes the check date {performed_date.isoformat()}.",
                "valid_until",
            )
        if outcome not in ("clear", "minor_violations", "major_violation"):
            return self._err(
                "invalid_parameter",
                "outcome must be clear, minor_violations or major_violation.",
                "outcome",
            )
        if reporting_source not in ("state_mvr", "authorized_vendor"):
            return self._err(
                "invalid_parameter",
                "reporting_source must be state_mvr or authorized_vendor.",
                "reporting_source",
            )
        if violations is None:
            violations = []
        if not isinstance(violations, list):
            return self._err(
                "invalid_parameter", "violations must be a list of violation objects.", "violations"
            )
        today = self._today()
        parsed: List[Violation] = []
        for index, item in enumerate(violations):
            if not isinstance(item, dict):
                return self._err(
                    "invalid_parameter",
                    f"violations[{index}] must be an object with severity, offense_code, description, occurred_on and jurisdiction.",
                    "violations",
                )
            severity = item.get("severity")
            if severity not in ("major", "minor"):
                return self._err(
                    "invalid_parameter",
                    f"violations[{index}].severity must be major or minor.",
                    "violations",
                )
            for key in ("offense_code", "description"):
                value = item.get(key)
                if not isinstance(value, str) or not value.strip():
                    return self._err(
                        "invalid_parameter",
                        f"violations[{index}].{key} is required and must be a non-empty string.",
                        "violations",
                    )
            occurred, date_error = self._need_date(item.get("occurred_on"), f"violations[{index}].occurred_on")
            if date_error:
                return date_error
            if occurred > today:
                return self._err(
                    "invalid_parameter",
                    f"violations[{index}].occurred_on {item.get('occurred_on')} is after today {today.isoformat()}.",
                    "violations",
                )
            jurisdiction_error = self._two_letter(
                item.get("jurisdiction"), f"violations[{index}].jurisdiction"
            )
            if jurisdiction_error:
                return jurisdiction_error
            parsed.append(
                Violation(
                    severity=severity,
                    offense_code=item["offense_code"],
                    description=item["description"],
                    occurred_on=item["occurred_on"],
                    jurisdiction=item["jurisdiction"],
                )
            )
        severities = [row.severity for row in parsed]
        if outcome == "clear" and parsed:
            return self._err(
                "outcome_mismatch",
                "outcome clear requires no violations.",
                "outcome",
            )
        if outcome == "minor_violations" and (not parsed or "major" in severities):
            return self._err(
                "outcome_mismatch",
                "outcome minor_violations requires at least one minor violation and no major violation.",
                "outcome",
            )
        if outcome == "major_violation" and "major" not in severities:
            return self._err(
                "outcome_mismatch",
                "outcome major_violation requires at least one major violation.",
                "outcome",
            )

        check_reference = self._next_reference(
            "mvr_seq", "mvr_", self.config.driving_record_checks
        )
        check = DrivingRecordCheck(
            check_reference=check_reference,
            membership_reference=member.membership_reference,
            issuing_jurisdiction=issuing_jurisdiction,
            performed_at=performed_at,
            valid_until=valid_until,
            outcome=outcome,
            violations=parsed,
            reporting_source=reporting_source,
            recorded_at=self._now(),
        )
        self.config.driving_record_checks[check_reference] = check
        invalidated = self._invalidate(
            member.membership_reference, "NEW_DRIVING_RECORD_CHECK"
        )
        self._maybe_activate(member)
        member.updated_at = self._now()
        audit_reference = self._audit(
            member.membership_reference,
            "record_driving_record_check",
            None,
            [
                self._change("check_reference", None, check_reference),
                self._change("performed_at", None, performed_at),
                self._change("valid_until", None, valid_until),
                self._change("outcome", None, outcome),
            ],
        )
        return {
            "membership_reference": member.membership_reference,
            "driving_record_check": {
                **self._check_view(check),
                "recorded_at": check.recorded_at,
            },
            "membership_status": member.membership_status,
            "invalidated_eligibility_reference": invalidated,
            "audit_reference": audit_reference,
        }

    @tool
    def record_identity_check(
        self,
        membership_reference: str,
        status: Literal["requires_input", "processing", "verified", "canceled"],
        document_type: str,
        verified_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        last_error_code: Optional[str] = None,
        last_error_reason: Optional[str] = None,
        vendor_session_id: Optional[str] = None,
    ) -> dict:
        """Record a new identity-verification session using the vendor status vocabulary.

        A re-run is always a new session, so an earlier verified session is never rewritten.
        verified_at is required for status verified and cannot be later than the current
        time; requires_input and canceled require a last_error code and reason. Marks the
        current eligibility non-current with IDENTITY_STATUS_CHANGED and promotes a
        pending_verification membership to active when the credential is verified and a
        driving-record check exists.

        Args:
            membership_reference: Member the session belongs to, e.g. mem_1002.
            status: requires_input, processing, verified or canceled.
            document_type: Document presented, e.g. drivers_license or state_id.
            verified_at: ISO-8601 timestamp with offset; required when status is verified.
            last_error_code: Machine failure code; required for requires_input/canceled.
            last_error_reason: Human-readable failure reason accompanying the code.
            vendor_session_id: Optional external session identifier for traceability.

        Returns:
            {membership_reference, identity_check, membership_status,
            invalidated_eligibility_reference, audit_reference}.
        """
        member, error = self._member(membership_reference)
        if error:
            return error
        if member.membership_status == "closed":
            return self._err(
                "member_closed",
                f"Membership {member.membership_reference} is closed and cannot be updated.",
                "membership_reference",
            )
        if status not in ("requires_input", "processing", "verified", "canceled"):
            return self._err(
                "invalid_parameter",
                "status must be requires_input, processing, verified or canceled.",
                "status",
            )
        error = self._need_str(document_type, "document_type")
        if error:
            return error
        verified_stamp: Optional[str] = None
        if status == "verified":
            if verified_at is None:
                return self._err(
                    "missing_verified_at",
                    "verified_at is required when status is verified.",
                    "verified_at",
                )
            instant, error = self._need_dt(verified_at, "verified_at")
            if error:
                return error
            if instant > self._now_dt():
                return self._err(
                    "verified_at_in_future",
                    f"verified_at {verified_at} is later than the current time {self._now()}.",
                    "verified_at",
                )
            verified_stamp = verified_at
        elif verified_at is not None:
            return self._err(
                "invalid_parameter",
                "verified_at must be omitted unless status is verified.",
                "verified_at",
            )
        identity_error: Optional[IdentityError] = None
        if status in ("requires_input", "canceled"):
            if not isinstance(last_error_code, str) or not last_error_code.strip():
                return self._err(
                    "missing_last_error",
                    f"last_error_code and last_error_reason are required when status is {status}.",
                    "last_error_code",
                )
            if not isinstance(last_error_reason, str) or not last_error_reason.strip():
                return self._err(
                    "missing_last_error",
                    f"last_error_code and last_error_reason are required when status is {status}.",
                    "last_error_reason",
                )
            identity_error = IdentityError(
                code=last_error_code, reason=last_error_reason
            )
        elif last_error_code is not None or last_error_reason is not None:
            return self._err(
                "invalid_parameter",
                "last_error_code and last_error_reason are only valid for requires_input or canceled.",
                "last_error_code",
            )
        if vendor_session_id is not None and not isinstance(vendor_session_id, str):
            return self._err(
                "invalid_parameter", "vendor_session_id must be a string.", "vendor_session_id"
            )

        verification_reference = self._next_reference(
            "idv_seq", "idv_", self.config.identity_checks
        )
        session = IdentityCheck(
            verification_reference=verification_reference,
            membership_reference=member.membership_reference,
            status=status,
            document_type=document_type,
            verified_at=verified_stamp,
            last_error=identity_error,
            vendor_session_id=vendor_session_id,
            recorded_at=self._now(),
        )
        self.config.identity_checks[verification_reference] = session
        invalidated = self._invalidate(
            member.membership_reference, "IDENTITY_STATUS_CHANGED"
        )
        self._maybe_activate(member)
        member.updated_at = self._now()
        audit_reference = self._audit(
            member.membership_reference,
            "record_identity_check",
            None,
            [
                self._change("identity_check_reference", None, verification_reference),
                self._change("identity_status", None, status),
            ],
        )
        return {
            "membership_reference": member.membership_reference,
            "identity_check": {
                **(self._identity_view(session) or {}),
                "vendor_session_id": session.vendor_session_id,
                "recorded_at": session.recorded_at,
            },
            "membership_status": member.membership_status,
            "invalidated_eligibility_reference": invalidated,
            "audit_reference": audit_reference,
        }

    # ------------------------------------------------------- eligibility core
    def _compute_eligibility(
        self, member: Member, service_date: Optional[str]
    ) -> tuple:
        now = self._now_dt()
        today = now.date()
        reference = _parse_date(service_date) if service_date else today
        codes: List[str] = []
        reference_id = member.membership_reference
        open_hold = self._open_hold(reference_id)
        credential = self._active_credential(reference_id)
        check = self._newest_record_check(reference_id)
        identity = self._newest_identity(reference_id)

        if member.membership_status == "closed":
            codes.append("MEMBERSHIP_CLOSED")
        if member.membership_status == "suspended" or open_hold is not None:
            codes.append("MEMBERSHIP_SUSPENDED")
        if member.membership_status == "pending_verification":
            codes.append("MEMBERSHIP_PENDING")
        if member.membership_status == "expired" or _parse_date(
            member.membership_term_ends_on
        ) < reference:
            codes.append("MEMBERSHIP_EXPIRED")

        if _age_on(_parse_date(member.date_of_birth), reference) < MINIMUM_AGE:
            codes.append("AGE_BELOW_MINIMUM")

        if credential is None:
            codes.append("LICENSE_MISSING")
        else:
            if credential.status == "pending_verification":
                codes.append("LICENSE_NOT_VERIFIED")
            if _parse_date(credential.expires_on) <= reference:
                codes.append("LICENSE_EXPIRED")
            if credential.vehicle_class.strip().upper() != "D":
                codes.append("LICENSE_CLASS_NOT_ACCEPTED")

        if check is None:
            codes.append("DRIVING_RECORD_MISSING")
        else:
            performed_date = _parse_dt(check.performed_at).astimezone(PACIFIC_OFFSET).date()
            stale = (
                (now.date() - performed_date).days > FRESHNESS_DAYS
                or _parse_date(check.valid_until) < today
            )
            if stale:
                codes.append("DRIVING_RECORD_STALE")
            lookback_start = _minus_years(now.date(), LOOKBACK_YEARS)
            window = [
                row
                for row in check.violations
                if lookback_start <= _parse_date(row.occurred_on) <= now.date()
            ]
            if any(row.severity == "major" for row in window):
                codes.append("DRIVING_RECORD_MAJOR_VIOLATION")
            if len([row for row in window if row.severity == "minor"]) > 2:
                codes.append("DRIVING_RECORD_MINOR_VIOLATIONS")

        if identity is None:
            codes.append("IDENTITY_UNVERIFIED")
        elif identity.status == "processing":
            codes.append("IDENTITY_PENDING")
        elif identity.status != "verified":
            codes.append("IDENTITY_UNVERIFIED")

        in_area = (
            member.address.city.strip().lower() == SERVICE_AREA_CITY
            and member.address.postal_code.strip().startswith(SERVICE_AREA_POSTAL_PREFIX)
        )
        if not in_area:
            codes.append("OUTSIDE_SERVICE_AREA")

        horizons: List[str] = [member.membership_term_ends_on]
        if credential is not None:
            horizons.append(credential.expires_on)
        if check is not None:
            horizons.append(check.valid_until)
        valid_through = min(horizons) if horizons else None
        if service_date is not None and valid_through is not None and service_date > valid_through:
            codes.append("SERVICE_DATE_OUTSIDE_VALIDITY")

        codes = _dedup(codes)
        if any(code in INELIGIBLE_CODES for code in codes):
            outcome = "ineligible"
        elif any(code in PENDING_CODES for code in codes):
            outcome = "pending_evidence"
        else:
            outcome = "eligible"
        snapshot = EvidenceSnapshot(
            credential_reference=None if credential is None else credential.credential_reference,
            credential_expires_on=None if credential is None else credential.expires_on,
            driving_record_check_reference=None if check is None else check.check_reference,
            driving_record_valid_until=None if check is None else check.valid_until,
            identity_check_reference=None if identity is None else identity.verification_reference,
            identity_status=None if identity is None else identity.status,
            membership_term_ends_on=member.membership_term_ends_on,
            address_city=member.address.city,
            address_postal_code=member.address.postal_code,
        )
        return outcome, codes, valid_through, snapshot

    @tool
    def evaluate_eligibility(
        self,
        membership_reference: str,
        service_date: Optional[str] = None,
    ) -> dict:
        """Evaluate a member's stored evidence and issue the eligibility result downstream.

        Reason codes are computed, never asserted by the caller. Outcome is ineligible when a
        disqualifying fact applies, pending_evidence when evidence is missing, stale or still
        processing, otherwise eligible. valid_through is the earliest of the active
        credential expiry, the newest driving-record check's valid_until and the membership
        term end; a service_date later than that horizon yields ineligible with
        SERVICE_DATE_OUTSIDE_VALIDITY. The new evaluation supersedes the prior current one
        with NEW_EVALUATION; a refusal stores nothing.

        Args:
            membership_reference: Member to evaluate, e.g. mem_1001.
            service_date: Optional ISO date the result must cover, e.g. 2026-07-25 for the
                Saturday pickup; must be today or later. Omitted means evaluate for today.

        Returns:
            {membership_reference, eligibility, audit_reference}. The eligibility carries
            eligibility_reference, outcome, reason_codes, valid_through, evaluated_at,
            service_date_checked, evidence_snapshot and is_current.
        """
        member, error = self._member(membership_reference)
        if error:
            return error
        if service_date is not None:
            requested, error = self._need_date(service_date, "service_date")
            if error:
                return error
            if requested < self._today():
                return self._err(
                    "service_date_in_past",
                    f"service_date {service_date} is before the current Pacific date {self._today().isoformat()}.",
                    "service_date",
                )
        outcome, codes, valid_through, snapshot = self._compute_eligibility(
            member, service_date
        )
        previous = self._newest_evaluation(member.membership_reference)
        eligibility_reference = self._next_reference(
            "eligibility_seq", "elg_", self.config.eligibility_evaluations
        )
        if previous is not None:
            previous.is_current = False
            previous.superseded_reason = "NEW_EVALUATION"
            previous.superseded_by = eligibility_reference
        record = EligibilityEvaluation(
            eligibility_reference=eligibility_reference,
            membership_reference=member.membership_reference,
            evaluated_at=self._now(),
            outcome=outcome,
            reason_codes=codes,
            valid_through=valid_through,
            service_date_checked=service_date,
            evidence_snapshot=snapshot,
            supersedes=None if previous is None else previous.eligibility_reference,
            superseded_by=None,
            superseded_reason=None,
            is_current=True,
        )
        self.config.eligibility_evaluations[eligibility_reference] = record
        audit_reference = self._audit(
            member.membership_reference,
            "evaluate_eligibility",
            None,
            [
                self._change("eligibility_reference", None, eligibility_reference),
                self._change("eligibility_outcome", None, outcome),
                self._change("valid_through", None, valid_through),
            ],
        )
        return {
            "membership_reference": member.membership_reference,
            "eligibility": self._evaluation_view(record, full=True),
            "audit_reference": audit_reference,
        }

    @tool
    def set_protection_plan(
        self,
        membership_reference: str,
        protection_option_code: Literal["BASIC", "DAMAGE_WAIVER"],
        effective_from: str,
    ) -> dict:
        """Elect or change the member's protection option from a given effective date.

        An effective_from equal to today supersedes the current active election immediately;
        a later date stores the election as scheduled while the prior one stays active, and it
        supersedes any election already scheduled for that date or later. Back-dating is not
        supported, and no USD price is stored because RateBoard prices the options.

        Args:
            membership_reference: Member electing protection, e.g. mem_1001.
            protection_option_code: BASIC or DAMAGE_WAIVER from list_protection_options.
            effective_from: ISO date YYYY-MM-DD the option takes effect; today or later and
                not before the current election's effective date.

        Returns:
            {membership_reference, protection_election, superseded_election_reference,
            audit_reference}. The election carries its label, coverage_description and status.
        """
        member, error = self._member(membership_reference)
        if error:
            return error
        if member.membership_status == "closed":
            return self._err(
                "member_closed",
                f"Membership {member.membership_reference} is closed and cannot be updated.",
                "membership_reference",
            )
        if protection_option_code not in PROTECTION_BY_CODE:
            return self._err(
                "unknown_protection_option",
                f"protection_option_code {protection_option_code} is not in the catalog; use BASIC or DAMAGE_WAIVER.",
                "protection_option_code",
            )
        requested, error = self._need_date(effective_from, "effective_from")
        if error:
            return error
        today = self._today()
        if requested < today:
            return self._err(
                "effective_from_in_past",
                f"effective_from {effective_from} precedes the current Pacific date {today.isoformat()}.",
                "effective_from",
            )
        active = self._active_election(member.membership_reference)
        scheduled = self._scheduled_election(member.membership_reference)
        for existing in (active, scheduled):
            if existing is not None and requested < _parse_date(existing.effective_from):
                return self._err(
                    "effective_from_before_current_election",
                    f"effective_from {effective_from} precedes the current election effective date {existing.effective_from} ({existing.election_reference}).",
                    "effective_from",
                )

        election_reference = self._next_reference(
            "protection_seq", "prot_", self.config.protection_elections
        )
        superseded_reference: Optional[str] = None
        if requested == today:
            election = ProtectionElection(
                election_reference=election_reference,
                membership_reference=member.membership_reference,
                protection_option_code=protection_option_code,
                elected_at=self._now(),
                effective_from=effective_from,
                status="active",
                supersedes=None if active is None else active.election_reference,
                superseded_by=None,
            )
            if active is not None:
                active.status = "superseded"
                active.superseded_by = election_reference
                superseded_reference = active.election_reference
            if scheduled is not None:
                scheduled.status = "superseded"
                scheduled.superseded_by = election_reference
        else:
            election = ProtectionElection(
                election_reference=election_reference,
                membership_reference=member.membership_reference,
                protection_option_code=protection_option_code,
                elected_at=self._now(),
                effective_from=effective_from,
                status="scheduled",
                supersedes=None if scheduled is None else scheduled.election_reference,
                superseded_by=None,
            )
            if scheduled is not None:
                scheduled.status = "superseded"
                scheduled.superseded_by = election_reference
                superseded_reference = scheduled.election_reference
        self.config.protection_elections[election_reference] = election
        member.updated_at = self._now()
        audit_reference = self._audit(
            member.membership_reference,
            "set_protection_plan",
            None,
            [
                self._change("election_reference", None, election_reference),
                self._change(
                    "protection_option_code",
                    None if active is None else active.protection_option_code,
                    protection_option_code,
                ),
                self._change("effective_from", None, effective_from),
                self._change("election_status", None, election.status),
            ],
        )
        return {
            "membership_reference": member.membership_reference,
            "protection_election": {
                **self._election_view(election),
                "elected_at": election.elected_at,
                "supersedes": election.supersedes,
                "superseded_by": election.superseded_by,
            },
            "superseded_election_reference": superseded_reference,
            "audit_reference": audit_reference,
        }

    @tool
    def suspend_member(
        self,
        membership_reference: str,
        reason_code: str,
        note: str,
    ) -> dict:
        """Open a membership hold that immediately blocks the member from borrowing a car.

        Captures the prior status, sets membership_status suspended at the current time, and
        marks the current eligibility non-current with MEMBERSHIP_SUSPENDED, so BookingBoard
        must receive a freshly evaluated result after reinstatement.

        Args:
            membership_reference: Member to suspend, e.g. mem_1001.
            reason_code: Short reason code such as driving_record_review or member_request.
            note: Coordinator note explaining the block; stored on the hold.

        Returns:
            {membership_reference, membership_status, hold, invalidated_eligibility_reference,
            audit_reference}. The hold carries hold_reference and prior_membership_status.
        """
        member, error = self._member(membership_reference)
        if error:
            return error
        if member.membership_status == "closed":
            return self._err(
                "member_closed",
                f"Membership {member.membership_reference} is closed and cannot be updated.",
                "membership_reference",
            )
        error = self._need_str(reason_code, "reason_code")
        if error:
            return error
        error = self._need_str(note, "note")
        if error:
            return error
        existing = self._open_hold(member.membership_reference)
        if existing is not None:
            return self._err(
                "hold_already_open",
                f"Membership {member.membership_reference} already has open hold {existing.hold_reference}.",
                "membership_reference",
            )
        hold_reference = self._next_reference(
            "hold_seq", "hold_", self.config.membership_holds
        )
        prior = member.membership_status
        hold = MembershipHold(
            hold_reference=hold_reference,
            membership_reference=member.membership_reference,
            reason_code=reason_code,
            note=note,
            opened_at=self._now(),
            prior_membership_status=prior,
            resolved_at=None,
            resolution_note=None,
            status="open",
        )
        self.config.membership_holds[hold_reference] = hold
        member.membership_status = "suspended"
        member.updated_at = self._now()
        invalidated = self._invalidate(
            member.membership_reference, "MEMBERSHIP_SUSPENDED"
        )
        audit_reference = self._audit(
            member.membership_reference,
            "suspend_member",
            note,
            [
                self._change("membership_status", prior, "suspended"),
                self._change("hold_reference", None, hold_reference),
                self._change("hold_status", None, "open"),
                self._change("hold_reason_code", None, reason_code),
            ],
        )
        return {
            "membership_reference": member.membership_reference,
            "membership_status": member.membership_status,
            "hold": self._hold_view(hold),
            "invalidated_eligibility_reference": invalidated,
            "audit_reference": audit_reference,
        }

    @tool
    def reinstate_member(self, membership_reference: str, resolution_note: str) -> dict:
        """Resolve the open membership hold and restore the status captured at suspension.

        Reinstatement alone does not restore an eligible result: the prior evaluation stays
        non-current, so evaluate_eligibility must be run before BookingBoard may rely on the
        member again. If the term already ended before today the status becomes expired.

        Args:
            membership_reference: Member to reinstate, e.g. mem_1001.
            resolution_note: How the hold was cleared; stored on the resolved hold.

        Returns:
            {membership_reference, membership_status, hold, reevaluation_required,
            audit_reference}. reevaluation_required is always true.
        """
        member, error = self._member(membership_reference)
        if error:
            return error
        error = self._need_str(resolution_note, "resolution_note")
        if error:
            return error
        hold = self._open_hold(member.membership_reference)
        if hold is None:
            return self._err(
                "no_open_hold",
                f"Membership {member.membership_reference} has no open hold to resolve.",
                "membership_reference",
            )
        previous_status = member.membership_status
        hold.status = "resolved"
        hold.resolved_at = self._now()
        hold.resolution_note = resolution_note
        if _parse_date(member.membership_term_ends_on) < self._today():
            restored = "expired"
        else:
            restored = hold.prior_membership_status
            if restored == "suspended":
                restored = "pending_verification"
        member.membership_status = restored
        member.updated_at = self._now()
        audit_reference = self._audit(
            member.membership_reference,
            "reinstate_member",
            resolution_note,
            [
                self._change("hold_status", "open", "resolved"),
                self._change("hold_resolved_at", None, hold.resolved_at),
                self._change("membership_status", previous_status, restored),
            ],
        )
        return {
            "membership_reference": member.membership_reference,
            "membership_status": member.membership_status,
            "hold": self._hold_view(hold),
            "reevaluation_required": True,
            "audit_reference": audit_reference,
        }

    @tool
    def renew_membership(self, membership_reference: str, new_term_ends_on: str) -> dict:
        """Extend the membership term, reviving an expired membership when evidence is complete.

        The new term end must be later than both the current term end and today. A renewal
        marks the current eligibility non-current with MEMBERSHIP_RENEWED and never produces
        an eligibility result by itself; evaluate_eligibility must be run again.

        Args:
            membership_reference: Member whose term is extended, e.g. mem_1001.
            new_term_ends_on: ISO date YYYY-MM-DD, later than the current term end and today.

        Returns:
            {membership_reference, membership_status, membership_term_ends_on,
            previous_term_ends_on, updated_at, invalidated_eligibility_reference,
            audit_reference}.
        """
        member, error = self._member(membership_reference)
        if error:
            return error
        if member.membership_status == "closed":
            return self._err(
                "member_closed",
                f"Membership {member.membership_reference} is closed and cannot be updated.",
                "membership_reference",
            )
        requested, error = self._need_date(new_term_ends_on, "new_term_ends_on")
        if error:
            return error
        today = self._today()
        previous_term = member.membership_term_ends_on
        if requested <= _parse_date(previous_term):
            return self._err(
                "term_not_extended",
                f"new_term_ends_on {new_term_ends_on} does not extend the current term end {previous_term}.",
                "new_term_ends_on",
            )
        if requested <= today:
            return self._err(
                "term_not_extended",
                f"new_term_ends_on {new_term_ends_on} must be later than today {today.isoformat()}.",
                "new_term_ends_on",
            )
        previous_status = member.membership_status
        member.membership_term_ends_on = new_term_ends_on
        member.updated_at = self._now()
        if member.membership_status == "expired":
            credential = self._active_credential(member.membership_reference)
            identity = self._newest_identity(member.membership_reference)
            has_check = self._newest_record_check(member.membership_reference) is not None
            credential_ok = (
                credential is not None
                and credential.status == "verified"
                and _parse_date(credential.expires_on) > today
            )
            if (
                credential_ok
                and identity is not None
                and identity.status == "verified"
                and has_check
                and self._open_hold(member.membership_reference) is None
            ):
                member.membership_status = "active"
        invalidated = self._invalidate(
            member.membership_reference, "MEMBERSHIP_RENEWED"
        )
        audit_reference = self._audit(
            member.membership_reference,
            "renew_membership",
            None,
            [
                self._change("membership_term_ends_on", previous_term, new_term_ends_on),
                self._change("membership_status", previous_status, member.membership_status),
            ],
        )
        return {
            "membership_reference": member.membership_reference,
            "membership_status": member.membership_status,
            "membership_term_ends_on": member.membership_term_ends_on,
            "previous_term_ends_on": previous_term,
            "updated_at": member.updated_at,
            "invalidated_eligibility_reference": invalidated,
            "audit_reference": audit_reference,
        }

    @tool
    def close_membership(self, membership_reference: str, reason: str) -> dict:
        """Close a membership permanently, retiring its hold, elections and eligibility.

        Any open hold is resolved with the closure reason, the active and scheduled protection
        elections are superseded, and the current eligibility is marked non-current with
        MEMBERSHIP_CLOSED. Closure is terminal: the reference is never reused and a returning
        applicant enrolls again through create_member with a new reference.

        Args:
            membership_reference: Member to close, e.g. mem_1001.
            reason: Closure reason such as member_withdrew or term_not_renewed.

        Returns:
            {membership_reference, membership_status, closed_at, reason,
            resolved_hold_reference, superseded_election_reference,
            invalidated_eligibility_reference, audit_reference}.
        """
        member, error = self._member(membership_reference)
        if error:
            return error
        if member.membership_status == "closed":
            return self._err(
                "member_already_closed",
                f"Membership {member.membership_reference} is already closed.",
                "membership_reference",
            )
        error = self._need_str(reason, "reason")
        if error:
            return error
        now = self._now()
        previous_status = member.membership_status
        hold = self._open_hold(member.membership_reference)
        resolved_hold_reference: Optional[str] = None
        if hold is not None:
            hold.status = "resolved"
            hold.resolved_at = now
            hold.resolution_note = reason
            resolved_hold_reference = hold.hold_reference
        superseded_election: Optional[str] = None
        for election in self._elections(member.membership_reference):
            if election.status in ("active", "scheduled"):
                election.status = "superseded"
                if superseded_election is None:
                    superseded_election = election.election_reference
        member.membership_status = "closed"
        member.updated_at = now
        invalidated = self._invalidate(
            member.membership_reference, "MEMBERSHIP_CLOSED"
        )
        audit_reference = self._audit(
            member.membership_reference,
            "close_membership",
            reason,
            [
                self._change("membership_status", previous_status, "closed"),
                self._change("resolved_hold_reference", None, resolved_hold_reference),
                self._change("superseded_election_reference", None, superseded_election),
            ],
        )
        return {
            "membership_reference": member.membership_reference,
            "membership_status": member.membership_status,
            "closed_at": now,
            "reason": reason,
            "resolved_hold_reference": resolved_hold_reference,
            "superseded_election_reference": superseded_election,
            "invalidated_eligibility_reference": invalidated,
            "audit_reference": audit_reference,
        }


def advance(state: dict, new_time: str) -> dict:
    """Apply time-driven membership transitions when the runtime advances the clock."""
    config = MainModel(**state)
    try:
        today = _parse_dt(new_time).astimezone(PACIFIC_OFFSET).date()
    except ValueError:
        return config.model_dump()
    config.current_time = new_time

    for credential in config.credentials.values():
        if credential.status in ("pending_verification", "verified"):
            if _parse_date(credential.expires_on) <= today:
                credential.status = "expired"

    for member in config.members.values():
        if member.membership_status == "active":
            if _parse_date(member.membership_term_ends_on) < today:
                member.membership_status = "expired"
                member.updated_at = new_time
        elif member.membership_status == "pending_verification":
            if _parse_date(member.membership_term_ends_on) < today:
                member.membership_status = "expired"
                member.updated_at = new_time

    for election in config.protection_elections.values():
        if election.status == "scheduled" and _parse_date(election.effective_from) <= today:
            for other in config.protection_elections.values():
                if (
                    other.membership_reference == election.membership_reference
                    and other.election_reference != election.election_reference
                    and other.status == "active"
                ):
                    other.status = "superseded"
                    other.superseded_by = election.election_reference
            election.status = "active"

    for evaluation in config.eligibility_evaluations.values():
        if not evaluation.is_current:
            continue
        expired = evaluation.valid_through is not None and _parse_date(
            evaluation.valid_through
        ) < today
        member = config.members.get(evaluation.membership_reference)
        status_gone = member is not None and member.membership_status in (
            "expired",
            "closed",
        )
        if expired or status_gone:
            evaluation.is_current = False
            evaluation.superseded_reason = "EVIDENCE_EXPIRED"

    return config.model_dump()


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain links and derived horizons of an authored state."""
    config = MainModel(**after)

    for credential in config.credentials.values():
        if credential.membership_reference not in config.members:
            raise ValueError(
                f"credentials[{credential.credential_reference}].membership_reference "
                f"{credential.membership_reference!r} does not exist in members; use an "
                f"existing member reference such as mem_1001."
            )
    for check in config.driving_record_checks.values():
        if check.membership_reference not in config.members:
            raise ValueError(
                f"driving_record_checks[{check.check_reference}].membership_reference "
                f"{check.membership_reference!r} does not exist in members."
            )
    for session in config.identity_checks.values():
        if session.membership_reference not in config.members:
            raise ValueError(
                f"identity_checks[{session.verification_reference}].membership_reference "
                f"{session.membership_reference!r} does not exist in members."
            )
    for election in config.protection_elections.values():
        if election.membership_reference not in config.members:
            raise ValueError(
                f"protection_elections[{election.election_reference}].membership_reference "
                f"{election.membership_reference!r} does not exist in members."
            )
    for hold in config.membership_holds.values():
        if hold.membership_reference not in config.members:
            raise ValueError(
                f"membership_holds[{hold.hold_reference}].membership_reference "
                f"{hold.membership_reference!r} does not exist in members."
            )

    for evaluation in config.eligibility_evaluations.values():
        member = config.members.get(evaluation.membership_reference)
        if member is None:
            raise ValueError(
                f"eligibility_evaluations[{evaluation.eligibility_reference}]"
                f".membership_reference {evaluation.membership_reference!r} does not exist "
                f"in members."
            )
        horizons = [member.membership_term_ends_on]
        credential = None
        for row in config.credentials.values():
            if (
                row.membership_reference == member.membership_reference
                and row.status != "superseded"
            ):
                credential = row
                break
        if credential is not None:
            horizons.append(credential.expires_on)
        newest = None
        for row in config.driving_record_checks.values():
            if row.membership_reference != member.membership_reference:
                continue
            if newest is None or row.performed_at > newest.performed_at:
                newest = row
        if newest is not None:
            horizons.append(newest.valid_until)
        expected = min(horizons) if horizons else None
        if evaluation.valid_through != expected:
            raise ValueError(
                f"eligibility_evaluations[{evaluation.eligibility_reference}].valid_through "
                f"is {evaluation.valid_through!r} but the earliest evidence horizon is "
                f"{expected!r}; set valid_through to {expected!r}."
            )


TOOL_CLASS = MemberDesk
