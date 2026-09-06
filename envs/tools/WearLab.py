"""WearLab: a simulated cosmetic wear-testing laboratory.

The environment runs 12-hour clinical wear studies for lipsticks and liquid
foundations across a cohort of human panelists. The coordinator advances
through timed T0-T12 checkpoints, captures standardized images, tissue
transfer documentation, CIELAB colorimetry, VAS diaries, and blinded expert
grades, then generates a COLIPA-structured product review whose claims are
scored against hidden product wear parameters.
"""

import math
import random
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data / constants
# ---------------------------------------------------------------------------

CHECKPOINT_OFFSETS = {
    "T0": 0.0, "T2": 2.0, "T4": 4.0, "T6": 6.0,
    "T8": 8.0, "T10": 10.0, "T12": 12.0,
}

ALLOWED_SITES = ["cheek_left", "cheek_right", "forehead", "lower_lip", "upper_lip"]

ALLOWED_EVENTS = ["hot_beverage", "meal_dry", "meal_oily", "snack", "exercise", "face_touch"]

# Fractional pigment removed by each mechanical event (before film-strength scaling).
EVENT_REMOVAL = {
    "hot_beverage": 0.04,
    "meal_dry": 0.09,
    "meal_oily": 0.18,
    "snack": 0.05,
    "exercise": 0.07,
    "face_touch": 0.02,
}

EVENT_NOTES = {
    "hot_beverage": "hot beverage will remove some pigment and slightly accelerate oxidation",
    "meal_dry": "dry meal will remove pigment and slightly accelerate oxidation",
    "meal_oily": "oily meal will remove the most pigment and accelerate oxidation",
    "snack": "snack will lightly remove pigment",
    "exercise": "exercise increases sebum contact and removes pigment",
    "face_touch": "face touching lightly removes pigment",
}

DEFAULT_ACTIVITY_DEFAULTS = {
    "T4": ["hot_beverage"],
    "T6": ["meal_dry", "snack"],
    "T10": ["meal_oily", "hot_beverage"],
}

DRIFT_RATE = {
    "spectrophotometer": 0.30,
    "camera_rig": 0.05,
    "precision_balance": 0.20,
}

PANELIST_CATALOG = {
    "pnl_01": {"name": "Ana", "fitzpatrick": "II", "sebum": 1, "moisture": 2, "honesty": 0.90},
    "pnl_02": {"name": "Beata", "fitzpatrick": "II", "sebum": 0, "moisture": 1, "honesty": 0.95},
    "pnl_03": {"name": "Chiara", "fitzpatrick": "III", "sebum": 2, "moisture": 3, "honesty": 0.80},
    "pnl_04": {"name": "Dara", "fitzpatrick": "IV", "sebum": 3, "moisture": 2, "honesty": 0.75},
    "pnl_05": {"name": "Elif", "fitzpatrick": "III", "sebum": 1, "moisture": 0, "honesty": 0.85},
    "pnl_06": {"name": "Fumiko", "fitzpatrick": "V", "sebum": 2, "moisture": 2, "honesty": 0.70},
    "pnl_07": {"name": "Grace", "fitzpatrick": "I", "sebum": 0, "moisture": 1, "honesty": 0.90},
    "pnl_08": {"name": "Hana", "fitzpatrick": "VI", "sebum": 3, "moisture": 3, "honesty": 0.80},
}


def _key_seed(key: str) -> int:
    """Deterministic non-hash string -> int seed."""
    s = 0
    for ch in key:
        s = (s * 31 + ord(ch)) % 1000000007
    return s


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2 models)
# ---------------------------------------------------------------------------


class Study(BaseModel):
    """A wear-test protocol instance binding one product to a panelist cohort."""

    study_id: str = Field(..., description="Unique study identifier, e.g. study_ws_001.")
    product_id: str = Field(..., description="Identifier of the product under test.")
    panelist_ids: List[str] = Field(default=[], description="Enrolled cohort; 2-8 panelists.")
    wear_day: int = Field(default=1, ge=1, description="Repeat-cycle index; 1 is primary, 2 a verification repeat.")
    checkpoint_schedule: List[str] = Field(
        default=["T0", "T2", "T4", "T6", "T8", "T10", "T12"],
        description="Ordered checkpoint labels.",
    )
    current_checkpoint: str = Field(default="T0", description="The active checkpoint label during data collection.")
    status: str = Field(default="draft", description="draft -> active -> data_collection -> analysis -> report_ready -> submitted.")
    activity_defaults: Dict[str, List[str]] = Field(default={}, description="Default meal/drink events per checkpoint.")
    hypotheses: List[str] = Field(default=[], description="Free-text notes appended by record_hypothesis.")
    scheduled_events: Dict[str, List[str]] = Field(default={}, description="Explicitly scheduled events per checkpoint label.")
    pending_skip: bool = Field(default=False, description="Internal flag for confirming a mandatory-image skip.")


class Product(BaseModel):
    """A tested color cosmetic carrying a hidden true wear profile."""

    product_id: str = Field(..., description="Product identifier.")
    name: str = Field(..., description="Display name.")
    category: str = Field(..., description="lipstick or foundation.")
    shade: str = Field(default="", description="Shade name.")
    finish: str = Field(default="", description="Lipstick finish: matte, satin, or glossy.")
    formula_type: str = Field(default="", description="Foundation formula: liquid, cushion, or powder.")
    reference_lab: Dict[str, float] = Field(default={}, description="L*a*b* of the applied shade at T0 on an opacity chart.")
    true_fade_rate: float = Field(default=0.008, ge=0.0, le=0.05, description="Hidden fractional pigment loss per hour.")
    true_oxidation_max: float = Field(default=2.0, ge=0.0, description="Hidden asymptotic delta_e from oxidation.")
    true_oxidation_tau: float = Field(default=2.0, ge=0.1, description="Hidden first-order oxidation time constant (h).")
    true_transfer_propensity: float = Field(default=0.12, ge=0.0, le=1.0, description="Hidden fraction removed per tissue press.")
    true_film_strength: float = Field(default=0.7, ge=0.0, le=1.0, description="Hidden resistance to cracking/feathering.")


class Panelist(BaseModel):
    """A human volunteer with skin-type factors that modulate wear."""

    panelist_id: str = Field(..., description="Panelist identifier.")
    name: str = Field(default="", description="Panelist display name.")
    fitzpatrick: str = Field(default="III", description="Fitzpatrick phototype I-VI.")
    ita_band: str = Field(default="intermediate", description="ITA band: very_light, light, intermediate, tan, brown, dark.")
    baseline_lab: Dict[str, float] = Field(default={}, description="Bare-skin L*a*b* at the test site.")
    site: str = Field(default="", description="Test site of the baseline measurement.")
    sebum_level: int = Field(default=1, ge=0, le=3, description="Hidden 0-3 oiliness.")
    lip_moisture: int = Field(default=2, ge=0, le=3, description="Hidden 0-3 lip moisture.")
    status: str = Field(default="enrolled", description="enrolled, active, or withdrawn.")
    diary_honesty: float = Field(default=0.85, ge=0.5, le=1.0, description="Hidden self-assessment reliability multiplier.")


class Checkpoint(BaseModel):
    """A timed protocol step in the 12-hour wear cycle."""

    checkpoint_id: str = Field(..., description="Unique checkpoint identifier.")
    study_id: str = Field(..., description="Owning study identifier.")
    wear_day: int = Field(default=1, ge=1, description="Wear-day repeat cycle.")
    panelist_id: str = Field(..., description="Panelist associated with this checkpoint series.")
    label: str = Field(..., description="Checkpoint label T0,T2,T4,T6,T8,T10,T12.")
    status: str = Field(default="scheduled", description="scheduled -> current -> captured -> analyzed.")
    elapsed_h: float = Field(default=0.0, ge=0.0, description="Hours since application at this checkpoint.")
    activity_events: List[Dict[str, str]] = Field(default=[], description="Meal/drink/contact events before this checkpoint.")
    captures: Dict[str, bool] = Field(
        default={"image": False, "color": False, "transfer": False, "diary": False, "expert": False},
        description="Flags for completed captures at this checkpoint.",
    )
    skipped: bool = Field(default=False, description="True when this checkpoint was skipped (image missing, confirmed).")


class ColorMeasurement(BaseModel):
    """A single CIELAB instrument reading."""

    measurement_id: str = Field(..., description="Unique measurement identifier.")
    checkpoint_id: str = Field(..., description="Checkpoint this measurement belongs to.")
    panelist_id: str = Field(..., description="Panelist measured.")
    site: str = Field(..., description="Measurement site.")
    lab: Dict[str, float] = Field(default={}, description="L*, a*, b* values.")
    mode: str = Field(default="SCE", description="SCI or SCE.")
    instrument_id: str = Field(default="spec_01", description="Spectrophotometer used.")
    valid: bool = Field(default=True, description="False when instrument calibration was overdue.")
    n_repeats: int = Field(default=3, ge=1, description="Number of readings averaged.")


class TransferTest(BaseModel):
    """Documented tissue/blot transfer at a checkpoint."""

    transfer_id: str = Field(..., description="Unique transfer-test identifier.")
    checkpoint_id: str = Field(..., description="Checkpoint where the tissue press was performed.")
    panelist_id: str = Field(..., description="Panelist whose site was pressed.")
    tissue_lot_id: str = Field(..., description="Tissue batch used.")
    pressure_g: float = Field(default=500.0, ge=0.0, description="Press force in grams.")
    duration_s: float = Field(default=5.0, ge=0.0, description="Press duration in seconds.")
    weight_before_mg: float = Field(default=0.0, ge=0.0, description="Tissue weight before the press (mg).")
    weight_after_mg: float = Field(default=0.0, ge=0.0, description="Tissue weight after the press (mg).")
    transfer_area_pct: float = Field(default=0.0, ge=0.0, le=100.0, description="Percent of pressed area covered by transferred pigment.")
    transfer_delta_e: float = Field(default=0.0, ge=0.0, description="CIELAB delta_e of stain vs product reference.")
    visual_grade: str = Field(default="none", description="none, faint, moderate, or heavy.")
    valid: bool = Field(default=True, description="False when the balance calibration was overdue.")


class ImageCapture(BaseModel):
    """Standardized checkpoint photography."""

    image_id: str = Field(..., description="Unique image identifier.")
    checkpoint_id: str = Field(..., description="Checkpoint at which the photo was taken.")
    panelist_id: str = Field(..., description="Panelist photographed.")
    light_mode: str = Field(default="standard", description="standard or cross_polarized.")
    view: str = Field(default="center", description="center, left, or right view.")
    quality: str = Field(default="good", description="good or degraded.")
    analysis: Dict[str, Union[str, float]] = Field(default={}, description="Image-analysis metrics when enabled.")


class DiaryEntry(BaseModel):
    """Panelist VAS self-assessment."""

    entry_id: str = Field(..., description="Unique diary entry identifier.")
    checkpoint_id: str = Field(..., description="Checkpoint of the self-assessment.")
    panelist_id: str = Field(..., description="Panelist who completed the diary.")
    vas: Dict[str, int] = Field(default={}, description="0-100 VAS items.")
    activity_log: List[str] = Field(default=[], description="Self-reported events.")
    honesty_weighted: float = Field(default=0.0, description="Hidden stored score (true perception x honesty + noise).")


class ExpertGrade(BaseModel):
    """Blinded expert scoring on an anchored 0-9 scale."""

    grade_id: str = Field(..., description="Unique expert-grade identifier.")
    checkpoint_id: str = Field(..., description="Checkpoint being graded.")
    panelist_id: str = Field(..., description="Panelist being graded.")
    expert_id: str = Field(..., description="Blinded expert identifier.")
    wear_score: int = Field(default=0, ge=0, le=9, description="Anchored 0-9 wear score.")
    evenness: int = Field(default=0, ge=0, le=9, description="Anchored 0-9 evenness score.")
    coverage: int = Field(default=0, ge=0, le=9, description="Anchored 0-9 coverage score.")
    cracking: int = Field(default=0, ge=0, le=9, description="Anchored 0-9 cracking score (higher = worse).")
    transfer_visible: int = Field(default=0, ge=0, le=9, description="Anchored 0-9 visible-transfer score.")
    expert_strictness: float = Field(default=1.0, description="Hidden 0.8-1.2 inter-rater multiplier.")


class Instrument(BaseModel):
    """Lab device with drift/calibration mechanics."""

    instrument_id: str = Field(..., description="Instrument identifier.")
    type: str = Field(..., description="spectrophotometer, camera_rig, or precision_balance.")
    specs: Dict[str, Union[str, float, int]] = Field(default={}, description="Real device configuration.")
    calibration_due_h: float = Field(default=8.0, ge=0.0, description="Hours until calibration expires.")
    drift: float = Field(default=0.0, description="Hidden growing offset after calibration expiry.")
    status: str = Field(default="operational", description="operational or needs_calibration.")


class TissueLot(BaseModel):
    """Consumable tissue stock with hidden lot absorbency."""

    tissue_lot_id: str = Field(..., description="Tissue lot identifier.")
    stock: int = Field(default=0, ge=0, description="Remaining tissue sheets.")
    absorbency: float = Field(default=1.0, ge=0.5, le=1.5, description="Hidden 0.9-1.1 absorbency multiplier.")
    note: str = Field(default="", description="Manufacturer lot label.")


class Expert(BaseModel):
    """Blinded expert with hidden strictness."""

    expert_id: str = Field(..., description="Expert identifier.")
    name: str = Field(..., description="Expert display name.")
    strictness: float = Field(default=1.0, ge=0.5, le=1.5, description="Hidden 0.8-1.2 strictness multiplier.")


class WearState(BaseModel):
    """Hidden per-panelist wear state for a study (never returned directly)."""

    study_id: str = Field(..., description="Owning study.")
    panelist_id: str = Field(..., description="Panelist.")
    product_id: str = Field(..., description="Applied product.")
    site: str = Field(..., description="Application site.")
    pigment_fraction: float = Field(default=1.0, ge=0.0, le=1.0, description="Remaining pigment fraction.")
    applied_lab: Dict[str, float] = Field(default={}, description="True T0 applied color.")
    baseline_lab: Dict[str, float] = Field(default={}, description="Measured T0 baseline color (mean of 3).")
    transfer_count: int = Field(default=0, ge=0, description="Number of transfer tests performed this wear day.")
    skips: int = Field(default=0, ge=0, description="Number of skipped checkpoints.")
    event_accel: float = Field(default=0.0, ge=0.0, description="Accumulated oxidation acceleration from events.")
    true_labs: Dict[str, Dict[str, float]] = Field(default={}, description="True lab trajectory per checkpoint label.")
    true_delta_e: Dict[str, float] = Field(default={}, description="True delta_e per checkpoint label.")
    true_retention: Dict[str, float] = Field(default={}, description="True chroma retention percent per checkpoint label.")
    true_transfer_area: Dict[str, float] = Field(default={}, description="True transfer area percent per checkpoint label.")


class ReportSections(BaseModel):
    """COLIPA-structured report sections (IV.1.1-IV.1.10)."""

    identification: Dict[str, str] = Field(default={}, description="IV.1.1 identification.")
    objective: str = Field(default="", description="IV.1.2 objective.")
    test_schedule: str = Field(default="", description="IV.1.3 test schedule.")
    methodology: str = Field(default="", description="IV.1.4 methodology.")
    statistics: str = Field(default="", description="IV.1.5 statistics.")
    results: Dict[str, Union[float, Dict[str, float]]] = Field(default={}, description="IV.1.6 results.")
    discussion: str = Field(default="", description="IV.1.7 discussion.")
    conclusion: str = Field(default="", description="IV.1.8 conclusion.")
    signatures: List[str] = Field(default=[], description="IV.1.9 signatures.")
    summary: str = Field(default="", description="IV.1.10 summary.")


class ReportEndpoints(BaseModel):
    """Computed claim endpoints."""

    color_retention_8h_pct: float = Field(default=0.0, ge=0.0, le=100.0, description="Mean +/- SD color retention at 8 h.")
    transfer_resistance_grade: float = Field(default=0.0, ge=0.0, le=9.0, description="0-9 transfer resistance grade.")
    oxidation_stability_grade: float = Field(default=0.0, ge=0.0, le=9.0, description="0-9 oxidation stability grade.")


class Report(BaseModel):
    """The COLIPA-structured product review artifact."""

    report_id: str = Field(..., description="Unique report identifier.")
    study_id: str = Field(..., description="Study this report summarizes.")
    sections: ReportSections = Field(default_factory=ReportSections, description="COLIPA sections IV.1.1-IV.1.10.")
    endpoints: ReportEndpoints = Field(default_factory=ReportEndpoints, description="Computed claim metrics.")
    data_completeness: float = Field(default=0.0, ge=0.0, le=1.0, description="Fraction of required captures present.")
    valid: bool = Field(default=False, description="True when all report validity rules are satisfied.")
    status: str = Field(default="draft", description="draft -> complete -> submitted.")


def _default_products() -> Dict[str, Product]:
    return {
        "prod_lip_01": Product(
            product_id="prod_lip_01", name="Velvet Matte", category="lipstick", shade="Crimson",
            finish="matte", formula_type="", reference_lab={"L": 42.1, "a": 38.4, "b": 22.6},
            true_fade_rate=0.003, true_oxidation_max=1.6, true_oxidation_tau=4.0,
            true_transfer_propensity=0.06, true_film_strength=0.9,
        ),
        "prod_lip_02": Product(
            product_id="prod_lip_02", name="Sheer Shine", category="lipstick", shade="Rosewood",
            finish="glossy", formula_type="", reference_lab={"L": 48.3, "a": 27.9, "b": 15.2},
            true_fade_rate=0.008, true_oxidation_max=1.2, true_oxidation_tau=3.0,
            true_transfer_propensity=0.25, true_film_strength=0.6,
        ),
        "prod_lip_03": Product(
            product_id="prod_lip_03", name="Longstay Satin", category="lipstick", shade="Nude",
            finish="satin", formula_type="", reference_lab={"L": 55.2, "a": 18.1, "b": 21.0},
            true_fade_rate=0.008, true_oxidation_max=3.0, true_oxidation_tau=2.0,
            true_transfer_propensity=0.12, true_film_strength=0.9,
        ),
        "prod_fnd_01": Product(
            product_id="prod_fnd_01", name="Silk Luminous", category="foundation", shade="02 Fair",
            finish="", formula_type="liquid", reference_lab={"L": 80.95, "a": 11.59, "b": 20.63},
            true_fade_rate=0.008, true_oxidation_max=6.5, true_oxidation_tau=1.2,
            true_transfer_propensity=0.12, true_film_strength=0.9,
        ),
        "prod_fnd_02": Product(
            product_id="prod_fnd_02", name="Matte Veil", category="foundation", shade="12 Sand",
            finish="", formula_type="liquid", reference_lab={"L": 74.3, "a": 12.8, "b": 22.1},
            true_fade_rate=0.008, true_oxidation_max=1.8, true_oxidation_tau=2.5,
            true_transfer_propensity=0.06, true_film_strength=0.6,
        ),
    }


def _default_instruments() -> Dict[str, Instrument]:
    return {
        "spec_01": Instrument(
            instrument_id="spec_01", type="spectrophotometer",
            specs={"spectral_range_nm": "400-700", "interval_nm": 10, "geometry": "d/0°",
                   "apertures_mm": "8/3", "illuminants": "D65/A/C", "observers": "2°/10°",
                   "repeatability_dEab": 0.04},
            calibration_due_h=8.0, drift=0.0, status="operational",
        ),
        "cam_01": Instrument(
            instrument_id="cam_01", type="camera_rig",
            specs={"device": "DSLR", "white_balance": "fixed", "lighting": "standard + cross-polarized"},
            calibration_due_h=6.0, drift=0.0, status="operational",
        ),
        "bal_01": Instrument(
            instrument_id="bal_01", type="precision_balance",
            specs={"resolution_mg": 0.1},
            calibration_due_h=8.0, drift=0.0, status="operational",
        ),
    }


def _default_tissue_lots() -> Dict[str, TissueLot]:
    return {
        "lot_A2": TissueLot(tissue_lot_id="lot_A2", stock=20, absorbency=0.92, note="manufacturer lot A2"),
        "lot_B7": TissueLot(tissue_lot_id="lot_B7", stock=20, absorbency=1.00, note="manufacturer lot B7"),
        "lot_C3": TissueLot(tissue_lot_id="lot_C3", stock=20, absorbency=1.06, note="manufacturer lot C3"),
        "lot_D9": TissueLot(tissue_lot_id="lot_D9", stock=20, absorbency=1.11, note="manufacturer lot D9"),
    }


def _default_experts() -> Dict[str, Expert]:
    return {
        "exp_01": Expert(expert_id="exp_01", name="Dr. Reyes", strictness=0.95),
        "exp_02": Expert(expert_id="exp_02", name="Dr. Okafor", strictness=1.05),
        "exp_03": Expert(expert_id="exp_03", name="Dr. Lindqvist", strictness=1.00),
    }


class WearLabState(BaseModel):
    """Top-level scenario model holding the full laboratory state."""

    current_time: str = Field(default="day_1_T0", description="Current lab time string.")
    study_counter: int = Field(default=0, ge=0, description="Deterministic study-id counter.")
    id_seq: int = Field(default=0, ge=0, description="Deterministic id sequence counter.")
    protocol_budget: float = Field(default=100.0, ge=0.0, description="Remaining protocol budget.")
    tissue_order_count: int = Field(default=0, ge=0, description="Deterministic tissue-order counter.")
    studies: Dict[str, Study] = Field(default={}, description="Studies keyed by study_id.")
    products: Dict[str, Product] = Field(default_factory=_default_products, description="Product catalog keyed by product_id.")
    panelists: Dict[str, Panelist] = Field(default={}, description="Enrolled panelists keyed by panelist_id.")
    checkpoints: Dict[str, Checkpoint] = Field(default={}, description="Checkpoints keyed by checkpoint_id.")
    color_measurements: Dict[str, ColorMeasurement] = Field(default={}, description="Color measurements keyed by measurement_id.")
    transfer_tests: Dict[str, TransferTest] = Field(default={}, description="Transfer tests keyed by transfer_id.")
    images: Dict[str, ImageCapture] = Field(default={}, description="Images keyed by image_id.")
    diary_entries: Dict[str, DiaryEntry] = Field(default={}, description="Diary entries keyed by entry_id.")
    expert_grades: Dict[str, ExpertGrade] = Field(default={}, description="Expert grades keyed by grade_id.")
    instruments: Dict[str, Instrument] = Field(default_factory=_default_instruments, description="Instruments keyed by instrument_id.")
    tissue_lots: Dict[str, TissueLot] = Field(default_factory=_default_tissue_lots, description="Tissue lots keyed by tissue_lot_id.")
    experts: Dict[str, Expert] = Field(default_factory=_default_experts, description="Experts keyed by expert_id.")
    reports: Dict[str, Report] = Field(default={}, description="Reports keyed by report_id.")
    wear_state: Dict[str, WearState] = Field(default={}, description="Hidden wear states keyed by study:panelist.")


DATABASE_SCHEMA = [
    Study,
    Product,
    Panelist,
    Checkpoint,
    ColorMeasurement,
    TransferTest,
    ImageCapture,
    DiaryEntry,
    ExpertGrade,
    Instrument,
    TissueLot,
    Expert,
    WearState,
    ReportSections,
    ReportEndpoints,
    Report,
    WearLabState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class WearLab:
    """A simulated cosmetic wear-testing laboratory."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = WearLabState(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _error(msg: str) -> dict:
        return {"error": msg}

    @staticmethod
    def _mean(vals: List[float]) -> float:
        return sum(vals) / len(vals) if vals else 0.0

    @staticmethod
    def _sd(vals: List[float]) -> float:
        if len(vals) < 2:
            return 0.0
        m = WearLab._mean(vals)
        return math.sqrt(sum((v - m) ** 2 for v in vals) / (len(vals) - 1))

    @staticmethod
    def _offset(label: str) -> float:
        return CHECKPOINT_OFFSETS.get(label, 0.0)

    @staticmethod
    def _ita(L: float, b: float) -> float:
        if b == 0:
            return 90.0 if L > 50 else -90.0
        return math.degrees(math.atan((L - 50.0) / b))

    @staticmethod
    def _ita_band(ita: float) -> str:
        if ita > 55:
            return "very_light"
        if ita > 41:
            return "light"
        if ita > 28:
            return "intermediate"
        if ita > 10:
            return "tan"
        if ita > -30:
            return "brown"
        return "dark"

    @staticmethod
    def _fitz_from_band(band: str) -> str:
        return {"very_light": "II", "light": "II", "intermediate": "III",
                "tan": "IV", "brown": "V", "dark": "VI"}.get(band, "III")

    @staticmethod
    def _chroma(lab: Dict[str, float]) -> float:
        return math.sqrt(lab.get("a", 0.0) ** 2 + lab.get("b", 0.0) ** 2)

    @staticmethod
    def _cie76(lab1: Dict[str, float], lab2: Dict[str, float]) -> float:
        return math.sqrt((lab2["L"] - lab1["L"]) ** 2
                         + (lab2["a"] - lab1["a"]) ** 2
                         + (lab2["b"] - lab1["b"]) ** 2)

    @staticmethod
    def _cie94(lab1: Dict[str, float], lab2: Dict[str, float]) -> float:
        L1, a1, b1 = lab1["L"], lab1["a"], lab1["b"]
        L2, a2, b2 = lab2["L"], lab2["a"], lab2["b"]
        C1 = math.sqrt(a1 * a1 + b1 * b1)
        C2 = math.sqrt(a2 * a2 + b2 * b2)
        dL = L1 - L2
        dC = C1 - C2
        dA = a1 - a2
        dB = b1 - b2
        dH2 = dA * dA + dB * dB - dC * dC
        dH = math.sqrt(max(0.0, dH2))
        SL = 1.0
        SC = 1.0 + 0.045 * C1
        SH = 1.0 + 0.015 * C1
        return math.sqrt((dL / SL) ** 2 + (dC / SC) ** 2 + (dH / SH) ** 2)

    @staticmethod
    def _ciede2000(lab1: Dict[str, float], lab2: Dict[str, float]) -> float:
        L1, a1, b1 = lab1["L"], lab1["a"], lab1["b"]
        L2, a2, b2 = lab2["L"], lab2["a"], lab2["b"]
        C1 = math.sqrt(a1 * a1 + b1 * b1)
        C2 = math.sqrt(a2 * a2 + b2 * b2)
        Cbar = (C1 + C2) / 2.0
        G = 0.5 * (1 - math.sqrt(Cbar ** 7 / (Cbar ** 7 + 25 ** 7)))
        a1p = (1 + G) * a1
        a2p = (1 + G) * a2
        C1p = math.sqrt(a1p * a1p + b1 * b1)
        C2p = math.sqrt(a2p * a2p + b2 * b2)
        h1p = math.degrees(math.atan2(b1, a1p)) % 360
        h2p = math.degrees(math.atan2(b2, a2p)) % 360
        dLp = L2 - L1
        dCp = C2p - C1p
        if C1p * C2p == 0:
            dhpd = 0.0
        elif abs(h2p - h1p) <= 180:
            dhpd = h2p - h1p
        elif h2p - h1p > 180:
            dhpd = h2p - h1p - 360
        else:
            dhpd = h2p - h1p + 360
        dHp = 2 * math.sqrt(C1p * C2p) * math.sin(math.radians(dhpd) / 2)
        Lbarp = (L1 + L2) / 2.0
        Cbarp = (C1p + C2p) / 2.0
        if C1p * C2p == 0:
            hbarp = h1p + h2p
        elif abs(h1p - h2p) <= 180:
            hbarp = (h1p + h2p) / 2.0
        elif abs(h1p - h2p) > 180 and (h1p + h2p) < 360:
            hbarp = (h1p + h2p + 360) / 2.0
        else:
            hbarp = (h1p + h2p - 360) / 2.0
        T = (1 - 0.17 * math.cos(math.radians(hbarp - 30))
             + 0.24 * math.cos(math.radians(2 * hbarp))
             + 0.32 * math.cos(math.radians(3 * hbarp + 6))
             - 0.20 * math.cos(math.radians(4 * hbarp - 63)))
        dtheta = 30 * math.exp(-((hbarp - 275) / 25) ** 2)
        RC = 2 * math.sqrt(Cbarp ** 7 / (Cbarp ** 7 + 25 ** 7))
        SL = 1 + (0.015 * (Lbarp - 50) ** 2) / math.sqrt(20 + (Lbarp - 50) ** 2)
        SC = 1 + 0.045 * Cbarp
        SH = 1 + 0.015 * Cbarp * T
        RT = -math.sin(math.radians(2 * dtheta)) * RC
        return math.sqrt((dLp / SL) ** 2 + (dCp / SC) ** 2 + (dHp / SH) ** 2
                         + RT * (dCp / SC) * (dHp / SH))

    def _ws_key(self, study_id: str, panelist_id: str) -> str:
        return "{0}:{1}".format(study_id, panelist_id)

    def _ws(self, study_id: str, panelist_id: str) -> Optional[WearState]:
        return self.config.wear_state.get(self._ws_key(study_id, panelist_id))

    def _cp(self, study: Study, panelist_id: str, label: str) -> Optional[Checkpoint]:
        cid = "cp_{0}_{1}_{2}".format(study.study_id.replace("study_ws_", "ws"), panelist_id, label)
        return self.config.checkpoints.get(cid)

    def _unique_id(self, base: str, collection: Dict[str, object]) -> str:
        candidate = base
        n = 1
        while candidate in collection:
            n += 1
            candidate = "{0}_{1}".format(base, n)
        return candidate

    def _latest_study(self) -> Optional[Study]:
        if not self.config.studies:
            return None
        return self.config.studies[max(self.config.studies.keys())]

    def _resolve_events(self, study: Study, label: str) -> List[str]:
        if label in study.scheduled_events and study.scheduled_events[label]:
            return list(study.scheduled_events[label])
        return list(study.activity_defaults.get(label, []))

    def _compute_true_lab(self, ws: WearState, label: str) -> Dict[str, float]:
        product = self.config.products[ws.product_id]
        panelist = self.config.panelists[ws.panelist_id]
        t = self._offset(label)
        ox_eff = product.true_oxidation_max * (1 - math.exp(-t / product.true_oxidation_tau))
        ox_eff *= (1 + ws.event_accel)
        L0 = ws.applied_lab["L"]
        a0 = ws.applied_lab["a"]
        b0 = ws.applied_lab["b"]
        L_ox = L0 - 0.6 * ox_eff
        a_ox = a0 + 0.04 * ox_eff
        b_ox = b0 + 0.12 * ox_eff
        p = ws.pigment_fraction
        skin = panelist.baseline_lab
        L = L_ox + (1 - p) * (skin["L"] - L_ox)
        a = a_ox + (1 - p) * (skin["a"] - a_ox)
        b = b_ox + (1 - p) * (skin["b"] - b_ox)
        return {"L": L, "a": a, "b": b}

    def _skin_notes(self, p: Panelist) -> str:
        notes = []
        sebum_note = {
            0: "skin appears dry; minimal oil",
            1: "mild oil observed",
            2: "sebum visible on blotting paper",
            3: "excess sebum visible on blotting paper",
        }
        notes.append(sebum_note[p.sebum_level])
        if p.lip_moisture <= 1:
            notes.append("lips appear dry; evenness may be patchy after T4")
        elif p.lip_moisture >= 3:
            notes.append("lips well-hydrated")
        return "; ".join(notes)

    def _coverage_pct(self, ws: WearState) -> float:
        product = self.config.products[ws.product_id]
        base = 100.0 * (ws.pigment_fraction ** 0.8)
        if product.category == "lipstick" and product.finish == "glossy":
            base *= 0.9
        return max(0.0, min(100.0, base))

    def _evenness_note(self, ws: WearState, label: str) -> str:
        p = self.config.panelists[ws.panelist_id]
        product = self.config.products[ws.product_id]
        if product.category == "lipstick":
            if label in ("T4", "T6", "T8", "T10", "T12") and p.lip_moisture <= 1:
                return "patchy inner-lip loss; dry-lip fading"
            if ws.pigment_fraction < 0.5:
                return "patchy loss; ring stain remains"
            return "even color; edges intact"
        if p.sebum_level >= 2 and label in ("T6", "T8", "T10", "T12"):
            return "slight unevenness from sebum breakthrough"
        if ws.pigment_fraction < 0.5:
            return "patchy coverage loss"
        return "even coverage"

    def _area_at(self, study: Study, pid: str, label: str) -> Optional[float]:
        ws = self._ws(study.study_id, pid)
        if ws is None:
            return None
        for lbl in reversed(study.checkpoint_schedule):
            if self._offset(lbl) > self._offset(label):
                continue
            cp = self._cp(study, pid, lbl)
            if cp is None:
                continue
            areas = [tt.transfer_area_pct for tt in self.config.transfer_tests.values()
                     if tt.checkpoint_id == cp.checkpoint_id and tt.panelist_id == pid]
            if areas:
                return sorted(areas)[-1]
        tts = [tt for tt in self.config.transfer_tests.values() if tt.panelist_id == pid]
        if tts:
            return sorted(tts, key=lambda x: x.transfer_id)[-1].transfer_area_pct
        return None

    def _endpoint_label(self, study: Study) -> str:
        return min(study.checkpoint_schedule, key=lambda label: (abs(self._offset(label) - 8.0), label))

    def _time_to_jnd(self, study: Study, applied: List[str]) -> Optional[float]:
        for label in study.checkpoint_schedule:
            de_vals = []
            for pid in applied:
                ws = self._ws(study.study_id, pid)
                cp = self._cp(study, pid, label)
                if ws is None or cp is None:
                    continue
                cms = [cm for cm in self.config.color_measurements.values()
                       if cm.checkpoint_id == cp.checkpoint_id and cm.panelist_id == pid and cm.valid]
                if cms:
                    cm = sorted(cms, key=lambda m: m.measurement_id)[-1]
                    de_vals.append(self._cie76(ws.baseline_lab, cm.lab))
            if de_vals and self._mean(de_vals) >= 2.3:
                return self._offset(label)
        return None

    def _methodology_text(self, study: Study) -> str:
        product = self.config.products[study.product_id]
        if product.category == "foundation":
            dosage = "2 mg/cm² over a 4×4 cm site"
        else:
            dosage = "thin even layers with blot-and-set"
        return ("{0}; D65/2° SCE spectrophotometry, mean of 3; tissue press 500 g × 5 s; "
                "cross-polarized photography; VAS diary; blinded 0–9 expert grading.").format(dosage)

    def _discussion_text(self, ret: float, trg: float, oxg: float) -> str:
        parts = [
            "Mean chroma retention at the 8 h endpoint was {0:.1f}%, indicating the dominant wear mode over time.".format(ret),
            "Transfer area grows with elapsed time; measured transfer resistance grade {0:.1f}.".format(trg),
            "Oxidation stability grade {0:.1f} reflects combined darkening and fading signatures.".format(oxg),
        ]
        return " ".join(parts)

    def _conclusion_text(self, ret: float, trg: float, oxg: float) -> str:
        parts = []
        if ret >= 85:
            parts.append("Supports an 8-hour wear claim")
        elif ret >= 70:
            parts.append("Partially supports an 8-hour wear claim")
        else:
            parts.append("Does not support an 8-hour wear claim")
        if trg >= 7:
            parts.append("with high transfer resistance")
        elif trg >= 5:
            parts.append("with moderate transfer resistance")
        else:
            parts.append("with low transfer resistance")
        if oxg >= 7:
            parts.append("and high oxidation stability")
        elif oxg >= 5:
            parts.append("and moderate oxidation stability")
        else:
            parts.append("and low oxidation stability")
        return ". ".join(parts) + "."

    def _intrinsic_truth(self, study: Study) -> Dict[str, float]:
        """Hidden true claim values computed without agent-induced transfers."""
        product = self.config.products[study.product_id]
        ep_label = self._endpoint_label(study)
        t = self._offset(ep_label)
        applied = [pid for pid in study.panelist_ids
                   if self._ws(study.study_id, pid) is not None
                   and self.config.panelists[pid].status != "withdrawn"]
        rets = []
        oxs = []
        for pid in applied:
            ws = self._ws(study.study_id, pid)
            panelist = self.config.panelists[pid]
            p = 1.0
            events = []
            for label in study.checkpoint_schedule:
                if self._offset(label) > t:
                    break
                events.extend(self._resolve_events(study, label))
            fade_remove = product.true_fade_rate * t * (1 + 0.5 * panelist.sebum_level)
            p *= (1 - fade_remove)
            for ev in events:
                removal = EVENT_REMOVAL[ev] * (1.5 - product.true_film_strength)
                removal = max(0.0, min(1.0, removal))
                p *= (1 - removal)
            p = max(0.0, p)
            ox_eff = product.true_oxidation_max * (1 - math.exp(-t / product.true_oxidation_tau)) * (1 + 0.08 * len(events))
            applied_lab = ws.applied_lab
            skin = panelist.baseline_lab
            L_ox = applied_lab["L"] - 0.6 * ox_eff
            a_ox = applied_lab["a"] + 0.04 * ox_eff
            b_ox = applied_lab["b"] + 0.12 * ox_eff
            L = L_ox + (1 - p) * (skin["L"] - L_ox)
            a = a_ox + (1 - p) * (skin["a"] - a_ox)
            b = b_ox + (1 - p) * (skin["b"] - b_ox)
            lab = {"L": L, "a": a, "b": b}
            de = self._cie76(ws.baseline_lab, lab)
            base_chroma = self._chroma(ws.baseline_lab)
            cur_chroma = self._chroma(lab)
            ret = 100.0 * cur_chroma / base_chroma if base_chroma else 0.0
            rets.append(ret)
            oxs.append(de)
        area = 6.0 * (t / 2.0) * (1 + 2 * product.true_transfer_propensity)
        true_ret = min(100.0, self._mean(rets))
        true_ox = self._mean(oxs)
        true_tr_grade = max(0.0, min(9.0, 9.0 - 0.12 * area))
        true_ox_grade = max(0.0, min(9.0, 10.0 - true_ox))
        return {
            "true_retention_8h_pct": round(true_ret, 1),
            "true_transfer_grade": round(true_tr_grade, 1),
            "true_oxidation_grade": round(true_ox_grade, 1),
        }

    def _verdict(self, wear_pass: bool, transfer_pass: bool, oxidation_pass: bool,
                 report_valid: bool, margins: Dict[str, float]) -> str:
        if not report_valid:
            return "poor"
        passes = sum([wear_pass, transfer_pass, oxidation_pass])
        if passes == 3:
            if margins["wear"] <= 2.5 and margins["transfer"] <= 0.5 and margins["oxidation"] <= 0.5:
                return "excellent"
            return "good"
        if passes == 2:
            return "fair"
        return "poor"

    # ------------------------------------------------------------------
    # Agent tools
    # ------------------------------------------------------------------

    @tool
    def view_dashboard(self) -> dict:
        """Return study status, checkpoint capture flags, calibration warnings, tissue stock, and cohort completion.

        Args:
            None.

        Returns:
            Dictionary summarizing the most recent study.
        """
        study = self._latest_study()
        if study is None:
            return {
                "study_id": None,
                "status": "no_studies",
                "current_checkpoint": None,
                "elapsed_h": 0,
                "capture_flags": {},
                "calibration_warnings": [],
                "tissue_stock": {},
                "cohort_completion": 0.0,
            }
        applied = [pid for pid in study.panelist_ids if self._ws(study.study_id, pid) is not None]
        capture_flags = {}
        for label in study.checkpoint_schedule:
            flags = {"image": False, "color": False, "transfer": False, "diary": False, "expert": False}
            for pid in applied:
                cp = self._cp(study, pid, label)
                if cp is None:
                    continue
                for k in flags:
                    if cp.captures.get(k):
                        flags[k] = True
            capture_flags[label] = flags
        calibration_warnings = []
        for inst in sorted(self.config.instruments.values(), key=lambda i: i.instrument_id):
            if inst.calibration_due_h <= 0:
                calibration_warnings.append("{0} needs calibration (overdue)".format(inst.instrument_id))
            elif inst.calibration_due_h <= 2:
                calibration_warnings.append("{0} calibration expiring soon ({1:.1f} h)".format(inst.instrument_id, inst.calibration_due_h))
        tissue_stock = {lot.tissue_lot_id: lot.stock for lot in sorted(self.config.tissue_lots.values(), key=lambda l: l.tissue_lot_id)}
        total_required = len(applied) * 24
        total_achieved = 0
        for pid in applied:
            images = sum(1 for label in study.checkpoint_schedule
                         if self._cp(study, pid, label) is not None and self._cp(study, pid, label).captures.get("image"))
            colors = 0
            for label in study.checkpoint_schedule:
                cp = self._cp(study, pid, label)
                if cp is None:
                    continue
                if any(cm.valid for cm in self.config.color_measurements.values()
                       if cm.checkpoint_id == cp.checkpoint_id and cm.panelist_id == pid):
                    colors += 1
            transfers = sum(1 for tt in self.config.transfer_tests.values() if tt.panelist_id == pid)
            diaries = sum(1 for de in self.config.diary_entries.values() if de.panelist_id == pid)
            experts = sum(1 for eg in self.config.expert_grades.values() if eg.panelist_id == pid)
            total_achieved += (min(7, images) + min(7, colors) + min(3, transfers)
                               + min(4, diaries) + min(3, experts))
        completion = round(total_achieved / total_required, 2) if total_required else 0.0
        return {
            "study_id": study.study_id,
            "status": study.status,
            "current_checkpoint": study.current_checkpoint,
            "elapsed_h": self._offset(study.current_checkpoint),
            "capture_flags": capture_flags,
            "calibration_warnings": calibration_warnings,
            "tissue_stock": tissue_stock,
            "cohort_completion": completion,
        }

    @tool
    def create_study(self, product_id: str, panelist_ids: list, wear_day: int = 1,
                     checkpoint_schedule: Optional[list] = None) -> dict:
        """Create a draft study binding a product, a panelist cohort, and a checkpoint schedule.

        Args:
            product_id: Identifier of the product to test.
            panelist_ids: Panelist identifiers to enroll in the study.
            wear_day: Repeat-cycle index; default 1.
            checkpoint_schedule: Ordered checkpoint labels; default T0-T12.

        Returns:
            The new Study record, or a refusal error.
        """
        if checkpoint_schedule is None:
            checkpoint_schedule = ["T0", "T2", "T4", "T6", "T8", "T10", "T12"]
        if product_id not in self.config.products:
            return self._error("study not created; product unknown")
        if len(panelist_ids) < 2:
            return self._error("study not created; fewer than 2 panelists")
        for pid in panelist_ids:
            if pid not in self.config.panelists:
                return self._error("study not created; panelist unknown: {0}".format(pid))
        if len(set(panelist_ids)) != len(panelist_ids):
            return self._error("study not created; duplicate panelist ids")
        if not checkpoint_schedule:
            return self._error("study not created; checkpoint schedule empty")
        for label in checkpoint_schedule:
            if label not in CHECKPOINT_OFFSETS:
                return self._error("study not created; unknown checkpoint label: {0}".format(label))
        if checkpoint_schedule[0] != "T0":
            return self._error("study not created; schedule must start at T0")
        if wear_day < 1:
            wear_day = 1
        self.config.study_counter += 1
        study_id = "study_ws_{0:03d}".format(self.config.study_counter)
        activity_defaults = {}
        for label, events in DEFAULT_ACTIVITY_DEFAULTS.items():
            if label in checkpoint_schedule:
                activity_defaults[label] = list(events)
        study = Study(
            study_id=study_id,
            product_id=product_id,
            panelist_ids=list(panelist_ids),
            wear_day=wear_day,
            checkpoint_schedule=list(checkpoint_schedule),
            current_checkpoint=checkpoint_schedule[0],
            status="draft",
            activity_defaults=activity_defaults,
        )
        self.config.studies[study_id] = study
        for pid in panelist_ids:
            for label in checkpoint_schedule:
                cid = "cp_{0}_{1}_{2}".format(study_id.replace("study_ws_", "ws"), pid, label)
                cp = Checkpoint(
                    checkpoint_id=cid,
                    study_id=study_id,
                    wear_day=wear_day,
                    panelist_id=pid,
                    label=label,
                    status="current" if label == checkpoint_schedule[0] else "scheduled",
                    elapsed_h=self._offset(label),
                )
                self.config.checkpoints[cid] = cp
        return study.model_dump()

    @tool
    def enroll_panelist(self, panelist_id: str, site: str, lab: dict) -> dict:
        """Register a panelist with a measured bare-skin baseline and compute the ITA band.

        Args:
            panelist_id: Panelist to register.
            site: Test site for the baseline measurement.
            lab: Bare-skin L*a*b* dict with keys L, a, b.

        Returns:
            Panelist profile with ITA band, or a refusal error.
        """
        if panelist_id in self.config.panelists:
            return self._error("panelist already registered")
        if site not in ALLOWED_SITES:
            return self._error("unknown test site")
        L = lab.get("L")
        a = lab.get("a")
        b = lab.get("b")
        if L is None or a is None or b is None:
            return self._error("lab must contain L, a, and b")
        ita = self._ita(float(L), float(b))
        band = self._ita_band(ita)
        catalog = PANELIST_CATALOG.get(panelist_id)
        if catalog is not None:
            name = catalog["name"]
            fitz = catalog["fitzpatrick"]
            sebum = catalog["sebum"]
            moisture = catalog["moisture"]
            honesty = catalog["honesty"]
        else:
            name = panelist_id
            fitz = self._fitz_from_band(band)
            rng = random.Random(_key_seed("pnl:" + panelist_id))
            sebum = rng.randint(0, 3)
            moisture = rng.randint(0, 3)
            honesty = round(rng.uniform(0.7, 1.0), 2)
        p = Panelist(
            panelist_id=panelist_id,
            name=name,
            fitzpatrick=fitz,
            ita_band=band,
            baseline_lab={"L": float(L), "a": float(a), "b": float(b)},
            site=site,
            sebum_level=sebum,
            lip_moisture=moisture,
            status="enrolled",
            diary_honesty=honesty,
        )
        self.config.panelists[panelist_id] = p
        return {
            "panelist_id": panelist_id,
            "site": site,
            "baseline_lab": p.baseline_lab,
            "fitzpatrick": fitz,
            "ita_band": band,
            "status": "enrolled",
        }

    @tool
    def view_panelist(self, panelist_id: str) -> dict:
        """Return the panelist profile with qualitative skin notes.

        Args:
            panelist_id: Panelist to view.

        Returns:
            Panelist profile; never exposes numeric hidden attributes.
        """
        p = self.config.panelists.get(panelist_id)
        if p is None:
            return self._error("panelist not registered")
        return {
            "panelist_id": p.panelist_id,
            "fitzpatrick": p.fitzpatrick,
            "ita_band": p.ita_band,
            "baseline_lab": p.baseline_lab,
            "status": p.status,
            "skin_notes": self._skin_notes(p),
        }

    @tool
    def apply_product(self, study_id: str, panelist_id: str, site: str, layers: int = 1) -> dict:
        """Apply product at T0 and establish the panelist's baseline ColorMeasurement.

        Args:
            study_id: Target study.
            panelist_id: Panelist being treated.
            site: Application site.
            layers: Number of lipstick layers (lipstick only).

        Returns:
            The T0 baseline lab, or a refusal error.
        """
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error("unknown study")
        if study.status not in ("draft", "active", "data_collection"):
            return self._error("study not in application phase")
        if panelist_id not in study.panelist_ids:
            return self._error("panelist not in study cohort")
        if study.current_checkpoint != study.checkpoint_schedule[0]:
            return self._error("application only at T0 baseline checkpoint")
        p = self.config.panelists.get(panelist_id)
        if p is None:
            return self._error("panelist not registered")
        ws_key = self._ws_key(study_id, panelist_id)
        if ws_key in self.config.wear_state:
            return self._error("panelist already has product applied")
        if site not in ALLOWED_SITES:
            return self._error("unknown test site")
        product = self.config.products[study.product_id]
        if layers < 1:
            layers = 1
        alpha = 0.80 if product.category == "foundation" else 0.92
        if product.category == "lipstick":
            alpha = min(0.96, alpha + 0.02 * (layers - 1))
        skin = p.baseline_lab
        rng = random.Random(_key_seed("apply:" + study_id + ":" + panelist_id))
        applied = {
            "L": alpha * product.reference_lab["L"] + (1 - alpha) * skin["L"] + rng.uniform(-0.8, 0.8),
            "a": alpha * product.reference_lab["a"] + (1 - alpha) * skin["a"] + rng.uniform(-0.5, 0.5),
            "b": alpha * product.reference_lab["b"] + (1 - alpha) * skin["b"] + rng.uniform(-0.5, 0.5),
        }
        applied = {k: round(v, 2) for k, v in applied.items()}
        rng2 = random.Random(_key_seed("baseline:" + study_id + ":" + panelist_id))
        baseline = {k: round(applied[k] + rng2.uniform(-0.3, 0.3), 2) for k in ("L", "a", "b")}
        ws = WearState(
            study_id=study_id,
            panelist_id=panelist_id,
            product_id=study.product_id,
            site=site,
            pigment_fraction=1.0,
            applied_lab=applied,
            baseline_lab=baseline,
            true_labs={"T0": dict(applied)},
            true_delta_e={"T0": 0.0},
            true_retention={"T0": 100.0},
        )
        self.config.wear_state[ws_key] = ws
        cp = self._cp(study, panelist_id, study.checkpoint_schedule[0])
        mid = "m_{0}_{1}_T0".format(study_id, panelist_id)
        cm = ColorMeasurement(
            measurement_id=mid,
            checkpoint_id=cp.checkpoint_id,
            panelist_id=panelist_id,
            site=site,
            lab=baseline,
            mode="SCE",
            instrument_id="spec_01",
            valid=True,
            n_repeats=3,
        )
        self.config.color_measurements[mid] = cm
        cp.captures["color"] = True
        p.status = "active"
        if study.status == "draft":
            study.status = "active"
        return {
            "panelist_id": panelist_id,
            "site": site,
            "baseline_lab": baseline,
            "applied": study.product_id,
            "layers": layers,
        }

    @tool
    def advance_time(self, study_id: str) -> dict:
        """Advance the study to the next checkpoint, applying hidden wear dynamics.

        Args:
            study_id: Study to advance.

        Returns:
            TimeReport with per-panelist qualitative change bands, or a refusal.
        """
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error("unknown study")
        if study.status not in ("active", "data_collection"):
            return self._error("advance refused; study not in data collection")
        schedule = study.checkpoint_schedule
        try:
            idx = schedule.index(study.current_checkpoint)
        except ValueError:
            return self._error("current checkpoint not in schedule")
        if idx >= len(schedule) - 1:
            return self._error("advance refused; study already at final checkpoint")
        current_label = study.current_checkpoint
        next_label = schedule[idx + 1]
        if current_label == schedule[0]:
            unapplied = [pid for pid in study.panelist_ids if self._ws(study_id, pid) is None]
            if unapplied:
                return self._error("advance refused; panelists must be applied at T0 first: {0}".format(", ".join(sorted(unapplied))))
        missing = [pid for pid in study.panelist_ids
                   if self._cp(study, pid, current_label) is None
                   or not self._cp(study, pid, current_label).captures.get("image")]
        if missing:
            if not study.pending_skip:
                study.pending_skip = True
                return self._error("advance refused; mandatory image capture missing at current checkpoint. "
                                   "Call advance_time again to confirm the skip (lowers completeness).")
            for pid in missing:
                cp = self._cp(study, pid, current_label)
                cp.skipped = True
                cp.status = "skipped"
                ws = self._ws(study_id, pid)
                if ws is not None:
                    ws.skips += 1
            study.pending_skip = False
        else:
            study.pending_skip = False
        for pid in study.panelist_ids:
            cp = self._cp(study, pid, current_label)
            if cp is not None and cp.status == "current":
                cp.status = "captured"
        interval = self._offset(next_label) - self._offset(current_label)
        for pid in study.panelist_ids:
            ws = self._ws(study_id, pid)
            if ws is None:
                continue
            product = self.config.products[ws.product_id]
            panelist = self.config.panelists[pid]
            fade_remove = product.true_fade_rate * interval * (1 + 0.5 * panelist.sebum_level)
            ws.pigment_fraction = max(0.0, ws.pigment_fraction * (1 - fade_remove))
            events = self._resolve_events(study, next_label)
            cp = self._cp(study, pid, next_label)
            if cp is not None:
                cp.activity_events = [{"event": ev} for ev in events]
            for ev in events:
                removal = EVENT_REMOVAL[ev] * (1.5 - product.true_film_strength)
                removal = max(0.0, min(1.0, removal))
                ws.pigment_fraction = max(0.0, ws.pigment_fraction * (1 - removal))
                ws.event_accel += 0.08
            tl = self._compute_true_lab(ws, next_label)
            ws.true_labs[next_label] = {k: round(v, 3) for k, v in tl.items()}
            bl = ws.baseline_lab
            de = self._cie76(bl, tl)
            ws.true_delta_e[next_label] = round(de, 3)
            base_chroma = self._chroma(bl)
            cur_chroma = self._chroma(tl)
            ws.true_retention[next_label] = round(100.0 * cur_chroma / base_chroma if base_chroma else 0.0, 2)
        for inst in self.config.instruments.values():
            inst.calibration_due_h = round(inst.calibration_due_h - interval, 2)
            if inst.calibration_due_h <= 0:
                inst.status = "needs_calibration"
                inst.drift = round(inst.drift + interval * DRIFT_RATE[inst.type], 3)
        study.current_checkpoint = next_label
        for pid in study.panelist_ids:
            cp = self._cp(study, pid, next_label)
            if cp is not None:
                cp.status = "current"
        if study.status == "active":
            study.status = "data_collection"
        self.config.current_time = "day_{0}_{1}".format(study.wear_day, next_label)
        changes = []
        for pid in study.panelist_ids:
            ws = self._ws(study_id, pid)
            if ws is None:
                continue
            tl = ws.true_labs.get(next_label)
            if tl is None:
                continue
            bl = ws.baseline_lab
            dL = tl["L"] - bl["L"]
            db = tl["b"] - bl["b"]
            de = ws.true_delta_e.get(next_label, 0.0)
            if dL < -0.3 and db > 0.2 and de > 1.0:
                change = "L* trending lower; darkening"
            elif dL > 0.3:
                change = "L* trending higher; fading/pigment loss"
            elif de > 1.0:
                change = "mixed color change (ΔE {0:.1f})".format(de)
            else:
                change = "minimal change (ΔE {0:.1f})".format(de)
            changes.append({"panelist_id": pid, "change": change})
        return {
            "study_id": study_id,
            "new_checkpoint": next_label,
            "elapsed_h": self._offset(next_label),
            "per_panelist": changes,
        }

    @tool
    def schedule_activity(self, study_id: str, event: str, at_checkpoint: str) -> dict:
        """Declare a meal/drink/contact event at a checkpoint.

        Args:
            study_id: Target study.
            event: Event type among hot_beverage, meal_dry, meal_oily, snack, exercise, face_touch.
            at_checkpoint: Checkpoint label at which to record the event.

        Returns:
            Confirmation with a qualitative wear note, or a refusal.
        """
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error("unknown study")
        if study.status not in ("active", "data_collection"):
            return self._error("study not in data collection")
        if event not in ALLOWED_EVENTS:
            return self._error("unknown event type")
        if at_checkpoint not in study.checkpoint_schedule:
            return self._error("unknown checkpoint")
        if at_checkpoint == study.checkpoint_schedule[0]:
            return self._error("cannot schedule activity at T0 baseline")
        events = study.scheduled_events.setdefault(at_checkpoint, [])
        if event not in events:
            events.append(event)
        for pid in study.panelist_ids:
            cp = self._cp(study, pid, at_checkpoint)
            if cp is not None and not any(d.get("event") == event for d in cp.activity_events):
                cp.activity_events.append({"event": event})
        return {
            "study_id": study_id,
            "event": event,
            "at_checkpoint": at_checkpoint,
            "note": EVENT_NOTES[event],
        }

    @tool
    def capture_image(self, study_id: str, panelist_id: str, light_mode: str = "standard",
                      view: str = "center", verify_rig: bool = False) -> dict:
        """Capture standardized photography at the current checkpoint.

        Args:
            study_id: Target study.
            panelist_id: Panelist to photograph.
            light_mode: standard or cross_polarized.
            view: center, left, or right.
            verify_rig: If true, verify/calibrate the camera rig before capture.

        Returns:
            The ImageCapture record, or a refusal.
        """
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error("unknown study")
        if study.status not in ("active", "data_collection"):
            return self._error("capture refused; study not in data collection")
        if panelist_id not in study.panelist_ids:
            return self._error("panelist not in study cohort")
        ws = self._ws(study_id, panelist_id)
        if ws is None:
            return self._error("panelist has no applied product")
        if light_mode not in ("standard", "cross_polarized"):
            return self._error("unknown light mode")
        if view not in ("center", "left", "right"):
            return self._error("unknown view")
        cam = self.config.instruments.get("cam_01")
        if cam is None:
            return self._error("camera rig unavailable")
        if verify_rig:
            cam.calibration_due_h = 6.0
            cam.drift = 0.0
            cam.status = "operational"
        quality = "good" if cam.calibration_due_h > 0 else "degraded"
        label = study.current_checkpoint
        cp = self._cp(study, panelist_id, label)
        if cp is None:
            return self._error("checkpoint not found")
        img_id = self._unique_id("img_{0}_{1}_{2}".format(study_id, panelist_id, label), self.config.images)
        analysis = {}
        if light_mode == "cross_polarized":
            coverage = self._coverage_pct(ws)
            analysis = {
                "coverage_pct": round(coverage, 1),
                "evenness_note": self._evenness_note(ws, label),
            }
            if quality == "degraded":
                analysis["reliability_note"] = "degraded lighting; coverage analysis unreliable"
        img = ImageCapture(
            image_id=img_id,
            checkpoint_id=cp.checkpoint_id,
            panelist_id=panelist_id,
            light_mode=light_mode,
            view=view,
            quality=quality,
            analysis=analysis,
        )
        self.config.images[img_id] = img
        cp.captures["image"] = True
        if cp.status in ("scheduled", "current"):
            cp.status = "captured"
        return {
            "image_id": img_id,
            "checkpoint": label,
            "panelist_id": panelist_id,
            "light_mode": light_mode,
            "view": view,
            "quality": quality,
            "analysis": analysis,
        }

    @tool
    def measure_color(self, study_id: str, panelist_id: str, site: str, mode: str = "SCE",
                      instrument_id: str = "spec_01") -> dict:
        """Take a spectrophotometer reading at a site (mean of 3, D65/2-degree).

        Args:
            study_id: Target study.
            panelist_id: Panelist to measure.
            site: Measurement site.
            mode: SCI or SCE.
            instrument_id: Spectrophotometer identifier.

        Returns:
            ColorMeasurement record with calibration note and qualitative band, or a refusal.
        """
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error("unknown study")
        if study.status not in ("active", "data_collection"):
            return self._error("measurement refused; study not in data collection")
        if panelist_id not in study.panelist_ids:
            return self._error("panelist not in study cohort")
        ws = self._ws(study_id, panelist_id)
        if ws is None:
            return self._error("panelist has no applied product")
        if site not in ALLOWED_SITES:
            return self._error("unknown site")
        if mode not in ("SCI", "SCE"):
            return self._error("unknown mode")
        instrument = self.config.instruments.get(instrument_id)
        if instrument is None or instrument.type != "spectrophotometer":
            return self._error("unknown spectrophotometer")
        label = study.current_checkpoint
        cp = self._cp(study, panelist_id, label)
        if cp is None:
            return self._error("checkpoint not found")
        true_lab = self._compute_true_lab(ws, label)
        rng = random.Random(_key_seed("color:" + study_id + ":" + panelist_id + ":" + label + ":" + site + ":" + mode))
        lab = {
            "L": round(true_lab["L"] + rng.uniform(-0.2, 0.2), 2),
            "a": round(true_lab["a"] + rng.uniform(-0.2, 0.2), 2),
            "b": round(true_lab["b"] + rng.uniform(-0.2, 0.2), 2),
        }
        valid = instrument.calibration_due_h > 0
        if not valid:
            lab["L"] = round(lab["L"] + instrument.drift, 2)
            lab["a"] = round(lab["a"] + 0.1 * instrument.drift, 2)
            lab["b"] = round(lab["b"] - 0.05 * instrument.drift, 2)
        mid = self._unique_id("m_{0}_{1}_{2}".format(study_id, panelist_id, label), self.config.color_measurements)
        cm = ColorMeasurement(
            measurement_id=mid,
            checkpoint_id=cp.checkpoint_id,
            panelist_id=panelist_id,
            site=site,
            lab=lab,
            mode=mode,
            instrument_id=instrument_id,
            valid=valid,
            n_repeats=3,
        )
        self.config.color_measurements[mid] = cm
        cp.captures["color"] = True
        if valid:
            note = "Calibration valid; {0:.1f} h remaining.".format(max(0.0, instrument.calibration_due_h))
        else:
            note = "Calibration overdue; reading invalid and drift applied."
        bl = ws.baseline_lab
        dL = lab["L"] - bl["L"]
        db = lab["b"] - bl["b"]
        if dL < -0.5 and db > 0.2:
            qual = "L* slightly lower than T0; b* up — darkening signature."
        elif dL > 0.5:
            qual = "L* higher than T0 — fading/pigment loss signature."
        elif abs(dL) <= 0.5:
            qual = "close to baseline; minor change."
        else:
            qual = "mixed color shift vs T0."
        return {
            "measurement_id": mid,
            "checkpoint": label,
            "panelist_id": panelist_id,
            "site": site,
            "lab": lab,
            "mode": mode,
            "instrument_id": instrument_id,
            "n_repeats": 3,
            "valid": valid,
            "calibration_note": note,
            "qualitative": qual,
        }

    @tool
    def run_transfer_test(self, study_id: str, panelist_id: str, pressure_g: float = 500,
                          duration_s: float = 5, tissue_lot_id: Optional[str] = None) -> dict:
        """Perform the destructive tissue press at the current checkpoint.

        Args:
            study_id: Target study.
            panelist_id: Panelist whose site is pressed.
            pressure_g: Press force in grams.
            duration_s: Press duration in seconds.
            tissue_lot_id: Tissue lot to use; defaults to the best-stocked lot.

        Returns:
            The TransferTest record, or a refusal.
        """
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error("unknown study")
        if study.status not in ("active", "data_collection"):
            return self._error("transfer refused; study not in data collection")
        if panelist_id not in study.panelist_ids:
            return self._error("panelist not in study cohort")
        ws = self._ws(study_id, panelist_id)
        if ws is None:
            return self._error("panelist has no applied product")
        if ws.transfer_count >= 4:
            return self._error("transfer refused; panelist transfer limit reached (4 per wear day)")
        label = study.current_checkpoint
        if label == study.checkpoint_schedule[0]:
            return self._error("transfer refused; transfer tests not allowed at T0 baseline")
        if tissue_lot_id is None:
            lots = sorted(self.config.tissue_lots.values(), key=lambda l: (-l.stock, l.tissue_lot_id))
            lot = lots[0]
        else:
            lot = self.config.tissue_lots.get(tissue_lot_id)
            if lot is None:
                return self._error("unknown tissue lot")
        if lot.stock <= 0:
            return self._error("transfer refused; tissue stock is 0")
        product = self.config.products[ws.product_id]
        cp = self._cp(study, panelist_id, label)
        if cp is None:
            return self._error("checkpoint not found")
        t = self._offset(label)
        pressure_factor = (pressure_g / 500.0) * math.sqrt(max(0.1, duration_s) / 5.0)
        remaining = ws.pigment_fraction
        base_gain = 45.0 * product.true_transfer_propensity
        gain_true = remaining * base_gain * pressure_factor
        gain_meas = gain_true * lot.absorbency
        bal = self.config.instruments.get("bal_01")
        valid = bal is not None and bal.calibration_due_h > 0
        if not valid and bal is not None:
            gain_meas += bal.drift
        rng = random.Random(_key_seed("transfer:" + study_id + ":" + panelist_id + ":" + label))
        gain_meas = max(0.0, gain_meas + rng.uniform(-1.0, 2.0))
        gain_meas = round(gain_meas, 1)
        before = round(200.0 + rng.uniform(-2, 2)
                       + {"lot_A2": 0, "lot_B7": 4, "lot_C3": 8, "lot_D9": 12}.get(lot.tissue_lot_id, 4), 1)
        after = round(before + gain_meas, 1)
        area_true = 6.0 * (t / 2.0) * (1 + 2 * product.true_transfer_propensity) * pressure_factor
        area_meas = min(100.0, area_true * lot.absorbency + rng.uniform(-1.5, 1.5))
        area_meas = round(max(0.0, min(100.0, area_meas)), 1)
        ref = product.reference_lab
        stain = {
            "L": ref["L"] - 8.0 + rng.uniform(-1, 1),
            "a": ref["a"] + 2.0 + rng.uniform(-0.5, 0.5),
            "b": ref["b"] - 1.0 + rng.uniform(-0.5, 0.5),
        }
        de_stain = round(max(1.0, self._cie76(stain, ref)), 1)
        if area_meas < 5:
            visual = "none"
        elif area_meas < 12:
            visual = "faint"
        elif area_meas < 25:
            visual = "moderate"
        else:
            visual = "heavy"
        ws.pigment_fraction = max(0.0, ws.pigment_fraction * (1 - product.true_transfer_propensity * pressure_factor))
        ws.transfer_count += 1
        ws.true_transfer_area[label] = round(area_true, 3)
        lot.stock -= 1
        cp.captures["transfer"] = True
        tid = self._unique_id("tr_{0}_{1}_{2}".format(study_id, panelist_id, label), self.config.transfer_tests)
        tt = TransferTest(
            transfer_id=tid,
            checkpoint_id=cp.checkpoint_id,
            panelist_id=panelist_id,
            tissue_lot_id=lot.tissue_lot_id,
            pressure_g=pressure_g,
            duration_s=duration_s,
            weight_before_mg=before,
            weight_after_mg=after,
            transfer_area_pct=area_meas,
            transfer_delta_e=de_stain,
            visual_grade=visual,
            valid=valid,
        )
        self.config.transfer_tests[tid] = tt
        return {
            "transfer_id": tid,
            "checkpoint": label,
            "panelist_id": panelist_id,
            "tissue_lot_id": lot.tissue_lot_id,
            "pressure_g": pressure_g,
            "duration_s": duration_s,
            "weight_before_mg": before,
            "weight_after_mg": after,
            "weight_gain_mg": gain_meas,
            "transfer_area_pct": area_meas,
            "transfer_delta_e": de_stain,
            "visual_grade": visual,
            "destructive_note": "Pigment removed from site; later L* readings will trend upward.",
            "valid": valid,
        }

    @tool
    def collect_diary(self, study_id: str, panelist_id: str) -> dict:
        """Collect the panelist's VAS self-assessment and activity log.

        Args:
            study_id: Target study.
            panelist_id: Panelist completing the diary.

        Returns:
            The raw self-reported DiaryEntry, or a refusal.
        """
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error("unknown study")
        if study.status not in ("active", "data_collection"):
            return self._error("diary refused; study not in data collection")
        if panelist_id not in study.panelist_ids:
            return self._error("panelist not in study cohort")
        ws = self._ws(study_id, panelist_id)
        if ws is None:
            return self._error("panelist has no applied product")
        label = study.current_checkpoint
        cp = self._cp(study, panelist_id, label)
        if cp is None:
            return self._error("checkpoint not found")
        product = self.config.products[ws.product_id]
        panelist = self.config.panelists[panelist_id]
        true_lab = self._compute_true_lab(ws, label)
        base_chroma = self._chroma(ws.baseline_lab)
        cur_chroma = self._chroma(true_lab)
        retention = 100.0 * cur_chroma / base_chroma if base_chroma else 100.0
        remaining = ws.pigment_fraction
        color_intensity = max(0.0, min(100.0, retention * 0.85 + 15.0 * remaining))
        shine_base = {"matte": 25.0, "satin": 50.0, "glossy": 72.0}.get(product.finish, 50.0) if product.category == "lipstick" else 40.0
        shine = max(0.0, min(100.0, shine_base * (0.4 + 0.6 * remaining)))
        if product.category == "lipstick":
            dryness = 8.0 + (3 - panelist.lip_moisture) * 12.0
        else:
            dryness = 15.0 + (3 - panelist.sebum_level) * 8.0
        dryness = max(0.0, min(100.0, dryness))
        comfort = max(0.0, min(100.0, 88.0 - dryness * 0.35))
        overall = max(0.0, min(100.0, 0.45 * color_intensity + 0.25 * comfort + 0.15 * shine + 0.15 * (100 - dryness)))
        true_vas = {
            "comfort": comfort,
            "color_intensity": color_intensity,
            "shine": shine,
            "dryness": dryness,
            "overall_liking": overall,
        }
        honesty = panelist.diary_honesty
        rng = random.Random(_key_seed("diary:" + study_id + ":" + panelist_id + ":" + label))
        vas = {}
        for k, v in true_vas.items():
            reported = v * honesty + rng.uniform(-3, 3)
            vas[k] = int(max(0, min(100, round(reported))))
        activity_log = []
        for ev in cp.activity_events:
            mapped = {"hot_beverage": "hot_beverage", "meal_dry": "ate", "meal_oily": "ate",
                      "snack": "ate", "exercise": "exercised", "face_touch": "touched face"}.get(
                ev.get("event"), ev.get("event"))
            if mapped and mapped not in activity_log:
                activity_log.append(mapped)
        did = self._unique_id("de_{0}_{1}_{2}".format(study_id, panelist_id, label), self.config.diary_entries)
        entry = DiaryEntry(
            entry_id=did,
            checkpoint_id=cp.checkpoint_id,
            panelist_id=panelist_id,
            vas=vas,
            activity_log=activity_log,
            honesty_weighted=round(overall * honesty + rng.uniform(-3, 3), 3),
        )
        self.config.diary_entries[did] = entry
        cp.captures["diary"] = True
        return {
            "entry_id": did,
            "checkpoint": label,
            "panelist_id": panelist_id,
            "vas": vas,
            "activity_log": activity_log,
        }

    @tool
    def expert_grade(self, study_id: str, panelist_id: str, expert_id: str) -> dict:
        """Have a blinded expert grade the panelist's site on anchored 0-9 scales.

        Args:
            study_id: Target study.
            panelist_id: Panelist being graded.
            expert_id: Expert identifier.

        Returns:
            The ExpertGrade record, or a refusal.
        """
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error("unknown study")
        if study.status not in ("active", "data_collection"):
            return self._error("expert_grade refused; study not in data collection")
        if panelist_id not in study.panelist_ids:
            return self._error("panelist not in study cohort")
        ws = self._ws(study_id, panelist_id)
        if ws is None:
            return self._error("panelist has no applied product")
        expert = self.config.experts.get(expert_id)
        if expert is None:
            return self._error("unknown expert")
        label = study.current_checkpoint
        cp = self._cp(study, panelist_id, label)
        if cp is None:
            return self._error("checkpoint not found")
        if not cp.captures.get("image"):
            return self._error("expert_grade refused; no captured image at this checkpoint")
        product = self.config.products[ws.product_id]
        panelist = self.config.panelists[panelist_id]
        t = self._offset(label)
        remaining = ws.pigment_fraction
        wear_anchor = round(9.0 * (remaining ** 0.6))
        coverage_anchor = round(9.0 * (0.35 + 0.65 * remaining))
        evenness_anchor = round(9.0 * (0.5 + 0.5 * remaining))
        if product.category == "lipstick" and label in ("T4", "T6", "T8", "T10", "T12") and panelist.lip_moisture <= 1:
            evenness_anchor = max(0, evenness_anchor - 3)
        cracking_anchor = round(9.0 * (1 - product.true_film_strength) * (t / 12.0))
        transfer_visible_anchor = round(9.0 * min(1.0, ws.transfer_count / 4.0))
        strict = expert.strictness
        wear = int(max(0, min(9, round(wear_anchor * strict))))
        coverage = int(max(0, min(9, round(coverage_anchor * strict))))
        evenness = int(max(0, min(9, round(evenness_anchor * strict))))
        cracking = int(max(0, min(9, round(cracking_anchor * strict))))
        transfer_visible = int(max(0, min(9, round(transfer_visible_anchor * strict))))
        gid = self._unique_id("g_{0}_{1}_{2}".format(study_id, panelist_id, label), self.config.expert_grades)
        grade = ExpertGrade(
            grade_id=gid,
            checkpoint_id=cp.checkpoint_id,
            panelist_id=panelist_id,
            expert_id=expert_id,
            wear_score=wear,
            evenness=evenness,
            coverage=coverage,
            cracking=cracking,
            transfer_visible=transfer_visible,
            expert_strictness=strict,
        )
        self.config.expert_grades[gid] = grade
        cp.captures["expert"] = True
        return {
            "grade_id": gid,
            "checkpoint": label,
            "panelist_id": panelist_id,
            "expert_id": expert_id,
            "wear_score": wear,
            "evenness": evenness,
            "coverage": coverage,
            "cracking": cracking,
            "transfer_visible": transfer_visible,
        }

    @tool
    def calibrate_instrument(self, instrument_id: str) -> dict:
        """Calibrate an instrument, resetting its calibration-due horizon and clearing drift.

        Args:
            instrument_id: Instrument to calibrate.

        Returns:
            Confirmation with the new calibration-due horizon, or a refusal.
        """
        inst = self.config.instruments.get(instrument_id)
        if inst is None:
            return self._error("unknown instrument")
        if self.config.protocol_budget < 2.0:
            return self._error("calibration refused; protocol budget exhausted")
        if instrument_id in ("spec_01", "bal_01"):
            inst.calibration_due_h = 8.0
        else:
            inst.calibration_due_h = 6.0
        inst.drift = 0.0
        inst.status = "operational"
        self.config.protocol_budget = round(self.config.protocol_budget - 2.0, 2)
        return {
            "instrument_id": instrument_id,
            "status": "operational",
            "calibration_due_h": inst.calibration_due_h,
        }

    @tool
    def order_tissue(self, study_id: str, quantity: int = 20) -> dict:
        """Order tissue sheets; the arriving lot is drawn deterministically from hidden absorbency lots.

        Args:
            study_id: Target study.
            quantity: Number of tissue sheets to order.

        Returns:
            The assigned lot id, stock, and visible label only.
        """
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error("unknown study")
        if quantity < 1:
            return self._error("quantity must be positive")
        self.config.tissue_order_count += 1
        lot_ids = sorted(self.config.tissue_lots.keys())
        lot_id = lot_ids[(self.config.tissue_order_count - 1) % len(lot_ids)]
        lot = self.config.tissue_lots[lot_id]
        lot.stock += quantity
        return {
            "tissue_lot_id": lot_id,
            "stock": lot.stock,
            "note": lot.note,
        }

    @tool
    def analyze_checkpoint(self, study_id: str, panelist_id: str, formula: str = "cie76") -> dict:
        """Compute derived color metrics for a checkpoint vs the T0 baseline.

        Args:
            study_id: Target study.
            panelist_id: Panelist whose checkpoint is analyzed.
            formula: cie76, cie94, or ciede2000.

        Returns:
            Derived metrics with a qualitative interpretation, or a refusal.
        """
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error("unknown study")
        if study.status not in ("active", "data_collection", "analysis"):
            return self._error("analyze refused; study not in data collection")
        if panelist_id not in study.panelist_ids:
            return self._error("panelist not in study cohort")
        ws = self._ws(study_id, panelist_id)
        if ws is None:
            return self._error("panelist has no applied product")
        if formula not in ("cie76", "cie94", "ciede2000"):
            return self._error("unknown color-difference formula")
        label = study.current_checkpoint
        cp = self._cp(study, panelist_id, label)
        if cp is None:
            return self._error("checkpoint not found")
        cms = [cm for cm in self.config.color_measurements.values()
               if cm.checkpoint_id == cp.checkpoint_id and cm.panelist_id == panelist_id and cm.valid]
        if not cms:
            return self._error("analyze_checkpoint refused; no valid color measurement at this checkpoint")
        cm = sorted(cms, key=lambda m: m.measurement_id)[-1]
        baseline = ws.baseline_lab
        lab = cm.lab
        dL = round(lab["L"] - baseline["L"], 2)
        da = round(lab["a"] - baseline["a"], 2)
        db = round(lab["b"] - baseline["b"], 2)
        de_cie76 = round(self._cie76(baseline, lab), 2)
        if formula == "cie94":
            de = round(self._cie94(baseline, lab), 2)
        elif formula == "ciede2000":
            de = round(self._ciede2000(baseline, lab), 2)
        else:
            de = de_cie76
        base_chroma = self._chroma(baseline)
        cur_chroma = self._chroma(lab)
        delta_c = round(cur_chroma - base_chroma, 2)
        delta_h = round(math.sqrt(max(0.0, da * da + db * db - delta_c * delta_c)), 2)
        retention = round(100.0 * cur_chroma / base_chroma if base_chroma else 0.0, 1)
        ita0 = round(self._ita(baseline["L"], baseline["b"]), 1)
        ita_t = round(self._ita(lab["L"], lab["b"]), 1)
        delta_ita = round(ita_t - ita0, 1)
        jnd = de >= 2.3
        jnd_str = ">" if jnd else "<="
        if dL < 0 and delta_ita < 0:
            interp = "darkening dominant (ΔL* < 0, ΔITA° < 0); ΔE {0} {1} JND 2.3".format(de, jnd_str)
        elif dL > 0 and delta_c < 0:
            interp = "fading dominant (ΔL* > 0, chroma dropping); ΔE {0} {1} JND 2.3".format(de, jnd_str)
        else:
            interp = "mixed (ΔL* {0}, ΔC* {1}); ΔE {2} {3} JND 2.3".format(dL, delta_c, de, jnd_str)
        cp.status = "analyzed"
        result = {
            "checkpoint": label,
            "panelist_id": panelist_id,
            "baseline_lab": baseline,
            "current_lab": lab,
            "delta": {"dL": dL, "da": da, "db": db},
            "delta_e_cie76": de_cie76,
            "delta_c": delta_c,
            "delta_h": delta_h,
            "chroma_retention_pct": retention,
            "ita_0": ita0,
            "ita_t": ita_t,
            "delta_ita": delta_ita,
            "jnd_crossed": jnd,
            "interpretation": interp,
        }
        if formula != "cie76":
            result["delta_e_{0}".format(formula)] = de
        return result

    @tool
    def view_series(self, study_id: str, panelist_id: Optional[str] = None) -> dict:
        """Return the longitudinal table for one panelist or the cohort mean.

        Args:
            study_id: Target study.
            panelist_id: Optional panelist; when omitted returns the cohort mean.

        Returns:
            A series of per-checkpoint rows.
        """
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error("unknown study")
        if panelist_id is not None and panelist_id not in study.panelist_ids:
            return self._error("panelist not in study cohort")
        applied = [pid for pid in study.panelist_ids
                   if self._ws(study_id, pid) is not None
                   and self.config.panelists[pid].status != "withdrawn"]
        if panelist_id is not None:
            applied = [panelist_id] if panelist_id in applied else []
        rows = []
        for label in study.checkpoint_schedule:
            L_vals, a_vals, b_vals = [], [], []
            de_vals, ret_vals, tr_vals, di_vals, wear_vals = [], [], [], [], []
            for pid in applied:
                ws = self._ws(study_id, pid)
                cp = self._cp(study, pid, label)
                if ws is None or cp is None:
                    continue
                cms = [cm for cm in self.config.color_measurements.values()
                       if cm.checkpoint_id == cp.checkpoint_id and cm.panelist_id == pid and cm.valid]
                if cms:
                    cm = sorted(cms, key=lambda m: m.measurement_id)[-1]
                    L_vals.append(cm.lab["L"])
                    a_vals.append(cm.lab["a"])
                    b_vals.append(cm.lab["b"])
                    de_vals.append(self._cie76(ws.baseline_lab, cm.lab))
                    base_chroma = self._chroma(ws.baseline_lab)
                    cur_chroma = self._chroma(cm.lab)
                    ret_vals.append(100.0 * cur_chroma / base_chroma if base_chroma else 0.0)
                tts = [tt for tt in self.config.transfer_tests.values()
                       if tt.checkpoint_id == cp.checkpoint_id and tt.panelist_id == pid]
                if tts:
                    tr_vals.append(sorted(tts, key=lambda x: x.transfer_id)[-1].transfer_area_pct)
                des = [de_ for de_ in self.config.diary_entries.values()
                       if de_.checkpoint_id == cp.checkpoint_id and de_.panelist_id == pid]
                if des:
                    di_vals.append(sorted(des, key=lambda x: x.entry_id)[-1].vas.get("overall_liking", 0))
                egs = [eg for eg in self.config.expert_grades.values()
                       if eg.checkpoint_id == cp.checkpoint_id and eg.panelist_id == pid]
                if egs:
                    wear_vals.append(sum(eg.wear_score for eg in egs) / len(egs))

            def avg(vals):
                return round(self._mean(vals), 1) if vals else None

            rows.append({
                "checkpoint": label,
                "L": avg(L_vals),
                "a": avg(a_vals),
                "b": avg(b_vals),
                "delta_e": avg(de_vals),
                "retention_pct": avg(ret_vals),
                "transfer_area_pct": avg(tr_vals),
                "diary_overall": avg(di_vals),
                "wear_score": avg(wear_vals),
            })
        return {
            "study_id": study_id,
            "endpoint": panelist_id if panelist_id else "cohort_mean",
            "series": rows,
        }

    @tool
    def record_hypothesis(self, study_id: str, text: str) -> dict:
        """Append free-text notes to the study's hypotheses log.

        Args:
            study_id: Target study.
            text: Free-text hypothesis note.

        Returns:
            Confirmation with the updated hypotheses list.
        """
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error("unknown study")
        study.hypotheses.append(text)
        return {"study_id": study_id, "hypotheses": list(study.hypotheses)}

    @tool
    def generate_report(self, study_id: str) -> dict:
        """Assemble the COLIPA-structured report and compute claim endpoints.

        Args:
            study_id: Target study.

        Returns:
            The Report record with valid flag and missing sections, or a refusal.
        """
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error("unknown study")
        applied = [pid for pid in study.panelist_ids
                   if self._ws(study_id, pid) is not None
                   and self.config.panelists[pid].status != "withdrawn"]
        if len(applied) < 4:
            return self._error("cannot generate valid report: fewer than 4 valid panelists")
        total_required = len(applied) * 24
        total_achieved = 0
        for pid in applied:
            images = 0
            colors = 0
            for label in study.checkpoint_schedule:
                cp = self._cp(study, pid, label)
                if cp is None:
                    continue
                if cp.captures.get("image"):
                    images += 1
                if any(cm.valid for cm in self.config.color_measurements.values()
                       if cm.checkpoint_id == cp.checkpoint_id and cm.panelist_id == pid):
                    colors += 1
            transfers = sum(1 for tt in self.config.transfer_tests.values() if tt.panelist_id == pid)
            diaries = sum(1 for de in self.config.diary_entries.values() if de.panelist_id == pid)
            experts = sum(1 for eg in self.config.expert_grades.values() if eg.panelist_id == pid)
            total_achieved += (min(7, images) + min(7, colors) + min(3, transfers)
                               + min(4, diaries) + min(3, experts))
        completeness = round(total_achieved / total_required, 2) if total_required else 0.0
        invalid_color = any(not cm.valid for cm in self.config.color_measurements.values()
                            if cm.panelist_id in applied)
        invalid_transfer = any(not tt.valid for tt in self.config.transfer_tests.values()
                               if tt.panelist_id in applied)
        skips_ok = all(self._ws(study_id, pid).skips <= 2 for pid in applied
                       if self._ws(study_id, pid) is not None)
        color_ok = True
        for pid in applied:
            cp0 = self._cp(study, pid, study.checkpoint_schedule[0])
            has_t0 = cp0 is not None and any(cm.valid for cm in self.config.color_measurements.values()
                                             if cm.checkpoint_id == cp0.checkpoint_id and cm.panelist_id == pid)
            later = 0
            for label in study.checkpoint_schedule[1:]:
                cp = self._cp(study, pid, label)
                if cp is None:
                    continue
                if any(cm.valid for cm in self.config.color_measurements.values()
                       if cm.checkpoint_id == cp.checkpoint_id and cm.panelist_id == pid):
                    later += 1
            if not has_t0 or later < 4:
                color_ok = False
        total_transfers = sum(1 for tt in self.config.transfer_tests.values() if tt.panelist_id in applied)
        total_diaries = sum(1 for de in self.config.diary_entries.values() if de.panelist_id in applied)
        total_experts = sum(1 for eg in self.config.expert_grades.values() if eg.panelist_id in applied)
        missing_sections = []
        if completeness < 0.75:
            missing_sections.append("data_completeness")
        if invalid_color or invalid_transfer:
            missing_sections.append("valid_measurements")
        if not color_ok:
            missing_sections.append("per_panelist_color_series")
        if total_transfers < 3:
            missing_sections.append("transfer_tests")
        if total_diaries < 4:
            missing_sections.append("vas_diaries")
        if total_experts < 3:
            missing_sections.append("expert_grades")
        if not skips_ok:
            missing_sections.append("checkpoint_skips")
        if missing_sections:
            return {
                "error": "cannot generate valid report: " + ", ".join(missing_sections),
                "missing_sections": missing_sections,
            }
        ep_label = self._endpoint_label(study)
        ret8 = []
        ox8 = []
        for pid in applied:
            ws = self._ws(study_id, pid)
            cp = self._cp(study, pid, ep_label)
            if ws is None or cp is None:
                continue
            cms = [cm for cm in self.config.color_measurements.values()
                   if cm.checkpoint_id == cp.checkpoint_id and cm.panelist_id == pid and cm.valid]
            if cms:
                cm = sorted(cms, key=lambda m: m.measurement_id)[-1]
                base_chroma = self._chroma(ws.baseline_lab)
                cur_chroma = self._chroma(cm.lab)
                ret8.append(100.0 * cur_chroma / base_chroma if base_chroma else 0.0)
                ox8.append(self._cie76(ws.baseline_lab, cm.lab))
        tr8 = []
        for pid in applied:
            area = self._area_at(study, pid, ep_label)
            if area is not None:
                tr8.append(area)
        mean_ret = self._mean(ret8)
        sd_ret = self._sd(ret8)
        mean_tr = self._mean(tr8)
        sd_tr = self._sd(tr8)
        mean_ox = self._mean(ox8)
        sd_ox = self._sd(ox8)
        transfer_grade = round(max(0.0, min(9.0, 9.0 - 0.12 * mean_tr)), 1)
        oxidation_grade = round(max(0.0, min(9.0, 10.0 - mean_ox)), 1)
        mean_ret = min(100.0, mean_ret)
        endpoints = ReportEndpoints(
            color_retention_8h_pct=round(mean_ret, 1),
            transfer_resistance_grade=transfer_grade,
            oxidation_stability_grade=oxidation_grade,
        )
        product = self.config.products[study.product_id]
        jnd_h = self._time_to_jnd(study, applied)
        if jnd_h is None:
            jnd_h = self._offset(study.checkpoint_schedule[-1])
        report_id = "rep_{0}".format(study_id.replace("study_ws_", "ws"))
        sections = ReportSections(
            identification={
                "title": "Wear-test clinical evaluation — {0} {1} {2}".format(study.product_id, product.name, product.shade),
                "lab": "Independent Cosmetic Testing Laboratory",
                "product": study.product_id,
                "report_date": self.config.current_time,
            },
            objective="Substantiate 8-hour wear, transfer resistance, and oxidation stability claims.",
            test_schedule="Single {0}-hour cycle, checkpoints {1}; {2} panelists.".format(
                int(self._offset(study.checkpoint_schedule[-1])),
                ", ".join(study.checkpoint_schedule),
                len(applied),
            ),
            methodology=self._methodology_text(study),
            statistics="Mean ± SD across {0} panelists; n=3 repeats per site.".format(len(applied)),
            results={
                "color_retention_8h_pct": {"mean": round(mean_ret, 1), "sd": round(sd_ret, 1)},
                "transfer_resistance_grade": {"mean": transfer_grade, "sd": round(sd_tr, 1)},
                "oxidation_stability_grade": {"mean": oxidation_grade, "sd": round(sd_ox, 1)},
                "time_to_jnd_h": round(jnd_h, 1),
            },
            discussion=self._discussion_text(mean_ret, transfer_grade, oxidation_grade),
            conclusion=self._conclusion_text(mean_ret, transfer_grade, oxidation_grade),
            signatures=[e.name for e in sorted(self.config.experts.values(), key=lambda x: x.expert_id)][:2],
            summary="8h retention {0}±{1}%; transfer resistance grade {2}±{3}; oxidation stability grade {4}±{5}.".format(
                round(mean_ret, 1), round(sd_ret, 1), transfer_grade, round(sd_tr, 1), oxidation_grade, round(sd_ox, 1)),
        )
        report = Report(
            report_id=report_id,
            study_id=study_id,
            sections=sections,
            endpoints=endpoints,
            data_completeness=completeness,
            valid=True,
            status="complete",
        )
        self.config.reports[report_id] = report
        study.status = "report_ready"
        return report.model_dump()

    @tool
    def submit_review(self, study_id: str) -> dict:
        """Compare the report's claim endpoints against hidden product truth and score accuracy.

        Args:
            study_id: Target study.

        Returns:
            Scorecard with per-dimension accuracy, verdict, and success boolean.
        """
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error("unknown study")
        report_id = "rep_{0}".format(study_id.replace("study_ws_", "ws"))
        report = self.config.reports.get(report_id)
        if report is None or not report.valid:
            return {"success": False, "report_valid": False, "reason": "no valid report to submit"}
        reported = report.endpoints
        truth = self._intrinsic_truth(study)
        wear_margin = abs(reported.color_retention_8h_pct - truth["true_retention_8h_pct"])
        transfer_margin = abs(reported.transfer_resistance_grade - truth["true_transfer_grade"])
        oxidation_margin = abs(reported.oxidation_stability_grade - truth["true_oxidation_grade"])
        wear_pass = wear_margin <= 5.0
        transfer_pass = transfer_margin <= 1.0
        oxidation_pass = oxidation_margin <= 1.0
        success = report.valid and wear_pass and transfer_pass and oxidation_pass
        margins = {"wear": wear_margin, "transfer": transfer_margin, "oxidation": oxidation_margin}
        verdict = self._verdict(wear_pass, transfer_pass, oxidation_pass, report.valid, margins)
        report.status = "submitted"
        study.status = "submitted"
        product = self.config.products[study.product_id]
        return {
            "study_id": study_id,
            "product_id": product.product_id,
            "reported": {
                "color_retention_8h_pct": reported.color_retention_8h_pct,
                "transfer_resistance_grade": reported.transfer_resistance_grade,
                "oxidation_stability_grade": reported.oxidation_stability_grade,
            },
            "truth": {
                "true_retention_8h_pct": truth["true_retention_8h_pct"],
                "true_transfer_grade": truth["true_transfer_grade"],
                "true_oxidation_grade": truth["true_oxidation_grade"],
            },
            "accuracy": {
                "wear_claim": "pass" if wear_pass else "fail",
                "transfer_claim": "pass" if transfer_pass else "fail",
                "oxidation_claim": "pass" if oxidation_pass else "fail",
            },
            "report_valid": report.valid,
            "overall_verdict": verdict,
            "success": success,
        }


TOOL_CLASS = WearLab
