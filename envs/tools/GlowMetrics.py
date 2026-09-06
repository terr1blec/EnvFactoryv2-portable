"""GlowMetrics — Cosmetic Quality & Performance Testing Lab.

A contract cosmetics-testing lab simulation. The agent is the lead scientist hired
by brand Lumière to verify performance claims on six color-cosmetic products
(shade match, texture, coverage, oxidation resistance, long wear, transfer
resistance) using a panelist roster, instruments with decaying calibration,
consumable test kits, a 30-day deadline, and a budget. Hidden per-product
formulation attributes deterministically drive every outcome; the agent must infer
each product's true behavior and each claim's pass threshold, then submit a claims
verification report.
"""

import math
import random
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# =====================================================================
# Database Schema
# =====================================================================


class Lab(BaseModel):
    """Global simulation state for the lab."""

    lab_id: str = Field(default="glowmetrics-001", description="Lab identifier")
    day: int = Field(default=1, ge=1, le=30, description="Current calendar day, 1..30")
    budget: float = Field(default=4000.0, ge=0, description="Testing currency in dollars")
    call_limit: int = Field(default=200, ge=1, description="Maximum tool calls before the run is lost")
    total_calls: int = Field(default=0, ge=0, description="Cumulative tool calls")
    deadline_day: int = Field(default=30, ge=1, description="Day submit_report must be called on or before")
    test_kits: int = Field(default=40, ge=0, description="Consumable test kits")
    report_submitted: bool = Field(default=False, description="True after a successful submit_report")
    is_active: bool = Field(default=True, description="False after a win/loss is declared")
    total_hours: int = Field(default=0, ge=0, description="Cumulative hours elapsed since day 1")
    sample_seq: int = Field(default=0, ge=0, description="Sample id counter")
    measurement_seq: int = Field(default=0, ge=0, description="Measurement id counter")
    wear_seq: int = Field(default=0, ge=0, description="Wear session id counter")
    checkin_seq: int = Field(default=0, ge=0, description="Wear check-in id counter")
    report_seq: int = Field(default=0, ge=0, description="Report id counter")
    noise_seq: int = Field(default=0, ge=0, description="Seeded noise counter")


class Product(BaseModel):
    """A tested cosmetic item (Lumière launch batch). Formulation attributes are hidden."""

    product_id: str = Field(..., description="Unique id, e.g. prod_01")
    name: str = Field(..., description="Display name")
    brand: str = Field(default="Lumière", description="Sponsor brand")
    category: str = Field(..., description="foundation, concealer, lipstick, or eyeshadow")
    shade_name: str = Field(..., description="Marketing shade name")
    shade_lab: Optional[Dict[str, float]] = Field(default=None, description="Measured CIELAB color; null until first instrument measurement")
    claim_ids: List[str] = Field(default_factory=list, description="Foreign keys to Claim entities")
    undertone: str = Field(default="neutral", description="Hidden undertone used for shade-match verdicts")
    true_shade_lab: Dict[str, float] = Field(default_factory=dict, description="Hidden true CIELAB color of the bulk product")
    pigment_dispersion: float = Field(default=60.0, ge=0, le=100, description="Hidden 0-100; higher = smoother film, higher coverage, slower darkening")
    volatile_oil_pct: float = Field(default=10.0, ge=0, le=40, description="Hidden 0-40; higher = faster oxidative darkening")
    nonvolatile_oil_pct: float = Field(default=25.0, ge=0, le=40, description="Hidden 0-40; higher = slower oxidative darkening")
    antioxidant_level: float = Field(default=50.0, ge=0, le=100, description="Hidden 0-100; higher = slower oxidative darkening")
    film_former_strength: float = Field(default=60.0, ge=0, le=100, description="Hidden 0-100; raises wear coverage retention")
    water_resistance: float = Field(default=60.0, ge=0, le=100, description="Hidden 0-100; lowers smudge/transfer")
    texture_viscosity_cP: float = Field(default=20000.0, ge=1000, le=1_000_000, description="Hidden bulk viscosity at low shear")
    texture_yield_stress: float = Field(default=30.0, ge=0, le=300, description="Hidden yield stress in Pa")
    oxidation_rate: float = Field(default=0.5, ge=0, le=2.5, description="Hidden base color drift rate in ΔE/day at 40 C")


class Claim(BaseModel):
    """A marketing claim to substantiate. Pass/fail truth and threshold are hidden."""

    claim_id: str = Field(..., description="Unique id, e.g. clm_01")
    product_id: str = Field(..., description="Foreign key to the owning Product")
    claim_type: str = Field(..., description="shade_match, texture, coverage, oxidation_resistance, long_wear, or transfer_resistance")
    claim_text: str = Field(..., description="Marketing claim text")
    claimed_level: str = Field(..., description="The level the brand asserts, e.g. full, medium, seamless, weightless, 8h, 12h")
    status: str = Field(default="unverified", description="unverified initially; only submit_report changes it")
    evidence_types: List[str] = Field(default_factory=list, description="Subset of shade_msr, texture_msr, coverage_msr, oxidation_series, wear_checks")
    hidden_threshold: float = Field(default=2.0, description="Hidden pass boundary")
    true_outcome: bool = Field(default=False, description="Hidden: whether the product actually meets the claim")


class Panelist(BaseModel):
    """Volunteer whose measured skin tone is the shade-match reference."""

    panelist_id: str = Field(..., description="Unique id, pnl_01..pnl_10")
    name: str = Field(..., description="Display name")
    skin_lab: Dict[str, float] = Field(..., description="Measured skin tone as {L, a, b}")
    tone_cluster: str = Field(..., description="very_light, light_cool, light_warm, medium, deep, or very_deep")
    undertone: str = Field(..., description="cool, neutral, warm, or olive")
    session_fee: float = Field(default=60.0, ge=0, description="Cost per session")
    skin_type: str = Field(..., description="dry, oily, or combination")
    available: bool = Field(default=True, description="False after a session that day; reset at midnight")


class Instrument(BaseModel):
    """A lab instrument whose calibration decays with use."""

    instrument_id: str = Field(..., description="Unique id")
    name: str = Field(..., description="Display name")
    type: str = Field(..., description="spectrophotometer, rheometer, drawdown_kit, climate_chamber, or oxidation_oven")
    calibration: float = Field(default=100.0, ge=0, le=100, description="Hidden 0-100; starts 100 and drifts down with use")
    cal_band: str = Field(default="calibrated", description="calibrated (>=70), degraded (<70), uncalibrated (<40)")
    uses_since_cal: int = Field(default=0, ge=0, description="Increments per use; calibrate_instrument resets")
    calibration_cost: float = Field(default=200.0, ge=0, description="Budget cost to restore calibration to 100")
    drift_per_use: float = Field(default=5.0, ge=0, description="Hidden decay per use")


class Sample(BaseModel):
    """A prepared test portion of a product."""

    sample_id: str = Field(..., description="Unique id, smp_...")
    product_id: str = Field(..., description="Foreign key to the Product sampled")
    form: str = Field(default="stored", description="Test form: bulk, drawdown, stored, or worn")
    storage_condition: str = Field(default="room_temperature", description="Chamber assignment for oxidation/stability")
    created_day: int = Field(default=1, ge=1, description="Day the sample was prepared")
    age_days: int = Field(default=0, ge=0, description="Increments at each day rollover")
    condition: str = Field(default="fresh", description="fresh, aging, degraded, or contaminated")
    consumed: bool = Field(default=False, description="True after enough pulls/drawdowns have used the sample up")
    remaining_uses: int = Field(default=4, ge=0, description="Hidden number of remaining measurement pulls")
    t0_color: Dict[str, float] = Field(default_factory=dict, description="Hidden CIELAB color at creation")
    oxidation_points: List[Dict[str, object]] = Field(default_factory=list, description="Accumulated monitor_oxidation series including T0")


class Measurement(BaseModel):
    """One recorded test result."""

    measurement_id: str = Field(..., description="Unique id, msr_...")
    sample_id: str = Field(..., description="Foreign key to the tested Sample")
    instrument_id: Optional[str] = Field(default=None, description="Instrument used, or null for sensory panel")
    test_type: str = Field(..., description="shade, texture, coverage, oxidation, or wear_color")
    day: int = Field(default=1, ge=1, description="Day the measurement was recorded")
    elapsed_h: Optional[int] = Field(default=None, ge=0, le=12, description="Hour for wear-series readings, else null")
    raw_values: Dict[str, object] = Field(default_factory=dict, description="Recorded values for the reading")
    quality: float = Field(default=100.0, ge=0, le=100, description="Confidence 0-100")
    noisy: bool = Field(default=False, description="True when noise was injected")
    panelist_id: Optional[str] = Field(default=None, description="Panelist for shade/wear readings")
    wear_id: Optional[str] = Field(default=None, description="Wear session for wear_color readings")
    series: List[Dict[str, object]] = Field(default_factory=list, description="Accumulated oxidation points for oxidation measurements")


class WearSession(BaseModel):
    """A long-wear study on a product under one real-world condition."""

    wear_id: str = Field(..., description="Unique id, wr_...")
    product_id: str = Field(..., description="Foreign key to the Product worn")
    claim_id: Optional[str] = Field(default=None, description="Long-wear/transfer claim being tested, or null")
    condition: str = Field(..., description="baseline, high_humidity, activity, or food_drink")
    panelist_ids: List[str] = Field(default_factory=list, description="Panelists in the session")
    status: str = Field(default="prepared", description="prepared, applied, in_progress, completed, or failed")
    elapsed_h: int = Field(default=0, ge=0, le=12, description="Hours since application")
    checked_in: Dict[str, bool] = Field(default_factory=lambda: {"4": False, "8": False, "12": False}, description="Whether each timed check-in was recorded")
    start_day: int = Field(default=1, ge=1, description="Day the product was applied")
    sample_id: Optional[str] = Field(default=None, description="Sample used for the application")
    missed_points: List[int] = Field(default_factory=list, description="Timed points passed without a check-in")


class WearCheckIn(BaseModel):
    """Grades recorded at a timed hour for one panelist."""

    checkin_id: str = Field(..., description="Unique id, cki_...")
    wear_id: str = Field(..., description="Foreign key to the session")
    hour: int = Field(..., ge=0, le=12, description="Timed point: 4, 8, or 12")
    coverage_retention: float = Field(..., ge=0, le=100, description="Percent of original coverage remaining")
    transfer: int = Field(..., ge=0, le=5, description="0 none to 5 severe on a press-blot")
    creasing: int = Field(..., ge=0, le=5, description="0 none to 5 severe")
    fading: int = Field(..., ge=0, le=5, description="0 none to 5 severe")
    smudging: int = Field(..., ge=0, le=5, description="0 none to 5 severe")
    shade_drift: float = Field(..., ge=0, description="Color drift ΔE vs application-time shade")
    panelist_id: str = Field(..., description="Foreign key to the panelist whose face was graded")


class Report(BaseModel):
    """The deliverable submitted to the brand."""

    report_id: str = Field(..., description="Unique id, rpt_...")
    submitted_day: int = Field(default=1, ge=1, description="Submission day")
    verdicts: Dict[str, str] = Field(default_factory=dict, description="claim_id -> substantiated | not_substantiated | insufficient_evidence")
    evidence: Dict[str, List[str]] = Field(default_factory=dict, description="claim_id -> [measurement_id, ...]")
    score: float = Field(default=0.0, ge=0, le=100, description="Per-claim correctness x evidence sufficiency")


class GlowMetricsState(BaseModel):
    """Top-level scenario model holding the complete simulation state."""

    lab: Lab = Field(default_factory=Lab, description="Global lab state")
    products: Dict[str, Product] = Field(default_factory=lambda: _default_products(), description="Products under test, keyed by product_id")
    claims: Dict[str, Claim] = Field(default_factory=lambda: _default_claims(), description="Claims to verify, keyed by claim_id")
    panelists: Dict[str, Panelist] = Field(default_factory=lambda: _default_panelists(), description="Panelist roster, keyed by panelist_id")
    instruments: Dict[str, Instrument] = Field(default_factory=lambda: _default_instruments(), description="Lab instruments, keyed by instrument_id")
    samples: Dict[str, Sample] = Field(default_factory=dict, description="Prepared samples, keyed by sample_id")
    measurements: Dict[str, Measurement] = Field(default_factory=dict, description="Recorded measurements, keyed by measurement_id")
    wear_sessions: Dict[str, WearSession] = Field(default_factory=dict, description="Wear sessions, keyed by wear_id")
    wear_checkins: Dict[str, WearCheckIn] = Field(default_factory=dict, description="Wear check-in grades, keyed by checkin_id")
    report: Optional[Report] = Field(default=None, description="Submitted report")


def _default_panelists() -> Dict[str, Panelist]:
    """Build the fixed 10-panelist roster."""
    rows = [
        ("pnl_01", "Ada", {"L": 61.8, "a": 13.2, "b": 15.1}, "light_cool", "cool", "oily"),
        ("pnl_02", "Bea", {"L": 59.5, "a": 9.9, "b": 18.7}, "light_warm", "warm", "combination"),
        ("pnl_03", "Cara", {"L": 52.9, "a": 11.5, "b": 19.8}, "medium", "neutral", "dry"),
        ("pnl_04", "Dina", {"L": 66.2, "a": 9.5, "b": 15.2}, "very_light", "cool", "dry"),
        ("pnl_05", "Elif", {"L": 45.2, "a": 12.6, "b": 18.2}, "deep", "warm", "combination"),
        ("pnl_06", "Farah", {"L": 38.1, "a": 10.6, "b": 13.1}, "very_deep", "neutral", "oily"),
        ("pnl_07", "Gia", {"L": 61.0, "a": 13.9, "b": 14.9}, "light_cool", "cool", "oily"),
        ("pnl_08", "Hana", {"L": 52.4, "a": 10.9, "b": 19.1}, "medium", "olive", "dry"),
        ("pnl_09", "Ines", {"L": 45.9, "a": 12.0, "b": 18.7}, "deep", "warm", "combination"),
        ("pnl_10", "Juna", {"L": 37.5, "a": 11.2, "b": 13.6}, "very_deep", "warm", "oily"),
    ]
    return {
        pid: Panelist(
            panelist_id=pid,
            name=name,
            skin_lab=lab,
            tone_cluster=cluster,
            undertone=undertone,
            skin_type=skin_type,
        )
        for pid, name, lab, cluster, undertone, skin_type in rows
    }


def _default_products() -> Dict[str, Product]:
    """Build the six-product Lumière launch batch."""
    rows = [
        Product(
            product_id="prod_01", name="Velvet Veil Foundation", category="foundation",
            shade_name="Porcelain 01", undertone="warm", true_shade_lab={"L": 59.5, "a": 9.9, "b": 18.6},
            claim_ids=["clm_01", "clm_02", "clm_03", "clm_04"],
            pigment_dispersion=90, volatile_oil_pct=20, nonvolatile_oil_pct=24, antioxidant_level=50,
            film_former_strength=82, water_resistance=72, texture_viscosity_cP=48000,
            texture_yield_stress=55, oxidation_rate=0.9,
        ),
        Product(
            product_id="prod_02", name="Silk Canvas Foundation", category="foundation",
            shade_name="Honey 04", undertone="neutral", true_shade_lab={"L": 52.5, "a": 11.0, "b": 19.8},
            claim_ids=["clm_05", "clm_06", "clm_07"],
            pigment_dispersion=55, volatile_oil_pct=10, nonvolatile_oil_pct=30, antioxidant_level=60,
            film_former_strength=72, water_resistance=60, texture_viscosity_cP=9000,
            texture_yield_stress=2, oxidation_rate=0.5,
        ),
        Product(
            product_id="prod_03", name="Deep Glow Foundation", category="foundation",
            shade_name="Espresso 09", undertone="warm", true_shade_lab={"L": 37.8, "a": 10.9, "b": 13.5},
            claim_ids=["clm_08", "clm_09", "clm_10"],
            pigment_dispersion=88, volatile_oil_pct=8, nonvolatile_oil_pct=32, antioxidant_level=65,
            film_former_strength=55, water_resistance=75, texture_viscosity_cP=60000,
            texture_yield_stress=70, oxidation_rate=0.2,
        ),
        Product(
            product_id="prod_04", name="Petal Concealer", category="concealer",
            shade_name="Rose 02", undertone="neutral", true_shade_lab={"L": 55.0, "a": 10.5, "b": 17.0},
            claim_ids=["clm_11", "clm_12"],
            pigment_dispersion=92, volatile_oil_pct=12, nonvolatile_oil_pct=28, antioxidant_level=55,
            film_former_strength=78, water_resistance=85, texture_viscosity_cP=35000,
            texture_yield_stress=40, oxidation_rate=0.4,
        ),
        Product(
            product_id="prod_05", name="Crimson Velvet Lipstick", category="lipstick",
            shade_name="Crimson 05", undertone="cool", true_shade_lab={"L": 34.0, "a": 38.0, "b": 18.0},
            claim_ids=["clm_13", "clm_14", "clm_15"],
            pigment_dispersion=75, volatile_oil_pct=35, nonvolatile_oil_pct=25, antioxidant_level=35,
            film_former_strength=45, water_resistance=40, texture_viscosity_cP=120000,
            texture_yield_stress=200, oxidation_rate=1.2,
        ),
        Product(
            product_id="prod_06", name="Moonlight Palette", category="eyeshadow",
            shade_name="Moon Taupe 01", undertone="neutral", true_shade_lab={"L": 48.0, "a": 12.0, "b": 8.0},
            claim_ids=["clm_16", "clm_17"],
            pigment_dispersion=80, volatile_oil_pct=5, nonvolatile_oil_pct=15, antioxidant_level=50,
            film_former_strength=70, water_resistance=88, texture_viscosity_cP=5000,
            texture_yield_stress=5, oxidation_rate=0.3,
        ),
    ]
    return {p.product_id: p for p in rows}


def _default_claims() -> Dict[str, Claim]:
    """Build the contract claims (hidden true outcomes vary)."""
    rows = [
        Claim(claim_id="clm_01", product_id="prod_01", claim_type="shade_match", claim_text="seamless match for Light Warm", claimed_level="seamless", evidence_types=["shade_msr"], hidden_threshold=2.0, true_outcome=True),
        Claim(claim_id="clm_02", product_id="prod_01", claim_type="coverage", claim_text="full coverage", claimed_level="full", evidence_types=["coverage_msr"], hidden_threshold=0.97, true_outcome=True),
        Claim(claim_id="clm_03", product_id="prod_01", claim_type="long_wear", claim_text="12-hour wear", claimed_level="12h", evidence_types=["wear_checks"], hidden_threshold=80.0, true_outcome=True),
        Claim(claim_id="clm_04", product_id="prod_01", claim_type="oxidation_resistance", claim_text="won't oxidize for 8 hours", claimed_level="8h", evidence_types=["oxidation_series"], hidden_threshold=2.0, true_outcome=False),
        Claim(claim_id="clm_05", product_id="prod_02", claim_type="coverage", claim_text="medium coverage", claimed_level="medium", evidence_types=["coverage_msr"], hidden_threshold=0.97, true_outcome=True),
        Claim(claim_id="clm_06", product_id="prod_02", claim_type="texture", claim_text="weightless texture", claimed_level="weightless", evidence_types=["texture_msr"], hidden_threshold=15000.0, true_outcome=True),
        Claim(claim_id="clm_07", product_id="prod_02", claim_type="long_wear", claim_text="8-hour wear", claimed_level="8h", evidence_types=["wear_checks"], hidden_threshold=80.0, true_outcome=True),
        Claim(claim_id="clm_08", product_id="prod_03", claim_type="coverage", claim_text="full coverage", claimed_level="full", evidence_types=["coverage_msr"], hidden_threshold=0.97, true_outcome=True),
        Claim(claim_id="clm_09", product_id="prod_03", claim_type="long_wear", claim_text="12-hour wear", claimed_level="12h", evidence_types=["wear_checks"], hidden_threshold=80.0, true_outcome=False),
        Claim(claim_id="clm_10", product_id="prod_03", claim_type="oxidation_resistance", claim_text="won't oxidize", claimed_level="8h", evidence_types=["oxidation_series"], hidden_threshold=2.0, true_outcome=True),
        Claim(claim_id="clm_11", product_id="prod_04", claim_type="coverage", claim_text="full coverage", claimed_level="full", evidence_types=["coverage_msr"], hidden_threshold=0.97, true_outcome=True),
        Claim(claim_id="clm_12", product_id="prod_04", claim_type="transfer_resistance", claim_text="no transfer", claimed_level="8h", evidence_types=["wear_checks"], hidden_threshold=2.0, true_outcome=True),
        Claim(claim_id="clm_13", product_id="prod_05", claim_type="long_wear", claim_text="12-hour wear", claimed_level="12h", evidence_types=["wear_checks"], hidden_threshold=80.0, true_outcome=False),
        Claim(claim_id="clm_14", product_id="prod_05", claim_type="transfer_resistance", claim_text="no transfer", claimed_level="8h", evidence_types=["wear_checks"], hidden_threshold=2.0, true_outcome=False),
        Claim(claim_id="clm_15", product_id="prod_05", claim_type="oxidation_resistance", claim_text="won't oxidize", claimed_level="8h", evidence_types=["oxidation_series"], hidden_threshold=2.0, true_outcome=False),
        Claim(claim_id="clm_16", product_id="prod_06", claim_type="long_wear", claim_text="8-hour wear", claimed_level="8h", evidence_types=["wear_checks"], hidden_threshold=80.0, true_outcome=True),
        Claim(claim_id="clm_17", product_id="prod_06", claim_type="transfer_resistance", claim_text="no transfer", claimed_level="8h", evidence_types=["wear_checks"], hidden_threshold=2.0, true_outcome=True),
    ]
    return {c.claim_id: c for c in rows}


def _default_instruments() -> Dict[str, Instrument]:
    """Build the five lab instruments."""
    rows = [
        Instrument(instrument_id="spectro_01", name="Konica-style spectrophotometer", type="spectrophotometer", drift_per_use=5.0),
        Instrument(instrument_id="rheo_01", name="Brookfield-style rheometer", type="rheometer", drift_per_use=6.0),
        Instrument(instrument_id="drawdown_01", name="Leneta drawdown kit", type="drawdown_kit", drift_per_use=4.0),
        Instrument(instrument_id="chamber_01", name="Climate chamber", type="climate_chamber", drift_per_use=3.0),
        Instrument(instrument_id="oven_01", name="Oxidation oven", type="oxidation_oven", drift_per_use=3.0),
    ]
    return {i.instrument_id: i for i in rows}


DATABASE_SCHEMA = [
    Lab,
    Product,
    Claim,
    Panelist,
    Instrument,
    Sample,
    Measurement,
    WearSession,
    WearCheckIn,
    Report,
    GlowMetricsState,
]


# =====================================================================
# Environment Class
# =====================================================================

_STORAGE_CONDITIONS = {"room_temperature", "accelerated_40C", "accelerated_45C", "high_humidity", "light_exposure"}
_WEAR_CONDITIONS = {"baseline", "high_humidity", "activity", "food_drink"}
_CHAMBER_RENTAL_PER_DAY = 15.0


class GlowMetrics:
    """Contract cosmetics-testing lab simulation."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = GlowMetricsState(**config)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _bump_calls(self) -> None:
        self.config.lab.total_calls += 1
        if self.config.lab.total_calls >= self.config.lab.call_limit:
            self.config.lab.is_active = False

    def _next_id(self, prefix: str, seq_field: str) -> str:
        n = getattr(self.config.lab, seq_field) + 1
        setattr(self.config.lab, seq_field, n)
        return f"{prefix}_{n:03d}"

    def _rng(self) -> random.Random:
        seed = 100000 + self.config.lab.noise_seq
        self.config.lab.noise_seq += 1
        return random.Random(seed)

    def _cie76(self, lab1: Dict[str, float], lab2: Dict[str, float]) -> float:
        return math.sqrt(
            (lab1["L"] - lab2["L"]) ** 2
            + (lab1["a"] - lab2["a"]) ** 2
            + (lab1["b"] - lab2["b"]) ** 2
        )

    def _update_cal_band(self, inst: Instrument) -> None:
        if inst.calibration >= 70:
            inst.cal_band = "calibrated"
        elif inst.calibration >= 40:
            inst.cal_band = "degraded"
        else:
            inst.cal_band = "uncalibrated"

    def _degrade_on_use(self, inst: Instrument) -> None:
        inst.calibration = max(0.0, inst.calibration - inst.drift_per_use)
        self._update_cal_band(inst)

    def _consume_sample(self, sample: Sample, uses: int = 1) -> None:
        sample.remaining_uses = max(0, sample.remaining_uses - uses)
        if sample.remaining_uses <= 0:
            sample.consumed = True

    def _accel_factor(self, condition: str) -> float:
        return {
            "room_temperature": 1.0,
            "accelerated_40C": 4.0,
            "accelerated_45C": 8.0,
            "high_humidity": 1.5,
            "light_exposure": 2.5,
        }.get(condition, 1.0)

    def _update_sample_condition(self, sample: Sample) -> None:
        eff = sample.age_days * self._accel_factor(sample.storage_condition)
        if eff >= 20:
            sample.condition = "contaminated"
        elif eff >= 12:
            sample.condition = "degraded"
        elif eff >= 5:
            sample.condition = "aging"
        else:
            sample.condition = "fresh"

    def _effective_quality(self, instrument: Optional[Instrument], sample: Optional[Sample]) -> float:
        q = 95.0
        if instrument is not None:
            cal = instrument.calibration
            if cal >= 70:
                q = 95.0
            elif cal >= 40:
                q = 60.0 + cal * 0.4
            else:
                q = 30.0
        if sample is not None:
            if sample.condition == "contaminated":
                q -= 30.0
            elif sample.condition == "degraded":
                q -= 15.0
        return round(max(5.0, q), 1)

    def _record_measurement(
        self,
        sample_id: str,
        instrument_id: Optional[str],
        test_type: str,
        raw_values: Dict[str, object],
        quality: float,
        noisy: bool,
        elapsed_h: Optional[int] = None,
        panelist_id: Optional[str] = None,
        wear_id: Optional[str] = None,
        series: Optional[List[Dict[str, object]]] = None,
    ) -> Measurement:
        mid = self._next_id("msr", "measurement_seq")
        m = Measurement(
            measurement_id=mid,
            sample_id=sample_id,
            instrument_id=instrument_id,
            test_type=test_type,
            day=self.config.lab.day,
            elapsed_h=elapsed_h,
            raw_values=raw_values,
            quality=quality,
            noisy=noisy,
            panelist_id=panelist_id,
            wear_id=wear_id,
            series=series or [],
        )
        self.config.measurements[mid] = m
        return m

    def _map_descriptors(self, viscosity: float, yield_stress: float) -> List[str]:
        desc: List[str] = []
        if viscosity < 15000 and yield_stress < 10:
            desc.append("weightless")
        elif 15000 <= viscosity <= 60000 and yield_stress >= 8:
            desc.append("creamy")
        if viscosity > 90000:
            desc.append("tacky")
            desc.append("sticky")
        if viscosity < 12000:
            desc.append("silky")
        if yield_stress < 80 and viscosity < 60000 and not (viscosity < 15000 and yield_stress < 10):
            desc.append("spreadable")
        return desc

    def _oxidation_modifier(self, product: Product) -> float:
        lightness = product.true_shade_lab["L"] / 45.0
        oil = 1.0 + (product.volatile_oil_pct - product.nonvolatile_oil_pct) / 100.0
        antioxidant = 1.0 + (50.0 - product.antioxidant_level) / 100.0
        pigment = 1.0 - (product.pigment_dispersion - 60.0) / 300.0
        return max(0.2, min(3.0, lightness * oil * antioxidant * pigment))

    def _point_from_delta(self, product: Product, deltaE: float) -> Dict[str, float]:
        L0 = product.true_shade_lab["L"]
        a0 = product.true_shade_lab["a"]
        b0 = product.true_shade_lab["b"]
        dL = deltaE * 0.90
        da = deltaE * 0.35
        db = deltaE * 0.25
        L = max(0.0, L0 - dL)
        a = a0 - da
        b = b0 - db
        C = math.sqrt(a * a + b * b)
        h = math.degrees(math.atan2(b, a)) % 360
        delta_actual = math.sqrt(dL * dL + da * da + db * db)
        return {"L": round(L, 2), "C": round(C, 2), "h": round(h, 2), "deltaE": round(delta_actual, 2)}

    def _oxidation_state(self, sample: Sample, product: Product) -> Dict[str, float]:
        accel = self._accel_factor(sample.storage_condition)
        eff = sample.age_days * accel / 4.0
        deltaE = product.oxidation_rate * eff * self._oxidation_modifier(product)
        return self._point_from_delta(product, deltaE)

    def _oxidation_trend(self, points: List[Dict[str, object]]) -> str:
        if len(points) < 2:
            return "stable"
        first = float(points[0].get("deltaE_vs_t0", 0.0))
        last = float(points[-1].get("deltaE_vs_t0", 0.0))
        if last - first > 0.5:
            return "darkening"
        if last - first < -0.5:
            return "drifting"
        return "stable"

    def _wear_claim_for(self, product_id: str) -> Optional[str]:
        for cid in sorted(self.config.claims):
            c = self.config.claims[cid]
            if c.product_id == product_id and c.claim_type in ("long_wear", "transfer_resistance"):
                return cid
        return None

    def _wear_grades(self, session: WearSession, product: Product, panelist: Panelist, hour: int) -> Dict[str, float]:
        cond_factor = {"baseline": 1.0, "high_humidity": 1.25, "activity": 1.35, "food_drink": 1.2}.get(session.condition, 1.0)
        skin_factor = {"oily": 1.15, "combination": 1.05, "dry": 1.0}.get(panelist.skin_type, 1.0)

        film_factor = (110.0 - product.film_former_strength) / 50.0
        loss = hour * 1.8 * film_factor * cond_factor * skin_factor
        coverage_retention = round(max(0.0, min(100.0, 100.0 - loss)), 1)

        water_factor = (120.0 - product.water_resistance) / 20.0
        transfer = int(round((hour / 12.0) * water_factor * cond_factor * skin_factor))
        creasing = int(round((hour / 12.0) * ((120.0 - product.film_former_strength) / 20.0) * (0.5 + 0.5 * cond_factor) * skin_factor))

        lightness = product.true_shade_lab["L"] / 45.0
        oil_factor = 1.0 + (product.volatile_oil_pct - product.nonvolatile_oil_pct) / 150.0
        fading = int(round((hour / 12.0) * 1.2 * lightness * oil_factor * (0.6 + 0.4 * cond_factor)))
        smudging = int(round((hour / 12.0) * water_factor * 0.8 * cond_factor * skin_factor))

        drift_rate = (
            product.oxidation_rate
            * 2.0
            * lightness
            * (1.0 + (product.volatile_oil_pct - product.nonvolatile_oil_pct) / 100.0)
            * (1.0 + (50.0 - product.antioxidant_level) / 100.0)
        )
        shade_drift = drift_rate * (hour / 8.0) * (0.8 + 0.2 * cond_factor)
        if panelist.skin_type == "oily":
            shade_drift *= 1.05
        shade_drift = round(shade_drift, 2)

        return {
            "coverage_retention": coverage_retention,
            "transfer": transfer,
            "creasing": creasing,
            "fading": fading,
            "smudging": smudging,
            "shade_drift": shade_drift,
        }

    def _evidence_sufficient(self, claim: Claim, evidence_ids: List[str]) -> bool:
        etype = claim.claim_type

        if etype == "shade_match":
            count = 0
            pids: List[str] = []
            for mid in evidence_ids or []:
                m = self.config.measurements.get(mid)
                if m is None or m.test_type != "shade":
                    continue
                sample = self.config.samples.get(m.sample_id)
                if sample is None or sample.product_id != claim.product_id:
                    continue
                count += 1
                if m.panelist_id and m.panelist_id not in pids:
                    pids.append(m.panelist_id)
            return count >= 2 and len(pids) >= 2

        if etype == "texture":
            instrumentals: List[Measurement] = []
            sensorys: List[Measurement] = []
            for mid in evidence_ids or []:
                m = self.config.measurements.get(mid)
                if m is None or m.test_type != "texture":
                    continue
                sample = self.config.samples.get(m.sample_id)
                if sample is None or sample.product_id != claim.product_id:
                    continue
                if m.instrument_id == "rheo_01":
                    instrumentals.append(m)
                elif m.instrument_id is None:
                    sensorys.append(m)
            if len(instrumentals) >= 1 and len(sensorys) >= 1:
                return True
            if len(instrumentals) >= 2:
                vals: List[float] = []
                for m in instrumentals:
                    v = m.raw_values.get("viscosity_cP")
                    if v is not None:
                        vals.append(float(v))
                if len(vals) >= 2:
                    v1, v2 = vals[0], vals[1]
                    if abs(v1 - v2) <= 0.15 * max(v1, v2, 1.0):
                        return True
            return False

        if etype == "coverage":
            count = 0
            for mid in evidence_ids or []:
                m = self.config.measurements.get(mid)
                if m is None or m.test_type != "coverage":
                    continue
                sample = self.config.samples.get(m.sample_id)
                if sample is None or sample.product_id != claim.product_id:
                    continue
                count += 1
            return count >= 1

        if etype == "oxidation_resistance":
            seen: List[tuple] = []
            has_t0 = False
            for mid in evidence_ids or []:
                m = self.config.measurements.get(mid)
                if m is None or m.test_type != "oxidation":
                    continue
                sample = self.config.samples.get(m.sample_id)
                if sample is None or sample.product_id != claim.product_id:
                    continue
                for p in m.series:
                    key = (m.sample_id, p.get("day"), p.get("age_days"))
                    if key not in seen:
                        seen.append(key)
                    if p.get("deltaE_vs_t0") == 0.0:
                        has_t0 = True
            return len(seen) >= 3 and has_t0

        if etype in ("long_wear", "transfer_resistance"):
            wear_ids: List[str] = []
            for mid in evidence_ids or []:
                m = self.config.measurements.get(mid)
                if m is None or m.test_type != "wear_color" or not m.wear_id:
                    continue
                if m.wear_id not in wear_ids:
                    wear_ids.append(m.wear_id)
            for wid in wear_ids:
                session = self.config.wear_sessions.get(wid)
                if session is None or session.product_id != claim.product_id:
                    continue
                if (
                    session.status == "completed"
                    and len(session.panelist_ids) >= 2
                    and all(session.checked_in.get(str(h), False) for h in (4, 8, 12))
                ):
                    return True
            return False

        return False

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def get_lab_status(self) -> dict:
        """Return a global snapshot of the lab.

        Args:
            None.

        Returns:
            Dictionary with day, budget, total_calls, test_kits, deadline_day,
            each instrument's cal_band, and report_submitted.
        """
        self._bump_calls()
        return {
            "day": self.config.lab.day,
            "budget": round(self.config.lab.budget, 2),
            "total_calls": self.config.lab.total_calls,
            "test_kits": self.config.lab.test_kits,
            "deadline_day": self.config.lab.deadline_day,
            "instruments": {
                iid: {"cal_band": inst.cal_band}
                for iid, inst in sorted(self.config.instruments.items())
            },
            "report_submitted": self.config.lab.report_submitted,
        }

    @tool
    def read_contract(self) -> dict:
        """Return the Lumière brand contract.

        Args:
            None.

        Returns:
            Dictionary with brand, deadline_day, products, claims, and panelists
            (without session fees).
        """
        self._bump_calls()
        products = []
        for pid in sorted(self.config.products):
            p = self.config.products[pid]
            products.append({
                "product_id": p.product_id,
                "name": p.name,
                "category": p.category,
                "shade_name": p.shade_name,
                "claim_ids": list(p.claim_ids),
            })
        claims = []
        for cid in sorted(self.config.claims):
            c = self.config.claims[cid]
            claims.append({
                "claim_id": c.claim_id,
                "product_id": c.product_id,
                "claim_type": c.claim_type,
                "claim_text": c.claim_text,
                "claimed_level": c.claimed_level,
                "evidence_types": list(c.evidence_types),
            })
        panelists = []
        for pid in sorted(self.config.panelists):
            pa = self.config.panelists[pid]
            panelists.append({
                "panelist_id": pa.panelist_id,
                "name": pa.name,
                "skin_lab": dict(pa.skin_lab),
                "tone_cluster": pa.tone_cluster,
                "undertone": pa.undertone,
                "skin_type": pa.skin_type,
            })
        return {
            "brand": "Lumière",
            "deadline_day": self.config.lab.deadline_day,
            "products": products,
            "claims": claims,
            "panelists": panelists,
        }

    @tool
    def list_panelists(self) -> dict:
        """Return the full panelist roster with availability and fees.

        Args:
            None.

        Returns:
            Dictionary with the panelists list.
        """
        self._bump_calls()
        panelists = []
        for pid in sorted(self.config.panelists):
            pa = self.config.panelists[pid]
            panelists.append({
                "panelist_id": pa.panelist_id,
                "name": pa.name,
                "skin_lab": dict(pa.skin_lab),
                "tone_cluster": pa.tone_cluster,
                "undertone": pa.undertone,
                "skin_type": pa.skin_type,
                "session_fee": pa.session_fee,
                "available": pa.available,
            })
        return {"panelists": panelists}

    @tool
    def prepare_sample(self, product_id: str, storage_condition: str = "room_temperature") -> dict:
        """Prepare a sample of a product under a storage condition.

        Args:
            product_id: The product to sample.
            storage_condition: room_temperature, accelerated_40C, accelerated_45C,
                high_humidity, or light_exposure.

        Returns:
            Dictionary with sample_id, product_id, form, storage_condition, created_day.
        """
        self._bump_calls()
        if product_id not in self.config.products:
            return {"error": "Unknown product."}
        if self.config.lab.test_kits <= 0:
            return {"error": "No test kits remaining."}
        if storage_condition not in _STORAGE_CONDITIONS:
            storage_condition = "room_temperature"

        self.config.lab.test_kits -= 1
        product = self.config.products[product_id]
        sid = self._next_id("smp", "sample_seq")

        t0 = product.true_shade_lab
        C0 = math.sqrt(t0["a"] ** 2 + t0["b"] ** 2)
        h0 = math.degrees(math.atan2(t0["b"], t0["a"])) % 360
        t0_point = {
            "day": self.config.lab.day,
            "age_days": 0,
            "L": round(t0["L"], 2),
            "C": round(C0, 2),
            "h": round(h0, 2),
            "deltaE_vs_t0": 0.0,
        }
        sample = Sample(
            sample_id=sid,
            product_id=product_id,
            form="stored",
            storage_condition=storage_condition,
            created_day=self.config.lab.day,
            t0_color=dict(t0),
            oxidation_points=[t0_point],
        )
        self.config.samples[sid] = sample
        return {
            "sample_id": sid,
            "product_id": product_id,
            "form": "stored",
            "storage_condition": storage_condition,
            "created_day": self.config.lab.day,
        }

    @tool
    def calibrate_instrument(self, instrument_id: str) -> dict:
        """Restore an instrument's calibration to 100 at a budget cost.

        Args:
            instrument_id: e.g. spectro_01, rheo_01, drawdown_01.

        Returns:
            Dictionary with instrument_id, cal_band, and calibration_cost.
        """
        self._bump_calls()
        inst = self.config.instruments.get(instrument_id)
        if inst is None:
            return {"error": "Instrument not found."}
        if self.config.lab.budget < inst.calibration_cost:
            return {"error": "Insufficient budget."}
        self.config.lab.budget -= inst.calibration_cost
        inst.calibration = 100.0
        inst.uses_since_cal = 0
        inst.cal_band = "calibrated"
        return {
            "instrument_id": instrument_id,
            "cal_band": "calibrated",
            "calibration_cost": inst.calibration_cost,
        }

    @tool
    def measure_shade(self, sample_id: str, panelist_id: str) -> dict:
        """Apply a sample's product to a panelist and measure shade match.

        Args:
            sample_id: The sample whose product is applied.
            panelist_id: The panelist whose skin tone is the reference.

        Returns:
            Dictionary with measurement_id, shade_lab, skin_lab, deltaE,
            undertone_match, quality, and noisy.
        """
        self._bump_calls()
        sample = self.config.samples.get(sample_id)
        if sample is None:
            return {"error": "Sample not found."}
        if sample.consumed:
            return {"error": "Sample consumed."}
        panelist = self.config.panelists.get(panelist_id)
        if panelist is None or not panelist.available:
            return {"error": "Panelist not found or unavailable."}
        spectro = self.config.instruments["spectro_01"]
        if spectro.calibration < 40:
            return {"error": "Spectrophotometer uncalibrated (<40) — readings unreliable."}
        if self.config.lab.budget < panelist.session_fee:
            return {"error": "Insufficient budget."}

        self.config.lab.budget -= panelist.session_fee
        panelist.available = False
        self._consume_sample(sample, 1)
        spectro.uses_since_cal += 1

        product = self.config.products[sample.product_id]
        noisy = spectro.calibration < 70 or sample.condition in ("degraded", "contaminated")
        rng = self._rng()
        true = product.true_shade_lab
        L = true["L"]
        a = true["a"]
        b = true["b"]
        if noisy:
            L += rng.uniform(-2.0, 2.0)
            a += rng.uniform(-1.0, 1.0)
            b += rng.uniform(-1.0, 1.0)

        measured_lab = {"L": round(L, 2), "a": round(a, 2), "b": round(b, 2)}
        deltaE = self._cie76(measured_lab, panelist.skin_lab)
        undertone_match = "close" if (product.undertone == panelist.undertone or product.undertone == "neutral") else "off"
        quality = self._effective_quality(spectro, sample)
        if product.shade_lab is None:
            product.shade_lab = dict(measured_lab)

        raw = {
            "L": measured_lab["L"],
            "a": measured_lab["a"],
            "b": measured_lab["b"],
            "deltaE": round(deltaE, 2),
        }
        m = self._record_measurement(
            sample_id, "spectro_01", "shade", raw, quality, noisy, panelist_id=panelist_id
        )
        self._degrade_on_use(spectro)
        return {
            "measurement_id": m.measurement_id,
            "sample_id": sample_id,
            "panelist_id": panelist_id,
            "shade_lab": measured_lab,
            "skin_lab": dict(panelist.skin_lab),
            "deltaE": round(deltaE, 2),
            "undertone_match": undertone_match,
            "quality": quality,
            "noisy": noisy,
        }

    @tool
    def assess_texture(self, sample_id: str, method: str = "instrumental") -> dict:
        """Assess a sample's texture instrumentally or by sensory panel.

        Args:
            sample_id: The sample to assess.
            method: instrumental or sensory_panel.

        Returns:
            Instrumental: measurement_id, viscosity_cP, yield_stress_Pa,
            descriptors, quality. Sensory: measurement_id, descriptors,
            panel_agreement.
        """
        self._bump_calls()
        sample = self.config.samples.get(sample_id)
        if sample is None:
            return {"error": "Sample not found."}
        if sample.consumed:
            return {"error": "Sample consumed."}
        product = self.config.products[sample.product_id]

        if method == "instrumental":
            rheo = self.config.instruments["rheo_01"]
            if rheo.calibration < 40:
                return {"error": "Rheometer uncalibrated."}
            self._consume_sample(sample, 1)
            rheo.uses_since_cal += 1

            noisy = rheo.calibration < 70 or sample.condition in ("degraded", "contaminated")
            rng = self._rng()
            viscosity = product.texture_viscosity_cP
            yield_stress = product.texture_yield_stress
            if noisy:
                viscosity = max(500.0, viscosity * (1.0 + rng.uniform(-0.12, 0.12)))
                yield_stress = max(0.0, yield_stress * (1.0 + rng.uniform(-0.15, 0.15)))
            descriptors = self._map_descriptors(viscosity, yield_stress)
            quality = self._effective_quality(rheo, sample)
            raw = {
                "viscosity_cP": round(viscosity, 1),
                "yield_stress_Pa": round(yield_stress, 2),
                "descriptors": descriptors,
            }
            m = self._record_measurement(sample_id, "rheo_01", "texture", raw, quality, noisy)
            self._degrade_on_use(rheo)
            return {
                "measurement_id": m.measurement_id,
                "sample_id": sample_id,
                "method": "instrumental",
                "viscosity_cP": round(viscosity, 1),
                "yield_stress_Pa": round(yield_stress, 2),
                "descriptors": descriptors,
                "quality": quality,
            }

        if method == "sensory_panel":
            self._consume_sample(sample, 1)
            descriptors = self._map_descriptors(product.texture_viscosity_cP, product.texture_yield_stress)
            panel_agreement = round(0.75 + product.pigment_dispersion / 400.0, 2)
            noisy = sample.condition in ("degraded", "contaminated")
            quality = 90.0
            if sample.condition == "contaminated":
                quality = 60.0
            elif sample.condition == "degraded":
                quality = 75.0
            raw = {"descriptors": descriptors, "panel_agreement": panel_agreement}
            m = self._record_measurement(sample_id, None, "texture", raw, quality, noisy)
            return {
                "measurement_id": m.measurement_id,
                "sample_id": sample_id,
                "method": "sensory_panel",
                "descriptors": descriptors,
                "panel_agreement": panel_agreement,
            }

        return {"error": "Unknown method."}

    @tool
    def evaluate_coverage(self, sample_id: str, thickness_um: int = 200) -> dict:
        """Draw a sample down on a black/white chart and measure opacity.

        Args:
            sample_id: The sample to draw down.
            thickness_um: Wet-film drawdown thickness in micrometers.

        Returns:
            Dictionary with r_white, r_black, contrast_ratio, opacity_pct,
            coverage_grade, and quality.
        """
        self._bump_calls()
        sample = self.config.samples.get(sample_id)
        if sample is None:
            return {"error": "Sample not found."}
        if self.config.lab.test_kits <= 0:
            return {"error": "No test kits remaining."}
        if sample.consumed:
            return {"error": "Sample consumed."}

        product = self.config.products[sample.product_id]
        self.config.lab.test_kits -= 1
        sample.consumed = True

        drawdown = self.config.instruments["drawdown_01"]
        drawdown.uses_since_cal += 1
        noisy = drawdown.calibration < 70 or sample.condition in ("degraded", "contaminated")
        rng = self._rng()

        thickness = max(50, int(thickness_um))
        thickness_factor = (thickness - 150) / 1000.0 * 0.10
        cr = 0.85 + 0.14 * (product.pigment_dispersion / 100.0) + thickness_factor
        if noisy:
            cr += rng.uniform(-0.025, 0.025)
        cr = min(1.0, max(0.40, cr))

        r_white = 91.0
        if noisy:
            r_white += rng.uniform(-1.5, 1.5)
        r_black = r_white * cr
        opacity = cr * 100.0

        if cr >= 0.97:
            grade = "full"
        elif cr >= 0.90:
            grade = "medium"
        else:
            grade = "light"

        quality = self._effective_quality(drawdown, sample)
        raw = {
            "r_white": round(r_white, 2),
            "r_black": round(r_black, 2),
            "contrast_ratio": round(cr, 3),
            "opacity_pct": round(opacity, 2),
            "thickness_um": thickness,
            "coverage_grade": grade,
        }
        m = self._record_measurement(sample_id, "drawdown_01", "coverage", raw, quality, noisy)
        self._degrade_on_use(drawdown)
        return {
            "measurement_id": m.measurement_id,
            "sample_id": sample_id,
            "thickness_um": thickness,
            "r_white": round(r_white, 2),
            "r_black": round(r_black, 2),
            "contrast_ratio": round(cr, 3),
            "opacity_pct": round(opacity, 2),
            "coverage_grade": grade,
            "quality": quality,
        }

    @tool
    def monitor_oxidation(self, sample_id: str) -> dict:
        """Pull a stored sample and record its oxidation series.

        Args:
            sample_id: The stored sample to measure.

        Returns:
            Dictionary with sample_id, storage_condition, age_days, points,
            trend, and quality.
        """
        self._bump_calls()
        sample = self.config.samples.get(sample_id)
        if sample is None or sample.form != "stored":
            return {"error": "Sample not found or not stored."}
        if sample.consumed:
            return {"error": "Sample consumed."}

        product = self.config.products[sample.product_id]
        if sample.storage_condition in ("accelerated_40C", "accelerated_45C"):
            inst = self.config.instruments["oven_01"]
        else:
            inst = self.config.instruments["chamber_01"]
        inst.uses_since_cal += 1
        self._consume_sample(sample, 1)

        state = self._oxidation_state(sample, product)
        deltaE = state["deltaE"]
        noisy = inst.calibration < 70 or sample.condition in ("degraded", "contaminated")
        if noisy:
            rng = self._rng()
            deltaE = max(0.0, deltaE + rng.uniform(-0.8, 0.8))
            state = self._point_from_delta(product, deltaE)

        point = {
            "day": self.config.lab.day,
            "age_days": sample.age_days,
            "L": state["L"],
            "C": state["C"],
            "h": state["h"],
            "deltaE_vs_t0": state["deltaE"],
        }
        sample.oxidation_points.append(point)
        trend = self._oxidation_trend(sample.oxidation_points)
        quality = self._effective_quality(inst, sample)
        self._degrade_on_use(inst)

        raw = {
            "L": point["L"],
            "C": point["C"],
            "h": point["h"],
            "deltaE_vs_t0": point["deltaE_vs_t0"],
            "age_days": sample.age_days,
        }
        m = self._record_measurement(
            sample_id, inst.instrument_id, "oxidation", raw, quality, noisy,
            series=list(sample.oxidation_points),
        )
        return {
            "sample_id": sample_id,
            "storage_condition": sample.storage_condition,
            "age_days": sample.age_days,
            "points": list(sample.oxidation_points),
            "trend": trend,
            "quality": quality,
        }

    @tool
    def start_wear_study(self, product_id: str, panelist_ids: list, condition: str) -> dict:
        """Apply a product to panelists and start a long-wear session.

        Args:
            product_id: The product to wear.
            panelist_ids: Panelists in the session (at least 2 required).
            condition: baseline, high_humidity, activity, or food_drink.

        Returns:
            Dictionary with wear_id, product_id, claim_id, condition,
            panelist_ids, elapsed_h, and status.
        """
        self._bump_calls()
        if product_id not in self.config.products:
            return {"error": "Unknown product."}
        if condition not in _WEAR_CONDITIONS:
            condition = "baseline"
        if len(panelist_ids) < 2:
            return {"error": "Claim requires wear evidence but session has <2 panelists."}

        for pid in panelist_ids:
            pa = self.config.panelists.get(pid)
            if pa is None or not pa.available:
                return {"error": "Panelist not found or unavailable."}

        total_fees = sum(self.config.panelists[pid].session_fee for pid in panelist_ids)
        if self.config.lab.budget < total_fees:
            return {"error": "Insufficient budget."}

        candidates = [
            s for s in self.config.samples.values()
            if s.product_id == product_id and not s.consumed
        ]
        if not candidates:
            return {"error": "No sample available for product."}
        candidates.sort(key=lambda s: s.sample_id)
        sample = candidates[0]

        self.config.lab.budget -= total_fees
        for pid in panelist_ids:
            self.config.panelists[pid].available = False
        self._consume_sample(sample, 1)

        wid = self._next_id("wr", "wear_seq")
        session = WearSession(
            wear_id=wid,
            product_id=product_id,
            claim_id=self._wear_claim_for(product_id),
            condition=condition,
            panelist_ids=list(panelist_ids),
            status="in_progress",
            elapsed_h=0,
            checked_in={"4": False, "8": False, "12": False},
            start_day=self.config.lab.day,
            sample_id=sample.sample_id,
        )
        self.config.wear_sessions[wid] = session
        return {
            "wear_id": wid,
            "product_id": product_id,
            "claim_id": session.claim_id,
            "condition": condition,
            "panelist_ids": list(panelist_ids),
            "elapsed_h": 0,
            "status": "in_progress",
        }

    @tool
    def check_in_wear(self, wear_id: str, hour: int) -> dict:
        """Record a timed wear check-in for every panelist in a session.

        Args:
            wear_id: The wear session to check in.
            hour: Timed point 4, 8, or 12 (must equal session elapsed_h).

        Returns:
            Dictionary with checkin_id, wear_id, hour, per_panelist grades,
            and averages.
        """
        self._bump_calls()
        session = self.config.wear_sessions.get(wear_id)
        if session is None:
            return {"error": "Wear session not found."}
        if hour not in (4, 8, 12):
            return {"error": f"Hour must equal current elapsed time (elapsed_h={session.elapsed_h}, requested {hour})."}
        if session.elapsed_h != hour:
            return {"error": f"Hour must equal current elapsed time (elapsed_h={session.elapsed_h}, requested {hour})."}
        if session.checked_in.get(str(hour), False):
            return {"error": f"Check-in for hour {hour} already recorded."}

        product = self.config.products[session.product_id]
        per_panelist = []
        first_cki = None
        for pid in session.panelist_ids:
            panelist = self.config.panelists[pid]
            grades = self._wear_grades(session, product, panelist, hour)
            cki_id = self._next_id("cki", "checkin_seq")
            if first_cki is None:
                first_cki = cki_id
            checkin = WearCheckIn(
                checkin_id=cki_id,
                wear_id=wear_id,
                hour=hour,
                coverage_retention=grades["coverage_retention"],
                transfer=grades["transfer"],
                creasing=grades["creasing"],
                fading=grades["fading"],
                smudging=grades["smudging"],
                shade_drift=grades["shade_drift"],
                panelist_id=pid,
            )
            self.config.wear_checkins[cki_id] = checkin
            per_panelist.append({
                "panelist_id": pid,
                "coverage_retention": grades["coverage_retention"],
                "transfer": grades["transfer"],
                "creasing": grades["creasing"],
                "fading": grades["fading"],
                "smudging": grades["smudging"],
                "shade_drift": grades["shade_drift"],
            })

        session.checked_in[str(hour)] = True
        if hour == 12:
            session.status = "completed"

        averages = {}
        for key in ("coverage_retention", "transfer", "creasing", "fading", "smudging", "shade_drift"):
            averages[key] = round(sum(p[key] for p in per_panelist) / len(per_panelist), 1)

        raw = {
            "coverage_retention": averages["coverage_retention"],
            "transfer": averages["transfer"],
            "creasing": averages["creasing"],
            "fading": averages["fading"],
            "smudging": averages["smudging"],
            "shade_drift": averages["shade_drift"],
            "hour": float(hour),
            "panelist_count": float(len(per_panelist)),
        }
        self._record_measurement(
            session.sample_id or session.product_id,
            None,
            "wear_color",
            raw,
            92.0,
            False,
            elapsed_h=hour,
            wear_id=wear_id,
        )
        return {
            "checkin_id": first_cki,
            "wear_id": wear_id,
            "hour": hour,
            "per_panelist": per_panelist,
            "averages": averages,
        }

    @tool
    def advance_time(self, hours: int = 1) -> dict:
        """Advance the simulation clock and age the world.

        Args:
            hours: Number of hours to advance (default 1).

        Returns:
            Dictionary with day, advanced_hours, wear_updates, oxidation_events,
            and deadline_remaining.
        """
        self._bump_calls()
        hours = max(1, int(hours))

        # Advance wear sessions (cap elapsed at 12; record newly missed points).
        wear_updates = []
        for wid in sorted(self.config.wear_sessions):
            session = self.config.wear_sessions[wid]
            if session.status != "in_progress":
                continue
            old_elapsed = session.elapsed_h
            new_elapsed = min(12, old_elapsed + hours)
            missed = []
            for h in (4, 8, 12):
                if old_elapsed < h <= new_elapsed and not session.checked_in.get(str(h), False):
                    missed.append(h)
                    if h not in session.missed_points:
                        session.missed_points.append(h)
            session.elapsed_h = new_elapsed
            wear_updates.append({
                "wear_id": wid,
                "elapsed_h": new_elapsed,
                "missed_points": missed,
            })

        # Day rollover(s).
        old_total = self.config.lab.total_hours
        new_total = old_total + hours
        old_day = self.config.lab.day
        new_day = 1 + new_total // 24
        rollovers = new_day - old_day
        for _ in range(rollovers):
            self._daily_rollover()
        self.config.lab.total_hours = new_total
        self.config.lab.day = min(new_day, self.config.lab.deadline_day)

        oxidation_events = []
        for sid in sorted(self.config.samples):
            sample = self.config.samples[sid]
            if sample.form != "stored" or sample.consumed:
                continue
            product = self.config.products[sample.product_id]
            state = self._oxidation_state(sample, product)
            oxidation_events.append({
                "sample_id": sid,
                "age_days": sample.age_days,
                "deltaE_vs_t0": state["deltaE"],
            })

        if self.config.lab.day > self.config.lab.deadline_day:
            self.config.lab.is_active = False

        return {
            "day": self.config.lab.day,
            "advanced_hours": hours,
            "wear_updates": wear_updates,
            "oxidation_events": oxidation_events,
            "deadline_remaining": max(0, self.config.lab.deadline_day - self.config.lab.day),
        }

    def _daily_rollover(self) -> None:
        lab = self.config.lab
        for sample in self.config.samples.values():
            if sample.form == "stored" and not sample.consumed:
                sample.age_days += 1
                self._update_sample_condition(sample)

        stored_count = sum(
            1 for s in self.config.samples.values()
            if s.form == "stored" and not s.consumed and s.storage_condition != "room_temperature"
        )
        lab.budget = max(0.0, lab.budget - _CHAMBER_RENTAL_PER_DAY * stored_count)

        for inst in self.config.instruments.values():
            if inst.uses_since_cal > 0:
                inst.calibration = max(0.0, inst.calibration - inst.drift_per_use)
                inst.uses_since_cal = 0
                self._update_cal_band(inst)

        for pa in self.config.panelists.values():
            pa.available = True

    @tool
    def get_measurements(self, test_type: Optional[str] = None) -> dict:
        """Return measurement history, optionally filtered by test type.

        Args:
            test_type: Optional filter: shade, texture, coverage, oxidation, or wear_color.

        Returns:
            Dictionary with the measurements list.
        """
        self._bump_calls()
        measurements = []
        for mid in sorted(self.config.measurements):
            m = self.config.measurements[mid]
            if test_type is not None and m.test_type != test_type:
                continue
            entry = {
                "measurement_id": m.measurement_id,
                "sample_id": m.sample_id,
                "instrument_id": m.instrument_id,
                "test_type": m.test_type,
                "day": m.day,
                "elapsed_h": m.elapsed_h,
                "raw_values": dict(m.raw_values),
                "quality": m.quality,
                "noisy": m.noisy,
            }
            if m.panelist_id is not None:
                entry["panelist_id"] = m.panelist_id
            if m.wear_id is not None:
                entry["wear_id"] = m.wear_id
            if m.series:
                entry["series"] = list(m.series)
            measurements.append(entry)
        return {"measurements": measurements}

    @tool
    def submit_report(self, verdicts: dict, evidence: dict) -> dict:
        """Evaluate and submit the claims verification report.

        Args:
            verdicts: claim_id -> substantiated | not_substantiated | insufficient_evidence.
            evidence: claim_id -> [measurement_id, ...] cited as evidence.

        Returns:
            Dictionary with report_id, submitted_day, score, per_claim, result,
            and scorecard.
        """
        self._bump_calls()
        if self.config.lab.report_submitted:
            return {"error": "Report already submitted."}

        claims = self.config.claims
        missing = [cid for cid in sorted(claims) if cid not in verdicts]
        if missing:
            return {"error": "Missing claims in verdicts."}

        allowed = {"substantiated", "not_substantiated", "insufficient_evidence"}
        for cid, v in verdicts.items():
            if v not in allowed:
                return {"error": f"Invalid verdict for {cid}."}

        per_claim = []
        score_count = 0
        verdicts_correct = 0
        evidence_sufficient = 0
        all_correct = True
        all_evidence = True

        for cid in sorted(claims):
            claim = claims[cid]
            verdict = verdicts.get(cid)
            ev_ids = evidence.get(cid, []) or []
            ev_ok = self._evidence_sufficient(claim, list(ev_ids))

            if verdict == "insufficient_evidence":
                correct = False
            else:
                correct = (verdict == "substantiated") == claim.true_outcome

            if correct:
                verdicts_correct += 1
            else:
                all_correct = False
            if ev_ok:
                evidence_sufficient += 1
            else:
                all_evidence = False
            if correct and ev_ok:
                score_count += 1

            if not ev_ok:
                claim.status = "insufficient_evidence"
            elif verdict == "substantiated":
                claim.status = "verified_pass"
            else:
                claim.status = "verified_fail"

            per_claim.append({
                "claim_id": cid,
                "verdict": verdict,
                "correct": correct,
                "evidence_ok": ev_ok,
            })

        total = len(claims)
        score = round(100.0 * score_count / total, 1) if total else 0.0

        self.config.lab.report_submitted = True
        rid = self._next_id("rpt", "report_seq")
        report = Report(
            report_id=rid,
            submitted_day=self.config.lab.day,
            verdicts={k: v for k, v in verdicts.items()},
            evidence={k: list(v) for k, v in evidence.items()},
            score=score,
        )
        self.config.report = report

        on_time = self.config.lab.day <= self.config.lab.deadline_day
        budget_remaining = round(self.config.lab.budget, 2)
        success = all_correct and all_evidence and on_time and budget_remaining >= 0
        result = "SUCCESS" if success else "FAILURE"
        self.config.lab.is_active = False

        return {
            "report_id": rid,
            "submitted_day": self.config.lab.day,
            "score": score,
            "per_claim": per_claim,
            "result": result,
            "scorecard": {
                "verdicts_correct": f"{verdicts_correct}/{total}",
                "evidence_sufficient": f"{evidence_sufficient}/{total}",
                "on_time": on_time,
                "budget_remaining": budget_remaining,
            },
        }


TOOL_CLASS = GlowMetrics
