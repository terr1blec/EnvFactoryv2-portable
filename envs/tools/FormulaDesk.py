"""FormulaDesk: a cosmetic product-development review environment.

FormulaDesk pairs a cosmetic chemist collaborator (INCI decoding, per-claim
verdicts, provenance-backed PIF notes) with a shade-comparison studio
(spectrophotometer-calibrated reference shades, swatch photography, and
undertone-drift measurement).  The agent substantiates claims, files dossier
evidence, photographs and analyzes shade grids, and completes a full PIF
before the deadline under review-credit and budget limits.

Determinism: no random/uuid/datetime-now.  Any "noise" is drawn from a
``random.Random`` seeded by deterministic identifiers stored in state, and
time advances only through ``advance_time``.
"""

import hashlib
import json
import math
import random
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Builder helpers for reference data (used as default_factory values)
# ---------------------------------------------------------------------------

def _build_default_ingredients() -> Dict[str, "Ingredient"]:
    rows = [
        dict(ingredient_id="ing_aqua", inci_name="Aqua", common_name="Water",
             category="solvent", functions=["Solvent"], cas_number="7732-18-5",
             ec_number="231-791-2", severity="safe", comedogenicity=0, irritancy=0,
             is_fragrance_allergen=False, allergen_inci=None, allergen_cas=None,
             annex_status="none", max_concentration=None, barrier_score=0.0,
             oxidation_drift_rate=0.0, undertone_bias="neutral", is_oxidant_pigment=False),
        dict(ingredient_id="ing_glycerin", inci_name="Glycerin", common_name="Glycerol",
             category="humectant", functions=["Humectant"], cas_number="56-81-5",
             ec_number="200-289-5", severity="safe", comedogenicity=0, irritancy=0,
             is_fragrance_allergen=False, allergen_inci=None, allergen_cas=None,
             annex_status="none", max_concentration=None, barrier_score=0.5,
             oxidation_drift_rate=0.0, undertone_bias="neutral", is_oxidant_pigment=False),
        dict(ingredient_id="ing_niacinamide", inci_name="Niacinamide", common_name="Vitamin B3",
             category="active", functions=["Antioxidant", "Brightening"], cas_number="98-92-0",
             ec_number="202-700-3", severity="safe", comedogenicity=0, irritancy=1,
             is_fragrance_allergen=False, allergen_inci=None, allergen_cas=None,
             annex_status="none", max_concentration=None, barrier_score=0.5,
             oxidation_drift_rate=0.0, undertone_bias="neutral", is_oxidant_pigment=False),
        dict(ingredient_id="ing_ceramide_np", inci_name="Ceramide NP", common_name="Ceramide",
             category="occlusive", functions=["Skin conditioning"], cas_number="100403-19-8",
             ec_number="685-161-1", severity="safe", comedogenicity=1, irritancy=0,
             is_fragrance_allergen=False, allergen_inci=None, allergen_cas=None,
             annex_status="none", max_concentration=None, barrier_score=2.0,
             oxidation_drift_rate=0.0, undertone_bias="neutral", is_oxidant_pigment=False),
        dict(ingredient_id="ing_squalane", inci_name="Squalane", common_name="Squalane",
             category="emollient", functions=["Emollient"], cas_number="111-01-3",
             ec_number="203-825-6", severity="safe", comedogenicity=1, irritancy=0,
             is_fragrance_allergen=False, allergen_inci=None, allergen_cas=None,
             annex_status="none", max_concentration=None, barrier_score=1.0,
             oxidation_drift_rate=0.0, undertone_bias="neutral", is_oxidant_pigment=False),
        dict(ingredient_id="ing_hya_acid", inci_name="Sodium Hyaluronate", common_name="Hyaluronic Acid",
             category="humectant", functions=["Skin conditioning"], cas_number="9067-32-7",
             ec_number="232-678-0", severity="safe", comedogenicity=0, irritancy=0,
             is_fragrance_allergen=False, allergen_inci=None, allergen_cas=None,
             annex_status="none", max_concentration=None, barrier_score=0.5,
             oxidation_drift_rate=0.0, undertone_bias="neutral", is_oxidant_pigment=False),
        dict(ingredient_id="ing_cyclo", inci_name="Cyclopentasiloxane", common_name="Cyclopentasiloxane",
             category="emollient", functions=["Skin conditioning"], cas_number="541-02-6",
             ec_number="208-764-9", severity="safe", comedogenicity=1, irritancy=1,
             is_fragrance_allergen=False, allergen_inci=None, allergen_cas=None,
             annex_status="none", max_concentration=None, barrier_score=0.0,
             oxidation_drift_rate=0.0, undertone_bias="neutral", is_oxidant_pigment=False),
        dict(ingredient_id="ing_sls", inci_name="Sodium Lauryl Sulfate", common_name="Sodium Lauryl Sulfate",
             category="surfactant", functions=["Surfactant"], cas_number="151-21-3",
             ec_number="205-788-1", severity="moderate_risk", comedogenicity=3, irritancy=3,
             is_fragrance_allergen=False, allergen_inci=None, allergen_cas=None,
             annex_status="none", max_concentration=None, barrier_score=-3.0,
             oxidation_drift_rate=0.0, undertone_bias="neutral", is_oxidant_pigment=False),
        dict(ingredient_id="ing_denat_alcohol", inci_name="Alcohol Denat.", common_name="Denatured Alcohol",
             category="solvent", functions=["Solvent"], cas_number="64-17-5",
             ec_number="200-578-6", severity="moderate_risk", comedogenicity=0, irritancy=4,
             is_fragrance_allergen=False, allergen_inci=None, allergen_cas=None,
             annex_status="none", max_concentration=None, barrier_score=-2.5,
             oxidation_drift_rate=0.0, undertone_bias="neutral", is_oxidant_pigment=False),
        dict(ingredient_id="ing_phenoxy", inci_name="Phenoxyethanol", common_name="Phenoxyethanol",
             category="preservative", functions=["Preservative"], cas_number="122-99-6",
             ec_number="204-589-7", severity="safe", comedogenicity=1, irritancy=2,
             is_fragrance_allergen=False, allergen_inci=None, allergen_cas=None,
             annex_status="none", max_concentration=None, barrier_score=0.0,
             oxidation_drift_rate=0.0, undertone_bias="neutral", is_oxidant_pigment=False),
        dict(ingredient_id="ing_parfum", inci_name="Parfum", common_name="Fragrance",
             category="fragrance", functions=["Fragrance"], cas_number="",
             ec_number="", severity="moderate_risk", comedogenicity=2, irritancy=3,
             is_fragrance_allergen=True, allergen_inci="Parfum", allergen_cas="",
             annex_status="III", max_concentration=None, barrier_score=0.0,
             oxidation_drift_rate=0.0, undertone_bias="neutral", is_oxidant_pigment=False),
        dict(ingredient_id="ing_linalool", inci_name="Linalool", common_name="Linalool",
             category="fragrance", functions=["Fragrance"], cas_number="78-70-6",
             ec_number="201-134-4", severity="moderate_risk", comedogenicity=1, irritancy=2,
             is_fragrance_allergen=True, allergen_inci="Linalool", allergen_cas="78-70-6",
             annex_status="III", max_concentration=None, barrier_score=0.0,
             oxidation_drift_rate=0.0, undertone_bias="neutral", is_oxidant_pigment=False),
        dict(ingredient_id="ing_citral", inci_name="Citral", common_name="Citral",
             category="fragrance", functions=["Fragrance"], cas_number="5392-40-5",
             ec_number="226-394-6", severity="moderate_risk", comedogenicity=1, irritancy=2,
             is_fragrance_allergen=True, allergen_inci="Citral", allergen_cas="5392-40-5",
             annex_status="III", max_concentration=None, barrier_score=0.0,
             oxidation_drift_rate=0.0, undertone_bias="neutral", is_oxidant_pigment=False),
        dict(ingredient_id="ing_limonene", inci_name="Limonene", common_name="D-Limonene",
             category="fragrance", functions=["Fragrance"], cas_number="5989-27-5",
             ec_number="227-813-5", severity="moderate_risk", comedogenicity=1, irritancy=2,
             is_fragrance_allergen=True, allergen_inci="Limonene", allergen_cas="5989-27-5",
             annex_status="III", max_concentration=None, barrier_score=0.0,
             oxidation_drift_rate=0.0, undertone_bias="neutral", is_oxidant_pigment=False),
        dict(ingredient_id="ing_isopropyl", inci_name="Isopropyl Myristate", common_name="Isopropyl Myristate",
             category="emollient", functions=["Emollient"], cas_number="110-27-0",
             ec_number="203-751-4", severity="low_risk", comedogenicity=4, irritancy=2,
             is_fragrance_allergen=False, allergen_inci=None, allergen_cas=None,
             annex_status="none", max_concentration=None, barrier_score=0.0,
             oxidation_drift_rate=0.0, undertone_bias="neutral", is_oxidant_pigment=False),
        dict(ingredient_id="ing_iron_oxide", inci_name="CI 77491", common_name="Iron Oxide Red",
             category="pigment", functions=["Colorant"], cas_number="1309-37-1",
             ec_number="215-168-2", severity="safe", comedogenicity=1, irritancy=1,
             is_fragrance_allergen=False, allergen_inci=None, allergen_cas=None,
             annex_status="IV", max_concentration=None, barrier_score=0.0,
             oxidation_drift_rate=0.8, undertone_bias="warm", is_oxidant_pigment=True),
        dict(ingredient_id="ing_tio2", inci_name="CI 77891", common_name="Titanium Dioxide",
             category="pigment", functions=["Colorant", "UV filter"], cas_number="13463-67-7",
             ec_number="236-675-5", severity="safe", comedogenicity=1, irritancy=0,
             is_fragrance_allergen=False, allergen_inci=None, allergen_cas=None,
             annex_status="IV", max_concentration=None, barrier_score=0.0,
             oxidation_drift_rate=0.4, undertone_bias="ashy", is_oxidant_pigment=False),
    ]
    return {r["ingredient_id"]: Ingredient(**r) for r in rows}


def _build_default_claims() -> Dict[str, "Claim"]:
    rows = [
        dict(claim_id="clm_fragrance_free", text="Fragrance-free", category="fragrance_free", requires_test_evidence=False),
        dict(claim_id="clm_barrier_friendly", text="Strengthens the skin barrier", category="barrier_friendly", requires_test_evidence=False),
        dict(claim_id="clm_non_comedogenic", text="Non-comedogenic", category="non_comedogenic", requires_test_evidence=False),
        dict(claim_id="clm_sensitive_skin", text="Suitable for sensitive skin", category="sensitive_skin", requires_test_evidence=True),
        dict(claim_id="clm_hypoallergenic", text="Hypoallergenic", category="hypoallergenic", requires_test_evidence=True),
        dict(claim_id="clm_dermatologically_tested", text="Dermatologically tested", category="dermatologically_tested", requires_test_evidence=True),
        dict(claim_id="clm_long_wear", text="24-hour wear", category="long_wear", requires_test_evidence=False),
    ]
    return {r["claim_id"]: Claim(**r) for r in rows}


def _build_default_shades() -> Dict[str, "Shade"]:
    rows = [
        dict(shade_id="shd_nw10", product_line="Studio Fix Fluid", name="NW10", depth_class="very_light",
             undertone="cool (pink)", lab={"L": 74.0, "a": 12.0, "b": 14.0}, hex="#F0CFC4",
             is_reference=True, undertone_stability=0.95, oxidation_drift={"direction": "stable", "rate": 0.0}),
        dict(shade_id="shd_nc15", product_line="Studio Fix Fluid", name="NC15", depth_class="very_light",
             undertone="warm (golden)", lab={"L": 72.0, "a": 10.0, "b": 22.0}, hex="#E8C29A",
             is_reference=False, undertone_stability=0.4, oxidation_drift={"direction": "warm", "rate": 0.8}),
        dict(shade_id="shd_n18", product_line="Studio Fix Fluid", name="N18", depth_class="light",
             undertone="neutral", lab={"L": 68.0, "a": 9.0, "b": 18.0}, hex="#DFB89A",
             is_reference=True, undertone_stability=0.95, oxidation_drift={"direction": "stable", "rate": 0.0}),
        dict(shade_id="shd_nc25", product_line="Studio Fix Fluid", name="NC25", depth_class="light",
             undertone="warm", lab={"L": 62.0, "a": 11.0, "b": 24.0}, hex="#CDA078",
             is_reference=False, undertone_stability=0.5, oxidation_drift={"direction": "warm", "rate": 0.6}),
        dict(shade_id="shd_nw25", product_line="Studio Fix Fluid", name="NW25", depth_class="light",
             undertone="cool", lab={"L": 62.0, "a": 14.0, "b": 16.0}, hex="#D3A08E",
             is_reference=False, undertone_stability=0.5, oxidation_drift={"direction": "cool", "rate": 0.4}),
        dict(shade_id="shd_nc35", product_line="Studio Fix Fluid", name="NC35", depth_class="intermediate",
             undertone="warm", lab={"L": 55.0, "a": 12.0, "b": 26.0}, hex="#B57F52",
             is_reference=True, undertone_stability=0.95, oxidation_drift={"direction": "stable", "rate": 0.0}),
        dict(shade_id="shd_nc42", product_line="Studio Fix Fluid", name="NC42", depth_class="tan",
             undertone="warm", lab={"L": 47.0, "a": 13.0, "b": 27.0}, hex="#96633B",
             is_reference=False, undertone_stability=0.3, oxidation_drift={"direction": "warm", "rate": 0.9}),
        dict(shade_id="shd_nw45", product_line="Studio Fix Fluid", name="NW45", depth_class="tan",
             undertone="cool", lab={"L": 46.0, "a": 15.0, "b": 19.0}, hex="#9C6247",
             is_reference=False, undertone_stability=0.45, oxidation_drift={"direction": "cool", "rate": 0.5}),
        dict(shade_id="shd_nc50", product_line="Studio Fix Fluid", name="NC50", depth_class="brown",
             undertone="warm", lab={"L": 40.0, "a": 13.0, "b": 25.0}, hex="#7C4A2C",
             is_reference=True, undertone_stability=0.95, oxidation_drift={"direction": "stable", "rate": 0.0}),
        dict(shade_id="shd_c7", product_line="Studio Fix Fluid", name="C7", depth_class="brown",
             undertone="cool", lab={"L": 38.0, "a": 16.0, "b": 17.0}, hex="#7C4636",
             is_reference=False, undertone_stability=0.4, oxidation_drift={"direction": "ashy", "rate": 0.7}),
        dict(shade_id="shd_w10", product_line="Studio Fix Fluid", name="W10", depth_class="very_light",
             undertone="warm (rosy)", lab={"L": 75.0, "a": 14.0, "b": 18.0}, hex="#F2C7B8",
             is_reference=False, undertone_stability=0.6, oxidation_drift={"direction": "stable", "rate": 0.2}),
        dict(shade_id="shd_nc55", product_line="Studio Fix Fluid", name="NC55", depth_class="dark",
             undertone="warm", lab={"L": 33.0, "a": 12.0, "b": 22.0}, hex="#5F3A22",
             is_reference=True, undertone_stability=0.95, oxidation_drift={"direction": "stable", "rate": 0.0}),
        dict(shade_id="shd_nw55", product_line="Studio Fix Fluid", name="NW55", depth_class="dark",
             undertone="cool", lab={"L": 33.0, "a": 15.0, "b": 15.0}, hex="#603525",
             is_reference=False, undertone_stability=0.4, oxidation_drift={"direction": "ashy", "rate": 0.6}),
    ]
    return {r["shade_id"]: Shade(**r) for r in rows}


def _build_required_formulas() -> List["RequiredFormula"]:
    return [
        RequiredFormula(formula_id="frm_001", name="Lumière Hydra Serum", product_type="leave_on",
                        claims=["clm_fragrance_free", "clm_barrier_friendly", "clm_non_comedogenic"]),
        RequiredFormula(formula_id="frm_002", name="Lumière Silk Veil Cream", product_type="leave_on",
                        claims=["clm_sensitive_skin", "clm_dermatologically_tested", "clm_barrier_friendly"]),
    ]


def _build_required_shade_lines() -> List["RequiredShadeLine"]:
    return [
        RequiredShadeLine(product_line="Studio Fix Fluid", test_shade_ids=["shd_nc15", "shd_nc25"], required_grids=1),
    ]


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2 models)
# ---------------------------------------------------------------------------

class Studio(BaseModel):
    """Global workspace state: budgets, clock, and win metrics."""
    studio_id: str = Field(default="formuladesk-001", description="Fixed identifier.")
    day: int = Field(default=1, ge=1, description="Current working day (1..30).")
    deadline_day: int = Field(default=20, ge=1, description="Day by which the dossier must be complete.")
    total_calls: int = Field(default=0, ge=0, description="Cumulative number of tool calls.")
    call_limit: int = Field(default=250, ge=1, description="Hard cap on tool calls.")
    review_credits: int = Field(default=40, ge=0, description="Remaining review credits.")
    budget: float = Field(default=5000.0, ge=0.0, description="USD budget for lab/test costs.")
    dossier_completeness: float = Field(default=0.0, ge=0.0, le=1.0, description="Fraction of required filings present.")
    reputation: float = Field(default=50.0, ge=0.0, le=100.0, description="Brand trust (0..100).")
    is_active: bool = Field(default=True, description="False after win/loss is declared.")


class Ingredient(BaseModel):
    """INCI reference record the chemist decodes against (CosIng/Dermalytics style)."""
    ingredient_id: str = Field(..., description="Identifier such as 'ing_niacinamide'.")
    inci_name: str = Field(..., description="Canonical INCI name.")
    common_name: str = Field(default="", description="Trade/common alias.")
    category: str = Field(..., description="Cosmetic function class.")
    functions: List[str] = Field(default_factory=list, description="Declared functions.")
    cas_number: str = Field(default="", description="CAS registry number.")
    ec_number: str = Field(default="", description="EC/EINECS number.")
    severity: str = Field(default="safe", description="safe | low_risk | moderate_risk | high_risk.")
    comedogenicity: int = Field(default=0, ge=0, le=5, description="Hidden 0..5 pore-clogging rating.")
    irritancy: int = Field(default=0, ge=0, le=5, description="Hidden 0..5 irritancy rating.")
    is_fragrance_allergen: bool = Field(default=False, description="Hidden Annex III allergen membership.")
    allergen_inci: Optional[str] = Field(default=None, description="Allergen INCI to declare when above threshold.")
    allergen_cas: Optional[str] = Field(default=None, description="CAS of the allergen.")
    annex_status: str = Field(default="none", description="Regulatory Annex: none/II/III/IV/V/VI.")
    max_concentration: Optional[float] = Field(default=None, description="Annex III max concentration (%).")
    barrier_score: float = Field(default=0.0, ge=-5.0, le=5.0, description="Hidden barrier contribution (-5..+5).")
    oxidation_drift_rate: float = Field(default=0.0, ge=0.0, le=1.0, description="Hidden per-day Lab shift magnitude.")
    undertone_bias: str = Field(default="neutral", description="Hidden warm/cool/neutral oxidation direction.")
    is_oxidant_pigment: bool = Field(default=False, description="Hidden iron-oxide pigment flag.")


class FormulaIngredient(BaseModel):
    """One ordered INCI declaration line."""
    ingredient_id: str = Field(..., description="Catalogue ingredient id.")
    percent: float = Field(..., ge=0.0, le=100.0, description="Concentration percentage.")


class Formula(BaseModel):
    """A product under review: ordered INCI declaration plus claims."""
    formula_id: str = Field(..., description="Identifier such as 'frm_001'.")
    name: str = Field(..., description="Product name.")
    brand: str = Field(default="", description="Brand name.")
    product_type: str = Field(default="leave_on", description="leave_on | rinse_off.")
    ingredients: List[FormulaIngredient] = Field(default_factory=list, description="Ordered INCI declaration.")
    claim_ids: List[str] = Field(default_factory=list, description="Claim ids to substantiate.")
    status: str = Field(default="draft", description="Lifecycle: draft/submitted/under_review/reviewed/approved/rejected/filed.")
    version: int = Field(default=1, ge=1, description="Bumped on resubmission; prior reviews become stale.")


class Claim(BaseModel):
    """A marketing claim template (Regulation 655/2013 common criteria)."""
    claim_id: str = Field(..., description="Identifier such as 'clm_fragrance_free'.")
    text: str = Field(..., description="Claim wording.")
    category: str = Field(..., description="Claim class.")
    requires_test_evidence: bool = Field(default=False, description="True when an extra paid patch-test note is required.")


class FormulaSnapshot(BaseModel):
    """Immutable snapshot of a formula captured when a review is requested."""
    formula_id: str = Field(..., description="Formula id.")
    version: int = Field(..., description="Formula version at review time.")
    product_type: str = Field(default="leave_on", description="leave_on | rinse_off.")
    ingredients: List[FormulaIngredient] = Field(default_factory=list, description="Ordered INCI declaration.")
    claim_ids: List[str] = Field(default_factory=list, description="Claim ids in the formula.")
    ingredient_data_version: str = Field(default="cosing-2024.1", description="Reference data version.")


class Verdict(BaseModel):
    """Per-claim chemist verdict."""
    passed: bool = Field(..., description="Whether the claim is substantiated.")
    confidence: float = Field(default=0.9, ge=0.0, le=1.0, description="Confidence 0..1.")
    evidence_type: str = Field(default="expert_assessment", description="Evidence basis.")


class IngredientRow(BaseModel):
    """Per-ingredient matched row in a review (Dermalytics analyze shape)."""
    name: str = Field(..., description="INCI name.")
    found: bool = Field(default=True, description="Whether the ingredient matched.")
    severity: str = Field(default="safe", description="Four-level severity.")
    comedogenicity: int = Field(default=0, ge=0, le=5, description="Comedogenicity 0..5.")
    irritancy: int = Field(default=0, ge=0, le=5, description="Irritancy 0..5.")
    cas_no: str = Field(default="", description="CAS number.")
    ec_no: str = Field(default="", description="EC number.")
    category: str = Field(default="", description="Function class.")
    functions: List[str] = Field(default_factory=list, description="Declared functions.")
    percent: float = Field(default=0.0, ge=0.0, description="Concentration percentage.")


class Review(BaseModel):
    """A chemist evaluation job on a formula snapshot."""
    review_id: str = Field(..., description="Identifier such as 'rev_001'.")
    formula_id: str = Field(..., description="Formula under review.")
    review_type: str = Field(..., description="ingredient_safety/fragrance/barrier/comedogenic/claims_pack/undertone.")
    status: str = Field(default="queued", description="queued | in_progress | completed | failed.")
    requested_day: int = Field(default=1, ge=1, description="Day the review was requested.")
    completed_day: Optional[int] = Field(default=None, description="Day the chemist finished.")
    chemist_id: str = Field(default="chem_lina", description="Signing chemist identity.")
    formula_snapshot: FormulaSnapshot = Field(..., description="Snapshot of the formula at request time.")
    verdicts: Dict[str, Verdict] = Field(default_factory=dict, description="Per-claim verdict map.")
    safety_status: str = Field(default="review", description="safe | review | high_risk.")
    ingredient_rows: List[IngredientRow] = Field(default_factory=list, description="Per-ingredient matched rows.")
    notes: List[str] = Field(default_factory=list, description="ReviewNote ids produced.")
    due_day: Optional[int] = Field(default=None, description="Day an overnight review completes.")
    stale: bool = Field(default=False, description="True when the underlying formula was reformulated.")


class ReviewNote(BaseModel):
    """Timestamped, provenance-backed chemist output for PIF filing."""
    note_id: str = Field(..., description="Identifier such as 'note_001'.")
    review_id: str = Field(..., description="Owning review.")
    chemist_id: str = Field(default="chem_lina", description="Signing chemist.")
    timestamp: str = Field(..., description="ISO-8601 generation time.")
    section: str = Field(..., description="claim | ingredient | formulation | recommendation.")
    body: str = Field(..., description="Chemist's evaluation text.")
    severity: str = Field(default="info", description="info | warning | critical.")
    provenance_hash: str = Field(..., description="sha256 hex over canonical note content.")
    ingredient_data_version: str = Field(default="cosing-2024.1", description="Reference data version used.")
    filed: bool = Field(default=False, description="Set true by file_note.")
    filed_day: Optional[int] = Field(default=None, description="Day filed.")
    dossier_id: Optional[str] = Field(default=None, description="Dossier containing the filed note.")
    claim_id: Optional[str] = Field(default=None, description="Internal: associated claim id for claim notes.")
    verdict_passed: Optional[bool] = Field(default=None, description="Internal: recorded claim verdict.")
    is_evidence: bool = Field(default=False, description="Internal: paid patch-test evidence note.")
    provenance_warning: bool = Field(default=False, description="Internal: flagged provenance issue.")


class LabColor(BaseModel):
    """CIELAB coordinates."""
    L: float = Field(..., description="Lightness (0..100).")
    a: float = Field(..., description="Green-red axis.")
    b: float = Field(..., description="Blue-yellow axis.")


class OxidationDrift(BaseModel):
    """Hidden per-day oxidation drift descriptor."""
    direction: str = Field(default="stable", description="warm | cool | ashy | dark | stable.")
    rate: float = Field(default=0.0, ge=0.0, le=1.0, description="Per-day Lab magnitude.")


class Shade(BaseModel):
    """A foundation shade with colorimetry."""
    shade_id: str = Field(..., description="Identifier such as 'shd_nc15'.")
    product_line: str = Field(default="Studio Fix Fluid", description="Product line.")
    name: str = Field(..., description="MAC-style shade name.")
    depth_class: str = Field(..., description="ITA depth class.")
    undertone: str = Field(..., description="Undertone family.")
    lab: LabColor = Field(..., description="Calibrated CIELAB reference coordinates.")
    hex: str = Field(..., description="Display color hex.")
    is_reference: bool = Field(default=False, description="True for drift-stable calibrated reference shades.")
    undertone_stability: float = Field(default=0.5, ge=0.0, le=1.0, description="Hidden resistance to hue shift.")
    oxidation_drift: OxidationDrift = Field(default_factory=lambda: OxidationDrift(direction="stable", rate=0.0),
                                            description="Hidden drift direction and per-day rate.")


class GridCell(BaseModel):
    """One swatch position in a grid."""
    cell_index: int = Field(..., ge=0, description="0-based cell position.")
    shade_id: str = Field(..., description="Shade in the cell.")
    role: str = Field(..., description="test | reference.")


class SwatchGrid(BaseModel):
    """A photographed comparison of test shades vs reference shades."""
    grid_id: str = Field(..., description="Identifier such as 'grid_001'.")
    name: str = Field(..., description="Grid display name.")
    cells: List[GridCell] = Field(default_factory=list, description="Layout.")
    lighting: str = Field(default="d65_daylight", description="Illuminant.")
    status: str = Field(default="planned", description="planned | photographed | annotated | drift_filed.")
    t0_image_id: Optional[str] = Field(default=None, description="Fresh-application photograph id.")
    t1_image_id: Optional[str] = Field(default=None, description="Oxidized re-photograph id.")
    created_day: int = Field(default=1, ge=1, description="Day the grid was created.")
    captured_t0_day: Optional[int] = Field(default=None, description="Internal: day t0 was captured.")
    captured_t1_day: Optional[int] = Field(default=None, description="Internal: day t1 was captured.")


class ColorValue(BaseModel):
    """RGBA color value."""
    red: int = Field(..., ge=0, le=255, description="Red channel.")
    green: int = Field(..., ge=0, le=255, description="Green channel.")
    blue: int = Field(..., ge=0, le=255, description="Blue channel.")
    alpha: int = Field(default=1, ge=0, le=255, description="Alpha channel.")


class DominantColor(BaseModel):
    """Vision-style dominant color entry."""
    color: ColorValue = Field(..., description="RGBA color.")
    score: float = Field(..., ge=0.0, le=1.0, description="Vision score.")
    pixel_fraction: float = Field(..., ge=0.0, le=1.0, description="Pixel fraction.")


class CellMeasurement(BaseModel):
    """Per-cell measured CIELAB from a swatch photo."""
    cell_index: int = Field(..., ge=0, description="0-based grid cell index.")
    shade_id: str = Field(..., description="Shade measured.")
    lab: LabColor = Field(..., description="Measured CIELAB.")
    hex: str = Field(..., description="Display color hex from the measurement.")


class SwatchImage(BaseModel):
    """Stored photograph with Vision-style dominant colors and asset metadata."""
    image_id: str = Field(..., description="Identifier such as 'img_grid001_t0'.")
    grid_id: str = Field(..., description="Owning grid.")
    kind: str = Field(..., description="t0_fresh | t1_oxidized.")
    public_id: str = Field(..., description="Cloudinary-style storage key.")
    secure_url: str = Field(..., description="Retrievable URL.")
    width: int = Field(default=3024, ge=1, description="Pixel width.")
    height: int = Field(default=3024, ge=1, description="Pixel height.")
    format: str = Field(default="jpg", description="File format.")
    bytes: int = Field(default=0, ge=0, description="File size in bytes.")
    created_at: str = Field(..., description="ISO-8601 capture timestamp.")
    dominant_colors: List[DominantColor] = Field(default_factory=list, description="Vision dominant colors.")
    cell_measurements: List[CellMeasurement] = Field(default_factory=list, description="Per-cell measured CIELAB.")
    status: str = Field(default="stored", description="stored | analyzed | annotated.")


class BoundingBox(BaseModel):
    """Normalized annotation region."""
    x: float = Field(..., ge=0.0, le=1.0, description="Normalized x.")
    y: float = Field(..., ge=0.0, le=1.0, description="Normalized y.")
    w: float = Field(..., ge=0.0, le=1.0, description="Normalized width.")
    h: float = Field(..., ge=0.0, le=1.0, description="Normalized height.")


class SampledColor(BaseModel):
    """Sampled RGB swatch color."""
    red: int = Field(..., ge=0, le=255, description="Red channel.")
    green: int = Field(..., ge=0, le=255, description="Green channel.")
    blue: int = Field(..., ge=0, le=255, description="Blue channel.")


class Annotation(BaseModel):
    """Labeled region on an image."""
    annotation_id: str = Field(..., description="Identifier such as 'ann_001'.")
    image_id: str = Field(..., description="Image annotated.")
    cell_index: int = Field(..., ge=0, description="0-based grid cell index.")
    shade_id: str = Field(..., description="Shade in that cell.")
    label: str = Field(..., description="Annotation text.")
    bounding_box: BoundingBox = Field(..., description="Normalized region.")
    color_sampled: SampledColor = Field(..., description="Sampled swatch color.")
    confidence: float = Field(default=0.9, ge=0.0, le=1.0, description="Confidence 0..1.")


class DriftReport(BaseModel):
    """Undertone-drift metadata for a swatch (CIEDE2000 + hue angle)."""
    drift_report_id: str = Field(..., description="Identifier such as 'drf_001'.")
    grid_id: str = Field(..., description="Owning grid.")
    shade_id: str = Field(..., description="Test shade measured.")
    t0_lab: LabColor = Field(..., description="Measured fresh Lab.")
    t1_lab: LabColor = Field(..., description="Measured oxidized Lab.")
    delta_e: float = Field(..., ge=0.0, description="CIEDE2000 color difference.")
    hue_shift_deg: float = Field(..., description="Hue-angle shift in degrees.")
    delta_l: float = Field(..., description="L* component shift.")
    delta_a: float = Field(..., description="a* component shift.")
    delta_b: float = Field(..., description="b* component shift.")
    drift_direction: str = Field(default="stable", description="warm | cool | ashy | oxidized_dark | stable.")
    drift_grade: str = Field(default="stable", description="stable | minor | noticeable | severe.")
    filed: bool = Field(default=False, description="Set true when filed into the dossier.")
    filed_day: Optional[int] = Field(default=None, description="Day filed.")
    dossier_id: Optional[str] = Field(default=None, description="Dossier containing the report.")


class Dossier(BaseModel):
    """PIF-style evidence file (retained 10 years per Art. 11 of 1223/2009)."""
    dossier_id: str = Field(default="dos_001", description="Identifier.")
    name: str = Field(default="FormulaDesk PIF Dossier", description="PIF display name.")
    filed_note_ids: List[str] = Field(default_factory=list, description="Filed ReviewNote ids.")
    filed_drift_report_ids: List[str] = Field(default_factory=list, description="Filed DriftReport ids.")
    completeness: float = Field(default=0.0, ge=0.0, le=1.0, description="Required filings satisfied.")
    retention_years: int = Field(default=10, ge=1, description="PIF retention period.")
    status: str = Field(default="open", description="open | complete | submitted.")


class RequiredFormula(BaseModel):
    """A mission formula whose claims must be substantiated."""
    formula_id: str = Field(..., description="Formula id.")
    name: str = Field(..., description="Product name.")
    product_type: str = Field(default="leave_on", description="leave_on | rinse_off.")
    claims: List[str] = Field(default_factory=list, description="Claim ids to substantiate.")


class RequiredShadeLine(BaseModel):
    """A mission shade line whose test shades need drift reports."""
    product_line: str = Field(..., description="Product line.")
    test_shade_ids: List[str] = Field(default_factory=list, description="Test shades to verify.")
    required_grids: int = Field(default=1, ge=1, description="Number of grids needed.")


class MainModel(BaseModel):
    """Top-level scenario model holding the complete FormulaDesk state."""
    studio: Studio = Field(default_factory=Studio, description="Global workspace state.")
    ingredients: Dict[str, Ingredient] = Field(default_factory=_build_default_ingredients, description="INCI catalogue.")
    claims: Dict[str, Claim] = Field(default_factory=_build_default_claims, description="Claim templates.")
    formulas: Dict[str, Formula] = Field(default_factory=dict, description="Formulas under development.")
    reviews: Dict[str, Review] = Field(default_factory=dict, description="Chemist review jobs.")
    notes: Dict[str, ReviewNote] = Field(default_factory=dict, description="Review notes.")
    shades: Dict[str, Shade] = Field(default_factory=_build_default_shades, description="Shade library.")
    grids: Dict[str, SwatchGrid] = Field(default_factory=dict, description="Swatch grids.")
    images: Dict[str, SwatchImage] = Field(default_factory=dict, description="Stored swatch photographs.")
    annotations: Dict[str, Annotation] = Field(default_factory=dict, description="Image annotations.")
    drift_reports: Dict[str, DriftReport] = Field(default_factory=dict, description="Undertone drift reports.")
    dossier: Dossier = Field(default_factory=Dossier, description="PIF-style evidence dossier.")
    current_time: str = Field(default="2026-03-01T08:00:00Z", description="ISO-8601 clock; advances only via advance_time.")
    ingredient_data_version: str = Field(default="cosing-2024.1", description="Reference data version.")
    next_review_id: int = Field(default=1, ge=1, description="Counter for review ids.")
    next_note_id: int = Field(default=1, ge=1, description="Counter for note ids.")
    next_grid_id: int = Field(default=1, ge=1, description="Counter for grid ids.")
    next_annotation_id: int = Field(default=1, ge=1, description="Counter for annotation ids.")
    next_drift_id: int = Field(default=1, ge=1, description="Counter for drift report ids.")
    provenance_warnings: int = Field(default=0, ge=0, description="Count of provenance-flagged filings.")
    deadline_missed: bool = Field(default=False, description="True once the clock passes deadline_day.")
    run_ended: bool = Field(default=False, description="True after declare_results.")
    required_formulas: List[RequiredFormula] = Field(default_factory=_build_required_formulas, description="Mission formulas.")
    required_shade_lines: List[RequiredShadeLine] = Field(default_factory=_build_required_shade_lines, description="Mission shade lines.")


DATABASE_SCHEMA = [
    Studio, Ingredient, FormulaIngredient, Formula, Claim, FormulaSnapshot, Verdict,
    IngredientRow, Review, ReviewNote, LabColor, OxidationDrift, Shade, GridCell,
    SwatchGrid, ColorValue, DominantColor, CellMeasurement, SwatchImage, BoundingBox,
    SampledColor, Annotation, DriftReport, Dossier, RequiredFormula, RequiredShadeLine,
    MainModel,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class FormulaDesk:
    """Cosmetic product-development review environment (chemist + shade studio)."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MainModel(**config)

    # ---- internal helpers -------------------------------------------------

    def _touch(self) -> None:
        """Record a tool call.  Deterministic, state-only."""
        self.config.studio.total_calls += 1

    def _advance_clock(self, days: int) -> None:
        """Advance the stored ISO-8601 clock by whole days (deterministic)."""
        try:
            dt = datetime.strptime(self.config.current_time, "%Y-%m-%dT%H:%M:%SZ")
            dt = dt + timedelta(days=days)
            self.config.current_time = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            # Keep the clock unchanged if the stored format is unexpected.
            pass

    def _provenance_hash(self, section: str, body: str, formula_snapshot: dict,
                         ingredient_data_version: str, timestamp: str, chemist_id: str) -> str:
        """Compute sha256 over canonical JSON of note content + provenance fields."""
        payload = {
            "section": section,
            "body": body,
            "formula_snapshot": formula_snapshot,
            "ingredient_data_version": ingredient_data_version,
            "timestamp": timestamp,
            "chemist_id": chemist_id,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _add_provenance_warning(self) -> None:
        """Register a provenance warning and drop reputation by 10."""
        self.config.provenance_warnings += 1
        self.config.studio.reputation = max(0.0, self.config.studio.reputation - 10.0)

    def _visible_ingredient(self, ing: Ingredient) -> dict:
        """Return the visible profile for an ingredient (never hidden fields)."""
        return {
            "ingredient_id": ing.ingredient_id,
            "inci_name": ing.inci_name,
            "common_name": ing.common_name,
            "category": ing.category,
            "functions": list(ing.functions),
            "cas_number": ing.cas_number,
            "ec_number": ing.ec_number,
            "severity": ing.severity,
            "annex_status": ing.annex_status,
        }

    def _find_ingredient(self, key: str) -> Optional[Ingredient]:
        """Find an ingredient by INCI name or id (case-insensitive)."""
        key_l = key.strip().lower()
        for ing in self.config.ingredients.values():
            if ing.inci_name.lower() == key_l or ing.ingredient_id.lower() == key_l:
                return ing
        return None

    def _visible_shade(self, shade: Shade) -> dict:
        """Return the visible profile for a shade (never hidden drift data)."""
        return {
            "shade_id": shade.shade_id,
            "product_line": shade.product_line,
            "name": shade.name,
            "depth_class": shade.depth_class,
            "undertone": shade.undertone,
            "lab": shade.lab.model_dump(),
            "hex": shade.hex,
            "is_reference": shade.is_reference,
        }

    def _safety_status(self, rows: list) -> str:
        """Aggregate formula-level safety status from ingredient severities."""
        sevs = [r.get("severity", "safe") for r in rows]
        if any(s == "high_risk" for s in sevs):
            return "high_risk"
        if any(s == "moderate_risk" for s in sevs):
            return "review"
        return "safe"

    def _confidence(self, evidence_type: str) -> float:
        return {
            "regulatory_listing": 0.98,
            "expert_assessment": 0.90,
            "literature_review": 0.95,
            "clinical_patch_test": 0.85,
            "formulation_expertise": 0.88,
        }.get(evidence_type, 0.90)

    def _make_note(self, review_id: str, section: str, body: str, severity: str,
                   claim_id: Optional[str] = None, verdict_passed: Optional[bool] = None,
                   timestamp: Optional[str] = None) -> ReviewNote:
        """Create a ReviewNote with a provenance hash and store it in state."""
        review = self.config.reviews[review_id]
        note_id = f"note_{self.config.next_note_id:03d}"
        self.config.next_note_id += 1
        ts = timestamp if timestamp is not None else self.config.current_time
        snapshot = review.formula_snapshot.model_dump()
        h = self._provenance_hash(section, body, snapshot, self.config.ingredient_data_version, ts, review.chemist_id)
        note = ReviewNote(
            note_id=note_id, review_id=review_id, chemist_id=review.chemist_id,
            timestamp=ts, section=section, body=body, severity=severity,
            provenance_hash=h, ingredient_data_version=self.config.ingredient_data_version,
            claim_id=claim_id, verdict_passed=verdict_passed,
        )
        self.config.notes[note_id] = note
        review.notes.append(note_id)
        return note

    def _note_response(self, note: ReviewNote) -> dict:
        """Curated note response (the fields shown to the agent)."""
        return {
            "note_id": note.note_id,
            "chemist_id": note.chemist_id,
            "timestamp": note.timestamp,
            "section": note.section,
            "severity": note.severity,
            "body": note.body,
            "provenance_hash": note.provenance_hash,
        }

    def _review_scope(self, review_type: str, claim_ids: List[str]) -> List[str]:
        """Claims evaluated by a review type (only those present in the formula)."""
        mapping = {
            "fragrance": ["clm_fragrance_free"],
            "barrier": ["clm_barrier_friendly"],
            "comedogenic": ["clm_non_comedogenic"],
        }
        if review_type in mapping:
            return [c for c in mapping[review_type] if c in claim_ids]
        if review_type == "claims_pack":
            return [c for c in claim_ids if c in self.config.claims]
        return []

    def _evaluate_claim(self, claim: Claim, snapshot: FormulaSnapshot,
                        formula: Formula, evidence_ok: bool):
        """Evaluate one claim from hidden ingredient attributes; returns (passed, body, severity, evidence_type)."""
        cat = claim.category
        if cat == "fragrance_free":
            threshold = 0.001 if formula.product_type == "leave_on" else 0.01
            product_label = "leave-on" if formula.product_type == "leave_on" else "rinse-off"
            offenders = []
            for item in snapshot.ingredients:
                ing = self.config.ingredients[item.ingredient_id]
                if ing.is_fragrance_allergen and item.percent > threshold:
                    offenders.append((ing, item.percent))
            if offenders:
                parts = []
                for ing, pct in offenders:
                    cas = ing.allergen_cas or "n/a"
                    parts.append(f"{ing.inci_name} (CAS {cas}) at {pct:g}%")
                body = (f"Claim 'Fragrance-free' FAILS: {'; '.join(parts)} — Annex III fragrance allergen(s) "
                        f"(entries 67-92, Regulation (EC) No 1223/2009) present above the {threshold:g}% {product_label} "
                        f"labeling threshold. Declare or remove.")
                return False, body, "critical", "regulatory_listing"
            body = (f"Claim 'Fragrance-free' PASSES: no Annex III fragrance allergens present above the "
                    f"{threshold:g}% {product_label} labeling threshold.")
            return True, body, "info", "regulatory_listing"

        if cat == "barrier_friendly":
            total = sum(self.config.ingredients[item.ingredient_id].barrier_score for item in snapshot.ingredients)
            harsh = [self.config.ingredients[item.ingredient_id] for item in snapshot.ingredients
                     if self.config.ingredients[item.ingredient_id].barrier_score <= -2.0]
            if total >= 3.0 and not harsh:
                body = (f"Claim 'Strengthens the skin barrier' PASSES: cumulative barrier score {total:.1f} "
                        "(≥ +3 required) with no barrier-negative ingredients.")
                return True, body, "info", "expert_assessment"
            body = f"Claim 'Strengthens the skin barrier' FAILS: cumulative barrier score {total:.1f} (need ≥ +3)."
            if harsh:
                body += " Barrier-negative ingredients present: " + ", ".join(i.inci_name for i in harsh) + "."
            return False, body, "critical", "expert_assessment"

        if cat == "non_comedogenic":
            offenders = [self.config.ingredients[item.ingredient_id] for item in snapshot.ingredients
                         if self.config.ingredients[item.ingredient_id].comedogenicity > 1]
            if not offenders:
                body = "Claim 'Non-comedogenic' PASSES: all ingredients have comedogenicity ≤ 1 (INCIDecoder scale)."
                return True, body, "info", "literature_review"
            parts = [f"{i.inci_name} (comedogenicity {i.comedogenicity})" for i in offenders]
            body = ("Claim 'Non-comedogenic' FAILS: " + "; ".join(parts) +
                    " rated above 1 on the INCIDecoder 0-5 comedogenicity scale.")
            return False, body, "critical", "literature_review"

        if cat in ("sensitive_skin", "hypoallergenic", "dermatologically_tested"):
            irritants = [self.config.ingredients[item.ingredient_id] for item in snapshot.ingredients
                         if self.config.ingredients[item.ingredient_id].irritancy > 2]
            allergens = [self.config.ingredients[item.ingredient_id] for item in snapshot.ingredients
                         if self.config.ingredients[item.ingredient_id].is_fragrance_allergen and item.percent > 0]
            if not irritants and not allergens and evidence_ok:
                body = (f"Claim '{claim.text}' PASSES: no irritants (irritancy > 2), no fragrance allergens, "
                        "and paid patch-test evidence produced.")
                return True, body, "info", "clinical_patch_test"
            body = f"Claim '{claim.text}' FAILS:"
            if irritants:
                body += " irritants present: " + ", ".join(f"{i.inci_name} (irritancy {i.irritancy})" for i in irritants) + "."
            if allergens:
                body += " fragrance allergens present: " + ", ".join(i.inci_name for i in allergens) + "."
            if not evidence_ok:
                body += " Required patch-test evidence not produced."
            return False, body, "critical", "clinical_patch_test"

        if cat == "long_wear":
            body = "Claim '24-hour wear' PASSES: film-forming and pigment-load assessment supports long wear."
            return True, body, "info", "formulation_expertise"

        body = f"Claim '{claim.text}' PASSES."
        return True, body, "info", "expert_assessment"

    def _evaluate_review(self, review: Review) -> None:
        """Populate verdicts, ingredient rows, safety status, and notes for a completed review."""
        formula = self.config.formulas[review.formula_id]
        snapshot = review.formula_snapshot
        scope = self._review_scope(review.review_type, snapshot.claim_ids)

        rows = []
        for item in snapshot.ingredients:
            ing = self.config.ingredients[item.ingredient_id]
            rows.append(IngredientRow(
                name=ing.inci_name, found=True, severity=ing.severity,
                comedogenicity=ing.comedogenicity, irritancy=ing.irritancy,
                cas_no=ing.cas_number, ec_no=ing.ec_number,
                category=ing.category, functions=list(ing.functions), percent=item.percent,
            ))
        review.ingredient_rows = rows
        review.safety_status = self._safety_status([r.model_dump() for r in rows])

        # Paid patch-test evidence for sensitive-skin style claims.
        evidence_ok = False
        requires_evidence = any(
            c in self.config.claims and self.config.claims[c].requires_test_evidence for c in scope
        )
        if requires_evidence:
            if self.config.studio.budget >= 250.0:
                self.config.studio.budget -= 250.0
                body = ("PATCH TEST EVIDENCE: 24-hour occlusive HRIPT-style patch test completed on 55 panelists. "
                        "No clinically significant irritation observed under dermatologist supervision (COLIPA method). "
                        "Evidence supports sensitive-skin and dermatological-claim substantiation.")
                note = self._make_note(review.review_id, "ingredient", body, "info")
                note.is_evidence = True
                evidence_ok = True
            else:
                self._make_note(review.review_id, "ingredient",
                                "Insufficient budget for required patch-test evidence — claim cannot be substantiated.",
                                "critical")
                self.config.studio.reputation = max(0.0, self.config.studio.reputation - 5.0)

        # Per-claim verdicts and notes.
        verdicts = {}
        for claim_id in scope:
            claim = self.config.claims[claim_id]
            passed, body, severity, ev_type = self._evaluate_claim(claim, snapshot, formula, evidence_ok)
            verdicts[claim_id] = Verdict(passed=passed, confidence=self._confidence(ev_type), evidence_type=ev_type)
            self._make_note(review.review_id, "claim", body, severity, claim_id=claim_id, verdict_passed=passed)
        review.verdicts = verdicts

        # Formulation summary note.
        sev = ("critical" if review.safety_status == "high_risk"
               else ("warning" if review.safety_status == "review" else "info"))
        body = (f"Formula {formula.name} ({formula.formula_id}) v{snapshot.version} evaluated: aggregate safety "
                f"status {review.safety_status}. {len(snapshot.ingredients)} ingredients, {len(scope)} claims "
                f"assessed against {self.config.ingredient_data_version}.")
        self._make_note(review.review_id, "formulation", body, sev)

    def _complete_review(self, review: Review, completed_day: int) -> None:
        """Complete a review on the given day and update the formula lifecycle."""
        review.status = "completed"
        review.completed_day = completed_day
        self._evaluate_review(review)
        formula = self.config.formulas[review.formula_id]
        scope = self._review_scope(review.review_type, formula.claim_ids)
        if set(scope) == set(formula.claim_ids):
            all_passed = all(review.verdicts[c].passed for c in scope)
            formula.status = "approved" if all_passed else "rejected"
        else:
            formula.status = "reviewed"

    def _complete_pending_reviews(self, new_day: int) -> List[str]:
        """Complete queued/in-progress reviews whose due day has arrived."""
        completed = []
        for review in self.config.reviews.values():
            if review.status in ("queued", "in_progress") and review.due_day is not None and review.due_day <= new_day:
                self._complete_review(review, new_day)
                completed.append(review.review_id)
        return completed

    def _is_claim_filed(self, formula_id: str, claim_id: str) -> bool:
        """Whether any filed claim note exists for a formula + claim."""
        for note in self.config.notes.values():
            if note.filed and note.section == "claim" and note.claim_id == claim_id:
                review = self.config.reviews.get(note.review_id)
                if review is not None and review.formula_id == formula_id:
                    return True
        return False

    def _is_claim_filed_passed(self, formula_id: str, claim_id: str) -> bool:
        """Whether any filed claim note exists with an approved verdict."""
        for note in self.config.notes.values():
            if note.filed and note.section == "claim" and note.claim_id == claim_id and note.verdict_passed is True:
                review = self.config.reviews.get(note.review_id)
                if review is not None and review.formula_id == formula_id:
                    return True
        return False

    def _recompute_completeness(self) -> None:
        """Recompute dossier completeness from required claim notes and drift reports."""
        required_claims = [(rf.formula_id, cid) for rf in self.config.required_formulas for cid in rf.claims]
        required_drifts = [sid for rl in self.config.required_shade_lines for sid in rl.test_shade_ids]
        filed_claims = sum(1 for f_id, cid in required_claims if self._is_claim_filed(f_id, cid))
        filed_drifts = sum(1 for sid in required_drifts
                           if any(r.shade_id == sid and r.filed for r in self.config.drift_reports.values()))
        total = len(required_claims) + len(required_drifts)
        completeness = round((filed_claims + filed_drifts) / total, 4) if total else 0.0
        self.config.studio.dossier_completeness = completeness
        self.config.dossier.completeness = completeness

    # ---- color science helpers (deterministic) ----------------------------

    def _hue_angle(self, lab: dict) -> float:
        """Hue angle of the a*/b* plane in degrees [0, 360)."""
        a = lab.get("a", 0.0)
        b = lab.get("b", 0.0)
        if a == 0 and b == 0:
            return 0.0
        return math.degrees(math.atan2(b, a)) % 360.0

    def _normalize_deg(self, d: float) -> float:
        while d > 180.0:
            d -= 360.0
        while d < -180.0:
            d += 360.0
        return round(d, 2)

    def _ciede2000(self, lab1: dict, lab2: dict) -> float:
        """CIEDE2000 color difference."""
        L1, a1, b1 = lab1["L"], lab1["a"], lab1["b"]
        L2, a2, b2 = lab2["L"], lab2["a"], lab2["b"]
        C1 = math.sqrt(a1 * a1 + b1 * b1)
        C2 = math.sqrt(a2 * a2 + b2 * b2)
        Cbar = (C1 + C2) / 2.0
        G = 0.5 * (1.0 - math.sqrt(Cbar ** 7 / (Cbar ** 7 + 25.0 ** 7)))
        a1p = (1.0 + G) * a1
        a2p = (1.0 + G) * a2
        C1p = math.sqrt(a1p * a1p + b1 * b1)
        C2p = math.sqrt(a2p * a2p + b2 * b2)
        h1p = self._hue_angle({"a": a1p, "b": b1})
        h2p = self._hue_angle({"a": a2p, "b": b2})
        dLp = L2 - L1
        dCp = C2p - C1p
        dhp = 0.0
        if C1p * C2p != 0.0:
            dhp = h2p - h1p
            if dhp > 180.0:
                dhp -= 360.0
            elif dhp < -180.0:
                dhp += 360.0
        dHp = 2.0 * math.sqrt(C1p * C2p) * math.sin(math.radians(dhp) / 2.0)
        Lbarp = (L1 + L2) / 2.0
        Cbarp = (C1p + C2p) / 2.0
        if C1p * C2p == 0.0:
            hbarp = h1p + h2p
        elif abs(h1p - h2p) > 180.0:
            hbarp = (h1p + h2p + 360.0) / 2.0 if h1p + h2p < 360.0 else (h1p + h2p - 360.0) / 2.0
        else:
            hbarp = (h1p + h2p) / 2.0
        T = (1.0 - 0.17 * math.cos(math.radians(hbarp - 30.0))
             + 0.24 * math.cos(math.radians(2.0 * hbarp))
             + 0.32 * math.cos(math.radians(3.0 * hbarp + 6.0))
             - 0.20 * math.cos(math.radians(4.0 * hbarp - 63.0)))
        dtheta = 30.0 * math.exp(-((hbarp - 275.0) / 25.0) ** 2)
        RC = 2.0 * math.sqrt(Cbarp ** 7 / (Cbarp ** 7 + 25.0 ** 7))
        SL = 1.0 + (0.015 * (Lbarp - 50.0) ** 2) / math.sqrt(20.0 + (Lbarp - 50.0) ** 2)
        SC = 1.0 + 0.045 * Cbarp
        SH = 1.0 + 0.015 * Cbarp * T
        RT = -math.sin(math.radians(2.0 * dtheta)) * RC
        return math.sqrt((dLp / SL) ** 2 + (dCp / SC) ** 2 + (dHp / SH) ** 2
                         + RT * (dCp / SC) * (dHp / SH))

    def _lab_to_rgb(self, lab: dict) -> list:
        """Convert CIELAB (D65) to sRGB [r, g, b]."""
        L, a, b = lab["L"], lab["a"], lab["b"]
        fy = (L + 16.0) / 116.0
        fx = fy + a / 500.0
        fz = fy - b / 200.0
        eps = 216.0 / 24389.0
        kappa = 24389.0 / 27.0

        def finv(t):
            t3 = t * t * t
            if t3 > eps:
                return t3
            return (116.0 * t - 16.0) / kappa

        X = finv(fx) * 95.047
        Y = finv(fy) * 100.0
        Z = finv(fz) * 108.883
        r_lin = (3.2404542 * X - 1.5371385 * Y - 0.4985314 * Z) / 100.0
        g_lin = (-0.9692660 * X + 1.8760108 * Y + 0.0415560 * Z) / 100.0
        b_lin = (0.0556434 * X - 0.2040259 * Y + 1.0572252 * Z) / 100.0

        def gamma(c):
            c = max(0.0, min(1.0, c))
            if c <= 0.0031308:
                return 12.92 * c
            return 1.055 * (c ** (1.0 / 2.4)) - 0.055

        return [
            max(0, min(255, int(round(gamma(r_lin) * 255.0)))),
            max(0, min(255, int(round(gamma(g_lin) * 255.0)))),
            max(0, min(255, int(round(gamma(b_lin) * 255.0)))),
        ]

    @staticmethod
    def _rgb_to_hex(rgb: list) -> str:
        return "#{:02X}{:02X}{:02X}".format(rgb[0], rgb[1], rgb[2])

    def _daily_drift(self, direction: str, rate: float) -> dict:
        """Hidden per-day Lab shift for a drift direction."""
        if direction == "warm":
            return {"L": -1.5 * rate, "a": 4.0 * rate, "b": 6.0 * rate}
        if direction == "cool":
            return {"L": -1.2 * rate, "a": 3.0 * rate, "b": -3.5 * rate}
        if direction == "ashy":
            return {"L": 1.0 * rate, "a": -0.5 * rate, "b": -4.0 * rate}
        if direction == "dark":
            return {"L": -3.0 * rate, "a": 0.0, "b": 0.0}
        return {"L": 0.0, "a": 0.0, "b": 0.0}

    def _drifted_lab(self, shade: Shade, elapsed_days: int) -> dict:
        """True Lab of a shade after elapsed whole days of oxidation."""
        if elapsed_days <= 0 or shade.is_reference:
            return {"L": shade.lab.L, "a": shade.lab.a, "b": shade.lab.b}
        d = shade.oxidation_drift
        if d.direction == "stable" or d.rate <= 0.0:
            return {"L": shade.lab.L, "a": shade.lab.a, "b": shade.lab.b}
        daily = self._daily_drift(d.direction, d.rate)
        return {
            "L": round(shade.lab.L + daily["L"] * elapsed_days, 3),
            "a": round(shade.lab.a + daily["a"] * elapsed_days, 3),
            "b": round(shade.lab.b + daily["b"] * elapsed_days, 3),
        }

    def _lighting_bias(self, lighting: str) -> dict:
        return {
            "d65_daylight": {"L": 0.0, "a": 0.0, "b": 0.0},
            "d50_indoors": {"L": 0.3, "a": -0.6, "b": 1.2},
            "warm_5600k": {"L": -0.5, "a": 0.8, "b": 1.6},
            "cool_4000k": {"L": 0.8, "a": -0.7, "b": -0.6},
        }.get(lighting, {"L": 0.0, "a": 0.0, "b": 0.0})

    def _image_response(self, image: SwatchImage) -> dict:
        """Full stored-image response (Vision-style dominant colors + annotations)."""
        colors = [{
            "color": {"red": c.color.red, "green": c.color.green, "blue": c.color.blue, "alpha": c.color.alpha},
            "score": c.score,
            "pixelFraction": c.pixel_fraction,
        } for c in image.dominant_colors]
        annotations = [a.model_dump() for a in self.config.annotations.values() if a.image_id == image.image_id]
        annotations.sort(key=lambda d: d["annotation_id"])
        return {
            "image_id": image.image_id,
            "grid_id": image.grid_id,
            "kind": image.kind,
            "public_id": image.public_id,
            "secure_url": image.secure_url,
            "width": image.width,
            "height": image.height,
            "format": image.format,
            "bytes": image.bytes,
            "created_at": image.created_at,
            "status": image.status,
            "dominantColors": {"colors": colors},
            "cell_measurements": [m.model_dump() for m in image.cell_measurements],
            "annotations": annotations,
        }

    # ---- agent tools -------------------------------------------------------

    @tool
    def read_brief(self) -> dict:
        """Return the mission: formulas to substantiate and shade lines to verify.

        Returns:
            Mission summary with deadline, credits, budget, required formulas and shade lines.
        """
        self._touch()
        return {
            "mission": "Substantiate all claims for the listed formulas and verify shade drift for the listed lines before day 20.",
            "deadline_day": self.config.studio.deadline_day,
            "review_credits": self.config.studio.review_credits,
            "budget": self.config.studio.budget,
            "formulas": [rf.model_dump() for rf in self.config.required_formulas],
            "shade_lines": [rl.model_dump() for rl in self.config.required_shade_lines],
        }

    @tool
    def get_studio_status(self) -> dict:
        """Return a snapshot of day, deadlines, credits, budget and per-formula/grid status.

        Returns:
            Dictionary with studio metrics and per-formula / per-grid statuses.
        """
        self._touch()
        s = self.config.studio
        return {
            "studio_id": s.studio_id,
            "day": s.day,
            "deadline_day": s.deadline_day,
            "total_calls": s.total_calls,
            "call_limit": s.call_limit,
            "review_credits": s.review_credits,
            "budget": s.budget,
            "reputation": s.reputation,
            "dossier_completeness": s.dossier_completeness,
            "is_active": s.is_active,
            "formulas": [{"formula_id": fid, "status": f.status} for fid, f in sorted(self.config.formulas.items())],
            "grids": [{"grid_id": gid, "status": g.status} for gid, g in sorted(self.config.grids.items())],
        }

    @tool
    def list_ingredients(self) -> dict:
        """List the reference ingredient catalogue with visible fields only.

        Returns:
            Dictionary with a list of visible ingredient profiles.
        """
        self._touch()
        return {"ingredients": [self._visible_ingredient(self.config.ingredients[iid])
                                for iid in sorted(self.config.ingredients)]}

    @tool
    def get_ingredient(self, inci_name: str) -> dict:
        """Look up a single ingredient's visible profile by INCI name.

        Args:
            inci_name: INCI name to look up.

        Returns:
            Visible ingredient profile, or an error for unknown names.
        """
        self._touch()
        ing = self._find_ingredient(inci_name)
        if ing is None:
            return {"error": "Ingredient not found."}
        return self._visible_ingredient(ing)

    @tool
    def submit_formula(self, formula_id: str, name: str, brand: str, product_type: str,
                       ingredients: list, claim_ids: list) -> dict:
        """Register or replace a formula.

        Args:
            formula_id: Identifier for the formula.
            name: Product name.
            brand: Brand name.
            product_type: leave_on or rinse_off.
            ingredients: Ordered list of {ingredient_id, percent}.
            claim_ids: Claim ids to substantiate.

        Returns:
            Formula summary, or an error leaving state unchanged.
        """
        self._touch()
        if product_type not in ("leave_on", "rinse_off"):
            return {"error": "Invalid product type."}
        if not isinstance(ingredients, list) or not ingredients:
            return {"error": "Formula must contain at least one ingredient."}
        total = 0.0
        for item in ingredients:
            if not isinstance(item, dict) or "ingredient_id" not in item:
                return {"error": "Invalid ingredient entry."}
            iid = item["ingredient_id"]
            if iid not in self.config.ingredients:
                return {"error": f"Ingredient not in catalogue: {iid}."}
            try:
                pct = float(item.get("percent", 0.0))
            except (TypeError, ValueError):
                return {"error": "Invalid percentage."}
            if pct < 0.0:
                return {"error": "Percentages exceed 100."}
            total += pct
        if total > 100.0:
            return {"error": "Percentages exceed 100."}
        for cid in claim_ids:
            if cid not in self.config.claims:
                return {"error": f"Claim not found: {cid}."}

        if formula_id in self.config.formulas:
            old = self.config.formulas[formula_id]
            if old.status == "under_review":
                return {"error": "Formula already under review."}
            # Invalidate prior reviews; filed notes from them become provenance warnings.
            for review in self.config.reviews.values():
                if review.formula_id == formula_id:
                    review.stale = True
                    for nid in review.notes:
                        note = self.config.notes.get(nid)
                        if note is not None and note.filed and not note.provenance_warning:
                            note.provenance_warning = True
                            self._add_provenance_warning()
            old.version += 1
            old.name = name
            old.brand = brand
            old.product_type = product_type
            old.ingredients = [FormulaIngredient(**item) for item in ingredients]
            old.claim_ids = list(claim_ids)
            old.status = "submitted"
            formula = old
        else:
            formula = Formula(
                formula_id=formula_id, name=name, brand=brand, product_type=product_type,
                ingredients=[FormulaIngredient(**item) for item in ingredients],
                claim_ids=list(claim_ids), status="submitted", version=1,
            )
            self.config.formulas[formula_id] = formula

        return {
            "formula_id": formula.formula_id,
            "name": formula.name,
            "status": formula.status,
            "version": formula.version,
            "ingredient_count": len(formula.ingredients),
            "claims": list(formula.claim_ids),
        }

    @tool
    def analyze_formula(self, formula_id: str) -> dict:
        """Decode a formula's INCI list like a Dermalytics/INCIDecoder analysis.

        Args:
            formula_id: Formula to analyze.

        Returns:
            Aggregate safety status, per-ingredient rows, and credits remaining.
        """
        self._touch()
        if formula_id not in self.config.formulas:
            return {"error": "Formula not found."}
        formula = self.config.formulas[formula_id]
        rows = []
        for item in formula.ingredients:
            ing = self.config.ingredients[item.ingredient_id]
            rows.append({
                "name": ing.inci_name,
                "found": True,
                "severity": ing.severity,
                "comedogenicity": ing.comedogenicity,
                "irritancy": ing.irritancy,
                "cas_no": ing.cas_number,
                "ec_no": ing.ec_number,
                "category": ing.category,
                "functions": list(ing.functions),
                "percent": item.percent,
            })
        return {
            "safety_status": self._safety_status(rows),
            "ingredients": rows,
            "credits_remaining": self.config.studio.review_credits,
        }

    @tool
    def request_review(self, formula_id: str, review_type: str) -> dict:
        """Dispatch a chemist review of a submitted formula.

        Args:
            formula_id: Submitted formula to review.
            review_type: One of ingredient_safety, fragrance, barrier, comedogenic, claims_pack, undertone.

        Returns:
            Review summary with status and remaining credits.
        """
        self._touch()
        if formula_id not in self.config.formulas:
            return {"error": "Formula not found."}
        formula = self.config.formulas[formula_id]
        if formula.status != "submitted":
            return {"error": "Formula not in submitted state."}
        for review in self.config.reviews.values():
            if review.formula_id == formula_id and review.status in ("queued", "in_progress"):
                return {"error": "Formula already under review."}
        if review_type not in ("ingredient_safety", "fragrance", "barrier", "comedogenic", "claims_pack", "undertone"):
            return {"error": "Invalid review type."}
        has_evidence = any(c in self.config.claims and self.config.claims[c].requires_test_evidence
                           for c in formula.claim_ids)
        cost = 3 if has_evidence else 1
        if self.config.studio.review_credits < cost:
            return {"error": "Insufficient review credits."}
        self.config.studio.review_credits -= cost

        review_id = f"rev_{self.config.next_review_id:03d}"
        self.config.next_review_id += 1
        snapshot = FormulaSnapshot(
            formula_id=formula.formula_id,
            version=formula.version,
            product_type=formula.product_type,
            ingredients=[FormulaIngredient(**item.model_dump()) for item in formula.ingredients],
            claim_ids=list(formula.claim_ids),
            ingredient_data_version=self.config.ingredient_data_version,
        )
        overnight = (review_type == "claims_pack")
        review = Review(
            review_id=review_id, formula_id=formula_id, review_type=review_type,
            status="queued" if overnight else "in_progress",
            requested_day=self.config.studio.day,
            formula_snapshot=snapshot,
        )
        self.config.reviews[review_id] = review
        formula.status = "under_review"
        if overnight:
            review.due_day = self.config.studio.day + 1
        else:
            self._complete_review(review, self.config.studio.day)

        return {
            "review_id": review_id,
            "formula_id": formula_id,
            "review_type": review_type,
            "status": review.status,
            "credits_remaining": self.config.studio.review_credits,
        }

    @tool
    def get_review(self, review_id: str) -> dict:
        """Fetch a completed review with verdicts, rows, and ReviewNotes.

        Args:
            review_id: Review to fetch.

        Returns:
            Completed review payload, or an error.
        """
        self._touch()
        if review_id not in self.config.reviews:
            return {"error": "Review not found."}
        review = self.config.reviews[review_id]
        if review.status in ("queued", "in_progress"):
            return {"error": "Review still in progress."}
        return {
            "review_id": review.review_id,
            "formula_id": review.formula_id,
            "review_type": review.review_type,
            "status": review.status,
            "completed_day": review.completed_day,
            "chemist_id": review.chemist_id,
            "safety_status": review.safety_status,
            "ingredient_rows": [r.model_dump() for r in review.ingredient_rows],
            "verdicts": {cid: v.model_dump() for cid, v in review.verdicts.items()},
            "notes": [self._note_response(self.config.notes[nid]) for nid in review.notes],
        }

    @tool
    def file_note(self, note_id: str) -> dict:
        """File a ReviewNote or DriftReport into the PIF dossier.

        Args:
            note_id: ReviewNote note_id or DriftReport drift_report_id.

        Returns:
            Filing record with provenance hash and updated dossier completeness.
        """
        self._touch()
        if self.config.deadline_missed or self.config.studio.day > self.config.studio.deadline_day:
            return {"error": "Deadline passed — dossier frozen."}

        # Drift reports do not carry a provenance hash.
        if note_id in self.config.drift_reports:
            rep = self.config.drift_reports[note_id]
            if rep.filed:
                return {"error": "Note already filed."}
            rep.filed = True
            rep.filed_day = self.config.studio.day
            rep.dossier_id = self.config.dossier.dossier_id
            if rep.drift_report_id not in self.config.dossier.filed_drift_report_ids:
                self.config.dossier.filed_drift_report_ids.append(rep.drift_report_id)
            self._recompute_completeness()
            return {
                "note_id": rep.drift_report_id,
                "dossier_id": rep.dossier_id,
                "filed_day": rep.filed_day,
                "provenance_hash": None,
                "provenance_warning": False,
                "dossier_completeness": self.config.studio.dossier_completeness,
            }

        if note_id not in self.config.notes:
            return {"error": "Note not found."}
        note = self.config.notes[note_id]
        review = self.config.reviews[note.review_id]
        if review.status != "completed":
            return {"error": "Review not complete."}
        if note.filed:
            return {"error": "Note already filed."}

        # Recompute the provenance hash; a mismatch refuses filing.
        snapshot = review.formula_snapshot.model_dump()
        h = self._provenance_hash(note.section, note.body, snapshot, note.ingredient_data_version,
                                  note.timestamp, note.chemist_id)
        if h != note.provenance_hash:
            return {"error": "Provenance verification failed."}

        # Formula reformulation invalidates evidence.
        formula = self.config.formulas.get(review.formula_id)
        if formula is None or formula.version != snapshot["version"]:
            return {"error": "Formula changed since review — re-review required."}

        warning = False
        if note.ingredient_data_version != self.config.ingredient_data_version:
            warning = True
            self._add_provenance_warning()
        if note.verdict_passed is not None and not note.verdict_passed:
            warning = True
            self._add_provenance_warning()

        note.filed = True
        note.filed_day = self.config.studio.day
        note.dossier_id = self.config.dossier.dossier_id
        if note.note_id not in self.config.dossier.filed_note_ids:
            self.config.dossier.filed_note_ids.append(note.note_id)
        self._recompute_completeness()
        return {
            "note_id": note.note_id,
            "dossier_id": note.dossier_id,
            "filed_day": note.filed_day,
            "provenance_hash": note.provenance_hash,
            "provenance_warning": warning,
            "dossier_completeness": self.config.studio.dossier_completeness,
        }

    @tool
    def list_shades(self) -> dict:
        """List the shade library with visible fields only.

        Returns:
            Dictionary with a list of visible shade profiles.
        """
        self._touch()
        return {"shades": [self._visible_shade(self.config.shades[sid]) for sid in sorted(self.config.shades)]}

    @tool
    def get_shade(self, shade_id: str) -> dict:
        """Fetch one shade's visible profile.

        Args:
            shade_id: Shade to fetch.

        Returns:
            Visible shade profile, or an error.
        """
        self._touch()
        if shade_id not in self.config.shades:
            return {"error": "Shade not found."}
        return self._visible_shade(self.config.shades[shade_id])

    @tool
    def create_swatch_grid(self, name: str = "", cells: list = None, lighting: str = "d65_daylight") -> dict:
        """Build a SwatchGrid from cells and lighting.

        Args:
            name: Optional grid display name.
            cells: List of {shade_id, role} with role test or reference.
            lighting: d65_daylight, d50_indoors, warm_5600k, or cool_4000k.

        Returns:
            Created grid summary, or an error leaving no grid created.
        """
        self._touch()
        if lighting not in ("d65_daylight", "d50_indoors", "warm_5600k", "cool_4000k"):
            return {"error": "Invalid lighting."}
        if not isinstance(cells, list) or not cells:
            return {"error": "Grid must contain at least one reference and one test shade."}
        for cell in cells:
            if not isinstance(cell, dict) or "shade_id" not in cell or "role" not in cell:
                return {"error": "Invalid cell entry."}
            sid = cell["shade_id"]
            if sid not in self.config.shades:
                return {"error": f"Shade not found: {sid}."}
            if cell["role"] not in ("test", "reference"):
                return {"error": "Invalid cell role."}
        if not any(c["role"] == "reference" for c in cells) or not any(c["role"] == "test" for c in cells):
            return {"error": "Grid must contain at least one reference and one test shade."}

        # Spectrophotometer calibration / lighting check draws from budget.
        self.config.studio.budget = max(0.0, self.config.studio.budget - 50.0)

        grid_id = f"grid_{self.config.next_grid_id:03d}"
        self.config.next_grid_id += 1
        grid_cells = [GridCell(cell_index=i, shade_id=c["shade_id"], role=c["role"]) for i, c in enumerate(cells)]
        grid_name = name if name else f"{grid_id}_swatches"
        grid = SwatchGrid(grid_id=grid_id, name=grid_name, cells=grid_cells, lighting=lighting,
                          status="planned", created_day=self.config.studio.day)
        self.config.grids[grid_id] = grid
        return {
            "grid_id": grid.grid_id,
            "name": grid.name,
            "cells": [c.model_dump() for c in grid.cells],
            "lighting": grid.lighting,
            "status": grid.status,
        }

    @tool
    def photograph_grid(self, grid_id: str, kind: str = "t0_fresh") -> dict:
        """Capture the grid as a SwatchImage (t0 fresh or t1 oxidized).

        Args:
            grid_id: Grid to photograph.
            kind: t0_fresh or t1_oxidized.

        Returns:
            Cloudinary-style image payload with dominant colors and cell measurements.
        """
        self._touch()
        if grid_id not in self.config.grids:
            return {"error": "Grid not found."}
        if kind not in ("t0_fresh", "t1_oxidized"):
            return {"error": "Invalid capture kind."}
        if self.config.studio.review_credits < 1:
            return {"error": "Insufficient review credits."}
        grid = self.config.grids[grid_id]
        tag = "t0" if kind == "t0_fresh" else "t1"
        if kind == "t0_fresh" and grid.t0_image_id:
            return {"error": "Grid already photographed at this stage."}
        if kind == "t1_oxidized" and grid.t1_image_id:
            return {"error": "Grid already photographed at this stage."}

        self.config.studio.review_credits -= 1
        image_id = f"img_{grid_id}_{tag}"
        public_id = f"swatches/{grid_id}_{tag}"
        rng = random.Random(image_id)
        measurements = []
        for cell in grid.cells:
            shade = self.config.shades[cell.shade_id]
            if kind == "t0_fresh":
                true_lab = {"L": shade.lab.L, "a": shade.lab.a, "b": shade.lab.b}
            else:
                elapsed = (self.config.studio.day - grid.captured_t0_day) if grid.captured_t0_day is not None else 0
                true_lab = self._drifted_lab(shade, elapsed)
            bias = self._lighting_bias(grid.lighting)
            noise = {
                "L": round(rng.uniform(-0.8, 0.8), 2),
                "a": round(rng.uniform(-0.8, 0.8), 2),
                "b": round(rng.uniform(-0.8, 0.8), 2),
            }
            measured = {
                "L": round(true_lab["L"] + bias["L"] + noise["L"], 2),
                "a": round(true_lab["a"] + bias["a"] + noise["a"], 2),
                "b": round(true_lab["b"] + bias["b"] + noise["b"], 2),
            }
            rgb = self._lab_to_rgb(measured)
            measurements.append(CellMeasurement(
                cell_index=cell.cell_index, shade_id=cell.shade_id,
                lab=LabColor(**measured), hex=self._rgb_to_hex(rgb),
            ))

        colors = []
        for i, m in enumerate(measurements):
            rgb = self._lab_to_rgb({"L": m.lab.L, "a": m.lab.a, "b": m.lab.b})
            colors.append(DominantColor(
                color=ColorValue(red=rgb[0], green=rgb[1], blue=rgb[2], alpha=1),
                score=max(0.05, round(0.98 - i * 0.06, 4)),
                pixel_fraction=max(0.01, round(0.05 - i * 0.007, 4)),
            ))

        byte_size = 400000 + len(grid_id) * 500 + len(measurements) * 28000
        image = SwatchImage(
            image_id=image_id, grid_id=grid_id, kind=kind,
            public_id=public_id,
            secure_url=f"https://res.cloudinary.com/formuladesk/image/upload/v1700000000/{public_id}.jpg",
            width=3024, height=3024, format="jpg", bytes=byte_size,
            created_at=self.config.current_time,
            dominant_colors=colors, cell_measurements=measurements,
            status="photographed",
        )
        self.config.images[image_id] = image
        if kind == "t0_fresh":
            grid.t0_image_id = image_id
            grid.captured_t0_day = self.config.studio.day
        else:
            grid.t1_image_id = image_id
            grid.captured_t1_day = self.config.studio.day
        grid.status = "photographed"
        return self._image_response(image)

    @tool
    def analyze_image_colors(self, image_id: str) -> dict:
        """Re-run Vision-style dominant-color extraction on a stored image.

        Args:
            image_id: Image to analyze.

        Returns:
            Dominant colors and per-cell Lab measurements.
        """
        self._touch()
        if image_id not in self.config.images:
            return {"error": "Image not found."}
        if self.config.studio.review_credits < 1:
            return {"error": "Insufficient review credits."}
        self.config.studio.review_credits -= 1
        image = self.config.images[image_id]
        colors = []
        for i, m in enumerate(image.cell_measurements):
            rgb = self._lab_to_rgb({"L": m.lab.L, "a": m.lab.a, "b": m.lab.b})
            colors.append(DominantColor(
                color=ColorValue(red=rgb[0], green=rgb[1], blue=rgb[2], alpha=1),
                score=max(0.05, round(0.98 - i * 0.06, 4)),
                pixel_fraction=max(0.01, round(0.05 - i * 0.007, 4)),
            ))
        image.dominant_colors = colors
        image.status = "analyzed"
        return self._image_response(image)

    @tool
    def annotate_image(self, image_id: str, cell_index: int, label: str,
                       bounding_box: dict = None, color_sampled: dict = None) -> dict:
        """Add an annotation to an image cell.

        Args:
            image_id: Image to annotate.
            cell_index: 0-based grid cell index.
            label: Annotation text.
            bounding_box: Normalized {x, y, w, h} region.
            color_sampled: Sampled {red, green, blue} color.

        Returns:
            Stored annotation summary.
        """
        self._touch()
        if image_id not in self.config.images:
            return {"error": "Image not found."}
        image = self.config.images[image_id]
        if cell_index < 0 or cell_index >= len(image.cell_measurements):
            return {"error": "Cell index out of range."}
        measurement = image.cell_measurements[cell_index]
        shade_id = measurement.shade_id

        if bounding_box is None:
            bounding_box = {"x": round(0.05 + cell_index * 0.1, 2), "y": 0.1, "w": 0.2, "h": 0.2}
        if color_sampled is None:
            rgb = self._lab_to_rgb({"L": measurement.lab.L, "a": measurement.lab.a, "b": measurement.lab.b})
            color_sampled = {"red": rgb[0], "green": rgb[1], "blue": rgb[2]}

        annotation_id = f"ann_{self.config.next_annotation_id:03d}"
        self.config.next_annotation_id += 1
        ann = Annotation(
            annotation_id=annotation_id, image_id=image_id, cell_index=cell_index,
            shade_id=shade_id, label=label,
            bounding_box=BoundingBox(**bounding_box), color_sampled=SampledColor(**color_sampled),
            confidence=0.97,
        )
        self.config.annotations[annotation_id] = ann
        image.status = "annotated"

        # Attach an undertone-drift label when drift data exists for this cell.
        for rep in self.config.drift_reports.values():
            if rep.grid_id == image.grid_id and rep.shade_id == shade_id:
                drift_id = f"ann_{self.config.next_annotation_id:03d}"
                self.config.next_annotation_id += 1
                drift_ann = Annotation(
                    annotation_id=drift_id, image_id=image_id, cell_index=cell_index,
                    shade_id=shade_id, label=f"undertone_drift_{rep.drift_direction}",
                    bounding_box=BoundingBox(**bounding_box), color_sampled=SampledColor(**color_sampled),
                    confidence=0.9,
                )
                self.config.annotations[drift_id] = drift_ann
                break

        return {
            "annotation_id": ann.annotation_id,
            "image_id": ann.image_id,
            "cell_index": ann.cell_index,
            "shade_id": ann.shade_id,
            "label": ann.label,
            "confidence": ann.confidence,
        }

    @tool
    def compute_undertone_drift(self, grid_id: str) -> dict:
        """Compute undertone-drift metadata between a grid's t0 and t1 images.

        Args:
            grid_id: Grid for which to compute drift.

        Returns:
            List of DriftReports (not filed).
        """
        self._touch()
        if grid_id not in self.config.grids:
            return {"error": "Grid not found."}
        if self.config.studio.review_credits < 1:
            return {"error": "Insufficient review credits."}
        grid = self.config.grids[grid_id]
        if not grid.t0_image_id or not grid.t1_image_id:
            return {"error": "Missing t1 image — advance time and re-photograph."}
        if grid.captured_t1_day is None or grid.captured_t0_day is None or grid.captured_t1_day - grid.captured_t0_day < 1:
            return {"error": "Missing t1 image — advance time and re-photograph."}

        self.config.studio.review_credits -= 1
        t0_img = self.config.images[grid.t0_image_id]
        t1_img = self.config.images[grid.t1_image_id]
        reports = []
        for cell in grid.cells:
            if cell.role != "test":
                continue
            t0 = t0_img.cell_measurements[cell.cell_index]
            t1 = t1_img.cell_measurements[cell.cell_index]
            lab0 = {"L": t0.lab.L, "a": t0.lab.a, "b": t0.lab.b}
            lab1 = {"L": t1.lab.L, "a": t1.lab.a, "b": t1.lab.b}
            delta_e = self._ciede2000(lab0, lab1)
            hue_shift = self._normalize_deg(self._hue_angle(lab1) - self._hue_angle(lab0))

            shade = self.config.shades[cell.shade_id]
            direction = shade.oxidation_drift.direction
            if delta_e < 1.0 or direction == "stable":
                direction_out = "stable"
            elif direction == "dark":
                direction_out = "oxidized_dark"
            else:
                direction_out = direction

            if delta_e <= 2.0:
                grade = "stable"
            elif delta_e <= 5.0:
                grade = "minor"
            elif delta_e <= 10.0:
                grade = "noticeable"
            else:
                grade = "severe"

            drift_id = f"drf_{self.config.next_drift_id:03d}"
            self.config.next_drift_id += 1
            rep = DriftReport(
                drift_report_id=drift_id, grid_id=grid_id, shade_id=cell.shade_id,
                t0_lab=LabColor(**lab0), t1_lab=LabColor(**lab1),
                delta_e=round(delta_e, 2), hue_shift_deg=hue_shift,
                delta_l=round(lab1["L"] - lab0["L"], 2),
                delta_a=round(lab1["a"] - lab0["a"], 2),
                delta_b=round(lab1["b"] - lab0["b"], 2),
                drift_direction=direction_out, drift_grade=grade,
            )
            self.config.drift_reports[drift_id] = rep
            reports.append({
                "drift_report_id": rep.drift_report_id,
                "grid_id": rep.grid_id,
                "shade_id": rep.shade_id,
                "t0_lab": rep.t0_lab.model_dump(),
                "t1_lab": rep.t1_lab.model_dump(),
                "delta_e": rep.delta_e,
                "hue_shift_deg": rep.hue_shift_deg,
                "delta_l": rep.delta_l,
                "delta_a": rep.delta_a,
                "delta_b": rep.delta_b,
                "drift_direction": rep.drift_direction,
                "drift_grade": rep.drift_grade,
                "filed": rep.filed,
            })
        return {"drift_reports": reports}

    @tool
    def get_image(self, image_id: str) -> dict:
        """Retrieve a stored image with metadata, colors, measurements, and annotations.

        Args:
            image_id: Image to fetch.

        Returns:
            Full stored-image payload.
        """
        self._touch()
        if image_id not in self.config.images:
            return {"error": "Image not found."}
        return self._image_response(self.config.images[image_id])

    @tool
    def list_images(self, grid_id: str) -> dict:
        """List stored images for a grid.

        Args:
            grid_id: Grid whose images to list.

        Returns:
            Dictionary with a list of image payloads.
        """
        self._touch()
        if grid_id not in self.config.grids:
            return {"error": "Grid not found."}
        images = [self._image_response(img) for img in self.config.images.values() if img.grid_id == grid_id]
        images.sort(key=lambda d: d["image_id"])
        return {"images": images}

    @tool
    def advance_time(self, steps: int = 1) -> dict:
        """Advance the clock and process day-based effects.

        Args:
            steps: Number of days to advance (default 1).

        Returns:
            New day, completed reviews, deadline status, and oxidation note.
        """
        self._touch()
        if steps is None or steps < 1:
            steps = 1
        new_day = self.config.studio.day + steps
        self.config.studio.day = new_day
        self._advance_clock(steps)
        completed = self._complete_pending_reviews(new_day)
        if new_day > self.config.studio.deadline_day:
            self.config.deadline_missed = True
        count = 0
        for grid in self.config.grids.values():
            if grid.t0_image_id and not grid.t1_image_id:
                count += sum(1 for c in grid.cells if c.role == "test")
        oxidation_note = f"{count} swatches oxidizing" if count else "No swatches oxidizing"
        return {
            "day": new_day,
            "completed_reviews": completed,
            "deadline_missed": self.config.deadline_missed,
            "oxidation_note": oxidation_note,
        }

    @tool
    def declare_results(self) -> dict:
        """Evaluate win/loss and return the scorecard.

        Returns:
            SUCCESS or FAILURE with a scorecard.
        """
        self._touch()
        self.config.studio.is_active = False
        self.config.run_ended = True

        claims_ok = True
        for rf in self.config.required_formulas:
            for cid in rf.claims:
                if not self._is_claim_filed_passed(rf.formula_id, cid):
                    claims_ok = False

        drifts_ok = True
        for rl in self.config.required_shade_lines:
            for sid in rl.test_shade_ids:
                if not any(r.shade_id == sid and r.filed for r in self.config.drift_reports.values()):
                    drifts_ok = False

        deadline_missed = self.config.deadline_missed or self.config.studio.day > self.config.studio.deadline_day
        warnings = self.config.provenance_warnings
        credits = self.config.studio.review_credits
        call_limit_reached = self.config.studio.total_calls >= self.config.studio.call_limit

        win = (claims_ok and drifts_ok and warnings == 0 and not deadline_missed
               and credits >= 0 and not call_limit_reached)
        self._recompute_completeness()
        scorecard = {
            "dossier_completeness": self.config.studio.dossier_completeness,
            "claims_substantiated": claims_ok,
            "drift_reports_filed": drifts_ok,
            "provenance_warnings": warnings,
            "deadline_missed": deadline_missed,
            "review_credits_remaining": credits,
            "reputation": round(self.config.studio.reputation, 2),
        }
        return {"result": "SUCCESS" if win else "FAILURE", "scorecard": scorecard}


TOOL_CLASS = FormulaDesk
