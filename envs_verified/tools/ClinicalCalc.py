"""ClinicalCalc - the clinical pharmacologist's quantitative dosing and biometrics engine.

Cascade Valley Specialty Clinic, Portland, Oregon.  The engine records Elena Vance's
biometrics and specimen-specific lab observations, computes Cockcroft-Gault CrCl,
Mosteller BSA, BMI, unit conversions, series statistics and the apixaban
regimen/copay arithmetic, and maintains versioned dosing assessments pinned to one
reportable specimen.  It recommends a band; it never authorizes, holds or publishes.
"""

from __future__ import annotations

import ast
from datetime import date, datetime, time, timezone
from decimal import Decimal, DecimalException, ROUND_HALF_UP, getcontext
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

getcontext().prec = 28

LOCAL_TZ = ZoneInfo("America/Los_Angeles")

HEMOLYSIS_LABELS = ("hemolysis_mild", "hemolysis_moderate", "hemolysis_severe")
QUALITY_FLAGS = ("none",) + HEMOLYSIS_LABELS
ANALYTE_UNITS = {"serum_creatinine": "mg/dL", "potassium": "mEq/L"}
UNIT_VOCABULARY = (
    "mg/dL",
    "umol/L",
    "mEq/L",
    "mmol/L",
    "lb",
    "kg",
    "in",
    "cm",
    "C",
    "F",
    "mL/hr",
    "mcg/min",
)
FORMULA_VARIABLES = (
    "age_years",
    "weight_kg",
    "height_cm",
    "scr_mg_dl",
    "potassium_meq_l",
    "crcl_ml_min",
    "bsa_m2",
    "bmi_kg_m2",
)

ClinicalUnit = Literal[
    "mg/dL",
    "umol/L",
    "mEq/L",
    "mmol/L",
    "lb",
    "kg",
    "in",
    "cm",
    "C",
    "F",
    "mL/hr",
    "mcg/min",
]
AnalyteName = Literal["serum_creatinine", "potassium"]
QualityFlag = Literal["none", "hemolysis_mild", "hemolysis_moderate", "hemolysis_severe"]

CRCL_REDUCTION_THRESHOLD = Decimal("30.0")
ABC_AGE_THRESHOLD = 80
ABC_WEIGHT_THRESHOLD = Decimal("60.0")
ABC_SCR_THRESHOLD = Decimal("1.5")
APIXABAN_WAC_PER_30D = Decimal("540.00")
APIXABAN_COPAY_PCT = Decimal("0.20")
APIXABAN_COPAY_CAP_PER_30D = Decimal("75.00")
CREATININE_UMOL_FACTOR = Decimal("88.4")

ROUNDING_BY_UNIT = {
    "mg/dL": 2,
    "umol/L": 0,
    "mEq/L": 1,
    "mmol/L": 2,
    "lb": 2,
    "kg": 2,
    "in": 2,
    "cm": 1,
    "C": 1,
    "F": 1,
    "mL/hr": 2,
    "mcg/min": 2,
}

BAND_REASON_PREFIX = (
    "Clinic policy (stricter than US Eliquis PI AF criteria; not verbatim FDA label):"
)


class _Refusal(Exception):
    """A controlled, caller-facing refusal that must leave the state untouched."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, object] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


# --------------------------------------------------------------------------- #
# deterministic numeric / temporal helpers
# --------------------------------------------------------------------------- #


def _q(value: Decimal, places: int) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def _num_str(value: Decimal) -> str:
    return format(value, "f")


def _to_dec(value: object, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_parameter", f"{field} must be a number", field)
    try:
        result = Decimal(str(value))
    except (ArithmeticError, ValueError):
        raise _Refusal("invalid_parameter", f"{field} must be a number", field)
    if not result.is_finite():
        raise _Refusal("invalid_parameter", f"{field} must be a finite number", field)
    return result


def _int_arg(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_parameter", f"{field} must be an integer", field)
    return value


def _parse_date_exact(value: object, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("invalid_parameter", f"{field} must be an ISO date (YYYY-MM-DD)", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _Refusal("invalid_parameter", f"{field} must be an ISO date (YYYY-MM-DD)", field)
    if parsed.isoformat() != value:
        raise _Refusal("invalid_parameter", f"{field} must be a padded ISO date (YYYY-MM-DD)", field)
    return parsed


def _parse_dt(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("invalid_parameter", f"{field} must be an ISO 8601 date-time string", field)
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise _Refusal("invalid_parameter", f"{field} must be an ISO 8601 date-time string", field)
    if parsed.tzinfo is None:
        raise _Refusal("invalid_parameter", f"{field} must carry a UTC offset", field)
    return parsed


def _utc_str(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _local_str(value: str) -> str:
    return _parse_dt(value, "timestamp").astimezone(LOCAL_TZ).isoformat()


def _local_date(value: str) -> date:
    return _parse_dt(value, "timestamp").astimezone(LOCAL_TZ).date()


def _completed_years(dob: date, reference: date) -> int:
    years = reference.year - dob.year
    if (reference.month, reference.day) < (dob.month, dob.day):
        years -= 1
    return years


def _validate_days_supply(days_supply: object) -> int:
    value = _int_arg(days_supply, "days_supply")
    if value not in (30, 60, 90):
        raise _Refusal("invalid_parameter", "days_supply must be 30, 60 or 90", "days_supply")
    return value


# --------------------------------------------------------------------------- #
# safe Decimal expression evaluator
# --------------------------------------------------------------------------- #

_ALLOWED_FUNCS = ("min", "max", "abs", "round", "sqrt")


def _eval_expr(node: ast.AST, env: Dict[str, Decimal]) -> Decimal:
    if isinstance(node, ast.Expression):
        return _eval_expr(node.body, env)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, int):
            raise _Refusal(
                "unsafe_expression",
                "float, string and boolean literals are not allowed; use integer arithmetic or variables",
                "expression",
            )
        return Decimal(node.value)
    if isinstance(node, ast.Name):
        if node.id not in FORMULA_VARIABLES:
            raise _Refusal(
                "unknown_variable",
                f"variable '{node.id}' is not in the allowlist",
                "expression",
            )
        if node.id not in env:
            raise _Refusal(
                "unresolved_variable",
                f"variable '{node.id}' has no value; bind it or supply it in variables",
                "expression",
            )
        return env[node.id]
    if isinstance(node, ast.UnaryOp):
        value = _eval_expr(node.operand, env)
        if isinstance(node.op, ast.USub):
            return -value
        if isinstance(node.op, ast.UAdd):
            return value
        raise _Refusal("unsafe_expression", "only unary plus and minus are allowed", "expression")
    if isinstance(node, ast.BinOp):
        left = _eval_expr(node.left, env)
        right = _eval_expr(node.right, env)
        op = node.op
        if isinstance(op, ast.Add):
            return left + right
        if isinstance(op, ast.Sub):
            return left - right
        if isinstance(op, ast.Mult):
            return left * right
        if isinstance(op, ast.Div):
            if right == 0:
                raise _Refusal("division_by_zero", "division by zero", "expression")
            return left / right
        if isinstance(op, ast.FloorDiv):
            if right == 0:
                raise _Refusal("division_by_zero", "division by zero", "expression")
            return left // right
        if isinstance(op, ast.Mod):
            if right == 0:
                raise _Refusal("division_by_zero", "modulo by zero", "expression")
            return left % right
        if isinstance(op, ast.Pow):
            if right != right.to_integral_value():
                raise _Refusal("unsafe_expression", "exponent must be an integer", "expression")
            if abs(right) > 12:
                raise _Refusal("limit_exceeded", "exponent magnitude may not exceed 12", "expression")
            if left == 0 and right < 0:
                raise _Refusal("division_by_zero", "zero raised to a negative power", "expression")
            return left ** int(right)
        raise _Refusal("unsafe_expression", "operator is not allowed", "expression")
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _ALLOWED_FUNCS:
            raise _Refusal(
                "unsafe_expression",
                "only min, max, abs, round and sqrt calls are allowed",
                "expression",
            )
        if node.keywords:
            raise _Refusal("unsafe_expression", "keyword arguments are not allowed", "expression")
        if any(isinstance(arg, ast.Starred) for arg in node.args):
            raise _Refusal("unsafe_expression", "starred arguments are not allowed", "expression")
        args = [_eval_expr(arg, env) for arg in node.args]
        name = node.func.id
        if name == "sqrt":
            if len(args) != 1:
                raise _Refusal("unsafe_expression", "sqrt takes exactly one argument", "expression")
            if args[0] < 0:
                raise _Refusal("math_domain_error", "sqrt of a negative value", "expression")
            return args[0].sqrt()
        if name == "abs":
            if len(args) != 1:
                raise _Refusal("unsafe_expression", "abs takes exactly one argument", "expression")
            return abs(args[0])
        if name in ("min", "max"):
            if not args:
                raise _Refusal("unsafe_expression", f"{name} needs at least one argument", "expression")
            return min(args) if name == "min" else max(args)
        if len(args) == 1:
            return _q(args[0], 0)
        if len(args) == 2:
            digits = args[1]
            if digits != digits.to_integral_value() or digits < 0 or digits > 12:
                raise _Refusal(
                    "limit_exceeded",
                    "round digits must be an integer between 0 and 12",
                    "expression",
                )
            return _q(args[0], int(digits))
        raise _Refusal("unsafe_expression", "round takes one or two arguments", "expression")
    raise _Refusal(
        "unsafe_expression",
        f"expression element '{type(node).__name__}' is not allowed",
        "expression",
    )


# --------------------------------------------------------------------------- #
# state models
# --------------------------------------------------------------------------- #


class PatientProfile(BaseModel):
    patient_id: str = Field(description="Stable patient identifier.")
    full_name: str = Field(default="", description="Patient display name.")
    sex: Literal["F", "M"] = Field(description="Recorded sex; F applies the 0.85 Cockcroft-Gault factor.")
    date_of_birth: str = Field(description="ISO date of birth; age is derived on read.")
    height_cm: float = Field(description="Height in centimetres.")
    weight_kg: float = Field(description="Body weight in kilograms.")
    weight_basis: Literal["actual", "ideal", "adjusted"] = Field(
        default="actual", description="Weight basis recorded in every assessment snapshot."
    )
    payer_plan_id: Literal["PLN-PAC-PPO26"] = Field(description="Payer plan selecting the copay rule.")
    member_id: str = Field(description="Payer member identifier.")
    revision: int = Field(default=1, ge=1, description="Bumped on each biometrics correction.")
    updated_at: str = Field(description="UTC timestamp of the last accepted correction.")
    correction_reason: Optional[str] = Field(default=None, description="Reason for the latest revision.")


class LabObservation(BaseModel):
    observation_id: str = Field(description="Local observation identifier.")
    patient_id: str = Field(description="Patient identifier.")
    analyte: AnalyteName = Field(description="serum_creatinine or potassium.")
    value: float = Field(description="Decimal result in the analyte unit.")
    unit: str = Field(description="mg/dL for serum_creatinine; mEq/L for potassium.")
    specimen_id: str = Field(description="Specimen the result belongs to.")
    collected_at: str = Field(description="UTC collection instant.")
    resulted_at: str = Field(description="UTC result instant.")
    quality_flag: QualityFlag = Field(default="none", description="Specimen quality flag.")
    source_panel_ref: Optional[str] = Field(default=None, description="External lab packet reference.")
    entered_at: str = Field(description="UTC instant the row was recorded locally.")
    superseded_by: Optional[str] = Field(default=None, description="Replacement row when superseded.")


class AnalyteSnapshot(BaseModel):
    value: float = Field(description="Analyte value.")
    unit: str = Field(description="Analyte unit.")


class ExcludedSpecimen(BaseModel):
    specimen_id: str = Field(description="Excluded specimen identifier.")
    reason: QualityFlag = Field(description="Documented quality reason for exclusion.")
    analytes: Dict[str, AnalyteSnapshot] = Field(default_factory=dict, description="Snapshot of the excluded analytes.")


class SpecimenBasis(BaseModel):
    basis_id: str = Field(description="Basis identifier cited by assessments.")
    patient_id: str = Field(description="Patient identifier.")
    reportable_specimen_id: str = Field(description="The specimen pinned as reportable.")
    reportable_collected_at: str = Field(description="UTC collection instant of the reportable specimen.")
    analytes: Dict[str, AnalyteSnapshot] = Field(default_factory=dict, description="Reportable analyte snapshot.")
    excluded_specimens: List[ExcludedSpecimen] = Field(
        default_factory=list, description="Hemolyzed specimens excluded from the basis."
    )
    reconciled: bool = Field(default=False, description="True when the basis is reconciled.")
    staged_panel_ref: Optional[str] = Field(default=None, description="LabWorkspace staged panel reference.")
    pinned_at: str = Field(description="UTC instant the basis was pinned.")
    status: Literal["active", "retired"] = Field(default="active", description="active or retired.")
    retired_at: Optional[str] = Field(default=None, description="UTC instant of retirement.")
    retire_reason: Optional[Literal["new_basis_pinned", "source_observation_superseded"]] = Field(
        default=None, description="Why the basis was retired."
    )


class AbcThresholds(BaseModel):
    age_years: int = Field(default=80, description="Age threshold in completed years.")
    weight_kg: float = Field(default=60.0, description="Weight threshold in kilograms.")
    scr_mg_dl: float = Field(default=1.5, description="Serum creatinine threshold in mg/dL.")


class AbcCriteria(BaseModel):
    age_ge_80: bool = Field(description="Age criterion.")
    weight_le_60_kg: bool = Field(description="Weight criterion.")
    scr_ge_1_5_mg_dl: bool = Field(description="Serum creatinine criterion.")
    thresholds: AbcThresholds = Field(default_factory=AbcThresholds, description="Thresholds applied.")


class AssessmentInputs(BaseModel):
    patient_revision: int = Field(description="Patient profile revision snapshotted.")
    basis_id: str = Field(description="Pinned basis identifier.")
    reportable_specimen_id: str = Field(description="Reportable specimen identifier.")
    scr_mg_dl: float = Field(description="Serum creatinine used, mg/dL.")
    scr_source_date: str = Field(description="ISO date the creatinine belongs to.")
    potassium_meq_l: float = Field(description="Potassium used, mEq/L.")
    age_years: int = Field(description="Completed years at calculation.")
    sex: Literal["F", "M"] = Field(description="Recorded sex.")
    weight_kg: float = Field(description="Weight used, kg.")
    weight_basis: str = Field(description="Weight basis used.")
    height_cm: float = Field(description="Height used, cm.")


class AssessmentComputed(BaseModel):
    crcl_ml_min: float = Field(description="Cockcroft-Gault CrCl to one decimal.")
    crcl_exact: str = Field(description="Unrounded CrCl.")
    cg_formula_substituted: str = Field(description="Cockcroft-Gault with values substituted.")
    abc_criteria: AbcCriteria = Field(description="ABC criteria results.")
    abc_count: int = Field(description="Number of ABC criteria met.")
    bsa_m2: float = Field(description="Mosteller BSA to two decimals.")
    bsa_exact: str = Field(description="Unrounded BSA.")
    bmi_kg_m2: float = Field(description="BMI to one decimal.")
    bmi_exact: str = Field(description="Unrounded BMI.")
    creatinine_umol_l: int = Field(description="Serum creatinine in umol/L, whole number.")


class AssessmentRecommendation(BaseModel):
    strength_mg: float = Field(description="Recommended apixaban strength, mg.")
    frequency: Literal["BID"] = Field(default="BID", description="Dosing frequency.")
    days_supply: int = Field(description="Days of supply.")
    tablets_per_day: int = Field(description="Tablets per day.")
    quantity: int = Field(description="Tablet quantity for the supply.")
    band_reason: str = Field(description="Why the band was chosen, labelled clinic policy.")


class AssessmentPayer(BaseModel):
    wac_usd: float = Field(description="WAC benchmark in USD.")
    copay_pct: float = Field(description="Copay percentage of WAC.")
    copay_uncapped_usd: float = Field(description="Copay before the cap.")
    copay_cap_usd: float = Field(description="Cap applied per 30-day fill.")
    copay_usd: float = Field(description="Copay owed in USD.")


class AssessmentFlags(BaseModel):
    based_on_hemolyzed_specimen: bool = Field(description="True when the basis specimen is hemolyzed.")
    requires_reconciliation: bool = Field(description="True when the basis is not reconciled.")
    steady_state_caveat: Optional[str] = Field(default=None, description="Steady-state caveat text.")


class DosingAssessment(BaseModel):
    assessment_id: str = Field(description="Version identifier.")
    chain_id: str = Field(description="Identifier shared by the chain versions.")
    version: int = Field(description="Version number within the chain.")
    patient_id: str = Field(description="Patient identifier.")
    medication_id: Literal["MED-APIXABAN"] = Field(default="MED-APIXABAN", description="Medication identifier.")
    status: Literal["saved", "superseded", "voided"] = Field(default="saved", description="Version status.")
    supersedes_assessment_id: Optional[str] = Field(default=None, description="Prior version replaced.")
    superseded_by_assessment_id: Optional[str] = Field(default=None, description="Replacement version.")
    voided_reason: Optional[str] = Field(default=None, description="Reason when voided.")
    voided_at: Optional[str] = Field(default=None, description="UTC instant when voided.")
    created_at: str = Field(description="UTC instant the version was saved.")
    inputs: AssessmentInputs = Field(description="Input snapshot.")
    computed: AssessmentComputed = Field(description="Computed snapshot.")
    recommendation: AssessmentRecommendation = Field(description="Recommendation snapshot.")
    payer: AssessmentPayer = Field(description="Payer arithmetic snapshot.")
    flags: AssessmentFlags = Field(description="Clinical flags.")
    rationale_text: str = Field(description="Pharmacist narrative for this version.")


class RenalDoseRule(BaseModel):
    medication_id: str = Field(description="Medication identifier.")
    indication: str = Field(description="Indication the rule covers.")
    standard_regimen: str = Field(description="Standard regimen text.")
    reduced_regimen: str = Field(description="Reduced regimen text.")
    reduction_crcl_threshold_ml_min: float = Field(description="CrCl threshold driving reduction.")
    abc_criteria_thresholds: AbcThresholds = Field(default_factory=AbcThresholds, description="ABC thresholds.")
    abc_min_count: int = Field(description="ABC criteria count driving reduction.")
    provenance: str = Field(description="Rule provenance and label caveat.")


class CopayRule(BaseModel):
    payer_plan_id: str = Field(description="Payer plan identifier.")
    tier: str = Field(description="Benefit tier.")
    basis: str = Field(description="Pricing basis.")
    copay_pct: float = Field(description="Copay percentage.")
    cap_usd: float = Field(description="Copay cap in USD.")
    cap_period_days: int = Field(description="Cap period in days.")
    prior_auth_required: bool = Field(description="Whether prior authorization is required.")


class ClinicalCalcState(BaseModel):
    current_time: str = Field(default="2026-07-20T16:00:00+00:00", description="Clinic clock, UTC.")
    patients: Dict[str, PatientProfile] = Field(default_factory=dict, description="Patient profiles by id.")
    observations: Dict[str, LabObservation] = Field(default_factory=dict, description="Lab observations by id.")
    bases: Dict[str, SpecimenBasis] = Field(default_factory=dict, description="Specimen bases by id.")
    assessments: Dict[str, DosingAssessment] = Field(default_factory=dict, description="Dosing assessments by id.")
    renal_dose_rules: Dict[str, RenalDoseRule] = Field(default_factory=dict, description="Renal dose rules by medication.")
    copay_rules: Dict[str, CopayRule] = Field(default_factory=dict, description="Copay rules by payer plan.")
    observation_seq: int = Field(default=0, description="Last issued observation sequence.")
    basis_seq: int = Field(default=0, description="Last issued basis sequence.")
    chain_seq: int = Field(default=0, description="Last issued assessment chain sequence.")


AUTHORING_POLICY = {
    "seed": ["/patients", "/observations", "/renal_dose_rules", "/copay_rules"],
    "advance": ["/observations"],
    "protected": [
        "/current_time",
        "/patients/*/patient_id",
        "/observations/*/observation_id",
        "/bases",
        "/assessments",
        "/observation_seq",
        "/basis_seq",
        "/chain_seq",
    ],
    "collections": {
        "/patients": {"key": "patient_id"},
        "/observations": {"key": "observation_id", "counter": "/observation_seq", "counter_prefix": "LAB-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored fixture edits (paths are the host's job)."""
    patients = after.get("patients") or {}
    observations = after.get("observations") or {}
    bases = after.get("bases") or {}
    assessments = after.get("assessments") or {}

    for observation_id, observation in observations.items():
        patient_id = observation.get("patient_id")
        if patient_id not in patients:
            raise ValueError(
                f"observation {observation_id}: patient_id {patient_id!r} is not a registered patient; "
                f"accepted values are {sorted(patients)}"
            )
        analyte = observation.get("analyte")
        expected_unit = ANALYTE_UNITS.get(analyte)
        if expected_unit is None:
            raise ValueError(
                f"observation {observation_id}: analyte {analyte!r} must be serum_creatinine or potassium"
            )
        if observation.get("unit") != expected_unit:
            raise ValueError(
                f"observation {observation_id}: unit for {analyte} must be {expected_unit!r}, "
                f"got {observation.get('unit')!r}"
            )
        try:
            value = Decimal(str(observation.get("value")))
        except (ArithmeticError, ValueError):
            raise ValueError(f"observation {observation_id}: value must be a decimal number")
        if value <= 0:
            raise ValueError(f"observation {observation_id}: value must be positive, got {value}")

    active: Dict[tuple, str] = {}
    for observation_id, observation in observations.items():
        if observation.get("superseded_by"):
            continue
        key = (observation.get("patient_id"), observation.get("specimen_id"), observation.get("analyte"))
        if key in active:
            raise ValueError(
                f"observation {observation_id}: specimen {key[1]!r} already has an active "
                f"{key[2]} row ({active[key]}); supersede that row instead of duplicating it"
            )
        active[key] = observation_id

    for basis_id, basis in bases.items():
        if basis.get("patient_id") not in patients:
            raise ValueError(f"basis {basis_id}: patient_id {basis.get('patient_id')!r} is not a registered patient")
        reportable = basis.get("reportable_specimen_id")
        if not any(
            row.get("specimen_id") == reportable and not row.get("superseded_by")
            for row in observations.values()
        ):
            raise ValueError(f"basis {basis_id}: reportable specimen {reportable!r} has no active observation")

    for assessment_id, assessment in assessments.items():
        if assessment.get("patient_id") not in patients:
            raise ValueError(
                f"assessment {assessment_id}: patient_id {assessment.get('patient_id')!r} is not a registered patient"
            )
        basis_id = (assessment.get("inputs") or {}).get("basis_id")
        if basis_id not in bases:
            raise ValueError(f"assessment {assessment_id}: inputs.basis_id {basis_id!r} is not a recorded basis")


# --------------------------------------------------------------------------- #
# opening world
# --------------------------------------------------------------------------- #


def _seed_observation(
    observation_id: str,
    analyte: str,
    value: float,
    specimen_id: str,
    collected_at: str,
    resulted_at: str,
    quality_flag: str,
    entered_at: str,
    source_panel_ref: Optional[str] = None,
) -> LabObservation:
    return LabObservation(
        observation_id=observation_id,
        patient_id="PAT-2026-0418",
        analyte=analyte,
        value=value,
        unit=ANALYTE_UNITS[analyte],
        specimen_id=specimen_id,
        collected_at=collected_at,
        resulted_at=resulted_at,
        quality_flag=quality_flag,
        source_panel_ref=source_panel_ref,
        entered_at=entered_at,
        superseded_by=None,
    )


def _opening_world() -> dict:
    profile = PatientProfile(
        patient_id="PAT-2026-0418",
        full_name="Elena Vance",
        sex="F",
        date_of_birth="1958-03-14",
        height_cm=162.0,
        weight_kg=64.0,
        weight_basis="actual",
        payer_plan_id="PLN-PAC-PPO26",
        member_id="MBR-884120",
        revision=1,
        updated_at="2026-07-20T16:00:00+00:00",
        correction_reason=None,
    )
    observations = {
        "LAB-0001": _seed_observation(
            "LAB-0001",
            "serum_creatinine",
            1.32,
            "SPEC-2026-0410-BASE",
            "2026-04-10T15:00:00+00:00",
            "2026-04-10T16:30:00+00:00",
            "none",
            "2026-04-10T16:31:00+00:00",
        ),
        "LAB-0002": _seed_observation(
            "LAB-0002",
            "serum_creatinine",
            2.10,
            "SPEC-2026-0720-A",
            "2026-07-20T14:35:00+00:00",
            "2026-07-20T15:10:00+00:00",
            "hemolysis_mild",
            "2026-07-20T15:12:00+00:00",
        ),
        "LAB-0003": _seed_observation(
            "LAB-0003",
            "potassium",
            5.10,
            "SPEC-2026-0720-A",
            "2026-07-20T14:35:00+00:00",
            "2026-07-20T15:10:00+00:00",
            "hemolysis_mild",
            "2026-07-20T15:12:00+00:00",
        ),
        "LAB-0004": _seed_observation(
            "LAB-0004",
            "serum_creatinine",
            1.95,
            "SPEC-2026-0720-B",
            "2026-07-20T15:40:00+00:00",
            "2026-07-20T15:55:00+00:00",
            "none",
            "2026-07-20T15:57:00+00:00",
        ),
        "LAB-0005": _seed_observation(
            "LAB-0005",
            "potassium",
            4.70,
            "SPEC-2026-0720-B",
            "2026-07-20T15:40:00+00:00",
            "2026-07-20T15:55:00+00:00",
            "none",
            "2026-07-20T15:57:00+00:00",
        ),
    }
    renal_rules = {
        "MED-APIXABAN": RenalDoseRule(
            medication_id="MED-APIXABAN",
            indication="Nonvalvular atrial fibrillation, stroke prevention",
            standard_regimen="5.0 mg BID",
            reduced_regimen="2.5 mg BID",
            reduction_crcl_threshold_ml_min=30.0,
            abc_criteria_thresholds=AbcThresholds(),
            abc_min_count=2,
            provenance=(
                "Cascade Valley Specialty Clinic policy adaptation: reduce below a Cockcroft-Gault "
                "CrCl of 30.0 mL/min or when at least 2 of 3 ABC criteria are met. Stricter than, and "
                "not verbatim text of, the US Eliquis prescribing information AF criteria."
            ),
        )
    }
    copay_rules = {
        "PLN-PAC-PPO26": CopayRule(
            payer_plan_id="PLN-PAC-PPO26",
            tier="Tier-3 specialty",
            basis="WAC",
            copay_pct=0.2,
            cap_usd=75.0,
            cap_period_days=30,
            prior_auth_required=True,
        )
    }
    return {
        "current_time": "2026-07-20T16:00:00+00:00",
        "patients": {profile.patient_id: profile},
        "observations": observations,
        "bases": {},
        "assessments": {},
        "renal_dose_rules": renal_rules,
        "copay_rules": copay_rules,
        "observation_seq": 5,
        "basis_seq": 0,
        "chain_seq": 0,
    }


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #


class ClinicalCalc:
    """Clinical pharmacologist's quantitative dosing and biometrics engine."""

    def __init__(self, config: dict) -> None:
        merged = _opening_world()
        if config:
            merged.update(config)
        self.config = ClinicalCalcState(**merged)

    # -- plumbing ---------------------------------------------------------- #

    def _guard(self, fn, *args: object):
        try:
            return fn(*args)
        except _Refusal as exc:
            return exc.envelope()

    def _now(self) -> str:
        return _utc_str(_parse_dt(self.config.current_time, "current_time"))

    def _now_dt(self) -> datetime:
        return _parse_dt(self.config.current_time, "current_time")

    def _today_local(self) -> date:
        return self._now_dt().astimezone(LOCAL_TZ).date()

    def _profile(self, patient_id: object) -> PatientProfile:
        if not isinstance(patient_id, str):
            raise _Refusal("invalid_parameter", "patient_id must be a string", "patient_id")
        profile = self.config.patients.get(patient_id)
        if profile is None:
            raise _Refusal("not_found", "patient profile not found", "patient_id")
        return profile

    def _patient_view(self, profile: PatientProfile, reference: date) -> dict:
        dob = _parse_date_exact(profile.date_of_birth, "date_of_birth")
        return {
            "patient_id": profile.patient_id,
            "full_name": profile.full_name,
            "sex": profile.sex,
            "date_of_birth": profile.date_of_birth,
            "age_years": _completed_years(dob, reference),
            "reference_date": reference.isoformat(),
            "height_cm": profile.height_cm,
            "weight_kg": profile.weight_kg,
            "weight_basis": profile.weight_basis,
            "payer_plan_id": profile.payer_plan_id,
            "member_id": profile.member_id,
            "revision": profile.revision,
            "updated_at": _local_str(profile.updated_at),
            "correction_reason": profile.correction_reason,
        }

    def _obs_list(self, patient_id: str, analyte: Optional[str] = None) -> List[LabObservation]:
        rows = [
            row
            for row in self.config.observations.values()
            if row.patient_id == patient_id and row.superseded_by is None
        ]
        if analyte is not None:
            rows = [row for row in rows if row.analyte == analyte]
        rows.sort(key=lambda row: (_parse_dt(row.collected_at, "collected_at"), row.observation_id))
        return rows

    def _specimen_map(self, patient_id: str, specimen_id: str) -> Dict[str, LabObservation]:
        result: Dict[str, LabObservation] = {}
        for row in self._obs_list(patient_id):
            if row.specimen_id == specimen_id:
                result[row.analyte] = row
        return result

    def _active_basis(self, patient_id: str) -> Optional[SpecimenBasis]:
        rows = [
            basis
            for basis in self.config.bases.values()
            if basis.patient_id == patient_id and basis.status == "active"
        ]
        rows.sort(key=lambda basis: basis.basis_id)
        return rows[-1] if rows else None

    def _basis_view(self, basis: SpecimenBasis) -> dict:
        return {
            "basis_id": basis.basis_id,
            "patient_id": basis.patient_id,
            "reportable_specimen_id": basis.reportable_specimen_id,
            "reportable_collected_at": _local_str(basis.reportable_collected_at),
            "analytes": {
                name: {"value": snap.value, "unit": snap.unit} for name, snap in basis.analytes.items()
            },
            "excluded_specimens": [
                {
                    "specimen_id": item.specimen_id,
                    "reason": item.reason,
                    "analytes": {
                        name: {"value": snap.value, "unit": snap.unit }
                        for name, snap in item.analytes.items()
                    },
                }
                for item in basis.excluded_specimens
            ],
            "reconciled": basis.reconciled,
            "staged_panel_ref": basis.staged_panel_ref,
            "pinned_at": _local_str(basis.pinned_at),
            "status": basis.status,
            "retired_at": _local_str(basis.retired_at) if basis.retired_at else None,
            "retire_reason": basis.retire_reason,
        }

    def _basis_snapshot_ok(self, basis: SpecimenBasis) -> bool:
        rows = self._specimen_map(basis.patient_id, basis.reportable_specimen_id)
        for analyte in ("serum_creatinine", "potassium"):
            snapshot = basis.analytes.get(analyte)
            row = rows.get(analyte)
            if snapshot is None or row is None:
                return False
            if Decimal(str(snapshot.value)) != Decimal(str(row.value)):
                return False
            if snapshot.unit != row.unit:
                return False
        return True

    def _require_active_basis(self, patient_id: str, basis_id: object) -> SpecimenBasis:
        if not isinstance(basis_id, str):
            raise _Refusal("invalid_parameter", "basis_id must be a string", "basis_id")
        basis = self.config.bases.get(basis_id)
        if basis is None or basis.patient_id != patient_id:
            raise _Refusal("not_found", "specimen basis not found for this patient", "basis_id")
        if basis.status != "active":
            raise _Refusal(
                "precondition_failed",
                "basis is retired; pin an active basis before calculating a regimen",
                "basis_id",
            )
        if not self._basis_snapshot_ok(basis):
            raise _Refusal(
                "precondition_failed",
                "the pinned basis snapshot no longer matches its active observations; pin a current basis",
                "basis_id",
            )
        return basis

    def _steady_state_caveat(
        self,
        patient_id: str,
        scr: Decimal,
        source_dt: datetime,
        source_observation_id: Optional[str],
    ) -> Optional[str]:
        prior: Optional[LabObservation] = None
        for row in self._obs_list(patient_id, "serum_creatinine"):
            if source_observation_id is not None and row.observation_id == source_observation_id:
                continue
            if row.quality_flag != "none":
                continue
            if _parse_dt(row.collected_at, "collected_at") >= source_dt:
                continue
            prior = row
        if prior is None:
            return None
        previous = Decimal(str(prior.value))
        difference = scr - previous
        if difference == 0 or previous == 0:
            return None
        percent = difference / previous * Decimal(100)
        sign = "+" if difference > 0 else "-"
        return (
            "Cockcroft-Gault is a steady-state estimate; current SCr "
            f"{_num_str(_q(scr, 2))} mg/dL on {source_dt.astimezone(LOCAL_TZ).date().isoformat()} "
            f"differs from prior {_num_str(_q(previous, 2))} mg/dL on "
            f"{_local_date(prior.collected_at).isoformat()} by {sign}{_num_str(_q(abs(difference), 2))} "
            f"mg/dL ({sign}{_num_str(_q(abs(percent), 1))}%)."
        )

    def _resolve_creatinine(
        self,
        patient_id: str,
        basis_id: Optional[str],
        specimen_id: Optional[str],
        scr_mg_dl: Optional[float],
        scr_source_date: Optional[str],
    ) -> dict:
        provided = [item is not None for item in (basis_id, specimen_id, scr_mg_dl)]
        if sum(provided) != 1:
            raise _Refusal(
                "invalid_parameter",
                "exactly one creatinine source is required: basis_id, specimen_id or scr_mg_dl",
                "basis_id",
            )
        if basis_id is not None:
            if not isinstance(basis_id, str):
                raise _Refusal("invalid_parameter", "basis_id must be a string", "basis_id")
            basis = self.config.bases.get(basis_id)
            if basis is None or basis.patient_id != patient_id:
                raise _Refusal("not_found", "specimen basis not found for this patient", "basis_id")
            snapshot = basis.analytes.get("serum_creatinine")
            if snapshot is None:
                raise _Refusal("invalid_state", "basis has no serum creatinine snapshot", "basis_id")
            rows = self._specimen_map(patient_id, basis.reportable_specimen_id)
            observation = rows.get("serum_creatinine")
            source_dt = _parse_dt(basis.reportable_collected_at, "reportable_collected_at")
            return {
                "source_type": "basis",
                "basis": basis,
                "specimen_id": basis.reportable_specimen_id,
                "scr": Decimal(str(snapshot.value)),
                "source_date": source_dt.astimezone(LOCAL_TZ).date(),
                "source_dt": source_dt,
                "observation": observation,
            }
        if specimen_id is not None:
            if not isinstance(specimen_id, str):
                raise _Refusal("invalid_parameter", "specimen_id must be a string", "specimen_id")
            rows = self._specimen_map(patient_id, specimen_id)
            observation = rows.get("serum_creatinine")
            if observation is None:
                raise _Refusal(
                    "not_found",
                    "no active serum_creatinine observation exists for that specimen",
                    "specimen_id",
                )
            source_dt = _parse_dt(observation.collected_at, "collected_at")
            return {
                "source_type": "specimen",
                "basis": None,
                "specimen_id": specimen_id,
                "scr": Decimal(str(observation.value)),
                "source_date": source_dt.astimezone(LOCAL_TZ).date(),
                "source_dt": source_dt,
                "observation": observation,
            }
        scr = _to_dec(scr_mg_dl, "scr_mg_dl")
        if scr <= 0:
            raise _Refusal("invalid_parameter", "scr_mg_dl must be positive", "scr_mg_dl")
        if scr_source_date is None:
            raise _Refusal(
                "invalid_parameter",
                "scr_source_date is required when scr_mg_dl is supplied",
                "scr_source_date",
            )
        source_date = _parse_date_exact(scr_source_date, "scr_source_date")
        if source_date > self._today_local():
            raise _Refusal(
                "invalid_parameter",
                "scr_source_date must not be later than the current date in America/Los_Angeles",
                "scr_source_date",
            )
        source_dt = datetime.combine(source_date, time.min, tzinfo=LOCAL_TZ)
        return {
            "source_type": "explicit",
            "basis": None,
            "specimen_id": None,
            "scr": scr,
            "source_date": source_date,
            "source_dt": source_dt,
            "observation": None,
        }

    def _build_snapshot(self, profile: PatientProfile, basis: SpecimenBasis, days_supply: int) -> dict:
        today = self._today_local()
        age = _completed_years(_parse_date_exact(profile.date_of_birth, "date_of_birth"), today)
        height = Decimal(str(profile.height_cm))
        weight = Decimal(str(profile.weight_kg))
        scr = Decimal(str(basis.analytes["serum_creatinine"].value))
        potassium = Decimal(str(basis.analytes["potassium"].value))
        source_dt = _parse_dt(basis.reportable_collected_at, "reportable_collected_at")
        source_date = source_dt.astimezone(LOCAL_TZ).date()

        crcl_exact = ((Decimal(140) - Decimal(age)) * weight) / (Decimal(72) * scr)
        factor_text = "1.0"
        if profile.sex == "F":
            crcl_exact = crcl_exact * Decimal("0.85")
            factor_text = "0.85"
        crcl_1dp = _q(crcl_exact, 1)

        age_ge = age >= ABC_AGE_THRESHOLD
        weight_le = weight <= ABC_WEIGHT_THRESHOLD
        scr_ge = scr >= ABC_SCR_THRESHOLD
        abc_count = sum([age_ge, weight_le, scr_ge])
        reduced = crcl_exact < CRCL_REDUCTION_THRESHOLD or abc_count >= 2
        strength = 2.5 if reduced else 5.0

        if reduced:
            if crcl_exact < CRCL_REDUCTION_THRESHOLD:
                clause = f"Cockcroft-Gault CrCl {_num_str(crcl_1dp)} mL/min is < 30.0 mL/min"
            else:
                clause = f"ABC count {abc_count}/3 is >= 2"
            band_reason = (
                f"{BAND_REASON_PREFIX} 2.5 mg BID because {clause}; ABC count {abc_count}/3."
            )
        else:
            band_reason = (
                f"{BAND_REASON_PREFIX} 5.0 mg BID because Cockcroft-Gault CrCl "
                f"{_num_str(crcl_1dp)} mL/min is >= 30.0 mL/min and ABC count {abc_count}/3 is < 2."
            )

        rows = self._specimen_map(profile.patient_id, basis.reportable_specimen_id)
        hemolyzed = any(row.quality_flag in HEMOLYSIS_LABELS for row in rows.values())
        source_observation = rows.get("serum_creatinine")
        caveat = self._steady_state_caveat(
            profile.patient_id,
            scr,
            source_dt,
            source_observation.observation_id if source_observation else None,
        )

        bsa_exact = (height * weight / Decimal(3600)).sqrt()
        bmi_exact = weight / ((height / Decimal(100)) ** 2)
        creatinine_umol = int(_q(scr * CREATININE_UMOL_FACTOR, 0))

        fills = Decimal(days_supply) / Decimal(30)
        wac = _q(APIXABAN_WAC_PER_30D * fills, 2)
        cap = _q(APIXABAN_COPAY_CAP_PER_30D * fills, 2)
        uncapped = _q(wac * APIXABAN_COPAY_PCT, 2)
        copay = uncapped if uncapped < cap else cap
        tablets_per_day = 2

        return {
            "crcl_exact": crcl_exact,
            "crcl_ml_min": float(crcl_1dp),
            "reduced": reduced,
            "scr": scr,
            "inputs": {
                "patient_revision": profile.revision,
                "basis_id": basis.basis_id,
                "reportable_specimen_id": basis.reportable_specimen_id,
                "scr_mg_dl": float(scr),
                "scr_source_date": source_date.isoformat(),
                "potassium_meq_l": float(potassium),
                "age_years": age,
                "sex": profile.sex,
                "weight_kg": float(weight),
                "weight_basis": profile.weight_basis,
                "height_cm": float(height),
            },
            "computed": {
                "crcl_ml_min": float(crcl_1dp),
                "crcl_exact": _num_str(crcl_exact),
                "cg_formula_substituted": (
                    f"((140 - {age}) * {_num_str(weight)}) / (72 * {_num_str(scr)}) * {factor_text}"
                ),
                "abc_criteria": {
                    "age_ge_80": age_ge,
                    "weight_le_60_kg": weight_le,
                    "scr_ge_1_5_mg_dl": scr_ge,
                    "thresholds": {"age_years": ABC_AGE_THRESHOLD, "weight_kg": 60.0, "scr_mg_dl": 1.5},
                },
                "abc_count": abc_count,
                "bsa_m2": float(_q(bsa_exact, 2)),
                "bsa_exact": _num_str(bsa_exact),
                "bmi_kg_m2": float(_q(bmi_exact, 1)),
                "bmi_exact": _num_str(bmi_exact),
                "creatinine_umol_l": creatinine_umol,
            },
            "recommendation": {
                "strength_mg": strength,
                "frequency": "BID",
                "days_supply": days_supply,
                "tablets_per_day": tablets_per_day,
                "quantity": tablets_per_day * days_supply,
                "band_reason": band_reason,
            },
            "payer": {
                "wac_usd": float(wac),
                "copay_pct": 0.2,
                "copay_uncapped_usd": float(uncapped),
                "copay_cap_usd": float(cap),
                "copay_usd": float(copay),
            },
            "flags": {
                "based_on_hemolyzed_specimen": hemolyzed,
                "requires_reconciliation": not basis.reconciled,
                "steady_state_caveat": caveat,
            },
        }

    # -- assessment helpers ------------------------------------------------ #

    def _head(self, patient_id: str, medication_id: str) -> Optional[DosingAssessment]:
        heads = [
            row
            for row in self.config.assessments.values()
            if row.patient_id == patient_id
            and row.medication_id == medication_id
            and row.status == "saved"
        ]
        if not heads:
            return None
        heads.sort(key=lambda row: (row.chain_id, row.version))
        return heads[-1]

    def _assessment_view(self, assessment: DosingAssessment) -> dict:
        data = assessment.model_dump()
        data["created_at"] = _local_str(assessment.created_at)
        if assessment.voided_at:
            data["voided_at"] = _local_str(assessment.voided_at)
        return data

    def _chain_view(self, assessment: DosingAssessment) -> List[dict]:
        rows = [row for row in self.config.assessments.values() if row.chain_id == assessment.chain_id]
        rows.sort(key=lambda row: row.version)
        return [
            {
                "assessment_id": row.assessment_id,
                "version": row.version,
                "status": row.status,
                "created_at": _local_str(row.created_at),
                "superseded_by_assessment_id": row.superseded_by_assessment_id,
                "voided_reason": row.voided_reason,
            }
            for row in rows
        ]

    def _new_chain_no(self, patient_id: str, medication_id: str) -> int:
        taken = {row.chain_id for row in self.config.assessments.values()}
        number = self.config.chain_seq
        while True:
            number += 1
            chain_id = f"CH-{patient_id}-{medication_id}-{number}"
            if chain_id not in taken:
                self.config.chain_seq = number
                return number

    def _new_basis_id(self, patient_id: str) -> str:
        number = self.config.basis_seq
        while True:
            number += 1
            basis_id = f"BAS-{patient_id}-{number}"
            if basis_id not in self.config.bases:
                self.config.basis_seq = number
                return basis_id

    def _new_observation_id(self) -> str:
        number = self.config.observation_seq
        while True:
            number += 1
            observation_id = f"LAB-{number:04d}"
            if observation_id not in self.config.observations:
                self.config.observation_seq = number
                return observation_id

    def _obs_view(self, row: LabObservation) -> dict:
        return {
            "observation_id": row.observation_id,
            "patient_id": row.patient_id,
            "analyte": row.analyte,
            "value": row.value,
            "unit": row.unit,
            "specimen_id": row.specimen_id,
            "collected_at": _local_str(row.collected_at),
            "resulted_at": _local_str(row.resulted_at),
            "quality_flag": row.quality_flag,
            "source_panel_ref": row.source_panel_ref,
            "entered_at": _local_str(row.entered_at),
            "superseded_by": row.superseded_by,
        }

    def _medication_rule(self, medication_id: object) -> RenalDoseRule:
        if not isinstance(medication_id, str) or medication_id not in self.config.renal_dose_rules:
            raise _Refusal("not_found", "unknown medication", "medication_id")
        return self.config.renal_dose_rules[medication_id]

    # ------------------------------------------------------------------ #
    # tools: profile and lab series
    # ------------------------------------------------------------------ #

    @tool
    def get_patient_profile(self, patient_id: str, reference_date: Optional[str] = None) -> dict:
        """Read the patient biometrics and the derived age used by clearance, BSA and BMI calculations.

        Args:
            patient_id: Patient identifier; PAT-2026-0418 is the registered patient.
            reference_date: Optional ISO date (YYYY-MM-DD) at which to derive age; defaults to the current clinic date and may be neither later than it nor earlier than the date of birth.

        Returns:
            The profile with sex, date of birth, derived age_years, height_cm, weight_kg, weight_basis, payer plan, member id, revision and correction_reason.
        """
        return self._guard(self._get_patient_profile, patient_id, reference_date)

    def _get_patient_profile(self, patient_id: str, reference_date: Optional[str]) -> dict:
        profile = self._profile(patient_id)
        today = self._today_local()
        dob = _parse_date_exact(profile.date_of_birth, "date_of_birth")
        if reference_date is None:
            reference = today
        else:
            reference = _parse_date_exact(reference_date, "reference_date")
            if reference > today:
                raise _Refusal(
                    "invalid_parameter",
                    "reference_date must not be later than the current date in America/Los_Angeles",
                    "reference_date",
                )
            if reference < dob:
                raise _Refusal(
                    "invalid_parameter",
                    "reference_date must not be earlier than the date of birth",
                    "reference_date",
                )
        return self._patient_view(profile, reference)

    @tool
    def record_patient_biometrics(
        self,
        patient_id: str,
        sex: Literal["F", "M"],
        date_of_birth: str,
        height_cm: float,
        weight_kg: float,
        payer_plan_id: Literal["PLN-PAC-PPO26"],
        member_id: str,
        correction_reason: str,
    ) -> dict:
        """Record or correct the biometrics and payer identity every clearance and body-metric calculation uses.

        Args:
            patient_id: Patient identifier; must be PAT-2026-0418.
            sex: F or M; F applies the 0.85 Cockcroft-Gault factor.
            date_of_birth: ISO date (YYYY-MM-DD), not in the future and yielding age 0-120.
            height_cm: Height in centimetres, 50.0-250.0.
            weight_kg: Actual body weight in kilograms, 20.0-300.0.
            payer_plan_id: Payer plan; PLN-PAC-PPO26 carries the Tier-3 specialty copay rule.
            member_id: Payer member identifier; must be non-empty.
            correction_reason: Explanation stored with the revised profile; bumping revision leaves saved assessments pinned to the revision they snapshotted.

        Returns:
            The stored profile, the changed_fields list and revision_bumped; an unchanged submission returns an empty changed_fields list without bumping the revision.
        """
        return self._guard(
            self._record_patient_biometrics,
            patient_id,
            sex,
            date_of_birth,
            height_cm,
            weight_kg,
            payer_plan_id,
            member_id,
            correction_reason,
        )

    def _record_patient_biometrics(
        self,
        patient_id: str,
        sex: str,
        date_of_birth: str,
        height_cm: float,
        weight_kg: float,
        payer_plan_id: str,
        member_id: str,
        correction_reason: str,
    ) -> dict:
        profile = self._profile(patient_id)
        if sex not in ("F", "M"):
            raise _Refusal("invalid_parameter", "sex must be F or M", "sex")
        dob = _parse_date_exact(date_of_birth, "date_of_birth")
        today = self._today_local()
        if dob > today:
            raise _Refusal("invalid_parameter", "date_of_birth must not be in the future", "date_of_birth")
        if _completed_years(dob, today) > 120:
            raise _Refusal("invalid_parameter", "date_of_birth must not imply an age above 120 years", "date_of_birth")
        height = _to_dec(height_cm, "height_cm")
        weight = _to_dec(weight_kg, "weight_kg")
        if height < Decimal(50) or height > Decimal(250):
            raise _Refusal("invalid_parameter", "height_cm must be between 50.0 and 250.0", "height_cm")
        if weight < Decimal(20) or weight > Decimal(300):
            raise _Refusal("invalid_parameter", "weight_kg must be between 20.0 and 300.0", "weight_kg")
        if payer_plan_id not in self.config.copay_rules:
            raise _Refusal("invalid_parameter", "payer_plan_id is not a supported payer plan", "payer_plan_id")
        if not isinstance(member_id, str) or not member_id.strip():
            raise _Refusal("invalid_parameter", "member_id must be a non-empty string", "member_id")
        if not isinstance(correction_reason, str) or not correction_reason.strip():
            raise _Refusal("invalid_parameter", "correction_reason must be a non-empty string", "correction_reason")

        height_value = float(height)
        weight_value = float(weight)
        changed: List[str] = []
        if profile.sex != sex:
            changed.append("sex")
        if profile.date_of_birth != date_of_birth:
            changed.append("date_of_birth")
        if profile.height_cm != height_value:
            changed.append("height_cm")
        if profile.weight_kg != weight_value:
            changed.append("weight_kg")
        if profile.payer_plan_id != payer_plan_id:
            changed.append("payer_plan_id")
        if profile.member_id != member_id:
            changed.append("member_id")

        if not changed:
            return {
                "profile": self._patient_view(profile, today),
                "changed_fields": [],
                "revision_bumped": False,
            }

        profile.sex = sex
        profile.date_of_birth = date_of_birth
        profile.height_cm = height_value
        profile.weight_kg = weight_value
        profile.payer_plan_id = payer_plan_id
        profile.member_id = member_id
        profile.revision = profile.revision + 1
        profile.updated_at = self._now()
        profile.correction_reason = correction_reason
        return {
            "profile": self._patient_view(profile, today),
            "changed_fields": changed,
            "revision_bumped": True,
        }

    @tool
    def record_lab_observation(
        self,
        patient_id: str,
        analyte: Literal["serum_creatinine", "potassium"],
        value: float,
        unit: Literal["mg/dL", "mEq/L"],
        specimen_id: str,
        collected_at: str,
        quality_flag: QualityFlag = "none",
        resulted_at: Optional[str] = None,
        source_panel_ref: Optional[str] = None,
        supersedes_observation_id: Optional[str] = None,
    ) -> dict:
        """Append a creatinine or potassium result, or explicitly supersede an existing row.

        Args:
            patient_id: Patient identifier; must be PAT-2026-0418.
            analyte: serum_creatinine (unit mg/dL) or potassium (unit mEq/L).
            value: Positive decimal result in the analyte unit.
            unit: mg/dL for serum_creatinine or mEq/L for potassium.
            specimen_id: Specimen identifier; discover existing ids with list_lab_observations.
            collected_at: ISO 8601 collection instant with an offset; not after the current clinic time.
            quality_flag: none, hemolysis_mild, hemolysis_moderate or hemolysis_severe (default none).
            resulted_at: ISO 8601 result instant at or after collection and not after the current time; defaults to collected_at.
            source_panel_ref: Optional external lab packet reference retained for traceability.
            supersedes_observation_id: Active row being replaced; required to re-report the same specimen and analyte.

        Returns:
            The stored observation plus retired_basis_id, set when the superseded row was cited by the active specimen basis.
        """
        return self._guard(
            self._record_lab_observation,
            patient_id,
            analyte,
            value,
            unit,
            specimen_id,
            collected_at,
            quality_flag,
            resulted_at,
            source_panel_ref,
            supersedes_observation_id,
        )

    def _record_lab_observation(
        self,
        patient_id: str,
        analyte: str,
        value: float,
        unit: str,
        specimen_id: str,
        collected_at: str,
        quality_flag: Optional[str],
        resulted_at: Optional[str],
        source_panel_ref: Optional[str],
        supersedes_observation_id: Optional[str],
    ) -> dict:
        profile = self._profile(patient_id)
        expected_unit = ANALYTE_UNITS.get(analyte)
        if expected_unit is None:
            raise _Refusal("invalid_parameter", "analyte must be serum_creatinine or potassium", "analyte")
        if unit != expected_unit:
            raise _Refusal("invalid_parameter", f"unit for {analyte} must be '{expected_unit}'", "unit")
        if not isinstance(specimen_id, str):
            raise _Refusal("invalid_parameter", "specimen_id must be a string", "specimen_id")
        value_decimal = _to_dec(value, "value")
        if value_decimal <= 0:
            raise _Refusal("invalid_parameter", "value must be positive", "value")
        flag = "none" if quality_flag is None else quality_flag
        if flag not in QUALITY_FLAGS:
            raise _Refusal(
                "invalid_parameter",
                "quality_flag must be none, hemolysis_mild, hemolysis_moderate or hemolysis_severe",
                "quality_flag",
            )
        if source_panel_ref is not None and not isinstance(source_panel_ref, str):
            raise _Refusal("invalid_parameter", "source_panel_ref must be a string", "source_panel_ref")

        collected = _parse_dt(collected_at, "collected_at")
        now = self._now_dt()
        dob = _parse_date_exact(profile.date_of_birth, "date_of_birth")
        if collected > now:
            raise _Refusal("invalid_parameter", "collected_at must not be after the current clinic time", "collected_at")
        if collected.astimezone(LOCAL_TZ).date() < dob:
            raise _Refusal("invalid_parameter", "collected_at must not precede the date of birth", "collected_at")
        if resulted_at is None:
            resulted = collected
        else:
            resulted = _parse_dt(resulted_at, "resulted_at")
            if resulted < collected:
                raise _Refusal("invalid_parameter", "resulted_at must not precede collected_at", "resulted_at")
            if resulted > now:
                raise _Refusal("invalid_parameter", "resulted_at must not be after the current clinic time", "resulted_at")

        active = [row for row in self._obs_list(patient_id, analyte) if row.specimen_id == specimen_id]
        target: Optional[LabObservation] = None
        if supersedes_observation_id is not None:
            if not isinstance(supersedes_observation_id, str):
                raise _Refusal(
                    "invalid_parameter", "supersedes_observation_id must be a string", "supersedes_observation_id"
                )
            target = self.config.observations.get(supersedes_observation_id)
            if target is None or target.superseded_by is not None:
                raise _Refusal(
                    "not_found",
                    "supersedes_observation_id must name an active observation",
                    "supersedes_observation_id",
                )
            if target.patient_id != patient_id or target.analyte != analyte or target.specimen_id != specimen_id:
                raise _Refusal(
                    "invalid_parameter",
                    "the superseded observation must match the patient, analyte and specimen_id",
                    "supersedes_observation_id",
                )
            others = [row for row in active if row.observation_id != target.observation_id]
            if others:
                raise _Refusal(
                    "conflict",
                    "another active observation already exists for this specimen and analyte",
                    "supersedes_observation_id",
                )
        elif active:
            raise _Refusal(
                "conflict",
                "an active observation already exists for this specimen and analyte; supply supersedes_observation_id",
                "supersedes_observation_id",
            )

        observation_id = self._new_observation_id()
        observation = LabObservation(
            observation_id=observation_id,
            patient_id=patient_id,
            analyte=analyte,
            value=float(value_decimal),
            unit=unit,
            specimen_id=specimen_id,
            collected_at=_utc_str(collected),
            resulted_at=_utc_str(resulted),
            quality_flag=flag,
            source_panel_ref=source_panel_ref,
            entered_at=self._now(),
            superseded_by=None,
        )

        retired_basis_id: Optional[str] = None
        if target is not None:
            active_basis = self._active_basis(patient_id)
            if active_basis is not None:
                cited = active_basis.reportable_specimen_id == target.specimen_id or any(
                    item.specimen_id == target.specimen_id for item in active_basis.excluded_specimens
                )
            else:
                cited = False

        self.config.observations[observation_id] = observation
        if target is not None:
            target.superseded_by = observation_id
            if cited:
                active_basis.status = "retired"
                active_basis.retired_at = self._now()
                active_basis.retire_reason = "source_observation_superseded"
                retired_basis_id = active_basis.basis_id
        return {"observation": self._obs_view(observation), "retired_basis_id": retired_basis_id}

    @tool
    def list_lab_observations(
        self,
        patient_id: str,
        analyte: Optional[Literal["serum_creatinine", "potassium"]] = None,
        specimen_id: Optional[str] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        include_superseded: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List lab observations so specimen ids and quality flags are discoverable before pinning a basis.

        Args:
            patient_id: Patient identifier; must be PAT-2026-0418.
            analyte: Optional filter: serum_creatinine or potassium.
            specimen_id: Optional specimen identifier filter.
            from_date: Optional inclusive start date (YYYY-MM-DD) on collected_at in America/Los_Angeles.
            to_date: Optional inclusive end date (YYYY-MM-DD) on collected_at in America/Los_Angeles.
            include_superseded: Include inactive rows when true; defaults to false.
            limit: Page size, default 50, maximum 200.
            offset: Rows to skip, default 0.

        Returns:
            items sorted by collected_at then observation_id, each with value, unit, quality_flag and superseded_by, plus total, limit, offset and has_more.
        """
        return self._guard(
            self._list_lab_observations,
            patient_id,
            analyte,
            specimen_id,
            from_date,
            to_date,
            include_superseded,
            limit,
            offset,
        )

    def _list_lab_observations(
        self,
        patient_id: str,
        analyte: Optional[str],
        specimen_id: Optional[str],
        from_date: Optional[str],
        to_date: Optional[str],
        include_superseded: bool,
        limit: int,
        offset: int,
    ) -> dict:
        self._profile(patient_id)
        if analyte is not None and analyte not in ANALYTE_UNITS:
            raise _Refusal("invalid_parameter", "analyte must be serum_creatinine or potassium", "analyte")
        if specimen_id is not None and not isinstance(specimen_id, str):
            raise _Refusal("invalid_parameter", "specimen_id must be a string", "specimen_id")
        if not isinstance(include_superseded, bool):
            raise _Refusal("invalid_parameter", "include_superseded must be a boolean", "include_superseded")
        page_limit = _int_arg(limit, "limit")
        if page_limit < 1 or page_limit > 200:
            raise _Refusal("invalid_parameter", "limit must be between 1 and 200", "limit")
        page_offset = _int_arg(offset, "offset")
        if page_offset < 0:
            raise _Refusal("invalid_parameter", "offset must not be negative", "offset")
        start = _parse_date_exact(from_date, "from_date") if from_date is not None else None
        end = _parse_date_exact(to_date, "to_date") if to_date is not None else None
        if start is not None and end is not None and start > end:
            raise _Refusal("invalid_parameter", "from_date must not be later than to_date", "from_date")

        rows = [row for row in self.config.observations.values() if row.patient_id == patient_id]
        if not include_superseded:
            rows = [row for row in rows if row.superseded_by is None]
        if analyte is not None:
            rows = [row for row in rows if row.analyte == analyte]
        if specimen_id is not None:
            rows = [row for row in rows if row.specimen_id == specimen_id]
        if start is not None:
            rows = [row for row in rows if _local_date(row.collected_at) >= start]
        if end is not None:
            rows = [row for row in rows if _local_date(row.collected_at) <= end]
        rows.sort(key=lambda row: (_parse_dt(row.collected_at, "collected_at"), row.observation_id))

        total = len(rows)
        window = rows[page_offset : page_offset + page_limit]
        return {
            "items": [self._obs_view(row) for row in window],
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
            "has_more": page_offset + page_limit < total,
        }

    # ------------------------------------------------------------------ #
    # tools: specimen basis
    # ------------------------------------------------------------------ #

    @tool
    def pin_specimen_basis(
        self,
        patient_id: str,
        reportable_specimen_id: str,
        excluded_specimens: Optional[List[Dict[str, str]]] = None,
        staged_panel_ref: Optional[str] = None,
    ) -> dict:
        """Pin the reportable specimen that all later clearance, regimen and assessment work stands on.

        Args:
            patient_id: Patient identifier; must be PAT-2026-0418.
            reportable_specimen_id: Specimen to pin as reportable; it needs active creatinine and potassium rows with one consistent quality flag.
            excluded_specimens: Optional array of objects with specimen_id and reason (the hemolysis flag) for specimens excluded from the reportable basis.
            staged_panel_ref: Optional LabWorkspace staged-panel reference; refused for a hemolyzed reportable specimen and refused when already used for another patient.

        Returns:
            The new basis with its analyte snapshot and reconciled flag, plus retired_basis_id when an earlier active basis was retired by this pin.
        """
        return self._guard(
            self._pin_specimen_basis,
            patient_id,
            reportable_specimen_id,
            excluded_specimens,
            staged_panel_ref,
        )

    def _pin_specimen_basis(
        self,
        patient_id: str,
        reportable_specimen_id: str,
        excluded_specimens: Optional[List[Dict[str, str]]],
        staged_panel_ref: Optional[str],
    ) -> dict:
        self._profile(patient_id)
        if not isinstance(reportable_specimen_id, str):
            raise _Refusal(
                "invalid_parameter", "reportable_specimen_id must be a string", "reportable_specimen_id"
            )
        rows = self._specimen_map(patient_id, reportable_specimen_id)
        creatinine = rows.get("serum_creatinine")
        potassium = rows.get("potassium")
        if creatinine is None or potassium is None:
            raise _Refusal(
                "invalid_parameter",
                "the reportable specimen needs active serum_creatinine and potassium observations",
                "reportable_specimen_id",
            )
        if creatinine.quality_flag != potassium.quality_flag:
            raise _Refusal(
                "invalid_state",
                "the reportable specimen observations carry inconsistent quality flags",
                "reportable_specimen_id",
            )
        specimen_flag = creatinine.quality_flag
        if specimen_flag in HEMOLYSIS_LABELS and staged_panel_ref is not None:
            raise _Refusal(
                "invalid_parameter",
                "staged_panel_ref cannot be used to declare a hemolyzed specimen reportable",
                "staged_panel_ref",
            )
        if staged_panel_ref is not None:
            if not isinstance(staged_panel_ref, str):
                raise _Refusal("invalid_parameter", "staged_panel_ref must be a string", "staged_panel_ref")
            for existing in self.config.bases.values():
                if existing.staged_panel_ref == staged_panel_ref and existing.patient_id != patient_id:
                    raise _Refusal(
                        "conflict",
                        "staged_panel_ref is already attached to another patient",
                        "staged_panel_ref",
                    )

        excluded: List[ExcludedSpecimen] = []
        if excluded_specimens is not None:
            if not isinstance(excluded_specimens, list):
                raise _Refusal(
                    "invalid_parameter",
                    "excluded_specimens must be an array of {specimen_id, reason} objects",
                    "excluded_specimens",
                )
            seen: List[str] = []
            for item in excluded_specimens:
                if not isinstance(item, dict):
                    raise _Refusal(
                        "invalid_parameter",
                        "each excluded specimen must be an object with specimen_id and reason",
                        "excluded_specimens",
                    )
                excluded_id = item.get("specimen_id")
                reason = item.get("reason")
                if not isinstance(excluded_id, str) or not isinstance(reason, str):
                    raise _Refusal(
                        "invalid_parameter",
                        "each excluded specimen needs string specimen_id and reason",
                        "excluded_specimens",
                    )
                if excluded_id == reportable_specimen_id:
                    raise _Refusal(
                        "invalid_parameter",
                        "an excluded specimen cannot also be the reportable specimen",
                        "excluded_specimens",
                    )
                if excluded_id in seen:
                    raise _Refusal(
                        "invalid_parameter",
                        "the same specimen cannot be excluded twice",
                        "excluded_specimens",
                    )
                excluded_rows = self._specimen_map(patient_id, excluded_id)
                excluded_creatinine = excluded_rows.get("serum_creatinine")
                excluded_potassium = excluded_rows.get("potassium")
                if excluded_creatinine is None or excluded_potassium is None:
                    raise _Refusal(
                        "not_found",
                        f"excluded specimen {excluded_id} has no active creatinine and potassium observations",
                        "excluded_specimens",
                    )
                if excluded_creatinine.quality_flag not in HEMOLYSIS_LABELS:
                    raise _Refusal(
                        "invalid_parameter",
                        f"excluded specimen {excluded_id} does not carry a hemolysis flag",
                        "excluded_specimens",
                    )
                if excluded_potassium.quality_flag != excluded_creatinine.quality_flag:
                    raise _Refusal(
                        "invalid_state",
                        f"excluded specimen {excluded_id} carries inconsistent quality flags",
                        "excluded_specimens",
                    )
                if reason != excluded_creatinine.quality_flag:
                    raise _Refusal(
                        "invalid_parameter",
                        f"reason for {excluded_id} must equal its quality flag "
                        f"{excluded_creatinine.quality_flag}",
                        "excluded_specimens",
                    )
                seen.append(excluded_id)
                excluded.append(
                    ExcludedSpecimen(
                        specimen_id=excluded_id,
                        reason=reason,
                        analytes={
                            "serum_creatinine": AnalyteSnapshot(
                                value=excluded_creatinine.value, unit=excluded_creatinine.unit
                            ),
                            "potassium": AnalyteSnapshot(
                                value=excluded_potassium.value, unit=excluded_potassium.unit
                            ),
                        },
                    )
                )

        reconciled = specimen_flag == "none" and (staged_panel_ref is not None or bool(excluded))
        basis_id = self._new_basis_id(patient_id)
        basis = SpecimenBasis(
            basis_id=basis_id,
            patient_id=patient_id,
            reportable_specimen_id=reportable_specimen_id,
            reportable_collected_at=creatinine.collected_at,
            analytes={
                "serum_creatinine": AnalyteSnapshot(value=creatinine.value, unit=creatinine.unit),
                "potassium": AnalyteSnapshot(value=potassium.value, unit=potassium.unit),
            },
            excluded_specimens=excluded,
            reconciled=reconciled,
            staged_panel_ref=staged_panel_ref,
            pinned_at=self._now(),
            status="active",
            retired_at=None,
            retire_reason=None,
        )

        retired_basis_id: Optional[str] = None
        previous = self._active_basis(patient_id)
        self.config.bases[basis_id] = basis
        if previous is not None:
            previous.status = "retired"
            previous.retired_at = self._now()
            previous.retire_reason = "new_basis_pinned"
            retired_basis_id = previous.basis_id
        return {"basis": self._basis_view(basis), "retired_basis_id": retired_basis_id}

    @tool
    def get_specimen_basis(self, patient_id: str, basis_id: Optional[str] = None) -> dict:
        """Read the active or a historical specimen basis so a downstream reader can verify the pinned specimen.

        Args:
            patient_id: Patient identifier; must be PAT-2026-0418.
            basis_id: Optional basis identifier from pin_specimen_basis or an assessment; omit for the active basis.

        Returns:
            The basis with reportable specimen, analyte snapshot, excluded hemolyzed specimens, reconciled flag, staged panel reference and retirement details.
        """
        return self._guard(self._get_specimen_basis, patient_id, basis_id)

    def _get_specimen_basis(self, patient_id: str, basis_id: Optional[str]) -> dict:
        self._profile(patient_id)
        if basis_id is None:
            basis = self._active_basis(patient_id)
            if basis is None:
                raise _Refusal("not_found", "no active specimen basis exists for this patient", "basis_id")
            return self._basis_view(basis)
        if not isinstance(basis_id, str):
            raise _Refusal("invalid_parameter", "basis_id must be a string", "basis_id")
        basis = self.config.bases.get(basis_id)
        if basis is None or basis.patient_id != patient_id:
            raise _Refusal("not_found", "specimen basis not found for this patient", "basis_id")
        return self._basis_view(basis)

    # ------------------------------------------------------------------ #
    # tools: computation
    # ------------------------------------------------------------------ #

    @tool
    def compute_renal_clearance(
        self,
        patient_id: str,
        basis_id: Optional[str] = None,
        specimen_id: Optional[str] = None,
        scr_mg_dl: Optional[float] = None,
        scr_source_date: Optional[str] = None,
    ) -> dict:
        """Compute Cockcroft-Gault CrCl, the ABC criteria and reduced-band eligibility from exactly one creatinine source.

        Args:
            patient_id: Patient identifier; must be PAT-2026-0418.
            basis_id: Optional pinned basis id; its reportable creatinine snapshot is used.
            specimen_id: Optional specimen id; its active serum_creatinine observation is used.
            scr_mg_dl: Optional explicit creatinine in mg/dL for exploration; requires scr_source_date.
            scr_source_date: ISO date (YYYY-MM-DD) of the explicit creatinine; not later than the current clinic date.

        Returns:
            The substituted Cockcroft-Gault formula, unrounded and 1-decimal crcl_ml_min, the ABC criteria and abc_count, reduced_band_eligible and steady-state warnings.
        """
        return self._guard(
            self._compute_renal_clearance,
            patient_id,
            basis_id,
            specimen_id,
            scr_mg_dl,
            scr_source_date,
        )

    def _compute_renal_clearance(
        self,
        patient_id: str,
        basis_id: Optional[str],
        specimen_id: Optional[str],
        scr_mg_dl: Optional[float],
        scr_source_date: Optional[str],
    ) -> dict:
        profile = self._profile(patient_id)
        source = self._resolve_creatinine(patient_id, basis_id, specimen_id, scr_mg_dl, scr_source_date)
        age = _completed_years(
            _parse_date_exact(profile.date_of_birth, "date_of_birth"), self._today_local()
        )
        weight = Decimal(str(profile.weight_kg))
        scr = source["scr"]
        crcl_exact = ((Decimal(140) - Decimal(age)) * weight) / (Decimal(72) * scr)
        factor_text = "1.0"
        if profile.sex == "F":
            crcl_exact = crcl_exact * Decimal("0.85")
            factor_text = "0.85"
        age_ge = age >= ABC_AGE_THRESHOLD
        weight_le = weight <= ABC_WEIGHT_THRESHOLD
        scr_ge = scr >= ABC_SCR_THRESHOLD
        abc_count = sum([age_ge, weight_le, scr_ge])
        reduced = crcl_exact < CRCL_REDUCTION_THRESHOLD or abc_count >= 2
        observation = source["observation"]
        caveat = self._steady_state_caveat(
            patient_id,
            scr,
            source["source_dt"],
            observation.observation_id if observation is not None else None,
        )
        warnings = [caveat] if caveat else []
        basis = source["basis"]
        return {
            "patient_id": patient_id,
            "source_type": source["source_type"],
            "basis_id": basis.basis_id if basis is not None else None,
            "basis_status": basis.status if basis is not None else None,
            "specimen_id": source["specimen_id"],
            "scr_mg_dl": float(scr),
            "scr_source_date": source["source_date"].isoformat(),
            "age_years": age,
            "sex": profile.sex,
            "weight_kg": float(weight),
            "weight_basis": profile.weight_basis,
            "crcl_ml_min": float(_q(crcl_exact, 1)),
            "crcl_exact": _num_str(crcl_exact),
            "cg_formula_substituted": (
                f"((140 - {age}) * {_num_str(weight)}) / (72 * {_num_str(scr)}) * {factor_text}"
            ),
            "abc_criteria": {
                "age_ge_80": age_ge,
                "weight_le_60_kg": weight_le,
                "scr_ge_1_5_mg_dl": scr_ge,
                "thresholds": {"age_years": ABC_AGE_THRESHOLD, "weight_kg": 60.0, "scr_mg_dl": 1.5},
            },
            "abc_count": abc_count,
            "reduced_band_eligible": reduced,
            "warnings": warnings,
        }

    @tool
    def compute_body_metrics(self, patient_id: str) -> dict:
        """Compute Mosteller BSA, BMI and the BMI category from the stored patient biometrics.

        Args:
            patient_id: Patient identifier; must be PAT-2026-0418.

        Returns:
            bsa_m2 and bmi_kg_m2 with their unrounded strings, the BMI category, and the substituted BSA and BMI formulas.
        """
        return self._guard(self._compute_body_metrics, patient_id)

    def _compute_body_metrics(self, patient_id: str) -> dict:
        profile = self._profile(patient_id)
        height = Decimal(str(profile.height_cm))
        weight = Decimal(str(profile.weight_kg))
        if height <= 0 or weight <= 0:
            raise _Refusal("invalid_state", "stored height and weight must be positive", "patient_id")
        bsa_exact = (height * weight / Decimal(3600)).sqrt()
        bmi_exact = weight / ((height / Decimal(100)) ** 2)
        if bmi_exact < Decimal("18.5"):
            category = "underweight"
        elif bmi_exact < Decimal("25.0"):
            category = "normal"
        elif bmi_exact < Decimal("30.0"):
            category = "overweight"
        else:
            category = "obese"
        return {
            "patient_id": patient_id,
            "height_cm": profile.height_cm,
            "weight_kg": profile.weight_kg,
            "bsa_m2": float(_q(bsa_exact, 2)),
            "bsa_exact": _num_str(bsa_exact),
            "bmi_kg_m2": float(_q(bmi_exact, 1)),
            "bmi_exact": _num_str(bmi_exact),
            "bmi_category": category,
            "bsa_formula": f"sqrt({_num_str(height)} * {_num_str(weight)} / 3600)",
            "bmi_formula": (
                f"{_num_str(weight)} / ({_num_str(_q(height / Decimal(100), 2))} ^ 2)"
            ),
        }

    @tool
    def convert_clinical_units(
        self,
        value: float,
        from_unit: ClinicalUnit,
        to_unit: ClinicalUnit,
        analyte: Optional[Literal["serum_creatinine", "potassium"]] = None,
        concentration_mcg_per_ml: Optional[float] = None,
    ) -> dict:
        """Convert a clinical value inside the closed unit vocabulary using exact Decimal arithmetic.

        Args:
            value: Numeric value to convert; negative values are refused outside the temperature family.
            from_unit: One of mg/dL, umol/L, mEq/L, mmol/L, lb, kg, in, cm, C, F, mL/hr, mcg/min.
            to_unit: Target unit from the same vocabulary; the pair must belong to one conversion family.
            analyte: serum_creatinine for mg/dL<->umol/L; potassium for mEq/L<->mmol/L.
            concentration_mcg_per_ml: Positive concentration required for mL/hr <-> mcg/min.

        Returns:
            The exact result string, the rounded_result, rounding decimals, the factor and offset applied, and the substituted formula.
        """
        return self._guard(
            self._convert_clinical_units, value, from_unit, to_unit, analyte, concentration_mcg_per_ml
        )

    def _convert_clinical_units(
        self,
        value: float,
        from_unit: str,
        to_unit: str,
        analyte: Optional[str],
        concentration_mcg_per_ml: Optional[float],
    ) -> dict:
        amount = _to_dec(value, "value")
        if analyte is not None and analyte not in ANALYTE_UNITS:
            raise _Refusal(
                "invalid_parameter",
                "analyte must be serum_creatinine or potassium when supplied",
                "analyte",
            )
        if from_unit not in UNIT_VOCABULARY:
            raise _Refusal(
                "unsupported_conversion",
                "from_unit is not in the supported unit vocabulary",
                "from_unit",
            )
        if to_unit not in UNIT_VOCABULARY:
            raise _Refusal(
                "unsupported_conversion", "to_unit is not in the supported unit vocabulary", "to_unit"
            )
        if from_unit != "C" and from_unit != "F":
            if amount < 0:
                raise _Refusal("invalid_parameter", "value must not be negative", "value")

        if from_unit == to_unit:
            return {
                "value": float(amount),
                "from_unit": from_unit,
                "to_unit": to_unit,
                "analyte": analyte,
                "result": _num_str(amount),
                "rounded_result": _num_str(_q(amount, ROUNDING_BY_UNIT[to_unit])),
                "rounding": ROUNDING_BY_UNIT[to_unit],
                "factor": "1",
                "offset": "0",
                "formula": "value",
            }

        table = {
            ("mg/dL", "umol/L"): (CREATININE_UMOL_FACTOR, "serum_creatinine"),
            ("umol/L", "mg/dL"): (Decimal(1) / CREATININE_UMOL_FACTOR, "serum_creatinine"),
            ("mEq/L", "mmol/L"): (Decimal(1), "potassium"),
            ("mmol/L", "mEq/L"): (Decimal(1), "potassium"),
            ("lb", "kg"): (Decimal("0.45359237"), None),
            ("kg", "lb"): (Decimal(1) / Decimal("0.45359237"), None),
            ("in", "cm"): (Decimal("2.54"), None),
            ("cm", "in"): (Decimal(1) / Decimal("2.54"), None),
        }
        pair = (from_unit, to_unit)
        if pair in (("C", "F"), ("F", "C")):
            if from_unit == "C":
                result = amount * Decimal(9) / Decimal(5) + Decimal(32)
                formula = "value * 9/5 + 32"
                factor_text = "1.8"
                offset_text = "32"
            else:
                result = (amount - Decimal(32)) * Decimal(5) / Decimal(9)
                formula = "(value - 32) * 5/9"
                factor_text = "0.5555555555555555555555555556"
                offset_text = "-17.77777777777777777777777778"
            return {
                "value": float(amount),
                "from_unit": from_unit,
                "to_unit": to_unit,
                "analyte": analyte,
                "result": _num_str(result),
                "rounded_result": _num_str(_q(result, ROUNDING_BY_UNIT[to_unit])),
                "rounding": ROUNDING_BY_UNIT[to_unit],
                "factor": factor_text,
                "offset": offset_text,
                "formula": formula,
            }
        if pair in (("mL/hr", "mcg/min"), ("mcg/min", "mL/hr")):
            if concentration_mcg_per_ml is None:
                raise _Refusal(
                    "unsupported_conversion",
                    "mL/hr to mcg/min requires concentration_mcg_per_ml",
                    "concentration_mcg_per_ml",
                )
            concentration = _to_dec(concentration_mcg_per_ml, "concentration_mcg_per_ml")
            if concentration <= 0:
                raise _Refusal(
                    "invalid_parameter", "concentration_mcg_per_ml must be positive", "concentration_mcg_per_ml"
                )
            if from_unit == "mL/hr":
                result = amount * concentration / Decimal(60)
                formula = "value * concentration / 60"
            else:
                result = amount * Decimal(60) / concentration
                formula = "value * 60 / concentration"
            return {
                "value": float(amount),
                "from_unit": from_unit,
                "to_unit": to_unit,
                "analyte": analyte,
                "result": _num_str(result),
                "rounded_result": _num_str(_q(result, ROUNDING_BY_UNIT[to_unit])),
                "rounding": ROUNDING_BY_UNIT[to_unit],
                "factor": _num_str(concentration),
                "offset": "0",
                "formula": formula,
            }
        if pair not in table:
            raise _Refusal(
                "unsupported_conversion",
                f"conversion from {from_unit} to {to_unit} is not supported",
                "to_unit",
            )
        factor, required_analyte = table[pair]
        if required_analyte is not None and analyte != required_analyte:
            raise _Refusal(
                "unsupported_conversion",
                f"{from_unit} <-> {to_unit} requires analyte {required_analyte}",
                "analyte",
            )
        result = amount * factor
        return {
            "value": float(amount),
            "from_unit": from_unit,
            "to_unit": to_unit,
            "analyte": analyte,
            "result": _num_str(result),
            "rounded_result": _num_str(_q(result, ROUNDING_BY_UNIT[to_unit])),
            "rounding": ROUNDING_BY_UNIT[to_unit],
            "factor": _num_str(factor),
            "offset": "0",
            "formula": f"value * {_num_str(factor)}",
        }

    @tool
    def evaluate_clinical_formula(
        self,
        expression: str,
        variables: Optional[Dict[str, float]] = None,
        patient_id: Optional[str] = None,
        basis_id: Optional[str] = None,
    ) -> dict:
        """Evaluate a caller-supplied safe arithmetic expression at Decimal precision 28 with stored clinical bindings.

        Args:
            expression: Arithmetic expression, maximum 400 characters, integer literals only; calls limited to min, max, abs, round and sqrt.
            variables: Optional map of allowlisted names (age_years, weight_kg, height_cm, scr_mg_dl, potassium_meq_l, crcl_ml_min, bsa_m2, bmi_kg_m2) to numeric values.
            patient_id: Optional patient binding for age_years, weight_kg, height_cm, bsa_m2 and bmi_kg_m2.
            basis_id: Optional basis binding for scr_mg_dl, potassium_meq_l and crcl_ml_min; derives the patient when patient_id is omitted.

        Returns:
            The exact result string, the Decimal precision used and variables_used; stored bindings cannot be overridden by variables.
        """
        return self._guard(
            self._evaluate_clinical_formula, expression, variables, patient_id, basis_id
        )

    def _evaluate_clinical_formula(
        self,
        expression: str,
        variables: Optional[Dict[str, float]],
        patient_id: Optional[str],
        basis_id: Optional[str],
    ) -> dict:
        if not isinstance(expression, str) or not expression.strip():
            raise _Refusal("invalid_parameter", "expression must be a non-empty string", "expression")
        if len(expression) > 400:
            raise _Refusal("limit_exceeded", "expression must be at most 400 characters", "expression")
        try:
            tree = ast.parse(expression, mode="eval")
        except SyntaxError:
            raise _Refusal("syntax_error", "expression could not be parsed", "expression")
        if sum(1 for _ in ast.walk(tree)) > 200:
            raise _Refusal(
                "limit_exceeded", "expression is too complex; at most 200 syntax nodes are allowed", "expression"
            )

        stored: Dict[str, Decimal] = {}
        resolved_patient: Optional[str] = None
        basis: Optional[SpecimenBasis] = None
        if basis_id is not None:
            if not isinstance(basis_id, str):
                raise _Refusal("invalid_parameter", "basis_id must be a string", "basis_id")
            basis = self.config.bases.get(basis_id)
            if basis is None:
                raise _Refusal("not_found", "specimen basis not found", "basis_id")
            resolved_patient = basis.patient_id
            if patient_id is not None and patient_id != resolved_patient:
                raise _Refusal(
                    "invalid_parameter", "patient_id does not match the patient of that basis", "patient_id"
                )
        elif patient_id is not None:
            resolved_patient = patient_id

        if resolved_patient is not None:
            profile = self._profile(resolved_patient)
            age = _completed_years(
                _parse_date_exact(profile.date_of_birth, "date_of_birth"), self._today_local()
            )
            height = Decimal(str(profile.height_cm))
            weight = Decimal(str(profile.weight_kg))
            stored["age_years"] = Decimal(age)
            stored["weight_kg"] = weight
            stored["height_cm"] = height
            stored["bsa_m2"] = (height * weight / Decimal(3600)).sqrt()
            stored["bmi_kg_m2"] = weight / ((height / Decimal(100)) ** 2)
            if basis is not None:
                scr = Decimal(str(basis.analytes["serum_creatinine"].value))
                stored["scr_mg_dl"] = scr
                stored["potassium_meq_l"] = Decimal(str(basis.analytes["potassium"].value))
                crcl = ((Decimal(140) - Decimal(age)) * weight) / (Decimal(72) * scr)
                if profile.sex == "F":
                    crcl = crcl * Decimal("0.85")
                stored["crcl_ml_min"] = crcl

        environment = dict(stored)
        if variables is not None:
            if not isinstance(variables, dict):
                raise _Refusal("invalid_parameter", "variables must be an object", "variables")
            for name in sorted(variables):
                raw = variables[name]
                if not isinstance(name, str) or name not in FORMULA_VARIABLES:
                    raise _Refusal(
                        "unknown_variable", f"variable {name!r} is not in the allowlist", "variables"
                    )
                if name in stored:
                    raise _Refusal(
                        "invalid_parameter",
                        f"'{name}' is bound from stored data and cannot be overridden",
                        "variables",
                    )
                environment[name] = _to_dec(raw, f"variables.{name}")

        try:
            result = _eval_expr(tree, environment)
        except DecimalException:
            raise _Refusal("math_domain_error", "arithmetic failed for this expression", "expression")

        used = sorted({node.id for node in ast.walk(tree) if isinstance(node, ast.Name)})
        variables_used = {name: _num_str(environment[name]) for name in used if name in environment}
        return {
            "expression": expression,
            "result": _num_str(result),
            "precision": 28,
            "variables_used": variables_used,
        }

    @tool
    def compute_lab_statistics(
        self,
        patient_id: str,
        analyte: Literal["serum_creatinine", "potassium"],
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        specimen_ids: Optional[List[str]] = None,
    ) -> dict:
        """Compute deterministic statistics over the active, non-superseded lab series for one analyte.

        Args:
            patient_id: Patient identifier; must be PAT-2026-0418.
            analyte: serum_creatinine or potassium.
            from_date: Optional inclusive start date (YYYY-MM-DD) on collected_at in America/Los_Angeles.
            to_date: Optional inclusive end date (YYYY-MM-DD) on collected_at in America/Los_Angeles.
            specimen_ids: Optional non-empty array of specimen ids to include.

        Returns:
            count, min, max, mean, median, sample_sd, range, exact strings, the first and last points, absolute_change and percent_change from the first point, and points used.
        """
        return self._guard(
            self._compute_lab_statistics, patient_id, analyte, from_date, to_date, specimen_ids
        )

    def _compute_lab_statistics(
        self,
        patient_id: str,
        analyte: str,
        from_date: Optional[str],
        to_date: Optional[str],
        specimen_ids: Optional[List[str]],
    ) -> dict:
        self._profile(patient_id)
        if analyte not in ANALYTE_UNITS:
            raise _Refusal("invalid_parameter", "analyte must be serum_creatinine or potassium", "analyte")
        today = self._today_local()
        start = _parse_date_exact(from_date, "from_date") if from_date is not None else None
        end = _parse_date_exact(to_date, "to_date") if to_date is not None else None
        if start is not None and start > today:
            raise _Refusal(
                "invalid_parameter",
                "from_date must not be later than the current date in America/Los_Angeles",
                "from_date",
            )
        if end is not None and end > today:
            raise _Refusal(
                "invalid_parameter",
                "to_date must not be later than the current date in America/Los_Angeles",
                "to_date",
            )
        if start is not None and end is not None and start > end:
            raise _Refusal("invalid_parameter", "from_date must not be later than to_date", "from_date")

        rows = self._obs_list(patient_id, analyte)
        if start is not None:
            rows = [row for row in rows if _local_date(row.collected_at) >= start]
        if end is not None:
            rows = [row for row in rows if _local_date(row.collected_at) <= end]
        if specimen_ids is not None:
            if not isinstance(specimen_ids, list) or not specimen_ids:
                raise _Refusal(
                    "invalid_parameter", "specimen_ids must be a non-empty array", "specimen_ids"
                )
            for specimen in specimen_ids:
                if not isinstance(specimen, str):
                    raise _Refusal(
                        "invalid_parameter", "specimen_ids must contain strings", "specimen_ids"
                    )
                if not any(row.specimen_id == specimen for row in rows):
                    raise _Refusal(
                        "no_data",
                        f"specimen {specimen} has no active {analyte} observation in the requested window",
                        "specimen_ids",
                    )
            rows = [row for row in rows if row.specimen_id in specimen_ids]
        if not rows:
            raise _Refusal("no_data", "no active observations match the requested filters", "specimen_ids")
        units = {row.unit for row in rows}
        if len(units) > 1:
            raise _Refusal("mixed_units", "the selected observations use different units", "analyte")

        values = [Decimal(str(row.value)) for row in rows]
        count = len(values)
        total = sum(values)
        mean = total / Decimal(count)
        ordered = sorted(values)
        if count % 2 == 1:
            median = ordered[count // 2]
        else:
            median = (ordered[count // 2 - 1] + ordered[count // 2]) / Decimal(2)
        if count >= 2:
            deviations = sum((value - mean) ** 2 for value in values)
            sample_sd: Optional[Decimal] = (deviations / Decimal(count - 1)).sqrt()
        else:
            sample_sd = None
        minimum = ordered[0]
        maximum = ordered[-1]
        span = maximum - minimum
        first = rows[0]
        last = rows[-1]
        first_value = Decimal(str(first.value))
        absolute_change = Decimal(str(last.value)) - first_value
        percent_change = (absolute_change / first_value * Decimal(100)) if first_value != 0 else None

        places = 2 if analyte == "serum_creatinine" else 1
        exact = {
            "min": _num_str(minimum),
            "max": _num_str(maximum),
            "mean": _num_str(mean),
            "median": _num_str(median),
            "sample_sd": _num_str(sample_sd) if sample_sd is not None else None,
            "range": _num_str(span),
            "absolute_change": _num_str(absolute_change),
            "percent_change": _num_str(percent_change) if percent_change is not None else None,
        }
        return {
            "patient_id": patient_id,
            "analyte": analyte,
            "unit": rows[0].unit,
            "count": count,
            "min": float(_q(minimum, places)),
            "max": float(_q(maximum, places)),
            "mean": float(_q(mean, places)),
            "median": float(_q(median, places)),
            "sample_sd": float(_q(sample_sd, places)) if sample_sd is not None else None,
            "range": float(_q(span, places)),
            "exact": exact,
            "first": {
                "observation_id": first.observation_id,
                "specimen_id": first.specimen_id,
                "value": first.value,
                "unit": first.unit,
                "collected_at": _local_str(first.collected_at),
            },
            "last": {
                "observation_id": last.observation_id,
                "specimen_id": last.specimen_id,
                "value": last.value,
                "unit": last.unit,
                "collected_at": _local_str(last.collected_at),
            },
            "absolute_change": float(_q(absolute_change, places)),
            "percent_change": float(_q(percent_change, 1)) if percent_change is not None else None,
            "points": [
                {
                    "observation_id": row.observation_id,
                    "specimen_id": row.specimen_id,
                    "value": row.value,
                    "unit": row.unit,
                    "collected_at": _local_str(row.collected_at),
                    "quality_flag": row.quality_flag,
                }
                for row in rows
            ],
        }

    # ------------------------------------------------------------------ #
    # tools: regimen preview and versioned assessments
    # ------------------------------------------------------------------ #

    @tool
    def calculate_regimen_dose(
        self,
        patient_id: str,
        medication_id: Literal["MED-APIXABAN"],
        basis_id: str,
        days_supply: int = 30,
    ) -> dict:
        """Preview the apixaban band, quantity and payer arithmetic from an active pinned basis without saving anything.

        Args:
            patient_id: Patient identifier; must be PAT-2026-0418.
            medication_id: Must be MED-APIXABAN.
            basis_id: Active specimen basis id from pin_specimen_basis or get_specimen_basis.
            days_supply: 30, 60 or 90; defaults to 30.

        Returns:
            The recomputed CrCl and ABC count, strength_mg and band_reason (clinic policy, not FDA label), quantity, WAC, copay arithmetic, prior-auth flag and hemolysis/reconciliation/steady-state flags.
        """
        return self._guard(
            self._calculate_regimen_dose, patient_id, medication_id, basis_id, days_supply
        )

    def _calculate_regimen_dose(
        self,
        patient_id: str,
        medication_id: str,
        basis_id: str,
        days_supply: int,
    ) -> dict:
        profile = self._profile(patient_id)
        self._medication_rule(medication_id)
        supply = _validate_days_supply(days_supply)
        basis = self._require_active_basis(patient_id, basis_id)
        snapshot = self._build_snapshot(profile, basis, supply)
        return {
            "patient_id": patient_id,
            "medication_id": medication_id,
            "basis_id": basis.basis_id,
            "reportable_specimen_id": basis.reportable_specimen_id,
            "crcl_ml_min": snapshot["crcl_ml_min"],
            "crcl_exact": snapshot["computed"]["crcl_exact"],
            "abc_count": snapshot["computed"]["abc_count"],
            "strength_mg": snapshot["recommendation"]["strength_mg"],
            "frequency": snapshot["recommendation"]["frequency"],
            "days_supply": supply,
            "tablets_per_day": snapshot["recommendation"]["tablets_per_day"],
            "quantity": snapshot["recommendation"]["quantity"],
            "band_reason": snapshot["recommendation"]["band_reason"],
            "wac_usd": snapshot["payer"]["wac_usd"],
            "copay_pct": snapshot["payer"]["copay_pct"],
            "copay_uncapped_usd": snapshot["payer"]["copay_uncapped_usd"],
            "copay_cap_usd": snapshot["payer"]["copay_cap_usd"],
            "copay_usd": snapshot["payer"]["copay_usd"],
            "requires_prior_authorization": True,
            "based_on_hemolyzed_specimen": snapshot["flags"]["based_on_hemolyzed_specimen"],
            "requires_reconciliation": snapshot["flags"]["requires_reconciliation"],
            "steady_state_caveat": snapshot["flags"]["steady_state_caveat"],
        }

    @tool
    def save_dosing_assessment(
        self,
        patient_id: str,
        medication_id: Literal["MED-APIXABAN"],
        basis_id: str,
        rationale_text: str,
        days_supply: int = 30,
    ) -> dict:
        """Persist a server-authoritative, versioned dosing assessment from an active pinned basis.

        Args:
            patient_id: Patient identifier; must be PAT-2026-0418.
            medication_id: Must be MED-APIXABAN.
            basis_id: Active specimen basis id; the whole snapshot is recomputed from it and the stored profile.
            rationale_text: Pharmacist rationale for this version, 1-2000 characters.
            days_supply: 30, 60 or 90; defaults to 30.

        Returns:
            The saved assessment snapshot with inputs, computed values, recommendation, payer arithmetic and flags, plus current_id and the chain listing; strength, quantity and copay are never caller-supplied.
        """
        return self._guard(
            self._save_dosing_assessment,
            patient_id,
            medication_id,
            basis_id,
            rationale_text,
            days_supply,
        )

    def _save_dosing_assessment(
        self,
        patient_id: str,
        medication_id: str,
        basis_id: str,
        rationale_text: str,
        days_supply: int,
    ) -> dict:
        profile = self._profile(patient_id)
        self._medication_rule(medication_id)
        supply = _validate_days_supply(days_supply)
        if not isinstance(rationale_text, str) or not rationale_text.strip():
            raise _Refusal(
                "invalid_parameter", "rationale_text must be 1-2000 characters", "rationale_text"
            )
        if len(rationale_text) > 2000:
            raise _Refusal(
                "invalid_parameter", "rationale_text must be 1-2000 characters", "rationale_text"
            )
        basis = self._require_active_basis(patient_id, basis_id)
        if self._head(patient_id, medication_id) is not None:
            raise _Refusal(
                "conflict",
                "a saved assessment head already exists; use supersede_dosing_assessment",
                "basis_id",
            )
        snapshot = self._build_snapshot(profile, basis, supply)
        chain_no = self._new_chain_no(patient_id, medication_id)
        chain_id = f"CH-{patient_id}-{medication_id}-{chain_no}"
        assessment_id = f"DA-{patient_id}-{medication_id}-C{chain_no}-V1"
        assessment = DosingAssessment(
            assessment_id=assessment_id,
            chain_id=chain_id,
            version=1,
            patient_id=patient_id,
            medication_id=medication_id,
            status="saved",
            created_at=self._now(),
            inputs=AssessmentInputs(**snapshot["inputs"]),
            computed=AssessmentComputed(**snapshot["computed"]),
            recommendation=AssessmentRecommendation(**snapshot["recommendation"]),
            payer=AssessmentPayer(**snapshot["payer"]),
            flags=AssessmentFlags(**snapshot["flags"]),
            rationale_text=rationale_text,
        )
        self.config.assessments[assessment_id] = assessment
        return {
            "assessment": self._assessment_view(assessment),
            "current_id": assessment_id,
            "chain": self._chain_view(assessment),
        }

    @tool
    def supersede_dosing_assessment(self, assessment_id: str, new_basis_id: str, reason: str) -> dict:
        """Create the next immutable assessment version on a different active basis or after a biometrics correction.

        Args:
            assessment_id: The current saved head assessment id.
            new_basis_id: Active basis for the new version; it may equal the old basis only when the patient profile revision has changed since the old snapshot.
            reason: Required reason recorded as the new version's rationale.

        Returns:
            The new assessment, current_id, the chain listing and superseded_assessment_id; the previous version remains readable with status superseded.
        """
        return self._guard(self._supersede_dosing_assessment, assessment_id, new_basis_id, reason)

    def _supersede_dosing_assessment(
        self, assessment_id: str, new_basis_id: str, reason: str
    ) -> dict:
        if not isinstance(assessment_id, str):
            raise _Refusal("invalid_parameter", "assessment_id must be a string", "assessment_id")
        previous = self.config.assessments.get(assessment_id)
        if previous is None:
            raise _Refusal("not_found", "dosing assessment not found", "assessment_id")
        if previous.status != "saved":
            raise _Refusal(
                "invalid_state", "assessment is not the current saved head", "assessment_id"
            )
        head = self._head(previous.patient_id, previous.medication_id)
        if head is None or head.assessment_id != previous.assessment_id:
            raise _Refusal(
                "invalid_state", "assessment is not the current saved head", "assessment_id"
            )
        if not isinstance(reason, str) or not reason.strip():
            raise _Refusal("invalid_parameter", "reason must be a non-empty string", "reason")
        if len(reason) > 2000:
            raise _Refusal("invalid_parameter", "reason must be at most 2000 characters", "reason")
        profile = self._profile(previous.patient_id)
        if not isinstance(new_basis_id, str):
            raise _Refusal("invalid_parameter", "new_basis_id must be a string", "new_basis_id")
        if new_basis_id == previous.inputs.basis_id and profile.revision == previous.inputs.patient_revision:
            raise _Refusal(
                "invalid_parameter",
                "new_basis_id must differ from the current basis unless the patient biometrics revision changed",
                "new_basis_id",
            )
        basis = self._require_active_basis(previous.patient_id, new_basis_id)
        supply = previous.recommendation.days_supply
        snapshot = self._build_snapshot(profile, basis, supply)

        chain_no = int(previous.chain_id.rsplit("-", 1)[1])
        version = previous.version + 1
        assessment_id_new = f"DA-{previous.patient_id}-{previous.medication_id}-C{chain_no}-V{version}"
        if assessment_id_new in self.config.assessments:
            raise _Refusal(
                "conflict", "the next version identifier is already in use", "assessment_id"
            )
        new_assessment = DosingAssessment(
            assessment_id=assessment_id_new,
            chain_id=previous.chain_id,
            version=version,
            patient_id=previous.patient_id,
            medication_id=previous.medication_id,
            status="saved",
            supersedes_assessment_id=previous.assessment_id,
            created_at=self._now(),
            inputs=AssessmentInputs(**snapshot["inputs"]),
            computed=AssessmentComputed(**snapshot["computed"]),
            recommendation=AssessmentRecommendation(**snapshot["recommendation"]),
            payer=AssessmentPayer(**snapshot["payer"]),
            flags=AssessmentFlags(**snapshot["flags"]),
            rationale_text=reason,
        )
        previous.status = "superseded"
        previous.superseded_by_assessment_id = assessment_id_new
        self.config.assessments[assessment_id_new] = new_assessment
        return {
            "assessment": self._assessment_view(new_assessment),
            "current_id": assessment_id_new,
            "chain": self._chain_view(new_assessment),
            "superseded_assessment_id": previous.assessment_id,
        }

    @tool
    def void_dosing_assessment(self, assessment_id: str, reason: str) -> dict:
        """Terminally void the current assessment head, keeping the version readable for audit.

        Args:
            assessment_id: The current saved head assessment id.
            reason: Required reason stored with the voided version.

        Returns:
            The voided assessment with voided_reason and voided_at, current_id (null once voided) and the chain listing; a later save starts a fresh chain at version 1.
        """
        return self._guard(self._void_dosing_assessment, assessment_id, reason)

    def _void_dosing_assessment(self, assessment_id: str, reason: str) -> dict:
        if not isinstance(assessment_id, str):
            raise _Refusal("invalid_parameter", "assessment_id must be a string", "assessment_id")
        previous = self.config.assessments.get(assessment_id)
        if previous is None:
            raise _Refusal("not_found", "dosing assessment not found", "assessment_id")
        if previous.status != "saved":
            raise _Refusal(
                "invalid_state", "only a current saved head can be voided", "assessment_id"
            )
        head = self._head(previous.patient_id, previous.medication_id)
        if head is None or head.assessment_id != previous.assessment_id:
            raise _Refusal(
                "invalid_state", "only a current saved head can be voided", "assessment_id"
            )
        if not isinstance(reason, str) or not reason.strip():
            raise _Refusal("invalid_parameter", "reason must be a non-empty string", "reason")
        previous.status = "voided"
        previous.voided_reason = reason
        previous.voided_at = self._now()
        head_after = self._head(previous.patient_id, previous.medication_id)
        return {
            "assessment": self._assessment_view(previous),
            "current_id": head_after.assessment_id if head_after is not None else None,
            "chain": self._chain_view(previous),
        }

    @tool
    def get_dosing_assessment(
        self,
        patient_id: str,
        medication_id: Literal["MED-APIXABAN"],
        assessment_id: Optional[str] = None,
    ) -> dict:
        """Read one assessment version with its lineage, the current head pointer and the staleness of its basis.

        Args:
            patient_id: Patient identifier; must be PAT-2026-0418.
            medication_id: Must be MED-APIXABAN.
            assessment_id: Optional version id; omit for the current saved head.

        Returns:
            The full assessment snapshot with lineage, current_id, basis_status, stale with stale_reasons, and the chain listing of every version.
        """
        return self._guard(self._get_dosing_assessment, patient_id, medication_id, assessment_id)

    def _get_dosing_assessment(
        self, patient_id: str, medication_id: str, assessment_id: Optional[str]
    ) -> dict:
        profile = self._profile(patient_id)
        self._medication_rule(medication_id)
        if assessment_id is not None:
            if not isinstance(assessment_id, str):
                raise _Refusal("invalid_parameter", "assessment_id must be a string", "assessment_id")
            assessment = self.config.assessments.get(assessment_id)
            if (
                assessment is None
                or assessment.patient_id != patient_id
                or assessment.medication_id != medication_id
            ):
                raise _Refusal(
                    "not_found",
                    "dosing assessment not found for this patient and medication",
                    "assessment_id",
                )
        else:
            head = self._head(patient_id, medication_id)
            if head is None:
                raise _Refusal(
                    "not_found",
                    "no dosing assessment exists for this patient and medication",
                    "assessment_id",
                )
            assessment = head

        basis = self.config.bases.get(assessment.inputs.basis_id)
        stale_reasons: List[str] = []
        if basis is None:
            basis_status = "missing"
            stale_reasons.append("basis_missing")
        else:
            basis_status = basis.status
            if basis.status != "active":
                stale_reasons.append("basis_retired")
            if not self._basis_snapshot_ok(basis):
                stale_reasons.append("basis_snapshot_mismatch")
        if assessment.inputs.patient_revision != profile.revision:
            stale_reasons.append("patient_profile_revision_changed")
        current = self._head(patient_id, medication_id)
        return {
            "assessment": self._assessment_view(assessment),
            "current_id": current.assessment_id if current is not None else None,
            "basis_status": basis_status,
            "stale": bool(stale_reasons),
            "stale_reasons": stale_reasons,
            "chain": self._chain_view(assessment),
        }


DATABASE_SCHEMA = [
    PatientProfile,
    LabObservation,
    AnalyteSnapshot,
    ExcludedSpecimen,
    SpecimenBasis,
    AbcThresholds,
    AbcCriteria,
    AssessmentInputs,
    AssessmentComputed,
    AssessmentRecommendation,
    AssessmentPayer,
    AssessmentFlags,
    DosingAssessment,
    RenalDoseRule,
    CopayRule,
    ClinicalCalcState,
]

TOOL_CLASS = ClinicalCalc

