"""RxGate - the utilisation and safety officer's clearance console (CareBridge).

One signed-in utilisation and safety officer at Cascade Valley Specialty Clinic
verifies prescriber and patient clearance, records consent, issues, amends and
revokes time-bounded restricted-medication prior authorisations, and places or
lifts clinical safety holds.  RxGate owns the authorisation fact only: dose and
clearance arrive as opaque references to the clinical pharmacist's saved
assessment and are never recomputed here.
"""

import math
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Closed vocabularies
# ---------------------------------------------------------------------------

ConsentScope = Literal["treatment", "hipaa_use_disclosure", "pharmacy_dispense"]
DoseBandName = Literal["standard", "reduced"]
HoldSeverity = Literal["blocking", "advisory"]
HoldReason = Literal[
    "specimen_integrity",
    "lab_value_critical",
    "renal_function_decline",
    "allergy_contraindication",
    "consent_lapse",
    "prescriber_clearance_lapse",
    "dosing_band_mismatch",
    "duplicate_therapy",
    "therapy_change",
    "other",
]
ReleaseReason = Literal[
    "evidence_superseded",
    "consent_obtained",
    "contraindication_excluded",
    "clinical_judgement",
    "placed_in_error",
]
AmendmentReason = Literal[
    "evidence_superseded",
    "dose_band_change",
    "window_change",
    "benefit_change",
    "prescriber_change",
    "correction_of_error",
]
RevocationReason = Literal[
    "clinical",
    "patient_request",
    "prescriber_request",
    "payer_retro_termination",
    "replaced_by_new_request",
    "entered_in_error",
]

HOLD_REASONS = (
    "specimen_integrity",
    "lab_value_critical",
    "renal_function_decline",
    "allergy_contraindication",
    "consent_lapse",
    "prescriber_clearance_lapse",
    "dosing_band_mismatch",
    "duplicate_therapy",
    "therapy_change",
    "other",
)
HOLD_SEVERITIES = ("blocking", "advisory")
RELEASE_REASONS = (
    "evidence_superseded",
    "consent_obtained",
    "contraindication_excluded",
    "clinical_judgement",
    "placed_in_error",
)
AMENDMENT_REASONS = (
    "evidence_superseded",
    "dose_band_change",
    "window_change",
    "benefit_change",
    "prescriber_change",
    "correction_of_error",
)
REVOCATION_REASONS = (
    "clinical",
    "patient_request",
    "prescriber_request",
    "payer_retro_termination",
    "replaced_by_new_request",
    "entered_in_error",
)
CONSENT_SCOPES = ("treatment", "hipaa_use_disclosure", "pharmacy_dispense")
DOSE_BANDS = ("standard", "reduced")

AMENDABLE_FIELDS = (
    "dose_band",
    "strength_mg",
    "frequency",
    "days_supply",
    "quantity",
    "effective_from",
    "effective_to",
    "prescriber_id",
    "assessment_ref",
    "treatment_clearance_id",
)

DOSES_PER_DAY = {"QD": 1, "OD": 1, "BID": 2, "TID": 3, "QID": 4}

READING_DATE = Annotated[str, Field(json_schema_extra={"format": "date"})]
READING_DATETIME = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------


class AllergyRecord(BaseModel):
    substance: str
    reaction: str
    severity: Literal["mild", "moderate", "severe"]
    status: Literal["active", "inactive"]
    recorded_on: str


class ProblemRecord(BaseModel):
    icd10_code: str
    display: str
    onset_date: str


class CurrentMedication(BaseModel):
    medication_id: str
    strength: str
    frequency: str
    source: str


class Coverage(BaseModel):
    plan_id: str
    member_id: str
    line_of_business: str
    tier: int


class PatientClearanceProfile(BaseModel):
    patient_id: str
    name: str
    sex: Literal["F", "M", "X"]
    date_of_birth: str
    age_years: int
    height_cm: float
    weight_kg: float
    coverage: Coverage
    attending_prescriber_id: str
    clinical_pharmacist_id: str
    allergies: List[AllergyRecord] = Field(default_factory=list)
    problems: List[ProblemRecord] = Field(default_factory=list)
    current_medications: List[CurrentMedication] = Field(default_factory=list)


class StateLicense(BaseModel):
    state: str
    number: str
    expires_on: str


class DeaRegistration(BaseModel):
    number: str
    schedules: List[str] = Field(default_factory=list)
    expires_on: str


class Privileges(BaseModel):
    medication_classes: List[str] = Field(default_factory=list)
    site: str


class PrescriberProfile(BaseModel):
    prescriber_id: str
    display_name: str
    specialty: str
    npi: str
    state_license: StateLicense
    dea: Optional[DeaRegistration] = None
    privileges: Privileges
    status: Literal["active", "inactive"]
    directory_status: Literal["active", "inactive"]
    last_verified_at: Optional[str] = None


class DoseBand(BaseModel):
    dose_band: DoseBandName
    strength_mg: float


class AbcCriteria(BaseModel):
    age_years_min: int
    weight_kg_max: float
    serum_creatinine_mg_dl_min: float


class DoseReductionRule(BaseModel):
    policy_source: str
    crcl_below_ml_min: float
    abc_criteria_min: int
    abc_criteria: AbcCriteria


class FormularyBenefitRule(BaseModel):
    medication_id: str
    generic_name: str
    brand_name: str
    drug_class: str
    strengths_mg: List[float] = Field(default_factory=list)
    frequency: str
    standard_dose: DoseBand
    reduced_dose: DoseBand
    controlled_schedule: Optional[str] = None
    contraindications: List[str] = Field(default_factory=list)
    monitoring_labs: List[str] = Field(default_factory=list)
    required_prescriber_specialties: List[str] = Field(default_factory=list)
    plan_id: str
    member_id: str
    pa_required: bool
    tier: int
    wac_monthly_usd: float
    cost_share_rate: float
    copay_cap_usd: float
    fill_limit_days: int
    dose_reduction_rule: DoseReductionRule


class CheckResult(BaseModel):
    name: str
    result: Literal["pass", "fail", "not_applicable"]
    detail: str


class SubjectRefs(BaseModel):
    patient_id: Optional[str] = None
    prescriber_id: Optional[str] = None
    medication_id: Optional[str] = None
    plan_id: Optional[str] = None
    assessment_ref: Optional[str] = None


class DeclaredInputs(BaseModel):
    crcl_ml_min: Optional[float] = None
    age_years: Optional[int] = None
    weight_kg: Optional[float] = None
    scr_mg_dl: Optional[float] = None
    potassium_meq_l: Optional[float] = None
    specimen_id: Optional[str] = None
    dose_band: Optional[str] = None
    strength_mg: Optional[float] = None
    frequency: Optional[str] = None
    days_supply: Optional[int] = None
    assessment_ref: Optional[str] = None
    npi: Optional[str] = None
    dea_number: Optional[str] = None
    licence_number: Optional[str] = None


class ClearanceVerification(BaseModel):
    clearance_id: str
    kind: Literal["prescriber", "treatment"]
    subject_refs: SubjectRefs
    performed_at: str
    valid_until: str
    checks: List[CheckResult] = Field(default_factory=list)
    outcome: Literal["passed", "failed"]
    failure_codes: List[str] = Field(default_factory=list)
    declared_inputs: DeclaredInputs = Field(default_factory=DeclaredInputs)
    cited_clearance_id: Optional[str] = None
    assessment_ref: Optional[str] = None


class ConsentPeriod(BaseModel):
    start: str
    end: Optional[str] = None


class PatientConsentRecord(BaseModel):
    consent_id: str
    patient_id: str
    scope: ConsentScope
    status: Literal["active", "inactive"]
    policy_rule: str
    period: ConsentPeriod
    granted_at: str
    recorded_at: str
    evidence_ref: str
    supersedes_consent_id: Optional[str] = None
    superseded_by_consent_id: Optional[str] = None


class Amendment(BaseModel):
    reason_code: AmendmentReason
    supersedes_version: int
    changed_fields: List[str] = Field(default_factory=list)


class Revocation(BaseModel):
    at: str
    reason_code: RevocationReason
    note: str


class PriorAuthorization(BaseModel):
    authorization_ref: str
    version: int
    status: Literal["granted", "superseded", "revoked"]
    patient_id: str
    plan_id: str
    member_id: str
    medication_id: str
    dose_band: DoseBandName
    strength_mg: float
    frequency: str
    days_supply: int
    quantity: int
    copay_cap_usd: float
    effective_from: str
    effective_to: str
    prescriber_id: str
    assessment_ref: str
    prescriber_clearance_id: Optional[str] = None
    treatment_clearance_id: str
    amendment: Optional[Amendment] = None
    revocation: Optional[Revocation] = None
    decision_at: str
    created_at: str


class HoldEvidence(BaseModel):
    ref: str
    statement: str
    value: Optional[str] = None
    unit: Optional[str] = None


class HoldRelease(BaseModel):
    at: str
    reason_code: ReleaseReason
    evidence: List[HoldEvidence] = Field(default_factory=list)
    note: str


class MedicationHold(BaseModel):
    hold_id: str
    patient_id: str
    medication_id: str
    authorization_ref: Optional[str] = None
    severity: HoldSeverity
    reason_code: HoldReason
    evidence: List[HoldEvidence] = Field(default_factory=list)
    placed_at: str
    status: Literal["placed", "released"]
    release: Optional[HoldRelease] = None


# ---------------------------------------------------------------------------
# Opening world
# ---------------------------------------------------------------------------


def _seed_patients() -> Dict[str, PatientClearanceProfile]:
    return {
        "PAT-2026-0418": PatientClearanceProfile(
            patient_id="PAT-2026-0418",
            name="Elena Vance",
            sex="F",
            date_of_birth="1958-03-14",
            age_years=68,
            height_cm=162.0,
            weight_kg=64.0,
            coverage=Coverage(
                plan_id="PLN-PAC-PPO26",
                member_id="MBR-884120",
                line_of_business="commercial PPO",
                tier=3,
            ),
            attending_prescriber_id="PRV-NEPH-104",
            clinical_pharmacist_id="PRV-PHARM-208",
            allergies=[
                AllergyRecord(
                    substance="iodinated contrast",
                    reaction="urticaria",
                    severity="moderate",
                    status="active",
                    recorded_on="2024-05-12",
                )
            ],
            problems=[
                ProblemRecord(
                    icd10_code="I48.91",
                    display="Atrial fibrillation",
                    onset_date="2023-11-02",
                ),
                ProblemRecord(
                    icd10_code="N18.32",
                    display="Chronic kidney disease, stage 3b",
                    onset_date="2022-08-15",
                ),
            ],
            current_medications=[
                CurrentMedication(
                    medication_id="MED-APIXABAN",
                    strength="5.0 mg",
                    frequency="BID",
                    source="chart",
                )
            ],
        )
    }


def _seed_prescribers() -> Dict[str, PrescriberProfile]:
    return {
        "PRV-NEPH-104": PrescriberProfile(
            prescriber_id="PRV-NEPH-104",
            display_name="Dr. Marcus Chen",
            specialty="Nephrology",
            npi="1234567893",
            state_license=StateLicense(state="OR", number="MD-123456", expires_on="2027-12-31"),
            dea=None,
            privileges=Privileges(
                medication_classes=["anticoagulants"],
                site="Cascade Valley Specialty Clinic",
            ),
            status="active",
            directory_status="active",
            last_verified_at=None,
        ),
        "PRV-PHARM-208": PrescriberProfile(
            prescriber_id="PRV-PHARM-208",
            display_name="Dr. Priya Raman",
            specialty="Clinical Pharmacy",
            npi="1245319870",
            state_license=StateLicense(state="OR", number="PH-208441", expires_on="2027-06-30"),
            dea=None,
            privileges=Privileges(
                medication_classes=["anticoagulants"],
                site="Cascade Valley Specialty Clinic",
            ),
            status="active",
            directory_status="active",
            last_verified_at=None,
        ),
    }


def _seed_formulary() -> Dict[str, FormularyBenefitRule]:
    return {
        "MED-APIXABAN": FormularyBenefitRule(
            medication_id="MED-APIXABAN",
            generic_name="apixaban",
            brand_name="Eliquis",
            drug_class="direct factor Xa inhibitor (DOAC)",
            strengths_mg=[2.5, 5.0],
            frequency="BID",
            standard_dose=DoseBand(dose_band="standard", strength_mg=5.0),
            reduced_dose=DoseBand(dose_band="reduced", strength_mg=2.5),
            controlled_schedule=None,
            contraindications=[
                "active pathological bleeding",
                "severe hypersensitivity to apixaban",
            ],
            monitoring_labs=["serum creatinine", "potassium", "hemoglobin"],
            required_prescriber_specialties=["Nephrology", "Cardiology"],
            plan_id="PLN-PAC-PPO26",
            member_id="MBR-884120",
            pa_required=True,
            tier=3,
            wac_monthly_usd=540.0,
            cost_share_rate=0.2,
            copay_cap_usd=75.0,
            fill_limit_days=30,
            dose_reduction_rule=DoseReductionRule(
                policy_source="clinic protocol",
                crcl_below_ml_min=30.0,
                abc_criteria_min=2,
                abc_criteria=AbcCriteria(
                    age_years_min=80,
                    weight_kg_max=60.0,
                    serum_creatinine_mg_dl_min=1.5,
                ),
            ),
        )
    }


def _seed_consents() -> Dict[str, PatientConsentRecord]:
    return {
        "CONSENT-2026-0001": PatientConsentRecord(
            consent_id="CONSENT-2026-0001",
            patient_id="PAT-2026-0418",
            scope="treatment",
            status="active",
            policy_rule="Cascade Valley general treatment consent",
            period=ConsentPeriod(start="2026-01-01", end=None),
            granted_at="2026-01-02T17:00:00Z",
            recorded_at="2026-01-02T17:05:00Z",
            evidence_ref="chart:consent:2026-01-02",
        ),
        "CONSENT-2026-0002": PatientConsentRecord(
            consent_id="CONSENT-2026-0002",
            patient_id="PAT-2026-0418",
            scope="hipaa_use_disclosure",
            status="active",
            policy_rule="Cascade Valley HIPAA authorization",
            period=ConsentPeriod(start="2026-01-01", end="2027-01-01"),
            granted_at="2026-01-02T17:10:00Z",
            recorded_at="2026-01-02T17:12:00Z",
            evidence_ref="chart:hipaa:2026-01-02",
        ),
    }


class RxGateState(BaseModel):
    current_time: str = "2026-07-20T16:00:00+00:00"
    timezone: str = "America/Los_Angeles"
    patients: Dict[str, PatientClearanceProfile] = Field(default_factory=_seed_patients)
    prescribers: Dict[str, PrescriberProfile] = Field(default_factory=_seed_prescribers)
    formulary: Dict[str, FormularyBenefitRule] = Field(default_factory=_seed_formulary)
    consents: Dict[str, PatientConsentRecord] = Field(default_factory=_seed_consents)
    clearances: Dict[str, ClearanceVerification] = Field(default_factory=dict)
    holds: Dict[str, MedicationHold] = Field(default_factory=dict)
    authorization_versions: List[PriorAuthorization] = Field(default_factory=list)


DATABASE_SCHEMA = [
    AllergyRecord,
    ProblemRecord,
    CurrentMedication,
    Coverage,
    PatientClearanceProfile,
    StateLicense,
    DeaRegistration,
    Privileges,
    PrescriberProfile,
    DoseBand,
    AbcCriteria,
    DoseReductionRule,
    FormularyBenefitRule,
    CheckResult,
    SubjectRefs,
    DeclaredInputs,
    ClearanceVerification,
    ConsentPeriod,
    PatientConsentRecord,
    Amendment,
    Revocation,
    PriorAuthorization,
    HoldEvidence,
    HoldRelease,
    MedicationHold,
    RxGateState,
]


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/patients", "/prescribers", "/formulary", "/consents"],
    "advance": [],
    "protected": [
        "/current_time",
        "/timezone",
        "/clearances",
        "/holds",
        "/authorization_versions",
    ],
    "collections": {
        "/patients": {"key": "patient_id"},
        "/prescribers": {"key": "prescriber_id"},
        "/formulary": {"key": "medication_id"},
        "/consents": {"key": "consent_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain links Seed/Advance could break (no host-owned rules)."""
    patients = after.get("patients") or {}
    prescribers = after.get("prescribers") or {}
    formulary = after.get("formulary") or {}
    consents = after.get("consents") or {}

    for key, row in patients.items():
        if row.get("patient_id") != key:
            raise ValueError(
                "patients[%r].patient_id must equal the collection key; got %r."
                % (key, row.get("patient_id"))
            )
        coverage = row.get("coverage") or {}
        plan_id = coverage.get("plan_id")
        member_id = coverage.get("member_id")
        for med_key, rule in formulary.items():
            if rule.get("plan_id") == plan_id and rule.get("member_id") != member_id:
                raise ValueError(
                    "patients[%r].coverage.member_id must equal formulary[%r].member_id %r; got %r."
                    % (key, med_key, rule.get("member_id"), member_id)
                )

    for key, row in prescribers.items():
        if row.get("prescriber_id") != key:
            raise ValueError(
                "prescribers[%r].prescriber_id must equal the collection key; got %r."
                % (key, row.get("prescriber_id"))
            )

    for key, rule in formulary.items():
        if rule.get("medication_id") != key:
            raise ValueError(
                "formulary[%r].medication_id must equal the collection key; got %r."
                % (key, rule.get("medication_id"))
            )
        if rule.get("strengths_mg") and rule.get("standard_dose") and rule.get("reduced_dose"):
            strengths = [float(v) for v in rule["strengths_mg"]]
            for band_key in ("standard_dose", "reduced_dose"):
                band_strength = float(rule[band_key].get("strength_mg"))
                if band_strength not in strengths:
                    raise ValueError(
                        "formulary[%r].%s.strength_mg %r must be one of strengths_mg %r."
                        % (key, band_key, band_strength, strengths)
                    )

    for key, row in consents.items():
        if row.get("consent_id") != key:
            raise ValueError(
                "consents[%r].consent_id must equal the collection key; got %r."
                % (key, row.get("consent_id"))
            )
        patient_id = row.get("patient_id")
        if patient_id not in patients:
            raise ValueError(
                "consents[%r].patient_id %r does not match a patient; use one of %r."
                % (key, patient_id, sorted(patients))
            )
        supersedes = row.get("supersedes_consent_id")
        if supersedes is not None:
            if supersedes == key:
                raise ValueError("consents[%r].supersedes_consent_id cannot reference itself." % (key,))
            prior = consents.get(supersedes)
            if prior is None:
                raise ValueError(
                    "consents[%r].supersedes_consent_id %r does not exist; use one of %r."
                    % (key, supersedes, sorted(consents))
                )
            if prior.get("patient_id") != patient_id or prior.get("scope") != row.get("scope"):
                raise ValueError(
                    "consents[%r].supersedes_consent_id %r must share patient_id and scope %r."
                    % (key, supersedes, row.get("scope"))
                )
        superseded_by = row.get("superseded_by_consent_id")
        if superseded_by is not None and superseded_by not in consents:
            raise ValueError(
                "consents[%r].superseded_by_consent_id %r does not exist; use one of %r."
                % (key, superseded_by, sorted(consents))
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class RxGate:
    """Utilisation and safety officer clearance console."""

    def __init__(self, config: dict):
        self.config = RxGateState(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _refuse(self, code: str, message: str, field: Optional[str] = None) -> dict:
        body = {"error": "refusal", "code": code, "message": message}
        if field is not None:
            body["field"] = field
        return body

    def _tz(self):
        try:
            from zoneinfo import ZoneInfo

            return ZoneInfo(self.config.timezone)
        except Exception:  # pragma: no cover - tzdata unavailable
            return timezone(timedelta(hours=-7))

    @staticmethod
    def _parse_timestamp(value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("timestamp must be a non-empty string")
        text = value.strip()
        if text.endswith("Z") or text.endswith("z"):
            text = text[:-1] + "+00:00"
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed

    @staticmethod
    def _parse_date(value):
        if not isinstance(value, str):
            raise ValueError("date must be a string")
        text = value.strip()
        parsed = datetime.strptime(text, "%Y-%m-%d").date()
        if parsed.isoformat() != text:
            raise ValueError("date must be YYYY-MM-DD")
        return parsed

    @staticmethod
    def _iso_utc(moment: datetime) -> str:
        return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _safe_dt(self, value):
        try:
            return self._parse_timestamp(value)
        except Exception:
            return None

    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        parsed = self._safe_dt(self.config.current_time)
        if parsed is None:
            return datetime(2026, 7, 20, 16, 0, tzinfo=timezone.utc)
        return parsed

    def _local_now(self) -> datetime:
        return self._now_dt().astimezone(self._tz())

    def _local_today(self) -> date:
        return self._local_now().date()

    def _end_of_encounter_day(self) -> str:
        tz = self._tz()
        tomorrow = self._local_today() + timedelta(days=1)
        return self._iso_utc(datetime.combine(tomorrow, time(0, 0), tzinfo=tz))

    def _local_date_of(self, timestamp: str):
        parsed = self._safe_dt(timestamp)
        if parsed is None:
            return None
        return parsed.astimezone(self._tz()).date()

    @staticmethod
    def _next_id(existing, prefix: str, width: int = 4) -> str:
        pattern = re.compile(r"^" + re.escape(prefix) + r"(\d+)$")
        best = 0
        for key in existing:
            match = pattern.match(key)
            if match:
                best = max(best, int(match.group(1)))
        best += 1
        candidate = "%s%0*d" % (prefix, width, best)
        while candidate in existing:
            best += 1
            candidate = "%s%0*d" % (prefix, width, best)
        return candidate

    def _date_prefix(self, stem: str) -> str:
        today = self._local_today()
        return "%s-%04d-%02d%02d-" % (stem, today.year, today.month, today.day)

    def _next_clearance_id(self) -> str:
        return self._next_id(set(self.config.clearances.keys()), self._date_prefix("CLR"))

    def _next_hold_id(self) -> str:
        return self._next_id(set(self.config.holds.keys()), self._date_prefix("HOLD"))

    def _next_consent_id(self) -> str:
        prefix = "CONSENT-%04d-" % (self._local_today().year,)
        return self._next_id(set(self.config.consents.keys()), prefix)

    def _next_authorization_ref(self) -> str:
        existing = {row.authorization_ref for row in self.config.authorization_versions}
        return self._next_id(existing, self._date_prefix("PA"))

    @staticmethod
    def _num_eq(left, right) -> bool:
        if left is None or right is None:
            return False
        try:
            return Decimal(str(left)) == Decimal(str(right))
        except Exception:
            return False

    def _check_str(self, value, field: str):
        if not isinstance(value, str):
            return None, self._refuse("invalid_argument", "%s must be a string." % field, field)
        if not value.strip():
            return None, self._refuse("invalid_argument", "%s must be a non-empty string." % field, field)
        return value, None

    def _check_number(self, value, field: str, integer: bool = False):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            kind = "an integer" if integer else "a number"
            return None, self._refuse("invalid_argument", "%s must be %s." % (field, kind), field)
        if integer and not isinstance(value, int):
            return None, self._refuse("invalid_argument", "%s must be an integer." % field, field)
        if isinstance(value, float) and not math.isfinite(value):
            return None, self._refuse("invalid_argument", "%s must be a finite number." % field, field)
        return value, None

    def _normalize_evidence(self, evidence, field: str = "evidence"):
        if evidence is None:
            return [], None
        if not isinstance(evidence, list):
            return None, self._refuse("invalid_argument", "%s must be a list of objects." % field, field)
        items = []
        for index, raw in enumerate(evidence):
            if not isinstance(raw, dict):
                return None, self._refuse(
                    "invalid_argument", "%s[%d] must be an object." % (field, index), field
                )
            ref = raw.get("ref")
            statement = raw.get("statement")
            if not isinstance(ref, str) or not isinstance(statement, str):
                return None, self._refuse(
                    "invalid_argument",
                    "%s[%d] requires string ref and statement." % (field, index),
                    field,
                )
            value = raw.get("value")
            if value is not None:
                if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                    return None, self._refuse(
                        "invalid_argument",
                        "%s[%d].value must be a string or number." % (field, index),
                        field,
                    )
                if not isinstance(value, str):
                    value = str(value)
            unit = raw.get("unit")
            if unit is not None and not isinstance(unit, str):
                return None, self._refuse(
                    "invalid_argument",
                    "%s[%d].unit must be a string or null." % (field, index),
                    field,
                )
            items.append(
                HoldEvidence(ref=ref, statement=statement, value=value, unit=unit)
            )
        return items, None

    # ---- serializers -------------------------------------------------

    def _effective_now(self, record: PriorAuthorization, today=None) -> bool:
        if record.status != "granted":
            return False
        today = today or self._local_today()
        try:
            start = self._parse_date(record.effective_from)
            end = self._parse_date(record.effective_to)
        except Exception:
            return False
        return start <= today <= end

    def _effective_status(self, record: PriorAuthorization, today=None) -> str:
        today = today or self._local_today()
        if record.status == "granted":
            try:
                end = self._parse_date(record.effective_to)
            except Exception:
                end = None
            if end is not None and today > end:
                return "expired"
        return record.status

    def _serialize_authorization(self, record: PriorAuthorization, today=None) -> dict:
        today = today or self._local_today()
        data = record.model_dump()
        data["status"] = self._effective_status(record, today)
        data["is_effective_now"] = self._effective_now(record, today)
        return data

    def _versions_of(self, authorization_ref: str) -> List[PriorAuthorization]:
        rows = [
            row
            for row in self.config.authorization_versions
            if row.authorization_ref == authorization_ref
        ]
        rows.sort(key=lambda row: row.version)
        return rows

    def _current_version(self, authorization_ref: str) -> Optional[PriorAuthorization]:
        rows = self._versions_of(authorization_ref)
        return rows[-1] if rows else None

    def _current_versions(self) -> List[PriorAuthorization]:
        seen = []
        for row in self.config.authorization_versions:
            if row.authorization_ref not in seen:
                seen.append(row.authorization_ref)
        current = []
        for ref in seen:
            row = self._current_version(ref)
            if row is not None:
                current.append(row)
        return current

    def _active_holds(self, patient_id: str, medication_id: str) -> List[dict]:
        rows = [
            hold
            for hold in self.config.holds.values()
            if hold.status == "placed"
            and hold.patient_id == patient_id
            and hold.medication_id == medication_id
        ]
        rows.sort(key=lambda hold: (hold.placed_at, hold.hold_id))
        return [hold.model_dump() for hold in rows]

    def _period_covers(self, period: ConsentPeriod, day: date) -> bool:
        try:
            start = self._parse_date(period.start)
        except Exception:
            return False
        if day < start:
            return False
        if period.end is None:
            return True
        try:
            end = self._parse_date(period.end)
        except Exception:
            return False
        return day <= end

    def _active_consent(self, patient_id: str, scope: str, day: Optional[date] = None):
        day = day or self._local_today()
        rows = [
            record
            for record in self.config.consents.values()
            if record.patient_id == patient_id
            and record.scope == scope
            and record.status == "active"
            and self._period_covers(record.period, day)
        ]
        rows.sort(key=lambda record: record.consent_id)
        return rows[0] if rows else None

    def _copay_cap(self, rule: FormularyBenefitRule) -> float:
        wac = Decimal(str(rule.wac_monthly_usd))
        rate = Decimal(str(rule.cost_share_rate))
        cap = Decimal(str(rule.copay_cap_usd))
        raw = (wac * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return float(min(raw, cap))

    @staticmethod
    def _required_privilege_class(rule: FormularyBenefitRule) -> str:
        lowered = rule.drug_class.lower()
        if "anticoagulant" in lowered or "factor xa" in lowered:
            return "anticoagulants"
        return rule.drug_class

    @staticmethod
    def _npi_valid(npi) -> bool:
        if not isinstance(npi, str) or len(npi) != 10 or not npi.isdigit():
            return False
        digits = [int(char) for char in "80840" + npi]
        total = 0
        for index, digit in enumerate(reversed(digits)):
            if index % 2 == 1:
                digit *= 2
                if digit > 9:
                    digit -= 9
            total += digit
        return total % 10 == 0

    @staticmethod
    def _dea_valid(dea) -> bool:
        if not isinstance(dea, str) or len(dea) != 9:
            return False
        letters, digits = dea[:2], dea[2:]
        if not (letters.isalpha() and letters.isupper()):
            return False
        if not digits.isdigit():
            return False
        nums = [int(char) for char in digits]
        if letters[0] == "M":
            total = sum(nums[:6])
        else:
            total = nums[0] + nums[2] + nums[4] + 2 * (nums[1] + nums[3] + nums[5])
        return total % 10 == nums[6]

    # ------------------------------------------------------------------
    # Discovery / reads
    # ------------------------------------------------------------------

    @tool
    def get_patient_clearance_profile(self, patient_id: str) -> dict:
        """Read RxGate's screening mirror for one patient.

        Returns the chart facts RxGate screens against (demographics, coverage,
        allergies, problems, current medications) plus every consent record for
        the patient newest first and a derived screening summary. This tool is
        read-only and never edits clinical facts.

        Args:
            patient_id: Patient identifier; PAT-2026-0418 for the opening case.

        Returns:
            The profile object with `consent_records` and `screen_summary`
            (`active_treatment_consent`, `active_hipaa_consent`,
            `active_allergy_count`, `apixaban_allergy`, `active_problem_count`).
            Unknown patient refuses `patient_not_found`.
        """
        patient_id, error = self._check_str(patient_id, "patient_id")
        if error:
            return error
        patient = self.config.patients.get(patient_id)
        if patient is None:
            return self._refuse(
                "patient_not_found",
                "No patient clearance profile matches %r; known patients are %r."
                % (patient_id, sorted(self.config.patients)),
                "patient_id",
            )

        today = self._local_today()
        records = [
            record for record in self.config.consents.values() if record.patient_id == patient_id
        ]
        records.sort(key=lambda record: (self._safe_dt(record.recorded_at) or datetime.min.replace(tzinfo=timezone.utc), record.consent_id), reverse=True)

        active_allergies = [item for item in patient.allergies if item.status == "active"]
        apixaban_allergy = any(
            "apixaban" in item.substance.lower() or "eliquis" in item.substance.lower()
            for item in active_allergies
        )

        data = patient.model_dump()
        data["consent_records"] = [record.model_dump() for record in records]
        data["screen_summary"] = {
            "active_treatment_consent": self._active_consent(patient_id, "treatment", today) is not None,
            "active_hipaa_consent": self._active_consent(patient_id, "hipaa_use_disclosure", today) is not None,
            "active_allergy_count": len(active_allergies),
            "apixaban_allergy": apixaban_allergy,
            "active_problem_count": len(patient.problems),
        }
        return data

    @tool
    def lookup_formulary_coverage(self, medication_id: str, plan_id: str) -> dict:
        """Read the medication monograph and plan benefit rule for one plan.

        Returns the PA-required flag, allowed strengths and dose bands, the
        clinic-protocol dose-reduction rule, required prescriber specialties,
        contraindications, monitoring labs, tier, monthly WAC, cost-share rate,
        per-fill copay cap, fill limit and the derived copay cap in USD.

        Args:
            medication_id: Medication identifier; MED-APIXABAN for this case.
            plan_id: Payer plan identifier; PLN-PAC-PPO26 for this case.

        Returns:
            The benefit rule object including `dose_reduction_rule`
            (`policy_source: clinic protocol`). Unknown medication or plan
            refuses `formulary_not_found`.
        """
        medication_id, error = self._check_str(medication_id, "medication_id")
        if error:
            return error
        plan_id, error = self._check_str(plan_id, "plan_id")
        if error:
            return error
        rule = self.config.formulary.get(medication_id)
        if rule is None or rule.plan_id != plan_id:
            return self._refuse(
                "formulary_not_found",
                "No formulary benefit rule covers %r under plan %r; RxGate holds rules for %r."
                % (medication_id, plan_id, sorted(self.config.formulary)),
                "medication_id",
            )
        return rule.model_dump()

    @tool
    def list_prior_authorizations(
        self,
        patient_id: Optional[str] = None,
        medication_id: Optional[str] = None,
        plan_id: Optional[str] = None,
        status: Optional[Literal["granted", "superseded", "revoked", "expired"]] = None,
        effective_on: Optional[READING_DATE] = None,
    ) -> dict:
        """List the current version of every prior authorisation, newest first.

        Each row carries the stable `authorization_ref`, current `version`,
        effective `status` (`granted`, `superseded`, `revoked`, or `expired`
        when today is past `effective_to`), `is_effective_now`, the authorised
        dose band, strength, days supply, quantity, derived copay cap, effective
        window, cited `assessment_ref`, and the count of placed holds.

        Args:
            patient_id: Optional exact patient filter.
            medication_id: Optional exact medication filter.
            plan_id: Optional exact plan filter.
            status: Optional effective-status filter.
            effective_on: Optional local date (`YYYY-MM-DD`) the window must
                include.

        Returns:
            `{"authorizations": [...], "count": n}` with one row per current
            version; empty list when nothing matches. Malformed dates refuse
            `invalid_argument`.
        """
        for field, value in (
            ("patient_id", patient_id),
            ("medication_id", medication_id),
            ("plan_id", plan_id),
        ):
            if value is not None:
                _, error = self._check_str(value, field)
                if error:
                    return error
        if status is not None and status not in ("granted", "superseded", "revoked", "expired"):
            return self._refuse(
                "invalid_argument",
                "status must be one of ['granted', 'superseded', 'revoked', 'expired'].",
                "status",
            )
        day = None
        if effective_on is not None:
            try:
                day = self._parse_date(effective_on)
            except Exception:
                return self._refuse(
                    "invalid_argument",
                    "effective_on must be a calendar date written YYYY-MM-DD.",
                    "effective_on",
                )

        today = self._local_today()
        rows = []
        for record in self._current_versions():
            if patient_id is not None and record.patient_id != patient_id:
                continue
            if medication_id is not None and record.medication_id != medication_id:
                continue
            if plan_id is not None and record.plan_id != plan_id:
                continue
            effective_status = self._effective_status(record, today)
            if status is not None and effective_status != status:
                continue
            if day is not None:
                try:
                    start = self._parse_date(record.effective_from)
                    end = self._parse_date(record.effective_to)
                except Exception:
                    continue
                if not (start <= day <= end):
                    continue
            serialized = self._serialize_authorization(record, today)
            rows.append(
                {
                    "authorization_ref": serialized["authorization_ref"],
                    "version": serialized["version"],
                    "status": serialized["status"],
                    "is_effective_now": serialized["is_effective_now"],
                    "patient_id": serialized["patient_id"],
                    "medication_id": serialized["medication_id"],
                    "plan_id": serialized["plan_id"],
                    "dose_band": serialized["dose_band"],
                    "strength_mg": serialized["strength_mg"],
                    "frequency": serialized["frequency"],
                    "days_supply": serialized["days_supply"],
                    "quantity": serialized["quantity"],
                    "copay_cap_usd": serialized["copay_cap_usd"],
                    "effective_from": serialized["effective_from"],
                    "effective_to": serialized["effective_to"],
                    "assessment_ref": serialized["assessment_ref"],
                    "active_hold_count": len(
                        self._active_holds(serialized["patient_id"], serialized["medication_id"])
                    ),
                }
            )
        rows.sort(
            key=lambda row: (
                self._safe_dt(next(
                    (record.created_at for record in self._current_versions()
                     if record.authorization_ref == row["authorization_ref"]),
                    None,
                ))
                or datetime.min.replace(tzinfo=timezone.utc),
                row["authorization_ref"],
            ),
            reverse=True,
        )
        return {"authorizations": rows, "count": len(rows)}

    @tool
    def get_prior_authorization(
        self, authorization_ref: str, include_history: bool = False
    ) -> dict:
        """Read one prior authorisation by its stable reference.

        Without `include_history` the current version is returned with the
        placed safety holds for that patient and medication. With
        `include_history` every immutable version is returned newest first so a
        correction path can prove the earlier version stayed readable.

        Args:
            authorization_ref: Stable reference such as `PA-2026-0720-0001`.
            include_history: When true also return all versions; default false.

        Returns:
            `{"authorization": {...}, "active_holds": [...], "versions": [...]}`
            where `versions` is present only when history is requested. Unknown
            reference refuses `authorization_not_found`.
        """
        authorization_ref, error = self._check_str(authorization_ref, "authorization_ref")
        if error:
            return error
        if not isinstance(include_history, bool):
            return self._refuse("invalid_argument", "include_history must be a boolean.", "include_history")
        versions = self._versions_of(authorization_ref)
        if not versions:
            return self._refuse(
                "authorization_not_found",
                "No prior authorization matches %r." % (authorization_ref,),
                "authorization_ref",
            )
        current = versions[-1]
        today = self._local_today()
        response = {
            "authorization": self._serialize_authorization(current, today),
            "active_holds": self._active_holds(current.patient_id, current.medication_id),
        }
        if include_history:
            response["versions"] = [
                self._serialize_authorization(row, today) for row in reversed(versions)
            ]
        return response

    @tool
    def list_medication_holds(
        self,
        patient_id: Optional[str] = None,
        medication_id: Optional[str] = None,
        status: Optional[Literal["placed", "released"]] = None,
    ) -> dict:
        """List medication safety holds, newest first.

        Args:
            patient_id: Optional exact patient filter.
            medication_id: Optional exact medication filter.
            status: Optional `placed` or `released` filter.

        Returns:
            `{"holds": [...], "count": n}` with hold id, patient, medication,
            related `authorization_ref`, severity, reason code, status and
            placement time; empty list when nothing matches.
        """
        for field, value in (("patient_id", patient_id), ("medication_id", medication_id)):
            if value is not None:
                _, error = self._check_str(value, field)
                if error:
                    return error
        if status is not None and status not in ("placed", "released"):
            return self._refuse("invalid_argument", "status must be 'placed' or 'released'.", "status")

        rows = []
        for hold in self.config.holds.values():
            if patient_id is not None and hold.patient_id != patient_id:
                continue
            if medication_id is not None and hold.medication_id != medication_id:
                continue
            if status is not None and hold.status != status:
                continue
            rows.append(
                {
                    "hold_id": hold.hold_id,
                    "patient_id": hold.patient_id,
                    "medication_id": hold.medication_id,
                    "authorization_ref": hold.authorization_ref,
                    "severity": hold.severity,
                    "reason_code": hold.reason_code,
                    "status": hold.status,
                    "placed_at": hold.placed_at,
                }
            )
        rows.sort(
            key=lambda row: (
                self._safe_dt(row["placed_at"]) or datetime.min.replace(tzinfo=timezone.utc),
                row["hold_id"],
            ),
            reverse=True,
        )
        return {"holds": rows, "count": len(rows)}

    @tool
    def get_medication_hold(self, hold_id: str) -> dict:
        """Read one medication hold with its full evidence and release record.

        Args:
            hold_id: Stable hold identifier such as `HOLD-2026-0720-0001`.

        Returns:
            The hold object including `evidence`, `placed_at`, `status` and
            `release` (or null). Unknown id refuses `hold_not_found`.
        """
        hold_id, error = self._check_str(hold_id, "hold_id")
        if error:
            return error
        hold = self.config.holds.get(hold_id)
        if hold is None:
            return self._refuse(
                "hold_not_found",
                "No medication hold matches %r; known holds are %r."
                % (hold_id, sorted(self.config.holds)),
                "hold_id",
            )
        return hold.model_dump()

    @tool
    def get_clearance_verification(self, clearance_id: str) -> dict:
        """Read one immutable clearance verification.

        Returns every check with its `pass`/`fail`/`not_applicable` result, the
        declared clinical inputs, the overall outcome, failure codes, the
        prescriber clearance it cited, the pinned `assessment_ref` and its
        `valid_until` timestamp.

        Args:
            clearance_id: Verification identifier such as `CLR-2026-0720-0002`.

        Returns:
            The clearance verification object. Unknown id refuses
            `clearance_not_found`.
        """
        clearance_id, error = self._check_str(clearance_id, "clearance_id")
        if error:
            return error
        record = self.config.clearances.get(clearance_id)
        if record is None:
            return self._refuse(
                "clearance_not_found",
                "No clearance verification matches %r." % (clearance_id,),
                "clearance_id",
            )
        return record.model_dump()

    # ------------------------------------------------------------------
    # Clearance writes
    # ------------------------------------------------------------------

    @tool
    def verify_prescriber_clearance(
        self,
        prescriber_id: str,
        medication_id: str,
        plan_id: str,
        npi: Optional[str] = None,
        dea_number: Optional[str] = None,
        licence_number: Optional[str] = None,
    ) -> dict:
        """Record a prescriber-clearance verification for a medication and plan.

        Checks NPI format, NPPES-style directory status, state licence validity
        at the current instant, controlled-substance authority (not applicable
        when the monograph schedule is null), required specialty, and clinic
        privilege for the medication class. The record is immutable evidence;
        a treatment clearance needs a passed, unexpired prescriber clearance
        first.

        Args:
            prescriber_id: Prescriber identifier; PRV-NEPH-104 for this case.
            medication_id: Medication identifier; MED-APIXABAN.
            plan_id: Payer plan identifier; PLN-PAC-PPO26.
            npi: Optional 10-digit NPI; format-checked and matched when given.
            dea_number: Optional DEA number; format-checked when given.
            licence_number: Optional state licence number; matched when given.

        Returns:
            The verification object (`clearance_id`, `checks`, `outcome`,
            `failure_codes`, `valid_until`) plus a `prescriber` summary. Business
            failures are recorded with `outcome: failed`; malformed or mismatched
            identifiers refuse `invalid_identifier_format`/`identifier_mismatch`.
        """
        for field, value in (
            ("prescriber_id", prescriber_id),
            ("medication_id", medication_id),
            ("plan_id", plan_id),
        ):
            _, error = self._check_str(value, field)
            if error:
                return error
        for field, value in (
            ("npi", npi),
            ("dea_number", dea_number),
            ("licence_number", licence_number),
        ):
            if value is not None:
                _, error = self._check_str(value, field)
                if error:
                    return error

        prescriber = self.config.prescribers.get(prescriber_id)
        if prescriber is None:
            return self._refuse(
                "prescriber_not_found",
                "No prescriber profile matches %r; known prescribers are %r."
                % (prescriber_id, sorted(self.config.prescribers)),
                "prescriber_id",
            )
        rule = self.config.formulary.get(medication_id)
        if rule is None or rule.plan_id != plan_id:
            return self._refuse(
                "formulary_not_found",
                "No formulary benefit rule covers %r under plan %r." % (medication_id, plan_id),
                "medication_id",
            )

        if npi is not None:
            if not self._npi_valid(npi):
                return self._refuse(
                    "invalid_identifier_format",
                    "npi %r is not a 10-digit NPI with a valid CMS check digit." % (npi,),
                    "npi",
                )
            if npi != prescriber.npi:
                return self._refuse(
                    "identifier_mismatch",
                    "npi %r does not match the NPI on file for %r."
                    % (npi, prescriber.prescriber_id),
                    "npi",
                )
        if licence_number is not None:
            if licence_number != prescriber.state_license.number:
                return self._refuse(
                    "identifier_mismatch",
                    "licence_number %r does not match the licence on file for %r."
                    % (licence_number, prescriber.prescriber_id),
                    "licence_number",
                )
        if dea_number is not None:
            if not self._dea_valid(dea_number):
                return self._refuse(
                    "invalid_identifier_format",
                    "dea_number %r is not two letters plus seven digits with a valid check digit."
                    % (dea_number,),
                    "dea_number",
                )
            if prescriber.dea is not None and dea_number != prescriber.dea.number:
                return self._refuse(
                    "identifier_mismatch",
                    "dea_number %r does not match the DEA registration on file for %r."
                    % (dea_number, prescriber.prescriber_id),
                    "dea_number",
                )

        checks: List[CheckResult] = []
        failures: List[str] = []

        checks.append(
            CheckResult(
                name="npi_format",
                result="pass" if self._npi_valid(prescriber.npi) else "fail",
                detail=prescriber.npi,
            )
        )
        if checks[-1].result == "fail":
            failures.append("invalid_identifier_format")

        directory_ok = prescriber.directory_status == "active"
        checks.append(
            CheckResult(
                name="nppes_directory_status",
                result="pass" if directory_ok else "fail",
                detail=prescriber.directory_status,
            )
        )
        if not directory_ok:
            failures.append("prescriber_inactive")

        licence_ok = False
        try:
            licence_ok = self._parse_date(prescriber.state_license.expires_on) >= self._local_today()
        except Exception:
            licence_ok = False
        checks.append(
            CheckResult(
                name="state_license",
                result="pass" if licence_ok else "fail",
                detail="%s-%s expires %s"
                % (
                    prescriber.state_license.state,
                    prescriber.state_license.number,
                    prescriber.state_license.expires_on,
                ),
            )
        )
        if not licence_ok:
            failures.append("licence_expired")

        if rule.controlled_schedule is None:
            checks.append(
                CheckResult(
                    name="dea_authority",
                    result="not_applicable",
                    detail="%s is not a controlled substance" % (rule.medication_id,),
                )
            )
        else:
            dea_ok = False
            detail = "no DEA registration on file"
            if prescriber.dea is not None:
                in_schedule = rule.controlled_schedule in prescriber.dea.schedules
                unexpired = False
                try:
                    unexpired = self._parse_date(prescriber.dea.expires_on) >= self._local_today()
                except Exception:
                    unexpired = False
                dea_ok = in_schedule and unexpired and self._dea_valid(prescriber.dea.number)
                detail = "%s schedules %s expires %s" % (
                    prescriber.dea.number,
                    prescriber.dea.schedules,
                    prescriber.dea.expires_on,
                )
            checks.append(
                CheckResult(
                    name="dea_authority",
                    result="pass" if dea_ok else "fail",
                    detail=detail,
                )
            )
            if not dea_ok:
                failures.append("dea_authority_missing")

        specialty_ok = prescriber.specialty in rule.required_prescriber_specialties
        checks.append(
            CheckResult(
                name="specialty",
                result="pass" if specialty_ok else "fail",
                detail=prescriber.specialty,
            )
        )
        if not specialty_ok:
            failures.append("specialty_mismatch")

        required_class = self._required_privilege_class(rule)
        privilege_ok = any(
            granted.strip().lower() == required_class.strip().lower()
            for granted in prescriber.privileges.medication_classes
        )
        checks.append(
            CheckResult(
                name="privileges",
                result="pass" if privilege_ok else "fail",
                detail="%s at %s"
                % (", ".join(prescriber.privileges.medication_classes) or "none",
                   prescriber.privileges.site),
            )
        )
        if not privilege_ok:
            failures.append("not_privileged")

        if prescriber.status != "active":
            failures.append("prescriber_inactive")

        outcome = "passed" if not failures else "failed"
        clearance_id = self._next_clearance_id()
        record = ClearanceVerification(
            clearance_id=clearance_id,
            kind="prescriber",
            subject_refs=SubjectRefs(
                prescriber_id=prescriber.prescriber_id,
                medication_id=rule.medication_id,
                plan_id=rule.plan_id,
            ),
            performed_at=self._now(),
            valid_until=self._end_of_encounter_day(),
            checks=checks,
            outcome=outcome,
            failure_codes=failures,
            declared_inputs=DeclaredInputs(
                npi=npi if npi is not None else prescriber.npi,
                dea_number=dea_number,
                licence_number=licence_number if licence_number is not None else prescriber.state_license.number,
            ),
            cited_clearance_id=None,
            assessment_ref=None,
        )
        updated_prescriber = prescriber.model_copy(update={"last_verified_at": self._now()})

        self.config.clearances[clearance_id] = record
        self.config.prescribers[prescriber.prescriber_id] = updated_prescriber

        response = record.model_dump()
        response["prescriber"] = {
            "prescriber_id": updated_prescriber.prescriber_id,
            "display_name": updated_prescriber.display_name,
            "specialty": updated_prescriber.specialty,
            "status": updated_prescriber.status,
            "directory_status": updated_prescriber.directory_status,
        }
        return response

    @tool
    def check_treatment_clearance(
        self,
        patient_id: str,
        medication_id: str,
        plan_id: str,
        prescriber_id: str,
        assessment_ref: str,
        crcl_ml_min: float,
        age_years: int,
        weight_kg: float,
        scr_mg_dl: float,
        potassium_meq_l: float,
        specimen_id: str,
        dose_band: Literal["standard", "reduced"],
        strength_mg: float,
        frequency: str,
        days_supply: int,
    ) -> dict:
        """Record a treatment-clearance verification for a declared assessment.

        Screens the passed, unexpired prescriber clearance for the same
        prescriber, medication and plan; active treatment consent; apixaban
        allergy and monograph contraindications; plan and member consistency;
        and the clinic dose-band edit applied to the declared Cockcroft-Gault
        CrCl and ABC values (never recomputed here). Every declared value is
        stored on the record so a later grant can prove which assessment it
        cited.

        Args:
            patient_id: Patient identifier; PAT-2026-0418.
            medication_id: Medication identifier; MED-APIXABAN.
            plan_id: Payer plan identifier; PLN-PAC-PPO26.
            prescriber_id: Prescriber of record; PRV-NEPH-104.
            assessment_ref: Opaque pharmacist assessment version reference.
            crcl_ml_min: Declared Cockcroft-Gault CrCl in mL/min.
            age_years: Declared age of record for the ABC criteria.
            weight_kg: Declared actual body weight in kilograms.
            scr_mg_dl: Declared serum creatinine in mg/dL.
            potassium_meq_l: Declared potassium in mEq/L from the pinned specimen.
            specimen_id: Opaque specimen identifier pinned by the assessment.
            dose_band: Declared band, `standard` or `reduced`.
            strength_mg: Declared strength in milligrams.
            frequency: Declared frequency; BID under this monograph.
            days_supply: Declared days supply per fill.

        Returns:
            The immutable verification object with `clearance_id`, `checks`,
            `outcome`, `failure_codes` and `valid_until`. Business failures
            (`missing_predecessor`, `consent_missing`, `contraindication_present`,
            `member_plan_mismatch`, `dose_band_mismatch`) are recorded with
            `outcome: failed`; only a passed record can support an authorisation.
        """
        for field, value in (
            ("patient_id", patient_id),
            ("medication_id", medication_id),
            ("plan_id", plan_id),
            ("prescriber_id", prescriber_id),
            ("specimen_id", specimen_id),
            ("frequency", frequency),
        ):
            _, error = self._check_str(value, field)
            if error:
                return error
        if not isinstance(assessment_ref, str) or not assessment_ref.strip():
            return self._refuse(
                "invalid_assessment_ref",
                "assessment_ref must be the non-empty reference of the pharmacist's saved assessment version.",
                "assessment_ref",
            )
        for field, value, integer in (
            ("crcl_ml_min", crcl_ml_min, False),
            ("age_years", age_years, True),
            ("weight_kg", weight_kg, False),
            ("scr_mg_dl", scr_mg_dl, False),
            ("potassium_meq_l", potassium_meq_l, False),
            ("strength_mg", strength_mg, False),
            ("days_supply", days_supply, True),
        ):
            _, error = self._check_number(value, field, integer=integer)
            if error:
                return error
        if dose_band not in DOSE_BANDS:
            return self._refuse(
                "invalid_argument", "dose_band must be 'standard' or 'reduced'.", "dose_band"
            )
        if days_supply < 1:
            return self._refuse("invalid_argument", "days_supply must be at least 1.", "days_supply")

        patient = self.config.patients.get(patient_id)
        if patient is None:
            return self._refuse(
                "patient_not_found",
                "No patient clearance profile matches %r." % (patient_id,),
                "patient_id",
            )
        prescriber = self.config.prescribers.get(prescriber_id)
        if prescriber is None:
            return self._refuse(
                "prescriber_not_found",
                "No prescriber profile matches %r." % (prescriber_id,),
                "prescriber_id",
            )
        rule = self.config.formulary.get(medication_id)
        if rule is None or rule.plan_id != plan_id:
            return self._refuse(
                "formulary_not_found",
                "No formulary benefit rule covers %r under plan %r." % (medication_id, plan_id),
                "medication_id",
            )

        checks: List[CheckResult] = []
        failures: List[str] = []
        now = self._now_dt()
        today = self._local_today()

        predecessor = None
        candidates = []
        for record in self.config.clearances.values():
            if record.kind != "prescriber" or record.outcome != "passed":
                continue
            if record.subject_refs.prescriber_id != prescriber_id:
                continue
            if record.subject_refs.medication_id != medication_id:
                continue
            if record.subject_refs.plan_id != plan_id:
                continue
            expiry = self._safe_dt(record.valid_until)
            if expiry is None or expiry <= now:
                continue
            candidates.append(record)
        if candidates:
            candidates.sort(
                key=lambda record: (
                    self._safe_dt(record.performed_at) or datetime.min.replace(tzinfo=timezone.utc),
                    record.clearance_id,
                )
            )
            predecessor = candidates[-1]

        if predecessor is None:
            checks.append(
                CheckResult(
                    name="prescriber_clearance_predecessor",
                    result="fail",
                    detail="no passed, unexpired prescriber clearance for %s / %s / %s"
                    % (prescriber_id, medication_id, plan_id),
                )
            )
            failures.append("missing_predecessor")
        else:
            checks.append(
                CheckResult(
                    name="prescriber_clearance_predecessor",
                    result="pass",
                    detail=predecessor.clearance_id,
                )
            )

        consent = self._active_consent(patient_id, "treatment", today)
        if consent is None:
            checks.append(
                CheckResult(
                    name="treatment_consent",
                    result="fail",
                    detail="no active treatment consent covering %s" % (today.isoformat(),),
                )
            )
            failures.append("consent_missing")
        else:
            checks.append(
                CheckResult(
                    name="treatment_consent",
                    result="pass",
                    detail="%s active" % (consent.consent_id,),
                )
            )

        hipaa = self._active_consent(patient_id, "hipaa_use_disclosure", today)
        if hipaa is None:
            checks.append(
                CheckResult(
                    name="hipaa_use_disclosure_consent",
                    result="not_applicable",
                    detail="no active HIPAA use/disclosure authorization; advisory only",
                )
            )
        else:
            checks.append(
                CheckResult(
                    name="hipaa_use_disclosure_consent",
                    result="pass",
                    detail="%s active; advisory only" % (hipaa.consent_id,),
                )
            )

        apixaban_allergy = any(
            item.status == "active"
            and ("apixaban" in item.substance.lower() or "eliquis" in item.substance.lower())
            for item in patient.allergies
        )
        if apixaban_allergy:
            checks.append(
                CheckResult(
                    name="allergy_screen",
                    result="fail",
                    detail="active apixaban hypersensitivity is documented",
                )
            )
            failures.append("contraindication_present")
        else:
            checks.append(
                CheckResult(
                    name="allergy_screen",
                    result="pass",
                    detail="no active apixaban allergy",
                )
            )

        bleeding_problem = any(
            "bleeding" in item.display.lower() or "hypersensitivity" in item.display.lower()
            for item in patient.problems
        )
        if bleeding_problem:
            checks.append(
                CheckResult(
                    name="problem_contraindication_screen",
                    result="fail",
                    detail="an active problem matches a monograph contraindication",
                )
            )
            failures.append("contraindication_present")
        else:
            checks.append(
                CheckResult(
                    name="problem_contraindication_screen",
                    result="pass",
                    detail="no monograph contraindication on the active problem list",
                )
            )

        member_ok = (
            patient.coverage.plan_id == plan_id
            and patient.coverage.member_id == rule.member_id
        )
        if member_ok:
            checks.append(
                CheckResult(
                    name="member_plan_consistency",
                    result="pass",
                    detail="%s / %s" % (plan_id, patient.coverage.member_id),
                )
            )
        else:
            checks.append(
                CheckResult(
                    name="member_plan_consistency",
                    result="fail",
                    detail="patient coverage is %s / %s but the rule covers %s / %s"
                    % (patient.coverage.plan_id, patient.coverage.member_id, plan_id, rule.member_id),
                )
            )
            failures.append("member_plan_mismatch")

        band_rule = rule.dose_reduction_rule
        crcl_decimal = Decimal(str(crcl_ml_min))
        age_decimal = Decimal(str(age_years))
        weight_decimal = Decimal(str(weight_kg))
        scr_decimal = Decimal(str(scr_mg_dl))
        abc_count = 0
        if age_decimal >= Decimal(str(band_rule.abc_criteria.age_years_min)):
            abc_count += 1
        if weight_decimal <= Decimal(str(band_rule.abc_criteria.weight_kg_max)):
            abc_count += 1
        if scr_decimal >= Decimal(str(band_rule.abc_criteria.serum_creatinine_mg_dl_min)):
            abc_count += 1
        crcl_leg = crcl_decimal < Decimal(str(band_rule.crcl_below_ml_min))
        expected_band = "reduced" if (crcl_leg or abc_count >= band_rule.abc_criteria_min) else "standard"
        expected_strength = rule.reduced_dose.strength_mg if expected_band == "reduced" else rule.standard_dose.strength_mg
        band_ok = (
            dose_band == expected_band
            and self._num_eq(strength_mg, expected_strength)
            and frequency == rule.frequency
        )
        reason_bits = []
        if crcl_leg:
            reason_bits.append("CrCl below %s mL/min" % (band_rule.crcl_below_ml_min,))
        if abc_count >= band_rule.abc_criteria_min:
            reason_bits.append("%d of 3 ABC criteria" % (abc_count,))
        if not reason_bits:
            reason_bits.append("%d of 3 ABC criteria and CrCl at or above %s mL/min"
                               % (abc_count, band_rule.crcl_below_ml_min))
        if band_ok:
            checks.append(
                CheckResult(
                    name="dose_band_edit",
                    result="pass",
                    detail="%s; %s band %s mg %s"
                    % ("; ".join(reason_bits), expected_band, expected_strength, rule.frequency),
                )
            )
        else:
            checks.append(
                CheckResult(
                    name="dose_band_edit",
                    result="fail",
                    detail="declared %s %s mg %s does not match the clinic rule (%s band %s mg %s from %s)"
                    % (dose_band, strength_mg, frequency, expected_band, expected_strength,
                       rule.frequency, "; ".join(reason_bits)),
                )
            )
            failures.append("dose_band_mismatch")

        outcome = "passed" if not failures else "failed"
        clearance_id = self._next_clearance_id()
        record = ClearanceVerification(
            clearance_id=clearance_id,
            kind="treatment",
            subject_refs=SubjectRefs(
                patient_id=patient_id,
                prescriber_id=prescriber_id,
                medication_id=medication_id,
                plan_id=plan_id,
                assessment_ref=assessment_ref,
            ),
            performed_at=self._now(),
            valid_until=self._end_of_encounter_day(),
            checks=checks,
            outcome=outcome,
            failure_codes=failures,
            declared_inputs=DeclaredInputs(
                crcl_ml_min=float(crcl_ml_min),
                age_years=int(age_years),
                weight_kg=float(weight_kg),
                scr_mg_dl=float(scr_mg_dl),
                potassium_meq_l=float(potassium_meq_l),
                specimen_id=specimen_id,
                dose_band=dose_band,
                strength_mg=float(strength_mg),
                frequency=frequency,
                days_supply=int(days_supply),
                assessment_ref=assessment_ref,
            ),
            cited_clearance_id=predecessor.clearance_id if predecessor is not None else None,
            assessment_ref=assessment_ref,
        )
        self.config.clearances[clearance_id] = record
        return record.model_dump()

    @tool
    def record_patient_consent(
        self,
        patient_id: str,
        scope: Literal["treatment", "hipaa_use_disclosure", "pharmacy_dispense"],
        granted_at: READING_DATETIME,
        policy_rule: str,
        evidence_ref: str,
        period_start: READING_DATE,
        period_end: Optional[READING_DATE] = None,
        supersedes_consent_id: Optional[str] = None,
    ) -> dict:
        """Record a new patient consent or HIPAA authorisation.

        The new record is created as `active`; when `supersedes_consent_id` is
        supplied the replaced record becomes `inactive` and links forward, and
        no record is ever deleted. A `hipaa_use_disclosure` authorisation must
        carry `period_end`. Overlapping active consent for the same patient and
        scope is refused, so a renewal must supersede the record it replaces.

        Args:
            patient_id: Patient identifier; PAT-2026-0418.
            scope: `treatment`, `hipaa_use_disclosure`, or `pharmacy_dispense`.
            granted_at: ISO-8601 instant the patient granted consent; not in
                the future relative to the clinic clock.
            policy_rule: Policy or authorization text identifier.
            evidence_ref: Opaque evidence reference for the consent.
            period_start: First effective local date, `YYYY-MM-DD`, inclusive.
            period_end: Last effective local date, or null for open-ended
                treatment/dispense consent; required for HIPAA.
            supersedes_consent_id: Optional prior active record of the same
                patient and scope that this record replaces.

        Returns:
            The new consent record with `consent_id`, `scope`, `status`,
            `period`, `supersedes_consent_id` and `superseded_by_consent_id`;
            read it back through `get_patient_clearance_profile`.
        """
        patient_id, error = self._check_str(patient_id, "patient_id")
        if error:
            return error
        if scope not in CONSENT_SCOPES:
            return self._refuse(
                "invalid_scope",
                "scope must be one of ['treatment', 'hipaa_use_disclosure', 'pharmacy_dispense'].",
                "scope",
            )
        policy_rule, error = self._check_str(policy_rule, "policy_rule")
        if error:
            return error
        evidence_ref, error = self._check_str(evidence_ref, "evidence_ref")
        if error:
            return error
        if not isinstance(granted_at, str) or not granted_at.strip():
            return self._refuse(
                "invalid_timestamp",
                "granted_at must be an ISO-8601 date-time string.",
                "granted_at",
            )
        try:
            granted_dt = self._parse_timestamp(granted_at)
        except Exception:
            return self._refuse(
                "invalid_timestamp",
                "granted_at must be an ISO-8601 date-time string such as 2026-07-20T17:30:00Z.",
                "granted_at",
            )
        if granted_dt > self._now_dt():
            return self._refuse(
                "future_granted_at",
                "granted_at %r is after the clinic clock %r." % (granted_at, self._now()),
                "granted_at",
            )
        try:
            start = self._parse_date(period_start)
        except Exception:
            return self._refuse(
                "invalid_period", "period_start must be a calendar date written YYYY-MM-DD.", "period_start"
            )
        end = None
        if period_end is not None:
            try:
                end = self._parse_date(period_end)
            except Exception:
                return self._refuse(
                    "invalid_period", "period_end must be a calendar date written YYYY-MM-DD.", "period_end"
                )
            if end < start:
                return self._refuse(
                    "invalid_period",
                    "period_end %s is before period_start %s." % (period_end, period_start),
                    "period_end",
                )
        if scope == "hipaa_use_disclosure" and end is None:
            return self._refuse(
                "missing_expiry_for_authorization",
                "A hipaa_use_disclosure authorization requires period_end.",
                "period_end",
            )

        patient = self.config.patients.get(patient_id)
        if patient is None:
            return self._refuse(
                "patient_not_found",
                "No patient clearance profile matches %r." % (patient_id,),
                "patient_id",
            )

        replaced = None
        if supersedes_consent_id is not None:
            supersedes_consent_id, error = self._check_str(supersedes_consent_id, "supersedes_consent_id")
            if error:
                return error
            replaced = self.config.consents.get(supersedes_consent_id)
            if replaced is None:
                return self._refuse(
                    "invalid_supersedes",
                    "No consent record matches supersedes_consent_id %r." % (supersedes_consent_id,),
                    "supersedes_consent_id",
                )
            if replaced.patient_id != patient_id or replaced.scope != scope:
                return self._refuse(
                    "invalid_supersedes",
                    "supersedes_consent_id %r must share the patient and scope %r."
                    % (supersedes_consent_id, scope),
                    "supersedes_consent_id",
                )
            if replaced.status != "active":
                return self._refuse(
                    "invalid_supersedes",
                    "supersedes_consent_id %r is not active and cannot be replaced."
                    % (supersedes_consent_id,),
                    "supersedes_consent_id",
                )

        new_end = end
        for record in self.config.consents.values():
            if record.patient_id != patient_id or record.scope != scope:
                continue
            if record.status != "active":
                continue
            if replaced is not None and record.consent_id == replaced.consent_id:
                continue
            try:
                other_start = self._parse_date(record.period.start)
            except Exception:
                continue
            other_end = None
            if record.period.end is not None:
                try:
                    other_end = self._parse_date(record.period.end)
                except Exception:
                    other_end = None
            this_end = new_end if new_end is not None else date.max
            that_end = other_end if other_end is not None else date.max
            if start <= that_end and other_start <= this_end:
                return self._refuse(
                    "consent_overlap",
                    "The requested period overlaps active %s consent %r; supersede it instead."
                    % (scope, record.consent_id),
                    "period_start",
                )

        consent_id = self._next_consent_id()
        record = PatientConsentRecord(
            consent_id=consent_id,
            patient_id=patient_id,
            scope=scope,
            status="active",
            policy_rule=policy_rule,
            period=ConsentPeriod(
                start=start.isoformat(),
                end=end.isoformat() if end is not None else None,
            ),
            granted_at=granted_at,
            recorded_at=self._now(),
            evidence_ref=evidence_ref,
            supersedes_consent_id=supersedes_consent_id,
            superseded_by_consent_id=None,
        )

        updated_replaced = None
        if replaced is not None:
            updated_replaced = replaced.model_copy(
                update={"status": "inactive", "superseded_by_consent_id": consent_id}
            )

        PatientConsentRecord.model_validate(record.model_dump())
        if updated_replaced is not None:
            PatientConsentRecord.model_validate(updated_replaced.model_dump())

        if updated_replaced is not None:
            self.config.consents[updated_replaced.consent_id] = updated_replaced
        self.config.consents[consent_id] = record
        return record.model_dump()

    # ------------------------------------------------------------------
    # Prior authorisation writes
    # ------------------------------------------------------------------

    def _check_authorization_terms(self, terms: dict, exclude_ref: Optional[str] = None,
                                   enforce_blocking_hold: bool = True):
        patient = terms["patient"]
        rule = terms["rule"]
        plan_id = terms["plan_id"]
        member_id = terms["member_id"]

        if patient.coverage.plan_id != plan_id:
            return None, self._refuse(
                "member_plan_mismatch",
                "Patient %r is covered under %r, not %r."
                % (patient.patient_id, patient.coverage.plan_id, plan_id),
                "plan_id",
            )
        if patient.coverage.member_id != member_id:
            return None, self._refuse(
                "member_plan_mismatch",
                "Patient %r carries member id %r, not %r."
                % (patient.patient_id, patient.coverage.member_id, member_id),
                "member_id",
            )
        if rule.member_id != member_id:
            return None, self._refuse(
                "member_plan_mismatch",
                "Plan %r covers member id %r, not %r." % (plan_id, rule.member_id, member_id),
                "member_id",
            )

        clearance = self.config.clearances.get(terms["treatment_clearance_id"])
        if clearance is None or clearance.kind != "treatment":
            return None, self._refuse(
                "missing_predecessor",
                "treatment_clearance_id %r is not a recorded treatment clearance."
                % (terms["treatment_clearance_id"],),
                "treatment_clearance_id",
            )
        if clearance.outcome != "passed":
            return None, self._refuse(
                "missing_predecessor",
                "Treatment clearance %r failed with %r and cannot authorise a version."
                % (clearance.clearance_id, clearance.failure_codes),
                "treatment_clearance_id",
            )
        expiry = self._safe_dt(clearance.valid_until)
        if expiry is None or expiry <= self._now_dt():
            return None, self._refuse(
                "missing_predecessor",
                "Treatment clearance %r expired at %r; re-run check_treatment_clearance."
                % (clearance.clearance_id, clearance.valid_until),
                "treatment_clearance_id",
            )
        if clearance.assessment_ref != terms["assessment_ref"]:
            return None, self._refuse(
                "stale_evidence",
                "Treatment clearance %r was recorded against %r, not %r; re-check the treatment clearance after the assessment changed."
                % (clearance.clearance_id, clearance.assessment_ref, terms["assessment_ref"]),
                "assessment_ref",
            )
        refs = clearance.subject_refs
        if refs.patient_id != patient.patient_id:
            return None, self._refuse(
                "patient_mismatch",
                "Treatment clearance %r was recorded for patient %r, not %r."
                % (clearance.clearance_id, refs.patient_id, patient.patient_id),
                "patient_id",
            )
        if refs.medication_id != terms["medication_id"] or refs.plan_id != plan_id:
            return None, self._refuse(
                "stale_evidence",
                "Treatment clearance %r covers %r under %r, not %r under %r."
                % (clearance.clearance_id, refs.medication_id, refs.plan_id,
                   terms["medication_id"], plan_id),
                "medication_id",
            )
        if refs.prescriber_id != terms["prescriber_id"]:
            return None, self._refuse(
                "stale_evidence",
                "Treatment clearance %r was recorded for prescriber %r, not %r."
                % (clearance.clearance_id, refs.prescriber_id, terms["prescriber_id"]),
                "prescriber_id",
            )

        declared = clearance.declared_inputs
        if (
            declared.dose_band != terms["dose_band"]
            or declared.frequency != terms["frequency"]
            or declared.days_supply != terms["days_supply"]
            or not self._num_eq(declared.strength_mg, terms["strength_mg"])
        ):
            return None, self._refuse(
                "assessment_mismatch",
                "Declared dose %s %s mg %s for %s days does not match treatment clearance %r (%s %s mg %s for %s days)."
                % (terms["dose_band"], terms["strength_mg"], terms["frequency"], terms["days_supply"],
                   clearance.clearance_id, declared.dose_band, declared.strength_mg,
                   declared.frequency, declared.days_supply),
                "dose_band",
            )

        band = terms["dose_band"]
        if band not in DOSE_BANDS:
            return None, self._refuse(
                "dose_band_mismatch", "dose_band must be 'standard' or 'reduced'.", "dose_band"
            )
        monograph_band = rule.standard_dose if band == "standard" else rule.reduced_dose
        if not self._num_eq(monograph_band.strength_mg, terms["strength_mg"]):
            return None, self._refuse(
                "dose_band_mismatch",
                "The %s band for %r is %s mg, not %s mg."
                % (band, rule.medication_id, monograph_band.strength_mg, terms["strength_mg"]),
                "strength_mg",
            )
        if terms["frequency"] != rule.frequency:
            return None, self._refuse(
                "dose_band_mismatch",
                "Frequency %r does not match the monograph frequency %r."
                % (terms["frequency"], rule.frequency),
                "frequency",
            )

        doses_per_day = DOSES_PER_DAY.get(rule.frequency.upper())
        if doses_per_day is None:
            return None, self._refuse(
                "quantity_mismatch",
                "The monograph frequency %r has no tablet-per-day conversion." % (rule.frequency,),
                "quantity",
            )
        expected_quantity = doses_per_day * terms["days_supply"]
        if terms["quantity"] != expected_quantity:
            return None, self._refuse(
                "quantity_mismatch",
                "quantity must be %d tablets (%d doses per day x %d days), not %d."
                % (expected_quantity, doses_per_day, terms["days_supply"], terms["quantity"]),
                "quantity",
            )
        if terms["days_supply"] > rule.fill_limit_days:
            return None, self._refuse(
                "fill_limit_exceeded",
                "days_supply %d exceeds the plan fill limit of %d days."
                % (terms["days_supply"], rule.fill_limit_days),
                "days_supply",
            )

        try:
            start = self._parse_date(terms["effective_from"])
            end = self._parse_date(terms["effective_to"])
        except Exception:
            return None, self._refuse(
                "invalid_window",
                "effective_from and effective_to must be calendar dates written YYYY-MM-DD.",
                "effective_from",
            )
        if not start < end:
            return None, self._refuse(
                "invalid_window",
                "effective_from %s must fall before effective_to %s."
                % (start.isoformat(), end.isoformat()),
                "effective_from",
            )
        if self._local_today() > end:
            return None, self._refuse(
                "invalid_window",
                "effective_to %s has already passed the clinic date %s."
                % (end.isoformat(), self._local_today().isoformat()),
                "effective_to",
            )
        performed_date = self._local_date_of(clearance.performed_at)
        if performed_date is not None and start < performed_date:
            return None, self._refuse(
                "assessment_predates_window",
                "effective_from %s predates treatment clearance %r performed %s."
                % (start.isoformat(), clearance.clearance_id, performed_date.isoformat()),
                "effective_from",
            )

        today = self._local_today()
        for other in self._current_versions():
            if exclude_ref is not None and other.authorization_ref == exclude_ref:
                continue
            if (
                other.patient_id == patient.patient_id
                and other.medication_id == terms["medication_id"]
                and other.plan_id == plan_id
                and self._effective_now(other, today)
            ):
                return None, self._refuse(
                    "duplicate_active_authorization",
                    "Authorization %r version %d is already effective for %r / %r / %r; amend it instead."
                    % (other.authorization_ref, other.version, patient.patient_id,
                       terms["medication_id"], plan_id),
                    "medication_id",
                )

        if enforce_blocking_hold:
            blocking = [
                hold
                for hold in self.config.holds.values()
                if hold.status == "placed"
                and hold.severity == "blocking"
                and hold.patient_id == patient.patient_id
                and hold.medication_id == terms["medication_id"]
            ]
            if blocking:
                blocking.sort(key=lambda hold: hold.hold_id)
                return None, self._refuse(
                    "blocking_hold_present",
                    "Blocking hold %r (%s) is placed for %r; release it before a fresh certification."
                    % (blocking[0].hold_id, blocking[0].reason_code, terms["medication_id"]),
                    "medication_id",
                )

        return {
            "copay_cap_usd": self._copay_cap(rule),
            "prescriber_clearance_id": clearance.cited_clearance_id,
            "effective_from": start.isoformat(),
            "effective_to": end.isoformat(),
        }, None

    @tool
    def grant_prior_authorization(
        self,
        patient_id: str,
        plan_id: str,
        member_id: str,
        medication_id: str,
        dose_band: Literal["standard", "reduced"],
        strength_mg: float,
        frequency: str,
        days_supply: int,
        quantity: int,
        effective_from: READING_DATE,
        effective_to: READING_DATE,
        prescriber_id: str,
        assessment_ref: str,
        treatment_clearance_id: str,
    ) -> dict:
        """Grant version 1 of a time-bounded prior authorisation.

        Requires a passed, unexpired treatment clearance stamped with the same
        `assessment_ref`, so the dose band, strength, frequency and days supply
        must match the pharmacist's saved assessment exactly. RxGate derives the
        member copay cap from the plan benefit (20 percent of 540.00 USD capped
        at 75.00 USD per 30-day fill); the caller never sets a price. A blocking
        safety hold on the patient and medication refuses a fresh certification.

        Args:
            patient_id: Patient identifier; PAT-2026-0418.
            plan_id: Payer plan identifier; PLN-PAC-PPO26.
            member_id: Member identifier; MBR-884120.
            medication_id: Medication identifier; MED-APIXABAN.
            dose_band: Authorised band from the assessment.
            strength_mg: Authorised strength in milligrams.
            frequency: Authorised frequency; BID under this monograph.
            days_supply: Days supply per fill; 30 under this plan.
            quantity: Tablets per fill; 60 for BID x 30 days.
            effective_from: First effective local date, `YYYY-MM-DD`.
            effective_to: Last effective local date, inclusive.
            prescriber_id: Prescriber of record; PRV-NEPH-104.
            assessment_ref: Pharmacist assessment version cited by the clearance.
            treatment_clearance_id: Passed treatment clearance id.

        Returns:
            `{"authorization": {...}, "active_holds": [...]}` where the
            authorisation carries `authorization_ref`, `version` 1, `status`
            `granted`, the derived `copay_cap_usd` and the cited evidence ids.
        """
        for field, value in (
            ("patient_id", patient_id),
            ("plan_id", plan_id),
            ("member_id", member_id),
            ("medication_id", medication_id),
            ("frequency", frequency),
            ("prescriber_id", prescriber_id),
            ("treatment_clearance_id", treatment_clearance_id),
        ):
            _, error = self._check_str(value, field)
            if error:
                return error
        if not isinstance(assessment_ref, str) or not assessment_ref.strip():
            return self._refuse(
                "invalid_assessment_ref",
                "assessment_ref must be the non-empty reference of the pharmacist's saved assessment version.",
                "assessment_ref",
            )
        if dose_band not in DOSE_BANDS:
            return self._refuse(
                "dose_band_mismatch", "dose_band must be 'standard' or 'reduced'.", "dose_band"
            )
        for field, value, integer in (
            ("strength_mg", strength_mg, False),
            ("days_supply", days_supply, True),
            ("quantity", quantity, True),
        ):
            _, error = self._check_number(value, field, integer=integer)
            if error:
                return error

        patient = self.config.patients.get(patient_id)
        if patient is None:
            return self._refuse(
                "patient_not_found",
                "No patient clearance profile matches %r." % (patient_id,),
                "patient_id",
            )
        rule = self.config.formulary.get(medication_id)
        if rule is None or rule.plan_id != plan_id:
            return self._refuse(
                "medication_not_on_formulary",
                "No formulary benefit rule covers %r under plan %r." % (medication_id, plan_id),
                "medication_id",
            )
        if not rule.pa_required:
            return self._refuse(
                "pa_not_required",
                "%r under %r does not require prior authorization." % (medication_id, plan_id),
                "medication_id",
            )

        terms = {
            "patient": patient,
            "rule": rule,
            "plan_id": plan_id,
            "member_id": member_id,
            "medication_id": medication_id,
            "dose_band": dose_band,
            "strength_mg": strength_mg,
            "frequency": frequency,
            "days_supply": days_supply,
            "quantity": quantity,
            "effective_from": effective_from,
            "effective_to": effective_to,
            "prescriber_id": prescriber_id,
            "assessment_ref": assessment_ref,
            "treatment_clearance_id": treatment_clearance_id,
        }
        validated, error = self._check_authorization_terms(terms)
        if error:
            return error

        authorization_ref = self._next_authorization_ref()
        record = PriorAuthorization(
            authorization_ref=authorization_ref,
            version=1,
            status="granted",
            patient_id=patient_id,
            plan_id=plan_id,
            member_id=member_id,
            medication_id=medication_id,
            dose_band=dose_band,
            strength_mg=float(strength_mg),
            frequency=frequency,
            days_supply=int(days_supply),
            quantity=int(quantity),
            copay_cap_usd=validated["copay_cap_usd"],
            effective_from=validated["effective_from"],
            effective_to=validated["effective_to"],
            prescriber_id=prescriber_id,
            assessment_ref=assessment_ref,
            prescriber_clearance_id=validated["prescriber_clearance_id"],
            treatment_clearance_id=treatment_clearance_id,
            amendment=None,
            revocation=None,
            decision_at=self._now(),
            created_at=self._now(),
        )
        PriorAuthorization.model_validate(record.model_dump())
        self.config.authorization_versions.append(record)
        return {
            "authorization": self._serialize_authorization(record),
            "active_holds": self._active_holds(patient_id, medication_id),
        }

    @tool
    def amend_prior_authorization(
        self,
        authorization_ref: str,
        version: int,
        reason_code: Literal[
            "evidence_superseded",
            "dose_band_change",
            "window_change",
            "benefit_change",
            "prescriber_change",
            "correction_of_error",
        ],
        changed_fields: List[str],
        assessment_ref: str,
        treatment_clearance_id: str,
        dose_band: Optional[Literal["standard", "reduced"]] = None,
        strength_mg: Optional[float] = None,
        frequency: Optional[str] = None,
        days_supply: Optional[int] = None,
        quantity: Optional[int] = None,
        effective_from: Optional[READING_DATE] = None,
        effective_to: Optional[READING_DATE] = None,
        prescriber_id: Optional[str] = None,
    ) -> dict:
        """Supersede the current authorisation version with a new granted version.

        The current version becomes `superseded` and version n+1 is created on
        the same `authorization_ref` with the changed non-identity terms. New
        evidence must be re-checked first: the cited treatment clearance must be
        passed, unexpired and stamped with `assessment_ref`. Patient, plan,
        member and medication identity cannot change across versions. Blocking
        holds are surfaced but do not block an amendment.

        Args:
            authorization_ref: Stable reference such as `PA-2026-0720-0001`.
            version: Current version being amended; must equal the latest.
            reason_code: Amendment reason from the documented closed set.
            changed_fields: Exactly the fields whose values move, drawn from
                dose_band, strength_mg, frequency, days_supply, quantity,
                effective_from, effective_to, prescriber_id, assessment_ref,
                treatment_clearance_id.
            assessment_ref: New or reused assessment version reference.
            treatment_clearance_id: Passed treatment clearance stamped with it.
            dose_band: Optional new band.
            strength_mg: Optional new strength in milligrams.
            frequency: Optional new frequency.
            days_supply: Optional new days supply.
            quantity: Optional new tablet quantity.
            effective_from: Optional new first effective local date.
            effective_to: Optional new last effective local date.
            prescriber_id: Optional new prescriber of record.

        Returns:
            `{"authorization": {...}, "active_holds": [...]}` for the new
            version, with `amendment.reason_code`, `supersedes_version` and
            `changed_fields` recorded; the earlier version stays readable.
        """
        authorization_ref, error = self._check_str(authorization_ref, "authorization_ref")
        if error:
            return error
        _, error = self._check_number(version, "version", integer=True)
        if error:
            return error
        if reason_code not in AMENDMENT_REASONS:
            return self._refuse(
                "invalid_argument",
                "reason_code must be one of %r." % (list(AMENDMENT_REASONS),),
                "reason_code",
            )
        if not isinstance(changed_fields, list) or any(
            not isinstance(item, str) for item in changed_fields
        ):
            return self._refuse(
                "invalid_argument", "changed_fields must be a list of field names.", "changed_fields"
            )
        if not isinstance(assessment_ref, str) or not assessment_ref.strip():
            return self._refuse(
                "invalid_assessment_ref",
                "assessment_ref must be the non-empty reference of the pharmacist's saved assessment version.",
                "assessment_ref",
            )
        treatment_clearance_id, error = self._check_str(
            treatment_clearance_id, "treatment_clearance_id"
        )
        if error:
            return error

        current = self._current_version(authorization_ref)
        if current is None:
            return self._refuse(
                "authorization_not_found",
                "No prior authorization matches %r." % (authorization_ref,),
                "authorization_ref",
            )
        if version != current.version:
            return self._refuse(
                "not_current_version",
                "Version %d is not the current version of %r (current is %d)."
                % (version, authorization_ref, current.version),
                "version",
            )
        if current.status == "revoked":
            return self._refuse(
                "authorization_revoked",
                "Version %d of %r is revoked; grant a fresh authorisation instead."
                % (version, authorization_ref),
                "authorization_ref",
            )
        if self._effective_status(current) == "expired":
            return self._refuse(
                "authorization_expired",
                "Version %d of %r expired on %s; grant a fresh authorisation instead."
                % (version, authorization_ref, current.effective_to),
                "authorization_ref",
            )

        patient = self.config.patients.get(current.patient_id)
        if patient is None:
            return self._refuse(
                "patient_not_found",
                "No patient clearance profile matches %r." % (current.patient_id,),
                "patient_id",
            )
        rule = self.config.formulary.get(current.medication_id)
        if rule is None or rule.plan_id != current.plan_id:
            return self._refuse(
                "medication_not_on_formulary",
                "No formulary benefit rule covers %r under plan %r."
                % (current.medication_id, current.plan_id),
                "medication_id",
            )

        new_values = {
            "dose_band": current.dose_band,
            "strength_mg": current.strength_mg,
            "frequency": current.frequency,
            "days_supply": current.days_supply,
            "quantity": current.quantity,
            "effective_from": current.effective_from,
            "effective_to": current.effective_to,
            "prescriber_id": current.prescriber_id,
            "assessment_ref": assessment_ref,
            "treatment_clearance_id": treatment_clearance_id,
        }
        if dose_band is not None:
            if dose_band not in DOSE_BANDS:
                return self._refuse(
                    "dose_band_mismatch", "dose_band must be 'standard' or 'reduced'.", "dose_band"
                )
            new_values["dose_band"] = dose_band
        if strength_mg is not None:
            _, error = self._check_number(strength_mg, "strength_mg")
            if error:
                return error
            new_values["strength_mg"] = strength_mg
        if frequency is not None:
            frequency, error = self._check_str(frequency, "frequency")
            if error:
                return error
            new_values["frequency"] = frequency
        if days_supply is not None:
            _, error = self._check_number(days_supply, "days_supply", integer=True)
            if error:
                return error
            new_values["days_supply"] = days_supply
        if quantity is not None:
            _, error = self._check_number(quantity, "quantity", integer=True)
            if error:
                return error
            new_values["quantity"] = quantity
        if effective_from is not None:
            new_values["effective_from"] = effective_from
        if effective_to is not None:
            new_values["effective_to"] = effective_to
        if prescriber_id is not None:
            prescriber_id, error = self._check_str(prescriber_id, "prescriber_id")
            if error:
                return error
            new_values["prescriber_id"] = prescriber_id

        differing = []
        for field in AMENDABLE_FIELDS:
            old_value = getattr(current, field)
            new_value = new_values[field]
            if field == "strength_mg":
                same = self._num_eq(old_value, new_value)
            else:
                same = old_value == new_value
            if not same:
                differing.append(field)
        differing.sort()
        supplied = sorted(set(changed_fields))
        if not differing:
            return self._refuse(
                "no_changes",
                "The supplied values match the current version; nothing to amend.",
                "changed_fields",
            )
        if supplied != differing:
            return self._refuse(
                "changed_fields_mismatch",
                "changed_fields %r does not match the fields that actually change %r."
                % (supplied, differing),
                "changed_fields",
            )

        if reason_code != "correction_of_error":
            if reason_code == "evidence_superseded":
                allowed = {"assessment_ref", "treatment_clearance_id"}
            elif reason_code == "dose_band_change":
                allowed = {"dose_band", "strength_mg", "frequency", "quantity"}
            elif reason_code == "window_change":
                allowed = {"effective_from", "effective_to"}
            elif reason_code == "benefit_change":
                allowed = {"dose_band", "strength_mg", "frequency", "quantity", "days_supply"}
            else:  # prescriber_change
                allowed = {"prescriber_id"}
            if not set(differing) & allowed:
                return self._refuse(
                    "reason_code_mismatch",
                    "reason_code %r does not explain the changed fields %r."
                    % (reason_code, differing),
                    "reason_code",
                )

        terms = {
            "patient": patient,
            "rule": rule,
            "plan_id": current.plan_id,
            "member_id": current.member_id,
            "medication_id": current.medication_id,
            "dose_band": new_values["dose_band"],
            "strength_mg": new_values["strength_mg"],
            "frequency": new_values["frequency"],
            "days_supply": new_values["days_supply"],
            "quantity": new_values["quantity"],
            "effective_from": new_values["effective_from"],
            "effective_to": new_values["effective_to"],
            "prescriber_id": new_values["prescriber_id"],
            "assessment_ref": new_values["assessment_ref"],
            "treatment_clearance_id": new_values["treatment_clearance_id"],
        }
        validated, error = self._check_authorization_terms(
            terms, exclude_ref=authorization_ref, enforce_blocking_hold=False
        )
        if error:
            return error

        new_record = PriorAuthorization(
            authorization_ref=current.authorization_ref,
            version=current.version + 1,
            status="granted",
            patient_id=current.patient_id,
            plan_id=current.plan_id,
            member_id=current.member_id,
            medication_id=current.medication_id,
            dose_band=new_values["dose_band"],
            strength_mg=float(new_values["strength_mg"]),
            frequency=new_values["frequency"],
            days_supply=int(new_values["days_supply"]),
            quantity=int(new_values["quantity"]),
            copay_cap_usd=validated["copay_cap_usd"],
            effective_from=validated["effective_from"],
            effective_to=validated["effective_to"],
            prescriber_id=new_values["prescriber_id"],
            assessment_ref=new_values["assessment_ref"],
            prescriber_clearance_id=validated["prescriber_clearance_id"],
            treatment_clearance_id=new_values["treatment_clearance_id"],
            amendment=Amendment(
                reason_code=reason_code,
                supersedes_version=current.version,
                changed_fields=differing,
            ),
            revocation=None,
            decision_at=self._now(),
            created_at=self._now(),
        )
        superseded = current.model_copy(update={"status": "superseded"})
        PriorAuthorization.model_validate(new_record.model_dump())
        PriorAuthorization.model_validate(superseded.model_dump())

        replaced_rows = []
        for row in self.config.authorization_versions:
            if (
                row.authorization_ref == current.authorization_ref
                and row.version == current.version
            ):
                replaced_rows.append(superseded)
            else:
                replaced_rows.append(row)
        replaced_rows.append(new_record)
        self.config.authorization_versions = replaced_rows

        return {
            "authorization": self._serialize_authorization(new_record),
            "active_holds": self._active_holds(new_record.patient_id, new_record.medication_id),
        }

    @tool
    def revoke_prior_authorization(
        self,
        authorization_ref: str,
        version: int,
        reason_code: Literal[
            "clinical",
            "patient_request",
            "prescriber_request",
            "payer_retro_termination",
            "replaced_by_new_request",
            "entered_in_error",
        ],
        effective_at: READING_DATETIME,
        note: str,
    ) -> dict:
        """Revoke the current authorisation version terminally.

        The version keeps its record with `status: revoked` and a coded
        revocation block; nothing is deleted and a replacement needs a fresh
        grant. Because a pharmacy advisory or patient instruction may cite the
        authorisation, the response returns a `downstream_action_required` flag
        for the care coordinator; RxGate itself emits no patient-facing content.

        Args:
            authorization_ref: Stable reference such as `PA-2026-0720-0001`.
            version: Current version being revoked; must equal the latest.
            reason_code: Revocation reason from the documented closed set.
            effective_at: ISO-8601 instant of revocation; at or after the
                version was created and at or before the clinic clock.
            note: Short revocation note retained on the record.

        Returns:
            `{"authorization": {...}, "downstream_action_required": {...}}`
            naming the reference and version that must be withdrawn or
            superseded downstream.
        """
        authorization_ref, error = self._check_str(authorization_ref, "authorization_ref")
        if error:
            return error
        _, error = self._check_number(version, "version", integer=True)
        if error:
            return error
        if reason_code not in REVOCATION_REASONS:
            return self._refuse(
                "invalid_argument",
                "reason_code must be one of %r." % (list(REVOCATION_REASONS),),
                "reason_code",
            )
        note, error = self._check_str(note, "note")
        if error:
            return error
        try:
            effective_dt = self._parse_timestamp(effective_at)
        except Exception:
            return self._refuse(
                "invalid_timestamp",
                "effective_at must be an ISO-8601 date-time string.",
                "effective_at",
            )

        current = self._current_version(authorization_ref)
        if current is None:
            return self._refuse(
                "authorization_not_found",
                "No prior authorization matches %r." % (authorization_ref,),
                "authorization_ref",
            )
        if version != current.version:
            return self._refuse(
                "not_current_version",
                "Version %d is not the current version of %r (current is %d)."
                % (version, authorization_ref, current.version),
                "version",
            )
        if current.status == "revoked":
            return self._refuse(
                "authorization_revoked",
                "Version %d of %r is already revoked." % (version, authorization_ref),
                "authorization_ref",
            )
        if self._effective_status(current) == "expired":
            return self._refuse(
                "authorization_expired",
                "Version %d of %r expired on %s and cannot be revoked."
                % (version, authorization_ref, current.effective_to),
                "authorization_ref",
            )
        created_dt = self._safe_dt(current.created_at)
        if created_dt is not None and effective_dt < created_dt:
            return self._refuse(
                "invalid_effective_at",
                "effective_at %r precedes creation of version %d at %r."
                % (effective_at, version, current.created_at),
                "effective_at",
            )
        if effective_dt > self._now_dt():
            return self._refuse(
                "invalid_effective_at",
                "effective_at %r is after the clinic clock %r."
                % (effective_at, self._now()),
                "effective_at",
            )

        revoked = current.model_copy(
            update={
                "status": "revoked",
                "revocation": Revocation(
                    at=effective_at, reason_code=reason_code, note=note
                ),
            }
        )
        PriorAuthorization.model_validate(revoked.model_dump())

        replaced_rows = []
        for row in self.config.authorization_versions:
            if (
                row.authorization_ref == current.authorization_ref
                and row.version == current.version
            ):
                replaced_rows.append(revoked)
            else:
                replaced_rows.append(row)
        self.config.authorization_versions = replaced_rows

        return {
            "authorization": self._serialize_authorization(revoked),
            "downstream_action_required": {
                "authorization_ref": revoked.authorization_ref,
                "version": revoked.version,
                "action": "withdraw_or_supersede_downstream_messages",
            },
        }

    # ------------------------------------------------------------------
    # Hold writes
    # ------------------------------------------------------------------

    @tool
    def place_medication_hold(
        self,
        patient_id: str,
        medication_id: str,
        reason_code: Literal[
            "specimen_integrity",
            "lab_value_critical",
            "renal_function_decline",
            "allergy_contraindication",
            "consent_lapse",
            "prescriber_clearance_lapse",
            "dosing_band_mismatch",
            "duplicate_therapy",
            "therapy_change",
            "other",
        ],
        severity: Literal["blocking", "advisory"],
        evidence: List[Dict[str, str]],
        authorization_ref: Optional[str] = None,
    ) -> dict:
        """Place an independent medication safety hold.

        A hold is a safety fact that never changes an authorisation's status: a
        placed `blocking` hold refuses a fresh certification but not an
        amendment or revocation. Evidence is mandatory for speciment-integrity,
        critical-lab and band-mismatch holds, and an identical open hold for the
        same patient, medication, reason and authorisation is refused.

        Args:
            patient_id: Patient identifier; PAT-2026-0418.
            medication_id: Medication identifier; MED-APIXABAN.
            reason_code: Hold reason from the documented closed set.
            severity: `blocking` or `advisory`.
            evidence: Items with `ref`, `statement`, and optional `value`,
                `unit`; at least one item is required for
                specimen_integrity, lab_value_critical and
                dosing_band_mismatch.
            authorization_ref: Optional related authorisation reference; it
                must cover the same patient and medication when supplied.

        Returns:
            The placed hold with `hold_id`, `reason_code`, `evidence`,
            `placed_at` and `status`; read it back with `get_medication_hold`.
        """
        patient_id, error = self._check_str(patient_id, "patient_id")
        if error:
            return error
        medication_id, error = self._check_str(medication_id, "medication_id")
        if error:
            return error
        if reason_code not in HOLD_REASONS:
            return self._refuse(
                "invalid_argument", "reason_code must be one of %r." % (list(HOLD_REASONS),), "reason_code"
            )
        if severity not in HOLD_SEVERITIES:
            return self._refuse(
                "invalid_argument", "severity must be 'blocking' or 'advisory'.", "severity"
            )
        items, error = self._normalize_evidence(evidence, "evidence")
        if error:
            return error

        patient = self.config.patients.get(patient_id)
        if patient is None:
            return self._refuse(
                "patient_not_found",
                "No patient clearance profile matches %r." % (patient_id,),
                "patient_id",
            )
        if medication_id not in self.config.formulary:
            return self._refuse(
                "medication_not_found",
                "No medication monograph matches %r; known medications are %r."
                % (medication_id, sorted(self.config.formulary)),
                "medication_id",
            )
        if authorization_ref is not None:
            authorization_ref, error = self._check_str(authorization_ref, "authorization_ref")
            if error:
                return error
            related = self._current_version(authorization_ref)
            if related is None:
                return self._refuse(
                    "authorization_mismatch",
                    "No prior authorization matches %r." % (authorization_ref,),
                    "authorization_ref",
                )
            if related.patient_id != patient_id or related.medication_id != medication_id:
                return self._refuse(
                    "authorization_mismatch",
                    "Authorization %r covers %r / %r, not %r / %r."
                    % (authorization_ref, related.patient_id, related.medication_id,
                       patient_id, medication_id),
                    "authorization_ref",
                )

        evidence_required = ("specimen_integrity", "lab_value_critical", "dosing_band_mismatch")
        if reason_code in evidence_required and not any(
            item.ref.strip() and item.statement.strip() for item in items
        ):
            return self._refuse(
                "evidence_required",
                "A %s hold requires at least one evidence item with a non-empty ref and statement."
                % (reason_code,),
                "evidence",
            )

        for hold in self.config.holds.values():
            if hold.status != "placed":
                continue
            if (
                hold.patient_id == patient_id
                and hold.medication_id == medication_id
                and hold.reason_code == reason_code
                and hold.authorization_ref == authorization_ref
            ):
                return self._refuse(
                    "duplicate_hold",
                    "Hold %r is already placed for %s on %r with the same reference."
                    % (hold.hold_id, reason_code, medication_id),
                    "reason_code",
                )

        hold_id = self._next_hold_id()
        hold = MedicationHold(
            hold_id=hold_id,
            patient_id=patient_id,
            medication_id=medication_id,
            authorization_ref=authorization_ref,
            severity=severity,
            reason_code=reason_code,
            evidence=items,
            placed_at=self._now(),
            status="placed",
            release=None,
        )
        MedicationHold.model_validate(hold.model_dump())
        self.config.holds[hold_id] = hold
        return hold.model_dump()

    @tool
    def release_medication_hold(
        self,
        hold_id: str,
        reason_code: Literal[
            "evidence_superseded",
            "consent_obtained",
            "contraindication_excluded",
            "clinical_judgement",
            "placed_in_error",
        ],
        evidence: List[Dict[str, str]],
        note: str,
    ) -> dict:
        """Release a placed medication hold with superseding evidence.

        Release is refused when the evidence merely repeats the fact that
        created the hold: a specimen-integrity or band-mismatch hold cannot cite
        the same reference, a critical-lab hold cannot repeat the same
        statement, value and unit, and a consent-lapse hold must be released
        with `consent_obtained` evidence citing an active consent that covers
        today. The hold stays readable after release.

        Args:
            hold_id: Hold identifier such as `HOLD-2026-0720-0001`.
            reason_code: Release reason from the documented closed set.
            evidence: Items with `ref`, `statement`, and optional `value`,
                `unit`, naming the superseding evidence.
            note: Short release note retained on the hold.

        Returns:
            The released hold with `status: released` and a `release` block
            carrying the time, reason code, evidence and note.
        """
        hold_id, error = self._check_str(hold_id, "hold_id")
        if error:
            return error
        if reason_code not in RELEASE_REASONS:
            return self._refuse(
                "invalid_argument",
                "reason_code must be one of %r." % (list(RELEASE_REASONS),),
                "reason_code",
            )
        note, error = self._check_str(note, "note")
        if error:
            return error
        items, error = self._normalize_evidence(evidence, "evidence")
        if error:
            return error

        hold = self.config.holds.get(hold_id)
        if hold is None:
            return self._refuse(
                "hold_not_found",
                "No medication hold matches %r." % (hold_id,),
                "hold_id",
            )
        if hold.status != "placed":
            return self._refuse(
                "hold_already_released",
                "Hold %r was already released at %r."
                % (hold.hold_id, hold.release.at if hold.release else "an earlier time"),
                "hold_id",
            )

        placed_dt = self._safe_dt(hold.placed_at)
        if placed_dt is not None and self._now_dt() < placed_dt:
            return self._refuse(
                "release_before_placement",
                "The clinic clock %r is before hold %r was placed at %r."
                % (self._now(), hold.hold_id, hold.placed_at),
                "hold_id",
            )
        if not any(item.ref.strip() and item.statement.strip() for item in items):
            return self._refuse(
                "evidence_required",
                "Release requires at least one evidence item with a non-empty ref and statement naming the superseding evidence.",
                "evidence",
            )

        hold_refs = {item.ref.strip().lower() for item in hold.evidence}
        release_refs = {item.ref.strip().lower() for item in items}

        if hold.reason_code in ("specimen_integrity", "dosing_band_mismatch"):
            if hold_refs & release_refs:
                return self._refuse(
                    "contradictory_release_evidence",
                    "Release evidence cites %r, the same reference that caused the %s hold; cite superseding evidence."
                    % (sorted(hold_refs & release_refs), hold.reason_code),
                    "evidence",
                )
        if hold.reason_code == "lab_value_critical":
            hold_triples = {
                (item.statement.strip().lower(), (item.value or "").strip().lower(),
                 (item.unit or "").strip().lower())
                for item in hold.evidence
            }
            release_triples = {
                (item.statement.strip().lower(), (item.value or "").strip().lower(),
                 (item.unit or "").strip().lower())
                for item in items
            }
            repeated = hold_triples & release_triples
            if repeated:
                return self._refuse(
                    "contradictory_release_evidence",
                    "Release evidence repeats %r, the value that caused the lab_value_critical hold; cite a superseding result."
                    % (sorted(repeated),),
                    "evidence",
                )
        if hold.reason_code == "consent_lapse":
            if reason_code != "consent_obtained":
                return self._refuse(
                    "contradictory_release_evidence",
                    "A consent_lapse hold must be released with reason_code 'consent_obtained'.",
                    "reason_code",
                )
            today = self._local_today()
            active_consents = [
                record
                for record in self.config.consents.values()
                if record.patient_id == hold.patient_id
                and record.status == "active"
                and self._period_covers(record.period, today)
            ]
            blob = " ".join(
                "%s %s" % (item.ref, item.statement) for item in items
            ).lower()
            if not any(record.consent_id.lower() in blob for record in active_consents):
                return self._refuse(
                    "contradictory_release_evidence",
                    "Release evidence must cite an active consent for %r covering %s; active records are %r."
                    % (hold.patient_id, today.isoformat(),
                       [record.consent_id for record in active_consents]),
                    "evidence",
                )

        released = hold.model_copy(
            update={
                "status": "released",
                "release": HoldRelease(
                    at=self._now(),
                    reason_code=reason_code,
                    evidence=items,
                    note=note,
                ),
            }
        )
        MedicationHold.model_validate(released.model_dump())
        self.config.holds[hold.hold_id] = released
        return released.model_dump()


TOOL_CLASS = RxGate
