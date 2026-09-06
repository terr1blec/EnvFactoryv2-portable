"""InciDesk — cosmetic claims-verification desk environment.

The agent parses raw INCI ingredient lists, looks ingredients up in EWG,
INCIDecoder, CosIng, CIR, vegan, allergen, and clean registries, checks
clean/vegan/fragrance-free/cruelty-free/non-comedogenic claims against
shipped standards, and certifies or rejects products before deadlines
under a daily lookup-credit budget.
"""

import re
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# =====================================================================
# Database schema
# =====================================================================

class Ingredient(BaseModel):
    """Canonical reference record for one INCI cosmetic ingredient."""
    id: int = Field(..., ge=1, description="Unique internal ingredient id")
    inci_name: str = Field(..., description="Canonical INCI name as published by PCPC, e.g. Glycerin")
    also_called: List[str] = Field(default=[], description="Synonyms and common names; empty when none")
    cas_number: Optional[str] = Field(default=None, description="CAS registry number, or null if not known")
    ec_number: Optional[str] = Field(default=None, description="EC/EINECS/ELINCS number from CosIng, or null")
    ph_eur_name: Optional[str] = Field(default=None, description="Ph. Eur. name from CosIng or INCIDecoder, or null")
    iupac_name: Optional[str] = Field(default=None, description="Chemical or IUPAC name, or null")
    functions: List[str] = Field(default=[], description="Cosmetic function tags such as humectant, emollient, surfactant/cleansing, preservative, solvent, perfuming, viscosity controlling, emulsifying")
    ewg_hazard_score: int = Field(..., ge=1, le=10, description="EWG hazard score from 1 (low) to 10 (high); fixed per ingredient")
    ewg_data_availability: str = Field(..., description="EWG data availability rating: none, limited, fair, good, or robust")
    ewg_concerns: List[str] = Field(default=[], description="EWG concern categories such as cancer, endocrine_disruption, allergies_immunotoxicity, contamination")
    inci_irritancy: Optional[str] = Field(default=None, description="INCIDecoder irritancy rating, integer 0-5 or compact range such as 0-3, or null")
    inci_comedogenicity: Optional[str] = Field(default=None, description="INCIDecoder comedogenicity rating, integer 0-5 or compact range such as 0-2, or null")
    inci_id_rating: Optional[str] = Field(default=None, description="INCIDecoder ID-rating: goodie, superstar, or null")
    cosing_function: Optional[str] = Field(default=None, description="Declared cosmetic function in CosIng, or null")
    cosing_annex: Optional[str] = Field(default=None, description="EU Annex entry such as III/45 or V/12, or null")
    cosing_restriction: Optional[str] = Field(default=None, description="Annex restriction text such as maximum concentration, or null")
    cir_conclusion: str = Field(..., description="CIR conclusion: safe_as_used, safe_with_qualifications, unsafe, insufficient_data, use_not_supported, no_reported_use, or not_reviewed")
    origin: str = Field(..., description="Sourcing origin: plant, animal, synthetic, mineral, or ambiguous")
    vegan_status: str = Field(..., description="Derived vegan status: vegan, non_vegan, or ambiguous")
    is_fragrance: bool = Field(default=False, description="True only for the Fragrance/Parfum catch-all ingredient")
    is_essential_oil: bool = Field(default=False, description="True for essential oils such as Lavandula Angustifolia Oil; treated as fragrance for strict claim purposes")
    fragrance_allergen: bool = Field(default=False, description="True when the ingredient is on the EU Annex III fragrance-allergen list")
    allergen_name: Optional[str] = Field(default=None, description="EU allergen name, e.g. Linalool, or null")
    allergen_cas: Optional[str] = Field(default=None, description="CAS number of the allergen, e.g. 78-70-6, or null")
    allergen_note: Optional[str] = Field(default=None, description="Optional note about naturally contained allergens")
    clean_status: Optional[str] = Field(default=None, description="Clean standard status: prohibited, restricted, allowed, or not_listed; null if not in the standard")
    clean_restriction: Optional[str] = Field(default=None, description="Clean standard restriction, e.g. <=1% or asbestos-free talc only, or null")
    category_tags: List[str] = Field(default=[], description="Machine tags such as paraben, sulfate, formaldehyde_releaser, phthalate, uv_filter, essential_oil, animal_derived, fragrance, dye, preservative")


class ProductIngredient(BaseModel):
    """One parsed token from a raw INCI list and its resolution."""
    position: int = Field(..., ge=1, description="1-based order on the label; descending order of predominance above 1%")
    declared_as: str = Field(..., description="Raw token exactly as printed on the label")
    resolved_name: Optional[str] = Field(default=None, description="Canonical INCI name after normalization, or null if unmatched")
    ingredient_id: Optional[int] = Field(default=None, description="Foreign key to an Ingredient record, or null if unresolved")
    confidence: str = Field(default="unmatched", description="Match confidence: exact, fuzzy, trade_name, or unmatched")
    source_note: Optional[str] = Field(default=None, description="Diagnostic note such as misspelling corrected, synonym matched, trade name resolved, or not in any database")


class TradeNameComponent(BaseModel):
    """One resolved INCI component of a trade name."""
    inci_name: str = Field(..., description="Resolved INCI name of the component")
    position: int = Field(..., ge=1, description="Order of the component within the trade name")


class TradeName(BaseModel):
    """A trade-name resolution catalog entry."""
    name: str = Field(..., description="Trade name as printed, e.g. Germall 115")
    components: List[TradeNameComponent] = Field(default=[], description="Resolved INCI components in order")
    note: Optional[str] = Field(default=None, description="Optional note, e.g. formaldehyde releaser (imidazolidinyl urea)")


class HazardIngredientRow(BaseModel):
    """Per-ingredient detail row in an EWG-style hazard report."""
    ingredient_id: int = Field(..., ge=1, description="Ingredient id")
    name: str = Field(..., description="Ingredient display name")
    hazard_score: int = Field(..., ge=1, le=10, description="Ingredient hazard score")
    data_availability: str = Field(..., description="Ingredient data availability")
    concerns: List[str] = Field(default=[], description="Ingredient concern categories")


class HazardReport(BaseModel):
    """EWG-style dual rating for a whole product."""
    product_hazard_score: int = Field(..., ge=1, le=10, description="EWG-style product hazard score 1-10; green 1-2, yellow 3-6, red 7-10")
    product_data_availability: str = Field(..., description="Worst data availability among product ingredients: none, limited, fair, good, or robust")
    category_scores: Dict[str, float] = Field(default={}, description="Per-category weighted scores, mapping category names to floats")
    ingredient_rows: List[HazardIngredientRow] = Field(default=[], description="Per-ingredient detail rows")


class PerIngredientFinding(BaseModel):
    """Evidence row in a verification report for one ingredient."""
    ingredient: str = Field(..., description="Ingredient display name")
    hazard: Optional[int] = Field(default=None, description="Ingredient hazard score, or null")
    data: Optional[str] = Field(default=None, description="Ingredient data availability, or null")
    clean_hit: Optional[str] = Field(default=None, description="Clean-standard hit: prohibited, restricted, or null")
    vegan_hit: Optional[str] = Field(default=None, description="Vegan hit: non_vegan, ambiguous, or null")
    fragrance_hit: Optional[str] = Field(default=None, description="Fragrance hit: fragrance, essential_oil, allergen, or null")
    allergen: Optional[str] = Field(default=None, description="EU allergen name, or null")


class ClaimVerdict(BaseModel):
    """Result of checking one claim against a standard."""
    claim: str = Field(..., description="The claim checked: clean, vegan, fragrance_free, cruelty_free, or non_comedogenic")
    standard: Optional[str] = Field(default=None, description="Standard used for the check, or null")
    verdict: str = Field(..., description="PASS, WARN, or FAIL")
    evidence: List[str] = Field(default=[], description="Ingredient-level citations supporting the verdict")
    affected_ingredients: List[str] = Field(default=[], description="Names of ingredients driving the verdict")


class VerificationReport(BaseModel):
    """Final certification document combining all gathered evidence."""
    id: int = Field(..., ge=1, description="Unique report id")
    product_id: str = Field(..., description="Product code the report covers, e.g. P10")
    generated_day: int = Field(..., ge=1, description="Simulation day the report was generated")
    per_ingredient_findings: List[PerIngredientFinding] = Field(default=[], description="Evidence rows per ingredient")
    claim_verdicts: Dict[str, ClaimVerdict] = Field(default={}, description="Mapping from claim to ClaimVerdict")
    warnings: List[str] = Field(default=[], description="Warning strings from parsing, checks, and documentation")
    overall_verdict: str = Field(..., description="certifiable or not_certifiable")
    recommendation: str = Field(..., description="certify, reject, or needs_documentation")


class Analyst(BaseModel):
    """Analyst budget and score state."""
    day: int = Field(default=1, ge=1, le=14, description="Simulation day, 1..14")
    lookup_credits: int = Field(default=30, ge=0, le=60, description="Remaining lookup credits; starts at 30, gains +30 per day, capped at 60")
    products_certified: int = Field(default=0, ge=0, description="Count of products finalized as certified")
    products_rejected: int = Field(default=0, ge=0, description="Count of products finalized as rejected")
    correct_decisions: int = Field(default=0, ge=0, description="Ground-truth agreement count")
    reputation: float = Field(default=100.0, description="Starts at 100; false approve -15, false reject -5, late certification -4")


class Brand(BaseModel):
    """Brand registry entry used for cruelty-free checks."""
    name: str = Field(..., description="Brand name")
    animal_testing_policy: str = Field(..., description="never, current, or unknown")
    certifications: List[str] = Field(default=[], description="Certification tags such as leaping_bunny and peta")


class LookupLogEntry(BaseModel):
    """Record of a paid database lookup."""
    product_id: str = Field(..., description="Product code the lookup was performed for")
    database: str = Field(..., description="Database queried")
    ingredient_ref: str = Field(..., description="Ingredient reference used (position or name)")
    matched: bool = Field(default=True, description="Whether the ingredient was found in the requested database")
    note: str = Field(default="", description="Summary of the lookup result")


class StandardRule(BaseModel):
    """A rule inside a shipped reference standard."""
    rule: str = Field(..., description="Short rule label")
    type: str = Field(..., description="prohibited, restricted, fail, warn, allow, note, or declaration")
    limit: Optional[str] = Field(default=None, description="Optional numeric limit or condition")


class StandardIngredient(BaseModel):
    """An ingredient row inside a shipped reference standard."""
    inci_name: str = Field(..., description="Ingredient or registry name")
    clean_status: Optional[str] = Field(default=None, description="Clean-standard status, or registry category")
    clean_restriction: Optional[str] = Field(default=None, description="Optional restriction text")
    allergen_name: Optional[str] = Field(default=None, description="EU allergen name, or null")
    allergen_cas: Optional[str] = Field(default=None, description="EU allergen CAS, or null")
    note: Optional[str] = Field(default=None, description="Optional note")
    category: Optional[str] = Field(default=None, description="Registry category such as non_vegan or ambiguous")


class Standard(BaseModel):
    """A complete shipped reference standard."""
    standard: str = Field(..., description="Standard name")
    rules: List[StandardRule] = Field(default=[], description="Standard rules")
    ingredients: List[StandardIngredient] = Field(default=[], description="Standard ingredient rows")


class Product(BaseModel):
    """A submitted cosmetic product with claims and certification lifecycle."""
    id: str = Field(..., description="Product code such as P1-P12; used as product_id in every product tool call")
    name: str = Field(..., description="Product display name")
    brand: str = Field(..., description="Brand name; used for cruelty-free checks via the Brand registry")
    category: str = Field(..., description="EWG product category: skincare, haircare, makeup, oral_care, sun_care, or body_care")
    raw_inci_text: str = Field(..., description="Exact label ingredient text; may contain trade names, misspellings, marketing words, and May contain lines")
    claimed_attributes: List[str] = Field(default=[], description="Claims to verify: any subset of clean, vegan, fragrance_free, cruelty_free, non_comedogenic")
    parsed_ingredients: List[ProductIngredient] = Field(default=[], description="ProductIngredient rows produced by parse_inci; empty before parsing")
    parse_warnings: List[str] = Field(default=[], description="Warnings from parse_inci, e.g. non-INCI common name, duplicate, trade name unresolved, marketing adjective, impossible order")
    hazard_report: Optional[HazardReport] = Field(default=None, description="HazardReport produced by get_product_hazard_report, or null")
    claim_results: Dict[str, ClaimVerdict] = Field(default={}, description="Mapping from each checked claim to its ClaimVerdict; populated by check_claim")
    verification_report_id: Optional[int] = Field(default=None, description="Id of the VerificationReport after generate_report, or null")
    certification_status: str = Field(default="draft", description="Lifecycle: draft, in_review, certified, or rejected")
    submission_day: int = Field(..., ge=1, le=14, description="Simulation day the product was submitted, 1..14")
    deadline_day: int = Field(..., ge=1, le=18, description="Last day to decide without late penalty; equals submission_day + 4")


# =====================================================================
# Reference data builders (deterministic defaults)
# =====================================================================

def _build_ingredients() -> Dict[int, Ingredient]:
    """Build the shipped ingredient master."""
    ings: Dict[int, Ingredient] = {}

    def add(iid, name, also=None, cas=None, funcs=None, hazard=1, data="good",
            concerns=None, irr=None, com=None, idr=None, annex=None, cos_func=None,
            cir="safe_as_used", origin="synthetic", vegan="vegan", frag=False, eo=False,
            allergen=False, aname=None, acas=None, anote=None, clean=None, clean_r=None,
            tags=None):
        ings[iid] = Ingredient(
            id=iid,
            inci_name=name,
            also_called=also or [],
            cas_number=cas,
            functions=funcs or [],
            ewg_hazard_score=hazard,
            ewg_data_availability=data,
            ewg_concerns=concerns or [],
            inci_irritancy=irr,
            inci_comedogenicity=com,
            inci_id_rating=idr,
            cosing_function=cos_func,
            cosing_annex=annex,
            cir_conclusion=cir,
            origin=origin,
            vegan_status=vegan,
            is_fragrance=frag,
            is_essential_oil=eo,
            fragrance_allergen=allergen,
            allergen_name=aname,
            allergen_cas=acas,
            allergen_note=anote,
            clean_status=clean,
            clean_restriction=clean_r,
            category_tags=tags or [],
        )

    add(1, "Water (Aqua)", also=["Aqua"], cas="7732-18-5", funcs=["solvent"], hazard=1, data="robust", cos_func="Solvent")
    add(2, "Glycerin", also=["Glycerol"], cas="56-81-5", funcs=["humectant", "skin-identical"], hazard=1, data="robust", idr="superstar", cos_func="Humectant", origin="ambiguous", vegan="ambiguous")
    add(3, "Niacinamide", cas="98-92-0", funcs=["skin brightening", "cell-communicating"], hazard=1, data="good", irr="0", com="1", idr="superstar", cos_func="Skin conditioning")
    add(4, "Tocopherol", cas="59-02-9", funcs=["antioxidant"], hazard=2, data="good", irr="0-3", com="0-3", idr="superstar", cos_func="Antioxidant", origin="plant")
    add(5, "Phenoxyethanol", cas="122-99-6", funcs=["preservative"], hazard=3, data="good", concerns=["irritation"], irr="0", com="1", annex="V/54", cos_func="Preservative", clean="restricted", clean_r="≤1%", tags=["preservative"])
    add(6, "Sodium Lauryl Sulfate", also=["SLS"], cas="151-21-3", funcs=["surfactant/cleansing"], hazard=4, data="good", concerns=["irritation"], irr="5", com="5", cos_func="Surfactant", cir="safe_with_qualifications", clean="prohibited", tags=["sulfate", "surfactant"])
    add(7, "Sodium Laureth Sulfate", also=["SLES"], cas="9004-82-4", funcs=["surfactant/cleansing"], hazard=4, data="good", concerns=["contamination"], irr="3", com="3", cos_func="Surfactant", cir="safe_with_qualifications", clean="prohibited", tags=["sulfate", "surfactant", "ethoxylated"])
    add(8, "Methylparaben", cas="99-76-3", funcs=["preservative"], hazard=4, data="good", concerns=["endocrine_disruption"], irr="0", com="0", annex="V/12", cos_func="Preservative", clean="prohibited", tags=["paraben", "preservative"])
    add(9, "BHT", cas="128-37-0", funcs=["antioxidant"], hazard=6, data="good", concerns=["endocrine_disruption", "organ_system"], cos_func="Antioxidant", cir="safe_with_qualifications", clean="restricted", clean_r="<0.1%")
    add(10, "Oxybenzone", also=["Benzophenone-3"], cas="131-57-7", funcs=["uv_filter"], hazard=8, data="good", concerns=["endocrine_disruption", "allergies"], irr="0", com="0", annex="VI/4", cos_func="UV filter", cir="safe_with_qualifications", clean="prohibited", tags=["uv_filter"])
    add(11, "Octinoxate", also=["Ethylhexyl Methoxycinnamate"], cas="5466-77-3", funcs=["uv_filter"], hazard=6, data="good", concerns=["endocrine_disruption"], irr="0", com="0", annex="VI/15", cos_func="UV filter", clean="prohibited", tags=["uv_filter"])
    add(12, "Mineral Oil", also=["Paraffinum Liquidum"], cas="8042-47-5", funcs=["emollient", "occlusive"], hazard=3, data="good", irr="0", com="0", cos_func="Emollient", origin="mineral", clean="prohibited")
    add(13, "Petrolatum", also=["Vaseline"], cas="8009-03-8", funcs=["occlusive"], hazard=2, data="robust", irr="0", com="1", cos_func="Occlusive", origin="mineral", clean="restricted", clean_r="USP grade")
    add(14, "Retinyl Palmitate", also=["Vitamin A Palmitate"], cas="79-81-2", funcs=["skin conditioning"], hazard=6, data="good", concerns=["developmental_reproductive"], irr="0-3", com="0-3", cos_func="Skin conditioning", origin="ambiguous", vegan="ambiguous", clean="prohibited")
    add(15, "Toluene", cas="108-88-3", funcs=["solvent"], hazard=7, data="good", concerns=["developmental_reproductive", "neurotoxicity"], annex="III/52", cos_func="Solvent", cir="safe_with_qualifications", clean="prohibited")
    add(16, "Isopropyl Myristate", also=["IPM"], cas="110-27-0", funcs=["emollient"], hazard=1, data="fair", irr="2", com="5", cos_func="Emollient")
    add(17, "Dimethicone", cas="9006-65-9", funcs=["emollient"], hazard=2, data="good", irr="0", com="1", cos_func="Emollient")
    add(18, "Fragrance (Parfum)", also=["Parfum"], funcs=["perfuming"], hazard=8, data="none", concerns=["allergies_immunotoxicity", "multiple_exposure"], cos_func="Perfuming", cir="insufficient_data", frag=True, clean="prohibited", clean_r="undisclosed synthetic fragrance", tags=["fragrance"])
    add(19, "Linalool", cas="78-70-6", funcs=["perfuming"], hazard=4, data="fair", concerns=["allergies_immunotoxicity"], annex="III/80", cos_func="Perfuming", cir="safe_with_qualifications", allergen=True, aname="Linalool", acas="78-70-6", tags=["fragrance", "allergen"])
    add(20, "d-Limonene", cas="5989-27-5", funcs=["perfuming", "solvent"], hazard=4, data="fair", concerns=["allergies_immunotoxicity"], annex="III/67", cos_func="Perfuming", cir="safe_with_qualifications", origin="plant", allergen=True, aname="d-Limonene", acas="5989-27-5", tags=["fragrance", "allergen"])
    add(21, "Lavandula Angustifolia (Lavender) Oil", cas="8000-28-0", funcs=["perfuming", "soothing"], hazard=3, data="limited", concerns=["allergies_immunotoxicity"], irr="0", com="0-2", cos_func="Perfuming", cir="insufficient_data", origin="plant", eo=True, aname="Linalool", acas="78-70-6", anote="essential oil naturally contains Annex III allergens (Linalool, d-Limonene); declaration threshold >0.001% leave-on", tags=["essential_oil", "fragrance"])
    add(22, "Lanolin", also=["Wool Wax"], cas="8006-54-0", funcs=["emollient"], hazard=2, data="fair", irr="0", com="0-2", cos_func="Emollient", origin="animal", vegan="non_vegan", tags=["animal_derived"])
    add(23, "Beeswax", also=["Cera Alba"], cas="8012-89-3", funcs=["emollient", "viscosity controlling", "perfuming"], hazard=1, data="good", irr="0", com="0-2", cos_func="Emollient", origin="animal", vegan="non_vegan", tags=["animal_derived"])
    add(24, "Carmine", also=["CI 75470"], cas="1390-65-4", funcs=["colorant"], hazard=3, data="good", concerns=["allergies"], annex="IV/120", cos_func="Colorant", origin="animal", vegan="non_vegan", tags=["animal_derived", "dye"])
    add(25, "Hydrolyzed Keratin", also=["Keratin amino acids"], cas="69430-36-0", funcs=["hair conditioning"], hazard=1, data="fair", idr="goodie", cos_func="Hair conditioning", origin="animal", vegan="non_vegan", tags=["animal_derived"])
    add(26, "Hydrolyzed Collagen", cas="92113-31-0", funcs=["skin conditioning"], hazard=1, data="fair", idr="goodie", cos_func="Skin conditioning", origin="animal", vegan="non_vegan", tags=["animal_derived"])
    add(27, "Stearic Acid", also=["Octadecanoic Acid"], cas="57-11-4", funcs=["emulsifying", "viscosity controlling"], hazard=1, data="good", irr="1", com="3", cos_func="Emulsifying", origin="ambiguous", vegan="ambiguous")
    add(28, "Lecithin", cas="8002-43-5", funcs=["emulsifying"], hazard=1, data="good", idr="goodie", cos_func="Emulsifying", origin="ambiguous", vegan="ambiguous")
    add(29, "Squalane", also=["Hydrogenated Squalene"], cas="111-01-3", funcs=["emollient"], hazard=1, data="good", irr="1", com="0", idr="goodie", cos_func="Emollient", origin="plant")
    add(30, "Citric Acid", cas="77-92-9", funcs=["buffering", "chelating"], hazard=1, data="robust", irr="0", com="0", cos_func="Buffering", origin="plant")
    add(31, "Sodium Hyaluronate", cas="9067-32-7", funcs=["humectant", "skin-identical"], hazard=1, data="good", irr="0", com="0", idr="goodie", cos_func="Humectant", origin="ambiguous", vegan="ambiguous")
    add(32, "DMDM Hydantoin", cas="6440-58-0", funcs=["preservative"], hazard=5, data="good", concerns=["allergies", "contamination"], annex="V/31", cos_func="Preservative", cir="safe_with_qualifications", clean="prohibited", clean_r="formaldehyde releaser", tags=["formaldehyde_releaser", "preservative"])
    add(33, "Imidazolidinyl Urea", cas="39236-46-9", funcs=["preservative"], hazard=4, data="good", concerns=["contamination"], annex="V/29", cos_func="Preservative", cir="safe_with_qualifications", clean="prohibited", clean_r="formaldehyde releaser", tags=["formaldehyde_releaser", "preservative"])
    add(34, "Triethanolamine", also=["TEA"], cas="102-71-6", funcs=["buffering"], hazard=4, data="good", concerns=["allergies", "organ_system"], irr="0", com="2", cos_func="Buffering", cir="safe_with_qualifications", clean="prohibited", tags=["ethanolamine"])
    add(35, "Disodium EDTA", cas="139-33-3", funcs=["chelating"], hazard=3, data="good", cos_func="Chelating", clean="prohibited", tags=["edta"])
    add(36, "Zinc Oxide", also=["ZnO"], cas="1314-13-2", funcs=["sunscreen"], hazard=2, data="robust", irr="0", com="0", idr="goodie", annex="VI/30", cos_func="UV filter", origin="mineral")
    add(37, "Titanium Dioxide", also=["TiO2"], cas="13463-67-7", funcs=["sunscreen", "colorant"], hazard=2, data="robust", irr="0", com="0", idr="goodie", annex="VI/27", cos_func="UV filter", origin="mineral")
    add(38, "Cyclopentasiloxane", also=["D5"], cas="541-02-6", funcs=["emollient"], hazard=3, data="good", concerns=["persistence"], irr="0", com="0", cos_func="Emollient", clean="prohibited", clean_r="cyclic silicone", tags=["silicone"])
    add(39, "Sodium Cocoyl Isethionate", also=["SCI"], cas="61789-32-0", funcs=["surfactant/cleansing"], hazard=1, data="fair", irr="0", com="0", idr="goodie", cos_func="Surfactant", origin="plant")
    add(40, "Ricinus Communis (Castor) Seed Oil", cas="8001-79-4", funcs=["emollient", "skin conditioning"], hazard=1, data="good", irr="0", com="0", cos_func="Emollient", origin="plant")
    add(41, "Butylene Glycol", cas="107-88-0", funcs=["solvent", "viscosity controlling"], hazard=1, data="good", irr="0", com="0", cos_func="Solvent")
    add(42, "Carbomer", cas="9007-20-9", funcs=["viscosity controlling"], hazard=1, data="good", irr="0", com="0", cos_func="Viscosity controlling")
    add(43, "Polysorbate 20", cas="9005-64-5", funcs=["emulsifying", "surfactant"], hazard=2, data="good", concerns=["contamination"], irr="0", com="0", cos_func="Emulsifying", origin="plant", tags=["ethoxylated"])
    add(44, "Palmitoyl Tripeptide-1", cas="147859-97-0", funcs=["skin conditioning"], hazard=1, data="good", cos_func="Skin conditioning")
    add(45, "Palmitoyl Tetrapeptide-7", cas="221227-05-0", funcs=["skin conditioning"], hazard=1, data="good", cos_func="Skin conditioning")
    add(46, "Undecanoyl Phenylalanine", cas="117262-18-9", funcs=["skin brightening"], hazard=1, data="good", cos_func="Skin brightening")
    add(47, "Pentylene Glycol", cas="5343-92-0", funcs=["solvent", "humectant"], hazard=1, data="good", irr="0", com="0", cos_func="Solvent")
    add(48, "Hydroxyphenyl Propamidobenzoic Acid", cas="56253-46-6", funcs=["soothing"], hazard=1, data="fair", cos_func="Soothing")
    add(49, "Ethylhexylglycerin", cas="70445-33-9", funcs=["skin conditioning", "preservative enhancer"], hazard=1, data="good", irr="0", com="0", cos_func="Skin conditioning")
    add(50, "Hydroxyethylcellulose", cas="9004-62-0", funcs=["viscosity controlling"], hazard=1, data="good", cos_func="Viscosity controlling")
    add(51, "Cetearyl Alcohol", cas="67762-27-0", funcs=["emollient", "emulsifying", "viscosity controlling"], hazard=1, data="good", irr="0", com="2", cos_func="Emollient", origin="plant")
    add(52, "Caprylyl Glycol", cas="1117-86-8", funcs=["skin conditioning", "humectant"], hazard=1, data="good", irr="0", com="0", cos_func="Skin conditioning")
    add(53, "Theobroma Cacao (Cocoa) Seed Butter", cas="8002-31-1", funcs=["emollient"], hazard=1, data="good", irr="0", com="2", cos_func="Emollient", origin="plant")
    add(54, "Ascorbic Acid", cas="50-81-7", funcs=["antioxidant"], hazard=1, data="good", irr="0", com="0", cos_func="Antioxidant", origin="plant")
    add(55, "Benzyl Alcohol", cas="100-51-6", funcs=["preservative", "solvent", "perfuming"], hazard=4, data="fair", concerns=["allergies_immunotoxicity"], irr="0", com="0", cos_func="Preservative", allergen=True, aname="Benzyl Alcohol", acas="100-51-6", tags=["fragrance", "allergen", "preservative"])
    add(56, "Aloe Barbadensis Leaf Juice", cas="85507-69-3", funcs=["skin conditioning"], hazard=1, data="good", irr="0", com="0", cos_func="Skin conditioning", origin="plant")
    add(57, "Candelilla Cera", also=["Euphorbia Cerifera Wax"], cas="8006-44-8", funcs=["emollient", "viscosity controlling"], hazard=1, data="good", irr="0", com="0", cos_func="Emollient", origin="plant")
    add(58, "Cocamidopropyl Betaine", cas="61789-40-0", funcs=["surfactant/cleansing"], hazard=1, data="fair", irr="0", com="1", cos_func="Surfactant", origin="plant")
    add(59, "Behentrimonium Chloride", cas="17301-53-0", funcs=["hair conditioning", "antistatic"], hazard=2, data="fair", irr="0", com="0", cos_func="Hair conditioning")
    add(60, "Silica", cas="7631-86-9", funcs=["abrasive", "viscosity controlling"], hazard=1, data="robust", irr="0", com="0", cos_func="Abrasive", origin="mineral")
    add(61, "Sodium Chloride", also=["Sea Salt"], cas="7647-14-5", funcs=["viscosity controlling"], hazard=1, data="robust", irr="0", com="0", cos_func="Viscosity controlling", origin="mineral")
    add(62, "Honey", also=["Mel"], cas="8028-66-8", funcs=["humectant", "skin conditioning"], hazard=1, data="good", cos_func="Humectant", origin="animal", vegan="non_vegan", tags=["animal_derived"])
    add(63, "Squalene", cas="111-02-4", funcs=["emollient"], hazard=2, data="fair", cos_func="Emollient", origin="animal", vegan="non_vegan", tags=["animal_derived"])
    add(64, "Allantoin", cas="97-59-6", funcs=["skin conditioning"], hazard=1, data="good", irr="0", com="0", cos_func="Skin conditioning", origin="ambiguous", vegan="ambiguous")
    add(65, "Cholesterol", cas="57-88-5", funcs=["emollient", "viscosity controlling"], hazard=1, data="good", cos_func="Emollient", origin="animal", vegan="non_vegan", tags=["animal_derived"])
    add(66, "Guanine", also=["Pearl Essence"], cas="73-40-5", funcs=["colorant"], hazard=2, data="limited", cos_func="Colorant", origin="animal", vegan="non_vegan", tags=["animal_derived", "dye"])
    return ings


def _build_trade_names() -> Dict[str, TradeName]:
    """Build the shipped trade-name resolution catalog."""
    def tn(name, components, note=None):
        return TradeName(
            name=name,
            components=[TradeNameComponent(inci_name=c, position=i + 1) for i, c in enumerate(components)],
            note=note,
        )

    return {
        "Germall 115": tn("Germall 115", ["Imidazolidinyl Urea"], "formaldehyde-releasing preservative; prohibited under clean standard"),
        "Glydant": tn("Glydant", ["DMDM Hydantoin"], "formaldehyde-releasing preservative; prohibited under clean standard"),
        "Optiphen": tn("Optiphen", ["Phenoxyethanol", "Caprylyl Glycol"], "phenoxyethanol 0.8% preservative system"),
        "Matrixyl 3000": tn("Matrixyl 3000", ["Glycerin", "Aqua", "Butylene Glycol", "Carbomer", "Polysorbate 20", "Palmitoyl Tripeptide-1", "Palmitoyl Tetrapeptide-7"], "peptide complex"),
        "Sepiwhite MSH": tn("Sepiwhite MSH", ["Undecanoyl Phenylalanine"], "skin brightening peptide"),
        "SymCalmin": tn("SymCalmin", ["Pentylene Glycol", "Butylene Glycol", "Hydroxyphenyl Propamidobenzoic Acid"], "soothing complex"),
        "Euxyl PE 9010": tn("Euxyl PE 9010", ["Phenoxyethanol", "Ethylhexylglycerin"], "preservative system"),
        "Sensiva SC 50": tn("Sensiva SC 50", ["Ethylhexylglycerin"], "preservative enhancer"),
        "Natrosol 250 HHR": tn("Natrosol 250 HHR", ["Hydroxyethylcellulose"], "cellulose thickener"),
        "Carbopol Ultrez 10": tn("Carbopol Ultrez 10", ["Carbomer"], "acrylic polymer thickener"),
    }


def _build_brands() -> Dict[str, Brand]:
    """Build the shipped brand registry."""
    rows = [
        ("Petal & Stem", "never", ["leaping_bunny"]),
        ("Bloom Beauty", "unknown", []),
        ("WildRoot Botanicals", "never", ["peta"]),
        ("SunShield Co", "current", []),
        ("Silk Labs", "unknown", []),
        ("Coco Luxe", "never", []),
        ("AquaFresh", "unknown", []),
        ("Kelp & Co", "never", ["leaping_bunny"]),
        ("VitaGlow", "never", ["peta"]),
        ("SeaMist", "never", ["leaping_bunny", "peta"]),
        ("GentleBaby", "never", []),
        ("Velvet Prime", "current", []),
    ]
    return {name: Brand(name=name, animal_testing_policy=policy, certifications=certs) for name, policy, certs in rows}


def _build_products() -> Dict[str, Product]:
    """Build the shipped product set (12 products with hidden ground truths)."""
    def prod(pid, name, brand, category, raw, claims, sub):
        return Product(
            id=pid,
            name=name,
            brand=brand,
            category=category,
            raw_inci_text=raw,
            claimed_attributes=claims,
            submission_day=sub,
            deadline_day=sub + 4,
        )

    products = [
        prod("P1", "Petal Pure Facial Cream", "Petal & Stem", "skincare",
             "Aqua/Water, Glycerin, Cetearyl Alcohol, Lanolin, Tocopherol, Phenoxyethanol",
             ["vegan", "clean", "fragrance_free"], 1),
        prod("P2", "Bloom Balm Lip Tint", "Bloom Beauty", "makeup",
             "Ricinus Communis (Castor) Seed Oil, Candelilla Cera, Carmine (CI 75470), Tocopherol, May contain: Titanium Dioxide",
             ["vegan", "clean"], 1),
        prod("P3", "Herb Garden Calm Lotion", "WildRoot Botanicals", "skincare",
             "Aqua/Water, Glycerin, Cetearyl Alcohol, Lavender Oil, Phenoxyethanol",
             ["fragrance_free", "clean"], 1),
        prod("P4", "Everyday SPF 30", "SunShield Co", "sun_care",
             "Aqua, Oxybenzone, Octinoxate, Glycerin, Phenoxyethanol, Cold Pressed",
             ["clean"], 2),
        prod("P5", "Silk Repair Shampoo", "Silk Labs", "haircare",
             "Aqua, Sodium Cocoyl Isethionate, Cocamidopropyl Betaine, Hydrolyzed Keratin, Glycerine, Phenoxyethanol",
             ["vegan"], 2),
        prod("P6", "Winter Cocoa Butter Cream", "Coco Luxe", "body_care",
             "Aqua, Theobroma Cacao (Cocoa) Seed Butter, Glycerin, Beeswax, Cetearyl Alcohol, Phenoxyethanol",
             ["vegan"], 2),
        prod("P7", "Aqua Fresh Gel", "AquaFresh", "skincare",
             "Aqua, Glycerin, Carbomer, Fragrance (Parfum), Phenoxyethanol",
             ["fragrance_free"], 3),
        prod("P8", "Botanical Boost Conditioner", "Kelp & Co", "haircare",
             "Aqua, Cetearyl Alcohol, Behentrimonium Chloride, Glycerin, Germall 115",
             ["clean", "vegan"], 3),
        prod("P9", "Glow Vitamin C Serum", "VitaGlow", "skincare",
             "Aqua, Ascorbic Acid, Glycerin, Stearic Acid, Tocopherol",
             ["vegan"], 3),
        prod("P10", "Sea Mineral Cleanser", "SeaMist", "skincare",
             "Aqua, Sodium Cocoyl Isethionate, Glycerin, Cetearyl Alcohol, Tocopherol, Citric Acid",
             ["clean", "vegan", "fragrance_free"], 4),
        prod("P11", "Unscented Baby Lotion", "GentleBaby", "body_care",
             "Aqua, Glycerin, Cetearyl Alcohol, Benzyl Alcohol, Tocopherol",
             ["fragrance_free"], 4),
        prod("P12", "Mattifying Primer", "Velvet Prime", "makeup",
             "Aqua, Cyclopentasiloxane, Dimethicone, Isopropyl Myristate, Silica",
             ["non_comedogenic"], 4),
    ]
    return {p.id: p for p in products}


_EU_ALLERGENS = [
    ("Amyl Cinnamal", "122-40-7"),
    ("Benzyl Alcohol", "100-51-6"),
    ("Cinnamyl Alcohol", "104-54-1"),
    ("Citral", "5392-40-5"),
    ("Eugenol", "97-53-0"),
    ("Hydroxycitronellal", "107-75-5"),
    ("Isoeugenol", "97-54-1"),
    ("Amylcinnamyl Alcohol", "101-85-9"),
    ("Benzyl Salicylate", "118-58-1"),
    ("Cinnamal", "104-55-2"),
    ("Coumarin", "91-64-5"),
    ("Geraniol", "106-24-1"),
    ("Hydroxyisohexyl 3-Cyclohexene Carboxaldehyde", "31906-04-4"),
    ("Anise Alcohol", "105-13-5"),
    ("Benzyl Cinnamate", "103-41-3"),
    ("Farnesol", "4602-84-0"),
    ("Butylphenyl Methylpropional", "80-54-6"),
    ("Linalool", "78-70-6"),
    ("Benzyl Benzoate", "120-51-4"),
    ("Citronellol", "106-22-9"),
    ("Hexyl Cinnamal", "101-86-0"),
    ("d-Limonene", "5989-27-5"),
    ("Methyl 2-Octynoate", "111-12-6"),
    ("alpha-Isomethyl Ionone", "127-51-5"),
    ("Evernia Prunastri (Oakmoss) Extract", "90028-68-5"),
    ("Evernia Furfuracea (Treemoss) Extract", "90028-67-4"),
    ("6-Methyl Coumarin", "92-48-8"),
    ("Geranial", "141-27-5"),
    ("Neral", "106-26-3"),
    ("dl-Limonene", "138-86-3"),
    ("Pinus Mugo Leaf/Twig Oil", "90082-73-8"),
    ("Cedrus Atlantica Bark Oil", "92201-55-3"),
    ("Cinnamomum Cassia Leaf Oil", "8007-80-5"),
    ("Citrus Aurantium Bergamia (Bergamot) Peel Oil", "8007-75-8"),
    ("Eucalyptus Globulus Leaf Oil", "8000-48-4"),
    ("Eugenia Caryophyllus (Clove) Leaf Oil", "8000-34-8"),
    ("Jasminum Officinale (Jasmine) Flower Extract", "8022-96-6"),
    ("Acetyl Cedrene", "32388-55-9"),
    ("Alpha-Terpinene", "99-86-5"),
    ("Amyl Salicylate", "2050-08-0"),
    ("Anethole", "104-46-1"),
    ("Benzaldehyde", "100-52-7"),
    ("Beta-Caryophyllene", "87-44-5"),
    ("Camphor", "76-22-2"),
    ("Carvone", "99-49-0"),
    ("Cymbopogon Citratus (Lemongrass) Leaf Oil", "8007-02-1"),
    ("Cymbopogon Nardus (Citronella) Oil", "8000-29-1"),
    ("Citrus Aurantium Dulcis (Orange) Peel Oil", "8008-57-9"),
    ("Citrus Limon (Lemon) Peel Oil", "84929-31-7"),
    ("Mentha Piperita (Peppermint) Oil", "8006-90-4"),
    ("Ocimum Basilicum (Basil) Oil", "8015-73-4"),
    ("Pelargonium Graveolens (Geranium) Oil", "8000-46-2"),
    ("Pogostemon Cablin (Patchouli) Oil", "84238-39-1"),
    ("Rosa Damascena (Rose) Flower Oil", "8007-01-0"),
    ("Santalum Album (Sandalwood) Oil", "8006-87-9"),
    ("Vetiveria Zizanoides (Vetiver) Oil", "8016-96-4"),
    ("Cananga Odorata (Ylang Ylang) Flower Oil", "8006-81-3"),
    ("Salvia Sclarea (Clary Sage) Oil", "8016-63-5"),
    ("Thymus Vulgaris (Thyme) Flower/Leaf Oil", "8007-46-3"),
    ("Juniperus Virginiana (Cedarwood) Oil", "8000-27-9"),
]

_NON_VEGAN = [
    "Lanolin", "Beeswax", "Honey", "Carmine (CI 75470)", "Hydrolyzed Keratin",
    "Hydrolyzed Collagen", "Elastin", "Silk (Sericin)", "Shellac",
    "Guanine (Pearl Essence)", "Squalene", "Tallow/Sodium Tallowate",
    "Casein", "Lactose", "Cholesterol", "Vitamin D3", "Placenta Extract",
    "Ambergris", "Castoreum", "Musk",
]

_AMBIGUOUS = [
    "Glycerin", "Stearic Acid", "Lecithin", "Squalane",
    "Hyaluronic Acid/Sodium Hyaluronate", "Allantoin", "Vitamin A", "Panthenol",
]

_EXTRA_CLEAN = [
    ("Octocrylene", "prohibited", None),
    ("BHA", "prohibited", None),
    ("Hydroquinone", "prohibited", None),
    ("Triclosan", "prohibited", None),
    ("Coal Tar", "prohibited", None),
    ("Carbon Black", "prohibited", None),
    ("Resorcinol", "prohibited", None),
    ("Lead Acetate", "prohibited", None),
    ("Mercury", "prohibited", "<1 ppm"),
    ("Methylchloroisothiazolinone", "prohibited", None),
    ("Methylisothiazolinone", "prohibited", None),
    ("Styrene", "prohibited", None),
    ("Talc", "restricted", "asbestos-free only"),
    ("Synthetic Fragrance", "restricted", "disclosed, <1%, no prohibited ingredients"),
    ("1,4-Dioxane", "restricted", "<=10 ppm rinse-off / <=3 ppm leave-on"),
    ("Benzene", "prohibited", "<0.001%"),
    ("PFAS", "prohibited", None),
    ("Cyclotetrasiloxane (D4)", "prohibited", None),
    ("Cyclohexasiloxane (D6)", "prohibited", None),
    ("EDTA", "prohibited", None),
]


def _build_standards() -> Dict[str, Standard]:
    """Build the shipped reference standards."""
    # --- Clean at Sephora v4 ---
    clean_rules = [
        StandardRule(rule="sulfates (SLS, SLES)", type="prohibited", limit=None),
        StandardRule(rule="parabens (methyl-, propyl-, butyl-, isobutyl-)", type="prohibited", limit=None),
        StandardRule(rule="formaldehyde and formaldehyde releasers", type="prohibited", limit=None),
        StandardRule(rule="phthalates (DBP, DEHP, DEP)", type="prohibited", limit=None),
        StandardRule(rule="mineral oil and derivatives", type="prohibited", limit=None),
        StandardRule(rule="retinyl palmitate", type="prohibited", limit=None),
        StandardRule(rule="oxybenzone and benzophenones", type="prohibited", limit=None),
        StandardRule(rule="octinoxate", type="prohibited", limit=None),
        StandardRule(rule="octocrylene", type="prohibited", limit=None),
        StandardRule(rule="coal tar", type="prohibited", limit=None),
        StandardRule(rule="hydroquinone", type="prohibited", limit=None),
        StandardRule(rule="triclosan/triclocarban", type="prohibited", limit=None),
        StandardRule(rule="BHA", type="prohibited", limit=None),
        StandardRule(rule="BHT", type="restricted", limit="<0.1%"),
        StandardRule(rule="ethanolamines (DEA, TEA, MEA, ETA)", type="prohibited", limit=None),
        StandardRule(rule="toluene", type="prohibited", limit=None),
        StandardRule(rule="resorcinol", type="prohibited", limit=None),
        StandardRule(rule="carbon black", type="prohibited", limit=None),
        StandardRule(rule="butoxyethanol", type="prohibited", limit=None),
        StandardRule(rule="methyl cellosolve/methoxyethanol", type="prohibited", limit=None),
        StandardRule(rule="lead/lead acetate", type="prohibited", limit="impurity caps"),
        StandardRule(rule="mercury", type="prohibited", limit="<1 ppm"),
        StandardRule(rule="MI/MCI", type="prohibited", limit=None),
        StandardRule(rule="styrene", type="prohibited", limit=None),
        StandardRule(rule="acrylamide/polyacrylamide", type="restricted", limit="impurity caps"),
        StandardRule(rule="phenoxyethanol", type="restricted", limit="<=1%"),
        StandardRule(rule="talc", type="restricted", limit="asbestos-free only"),
        StandardRule(rule="synthetic fragrance", type="restricted", limit="disclosed, <1%, no prohibited ingredients"),
        StandardRule(rule="1,4-dioxane", type="restricted", limit="<=10 ppm rinse-off / <=3 ppm leave-on"),
        StandardRule(rule="EDTA and derivatives", type="prohibited", limit=None),
        StandardRule(rule="benzene", type="prohibited", limit="<0.001%"),
        StandardRule(rule="PFAS", type="prohibited", limit=None),
        StandardRule(rule="cyclic silicones D4/D5/D6", type="prohibited", limit=None),
        StandardRule(rule="nitromusks/polycyclic musks", type="prohibited", limit=None),
        StandardRule(rule="aluminum salts", type="prohibited", limit=None),
        StandardRule(rule="acrylates", type="prohibited", limit=None),
        StandardRule(rule="nanoparticles (EU definition)", type="restricted", limit=None),
    ]
    clean_ingredients = []
    for ing in _build_ingredients().values():
        if ing.clean_status in ("prohibited", "restricted"):
            clean_ingredients.append(StandardIngredient(
                inci_name=ing.inci_name,
                clean_status=ing.clean_status,
                clean_restriction=ing.clean_restriction,
                note=ing.clean_restriction,
            ))
    for name, status, restr in _EXTRA_CLEAN:
        clean_ingredients.append(StandardIngredient(inci_name=name, clean_status=status, clean_restriction=restr, note=restr))

    # --- EU fragrance allergens ---
    allergen_ingredients = [
        StandardIngredient(
            inci_name=name,
            clean_status="allergen",
            allergen_name=name,
            allergen_cas=cas,
            category="allergen",
            note="EU Annex III fragrance allergen; declaration threshold >0.001% leave-on / >0.01% rinse-off",
        )
        for name, cas in _EU_ALLERGENS
    ]
    allergen_rules = [
        StandardRule(rule="original 26 allergens", type="declaration", limit=">0.001% leave-on / >0.01% rinse-off"),
        StandardRule(rule="new allergens added by Reg (EU) 2023/1545", type="declaration", limit=">0.001% leave-on / >0.01% rinse-off"),
    ]

    # --- Vegan rule ---
    vegan_ingredients = [
        StandardIngredient(inci_name=n, category="non_vegan", clean_status="non_vegan",
                           note="animal-derived; fails vegan claim") for n in _NON_VEGAN
    ] + [
        StandardIngredient(inci_name=n, category="ambiguous", clean_status="ambiguous",
                           note="dual-source ingredient; verify with manufacturer (WARN)") for n in _AMBIGUOUS
    ]
    vegan_rules = [
        StandardRule(rule="non_vegan ingredients", type="fail", limit=None),
        StandardRule(rule="ambiguous dual-source ingredients", type="warn", limit="verify with manufacturer"),
    ]

    # --- Fragrance-free standards ---
    strict_rules = [
        StandardRule(rule="Fragrance/Parfum present", type="fail", limit=None),
        StandardRule(rule="essential oils present", type="fail", limit=None),
        StandardRule(rule="EU Annex III fragrance allergens present", type="fail", limit=None),
        StandardRule(rule="masking fragrance on unscented-labeled product", type="warn", limit=None),
        StandardRule(rule="perfuming function on non-fragrance ingredient", type="note", limit="does not fail the claim"),
    ]
    relaxed_rules = [
        StandardRule(rule="Fragrance/Parfum present", type="fail", limit=None),
        StandardRule(rule="EU Annex III fragrance allergens present", type="fail", limit=None),
        StandardRule(rule="essential oils present", type="allow", limit="allowed under relaxed standard"),
        StandardRule(rule="masking fragrance on unscented-labeled product", type="warn", limit=None),
        StandardRule(rule="perfuming function on non-fragrance ingredient", type="note", limit="does not fail the claim"),
    ]

    return {
        "clean_at_sephora_v4": Standard(standard="clean_at_sephora_v4", rules=clean_rules, ingredients=clean_ingredients),
        "eu_fragrance_allergens": Standard(standard="eu_fragrance_allergens", rules=allergen_rules, ingredients=allergen_ingredients),
        "vegan_rule": Standard(standard="vegan_rule", rules=vegan_rules, ingredients=vegan_ingredients),
        "fragrance_free_strict": Standard(standard="fragrance_free_strict", rules=strict_rules, ingredients=[]),
        "fragrance_free_relaxed": Standard(standard="fragrance_free_relaxed", rules=relaxed_rules, ingredients=[]),
    }


class InciDeskScenario(BaseModel):
    """Top-level scenario model holding the complete InciDesk state."""
    analyst: Analyst = Field(default_factory=Analyst, description="Analyst budget and score state")
    ingredients: Dict[int, Ingredient] = Field(default_factory=_build_ingredients, description="Ingredient master, keyed by ingredient id")
    trade_names: Dict[str, TradeName] = Field(default_factory=_build_trade_names, description="Trade-name resolution catalog, keyed by trade name")
    brands: Dict[str, Brand] = Field(default_factory=_build_brands, description="Brand registry, keyed by brand name")
    products: Dict[str, Product] = Field(default_factory=_build_products, description="Submitted products, keyed by product id")
    standards: Dict[str, Standard] = Field(default_factory=_build_standards, description="Shipped reference standards, keyed by standard name")
    resolved_trade_names: List[str] = Field(default=[], description="Trade names the analyst has resolved this session")
    reports: Dict[int, VerificationReport] = Field(default={}, description="Generated verification reports, keyed by report id")
    lookup_log: Dict[str, List[LookupLogEntry]] = Field(default={}, description="Recorded paid lookups, keyed by product id")
    missed_products: List[str] = Field(default=[], description="Products that missed their deadline while undecided")
    next_report_id: int = Field(default=1, ge=1, description="Next verification report id to assign")


DATABASE_SCHEMA = [
    Ingredient,
    ProductIngredient,
    TradeNameComponent,
    TradeName,
    HazardIngredientRow,
    HazardReport,
    PerIngredientFinding,
    ClaimVerdict,
    VerificationReport,
    Analyst,
    Brand,
    LookupLogEntry,
    StandardRule,
    StandardIngredient,
    Standard,
    Product,
    InciDeskScenario,
]


# =====================================================================
# Environment class
# =====================================================================

class InciDesk:
    """InciDesk cosmetic claims-verification environment."""

    _CATEGORIES = [
        "cancer", "developmental_reproductive", "endocrine_disruption",
        "allergies_immunotoxicity", "neurotoxicity", "use_restrictions",
        "organ_system", "cellular", "multiple_exposure", "mutations",
        "persistence", "ecotoxicity", "occupational", "irritation", "contamination",
    ]

    _WEIGHTS = {
        "cancer": 1.0,
        "developmental_reproductive": 1.0,
        "endocrine_disruption": 1.0,
        "allergies_immunotoxicity": 1.0,
        "neurotoxicity": 1.0,
        "use_restrictions": 0.9,
        "organ_system": 0.5,
        "cellular": 0.3,
        "multiple_exposure": 0.3,
        "mutations": 0.3,
        "persistence": 0.3,
        "ecotoxicity": 0.2,
        "occupational": 0.2,
        "irritation": 0.1,
        "contamination": 0.1,
    }

    _DATA_ORDER = ["none", "limited", "fair", "good", "robust"]

    _MARKETING = {
        "organic", "wildcrafted", "cold pressed", "infused", "natural",
        "vegan", "cruelty free", "fragrance free", "paraben free",
        "sulfate free", "hypoallergenic", "dermatologist tested",
        "cold-pressed", "clean",
    }

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = InciDeskScenario(**config)
        self._name_index: Dict[str, int] = {}
        self._common_names: Dict[str, int] = {}
        self._typos: Dict[str, int] = {}
        self._trade_name_norms: Dict[str, str] = {}
        self._build_indexes()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _norm(value: str) -> str:
        return " ".join(value.lower().split())

    @staticmethod
    def _product_key(pid: str):
        if pid.startswith("P") and pid[1:].isdigit():
            return int(pid[1:])
        return pid

    @staticmethod
    def _rating_out(value: Optional[str]):
        if value is None:
            return None
        if value.isdigit():
            return int(value)
        return value

    def _ingredient_by_name(self, name: str) -> Optional[Ingredient]:
        ing_id = self._name_index.get(self._norm(name))
        if ing_id is not None:
            return self.config.ingredients.get(ing_id)
        return None

    def _trade_name_by_norm(self, name: str) -> Optional[TradeName]:
        key = self._norm(name)
        if key in self._trade_name_norms:
            return self.config.trade_names.get(self._trade_name_norms[key])
        return None

    def _build_indexes(self) -> None:
        for ing in self.config.ingredients.values():
            self._name_index[self._norm(ing.inci_name)] = ing.id
            for alias in ing.also_called:
                self._name_index[self._norm(alias)] = ing.id

        def _id(name: str) -> Optional[int]:
            ing = self._ingredient_by_name(name)
            return ing.id if ing is not None else None

        self._common_names = {
            "vitamin e": _id("Tocopherol"),
            "vitamin b3": _id("Niacinamide"),
            "vitamin c": _id("Ascorbic Acid"),
            "aloe vera juice": _id("Aloe Barbadensis Leaf Juice"),
            "lavender oil": _id("Lavandula Angustifolia (Lavender) Oil"),
            "castor oil": _id("Ricinus Communis (Castor) Seed Oil"),
            "cocoa butter": _id("Theobroma Cacao (Cocoa) Seed Butter"),
            "hyaluronic acid": _id("Sodium Hyaluronate"),
        }
        self._typos = {
            "glycerine": _id("Glycerin"),
            "phenoxyethenol": _id("Phenoxyethanol"),
            "isopropyl myristrate": _id("Isopropyl Myristate"),
            "tocopherols": _id("Tocopherol"),
        }
        self._trade_name_norms = {self._norm(name): name for name in self.config.trade_names}

    def _match_token(self, token: str):
        """Return (ingredient, confidence, source_note) for a raw token."""
        t = token.strip()
        candidates = [t]
        if "/" in t:
            candidates.extend([p.strip() for p in t.split("/") if p.strip()])
        stripped = re.sub(r"\s*\(.*?\)\s*", " ", t).strip()
        if stripped and stripped != t:
            candidates.append(stripped)
            if "/" in stripped:
                candidates.extend([p.strip() for p in stripped.split("/") if p.strip()])

        for cand in candidates:
            n = self._norm(cand)
            if n in self._name_index:
                ing = self.config.ingredients[self._name_index[n]]
                note = None
                if self._norm(ing.inci_name) != n:
                    note = "synonym matched"
                return ing, "exact", note

        n = self._norm(t)
        if n in self._common_names and self._common_names[n] is not None:
            ing = self.config.ingredients[self._common_names[n]]
            return ing, "fuzzy", f"non-INCI common name '{t}' resolved to {ing.inci_name}"
        if n in self._typos and self._typos[n] is not None:
            ing = self.config.ingredients[self._typos[n]]
            return ing, "fuzzy", f"misspelling corrected: '{t}' → {ing.inci_name}"
        if stripped and stripped != t:
            ns = self._norm(stripped)
            if ns in self._common_names and self._common_names[ns] is not None:
                ing = self.config.ingredients[self._common_names[ns]]
                return ing, "fuzzy", f"non-INCI common name '{t}' resolved to {ing.inci_name}"
            if ns in self._typos and self._typos[ns] is not None:
                ing = self.config.ingredients[self._typos[ns]]
                return ing, "fuzzy", f"misspelling corrected: '{t}' → {ing.inci_name}"
        if self._norm(t) in self._trade_name_norms:
            return None, "trade_name", None
        return None, "unmatched", None

    def _parse_raw_inci(self, raw_text: str):
        """Split raw INCI text into ProductIngredient rows and warnings."""
        tokens = [t.strip() for t in raw_text.split(",")]
        ingredients: List[ProductIngredient] = []
        warnings: List[str] = []
        seen_ids: List[int] = []
        water_pos = None
        position = 0
        for token in tokens:
            if not token:
                continue
            low = token.lower()
            if low.startswith("may contain"):
                warnings.append("may contain line excluded from ingredient list")
                break
            if low in self._MARKETING:
                warnings.append(f"marketing adjective present: '{token}'")
                continue
            position += 1
            ing, confidence, note = self._match_token(token)
            resolved_name = ing.inci_name if ing is not None else None
            ingredient_id = ing.id if ing is not None else None
            if confidence == "trade_name":
                note = f"trade name unresolved: '{token}' — resolve with resolve_trade_name"
                warnings.append(f"trade name unresolved: '{token}' — resolve with resolve_trade_name")
            elif confidence == "unmatched":
                note = "not in any database"
            if confidence in ("exact", "fuzzy") and ingredient_id is not None:
                if ingredient_id in seen_ids:
                    warnings.append(f"duplicate ingredient '{resolved_name}'")
                seen_ids.append(ingredient_id)
                if resolved_name == "Water (Aqua)" and water_pos is None:
                    water_pos = position
            ingredients.append(ProductIngredient(
                position=position,
                declared_as=token,
                resolved_name=resolved_name,
                ingredient_id=ingredient_id,
                confidence=confidence,
                source_note=note,
            ))
        if water_pos is not None and water_pos > 1 and ingredients:
            warnings.append(f"impossible order: '{ingredients[0].declared_as}' listed before Water (Aqua)")
        for pi in ingredients:
            if pi.ingredient_id is not None:
                ing = self.config.ingredients.get(pi.ingredient_id)
                if ing is not None and ing.is_essential_oil:
                    warnings.append("essential oil present — verify fragrance-free claim under strict standard")
                    break
        return ingredients, warnings

    def _effective_rows(self, product: Product, resolved_all: bool = False):
        """Return deduplicated (name, Ingredient, via_trade_name) rows for a product."""
        rows = []
        seen: List[int] = []
        for pi in product.parsed_ingredients:
            if pi.confidence == "trade_name":
                resolved = resolved_all or (pi.declared_as in self.config.resolved_trade_names)
                if resolved:
                    tn = self._trade_name_by_norm(pi.declared_as)
                    if tn is not None:
                        for comp in tn.components:
                            ing = self._ingredient_by_name(comp.inci_name)
                            if ing is not None and ing.id not in seen:
                                seen.append(ing.id)
                                rows.append((ing.inci_name, ing, True))
                continue
            if pi.ingredient_id is not None:
                ing = self.config.ingredients.get(pi.ingredient_id)
                if ing is not None and ing.id not in seen:
                    seen.append(ing.id)
                    rows.append((ing.inci_name, ing, False))
        return rows

    def _default_standard(self, claim: str) -> Optional[str]:
        defaults = {
            "clean": "clean_at_sephora_v4",
            "vegan": "vegan_rule",
            "fragrance_free": "fragrance_free_strict",
        }
        return defaults.get(claim)

    def _resolve_claim_standard(self, claim: str, standard: Optional[str]) -> Optional[str]:
        if claim not in {"clean", "vegan", "fragrance_free", "cruelty_free", "non_comedogenic"}:
            return None
        if standard is None:
            return self._default_standard(claim)
        if claim == "fragrance_free" and standard in {"fragrance_free_strict", "fragrance_free_relaxed"}:
            return standard
        if claim == "clean" and standard == "clean_at_sephora_v4":
            return standard
        if claim == "vegan" and standard == "vegan_rule":
            return standard
        return None

    def _claim_verdict(self, product: Product, claim: str, standard: Optional[str], resolved_all: bool = False) -> ClaimVerdict:
        rows = self._effective_rows(product, resolved_all)
        evidence: List[str] = []
        affected: List[str] = []
        has_fail = False
        has_warn = False

        if claim == "clean":
            for name, ing, via in rows:
                if ing.clean_status == "prohibited":
                    has_fail = True
                    if name not in affected:
                        affected.append(name)
                    evidence.append(f"{name} is prohibited under the clean standard (formulated-without list)")
                elif ing.clean_status == "restricted":
                    has_warn = True
                    if name not in affected:
                        affected.append(name)
                    evidence.append(f"{name} is restricted under the clean standard ({ing.clean_restriction or 'within limit'}); within limit → WARN")
                if ing.is_fragrance:
                    has_fail = True
                    if name not in affected:
                        affected.append(name)
                    evidence.append(f"{name} is an undisclosed synthetic fragrance; prohibited under the clean standard unless disclosed")
                if "ethoxylated" in ing.category_tags:
                    has_warn = True
                    if name not in affected:
                        affected.append(name)
                    evidence.append(f"{name} is ethoxylated; 1,4-dioxane impurity caps apply (≤10 ppm rinse-off, ≤3 ppm leave-on)")

        elif claim == "vegan":
            for name, ing, via in rows:
                if ing.vegan_status == "non_vegan":
                    has_fail = True
                    if name not in affected:
                        affected.append(name)
                    evidence.append(f"{name} is animal-derived ({ing.origin}); non-vegan per PETA animal-ingredients list")
                elif ing.vegan_status == "ambiguous":
                    has_warn = True
                    if name not in affected:
                        affected.append(name)
                    evidence.append(f"{name} is a dual-source ingredient (can be animal, plant, or synthetic); verify with manufacturer")

        elif claim == "fragrance_free":
            strict = standard == "fragrance_free_strict"
            for name, ing, via in rows:
                if ing.is_fragrance:
                    has_fail = True
                    if name not in affected:
                        affected.append(name)
                    evidence.append(f"{name} is a fragrance ingredient; 'fragrance-free' means no fragrance ingredients added (FDA)")
                    if "unscented" in product.name.lower():
                        evidence.append("Product is labeled 'unscented' but contains fragrance — masking fragrance present (WARN)")
                        has_warn = True
                elif ing.fragrance_allergen:
                    has_fail = True
                    if name not in affected:
                        affected.append(name)
                    evidence.append(f"{name} is an EU Annex III fragrance allergen ({ing.allergen_name}); declaration threshold >0.001% leave-on")
                elif ing.is_essential_oil:
                    if strict:
                        has_fail = True
                        if name not in affected:
                            affected.append(name)
                        evidence.append(f"Essential oil {name} is present (perfuming function); INCIDecoder treats 'fragrance & essential oil free' as the real claim")
                        if ing.allergen_note:
                            evidence.append(ing.allergen_note)
                    else:
                        evidence.append(f"Essential oil {name} is present; allowed under fragrance_free_relaxed")

        elif claim == "cruelty_free":
            brand = self.config.brands.get(product.brand)
            if brand is None:
                has_warn = True
                evidence.append(f"No brand registry data for '{product.brand}'; cannot verify cruelty-free (WARN)")
            elif brand.animal_testing_policy == "never" and any(c in ("leaping_bunny", "peta") for c in brand.certifications):
                evidence.append(f"{product.brand} has animal-testing policy 'never' and certification {', '.join(brand.certifications)}")
            elif brand.animal_testing_policy == "unknown":
                has_warn = True
                affected.append(product.brand)
                evidence.append(f"{product.brand} has an unknown animal-testing policy; cannot verify cruelty-free (WARN)")
            elif brand.animal_testing_policy == "current":
                has_fail = True
                affected.append(product.brand)
                evidence.append(f"{product.brand} currently conducts animal testing; fails cruelty-free claim")

        elif claim == "non_comedogenic":
            for name, ing, via in rows:
                com = ing.inci_comedogenicity
                if com is not None and com.strip() != "":
                    nums = [int(x) for x in re.findall(r"\d+", com)]
                    if nums and max(nums) >= 3:
                        has_fail = True
                        if name not in affected:
                            affected.append(name)
                        evidence.append(f"{name} has comedogenicity rating {com} (≥3); rated comedogenic by INCIDecoder")
                else:
                    if any(f in ("emollient", "occlusive") for f in ing.functions):
                        has_warn = True
                        if name not in affected:
                            affected.append(name)
                        evidence.append(f"{name} has no comedogenicity data but has {', '.join(ing.functions)} function; untested oils caveat (WARN)")

        verdict = "FAIL" if has_fail else ("WARN" if has_warn else "PASS")
        return ClaimVerdict(claim=claim, standard=standard, verdict=verdict, evidence=evidence, affected_ingredients=affected)

    def _vegan_note(self, ing: Ingredient) -> str:
        if ing.vegan_status == "non_vegan":
            return f"{ing.inci_name} is animal-derived ({ing.origin}); non-vegan per PETA/Vegan Society"
        if ing.vegan_status == "ambiguous":
            return f"{ing.inci_name} can be animal, plant, or synthetic — ambiguous; verify with manufacturer"
        return f"{ing.inci_name} is {ing.origin}-derived; vegan"

    def _allergen_note(self, ing: Ingredient) -> str:
        if ing.fragrance_allergen:
            return f"{ing.allergen_name or ing.inci_name} is an EU Annex III fragrance allergen; declaration threshold >0.001% leave-on / >0.01% rinse-off"
        return "not listed as an EU Annex III fragrance allergen"

    def _lookup_record(self, ing: Ingredient, database: str) -> dict:
        if database == "ewg":
            return {
                "matched": True,
                "hazard_score": ing.ewg_hazard_score,
                "data_availability": ing.ewg_data_availability,
                "concerns": list(ing.ewg_concerns),
                "also_called": list(ing.also_called),
                "cas_number": ing.cas_number,
            }
        if database == "incidecoder":
            return {
                "matched": True,
                "ingredient": {
                    "resolved_name": ing.inci_name,
                    "also_called": list(ing.also_called),
                    "cas_number": ing.cas_number,
                    "ec_number": ing.ec_number,
                    "ph_eur_name": ing.ph_eur_name,
                    "iupac_name": ing.iupac_name,
                    "functions": list(ing.functions),
                    "irritancy": self._rating_out(ing.inci_irritancy),
                    "comedogenicity": self._rating_out(ing.inci_comedogenicity),
                    "id_rating": ing.inci_id_rating,
                },
            }
        if database == "cosing":
            return {
                "matched": True,
                "cosing_function": ing.cosing_function,
                "annex": ing.cosing_annex,
                "restriction": ing.cosing_restriction,
                "description": ing.cosing_function,
                "cas_number": ing.cas_number,
                "ec_number": ing.ec_number,
            }
        if database == "cir":
            return {
                "matched": True,
                "cir_conclusion": ing.cir_conclusion,
                "report_ref": f"CIR Expert Panel — {ing.cir_conclusion.replace('_', ' ')}",
            }
        if database == "vegan":
            return {
                "matched": True,
                "origin": ing.origin,
                "vegan_status": ing.vegan_status,
                "note": self._vegan_note(ing),
            }
        if database == "allergen":
            return {
                "matched": True,
                "fragrance_allergen": ing.fragrance_allergen or ing.is_essential_oil,
                "allergen_name": ing.allergen_name,
                "allergen_cas": ing.allergen_cas,
                "note": ing.allergen_note or self._allergen_note(ing),
            }
        if database == "clean":
            if ing.clean_status is None:
                return {"matched": True, "clean_status": None, "clean_restriction": None, "note": "not listed under clean standard"}
            note = ing.clean_restriction or ("prohibited under clean standard" if ing.clean_status == "prohibited" else "restricted under clean standard")
            return {"matched": True, "clean_status": ing.clean_status, "clean_restriction": ing.clean_restriction, "note": note}
        return {"matched": False}

    def _find_parsed_ingredient(self, product: Product, ref: str) -> Optional[ProductIngredient]:
        ref_s = str(ref).strip()
        if ref_s.isdigit():
            pos = int(ref_s)
            for pi in product.parsed_ingredients:
                if pi.position == pos:
                    return pi
            return None
        rn = self._norm(ref_s)
        for pi in product.parsed_ingredients:
            if pi.resolved_name and self._norm(pi.resolved_name) == rn:
                return pi
            if self._norm(pi.declared_as) == rn:
                return pi
        return None

    def _hazard_report(self, product: Product, resolved_all: bool = False) -> HazardReport:
        rows = self._effective_rows(product, resolved_all)
        category_scores: Dict[str, float] = {}
        raw = 0.0
        for cat in self._CATEGORIES:
            scores = []
            for name, ing, via in rows:
                if cat in ing.ewg_concerns:
                    scores.append(float(min(100, ing.ewg_hazard_score * 10)))
                else:
                    scores.append(0.0)
            if scores:
                mx = max(scores)
                if len(scores) == 1:
                    cs = mx
                else:
                    cs = mx + (sum(scores) - mx) / (len(scores) - 1)
            else:
                cs = 0.0
            category_scores[cat] = round(cs * self._WEIGHTS[cat], 4)
            raw += cs * self._WEIGHTS[cat]
        hazard = int(min(10, max(1, round(1 + 9 * raw / 500.0))))
        data = "none"
        if rows:
            worst = min(self._DATA_ORDER.index(ing.ewg_data_availability) for name, ing, via in rows)
            data = self._DATA_ORDER[worst]
        ingredient_rows = [
            HazardIngredientRow(
                ingredient_id=ing.id,
                name=name,
                hazard_score=ing.ewg_hazard_score,
                data_availability=ing.ewg_data_availability,
                concerns=list(ing.ewg_concerns),
            )
            for name, ing, via in rows
        ]
        return HazardReport(
            product_hazard_score=hazard,
            product_data_availability=data,
            category_scores=category_scores,
            ingredient_rows=ingredient_rows,
        )

    def _finding_for(self, ing: Ingredient) -> PerIngredientFinding:
        fragrance_hit = None
        if ing.is_fragrance:
            fragrance_hit = "fragrance"
        elif ing.is_essential_oil:
            fragrance_hit = "essential_oil"
        elif ing.fragrance_allergen:
            fragrance_hit = "allergen"
        clean_hit = ing.clean_status if ing.clean_status in ("prohibited", "restricted") else None
        vegan_hit = ing.vegan_status if ing.vegan_status != "vegan" else None
        return PerIngredientFinding(
            ingredient=ing.inci_name,
            hazard=ing.ewg_hazard_score,
            data=ing.ewg_data_availability,
            clean_hit=clean_hit,
            vegan_hit=vegan_hit,
            fragrance_hit=fragrance_hit,
            allergen=ing.allergen_name,
        )

    def _build_findings(self, product: Product) -> List[PerIngredientFinding]:
        findings: List[PerIngredientFinding] = []
        for pi in product.parsed_ingredients:
            if pi.confidence == "trade_name":
                if pi.declared_as in self.config.resolved_trade_names:
                    tn = self._trade_name_by_norm(pi.declared_as)
                    if tn is not None:
                        for comp in tn.components:
                            ing = self._ingredient_by_name(comp.inci_name)
                            if ing is not None:
                                findings.append(self._finding_for(ing))
                continue
            if pi.ingredient_id is not None:
                ing = self.config.ingredients.get(pi.ingredient_id)
                if ing is not None:
                    findings.append(self._finding_for(ing))
        return findings

    def _certification_result(self, product: Product, verdicts: Dict[str, ClaimVerdict], resolved_all: bool = False):
        fails = [c for c, v in verdicts.items() if v.verdict == "FAIL"]
        warns = [c for c, v in verdicts.items() if v.verdict == "WARN"]
        if fails:
            return "not_certifiable", "reject"
        if len(warns) > 1:
            return "not_certifiable", "reject"
        if "clean" in product.claimed_attributes:
            if resolved_all:
                hr = self._hazard_report(product, resolved_all=True)
            else:
                hr = product.hazard_report
            if hr is None:
                return "not_certifiable", "needs_documentation"
            if hr.product_hazard_score > 3 or hr.product_data_availability not in ("fair", "good", "robust"):
                return "not_certifiable", "reject"
        return "certifiable", "certify"

    def _ground_truth_certifiable(self, product: Product) -> bool:
        verdicts = {}
        for claim in product.claimed_attributes:
            verdicts[claim] = self._claim_verdict(product, claim, self._default_standard(claim), resolved_all=True)
        overall, _ = self._certification_result(product, verdicts, resolved_all=True)
        return overall == "certifiable"

    # ------------------------------------------------------------------
    # Agent tools
    # ------------------------------------------------------------------

    @tool
    def list_products(self) -> dict:
        """List every product with its claims, deadlines, and certification status.

        Args:
            None.

        Returns:
            Dictionary with the current day, remaining lookup credits, and the
            product dashboard rows.
        """
        products = []
        for pid in sorted(self.config.products, key=self._product_key):
            p = self.config.products[pid]
            products.append({
                "id": p.id,
                "name": p.name,
                "brand": p.brand,
                "category": p.category,
                "claimed_attributes": list(p.claimed_attributes),
                "submission_day": p.submission_day,
                "deadline_day": p.deadline_day,
                "certification_status": p.certification_status,
            })
        return {
            "day": self.config.analyst.day,
            "lookup_credits_remaining": self.config.analyst.lookup_credits,
            "products": products,
        }

    @tool
    def parse_inci(self, product_id: str) -> dict:
        """Parse and normalize a product's raw INCI list (free, cached).

        Args:
            product_id: Product code, e.g. P3.

        Returns:
            Dictionary with product_id, parsed ingredient rows, and warnings.
            Refuses with error for unknown products.
        """
        product = self.config.products.get(product_id)
        if product is None:
            return {"error": "unknown product"}
        if product.parsed_ingredients:
            return {
                "product_id": product_id,
                "ingredients": [pi.model_dump() for pi in product.parsed_ingredients],
                "warnings": list(product.parse_warnings),
            }
        ingredients, warnings = self._parse_raw_inci(product.raw_inci_text)
        product.parsed_ingredients = ingredients
        product.parse_warnings = warnings
        return {
            "product_id": product_id,
            "ingredients": [pi.model_dump() for pi in ingredients],
            "warnings": warnings,
        }

    @tool
    def lookup_ingredient(self, product_id: str, ingredient_ref: str, database: str) -> dict:
        """Look up one parsed ingredient in a reference database (1 credit).

        Args:
            product_id: Product code, e.g. P3.
            ingredient_ref: 1-based ingredient position or resolved INCI name,
                accepted as integer or string.
            database: One of ewg, incidecoder, cosing, cir, vegan, allergen, clean.

        Returns:
            The database record, or matched false when the ingredient is unknown.
            Refuses with error for unknown products, unparsed products, unknown
            databases, or insufficient credits.
        """
        product = self.config.products.get(product_id)
        if product is None:
            return {"error": "unknown product"}
        if not product.parsed_ingredients:
            return {"error": "product not parsed"}
        if database not in {"ewg", "incidecoder", "cosing", "cir", "vegan", "allergen", "clean"}:
            return {"error": f"unknown database: {database}"}
        if self.config.analyst.lookup_credits < 1:
            return {"error": "insufficient credits"}
        pi = self._find_parsed_ingredient(product, ingredient_ref)
        if pi is None or pi.ingredient_id is None:
            self.config.analyst.lookup_credits -= 1
            return {"matched": False}
        ing = self.config.ingredients[pi.ingredient_id]
        self.config.analyst.lookup_credits -= 1
        record = self._lookup_record(ing, database)
        log = self.config.lookup_log.setdefault(product_id, [])
        log.append(LookupLogEntry(
            product_id=product_id,
            database=database,
            ingredient_ref=str(ingredient_ref),
            matched=True,
            note=ing.inci_name,
        ))
        return record

    @tool
    def resolve_trade_name(self, name: str) -> dict:
        """Resolve a trade name into its INCI components (1 credit).

        Args:
            name: Trade name as printed, e.g. Germall 115.

        Returns:
            Dictionary with matched flag, trade name, components, and note, or
            matched false when the name is not in the catalog. Refuses with
            error when credits are insufficient.
        """
        if self.config.analyst.lookup_credits < 1:
            return {"error": "insufficient credits"}
        tn = self._trade_name_by_norm(name)
        if tn is None:
            self.config.analyst.lookup_credits -= 1
            return {"matched": False}
        self.config.analyst.lookup_credits -= 1
        if tn.name not in self.config.resolved_trade_names:
            self.config.resolved_trade_names.append(tn.name)
        return {
            "matched": True,
            "trade_name": tn.name,
            "components": [c.model_dump() for c in tn.components],
            "note": tn.note,
        }

    @tool
    def get_standard(self, standard: str) -> dict:
        """Return a complete shipped reference standard (free).

        Args:
            standard: Name of the reference standard: clean_at_sephora_v4,
                eu_fragrance_allergens, vegan_rule, fragrance_free_strict, or
                fragrance_free_relaxed.

        Returns:
            Dictionary with standard name, rules, and ingredient rows.
        """
        std = self.config.standards.get(standard)
        if std is None:
            return {"error": f"unknown standard: {standard}"}
        return std.model_dump()

    @tool
    def check_claim(self, product_id: str, claim: str, standard: Optional[str] = None) -> dict:
        """Check one product claim against a standard (2 credits).

        Args:
            product_id: Product code, e.g. P3.
            claim: One of clean, vegan, fragrance_free, cruelty_free, non_comedogenic.
            standard: Optional override standard; default selected by claim.

        Returns:
            A ClaimVerdict with per-ingredient evidence. Refuses with error when
            the product is not parsed or credits are insufficient.
        """
        product = self.config.products.get(product_id)
        if product is None:
            return {"error": "unknown product"}
        if not product.parsed_ingredients:
            return {"error": "product not parsed"}
        if claim not in {"clean", "vegan", "fragrance_free", "cruelty_free", "non_comedogenic"}:
            return {"error": f"unknown claim: {claim}"}
        std = self._resolve_claim_standard(claim, standard)
        if standard is not None and std is None:
            return {"error": f"unknown standard: {standard}"}
        if self.config.analyst.lookup_credits < 2:
            return {"error": "insufficient credits"}
        verdict = self._claim_verdict(product, claim, std, resolved_all=False)
        if claim not in product.claimed_attributes:
            verdict.evidence.append(f"WARNING: claim '{claim}' is not among this product's claimed attributes")
        self.config.analyst.lookup_credits -= 2
        product.claim_results[claim] = verdict
        return verdict.model_dump()

    @tool
    def get_product_hazard_report(self, product_id: str) -> dict:
        """Compute the EWG-style product hazard report (2 credits).

        Args:
            product_id: Product code, e.g. P10.

        Returns:
            A HazardReport with product hazard score, data availability,
            category scores, and ingredient rows. Refuses with error when the
            product is not parsed or credits are insufficient.
        """
        product = self.config.products.get(product_id)
        if product is None:
            return {"error": "unknown product"}
        if not product.parsed_ingredients:
            return {"error": "product not parsed"}
        if self.config.analyst.lookup_credits < 2:
            return {"error": "insufficient credits"}
        self.config.analyst.lookup_credits -= 2
        hr = self._hazard_report(product, resolved_all=False)
        product.hazard_report = hr
        return hr.model_dump()

    @tool
    def generate_report(self, product_id: str) -> dict:
        """Generate a VerificationReport from all gathered evidence (1 credit).

        Args:
            product_id: Product code, e.g. P10.

        Returns:
            A VerificationReport with per-ingredient findings, claim verdicts,
            warnings, overall verdict, and recommendation. Refuses with error
            when the product is not parsed or credits are insufficient.
        """
        product = self.config.products.get(product_id)
        if product is None:
            return {"error": "unknown product"}
        if not product.parsed_ingredients:
            return {"error": "product not parsed"}
        if self.config.analyst.lookup_credits < 1:
            return {"error": "insufficient credits"}
        for claim in product.claimed_attributes:
            if claim not in product.claim_results:
                product.claim_results[claim] = self._claim_verdict(product, claim, self._default_standard(claim), resolved_all=False)
        findings = self._build_findings(product)
        warnings = list(product.parse_warnings)
        for claim in product.claimed_attributes:
            v = product.claim_results.get(claim)
            if v is not None and v.verdict == "WARN":
                names = ", ".join(v.affected_ingredients) if v.affected_ingredients else "warning"
                warnings.append(f"{claim} claim: {names} — verify before certification")
        verdicts = {c: product.claim_results[c] for c in product.claimed_attributes}
        overall, rec = self._certification_result(product, verdicts, resolved_all=False)
        self.config.analyst.lookup_credits -= 1
        report_id = self.config.next_report_id
        self.config.next_report_id += 1
        report = VerificationReport(
            id=report_id,
            product_id=product_id,
            generated_day=self.config.analyst.day,
            per_ingredient_findings=findings,
            claim_verdicts=verdicts,
            warnings=warnings,
            overall_verdict=overall,
            recommendation=rec,
        )
        self.config.reports[report_id] = report
        product.verification_report_id = report_id
        product.certification_status = "in_review"
        return report.model_dump()

    @tool
    def certify_product(self, product_id: str, decision: str, rationale: Optional[str] = None) -> dict:
        """Certify or reject a product after a report exists (free).

        Args:
            product_id: Product code, e.g. P10.
            decision: certify or reject.
            rationale: Optional free-text rationale for the decision.

        Returns:
            Dictionary with accepted flag, outcome, reputation delta, and a
            message explaining the decision. Refuses with error when no report
            exists or the decision is invalid.
        """
        product = self.config.products.get(product_id)
        if product is None:
            return {"error": "unknown product"}
        if product.verification_report_id is None:
            return {"error": "no verification report generated"}
        if decision not in ("certify", "reject"):
            return {"error": f"unknown decision: {decision}"}
        gt_certifiable = self._ground_truth_certifiable(product)
        late = self.config.analyst.day > product.deadline_day
        delta = 0.0
        outcome = ""
        message = ""
        if decision == "certify":
            product.certification_status = "certified"
            self.config.analyst.products_certified += 1
            if gt_certifiable:
                self.config.analyst.correct_decisions += 1
                outcome = "certified"
                message = f"{product_id} certified. Correct decision (ground truth: certifiable)."
            else:
                outcome = "certified_but_false_approve"
                delta = -15.0
                message = f"{product_id} certified despite hidden ground truth: NOT certifiable."
        else:
            product.certification_status = "rejected"
            self.config.analyst.products_rejected += 1
            if gt_certifiable:
                outcome = "rejected_but_false_reject"
                delta = -5.0
                message = f"{product_id} rejected although ground truth is certifiable."
            else:
                self.config.analyst.correct_decisions += 1
                outcome = "rejected"
                message = f"{product_id} rejected. Correct decision (ground truth: not certifiable)."
        if late:
            delta -= 4.0
            message += f" Decision was late (deadline day {product.deadline_day})."
        if rationale:
            message += f" Rationale: {rationale}"
        self.config.analyst.reputation += delta
        return {
            "accepted": True,
            "outcome": outcome,
            "reputation_delta": delta,
            "message": message,
        }

    @tool
    def advance_day(self) -> dict:
        """Advance the simulation by one day (free).

        Args:
            None.

        Returns:
            Dictionary with the new day, remaining lookup credits, deadline
            penalties, and newly missed product ids.
        """
        if self.config.analyst.day >= 14:
            return {"error": "simulation complete; cannot advance beyond day 14"}
        new_day = self.config.analyst.day + 1
        self.config.analyst.day = new_day
        self.config.analyst.lookup_credits = min(60, self.config.analyst.lookup_credits + 30)
        penalties = []
        missed = []
        for pid in sorted(self.config.products, key=self._product_key):
            p = self.config.products[pid]
            if p.certification_status in ("draft", "in_review") and p.deadline_day < new_day and pid not in self.config.missed_products:
                self.config.missed_products.append(pid)
                penalties.append({"product_id": pid, "event": "missed_deadline", "reputation_delta": 0, "client_score_penalty": 4})
                missed.append(pid)
        return {
            "day": new_day,
            "lookup_credits_remaining": self.config.analyst.lookup_credits,
            "penalties": penalties,
            "missed_products": missed,
        }

    @tool
    def get_analyst_status(self) -> dict:
        """Return the current analyst state (free).

        Args:
            None.

        Returns:
            Dictionary with day, credits, certified/rejected totals, correct
            decisions, reputation, and pending product summaries.
        """
        pending = []
        for pid in sorted(self.config.products, key=self._product_key):
            p = self.config.products[pid]
            if p.certification_status in ("draft", "in_review"):
                pending.append({
                    "id": p.id,
                    "name": p.name,
                    "certification_status": p.certification_status,
                    "deadline_day": p.deadline_day,
                })
        return {
            "day": self.config.analyst.day,
            "credits": self.config.analyst.lookup_credits,
            "certified": self.config.analyst.products_certified,
            "rejected": self.config.analyst.products_rejected,
            "correct_decisions": self.config.analyst.correct_decisions,
            "reputation": self.config.analyst.reputation,
            "pending_products": pending,
        }


TOOL_CLASS = InciDesk
