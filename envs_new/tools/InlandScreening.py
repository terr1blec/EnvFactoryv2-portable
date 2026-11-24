"""InlandScreening — the screening-operations console of a consumer-reporting agency.

The console belongs to Inland Screening, a Pacific Northwest consumer-reporting agency
serving Juniper Works LLC (employer JW-0142) during the fall 2026 Walla Walla production
ramp.  It receives versioned screening-order wires, records component checks and
record-level findings, keeps consumer-notice / strict-procedures evidence, and exports
versioned screening reports (CLEAR / CONSIDER / INCOMPLETE / WITHDRAWN) with corrections
and withdrawals.  It never makes a hiring decision and never touches occupational health,
IT or payroll records.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, Iterable, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Closed vocabularies
# --------------------------------------------------------------------------------------

SiteCode = Literal["PLNT-01", "WHSE-02", "OFC-03"]
PositionCode = Literal["MAINT-TECH-2", "PROD-ASSOC-1", "CDL-DRIVER-1", "OFFICE-ADMIN-2"]
ScreeningPackageCode = Literal["STANDARD", "SAFETY_SENSITIVE", "DRIVING", "STANDARD_PLUS_DRIVING"]
OrderStatus = Literal["SUBMITTED", "CANCELLED"]
ComponentCode = Literal[
    "SSN_TRACE",
    "COUNTY_CRIMINAL_7YR",
    "STATEWIDE_CRIMINAL_7YR",
    "SEX_OFFENDER_REGISTRY",
    "MVR_WA",
    "EMPLOYMENT_VERIFICATION",
    "EDUCATION_VERIFICATION",
]
SourceType = Literal[
    "IDENTITY_DATABASE",
    "PUBLIC_RECORD",
    "PUBLIC_REGISTRY",
    "DMV",
    "EMPLOYER_CONTACT",
    "REGISTRAR_CONTACT",
]
CheckStatus = Literal["COMPLETED", "UNAVAILABLE", "NO_RESPONSE", "VOIDED"]
RecordType = Literal[
    "ARREST",
    "INDICTMENT",
    "CONVICTION",
    "CIVIL_SUIT",
    "CIVIL_JUDGMENT",
    "TAX_LIEN",
    "JUVENILE_RECORD",
    "SEX_OFFENDER_REGISTRATION",
    "MOTOR_VEHICLE_VIOLATION",
    "EMPLOYMENT_VERIFICATION_DISCREPANCY",
]
IdentityMatch = Literal["MATCH", "MISMATCH", "INSUFFICIENT"]
Reportability = Literal["REPORT", "EXCLUDE"]
FindingStatus = Literal["ACTIVE", "VOIDED"]
SuppressionReason = Literal["MISATTRIBUTED", "EXPUNGED_OR_SEALED", "OBSOLETE", "UNVERIFIABLE"]
SuppressionStatus = Literal["SUPPRESSED", "CLEARED"]
NoticeBasis = Literal["CONSUMER_NOTICE", "STRICT_PROCEDURES"]
NoticeStatus = Literal["ACTIVE", "VOIDED"]
IntendedStatus = Literal["FINAL", "CORRECTED", "WITHDRAWN"]
ReportResult = Literal["CLEAR", "CONSIDER", "INCOMPLETE", "WITHDRAWN"]
ReportStatus = Literal["FINAL", "CORRECTED", "WITHDRAWN"]
AdjudicationFlag = Literal[
    "IDENTITY_MISMATCH",
    "CRIMINAL_RECORD",
    "MOTOR_VEHICLE_RECORD",
    "SEX_OFFENDER_REGISTRY",
    "OTHER",
]

ADJUDICATION_FLAG_ORDER: List[str] = [
    "IDENTITY_MISMATCH",
    "CRIMINAL_RECORD",
    "MOTOR_VEHICLE_RECORD",
    "SEX_OFFENDER_REGISTRY",
    "OTHER",
]

SOURCE_TYPE_BY_COMPONENT: Dict[str, str] = {
    "SSN_TRACE": "IDENTITY_DATABASE",
    "COUNTY_CRIMINAL_7YR": "PUBLIC_RECORD",
    "STATEWIDE_CRIMINAL_7YR": "PUBLIC_RECORD",
    "SEX_OFFENDER_REGISTRY": "PUBLIC_REGISTRY",
    "MVR_WA": "DMV",
    "EMPLOYMENT_VERIFICATION": "EMPLOYER_CONTACT",
    "EDUCATION_VERIFICATION": "REGISTRAR_CONTACT",
}

ORDER_WIRE_KEYS: List[str] = [
    "screening_order_id",
    "version",
    "supersedes_version",
    "employer_id",
    "candidate_id",
    "requisition_id",
    "position_code",
    "site_code",
    "screening_package",
    "candidate_legal_name",
    "candidate_email",
    "disclosure_authorized",
    "offer_accepted_on",
    "requested_at",
    "status",
]

REPORT_WIRE_KEYS: List[str] = [
    "screening_report_id",
    "screening_order_id",
    "version",
    "supersedes_version",
    "employer_id",
    "candidate_id",
    "completed_at",
    "report_date",
    "result",
    "adjudication_flags",
    "summary_note",
    "status",
]

EMPLOYER_ID = "JW-0142"


# --------------------------------------------------------------------------------------
# Refusals and small parsing helpers
# --------------------------------------------------------------------------------------

class Refusal(Exception):
    """A controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        self.code = code
        self.message = message
        self.field = field
        super().__init__(message)

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _req_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise Refusal(
            "INVALID_REQUEST",
            f"'{field}' must be a string; received JSON {type(value).__name__}.",
            field,
        )
    if value == "":
        raise Refusal("INVALID_REQUEST", f"'{field}' must be a non-empty string.", field)
    return value


def _req_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise Refusal(
            "INVALID_REQUEST",
            f"'{field}' must be an integer; received JSON {type(value).__name__}.",
            field,
        )
    return value


def _req_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise Refusal(
            "INVALID_REQUEST",
            f"'{field}' must be a boolean; received JSON {type(value).__name__}.",
            field,
        )
    return value


def _opt_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise Refusal(
            "INVALID_REQUEST",
            f"'{field}' must be a string or null; received JSON {type(value).__name__}.",
            field,
        )
    return value


def _req_str_list(value, field: str) -> List[str]:
    if not isinstance(value, list):
        raise Refusal(
            "INVALID_REQUEST",
            f"'{field}' must be an array of strings; received JSON {type(value).__name__}.",
            field,
        )
    out: List[str] = []
    for item in value:
        if not isinstance(item, str):
            raise Refusal(
                "INVALID_REQUEST",
                f"'{field}' must contain only strings; found JSON {type(item).__name__}.",
                field,
            )
        out.append(item)
    return out


def _parse_date(value: str, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise Refusal(
            "INVALID_REQUEST",
            f"'{field}' must be a calendar date in YYYY-MM-DD form; received {value!r}.",
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise Refusal("INVALID_REQUEST", f"'{field}' is not a valid calendar date: {value!r}.", field)


def _parse_instant(value: str, field: str) -> datetime:
    if not isinstance(value, str):
        raise Refusal(
            "INVALID_REQUEST",
            f"'{field}' must be a timezone-aware ISO 8601 instant string; received JSON {type(value).__name__}.",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise Refusal(
            "INVALID_REQUEST",
            f"'{field}' must be a timezone-aware ISO 8601 instant; received {value!r}.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise Refusal(
            "INVALID_REQUEST",
            f"'{field}' must include a timezone offset; received {value!r}.",
            field,
        )
    return parsed


def _pacific_offset_hours(instant_utc: datetime) -> int:
    """US Pacific offset (hours) for a UTC instant: -7 during DST, else -8."""
    year = instant_utc.year
    march = date(year, 3, 8)
    march += timedelta(days=(6 - march.weekday()) % 7)  # first Sunday on/after Mar 8
    nov = date(year, 11, 1)
    nov += timedelta(days=(6 - nov.weekday()) % 7)  # first Sunday on/after Nov 1
    dst_start = datetime(march.year, march.month, march.day, 10, 0, tzinfo=timezone.utc)
    dst_end = datetime(nov.year, nov.month, nov.day, 9, 0, tzinfo=timezone.utc)
    return -7 if dst_start <= instant_utc < dst_end else -8


def _local_date(instant: datetime) -> date:
    utc = instant.astimezone(timezone.utc)
    return (utc + timedelta(hours=_pacific_offset_hours(utc))).date()


def _minus_years(value: date, years: int) -> date:
    try:
        return value.replace(year=value.year - years)
    except ValueError:  # 29 February
        return value.replace(year=value.year - years, day=28)


def _older_than(value: date, reference: date, years: int) -> bool:
    return value < _minus_years(reference, years)


def _age_on(dob: date, reference: date) -> int:
    return reference.year - dob.year - ((reference.month, reference.day) < (dob.month, dob.day))


def _alloc_id(prefix: str, existing: Iterable[str], year: int) -> str:
    pattern = re.compile(rf"^{re.escape(prefix)}-\d{{4}}-(\d+)$")
    taken = set(existing)
    highest = 0
    for candidate in taken:
        match = pattern.match(candidate)
        if match:
            highest = max(highest, int(match.group(1)))
    highest += 1
    while f"{prefix}-{year}-{highest:04d}" in taken:
        highest += 1
    return f"{prefix}-{year}-{highest:04d}"


# --------------------------------------------------------------------------------------
# Reference catalog models
# --------------------------------------------------------------------------------------

class EmployerReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    employer_id: str = Field(default=EMPLOYER_ID, description="Employer identifier on the wire.")
    legal_name: str = Field(default="Juniper Works LLC", description="Employer legal name.")
    location: str = Field(
        default="Walla Walla, Walla Walla County, Washington, United States",
        description="Employer location used for permissible purpose and consumer notice.",
    )
    permissible_purpose: str = Field(default="EMPLOYMENT", description="Permissible purpose on file.")
    user_certification_on_file: bool = Field(
        default=True, description="Whether the employer's FCRA user certification is on file."
    )
    user_notice_delivered_at: str = Field(
        default="2026-07-15T17:00:00+00:00",
        description="Instant the notice of user responsibilities was delivered to the employer.",
    )


class SiteReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    site_code: SiteCode = Field(description="Shared site code.")
    name: str = Field(description="Site name.")
    city: str = Field(description="Site city.")
    state: str = Field(description="Site state code.")


class PositionReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    position_code: PositionCode = Field(description="Shared position code.")
    title: str = Field(description="Position title.")


class PackageReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    screening_package: ScreeningPackageCode = Field(description="Screening package code.")
    description: str = Field(description="Package description.")
    component_codes: List[ComponentCode] = Field(
        default_factory=list, description="Ordered component codes that make up the package."
    )


class ComponentReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    component_code: ComponentCode = Field(description="Component code.")
    label: str = Field(description="Human readable component label.")
    source_type: SourceType = Field(description="Source type searched for this component.")
    adjudication_flag: AdjudicationFlag = Field(
        description="Adjudication flag raised when this component yields a reportable finding."
    )
    is_public_record: bool = Field(
        description="True when the component is a public-record source for the furnishing gate."
    )


class RecordTypePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_type: RecordType = Field(description="Record type.")
    policy: str = Field(description="Local lookback and reportability policy text.")


class ModelNotice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notice_key: str = Field(description="Notice key.")
    title: str = Field(description="Notice title.")
    cfr_citation: str = Field(description="Cite for the model notice.")


class ReferenceCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    employer: EmployerReference = Field(default_factory=EmployerReference, description="Employer certification row.")
    sites: List[SiteReference] = Field(default_factory=list, description="Shared site rows.")
    positions: List[PositionReference] = Field(default_factory=list, description="Shared position rows.")
    packages: List[PackageReference] = Field(default_factory=list, description="Package-to-component rows.")
    components: List[ComponentReference] = Field(default_factory=list, description="Component metadata rows.")
    record_type_policies: List[RecordTypePolicy] = Field(
        default_factory=list, description="Record-type lookback policy rows."
    )
    model_notices: List[ModelNotice] = Field(default_factory=list, description="CFPB model notice references.")

    @classmethod
    def build(cls) -> "ReferenceCatalog":
        return cls(
            employer=EmployerReference(),
            sites=[
                SiteReference(site_code="PLNT-01", name="Walla Walla Plant", city="Walla Walla", state="WA"),
                SiteReference(site_code="WHSE-02", name="Eastgate Warehouse", city="Walla Walla", state="WA"),
                SiteReference(site_code="OFC-03", name="Administrative Office", city="Walla Walla", state="WA"),
            ],
            positions=[
                PositionReference(position_code="MAINT-TECH-2", title="Maintenance Technician II"),
                PositionReference(position_code="PROD-ASSOC-1", title="Production Associate I"),
                PositionReference(position_code="CDL-DRIVER-1", title="Delivery Driver"),
                PositionReference(position_code="OFFICE-ADMIN-2", title="Office Administrator"),
            ],
            packages=[
                PackageReference(
                    screening_package="STANDARD",
                    description="Identity trace, 7-year county criminal and 7-year Washington statewide criminal.",
                    component_codes=[
                        "SSN_TRACE",
                        "COUNTY_CRIMINAL_7YR",
                        "STATEWIDE_CRIMINAL_7YR",
                    ],
                ),
                PackageReference(
                    screening_package="SAFETY_SENSITIVE",
                    description="STANDARD plus sex-offender registry and employment verification.",
                    component_codes=[
                        "SSN_TRACE",
                        "COUNTY_CRIMINAL_7YR",
                        "STATEWIDE_CRIMINAL_7YR",
                        "SEX_OFFENDER_REGISTRY",
                        "EMPLOYMENT_VERIFICATION",
                    ],
                ),
                PackageReference(
                    screening_package="DRIVING",
                    description="Identity trace, Washington DOL driving record (3-year lookback) and 7-year county criminal.",
                    component_codes=[
                        "SSN_TRACE",
                        "MVR_WA",
                        "COUNTY_CRIMINAL_7YR",
                    ],
                ),
                PackageReference(
                    screening_package="STANDARD_PLUS_DRIVING",
                    description="STANDARD plus Washington DOL driving record.",
                    component_codes=[
                        "SSN_TRACE",
                        "COUNTY_CRIMINAL_7YR",
                        "STATEWIDE_CRIMINAL_7YR",
                        "MVR_WA",
                    ],
                ),
            ],
            components=[
                ComponentReference(
                    component_code="SSN_TRACE",
                    label="Identity / SSN trace",
                    source_type="IDENTITY_DATABASE",
                    adjudication_flag="IDENTITY_MISMATCH",
                    is_public_record=False,
                ),
                ComponentReference(
                    component_code="COUNTY_CRIMINAL_7YR",
                    label="7-year county criminal search",
                    source_type="PUBLIC_RECORD",
                    adjudication_flag="CRIMINAL_RECORD",
                    is_public_record=True,
                ),
                ComponentReference(
                    component_code="STATEWIDE_CRIMINAL_7YR",
                    label="7-year Washington statewide criminal search",
                    source_type="PUBLIC_RECORD",
                    adjudication_flag="CRIMINAL_RECORD",
                    is_public_record=True,
                ),
                ComponentReference(
                    component_code="SEX_OFFENDER_REGISTRY",
                    label="Sex offender registry search",
                    source_type="PUBLIC_REGISTRY",
                    adjudication_flag="SEX_OFFENDER_REGISTRY",
                    is_public_record=True,
                ),
                ComponentReference(
                    component_code="MVR_WA",
                    label="Washington DOL driving record",
                    source_type="DMV",
                    adjudication_flag="MOTOR_VEHICLE_RECORD",
                    is_public_record=False,
                ),
                ComponentReference(
                    component_code="EMPLOYMENT_VERIFICATION",
                    label="Employment verification",
                    source_type="EMPLOYER_CONTACT",
                    adjudication_flag="OTHER",
                    is_public_record=False,
                ),
                ComponentReference(
                    component_code="EDUCATION_VERIFICATION",
                    label="Education verification",
                    source_type="REGISTRAR_CONTACT",
                    adjudication_flag="OTHER",
                    is_public_record=False,
                ),
            ],
            record_type_policies=[
                RecordTypePolicy(
                    record_type="ARREST",
                    policy=(
                        "Excluded when the filing date is more than 7 calendar years before the report date "
                        "(15 U.S.C. 1681c(a)(2)), or when the disposition/release/parole anchor is more than "
                        "7 calendar years before the report date (RCW 19.182.040(1)(e))."
                    ),
                ),
                RecordTypePolicy(
                    record_type="INDICTMENT",
                    policy=(
                        "Same anchors as ARREST: filing date and disposition/release/parole, both measured "
                        "with a conservative 7-calendar-year cap."
                    ),
                ),
                RecordTypePolicy(
                    record_type="CONVICTION",
                    policy=(
                        "No federal time limit, but excluded when more than 7 calendar years from disposition, "
                        "release or parole (RCW 19.182.040(1)(e)) and excluded as unverifiable when no "
                        "disposition or release date is recorded. Salary exemptions are not determinable from the wire."
                    ),
                ),
                RecordTypePolicy(
                    record_type="CIVIL_SUIT",
                    policy="Excluded when the filing date is more than 7 calendar years before the report date.",
                ),
                RecordTypePolicy(
                    record_type="CIVIL_JUDGMENT",
                    policy="Excluded when the filing date is more than 7 calendar years before the report date.",
                ),
                RecordTypePolicy(
                    record_type="TAX_LIEN",
                    policy="Excluded when the lien is recorded as PAID and the payment date is more than 7 calendar years before the report date.",
                ),
                RecordTypePolicy(
                    record_type="JUVENILE_RECORD",
                    policy="Excluded when the subject is 21 years of age or older on the report date (RCW 19.182.040(1)(f)).",
                ),
                RecordTypePolicy(
                    record_type="SEX_OFFENDER_REGISTRATION",
                    policy="Registry registration is current public information and carries no time bar.",
                ),
                RecordTypePolicy(
                    record_type="MOTOR_VEHICLE_VIOLATION",
                    policy="Excluded when the violation date is more than 3 calendar years before the report date.",
                ),
                RecordTypePolicy(
                    record_type="EMPLOYMENT_VERIFICATION_DISCREPANCY",
                    policy="No time bar; reportable when the name on the verification contact matches the candidate.",
                ),
            ],
            model_notices=[
                ModelNotice(
                    notice_key="SUMMARY_OF_CONSUMER_RIGHTS",
                    title="Summary of Consumer Rights",
                    cfr_citation="12 C.F.R. §1022 App. K",
                ),
                ModelNotice(
                    notice_key="NOTICE_OF_USER_RESPONSIBILITIES",
                    title="Notice to Users of Consumer Reports: Obligations of Users",
                    cfr_citation="12 C.F.R. §1022 App. N",
                ),
            ],
        )


# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------

class ReceivedScreeningOrderRevision(BaseModel):
    """Immutable verbatim copy of one Juniper Works screening-order wire."""

    model_config = ConfigDict(extra="forbid")

    screening_order_id: str = Field(description="Order business ID from the wire, exact and case-sensitive.")
    version: int = Field(ge=1, description="Positive wire version number.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Null only for version 1; otherwise the immediately prior version."
    )
    employer_id: str = Field(description="Employer identifier on the wire.")
    candidate_id: str = Field(description="Candidate case ID from the wire.")
    requisition_id: str = Field(description="Juniper Works requisition ID from the wire.")
    position_code: PositionCode = Field(description="Shared position code.")
    site_code: SiteCode = Field(description="Shared site code.")
    screening_package: ScreeningPackageCode = Field(description="Ordered screening package.")
    candidate_legal_name: str = Field(description="Candidate legal name from the wire.")
    candidate_email: str = Field(description="Candidate email from the wire.")
    disclosure_authorized: bool = Field(description="True when the order carries the disclosure authorization.")
    offer_accepted_on: str = Field(description="Local calendar date YYYY-MM-DD the contingent offer was accepted.")
    requested_at: str = Field(description="Timezone-aware instant the screening was requested.")
    status: OrderStatus = Field(description="SUBMITTED or CANCELLED.")
    received_at: str = Field(description="Local receipt instant outside the wire.")


class ComponentCheck(BaseModel):
    """Local evidence that one ordered component was searched against a named source."""

    model_config = ConfigDict(extra="forbid")

    component_check_id: str = Field(description="Local check identifier.")
    screening_order_id: str = Field(description="Order business ID this check supports.")
    order_version: int = Field(ge=1, description="Received order version this check was performed for.")
    component_code: ComponentCode = Field(description="Component code searched.")
    source_type: SourceType = Field(description="Source type derived from the component catalog.")
    jurisdiction: str = Field(description="Jurisdiction or source scope searched.")
    searched_at: str = Field(description="Timezone-aware instant the search began.")
    completed_at: str = Field(description="Timezone-aware instant the search completed or was determined unavailable.")
    status: CheckStatus = Field(description="COMPLETED, UNAVAILABLE, NO_RESPONSE or VOIDED.")
    source_reference: str = Field(description="Source receipt, index or contact reference.")
    voided_at: Optional[str] = Field(default=None, description="Null unless void_component_check retired the check.")
    void_reason: Optional[str] = Field(default=None, description="Null unless voided; the retained reason.")


class RecordFinding(BaseModel):
    """One source hit or verification discrepancy attached to a completed component check."""

    model_config = ConfigDict(extra="forbid")

    finding_id: str = Field(description="Local finding identifier.")
    component_check_id: str = Field(description="Completed component check that produced this finding.")
    screening_order_id: str = Field(description="Order business ID this finding supports.")
    order_version: int = Field(ge=1, description="Order version this finding was recorded against.")
    record_type: RecordType = Field(description="Record type of the hit or discrepancy.")
    source_identifier: str = Field(description="Court, agency or source record identifier.")
    court_or_agency: str = Field(description="Court, agency, registry or contact that supplied the record.")
    filing_or_violation_date: str = Field(description="Local calendar date YYYY-MM-DD of filing, entry or violation.")
    disposition: Optional[str] = Field(default=None, description="Nullable source disposition or status text.")
    disposition_date: Optional[str] = Field(default=None, description="Nullable local calendar date of disposition.")
    release_or_parole_date: Optional[str] = Field(
        default=None, description="Nullable local calendar date of release or parole."
    )
    subject_name_on_record: str = Field(description="Name shown on the source record.")
    subject_dob_on_record: Optional[str] = Field(
        default=None, description="Nullable local calendar date of birth shown on the source record."
    )
    identity_match: IdentityMatch = Field(description="Derived MATCH, MISMATCH or INSUFFICIENT.")
    reportability: Reportability = Field(description="Derived at entry: REPORT or EXCLUDE.")
    exclusion_reason: Optional[str] = Field(
        default=None, description="Null when reportable; otherwise the derived exclusion reason."
    )
    status: FindingStatus = Field(description="ACTIVE or VOIDED.")
    voided_at: Optional[str] = Field(default=None, description="Null unless void_record_finding retired the finding.")
    void_reason: Optional[str] = Field(default=None, description="Null unless voided; the retained void reason.")


class SuppressedFinding(BaseModel):
    """Local suppression register entry that blocks silent re-reporting of a voided item."""

    model_config = ConfigDict(extra="forbid")

    suppression_id: str = Field(description="Local suppression identifier.")
    finding_id: str = Field(description="Voided finding that created the suppression.")
    screening_order_id: str = Field(description="Order business ID the suppressed item belongs to.")
    record_type: RecordType = Field(description="Record type copied from the voided finding.")
    source_identifier: str = Field(description="Source identifier copied from the voided finding.")
    subject_name_on_record: str = Field(description="Name copied from the voided finding.")
    subject_dob_on_record: Optional[str] = Field(
        default=None, description="Nullable date of birth copied from the voided finding."
    )
    component_code: ComponentCode = Field(description="Component code that produced the voided finding.")
    suppression_reason: SuppressionReason = Field(description="Why the item was suppressed.")
    suppressed_at: str = Field(description="Timezone-aware instant suppression was recorded.")
    status: SuppressionStatus = Field(description="SUPPRESSED or CLEARED.")
    recertified_at: Optional[str] = Field(default=None, description="Null unless cleared.")
    recertification_component_check_id: Optional[str] = Field(
        default=None, description="Null unless cleared; the fresh completed check relied on."
    )
    recertification_note: Optional[str] = Field(default=None, description="Null unless cleared; the certification note.")


class ConsumerNotice(BaseModel):
    """Local section 1681k evidence: consumer notice delivery or strict-procedures basis."""

    model_config = ConfigDict(extra="forbid")

    notice_id: str = Field(description="Local notice identifier.")
    screening_order_id: str = Field(description="Order business ID the notice supports.")
    order_version: int = Field(ge=1, description="Order version the notice was recorded against.")
    notice_basis: NoticeBasis = Field(description="CONSUMER_NOTICE or STRICT_PROCEDURES.")
    delivered_at: Optional[str] = Field(default=None, description="Null for STRICT_PROCEDURES; else the delivery instant.")
    delivery_method: Optional[str] = Field(default=None, description="Null for STRICT_PROCEDURES; else the method.")
    recipient_email: Optional[str] = Field(default=None, description="Null for STRICT_PROCEDURES; else the order candidate_email.")
    disclosed_user_name_address: Optional[str] = Field(
        default=None, description="Null for STRICT_PROCEDURES; else the person-to-whom-reported name and address."
    )
    items_covered: List[str] = Field(default_factory=list, description="Finding IDs covered by this evidence.")
    created_at: str = Field(description="Timezone-aware instant the local notice evidence was recorded.")
    status: NoticeStatus = Field(description="ACTIVE or VOIDED.")
    voided_at: Optional[str] = Field(default=None, description="Null unless void_consumer_notice retired it.")
    void_reason: Optional[str] = Field(default=None, description="Null unless voided; the retained reason.")


class ScreeningReportDraft(BaseModel):
    """Unsent preview of a prospective report version and its current export blockers."""

    model_config = ConfigDict(extra="forbid")

    draft_id: str = Field(description="Local draft identifier.")
    screening_order_id: str = Field(description="Order business ID the draft would report on.")
    order_version: int = Field(ge=1, description="Current order version used to derive the draft.")
    base_report_id: Optional[str] = Field(default=None, description="Null for a first issue; else the corrected report ID.")
    base_version: Optional[int] = Field(default=None, ge=1, description="Null for a first issue; else the replaced version.")
    intended_status: IntendedStatus = Field(description="FINAL, CORRECTED or WITHDRAWN.")
    result: ReportResult = Field(description="Derived CLEAR, CONSIDER, INCOMPLETE or WITHDRAWN.")
    adjudication_flags: List[AdjudicationFlag] = Field(default_factory=list, description="Derived adjudication flags.")
    summary_note: Optional[str] = Field(default=None, description="Nullable report summary; required for WITHDRAWN.")
    created_at: str = Field(description="Timezone-aware instant the draft was created.")
    refreshed_at: str = Field(description="Timezone-aware instant the draft was last prepared or refreshed.")
    export_blockers: List[str] = Field(default_factory=list, description="Blockers that prevent export.")


class ScreeningReportVersion(BaseModel):
    """Immutable exported screening-report wire version."""

    model_config = ConfigDict(extra="forbid")

    screening_report_id: str = Field(description="Business ID of the report; fixed across its versions.")
    screening_order_id: str = Field(description="Order business ID reported on; fixed for this report ID.")
    version: int = Field(ge=1, description="Positive report version number.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Null only at version 1; otherwise the immediately prior report version."
    )
    employer_id: str = Field(description="Employer identifier; fixed for this report ID.")
    candidate_id: str = Field(description="Candidate case ID; fixed for this report ID.")
    completed_at: str = Field(description="Timezone-aware instant the report analysis completed.")
    report_date: str = Field(description="America/Los_Angeles calendar date of completed_at.")
    result: ReportResult = Field(description="CLEAR, CONSIDER, INCOMPLETE or WITHDRAWN.")
    adjudication_flags: List[AdjudicationFlag] = Field(default_factory=list, description="Zero or more adjudication flags.")
    summary_note: Optional[str] = Field(default=None, description="Nullable report note; non-null for WITHDRAWN.")
    status: ReportStatus = Field(description="FINAL, CORRECTED or WITHDRAWN.")
    exported_at: str = Field(description="Timezone-aware instant the wire version was stored locally.")


def _default_orders() -> Dict[str, ReceivedScreeningOrderRevision]:
    opening = ReceivedScreeningOrderRevision(
        screening_order_id="SCR-2026-0142",
        version=1,
        supersedes_version=None,
        employer_id="JW-0142",
        candidate_id="CAND-2026-0142",
        requisition_id="REQ-2026-0031",
        position_code="MAINT-TECH-2",
        site_code="PLNT-01",
        screening_package="SAFETY_SENSITIVE",
        candidate_legal_name="Jordan Ellis",
        candidate_email="jordan.ellis@example.com",
        disclosure_authorized=True,
        offer_accepted_on="2026-07-28",
        requested_at="2026-07-31T17:25:00+00:00",
        status="SUBMITTED",
        received_at="2026-07-31T17:30:00+00:00",
    )
    return {"SCR-2026-0142#1": opening}


class MainModel(BaseModel):
    """Complete Inland Screening console state."""

    model_config = ConfigDict(extra="forbid")

    current_time: str = Field(
        default="2026-08-03T16:00:00+00:00", description="Runtime-owned current instant in ISO 8601 form."
    )
    screening_orders: Dict[str, ReceivedScreeningOrderRevision] = Field(
        default_factory=_default_orders,
        description="Received screening-order revisions keyed '<screening_order_id>#<version>'.",
    )
    component_checks: Dict[str, ComponentCheck] = Field(
        default_factory=dict, description="Component checks keyed by component_check_id."
    )
    record_findings: Dict[str, RecordFinding] = Field(
        default_factory=dict, description="Record findings keyed by finding_id."
    )
    suppressed_findings: Dict[str, SuppressedFinding] = Field(
        default_factory=dict, description="Suppression register keyed by suppression_id."
    )
    consumer_notices: Dict[str, ConsumerNotice] = Field(
        default_factory=dict, description="Consumer notice evidence keyed by notice_id."
    )
    report_drafts: Dict[str, ScreeningReportDraft] = Field(
        default_factory=dict, description="Unsent report drafts keyed by draft_id."
    )
    screening_reports: Dict[str, ScreeningReportVersion] = Field(
        default_factory=dict,
        description="Exported report versions keyed '<screening_report_id>#<version>'.",
    )
    reference: ReferenceCatalog = Field(
        default_factory=ReferenceCatalog.build, description="Read-only reference catalog."
    )


# --------------------------------------------------------------------------------------
# Authoring policy and invariant hook
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/screening_orders",
        "/component_checks",
        "/record_findings",
        "/suppressed_findings",
        "/consumer_notices",
        "/report_drafts",
        "/screening_reports",
    ],
    "advance": [],
    "protected": [
        "/screening_orders/*/screening_order_id",
        "/screening_orders/*/version",
        "/screening_reports/*/screening_report_id",
        "/screening_reports/*/version",
        "/component_checks/*/component_check_id",
        "/record_findings/*/finding_id",
        "/suppressed_findings/*/suppression_id",
        "/consumer_notices/*/notice_id",
    ],
    "collections": {
        "/component_checks": {"key": "component_check_id"},
        "/record_findings": {"key": "finding_id"},
        "/suppressed_findings": {"key": "suppression_id"},
        "/consumer_notices": {"key": "notice_id"},
        "/report_drafts": {"key": "draft_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring.  Pure; raises ValueError."""

    def rows(state: dict, key: str) -> dict:
        value = state.get(key)
        return value if isinstance(value, dict) else {}

    for key in ("screening_orders", "screening_reports"):
        old = rows(before, key)
        new = rows(after, key)
        for row_key, record in old.items():
            if row_key not in new:
                raise ValueError(
                    f"{key}/{row_key} was removed; committed {key} rows are immutable and must be retained "
                    f"(author a new version of the same business ID instead)."
                )
            if new[row_key] != record:
                changed = sorted(
                    field
                    for field in set(record) | set(new[row_key])
                    if record.get(field) != new[row_key].get(field)
                )
                raise ValueError(
                    f"{key}/{row_key} field(s) {changed} were changed; committed {key} rows are immutable — "
                    f"author a new version naming its predecessor instead."
                )

    orders = rows(after, "screening_orders")
    checks = rows(after, "component_checks")
    for check_id, check in checks.items():
        order_key = f"{check.get('screening_order_id')}#{check.get('order_version')}"
        if order_key not in orders:
            raise ValueError(
                f"component_checks/{check_id} field screening_order_id/order_version references {order_key!r}, "
                f"which is not a received order revision; record that order revision first."
            )
        expected = SOURCE_TYPE_BY_COMPONENT.get(check.get("component_code"))
        if expected is None:
            raise ValueError(
                f"component_checks/{check_id} field component_code {check.get('component_code')!r} is not a "
                f"catalog component; accepted values are {sorted(SOURCE_TYPE_BY_COMPONENT)}."
            )
        if check.get("source_type") != expected:
            raise ValueError(
                f"component_checks/{check_id} field source_type is {check.get('source_type')!r} but component "
                f"{check.get('component_code')} derives {expected!r}."
            )

    findings = rows(after, "record_findings")
    for finding_id, finding in findings.items():
        check = checks.get(finding.get("component_check_id"))
        if check is None:
            raise ValueError(
                f"record_findings/{finding_id} field component_check_id {finding.get('component_check_id')!r} "
                f"does not name a recorded component check."
            )
        if (check.get("screening_order_id"), check.get("order_version")) != (
            finding.get("screening_order_id"),
            finding.get("order_version"),
        ):
            raise ValueError(
                f"record_findings/{finding_id} field screening_order_id/order_version "
                f"({finding.get('screening_order_id')}#{finding.get('order_version')}) must equal its component "
                f"check ({check.get('screening_order_id')}#{check.get('order_version')})."
            )
        reportable = finding.get("reportability") == "REPORT"
        if reportable and finding.get("identity_match") != "MATCH":
            raise ValueError(
                f"record_findings/{finding_id} field reportability is 'REPORT' but identity_match is "
                f"{finding.get('identity_match')!r}; only MATCH findings are reportable."
            )
        if reportable and finding.get("exclusion_reason") is not None:
            raise ValueError(
                f"record_findings/{finding_id} field exclusion_reason must be null when reportability is 'REPORT'."
            )
        if not reportable and not finding.get("exclusion_reason"):
            raise ValueError(
                f"record_findings/{finding_id} field exclusion_reason must name the reason when reportability "
                f"is 'EXCLUDE'."
            )

    suppressions = rows(after, "suppressed_findings")
    for suppression_id, suppression in suppressions.items():
        finding = findings.get(suppression.get("finding_id"))
        if finding is None:
            raise ValueError(
                f"suppressed_findings/{suppression_id} field finding_id {suppression.get('finding_id')!r} does "
                f"not name a recorded finding."
            )
        if finding.get("status") != "VOIDED":
            raise ValueError(
                f"suppressed_findings/{suppression_id} field finding_id {suppression.get('finding_id')} is "
                f"{finding.get('status')!r}; only VOIDED findings may be suppressed."
            )
        for field in (
            "screening_order_id",
            "record_type",
            "source_identifier",
            "subject_name_on_record",
            "subject_dob_on_record",
        ):
            if suppression.get(field) != finding.get(field):
                raise ValueError(
                    f"suppressed_findings/{suppression_id} field {field} is {suppression.get(field)!r} but the "
                    f"voided finding carries {finding.get(field)!r}; suppression rows copy the finding verbatim."
                )

    notices = rows(after, "consumer_notices")
    for notice_id, notice in notices.items():
        covered = notice.get("items_covered") or []
        if not covered:
            raise ValueError(
                f"consumer_notices/{notice_id} field items_covered must name at least one finding ID; "
                f"received an empty list."
            )
        for finding_id in covered:
            finding = findings.get(finding_id)
            if finding is None:
                raise ValueError(
                    f"consumer_notices/{notice_id} field items_covered names {finding_id!r}, which is not a "
                    f"recorded finding."
                )
            if finding.get("screening_order_id") != notice.get("screening_order_id"):
                raise ValueError(
                    f"consumer_notices/{notice_id} field items_covered names finding {finding_id} of order "
                    f"{finding.get('screening_order_id')!r}; the notice covers order "
                    f"{notice.get('screening_order_id')!r}."
                )

    reports = rows(after, "screening_reports")
    by_report: Dict[str, List[dict]] = {}
    for row_key, record in reports.items():
        report_id = record.get("screening_report_id")
        version = record.get("version")
        expected_key = f"{report_id}#{version}"
        if row_key != expected_key:
            raise ValueError(
                f"screening_reports/{row_key} must be keyed '<screening_report_id>#<version>'; its fields give "
                f"{expected_key!r}."
            )
        by_report.setdefault(report_id, []).append(record)

    for report_id, versions in by_report.items():
        versions.sort(key=lambda row: row.get("version") or 0)
        numbers = [row.get("version") for row in versions]
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(
                f"screening_reports/{report_id} field version must run contiguously from 1; found {numbers}."
            )
        first = versions[0]
        if first.get("supersedes_version") is not None:
            raise ValueError(
                f"screening_reports/{report_id}#1 field supersedes_version must be null; found "
                f"{first.get('supersedes_version')!r}."
            )
        identity = (
            first.get("screening_order_id"),
            first.get("employer_id"),
            first.get("candidate_id"),
        )
        for record in versions[1:]:
            if record.get("supersedes_version") != record.get("version") - 1:
                raise ValueError(
                    f"screening_reports/{report_id}#{record.get('version')} field supersedes_version must be "
                    f"{record.get('version') - 1}; found {record.get('supersedes_version')!r}."
                )
            current_identity = (
                record.get("screening_order_id"),
                record.get("employer_id"),
                record.get("candidate_id"),
            )
            if current_identity != identity:
                raise ValueError(
                    f"screening_reports/{report_id}#{record.get('version')} changes screening_order_id/"
                    f"employer_id/candidate_id; they are fixed for a report ID at {identity}."
                )
        for record in versions[:-1]:
            if record.get("status") == "WITHDRAWN":
                raise ValueError(
                    f"screening_reports/{report_id} has version {record.get('version') + 1} after WITHDRAWN "
                    f"version {record.get('version')}; a WITHDRAWN report ID is terminal — issue a new "
                    f"screening_report_id at version 1 instead."
                )
        for record in versions:
            result = record.get("result")
            flags = record.get("adjudication_flags") or []
            status = record.get("status")
            label = f"screening_reports/{report_id}#{record.get('version')}"
            if result == "CLEAR" and flags:
                raise ValueError(f"{label} field adjudication_flags must be empty when result is 'CLEAR'.")
            if result == "CONSIDER" and not flags:
                raise ValueError(f"{label} field adjudication_flags must be non-empty when result is 'CONSIDER'.")
            if status == "WITHDRAWN":
                if result != "WITHDRAWN":
                    raise ValueError(f"{label} field result must be 'WITHDRAWN' when status is 'WITHDRAWN'.")
                if not record.get("summary_note"):
                    raise ValueError(f"{label} field summary_note must state the reason when status is 'WITHDRAWN'.")
            elif result == "WITHDRAWN":
                raise ValueError(
                    f"{label} field result is 'WITHDRAWN' but status is {status!r}; WITHDRAWN result pairs only "
                    f"with WITHDRAWN status."
                )
            if status == "FINAL" and record.get("version") != 1:
                raise ValueError(f"{label} field status 'FINAL' is only valid on version 1.")

    for draft_id, draft in rows(after, "report_drafts").items():
        base_report_id = draft.get("base_report_id")
        if base_report_id is not None:
            base_key = f"{base_report_id}#{draft.get('base_version')}"
            if base_key not in reports:
                raise ValueError(
                    f"report_drafts/{draft_id} field base_report_id/base_version references {base_key!r}, "
                    f"which is not an exported report version."
                )


def advance(state: dict, new_time: str) -> dict:
    """Runtime time-advance hook: only the clock moves; this console persists no time-driven effect."""
    _parse_instant(new_time, "new_time")
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


# --------------------------------------------------------------------------------------
# The console
# --------------------------------------------------------------------------------------

class InlandScreening:
    """Screening-operations console for Inland Screening serving Juniper Works LLC (JW-0142)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- helpers

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _today(self) -> date:
        return _local_date(self._now())

    def _year(self) -> int:
        return self._today().year

    def _package_components(self, package: str) -> List[str]:
        for row in self.config.reference.packages:
            if row.screening_package == package:
                return list(row.component_codes)
        raise Refusal(
            "INVALID_REQUEST",
            f"screening package {package!r} is not in the reference catalog; accepted values are "
            f"{[row.screening_package for row in self.config.reference.packages]}.",
            "screening_package",
        )

    def _component_row(self, code: str):
        for row in self.config.reference.components:
            if row.component_code == code:
                return row
        raise Refusal(
            "INVALID_REQUEST",
            f"component {code!r} is not in the reference catalog; accepted values are "
            f"{[row.component_code for row in self.config.reference.components]}.",
            "component_code",
        )

    def _known_sites(self) -> List[str]:
        return [row.site_code for row in self.config.reference.sites]

    def _known_positions(self) -> List[str]:
        return [row.position_code for row in self.config.reference.positions]

    def _order_revisions(self, order_id: str) -> List[ReceivedScreeningOrderRevision]:
        rows = [row for row in self.config.screening_orders.values() if row.screening_order_id == order_id]
        rows.sort(key=lambda row: row.version)
        return rows

    def _current_order(self, order_id: str) -> Optional[ReceivedScreeningOrderRevision]:
        rows = self._order_revisions(order_id)
        return rows[-1] if rows else None

    def _work_state(self, order_id: str) -> str:
        rows = self._order_revisions(order_id)
        if not rows:
            return "UNKNOWN"
        if any(row.status == "CANCELLED" for row in rows):
            return "CANCELLED"
        current = rows[-1]
        if current.status == "SUBMITTED" and current.disclosure_authorized:
            return "OPEN"
        return "UNAUTHORIZED"

    def _require_order(self, order_id: str) -> List[ReceivedScreeningOrderRevision]:
        rows = self._order_revisions(order_id)
        if not rows:
            raise Refusal(
                "UNKNOWN_ORDER",
                f"screening_order_id {order_id!r} has no received version in this console; import the order "
                f"wire before working it.",
                "screening_order_id",
            )
        return rows

    def _order_wire(self, order: ReceivedScreeningOrderRevision) -> dict:
        dumped = order.model_dump()
        return {key: dumped[key] for key in ORDER_WIRE_KEYS}

    def _order_item(self, order: ReceivedScreeningOrderRevision) -> dict:
        rows = self._order_revisions(order.screening_order_id)
        item = self._order_wire(order)
        item["received_at"] = order.received_at
        item["is_current"] = order.version == rows[-1].version
        item["work_state"] = self._work_state(order.screening_order_id)
        return item

    def _current_report(self, report_id: str) -> Optional[ScreeningReportVersion]:
        rows = [
            row for row in self.config.screening_reports.values() if row.screening_report_id == report_id
        ]
        if not rows:
            return None
        rows.sort(key=lambda row: row.version)
        return rows[-1]

    def _report_version(self, report_id: str, version: int) -> Optional[ScreeningReportVersion]:
        return self.config.screening_reports.get(f"{report_id}#{version}")

    def _report_wire(self, report: ScreeningReportVersion) -> dict:
        dumped = report.model_dump()
        return {key: dumped[key] for key in REPORT_WIRE_KEYS}

    def _order_has_live_report(self, order_id: str) -> bool:
        for row in self.config.screening_reports.values():
            if row.screening_order_id != order_id:
                continue
            current = self._current_report(row.screening_report_id)
            if current is not None and current.status != "WITHDRAWN":
                return True
        return False

    @staticmethod
    def _exclusion_reason(
        kind: str,
        identity: str,
        filing_date: date,
        disposition: Optional[str],
        disposition_day: Optional[date],
        release_day: Optional[date],
        record_dob: Optional[date],
        today: date,
    ) -> Optional[str]:
        """Reportability of a finding at `today`: None when reportable, else the exclusion reason.

        One helper used both when the finding is recorded and every time a draft or export is derived, so a
        record that crosses a federal 7-year, Washington 7-year or 3-year MVR bar is never furnished later.
        """
        if identity != "MATCH":
            return "IDENTITY_NOT_ESTABLISHED"
        if kind in ("ARREST", "INDICTMENT"):
            anchors = [day for day in (disposition_day, release_day) if day is not None]
            anchor = max(anchors) if anchors else filing_date
            if _older_than(filing_date, today, 7):
                return "OUTSIDE_7_YEAR_LOOKBACK_FILING_DATE"
            if _older_than(anchor, today, 7):
                return "OUTSIDE_7_YEAR_LOOKBACK_DISPOSITION_OR_RELEASE"
            return None
        if kind == "CONVICTION":
            anchors = [day for day in (disposition_day, release_day) if day is not None]
            if not anchors:
                return "UNVERIFIABLE_NO_DISPOSITION_OR_RELEASE_DATE"
            if _older_than(max(anchors), today, 7):
                return "OUTSIDE_7_YEAR_LOOKBACK_DISPOSITION_OR_RELEASE"
            return None
        if kind in ("CIVIL_SUIT", "CIVIL_JUDGMENT"):
            if _older_than(filing_date, today, 7):
                return "OUTSIDE_7_YEAR_LOOKBACK_FILING_DATE"
            return None
        if kind == "TAX_LIEN":
            if disposition is not None and disposition.strip().upper() == "PAID":
                if disposition_day is None:
                    return "PAID_TAX_LIEN_WITHOUT_PAYMENT_DATE"
                if _older_than(disposition_day, today, 7):
                    return "OUTSIDE_7_YEAR_LOOKBACK_PAYMENT_DATE"
            return None
        if kind == "JUVENILE_RECORD":
            if record_dob is not None and _age_on(record_dob, today) >= 21:
                return "JUVENILE_SUBJECT_21_OR_OLDER"
            return None
        if kind == "MOTOR_VEHICLE_VIOLATION":
            if _older_than(filing_date, today, 3):
                return "OUTSIDE_3_YEAR_LOOKBACK"
            return None
        return None

    def _derive_state(self, order: ReceivedScreeningOrderRevision):
        """Return (result, flags, blockers) derived from the current evidence for an order version."""
        components = self._package_components(order.screening_package)
        live_checks = [
            check
            for check in self.config.component_checks.values()
            if check.screening_order_id == order.screening_order_id
            and check.order_version == order.version
            and check.status != "VOIDED"
        ]
        by_component: Dict[str, ComponentCheck] = {check.component_code: check for check in live_checks}
        incomplete = False
        blockers: List[str] = []
        for code in components:
            check = by_component.get(code)
            if check is None:
                blockers.append(f"MISSING_COMPONENT_CHECK:{code}")
                incomplete = True
            elif check.status in ("UNAVAILABLE", "NO_RESPONSE"):
                incomplete = True

        checks_by_id = {check.component_check_id: check for check in live_checks}
        active = [
            finding
            for finding in self.config.record_findings.values()
            if finding.screening_order_id == order.screening_order_id
            and finding.order_version == order.version
            and finding.status == "ACTIVE"
            and finding.component_check_id in checks_by_id
            and checks_by_id[finding.component_check_id].status == "COMPLETED"
        ]
        active.sort(key=lambda finding: finding.finding_id)

        flag_set = set()
        if any(finding.identity_match in ("MISMATCH", "INSUFFICIENT") for finding in active):
            flag_set.add("IDENTITY_MISMATCH")

        # Reportability is re-derived at the current report date; the entry-time verdict stored on the
        # finding is kept for audit only and never furnishes an item that has crossed a lookback bar.
        today = self._today()
        public_reportable: List[RecordFinding] = []
        for finding in active:
            exclusion = self._exclusion_reason(
                finding.record_type,
                finding.identity_match,
                _parse_date(finding.filing_or_violation_date, "filing_or_violation_date"),
                finding.disposition,
                None
                if finding.disposition_date is None
                else _parse_date(finding.disposition_date, "disposition_date"),
                None
                if finding.release_or_parole_date is None
                else _parse_date(finding.release_or_parole_date, "release_or_parole_date"),
                None
                if finding.subject_dob_on_record is None
                else _parse_date(finding.subject_dob_on_record, "subject_dob_on_record"),
                today,
            )
            if exclusion is not None:
                continue
            check = checks_by_id[finding.component_check_id]
            row = self._component_row(check.component_code)
            flag_set.add(row.adjudication_flag)
            if row.is_public_record:
                public_reportable.append(finding)

        flags = [flag for flag in ADJUDICATION_FLAG_ORDER if flag in flag_set]

        if public_reportable:
            covered = set()
            for notice in self.config.consumer_notices.values():
                if (
                    notice.screening_order_id == order.screening_order_id
                    and notice.order_version == order.version
                    and notice.status == "ACTIVE"
                ):
                    covered.update(notice.items_covered)
            for finding in public_reportable:
                if finding.finding_id not in covered:
                    blockers.append(f"MISSING_SECTION_1681K_COVERAGE:{finding.finding_id}")

        if incomplete:
            result = "INCOMPLETE"
        elif flags:
            result = "CONSIDER"
        else:
            result = "CLEAR"
        return result, flags, blockers

    # ---------------------------------------------------------------- tools

    @tool
    def import_screening_order(
        self,
        screening_order_id: str,
        version: int,
        supersedes_version: Optional[int],
        employer_id: str,
        candidate_id: str,
        requisition_id: str,
        position_code: Literal["MAINT-TECH-2", "PROD-ASSOC-1", "CDL-DRIVER-1", "OFFICE-ADMIN-2"],
        site_code: Literal["PLNT-01", "WHSE-02", "OFC-03"],
        screening_package: Literal["STANDARD", "SAFETY_SENSITIVE", "DRIVING", "STANDARD_PLUS_DRIVING"],
        candidate_legal_name: str,
        candidate_email: str,
        disclosure_authorized: bool,
        offer_accepted_on: Annotated[str, Field(json_schema_extra={"format": "date"})],
        requested_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["SUBMITTED", "CANCELLED"],
    ) -> dict:
        """Receive one version of a Juniper Works screening-order wire and store it verbatim.

        The wire is accepted only when the employer is JW-0142, the site and position are shared reference
        codes, `version` is a positive integer whose `supersedes_version` is null at version 1 and otherwise
        names the immediately prior received version of the same order, a CANCELLED version is a later version,
        `requested_at` is not after the console clock and `offer_accepted_on` is not after the local date of
        `requested_at`. A repeated or conflicting version of an existing order revision is refused with no write.
        Storing a CANCELLED version permanently closes that order ID; a later SUBMITTED version is stored but
        does not reopen it.

        Args:
            screening_order_id: Exact order business ID from the wire.
            version: Positive version number; the first version is 1.
            supersedes_version: Null for version 1; otherwise the immediately prior version of the same order.
            employer_id: Employer identifier; this console accepts JW-0142.
            candidate_id: Candidate case ID from the wire.
            requisition_id: Juniper Works requisition ID from the wire.
            position_code: MAINT-TECH-2, PROD-ASSOC-1, CDL-DRIVER-1 or OFFICE-ADMIN-2.
            site_code: PLNT-01, WHSE-02 or OFC-03.
            screening_package: STANDARD, SAFETY_SENSITIVE, DRIVING or STANDARD_PLUS_DRIVING.
            candidate_legal_name: Candidate legal name used for exact-name identity matching.
            candidate_email: Candidate email used to validate consumer-notice recipients.
            disclosure_authorized: True when the candidate disclosure authorization is present.
            offer_accepted_on: Calendar date YYYY-MM-DD the contingent offer was accepted.
            requested_at: Timezone-aware ISO 8601 instant the screening was requested.
            status: SUBMITTED or CANCELLED.

        Returns:
            The stored order with its fifteen wire keys, local `received_at`, `is_current` and `work_state`
            (OPEN, UNAUTHORIZED or CANCELLED). An error envelope is returned on refusal with no state change.
        """
        try:
            order_id = _req_str(screening_order_id, "screening_order_id")
            wire_version = _req_int(version, "version")
            if wire_version < 1:
                raise Refusal("INVALID_REQUEST", "'version' must be a positive integer (>= 1).", "version")
            supersedes = supersedes_version
            if supersedes is not None:
                if isinstance(supersedes, bool) or not isinstance(supersedes, int):
                    raise Refusal(
                        "INVALID_REQUEST",
                        "'supersedes_version' must be an integer or null.",
                        "supersedes_version",
                    )
                if supersedes < 1:
                    raise Refusal(
                        "INVALID_REQUEST", "'supersedes_version' must be a positive integer or null.", "supersedes_version"
                    )
            employer = _req_str(employer_id, "employer_id")
            candidate = _req_str(candidate_id, "candidate_id")
            requisition = _req_str(requisition_id, "requisition_id")
            position = _req_str(position_code, "position_code")
            site = _req_str(site_code, "site_code")
            package = _req_str(screening_package, "screening_package")
            legal_name = _req_str(candidate_legal_name, "candidate_legal_name")
            email = _req_str(candidate_email, "candidate_email")
            authorized = _req_bool(disclosure_authorized, "disclosure_authorized")
            accepted_on = _req_str(offer_accepted_on, "offer_accepted_on")
            requested = _req_str(requested_at, "requested_at")
            wire_status = _req_str(status, "status")

            if employer != EMPLOYER_ID:
                raise Refusal(
                    "INVALID_REQUEST",
                    f"'employer_id' must be {EMPLOYER_ID}; received {employer!r}.",
                    "employer_id",
                )
            if site not in self._known_sites():
                raise Refusal(
                    "INVALID_REQUEST",
                    f"'site_code' must be one of {self._known_sites()}; received {site!r}.",
                    "site_code",
                )
            if position not in self._known_positions():
                raise Refusal(
                    "INVALID_REQUEST",
                    f"'position_code' must be one of {self._known_positions()}; received {position!r}.",
                    "position_code",
                )
            if package not in [row.screening_package for row in self.config.reference.packages]:
                raise Refusal(
                    "INVALID_REQUEST",
                    f"'screening_package' must be one of "
                    f"{[row.screening_package for row in self.config.reference.packages]}; received {package!r}.",
                    "screening_package",
                )
            if wire_status not in ("SUBMITTED", "CANCELLED"):
                raise Refusal(
                    "INVALID_REQUEST",
                    f"'status' must be SUBMITTED or CANCELLED; received {wire_status!r}.",
                    "status",
                )
            if wire_status == "CANCELLED" and wire_version == 1:
                raise Refusal(
                    "INVALID_REQUEST",
                    "a CANCELLED order must be a later version of an existing order; version 1 must be SUBMITTED.",
                    "status",
                )
            if wire_version == 1:
                if supersedes is not None:
                    raise Refusal(
                        "INVALID_REQUEST",
                        "'supersedes_version' must be null for version 1.",
                        "supersedes_version",
                    )
            else:
                if supersedes != wire_version - 1:
                    raise Refusal(
                        "INVALID_REQUEST",
                        f"'supersedes_version' must be {wire_version - 1} for version {wire_version}; "
                        f"received {supersedes!r}.",
                        "supersedes_version",
                    )
                if f"{order_id}#{supersedes}" not in self.config.screening_orders:
                    raise Refusal(
                        "PREDECESSOR_NOT_RECEIVED",
                        f"version {wire_version} supersedes version {supersedes} of {order_id}, which has not "
                        f"been received; import the predecessor version first.",
                        "supersedes_version",
                    )

            row_key = f"{order_id}#{wire_version}"
            if row_key in self.config.screening_orders:
                raise Refusal(
                    "DUPLICATE_VERSION",
                    f"{order_id} version {wire_version} is already stored; a received order version is immutable "
                    f"and cannot be re-imported or edited.",
                    "version",
                )

            accepted_date = _parse_date(accepted_on, "offer_accepted_on")
            requested_instant = _parse_instant(requested, "requested_at")
            now = self._now()
            if requested_instant > now:
                raise Refusal(
                    "INVALID_REQUEST",
                    f"'requested_at' {requested!r} is after the console clock {self.config.current_time}; a future "
                    f"request cannot be received.",
                    "requested_at",
                )
            if accepted_date > _local_date(requested_instant):
                raise Refusal(
                    "INVALID_REQUEST",
                    f"'offer_accepted_on' {accepted_on} is after the local date of requested_at "
                    f"({_local_date(requested_instant).isoformat()}).",
                    "offer_accepted_on",
                )

            record = ReceivedScreeningOrderRevision(
                screening_order_id=order_id,
                version=wire_version,
                supersedes_version=supersedes,
                employer_id=employer,
                candidate_id=candidate,
                requisition_id=requisition,
                position_code=position,
                site_code=site,
                screening_package=package,
                candidate_legal_name=legal_name,
                candidate_email=email,
                disclosure_authorized=authorized,
                offer_accepted_on=accepted_on,
                requested_at=requested,
                status=wire_status,
                received_at=self.config.current_time,
            )
            self.config.screening_orders[row_key] = record
            return {
                "order": self._order_wire(record),
                "received_at": record.received_at,
                "is_current": True,
                "work_state": self._work_state(order_id),
            }
        except Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # noqa: BLE001 - controlled refusal, no state was written
            return {"error": {"code": "INVALID_REQUEST", "message": str(exc), "field": None}}

    @tool
    def list_screening_orders(
        self,
        screening_order_id: Optional[str] = None,
        candidate_id: Optional[str] = None,
        employer_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "CANCELLED"]] = None,
        current_only: bool = False,
        received_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        received_to: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Find received screening-order versions by business ID, candidate, status or receipt window.

        Read-only. Every returned item carries the fifteen wire keys verbatim plus local `received_at`,
        `is_current` and `work_state`. Results are ordered by `received_at` descending, then by
        `screening_order_id` and `version` ascending.

        Args:
            screening_order_id: Exact order business ID to filter.
            candidate_id: Candidate case ID to filter.
            employer_id: Employer ID to filter; normally JW-0142.
            status: SUBMITTED or CANCELLED wire status to filter.
            current_only: When true, keep only the highest received version per screening_order_id.
            received_from: Inclusive lower bound on local received_at (ISO 8601 instant).
            received_to: Inclusive upper bound on local received_at (ISO 8601 instant).
            limit: Page size, 1-200; defaults to 50.
            offset: Zero-based result offset; defaults to 0.

        Returns:
            `items` (each order item described above) plus `total`, `limit` and `offset`; an error envelope is
            returned for invalid pagination or an inverted received window.
        """
        try:
            page_size = 50 if limit is None else _req_int(limit, "limit")
            if page_size < 1 or page_size > 200:
                raise Refusal("INVALID_REQUEST", "'limit' must be between 1 and 200.", "limit")
            start = 0 if offset is None else _req_int(offset, "offset")
            if start < 0:
                raise Refusal("INVALID_REQUEST", "'offset' must be zero or greater.", "offset")
            keep_current = False if current_only is None else _req_bool(current_only, "current_only")
            order_filter = None if screening_order_id is None else _req_str(screening_order_id, "screening_order_id")
            candidate_filter = None if candidate_id is None else _req_str(candidate_id, "candidate_id")
            employer_filter = None if employer_id is None else _req_str(employer_id, "employer_id")
            status_filter = None if status is None else _req_str(status, "status")
            if status_filter is not None and status_filter not in ("SUBMITTED", "CANCELLED"):
                raise Refusal("INVALID_REQUEST", "'status' must be SUBMITTED or CANCELLED.", "status")
            lower = None
            upper = None
            if received_from is not None:
                lower = _parse_instant(_req_str(received_from, "received_from"), "received_from")
            if received_to is not None:
                upper = _parse_instant(_req_str(received_to, "received_to"), "received_to")
            if lower is not None and upper is not None and lower > upper:
                raise Refusal(
                    "INVALID_REQUEST", "'received_from' must not be after 'received_to'.", "received_from"
                )

            rows = list(self.config.screening_orders.values())
            if keep_current:
                current_versions: Dict[str, int] = {}
                for row in rows:
                    current_versions[row.screening_order_id] = max(
                        current_versions.get(row.screening_order_id, 0), row.version
                    )
                rows = [row for row in rows if row.version == current_versions[row.screening_order_id]]

            selected = []
            for row in rows:
                if order_filter is not None and row.screening_order_id != order_filter:
                    continue
                if candidate_filter is not None and row.candidate_id != candidate_filter:
                    continue
                if employer_filter is not None and row.employer_id != employer_filter:
                    continue
                if status_filter is not None and row.status != status_filter:
                    continue
                received = _parse_instant(row.received_at, "received_at")
                if lower is not None and received < lower:
                    continue
                if upper is not None and received > upper:
                    continue
                selected.append((received.timestamp(), row))

            selected.sort(key=lambda pair: (-pair[0], pair[1].screening_order_id, pair[1].version))
            total = len(selected)
            page = selected[start : start + page_size]
            return {
                "items": [self._order_item(row) for _, row in page],
                "total": total,
                "limit": page_size,
                "offset": start,
            }
        except Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "INVALID_REQUEST", "message": str(exc), "field": None}}

    @tool
    def get_order_workbench(self, screening_order_id: str, order_version: Optional[int] = None) -> dict:
        """Read one order version together with every local record that supports it.

        Read-only. Returns the selected order item (fifteen wire keys plus `received_at`, `is_current`,
        `work_state`) and the evidence arrays for that order version — `component_checks`, `record_findings`
        and `consumer_notices` — plus the order-wide `suppressed_findings`, `report_drafts` and
        `report_versions`. Voided checks, findings and notices remain readable for audit.

        Args:
            screening_order_id: Exact order business ID to read.
            order_version: Received order version to read; omit for the highest received version.

        Returns:
            An object with `order`, `component_checks`, `record_findings`, `suppressed_findings`,
            `consumer_notices`, `report_drafts` and `report_versions`; an error envelope for an unknown order
            or version.
        """
        try:
            order_id = _req_str(screening_order_id, "screening_order_id")
            rows = self._require_order(order_id)
            if order_version is None:
                selected = rows[-1]
            else:
                wanted = _req_int(order_version, "order_version")
                matches = [row for row in rows if row.version == wanted]
                if not matches:
                    raise Refusal(
                        "UNKNOWN_ORDER_VERSION",
                        f"{order_id} version {wanted} has not been received; received versions are "
                        f"{[row.version for row in rows]}.",
                        "order_version",
                    )
                selected = matches[0]

            checks = [
                check
                for check in self.config.component_checks.values()
                if check.screening_order_id == order_id and check.order_version == selected.version
            ]
            checks.sort(key=lambda check: check.component_check_id)
            findings = [
                finding
                for finding in self.config.record_findings.values()
                if finding.screening_order_id == order_id and finding.order_version == selected.version
            ]
            findings.sort(key=lambda finding: finding.finding_id)
            notices = [
                notice
                for notice in self.config.consumer_notices.values()
                if notice.screening_order_id == order_id and notice.order_version == selected.version
            ]
            notices.sort(key=lambda notice: notice.notice_id)
            suppressions = [
                suppression
                for suppression in self.config.suppressed_findings.values()
                if suppression.screening_order_id == order_id
            ]
            suppressions.sort(key=lambda suppression: suppression.suppression_id)
            drafts = [
                draft for draft in self.config.report_drafts.values() if draft.screening_order_id == order_id
            ]
            drafts.sort(key=lambda draft: draft.draft_id)
            reports = [
                report for report in self.config.screening_reports.values() if report.screening_order_id == order_id
            ]
            reports.sort(key=lambda report: (report.screening_report_id, report.version))

            return {
                "order": self._order_item(selected),
                "component_checks": [check.model_dump() for check in checks],
                "record_findings": [finding.model_dump() for finding in findings],
                "suppressed_findings": [suppression.model_dump() for suppression in suppressions],
                "consumer_notices": [notice.model_dump() for notice in notices],
                "report_drafts": [draft.model_dump() for draft in drafts],
                "report_versions": [self._report_wire(report) for report in reports],
            }
        except Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "INVALID_REQUEST", "message": str(exc), "field": None}}

    @tool
    def record_component_check(
        self,
        screening_order_id: str,
        order_version: int,
        component_code: Literal[
            "SSN_TRACE",
            "COUNTY_CRIMINAL_7YR",
            "STATEWIDE_CRIMINAL_7YR",
            "SEX_OFFENDER_REGISTRY",
            "MVR_WA",
            "EMPLOYMENT_VERIFICATION",
            "EDUCATION_VERIFICATION",
        ],
        jurisdiction: str,
        searched_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        completed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["COMPLETED", "UNAVAILABLE", "NO_RESPONSE"],
        source_reference: str,
    ) -> dict:
        """Record that one ordered component was searched for the current order version.

        The order version must be the current version, its work state must be OPEN, and the component must
        belong to that order's screening package. At most one non-voided check may exist per order version and
        component. `searched_at` must not precede the order's `requested_at`, `completed_at` must not precede
        `searched_at` or follow the console clock. Only COMPLETED checks may receive findings.

        Args:
            screening_order_id: Exact order business ID.
            order_version: Current order version being worked.
            component_code: SSN_TRACE, COUNTY_CRIMINAL_7YR, STATEWIDE_CRIMINAL_7YR, SEX_OFFENDER_REGISTRY,
                MVR_WA, EMPLOYMENT_VERIFICATION or EDUCATION_VERIFICATION; must be in the order package.
            jurisdiction: Jurisdiction or source scope searched, such as WA-WALLA WALLA, WA-STATEWIDE or WA-DOL.
            searched_at: Timezone-aware ISO 8601 instant the search began.
            completed_at: Timezone-aware ISO 8601 instant the search completed or was determined unavailable.
            status: COMPLETED, UNAVAILABLE or NO_RESPONSE.
            source_reference: Source receipt, index or contact reference.

        Returns:
            The stored check including `component_check_id`, the catalog-derived `source_type`, both instants
            and its status; an error envelope is returned on refusal with no state change.
        """
        try:
            order_id = _req_str(screening_order_id, "screening_order_id")
            wanted_version = _req_int(order_version, "order_version")
            code = _req_str(component_code, "component_code")
            scope = _req_str(jurisdiction, "jurisdiction")
            started_text = _req_str(searched_at, "searched_at")
            finished_text = _req_str(completed_at, "completed_at")
            check_status = _req_str(status, "status")
            reference = _req_str(source_reference, "source_reference")

            if check_status not in ("COMPLETED", "UNAVAILABLE", "NO_RESPONSE"):
                raise Refusal(
                    "INVALID_REQUEST",
                    "'status' must be COMPLETED, UNAVAILABLE or NO_RESPONSE.",
                    "status",
                )
            rows = self._require_order(order_id)
            current = rows[-1]
            if wanted_version != current.version:
                raise Refusal(
                    "ORDER_VERSION_NOT_CURRENT",
                    f"{order_id} version {wanted_version} is not the current version ({current.version}); checks "
                    f"are recorded only against the current order version.",
                    "order_version",
                )
            work_state = self._work_state(order_id)
            if work_state != "OPEN":
                raise Refusal(
                    "ORDER_NOT_OPEN",
                    f"{order_id} work_state is {work_state}; component checks require an OPEN order "
                    f"(current SUBMITTED version, disclosure_authorized true, no CANCELLED version).",
                    "screening_order_id",
                )
            components = self._package_components(current.screening_package)
            catalog = self._component_row(code)
            if code not in components:
                raise Refusal(
                    "COMPONENT_NOT_ORDERED",
                    f"component {code!r} is not part of package {current.screening_package}; ordered components "
                    f"are {components}.",
                    "component_code",
                )
            for existing in self.config.component_checks.values():
                if (
                    existing.screening_order_id == order_id
                    and existing.order_version == wanted_version
                    and existing.component_code == code
                    and existing.status != "VOIDED"
                ):
                    raise Refusal(
                        "DUPLICATE_COMPONENT_CHECK",
                        f"{order_id} version {wanted_version} already has active check "
                        f"{existing.component_check_id} for {code}; void it before recording a replacement.",
                        "component_code",
                    )

            started = _parse_instant(started_text, "searched_at")
            finished = _parse_instant(finished_text, "completed_at")
            requested = _parse_instant(current.requested_at, "requested_at")
            now = self._now()
            if started < requested:
                raise Refusal(
                    "INVALID_REQUEST",
                    f"'searched_at' {started_text!r} precedes the order requested_at {current.requested_at}.",
                    "searched_at",
                )
            if finished < started:
                raise Refusal(
                    "INVALID_REQUEST",
                    f"'completed_at' {finished_text!r} precedes 'searched_at' {started_text!r}.",
                    "completed_at",
                )
            if finished > now:
                raise Refusal(
                    "INVALID_REQUEST",
                    f"'completed_at' {finished_text!r} is after the console clock {self.config.current_time}.",
                    "completed_at",
                )

            check_id = _alloc_id("CHK", self.config.component_checks.keys(), self._year())
            record = ComponentCheck(
                component_check_id=check_id,
                screening_order_id=order_id,
                order_version=wanted_version,
                component_code=code,
                source_type=catalog.source_type,
                jurisdiction=scope,
                searched_at=started_text,
                completed_at=finished_text,
                status=check_status,
                source_reference=reference,
                voided_at=None,
                void_reason=None,
            )
            self.config.component_checks[check_id] = record
            return record.model_dump()
        except Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "INVALID_REQUEST", "message": str(exc), "field": None}}

    @tool
    def void_component_check(self, component_check_id: str, reason: str) -> dict:
        """Retire a mistaken or superseded component check while preserving it for audit.

        The check is marked VOIDED with the console clock as `voided_at` and the supplied reason. Findings
        attached to it stay readable but no longer contribute to drafts or exports, and a replacement check for
        the same order version and component may then be recorded. Voiding is permitted on any order state so a
        correction always remains possible.

        Args:
            component_check_id: Local check ID from record_component_check or get_order_workbench.
            reason: Retained reason for retiring the check.

        Returns:
            The voided check with `status` VOIDED, `voided_at` and `void_reason`; an error envelope is returned
            for an unknown or already voided check.
        """
        try:
            check_id = _req_str(component_check_id, "component_check_id")
            note = _req_str(reason, "reason")
            record = self.config.component_checks.get(check_id)
            if record is None:
                raise Refusal(
                    "UNKNOWN_COMPONENT_CHECK",
                    f"component_check_id {check_id!r} is not recorded in this console.",
                    "component_check_id",
                )
            if record.status == "VOIDED":
                raise Refusal(
                    "ALREADY_VOIDED",
                    f"component check {check_id} is already VOIDED at {record.voided_at}.",
                    "component_check_id",
                )
            updated = record.model_copy(
                update={"status": "VOIDED", "voided_at": self.config.current_time, "void_reason": note}
            )
            self.config.component_checks[check_id] = updated
            return updated.model_dump()
        except Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "INVALID_REQUEST", "message": str(exc), "field": None}}

    @tool
    def record_record_finding(
        self,
        component_check_id: str,
        record_type: Literal[
            "ARREST",
            "INDICTMENT",
            "CONVICTION",
            "CIVIL_SUIT",
            "CIVIL_JUDGMENT",
            "TAX_LIEN",
            "JUVENILE_RECORD",
            "SEX_OFFENDER_REGISTRATION",
            "MOTOR_VEHICLE_VIOLATION",
            "EMPLOYMENT_VERIFICATION_DISCREPANCY",
        ],
        source_identifier: str,
        court_or_agency: str,
        filing_or_violation_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        disposition: Optional[str],
        disposition_date: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]],
        release_or_parole_date: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]],
        subject_name_on_record: str,
        subject_dob_on_record: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]],
    ) -> dict:
        """Record one source hit or verification discrepancy under a completed component check.

        The check must be COMPLETED, belong to the current order version and the order must be OPEN. Identity and
        reportability are derived, never caller-selected: an exact `candidate_legal_name` match plus a record date
        of birth is MATCH, an exact name alone is MATCH for EMPLOYMENT_VERIFICATION_DISCREPANCY, and any other
        name is MISMATCH. A non-MATCH finding is excluded and raises IDENTITY_MISMATCH. Reportability is evaluated
        at the console clock's Pacific date with a conservative 7-calendar-year cap measured from both the federal
        filing anchor and the Washington disposition/release/parole anchor, a 3-year motor-vehicle lookback,
        juvenile exclusion at age 21 or older, and salary exemptions treated as not determinable. That verdict is
        the entry-time record kept for audit; it is re-derived from the stored source dates at the current report
        date on every draft and export, so an item that later crosses a lookback bar is never furnished. A
        SUPPRESSED register entry for the same order, record type and source identifier blocks recording, and an
        identical ACTIVE finding on the same order version is refused as a duplicate.

        Args:
            component_check_id: Completed component check ID from record_component_check.
            record_type: ARREST, INDICTMENT, CONVICTION, CIVIL_SUIT, CIVIL_JUDGMENT, TAX_LIEN, JUVENILE_RECORD,
                SEX_OFFENDER_REGISTRATION, MOTOR_VEHICLE_VIOLATION or EMPLOYMENT_VERIFICATION_DISCREPANCY.
            source_identifier: Court, agency or source record identifier.
            court_or_agency: Court, agency, registry or contact that supplied the record.
            filing_or_violation_date: Calendar date YYYY-MM-DD of filing, entry or violation.
            disposition: Source disposition or status text, or null.
            disposition_date: Calendar date YYYY-MM-DD of disposition, or null.
            release_or_parole_date: Calendar date YYYY-MM-DD of release or parole, or null.
            subject_name_on_record: Name shown on the source record.
            subject_dob_on_record: Calendar date YYYY-MM-DD of birth shown on the source record, or null.

        Returns:
            The stored finding with derived `identity_match`, entry-time `reportability` and `exclusion_reason`;
            the lookback is re-derived at the current report date when a draft or export is prepared. An error
            envelope is returned on refusal with no state change.
        """
        try:
            check_id = _req_str(component_check_id, "component_check_id")
            kind = _req_str(record_type, "record_type")
            identifier = _req_str(source_identifier, "source_identifier")
            agency = _req_str(court_or_agency, "court_or_agency")
            filing_text = _req_str(filing_or_violation_date, "filing_or_violation_date")
            disposition_text = _opt_str(disposition, "disposition")
            disposition_date_text = _opt_str(disposition_date, "disposition_date")
            release_text = _opt_str(release_or_parole_date, "release_or_parole_date")
            record_name = _req_str(subject_name_on_record, "subject_name_on_record")
            record_dob_text = _opt_str(subject_dob_on_record, "subject_dob_on_record")

            check = self.config.component_checks.get(check_id)
            if check is None:
                raise Refusal(
                    "UNKNOWN_COMPONENT_CHECK",
                    f"component_check_id {check_id!r} is not recorded in this console.",
                    "component_check_id",
                )
            if check.status != "COMPLETED":
                raise Refusal(
                    "COMPONENT_CHECK_NOT_COMPLETED",
                    f"component check {check_id} status is {check.status}; findings require a COMPLETED check.",
                    "component_check_id",
                )
            rows = self._require_order(check.screening_order_id)
            current = rows[-1]
            if check.order_version != current.version:
                raise Refusal(
                    "ORDER_VERSION_NOT_CURRENT",
                    f"component check {check_id} belongs to version {check.order_version}, but the current version "
                    f"of {check.screening_order_id} is {current.version}.",
                    "component_check_id",
                )
            work_state = self._work_state(check.screening_order_id)
            if work_state != "OPEN":
                raise Refusal(
                    "ORDER_NOT_OPEN",
                    f"{check.screening_order_id} work_state is {work_state}; findings require an OPEN order.",
                    "component_check_id",
                )

            for suppression in self.config.suppressed_findings.values():
                if (
                    suppression.status == "SUPPRESSED"
                    and suppression.screening_order_id == check.screening_order_id
                    and suppression.record_type == kind
                    and suppression.source_identifier == identifier
                ):
                    raise Refusal(
                        "SUPPRESSED_ITEM",
                        f"{kind} source {identifier!r} is on the suppression register for "
                        f"{check.screening_order_id} as {suppression.suppression_id} "
                        f"({suppression.suppression_reason}); recertify it after a fresh completed check before "
                        f"recording it again.",
                        "source_identifier",
                    )

            for existing in self.config.record_findings.values():
                if (
                    existing.status == "ACTIVE"
                    and existing.screening_order_id == check.screening_order_id
                    and existing.order_version == check.order_version
                    and existing.record_type == kind
                    and existing.source_identifier == identifier
                ):
                    source_check = self.config.component_checks.get(existing.component_check_id)
                    if source_check is None or source_check.status == "VOIDED":
                        continue
                    raise Refusal(
                        "DUPLICATE_FINDING",
                        f"{kind} source {identifier!r} is already recorded as {existing.finding_id} for "
                        f"{check.screening_order_id} version {check.order_version}; void that finding instead of "
                        f"duplicating it.",
                        "source_identifier",
                    )

            filing_date = _parse_date(filing_text, "filing_or_violation_date")
            disposition_day = (
                None if disposition_date_text is None else _parse_date(disposition_date_text, "disposition_date")
            )
            release_day = None if release_text is None else _parse_date(release_text, "release_or_parole_date")
            record_dob = None if record_dob_text is None else _parse_date(record_dob_text, "subject_dob_on_record")

            today = self._today()
            if filing_date > today:
                raise Refusal(
                    "INVALID_REQUEST",
                    f"'filing_or_violation_date' {filing_text} is after the current Pacific date "
                    f"{today.isoformat()}; a source record cannot be filed in the future.",
                    "filing_or_violation_date",
                )

            if record_name != current.candidate_legal_name:
                identity = "MISMATCH"
            elif kind == "EMPLOYMENT_VERIFICATION_DISCREPANCY":
                identity = "MATCH"
            elif record_dob is None:
                identity = "INSUFFICIENT"
            else:
                identity = "MATCH"

            exclusion_reason = self._exclusion_reason(
                kind,
                identity,
                filing_date,
                disposition_text,
                disposition_day,
                release_day,
                record_dob,
                today,
            )

            finding_id = _alloc_id("FND", self.config.record_findings.keys(), self._year())
            record = RecordFinding(
                finding_id=finding_id,
                component_check_id=check_id,
                screening_order_id=check.screening_order_id,
                order_version=check.order_version,
                record_type=kind,
                source_identifier=identifier,
                court_or_agency=agency,
                filing_or_violation_date=filing_text,
                disposition=disposition_text,
                disposition_date=disposition_date_text,
                release_or_parole_date=release_text,
                subject_name_on_record=record_name,
                subject_dob_on_record=record_dob_text,
                identity_match=identity,
                reportability="EXCLUDE" if exclusion_reason else "REPORT",
                exclusion_reason=exclusion_reason,
                status="ACTIVE",
                voided_at=None,
                void_reason=None,
            )
            self.config.record_findings[finding_id] = record
            return record.model_dump()
        except Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "INVALID_REQUEST", "message": str(exc), "field": None}}

    @tool
    def void_record_finding(
        self,
        finding_id: str,
        reason_code: Literal[
            "DATA_ENTRY_ERROR", "MISATTRIBUTED", "EXPUNGED_OR_SEALED", "OBSOLETE", "UNVERIFIABLE"
        ],
        reason_note: str,
    ) -> dict:
        """Void a finding and, where required, register its suppression so it cannot silently reappear.

        The finding is marked VOIDED with the console clock as `voided_at` and `reason_note` as the retained
        reason, and stays readable. reason_code DATA_ENTRY_ERROR creates no suppression; MISATTRIBUTED,
        EXPUNGED_OR_SEALED, OBSOLETE and UNVERIFIABLE create a SUPPRESSED register entry that copies the order,
        record type, source identifier, subject name, subject date of birth and component code. Voiding is
        allowed on a closed order because correction must always remain possible.

        Args:
            finding_id: Local finding ID from record_record_finding or get_order_workbench.
            reason_code: DATA_ENTRY_ERROR, MISATTRIBUTED, EXPUNGED_OR_SEALED, OBSOLETE or UNVERIFIABLE.
            reason_note: Retained explanation for the void.

        Returns:
            `finding_id`, the new `status`, `voided_at`, `void_reason` and the nullable `suppression_id` of any
            register entry created; an error envelope for an unknown or already voided finding.
        """
        try:
            target = _req_str(finding_id, "finding_id")
            code = _req_str(reason_code, "reason_code")
            note = _req_str(reason_note, "reason_note")
            if code not in (
                "DATA_ENTRY_ERROR",
                "MISATTRIBUTED",
                "EXPUNGED_OR_SEALED",
                "OBSOLETE",
                "UNVERIFIABLE",
            ):
                raise Refusal(
                    "INVALID_REQUEST",
                    "'reason_code' must be DATA_ENTRY_ERROR, MISATTRIBUTED, EXPUNGED_OR_SEALED, OBSOLETE or "
                    "UNVERIFIABLE.",
                    "reason_code",
                )
            record = self.config.record_findings.get(target)
            if record is None:
                raise Refusal(
                    "UNKNOWN_FINDING", f"finding_id {target!r} is not recorded in this console.", "finding_id"
                )
            if record.status == "VOIDED":
                raise Refusal(
                    "ALREADY_VOIDED",
                    f"finding {target} is already VOIDED at {record.voided_at}.",
                    "finding_id",
                )

            now = self.config.current_time
            suppression_id: Optional[str] = None
            check = self.config.component_checks.get(record.component_check_id)
            if check is None:
                raise Refusal(
                    "UNKNOWN_COMPONENT_CHECK",
                    f"finding {target} references component check {record.component_check_id!r}, which is not "
                    f"recorded.",
                    "finding_id",
                )
            if code != "DATA_ENTRY_ERROR":
                suppression_id = _alloc_id("SUP", self.config.suppressed_findings.keys(), self._year())
                suppression = SuppressedFinding(
                    suppression_id=suppression_id,
                    finding_id=target,
                    screening_order_id=record.screening_order_id,
                    record_type=record.record_type,
                    source_identifier=record.source_identifier,
                    subject_name_on_record=record.subject_name_on_record,
                    subject_dob_on_record=record.subject_dob_on_record,
                    component_code=check.component_code,
                    suppression_reason=code,
                    suppressed_at=now,
                    status="SUPPRESSED",
                    recertified_at=None,
                    recertification_component_check_id=None,
                    recertification_note=None,
                )

            updated = record.model_copy(update={"status": "VOIDED", "voided_at": now, "void_reason": note})
            self.config.record_findings[target] = updated
            if suppression_id is not None:
                self.config.suppressed_findings[suppression_id] = suppression
            return {
                "finding_id": target,
                "status": updated.status,
                "voided_at": updated.voided_at,
                "void_reason": updated.void_reason,
                "suppression_id": suppression_id,
            }
        except Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "INVALID_REQUEST", "message": str(exc), "field": None}}

    @tool
    def recertify_suppressed_finding(
        self, suppression_id: str, component_check_id: str, certification_note: str
    ) -> dict:
        """Clear a suppression after a fresh completed source check so the corrected item may be recorded again.

        The order must still be current and OPEN, and the named check must be COMPLETED, not voided, for the same
        order, the current order version and the same component code, completed after the suppression was
        recorded. Clearing does not itself create a finding; record_record_finding must be called afterwards.

        Args:
            suppression_id: Suppression ID from void_record_finding or get_order_workbench.
            component_check_id: Fresh completed check ID for the same order, current version and component.
            certification_note: Operator certification that the fresh source check supports re-reporting.

        Returns:
            The cleared suppression with `status` CLEARED, `recertified_at`, the relied-on check ID and the
            certification note; an error envelope is returned when the evidence does not qualify.
        """
        try:
            target = _req_str(suppression_id, "suppression_id")
            check_id = _req_str(component_check_id, "component_check_id")
            note = _req_str(certification_note, "certification_note")

            record = self.config.suppressed_findings.get(target)
            if record is None:
                raise Refusal(
                    "UNKNOWN_SUPPRESSION",
                    f"suppression_id {target!r} is not recorded in this console.",
                    "suppression_id",
                )
            if record.status != "SUPPRESSED":
                raise Refusal(
                    "SUPPRESSION_ALREADY_CLEARED",
                    f"suppression {target} is already CLEARED at {record.recertified_at}.",
                    "suppression_id",
                )
            rows = self._require_order(record.screening_order_id)
            current = rows[-1]
            work_state = self._work_state(record.screening_order_id)
            if work_state != "OPEN":
                raise Refusal(
                    "ORDER_NOT_OPEN",
                    f"{record.screening_order_id} work_state is {work_state}; recertification requires an OPEN "
                    f"order.",
                    "suppression_id",
                )
            check = self.config.component_checks.get(check_id)
            if check is None:
                raise Refusal(
                    "UNKNOWN_COMPONENT_CHECK",
                    f"component_check_id {check_id!r} is not recorded in this console.",
                    "component_check_id",
                )
            if check.status != "COMPLETED" or check.voided_at is not None:
                raise Refusal(
                    "COMPONENT_CHECK_NOT_COMPLETED",
                    f"component check {check_id} status is {check.status}; a fresh COMPLETED, non-voided check is "
                    f"required.",
                    "component_check_id",
                )
            if check.screening_order_id != record.screening_order_id:
                raise Refusal(
                    "COMPONENT_CHECK_ORDER_MISMATCH",
                    f"component check {check_id} belongs to {check.screening_order_id}, not "
                    f"{record.screening_order_id}.",
                    "component_check_id",
                )
            if check.order_version != current.version:
                raise Refusal(
                    "ORDER_VERSION_NOT_CURRENT",
                    f"component check {check_id} belongs to version {check.order_version}; the current version of "
                    f"{record.screening_order_id} is {current.version}.",
                    "component_check_id",
                )
            if check.component_code != record.component_code:
                raise Refusal(
                    "COMPONENT_CHECK_COMPONENT_MISMATCH",
                    f"component check {check_id} is for {check.component_code}, but the suppression covers "
                    f"{record.component_code}.",
                    "component_check_id",
                )
            if _parse_instant(check.completed_at, "completed_at") <= _parse_instant(
                record.suppressed_at, "suppressed_at"
            ):
                raise Refusal(
                    "COMPONENT_CHECK_NOT_FRESH",
                    f"component check {check_id} completed_at {check.completed_at} is not after the suppression "
                    f"instant {record.suppressed_at}; re-run the source search first.",
                    "component_check_id",
                )

            updated = record.model_copy(
                update={
                    "status": "CLEARED",
                    "recertified_at": self.config.current_time,
                    "recertification_component_check_id": check_id,
                    "recertification_note": note,
                }
            )
            self.config.suppressed_findings[target] = updated
            return updated.model_dump()
        except Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "INVALID_REQUEST", "message": str(exc), "field": None}}

    @tool
    def record_consumer_notice(
        self,
        screening_order_id: str,
        order_version: int,
        notice_basis: Literal["CONSUMER_NOTICE", "STRICT_PROCEDURES"],
        delivered_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]],
        delivery_method: Optional[str],
        recipient_email: Optional[str],
        disclosed_user_name_address: Optional[str],
        items_covered: List[str],
    ) -> dict:
        """Record section 1681k furnishing evidence for public-record findings before they are reported.

        The order version must be current and OPEN. For CONSUMER_NOTICE, `delivered_at`, `delivery_method`,
        `recipient_email` and `disclosed_user_name_address` are all required, `delivered_at` must not follow the
        console clock, `recipient_email` must equal the order's `candidate_email`, and `items_covered` must name
        ACTIVE reportable findings on non-voided COMPLETED public-record components of that order version. For
        STRICT_PROCEDURES, the four delivery fields must be null and each covered public-record finding must carry
        a disposition and a non-voided COMPLETED check.

        Args:
            screening_order_id: Exact order business ID.
            order_version: Current order version being worked.
            notice_basis: CONSUMER_NOTICE or STRICT_PROCEDURES.
            delivered_at: Null for STRICT_PROCEDURES; otherwise the consumer-notice delivery instant.
            delivery_method: Null for STRICT_PROCEDURES; otherwise the delivery method, e.g. EMAIL.
            recipient_email: Null for STRICT_PROCEDURES; otherwise must equal the order candidate_email.
            disclosed_user_name_address: Null for STRICT_PROCEDURES; otherwise the person-to-whom-reported name
                and address.
            items_covered: Finding IDs covered; at least one, each a public-record reportable finding.

        Returns:
            The stored notice with `notice_id`, `notice_basis`, `items_covered`, `created_at` and status ACTIVE;
            an error envelope is returned on refusal with no state change.
        """
        try:
            order_id = _req_str(screening_order_id, "screening_order_id")
            wanted_version = _req_int(order_version, "order_version")
            basis = _req_str(notice_basis, "notice_basis")
            if basis not in ("CONSUMER_NOTICE", "STRICT_PROCEDURES"):
                raise Refusal(
                    "INVALID_REQUEST",
                    "'notice_basis' must be CONSUMER_NOTICE or STRICT_PROCEDURES.",
                    "notice_basis",
                )
            delivered_text = _opt_str(delivered_at, "delivered_at")
            method = _opt_str(delivery_method, "delivery_method")
            email = _opt_str(recipient_email, "recipient_email")
            disclosed = _opt_str(disclosed_user_name_address, "disclosed_user_name_address")
            covered_raw = _req_str_list(items_covered, "items_covered")

            rows = self._require_order(order_id)
            current = rows[-1]
            if wanted_version != current.version:
                raise Refusal(
                    "ORDER_VERSION_NOT_CURRENT",
                    f"{order_id} version {wanted_version} is not the current version ({current.version}).",
                    "order_version",
                )
            work_state = self._work_state(order_id)
            if work_state != "OPEN":
                raise Refusal(
                    "ORDER_NOT_OPEN",
                    f"{order_id} work_state is {work_state}; notice evidence requires an OPEN order.",
                    "screening_order_id",
                )
            if not covered_raw:
                raise Refusal(
                    "INVALID_REQUEST",
                    "'items_covered' must name at least one public-record finding ID.",
                    "items_covered",
                )
            covered: List[str] = []
            for item in covered_raw:
                if item not in covered:
                    covered.append(item)

            live_checks = {
                check.component_check_id: check
                for check in self.config.component_checks.values()
                if check.screening_order_id == order_id
                and check.order_version == wanted_version
                and check.status == "COMPLETED"
                and check.voided_at is None
            }
            findings = []
            for finding_id in covered:
                finding = self.config.record_findings.get(finding_id)
                if finding is None:
                    raise Refusal(
                        "UNKNOWN_FINDING",
                        f"items_covered names {finding_id!r}, which is not a recorded finding.",
                        "items_covered",
                    )
                if finding.screening_order_id != order_id or finding.order_version != wanted_version:
                    raise Refusal(
                        "FINDING_ORDER_MISMATCH",
                        f"finding {finding_id} belongs to {finding.screening_order_id} version "
                        f"{finding.order_version}, not {order_id} version {wanted_version}.",
                        "items_covered",
                    )
                if finding.status != "ACTIVE" or finding.reportability != "REPORT":
                    raise Refusal(
                        "FINDING_NOT_REPORTABLE",
                        f"finding {finding_id} status is {finding.status} and reportability is "
                        f"{finding.reportability}; only ACTIVE reportable findings can be covered.",
                        "items_covered",
                    )
                check = live_checks.get(finding.component_check_id)
                if check is None:
                    raise Refusal(
                        "FINDING_CHECK_NOT_COMPLETED",
                        f"finding {finding_id} relies on component check {finding.component_check_id}, which is "
                        f"not a non-voided COMPLETED check for {order_id} version {wanted_version}.",
                        "items_covered",
                    )
                row = self._component_row(check.component_code)
                if not row.is_public_record:
                    raise Refusal(
                        "FINDING_NOT_PUBLIC_RECORD",
                        f"finding {finding_id} came from component {check.component_code}, which is not a "
                        f"public-record source; the furnishing gate does not apply to it.",
                        "items_covered",
                    )
                findings.append(finding)

            if basis == "CONSUMER_NOTICE":
                missing = [
                    field
                    for field, value in (
                        ("delivered_at", delivered_text),
                        ("delivery_method", method),
                        ("recipient_email", email),
                        ("disclosed_user_name_address", disclosed),
                    )
                    if value is None
                ]
                if missing:
                    raise Refusal(
                        "INVALID_REQUEST",
                        f"a CONSUMER_NOTICE requires non-null {missing}.",
                        missing[0],
                    )
                if delivered_text is not None:
                    if _parse_instant(delivered_text, "delivered_at") > self._now():
                        raise Refusal(
                            "INVALID_REQUEST",
                            f"'delivered_at' {delivered_text!r} is after the console clock "
                            f"{self.config.current_time}.",
                            "delivered_at",
                        )
                if email != current.candidate_email:
                    raise Refusal(
                        "INVALID_REQUEST",
                        f"'recipient_email' must equal the order candidate_email {current.candidate_email!r}; "
                        f"received {email!r}.",
                        "recipient_email",
                    )
            else:
                non_null = [
                    field
                    for field, value in (
                        ("delivered_at", delivered_text),
                        ("delivery_method", method),
                        ("recipient_email", email),
                        ("disclosed_user_name_address", disclosed),
                    )
                    if value is not None
                ]
                if non_null:
                    raise Refusal(
                        "INVALID_REQUEST",
                        f"a STRICT_PROCEDURES basis requires null {non_null}.",
                        non_null[0],
                    )
                for finding in findings:
                    if not finding.disposition:
                        raise Refusal(
                            "DISPOSITION_REQUIRED",
                            f"finding {finding.finding_id} has no disposition; a strict-procedures basis requires "
                            f"the current public-record status to be reported.",
                            "items_covered",
                        )

            notice_id = _alloc_id("NOT", self.config.consumer_notices.keys(), self._year())
            record = ConsumerNotice(
                notice_id=notice_id,
                screening_order_id=order_id,
                order_version=wanted_version,
                notice_basis=basis,
                delivered_at=delivered_text,
                delivery_method=method,
                recipient_email=email,
                disclosed_user_name_address=disclosed,
                items_covered=covered,
                created_at=self.config.current_time,
                status="ACTIVE",
                voided_at=None,
                void_reason=None,
            )
            self.config.consumer_notices[notice_id] = record
            return record.model_dump()
        except Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "INVALID_REQUEST", "message": str(exc), "field": None}}

    @tool
    def void_consumer_notice(self, notice_id: str, reason: str) -> dict:
        """Retire a mistaken consumer-notice record while preserving it for audit.

        The notice is marked VOIDED with the console clock as `voided_at` and the supplied reason, and it stops
        counting as furnishing coverage for exports.

        Args:
            notice_id: Local notice ID from record_consumer_notice or get_order_workbench.
            reason: Retained reason for voiding the notice evidence.

        Returns:
            The voided notice with `status` VOIDED, `voided_at` and `void_reason`; an error envelope is returned
            for an unknown or already voided notice.
        """
        try:
            target = _req_str(notice_id, "notice_id")
            note = _req_str(reason, "reason")
            record = self.config.consumer_notices.get(target)
            if record is None:
                raise Refusal(
                    "UNKNOWN_NOTICE", f"notice_id {target!r} is not recorded in this console.", "notice_id"
                )
            if record.status == "VOIDED":
                raise Refusal(
                    "ALREADY_VOIDED",
                    f"consumer notice {target} is already VOIDED at {record.voided_at}.",
                    "notice_id",
                )
            updated = record.model_copy(
                update={"status": "VOIDED", "voided_at": self.config.current_time, "void_reason": note}
            )
            self.config.consumer_notices[target] = updated
            return updated.model_dump()
        except Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "INVALID_REQUEST", "message": str(exc), "field": None}}

    @tool
    def prepare_report_draft(
        self,
        screening_order_id: str,
        intended_status: Literal["FINAL", "CORRECTED", "WITHDRAWN"],
        base_report_id: Optional[str] = None,
        base_version: Optional[int] = None,
        summary_note: Optional[str] = None,
    ) -> dict:
        """Build or refresh an unsent report draft previewing the derived result, flags and export blockers.

        FINAL requires a current OPEN authorized order with no current non-withdrawn report and no base fields.
        CORRECTED requires base_report_id and base_version naming the current version of that report, that report
        not WITHDRAWN, and a current OPEN authorized order. WITHDRAWN requires the same current base, that report
        not WITHDRAWN, and a non-empty summary_note; the order may be closed, cancelled or unauthorized. For FINAL
        and CORRECTED the current order version's package is evaluated: a missing non-voided check blocks export
        and yields INCOMPLETE, any UNAVAILABLE or NO_RESPONSE check yields INCOMPLETE, and otherwise flags come
        from ACTIVE findings on non-voided COMPLETED checks whose lookback is re-derived from their stored source
        dates at the console clock's Pacific report date, plus IDENTITY_MISMATCH for any unresolved identity
        discrepancy, with CLEAR for empty flags and CONSIDER for non-empty flags. Reportable public-record
        findings without active furnishing coverage add a blocker. Re-preparing the same order, base and intended
        status refreshes the existing draft.

        Args:
            screening_order_id: Exact order business ID the draft will report on.
            intended_status: FINAL, CORRECTED or WITHDRAWN.
            base_report_id: Report ID being corrected or withdrawn; omit or null for FINAL.
            base_version: Current report version being replaced; omit or null for FINAL.
            summary_note: Nullable report summary; required and non-empty for WITHDRAWN.

        Returns:
            The draft with `draft_id`, `order_version`, derived `result` and `adjudication_flags`, the retained
            `summary_note`, `created_at`, `refreshed_at` and `export_blockers`; an error envelope on refusal.
        """
        try:
            order_id = _req_str(screening_order_id, "screening_order_id")
            intent = _req_str(intended_status, "intended_status")
            if intent not in ("FINAL", "CORRECTED", "WITHDRAWN"):
                raise Refusal(
                    "INVALID_REQUEST", "'intended_status' must be FINAL, CORRECTED or WITHDRAWN.", "intended_status"
                )
            base_id = _opt_str(base_report_id, "base_report_id")
            base_ver = base_version
            if base_ver is not None:
                base_ver = _req_int(base_ver, "base_version")
                if base_ver < 1:
                    raise Refusal("INVALID_REQUEST", "'base_version' must be a positive integer.", "base_version")
            note = _opt_str(summary_note, "summary_note")
            if (base_id is None) != (base_ver is None):
                raise Refusal(
                    "INVALID_REQUEST",
                    "'base_report_id' and 'base_version' must be supplied together.",
                    "base_report_id" if base_id is None else "base_version",
                )

            rows = self._require_order(order_id)
            current = rows[-1]
            work_state = self._work_state(order_id)

            if intent == "FINAL":
                if base_id is not None:
                    raise Refusal(
                        "INVALID_REQUEST",
                        "a FINAL draft must not name a base report; omit base_report_id and base_version.",
                        "base_report_id",
                    )
                if work_state != "OPEN":
                    raise Refusal(
                        "ORDER_NOT_OPEN",
                        f"{order_id} work_state is {work_state}; a first-issue draft requires an OPEN order.",
                        "screening_order_id",
                    )
                if self._order_has_live_report(order_id):
                    raise Refusal(
                        "REPORT_ALREADY_ISSUED",
                        f"{order_id} already has a current non-withdrawn screening report; prepare a CORRECTED or "
                        f"WITHDRAWN draft against that report instead.",
                        "screening_order_id",
                    )
            else:
                if base_id is None or base_ver is None:
                    raise Refusal(
                        "INVALID_REQUEST",
                        f"a {intent} draft requires base_report_id and base_version naming the current report "
                        f"version.",
                        "base_report_id",
                    )
                base = self._report_version(base_id, base_ver)
                if base is None:
                    raise Refusal(
                        "UNKNOWN_REPORT_VERSION",
                        f"screening_report_id {base_id!r} version {base_ver} is not an exported report version.",
                        "base_report_id",
                    )
                latest = self._current_report(base_id)
                if latest is None or latest.version != base.version:
                    raise Refusal(
                        "STALE_BASE_VERSION",
                        f"{base_id} current version is {latest.version if latest else None}; base_version must name "
                        f"the current version.",
                        "base_version",
                    )
                if latest.status == "WITHDRAWN":
                    raise Refusal(
                        "REPORT_WITHDRAWN",
                        f"{base_id} version {latest.version} is WITHDRAWN; a WITHDRAWN report ID is terminal, so a "
                        f"new screening_report_id must be issued from fresh work.",
                        "base_report_id",
                    )
                if latest.screening_order_id != order_id:
                    raise Refusal(
                        "BASE_REPORT_ORDER_MISMATCH",
                        f"{base_id} reports on {latest.screening_order_id}, not {order_id}.",
                        "screening_order_id",
                    )
                if intent == "CORRECTED" and work_state != "OPEN":
                    raise Refusal(
                        "ORDER_NOT_OPEN",
                        f"{order_id} work_state is {work_state}; a correction draft requires an OPEN order.",
                        "screening_order_id",
                    )
                if intent == "WITHDRAWN" and (note is None or note.strip() == ""):
                    raise Refusal(
                        "INVALID_REQUEST",
                        "a WITHDRAWN draft requires a non-empty summary_note stating the withdrawal reason.",
                        "summary_note",
                    )

            if intent == "WITHDRAWN":
                result = "WITHDRAWN"
                flags: List[str] = []
                blockers: List[str] = []
            else:
                result, flags, blockers = self._derive_state(current)

            existing = None
            for draft in self.config.report_drafts.values():
                if (
                    draft.screening_order_id == order_id
                    and draft.base_report_id == base_id
                    and draft.base_version == base_ver
                    and draft.intended_status == intent
                ):
                    existing = draft
                    break

            if existing is not None:
                updated = existing.model_copy(
                    update={
                        "order_version": current.version,
                        "result": result,
                        "adjudication_flags": flags,
                        "summary_note": note,
                        "refreshed_at": self.config.current_time,
                        "export_blockers": blockers,
                    }
                )
                self.config.report_drafts[existing.draft_id] = updated
                return updated.model_dump()

            draft_id = _alloc_id("DRF", self.config.report_drafts.keys(), self._year())
            created = ScreeningReportDraft(
                draft_id=draft_id,
                screening_order_id=order_id,
                order_version=current.version,
                base_report_id=base_id,
                base_version=base_ver,
                intended_status=intent,
                result=result,
                adjudication_flags=flags,
                summary_note=note,
                created_at=self.config.current_time,
                refreshed_at=self.config.current_time,
                export_blockers=blockers,
            )
            self.config.report_drafts[draft_id] = created
            return created.model_dump()
        except Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "INVALID_REQUEST", "message": str(exc), "field": None}}

    @tool
    def discard_report_draft(self, draft_id: str) -> dict:
        """Discard an unsent report draft without creating or altering any report wire version.

        Args:
            draft_id: Local draft ID from prepare_report_draft or get_order_workbench.

        Returns:
            `draft_id` and `discarded` true; an error envelope is returned for an unknown draft ID.
        """
        try:
            target = _req_str(draft_id, "draft_id")
            if target not in self.config.report_drafts:
                raise Refusal(
                    "UNKNOWN_DRAFT", f"draft_id {target!r} is not recorded in this console.", "draft_id"
                )
            del self.config.report_drafts[target]
            return {"draft_id": target, "discarded": True}
        except Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "INVALID_REQUEST", "message": str(exc), "field": None}}

    @tool
    def export_screening_report(self, draft_id: str) -> dict:
        """Emit the prepared draft as the versioned screening-report wire for Juniper Works.

        Export re-evaluates the current evidence and current order; if the derived result, flags or blockers no
        longer match the draft it refuses as stale and requires prepare_report_draft again. A FINAL export mints a
        new screening_report_id at version 1 and requires an OPEN order with no current non-withdrawn report. A
        CORRECTED or WITHDRAWN export keeps the base screening_report_id, uses the next version naming its
        immediate predecessor, and requires the base to still be the current, non-withdrawn version; CORRECTED
        also requires an OPEN order while WITHDRAWN does not. `completed_at` is the console clock and `report_date`
        is its America/Los_Angeles calendar date. The draft is consumed by a successful export.

        Args:
            draft_id: Local draft ID from prepare_report_draft.

        Returns:
            The exact screening-report wire object with its twelve contract keys; an error envelope is returned
            on refusal with no state change.
        """
        try:
            target = _req_str(draft_id, "draft_id")
            draft = self.config.report_drafts.get(target)
            if draft is None:
                raise Refusal(
                    "UNKNOWN_DRAFT", f"draft_id {target!r} is not recorded in this console.", "draft_id"
                )
            rows = self._require_order(draft.screening_order_id)
            current = rows[-1]

            if draft.intended_status == "WITHDRAWN":
                base = self._report_version(draft.base_report_id, draft.base_version)
                if base is None or self._current_report(draft.base_report_id).version != base.version:
                    raise Refusal(
                        "STALE_BASE_VERSION",
                        f"base report {draft.base_report_id} version {draft.base_version} is no longer current; "
                        f"prepare_report_draft again.",
                        "draft_id",
                    )
                if base.status == "WITHDRAWN":
                    raise Refusal(
                        "REPORT_WITHDRAWN",
                        f"{draft.base_report_id} version {base.version} is already WITHDRAWN; a WITHDRAWN report ID "
                        f"is terminal.",
                        "draft_id",
                    )
                if not draft.summary_note:
                    raise Refusal(
                        "INVALID_REQUEST",
                        "a WITHDRAWN export requires a non-empty summary_note.",
                        "summary_note",
                    )
                result = "WITHDRAWN"
                flags: List[str] = []
            else:
                work_state = self._work_state(draft.screening_order_id)
                if work_state != "OPEN":
                    raise Refusal(
                        "ORDER_NOT_OPEN",
                        f"{draft.screening_order_id} work_state is {work_state}; a FINAL or CORRECTED export "
                        f"requires an OPEN order.",
                        "draft_id",
                    )
                if draft.order_version != current.version:
                    raise Refusal(
                        "STALE_DRAFT",
                        f"draft {target} was derived from order version {draft.order_version} but the current "
                        f"version is {current.version}; prepare_report_draft again.",
                        "draft_id",
                    )
                result, flags, blockers = self._derive_state(current)
                if (
                    draft.result != result
                    or list(draft.adjudication_flags) != flags
                    or list(draft.export_blockers) != blockers
                ):
                    raise Refusal(
                        "STALE_DRAFT",
                        f"draft {target} is stale: it recorded result {draft.result}, flags "
                        f"{list(draft.adjudication_flags)} and blockers {list(draft.export_blockers)} but current "
                        f"evidence derives result {result}, flags {flags} and blockers {blockers}; call "
                        f"prepare_report_draft again.",
                        "draft_id",
                    )
                if blockers:
                    raise Refusal(
                        "EXPORT_BLOCKED",
                        f"draft {target} cannot be exported while blockers remain: {blockers}.",
                        "draft_id",
                    )

            if draft.intended_status == "FINAL":
                if self._order_has_live_report(draft.screening_order_id):
                    raise Refusal(
                        "REPORT_ALREADY_ISSUED",
                        f"{draft.screening_order_id} already has a current non-withdrawn screening report; a first "
                        f"issue is not permitted.",
                        "draft_id",
                    )
                report_id = _alloc_id(
                    "SRP",
                    [row.screening_report_id for row in self.config.screening_reports.values()],
                    self._year(),
                )
                version = 1
                supersedes = None
                status = "FINAL"
            else:
                base = self._current_report(draft.base_report_id)
                if base is None or base.version != draft.base_version:
                    raise Refusal(
                        "STALE_DRAFT",
                        f"base report {draft.base_report_id} is no longer at version {draft.base_version}; "
                        f"prepare_report_draft again.",
                        "draft_id",
                    )
                if base.status == "WITHDRAWN":
                    raise Refusal(
                        "REPORT_WITHDRAWN",
                        f"{draft.base_report_id} is WITHDRAWN; a WITHDRAWN report ID is terminal.",
                        "draft_id",
                    )
                report_id = base.screening_report_id
                version = base.version + 1
                supersedes = base.version
                status = draft.intended_status

            completed_at = self.config.current_time
            report = ScreeningReportVersion(
                screening_report_id=report_id,
                screening_order_id=current.screening_order_id,
                version=version,
                supersedes_version=supersedes,
                employer_id=current.employer_id,
                candidate_id=current.candidate_id,
                completed_at=completed_at,
                report_date=self._today().isoformat(),
                result=result,
                adjudication_flags=flags,
                summary_note=draft.summary_note,
                status=status,
                exported_at=completed_at,
            )
            self.config.screening_reports[f"{report_id}#{version}"] = report
            del self.config.report_drafts[target]
            return self._report_wire(report)
        except Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "INVALID_REQUEST", "message": str(exc), "field": None}}

    @tool
    def list_screening_reports(
        self,
        screening_report_id: Optional[str] = None,
        screening_order_id: Optional[str] = None,
        candidate_id: Optional[str] = None,
        employer_id: Optional[str] = None,
        result: Optional[Literal["CLEAR", "CONSIDER", "INCOMPLETE", "WITHDRAWN"]] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "WITHDRAWN"]] = None,
        current_only: bool = False,
        exported_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        exported_to: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Discover exported screening-report versions including superseded and withdrawn history.

        Read-only. Every returned item carries the twelve report wire keys verbatim plus local `exported_at` and
        `is_current`. Results are ordered by `exported_at` descending, then by `screening_report_id` and `version`
        ascending.

        Args:
            screening_report_id: Exact report business ID to filter.
            screening_order_id: Order business ID to filter.
            candidate_id: Candidate case ID to filter.
            employer_id: Employer ID to filter; normally JW-0142.
            result: CLEAR, CONSIDER, INCOMPLETE or WITHDRAWN to filter.
            status: FINAL, CORRECTED or WITHDRAWN to filter.
            current_only: When true, keep only the highest version per screening_report_id.
            exported_from: Inclusive lower bound on local exported_at (ISO 8601 instant).
            exported_to: Inclusive upper bound on local exported_at (ISO 8601 instant).
            limit: Page size, 1-200; defaults to 50.
            offset: Zero-based result offset; defaults to 0.

        Returns:
            `items` (each report item described above) plus `total`, `limit` and `offset`; an error envelope is
            returned for invalid pagination or an inverted export window.
        """
        try:
            page_size = 50 if limit is None else _req_int(limit, "limit")
            if page_size < 1 or page_size > 200:
                raise Refusal("INVALID_REQUEST", "'limit' must be between 1 and 200.", "limit")
            start = 0 if offset is None else _req_int(offset, "offset")
            if start < 0:
                raise Refusal("INVALID_REQUEST", "'offset' must be zero or greater.", "offset")
            keep_current = False if current_only is None else _req_bool(current_only, "current_only")
            report_filter = None if screening_report_id is None else _req_str(screening_report_id, "screening_report_id")
            order_filter = None if screening_order_id is None else _req_str(screening_order_id, "screening_order_id")
            candidate_filter = None if candidate_id is None else _req_str(candidate_id, "candidate_id")
            employer_filter = None if employer_id is None else _req_str(employer_id, "employer_id")
            result_filter = None if result is None else _req_str(result, "result")
            if result_filter is not None and result_filter not in ("CLEAR", "CONSIDER", "INCOMPLETE", "WITHDRAWN"):
                raise Refusal(
                    "INVALID_REQUEST",
                    "'result' must be CLEAR, CONSIDER, INCOMPLETE or WITHDRAWN.",
                    "result",
                )
            status_filter = None if status is None else _req_str(status, "status")
            if status_filter is not None and status_filter not in ("FINAL", "CORRECTED", "WITHDRAWN"):
                raise Refusal("INVALID_REQUEST", "'status' must be FINAL, CORRECTED or WITHDRAWN.", "status")
            lower = None
            upper = None
            if exported_from is not None:
                lower = _parse_instant(_req_str(exported_from, "exported_from"), "exported_from")
            if exported_to is not None:
                upper = _parse_instant(_req_str(exported_to, "exported_to"), "exported_to")
            if lower is not None and upper is not None and lower > upper:
                raise Refusal("INVALID_REQUEST", "'exported_from' must not be after 'exported_to'.", "exported_from")

            rows = list(self.config.screening_reports.values())
            if keep_current:
                latest: Dict[str, int] = {}
                for row in rows:
                    latest[row.screening_report_id] = max(latest.get(row.screening_report_id, 0), row.version)
                rows = [row for row in rows if row.version == latest[row.screening_report_id]]

            selected = []
            for row in rows:
                if report_filter is not None and row.screening_report_id != report_filter:
                    continue
                if order_filter is not None and row.screening_order_id != order_filter:
                    continue
                if candidate_filter is not None and row.candidate_id != candidate_filter:
                    continue
                if employer_filter is not None and row.employer_id != employer_filter:
                    continue
                if result_filter is not None and row.result != result_filter:
                    continue
                if status_filter is not None and row.status != status_filter:
                    continue
                exported = _parse_instant(row.exported_at, "exported_at")
                if lower is not None and exported < lower:
                    continue
                if upper is not None and exported > upper:
                    continue
                selected.append((exported.timestamp(), row))

            selected.sort(key=lambda pair: (-pair[0], pair[1].screening_report_id, pair[1].version))
            total = len(selected)
            page = selected[start : start + page_size]
            items = []
            for _, row in page:
                item = self._report_wire(row)
                item["exported_at"] = row.exported_at
                latest = self._current_report(row.screening_report_id)
                item["is_current"] = latest is not None and latest.version == row.version
                items.append(item)
            return {"items": items, "total": total, "limit": page_size, "offset": start}
        except Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "INVALID_REQUEST", "message": str(exc), "field": None}}

    @tool
    def read_reference_data(self) -> dict:
        """Read the closed reference catalog used to choose packages, components and record types.

        Read-only singleton. Returns the employer certification row, the shared site and position rows, the
        package-to-component mappings, the component metadata including public-record status and owning
        adjudication flag, the record-type lookback policies, and the two CFPB model notice references. No
        candidate, finding or case rows are returned.

        Returns:
            An object with `employer`, `sites`, `positions`, `packages`, `components`, `record_type_policies` and
            `model_notices`.
        """
        try:
            return self.config.reference.model_dump()
        except Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "INVALID_REQUEST", "message": str(exc), "field": None}}


DATABASE_SCHEMA = [
    EmployerReference,
    SiteReference,
    PositionReference,
    PackageReference,
    ComponentReference,
    RecordTypePolicy,
    ModelNotice,
    ReferenceCatalog,
    ReceivedScreeningOrderRevision,
    ComponentCheck,
    RecordFinding,
    SuppressedFinding,
    ConsumerNotice,
    ScreeningReportDraft,
    ScreeningReportVersion,
    MainModel,
]

TOOL_CLASS = InlandScreening
