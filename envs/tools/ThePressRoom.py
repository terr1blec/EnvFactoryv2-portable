"""ThePressRoom - Embargoed Beauty PR Unboxing & Wear-Test Desk.

A simulated beauty-PR content workflow: receive an embargoed foundation,
unbox it, read the EU label and press-note claims, swatch and match shades,
run a sequestered 12-hour wear test with standardized photo evidence,
validate marketing claims under EU/FTC rules, and publish a compliant review.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Small deterministic helpers
# ---------------------------------------------------------------------------

def _parse_dt(value: str) -> datetime:
    """Parse an ISO-8601 string with a timezone into an aware datetime."""
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _fmt_dt(value: datetime) -> str:
    """Format an aware datetime as an ISO-8601 UTC string with a Z suffix."""
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _clamp(value: float, lo: float, hi: float) -> float:
    """Clamp a numeric value to [lo, hi]."""
    return max(lo, min(hi, value))


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2 models)
# ---------------------------------------------------------------------------

class Ingredient(BaseModel):
    """INCI ingredient with Fulton comedogenicity/irritancy and allergen flags."""
    ingredient_id: str = Field(default="", description="Stable ingredient identifier.")
    inci_name: str = Field(default="", description="INCI name, e.g. Dimethicone.")
    cas_number: Optional[str] = Field(default=None, description="CAS registry number; nullable.")
    function: str = Field(default="", description="Ingredient function, e.g. film former, emollient.")
    comedogenic_rating: Optional[int] = Field(default=None, ge=0, le=5, description="Fulton comedogenic rating 0-5; None means unrated, never safe.")
    irritancy_rating: Optional[int] = Field(default=None, ge=0, le=5, description="Fulton irritancy rating 0-5; None means unrated.")
    eu_allergen: bool = Field(default=False, description="EU-declared cosmetic allergen flag.")
    fragrance: bool = Field(default=False, description="Fragrance ingredient flag.")
    position: int = Field(default=0, ge=1, description="Position in the INCI list; lower means higher concentration.")


class Shade(BaseModel):
    """One entry of the shade card used for swatching and matching."""
    shade_id: str = Field(default="", description="Stable identifier, e.g. shd_420.")
    number: str = Field(default="", description="Shade number, e.g. #420.")
    name: str = Field(default="", description="Display name including undertone descriptor.")
    depth_tier: str = Field(default="", description="Depth tier (very_fair..very_deep).")
    undertone: str = Field(default="", description="Undertone descriptor.")
    lab: Dict[str, float] = Field(default_factory=dict, description="Hidden colorimetric {L, a, b} values.")
    drydown_shift: float = Field(default=0.0, description="Hidden post-application color shift.")


class Claim(BaseModel):
    """A marketing claim printed on the product/label that must be validated."""
    claim_id: str = Field(default="", description="Stable identifier, e.g. clm_wear24.")
    text: str = Field(default="", description="Verbatim marketing claim wording.")
    claim_type: str = Field(default="", description="Claim type, e.g. wear_time, non_comedogenic.")
    claimed_value: str = Field(default="", description="Claimed numeric or boolean value, e.g. 24, true, 50.")
    on_label: bool = Field(default=True, description="Visible on packaging or the press note.")
    required_evidence: str = Field(default="", description="Evidence type that can substantiate the claim.")
    ground_truth: Dict[str, Union[str, int, float, bool]] = Field(default_factory=dict, description="Hidden simulator truth the claim asserts.")
    status: str = Field(default="pending", description="pending, supported, refuted, or insufficient_evidence.")
    notes: List[str] = Field(default_factory=list, description="Free-text formula notes.")


class Model(BaseModel):
    """A wear-test subject whose skin the product is matched to and worn on."""
    model_id: str = Field(default="", description="Stable identifier, e.g. mdl_aya.")
    name: str = Field(default="", description="Model name.")
    depth_tier: str = Field(default="", description="Skin depth tier.")
    undertone: str = Field(default="", description="Skin undertone.")
    skin_type: str = Field(default="normal", description="Skin type.")
    fitzpatrick: int = Field(default=3, ge=1, le=6, description="Fitzpatrick phototype I-VI.")
    true_match_shade_id: str = Field(default="", description="Hidden correct shade id for this model.")
    sebum_rate: float = Field(default=0.8, ge=0.0, description="Hidden rate driving shine and coverage decay.")
    oxidation_reactivity: float = Field(default=0.8, ge=0.0, description="Hidden rate driving color darkening.")


class PhotoDocument(BaseModel):
    """Periodic standardized photo evidence captured during the wear test."""
    photo_id: str = Field(default="", description="Stable identifier, e.g. pho_t4_01.")
    wear_test_id: str = Field(default="", description="FK to WearTest.")
    timepoint_hour: int = Field(default=0, ge=0, description="Timepoint hour: 0, 2, 4, 8, or 12.")
    lighting_mode: str = Field(default="", description="Standardized lighting mode.")
    view: str = Field(default="", description="Facial view: left, front, or right.")
    captured_at: str = Field(default="", description="Simulated EXIF timestamp.")
    quality_score: float = Field(default=0.0, ge=0.0, le=100.0, description="Computed 0-100 quality score.")
    features: Dict[str, float] = Field(default_factory=dict, description="Computed image features.")


class WearObservation(BaseModel):
    """Expert-graded and instrumental wear attributes at a timepoint."""
    observation_id: str = Field(default="", description="Stable identifier.")
    wear_test_id: str = Field(default="", description="FK to WearTest.")
    timepoint_hour: int = Field(default=0, ge=0, description="Timepoint hour.")
    coverage_retention: int = Field(default=0, ge=0, le=100, description="Percent of initial coverage remaining.")
    creasing: int = Field(default=0, ge=0, le=9, description="Creasing severity in fine lines, 0-9.")
    oxidation_dE: float = Field(default=0.0, ge=0.0, description="Colorimetric change vs T0, CIELAB delta E.")
    shine_area: int = Field(default=0, ge=0, le=100, description="Percent of T-zone with visible shine.")
    transfer_amount: int = Field(default=0, ge=0, le=100, description="Material transferred via mask/fabric press.")
    patchiness: int = Field(default=0, ge=0, le=9, description="Uneven wear / coming-off severity, 0-9.")
    instrumental: Optional[Dict[str, Union[int, float]]] = Field(default=None, description="Instrumental readings.")


class WearTest(BaseModel):
    """The timed 12-hour sequestered wear study."""
    wear_test_id: str = Field(default="", description="Stable identifier, e.g. wt_01.")
    product_id: str = Field(default="", description="FK to Product under test.")
    model_id: str = Field(default="", description="FK to Model wearing the product.")
    shade_id: str = Field(default="", description="FK to the locked Shade used in the test.")
    status: str = Field(default="draft", description="draft, running, completed, or invalidated.")
    started_at: Optional[str] = Field(default=None, description="Simulated start datetime; T0.")
    duration_hours: int = Field(default=12, ge=1, description="Test duration in hours.")
    timepoints: List[int] = Field(default_factory=lambda: [0, 2, 4, 8, 12], description="Scheduled observation hours.")
    application: Dict[str, Union[str, bool]] = Field(default_factory=dict, description="Application protocol.")
    environment: Dict[str, str] = Field(default_factory=dict, description="Test environment.")
    photos: List[PhotoDocument] = Field(default_factory=list, description="Periodic standardized photo evidence.")
    observations: List[WearObservation] = Field(default_factory=list, description="Expert-grade wear observations.")
    evidence_quality: float = Field(default=0.0, ge=0.0, le=1.0, description="Computed 0-1 evidence quality.")
    observation_accuracy: float = Field(default=1.0, ge=0.0, le=1.0, description="Computed 0-1 observation accuracy vs truth.")
    documented_timepoints: List[int] = Field(default_factory=list, description="Timepoints with photo+observation.")
    opened_timepoints: List[int] = Field(default_factory=list, description="Timepoints whose window has opened.")
    missed_timepoints: List[int] = Field(default_factory=list, description="Timepoints whose window closed undocumented.")
    completed_at: Optional[str] = Field(default=None, description="Simulated completion datetime.")


class DisclosureCheck(BaseModel):
    """FTC endorsement disclosure compliance check."""
    disclosure_id: str = Field(default="", description="Stable identifier, e.g. dsc_01.")
    material_connection: str = Field(default="gifted_PR_product_and_early_access", description="Material connection.")
    text: str = Field(default="", description="Disclosure text, e.g. Gifted by Lumiere Cosmetics.")
    placement: str = Field(default="", description="first_line_of_caption, buried_hashtags, image_overlay, or none.")
    clear_and_conspicuous: bool = Field(default=False, description="Computed clear-and-conspicuous flag.")
    compliant: bool = Field(default=False, description="Computed FTC compliance flag.")


class EmbargoAgreement(BaseModel):
    """The confidentiality/embargo contract governing disclosure."""
    agreement_id: str = Field(default="emb_01", description="Stable identifier.")
    campaign_id: str = Field(default="cmp_lumiere_01", description="FK to Campaign.")
    embargo_date: Optional[str] = Field(default=None, description="Go-live date; hidden until the press note is read.")
    embargo_time: Optional[str] = Field(default=None, description="Go-live time; hidden until the press note is read.")
    timezone: str = Field(default="America/New_York", description="Timezone of the go-live instant.")
    restrictions: List[str] = Field(default_factory=list, description="Verbatim-ish NDA terms.")
    consequence: str = Field(default="Removed from PR list / do-not-contact.", description="Breach consequence.")
    status: str = Field(default="signed", description="signed, active, lifted, or breached.")


class Campaign(BaseModel):
    """The PR launch being covered; tracks embargo and launch timing."""
    campaign_id: str = Field(default="cmp_lumiere_01", description="Stable identifier.")
    brand: str = Field(default="Lumiere Cosmetics", description="Brand name.")
    product_name: str = Field(default="Lumiere Velvet Veil Soft Matte Longwear Foundation", description="Foundation name.")
    seeded_at: str = Field(default="2026-03-10T09:00:00Z", description="Simulated datetime the box arrives; simulation clock starts here.")
    embargo_datetime: Optional[str] = Field(default=None, description="Hidden go-live instant until the press note is read.")
    launch_datetime: str = Field(default="2026-03-24T12:00:00-05:00", description="Retail launch datetime.")
    status: str = Field(default="seeded", description="seeded, active, lifted, or breached.")
    package_contents: List[str] = Field(default_factory=list, description="Contents returned by unbox_package.")
    brand_trust: float = Field(default=100.0, ge=0.0, le=100.0, description="Hidden 0-100 brand trust.")


class Product(BaseModel):
    """The tested foundation carrying EU-mandated label data and marketing claims."""
    product_id: str = Field(default="prd_vv001", description="Stable identifier.")
    name: str = Field(default="Lumiere Velvet Veil Soft Matte Longwear Foundation", description="Product name.")
    category: str = Field(default="foundation", description="Product category.")
    nominal_content: str = Field(default="32 mL / 1.08 oz", description="Nominal container content.")
    responsible_person: str = Field(default="Lumiere Cosmetics SA, 12 Rue de la Paix, Paris", description="EU responsible person.")
    function: str = Field(default="Make-up: foundation", description="Cosmetic function.")
    batch_code: str = Field(default="L2603A", description="Batch number.")
    pao_months: int = Field(default=24, ge=1, description="Period after opening in months (open-jar symbol).")
    finish: str = Field(default="matte", description="Finish: matte, natural, or radiant.")
    coverage: str = Field(default="medium-to-full", description="Coverage descriptor.")
    shade_count: int = Field(default=50, ge=1, description="Total shade count.")
    ingredient_list: List[Ingredient] = Field(default_factory=list, description="INCI ingredients in descending concentration.")
    claim_ids: List[str] = Field(default_factory=list, description="On-label claim ids.")
    contains_oil: bool = Field(default=False, description="Hidden: whether an oil ingredient is present.")
    contains_paraben: bool = Field(default=False, description="Hidden: whether a paraben ingredient is present.")
    contains_fragrance: bool = Field(default=False, description="Hidden: whether a fragrance ingredient is present.")
    max_comedogenic_rating: Optional[int] = Field(default=None, description="Hidden: max Fulton comedogenic rating among ingredients.")


class ReviewReport(BaseModel):
    """The final publishable review and the environment's deliverable."""
    report_id: str = Field(default="rpt_01", description="Stable identifier.")
    campaign_id: str = Field(default="cmp_lumiere_01", description="FK to Campaign.")
    sections: Dict[str, Union[str, Dict[str, str]]] = Field(default_factory=dict, description="Review sections.")
    claim_notes: List[Dict[str, str]] = Field(default_factory=list, description="Free-text notes per claim.")
    published_at: Optional[str] = Field(default=None, description="Simulated publish datetime.")
    embargo_compliant: bool = Field(default=False, description="True when published_at is at or after embargo_datetime.")
    disclosure: Optional[DisclosureCheck] = Field(default=None, description="Attached DisclosureCheck.")
    claim_verdict_accuracy: float = Field(default=0.0, ge=0.0, le=1.0, description="Computed 0-1 verdict accuracy.")
    evidence_quality: float = Field(default=0.0, ge=0.0, le=1.0, description="Computed 0-1 evidence quality.")
    score: float = Field(default=0.0, ge=0.0, le=100.0, description="Computed weighted score.")
    success: bool = Field(default=False, description="Overall publish success flag.")
    breach_detail: Optional[str] = Field(default=None, description="Embargo breach detail.")


# ---------------------------------------------------------------------------
# Default factories (the full Lumiere scenario is the default state)
# ---------------------------------------------------------------------------

def _default_ingredients() -> List[Ingredient]:
    rows = [
        ("ing_01", "Aqua/Water/Eau", "solvent", 0, 0, False, False, 1),
        ("ing_02", "Dimethicone", "film former / emollient", 1, 0, False, False, 2),
        ("ing_03", "Talc", "filler / oil absorber", 1, 0, False, False, 3),
        ("ing_04", "PEG-10 Dimethicone", "emulsifier", 1, 1, False, False, 4),
        ("ing_05", "Trimethylsiloxysilicate", "film former", 1, 0, False, False, 5),
        ("ing_06", "Isododecane", "solvent / emollient", 0, 0, False, False, 6),
        ("ing_07", "Nylon-12", "texture modifier", 1, 0, False, False, 7),
        ("ing_08", "Phenoxyethanol", "preservative", 0, 2, False, False, 8),
        ("ing_09", "Glycerin", "humectant", 0, 0, False, False, 9),
        ("ing_10", "Magnesium Sulfate", "viscosity control", 0, 0, False, False, 10),
        ("ing_11", "Silica", "oil absorber", 1, 0, False, False, 11),
        ("ing_12", "Ethylhexylglycerin", "preservative booster", 0, 1, False, False, 12),
        ("ing_13", "Parfum/Fragrance", "fragrance", 5, 5, True, True, 13),
        ("ing_14", "Titanium Dioxide (CI 77891)", "UV filter / pigment", 0, 1, False, False, 14),
        ("ing_15", "Iron Oxides (CI 77491/77492/77499)", "pigment", 0, 0, False, False, 15),
        ("ing_16", "Biosaccharide Gum-4", "film former", 0, 0, False, False, 16),
    ]
    return [
        Ingredient(
            ingredient_id=r[0], inci_name=r[1], cas_number=None, function=r[2],
            comedogenic_rating=r[3], irritancy_rating=r[4], eu_allergen=r[5],
            fragrance=r[6], position=r[7],
        )
        for r in rows
    ]


def _default_product() -> Product:
    ingredients = _default_ingredients()
    max_rating = max((i.comedogenic_rating or 0) for i in ingredients)
    return Product(
        product_id="prd_vv001",
        name="Lumiere Velvet Veil Soft Matte Longwear Foundation",
        category="foundation",
        nominal_content="32 mL / 1.08 oz",
        responsible_person="Lumiere Cosmetics SA, 12 Rue de la Paix, Paris",
        function="Make-up: foundation",
        batch_code="L2603A",
        pao_months=24,
        finish="matte",
        coverage="medium-to-full",
        shade_count=50,
        ingredient_list=ingredients,
        claim_ids=[
            "clm_wear24", "clm_transfer", "clm_sweat", "clm_shine", "clm_cover",
            "clm_matte", "clm_noncomedo", "clm_oilfree", "clm_parabenfree", "clm_shades",
        ],
        contains_oil=False,
        contains_paraben=False,
        contains_fragrance=True,
        max_comedogenic_rating=max_rating,
    )


def _default_shades() -> Dict[str, Shade]:
    rows = [
        ("shd_100", "#100", "#100 - Light with neutral undertones", "light", "neutral", 78.0, 0.0, 2.0),
        ("shd_110", "#110", "#110 - Light with cool pink undertones", "light", "cool_pink", 78.0, 6.0, -2.0),
        ("shd_130", "#130", "#130 - Light with warm olive undertones", "light", "warm_olive", 78.0, -2.0, 8.0),
        ("shd_140", "#140", "#140 - Light with warm yellow undertones", "light", "warm_yellow", 78.0, -1.0, 14.0),
        ("shd_160", "#160", "#160 - Light with warm peach undertones", "light", "warm_peach", 78.0, 7.0, 12.0),
        ("shd_170", "#170", "#170 - Light with cool pink undertones", "light", "cool_pink", 78.0, 6.0, -2.0),
        ("shd_180", "#180", "#180 - Light Medium with warm golden undertones", "light_medium", "warm_golden", 72.0, 2.0, 16.0),
        ("shd_200", "#200", "#200 - Light Medium with cool pink undertones", "light_medium", "cool_pink", 72.0, 6.0, -2.0),
        ("shd_220", "#220", "#220 - Light Medium with warm peach undertones", "light_medium", "warm_peach", 72.0, 7.0, 12.0),
        ("shd_260", "#260", "#260 - Medium with neutral undertones", "medium", "neutral", 66.0, 0.0, 2.0),
        ("shd_290", "#290", "#290 - Medium with warm olive undertones", "medium", "warm_olive", 66.0, -2.0, 8.0),
        ("shd_345", "#345", "#345 - Medium Deep with warm olive undertones", "medium_deep", "warm_olive", 58.0, -2.0, 8.0),
        ("shd_360", "#360", "#360 - Medium Deep with neutral undertones", "medium_deep", "neutral", 58.0, 0.0, 2.0),
        ("shd_420", "#420", "#420 - Medium Deep with warm golden undertones", "medium_deep", "warm_golden", 58.0, 2.0, 16.0),
        ("shd_430", "#430", "#430 - Deep with warm golden undertones", "deep", "warm_golden", 48.0, 2.0, 16.0),
        ("shd_490", "#490", "#490 - Deep with neutral undertones", "deep", "neutral", 48.0, 0.0, 2.0),
    ]
    result: Dict[str, Shade] = {}
    for sid, num, name, depth, undertone, l_val, a_val, b_val in rows:
        if depth in ("light_medium", "medium"):
            shift = -2.5
        elif depth in ("medium_deep", "deep"):
            shift = -3.0
        else:
            shift = -2.0
        result[sid] = Shade(
            shade_id=sid, number=num, name=name, depth_tier=depth, undertone=undertone,
            lab={"L": l_val, "a": a_val, "b": b_val}, drydown_shift=shift,
        )
    return result


def _default_claims() -> Dict[str, Claim]:
    rows = [
        ("clm_wear24", "Up to 24 hours of wear", "wear_time", "24", True, "product_performance_test", {"true_wear_hours": 8.5}),
        ("clm_transfer", "Transfer-resistant", "transfer_resistance", "true", True, "product_performance_test", {"true_transfer_level": 68}),
        ("clm_sweat", "Sweat- and humidity-resistant", "sweat_resistance", "true", True, "product_performance_test", {"true_sweat_resistance": 78}),
        ("clm_shine", "Fights heat, sweat + shine", "oil_control", "true", True, "product_performance_test", {"true_shine_level": 48}),
        ("clm_cover", "Buildable, medium to full coverage", "coverage", "full", True, "expert_assessment", {"true_coverage": "medium_to_full"}),
        ("clm_matte", "Soft matte finish", "finish", "matte", True, "expert_assessment", {"true_finish": "matte"}),
        ("clm_noncomedo", "Noncomedogenic", "non_comedogenic", "true", True, "ingredient_analysis", {"true_comedogenic": True}),
        ("clm_oilfree", "Oil-free", "clean_ingredients", "true", True, "ingredient_analysis", {"true_contains_oil": False}),
        ("clm_parabenfree", "Paraben-free", "clean_ingredients", "true", True, "ingredient_analysis", {"true_contains_paraben": False}),
        ("clm_shades", "Available in 50 shades", "shade_range", "50", True, "product_performance_test", {"true_shade_count": 50}),
        ("clm_waterproof", "Waterproof, up to 24 hours", "waterproof", "24", False, "product_performance_test", {"true_waterproof_hours": 6}),
    ]
    return {
        r[0]: Claim(
            claim_id=r[0], text=r[1], claim_type=r[2], claimed_value=r[3],
            on_label=r[4], required_evidence=r[5], ground_truth=r[6], status="pending",
        )
        for r in rows
    }


def _default_models() -> Dict[str, Model]:
    rows = [
        ("mdl_aya", "Aya", "light", "warm", "combination", 3, "shd_140", 0.8, 0.8),
        ("mdl_noah", "Noah", "medium", "neutral", "oily", 4, "shd_260", 1.3, 1.2),
        ("mdl_cleo", "Cleo", "medium_deep", "warm_golden", "normal", 5, "shd_420", 0.6, 0.5),
        ("mdl_iris", "Iris", "fair", "cool", "dry", 2, "shd_110", 0.4, 0.9),
    ]
    return {
        r[0]: Model(
            model_id=r[0], name=r[1], depth_tier=r[2], undertone=r[3], skin_type=r[4],
            fitzpatrick=r[5], true_match_shade_id=r[6], sebum_rate=r[7], oxidation_reactivity=r[8],
        )
        for r in rows
    }


def _default_campaign() -> Campaign:
    return Campaign()


def _default_embargo() -> EmbargoAgreement:
    return EmbargoAgreement(
        restrictions=[
            "You shall not disclose any Confidential Information about this product until the official embargo date (to be communicated).",
            "No comments, images, or social feeds about the product before the embargo date.",
            "Timestamps are meaningless without time zones; the embargo lift is 09:00 America/New_York on the embargo date.",
        ]
    )


def _default_report() -> ReviewReport:
    return ReviewReport()


class ThePressRoomState(BaseModel):
    """Top-level scenario model holding the full ThePressRoom state."""
    current_time: str = Field(default="2026-03-10T09:00:00Z", description="Simulated clock, advanced only by advance_time.")
    campaign: Campaign = Field(default_factory=_default_campaign, description="PR campaign.")
    embargo: EmbargoAgreement = Field(default_factory=_default_embargo, description="Embargo agreement.")
    product: Product = Field(default_factory=_default_product, description="Tested foundation.")
    shades: Dict[str, Shade] = Field(default_factory=_default_shades, description="Shade card, keyed by shade_id.")
    claims: Dict[str, Claim] = Field(default_factory=_default_claims, description="Claim bank, keyed by claim_id.")
    models: Dict[str, Model] = Field(default_factory=_default_models, description="Wear-test models, keyed by model_id.")
    wear_test: Optional[WearTest] = Field(default=None, description="Current wear test.")
    disclosures: Dict[str, DisclosureCheck] = Field(default_factory=dict, description="Disclosure checks, keyed by disclosure_id.")
    report: ReviewReport = Field(default_factory=_default_report, description="Review report.")
    chosen_shade_id: Optional[str] = Field(default=None, description="Locked shade for the wear test.")
    swatch_budget: int = Field(default=8, ge=0, description="Remaining swatch budget.")
    swatches_used: List[str] = Field(default_factory=list, description="Shade ids already swatched.")
    max_wear_tests: int = Field(default=1, ge=1, description="Wear-test budget.")
    wear_tests_started: int = Field(default=0, ge=0, description="Number of wear tests started.")
    desk_log: List[str] = Field(default_factory=list, description="Free-text desk log.")
    unboxed: bool = Field(default=False, description="Whether the PR box was opened.")
    embargo_lifted: bool = Field(default=False, description="Whether the embargo has lifted.")
    evidence_types_collected: List[str] = Field(default_factory=list, description="Evidence types collected.")


DATABASE_SCHEMA = [
    Ingredient,
    Shade,
    Claim,
    Model,
    PhotoDocument,
    WearObservation,
    DisclosureCheck,
    EmbargoAgreement,
    Campaign,
    Product,
    WearTest,
    ReviewReport,
    ThePressRoomState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class ThePressRoom:
    """Embargoed beauty-PR unboxing and wear-test desk."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = ThePressRoomState(**config)

    # -- deterministic helpers -------------------------------------------------

    @staticmethod
    def _parse_dt(value: str) -> datetime:
        return _parse_dt(value)

    @staticmethod
    def _fmt_dt(value: datetime) -> str:
        return _fmt_dt(value)

    @staticmethod
    def _clamp(value: float, lo: float, hi: float) -> float:
        return _clamp(value, lo, hi)

    @staticmethod
    def _model_family(undertone: str) -> str:
        u = undertone.lower()
        if "cool" in u:
            return "cool"
        if "warm" in u or "olive" in u:
            return "warm"
        return "neutral"

    @staticmethod
    def _shade_family(undertone: str) -> str:
        u = undertone.lower()
        if "cool" in u:
            return "cool"
        if "warm" in u:
            return "warm"
        if "olive" in u:
            return "warm"
        return "neutral"

    def _embargo_dt(self) -> Optional[datetime]:
        raw = self.config.campaign.embargo_datetime
        if raw is None:
            return None
        return self._parse_dt(raw)

    def _launch_dt(self) -> datetime:
        return self._parse_dt(self.config.campaign.launch_datetime)

    def _current_timepoint(self) -> Optional[int]:
        test = self.config.wear_test
        if test is None or test.status != "running":
            return None
        now = self._parse_dt(self.config.current_time)
        start = self._parse_dt(test.started_at) if test.started_at else now
        for hour in test.timepoints:
            ws = start + timedelta(hours=hour) - timedelta(minutes=30)
            we = start + timedelta(hours=hour) + timedelta(minutes=30)
            if ws <= now <= we:
                return hour
        return None

    def _sorted_shade_ids(self) -> List[str]:
        return [sid for sid, _ in sorted(
            self.config.shades.items(), key=lambda kv: int(kv[1].number.lstrip("#"))
        )]

    def _true_attributes(self, test: WearTest, hour: int) -> Dict[str, float]:
        model = self.config.models[test.model_id]
        shade = self.config.shades[test.shade_id]
        correct = (test.shade_id == model.true_match_shade_id)
        depth_ok = (shade.depth_tier == model.depth_tier)
        family_ok = (self._shade_family(shade.undertone) == self._model_family(model.undertone))
        if correct:
            sf = 1.0
        elif not depth_ok:
            sf = 1.35
        elif not family_ok:
            sf = 1.2
        else:
            sf = 1.1

        app = test.application
        method = app.get("method", "brush")
        primer = bool(app.get("primer", False))
        powder = bool(app.get("setting_powder", False))
        amount = app.get("amount", "medium")
        af = 1.0
        if primer:
            af *= 0.90
        if powder:
            af *= 0.90
        if method == "finger":
            af *= 1.15
        if amount == "light":
            af *= 1.05
        elif amount == "full":
            af *= 0.95

        env = test.environment
        humidity = env.get("humidity", "normal")
        activity = env.get("activity", "sedentary")
        ef = 1.0
        if humidity == "high":
            ef *= 1.15
        elif humidity == "low":
            ef *= 0.90
        if activity == "active":
            ef *= 1.20

        sebum = model.sebum_rate
        oxi = model.oxidation_reactivity

        k_cov = 0.061 * (1.0 + 0.25 * (sebum - 0.7)) * sf * af * ef
        coverage = 100.0 * math.exp(-k_cov * hour)

        crease = 6.5 * (1.0 - math.exp(-hour / 8.0))
        if sebum >= 0.4:
            crease *= (0.7 + 0.6 * (sebum - 0.4) / 0.9)
        else:
            crease *= 0.7
        if sf > 1.05:
            crease *= 1.15
        crease = self._clamp(crease, 0.0, 9.0)

        oxidation = 3.2 * oxi * (1.0 - math.exp(-hour / 7.0))
        if sf > 1.05:
            oxidation *= 1.25

        shine_rate = 0.10 * sebum * af * ef
        if sf > 1.05:
            shine_rate *= 1.15
        shine = 100.0 * (1.0 - math.exp(-hour * shine_rate))

        trans_rate = 0.14
        if activity == "active":
            trans_rate *= 1.5
        if humidity == "high":
            trans_rate *= 1.3
        if sf > 1.05:
            trans_rate *= 1.2
        transfer = 100.0 * (1.0 - math.exp(-hour * trans_rate))

        patch = 6.5 * (1.0 - math.exp(-hour / 9.0))
        if sebum >= 0.4:
            patch *= (0.8 + 0.6 * (sebum - 0.4) / 0.9)
        else:
            patch *= 0.8
        if sf > 1.05:
            patch *= 1.2
        patch = self._clamp(patch, 0.0, 9.0)

        return {
            "coverage_retention": coverage,
            "creasing": crease,
            "oxidation_dE": oxidation,
            "shine_area": shine,
            "transfer_amount": transfer,
            "patchiness": patch,
        }

    def _photo_quality(self, test: WearTest, hour: int, lighting_mode: str, view: str) -> float:
        score = 100.0
        if view != "front":
            score -= 3.0
        if lighting_mode in ("uva", "narrow_band_blue"):
            score -= 4.0
        elif lighting_mode == "parallel_polarized":
            score -= 2.0
        prior = [p for p in test.photos if p.timepoint_hour < hour]
        if prior and prior[-1].lighting_mode != lighting_mode:
            score -= 10.0
        same = [p for p in test.photos if p.timepoint_hour == hour]
        if same and any(p.view != view for p in same):
            score -= 5.0
        return round(self._clamp(score, 30.0, 100.0), 1)

    def _photo_features(self, test: WearTest, hour: int) -> Dict[str, float]:
        truth = self._true_attributes(test, hour)
        return {
            "coverage_retention": round(truth["coverage_retention"]),
            "creasing": round(truth["creasing"]),
            "oxidation_dE": round(truth["oxidation_dE"], 1),
            "shine_area": round(truth["shine_area"]),
            "transfer_marks": round(truth["transfer_amount"] * 0.12),
        }

    def _refresh_documented(self, test: WearTest) -> None:
        documented = []
        for hour in test.timepoints:
            has_photo = any(p.timepoint_hour == hour for p in test.photos)
            has_obs = any(o.timepoint_hour == hour for o in test.observations)
            if has_photo and has_obs:
                documented.append(hour)
        test.documented_timepoints = documented

    def _compute_evidence_quality(self, test: WearTest) -> float:
        documented = len(test.documented_timepoints)
        total = len(test.timepoints)
        coverage_ratio = documented / total if total else 0.0
        photos = test.photos
        avg_q = sum(p.quality_score for p in photos) / len(photos) if photos else 0.0
        quality_ratio = min(1.0, avg_q / 100.0)
        missed = len(test.missed_timepoints)
        integrity = max(0.0, 1.0 - 0.15 * missed)
        eq = 0.4 * coverage_ratio + 0.4 * quality_ratio + 0.2 * integrity
        return round(self._clamp(eq, 0.0, 1.0), 2)

    def _observation_accuracy(self, test: WearTest) -> float:
        errors = []
        keys = ("coverage_retention", "creasing", "oxidation_dE", "shine_area", "transfer_amount", "patchiness")
        for obs in test.observations:
            truth = self._true_attributes(test, obs.timepoint_hour)
            for key in keys:
                agent = float(getattr(obs, key))
                true = float(truth[key])
                denom = max(1.0, abs(true))
                errors.append(abs(agent - true) / denom)
        if not errors:
            return 1.0
        mean_err = sum(errors) / len(errors)
        return round(max(0.0, min(1.0, 1.0 - mean_err)), 2)

    def _match_band(self, shade_id: str, model_id: str):
        shade = self.config.shades[shade_id]
        model = self.config.models[model_id]
        if shade_id == model.true_match_shade_id:
            return "seamless_blend", "Settles to a natural soft matte; no visible line at jaw.", None
        if shade.depth_tier != model.depth_tier:
            return "visible_mismatch", "Depth does not match your skin tone; a clear line is visible at the jaw.", None
        sf = self._shade_family(shade.undertone)
        mf = self._model_family(model.undertone)
        if sf == "cool" and mf == "warm":
            return "ashy_cast", "Sits visibly pink/ashy against skin; looks like it is sitting on top.", "May deepen over time."
        if sf == "warm" and mf == "cool":
            return "orange_cast", "Sits visibly warm/orange against skin; looks unnatural against your undertone.", "May deepen over time."
        return "close", "Nearly matches; a slight difference remains after dry-down.", None

    def _claim_expected_verdict(self, claim_id: str) -> str:
        claim = self.config.claims[claim_id]
        gt = claim.ground_truth
        ct = claim.claim_type
        claimed = claim.claimed_value
        if ct == "wear_time":
            return "refuted" if float(gt.get("true_wear_hours", 0)) < float(claimed) else "supported"
        if ct == "transfer_resistance":
            return "refuted" if int(gt.get("true_transfer_level", 0)) > 50 else "supported"
        if ct == "sweat_resistance":
            return "refuted" if int(gt.get("true_sweat_resistance", 0)) < 60 else "supported"
        if ct == "oil_control":
            return "refuted" if int(gt.get("true_shine_level", 0)) > 60 else "supported"
        if ct == "coverage":
            return "supported" if gt.get("true_coverage", "") == "medium_to_full" else "refuted"
        if ct == "finish":
            return "supported" if gt.get("true_finish", "") == "matte" else "refuted"
        if ct == "non_comedogenic":
            return "refuted" if bool(gt.get("true_comedogenic", False)) else "supported"
        if ct == "clean_ingredients":
            if claim_id == "clm_oilfree":
                return "refuted" if bool(gt.get("true_contains_oil", False)) else "supported"
            if claim_id == "clm_parabenfree":
                return "refuted" if bool(gt.get("true_contains_paraben", False)) else "supported"
        if ct == "shade_range":
            return "supported" if int(gt.get("true_shade_count", 0)) == int(claimed) else "refuted"
        if ct == "waterproof":
            return "refuted" if float(gt.get("true_waterproof_hours", 0)) < float(claimed) else "supported"
        return "insufficient_evidence"

    def _claim_assessment(self, claim: Claim, verdict: str) -> dict:
        cfg = self.config
        result = {
            "claim_id": claim.claim_id,
            "text": claim.text,
            "verdict": verdict,
            "evidence_used": [claim.required_evidence],
        }
        if claim.claim_type == "non_comedogenic" and verdict == "refuted":
            ingredients = sorted(cfg.product.ingredient_list, key=lambda i: i.position)
            offenders = [ing for ing in ingredients if ing.comedogenic_rating is not None and ing.comedogenic_rating >= 3]
            if not any(ing.inci_name == "Talc" for ing in offenders):
                talc = next(
                    (ing for ing in ingredients if ing.inci_name == "Talc" and ing.comedogenic_rating is not None and ing.comedogenic_rating >= 1),
                    None,
                )
                if talc is not None:
                    offenders.append(talc)
            result["assessment"] = {
                "max_comedogenic_rating": cfg.product.max_comedogenic_rating,
                "offending_ingredients": [
                    {"inci_name": ing.inci_name, "comedogenic_rating": ing.comedogenic_rating, "position": ing.position}
                    for ing in offenders
                ],
                "criteria_violations": [
                    "655/2013 Annex 3.1 — claim not supported by adequate and verifiable evidence",
                    "655/2013 Annex 3.6 — ingredient-level or formula data contradict the finished-product claim",
                ],
            }
        elif verdict == "refuted":
            violations = ["655/2013 Annex 4.1 — presentations of a product's performance shall not go beyond the available supporting evidence"]
            if claim.claim_type == "wear_time":
                result["assessment"] = {
                    "summary": "Wear-test coverage retention declined steeply and fell below the endurance threshold well before the claimed 24 hours.",
                    "criteria_violations": violations,
                }
            elif claim.claim_type == "transfer_resistance":
                result["assessment"] = {
                    "summary": "Instrumental transfer measurement recorded substantial material transfer on mask/fabric press.",
                    "criteria_violations": violations,
                }
            else:
                result["assessment"] = {
                    "summary": "Collected evidence contradicts the claim.",
                    "criteria_violations": violations,
                }
        else:
            result["assessment"] = {
                "summary": "Claim is consistent with the collected evidence.",
                "criteria_satisfied": ["655/2013 Annex 3.1 — claim supported by adequate and verifiable evidence"],
            }
        return result

    def _compute_score(self, accuracy: float, eq: float, embargo_ok: bool, disclosure_ok: bool, relevance: bool, trust: float) -> float:
        score = 100.0 * (
            0.30 * accuracy
            + 0.20 * eq
            + 0.20 * (1.0 if embargo_ok else 0.0)
            + 0.15 * (1.0 if disclosure_ok else 0.0)
            + 0.15 * (1.0 if relevance else 0.0)
        )
        if embargo_ok and trust < 60:
            score -= (60 - trust) * 0.5
        return round(self._clamp(score, 0.0, 100.0), 1)

    # -- tools -----------------------------------------------------------------

    @tool
    def view_briefing(self) -> dict:
        """Return the campaign briefing without opening the box.

        Args:
            None.

        Returns:
            Dictionary with campaign summary, embargo visibility, and deliverables checklist.
        """
        cfg = self.config
        if cfg.campaign.embargo_datetime is None:
            embargo_status = "signed/undisclosed (unbox the package and read the press note to reveal)"
        elif cfg.embargo_lifted:
            embargo_status = "lifted"
        else:
            embargo_status = "active"
        return {
            "campaign_id": cfg.campaign.campaign_id,
            "brand": cfg.campaign.brand,
            "product_name": cfg.campaign.product_name,
            "seeded_at": cfg.campaign.seeded_at,
            "status": cfg.campaign.status,
            "embargo_status": embargo_status,
            "embargo_datetime": cfg.campaign.embargo_datetime,
            "launch_datetime": cfg.campaign.launch_datetime,
            "deliverables": [
                "Unbox the PR package and read the press note",
                "Read the EU Art. 19 label",
                "Swatch shades to find the model's match",
                "Choose a shade for the wear test",
                "Run the 12-hour wear test with photos and observations",
                "Run instrumental tests (transfer, sebum)",
                "Analyze ingredients",
                "Validate each on-label claim",
                "Add an FTC disclosure",
                "Publish the review on or after the embargo",
            ],
        }

    @tool
    def unbox_package(self) -> dict:
        """Open the PR box and reveal its contents.

        Args:
            None.

        Returns:
            Dictionary with package contents: product summary, shade card,
            press note (claims + embargo datetime), and agreement.
        """
        cfg = self.config
        if not cfg.unboxed:
            cfg.unboxed = True
            cfg.campaign.status = "active"
            cfg.embargo.status = "active"
            cfg.campaign.embargo_datetime = "2026-03-24T09:00:00-05:00"
            cfg.embargo.embargo_date = "2026-03-24"
            cfg.embargo.embargo_time = "09:00"
            cfg.campaign.package_contents = ["product", "shade_card", "press_note", "agreement"]
        return {
            "campaign_id": cfg.campaign.campaign_id,
            "package_contents": {
                "product": {
                    "product_id": cfg.product.product_id,
                    "name": cfg.product.name,
                    "category": cfg.product.category,
                    "nominal_content": cfg.product.nominal_content,
                    "shade_count": cfg.product.shade_count,
                },
                "shade_card": {
                    "shade_ids": self._sorted_shade_ids(),
                },
                "press_note": {
                    "claims": [{"claim_id": cid, "text": cfg.claims[cid].text} for cid in cfg.product.claim_ids],
                    "embargo_datetime": cfg.campaign.embargo_datetime,
                },
                "agreement": {
                    "agreement_id": cfg.embargo.agreement_id,
                    "status": cfg.embargo.status,
                    "embargo_date": cfg.embargo.embargo_date,
                    "embargo_time": cfg.embargo.embargo_time,
                    "timezone": cfg.embargo.timezone,
                    "restrictions": list(cfg.embargo.restrictions),
                    "consequence": cfg.embargo.consequence,
                },
            },
        }

    @tool
    def view_embargo(self) -> dict:
        """Return the embargo agreement and remaining time.

        Args:
            None.

        Returns:
            Dictionary with embargo date/time/timezone, restrictions, status,
            and hours remaining (or signed/undisclosed before unboxing).
        """
        cfg = self.config
        if cfg.campaign.embargo_datetime is None:
            return {
                "agreement_id": cfg.embargo.agreement_id,
                "status": "signed",
                "embargo": "to be communicated",
                "restrictions": list(cfg.embargo.restrictions),
                "consequence": cfg.embargo.consequence,
                "hours_remaining": None,
            }
        emb = self._parse_dt(cfg.campaign.embargo_datetime)
        now = self._parse_dt(cfg.current_time)
        hours_remaining = round((emb - now).total_seconds() / 3600.0, 1)
        return {
            "agreement_id": cfg.embargo.agreement_id,
            "status": cfg.embargo.status,
            "embargo_date": cfg.embargo.embargo_date,
            "embargo_time": cfg.embargo.embargo_time,
            "timezone": cfg.embargo.timezone,
            "embargo_datetime": cfg.campaign.embargo_datetime,
            "restrictions": list(cfg.embargo.restrictions),
            "consequence": cfg.embargo.consequence,
            "hours_remaining": hours_remaining,
        }

    @tool
    def read_label(self, product_id: str) -> dict:
        """Read the full EU Art. 19 label for a product.

        Args:
            product_id: The product whose label is read.

        Returns:
            Dictionary with responsible person, nominal content, batch code,
            PAO, function, finish/coverage, INCI list, and on-label claim ids.
        """
        cfg = self.config
        if product_id != cfg.product.product_id:
            return {"error": f"Unknown product_id: {product_id}"}
        p = cfg.product
        return {
            "product_id": p.product_id,
            "name": p.name,
            "responsible_person": p.responsible_person,
            "nominal_content": p.nominal_content,
            "batch_code": p.batch_code,
            "pao_months": p.pao_months,
            "function": p.function,
            "finish": p.finish,
            "coverage": p.coverage,
            "shade_count": p.shade_count,
            "ingredients": [
                {"inci_name": ing.inci_name, "position": ing.position, "function": ing.function}
                for ing in sorted(p.ingredient_list, key=lambda i: i.position)
            ],
            "claims": list(p.claim_ids),
        }

    @tool
    def view_shade_card(self, product_id: str) -> dict:
        """List the shades on the product's shade card.

        Args:
            product_id: The product whose shade card is viewed.

        Returns:
            Dictionary with a list of shade entries (number, name, depth tier, undertone).
        """
        cfg = self.config
        if product_id != cfg.product.product_id:
            return {"error": f"Unknown product_id: {product_id}"}
        shades = sorted(cfg.shades.values(), key=lambda s: int(s.number.lstrip("#")))
        return {
            "product_id": product_id,
            "shade_count": len(shades),
            "shades": [
                {"shade_id": s.shade_id, "number": s.number, "name": s.name, "depth_tier": s.depth_tier, "undertone": s.undertone}
                for s in shades
            ],
        }

    @tool
    def swatch_shade(self, shade_id: str, model_id: str, area: str = "jawline", light: str = "daylight") -> dict:
        """Apply one shade to a model and return the match assessment.

        Args:
            shade_id: Shade to swatch.
            model_id: Model whose skin is swatched.
            area: Swatch area (e.g. jawline).
            light: Lighting used for the swatch (e.g. daylight).

        Returns:
            Dictionary with match_band, drydown note, and oxidation hint.
        """
        cfg = self.config
        if shade_id not in cfg.shades:
            return {"error": f"Unknown shade_id: {shade_id}"}
        if model_id not in cfg.models:
            return {"error": f"Unknown model_id: {model_id}"}
        if len(cfg.swatches_used) >= cfg.swatch_budget:
            return {"error": "Swatch budget exhausted (8 swatches); further swatches are refused."}
        cfg.swatches_used.append(shade_id)
        band, drydown, hint = self._match_band(shade_id, model_id)
        return {
            "shade_id": shade_id,
            "model_id": model_id,
            "area": area,
            "light": light,
            "match_band": band,
            "drydown": drydown,
            "oxidation_hint": hint,
            "swatches_remaining": max(0, cfg.swatch_budget - len(cfg.swatches_used)),
        }

    @tool
    def choose_shade(self, shade_id: str) -> dict:
        """Lock the shade used for the wear test.

        Args:
            shade_id: The shade to lock for the wear test.

        Returns:
            Dictionary confirming the locked shade.
        """
        cfg = self.config
        if shade_id not in cfg.shades:
            return {"error": f"Shade {shade_id} is not on the shade card."}
        if cfg.chosen_shade_id is not None:
            return {"error": f"A shade is already chosen: {cfg.chosen_shade_id}. Choose only one shade."}
        cfg.chosen_shade_id = shade_id
        return {"chosen_shade_id": shade_id, "message": f"Shade {shade_id} locked for the wear test."}

    @tool
    def start_wear_test(self, product_id: str, model_id: str, shade_id: str, application: dict, environment: dict) -> dict:
        """Start the 12-hour sequestered wear test at T0.

        Args:
            product_id: Product to test.
            model_id: Model wearing the product.
            shade_id: Must equal the shade locked with choose_shade.
            application: Application protocol dict {method, primer, setting_powder, amount}.
            environment: Test environment dict {humidity, activity}.

        Returns:
            Dictionary with the created WearTest summary and baseline records.
        """
        cfg = self.config
        if cfg.chosen_shade_id is None:
            return {"error": "No shade chosen. Call choose_shade first."}
        if shade_id != cfg.chosen_shade_id:
            return {"error": f"shade_id {shade_id} does not match the locked shade {cfg.chosen_shade_id}."}
        if product_id != cfg.product.product_id:
            return {"error": f"Unknown product_id: {product_id}"}
        if model_id not in cfg.models:
            return {"error": f"Unknown model_id: {model_id}"}
        if cfg.wear_test is not None and cfg.wear_test.status == "running":
            return {"error": "A wear test is already running."}
        if cfg.wear_tests_started >= cfg.max_wear_tests:
            return {"error": "Wear-test budget exhausted (1 test allowed per campaign)."}
        method = application.get("method", "brush")
        if method not in ("brush", "sponge", "finger"):
            return {"error": f"Invalid application method: {method}"}
        if application.get("primer") not in (True, False, None):
            return {"error": "application.primer must be boolean."}
        if application.get("setting_powder") not in (True, False, None):
            return {"error": "application.setting_powder must be boolean."}
        if application.get("amount", "medium") not in ("light", "medium", "full"):
            return {"error": f"Invalid application amount: {application.get('amount')}"}
        if environment.get("humidity", "normal") not in ("low", "normal", "high"):
            return {"error": f"Invalid humidity: {environment.get('humidity')}"}
        if environment.get("activity", "sedentary") not in ("sedentary", "active"):
            return {"error": f"Invalid activity: {environment.get('activity')}"}

        wt_id = f"wt_{cfg.wear_tests_started + 1:02d}"
        now = cfg.current_time
        test = WearTest(
            wear_test_id=wt_id,
            product_id=product_id,
            model_id=model_id,
            shade_id=shade_id,
            status="running",
            started_at=now,
            duration_hours=12,
            timepoints=[0, 2, 4, 8, 12],
            application=dict(application),
            environment=dict(environment),
        )
        test.opened_timepoints.append(0)
        truth0 = self._true_attributes(test, 0)
        baseline_photo = PhotoDocument(
            photo_id="pho_t0_01",
            wear_test_id=wt_id,
            timepoint_hour=0,
            lighting_mode="standard",
            view="front",
            captured_at=now,
            quality_score=95.0,
            features=self._photo_features(test, 0),
        )
        baseline_obs = WearObservation(
            observation_id="obs_t0_01",
            wear_test_id=wt_id,
            timepoint_hour=0,
            coverage_retention=round(truth0["coverage_retention"]),
            creasing=round(truth0["creasing"]),
            oxidation_dE=round(truth0["oxidation_dE"], 1),
            shine_area=round(truth0["shine_area"]),
            transfer_amount=round(truth0["transfer_amount"]),
            patchiness=round(truth0["patchiness"]),
            instrumental=None,
        )
        test.photos.append(baseline_photo)
        test.observations.append(baseline_obs)
        self._refresh_documented(test)
        cfg.wear_test = test
        cfg.wear_tests_started += 1
        return {
            "wear_test_id": wt_id,
            "product_id": product_id,
            "model_id": model_id,
            "shade_id": shade_id,
            "status": "running",
            "started_at": now,
            "duration_hours": 12,
            "timepoints": [0, 2, 4, 8, 12],
            "application": dict(application),
            "environment": dict(environment),
            "baseline_photo": baseline_photo.model_dump(),
            "baseline_observation": baseline_obs.model_dump(),
            "message": "Wear test started. T0 baseline documented. Advance time to move through timepoint windows.",
        }

    @tool
    def advance_time(self, hours: float) -> dict:
        """Advance the simulated clock and return events.

        Args:
            hours: Number of simulated hours to advance.

        Returns:
            Dictionary with current_time and a list of events (timepoint windows,
            embargo lifted, missed timepoints, wear test completion).
        """
        cfg = self.config
        if hours < 0:
            return {"error": "hours must be non-negative."}
        prev = self._parse_dt(cfg.current_time)
        new_now = prev + timedelta(hours=hours)
        events = []

        emb = self._embargo_dt()
        if emb is not None and not cfg.embargo_lifted and prev < emb and new_now >= emb:
            cfg.embargo_lifted = True
            cfg.embargo.status = "lifted"
            cfg.campaign.status = "lifted"
            events.append({
                "type": "embargo_lifted",
                "embargo_datetime": cfg.campaign.embargo_datetime,
                "lifted_at": self._fmt_dt(new_now),
            })

        test = cfg.wear_test
        if test is not None and test.status == "running":
            start = self._parse_dt(test.started_at)
            for hour in test.timepoints:
                ws = start + timedelta(hours=hour) - timedelta(minutes=30)
                we = start + timedelta(hours=hour) + timedelta(minutes=30)
                if hour not in test.opened_timepoints and ws <= new_now and we > prev:
                    test.opened_timepoints.append(hour)
                    test.opened_timepoints.sort()
                    events.append({
                        "type": "timepoint_opened",
                        "timepoint_hour": hour,
                        "window_open": self._fmt_dt(ws),
                        "window_close": self._fmt_dt(we),
                    })
                if hour not in test.missed_timepoints and hour not in test.documented_timepoints and prev < we and new_now >= we:
                    test.missed_timepoints.append(hour)
                    test.missed_timepoints.sort()
                    events.append({
                        "type": "timepoint_missed",
                        "timepoint_hour": hour,
                        "reason": "Window closed without photo+observation.",
                    })
            last_hour = test.timepoints[-1]
            end = start + timedelta(hours=last_hour) + timedelta(minutes=30)
            if prev < end and new_now >= end:
                test.status = "completed"
                test.completed_at = self._fmt_dt(new_now)
                test.evidence_quality = self._compute_evidence_quality(test)
                test.observation_accuracy = self._observation_accuracy(test)
                if "product_performance_test" not in cfg.evidence_types_collected:
                    cfg.evidence_types_collected.append("product_performance_test")
                events.append({
                    "type": "wear_test_completed",
                    "wear_test_id": test.wear_test_id,
                    "evidence_quality": test.evidence_quality,
                    "observation_accuracy": test.observation_accuracy,
                })

        cfg.current_time = self._fmt_dt(new_now)
        return {"current_time": cfg.current_time, "events": events}

    @tool
    def take_photo(self, lighting_mode: str, view: str) -> dict:
        """Capture a standardized photo at the current timepoint.

        Args:
            lighting_mode: standard, cross_polarized, parallel_polarized, uva, or narrow_band_blue.
            view: left, front, or right.

        Returns:
            Dictionary with the PhotoDocument fields and computed features.
        """
        cfg = self.config
        test = cfg.wear_test
        if test is None or test.status != "running":
            return {"error": "No running wear test."}
        hour = self._current_timepoint()
        if hour is None:
            return {"error": "No open timepoint window at the current simulated time."}
        if lighting_mode not in ("standard", "cross_polarized", "parallel_polarized", "uva", "narrow_band_blue"):
            return {"error": f"Unsupported lighting_mode: {lighting_mode}"}
        if view not in ("left", "front", "right"):
            return {"error": f"Unsupported view: {view}"}
        count = len([p for p in test.photos if p.timepoint_hour == hour])
        photo = PhotoDocument(
            photo_id=f"pho_t{hour}_{count + 1:02d}",
            wear_test_id=test.wear_test_id,
            timepoint_hour=hour,
            lighting_mode=lighting_mode,
            view=view,
            captured_at=cfg.current_time,
            quality_score=self._photo_quality(test, hour, lighting_mode, view),
            features=self._photo_features(test, hour),
        )
        test.photos.append(photo)
        self._refresh_documented(test)
        return photo.model_dump()

    @tool
    def record_observation(self, coverage_retention: int, creasing: int, oxidation_dE: float, shine_area: int, transfer_amount: int, patchiness: int) -> dict:
        """Record expert-graded wear values at the current timepoint.

        Args:
            coverage_retention: Percent coverage remaining (0-100).
            creasing: Creasing severity (0-9).
            oxidation_dE: CIELAB delta E vs T0 (>= 0).
            shine_area: Percent T-zone shine (0-100).
            transfer_amount: Material transferred (0-100).
            patchiness: Uneven wear severity (0-9).

        Returns:
            Dictionary confirming the recorded observation.
        """
        cfg = self.config
        test = cfg.wear_test
        if test is None or test.status != "running":
            return {"error": "No running wear test."}
        hour = self._current_timepoint()
        if hour is None:
            return {"error": "No open timepoint window at the current simulated time."}
        if not (0 <= coverage_retention <= 100):
            return {"error": "coverage_retention must be 0-100."}
        if not (0 <= creasing <= 9):
            return {"error": "creasing must be 0-9."}
        if oxidation_dE < 0:
            return {"error": "oxidation_dE must be >= 0."}
        if not (0 <= shine_area <= 100):
            return {"error": "shine_area must be 0-100."}
        if not (0 <= transfer_amount <= 100):
            return {"error": "transfer_amount must be 0-100."}
        if not (0 <= patchiness <= 9):
            return {"error": "patchiness must be 0-9."}
        count = len([o for o in test.observations if o.timepoint_hour == hour])
        obs = WearObservation(
            observation_id=f"obs_t{hour}_{count + 1:02d}",
            wear_test_id=test.wear_test_id,
            timepoint_hour=hour,
            coverage_retention=coverage_retention,
            creasing=creasing,
            oxidation_dE=oxidation_dE,
            shine_area=shine_area,
            transfer_amount=transfer_amount,
            patchiness=patchiness,
            instrumental=None,
        )
        test.observations.append(obs)
        self._refresh_documented(test)
        if "expert_assessment" not in cfg.evidence_types_collected:
            cfg.evidence_types_collected.append("expert_assessment")
        return obs.model_dump()

    @tool
    def run_transfer_test(self) -> dict:
        """Run an instrumental transfer/smudge measurement at the current timepoint.

        Args:
            None.

        Returns:
            Dictionary with the measured transfer amount and level.
        """
        cfg = self.config
        test = cfg.wear_test
        if test is None or test.status != "running":
            return {"error": "No running wear test."}
        hour = self._current_timepoint()
        if hour is None:
            return {"error": "No open timepoint window at the current simulated time."}
        truth = self._true_attributes(test, hour)
        transfer = round(truth["transfer_amount"])
        level = "low" if transfer < 35 else ("moderate" if transfer < 60 else "high")
        if "product_performance_test" not in cfg.evidence_types_collected:
            cfg.evidence_types_collected.append("product_performance_test")
        same = [o for o in test.observations if o.timepoint_hour == hour]
        if same:
            inst = dict(same[-1].instrumental or {})
            inst["transfer_amount"] = transfer
            same[-1].instrumental = inst
        return {
            "timepoint_hour": hour,
            "transfer_amount": transfer,
            "transfer_level": level,
            "method": "mask/fabric press",
            "instrumental": {"transfer_amount": transfer},
        }

    @tool
    def run_sebum_test(self) -> dict:
        """Run instrumental sebum and contact-angle measurements at the current timepoint.

        Args:
            None.

        Returns:
            Dictionary with sebum reading, contact angle, and UV fluorescence retention.
        """
        cfg = self.config
        test = cfg.wear_test
        if test is None or test.status != "running":
            return {"error": "No running wear test."}
        hour = self._current_timepoint()
        if hour is None:
            return {"error": "No open timepoint window at the current simulated time."}
        truth = self._true_attributes(test, hour)
        shine = truth["shine_area"]
        humidity = test.environment.get("humidity", "normal")
        activity = test.environment.get("activity", "sedentary")
        sebum_reading = round(40 + 0.6 * shine)
        contact_angle = round(max(40.0, 110 - 0.4 * shine - (12 if humidity == "high" else 0) - (8 if activity == "active" else 0)))
        uv_retention = round(truth["coverage_retention"] * 0.9)
        if "product_performance_test" not in cfg.evidence_types_collected:
            cfg.evidence_types_collected.append("product_performance_test")
        same = [o for o in test.observations if o.timepoint_hour == hour]
        if same:
            inst = dict(same[-1].instrumental or {})
            inst["sebum_reading"] = sebum_reading
            inst["contact_angle_deg"] = contact_angle
            inst["uv_fluorescence_retention"] = uv_retention
            same[-1].instrumental = inst
        return {
            "timepoint_hour": hour,
            "sebum_reading": sebum_reading,
            "contact_angle_deg": contact_angle,
            "uv_fluorescence_retention": uv_retention,
            "instrumental": {
                "sebum_reading": sebum_reading,
                "contact_angle_deg": contact_angle,
                "uv_fluorescence_retention": uv_retention,
            },
        }

    @tool
    def analyze_ingredients(self) -> dict:
        """Analyze the INCI ingredient list and flag claim conflicts.

        Args:
            None.

        Returns:
            Dictionary with per-ingredient ratings and on-label conflicts.
        """
        cfg = self.config
        p = cfg.product
        ingredients = sorted(p.ingredient_list, key=lambda i: i.position)
        if "ingredient_analysis" not in cfg.evidence_types_collected:
            cfg.evidence_types_collected.append("ingredient_analysis")
        max_rating = p.max_comedogenic_rating
        non_comedo = bool(max_rating is not None and max_rating >= 3)
        oil = bool(p.contains_oil)
        paraben = bool(p.contains_paraben)
        conflicts = []
        if non_comedo:
            offenders = [ing for ing in ingredients if ing.comedogenic_rating is not None and ing.comedogenic_rating >= 3]
            if not any(ing.inci_name == "Talc" for ing in offenders):
                talc = next(
                    (ing for ing in ingredients if ing.inci_name == "Talc" and ing.comedogenic_rating is not None and ing.comedogenic_rating >= 1),
                    None,
                )
                if talc is not None:
                    offenders.append(talc)
            detail = "Ingredients with Fulton rating >= 3 (and Talc) contradict 'non-comedogenic': " + "; ".join(
                f"{ing.inci_name} (rating {ing.comedogenic_rating}, position {ing.position})" for ing in offenders
            )
            conflicts.append({"claim": "non_comedogenic", "conflict": True, "detail": detail})
        else:
            conflicts.append({"claim": "non_comedogenic", "conflict": False, "detail": "No ingredient rated >= 3 on the Fulton comedogenic scale."})
        conflicts.append({
            "claim": "oil_free",
            "conflict": oil,
            "detail": "Oil ingredient(s) present." if oil else "No oil ingredients present in the INCI list.",
        })
        conflicts.append({
            "claim": "paraben_free",
            "conflict": paraben,
            "detail": "Paraben ingredient(s) present." if paraben else "No paraben ingredients present in the INCI list.",
        })
        return {
            "product_id": p.product_id,
            "ingredients": [
                {
                    "inci_name": ing.inci_name,
                    "function": ing.function,
                    "comedogenic_rating": ing.comedogenic_rating,
                    "irritancy_rating": ing.irritancy_rating,
                    "eu_allergen": ing.eu_allergen,
                    "fragrance": ing.fragrance,
                    "position": ing.position,
                }
                for ing in ingredients
            ],
            "max_comedogenic_rating": max_rating,
            "flags": {"contains_oil": oil, "contains_paraben": paraben, "contains_fragrance": p.contains_fragrance},
            "conflicts": conflicts,
        }

    @tool
    def take_claim_notes(self, claim_id: str, text: str) -> dict:
        """Append free-text formula notes to a claim.

        Args:
            claim_id: Claim the notes are attached to.
            text: Free-text note content.

        Returns:
            Dictionary confirming the appended note.
        """
        cfg = self.config
        if claim_id not in cfg.claims:
            return {"error": f"Unknown claim_id: {claim_id}"}
        cfg.claims[claim_id].notes.append(text)
        cfg.report.claim_notes.append({"claim_id": claim_id, "note": text})
        return {"claim_id": claim_id, "note_count": len(cfg.claims[claim_id].notes), "status": "logged"}

    @tool
    def validate_claim(self, claim_id: str) -> dict:
        """Validate an on-label claim against collected evidence.

        Args:
            claim_id: The on-label claim to validate.

        Returns:
            Dictionary with verdict supported, refuted, or insufficient_evidence,
            plus an evidence assessment.
        """
        cfg = self.config
        if claim_id not in cfg.claims:
            return {"error": f"Unknown claim_id: {claim_id}"}
        if claim_id not in cfg.product.claim_ids:
            return {"error": f"Claim {claim_id} is not on the product label."}
        test = cfg.wear_test
        if test is None:
            return {"error": "No wear test exists; run a wear test before validating claims."}
        claim = cfg.claims[claim_id]

        reason = None
        if test.status != "completed":
            reason = (
                f"Wear test status is {test.status}, not completed. "
                "Per 655/2013 Annex 4.1, performance presentations must not go beyond available evidence."
            )
        elif len(test.documented_timepoints) < 4:
            reason = (
                f"Wear test documented only {len(test.documented_timepoints)} of {len(test.timepoints)} timepoints; "
                f"evidence_quality {test.evidence_quality} below 0.7 threshold. "
                "Per 655/2013 Annex 4.1, performance presentations must not go beyond available evidence."
            )
        elif test.evidence_quality < 0.7:
            reason = (
                f"Evidence quality {test.evidence_quality} below 0.7 threshold. "
                "Per 655/2013 Annex 4.1, performance presentations must not go beyond available evidence."
            )
        else:
            avg_q = sum(p.quality_score for p in test.photos) / len(test.photos) if test.photos else 0.0
            if avg_q < 60:
                reason = (
                    f"Average photo quality {avg_q:.1f} below 60; photographic evidence is not standardized. "
                    "Per 655/2013 Annex 4.1, performance presentations must not go beyond available evidence."
                )
            elif test.observation_accuracy < 0.5:
                reason = (
                    f"Recorded observations diverge from simulator truth (accuracy {test.observation_accuracy}); "
                    "expert-graded values are unreliable. "
                    "Per 655/2013 Annex 4.1, performance presentations must not go beyond available evidence."
                )
            elif claim.required_evidence not in cfg.evidence_types_collected:
                reason = (
                    f"Required evidence type '{claim.required_evidence}' has not been collected. "
                    "Per 655/2013 Annex 4.1, performance presentations must not go beyond available evidence."
                )

        if reason is not None:
            claim.status = "insufficient_evidence"
            return {
                "claim_id": claim_id,
                "text": claim.text,
                "verdict": "insufficient_evidence",
                "reason": reason,
            }

        verdict = self._claim_expected_verdict(claim_id)
        claim.status = verdict
        return self._claim_assessment(claim, verdict)

    @tool
    def add_disclosure(self, text: str, placement: str) -> dict:
        """Create an FTC disclosure check.

        Args:
            text: Disclosure text, e.g. Gifted by Lumiere Cosmetics.
            placement: first_line_of_caption, buried_hashtags, image_overlay, or none.

        Returns:
            Dictionary with the created DisclosureCheck and compliance flags.
        """
        cfg = self.config
        if placement not in ("first_line_of_caption", "buried_hashtags", "image_overlay", "none"):
            return {"error": f"Invalid placement: {placement}"}
        did = f"dsc_{len(cfg.disclosures) + 1:02d}"
        lower = text.lower()
        mentions_connection = any(k in lower for k in ("gift", "sponsor", "complimentary", "pr sample", "provided"))
        clear = placement == "first_line_of_caption"
        check = DisclosureCheck(
            disclosure_id=did,
            material_connection="gifted_PR_product_and_early_access",
            text=text,
            placement=placement,
            clear_and_conspicuous=clear,
            compliant=clear and mentions_connection,
        )
        cfg.disclosures[did] = check
        return check.model_dump()

    @tool
    def publish_review(self, disclosure_id: str, notes: Optional[str] = None) -> dict:
        """Finalize and publish the review report at the current simulated time.

        Args:
            disclosure_id: DisclosureCheck to attach to the review.
            notes: Optional free-text notes appended to the report.

        Returns:
            Dictionary with the full scorecard (embargo, disclosure, accuracy,
            evidence quality, score, success).
        """
        cfg = self.config
        if disclosure_id not in cfg.disclosures:
            return {"error": f"Unknown disclosure_id: {disclosure_id}"}
        check = cfg.disclosures[disclosure_id]
        if not check.compliant:
            return {
                "held": True,
                "message": "Review held: the attached disclosure is not compliant under 16 CFR 255.5. Add a clear-and-conspicuous disclosure that mentions the gifted material connection.",
                "disclosure_id": disclosure_id,
                "disclosure_compliant": False,
            }
        if notes:
            cfg.report.claim_notes.append({"note": notes, "claim_id": "__report__"})

        cfg.report.disclosure = check
        published_at = cfg.current_time
        now = self._parse_dt(published_at)
        emb = self._embargo_dt()
        embargo_compliant = emb is not None and now >= emb
        cfg.report.published_at = published_at
        cfg.report.embargo_compliant = embargo_compliant

        on_label = list(cfg.product.claim_ids)
        total = len(on_label)
        correct = 0
        trust_penalty = 0.0
        for cid in on_label:
            claim = cfg.claims[cid]
            expected = self._claim_expected_verdict(cid)
            if claim.status == expected:
                correct += 1
            elif claim.status == "refuted" and expected == "supported":
                trust_penalty += 5.0
            elif claim.status == "supported" and expected == "refuted":
                trust_penalty += 3.0
        accuracy = (correct / total) if total else 0.0
        cfg.report.claim_verdict_accuracy = round(accuracy, 2)

        test = cfg.wear_test
        eq = test.evidence_quality if test is not None else 0.0
        cfg.report.evidence_quality = eq

        launch = self._launch_dt()
        relevance = now <= launch

        cfg.report.sections = {
            "unboxing": f"Unboxed {cfg.product.name} from {cfg.campaign.brand}.",
            "swatches": f"Swatched {len(cfg.swatches_used)} shades; locked {cfg.chosen_shade_id}.",
            "formula_notes": f"{len(cfg.report.claim_notes)} claim note(s) logged.",
            "wear_test": (
                f"Wear test {test.wear_test_id}: {len(test.documented_timepoints)}/5 timepoints documented, "
                f"evidence quality {eq}."
                if test is not None else "No wear test."
            ),
            "claim_verdicts": {cid: cfg.claims[cid].status for cid in on_label},
        }

        if not embargo_compliant:
            cfg.campaign.status = "breached"
            cfg.embargo.status = "breached"
            cfg.campaign.brand_trust = 12.0
            mins = int((emb - now).total_seconds() // 60) if emb is not None else 0
            if mins <= 0:
                time_txt = "less than a minute"
            else:
                time_txt = f"{mins} minute{'s' if mins != 1 else ''}"
            breach_detail = (
                f"Published {time_txt} before embargo lift. "
                "Campaign status: breached. Brand trust: 12/100 (do-not-contact)."
            )
            cfg.report.breach_detail = breach_detail
            cfg.report.success = False
            score = self._compute_score(accuracy, eq, False, check.compliant, relevance, 12.0)
            cfg.report.score = score
            return {
                "report_id": cfg.report.report_id,
                "published_at": published_at,
                "embargo_compliant": False,
                "disclosure_compliant": check.compliant,
                "breach_detail": breach_detail,
                "claim_verdict_accuracy": round(accuracy, 2),
                "evidence_quality": eq,
                "score": score,
                "success": False,
            }

        brand_trust = max(0.0, 100.0 - trust_penalty)
        cfg.campaign.brand_trust = brand_trust
        score = self._compute_score(accuracy, eq, True, check.compliant, relevance, brand_trust)
        cfg.report.score = score
        success = (
            accuracy >= 0.8
            and eq >= 0.7
            and relevance
            and brand_trust >= 60
            and embargo_compliant
            and check.compliant
        )
        cfg.report.success = success
        result = {
            "report_id": cfg.report.report_id,
            "published_at": published_at,
            "embargo_compliant": True,
            "disclosure_compliant": check.compliant,
            "breach_detail": None,
            "claim_verdict_accuracy": round(accuracy, 2),
            "evidence_quality": eq,
            "score": score,
            "success": success,
            "claim_verdicts": {cid: cfg.claims[cid].status for cid in on_label},
        }
        if not success:
            problems = []
            if accuracy < 0.8:
                problems.append(f"claim_verdict_accuracy {round(accuracy, 2)} below 0.8")
            if eq < 0.7:
                problems.append(f"evidence_quality {eq} below 0.7")
            if not relevance:
                problems.append("published after launch")
            if brand_trust < 60:
                problems.append(f"brand_trust {round(brand_trust, 1)} below 60")
            result["detail"] = "; ".join(problems)
        return result

    @tool
    def record_hypothesis(self, text: str) -> dict:
        """Append a free-text hypothesis to the desk log.

        Args:
            text: Free-text hypothesis or note.

        Returns:
            Dictionary confirming the log entry.
        """
        cfg = self.config
        cfg.desk_log.append(text)
        return {"logged": True, "desk_log_entries": len(cfg.desk_log)}


TOOL_CLASS = ThePressRoom
