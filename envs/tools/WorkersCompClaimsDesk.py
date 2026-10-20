from __future__ import annotations

from datetime import date as _date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------


class DeskProfile(BaseModel):
    """Singleton identity and policy seed for the employer/TPA desk."""
    desk_id: str = Field(..., description="Primary key for the desk identity.")
    tpa_name: str = Field(..., description="Third-party administrator name.")
    employer_name: str = Field(..., description="Self-insured employer name.")
    employer_fein: str = Field(..., description="Employer Federal EIN.")
    self_insured_cert_no: str = Field(..., description="Self-insured certificate number.")
    primary_jurisdiction: str = Field(default="CA", description="Default jurisdiction code.")
    statute: str = Field(..., description="Governing statute.")
    business_day_holidays: List[str] = Field(default=[], description="California holiday dates.")
    policy_windows: Dict[str, int] = Field(
        default={
            "froi_filing_days": 5,
            "first_payment_days": 14,
            "denial_days": 90,
            "sroi_update_days": 14,
        },
        description="Statutory window offsets.",
    )
    created_at: str = Field(..., description="ISO timestamp of desk creation.")


class Jurisdiction(BaseModel):
    """Reference regulatory body defining statutory timing windows."""
    jurisdiction_code: str = Field(..., description="State code.")
    name: str = Field(..., description="Jurisdiction name.")
    froi_filing_days: int = Field(..., ge=0, description="Days from knowledge date to file FROI.")
    first_payment_days: int = Field(..., ge=0, description="Days from knowledge date to first indemnity payment.")
    denial_days: int = Field(..., ge=0, description="Days from knowledge date to denial deadline.")
    sroi_update_days: int = Field(..., ge=0, description="Days from event to SROI transmission.")
    board_approval_required: bool = Field(..., description="Whether settlements require board approval.")
    saww_year: int = Field(..., description="Year of the state average weekly wage.")
    saww_amount: float = Field(..., ge=0, description="State average weekly wage in USD.")


class Claimant(BaseModel):
    """The injured worker ledger record."""
    claimant_id: str = Field(..., description="Primary key identifier.")
    last_name: str = Field(..., description="Claimant's last name.")
    first_name: str = Field(..., description="Claimant's first name.")
    ssn_tail: str = Field(..., pattern=r"^\d{4}$", description="Last 4 digits of SSN.")
    date_of_birth: str = Field(..., description="ISO date of birth.")
    gender: str = Field(default="UNSPECIFIED", description="Gender enum (M/F/UNSPECIFIED).")
    home_address: str = Field(default="", description="Claimant's home address.")
    marital_status: str = Field(default="UNSPECIFIED", description="Marital status enum.")
    mexico_address: bool = Field(default=False, description="Whether claimant has a Mexico address.")
    created_at: str = Field(..., description="ISO timestamp of creation.")


class EmployerRecord(BaseModel):
    """The self-insured employer projection holding rating inputs."""
    employer_id: str = Field(..., description="Primary key of the employer record.")
    name: str = Field(..., description="Employer name.")
    fein: str = Field(..., description="Federal EIN.")
    sic_code: str = Field(..., description="Standard Industrial Classification code.")
    class_code: str = Field(..., description="NCCI class/occupation code.")
    payroll_current: float = Field(..., ge=0, description="Current payroll in USD.")
    expected_loss_rate: float = Field(..., ge=0, description="Expected loss rate per $100 payroll.")
    actual_primary_loss: float = Field(..., ge=0, description="Actual primary loss in USD.")
    actual_excess_loss: float = Field(..., ge=0, description="Actual excess loss in USD.")
    experience_mod: float = Field(..., ge=0, description="Current NCCI experience modification factor.")
    mod_effective_date: str = Field(..., description="Date the current E-Mod becomes effective.")
    status: str = Field(default="ACTIVE", description="Employer record status.")


class Claim(BaseModel):
    """Aggregate root representing the First Report of Injury."""
    claim_id: str = Field(..., description="Primary key identifier.")
    claim_number: str = Field(..., description="Employer-assigned claim number.")
    jurisdiction_code: str = Field(default="CA", description="Jurisdiction code.")
    report_type: str = Field(default="FROI", description="Report type, always 'FROI' at creation.")
    claimant_id: str = Field(..., description="FK to Claimant.")
    employer_id: str = Field(..., description="FK to EmployerRecord.")
    date_of_injury: str = Field(..., description="ISO date of injury.")
    knowledge_date: str = Field(..., description="ISO date the employer learned of the injury.")
    injury_type_code: str = Field(..., description="FROI injury type code.")
    cause_of_injury_code: str = Field(..., description="ANSI Z16.2 cause code.")
    nature_of_injury_code: str = Field(..., description="Nature of injury code.")
    body_part_code: str = Field(..., description="Body part code.")
    occupational_code: str = Field(..., description="NCCI class/occupation code.")
    time_of_injury: str = Field(default="", description="Time of injury (HH:MM).")
    last_work_date: Optional[str] = Field(default=None, description="Date last worked before injury.")
    disability_start_date: Optional[str] = Field(default=None, description="Date disability began.")
    indemnity_flag: str = Field(default="N", description="'Y' or 'N' whether indemnity benefits are payable.")
    medical_only: bool = Field(default=False, description="Whether the claim is medical-only.")
    form5020_filed: bool = Field(default=False, description="Whether the employer Form 5020 report was filed.")
    status: str = Field(default="REPORTED", description="Claim status enum.")
    filing_status: str = Field(default="NOT_FILED", description="Filing status enum.")
    average_weekly_wage: float = Field(default=0.0, ge=0, description="Computed AWW in USD.")
    weekly_benefit_rate: float = Field(default=0.0, ge=0, description="Weekly indemnity benefit rate.")
    saww_cap: bool = Field(default=False, description="Whether the SAWW cap was applied.")
    first_payment_due_date: str = Field(..., description="knowledge_date + first_payment_days.")
    denial_deadline: str = Field(..., description="knowledge_date + denial_days.")
    attorney_retained: bool = Field(default=False, description="Whether claimant retained an attorney.")
    employer_controverted: bool = Field(default=False, description="Whether the employer controverts the claim.")
    created_at: str = Field(..., description="ISO timestamp of claim creation.")
    updated_at: str = Field(..., description="ISO timestamp of last update.")


class BenefitPayment(BaseModel):
    """Indemnity or medical payment cut to the claimant."""
    payment_id: str = Field(..., description="Primary key identifier.")
    claim_id: str = Field(..., description="FK to Claim.")
    payment_date: str = Field(..., description="ISO date of payment.")
    pay_period_start: str = Field(..., description="ISO start of the pay period.")
    pay_period_end: str = Field(..., description="ISO end of the pay period.")
    gross_amount: float = Field(..., ge=0, description="Gross payment amount in USD.")
    deductions: float = Field(default=0.0, ge=0, description="Deductions in USD.")
    net_amount: float = Field(..., ge=0, description="Net payment amount in USD.")
    payment_type: str = Field(..., description="TEMP_DISABILITY, PERM_DISABILITY, MEDICAL, VOC, LITIGATION.")
    status: str = Field(default="ISSUED", description="SCHEDULED, ISSUED, RECOUPED.")
    complies_with_14day: bool = Field(default=False, description="Whether payment complies with the 14-day clock.")


class MedicalProvider(BaseModel):
    """Treating or evaluating provider reference record."""
    provider_id: str = Field(..., description="Primary key identifier.")
    name: str = Field(..., description="Provider name.")
    npi: str = Field(..., description="National Provider Identifier.")
    provider_type: str = Field(..., description="Provider type enum.")
    panel_member: bool = Field(..., description="Whether the provider is on the approved panel.")
    specialty: str = Field(..., description="Provider specialty.")


class MedicalReport(BaseModel):
    """Provider report documenting treatment, MMI, permanent rating, work status."""
    report_id: str = Field(..., description="Primary key identifier.")
    claim_id: str = Field(..., description="FK to Claim.")
    provider_id: str = Field(..., description="FK to MedicalProvider.")
    report_date: str = Field(..., description="ISO date of report.")
    report_type: str = Field(..., description="TREATMENT, PROGRESS, MMI, PERMANENT_RATING.")
    mmi_date: Optional[str] = Field(default=None, description="ISO MMI date, if applicable.")
    impairment_rating_pct: Optional[int] = Field(default=None, ge=0, le=100, description="Impairment rating percentage.")
    work_status: str = Field(default="", description="TOTAL_DISABILITY, PARTIAL, FULL_DUTY, MODIFIED.")
    summary: str = Field(default="", description="Free-text clinical summary.")


class CaseReserve(BaseModel):
    """Outstanding-future-loss estimate per claim."""
    reserve_id: str = Field(..., description="Primary key identifier.")
    claim_id: str = Field(..., description="FK to Claim.")
    indemnity_reserve: float = Field(default=0.0, ge=0, description="Open indemnity reserve in USD.")
    medical_reserve: float = Field(default=0.0, ge=0, description="Open medical reserve in USD.")
    voc_reserve: float = Field(default=0.0, ge=0, description="Open vocational reserve in USD.")
    litigation_reserve: float = Field(default=0.0, ge=0, description="Open litigation reserve in USD.")
    paid_to_date: float = Field(default=0.0, ge=0, description="Cumulative payments on the claim.")
    incurred: float = Field(default=0.0, ge=0, description="paid_to_date + outstanding reserves.")
    set_by: str = Field(default="ADJ-7", description="Adjuster who set the reserve.")
    set_date: str = Field(..., description="ISO date the reserve was set.")
    status: str = Field(default="OPEN", description="OPEN or CLOSED.")


class ReturnToWork(BaseModel):
    """Modified or transitional duty offer."""
    rtw_id: str = Field(..., description="Primary key identifier.")
    claim_id: str = Field(..., description="FK to Claim.")
    offer_date: str = Field(..., description="ISO date of the offer.")
    modified_duty: bool = Field(default=False, description="Whether the position is modified duty.")
    position: str = Field(default="", description="Position offered.")
    offer_accepted: bool = Field(default=False, description="Whether the offer was accepted.")
    accepted_date: Optional[str] = Field(default=None, description="ISO date of acceptance.")
    status: str = Field(default="OFFERED", description="OFFERED, ACCEPTED, REJECTED.")
    release_work_status: str = Field(..., description="Medical release work status.")


class SROI(BaseModel):
    """Subsequent Report of Injury transmission."""
    sroi_id: str = Field(..., description="Primary key identifier.")
    claim_id: str = Field(..., description="FK to Claim.")
    report_date: str = Field(..., description="ISO date the SROI was created/reported.")
    sroi_reason_code: str = Field(..., description="SROI reason code.")
    status: str = Field(default="TRANSMITTED", description="PENDING, TRANSMITTED, ACK, REJECTED.")
    transmission_ref: str = Field(default="", description="Transmission reference identifier.")
    accepted_date: Optional[str] = Field(default=None, description="ISO date of acceptance.")
    due_date: str = Field(..., description="report_date + sroi_update_days.")


class Settlement(BaseModel):
    """Compromise & Release or Stipulation to resolve an ACCEPTED claim."""
    settlement_id: str = Field(..., description="Primary key identifier.")
    claim_id: str = Field(..., description="FK to Claim.")
    settlement_type: str = Field(default="C_AND_R", description="C_AND_R, STIPULATION, TRIAL.")
    gross_amount: float = Field(..., ge=0, description="Gross settlement amount in USD.")
    medical_open: bool = Field(default=False, description="Whether medical benefits remain open.")
    compromise_pct: float = Field(default=100, ge=0, le=100, description="Compromise percentage.")
    lien_balance: float = Field(default=0.0, ge=0, description="Lien balance in USD.")
    board_submission_date: Optional[str] = Field(default=None, description="ISO date submitted to board.")
    board_approval_date: Optional[str] = Field(default=None, description="ISO date of board approval.")
    status: str = Field(default="DRAFT", description="DRAFT, SUBMITTED, APPROVED, REJECTED, WITHDRAWN, PAID.")


class ExperienceModification(BaseModel):
    """NCCI Experience Modification Rating worksheet row."""
    emod_id: str = Field(..., description="Primary key identifier.")
    employer_id: str = Field(..., description="FK to EmployerRecord.")
    rating_effective_date: str = Field(..., description="ISO date the rating becomes effective.")
    primary_excess_losses: float = Field(..., ge=0, description="Primary + excess losses in USD.")
    expected_losses: float = Field(..., gt=0, description="Expected losses in USD.")
    actual_losses: float = Field(..., ge=0, description="Actual losses in USD.")
    ballast_value: float = Field(..., ge=0, description="NCCI ballast value.")
    w_ratio: float = Field(..., ge=0, le=1, description="NCCI W ratio.")
    experience_mod: float = Field(..., ge=0, description="Computed E-Mod.")
    status: str = Field(default="EFFECTIVE", description="Worksheet status.")
    computed_at: str = Field(..., description="ISO timestamp of computation.")


class DeskEvent(BaseModel):
    """Append-only audit ledger."""
    event_id: str = Field(..., description="Primary key identifier.")
    action: str = Field(..., description="Action performed.")
    claim_id: Optional[str] = Field(default=None, description="Related claim, if any.")
    detail: str = Field(default="", description="Event detail.")
    occurred_at: str = Field(..., description="ISO timestamp of the event.")


class ReferenceTable(BaseModel):
    """Control vocabulary table used for get_reference_data."""
    table_name: str = Field(..., description="Table name.")
    rows: List[dict] = Field(default=[], description="Rows of reference data.")


class WorkersCompDB(BaseModel):
    """Top-level scenario model holding the full desk state."""
    current_time: str = Field(
        default="2026-05-15T09:00:00Z",
        description="Current time as an ISO-8601 string; DeskProfile date derives from this.",
    )
    profile: DeskProfile = Field(
        default_factory=lambda: DeskProfile(**DEFAULT_PROFILE),
        description="Singleton desk profile.",
    )
    jurisdictions: Dict[str, Jurisdiction] = Field(default={}, description="Jurisdictions by code.")
    claimants: Dict[str, Claimant] = Field(default={}, description="Claimants by claimant_id.")
    employers: Dict[str, EmployerRecord] = Field(default={}, description="Employers by employer_id.")
    claims: Dict[str, Claim] = Field(default={}, description="Claims by claim_id.")
    payments: Dict[str, BenefitPayment] = Field(default={}, description="Benefit payments by payment_id.")
    providers: Dict[str, MedicalProvider] = Field(default={}, description="Medical providers by provider_id.")
    medical_reports: Dict[str, MedicalReport] = Field(default={}, description="Medical reports by report_id.")
    reserves: Dict[str, CaseReserve] = Field(default={}, description="Case reserves by reserve_id.")
    rtw_offers: Dict[str, ReturnToWork] = Field(default={}, description="Return-to-work offers by rtw_id.")
    srois: Dict[str, SROI] = Field(default={}, description="SROIs by sroi_id.")
    settlements: Dict[str, Settlement] = Field(default={}, description="Settlements by settlement_id.")
    emods: Dict[str, ExperienceModification] = Field(default={}, description="Experience modifications by emod_id.")
    events: List[DeskEvent] = Field(default=[], description="Append-only audit ledger.")
    # ID counters
    claim_seq: int = Field(default=41, description="Next numeric suffix for claim ids.")
    claimant_seq: int = Field(default=1001, description="Next numeric suffix for claimant ids.")
    payment_seq: int = Field(default=90012, description="Next numeric suffix for payment ids.")
    report_seq: int = Field(default=77, description="Next numeric suffix for medical report ids.")
    reserve_seq: int = Field(default=1, description="Next numeric suffix for reserve ids.")
    rtw_seq: int = Field(default=31, description="Next numeric suffix for RTW ids.")
    sroi_seq: int = Field(default=12, description="Next numeric suffix for SROI ids.")
    settlement_seq: int = Field(default=4, description="Next numeric suffix for settlement ids.")
    emod_seq: int = Field(default=12, description="Next numeric suffix for E-Mod ids.")
    event_seq: int = Field(default=1, description="Next numeric suffix for event ids.")
    tx_seq: int = Field(default=99128, description="Next numeric suffix for transmission refs.")


DATABASE_SCHEMA = [
    DeskProfile,
    Jurisdiction,
    Claimant,
    EmployerRecord,
    Claim,
    BenefitPayment,
    MedicalProvider,
    MedicalReport,
    CaseReserve,
    ReturnToWork,
    SROI,
    Settlement,
    ExperienceModification,
    DeskEvent,
    ReferenceTable,
    WorkersCompDB,
]

# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

REFERENCE_DATA = {
    "jurisdictions": [
        {"jurisdiction_code": "CA", "name": "California", "froi_filing_days": 5, "first_payment_days": 14,
         "denial_days": 90, "sroi_update_days": 14, "board_approval_required": True, "saww_year": 2026, "saww_amount": 1565.0},
        {"jurisdiction_code": "TX", "name": "Texas", "froi_filing_days": 8, "first_payment_days": 7,
         "denial_days": 60, "sroi_update_days": 14, "board_approval_required": False, "saww_year": 2026, "saww_amount": 1450.0},
        {"jurisdiction_code": "NY", "name": "New York", "froi_filing_days": 10, "first_payment_days": 18,
         "denial_days": 90, "sroi_update_days": 10, "board_approval_required": True, "saww_year": 2026, "saww_amount": 1500.0},
        {"jurisdiction_code": "FL", "name": "Florida", "froi_filing_days": 7, "first_payment_days": 7,
         "denial_days": 14, "sroi_update_days": 14, "board_approval_required": False, "saww_year": 2026, "saww_amount": 1225.0},
        {"jurisdiction_code": "IL", "name": "Illinois", "froi_filing_days": 5, "first_payment_days": 14,
         "denial_days": 30, "sroi_update_days": 14, "board_approval_required": False, "saww_year": 2026, "saww_amount": 1400.0},
        {"jurisdiction_code": "PA", "name": "Pennsylvania", "froi_filing_days": 7, "first_payment_days": 21,
         "denial_days": 21, "sroi_update_days": 14, "board_approval_required": False, "saww_year": 2026, "saww_amount": 1375.0},
        {"jurisdiction_code": "OH", "name": "Ohio", "froi_filing_days": 8, "first_payment_days": 7,
         "denial_days": 90, "sroi_update_days": 14, "board_approval_required": True, "saww_year": 2026, "saww_amount": 1290.0},
        {"jurisdiction_code": "WA", "name": "Washington", "froi_filing_days": 5, "first_payment_days": 14,
         "denial_days": 60, "sroi_update_days": 14, "board_approval_required": True, "saww_year": 2026, "saww_amount": 1560.0},
        {"jurisdiction_code": "ND", "name": "North Dakota", "froi_filing_days": 10, "first_payment_days": 10,
         "denial_days": 90, "sroi_update_days": 14, "board_approval_required": True, "saww_year": 2026, "saww_amount": 1120.0},
        {"jurisdiction_code": "WY", "name": "Wyoming", "froi_filing_days": 10, "first_payment_days": 10,
         "denial_days": 60, "sroi_update_days": 14, "board_approval_required": True, "saww_year": 2026, "saww_amount": 1100.0},
    ],
    "injury_types": [
        {"code": "FT", "label": "Fatal"},
        {"code": "LT", "label": "Lost-time"},
        {"code": "MT", "label": "Medical-only"},
        {"code": "PD", "label": "Permanent Disability"},
        {"code": "AV", "label": "Aggregate (multiple)"},
    ],
    "cause_of_injury": [
        {"code": "01", "label": "Struck by"},
        {"code": "02", "label": "Struck against"},
        {"code": "05", "label": "Caught in/under"},
        {"code": "07", "label": "Fall to lower level"},
        {"code": "08", "label": "Fall same level"},
        {"code": "17", "label": "Overexertion"},
        {"code": "21", "label": "Cumulative injury"},
        {"code": "24", "label": "Motor vehicle"},
        {"code": "31", "label": "Contact with temperature extremes"},
    ],
    "nature_of_injury": [
        {"code": "02", "label": "Amputation"},
        {"code": "06", "label": "Asphyxiation"},
        {"code": "10", "label": "Contusion"},
        {"code": "15", "label": "Electric shock"},
        {"code": "20", "label": "Fracture"},
        {"code": "22", "label": "Strain/Sprain"},
        {"code": "26", "label": "Multiple injuries"},
        {"code": "38", "label": "Mental stress"},
    ],
    "body_part": [
        {"code": "010", "label": "Head"},
        {"code": "200", "label": "Neck"},
        {"code": "330", "label": "Shoulder"},
        {"code": "420", "label": "Arm"},
        {"code": "530", "label": "Wrist"},
        {"code": "520", "label": "Hand"},
        {"code": "740", "label": "Knee"},
        {"code": "800", "label": "Foot"},
        {"code": "900", "label": "Multiple"},
    ],
    "occupational_code": [
        {"code": "8810", "label": "Clerical office"},
        {"code": "9083", "label": "Data processing"},
        {"code": "9101", "label": "Restaurant"},
        {"code": "5022", "label": "Masonry"},
        {"code": "5341", "label": "Machine shop"},
        {"code": "7448", "label": "Janitorial"},
        {"code": "0106", "label": "Landscape"},
        {"code": "7380", "label": "Drivers"},
    ],
    "provider_type": [
        {"code": "TREATING_EMPLOYER_DESIGNATED", "label": "Treating (employer-designated)"},
        {"code": "TREATING_INJURED_CHOICE", "label": "Treating (injured worker's choice)"},
        {"code": "PANEL_QME", "label": "Panel QME"},
        {"code": "AME", "label": "Agreed Medical Examiner"},
        {"code": "SECOND_OPINION", "label": "Second Opinion"},
    ],
    "sroi_reason_code": [
        {"code": "Acceptance", "label": "Acceptance"},
        {"code": "Denial", "label": "Denial"},
        {"code": "Return to Work", "label": "Return to Work"},
        {"code": "Modified Duty", "label": "Modified Duty"},
        {"code": "MMI", "label": "Maximum Medical Improvement"},
        {"code": "Settlement", "label": "Settlement"},
        {"code": "Suspension", "label": "Suspension"},
        {"code": "Reopened", "label": "Reopened"},
    ],
    "settlement_type": [
        {"code": "C_AND_R", "label": "Compromise & Release"},
        {"code": "STIPULATION", "label": "Stipulation with Request for Award"},
        {"code": "TRIAL", "label": "Trial"},
    ],
    "claim_status": [
        {"code": "REPORTED", "label": "Reported"},
        {"code": "PENDING_DETERMINATION", "label": "Pending determination"},
        {"code": "ACCEPTED", "label": "Accepted"},
        {"code": "DENIED", "label": "Denied"},
        {"code": "AGREED", "label": "Agreed"},
        {"code": "SETTLED", "label": "Settled"},
        {"code": "CLOSED", "label": "Closed"},
    ],
    "payment_type": [
        {"code": "TEMP_DISABILITY", "label": "Temporary disability"},
        {"code": "PERM_DISABILITY", "label": "Permanent disability"},
        {"code": "MEDICAL", "label": "Medical"},
        {"code": "VOC", "label": "Vocational"},
        {"code": "LITIGATION", "label": "Litigation"},
    ],
    "work_status": [
        {"code": "TOTAL_DISABILITY", "label": "Total disability"},
        {"code": "PARTIAL", "label": "Partial"},
        {"code": "FULL_DUTY", "label": "Full duty"},
        {"code": "MODIFIED", "label": "Modified duty"},
    ],
    "reserve_class": [
        {"code": "IND", "label": "Indemnity"},
        {"code": "MED", "label": "Medical"},
        {"code": "VOC", "label": "Vocational"},
        {"code": "LIT", "label": "Litigation"},
    ],
    "deadline_kind": [
        {"code": "FROI_FILING", "label": "FROI filing", "due_offset_days": "jurisdiction.froi_filing_days"},
        {"code": "FIRST_INDEMNITY_PAYMENT", "label": "First indemnity payment", "due_offset_days": "jurisdiction.first_payment_days"},
        {"code": "DENIAL_RESPONSE", "label": "Denial response", "due_offset_days": "jurisdiction.denial_days"},
        {"code": "SROI_UPDATE", "label": "SROI update", "due_offset_days": "jurisdiction.sroi_update_days"},
        {"code": "BOARD_APPROVAL", "label": "Board approval", "due_offset_days": "60"},
        {"code": "RESERVE_REVIEW", "label": "Reserve review", "due_offset_days": "90"},
        {"code": "EMOD_EFFECTIVE", "label": "E-Mod effective", "due_offset_days": "0"},
    ],
    "providers": [
        {"provider_id": "PROV-1", "name": "Dr. A. Chen", "npi": "1000000001", "provider_type": "TREATING_EMPLOYER_DESIGNATED", "panel_member": True, "specialty": "Occupational Medicine"},
        {"provider_id": "PROV-2", "name": "Dr. R. Patel", "npi": "1000000002", "provider_type": "TREATING_INJURED_CHOICE", "panel_member": True, "specialty": "Orthopedics"},
        {"provider_id": "PROV-3", "name": "Dr. M. Nguyen", "npi": "1000000003", "provider_type": "PANEL_QME", "panel_member": True, "specialty": "Physical Medicine"},
        {"provider_id": "PROV-4", "name": "Dr. K. Brooks", "npi": "1000000004", "provider_type": "AME", "panel_member": True, "specialty": "Neurology"},
        {"provider_id": "PROV-5", "name": "Dr. L. Alvarez", "npi": "1000000005", "provider_type": "PANEL_QME", "panel_member": True, "specialty": "Orthopedics"},
        {"provider_id": "PROV-6", "name": "Dr. J. Smith", "npi": "1000000006", "provider_type": "SECOND_OPINION", "panel_member": False, "specialty": "General"},
        {"provider_id": "PROV-7", "name": "Dr. T. Wilson", "npi": "1000000007", "provider_type": "TREATING_EMPLOYER_DESIGNATED", "panel_member": True, "specialty": "General Surgery"},
    ],
}

DEFAULT_EMPLOYER = {
    "employer_id": "EMP-001",
    "name": "Acme Manufacturing",
    "fein": "95-1234567",
    "sic_code": "3491",
    "class_code": "8810",
    "payroll_current": 25000000.0,
    "expected_loss_rate": 0.85,
    "actual_primary_loss": 185000.0,
    "actual_excess_loss": 42000.0,
    "experience_mod": 0.92,
    "mod_effective_date": "2026-07-01",
    "status": "ACTIVE",
}

DEFAULT_PROFILE = {
    "desk_id": "DSK-CA-001",
    "tpa_name": "Golden State TPA",
    "employer_name": "Acme Manufacturing",
    "employer_fein": "95-1234567",
    "self_insured_cert_no": "SI-CA-88231",
    "primary_jurisdiction": "CA",
    "statute": "California Labor Code",
    "business_day_holidays": ["2026-01-01", "2026-05-25"],
    "policy_windows": {
        "froi_filing_days": 5,
        "first_payment_days": 14,
        "denial_days": 90,
        "sroi_update_days": 14,
    },
    "created_at": "2026-01-01T00:00:00Z",
}

ALLOWED_CAUSE = {"01", "02", "05", "07", "08", "17", "21", "24", "31"}
ALLOWED_NATURE = {"02", "06", "10", "15", "20", "22", "26", "38"}
ALLOWED_BODY = {"010", "200", "330", "420", "530", "520", "740", "800", "900"}
ALLOWED_OCC = {"8810", "9083", "9101", "5022", "5341", "7448", "0106", "7380"}
ALLOWED_INJURY = {"FT", "LT", "MT", "PD", "AV"}
ALLOWED_PAYMENT_TYPE = {"TEMP_DISABILITY", "PERM_DISABILITY", "MEDICAL", "VOC", "LITIGATION"}
ALLOWED_REPORT_TYPE = {"TREATMENT", "PROGRESS", "MMI", "PERMANENT_RATING"}
ALLOWED_WORK_STATUS = {"TOTAL_DISABILITY", "PARTIAL", "FULL_DUTY", "MODIFIED"}
ALLOWED_SROI_REASON = {"Acceptance", "Denial", "Return to Work", "Modified Duty", "MMI", "Settlement", "Suspension", "Reopened"}
ALLOWED_SETTLEMENT_TYPE = {"C_AND_R", "STIPULATION", "TRIAL"}
ALLOWED_STATUS = {"REPORTED", "PENDING_DETERMINATION", "ACCEPTED", "DENIED", "AGREED", "SETTLED", "CLOSED"}
ALLOWED_FILING_STATUS = {"NOT_FILED", "FILED", "RELIEF_GRANTED"}
ALLOWED_PAYMENT_STATUS = {"SCHEDULED", "ISSUED", "RECOUPED"}
ALLOWED_RESERVE_STATUS = {"OPEN", "CLOSED"}
ALLOWED_RTW_STATUS = {"OFFERED", "ACCEPTED", "REJECTED"}
ALLOWED_SROI_STATUS = {"PENDING", "TRANSMITTED", "ACK", "REJECTED"}
ALLOWED_SETTLEMENT_STATUS = {"DRAFT", "SUBMITTED", "APPROVED", "REJECTED", "WITHDRAWN", "PAID"}
ALLOWED_DEADLINE_KIND = {
    "FROI_FILING", "FIRST_INDEMNITY_PAYMENT", "DENIAL_RESPONSE",
    "SROI_UPDATE", "BOARD_APPROVAL", "RESERVE_REVIEW", "EMOD_EFFECTIVE",
}


def _valid(values) -> str:
    """Render a closed vocabulary as a deterministic, sorted, comma-separated list."""
    return ", ".join(sorted(str(v) for v in values))

AUTHORING_POLICY = {
    "seed": ["/profile", "/claimants", "/claims", "/employers"],
    "advance": ["/current_time", "/claims/*/updated_at", "/events"],
    "protected": [
        "/profile/desk_id", "/claims/*/claim_id", "/claims/*/claimant_id",
        "/claims/*/employer_id", "/claimants/*/claimant_id",
    ],
    "collections": {
        "/claims": {"key": "claim_id", "counter": "/claim_seq"},
        "/claimants": {"key": "claimant_id", "counter": "/claimant_seq"},
        "/payments": {"key": "payment_id", "counter": "/payment_seq"},
        "/medical_reports": {"key": "report_id", "counter": "/report_seq"},
        "/reserves": {"key": "reserve_id", "counter": "/reserve_seq"},
        "/rtw_offers": {"key": "rtw_id", "counter": "/rtw_seq"},
        "/srois": {"key": "sroi_id", "counter": "/sroi_seq"},
        "/settlements": {"key": "settlement_id", "counter": "/settlement_seq"},
        "/emods": {"key": "emod_id", "counter": "/emod_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain-invariant validation for authored changes."""
    # Claims must retain their identity and foreign keys.
    before_claims = before.get("claims", {})
    after_claims = after.get("claims", {})
    for cid in after_claims:
        if cid in before_claims:
            bc = before_claims[cid]
            ac = after_claims[cid]
            if ac.get("claimant_id") != bc.get("claimant_id"):
                raise ValueError(
                    f"Claim {cid}.claimant_id must not change (was {bc.get('claimant_id')})."
                )
            if ac.get("employer_id") != bc.get("employer_id"):
                raise ValueError(
                    f"Claim {cid}.employer_id must not change (was {bc.get('employer_id')})."
                )
    # A weekly_benefit_rate must equal 2/3 AWW capped at 2x SAWW.
    # (Domain check only catches gross inconsistency; precise cap handled by tools.)
    for cid, ac in after_claims.items():
        aww = ac.get("average_weekly_wage") or 0.0
        rate = ac.get("weekly_benefit_rate") or 0.0
        if abs(rate - (2 / 3) * aww) > 1e-9 and aww > 0:
            raise ValueError(
                f"Claim {cid}.weekly_benefit_rate {rate} does not equal 2/3 AWW ({aww})."
            )


class WorkersCompClaimsDesk:
    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        if not config or "profile" not in config:
            config = self._default_config(config or {})
        self.config = WorkersCompDB(**config)

    @staticmethod
    def _default_config(config: dict) -> dict:
        """Build a full default config so TOOL_CLASS({}) is fully functional."""
        cfg = dict(config)
        if "profile" not in cfg:
            cfg["profile"] = {
                "desk_id": "DSK-CA-001",
                "tpa_name": "Golden State TPA",
                "employer_name": "Acme Manufacturing",
                "employer_fein": "95-1234567",
                "self_insured_cert_no": "SI-CA-88231",
                "primary_jurisdiction": "CA",
                "statute": "California Labor Code",
                "business_day_holidays": ["2026-01-01", "2026-05-25"],
                "policy_windows": {
                    "froi_filing_days": 5,
                    "first_payment_days": 14,
                    "denial_days": 90,
                    "sroi_update_days": 14,
                },
                "created_at": "2026-01-01T00:00:00Z",
            }
        if "current_time" not in cfg:
            cfg["current_time"] = "2026-05-15T09:00:00Z"
        if not cfg.get("jurisdictions"):
            cfg["jurisdictions"] = {j["jurisdiction_code"]: j for j in REFERENCE_DATA["jurisdictions"]}
        if not cfg.get("providers"):
            cfg["providers"] = {p["provider_id"]: p for p in REFERENCE_DATA["providers"]}
        if not cfg.get("employers"):
            cfg["employers"] = {"EMP-001": dict(DEFAULT_EMPLOYER)}
        if not cfg.get("claimants"):
            cfg.setdefault("claimant_seq", 1001)
        else:
            cfg.setdefault("claimant_seq", 1001)
        cfg.setdefault("claim_seq", 41)
        return cfg

    # -- helpers ------------------------------------------------------------

    def _today(self) -> str:
        return self.config.current_time[:10]

    def _now(self) -> str:
        return self.config.current_time

    def _timestamp(self) -> str:
        return self.config.current_time

    def _jurisdiction(self, code: str) -> Jurisdiction:
        return self.config.jurisdictions[code]

    def _err(self, code: str, message: str, documentation: str = "") -> dict:
        err = {"code": code, "message": message}
        if documentation:
            err["documentation"] = documentation
        return {"error": err}

    def _add_event(self, action: str, claim_id: Optional[str], detail: str) -> None:
        seq = self.config.event_seq
        self.config.event_seq = seq + 1
        self.config.events.append(
            DeskEvent(
                event_id=f"EV-{seq:04d}",
                action=action,
                claim_id=claim_id,
                detail=detail,
                occurred_at=self._timestamp(),
            )
        )

    def _next_payment_id(self) -> str:
        self.config.payment_seq += 1
        return f"PAY-{self.config.payment_seq}"

    def _next_claim_id(self, year: int) -> str:
        self.config.claim_seq += 1
        return f"WC-{year}-{self.config.claim_seq:04d}"

    def _claim_number(self, claim_id: str) -> str:
        return "SIE-" + claim_id[3:]

    def _next_report_id(self) -> str:
        self.config.report_seq += 1
        return f"REP-{self.config.report_seq}"

    def _next_reserve_id(self) -> str:
        self.config.reserve_seq += 1
        return f"RSV-{self.config.reserve_seq}"

    def _next_rtw_id(self) -> str:
        self.config.rtw_seq += 1
        return f"RTW-{self.config.rtw_seq}"

    def _next_sroi_id(self) -> str:
        self.config.sroi_seq += 1
        return f"SROI-{self.config.sroi_seq}"

    def _next_settlement_id(self) -> str:
        self.config.settlement_seq += 1
        return f"STL-{self.config.settlement_seq}"

    def _next_emod_id(self) -> str:
        self.config.emod_seq += 1
        return f"EMOD-{self.config.emod_seq}"

    def _tx_ref(self) -> str:
        self.config.tx_seq += 1
        return f"TX-{self.config.tx_seq}"

    def _parse_date(self, value: str) -> _date:
        return datetime.strptime(value, "%Y-%m-%d").date()

    def _add_days(self, iso: str, days: int) -> str:
        d = self._parse_date(iso)
        return (d + timedelta(days=days)).isoformat()

    def _rate(self, claim: Claim) -> float:
        jur = self._jurisdiction(claim.jurisdiction_code)
        cap = 2.0 * jur.saww_amount
        raw = (2.0 / 3.0) * claim.average_weekly_wage
        return min(raw, cap)

    def _saww_cap_applied(self, claim: Claim) -> bool:
        jur = self._jurisdiction(claim.jurisdiction_code)
        return (2.0 / 3.0) * claim.average_weekly_wage > 2.0 * jur.saww_amount

    def _recompute_rate(self, claim: Claim) -> None:
        claim.weekly_benefit_rate = self._rate(claim)
        claim.saww_cap = self._saww_cap_applied(claim)

    def _open_reserve(self, claim_id: str) -> Optional[CaseReserve]:
        for r in self.config.reserves.values():
            if r.claim_id == claim_id and r.status == "OPEN":
                return r
        return None

    def _payments_for(self, claim_id: str) -> List[BenefitPayment]:
        return sorted(
            [p for p in self.config.payments.values() if p.claim_id == claim_id],
            key=lambda p: p.payment_date,
        )

    def _paid_to_date(self, claim_id: str) -> float:
        return round(sum(p.gross_amount for p in self._payments_for(claim_id)), 2)

    def _class_reserve_balance(self, reserve: CaseReserve, payment_type: str) -> float:
        cls_map = {
            "TEMP_DISABILITY": "indemnity",
            "PERM_DISABILITY": "indemnity",
            "MEDICAL": "medical",
            "VOC": "voc",
            "LITIGATION": "litigation",
        }
        attr = cls_map.get(payment_type, "indemnity") + "_reserve"
        return getattr(reserve, attr)

    def _decrement_class_reserve(self, reserve: CaseReserve, payment_type: str, amount: float) -> None:
        cls_map = {
            "TEMP_DISABILITY": "indemnity",
            "PERM_DISABILITY": "indemnity",
            "MEDICAL": "medical",
            "VOC": "voc",
            "LITIGATION": "litigation",
        }
        attr = cls_map.get(payment_type, "indemnity") + "_reserve"
        setattr(reserve, attr, round(getattr(reserve, attr) - amount, 2))

    def _recompute_incurred(self, reserve: CaseReserve) -> None:
        reserve.paid_to_date = self._paid_to_date(reserve.claim_id)
        outstanding = (
            reserve.indemnity_reserve
            + reserve.medical_reserve
            + reserve.voc_reserve
            + reserve.litigation_reserve
        )
        reserve.incurred = round(reserve.paid_to_date + outstanding, 2)

    def _claim_has_state_change_sroi(self, claim_id: str, reason: str) -> bool:
        for s in self.config.srois.values():
            if s.claim_id == claim_id and s.sroi_reason_code == reason and s.status in ("TRANSMITTED", "ACK"):
                return True
        return False

    def _claim_dict(self, claim: Claim) -> dict:
        return claim.model_dump()

    def _reserve_serialize(self, r: CaseReserve) -> dict:
        """Return a reserve copy with paid_to_date/incurred recomputed for reading only."""
        d = r.model_dump()
        paid = self._paid_to_date(r.claim_id)
        outstanding = (
            r.indemnity_reserve + r.medical_reserve + r.voc_reserve + r.litigation_reserve
        )
        d["paid_to_date"] = paid
        d["incurred"] = round(paid + outstanding, 2)
        return d

    def _claim_projection(self, claim: Claim) -> dict:
        reserve = self._open_reserve(claim.claim_id)
        incurred = reserve.incurred if reserve else self._paid_to_date(claim.claim_id)
        return {
            "claim_id": claim.claim_id,
            "status": claim.status,
            "indemnity_flag": claim.indemnity_flag,
            "date_of_injury": claim.date_of_injury,
            "weekly_benefit_rate": claim.weekly_benefit_rate,
            "incurred": incurred,
        }

    def _validate_codes(self, injury_type_code, cause_of_injury_code, nature_of_injury_code,
                        body_part_code, occupational_code) -> Optional[dict]:
        if injury_type_code not in ALLOWED_INJURY:
            return self._err(
                "INVALID_CODE",
                f"injury_type_code '{injury_type_code}' is not a valid FROI injury type. "
                f"Valid values: {_valid(ALLOWED_INJURY)}.",
            )
        if cause_of_injury_code not in ALLOWED_CAUSE:
            return self._err(
                "INVALID_CODE",
                f"cause_of_injury_code '{cause_of_injury_code}' is not a valid ANSI Z16.2 code. "
                f"Valid values: {_valid(ALLOWED_CAUSE)}.",
            )
        if nature_of_injury_code not in ALLOWED_NATURE:
            return self._err(
                "INVALID_CODE",
                f"nature_of_injury_code '{nature_of_injury_code}' is not a valid nature-of-injury code. "
                f"Valid values: {_valid(ALLOWED_NATURE)}.",
            )
        if body_part_code not in ALLOWED_BODY:
            return self._err(
                "INVALID_CODE",
                f"body_part_code '{body_part_code}' is not a valid body-part code. "
                f"Valid values: {_valid(ALLOWED_BODY)}.",
            )
        if occupational_code not in ALLOWED_OCC:
            return self._err(
                "INVALID_CODE",
                f"occupational_code '{occupational_code}' is not a valid NCCI class/occupation code. "
                f"Valid values: {_valid(ALLOWED_OCC)}.",
            )
        return None

    # -- read tools --------------------------------------------------------

    @tool
    def get_desk_profile(self) -> dict:
        """Return the singleton DeskProfile plus the desk's simulated date.

        Args:
            None.

        Returns:
            Dictionary of the desk profile fields with an added 'today' that is
            the date part of the desk's current_time clock.
        """
        profile = self.config.profile.model_dump()
        profile["today"] = self._today()
        return profile

    @tool
    def get_reference_data(self, table: str, query: str = "", limit: int = 20) -> dict:
        """Query a controlled-vocabulary reference table with optional fuzzy search.

        Args:
            table: Reference table name.
            query: Optional substring query.
            limit: Maximum rows to return.

        Returns:
            Dictionary with matching rows, total and limit.
        """
        if table not in REFERENCE_DATA:
            return self._err(
                "UNKNOWN_TABLE",
                f"Reference table '{table}' does not exist. "
                f"Valid values: {_valid(REFERENCE_DATA)}.",
                "get_reference_data",
            )
        rows = REFERENCE_DATA[table]
        if query:
            q = query.lower()
            rows = [r for r in rows if q in str(r).lower()]
        result = rows[:limit]
        return {"rows": result, "total": len(rows), "limit": limit}

    @tool
    def list_employers(self, limit: int = 20, offset: int = 0) -> dict:
        """List employer account rows.

        Args:
            limit: Maximum rows to return.
            offset: Pagination offset.

        Returns:
            Dictionary with employers, total, limit.
        """
        employers = sorted(self.config.employers.values(), key=lambda e: e.employer_id)
        total = len(employers)
        page = [e.model_dump() for e in employers[offset:offset + limit]]
        return {"employers": page, "total": total, "limit": limit}

    @tool
    def get_employer(self, employer_id: str) -> dict:
        """Get a single employer record by id.

        Args:
            employer_id: Primary key of the employer.

        Returns:
            Dictionary of the employer record.
        """
        e = self.config.employers.get(employer_id)
        if e is None:
            return self._err("EMPLOYER_NOT_FOUND", f"Employer {employer_id} does not exist.")
        return e.model_dump()

    @tool
    def list_claimants(self, limit: int = 20, offset: int = 0) -> dict:
        """List claimants in the injured-worker ledger.

        Args:
            limit: Maximum rows to return.
            offset: Pagination offset.

        Returns:
            Dictionary with claimants, total, limit.
        """
        claimants = sorted(self.config.claimants.values(), key=lambda c: c.claimant_id)
        total = len(claimants)
        page = [c.model_dump() for c in claimants[offset:offset + limit]]
        return {"claimants": page, "total": total, "limit": limit}

    @tool
    def get_claimant(self, claimant_id: str) -> dict:
        """Get a single claimant by id.

        Args:
            claimant_id: Primary key of the claimant.

        Returns:
            Dictionary of the claimant record.
        """
        c = self.config.claimants.get(claimant_id)
        if c is None:
            return self._err("CLAIMANT_NOT_FOUND", f"Claimant {claimant_id} does not exist.")
        return c.model_dump()

    @tool
    def create_claimant(self, last_name: str, first_name: str, ssn_tail: str,
                        date_of_birth: str, gender: str = "UNSPECIFIED",
                        home_address: str = "", marital_status: str = "UNSPECIFIED",
                        mexico_address: bool = False) -> dict:
        """Create a claimant record in the injured-worker ledger.

        Args:
            last_name: Claimant's last name.
            first_name: Claimant's first name.
            ssn_tail: Last 4 digits of SSN.
            date_of_birth: ISO date of birth.
            gender: M, F, or UNSPECIFIED.
            home_address: Home address.
            marital_status: Marital status enum.
            mexico_address: Whether claimant has a Mexico address.

        Returns:
            Dictionary of the created claimant.
        """
        if len(ssn_tail) != 4 or not ssn_tail.isdigit():
            return self._err("INVALID_SSN_TAIL", "ssn_tail must be exactly 4 digits.")
        try:
            dob = self._parse_date(date_of_birth)
        except ValueError:
            return self._err("INVALID_DOB", f"date_of_birth '{date_of_birth}' is not a valid date.")
        today = self._parse_date(self._today())
        if dob > today:
            return self._err("INVALID_DOB", "date_of_birth must not be in the future.")
        if gender not in ("M", "F", "UNSPECIFIED"):
            return self._err(
                "INVALID_GENDER",
                f"gender '{gender}' is not valid. Valid values: {_valid(('M', 'F', 'UNSPECIFIED'))}.",
            )

        seq = self.config.claimant_seq
        self.config.claimant_seq += 1
        cid = f"CLM-{seq}"
        claimant = Claimant(
            claimant_id=cid,
            last_name=last_name,
            first_name=first_name,
            ssn_tail=ssn_tail,
            date_of_birth=date_of_birth,
            gender=gender,
            home_address=home_address,
            marital_status=marital_status,
            mexico_address=mexico_address,
            created_at=self._timestamp(),
        )
        self.config.claimants[cid] = claimant
        self._add_event("CREATE_CLAIMANT", None, f"Claimant {cid} created for {first_name} {last_name}.")
        return claimant.model_dump()

    # -- claim workflow ----------------------------------------------------

    @tool
    def report_injury(
        self,
        claimant_id: str,
        employer_id: str,
        date_of_injury: str,
        knowledge_date: str,
        injury_type_code: str,
        cause_of_injury_code: str,
        nature_of_injury_code: str,
        body_part_code: str,
        occupational_code: str,
        indemnity_flag: str,
        time_of_injury: str = "",
        last_work_date: Optional[str] = None,
        disability_start_date: Optional[str] = None,
        medical_only: bool = False,
    ) -> dict:
        """Create a FROI Claim record, the entry point of the claim lifecycle.

        Args:
            claimant_id: FK to Claimant.
            employer_id: FK to EmployerRecord.
            date_of_injury: ISO date of injury.
            knowledge_date: ISO date the employer learned of the injury.
            injury_type_code: FROI injury type code.
            cause_of_injury_code: ANSI cause code.
            nature_of_injury_code: Nature of injury code.
            body_part_code: Body part code.
            occupational_code: NCCI class/occupation code.
            indemnity_flag: 'Y' or 'N'.
            time_of_injury: Time of injury (HH:MM).
            last_work_date: Date last worked.
            disability_start_date: Date disability began.
            medical_only: Whether the claim is medical-only.

        Returns:
            Dictionary of the created Claim.
        """
        # Validate codes.
        code_err = self._validate_codes(
            injury_type_code, cause_of_injury_code, nature_of_injury_code,
            body_part_code, occupational_code,
        )
        if code_err:
            return code_err

        if indemnity_flag not in ("Y", "N"):
            return self._err(
                "INVALID_CODE",
                f"indemnity_flag '{indemnity_flag}' is not valid. Valid values: {_valid(('Y', 'N'))}.",
            )
        if time_of_injury:
            try:
                datetime.strptime(time_of_injury, "%H:%M")
            except ValueError:
                return self._err("INVALID_TIME", f"time_of_injury '{time_of_injury}' must be HH:MM or empty.")

        # Validations.
        claimant = self.config.claimants.get(claimant_id)
        if claimant is None:
            return self._err("CLAIMANT_NOT_FOUND", f"Claimant {claimant_id} does not exist.")
        if employer_id not in self.config.employers:
            return self._err("EMPLOYER_NOT_FOUND", f"Employer {employer_id} does not exist.")

        try:
            doi = self._parse_date(date_of_injury)
            kd = self._parse_date(knowledge_date)
        except ValueError:
            return self._err("INVALID_DATE", "date_of_injury or knowledge_date is not a valid date.")
        today = self._parse_date(self._today())
        if doi > today or kd > today:
            return self._err("DATE_IN_FUTURE", "date_of_injury and knowledge_date must not be in the future.")
        if kd < doi:
            return self._err("INVALID_DATE", "knowledge_date must not precede date_of_injury.")

        if last_work_date:
            try:
                lwd = self._parse_date(last_work_date)
                if lwd > doi:
                    return self._err("INVALID_DATE", "last_work_date must not be after date_of_injury.")
            except ValueError:
                return self._err("INVALID_DATE", "last_work_date is not a valid date.")
        if disability_start_date:
            try:
                dsd = self._parse_date(disability_start_date)
                if dsd < doi:
                    return self._err("INVALID_DATE", "disability_start_date must not precede date_of_injury.")
            except ValueError:
                return self._err("INVALID_DATE", "disability_start_date is not a valid date.")

        # PRIOR_OPEN_CLAIM: same claimant+date_of_injury where claim not terminal.
        for c in self.config.claims.values():
            if c.claimant_id == claimant_id and c.date_of_injury == date_of_injury \
                    and c.status not in ("CLOSED",):
                return self._err(
                    "PRIOR_OPEN_CLAIM",
                    f"Claimant {claimant_id} already has an open claim {c.claim_id} on {date_of_injury}.",
                )

        jur = self._jurisdiction("CA")
        year = doi.year
        cid = self._next_claim_id(year)
        due = self._add_days(knowledge_date, jur.first_payment_days)
        denial = self._add_days(knowledge_date, jur.denial_days)
        now = self._timestamp()
        claim = Claim(
            claim_id=cid,
            claim_number=self._claim_number(cid),
            jurisdiction_code=jur.jurisdiction_code,
            report_type="FROI",
            claimant_id=claimant_id,
            employer_id=employer_id,
            date_of_injury=date_of_injury,
            knowledge_date=knowledge_date,
            injury_type_code=injury_type_code,
            cause_of_injury_code=cause_of_injury_code,
            nature_of_injury_code=nature_of_injury_code,
            body_part_code=body_part_code,
            occupational_code=occupational_code,
            time_of_injury=time_of_injury,
            last_work_date=last_work_date,
            disability_start_date=disability_start_date,
            indemnity_flag=indemnity_flag,
            medical_only=medical_only,
            status="REPORTED",
            filing_status="NOT_FILED",
            first_payment_due_date=due,
            denial_deadline=denial,
            created_at=now,
            updated_at=now,
        )
        self.config.claims[cid] = claim
        self._add_event("REPORT_INJURY", cid, f"FROI created for claim {cid}.")
        return self._claim_dict(claim)

    @tool
    def get_claim(self, claim_id: str) -> dict:
        """Return the full Claim aggregate with nested collections.

        Args:
            claim_id: Primary key of the claim.

        Returns:
            Dictionary of the claim with benefit_payments, case_reserves, srois,
            medical_reports, rtw_offer_ids (list of ReturnToWork ids), and settlement.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return self._err("CLAIM_NOT_FOUND", f"Claim {claim_id} does not exist.")
        payments = [self._payment_summary(p) for p in sorted(
            (p for p in self.config.payments.values() if p.claim_id == claim_id),
            key=lambda p: p.payment_date,
        )]
        reserves = [self._reserve_serialize(r) for r in sorted(
            (r for r in self.config.reserves.values() if r.claim_id == claim_id),
            key=lambda r: r.reserve_id,
        )]
        srois = [s.model_dump() for s in sorted(
            (s for s in self.config.srois.values() if s.claim_id == claim_id),
            key=lambda s: s.report_date,
        )]
        reports = [r.model_dump() for r in sorted(
            (r for r in self.config.medical_reports.values() if r.claim_id == claim_id),
            key=lambda r: r.report_date,
        )]
        rtw_offer_ids = [r.rtw_id for r in sorted(
            (r for r in self.config.rtw_offers.values() if r.claim_id == claim_id),
            key=lambda r: r.offer_date,
        )]
        settlement = None
        for s in self.config.settlements.values():
            if s.claim_id == claim_id:
                settlement = s.model_dump()
                break
        out = claim.model_dump()
        out["benefit_payments"] = payments
        out["case_reserves"] = reserves
        out["srois"] = srois
        out["medical_reports"] = reports
        out["rtw_offer_ids"] = rtw_offer_ids
        out["settlement"] = settlement
        return out

    def _payment_summary(self, p: BenefitPayment) -> dict:
        return {
            "payment_id": p.payment_id,
            "payment_date": p.payment_date,
            "gross_amount": p.gross_amount,
            "payment_type": p.payment_type,
            "status": p.status,
            "complies_with_14day": p.complies_with_14day,
        }

    @tool
    def list_claims(self, status: Optional[str] = None, jurisdiction_code: Optional[str] = None,
                    date_of_injury_from: Optional[str] = None, date_of_injury_to: Optional[str] = None,
                    indemnity_flag: Optional[str] = None, limit: int = 20) -> dict:
        """Return the claim queue with filters and a summary projection.

        Args:
            status: Filter by claim status.
            jurisdiction_code: Filter by jurisdiction.
            date_of_injury_from: Inclusive lower bound on date_of_injury.
            date_of_injury_to: Inclusive upper bound on date_of_injury.
            indemnity_flag: Filter by indemnity_flag 'Y' or 'N'.
            limit: Maximum rows to return.

        Returns:
            Dictionary with claims, total, limit.
        """
        claims = list(self.config.claims.values())
        if status:
            claims = [c for c in claims if c.status == status]
        if jurisdiction_code:
            claims = [c for c in claims if c.jurisdiction_code == jurisdiction_code]
        if date_of_injury_from:
            claims = [c for c in claims if c.date_of_injury >= date_of_injury_from]
        if date_of_injury_to:
            claims = [c for c in claims if c.date_of_injury <= date_of_injury_to]
        if indemnity_flag:
            claims = [c for c in claims if c.indemnity_flag == indemnity_flag]
        claims = sorted(claims, key=lambda c: c.date_of_injury, reverse=True)
        total = len(claims)
        page = [self._claim_projection(c) for c in claims[:limit]]
        return {"claims": page, "total": total, "limit": limit}

    @tool
    def update_claim(self, claim_id: str, cause_of_injury_code: Optional[str] = None,
                     nature_of_injury_code: Optional[str] = None, body_part_code: Optional[str] = None,
                     last_work_date: Optional[str] = None, disability_start_date: Optional[str] = None,
                     average_weekly_wage: Optional[float] = None,
                     attorney_retained: Optional[bool] = None) -> dict:
        """Amend injury facts or wages before adjudication.

        Args:
            claim_id: Primary key of the claim.
            cause_of_injury_code: Updated ANSI cause code.
            nature_of_injury_code: Updated nature code.
            body_part_code: Updated body part code.
            last_work_date: Updated last work date.
            disability_start_date: Updated disability start date.
            average_weekly_wage: Updated AWW; triggers benefit-rate recomputation.
            attorney_retained: Updated attorney-retained flag.

        Returns:
            Dictionary of the updated Claim.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return self._err("CLAIM_NOT_FOUND", f"Claim {claim_id} does not exist.")
        if claim.status not in ("REPORTED", "PENDING_DETERMINATION"):
            return self._err(
                "STATUS_FROZEN",
                f"Claim {claim_id} is {claim.status} and its injury facts cannot be mutated.",
            )

        # Validate codes before mutation.
        if cause_of_injury_code is not None and cause_of_injury_code not in ALLOWED_CAUSE:
            return self._err(
                "INVALID_CODE",
                f"cause_of_injury_code '{cause_of_injury_code}' is not a valid ANSI code. "
                f"Valid values: {_valid(ALLOWED_CAUSE)}.",
            )
        if nature_of_injury_code is not None and nature_of_injury_code not in ALLOWED_NATURE:
            return self._err(
                "INVALID_CODE",
                f"nature_of_injury_code '{nature_of_injury_code}' is not a valid nature code. "
                f"Valid values: {_valid(ALLOWED_NATURE)}.",
            )
        if body_part_code is not None and body_part_code not in ALLOWED_BODY:
            return self._err(
                "INVALID_CODE",
                f"body_part_code '{body_part_code}' is not a valid body-part code. "
                f"Valid values: {_valid(ALLOWED_BODY)}.",
            )

        if cause_of_injury_code is not None:
            claim.cause_of_injury_code = cause_of_injury_code
        if nature_of_injury_code is not None:
            claim.nature_of_injury_code = nature_of_injury_code
        if body_part_code is not None:
            claim.body_part_code = body_part_code
        if last_work_date is not None:
            try:
                self._parse_date(last_work_date)
            except ValueError:
                return self._err("INVALID_DATE", f"last_work_date '{last_work_date}' is not a valid date.")
        if disability_start_date is not None:
            try:
                self._parse_date(disability_start_date)
            except ValueError:
                return self._err("INVALID_DATE", f"disability_start_date '{disability_start_date}' is not a valid date.")
        if last_work_date is not None:
            claim.last_work_date = last_work_date
        if disability_start_date is not None:
            claim.disability_start_date = disability_start_date
        if attorney_retained is not None:
            claim.attorney_retained = attorney_retained
        if average_weekly_wage is not None:
            if average_weekly_wage < 0:
                return self._err("INVALID_WAGE", "average_weekly_wage must be >= 0.")
            claim.average_weekly_wage = average_weekly_wage
            self._recompute_rate(claim)
        claim.updated_at = self._timestamp()
        return self._claim_dict(claim)

    @tool
    def compute_average_weekly_wage(self, claim_id: str, wage_calculation: str = "WEEKLY",
                                    weeks: Optional[int] = None,
                                    earnings: Optional[float] = None) -> dict:
        """Compute CA LC §4453 Average Weekly Wage and the 2/3 benefit rate.

        Args:
            claim_id: Claim for which the rate is computed.
            wage_calculation: WEEKLY, DAILY, PIECEWORK, or FULL_TIME_ANNUAL.
            weeks: Number of weeks of earnings.
            earnings: Total earnings in USD.

        Returns:
            Dictionary with average_weekly_wage, weekly_benefit_rate, cap_applied, saww_cap.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return self._err("CLAIM_NOT_FOUND", f"Claim {claim_id} does not exist.")
        if wage_calculation not in ("WEEKLY", "DAILY", "PIECEWORK", "FULL_TIME_ANNUAL"):
            return self._err(
                "INVALID_WAGE_CALC",
                f"wage_calculation '{wage_calculation}' is not valid. "
                f"Valid values: {_valid(('WEEKLY', 'DAILY', 'PIECEWORK', 'FULL_TIME_ANNUAL'))}.",
            )
        if earnings is None or earnings <= 0:
            return self._err("INSUFFICIENT_WAGE_DATA", "Earnings or weeks are missing/zero; AWW cannot be computed.")

        if wage_calculation in ("WEEKLY", "DAILY"):
            if not weeks or weeks <= 0:
                return self._err("INSUFFICIENT_WAGE_DATA", "weeks must be positive for this calculation.")
            aww = earnings / weeks
        elif wage_calculation == "PIECEWORK":
            # total earnings / weeks elapsed
            if not weeks or weeks <= 0:
                return self._err("INSUFFICIENT_WAGE_DATA", "weeks must be positive for this calculation.")
            aww = earnings / weeks
        elif wage_calculation == "FULL_TIME_ANNUAL":
            aww = earnings / 52.0
        else:
            aww = earnings

        aww = round(aww, 2)
        jur = self._jurisdiction(claim.jurisdiction_code)
        cap = 2.0 * jur.saww_amount
        raw = (2.0 / 3.0) * aww
        rate = min(raw, cap)
        cap_applied = raw > cap

        claim.average_weekly_wage = aww
        claim.weekly_benefit_rate = round(rate, 2)
        claim.saww_cap = cap_applied
        claim.updated_at = self._timestamp()
        return {
            "claim_id": claim_id,
            "average_weekly_wage": aww,
            "weekly_benefit_rate": round(rate, 2),
            "cap_applied": cap_applied,
            "saww_cap": cap_applied,
        }

    @tool
    def determine_compensability(self, claim_id: str, decision: str,
                                 denial_reason: str = "", accepted_date: Optional[str] = None,
                                 controverted: bool = False) -> dict:
        """Adjudicate a claim: accept or deny.

        Args:
            claim_id: Primary key of the claim.
            decision: 'ACCEPTED' or 'DENIED'.
            denial_reason: Reason for denial, required if DENIED.
            accepted_date: ISO date of acceptance, defaults to today.
            controverted: Whether the employer controverts the claim.

        Returns:
            Dictionary of the updated Claim.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return self._err("CLAIM_NOT_FOUND", f"Claim {claim_id} does not exist.")
        if decision not in ("ACCEPTED", "DENIED"):
            return self._err("INVALID_DECISION", "decision must be 'ACCEPTED' or 'DENIED'.")

        if claim.status != "PENDING_DETERMINATION":
            # Allow REPORTED to move to PENDING_DETERMINATION then adjudicate?
            # Sketch says determines on PENDING_DETERMINATION. Accept from REPORTED too.
            if claim.status != "REPORTED":
                if claim.status == "ACCEPTED":
                    return self._err("STATUS_FROZEN", f"Claim {claim_id} is already ACCEPTED.")
                if claim.status == "DENIED":
                    return self._err("STATUS_FROZEN", f"Claim {claim_id} is already DENIED.")
                return self._err(
                    "STATUS_FROZEN",
                    f"Claim {claim_id} is {claim.status} and cannot be adjudicated.",
                )

        if decision == "DENIED":
            today = self._parse_date(self._today())
            denial_deadline = self._parse_date(claim.denial_deadline)
            if today > denial_deadline:
                return self._err(
                    "DENIAL_WINDOW_LAPSED",
                    f"The 90-day investigation window (Cal. Lab. Code §5402) closed {claim.denial_deadline}; "
                    "liability is presumed compensable.",
                    "California Labor Code §5402",
                )
            if not denial_reason:
                return self._err("DENIAL_REASON_REQUIRED", "denial_reason is required when decision is DENIED.")
            claim.status = "DENIED"
            claim.employer_controverted = True
            claim.updated_at = self._timestamp()
            self._add_event("DETERMINE_DENIED", claim_id, f"Claim {claim_id} denied: {denial_reason}.")
            return self._claim_dict(claim)

        # ACCEPTED
        if claim.indemnity_flag == "Y" and claim.weekly_benefit_rate <= 0:
            return self._err(
                "BENEFIT_RATE_REQUIRED",
                "compute_average_weekly_wage must be called to set the weekly benefit rate before acceptance.",
            )
        claim.status = "ACCEPTED"
        claim.employer_controverted = controverted
        claim.updated_at = self._timestamp()
        self._add_event("DETERMINE_ACCEPTED", claim_id, f"Claim {claim_id} accepted.")
        return self._claim_dict(claim)

    # -- payments ----------------------------------------------------------

    @tool
    def record_benefit_payment(self, claim_id: str, payment_date: str,
                               pay_period_start: str, pay_period_end: str,
                               gross_amount: float, payment_type: str,
                               net_amount: Optional[float] = None) -> dict:
        """Cut an indemnity or medical payment on an ACCEPTED claim.

        Args:
            claim_id: Primary key of the claim.
            payment_date: ISO date of payment.
            pay_period_start: ISO start of the pay period.
            pay_period_end: ISO end of the pay period.
            gross_amount: Gross payment in USD.
            payment_type: TEMP_DISABILITY, PERM_DISABILITY, MEDICAL, VOC, LITIGATION.
            net_amount: Net payment in USD; defaults to gross_amount.

        Returns:
            Dictionary of the created BenefitPayment.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return self._err("CLAIM_NOT_FOUND", f"Claim {claim_id} does not exist.")
        if claim.status == "DENIED":
            return self._err("CLAIM_DENIED", f"Claim {claim_id} is DENIED and cannot receive benefit payments.")
        if claim.status not in ("ACCEPTED", "AGREED", "SETTLED"):
            return self._err(
                "CLAIM_NOT_ACCEPTED",
                f"Claim {claim_id} is {claim.status}; benefit payments require ACCEPTED status.",
            )
        if payment_type not in ALLOWED_PAYMENT_TYPE:
            return self._err(
                "INVALID_CODE",
                f"payment_type '{payment_type}' is not valid. Valid values: {_valid(ALLOWED_PAYMENT_TYPE)}.",
            )

        try:
            pd = self._parse_date(payment_date)
            pps = self._parse_date(pay_period_start)
            ppe = self._parse_date(pay_period_end)
        except ValueError:
            return self._err("INVALID_DATE", "payment_date, pay_period_start, or pay_period_end is not a valid date.")
        if ppe < pps:
            return self._err("INVALID_DATE", "pay_period_end must not precede pay_period_start.")
        if gross_amount <= 0:
            return self._err("INVALID_AMOUNT", "gross_amount must be greater than zero.")

        reserve = self._open_reserve(claim_id)
        cls_map = {
            "TEMP_DISABILITY": "indemnity",
            "PERM_DISABILITY": "indemnity",
            "MEDICAL": "medical",
            "VOC": "voc",
            "LITIGATION": "litigation",
        }
        balance = self._class_reserve_balance(reserve, payment_type) if reserve else 0.0
        if reserve is None or balance < gross_amount:
            reserve_label = cls_map.get(payment_type, "indemnity")
            return self._err(
                "AMOUNT_EXCEEDS_RESERVE",
                f"Gross {gross_amount:.2f} exceeds the open {reserve_label} reserve of {balance:.2f} on claim {claim_id}.",
                "independent adjuster reserve rules; check set_reserve",
            )

        # DUPLICATE_PERIOD check.
        for p in self._payments_for(claim_id):
            if p.pay_period_start == pay_period_start and p.pay_period_end == pay_period_end:
                return self._err(
                    "DUPLICATE_PERIOD",
                    f"Pay period {pay_period_start} to {pay_period_end} is already covered by payment {p.payment_id}.",
                )

        # 14-day compliance.
        complies = self._compute_14day_compliance(claim, payment_date, payment_type)

        net = gross_amount if net_amount is None else net_amount
        if net < 0:
            return self._err("INVALID_AMOUNT", "net_amount must be >= 0.")
        deductions = round(gross_amount - net, 2)
        pid = self._next_payment_id()
        payment = BenefitPayment(
            payment_id=pid,
            claim_id=claim_id,
            payment_date=payment_date,
            pay_period_start=pay_period_start,
            pay_period_end=pay_period_end,
            gross_amount=gross_amount,
            deductions=deductions,
            net_amount=net,
            payment_type=payment_type,
            status="ISSUED",
            complies_with_14day=complies,
        )
        self.config.payments[pid] = payment
        self._decrement_class_reserve(reserve, payment_type, gross_amount)
        self._recompute_incurred(reserve)
        claim.updated_at = self._timestamp()
        self._add_event("BENEFIT_PAYMENT", claim_id, f"Payment {pid} of {gross_amount:.2f} ({payment_type}).")
        return payment.model_dump()

    def _compute_14day_compliance(self, claim: Claim, payment_date: str, payment_type: str) -> bool:
        if payment_type != "TEMP_DISABILITY":
            return True
        prior_tds = [p for p in self._payments_for(claim.claim_id) if p.payment_type == "TEMP_DISABILITY"]
        if not prior_tds:
            # first payment
            first_due = self._parse_date(claim.first_payment_due_date)
            return self._parse_date(payment_date) <= first_due
        last = self._parse_date(max(p.payment_date for p in prior_tds))
        return (self._parse_date(payment_date) - last).days <= 14

    @tool
    def list_benefit_payments(self, claim_id: str, payment_type: Optional[str] = None,
                              date_from: Optional[str] = None,
                              date_to: Optional[str] = None) -> dict:
        """List benefit payments for a claim.

        Args:
            claim_id: Claim to list payments for.
            payment_type: Filter by payment type.
            date_from: Inclusive lower bound on payment_date.
            date_to: Inclusive upper bound on payment_date.

        Returns:
            Dictionary with payments and total.
        """
        if claim_id not in self.config.claims:
            return self._err("CLAIM_NOT_FOUND", f"Claim {claim_id} does not exist.")
        payments = [p for p in self.config.payments.values() if p.claim_id == claim_id]
        if payment_type:
            payments = [p for p in payments if p.payment_type == payment_type]
        if date_from:
            payments = [p for p in payments if p.payment_date >= date_from]
        if date_to:
            payments = [p for p in payments if p.payment_date <= date_to]
        payments = sorted(payments, key=lambda p: p.payment_date)
        return {"payments": [p.model_dump() for p in payments], "total": len(payments)}

    # -- medical -----------------------------------------------------------

    @tool
    def record_medical_report(self, claim_id: str, provider_id: str, report_date: str,
                              report_type: str, mmi_date: Optional[str] = None,
                              impairment_rating_pct: Optional[int] = None,
                              work_status: Optional[str] = None,
                              summary: str = "") -> dict:
        """Capture a provider report that can advance the claim's disability stage.

        Args:
            claim_id: Primary key of the claim.
            provider_id: FK to a panel MedicalProvider.
            report_date: ISO date of the report.
            report_type: TREATMENT, PROGRESS, MMI, PERMANENT_RATING.
            mmi_date: ISO MMI date, if applicable.
            impairment_rating_pct: Permanent impairment percentage.
            work_status: TOTAL_DISABILITY, PARTIAL, FULL_DUTY, MODIFIED.
            summary: Free-text summary.

        Returns:
            Dictionary of the created MedicalReport.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return self._err("CLAIM_NOT_FOUND", f"Claim {claim_id} does not exist.")
        provider = self.config.providers.get(provider_id)
        if provider is None:
            return self._err("PROVIDER_NOT_FOUND", f"Provider {provider_id} does not exist.")
        if not provider.panel_member:
            return self._err("PROVIDER_NOT_IN_PANEL", f"Provider {provider_id} is not on the approved medical panel.")
        if report_type not in ALLOWED_REPORT_TYPE:
            return self._err(
                "INVALID_CODE",
                f"report_type '{report_type}' is not valid. Valid values: {_valid(ALLOWED_REPORT_TYPE)}.",
            )
        if work_status is not None and work_status not in ALLOWED_WORK_STATUS:
            return self._err(
                "INVALID_CODE",
                f"work_status '{work_status}' is not valid. Valid values: {_valid(ALLOWED_WORK_STATUS)}.",
            )

        try:
            rdate = self._parse_date(report_date)
        except ValueError:
            return self._err("INVALID_DATE", f"report_date '{report_date}' is not a valid date.")
        doi = self._parse_date(claim.date_of_injury)
        if rdate < doi:
            return self._err("MMI_BEFORE_INJURY", "report_date must not precede date_of_injury.")

        if mmi_date:
            try:
                md = self._parse_date(mmi_date)
                if md < doi:
                    return self._err("MMI_BEFORE_INJURY", f"mmi_date '{mmi_date}' must not be before date_of_injury {claim.date_of_injury}.")
            except ValueError:
                return self._err("INVALID_DATE", f"mmi_date '{mmi_date}' is not a valid date.")

        if impairment_rating_pct is not None and not 0 <= impairment_rating_pct <= 100:
            return self._err("INVALID_IMPAIRMENT", "impairment_rating_pct must be 0-100.")
        if report_type == "PERMANENT_RATING":
            if impairment_rating_pct is None:
                return self._err("IMPAIRMENT_REQUIRED", "impairment_rating_pct is required for PERMANENT_RATING reports.")

        rid = self._next_report_id()
        report = MedicalReport(
            report_id=rid,
            claim_id=claim_id,
            provider_id=provider_id,
            report_date=report_date,
            report_type=report_type,
            mmi_date=mmi_date,
            impairment_rating_pct=impairment_rating_pct,
            work_status=work_status or "",
            summary=summary,
        )
        self.config.medical_reports[rid] = report
        claim.updated_at = self._timestamp()
        if report_type in ("MMI", "PERMANENT_RATING"):
            # Marks a state-change event requiring an SROI.
            reason = "MMI" if report_type == "MMI" else "Modified Duty"
            self._add_event("MEDICAL_REPORT", claim_id, f"{report_type} report {rid}; SROI reason '{reason}' due.")
        else:
            self._add_event("MEDICAL_REPORT", claim_id, f"{report_type} report {rid} recorded.")
        return report.model_dump()

    @tool
    def list_medical_reports(self, claim_id: str, provider_id: Optional[str] = None,
                             report_type: Optional[str] = None,
                             date_from: Optional[str] = None,
                             date_to: Optional[str] = None) -> dict:
        """List medical reports for a claim.

        Args:
            claim_id: Claim to list reports for.
            provider_id: Filter by provider.
            report_type: Filter by report type.
            date_from: Inclusive lower bound on report_date.
            date_to: Inclusive upper bound on report_date.

        Returns:
            Dictionary with reports and total.
        """
        if claim_id not in self.config.claims:
            return self._err("CLAIM_NOT_FOUND", f"Claim {claim_id} does not exist.")
        reports = [r for r in self.config.medical_reports.values() if r.claim_id == claim_id]
        if provider_id:
            reports = [r for r in reports if r.provider_id == provider_id]
        if report_type:
            reports = [r for r in reports if r.report_type == report_type]
        if date_from:
            reports = [r for r in reports if r.report_date >= date_from]
        if date_to:
            reports = [r for r in reports if r.report_date <= date_to]
        reports = sorted(reports, key=lambda r: r.report_date)
        return {"reports": [r.model_dump() for r in reports], "total": len(reports)}

    @tool
    def set_reserve(self, claim_id: str, indemnity_reserve: float, medical_reserve: float,
                    voc_reserve: float = 0, litigation_reserve: float = 0,
                    set_date: Optional[str] = None) -> dict:
        """Set the case reserve for a claim and recompute incurred.

        Args:
            claim_id: Primary key of the claim.
            indemnity_reserve: Open indemnity reserve.
            medical_reserve: Open medical reserve.
            voc_reserve: Open vocational reserve.
            litigation_reserve: Open litigation reserve.
            set_date: ISO date the reserve is set; defaults to today.

        Returns:
            Dictionary of the CaseReserve.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return self._err("CLAIM_NOT_FOUND", f"Claim {claim_id} does not exist.")
        for label, val in (("indemnity_reserve", indemnity_reserve), ("medical_reserve", medical_reserve),
                           ("voc_reserve", voc_reserve), ("litigation_reserve", litigation_reserve)):
            if val < 0:
                return self._err("INVALID_RESERVE", f"{label} must be >= 0.")
        sdate = set_date or self._today()
        try:
            self._parse_date(sdate)
        except ValueError:
            return self._err("INVALID_DATE", f"set_date '{sdate}' is not a valid date.")

        paid = self._paid_to_date(claim_id)
        # paid_to_date distribution: use indemnity vs medical split heuristically.
        indemnity_paid = sum(
            p.gross_amount for p in self._payments_for(claim_id)
            if p.payment_type in ("TEMP_DISABILITY", "PERM_DISABILITY")
        )
        medical_paid = sum(
            p.gross_amount for p in self._payments_for(claim_id)
            if p.payment_type == "MEDICAL"
        )
        voc_paid = sum(p.gross_amount for p in self._payments_for(claim_id) if p.payment_type == "VOC")
        lit_paid = sum(p.gross_amount for p in self._payments_for(claim_id) if p.payment_type == "LITIGATION")

        if indemnity_paid > indemnity_reserve:
            return self._err(
                "PAID_EXCEEDS_RESERVE",
                f"Paid-to-date {indemnity_paid:.2f} exceeds the indemnity reserve set at {indemnity_reserve:.2f}.",
            )
        if medical_paid > medical_reserve:
            return self._err(
                "PAID_EXCEEDS_RESERVE",
                f"Paid-to-date {medical_paid:.2f} exceeds the medical reserve set at {medical_reserve:.2f}.",
            )
        if voc_paid > voc_reserve:
            return self._err(
                "PAID_EXCEEDS_RESERVE",
                f"Paid-to-date {voc_paid:.2f} exceeds the vocational reserve set at {voc_reserve:.2f}.",
            )
        if lit_paid > litigation_reserve:
            return self._err(
                "PAID_EXCEEDS_RESERVE",
                f"Paid-to-date {lit_paid:.2f} exceeds the litigation reserve set at {litigation_reserve:.2f}.",
            )

        reserve = self._open_reserve(claim_id)
        if reserve is None:
            rid = self._next_reserve_id()
            reserve = CaseReserve(
                reserve_id=rid,
                claim_id=claim_id,
                indemnity_reserve=indemnity_reserve,
                medical_reserve=medical_reserve,
                voc_reserve=voc_reserve,
                litigation_reserve=litigation_reserve,
                set_date=sdate,
            )
            self.config.reserves[rid] = reserve
        else:
            reserve.indemnity_reserve = indemnity_reserve
            reserve.medical_reserve = medical_reserve
            reserve.voc_reserve = voc_reserve
            reserve.litigation_reserve = litigation_reserve
            reserve.set_date = sdate
        self._recompute_incurred(reserve)
        self._add_event("SET_RESERVE", claim_id, f"Reserve {reserve.reserve_id} set.")
        return self._reserve_serialize(reserve)

    @tool
    def get_reserve_summary(self, claim_id: str) -> dict:
        """Return the reserve roll-up for a claim.

        Args:
            claim_id: Claim to summarize.

        Returns:
            Dictionary of reserves and totals.
        """
        if claim_id not in self.config.claims:
            return self._err("CLAIM_NOT_FOUND", f"Claim {claim_id} does not exist.")
        reserves = [self._reserve_serialize(r) for r in sorted(
            (r for r in self.config.reserves.values() if r.claim_id == claim_id),
            key=lambda r: r.reserve_id,
        )]
        return {"claim_id": claim_id, "reserves": reserves, "total": len(reserves)}

    # -- return to work ----------------------------------------------------

    @tool
    def offer_return_to_work(self, claim_id: str, offer_date: Optional[str] = None,
                             modified_duty: bool = False, position: str = "",
                             release_work_status: str = "") -> dict:
        """Create a ReturnToWork offer on an ACCEPTED claim.

        Args:
            claim_id: Primary key of the claim.
            offer_date: ISO date of the offer; defaults to today.
            modified_duty: Whether the position is modified duty.
            position: Position offered.
            release_work_status: Medical release work status.

        Returns:
            Dictionary of the created ReturnToWork.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return self._err("CLAIM_NOT_FOUND", f"Claim {claim_id} does not exist.")
        if claim.status != "ACCEPTED":
            return self._err("CLAIM_NOT_ACCEPTED", f"Claim {claim_id} is {claim.status}; a return-to-work offer requires ACCEPTED status.")
        if release_work_status not in ALLOWED_WORK_STATUS:
            return self._err(
                "INVALID_CODE",
                f"release_work_status '{release_work_status}' is not valid. "
                f"Valid values: {_valid(ALLOWED_WORK_STATUS)}.",
            )
        od = offer_date or self._today()
        try:
            self._parse_date(od)
        except ValueError:
            return self._err("INVALID_DATE", f"offer_date '{od}' is not a valid date.")
        rid = self._next_rtw_id()
        rtw = ReturnToWork(
            rtw_id=rid,
            claim_id=claim_id,
            offer_date=od,
            modified_duty=modified_duty,
            position=position,
            offer_accepted=False,
            status="OFFERED",
            release_work_status=release_work_status,
        )
        self.config.rtw_offers[rid] = rtw
        claim.updated_at = self._timestamp()
        self._add_event("OFFER_RTW", claim_id, f"RTW offer {rid} created.")
        return rtw.model_dump()

    @tool
    def record_rtw_status(self, rtw_id: str, offer_accepted: bool,
                          accepted_date: Optional[str] = None,
                          rejected_reason: str = "") -> dict:
        """Record acceptance or rejection of a ReturnToWork offer.

        Args:
            rtw_id: Primary key of the ReturnToWork.
            offer_accepted: Whether the offer was accepted.
            accepted_date: ISO date of acceptance; null on rejection.
            rejected_reason: Reason for rejection, if rejected.

        Returns:
            Dictionary of the updated ReturnToWork.
        """
        rtw = self.config.rtw_offers.get(rtw_id)
        if rtw is None:
            return self._err("RTW_NOT_FOUND", f"ReturnToWork {rtw_id} does not exist.")
        if rtw.status != "OFFERED":
            return self._err("RTW_FROZEN", f"ReturnToWork {rtw_id} is already {rtw.status}.")

        if offer_accepted:
            rtw.offer_accepted = True
            rtw.accepted_date = accepted_date
            rtw.status = "ACCEPTED"
            self._add_event("RTW_ACCEPTED", rtw.claim_id, f"RTW {rtw_id} accepted.")
        else:
            rtw.offer_accepted = False
            rtw.accepted_date = None
            rtw.status = "REJECTED"
            # Rejection with a known position advances the vocational reserve obligation.
            self._add_event("RTW_REJECTED", rtw.claim_id, f"RTW {rtw_id} rejected: {rejected_reason or 'no reason'}.")
        claim = self.config.claims.get(rtw.claim_id)
        if claim:
            claim.updated_at = self._timestamp()
        return rtw.model_dump()

    @tool
    def get_rtw_offer(self, rtw_id: str) -> dict:
        """Return a single ReturnToWork offer by its id.

        Args:
            rtw_id: Primary key of the ReturnToWork record.

        Returns:
            Dictionary of the ReturnToWork record.
        """
        rtw = self.config.rtw_offers.get(rtw_id)
        if rtw is None:
            return self._err("RTW_NOT_FOUND", f"ReturnToWork {rtw_id} does not exist.")
        return rtw.model_dump()

    # -- reporting ---------------------------------------------------------

    @tool
    def submit_froi(self, claim_id: str, transmission_date: Optional[str] = None) -> dict:
        """Transmit the FROI to the jurisdiction.

        Args:
            claim_id: Primary key of the claim.
            transmission_date: ISO date of transmission; defaults to today.

        Returns:
            Dictionary of the updated Claim.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return self._err("CLAIM_NOT_FOUND", f"Claim {claim_id} does not exist.")
        if claim.filing_status != "NOT_FILED":
            return self._err("ALREADY_FILED", f"Claim {claim_id} is already {claim.filing_status}.")
        tdate = transmission_date or self._today()
        try:
            td = self._parse_date(tdate)
        except ValueError:
            return self._err("INVALID_DATE", f"transmission_date '{tdate}' is not a valid date.")

        jur = self._jurisdiction(claim.jurisdiction_code)
        filedeay = self._add_days(claim.knowledge_date, jur.froi_filing_days)
        if td > self._parse_date(filedeay):
            return self._err(
                "FROI_WINDOW_LAPSED",
                f"The {jur.froi_filing_days}-day FROI window (Cal. Lab. Code §5400) closed {filedeay}; transmission is refused.",
                "California Labor Code §5400-5402",
            )

        # INCOMPLETE_CLAIMANT: complete address means home_address present.
        claimant = self.config.claimants.get(claim.claimant_id)
        if claimant is None or not claimant.home_address:
            return self._err("INCOMPLETE_CLAIMANT", f"Claimant {claim.claimant_id} has no complete address on file.")

        claim.filing_status = "FILED"
        claim.updated_at = self._timestamp()
        self._add_event("SUBMIT_FROI", claim_id, f"FROI for {claim_id} transmitted on {tdate}.")
        return {
            "claim_id": claim.claim_id,
            "status": claim.status,
            "filing_status": claim.filing_status,
            "updated_at": claim.updated_at,
        }

    @tool
    def submit_sroi(self, claim_id: str, sroi_reason_code: str,
                    report_date: Optional[str] = None) -> dict:
        """Transmit a Subsequent Report of Injury on a state change.

        Args:
            claim_id: Primary key of the claim.
            sroi_reason_code: Acceptance, Denial, Return to Work, Modified Duty, MMI, Settlement, etc.
            report_date: ISO date of the SROI; defaults to today.

        Returns:
            Dictionary of the created SROI.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return self._err("CLAIM_NOT_FOUND", f"Claim {claim_id} does not exist.")
        if sroi_reason_code not in ALLOWED_SROI_REASON:
            return self._err(
                "INVALID_CODE",
                f"sroi_reason_code '{sroi_reason_code}' is not valid. "
                f"Valid values: {_valid(ALLOWED_SROI_REASON)}.",
            )
        rdate = report_date or self._today()
        try:
            self._parse_date(rdate)
        except ValueError:
            return self._err("INVALID_DATE", f"report_date '{rdate}' is not a valid date.")

        jur = self._jurisdiction(claim.jurisdiction_code)
        due = self._add_days(rdate, jur.sroi_update_days)
        sid = self._next_sroi_id()
        tx = self._tx_ref()
        sroi = SROI(
            sroi_id=sid,
            claim_id=claim_id,
            report_date=rdate,
            sroi_reason_code=sroi_reason_code,
            status="TRANSMITTED",
            transmission_ref=tx,
            due_date=due,
        )
        self.config.srois[sid] = sroi
        claim.updated_at = self._timestamp()
        self._add_event("SUBMIT_SROI", claim_id, f"SROI {sid} ({sroi_reason_code}) transmitted.")
        return sroi.model_dump()

    @tool
    def list_sroi(self, claim_id: str, status: Optional[str] = None) -> dict:
        """List SROI transmissions for a claim.

        Args:
            claim_id: Claim to list SROIs for.
            status: Filter by status.

        Returns:
            Dictionary with srois and total.
        """
        if claim_id not in self.config.claims:
            return self._err("CLAIM_NOT_FOUND", f"Claim {claim_id} does not exist.")
        srois = [s for s in self.config.srois.values() if s.claim_id == claim_id]
        if status:
            srois = [s for s in srois if s.status == status]
        srois = sorted(srois, key=lambda s: s.report_date)
        return {"srois": [s.model_dump() for s in srois], "total": len(srois)}

    @tool
    def submit_employee_report(self, claim_id: str, report_date: str) -> dict:
        """Record the employer's Form 5020 employee-report obligation.

        Args:
            claim_id: Claim to report.
            report_date: ISO date of the Form 5020 report.

        Returns:
            Dictionary with form5020_filed and flags.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return self._err("CLAIM_NOT_FOUND", f"Claim {claim_id} does not exist.")
        try:
            self._parse_date(report_date)
        except ValueError:
            return self._err("INVALID_DATE", f"report_date '{report_date}' is not a valid date.")
        if claim.form5020_filed:
            return self._err(
                "ALREADY_FILED",
                f"Form 5020 for claim {claim_id} is already on file.",
            )
        claim.form5020_filed = True
        claim.updated_at = self._timestamp()
        self._add_event("SUBMIT_EMPLOYEE_REPORT", claim_id, f"Form 5020 reported on {report_date}.")
        return {
            "claim_id": claim_id,
            "form5020_filed": claim.form5020_filed,
            "filing_status": claim.filing_status,
            "froi_due": claim.filing_status != "FILED",
        }

    # -- settlement --------------------------------------------------------

    @tool
    def create_settlement(self, claim_id: str, gross_amount: float,
                          settlement_type: str = "C_AND_R", medical_open: bool = False,
                          compromise_pct: float = 100, lien_balance: float = 0) -> dict:
        """Draft a Compromise & Release or Stipulation on an ACCEPTED claim.

        Args:
            claim_id: Primary key of the claim.
            gross_amount: Gross settlement amount.
            settlement_type: C_AND_R, STIPULATION, TRIAL.
            medical_open: Whether medical benefits remain open.
            compromise_pct: Compromise percentage (0-100).
            lien_balance: Lien balance in USD.

        Returns:
            Dictionary of the created Settlement.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return self._err("CLAIM_NOT_FOUND", f"Claim {claim_id} does not exist.")
        if claim.status != "ACCEPTED":
            return self._err(
                "CLAIM_NOT_ACCEPTED",
                f"Claim {claim_id} is {claim.status}; a settlement requires ACCEPTED status.",
            )
        if settlement_type not in ALLOWED_SETTLEMENT_TYPE:
            return self._err(
                "INVALID_CODE",
                f"settlement_type '{settlement_type}' is not valid. "
                f"Valid values: {_valid(ALLOWED_SETTLEMENT_TYPE)}.",
            )
        if gross_amount <= 0:
            return self._err("AMOUNT_INVALID", "gross_amount must be greater than zero.")
        if not 0 <= compromise_pct <= 100:
            return self._err("AMOUNT_INVALID", "compromise_pct must be 0-100.")
        if lien_balance < 0:
            return self._err("AMOUNT_INVALID", "lien_balance must be >= 0.")

        sid = self._next_settlement_id()
        settlement = Settlement(
            settlement_id=sid,
            claim_id=claim_id,
            settlement_type=settlement_type,
            gross_amount=gross_amount,
            medical_open=medical_open,
            compromise_pct=compromise_pct,
            lien_balance=lien_balance,
            status="DRAFT",
        )
        self.config.settlements[sid] = settlement
        claim.updated_at = self._timestamp()
        self._add_event("CREATE_SETTLEMENT", claim_id, f"Settlement {sid} drafted.")
        return settlement.model_dump()

    @tool
    def submit_settlement_to_board(self, settlement_id: str,
                                   board_submission_date: Optional[str] = None) -> dict:
        """Submit a DRAFT settlement to the state board for approval.

        Args:
            settlement_id: Primary key of the settlement.
            board_submission_date: ISO date of board submission; defaults to today.

        Returns:
            Dictionary of the submitted Settlement.
        """
        settlement = self.config.settlements.get(settlement_id)
        if settlement is None:
            return self._err("SETTLEMENT_NOT_FOUND", f"Settlement {settlement_id} does not exist.")
        if settlement.status != "DRAFT":
            return self._err("NOT_DRAFT", f"Settlement {settlement_id} is {settlement.status}; only DRAFT can be submitted.")
        claim = self.config.claims.get(settlement.claim_id)
        if claim is None or claim.status != "ACCEPTED":
            return self._err(
                "CLAIM_NOT_ACCEPTED",
                f"Claim {settlement.claim_id} is not ACCEPTED; settlement submission blocked.",
            )
        sdate = board_submission_date or self._today()
        try:
            self._parse_date(sdate)
        except ValueError:
            return self._err("INVALID_DATE", f"board_submission_date '{sdate}' is not a valid date.")
        settlement.status = "SUBMITTED"
        settlement.board_submission_date = sdate
        claim.updated_at = self._timestamp()
        self._add_event("SUBMIT_SETTLEMENT", settlement.claim_id, f"Settlement {settlement_id} submitted to board.")
        return settlement.model_dump()

    @tool
    def record_board_approval(self, settlement_id: str, board_approval_date: Optional[str] = None,
                              approved: bool = True) -> dict:
        """Record the board's decision on a submitted settlement.

        Args:
            settlement_id: Primary key of the settlement.
            board_approval_date: ISO date of the board decision; defaults to today.
            approved: Whether the board approved the settlement.

        Returns:
            Dictionary of the settlement.
        """
        settlement = self.config.settlements.get(settlement_id)
        if settlement is None:
            return self._err("SETTLEMENT_NOT_FOUND", f"Settlement {settlement_id} does not exist.")
        if settlement.status != "SUBMITTED":
            return self._err(
                "SUBMISSION_REQUIRED",
                f"Settlement {settlement_id} must be SUBMITTED before board approval can be recorded.",
            )
        claim = self.config.claims.get(settlement.claim_id)
        if claim is None:
            return self._err("CLAIM_NOT_FOUND", f"Claim {settlement.claim_id} does not exist.")
        bdate = board_approval_date or self._today()
        try:
            self._parse_date(bdate)
        except ValueError:
            return self._err("INVALID_DATE", f"board_approval_date '{bdate}' is not a valid date.")
        settlement.board_approval_date = bdate
        if approved:
            settlement.status = "APPROVED"
            claim.status = "SETTLED"
            claim.updated_at = self._timestamp()
            self._add_event("BOARD_APPROVAL", settlement.claim_id, f"Settlement {settlement_id} approved; claim SETTLED.")
        else:
            settlement.status = "REJECTED"
            if claim.status == "SETTLED":
                claim.status = "ACCEPTED"
            claim.updated_at = self._timestamp()
            self._add_event("BOARD_REJECT", settlement.claim_id, f"Settlement {settlement_id} rejected; claim returned to ACCEPTED.")
        return settlement.model_dump()

    # -- experience modification -------------------------------------------

    @tool
    def compute_experience_modification(self, employer_id: str, rating_effective_date: str,
                                        primary_excess_losses: float, expected_losses: float,
                                        actual_losses: float, ballast_value: float,
                                        w_ratio: float) -> dict:
        """Compute the NCCI Experience Modification Rating for the employer.

        Args:
            employer_id: Primary key of the employer.
            rating_effective_date: ISO date the rating becomes effective.
            primary_excess_losses: Primary + excess losses in USD.
            expected_losses: Expected losses in USD (must be > 0).
            actual_losses: Actual losses in USD.
            ballast_value: NCCI ballast value.
            w_ratio: NCCI W ratio.

        Returns:
            Dictionary of the ExperienceModification.
        """
        emp = self.config.employers.get(employer_id)
        if emp is None:
            return self._err("EMPLOYER_NOT_FOUND", f"Employer {employer_id} does not exist.")
        if primary_excess_losses < 0:
            return self._err("INVALID_LOSS", "primary_excess_losses must be >= 0.")
        if actual_losses < 0:
            return self._err("INVALID_LOSS", "actual_losses must be >= 0.")
        if expected_losses <= 0:
            return self._err("EXPECTED_LOSSES_ZERO", "expected_losses must be greater than zero to compute an experience modification.")
        if ballast_value < 0:
            return self._err("INVALID_LOSS", "ballast_value must be >= 0.")
        if not 0 <= w_ratio <= 1:
            return self._err("INVALID_W_RATIO", "w_ratio must be between 0 and 1.")
        try:
            self._parse_date(rating_effective_date)
        except ValueError:
            return self._err("INVALID_DATE", f"rating_effective_date '{rating_effective_date}' is not a valid date.")

        emod = w_ratio * actual_losses / expected_losses + (1 - w_ratio)
        emod = round(emod, 2)
        eid = self._next_emod_id()
        mod = ExperienceModification(
            emod_id=eid,
            employer_id=employer_id,
            rating_effective_date=rating_effective_date,
            primary_excess_losses=primary_excess_losses,
            expected_losses=expected_losses,
            actual_losses=actual_losses,
            ballast_value=ballast_value,
            w_ratio=w_ratio,
            experience_mod=emod,
            status="EFFECTIVE",
            computed_at=self._timestamp(),
        )
        self.config.emods[eid] = mod
        emp.experience_mod = emod
        emp.mod_effective_date = rating_effective_date
        self._add_event("COMPUTE_EMOD", None, f"E-Mod {eid} = {emod} effective {rating_effective_date} for {employer_id}.")
        return mod.model_dump()

    # -- deadlines & compliance -------------------------------------------

    @tool
    def list_deadlines(self, kind: Optional[str] = None, jurisdiction_code: Optional[str] = None,
                       due_from: Optional[str] = None, due_to: Optional[str] = None,
                       status: Optional[str] = None, horizon_days: int = 90,
                       include_overdue: bool = True) -> dict:
        """Derive the dated-obligation inventory from the simulated clock.

        Args:
            kind: Filter by deadline kind.
            jurisdiction_code: Filter by jurisdiction.
            due_from: Inclusive lower bound on due_date.
            due_to: Inclusive upper bound on due_date.
            status: Filter by status: OPEN, DUE, OVERDUE.
            horizon_days: Maximum days ahead to include.
            include_overdue: Whether to include overdue deadlines.

        Returns:
            Dictionary of deadline rows.
        """
        today = self._parse_date(self._today())
        rows = []
        for claim in self.config.claims.values():
            jur = self._jurisdiction(claim.jurisdiction_code)
            base = self._parse_date(claim.knowledge_date)

            # FROI_FILING
            if claim.filing_status != "FILED":
                rows.append(self._deadline_row(
                    claim, "FROI_FILING", "CLAIM", claim.claim_id,
                    "File the First Report of Injury (Form 5020/5400) within window",
                    "Cal. Lab. Code §5400-5402 / Form 5020",
                    "knowledge_date", claim.knowledge_date,
                    self._add_days(claim.knowledge_date, jur.froi_filing_days),
                    "Penalty and presumption of compensability for failure to file",
                ))

            # FIRST_INDEMNITY_PAYMENT
            td_payments = [p for p in self._payments_for(claim.claim_id) if p.payment_type == "TEMP_DISABILITY"]
            if claim.status == "ACCEPTED" and claim.indemnity_flag == "Y":
                if not td_payments:
                    due = self._add_days(claim.knowledge_date, jur.first_payment_days)
                    rows.append(self._deadline_row(
                        claim, "FIRST_INDEMNITY_PAYMENT", "CLAIM", claim.claim_id,
                        "First indemnity payment within 14 days of knowledge",
                        "Cal. Lab. Code §4650",
                        "knowledge_date", claim.knowledge_date, due,
                        "Penalty of 10% of delayed amount per Cal. Lab. Code §5814",
                    ))

            # DENIAL_RESPONSE
            if claim.status in ("REPORTED", "PENDING_DETERMINATION", "ACCEPTED"):
                due = self._add_days(claim.knowledge_date, jur.denial_days)
                if claim.status != "ACCEPTED":
                    rows.append(self._deadline_row(
                        claim, "DENIAL_RESPONSE", "CLAIM", claim.claim_id,
                        "Issue denial within the investigation window or liability presumed compensable",
                        "Cal. Lab. Code §5402",
                        "knowledge_date", claim.knowledge_date, due,
                        "Presumption of compensability under Cal. Lab. Code §5402",
                        confirmed=claim.status == "DENIED",
                    ))

            # SROI_UPDATE for state-change events
            state_changes = self._claim_state_change_reasons(claim)
            for reason, event_date in state_changes.items():
                if not self._claim_has_state_change_sroi(claim.claim_id, reason):
                    due = self._add_days(event_date, jur.sroi_update_days)
                    rows.append(self._deadline_row(
                        claim, "SROI_UPDATE", "CLAIM", claim.claim_id,
                        f"Submit SROI for '{reason}' within {jur.sroi_update_days} days",
                        "IAIABC Release 3",
                        "event date", event_date, due,
                        "Incomplete IAIABC transmission history",
                    ))

            # BOARD_APPROVAL
            for settlement in self.config.settlements.values():
                if settlement.claim_id == claim.claim_id and settlement.status == "SUBMITTED":
                    sub = settlement.board_submission_date or claim.knowledge_date
                    due = self._add_days(sub, 60)
                    rows.append(self._deadline_row(
                        claim, "BOARD_APPROVAL", "CLAIM", claim.claim_id,
                        "Obtain board approval for submitted settlement",
                        "Board approval requirement",
                        "board_submission_date", sub, due,
                        "Settlement cannot close without board approval",
                    ))

            # RESERVE_REVIEW
            reserve = self._open_reserve(claim.claim_id)
            if reserve is not None and claim.status == "ACCEPTED":
                due = self._add_days(reserve.set_date, 90)
                rows.append(self._deadline_row(
                    claim, "RESERVE_REVIEW", "CLAIM", claim.claim_id,
                    "Review and update the case reserve within 90 days",
                    "Reserve review standard",
                    "set_date", reserve.set_date, due,
                    "Stale reserve; potential underreserving",
                ))

        # EMOD_EFFECTIVE per employer
        for emp in self.config.employers.values():
            rows.append(self._deadline_row(
                None, "EMOD_EFFECTIVE", "EMPLOYER", emp.employer_id,
                "Experience modification becomes effective",
                "NCCI experience rating",
                "mod_effective_date", emp.mod_effective_date,
                emp.mod_effective_date,
                "Rating applies to future premium computation",
            ))

        # Filter & compute status/days.
        result = []
        horizon_date = today + timedelta(days=horizon_days)
        for r in rows:
            due = self._parse_date(r["due_date"])
            days_remaining = (due - today).days
            if days_remaining < 0:
                r_status = "OVERDUE"
            elif days_remaining <= 7:
                r_status = "DUE"
            else:
                r_status = "OPEN"
            r["days_remaining"] = days_remaining
            r["status"] = r_status
            if not include_overdue and r_status == "OVERDUE":
                continue
            if due > horizon_date:
                continue
            result.append(r)

        if kind:
            result = [r for r in result if r["kind"] == kind]
        if jurisdiction_code:
            result = [r for r in result if r.get("claim") and r["claim"].jurisdiction_code == jurisdiction_code]
        if due_from:
            result = [r for r in result if r["due_date"] >= due_from]
        if due_to:
            result = [r for r in result if r["due_date"] <= due_to]
        if status:
            result = [r for r in result if r["status"] == status]

        result = sorted(result, key=lambda r: r["due_date"])
        out = []
        for i, r in enumerate(result):
            dl = {
                "deadline_id": f"DL-{i + 1}",
                "kind": r["kind"],
                "subject_type": r["subject_type"],
                "subject_id": r["subject_id"],
                "obligation": r["obligation"],
                "regulation": r["regulation"],
                "basis_field": r["basis_field"],
                "basis_date": r["basis_date"],
                "due_date": r["due_date"],
                "days_remaining": r["days_remaining"],
                "status": r["status"],
                "consequence": r["consequence"],
            }
            out.append(dl)
        return {"deadlines": out, "total": len(out)}

    def _deadline_row(self, claim, kind, subject_type, subject_id, obligation,
                      regulation, basis_field, basis_date, due_date, consequence,
                      confirmed: bool = False) -> dict:
        return {
            "kind": kind, "subject_type": subject_type, "subject_id": subject_id,
            "obligation": obligation, "regulation": regulation,
            "basis_field": basis_field, "basis_date": basis_date, "due_date": due_date,
            "consequence": consequence, "claim": claim, "confirmed": confirmed,
        }

    def _claim_state_change_reasons(self, claim: Claim) -> Dict[str, str]:
        """Return state-change reasons requiring an SROI mapped to their event date."""
        reasons = {}
        if claim.status == "ACCEPTED":
            reasons["Acceptance"] = self._decision_date(claim, "DETERMINE_ACCEPTED")
        elif claim.status == "DENIED":
            reasons["Denial"] = self._decision_date(claim, "DETERMINE_DENIED")

        for report in self.config.medical_reports.values():
            if report.claim_id == claim.claim_id and report.report_type in ("MMI", "PERMANENT_RATING"):
                reasons["MMI"] = report.report_date
        for rtw in self.config.rtw_offers.values():
            if rtw.claim_id == claim.claim_id and rtw.status in ("ACCEPTED", "REJECTED"):
                reason = "Modified Duty" if rtw.modified_duty else "Return to Work"
                reasons[reason] = rtw.offer_date
        for settlement in self.config.settlements.values():
            if settlement.claim_id == claim.claim_id and settlement.status in ("APPROVED", "REJECTED"):
                reasons["Settlement"] = settlement.board_approval_date or settlement.board_submission_date
        return reasons

    def _decision_date(self, claim: Claim, action: str) -> str:
        for ev in reversed(self.config.events):
            if ev.claim_id == claim.claim_id and ev.action == action:
                return ev.occurred_at[:10]
        return claim.updated_at[:10]

    @tool
    def check_compliance(self, claim_id: str = "", as_of_date: Optional[str] = None,
                         horizon_days: int = 90) -> dict:
        """Audit the desk for statutory violations and warnings.

        Args:
            claim_id: Audit a single claim; empty audits the whole book.
            as_of_date: Date to compute compliance against; defaults to today.
            horizon_days: Look-ahead horizon for upcoming obligations.

        Returns:
            Dictionary with findings and total.
        """
        try:
            today = self._parse_date(as_of_date) if as_of_date else self._parse_date(self._today())
        except ValueError:
            return self._err("INVALID_DATE", f"as_of_date '{as_of_date}' is not a valid date.")
        findings = []
        claims = list(self.config.claims.values())
        if claim_id:
            if claim_id not in self.config.claims:
                return self._err("CLAIM_NOT_FOUND", f"Claim {claim_id} does not exist.")
            claims = [self.config.claims[claim_id]]

        for claim in claims:
            jur = self._jurisdiction(claim.jurisdiction_code)

            # FROI filing
            if claim.filing_status == "NOT_FILED":
                due = self._parse_date(self._add_days(claim.knowledge_date, jur.froi_filing_days))
                if today > due:
                    findings.append({
                        "claim_id": claim.claim_id,
                        "finding": "FROI not filed within the reporting window",
                        "severity": "VIOLATION",
                        "regulation": "Cal. Lab. Code §5400-5402 / Form 5020",
                        "due_date": due.isoformat(),
                        "actual_date": None,
                        "consequence": "Penalty and presumption of compensability for failure to file",
                    })
                elif today >= due - timedelta(days=5):
                    findings.append({
                        "claim_id": claim.claim_id,
                        "finding": "FROI filing window approaching",
                        "severity": "WARNING",
                        "regulation": "Cal. Lab. Code §5400-5402 / Form 5020",
                        "due_date": due.isoformat(),
                        "actual_date": None,
                        "consequence": "Penalty if FROI not filed by due date",
                    })

            # First indemnity payment
            if claim.status == "ACCEPTED" and claim.indemnity_flag == "Y":
                td = [p for p in self._payments_for(claim.claim_id) if p.payment_type == "TEMP_DISABILITY"]
                if not td and today > self._parse_date(claim.first_payment_due_date):
                    findings.append({
                        "claim_id": claim.claim_id,
                        "finding": "First indemnity payment not made within 14 days of knowledge",
                        "severity": "VIOLATION",
                        "regulation": "Cal. Lab. Code §4650",
                        "due_date": claim.first_payment_due_date,
                        "actual_date": None,
                        "consequence": "Penalty of 10% of delayed amount per Cal. Lab. Code §5814",
                    })
                elif td and any(not p.complies_with_14day for p in td):
                    first_bad = next(p for p in td if not p.complies_with_14day)
                    findings.append({
                        "claim_id": claim.claim_id,
                        "finding": "Indemnity payment violated the 14-day interval rule",
                        "severity": "VIOLATION",
                        "regulation": "Cal. Lab. Code §4650",
                        "due_date": claim.first_payment_due_date,
                        "actual_date": first_bad.payment_date,
                        "consequence": "Penalty of 10% per Cal. Lab. Code §5814",
                    })

            # Late denial / presumption
            if claim.status in ("REPORTED", "PENDING_DETERMINATION"):
                denial_deadline = self._parse_date(claim.denial_deadline)
                if today > denial_deadline:
                    findings.append({
                        "claim_id": claim.claim_id,
                        "finding": "Denial not issued within the investigation window; liability presumed compensable",
                        "severity": "VIOLATION",
                        "regulation": "Cal. Lab. Code §5402",
                        "due_date": claim.denial_deadline,
                        "actual_date": None,
                        "consequence": "Presumption of compensability under Cal. Lab. Code §5402",
                    })

            # SROI for state-change events
            state_changes = self._claim_state_change_reasons(claim)
            for reason, event_date in state_changes.items():
                if not self._claim_has_state_change_sroi(claim.claim_id, reason):
                    due = self._parse_date(self._add_days(event_date, jur.sroi_update_days))
                    if today > due:
                        findings.append({
                            "claim_id": claim.claim_id,
                            "finding": f"SROI for '{reason}' not transmitted within {jur.sroi_update_days} days",
                            "severity": "VIOLATION",
                            "regulation": "IAIABC Release 3",
                            "due_date": due.isoformat(),
                            "actual_date": None,
                            "consequence": "Incomplete IAIABC transmission history",
                        })
                    elif today == due or today > due - timedelta(days=5):
                        findings.append({
                            "claim_id": claim.claim_id,
                            "finding": f"SROI for '{reason}' due soon",
                            "severity": "WARNING",
                            "regulation": "IAIABC Release 3",
                            "due_date": due.isoformat(),
                            "actual_date": None,
                            "consequence": "Incomplete IAIABC transmission history",
                        })

            # Unapproved settlement
            for settlement in self.config.settlements.values():
                if settlement.claim_id == claim.claim_id and settlement.status == "SUBMITTED":
                    sub = self._parse_date(settlement.board_submission_date or claim.knowledge_date)
                    due = sub + timedelta(days=60)
                    if today > due:
                        findings.append({
                            "claim_id": claim.claim_id,
                            "finding": "Submitted settlement not approved by the board",
                            "severity": "VIOLATION",
                            "regulation": "Board approval requirement",
                            "due_date": due.isoformat(),
                            "actual_date": None,
                            "consequence": "Settlement cannot close without board approval",
                        })

            # Reserve gaps
            reserve = self._open_reserve(claim.claim_id)
            if reserve is not None:
                indemnity_remaining = reserve.indemnity_reserve
                if indemnity_remaining > 0 and indemnity_remaining < 2 * claim.weekly_benefit_rate and claim.status == "ACCEPTED":
                    findings.append({
                        "claim_id": claim.claim_id,
                        "finding": "Indemnity reserve may be insufficient for upcoming benefit obligations",
                        "severity": "WARNING",
                        "regulation": "Reserve adequacy standard",
                        "due_date": claim.first_payment_due_date,
                        "actual_date": None,
                        "consequence": "Potential underreserving and late-payment penalty",
                    })

        findings = sorted(findings, key=lambda f: f["due_date"] or "")
        return {"findings": findings, "total": len(findings)}


TOOL_CLASS = WorkersCompClaimsDesk