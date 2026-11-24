"""RiverbendOncologyResearch: site-side oncology research coordinator console.

Member: Riverbend Cancer Center (SITE-RB-03) on protocol ONC-2026-014.
The coordinator processes received sponsor activation packages, submits IRB
applications, screens and enrolls subjects, orders central labs, imports
dispensing confirmations, drafts and exports SAE reports, and maintains site
source and enrollment records.  IRB decisions, lab results, dispensing
confirmations and activation packages enter only through the declared handoff
import tools.
"""

import math
import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

NY = ZoneInfo("America/New_York")

PROTOCOL_ID = "ONC-2026-014"
PROTOCOL_TITLE = "RB-014: A Phase II Study of Targeted Therapy in Advanced Solid Tumors"
SITE_ID = "SITE-RB-03"
SPONSOR_ID = "SPN-0042"
IRB_ID = "IRB-RB-05"
CENTRAL_LAB_ID = "CLB-RB-01"
PHARMACY_ID = "PHM-RB-02"
PI_ID = "INV-0027"

TEST_CODES = ["CBC", "CMP", "CA125"]
SPECIMEN_TYPES = ["SERUM", "PLASMA", "WHOLE_BLOOD", "URINE", "TISSUE"]
SAE_RECIPIENTS = ["SPN-0042", "IRB-RB-05"]

PHASES = ("I", "II", "III", "IV")
ACTIVATION_STATUSES = ("ACTIVE", "SUSPENDED", "CLOSED")
APPLICATION_STATUSES = ("DRAFT", "SUBMITTED", "WITHDRAWN")
IRB_DECISIONS = ("APPROVED", "CONDITIONAL", "DEFERRED", "DISAPPROVED")
IRB_DECISION_STATUSES = ("CURRENT", "SUPERSEDED", "WITHDRAWN")
REVIEW_TYPES = ("FULL_BOARD", "EXPEDITED", "EXEMPT")
DISPENSING_STATUSES = ("DISPENSED", "RETURNED", "VOID")
REQUISITION_STATUSES = ("SUBMITTED", "CANCELLED")
RESULT_STATUSES = ("FINAL", "CORRECTED", "VOID")
SAE_STATUSES = ("DRAFT", "SUBMITTED", "WITHDRAWN")
SAE_CAUSALITY = (
    "NOT_RELATED",
    "UNLIKELY_RELATED",
    "POSSIBLY_RELATED",
    "PROBABLY_RELATED",
    "RELATED",
)
SUBJECT_STATUSES = ("SCREEN_FAILED", "ENROLLED", "WITHDRAWN", "COMPLETED", "VOID_ENROLLMENT")
CAPACITY_STATUSES = ("ENROLLED", "WITHDRAWN", "COMPLETED")

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# Validation primitives
# ---------------------------------------------------------------------------
class _Refusal(Exception):
    """A controlled refusal carrying the shared error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


def _require_str(value, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_type", f"{field} must be a string; received {value!r}.", field)
    if not allow_empty and not value.strip():
        raise _Refusal("invalid_value", f"{field} must be a non-empty string.", field)
    return value


def _require_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_type", f"{field} must be an integer; received {value!r}.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_value", f"{field} must be at least {minimum}; received {value}.", field)
    return value


def _require_number(value, field: str, positive: bool = False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_type", f"{field} must be a number; received {value!r}.", field)
    if not math.isfinite(float(value)):
        raise _Refusal("invalid_value", f"{field} must be a finite number; received {value!r}.", field)
    if positive and float(value) <= 0:
        raise _Refusal("invalid_value", f"{field} must be greater than 0; received {value!r}.", field)
    return value


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("invalid_type", f"{field} must be a boolean; received {value!r}.", field)
    return value


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refusal(
            "invalid_date",
            f"{field} must be a calendar date in YYYY-MM-DD format (America/New_York); received {value!r}.",
            field,
        )
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise _Refusal("invalid_date", f"{field} is not a real calendar date: {value!r}.", field)


def _parse_ts(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("invalid_timestamp", f"{field} must be an ISO 8601 UTC timestamp; received {value!r}.", field)
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("invalid_timestamp", f"{field} must be an ISO 8601 UTC timestamp; received {value!r}.", field)
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 UTC timestamp ('Z' or '+00:00'); received {value!r}.",
            field,
        )
    return parsed


def _date_from_ts(value: str) -> date:
    return _parse_ts(value, "timestamp").astimezone(NY).date()


# ---------------------------------------------------------------------------
# Reference data models
# ---------------------------------------------------------------------------
class Organization(BaseModel):
    organization_id: str = Field(default="", description="Organization identifier.")
    name: str = Field(default="", description="Organization name.")
    role: str = Field(default="", description="Role in the network: site, sponsor, irb, central_lab, pharmacy.")


class ProtocolReference(BaseModel):
    protocol_id: str = Field(default="", description="Protocol identifier.")
    title: str = Field(default="", description="Protocol title.")
    phase: Literal["I", "II", "III", "IV"] = Field(default="II", description="Protocol phase.")
    current_protocol_version: int = Field(default=3, ge=1, description="Current protocol version known to the site.")
    effective_date: str = Field(default="", description="Protocol effective date (America/New_York).")
    target_enrollment: int = Field(default=0, ge=0, description="Planned enrollment count in persons.")


class Investigator(BaseModel):
    investigator_id: str = Field(default="", description="Investigator identifier.")
    name: str = Field(default="", description="Investigator name.")
    role: str = Field(default="", description="Site role, e.g. principal_investigator.")


class Enumerations(BaseModel):
    activation_status: List[str] = Field(default_factory=lambda: list(ACTIVATION_STATUSES), description="Activation status values.")
    application_status: List[str] = Field(default_factory=lambda: list(APPLICATION_STATUSES), description="IRB application status values (wire values; DRAFT is local-only).")
    irb_decision: List[str] = Field(default_factory=lambda: list(IRB_DECISIONS), description="IRB decision values.")
    irb_decision_status: List[str] = Field(default_factory=lambda: list(IRB_DECISION_STATUSES), description="IRB decision status values.")
    review_type: List[str] = Field(default_factory=lambda: list(REVIEW_TYPES), description="IRB review type values.")
    phase: List[str] = Field(default_factory=lambda: list(PHASES), description="Protocol phase values.")
    dispensing_status: List[str] = Field(default_factory=lambda: list(DISPENSING_STATUSES), description="Dispensing confirmation status values.")
    lab_requisition_status: List[str] = Field(default_factory=lambda: list(REQUISITION_STATUSES), description="Lab requisition status values.")
    lab_result_status: List[str] = Field(default_factory=lambda: list(RESULT_STATUSES), description="Lab result status values.")
    sae_status: List[str] = Field(default_factory=lambda: list(SAE_STATUSES), description="SAE report status values (wire values; DRAFT is local-only).")
    sae_causality: List[str] = Field(default_factory=lambda: list(SAE_CAUSALITY), description="Site causality assessment values.")


def _default_organizations() -> List[Organization]:
    return [
        Organization(organization_id=SITE_ID, name="Riverbend Cancer Center", role="site"),
        Organization(organization_id=SPONSOR_ID, name="Helix Oncology Research", role="sponsor"),
        Organization(organization_id=IRB_ID, name="Riverbend Institutional Review Board", role="irb"),
        Organization(organization_id=CENTRAL_LAB_ID, name="NorthRiver Central Laboratory", role="central_lab"),
        Organization(organization_id=PHARMACY_ID, name="Riverbend Research Pharmacy", role="pharmacy"),
    ]


def _default_personnel() -> List[Investigator]:
    return [
        Investigator(
            investigator_id=PI_ID,
            name="Riverbend Site Investigator",
            role="principal_investigator",
        )
    ]


class ReferenceData(BaseModel):
    organizations: List[Organization] = Field(default_factory=_default_organizations, description="Network organizations known to the site.")
    protocol: ProtocolReference = Field(
        default_factory=lambda: ProtocolReference(
            protocol_id=PROTOCOL_ID,
            title=PROTOCOL_TITLE,
            phase="II",
            current_protocol_version=3,
            effective_date="2026-09-01",
            target_enrollment=24,
        ),
        description="Protocol ONC-2026-014 reference record.",
    )
    site_personnel: List[Investigator] = Field(default_factory=_default_personnel, description="Site investigators.")
    test_codes: List[str] = Field(default_factory=lambda: list(TEST_CODES), description="Central-lab test codes used on both sides of the handoff.")
    specimen_types: List[str] = Field(default_factory=lambda: list(SPECIMEN_TYPES), description="Specimen types used on both sides of the handoff.")
    visit_code_rule: str = Field(
        default="Non-empty protocol-defined string supplied by the site; no visit windows modeled.",
        description="Validation rule for visit_code.",
    )
    enums: Enumerations = Field(default_factory=Enumerations, description="Closed value lists used by validation.")


# ---------------------------------------------------------------------------
# Record models
# ---------------------------------------------------------------------------
class ReceivedProtocolActivation(BaseModel):
    record_key: str = Field(default="", description="Internal storage key '<activation_id>#<activation_version>'.")
    activation_id: str = Field(default="", description="Sponsor activation package identifier.")
    activation_version: int = Field(default=1, ge=1, description="Positive version within activation_id; highest is current.")
    protocol_id: str = Field(default="", description="Protocol identifier ONC-2026-014.")
    protocol_version: int = Field(default=1, ge=1, description="Sponsor protocol version covered by this activation.")
    sponsor_id: str = Field(default="", description="Sponsor identifier SPN-0042.")
    site_id: str = Field(default="", description="Receiving site identifier SITE-RB-03.")
    protocol_title: str = Field(default="", description="Protocol title exactly as received.")
    phase: Literal["I", "II", "III", "IV"] = Field(default="II", description="Protocol phase: I, II, III or IV.")
    effective_date: str = Field(default="", description="Protocol effective date in America/New_York.")
    target_enrollment: int = Field(default=0, ge=0, description="Planned enrollment count in persons.")
    status: Literal["ACTIVE", "SUSPENDED", "CLOSED"] = Field(default="ACTIVE", description="ACTIVE, SUSPENDED or CLOSED.")
    received_at: str = Field(default="", description="UTC timestamp when the site received the package.")


class SiteProtocolVersion(BaseModel):
    record_key: str = Field(default="", description="Internal storage key '<protocol_id>#<protocol_version>'.")
    protocol_id: str = Field(default="", description="Protocol identifier ONC-2026-014.")
    protocol_version: int = Field(default=1, ge=1, description="Processed protocol version.")
    activation_id: str = Field(default="", description="Activation package identifier relied on.")
    activation_version: int = Field(default=1, ge=1, description="Activation version relied on.")
    effective_date: str = Field(default="", description="Effective date from the relied-on activation.")
    target_enrollment: int = Field(default=0, ge=0, description="Target enrollment from the relied-on activation.")
    processed_at: str = Field(default="", description="UTC timestamp when this protocol version was processed or last updated.")


class ProtocolApplication(BaseModel):
    record_key: str = Field(default="", description="Internal storage key '<application_id>#<application_version>'.")
    application_id: str = Field(default="", description="Site-assigned IRB application identifier.")
    application_version: int = Field(default=1, ge=1, description="Positive version within application_id.")
    protocol_id: str = Field(default="", description="Protocol identifier ONC-2026-014.")
    protocol_version: int = Field(default=1, ge=1, description="Protocol version submitted to the IRB.")
    site_id: str = Field(default="", description="Site identifier SITE-RB-03.")
    principal_investigator_id: str = Field(default="", description="Principal investigator identifier INV-0027.")
    submission_date: str = Field(default="", description="Caller-selected submission date in America/New_York.")
    review_type: Literal["FULL_BOARD", "EXPEDITED", "EXEMPT"] = Field(default="FULL_BOARD", description="IRB review type.")
    status: Literal["DRAFT", "SUBMITTED", "WITHDRAWN"] = Field(default="DRAFT", description="DRAFT (local only), SUBMITTED or WITHDRAWN.")
    created_at: str = Field(default="", description="UTC timestamp when this application version was created.")
    exported_at: Optional[str] = Field(default=None, description="UTC timestamp when this version was exported; null for an unsent draft.")


class ReceivedIrbDecision(BaseModel):
    record_key: str = Field(default="", description="Internal storage key '<decision_id>#<decision_version>'.")
    decision_id: str = Field(default="", description="IRB decision identifier.")
    decision_version: int = Field(default=1, ge=1, description="Positive version within decision_id; corrections increment it.")
    application_id: str = Field(default="", description="IRB application identifier governed by this decision.")
    protocol_id: str = Field(default="", description="Protocol identifier ONC-2026-014.")
    protocol_version: int = Field(default=1, ge=1, description="Protocol version governed by this decision.")
    site_id: str = Field(default="", description="Site identifier SITE-RB-03.")
    decision: Literal["APPROVED", "CONDITIONAL", "DEFERRED", "DISAPPROVED"] = Field(default="APPROVED", description="IRB decision.")
    decision_date: str = Field(default="", description="IRB decision date in America/New_York.")
    expiration_date: str = Field(default="", description="IRB approval expiration date in America/New_York.")
    conditions: List[str] = Field(default_factory=list, description="Array of condition strings; empty when none.")
    status: Literal["CURRENT", "SUPERSEDED", "WITHDRAWN"] = Field(default="CURRENT", description="CURRENT, SUPERSEDED or WITHDRAWN.")
    received_at: str = Field(default="", description="UTC timestamp when the site imported this decision version.")


class Subject(BaseModel):
    record_key: str = Field(default="", description="Internal storage key '<subject_id>#<record_seq>'.")
    record_seq: int = Field(default=1, ge=1, description="Local record sequence for this subject identifier.")
    subject_id: str = Field(default="", description="Site-assigned subject identifier.")
    protocol_id: str = Field(default="", description="Protocol identifier ONC-2026-014.")
    protocol_version: int = Field(default=1, ge=1, description="Protocol version at screening or enrollment.")
    site_id: str = Field(default="", description="Site identifier SITE-RB-03.")
    application_id: str = Field(default="", description="IRB application whose approved decision authorizes this subject.")
    consent_date: str = Field(default="", description="Subject-signed consent date in America/New_York.")
    consent_form_version: str = Field(default="", description="Documented consent-form version.")
    eligibility_confirmed: bool = Field(default=False, description="Whether protocol criteria were documented as met.")
    screening_notes: str = Field(default="", description="Coordinator screening documentation.")
    enrollment_date: Optional[str] = Field(default=None, description="Enrollment date in America/New_York; null for SCREEN_FAILED.")
    status: Literal["SCREEN_FAILED", "ENROLLED", "WITHDRAWN", "COMPLETED", "VOID_ENROLLMENT"] = Field(
        default="ENROLLED", description="SCREEN_FAILED, ENROLLED, WITHDRAWN, COMPLETED or VOID_ENROLLMENT."
    )
    status_updated_at: str = Field(default="", description="UTC timestamp of the last status change.")
    created_at: str = Field(default="", description="UTC timestamp when the subject record was created.")


class LabRequisition(BaseModel):
    record_key: str = Field(default="", description="Internal storage key '<requisition_id>#<requisition_version>'.")
    requisition_id: str = Field(default="", description="Site-assigned central-lab requisition identifier.")
    requisition_version: int = Field(default=1, ge=1, description="Positive version within requisition_id.")
    protocol_id: str = Field(default="", description="Protocol identifier ONC-2026-014.")
    protocol_version: int = Field(default=1, ge=1, description="Protocol version for the ordered subject.")
    site_id: str = Field(default="", description="Site identifier SITE-RB-03.")
    subject_id: str = Field(default="", description="Enrolled subject identifier.")
    visit_code: str = Field(default="", description="Protocol-defined visit string.")
    collection_date: str = Field(default="", description="Planned collection date in America/New_York.")
    specimen_type: Literal["SERUM", "PLASMA", "WHOLE_BLOOD", "URINE", "TISSUE"] = Field(default="SERUM", description="Specimen type.")
    test_codes: List[str] = Field(default_factory=list, description="Non-empty subset of CBC, CMP, CA125.")
    status: Literal["SUBMITTED", "CANCELLED"] = Field(default="SUBMITTED", description="SUBMITTED or CANCELLED.")
    exported_at: str = Field(default="", description="UTC timestamp when this version was exported.")


class ReceivedLabResult(BaseModel):
    record_key: str = Field(default="", description="Internal storage key '<result_id>#<result_version>'.")
    result_id: str = Field(default="", description="Central-lab result identifier.")
    result_version: int = Field(default=1, ge=1, description="Positive version within result_id.")
    requisition_id: str = Field(default="", description="Requisition cited by this result.")
    protocol_id: str = Field(default="", description="Protocol identifier ONC-2026-014.")
    protocol_version: int = Field(default=1, ge=1, description="Protocol version matching the requisition.")
    subject_id: str = Field(default="", description="Subject identifier matching the requisition.")
    test_code: str = Field(default="", description="CBC, CMP or CA125; must have been ordered.")
    value: Union[int, float] = Field(default=0, description="Result value at the precision supplied by the laboratory.")
    unit: str = Field(default="", description="Result unit exactly as received.")
    reference_range: str = Field(default="", description="Reference range exactly as received.")
    collected_at: str = Field(default="", description="Specimen collection timestamp in ISO 8601 UTC.")
    resulted_at: str = Field(default="", description="Result timestamp in ISO 8601 UTC.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(default="FINAL", description="FINAL, CORRECTED or VOID.")
    received_at: str = Field(default="", description="UTC timestamp when the site imported this result version.")


class DispensingConfirmation(BaseModel):
    record_key: str = Field(default="", description="Internal storage key '<dispensing_id>#<dispensing_version>'.")
    dispensing_id: str = Field(default="", description="Pharmacy dispensing confirmation identifier.")
    dispensing_version: int = Field(default=1, ge=1, description="Positive version within dispensing_id.")
    protocol_id: str = Field(default="", description="Protocol identifier.")
    protocol_version: int = Field(default=1, ge=1, description="Protocol version matching the subject's enrollment.")
    site_id: str = Field(default="", description="Site identifier SITE-RB-03.")
    subject_id: str = Field(default="", description="Site subject identifier.")
    kit_id: str = Field(default="", description="Investigational drug kit identifier.")
    dispensed_at: str = Field(default="", description="Custody-transfer timestamp in ISO 8601 UTC.")
    dose_mg: float = Field(default=0.0, description="Dose in milligrams as supplied by the pharmacy.")
    quantity: int = Field(default=0, ge=0, description="Integer count of kits.")
    unit: str = Field(default="", description="Unit of quantity; kit.")
    status: Literal["DISPENSED", "RETURNED", "VOID"] = Field(default="DISPENSED", description="DISPENSED, RETURNED or VOID.")
    received_at: str = Field(default="", description="UTC timestamp when the site imported this dispensing version.")


class Transmission(BaseModel):
    recipient_id: str = Field(default="", description="Recipient organization identifier: SPN-0042 or IRB-RB-05.")
    report_version: int = Field(default=1, ge=1, description="SAE report version transmitted.")
    transmitted_at: str = Field(default="", description="UTC timestamp of the transmission.")


class SaeReport(BaseModel):
    record_key: str = Field(default="", description="Internal storage key '<sae_id>#<report_version>'.")
    sae_id: str = Field(default="", description="Site-assigned SAE report identifier.")
    report_version: int = Field(default=1, ge=1, description="Positive version within sae_id.")
    protocol_id: str = Field(default="", description="Protocol identifier ONC-2026-014.")
    protocol_version: int = Field(default=1, ge=1, description="Protocol version matching the subject's enrollment.")
    site_id: str = Field(default="", description="Site identifier SITE-RB-03.")
    subject_id: str = Field(default="", description="Site subject identifier.")
    event_term: str = Field(default="", description="Reported serious adverse event term.")
    onset_date: str = Field(default="", description="Event onset date in America/New_York.")
    awareness_date: str = Field(default="", description="Site awareness date in America/New_York.")
    severity: Literal["SERIOUS"] = Field(default="SERIOUS", description="Fixed to SERIOUS; only serious events use this path.")
    causality: Literal[
        "NOT_RELATED", "UNLIKELY_RELATED", "POSSIBLY_RELATED", "PROBABLY_RELATED", "RELATED"
    ] = Field(default="NOT_RELATED", description="Site causality assessment.")
    status: Literal["DRAFT", "SUBMITTED", "WITHDRAWN"] = Field(default="DRAFT", description="DRAFT (local only), SUBMITTED or WITHDRAWN.")
    created_at: str = Field(default="", description="UTC timestamp when this report version was created.")
    transmissions: List[Transmission] = Field(
        default_factory=list, description="Per-recipient ledger of this report version's transmissions."
    )


def _default_received_activations() -> Dict[str, ReceivedProtocolActivation]:
    record = ReceivedProtocolActivation(
        record_key="PA-2026-007#1",
        activation_id="PA-2026-007",
        activation_version=1,
        protocol_id=PROTOCOL_ID,
        protocol_version=3,
        sponsor_id=SPONSOR_ID,
        site_id=SITE_ID,
        protocol_title=PROTOCOL_TITLE,
        phase="II",
        effective_date="2026-09-01",
        target_enrollment=24,
        status="ACTIVE",
        received_at="2026-09-14T12:30:00Z",
    )
    return {record.record_key: record}


def _default_protocol_applications() -> Dict[str, ProtocolApplication]:
    record = ProtocolApplication(
        record_key="IRA-2026-044#1",
        application_id="IRA-2026-044",
        application_version=1,
        protocol_id=PROTOCOL_ID,
        protocol_version=3,
        site_id=SITE_ID,
        principal_investigator_id=PI_ID,
        submission_date="2026-09-14",
        review_type="FULL_BOARD",
        status="DRAFT",
        created_at="2026-09-14T13:00:00+00:00",
        exported_at=None,
    )
    return {record.record_key: record}


class MainModel(BaseModel):
    current_time: str = Field(default="2026-09-14T13:00:00+00:00", description="Current instant in ISO 8601 UTC; the runtime advances it.")
    received_activations: Dict[str, ReceivedProtocolActivation] = Field(
        default_factory=_default_received_activations, description="Received sponsor activation package versions keyed by '<activation_id>#<activation_version>'."
    )
    site_protocol_versions: Dict[str, SiteProtocolVersion] = Field(
        default_factory=dict, description="Site protocol authority keys '<protocol_id>#<protocol_version>'."
    )
    protocol_applications: Dict[str, ProtocolApplication] = Field(
        default_factory=_default_protocol_applications, description="IRB application versions keyed by '<application_id>#<application_version>'."
    )
    irb_decisions: Dict[str, ReceivedIrbDecision] = Field(
        default_factory=dict, description="Received IRB decision versions keyed by '<decision_id>#<decision_version>'."
    )
    subjects: Dict[str, Subject] = Field(default_factory=dict, description="Site subject records keyed by '<subject_id>#<record_seq>'.")
    lab_requisitions: Dict[str, LabRequisition] = Field(
        default_factory=dict, description="Outbound lab requisition versions keyed by '<requisition_id>#<requisition_version>'."
    )
    lab_results: Dict[str, ReceivedLabResult] = Field(
        default_factory=dict, description="Received lab result versions keyed by '<result_id>#<result_version>'."
    )
    dispensing_confirmations: Dict[str, DispensingConfirmation] = Field(
        default_factory=dict, description="Received dispensing confirmation versions keyed by '<dispensing_id>#<dispensing_version>'."
    )
    sae_reports: Dict[str, SaeReport] = Field(default_factory=dict, description="SAE report versions keyed by '<sae_id>#<report_version>'.")
    application_seq: int = Field(default=44, ge=0, description="Last allocated IRB application numeric suffix.")
    sae_seq: int = Field(default=0, ge=0, description="Last allocated SAE report numeric suffix.")
    reference_data: ReferenceData = Field(default_factory=ReferenceData, description="Static reference records and closed value lists.")


AUTHORING_POLICY = {
    "seed": [
        "/received_activations",
        "/site_protocol_versions",
        "/protocol_applications",
        "/irb_decisions",
        "/subjects",
        "/lab_requisitions",
        "/lab_results",
        "/dispensing_confirmations",
        "/sae_reports",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/reference_data",
        "/application_seq",
        "/sae_seq",
        "/received_activations/*/activation_id",
        "/received_activations/*/activation_version",
        "/received_activations/*/received_at",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored states whose records cite missing or mismatched prerequisites."""
    if mode == "advance":
        return

    after = after or {}
    activations = {}
    for row in (after.get("received_activations") or {}).values():
        activations[(row.get("activation_id"), row.get("activation_version"))] = row

    for key, row in (after.get("site_protocol_versions") or {}).items():
        ref = (row.get("activation_id"), row.get("activation_version"))
        if ref not in activations:
            raise ValueError(
                f"site_protocol_versions[{key}] cites activation {ref[0]} v{ref[1]} which is not present in "
                f"received_activations; author that received activation version first."
            )

    applications = {}
    for row in (after.get("protocol_applications") or {}).values():
        applications[row.get("application_id")] = row

    for key, row in (after.get("irb_decisions") or {}).items():
        app = applications.get(row.get("application_id"))
        if app is None:
            raise ValueError(
                f"irb_decisions[{key}] cites application_id {row.get('application_id')} which is not present in "
                f"protocol_applications; author the application version first."
            )
        if app.get("protocol_version") != row.get("protocol_version"):
            raise ValueError(
                f"irb_decisions[{key}] protocol_version {row.get('protocol_version')} does not match application "
                f"{row.get('application_id')} protocol_version {app.get('protocol_version')}."
            )

    subject_rows = {}
    for key, row in (after.get("subjects") or {}).items():
        subject_rows.setdefault(row.get("subject_id"), []).append(row)
        app = applications.get(row.get("application_id"))
        if app is None:
            raise ValueError(
                f"subjects[{key}] cites application_id {row.get('application_id')} which is not present in "
                f"protocol_applications."
            )
        if app.get("protocol_version") != row.get("protocol_version"):
            raise ValueError(
                f"subjects[{key}] protocol_version {row.get('protocol_version')} does not match application "
                f"{row.get('application_id')} protocol_version {app.get('protocol_version')}."
            )

    def check_subject(key: str, collection: str, row: dict) -> None:
        rows = subject_rows.get(row.get("subject_id"))
        if not rows:
            raise ValueError(
                f"{collection}[{key}] cites subject_id {row.get('subject_id')} which is not present in subjects."
            )
        if not any(s.get("protocol_version") == row.get("protocol_version") for s in rows):
            raise ValueError(
                f"{collection}[{key}] protocol_version {row.get('protocol_version')} does not match any record for "
                f"subject {row.get('subject_id')}."
            )

    for key, row in (after.get("lab_requisitions") or {}).items():
        check_subject(key, "lab_requisitions", row)

    requisitions = {}
    for row in (after.get("lab_requisitions") or {}).values():
        requisitions.setdefault(row.get("requisition_id"), []).append(row)

    for key, row in (after.get("lab_results") or {}).items():
        rows = requisitions.get(row.get("requisition_id"))
        if not rows:
            raise ValueError(
                f"lab_results[{key}] cites requisition_id {row.get('requisition_id')} which is not present in "
                f"lab_requisitions."
            )
        if not any(
            r.get("protocol_version") == row.get("protocol_version") and r.get("subject_id") == row.get("subject_id")
            for r in rows
        ):
            raise ValueError(
                f"lab_results[{key}] protocol_version {row.get('protocol_version')} / subject_id "
                f"{row.get('subject_id')} do not match requisition {row.get('requisition_id')}."
            )

    for key, row in (after.get("dispensing_confirmations") or {}).items():
        check_subject(key, "dispensing_confirmations", row)

    for key, row in (after.get("sae_reports") or {}).items():
        check_subject(key, "sae_reports", row)


DATABASE_SCHEMA = [
    Organization,
    ProtocolReference,
    Investigator,
    Enumerations,
    ReferenceData,
    ReceivedProtocolActivation,
    SiteProtocolVersion,
    ProtocolApplication,
    ReceivedIrbDecision,
    Subject,
    LabRequisition,
    ReceivedLabResult,
    DispensingConfirmation,
    Transmission,
    SaeReport,
    MainModel,
]


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class RiverbendOncologyResearch:
    """Site-side oncology research coordinator console for Riverbend Cancer Center."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- infrastructure ----------------------------------------------------
    def _apply(self, mutate) -> None:
        candidate = self.config.model_copy(deep=True)
        mutate(candidate)
        self.config = MainModel.model_validate(candidate.model_dump())

    def _now(self) -> str:
        return self.config.current_time

    def _current_datetime(self) -> datetime:
        return _parse_ts(self.config.current_time, "current_time")

    def _current_date(self) -> date:
        return self._current_datetime().astimezone(NY).date()

    # -- lookups -----------------------------------------------------------
    def _max_activation_version(self, activation_id: str) -> int:
        versions = [
            r.activation_version for r in self.config.received_activations.values() if r.activation_id == activation_id
        ]
        return max(versions) if versions else 0

    def _find_activation(self, activation_id: str, activation_version: int) -> ReceivedProtocolActivation:
        record = self.config.received_activations.get(f"{activation_id}#{activation_version}")
        if record is None:
            raise _Refusal(
                "activation_not_received",
                f"Activation {activation_id} v{activation_version} has not been received by {SITE_ID}.",
                "activation_id",
            )
        return record

    def _spv(self, protocol_id: str, protocol_version: int) -> Optional[SiteProtocolVersion]:
        return self.config.site_protocol_versions.get(f"{protocol_id}#{protocol_version}")

    def _highest_processed_version(self, protocol_id: str) -> Optional[int]:
        versions = [
            r.protocol_version for r in self.config.site_protocol_versions.values() if r.protocol_id == protocol_id
        ]
        return max(versions) if versions else None

    def _activation_status_for(self, spv: Optional[SiteProtocolVersion]) -> Optional[str]:
        if spv is None:
            return None
        source = self.config.received_activations.get(f"{spv.activation_id}#{spv.activation_version}")
        if source is None:
            return None
        return source.status

    def _application_versions(self, application_id: str) -> List[ProtocolApplication]:
        return sorted(
            (r for r in self.config.protocol_applications.values() if r.application_id == application_id),
            key=lambda r: r.application_version,
        )

    def _current_application(self, application_id: str) -> Optional[ProtocolApplication]:
        versions = self._application_versions(application_id)
        return versions[-1] if versions else None

    def _max_application_version(self, application_id: str) -> int:
        return max((r.application_version for r in self._application_versions(application_id)), default=0)

    def _decision_records(self, application_id: str) -> List[ReceivedIrbDecision]:
        return [r for r in self.config.irb_decisions.values() if r.application_id == application_id]

    def _current_decision(self, application_id: str) -> Optional[ReceivedIrbDecision]:
        records = self._decision_records(application_id)
        if not records:
            return None
        latest_by_id: Dict[str, ReceivedIrbDecision] = {}
        for record in records:
            held = latest_by_id.get(record.decision_id)
            if held is None or record.decision_version > held.decision_version:
                latest_by_id[record.decision_id] = record
        return max(latest_by_id.values(), key=lambda r: (r.decision_date, r.decision_version, r.decision_id))

    def _max_decision_version(self, decision_id: str) -> int:
        return max(
            (r.decision_version for r in self.config.irb_decisions.values() if r.decision_id == decision_id),
            default=0,
        )

    def _subject_records(self, subject_id: str) -> List[Subject]:
        return sorted(
            (r for r in self.config.subjects.values() if r.subject_id == subject_id),
            key=lambda r: r.record_seq,
        )

    def _latest_subject(self, subject_id: str) -> Optional[Subject]:
        records = self._subject_records(subject_id)
        return records[-1] if records else None

    def _requisition_versions(self, requisition_id: str) -> List[LabRequisition]:
        return sorted(
            (r for r in self.config.lab_requisitions.values() if r.requisition_id == requisition_id),
            key=lambda r: r.requisition_version,
        )

    def _current_requisition(self, requisition_id: str) -> Optional[LabRequisition]:
        versions = self._requisition_versions(requisition_id)
        return versions[-1] if versions else None

    def _results_for(self, requisition_id: str) -> List[ReceivedLabResult]:
        return [r for r in self.config.lab_results.values() if r.requisition_id == requisition_id]

    def _max_result_version(self, result_id: str) -> int:
        return max(
            (r.result_version for r in self.config.lab_results.values() if r.result_id == result_id), default=0
        )

    def _max_dispensing_version(self, dispensing_id: str) -> int:
        return max(
            (
                r.dispensing_version
                for r in self.config.dispensing_confirmations.values()
                if r.dispensing_id == dispensing_id
            ),
            default=0,
        )

    def _sae_versions(self, sae_id: str) -> List[SaeReport]:
        return sorted(
            (r for r in self.config.sae_reports.values() if r.sae_id == sae_id),
            key=lambda r: r.report_version,
        )

    def _current_sae(self, sae_id: str) -> Optional[SaeReport]:
        versions = self._sae_versions(sae_id)
        return versions[-1] if versions else None

    def _consumed_capacity(self, protocol_id: str, protocol_version: int) -> int:
        return sum(
            1
            for r in self.config.subjects.values()
            if r.protocol_id == protocol_id
            and r.protocol_version == protocol_version
            and r.status in CAPACITY_STATUSES
        )

    def _target_for(self, protocol_id: str, protocol_version: int) -> int:
        spv = self._spv(protocol_id, protocol_version)
        if spv is not None:
            return spv.target_enrollment
        candidates = [
            r.target_enrollment
            for r in self.config.received_activations.values()
            if r.protocol_id == protocol_id and r.protocol_version == protocol_version
        ]
        if candidates:
            return max(candidates)
        return self.config.reference_data.protocol.target_enrollment

    def _remaining_capacity(self, protocol_id: str, protocol_version: int) -> int:
        return max(0, self._target_for(protocol_id, protocol_version) - self._consumed_capacity(protocol_id, protocol_version))

    def _next_application_id(self, state: MainModel) -> str:
        taken = {r.application_id for r in state.protocol_applications.values()}
        seq = state.application_seq
        year = self._current_date().year
        while True:
            seq += 1
            candidate = f"IRA-{year}-{seq:03d}"
            if candidate not in taken:
                state.application_seq = seq
                return candidate

    def _next_sae_id(self, state: MainModel) -> str:
        taken = {r.sae_id for r in state.sae_reports.values()}
        seq = state.sae_seq
        year = self._current_date().year
        while True:
            seq += 1
            candidate = f"SAE-{year}-{seq:04d}"
            if candidate not in taken:
                state.sae_seq = seq
                return candidate

    # -- enrollment gate ---------------------------------------------------
    def _eligibility_checks(
        self,
        protocol_id: str,
        protocol_version: int,
        application_id: str,
        enrollment_date: str,
        consent_date: str,
        consent_form_version: str,
        eligibility_confirmed: bool,
    ):
        today = self._current_date()
        enrollment_dt = _parse_date(enrollment_date, "enrollment_date")
        consent_dt = _parse_date(consent_date, "consent_date")
        checks: List[dict] = []

        spv = self._spv(protocol_id, protocol_version)
        highest = self._highest_processed_version(protocol_id)
        spv_ok = spv is not None and highest is not None and spv.protocol_version == highest
        if spv is None:
            detail = f"Protocol {protocol_id} v{protocol_version} has not been processed from a received activation."
        elif not spv_ok:
            detail = (
                f"Protocol {protocol_id} v{protocol_version} is not the current processed site version "
                f"(current: v{highest})."
            )
        else:
            detail = f"Processed site version v{protocol_version} from {spv.activation_id} v{spv.activation_version}."
        checks.append({"name": "site_protocol_version", "passed": spv_ok, "detail": detail})

        activation_status = self._activation_status_for(spv)
        checks.append(
            {
                "name": "activation_status",
                "passed": activation_status == "ACTIVE",
                "detail": (
                    f"Relied-on activation status is {activation_status}; enrollment requires ACTIVE."
                    if activation_status is not None
                    else "No processed activation is available, so no activation status applies."
                ),
            }
        )

        versions = self._application_versions(application_id)
        has_submitted = any(v.status == "SUBMITTED" for v in versions)
        has_withdrawn = any(v.status == "WITHDRAWN" for v in versions)
        app_ok = has_submitted and not has_withdrawn
        if not versions:
            detail = f"Application {application_id} is unknown to the site."
        elif has_withdrawn:
            detail = f"Application {application_id} has a WITHDRAWN version, so it authorizes nothing."
        elif not has_submitted:
            detail = f"Application {application_id} has no SUBMITTED version."
        else:
            detail = f"Application {application_id} has a SUBMITTED version and no WITHDRAWN version."
        checks.append({"name": "protocol_application", "passed": app_ok, "detail": detail})

        decision = self._current_decision(application_id)
        decision_ok = (
            decision is not None
            and decision.status == "CURRENT"
            and decision.decision == "APPROVED"
            and decision.protocol_version == protocol_version
        )
        if decision is None:
            detail = f"No IRB decision has been received for application {application_id}."
        elif not decision_ok:
            detail = (
                f"Current decision {decision.decision_id} v{decision.decision_version} is {decision.decision} with "
                f"status {decision.status} for protocol v{decision.protocol_version}; only CURRENT APPROVED "
                f"decisions for v{protocol_version} authorize enrollment."
            )
        else:
            detail = f"Current decision {decision.decision_id} v{decision.decision_version} is APPROVED and CURRENT."
        checks.append({"name": "irb_decision", "passed": decision_ok, "detail": detail})

        window_ok = False
        if decision_ok:
            window_ok = _parse_date(decision.decision_date, "decision_date") <= enrollment_dt < _parse_date(
                decision.expiration_date, "expiration_date"
            )
            detail = (
                f"enrollment_date {enrollment_date} must fall on or after decision_date {decision.decision_date} and "
                f"before expiration_date {decision.expiration_date}."
            )
        else:
            detail = "No authorizing IRB decision is in force, so the enrollment window cannot be evaluated."
        checks.append({"name": "decision_window", "passed": window_ok, "detail": detail})

        effective_ok = spv is not None and enrollment_dt >= _parse_date(spv.effective_date, "effective_date")
        date_ok = effective_ok and enrollment_dt <= today
        if spv is None:
            detail = "No processed site protocol version, so no effective date applies."
        else:
            detail = (
                f"enrollment_date {enrollment_date} must be on or after the protocol effective date {spv.effective_date} "
                f"and not after the current date {today.isoformat()} in America/New_York."
            )
        checks.append({"name": "enrollment_date", "passed": date_ok, "detail": detail})

        consent_ok = consent_dt <= enrollment_dt and consent_dt <= today and bool(consent_form_version.strip())
        checks.append(
            {
                "name": "consent",
                "passed": consent_ok,
                "detail": (
                    f"Written consent dated {consent_date} with form version {consent_form_version!r} must be signed on "
                    f"or before enrollment_date {enrollment_date} and not after the current date {today.isoformat()}."
                ),
            }
        )

        checks.append(
            {
                "name": "eligibility_confirmed",
                "passed": eligibility_confirmed is True,
                "detail": "Protocol inclusion and exclusion criteria must be documented as met before enrollment.",
            }
        )

        remaining = self._remaining_capacity(protocol_id, protocol_version)
        checks.append(
            {
                "name": "capacity",
                "passed": remaining > 0,
                "detail": (
                    f"{self._consumed_capacity(protocol_id, protocol_version)} of "
                    f"{self._target_for(protocol_id, protocol_version)} enrollment slots for v{protocol_version} are "
                    f"consumed; {remaining} remain."
                ),
            }
        )
        return checks, remaining, today

    # -- serializers -------------------------------------------------------
    def _activation_view(self, r: ReceivedProtocolActivation) -> dict:
        return {
            "activation_id": r.activation_id,
            "activation_version": r.activation_version,
            "protocol_id": r.protocol_id,
            "protocol_version": r.protocol_version,
            "sponsor_id": r.sponsor_id,
            "site_id": r.site_id,
            "protocol_title": r.protocol_title,
            "phase": r.phase,
            "effective_date": r.effective_date,
            "target_enrollment": r.target_enrollment,
            "status": r.status,
            "received_at": r.received_at,
            "is_current": r.activation_version == self._max_activation_version(r.activation_id),
        }

    def _spv_view(self, r: SiteProtocolVersion) -> dict:
        return {
            "protocol_id": r.protocol_id,
            "protocol_version": r.protocol_version,
            "activation_id": r.activation_id,
            "activation_version": r.activation_version,
            "effective_date": r.effective_date,
            "target_enrollment": r.target_enrollment,
            "processed_at": r.processed_at,
            "activation_status": self._activation_status_for(r),
            "is_current": r.protocol_version == self._highest_processed_version(r.protocol_id),
        }

    def _application_view(self, r: ProtocolApplication) -> dict:
        return {
            "application_id": r.application_id,
            "application_version": r.application_version,
            "protocol_id": r.protocol_id,
            "protocol_version": r.protocol_version,
            "site_id": r.site_id,
            "principal_investigator_id": r.principal_investigator_id,
            "submission_date": r.submission_date,
            "review_type": r.review_type,
            "status": r.status,
            "created_at": r.created_at,
            "exported_at": r.exported_at,
            "is_current": r.application_version == self._max_application_version(r.application_id),
        }

    def _application_wire(self, r: ProtocolApplication) -> dict:
        return {
            "application_id": r.application_id,
            "application_version": r.application_version,
            "protocol_id": r.protocol_id,
            "protocol_version": r.protocol_version,
            "site_id": r.site_id,
            "principal_investigator_id": r.principal_investigator_id,
            "submission_date": r.submission_date,
            "review_type": r.review_type,
            "status": r.status,
        }

    def _decision_view(self, r: ReceivedIrbDecision) -> dict:
        today = self._current_date()
        current = r.decision_version == self._max_decision_version(r.decision_id)
        effective = (
            current
            and r.status == "CURRENT"
            and r.decision == "APPROVED"
            and _parse_date(r.decision_date, "decision_date") <= today < _parse_date(r.expiration_date, "expiration_date")
        )
        return {
            "decision_id": r.decision_id,
            "decision_version": r.decision_version,
            "application_id": r.application_id,
            "protocol_id": r.protocol_id,
            "protocol_version": r.protocol_version,
            "site_id": r.site_id,
            "decision": r.decision,
            "decision_date": r.decision_date,
            "expiration_date": r.expiration_date,
            "conditions": list(r.conditions),
            "status": r.status,
            "received_at": r.received_at,
            "is_current_version": current,
            "is_effective_approval": effective,
        }

    def _subject_view(self, r: Subject) -> dict:
        return {
            "subject_id": r.subject_id,
            "protocol_id": r.protocol_id,
            "protocol_version": r.protocol_version,
            "site_id": r.site_id,
            "application_id": r.application_id,
            "consent_date": r.consent_date,
            "consent_form_version": r.consent_form_version,
            "eligibility_confirmed": r.eligibility_confirmed,
            "screening_notes": r.screening_notes,
            "enrollment_date": r.enrollment_date,
            "status": r.status,
            "status_updated_at": r.status_updated_at,
            "created_at": r.created_at,
        }

    def _requisition_view(self, r: LabRequisition) -> dict:
        return {
            "requisition_id": r.requisition_id,
            "requisition_version": r.requisition_version,
            "protocol_id": r.protocol_id,
            "protocol_version": r.protocol_version,
            "site_id": r.site_id,
            "subject_id": r.subject_id,
            "visit_code": r.visit_code,
            "collection_date": r.collection_date,
            "specimen_type": r.specimen_type,
            "test_codes": list(r.test_codes),
            "status": r.status,
            "exported_at": r.exported_at,
            "is_current": r.requisition_version
            == max((x.requisition_version for x in self._requisition_versions(r.requisition_id)), default=0),
        }

    def _requisition_wire(self, r: LabRequisition) -> dict:
        return {
            "requisition_id": r.requisition_id,
            "requisition_version": r.requisition_version,
            "protocol_id": r.protocol_id,
            "protocol_version": r.protocol_version,
            "site_id": r.site_id,
            "subject_id": r.subject_id,
            "visit_code": r.visit_code,
            "collection_date": r.collection_date,
            "specimen_type": r.specimen_type,
            "test_codes": list(r.test_codes),
            "status": r.status,
        }

    def _result_view(self, r: ReceivedLabResult) -> dict:
        return {
            "result_id": r.result_id,
            "result_version": r.result_version,
            "requisition_id": r.requisition_id,
            "protocol_id": r.protocol_id,
            "protocol_version": r.protocol_version,
            "subject_id": r.subject_id,
            "test_code": r.test_code,
            "value": r.value,
            "unit": r.unit,
            "reference_range": r.reference_range,
            "collected_at": r.collected_at,
            "resulted_at": r.resulted_at,
            "status": r.status,
            "received_at": r.received_at,
            "is_current_version": r.result_version == self._max_result_version(r.result_id),
        }

    def _dispensing_view(self, r: DispensingConfirmation) -> dict:
        return {
            "dispensing_id": r.dispensing_id,
            "dispensing_version": r.dispensing_version,
            "protocol_id": r.protocol_id,
            "protocol_version": r.protocol_version,
            "site_id": r.site_id,
            "subject_id": r.subject_id,
            "kit_id": r.kit_id,
            "dispensed_at": r.dispensed_at,
            "dose_mg": r.dose_mg,
            "quantity": r.quantity,
            "unit": r.unit,
            "status": r.status,
            "received_at": r.received_at,
            "is_current_version": r.dispensing_version == self._max_dispensing_version(r.dispensing_id),
        }

    def _sae_view(self, r: SaeReport) -> dict:
        return {
            "sae_id": r.sae_id,
            "report_version": r.report_version,
            "protocol_id": r.protocol_id,
            "protocol_version": r.protocol_version,
            "site_id": r.site_id,
            "subject_id": r.subject_id,
            "event_term": r.event_term,
            "onset_date": r.onset_date,
            "awareness_date": r.awareness_date,
            "severity": r.severity,
            "causality": r.causality,
            "status": r.status,
            "created_at": r.created_at,
            "transmissions": [
                {
                    "recipient_id": t.recipient_id,
                    "report_version": t.report_version,
                    "transmitted_at": t.transmitted_at,
                }
                for t in r.transmissions
            ],
            "is_current": r.report_version == max((x.report_version for x in self._sae_versions(r.sae_id)), default=0),
            "elapsed_days_since_awareness": (self._current_date() - _parse_date(r.awareness_date, "awareness_date")).days,
        }

    def _sae_wire(self, r: SaeReport) -> dict:
        return {
            "sae_id": r.sae_id,
            "report_version": r.report_version,
            "protocol_id": r.protocol_id,
            "protocol_version": r.protocol_version,
            "site_id": r.site_id,
            "subject_id": r.subject_id,
            "event_term": r.event_term,
            "onset_date": r.onset_date,
            "awareness_date": r.awareness_date,
            "severity": r.severity,
            "causality": r.causality,
            "status": r.status,
        }

    # -- handoff: inbound activation ---------------------------------------
    @tool
    def import_protocol_activation(
        self,
        activation_id: str,
        activation_version: int,
        protocol_id: str,
        protocol_version: int,
        sponsor_id: str,
        site_id: str,
        protocol_title: str,
        phase: Literal["I", "II", "III", "IV"],
        effective_date: str,
        target_enrollment: int,
        status: Literal["ACTIVE", "SUSPENDED", "CLOSED"],
    ) -> dict:
        """Receive a sponsor protocol activation package verbatim for this site.

        Stores one immutable activation version; receipt alone creates no site protocol authority (use
        process_protocol_activation). Refuses an activation_id plus activation_version already held, and enforces
        version 1 then max+1 for the same activation_id.

        Args:
            activation_id: Sponsor activation package identifier, e.g. PA-2026-007.
            activation_version: Positive version within activation_id; must be 1 or the next version.
            protocol_id: Protocol identifier; must be ONC-2026-014.
            protocol_version: Sponsor protocol version covered by this package.
            sponsor_id: Sponsor identifier; must be SPN-0042.
            site_id: Receiving site identifier; must be SITE-RB-03.
            protocol_title: Protocol title exactly as received.
            phase: Protocol phase, one of I, II, III, IV.
            effective_date: Protocol effective date in America/New_York as YYYY-MM-DD.
            target_enrollment: Planned enrollment count in persons; must be greater than 0.
            status: ACTIVE, SUSPENDED or CLOSED.

        Returns:
            The stored wire keys plus received_at and is_current; refusals return {"error": {code, message, field}}.
        """
        try:
            activation_id = _require_str(activation_id, "activation_id")
            activation_version = _require_int(activation_version, "activation_version", 1)
            protocol_id = _require_str(protocol_id, "protocol_id")
            protocol_version = _require_int(protocol_version, "protocol_version", 1)
            sponsor_id = _require_str(sponsor_id, "sponsor_id")
            site_id = _require_str(site_id, "site_id")
            protocol_title = _require_str(protocol_title, "protocol_title")
            target_enrollment = _require_int(target_enrollment, "target_enrollment", 1)
            _parse_date(effective_date, "effective_date")
            if protocol_id != PROTOCOL_ID:
                raise _Refusal("protocol_mismatch", f"protocol_id must be {PROTOCOL_ID}; received {protocol_id!r}.", "protocol_id")
            if sponsor_id != SPONSOR_ID:
                raise _Refusal("sponsor_mismatch", f"sponsor_id must be {SPONSOR_ID}; received {sponsor_id!r}.", "sponsor_id")
            if site_id != SITE_ID:
                raise _Refusal("site_mismatch", f"site_id must be {SITE_ID}; received {site_id!r}.", "site_id")
            if phase not in PHASES:
                raise _Refusal("invalid_phase", f"phase must be one of {list(PHASES)}; received {phase!r}.", "phase")
            if status not in ACTIVATION_STATUSES:
                raise _Refusal(
                    "invalid_status",
                    f"status must be one of {list(ACTIVATION_STATUSES)}; received {status!r}.",
                    "status",
                )
            key = f"{activation_id}#{activation_version}"
            if key in self.config.received_activations:
                raise _Refusal(
                    "duplicate_activation_version",
                    f"Activation {activation_id} v{activation_version} is already held; received versions are immutable.",
                    "activation_version",
                )
            expected = self._max_activation_version(activation_id) + 1
            if activation_version != expected:
                raise _Refusal(
                    "activation_version_out_of_sequence",
                    f"Activation {activation_id} expects version {expected} next; received {activation_version}.",
                    "activation_version",
                )
            record = ReceivedProtocolActivation(
                record_key=key,
                activation_id=activation_id,
                activation_version=activation_version,
                protocol_id=protocol_id,
                protocol_version=protocol_version,
                sponsor_id=sponsor_id,
                site_id=site_id,
                protocol_title=protocol_title,
                phase=phase,
                effective_date=effective_date,
                target_enrollment=target_enrollment,
                status=status,
                received_at=self._now(),
            )

            def mutate(state: MainModel) -> None:
                state.received_activations[key] = record

            self._apply(mutate)
            return self._activation_view(self.config.received_activations[key])
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # noqa: BLE001 - controlled refusal, state unchanged
            return {"error": {"code": "invalid_request", "message": str(exc)}}

    @tool
    def process_protocol_activation(self, activation_id: str, activation_version: int) -> dict:
        """Turn a received activation version into the site's protocol-version authority.

        Creates the site protocol version the first time a protocol_version is processed, or updates it when a newer
        activation version of the same activation_id corrects an already-processed protocol_version. Refuses an
        unreceived version, a different activation_id for an already-processed protocol_version, a same-or-lower
        version, and a protocol_version lower than one already processed.

        Args:
            activation_id: Received activation identifier, e.g. PA-2026-007.
            activation_version: Received activation version to process.

        Returns:
            The site protocol version with derived activation_status and is_current; refusals return an error envelope.
        """
        try:
            activation_id = _require_str(activation_id, "activation_id")
            activation_version = _require_int(activation_version, "activation_version", 1)
            source = self._find_activation(activation_id, activation_version)
            protocol_id = source.protocol_id
            protocol_version = source.protocol_version
            key = f"{protocol_id}#{protocol_version}"
            highest = self._highest_processed_version(protocol_id)
            if highest is not None and highest > protocol_version:
                raise _Refusal(
                    "higher_protocol_version_processed",
                    f"Protocol {protocol_id} v{highest} is already processed; a later protocol_version is required for "
                    f"a new activation package, so v{protocol_version} cannot become current.",
                    "protocol_version",
                )
            existing = self.config.site_protocol_versions.get(key)
            if existing is not None:
                if existing.activation_id != activation_id:
                    raise _Refusal(
                        "activation_id_mismatch",
                        f"Protocol {protocol_id} v{protocol_version} was processed from activation "
                        f"{existing.activation_id}; a different activation_id {activation_id} cannot replace it.",
                        "activation_id",
                    )
                if activation_version <= existing.activation_version:
                    raise _Refusal(
                        "activation_version_not_newer",
                        f"Protocol {protocol_id} v{protocol_version} already relies on activation {activation_id} "
                        f"v{existing.activation_version}; only a higher activation_version updates it.",
                        "activation_version",
                    )
            record = SiteProtocolVersion(
                record_key=key,
                protocol_id=protocol_id,
                protocol_version=protocol_version,
                activation_id=activation_id,
                activation_version=activation_version,
                effective_date=source.effective_date,
                target_enrollment=source.target_enrollment,
                processed_at=self._now(),
            )

            def mutate(state: MainModel) -> None:
                state.site_protocol_versions[key] = record

            self._apply(mutate)
            return self._spv_view(self.config.site_protocol_versions[key])
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "invalid_request", "message": str(exc)}}

    @tool
    def save_protocol_application_draft(
        self,
        protocol_id: str,
        protocol_version: int,
        principal_investigator_id: str,
        submission_date: str,
        review_type: Literal["FULL_BOARD", "EXPEDITED", "EXEMPT"],
        application_id: Optional[str] = None,
    ) -> dict:
        """Create or update an unsent IRB application draft for this site.

        Omitting application_id allocates a new application identifier at version 1. Supplying one updates its current
        DRAFT in place, or creates the next version as a correction draft when the current version is SUBMITTED. A
        correction draft cannot change protocol_id or protocol_version; a new protocol_version needs a new
        application_id. Nothing is sent to the IRB by this tool.

        Args:
            protocol_id: Protocol identifier; must be ONC-2026-014.
            protocol_version: Positive protocol version submitted to the IRB.
            principal_investigator_id: Principal investigator identifier; must be INV-0027.
            submission_date: Caller-selected submission date in America/New_York as YYYY-MM-DD; not in the future.
            review_type: FULL_BOARD, EXPEDITED or EXEMPT.
            application_id: Existing application identifier to update; omit to create a new application draft.

        Returns:
            The full draft record including is_current; refusals return an error envelope.
        """
        try:
            protocol_id = _require_str(protocol_id, "protocol_id")
            protocol_version = _require_int(protocol_version, "protocol_version", 1)
            principal_investigator_id = _require_str(principal_investigator_id, "principal_investigator_id")
            submission = _parse_date(submission_date, "submission_date")
            if protocol_id != PROTOCOL_ID:
                raise _Refusal("protocol_mismatch", f"protocol_id must be {PROTOCOL_ID}; received {protocol_id!r}.", "protocol_id")
            if principal_investigator_id != PI_ID:
                raise _Refusal(
                    "invalid_principal_investigator",
                    f"principal_investigator_id must be {PI_ID}; received {principal_investigator_id!r}.",
                    "principal_investigator_id",
                )
            if review_type not in REVIEW_TYPES:
                raise _Refusal("invalid_review_type", f"review_type must be one of {list(REVIEW_TYPES)}; received {review_type!r}.", "review_type")
            today = self._current_date()
            if submission > today:
                raise _Refusal(
                    "submission_date_in_future",
                    f"submission_date {submission_date} is after the current date {today.isoformat()} in America/New_York.",
                    "submission_date",
                )

            if application_id is None:
                def allocate(state: MainModel):
                    new_id = self._next_application_id(state)
                    record = ProtocolApplication(
                        record_key=f"{new_id}#1",
                        application_id=new_id,
                        application_version=1,
                        protocol_id=protocol_id,
                        protocol_version=protocol_version,
                        site_id=SITE_ID,
                        principal_investigator_id=principal_investigator_id,
                        submission_date=submission_date,
                        review_type=review_type,
                        status="DRAFT",
                        created_at=self._now(),
                        exported_at=None,
                    )
                    state.protocol_applications[record.record_key] = record
                    return record

                holder = {}
                self._apply(lambda state: holder.setdefault("record", allocate(state)))
                record = holder["record"]
                return self._application_view(record)

            application_id = _require_str(application_id, "application_id")
            versions = self._application_versions(application_id)
            if not versions:
                raise _Refusal("unknown_application", f"Application {application_id} is unknown to the site.", "application_id")
            current = versions[-1]
            if current.status == "WITHDRAWN":
                raise _Refusal(
                    "application_withdrawn",
                    f"Application {application_id} v{current.application_version} is WITHDRAWN and terminal.",
                    "application_id",
                )
            if current.protocol_id != protocol_id or current.protocol_version != protocol_version:
                raise _Refusal(
                    "protocol_version_change_requires_new_application",
                    f"Application {application_id} covers {current.protocol_id} v{current.protocol_version}; a new "
                    f"protocol_id or protocol_version requires a new application_id.",
                    "protocol_version",
                )
            in_place = current.status == "DRAFT"
            version = current.application_version if in_place else current.application_version + 1
            record = ProtocolApplication(
                record_key=f"{application_id}#{version}",
                application_id=application_id,
                application_version=version,
                protocol_id=protocol_id,
                protocol_version=protocol_version,
                site_id=SITE_ID,
                principal_investigator_id=principal_investigator_id,
                submission_date=submission_date,
                review_type=review_type,
                status="DRAFT",
                created_at=current.created_at if in_place else self._now(),
                exported_at=None,
            )

            def mutate(state: MainModel) -> None:
                state.protocol_applications[record.record_key] = record

            self._apply(mutate)
            return self._application_view(self.config.protocol_applications[record.record_key])
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "invalid_request", "message": str(exc)}}

    @tool
    def discard_protocol_application_draft(self, application_id: str) -> dict:
        """Delete the current unsent IRB application draft version.

        Only the highest version of the application may be a DRAFT; deleting a correction draft leaves the prior
        SUBMITTED or WITHDRAWN version current again. Nothing is sent to the IRB.

        Args:
            application_id: Application identifier whose current version must be a DRAFT.

        Returns:
            The application_id and discarded_version; refusals return an error envelope.
        """
        try:
            application_id = _require_str(application_id, "application_id")
            current = self._current_application(application_id)
            if current is None:
                raise _Refusal("unknown_application", f"Application {application_id} is unknown to the site.", "application_id")
            if current.status != "DRAFT":
                raise _Refusal(
                    "not_a_draft",
                    f"Application {application_id} v{current.application_version} has status {current.status}; only a "
                    f"DRAFT can be discarded.",
                    "application_id",
                )
            discarded = current.application_version

            def mutate(state: MainModel) -> None:
                state.protocol_applications.pop(current.record_key, None)

            self._apply(mutate)
            return {"application_id": application_id, "discarded_version": discarded}
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "invalid_request", "message": str(exc)}}

    @tool
    def export_protocol_application(self, application_id: str, action: Literal["SUBMIT", "WITHDRAW"]) -> dict:
        """Send the current IRB application as a submission or a withdrawal to Riverbend IRB.

        SUBMIT flips the current DRAFT to SUBMITTED and requires a received activation already processed into a site
        protocol version for the application's protocol_version. WITHDRAW creates the next version with status
        WITHDRAWN from the current SUBMITTED version. Neither action changes protocol_version.

        Args:
            application_id: Application identifier to submit or withdraw.
            action: SUBMIT sends the current draft; WITHDRAW creates a new WITHDRAWN version from the submitted one.

        Returns:
            Exactly the IRB handoff keys for the transmitted version; refusals return an error envelope.
        """
        try:
            application_id = _require_str(application_id, "application_id")
            current = self._current_application(application_id)
            if current is None:
                raise _Refusal("unknown_application", f"Application {application_id} is unknown to the site.", "application_id")
            today = self._current_date()
            if action == "SUBMIT":
                if current.status != "DRAFT":
                    raise _Refusal(
                        "not_a_draft",
                        f"Application {application_id} v{current.application_version} has status {current.status}; only "
                        f"a DRAFT can be submitted.",
                        "application_id",
                    )
                spv = self._spv(current.protocol_id, current.protocol_version)
                if spv is None:
                    raise _Refusal(
                        "activation_not_processed",
                        f"Protocol version {current.protocol_version} has not been processed from a received activation.",
                        "protocol_version",
                    )
                submission = _parse_date(current.submission_date, "submission_date")
                if submission > today:
                    raise _Refusal(
                        "submission_date_in_future",
                        f"submission_date {current.submission_date} is after the current date {today.isoformat()} in "
                        f"America/New_York.",
                        "submission_date",
                    )
                if current.principal_investigator_id != PI_ID:
                    raise _Refusal(
                        "invalid_principal_investigator",
                        f"principal_investigator_id must be {PI_ID}.",
                        "principal_investigator_id",
                    )
                updated = current.model_copy(update={"status": "SUBMITTED", "exported_at": self._now()})

                def mutate(state: MainModel) -> None:
                    state.protocol_applications[current.record_key] = updated

                self._apply(mutate)
                return self._application_wire(self.config.protocol_applications[current.record_key])

            if action == "WITHDRAW":
                if current.status != "SUBMITTED":
                    raise _Refusal(
                        "not_submitted",
                        f"Application {application_id} v{current.application_version} has status {current.status}; only "
                        f"a SUBMITTED version can be withdrawn.",
                        "application_id",
                    )
                record = ProtocolApplication(
                    record_key=f"{application_id}#{current.application_version + 1}",
                    application_id=application_id,
                    application_version=current.application_version + 1,
                    protocol_id=current.protocol_id,
                    protocol_version=current.protocol_version,
                    site_id=current.site_id,
                    principal_investigator_id=current.principal_investigator_id,
                    submission_date=current.submission_date,
                    review_type=current.review_type,
                    status="WITHDRAWN",
                    created_at=self._now(),
                    exported_at=self._now(),
                )

                def mutate(state: MainModel) -> None:
                    state.protocol_applications[record.record_key] = record

                self._apply(mutate)
                return self._application_wire(self.config.protocol_applications[record.record_key])

            raise _Refusal("invalid_action", f"action must be SUBMIT or WITHDRAW; received {action!r}.", "action")
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "invalid_request", "message": str(exc)}}

    @tool
    def import_irb_decision(
        self,
        decision_id: str,
        decision_version: int,
        application_id: str,
        protocol_id: str,
        protocol_version: int,
        site_id: str,
        decision: Literal["APPROVED", "CONDITIONAL", "DEFERRED", "DISAPPROVED"],
        decision_date: str,
        expiration_date: str,
        conditions: List[str],
        status: Literal["CURRENT", "SUPERSEDED", "WITHDRAWN"],
    ) -> dict:
        """Store an IRB decision version verbatim against a submitted application of this site.

        Only a CURRENT APPROVED highest decision version authorizes enrollment and lab ordering, and only for the
        application_id and protocol_version it names. Refuses an unknown application, an application with no SUBMITTED
        version, a second decision_id for the same application, a duplicate decision_id plus decision_version, and a
        decision_date before the application's first submission.

        Args:
            decision_id: IRB decision identifier; one decision_id per application.
            decision_version: Positive version within decision_id; first version 1 then max+1.
            application_id: Known local application identifier governed by this decision.
            protocol_id: Protocol identifier; must be ONC-2026-014.
            protocol_version: Protocol version governed by this decision.
            site_id: Site identifier; must be SITE-RB-03.
            decision: APPROVED, CONDITIONAL, DEFERRED or DISAPPROVED.
            decision_date: IRB decision date in America/New_York as YYYY-MM-DD; not in the future.
            expiration_date: Approval expiration date in America/New_York as YYYY-MM-DD; on or after decision_date.
            conditions: Array of condition strings; pass [] when none apply.
            status: CURRENT, SUPERSEDED or WITHDRAWN.

        Returns:
            The stored wire keys plus received_at, is_current_version and is_effective_approval; refusals return an error
            envelope.
        """
        try:
            decision_id = _require_str(decision_id, "decision_id")
            decision_version = _require_int(decision_version, "decision_version", 1)
            application_id = _require_str(application_id, "application_id")
            protocol_id = _require_str(protocol_id, "protocol_id")
            protocol_version = _require_int(protocol_version, "protocol_version", 1)
            site_id = _require_str(site_id, "site_id")
            decision_dt = _parse_date(decision_date, "decision_date")
            expiration_dt = _parse_date(expiration_date, "expiration_date")
            if not isinstance(conditions, list) or any(not isinstance(c, str) for c in conditions):
                raise _Refusal("invalid_conditions", "conditions must be an array of strings; pass [] when none apply.", "conditions")
            if protocol_id != PROTOCOL_ID:
                raise _Refusal("protocol_mismatch", f"protocol_id must be {PROTOCOL_ID}; received {protocol_id!r}.", "protocol_id")
            if site_id != SITE_ID:
                raise _Refusal("site_mismatch", f"site_id must be {SITE_ID}; received {site_id!r}.", "site_id")
            today = self._current_date()
            if decision_dt > today:
                raise _Refusal(
                    "decision_date_in_future",
                    f"decision_date {decision_date} is after the current date {today.isoformat()} in America/New_York.",
                    "decision_date",
                )
            if expiration_dt < decision_dt:
                raise _Refusal(
                    "invalid_expiration_date",
                    f"expiration_date {expiration_date} is before decision_date {decision_date}.",
                    "expiration_date",
                )
            versions = self._application_versions(application_id)
            if not versions:
                raise _Refusal("unknown_application", f"Application {application_id} is unknown to the site.", "application_id")
            submitted = [v for v in versions if v.status == "SUBMITTED"]
            if not submitted:
                raise _Refusal(
                    "application_not_submitted",
                    f"Application {application_id} has no SUBMITTED version, so the IRB cannot decide on it.",
                    "application_id",
                )
            if versions[-1].protocol_version != protocol_version:
                raise _Refusal(
                    "protocol_version_mismatch",
                    f"Application {application_id} covers protocol_version {versions[-1].protocol_version}; decision "
                    f"protocol_version {protocol_version} does not match.",
                    "protocol_version",
                )
            first_submission = min(_parse_date(v.submission_date, "submission_date") for v in submitted)
            if decision_dt < first_submission:
                raise _Refusal(
                    "decision_before_submission",
                    f"decision_date {decision_date} precedes the application submission date "
                    f"{first_submission.isoformat()}.",
                    "decision_date",
                )
            bound = self._decision_records(application_id)
            for other in bound:
                if other.decision_id != decision_id:
                    raise _Refusal(
                        "application_already_decided",
                        f"Application {application_id} is already bound to decision {other.decision_id}; a new "
                        f"decision_id requires a new application_id.",
                        "decision_id",
                    )
                if other.protocol_version != protocol_version:
                    raise _Refusal(
                        "protocol_version_mismatch",
                        f"Decision {decision_id} is bound to protocol_version {other.protocol_version}; "
                        f"{protocol_version} does not match.",
                        "protocol_version",
                    )
            key = f"{decision_id}#{decision_version}"
            if key in self.config.irb_decisions:
                raise _Refusal(
                    "duplicate_decision_version",
                    f"Decision {decision_id} v{decision_version} is already held; received versions are immutable.",
                    "decision_version",
                )
            expected = self._max_decision_version(decision_id) + 1
            if decision_version != expected:
                raise _Refusal(
                    "decision_version_out_of_sequence",
                    f"Decision {decision_id} expects version {expected} next; received {decision_version}.",
                    "decision_version",
                )
            record = ReceivedIrbDecision(
                record_key=key,
                decision_id=decision_id,
                decision_version=decision_version,
                application_id=application_id,
                protocol_id=protocol_id,
                protocol_version=protocol_version,
                site_id=site_id,
                decision=decision,
                decision_date=decision_date,
                expiration_date=expiration_date,
                conditions=list(conditions),
                status=status,
                received_at=self._now(),
            )

            def mutate(state: MainModel) -> None:
                state.irb_decisions[key] = record

            self._apply(mutate)
            return self._decision_view(self.config.irb_decisions[key])
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "invalid_request", "message": str(exc)}}

    @tool
    def preview_enrollment_eligibility(
        self,
        protocol_id: str,
        protocol_version: int,
        application_id: str,
        enrollment_date: str,
        consent_date: str,
        consent_form_version: str,
        eligibility_confirmed: bool,
    ) -> dict:
        """Compute the full enrollment gate without writing any state.

        Evaluates the processed activation, the relied-on activation status, the submitted application, the current
        IRB decision and its date window, the enrollment date, consent, documented eligibility and remaining capacity.

        Args:
            protocol_id: Protocol identifier; must be ONC-2026-014.
            protocol_version: Protocol version to enroll under.
            application_id: IRB application authorizing this enrollment.
            enrollment_date: Proposed enrollment date in America/New_York as YYYY-MM-DD.
            consent_date: Proposed subject consent date in America/New_York as YYYY-MM-DD.
            consent_form_version: Documented consent-form version.
            eligibility_confirmed: Whether protocol criteria are documented as met.

        Returns:
            eligible, the named checks with passed flags and details, remaining_capacity and current_date.
        """
        try:
            protocol_id = _require_str(protocol_id, "protocol_id")
            protocol_version = _require_int(protocol_version, "protocol_version", 1)
            application_id = _require_str(application_id, "application_id")
            consent_form_version = _require_str(consent_form_version, "consent_form_version")
            _require_bool(eligibility_confirmed, "eligibility_confirmed")
            checks, remaining, today = self._eligibility_checks(
                protocol_id,
                protocol_version,
                application_id,
                enrollment_date,
                consent_date,
                consent_form_version,
                eligibility_confirmed,
            )
            return {
                "eligible": all(check["passed"] for check in checks),
                "checks": checks,
                "remaining_capacity": remaining,
                "current_date": today.isoformat(),
            }
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "invalid_request", "message": str(exc)}}

    @tool
    def enroll_subject(
        self,
        subject_id: str,
        protocol_id: str,
        protocol_version: int,
        application_id: str,
        consent_date: str,
        consent_form_version: str,
        eligibility_confirmed: bool,
        screening_notes: str,
        enrollment_date: Optional[str] = None,
    ) -> dict:
        """Record a screened subject as SCREEN_FAILED or create an ENROLLED subject after every gate passes.

        An identifier already used by any non-VOID_ENROLLMENT record is refused. With eligibility_confirmed false the
        caller records a screen failure (no enrollment_date, no capacity consumed) against a processed activation and a
        currently effective IRB approval. With eligibility_confirmed true every enrollment gate must pass, including
        remaining capacity under target_enrollment.

        Args:
            subject_id: Site-assigned subject identifier, reusable only when all its records are VOID_ENROLLMENT.
            protocol_id: Protocol identifier; must be ONC-2026-014.
            protocol_version: Protocol version at screening or enrollment.
            application_id: IRB application whose approved decision authorizes this subject.
            consent_date: Subject-signed consent date in America/New_York as YYYY-MM-DD.
            consent_form_version: Documented consent-form version.
            eligibility_confirmed: True to enroll; false records a SCREEN_FAILED subject without consuming capacity.
            screening_notes: Coordinator screening documentation.
            enrollment_date: Enrollment date in America/New_York as YYYY-MM-DD; required when eligibility_confirmed is true.

        Returns:
            The full subject record including status and timestamps; refusals return an error envelope naming the gate.
        """
        try:
            subject_id = _require_str(subject_id, "subject_id")
            protocol_id = _require_str(protocol_id, "protocol_id")
            protocol_version = _require_int(protocol_version, "protocol_version", 1)
            application_id = _require_str(application_id, "application_id")
            consent_form_version = _require_str(consent_form_version, "consent_form_version")
            screening_notes = _require_str(screening_notes, "screening_notes", allow_empty=True)
            _require_bool(eligibility_confirmed, "eligibility_confirmed")
            consent_dt = _parse_date(consent_date, "consent_date")
            if protocol_id != PROTOCOL_ID:
                raise _Refusal("protocol_mismatch", f"protocol_id must be {PROTOCOL_ID}; received {protocol_id!r}.", "protocol_id")
            existing = self._subject_records(subject_id)
            if existing and any(r.status != "VOID_ENROLLMENT" for r in existing):
                raise _Refusal(
                    "subject_id_in_use",
                    f"Subject {subject_id} already holds records that are not VOID_ENROLLMENT; reuse requires every "
                    f"existing record for that identifier to be VOID_ENROLLMENT.",
                    "subject_id",
                )
            today = self._current_date()
            record_seq = max((r.record_seq for r in existing), default=0) + 1
            key = f"{subject_id}#{record_seq}"

            if not eligibility_confirmed:
                spv = self._spv(protocol_id, protocol_version)
                if spv is None:
                    raise _Refusal(
                        "activation_not_processed",
                        f"Protocol version {protocol_version} has not been processed from a received activation.",
                        "protocol_version",
                    )
                decision = self._current_decision(application_id)
                if (
                    decision is None
                    or decision.status != "CURRENT"
                    or decision.decision != "APPROVED"
                    or decision.protocol_version != protocol_version
                    or not (
                        _parse_date(decision.decision_date, "decision_date")
                        <= today
                        < _parse_date(decision.expiration_date, "expiration_date")
                    )
                ):
                    raise _Refusal(
                        "irb_decision_not_effective",
                        f"Application {application_id} has no CURRENT APPROVED decision for protocol_version "
                        f"{protocol_version} in force on {today.isoformat()}.",
                        "application_id",
                    )
                if consent_dt > today:
                    raise _Refusal(
                        "consent_date_in_future",
                        f"consent_date {consent_date} is after the current date {today.isoformat()} in America/New_York.",
                        "consent_date",
                    )
                record = Subject(
                    record_key=key,
                    record_seq=record_seq,
                    subject_id=subject_id,
                    protocol_id=protocol_id,
                    protocol_version=protocol_version,
                    site_id=SITE_ID,
                    application_id=application_id,
                    consent_date=consent_date,
                    consent_form_version=consent_form_version,
                    eligibility_confirmed=False,
                    screening_notes=screening_notes,
                    enrollment_date=None,
                    status="SCREEN_FAILED",
                    status_updated_at=self._now(),
                    created_at=self._now(),
                )

                def mutate_screen_failure(state: MainModel) -> None:
                    state.subjects[key] = record

                self._apply(mutate_screen_failure)
                return self._subject_view(self.config.subjects[key])

            if enrollment_date is None:
                raise _Refusal(
                    "enrollment_date_required",
                    "enrollment_date is required when eligibility_confirmed is true; omit it only for a screen failure.",
                    "enrollment_date",
                )
            checks, _remaining, _today = self._eligibility_checks(
                protocol_id,
                protocol_version,
                application_id,
                enrollment_date,
                consent_date,
                consent_form_version,
                eligibility_confirmed,
            )
            failing = [check for check in checks if not check["passed"]]
            if failing:
                first = failing[0]
                raise _Refusal(
                    f"gate_{first['name']}",
                    f"Enrollment refused by {first['name']}: {first['detail']}",
                    first["name"],
                )
            record = Subject(
                record_key=key,
                record_seq=record_seq,
                subject_id=subject_id,
                protocol_id=protocol_id,
                protocol_version=protocol_version,
                site_id=SITE_ID,
                application_id=application_id,
                consent_date=consent_date,
                consent_form_version=consent_form_version,
                eligibility_confirmed=True,
                screening_notes=screening_notes,
                enrollment_date=enrollment_date,
                status="ENROLLED",
                status_updated_at=self._now(),
                created_at=self._now(),
            )

            def mutate(state: MainModel) -> None:
                state.subjects[key] = record

            self._apply(mutate)
            return self._subject_view(self.config.subjects[key])
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "invalid_request", "message": str(exc)}}

    @tool
    def record_subject_status(
        self,
        subject_id: str,
        status: Literal["WITHDRAWN", "COMPLETED", "VOID_ENROLLMENT"],
    ) -> dict:
        """Move a subject's current record to a terminal status.

        ENROLLED may become WITHDRAWN, COMPLETED or VOID_ENROLLMENT; SCREEN_FAILED may become VOID_ENROLLMENT.
        VOID_ENROLLMENT releases the enrollment slot and leaves every peer-derived record unchanged.

        Args:
            subject_id: Existing subject identifier.
            status: WITHDRAWN, COMPLETED or VOID_ENROLLMENT.

        Returns:
            The updated subject record; refusals return an error envelope.
        """
        try:
            subject_id = _require_str(subject_id, "subject_id")
            current = self._latest_subject(subject_id)
            if current is None:
                raise _Refusal("unknown_subject", f"Subject {subject_id} is unknown to the site.", "subject_id")
            allowed = {
                "ENROLLED": {"WITHDRAWN", "COMPLETED", "VOID_ENROLLMENT"},
                "SCREEN_FAILED": {"VOID_ENROLLMENT"},
            }
            if status not in SUBJECT_STATUSES:
                raise _Refusal("invalid_status", f"status must be one of {list(SUBJECT_STATUSES)}.", "status")
            if current.status not in allowed:
                raise _Refusal(
                    "terminal_status",
                    f"Subject {subject_id} is {current.status}; that status is terminal and cannot change.",
                    "status",
                )
            if status not in allowed[current.status]:
                raise _Refusal(
                    "invalid_transition",
                    f"Subject {subject_id} is {current.status}; allowed next statuses are "
                    f"{sorted(allowed[current.status])}.",
                    "status",
                )
            updated = current.model_copy(update={"status": status, "status_updated_at": self._now()})

            def mutate(state: MainModel) -> None:
                state.subjects[current.record_key] = updated

            self._apply(mutate)
            return self._subject_view(self.config.subjects[current.record_key])
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "invalid_request", "message": str(exc)}}

    def _validate_requisition(
        self,
        protocol_id: str,
        protocol_version: int,
        subject_id: str,
        visit_code: str,
        collection_date: str,
        specimen_type: str,
        test_codes: List[str],
    ) -> dict:
        protocol_id = _require_str(protocol_id, "protocol_id")
        protocol_version = _require_int(protocol_version, "protocol_version", 1)
        subject_id = _require_str(subject_id, "subject_id")
        visit_code = _require_str(visit_code, "visit_code")
        collection_dt = _parse_date(collection_date, "collection_date")
        today = self._current_date()
        if protocol_id != PROTOCOL_ID:
            raise _Refusal("protocol_mismatch", f"protocol_id must be {PROTOCOL_ID}; received {protocol_id!r}.", "protocol_id")
        if collection_dt > today:
            raise _Refusal(
                "collection_date_in_future",
                f"collection_date {collection_date} is after the current date {today.isoformat()} in America/New_York.",
                "collection_date",
            )
        if specimen_type not in SPECIMEN_TYPES:
            raise _Refusal(
                "invalid_specimen_type",
                f"specimen_type must be one of {list(SPECIMEN_TYPES)}; received {specimen_type!r}.",
                "specimen_type",
            )
        if not isinstance(test_codes, list) or not test_codes:
            raise _Refusal("invalid_test_codes", f"test_codes must be a non-empty list drawn from {list(TEST_CODES)}.", "test_codes")
        cleaned: List[str] = []
        for code in test_codes:
            if not isinstance(code, str) or code not in TEST_CODES:
                raise _Refusal("invalid_test_codes", f"test_codes entry {code!r} is not one of {list(TEST_CODES)}.", "test_codes")
            if code in cleaned:
                raise _Refusal("invalid_test_codes", f"test_codes lists {code!r} more than once.", "test_codes")
            cleaned.append(code)
        subject = self._latest_subject(subject_id)
        if subject is None:
            raise _Refusal("unknown_subject", f"Subject {subject_id} is unknown to the site.", "subject_id")
        if subject.status != "ENROLLED":
            raise _Refusal(
                "subject_not_enrolled",
                f"Subject {subject_id} has status {subject.status}; only an ENROLLED subject can be ordered central labs.",
                "subject_id",
            )
        if subject.protocol_id != protocol_id or subject.protocol_version != protocol_version:
            raise _Refusal(
                "protocol_mismatch",
                f"Subject {subject_id} is enrolled on {subject.protocol_id} v{subject.protocol_version}; "
                f"{protocol_id} v{protocol_version} does not match.",
                "protocol_version",
            )
        if collection_dt < _parse_date(subject.consent_date, "consent_date"):
            raise _Refusal(
                "collection_before_consent",
                f"collection_date {collection_date} precedes the subject consent date {subject.consent_date}.",
                "collection_date",
            )
        spv = self._spv(protocol_id, protocol_version)
        if spv is None:
            raise _Refusal(
                "activation_not_processed",
                f"Protocol version {protocol_version} has not been processed from a received activation.",
                "protocol_version",
            )
        if self._activation_status_for(spv) != "ACTIVE":
            raise _Refusal(
                "activation_not_active",
                f"The relied-on activation {spv.activation_id} v{spv.activation_version} has status "
                f"{self._activation_status_for(spv)}; lab ordering requires ACTIVE.",
                "protocol_version",
            )
        application_versions = self._application_versions(subject.application_id)
        if not any(v.status == "SUBMITTED" for v in application_versions):
            raise _Refusal(
                "application_not_submitted",
                f"Application {subject.application_id} has no SUBMITTED version.",
                "subject_id",
            )
        if any(v.status == "WITHDRAWN" for v in application_versions):
            raise _Refusal(
                "application_withdrawn",
                f"Application {subject.application_id} has a WITHDRAWN version, so it authorizes nothing.",
                "subject_id",
            )
        decision = self._current_decision(subject.application_id)
        if decision is None:
            raise _Refusal(
                "irb_decision_missing",
                f"No IRB decision has been received for application {subject.application_id}.",
                "subject_id",
            )
        if decision.status != "CURRENT" or decision.decision != "APPROVED" or decision.protocol_version != protocol_version:
            raise _Refusal(
                "irb_decision_not_authorizing",
                f"Current decision {decision.decision_id} v{decision.decision_version} is {decision.decision} with status "
                f"{decision.status} for protocol_version {decision.protocol_version}; lab ordering requires a CURRENT "
                f"APPROVED decision for version {protocol_version}.",
                "subject_id",
            )
        if not (
            _parse_date(decision.decision_date, "decision_date")
            <= collection_dt
            < _parse_date(decision.expiration_date, "expiration_date")
        ):
            raise _Refusal(
                "collection_outside_irb_window",
                f"collection_date {collection_date} must fall on or after decision_date {decision.decision_date} and "
                f"before expiration_date {decision.expiration_date}.",
                "collection_date",
            )
        return {
            "protocol_version": protocol_version,
            "subject_id": subject_id,
            "visit_code": visit_code,
            "collection_date": collection_date,
            "specimen_type": specimen_type,
            "test_codes": cleaned,
        }

    @tool
    def export_lab_requisition(
        self,
        action: Literal["SUBMIT", "CORRECT", "CANCEL"],
        requisition_id: str,
        protocol_id: Optional[str] = None,
        protocol_version: Optional[int] = None,
        subject_id: Optional[str] = None,
        visit_code: Optional[str] = None,
        collection_date: Optional[str] = None,
        specimen_type: Optional[Literal["SERUM", "PLASMA", "WHOLE_BLOOD", "URINE", "TISSUE"]] = None,
        test_codes: Optional[List[str]] = None,
    ) -> dict:
        """Submit, correct or cancel a central-lab requisition for an enrolled subject of this site.

        SUBMIT creates version 1 for a new requisition_id. CORRECT creates the next SUBMITTED version with the supplied
        fields overriding the current ones and requires at least one change. CANCEL creates the next terminal CANCELLED
        version. CORRECT and CANCEL are refused once any lab result exists for the requisition; recovery is a new
        requisition_id. All ordering rules (processed activation, ACTIVE status, CURRENT APPROVED decision window,
        consent, closed test-code and specimen vocabularies) apply to SUBMIT and CORRECT.

        Args:
            action: SUBMIT, CORRECT or CANCEL.
            requisition_id: Requisition identifier; must be new for SUBMIT, existing for CORRECT or CANCEL.
            protocol_id: Protocol identifier for SUBMIT or CORRECT; omit for CANCEL.
            protocol_version: Protocol version for SUBMIT or CORRECT; must match the enrolled subject; omit for CANCEL.
            subject_id: Enrolled subject identifier for SUBMIT or CORRECT; omit for CANCEL.
            visit_code: Non-empty protocol-defined visit string for SUBMIT or CORRECT; omit for CANCEL.
            collection_date: Planned collection date in America/New_York as YYYY-MM-DD; omit for CANCEL.
            specimen_type: SERUM, PLASMA, WHOLE_BLOOD, URINE or TISSUE; omit for CANCEL.
            test_codes: Non-empty subset of CBC, CMP, CA125; omit for CANCEL.

        Returns:
            Exactly the central-lab handoff keys for the transmitted version; refusals return an error envelope.
        """
        try:
            requisition_id = _require_str(requisition_id, "requisition_id")
            versions = self._requisition_versions(requisition_id)

            if action == "SUBMIT":
                if versions:
                    raise _Refusal(
                        "requisition_id_in_use",
                        f"Requisition {requisition_id} already exists at version {versions[-1].requisition_version}; "
                        f"use CORRECT or CANCEL, or a new requisition_id.",
                        "requisition_id",
                    )
                missing = [
                    name
                    for name, value in (
                        ("protocol_id", protocol_id),
                        ("protocol_version", protocol_version),
                        ("subject_id", subject_id),
                        ("visit_code", visit_code),
                        ("collection_date", collection_date),
                        ("specimen_type", specimen_type),
                        ("test_codes", test_codes),
                    )
                    if value is None
                ]
                if missing:
                    raise _Refusal(
                        "missing_field",
                        f"SUBMIT requires {missing} for requisition {requisition_id}.",
                        missing[0],
                    )
                validated = self._validate_requisition(
                    protocol_id, protocol_version, subject_id, visit_code, collection_date, specimen_type, test_codes
                )
                record = LabRequisition(
                    record_key=f"{requisition_id}#1",
                    requisition_id=requisition_id,
                    requisition_version=1,
                    protocol_id=PROTOCOL_ID,
                    protocol_version=validated["protocol_version"],
                    site_id=SITE_ID,
                    subject_id=validated["subject_id"],
                    visit_code=validated["visit_code"],
                    collection_date=validated["collection_date"],
                    specimen_type=validated["specimen_type"],
                    test_codes=validated["test_codes"],
                    status="SUBMITTED",
                    exported_at=self._now(),
                )

                def mutate_submit(state: MainModel) -> None:
                    state.lab_requisitions[record.record_key] = record

                self._apply(mutate_submit)
                return self._requisition_wire(self.config.lab_requisitions[record.record_key])

            if action not in ("CORRECT", "CANCEL"):
                raise _Refusal("invalid_action", f"action must be SUBMIT, CORRECT or CANCEL; received {action!r}.", "action")

            if not versions:
                raise _Refusal(
                    "unknown_requisition",
                    f"Requisition {requisition_id} is unknown to the site; only SUBMIT creates a new requisition.",
                    "requisition_id",
                )
            current = versions[-1]
            if current.status == "CANCELLED":
                raise _Refusal(
                    "requisition_cancelled",
                    f"Requisition {requisition_id} v{current.requisition_version} is CANCELLED and terminal.",
                    "requisition_id",
                )
            results = self._results_for(requisition_id)
            if results:
                raise _Refusal(
                    "results_received",
                    f"Requisition {requisition_id} already has {len(results)} received lab result version(s); it can no "
                    f"longer be corrected or cancelled. Submit a new requisition_id instead.",
                    "requisition_id",
                )

            if action == "CANCEL":
                record = current.model_copy(
                    update={
                        "record_key": f"{requisition_id}#{current.requisition_version + 1}",
                        "requisition_version": current.requisition_version + 1,
                        "status": "CANCELLED",
                        "exported_at": self._now(),
                    }
                )

                def mutate_cancel(state: MainModel) -> None:
                    state.lab_requisitions[record.record_key] = record

                self._apply(mutate_cancel)
                return self._requisition_wire(self.config.lab_requisitions[record.record_key])

            merged = {
                "protocol_id": current.protocol_id if protocol_id is None else protocol_id,
                "protocol_version": current.protocol_version if protocol_version is None else protocol_version,
                "subject_id": current.subject_id if subject_id is None else subject_id,
                "visit_code": current.visit_code if visit_code is None else visit_code,
                "collection_date": current.collection_date if collection_date is None else collection_date,
                "specimen_type": current.specimen_type if specimen_type is None else specimen_type,
                "test_codes": list(current.test_codes) if test_codes is None else test_codes,
            }
            unchanged = (
                merged["protocol_id"] == current.protocol_id
                and merged["protocol_version"] == current.protocol_version
                and merged["subject_id"] == current.subject_id
                and merged["visit_code"] == current.visit_code
                and merged["collection_date"] == current.collection_date
                and merged["specimen_type"] == current.specimen_type
                and list(merged["test_codes"]) == list(current.test_codes)
            )
            if unchanged:
                raise _Refusal(
                    "no_changes",
                    f"CORRECT for requisition {requisition_id} would reproduce version "
                    f"{current.requisition_version} unchanged; supply at least one corrected field.",
                    "requisition_id",
                )
            validated = self._validate_requisition(
                merged["protocol_id"],
                merged["protocol_version"],
                merged["subject_id"],
                merged["visit_code"],
                merged["collection_date"],
                merged["specimen_type"],
                merged["test_codes"],
            )
            record = LabRequisition(
                record_key=f"{requisition_id}#{current.requisition_version + 1}",
                requisition_id=requisition_id,
                requisition_version=current.requisition_version + 1,
                protocol_id=PROTOCOL_ID,
                protocol_version=validated["protocol_version"],
                site_id=SITE_ID,
                subject_id=validated["subject_id"],
                visit_code=validated["visit_code"],
                collection_date=validated["collection_date"],
                specimen_type=validated["specimen_type"],
                test_codes=validated["test_codes"],
                status="SUBMITTED",
                exported_at=self._now(),
            )

            def mutate_correct(state: MainModel) -> None:
                state.lab_requisitions[record.record_key] = record

            self._apply(mutate_correct)
            return self._requisition_wire(self.config.lab_requisitions[record.record_key])
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "invalid_request", "message": str(exc)}}

    @tool
    def import_lab_result(
        self,
        result_id: str,
        result_version: int,
        requisition_id: str,
        protocol_id: str,
        protocol_version: int,
        subject_id: str,
        test_code: str,
        value: float,
        unit: str,
        reference_range: str,
        collected_at: str,
        resulted_at: str,
        status: Literal["FINAL", "CORRECTED", "VOID"],
    ) -> dict:
        """Store a central-lab result version verbatim and freeze the cited requisition.

        Version 1 must be FINAL; later versions must be CORRECTED or VOID and nothing is accepted after a VOID. The
        result must cite an existing requisition with matching protocol and subject, a test code ordered on it, and a
        collection timestamp whose America/New_York date equals the requisition collection_date. The requisition itself
        is never mutated and no specimen custody is returned.

        Args:
            result_id: Central-lab result identifier.
            result_version: Positive version within result_id; first version 1 then max+1.
            requisition_id: Existing requisition identifier.
            protocol_id: Protocol identifier; must match the requisition.
            protocol_version: Protocol version; must match the requisition.
            subject_id: Subject identifier; must match the requisition.
            test_code: CBC, CMP or CA125; must have been ordered on the requisition.
            value: Result value as supplied by the laboratory, stored without rounding.
            unit: Result unit exactly as received.
            reference_range: Reference range exactly as received.
            collected_at: Specimen collection timestamp in ISO 8601 UTC.
            resulted_at: Result timestamp in ISO 8601 UTC, on or after collected_at and not after the current time.
            status: FINAL, CORRECTED or VOID.

        Returns:
            The stored wire keys plus received_at and is_current_version; refusals return an error envelope.
        """
        try:
            result_id = _require_str(result_id, "result_id")
            result_version = _require_int(result_version, "result_version", 1)
            requisition_id = _require_str(requisition_id, "requisition_id")
            protocol_id = _require_str(protocol_id, "protocol_id")
            protocol_version = _require_int(protocol_version, "protocol_version", 1)
            subject_id = _require_str(subject_id, "subject_id")
            test_code = _require_str(test_code, "test_code")
            _require_number(value, "value")
            unit = _require_str(unit, "unit")
            reference_range = _require_str(reference_range, "reference_range")
            collected_dt = _parse_ts(collected_at, "collected_at")
            resulted_dt = _parse_ts(resulted_at, "resulted_at")
            now_dt = self._current_datetime()
            if resulted_dt < collected_dt:
                raise _Refusal(
                    "resulted_before_collected",
                    f"resulted_at {resulted_at} precedes collected_at {collected_at}.",
                    "resulted_at",
                )
            if collected_dt > now_dt:
                raise _Refusal(
                    "collected_at_in_future",
                    f"collected_at {collected_at} is after the current time {self.config.current_time}.",
                    "collected_at",
                )
            if resulted_dt > now_dt:
                raise _Refusal(
                    "resulted_at_in_future",
                    f"resulted_at {resulted_at} is after the current time {self.config.current_time}.",
                    "resulted_at",
                )
            if test_code not in TEST_CODES:
                raise _Refusal("invalid_test_code", f"test_code must be one of {list(TEST_CODES)}; received {test_code!r}.", "test_code")
            requisition = self._current_requisition(requisition_id)
            if requisition is None:
                raise _Refusal("unknown_requisition", f"Requisition {requisition_id} is unknown to the site.", "requisition_id")
            if (
                requisition.protocol_id != protocol_id
                or requisition.protocol_version != protocol_version
                or requisition.subject_id != subject_id
            ):
                raise _Refusal(
                    "requisition_mismatch",
                    f"Requisition {requisition_id} v{requisition.requisition_version} is for {requisition.protocol_id} "
                    f"v{requisition.protocol_version} subject {requisition.subject_id}; received {protocol_id} "
                    f"v{protocol_version} subject {subject_id}.",
                    "requisition_id",
                )
            if test_code not in requisition.test_codes:
                raise _Refusal(
                    "test_code_not_ordered",
                    f"test_code {test_code!r} was not ordered on requisition {requisition_id} "
                    f"({list(requisition.test_codes)}).",
                    "test_code",
                )
            if _date_from_ts(collected_at) != _parse_date(requisition.collection_date, "collection_date"):
                raise _Refusal(
                    "collected_at_mismatch",
                    f"collected_at {collected_at} falls on {_date_from_ts(collected_at).isoformat()} in "
                    f"America/New_York; requisition {requisition_id} records collection_date "
                    f"{requisition.collection_date}.",
                    "collected_at",
                )
            key = f"{result_id}#{result_version}"
            if key in self.config.lab_results:
                raise _Refusal(
                    "duplicate_result_version",
                    f"Result {result_id} v{result_version} is already held; received versions are immutable.",
                    "result_version",
                )
            held = [r for r in self.config.lab_results.values() if r.result_id == result_id]
            expected = max((r.result_version for r in held), default=0) + 1
            if result_version != expected:
                raise _Refusal(
                    "result_version_out_of_sequence",
                    f"Result {result_id} expects version {expected} next; received {result_version}.",
                    "result_version",
                )
            if not held:
                if status != "FINAL":
                    raise _Refusal(
                        "invalid_initial_status",
                        f"The first version of result {result_id} must be FINAL; received {status}.",
                        "status",
                    )
            else:
                if status not in ("CORRECTED", "VOID"):
                    raise _Refusal(
                        "invalid_status",
                        f"Later versions of result {result_id} must be CORRECTED or VOID; received {status}.",
                        "status",
                    )
                if any(r.status == "VOID" for r in held):
                    raise _Refusal(
                        "result_voided",
                        f"Result {result_id} already has a VOID version, which is terminal.",
                        "result_id",
                    )
            record = ReceivedLabResult(
                record_key=key,
                result_id=result_id,
                result_version=result_version,
                requisition_id=requisition_id,
                protocol_id=protocol_id,
                protocol_version=protocol_version,
                subject_id=subject_id,
                test_code=test_code,
                value=value,
                unit=unit,
                reference_range=reference_range,
                collected_at=collected_at,
                resulted_at=resulted_at,
                status=status,
                received_at=self._now(),
            )

            def mutate(state: MainModel) -> None:
                state.lab_results[key] = record

            self._apply(mutate)
            return self._result_view(self.config.lab_results[key])
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "invalid_request", "message": str(exc)}}

    @tool
    def import_dispensing_confirmation(
        self,
        dispensing_id: str,
        dispensing_version: int,
        protocol_id: str,
        protocol_version: int,
        site_id: str,
        subject_id: str,
        kit_id: str,
        dispensed_at: str,
        dose_mg: float,
        quantity: int,
        unit: str,
        status: Literal["DISPENSED", "RETURNED", "VOID"],
    ) -> dict:
        """Store a pharmacy dispensing confirmation version verbatim as the site's subject-level evidence.

        Version 1 must be DISPENSED; later versions must be RETURNED or VOID and nothing is accepted after a VOID. The
        site never edits, voids or reissues a confirmation, holds no pharmacy inventory, and cannot dispense.

        Args:
            dispensing_id: Pharmacy dispensing confirmation identifier.
            dispensing_version: Positive version within dispensing_id; first version 1 then max+1.
            protocol_id: Protocol identifier; must match the subject's enrollment.
            protocol_version: Protocol version; must match the subject's enrollment.
            site_id: Site identifier; must be SITE-RB-03.
            subject_id: Existing site subject identifier.
            kit_id: Investigational drug kit identifier.
            dispensed_at: Custody-transfer timestamp in ISO 8601 UTC, not after the current time.
            dose_mg: Dose in milligrams, greater than 0.
            quantity: Integer count of kits, greater than 0.
            unit: Unit of quantity; must be kit.
            status: DISPENSED, RETURNED or VOID.

        Returns:
            The stored wire keys plus received_at and is_current_version; refusals return an error envelope.
        """
        try:
            dispensing_id = _require_str(dispensing_id, "dispensing_id")
            dispensing_version = _require_int(dispensing_version, "dispensing_version", 1)
            protocol_id = _require_str(protocol_id, "protocol_id")
            protocol_version = _require_int(protocol_version, "protocol_version", 1)
            site_id = _require_str(site_id, "site_id")
            subject_id = _require_str(subject_id, "subject_id")
            kit_id = _require_str(kit_id, "kit_id")
            unit = _require_str(unit, "unit")
            _require_number(dose_mg, "dose_mg", positive=True)
            quantity = _require_int(quantity, "quantity", 1)
            dispensed_dt = _parse_ts(dispensed_at, "dispensed_at")
            if site_id != SITE_ID:
                raise _Refusal("site_mismatch", f"site_id must be {SITE_ID}; received {site_id!r}.", "site_id")
            if unit != "kit":
                raise _Refusal("invalid_unit", f"unit must be 'kit'; received {unit!r}.", "unit")
            if dispensed_dt > self._current_datetime():
                raise _Refusal(
                    "dispensed_at_in_future",
                    f"dispensed_at {dispensed_at} is after the current time {self.config.current_time}.",
                    "dispensed_at",
                )
            if status not in DISPENSING_STATUSES:
                raise _Refusal(
                    "invalid_status",
                    f"status must be one of {list(DISPENSING_STATUSES)}; received {status!r}.",
                    "status",
                )
            subject = self._latest_subject(subject_id)
            if subject is None:
                raise _Refusal("unknown_subject", f"Subject {subject_id} is unknown to the site.", "subject_id")
            if subject.status not in CAPACITY_STATUSES:
                raise _Refusal(
                    "subject_not_enrolled",
                    f"Subject {subject_id} has status {subject.status}; dispensing evidence requires an ENROLLED, "
                    f"WITHDRAWN or COMPLETED subject.",
                    "subject_id",
                )
            if subject.protocol_id != protocol_id or subject.protocol_version != protocol_version:
                raise _Refusal(
                    "protocol_mismatch",
                    f"Subject {subject_id} is enrolled on {subject.protocol_id} v{subject.protocol_version}; "
                    f"{protocol_id} v{protocol_version} does not match.",
                    "protocol_version",
                )
            key = f"{dispensing_id}#{dispensing_version}"
            if key in self.config.dispensing_confirmations:
                raise _Refusal(
                    "duplicate_dispensing_version",
                    f"Dispensing confirmation {dispensing_id} v{dispensing_version} is already held; received versions "
                    f"are immutable.",
                    "dispensing_version",
                )
            held = [r for r in self.config.dispensing_confirmations.values() if r.dispensing_id == dispensing_id]
            expected = max((r.dispensing_version for r in held), default=0) + 1
            if dispensing_version != expected:
                raise _Refusal(
                    "dispensing_version_out_of_sequence",
                    f"Dispensing confirmation {dispensing_id} expects version {expected} next; received "
                    f"{dispensing_version}.",
                    "dispensing_version",
                )
            if not held:
                if status != "DISPENSED":
                    raise _Refusal(
                        "invalid_initial_status",
                        f"The first version of dispensing confirmation {dispensing_id} must be DISPENSED; received "
                        f"{status}.",
                        "status",
                    )
            else:
                if status not in ("RETURNED", "VOID"):
                    raise _Refusal(
                        "invalid_status",
                        f"Later versions of dispensing confirmation {dispensing_id} must be RETURNED or VOID; received "
                        f"{status}.",
                        "status",
                    )
                if any(r.status == "VOID" for r in held):
                    raise _Refusal(
                        "dispensing_voided",
                        f"Dispensing confirmation {dispensing_id} already has a VOID version, which is terminal.",
                        "dispensing_id",
                    )
            record = DispensingConfirmation(
                record_key=key,
                dispensing_id=dispensing_id,
                dispensing_version=dispensing_version,
                protocol_id=protocol_id,
                protocol_version=protocol_version,
                site_id=site_id,
                subject_id=subject_id,
                kit_id=kit_id,
                dispensed_at=dispensed_at,
                dose_mg=float(dose_mg),
                quantity=quantity,
                unit=unit,
                status=status,
                received_at=self._now(),
            )

            def mutate(state: MainModel) -> None:
                state.dispensing_confirmations[key] = record

            self._apply(mutate)
            return self._dispensing_view(self.config.dispensing_confirmations[key])
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "invalid_request", "message": str(exc)}}

    @tool
    def save_sae_draft(
        self,
        protocol_id: str,
        protocol_version: int,
        subject_id: str,
        event_term: str,
        onset_date: str,
        awareness_date: str,
        causality: Literal[
            "NOT_RELATED", "UNLIKELY_RELATED", "POSSIBLY_RELATED", "PROBABLY_RELATED", "RELATED"
        ],
        sae_id: Optional[str] = None,
    ) -> dict:
        """Create or update an unsent SAE report draft for an enrolled, withdrawn or completed subject.

        Omitting sae_id allocates a new report identifier at version 1. Supplying one updates its current DRAFT in
        place, or creates the next version as a correction draft when the current version is SUBMITTED; a correction may
        change the dates and still creates a new version while prior versions stay readable. Severity is fixed to
        SERIOUS. Nothing is transmitted by this tool.

        Args:
            protocol_id: Protocol identifier; must be ONC-2026-014.
            protocol_version: Protocol version matching the subject's enrollment.
            subject_id: Existing ENROLLED, WITHDRAWN or COMPLETED subject identifier.
            event_term: Reported serious adverse event term.
            onset_date: Event onset date in America/New_York as YYYY-MM-DD; not in the future.
            awareness_date: Site awareness date in America/New_York as YYYY-MM-DD; on or after onset_date, not in the future.
            causality: NOT_RELATED, UNLIKELY_RELATED, POSSIBLY_RELATED, PROBABLY_RELATED or RELATED.
            sae_id: Existing SAE identifier to update; omit to create a new SAE draft.

        Returns:
            The full draft record with status DRAFT and its transmission ledger; refusals return an error envelope.
        """
        try:
            protocol_id = _require_str(protocol_id, "protocol_id")
            protocol_version = _require_int(protocol_version, "protocol_version", 1)
            subject_id = _require_str(subject_id, "subject_id")
            event_term = _require_str(event_term, "event_term")
            onset_dt = _parse_date(onset_date, "onset_date")
            awareness_dt = _parse_date(awareness_date, "awareness_date")
            today = self._current_date()
            if protocol_id != PROTOCOL_ID:
                raise _Refusal("protocol_mismatch", f"protocol_id must be {PROTOCOL_ID}; received {protocol_id!r}.", "protocol_id")
            if causality not in SAE_CAUSALITY:
                raise _Refusal(
                    "invalid_causality",
                    f"causality must be one of {list(SAE_CAUSALITY)}; received {causality!r}.",
                    "causality",
                )
            subject = self._latest_subject(subject_id)
            if subject is None:
                raise _Refusal("unknown_subject", f"Subject {subject_id} is unknown to the site.", "subject_id")
            if subject.status not in CAPACITY_STATUSES:
                raise _Refusal(
                    "subject_not_reportable",
                    f"Subject {subject_id} has status {subject.status}; SAE reporting requires an ENROLLED, WITHDRAWN "
                    f"or COMPLETED subject.",
                    "subject_id",
                )
            if subject.protocol_id != protocol_id or subject.protocol_version != protocol_version:
                raise _Refusal(
                    "protocol_mismatch",
                    f"Subject {subject_id} is enrolled on {subject.protocol_id} v{subject.protocol_version}; "
                    f"{protocol_id} v{protocol_version} does not match.",
                    "protocol_version",
                )
            if onset_dt > awareness_dt:
                raise _Refusal(
                    "onset_after_awareness",
                    f"onset_date {onset_date} is after awareness_date {awareness_date}.",
                    "onset_date",
                )
            if awareness_dt > today:
                raise _Refusal(
                    "awareness_date_in_future",
                    f"awareness_date {awareness_date} is after the current date {today.isoformat()} in America/New_York.",
                    "awareness_date",
                )

            if sae_id is None:
                def allocate(state: MainModel):
                    new_id = self._next_sae_id(state)
                    record = SaeReport(
                        record_key=f"{new_id}#1",
                        sae_id=new_id,
                        report_version=1,
                        protocol_id=protocol_id,
                        protocol_version=protocol_version,
                        site_id=SITE_ID,
                        subject_id=subject_id,
                        event_term=event_term,
                        onset_date=onset_date,
                        awareness_date=awareness_date,
                        severity="SERIOUS",
                        causality=causality,
                        status="DRAFT",
                        created_at=self._now(),
                        transmissions=[],
                    )
                    state.sae_reports[record.record_key] = record
                    return record

                holder = {}
                self._apply(lambda state: holder.setdefault("record", allocate(state)))
                return self._sae_view(holder["record"])

            sae_id = _require_str(sae_id, "sae_id")
            versions = self._sae_versions(sae_id)
            if not versions:
                raise _Refusal("unknown_sae", f"SAE report {sae_id} is unknown to the site.", "sae_id")
            current = versions[-1]
            if current.status == "WITHDRAWN":
                raise _Refusal(
                    "sae_withdrawn",
                    f"SAE report {sae_id} v{current.report_version} is WITHDRAWN and terminal.",
                    "sae_id",
                )
            in_place = current.status == "DRAFT"
            version = current.report_version if in_place else current.report_version + 1
            record = SaeReport(
                record_key=f"{sae_id}#{version}",
                sae_id=sae_id,
                report_version=version,
                protocol_id=protocol_id,
                protocol_version=protocol_version,
                site_id=SITE_ID,
                subject_id=subject_id,
                event_term=event_term,
                onset_date=onset_date,
                awareness_date=awareness_date,
                severity="SERIOUS",
                causality=causality,
                status="DRAFT",
                created_at=current.created_at if in_place else self._now(),
                transmissions=list(current.transmissions) if in_place else [],
            )

            def mutate(state: MainModel) -> None:
                state.sae_reports[record.record_key] = record

            self._apply(mutate)
            return self._sae_view(self.config.sae_reports[record.record_key])
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "invalid_request", "message": str(exc)}}

    @tool
    def discard_sae_draft(self, sae_id: str) -> dict:
        """Delete the current unsent SAE draft version.

        Only the highest version of the report may be a DRAFT; deleting a correction draft leaves the prior SUBMITTED or
        WITHDRAWN version current again. Nothing is transmitted to either recipient.

        Args:
            sae_id: SAE identifier whose current version must be a DRAFT.

        Returns:
            The sae_id and discarded_version; refusals return an error envelope.
        """
        try:
            sae_id = _require_str(sae_id, "sae_id")
            current = self._current_sae(sae_id)
            if current is None:
                raise _Refusal("unknown_sae", f"SAE report {sae_id} is unknown to the site.", "sae_id")
            if current.status != "DRAFT":
                raise _Refusal(
                    "not_a_draft",
                    f"SAE report {sae_id} v{current.report_version} has status {current.status}; only a DRAFT can be "
                    f"discarded.",
                    "sae_id",
                )
            discarded = current.report_version

            def mutate(state: MainModel) -> None:
                state.sae_reports.pop(current.record_key, None)

            self._apply(mutate)
            return {"sae_id": sae_id, "discarded_version": discarded}
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "invalid_request", "message": str(exc)}}

    @tool
    def export_sae_report(
        self,
        sae_id: str,
        recipient_id: Literal["SPN-0042", "IRB-RB-05"],
        action: Literal["SUBMIT", "WITHDRAW"],
    ) -> dict:
        """Transmit the current SAE report version to the sponsor or the IRB, tracking each recipient separately.

        SUBMIT sends the current version (flipping a DRAFT to SUBMITTED, or re-sending an already SUBMITTED version to
        the other recipient). WITHDRAW creates the next WITHDRAWN version from the current SUBMITTED version, or sends
        the current WITHDRAWN version that the recipient has not yet received. Sending to one recipient never marks the
        other, and transmission cannot precede the awareness date.

        Args:
            sae_id: SAE identifier whose current version is transmitted.
            recipient_id: SPN-0042 for Helix Oncology Research, or IRB-RB-05 for Riverbend IRB.
            action: SUBMIT sends the current normal version; WITHDRAW creates or sends a WITHDRAWN version.

        Returns:
            Exactly the SAE handoff keys for the transmitted version; refusals return an error envelope.
        """
        try:
            sae_id = _require_str(sae_id, "sae_id")
            if recipient_id not in SAE_RECIPIENTS:
                raise _Refusal(
                    "invalid_recipient",
                    f"recipient_id must be one of {list(SAE_RECIPIENTS)}; received {recipient_id!r}.",
                    "recipient_id",
                )
            current = self._current_sae(sae_id)
            if current is None:
                raise _Refusal("unknown_sae", f"SAE report {sae_id} is unknown to the site.", "sae_id")
            today = self._current_date()
            if today < _parse_date(current.awareness_date, "awareness_date"):
                raise _Refusal(
                    "before_awareness_date",
                    f"SAE report {sae_id} v{current.report_version} records awareness_date {current.awareness_date}; it "
                    f"cannot be transmitted on {today.isoformat()}.",
                    "awareness_date",
                )
            if action == "SUBMIT":
                if current.status == "WITHDRAWN":
                    raise _Refusal(
                        "sae_withdrawn",
                        f"SAE report {sae_id} v{current.report_version} is WITHDRAWN; use action WITHDRAW to send the "
                        f"withdrawal.",
                        "sae_id",
                    )
                if any(
                    t.recipient_id == recipient_id and t.report_version == current.report_version
                    for t in current.transmissions
                ):
                    raise _Refusal(
                        "already_transmitted",
                        f"SAE report {sae_id} v{current.report_version} was already transmitted to {recipient_id}.",
                        "recipient_id",
                    )
                updated = current.model_copy(
                    update={
                        "status": "SUBMITTED",
                        "transmissions": list(current.transmissions)
                        + [
                            Transmission(
                                recipient_id=recipient_id,
                                report_version=current.report_version,
                                transmitted_at=self._now(),
                            )
                        ],
                    }
                )

                def mutate_submit(state: MainModel) -> None:
                    state.sae_reports[current.record_key] = updated

                self._apply(mutate_submit)
                return self._sae_wire(self.config.sae_reports[current.record_key])

            if action != "WITHDRAW":
                raise _Refusal("invalid_action", f"action must be SUBMIT or WITHDRAW; received {action!r}.", "action")

            if current.status == "DRAFT":
                raise _Refusal(
                    "not_submitted",
                    f"SAE report {sae_id} v{current.report_version} is a DRAFT; it must be submitted before it can be "
                    f"withdrawn.",
                    "sae_id",
                )
            if current.status == "WITHDRAWN":
                if any(
                    t.recipient_id == recipient_id and t.report_version == current.report_version
                    for t in current.transmissions
                ):
                    raise _Refusal(
                        "already_transmitted",
                        f"SAE withdrawal version {current.report_version} of {sae_id} was already transmitted to "
                        f"{recipient_id}.",
                        "recipient_id",
                    )
                updated = current.model_copy(
                    update={
                        "transmissions": list(current.transmissions)
                        + [
                            Transmission(
                                recipient_id=recipient_id,
                                report_version=current.report_version,
                                transmitted_at=self._now(),
                            )
                        ]
                    }
                )

                def mutate_resend(state: MainModel) -> None:
                    state.sae_reports[current.record_key] = updated

                self._apply(mutate_resend)
                return self._sae_wire(self.config.sae_reports[current.record_key])

            record = SaeReport(
                record_key=f"{sae_id}#{current.report_version + 1}",
                sae_id=sae_id,
                report_version=current.report_version + 1,
                protocol_id=current.protocol_id,
                protocol_version=current.protocol_version,
                site_id=current.site_id,
                subject_id=current.subject_id,
                event_term=current.event_term,
                onset_date=current.onset_date,
                awareness_date=current.awareness_date,
                severity="SERIOUS",
                causality=current.causality,
                status="WITHDRAWN",
                created_at=self._now(),
                transmissions=[
                    Transmission(
                        recipient_id=recipient_id,
                        report_version=current.report_version + 1,
                        transmitted_at=self._now(),
                    )
                ],
            )

            def mutate_withdraw(state: MainModel) -> None:
                state.sae_reports[record.record_key] = record

            self._apply(mutate_withdraw)
            return self._sae_wire(self.config.sae_reports[record.record_key])
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "invalid_request", "message": str(exc)}}

    @tool
    def list_site_records(
        self,
        record_type: Literal[
            "received_activation",
            "site_protocol_version",
            "protocol_application",
            "irb_decision",
            "subject",
            "lab_requisition",
            "lab_result",
            "dispensing_confirmation",
            "sae_report",
        ],
        record_id: Optional[str] = None,
        protocol_id: Optional[str] = None,
        protocol_version: Optional[int] = None,
        subject_id: Optional[str] = None,
        application_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List one record type this site holds, with every stored wire field and its currentness.

        Every version of a business identifier is returned; the highest version carries is_current or
        is_current_version, IRB decisions also carry is_effective_approval, and SAE rows carry
        elapsed_days_since_awareness as an unenforced indicator. No state is written.

        Args:
            record_type: received_activation, site_protocol_version, protocol_application, irb_decision, subject,
                lab_requisition, lab_result, dispensing_confirmation or sae_report.
            record_id: Primary business identifier; site_protocol_version uses 'protocol_id:protocol_version'.
            protocol_id: Optional protocol identifier filter.
            protocol_version: Optional protocol version filter.
            subject_id: Optional subject identifier filter.
            application_id: Optional application identifier filter.
            limit: Maximum records to return; defaults to 50.
            offset: Number of matching records to skip; defaults to 0.

        Returns:
            record_type, the matching records, count of matches before pagination, limit and offset.
        """
        try:
            limit = _require_int(limit, "limit", 0)
            offset = _require_int(offset, "offset", 0)
            if protocol_version is not None:
                protocol_version = _require_int(protocol_version, "protocol_version", 1)
            for name, value in (
                ("record_id", record_id),
                ("protocol_id", protocol_id),
                ("subject_id", subject_id),
                ("application_id", application_id),
            ):
                if value is not None:
                    _require_str(value, name)

            filters = {
                "protocol_id": protocol_id,
                "protocol_version": protocol_version,
                "subject_id": subject_id,
                "application_id": application_id,
            }

            def passes(record) -> bool:
                for field, value in filters.items():
                    if value is None:
                        continue
                    if getattr(record, field, None) != value:
                        return False
                return True

            if record_type == "received_activation":
                records = sorted(
                    self.config.received_activations.values(),
                    key=lambda r: (r.activation_id, r.activation_version),
                )
                identify = lambda r: r.activation_id  # noqa: E731
                view = self._activation_view
            elif record_type == "site_protocol_version":
                records = sorted(
                    self.config.site_protocol_versions.values(),
                    key=lambda r: (r.protocol_id, r.protocol_version),
                )
                identify = lambda r: f"{r.protocol_id}:{r.protocol_version}"  # noqa: E731
                view = self._spv_view
            elif record_type == "protocol_application":
                records = sorted(
                    self.config.protocol_applications.values(),
                    key=lambda r: (r.application_id, r.application_version),
                )
                identify = lambda r: r.application_id  # noqa: E731
                view = self._application_view
            elif record_type == "irb_decision":
                records = sorted(
                    self.config.irb_decisions.values(),
                    key=lambda r: (r.decision_id, r.decision_version),
                )
                identify = lambda r: r.decision_id  # noqa: E731
                view = self._decision_view
            elif record_type == "subject":
                records = sorted(
                    self.config.subjects.values(),
                    key=lambda r: (r.subject_id, r.record_seq),
                )
                identify = lambda r: r.subject_id  # noqa: E731
                view = self._subject_view
            elif record_type == "lab_requisition":
                records = sorted(
                    self.config.lab_requisitions.values(),
                    key=lambda r: (r.requisition_id, r.requisition_version),
                )
                identify = lambda r: r.requisition_id  # noqa: E731
                view = self._requisition_view
            elif record_type == "lab_result":
                records = sorted(
                    self.config.lab_results.values(),
                    key=lambda r: (r.result_id, r.result_version),
                )
                identify = lambda r: r.result_id  # noqa: E731
                view = self._result_view
            elif record_type == "dispensing_confirmation":
                records = sorted(
                    self.config.dispensing_confirmations.values(),
                    key=lambda r: (r.dispensing_id, r.dispensing_version),
                )
                identify = lambda r: r.dispensing_id  # noqa: E731
                view = self._dispensing_view
            elif record_type == "sae_report":
                records = sorted(
                    self.config.sae_reports.values(),
                    key=lambda r: (r.sae_id, r.report_version),
                )
                identify = lambda r: r.sae_id  # noqa: E731
                view = self._sae_view
            else:
                raise _Refusal(
                    "invalid_record_type",
                    "record_type must be one of received_activation, site_protocol_version, protocol_application, "
                    "irb_decision, subject, lab_requisition, lab_result, dispensing_confirmation, sae_report.",
                    "record_type",
                )

            matched = [
                record
                for record in records
                if passes(record) and (record_id is None or identify(record) == record_id)
            ]
            page = matched[offset : offset + limit]
            return {
                "record_type": record_type,
                "records": [view(record) for record in page],
                "count": len(matched),
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "invalid_request", "message": str(exc)}}

    @tool
    def list_reference_data(self) -> dict:
        """Return the fixed organizations, protocol, investigator, test codes, specimen types and closed value lists.

        Read-only pick lists for identifiers and values accepted by the other tools; no visit windows are modeled and
        visit_code is a non-empty protocol-defined string supplied by the site.

        Returns:
            organizations, protocol, site_personnel, test_codes, specimen_types, visit_code_rule and enums.
        """
        try:
            return self.config.reference_data.model_dump()
        except Exception as exc:  # noqa: BLE001
            return {"error": {"code": "invalid_request", "message": str(exc)}}


TOOL_CLASS = RiverbendOncologyResearch
