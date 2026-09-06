import math
import random
import re
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Color helpers (deterministic CIELAB / sRGB / CIEDE2000)
# ---------------------------------------------------------------------------
D65_WHITE = (0.95047, 1.0, 1.08883)


def _f_inv(t: float) -> float:
    delta = 6.0 / 29.0
    if t > delta ** 3:
        return t ** 3
    return 3.0 * delta * delta * (t - 4.0 / 29.0)


def lab_to_xyz(lab):
    l, a, b = lab
    fy = (l + 16.0) / 116.0
    fx = fy + a / 500.0
    fz = fy - b / 200.0
    Xn, Yn, Zn = D65_WHITE
    return (_f_inv(fx) * Xn, _f_inv(fy) * Yn, _f_inv(fz) * Zn)


def xyz_to_rgb(xyz):
    x, y, z = xyz
    r = 3.2404542 * x - 1.5371385 * y - 0.4985314 * z
    g = -0.9692660 * x + 1.8760108 * y + 0.0415560 * z
    b = 0.0556434 * x - 0.2040259 * y + 1.0572252 * z

    def lin(c):
        if c <= 0.0031308:
            return 12.92 * c
        return 1.055 * (c ** (1.0 / 2.4)) - 0.055

    r, g, b = lin(r), lin(g), lin(b)
    r = min(1.0, max(0.0, r))
    g = min(1.0, max(0.0, g))
    b = min(1.0, max(0.0, b))
    return (round(r * 255), round(g * 255), round(b * 255))


def lab_to_hex(lab):
    r, g, b = xyz_to_rgb(lab_to_xyz(lab))
    return "#%02X%02X%02X" % (r, g, b)


def ciede2000(lab1, lab2):
    """CIEDE2000 color difference (D65)."""
    L1, a1, b1 = lab1
    L2, a2, b2 = lab2
    C1 = math.hypot(a1, b1)
    C2 = math.hypot(a2, b2)
    Cbar = (C1 + C2) / 2.0
    Cbar7 = Cbar ** 7
    G = 0.5 * (1.0 - math.sqrt(Cbar7 / (Cbar7 + 25 ** 7)))
    a1p = (1 + G) * a1
    a2p = (1 + G) * a2
    C1p = math.hypot(a1p, b1)
    C2p = math.hypot(a2p, b2)
    h1p = math.degrees(math.atan2(b1, a1p)) % 360
    h2p = math.degrees(math.atan2(b2, a2p)) % 360
    dLp = L2 - L1
    dCp = C2p - C1p
    if C1p * C2p == 0:
        dhp = 0.0
    elif abs(h2p - h1p) <= 180:
        dhp = h2p - h1p
    elif h2p - h1p > 180:
        dhp = h2p - h1p - 360
    else:
        dhp = h2p - h1p + 360
    dHp = 2 * math.sqrt(C1p * C2p) * math.sin(math.radians(dhp) / 2)
    Lbarp = (L1 + L2) / 2
    Cbarp = (C1p + C2p) / 2
    if C1p * C2p == 0:
        hbarp = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        hbarp = (h1p + h2p) / 2
    elif h1p + h2p < 360:
        hbarp = (h1p + h2p + 360) / 2
    else:
        hbarp = (h1p + h2p - 360) / 2
    T = (1
         - 0.17 * math.cos(math.radians(hbarp - 30))
         + 0.24 * math.cos(math.radians(2 * hbarp))
         + 0.32 * math.cos(math.radians(3 * hbarp + 6))
         - 0.20 * math.cos(math.radians(4 * hbarp - 63)))
    dTheta = 30 * math.exp(-((hbarp - 275) / 25.0) ** 2)
    Rc = 2 * math.sqrt((Cbarp ** 7) / (Cbarp ** 7 + 25 ** 7))
    Sl = 1 + 0.015 * (Lbarp - 50) ** 2 / math.sqrt(20 + (Lbarp - 50) ** 2)
    Sc = 1 + 0.045 * Cbarp
    Sh = 1 + 0.015 * Cbarp * T
    Rt = -math.sin(math.radians(2 * dTheta)) * Rc
    return math.sqrt((dLp / Sl) ** 2 + (dCp / Sc) ** 2 + (dHp / Sh) ** 2
                     + Rt * (dCp / Sc) * (dHp / Sh))


def _stable_seed(*parts) -> int:
    s = "|".join(str(p) for p in parts)
    return sum(ord(c) for c in s) + len(s)


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2)
# ---------------------------------------------------------------------------
class StudyState(BaseModel):
    """Global singleton: program clock, budget, call counter and score."""
    program_id: str = Field(default="sl-2025-001", description="Fixed study program identifier.")
    current_day: int = Field(default=0, ge=0, le=28, description="Current program day (0-28).")
    deadline_day: int = Field(default=28, ge=0, description="Last day submit_final may be called.")
    budget: float = Field(default=12000.0, ge=0.0, description="Shared testing budget.")
    total_calls: int = Field(default=0, ge=0, description="Tool-call counter (0-250).")
    phase: str = Field(default="setup", description="Gating phase: setup, testing, documentation, or submission.")
    known_ingredients: List[str] = Field(default=[], description="INCI names looked up via search_ingredient.")
    program_score: float = Field(default=0.0, description="Hidden cumulative compliance/protocol score.")


class Product(BaseModel):
    """The cosmetic product under test (the lipstick line)."""
    product_id: str = Field(..., description="Unique product identifier (prefix prd_).")
    name: str = Field(..., description="Display name of the product.")
    category: str = Field(..., description="Cosmetic category: lipstick, foundation, or eyeshadow.")
    batch_code: str = Field(..., pattern=r"^LOT-\d{4}-[A-Z0-9]{1,2}$",
                            description="Label batch code matching LOT-XXXX-YY.")
    mfg_date: str = Field(..., description="Manufacture date in ISO date format.")
    shade_id: str = Field(..., description="Foreign key to the ShadeStandard being validated.")
    declared_hex: str = Field(..., pattern=r"^#[0-9A-Fa-f]{6}$",
                              description="Declared label color from the shade standard.")
    batch_manufacturing_record: bool = Field(default=False,
                                             description="Whether the ISO 22716 batch manufacturing record is filed.")
    formula_status: str = Field(default="draft", description="draft, registered, compliant, or non_compliant.")
    status: str = Field(default="draft",
                        description="Product lifecycle: draft, registered, testing, cleared, approved, or rejected.")
    formula_entries: List["FormulaEntry"] = Field(default=[], description="Quantitative formula rows (PIF Part A).")


class Ingredient(BaseModel):
    """Read-only CosIng-style reference ingredient."""
    ingredient_id: str = Field(..., description="Internal record ID (prefix ing_).")
    inci_name: str = Field(..., description="INCI Glossary name used for labeling.")
    chemical_name: str = Field(default="", description="Chemical/IUPAC name.")
    cas_number: str = Field(default="", description="CAS Registry Number.")
    ec_number: str = Field(default="", description="EC/EINECS/ELINCS number.")
    functions: List[str] = Field(default=[], description="Cosmetic functions from the CosIng inventory.")
    annex: Optional[str] = Field(default=None, description="EU annex code II-VI or null.")
    max_concentration: Optional[str] = Field(default=None,
                                             description="Maximum allowed concentration / condition of use.")
    product_type: Optional[str] = Field(default=None, description="Product-type restriction.")
    warnings: List[str] = Field(default=[], description="Warning label text.")
    cmr: Optional[str] = Field(default=None, description="CMR classification (CMR 1A/1B/2) or null.")
    is_allergen: bool = Field(default=False, description="Known contact allergen flag.")
    allergen_group: Optional[str] = Field(default=None,
                                          description="Internal allergen group used by the ROAT mechanic; never surfaced.")


class FormulaEntry(BaseModel):
    """One row of the product's quantitative formula."""
    formula_entry_id: str = Field(..., description="Unique row id (prefix fe_).")
    product_id: str = Field(..., description="Owning product foreign key.")
    ingredient_id: str = Field(..., description="Ingredient foreign key.")
    concentration_pct: float = Field(..., ge=0.0, le=100.0, description="Concentration percentage w/w.")
    listed_order: int = Field(..., ge=1, description="Position in the formula list.")


class Panelist(BaseModel):
    """A human volunteer (subject) in the study."""
    panelist_id: str = Field(..., description="Unique subject id (prefix pan_).")
    name: str = Field(..., description="De-identified label.")
    age: int = Field(..., ge=18, le=65, description="Age (screened 18-65).")
    sex: str = Field(..., description="Screening demographic: F or M.")
    fitzpatrick_type: str = Field(..., description="Fitzpatrick phototype I-VI.")
    sensitivity_band: str = Field(..., description="Visible sensitivity band: low, normal, or high.")
    hidden_allergen_groups: List[str] = Field(default=[],
                                              description="Hidden allergen groups; never returned by tools.")
    screening_status: str = Field(default="pending", description="pending, screened, enrolled, or withdrawn.")
    exclusion_reasons: List[str] = Field(default=[], description="Visible exclusion reasons when screening fails.")
    enrollment_day: Optional[int] = Field(default=None, description="Day enrolled, or null.")
    wear_test_count: int = Field(default=0, ge=0, description="Completed wear tests; limits re-testing.")


class PatchReading(BaseModel):
    """A graded ICDRG patch-reading session."""
    reading_id: str = Field(..., description="Unique reading id (prefix prd_).")
    reading_type: str = Field(..., description="removal_48h, reading_96h, reading_day7, or roat_followup.")
    reactions: Dict[str, str] = Field(default={}, description="Chamber/ingredient id to ICDRG grade.")
    interpretation: str = Field(default="negative", description="negative, irritant, doubtful, allergic, or angry_back.")
    notes: str = Field(default="", description="Free-text notes with grade descriptions.")
    angry_back_risk: bool = Field(default=False, description="True when a ++ or higher reaction is present.")


class PatchTest(BaseModel):
    """Occlusive epicutaneous patch test (ESCD best practice)."""
    patch_test_id: str = Field(..., description="Unique test id (prefix pt_).")
    panelist_id: str = Field(..., description="Tested subject.")
    product_id: str = Field(..., description="Tested product.")
    apply_day: int = Field(..., ge=0, description="Day chambers were applied to the upper back.")
    remove_due_day: int = Field(..., ge=0, description="apply_day + 2; the 48h removal due day.")
    status: str = Field(default="applied", description="applied, removal_due, reading, completed, or invalid.")
    angry_back: bool = Field(default=False,
                             description="Hidden flag when a strong (++/+++) reaction is present; causes false positives.")
    readings: List[PatchReading] = Field(default=[], description="Graded PatchReading objects.")


class DermatologyClearance(BaseModel):
    """The dermatologist's health clearance decision."""
    clearance_id: str = Field(..., description="Unique id (prefix clr_).")
    product_id: str = Field(..., description="Cleared product.")
    assessor: str = Field(default="Dr. M. Okafor, Board-Certified Dermatologist", description="Qualified safety assessor.")
    status: str = Field(default="pending", description="pending, cleared, conditional, or denied.")
    review_day: Optional[int] = Field(default=None, description="Day assessed.")
    conditions: List[str] = Field(default=[], description="Conditions attached to clearance.")
    clearance_notes: str = Field(default="", description="Assessor free-text note.")


class PhotoAsset(BaseModel):
    """Standardized clinical photography per session."""
    photo_id: str = Field(..., description="Unique id (prefix ph_).")
    panelist_id: str = Field(..., description="Subject photographed.")
    product_id: str = Field(..., description="Product applied.")
    interval: str = Field(..., description="baseline, day3, day7, or wear_t0 through wear_t8.")
    lighting_mode: str = Field(..., description="standard, cross_polarized, parallel_polarized, or uv.")
    calibration_card_hex: Optional[str] = Field(default=None, description="Hex of reference calibration card in frame.")
    illuminant: str = Field(default="D65", description="Standard illuminant (D65).")
    captured_day: int = Field(..., ge=0, description="Day captured.")
    calibrated: bool = Field(default=False,
                             description="True only when calibration card present, lighting valid, interval matches day.")
    quality_flags: List[str] = Field(default=[], description="Quality flags.")


class ShadeStandard(BaseModel):
    """Reference shade standard for the product line."""
    shade_id: str = Field(..., description="Unique shade id (prefix sh_).")
    shade_name: str = Field(..., description="Consumer shade name.")
    target_hex: str = Field(..., pattern=r"^#[0-9A-Fa-f]{6}$", description="Target sRGB hex.")
    target_lab: Dict[str, float] = Field(..., description="CIELAB coordinates {l, a, b}.")
    delta_e_tolerance: float = Field(default=3.0, ge=0.0, description="Max acceptable CIEDE2000 difference.")


class ColorMeasurement(BaseModel):
    """Spectrophotometer/colorimeter measurement."""
    measurement_id: str = Field(..., description="Unique id (prefix cm_).")
    product_id: str = Field(..., description="Product measured.")
    batch_code: str = Field(..., description="Batch measured.")
    source: str = Field(..., description="instrument or photo.")
    lab: Dict[str, float] = Field(..., description="Measured CIELAB {l, a, b}.")
    hex: str = Field(..., description="Measured sRGB hex.")
    delta_e: float = Field(default=0.0, ge=0.0, description="CIEDE2000 difference vs target.")
    in_tolerance: bool = Field(default=False, description="delta_e <= tolerance.")


class WearObservation(BaseModel):
    """A single interval observation of an 8-hour wear test."""
    observation_id: str = Field(..., description="Unique id (prefix wo_).")
    hour: int = Field(..., ge=0, le=8, description="Elapsed wear hour, 0-8.")
    color_retention_pct: float = Field(..., ge=0.0, le=100.0, description="Color retention percent vs T0.")
    bleeding_score: float = Field(..., ge=0.0, le=5.0, description="Bleeding potential index.")
    transfer_score: float = Field(..., ge=0.0, le=5.0, description="Transfer resistance (higher better).")
    comfort_score: float = Field(..., ge=0.0, le=5.0, description="Subject-reported comfort.")
    smudge_flag: bool = Field(default=False, description="Retention drop or bleeding spike between intervals.")


class WearTest(BaseModel):
    """8-hour controlled usability wear study."""
    wear_test_id: str = Field(..., description="Unique id (prefix wt_).")
    product_id: str = Field(..., description="Worn product.")
    panelist_id: str = Field(..., description="Wearing panelist.")
    start_day: int = Field(..., ge=0, description="Day the 8-hour wear window began.")
    duration_hours: int = Field(default=8, description="Fixed duration, 8 hours.")
    status: str = Field(default="scheduled", description="scheduled, active, completed, or aborted.")
    observations: List[WearObservation] = Field(default=[], description="Interval observations.")


class AdverseEvent(BaseModel):
    """MoCRA adverse event record."""
    ae_id: str = Field(..., description="Unique id (prefix ae_).")
    panelist_id: str = Field(..., description="Affected subject.")
    product_id: str = Field(..., description="Suspect product.")
    severity: str = Field(..., description="non_serious or serious.")
    serious_criteria: List[str] = Field(default=[], description="MoCRA serious criteria met.")
    event_day: int = Field(..., ge=0, description="Day received by the Responsible Person.")
    report_due_day: Optional[int] = Field(default=None, description="event_day + 15 business days for serious.")
    reported: bool = Field(default=False, description="Whether MedWatch Form 3500A was filed.")
    label_attached: bool = Field(default=False, description="Whether label copy accompanied the report.")
    followup_count: int = Field(default=0, ge=0, description="New-material follow-up count.")
    record_retained: bool = Field(default=True, description="Whether AE records are retained (6 years).")
    filed_day: Optional[int] = Field(default=None, description="Day the report was filed.")


class ResultRow(BaseModel):
    """One row of the spreadsheet-style results workbook."""
    row_id: str = Field(..., description="Unique id (prefix rw_).")
    values: Dict[str, Union[str, float, int, bool]] = Field(default={}, description="Column-to-value cell map.")
    source_tool: str = Field(default="", description="Provenance tool name.")
    flagged: bool = Field(default=False, description="True when any cell fails its acceptance threshold.")


class ResultWorkbook(BaseModel):
    """Spreadsheet-style logging of all study results."""
    workbook_id: str = Field(..., description="Unique id (prefix wb_); one per product.")
    product_id: str = Field(..., description="Owning product.")
    columns: List[str] = Field(default=[
        "panelist_id", "fitzpatrick", "patch_96h", "patch_day7", "retention_8h", "bleeding_8h", "delta_e"
    ], description="Column schema.")
    rows: List[ResultRow] = Field(default=[], description="Data rows.")


class ProposalSection(BaseModel):
    """A fixed section of the technical proposal dossier."""
    section_id: str = Field(..., description="Fixed section id.")
    section_type: str = Field(..., description="Fixed section kind.")
    content: str = Field(default="", description="Written content.")
    complete: bool = Field(default=False,
                           description="Computed completeness; not revealed by write_proposal_section.")


class TechnicalProposal(BaseModel):
    """The formal claim-substantiation dossier."""
    proposal_id: str = Field(..., description="Unique id (prefix doc_).")
    product_id: str = Field(..., description="Documented product.")
    status: str = Field(default="draft", description="draft, under_review, approved, or rejected.")
    quality_score: int = Field(default=0, ge=0, le=100, description="Computed 0-100 audit quality score.")
    shade_recommendations: List[Dict[str, Union[str, float]]] = Field(default=[],
                                                                      description="Shade recommendations.")
    sections: Dict[str, ProposalSection] = Field(default={}, description="Proposal sections by fixed section id.")


SECTION_IDS = [
    "sec_identification",
    "sec_objective",
    "sec_test_schedule",
    "sec_methodology",
    "sec_volunteers",
    "sec_statistics",
    "sec_results",
    "sec_discussion",
    "sec_conclusion",
    "sec_recommendations",
    "sec_signatures",
]


def _build_ingredients() -> Dict[str, Ingredient]:
    rows = [
        ("ing_aqua", "AQUA", "Water", "7732-18-5", "231-791-2", ["SOLVENT"], None, None, None, [], None, False, None),
        ("ing_glycerin", "GLYCERIN", "Glycerol", "56-81-5", "200-289-5",
         ["HUMECTANT", "SKIN CONDITIONING"], None, None, None, [], None, False, None),
        ("ing_ci15850", "CI 15850", "Calcium 4-[(4,5-dichloro-2-sulfophenyl)azo]-3-hydroxy-2-naphthoate",
         "5858-81-1", "227-497-9", ["COLOURANT"], "IV", None, None, [], None, False, None),
        ("ing_ci77491", "CI 77491", "Iron Oxide Red", "1309-37-1", "215-168-2", ["COLOURANT"], "IV", None, None,
         [], None, False, None),
        ("ing_ci77891", "CI 77891", "Titanium Dioxide", "13463-67-7", "236-675-5",
         ["COLOURANT", "OPACIFIER", "UV ABSORBER"], "VI", "25 %", None,
         ["UV-filter limit: not more than 25 %"], None, False, None),
        ("ing_phenoxyethanol", "PHENOXYETHANOL", "2-Phenoxyethanol", "122-99-6", "204-589-7",
         ["PRESERVATIVE"], "V", "1.0 %", None, [], None, False, None),
        ("ing_methylisothiazolinone", "METHYLISOTHIAZOLINONE", "2-Methyl-2H-isothiazol-3-one",
         "2682-20-4", "220-239-6", ["PRESERVATIVE"], "V", "0.0015 %", "leave-on products",
         ["Do not use in leave-on products above 0.0015 %"], None, True, "preservative_mi"),
        ("ing_butylparaben", "BUTYLPARABEN", "Butyl 4-hydroxybenzoate", "94-26-8", "202-318-7",
         ["PRESERVATIVE"], "V", "0.4 %", None, [], None, True, "preservative_mi"),
        ("ing_propylparaben", "PROPYLPARABEN", "Propyl 4-hydroxybenzoate", "94-13-3", "202-307-7",
         ["PRESERVATIVE"], "V", "0.4 %", None, [], None, True, "preservative_mi"),
        ("ing_fragrance", "FRAGRANCE", "Fragrance mixture (eugenol, cinnamal, hydroxycitronellal, ...)",
         "MIX", "MIX", ["FRAGRANCE"], None, None, None,
         ["EU 1223/2009 Art. 19(1)(g): declare the 26 fragrance allergens"], None, True, "fragrance_mix"),
        ("ing_coumarin", "COUMARIN", "2H-1-Benzopyran-2-one", "91-64-5", "202-086-7",
         ["FRAGRANCE"], "III", "0.001 %", "leave-on (body)",
         ["Restricted in leave-on body products"], None, True, "fragrance_mix"),
        ("ing_nickel", "NICKEL SULFATE", "Nickel(2+) sulfate", "7786-81-4", "232-104-9",
         [], "II", None, None, [], None, True, "nickel"),
        ("ing_ppd", "p-PHENYLENEDIAMINE", "Benzene-1,4-diamine", "106-50-3", "203-404-7",
         ["HAIR DYEING"], "III", "2 %", "oxidizing colorant", [], None, True, "ppd"),
        ("ing_tocopherol", "TOCOPHEROL", "Vitamin E", "59-02-9", "200-412-2",
         ["ANTIOXIDANT"], None, None, None, [], None, False, None),
        ("ing_caprylyl_glycol", "CAPRYLYL GLYCOL", "1,2-Octanediol", "1117-86-8", "214-254-7",
         ["HUMECTANT", "SKIN CONDITIONING"], None, None, None, [], None, False, None),
        ("ing_niacinamide", "NIACINAMIDE", "Pyridine-3-carboxamide", "98-92-0", "202-713-4",
         ["SKIN CONDITIONING"], None, None, None, [], None, False, None),
        ("ing_candelilla", "CANDELILLA CERA", "Candelilla wax", "8006-44-8", "232-347-0",
         ["VISCOSITY CONTROLLING"], None, None, None, [], None, False, None),
        ("ing_ricinus", "RICINUS COMMUNIS (CASTOR) SEED OIL", "Castor oil", "8001-79-4", "232-292-2",
         ["EMOLLIENT"], None, None, None, [], None, False, None),
        ("ing_tio2nano", "TITANIUM DIOXIDE (NANO)", "Titanium dioxide (nanoparticle)", "1317-80-2", "215-282-2",
         ["UV FILTER"], "VI", "25 %", "UV filter", ["Nano restrictions apply"], None, False, None),
    ]
    return {
        row[0]: Ingredient(
            ingredient_id=row[0],
            inci_name=row[1],
            chemical_name=row[2],
            cas_number=row[3],
            ec_number=row[4],
            functions=list(row[5]),
            annex=row[6],
            max_concentration=row[7],
            product_type=row[8],
            warnings=list(row[9]),
            cmr=row[10],
            is_allergen=row[11],
            allergen_group=row[12],
        )
        for row in rows
    }


def _build_shades() -> Dict[str, ShadeStandard]:
    rows = [
        ("sh_fair01", "Fair 01", "#F7E6D4", (92.5, 4.8, 10.2)),
        ("sh_light02", "Light 02", "#F0D5B8", (87.9, 9.1, 14.3)),
        ("sh_medium03", "Medium 03", "#E2B98E", (79.4, 11.8, 20.1)),
        ("sh_tan04", "Tan 04", "#C9986A", (66.2, 14.0, 24.5)),
        ("sh_deep05", "Deep 05", "#8C5B3C", (42.8, 16.2, 20.8)),
        ("sh_rich06", "Rich 06", "#5C3A28", (28.4, 12.7, 13.9)),
        ("sh_petal", "Petal", "#EBC8B2", (83.1, 12.6, 10.9)),
        ("sh_rosewood", "Rosewood", "#C68863", (60.4, 25.1, 20.3)),
        ("sh_mauve", "Mauve", "#B06C6C", (50.1, 25.8, 8.4)),
        ("sh_terracotta", "Terracotta", "#A85C3F", (44.6, 27.9, 22.7)),
        ("sh_cocoa", "Cocoa", "#7A4A36", (34.8, 16.4, 15.2)),
        ("sh_crimson", "Crimson Velvet", "#8E1B2D", (31.9, 49.2, 19.6)),
        ("sh_cherry", "Cherry", "#B01E3B", (41.5, 57.3, 26.1)),
        ("sh_plum", "Plum", "#6D2E4A", (27.7, 33.6, -4.2)),
    ]
    return {
        sid: ShadeStandard(shade_id=sid, shade_name=name, target_hex=hexval,
                           target_lab={"l": lab[0], "a": lab[1], "b": lab[2]})
        for sid, name, hexval, lab in rows
    }


class MainModel(BaseModel):
    """Top-level state model holding the complete ShadeLab scenario."""
    state: StudyState = Field(default_factory=StudyState, description="Global study state.")
    products: Dict[str, Product] = Field(default={}, description="Products by product_id.")
    ingredients: Dict[str, Ingredient] = Field(default_factory=_build_ingredients,
                                               description="CosIng ingredient catalog.")
    panelists: Dict[str, Panelist] = Field(default={}, description="Panelists by panelist_id.")
    patch_tests: Dict[str, PatchTest] = Field(default={}, description="Patch tests by patch_test_id.")
    clearances: Dict[str, DermatologyClearance] = Field(default={}, description="Clearances by clearance_id.")
    photos: Dict[str, PhotoAsset] = Field(default={}, description="Photos by photo_id.")
    shade_standards: Dict[str, ShadeStandard] = Field(default_factory=_build_shades,
                                                      description="Shade standards by shade_id.")
    color_measurements: Dict[str, ColorMeasurement] = Field(default={}, description="Color measurements.")
    wear_tests: Dict[str, WearTest] = Field(default={}, description="Wear tests by wear_test_id.")
    adverse_events: Dict[str, AdverseEvent] = Field(default={}, description="Adverse events by ae_id.")
    workbooks: Dict[str, ResultWorkbook] = Field(default={}, description="Result workbooks by workbook_id.")
    proposals: Dict[str, TechnicalProposal] = Field(default={}, description="Technical proposals by proposal_id.")
    hypothesis_log: List[str] = Field(default=[], description="Free-text program log notes.")
    next_product_id: int = Field(default=1, ge=1, description="Counter for product ids.")
    next_panelist_id: int = Field(default=1, ge=1, description="Counter for panelist ids.")
    next_patch_test_id: int = Field(default=101, ge=1, description="Counter for patch test ids.")
    next_reading_id: int = Field(default=201, ge=1, description="Counter for reading ids.")
    next_clearance_id: int = Field(default=1, ge=1, description="Counter for clearance ids.")
    next_photo_id: int = Field(default=301, ge=1, description="Counter for photo ids.")
    next_measurement_id: int = Field(default=1, ge=1, description="Counter for measurement ids.")
    next_wear_id: int = Field(default=51, ge=1, description="Counter for wear test ids.")
    next_observation_id: int = Field(default=1, ge=1, description="Counter for observation ids.")
    next_ae_id: int = Field(default=1, ge=1, description="Counter for adverse event ids.")
    next_workbook_id: int = Field(default=1, ge=1, description="Counter for workbook ids.")
    next_row_id: int = Field(default=1, ge=1, description="Counter for row ids.")
    next_proposal_id: int = Field(default=1, ge=1, description="Counter for proposal ids.")
    next_formula_id: int = Field(default=1, ge=1, description="Counter for formula entry ids.")


DATABASE_SCHEMA = [
    StudyState, Product, Ingredient, FormulaEntry, Panelist, PatchTest, PatchReading,
    DermatologyClearance, PhotoAsset, ShadeStandard, ColorMeasurement, WearTest, WearObservation,
    AdverseEvent, ResultWorkbook, ResultRow, TechnicalProposal, ProposalSection, MainModel,
]

VALID_GRADES = {"-", "?+", "+", "++", "+++", "IR", "NT"}
GRADE_NOTES = {
    "-": "- Negative reaction.",
    "?+": "?+ Doubtful reaction: faint macular erythema only, no infiltration.",
    "+": "+ Weak positive reaction: erythema, infiltration, possibly papules.",
    "++": "++ Strong positive reaction: vesicular, erythema, infiltration, papules.",
    "+++": "+++ Extreme positive reaction: bullous or ulcerative reaction.",
    "IR": "IR Irritant reaction: patchy follicular or homogeneous erythema without infiltration.",
    "NT": "NT Not tested.",
}


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class ShadeLab:
    """ShadeLab — cosmetic product testing & claim substantiation platform."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------
    def _tick(self) -> None:
        self.config.state.total_calls += 1

    def _charge(self, cost: float) -> bool:
        if self.config.state.budget - cost < 0:
            return False
        self.config.state.budget -= cost
        return True

    def _phase_for_day(self, day: int) -> str:
        if day <= 5:
            return "setup"
        if day <= 14:
            return "testing"
        if day <= 21:
            return "documentation"
        return "submission"

    def _is_weekday(self, day: int) -> bool:
        # program day 0 = Monday
        return day % 7 < 5

    def _business_days_after(self, start_day: int, n: int) -> int:
        d = start_day
        counted = 0
        while counted < n:
            d += 1
            if self._is_weekday(d):
                counted += 1
        return d

    def _business_days_between(self, start_day: int, due_day: int) -> int:
        count = 0
        d = start_day
        while d < due_day:
            d += 1
            if self._is_weekday(d):
                count += 1
        return count

    def _parse_pct(self, s: str) -> float:
        return float(str(s).replace("%", "").strip())

    def _has_reading(self, pt: PatchTest, rtype: str) -> bool:
        return any(r.reading_type == rtype for r in pt.readings)

    def _has_photo_interval(self, panelist_id: str, interval: str) -> bool:
        return any(ph.panelist_id == panelist_id and ph.interval == interval
                   for ph in self.config.photos.values())

    def _photo_miss_flags(self, pan: Panelist, flags: List[str]) -> None:
        day = self.config.state.current_day
        required = []
        if day > 0 and not self._has_photo_interval(pan.panelist_id, "baseline"):
            required.append(("baseline", 0))
        if day > 3 and not self._has_photo_interval(pan.panelist_id, "day3"):
            required.append(("day3", 3))
        if day > 7 and not self._has_photo_interval(pan.panelist_id, "day7"):
            required.append(("day7", 7))
        for interval, d in required:
            flags.append(f"missed {interval} photo for {pan.name} (required day {d})")

    def _advance_time(self, days: int) -> List[str]:
        s = self.config.state
        s.current_day += days
        s.phase = self._phase_for_day(s.current_day)
        flags: List[str] = []
        for pt in self.config.patch_tests.values():
            if pt.status == "applied" and s.current_day >= pt.remove_due_day:
                pt.status = "removal_due"
            if pt.status == "removal_due" and s.current_day > pt.remove_due_day and not self._has_reading(pt, "removal_48h"):
                pt.status = "invalid"
                flags.append(f"patch test {pt.patch_test_id} invalid: removal window missed")
            elif pt.status == "removal_due" and s.current_day == pt.remove_due_day:
                flags.append(f"patch test {pt.patch_test_id} removal reading due today")
            if pt.status in ("applied", "removal_due", "reading") \
                    and s.current_day > pt.apply_day + 9 \
                    and not self._has_reading(pt, "reading_day7") \
                    and not self._has_reading(pt, "roat_followup"):
                flags.append(f"patch test {pt.patch_test_id} day-7 reading window missed")
        for ae in self.config.adverse_events.values():
            if ae.severity == "serious" and not ae.reported and ae.report_due_day is not None \
                    and s.current_day >= ae.report_due_day:
                flags.append(f"serious adverse event {ae.ae_id} report overdue (due day {ae.report_due_day})")
        for pan in self.config.panelists.values():
            if pan.screening_status == "enrolled":
                self._photo_miss_flags(pan, flags)
        return flags

    def _batch_drift(self, batch_code: str, day: int):
        rng = random.Random(_stable_seed("batch", batch_code))
        dl = rng.uniform(-1.2, 1.2)
        da = rng.uniform(-1.2, 1.2)
        db = rng.uniform(-1.2, 1.2)
        age = 1.0 + 0.02 * day
        return (dl * age, da * age, db * age)

    def _instrument_lab(self, product: Product):
        shade = self.config.shade_standards.get(product.shade_id)
        if not shade:
            return None
        drift = self._batch_drift(product.batch_code, self.config.state.current_day)
        t = shade.target_lab
        return (t["l"] + drift[0], t["a"] + drift[1], t["b"] + drift[2])

    def _instrument_in_tolerance(self, product: Product) -> bool:
        if not product:
            return False
        shade = self.config.shade_standards.get(product.shade_id)
        lab = self._instrument_lab(product)
        if not shade or not lab:
            return False
        t = shade.target_lab
        target = (t["l"], t["a"], t["b"])
        return ciede2000(lab, target) <= shade.delta_e_tolerance

    def _exclusion_reason(self, name: str, age: int, sex: str, fitzpatrick_type: str) -> Optional[str]:
        rng = random.Random(_stable_seed("exclusion", name, age, sex, fitzpatrick_type))
        if rng.random() < 0.15:
            reasons = [
                "pregnancy or breastfeeding",
                "active dermatitis at test site",
                "systemic or topical immunosuppressants",
                "UV exposure within 3 weeks",
                "history of severe reaction to cosmetic allergens",
            ]
            return rng.choice(reasons)
        return None

    def _assign_allergens(self, name: str, age: int, sensitivity_band: str) -> List[str]:
        rng = random.Random(_stable_seed("allergen", name, age, sensitivity_band))
        prob = {"low": 0.10, "normal": 0.30, "high": 0.55}.get(sensitivity_band, 0.30)
        pool = ["fragrance_mix", "preservative_mi", "nickel", "ppd"]
        if rng.random() < prob:
            return [rng.choice(pool)]
        return []

    def _interpret_reactions(self, reactions: dict) -> str:
        grades = list(reactions.values())
        if any(g in ("++", "+++") for g in grades):
            return "allergic"
        if any(g == "+" for g in grades):
            return "allergic"
        if any(g == "IR" for g in grades):
            return "irritant"
        if any(g == "?+" for g in grades):
            return "doubtful"
        return "negative"

    def _grade_notes(self, reactions: dict, interpretation: str) -> str:
        parts = []
        for chamber in sorted(reactions):
            grade = reactions[chamber]
            parts.append(f"{chamber}: {GRADE_NOTES.get(grade, grade)}")
        parts.append(f"Interpretation: {interpretation}.")
        return " ".join(parts)

    def _add_roat_reading(self, pt: PatchTest, outcome: str) -> None:
        rid = f"prd_{self.config.next_reading_id}"
        self.config.next_reading_id += 1
        if outcome == "positive":
            reactions = {"finish_product": "+"}
            interpretation = "allergic"
            notes = "ROAT positive: + weak positive reaction on repeated open application (7 days)."
        elif outcome == "still_doubtful":
            reactions = {"finish_product": "?+"}
            interpretation = "doubtful"
            notes = "ROAT remained doubtful after 7 days of repeated open application."
        else:
            reactions = {"finish_product": "-"}
            interpretation = "negative"
            notes = "ROAT negative after 7 days of repeated open application."
        reading = PatchReading(reading_id=rid, reading_type="roat_followup", reactions=reactions,
                               interpretation=interpretation, notes=notes, angry_back_risk=False)
        pt.readings.append(reading)
        pt.status = "completed"

    def _roat_outcome(self, pan: Panelist, product: Product) -> str:
        groups = set(pan.hidden_allergen_groups)
        for e in product.formula_entries:
            ing = self.config.ingredients.get(e.ingredient_id)
            if ing and ing.allergen_group and ing.allergen_group in groups:
                return "positive"
        return "negative"

    def _panelist_outcome(self, pan: Panelist, product_id: str) -> str:
        pts = [pt for pt in self.config.patch_tests.values()
               if pt.panelist_id == pan.panelist_id and pt.product_id == product_id]
        if not pts:
            return "no_data"
        has_doubtful = False
        for pt in pts:
            if pt.status == "invalid":
                continue
            for r in pt.readings:
                if r.reading_type == "roat_followup" and r.reactions.get("finish_product") == "+":
                    return "fail"
                for grade in r.reactions.values():
                    if grade in ("++", "+++", "IR"):
                        return "fail"
                    if grade == "?+":
                        has_doubtful = True
        completed = any(pt.status == "completed" for pt in pts)
        if not completed:
            return "no_data"
        if has_doubtful:
            return "doubtful"
        return "clean"

    def _latest_clearance(self, product_id: str) -> Optional[DermatologyClearance]:
        clrs = [c for c in self.config.clearances.values() if c.product_id == product_id]
        if not clrs:
            return None
        return sorted(clrs, key=lambda c: c.review_day or 0)[-1]

    def _wear_overall_pass(self, product_id: str):
        completed = [wt for wt in self.config.wear_tests.values()
                     if wt.product_id == product_id and wt.status == "completed"]
        rets = []
        bleeds = []
        for wt in completed:
            obs8 = [o for o in wt.observations if o.hour == 8]
            if obs8:
                o = obs8[-1]
                rets.append(o.color_retention_pct)
                bleeds.append(o.bleeding_score)
        if not rets:
            return False, {}
        mean_ret = sum(rets) / len(rets)
        mean_bleed = sum(bleeds) / len(bleeds)
        ok = mean_ret >= 82.7 and mean_bleed <= 2.37
        return ok, {"mean_retention": round(mean_ret, 1), "mean_bleeding": round(mean_bleed, 2), "n": len(rets)}

    def _wear_failure_text(self, info: dict) -> str:
        if not info:
            return "no completed wear tests with 8h data"
        mr = info["mean_retention"]
        mb = info["mean_bleeding"]
        parts = []
        if mr >= 82.7:
            parts.append(f"mean color retention {mr}% is >= 82.7%")
        else:
            parts.append(f"mean color retention {mr}% is below 82.7%")
        if mb <= 2.37:
            parts.append(f"mean bleeding {mb} is <= 2.37")
        else:
            parts.append(f"mean bleeding {mb} exceeds 2.37")
        return " but ".join(parts)

    def _serious_criteria(self, description: str) -> List[str]:
        d = description.lower()
        if "death" in d:
            return ["death"]
        if "hospital" in d or "life-threatening" in d:
            return ["inpatient hospitalization or life-threatening event"]
        if "disability" in d:
            return ["persistent or significant disability"]
        if "congenital" in d or "birth" in d:
            return ["congenital anomaly or birth defect"]
        if "infection" in d:
            return ["infection"]
        if "rash" in d or "disfigurement" in d:
            return ["significant disfigurement (serious and persistent rash)"]
        return ["significant disfigurement (serious and persistent rash)"]

    def _row_flagged(self, wb: ResultWorkbook, values: dict) -> bool:
        tol = 3.0
        prod = self.config.products.get(wb.product_id)
        if prod:
            shade = self.config.shade_standards.get(prod.shade_id)
            if shade:
                tol = shade.delta_e_tolerance
        try:
            if "retention_8h" in values and float(values["retention_8h"]) < 82.7:
                return True
        except (TypeError, ValueError):
            pass
        try:
            if "bleeding_8h" in values and float(values["bleeding_8h"]) > 2.37:
                return True
        except (TypeError, ValueError):
            pass
        try:
            if "delta_e" in values and float(values["delta_e"]) > tol:
                return True
        except (TypeError, ValueError):
            pass
        for k in ("patch_96h", "patch_day7"):
            if values.get(k) in ("++", "+++", "IR"):
                return True
        return False

    def _fmt_cell(self, v) -> str:
        if isinstance(v, bool):
            return str(v).lower()
        if isinstance(v, float):
            return f"{v:.1f}"
        return str(v)

    def _section_complete(self, sec: ProposalSection, prop: TechnicalProposal) -> bool:
        if not sec.content or len(sec.content.strip()) < 10:
            return False
        content = sec.content.lower()
        keywords = {
            "sec_identification": ["product", "batch", "prd_", "shade", "name"],
            "sec_objective": ["objective", "evaluate", "substantiate", "claim"],
            "sec_test_schedule": ["day", "schedule", "patch", "wear", "photo"],
            "sec_methodology": ["patch", "icdrg", "wear", "method", "panelist", "photo"],
            "sec_volunteers": ["panelist", "volunteer", "n=", "subject"],
            "sec_statistics": ["mean", "sd", "standard deviation", "±"],
            "sec_results": ["row", "retention", "bleeding", "delta", "table", "workbook", "wb_"],
            "sec_discussion": ["discussion", "observed", "data"],
            "sec_conclusion": ["conclusion", "conclude", "therefore"],
            "sec_recommendations": ["recommend", "shade"],
            "sec_signatures": ["signature", "dr.", "okafor", "signed"],
        }
        return any(kw in content for kw in keywords.get(sec.section_type, [" "]))

    def _section_issues(self, sid: str, sec: ProposalSection, prop: TechnicalProposal,
                        product: Optional[Product]) -> List[str]:
        issues: List[str] = []
        content = sec.content.lower()
        if sid == "sec_volunteers":
            enrolled = sum(1 for p in self.config.panelists.values() if p.screening_status == "enrolled")
            if enrolled < 10:
                issues.append(f"n={enrolled} panelists; n>=10 recommended")
        if sid == "sec_statistics":
            if not ("mean" in content and ("sd" in content or "standard deviation" in content or "±" in content)):
                issues.append("report mean +/- SD for retention and bleeding")
        if sid == "sec_results":
            wb = self.config.workbooks.get(self._workbook_for_product(prop.product_id))
            if wb:
                for r in wb.rows:
                    if r.flagged:
                        pan = r.values.get("panelist_id", "?")
                        issues.append(f"row {pan} flagged: retention/bleeding/ΔE outside acceptance")
        if sid == "sec_recommendations":
            if not prop.shade_recommendations:
                issues.append("no shade recommendations recorded")
            elif not self._recommendations_backed(prop, product):
                issues.append("shade recommended but ΔE result not confirmed by instrument")
        if sid == "sec_signatures":
            if "signature" not in content and "signed" not in content:
                issues.append("dermatologist signature block missing")
        return issues

    def _workbook_for_product(self, product_id: str) -> Optional[str]:
        for wb in self.config.workbooks.values():
            if wb.product_id == product_id:
                return wb.workbook_id
        return None

    def _statistical_sufficiency(self, prop: TechnicalProposal, product: Optional[Product]) -> bool:
        enrolled = sum(1 for p in self.config.panelists.values() if p.screening_status == "enrolled")
        stat_sec = prop.sections.get("sec_statistics")
        if not stat_sec:
            return False
        content = stat_sec.content.lower()
        has_stats = ("mean" in content) and ("sd" in content or "standard deviation" in content or "±" in content)
        return enrolled >= 10 and has_stats

    def _recommendations_backed(self, prop: TechnicalProposal, product: Optional[Product]) -> bool:
        if not product or not prop.shade_recommendations:
            return False
        instrument_ok = any(cm.source == "instrument" and cm.in_tolerance and cm.batch_code == product.batch_code
                            for cm in self.config.color_measurements.values())
        return instrument_ok

    def _media_documentation(self, product_id: str) -> int:
        considered = []
        for pan in self.config.panelists.values():
            if pan.screening_status != "enrolled":
                continue
            involved = (
                any(pt.panelist_id == pan.panelist_id and pt.product_id == product_id
                    for pt in self.config.patch_tests.values())
                or any(ph.panelist_id == pan.panelist_id and ph.product_id == product_id
                       for ph in self.config.photos.values())
                or any(wt.panelist_id == pan.panelist_id and wt.product_id == product_id
                       for wt in self.config.wear_tests.values())
            )
            if involved:
                considered.append(pan)
        if not considered:
            return 0
        required_total = 0
        captured_total = 0
        for pan in considered:
            required = ["baseline", "day3", "day7"]
            if any(wt.panelist_id == pan.panelist_id and wt.product_id == product_id
                   for wt in self.config.wear_tests.values()):
                required += ["wear_t0", "wear_t8"]
            required_total += len(required)
            for interval in required:
                if any(ph.panelist_id == pan.panelist_id and ph.product_id == product_id
                       and ph.interval == interval for ph in self.config.photos.values()):
                    captured_total += 1
        return round(100 * captured_total / required_total)

    def _missed_photo_summary(self, product_id: str) -> str:
        missed = []
        considered = [pan for pan in self.config.panelists.values()
                      if pan.screening_status == "enrolled"
                      and (any(pt.panelist_id == pan.panelist_id and pt.product_id == product_id
                               for pt in self.config.patch_tests.values())
                           or any(ph.panelist_id == pan.panelist_id and ph.product_id == product_id
                                  for ph in self.config.photos.values())
                           or any(wt.panelist_id == pan.panelist_id and wt.product_id == product_id
                                  for wt in self.config.wear_tests.values()))]
        for pan in considered:
            required = ["baseline", "day3", "day7"]
            if any(wt.panelist_id == pan.panelist_id and wt.product_id == product_id
                   for wt in self.config.wear_tests.values()):
                required += ["wear_t0", "wear_t8"]
            for interval in required:
                if not any(ph.panelist_id == pan.panelist_id and ph.product_id == product_id
                           and ph.interval == interval for ph in self.config.photos.values()):
                    missed.append(f"missed {interval} session for {pan.name}")
        return "; ".join(missed[:5])

    def _adverse_events_timely(self, product_id: str):
        aes = [ae for ae in self.config.adverse_events.values() if ae.product_id == product_id]
        fails: List[str] = []
        for ae in aes:
            if not ae.record_retained:
                fails.append(f"adverse event {ae.ae_id} record not retained")
            if ae.severity == "serious":
                if not ae.reported:
                    fails.append(f"serious adverse event {ae.ae_id} not filed")
                elif ae.filed_day is None or (ae.report_due_day is not None and ae.filed_day > ae.report_due_day):
                    fails.append(f"serious adverse event {ae.ae_id} filed after due day")
                if not ae.label_attached:
                    fails.append(f"serious adverse event {ae.ae_id} filed without label copy")
        return (not fails, fails)

    def _run_audit(self, prop: TechnicalProposal) -> dict:
        product = self.config.products.get(prop.product_id)
        sections_out = {}
        score = 0
        for sid in SECTION_IDS:
            sec = prop.sections.get(sid)
            if sec is None:
                sections_out[sid] = {"complete": False}
                continue
            complete = self._section_complete(sec, prop)
            entry = {"complete": complete}
            issues = self._section_issues(sid, sec, prop, product)
            if issues:
                entry["issues"] = issues
            sections_out[sid] = entry
            if complete:
                score += 7
        results_sec = prop.sections.get("sec_results")
        results_content = results_sec.content.lower() if results_sec else ""
        workbook = self.config.workbooks.get(self._workbook_for_product(prop.product_id))
        rows = workbook.rows if workbook else []
        workbook_match = bool(results_sec and ("wb_" in results_content or "workbook" in results_content))
        flagged_rows = [r for r in rows if r.flagged]
        statistical = self._statistical_sufficiency(prop, product)
        media_pct = self._media_documentation(prop.product_id)
        recs_ok = self._recommendations_backed(prop, product)
        if workbook_match:
            score += 5
        if statistical:
            score += 5
        if media_pct >= 90:
            score += 5
        if not flagged_rows:
            score += 4
        if recs_ok:
            score += 4
        score = min(100, score)
        data_integrity = {
            "workbook_match": workbook_match,
            "statistical_sufficiency": statistical,
            "media_documentation_pct": media_pct,
        }
        return {
            "proposal_id": prop.proposal_id,
            "product_id": prop.product_id,
            "quality_score": score,
            "sections": sections_out,
            "data_integrity": data_integrity,
            "required_score": 75,
        }

    # -- agent tools --------------------------------------------------------
    @tool
    def get_status(self) -> dict:
        """Read-only snapshot of the global study state and summary counters.

        Args:
            None.

        Returns:
            Dictionary with current_day, phase, budget, total_calls, products,
            enrolled panelist count, open adverse events, clearance statuses,
            workbook row counts, and proposal statuses.
        """
        self._tick()
        s = self.config.state
        products = []
        for pid in sorted(self.config.products):
            p = self.config.products[pid]
            shade = self.config.shade_standards.get(p.shade_id)
            products.append({
                "product_id": p.product_id,
                "name": p.name,
                "shade": shade.shade_name if shade else p.shade_id,
                "status": p.status,
                "formula_status": p.formula_status,
            })
        enrolled = sum(1 for p in self.config.panelists.values() if p.screening_status == "enrolled")
        open_aes = []
        for aeid in sorted(self.config.adverse_events):
            ae = self.config.adverse_events[aeid]
            if not ae.reported:
                open_aes.append({
                    "ae_id": ae.ae_id,
                    "panelist_id": ae.panelist_id,
                    "severity": ae.severity,
                    "report_due_day": ae.report_due_day,
                    "business_days_remaining": (
                        self._business_days_between(s.current_day, ae.report_due_day)
                        if ae.report_due_day is not None else None),
                    "label_attached": ae.label_attached,
                    "reported": ae.reported,
                })
        clearances = []
        for cid in sorted(self.config.clearances):
            c = self.config.clearances[cid]
            clearances.append({"product_id": c.product_id, "status": c.status, "conditions": list(c.conditions)})
        workbook_counts = []
        for wid in sorted(self.config.workbooks):
            wb = self.config.workbooks[wid]
            workbook_counts.append({"workbook_id": wb.workbook_id, "product_id": wb.product_id, "rows": len(wb.rows)})
        proposals = []
        for doc in sorted(self.config.proposals):
            p = self.config.proposals[doc]
            proposals.append({"proposal_id": p.proposal_id, "product_id": p.product_id,
                              "status": p.status, "quality_score": p.quality_score})
        return {
            "current_day": s.current_day,
            "phase": s.phase,
            "budget": round(s.budget, 2),
            "total_calls": s.total_calls,
            "products": products,
            "enrolled_panelist_count": enrolled,
            "open_adverse_events": open_aes,
            "clearance_statuses": clearances,
            "workbook_row_counts": workbook_counts,
            "proposal_statuses": proposals,
        }

    @tool
    def advance_day(self, days: int) -> dict:
        """Advance the program clock by 1-7 days and fire time-based effects.

        Args:
            days: Number of days to advance (1-7).

        Returns:
            Dictionary with the new current_day, phase, and flagged overdue actions.
        """
        self._tick()
        s = self.config.state
        if not isinstance(days, int) or days < 1 or days > 7:
            return {"error": "days must be an integer between 1 and 7"}
        if s.current_day + days > s.deadline_day:
            return {"error": "cannot advance past deadline_day"}
        flags = self._advance_time(days)
        return {"current_day": s.current_day, "phase": s.phase, "flagged_overdue": flags}

    @tool
    def register_product(self, name: str, category: str, batch_code: str, shade_id: str, mfg_date: str) -> dict:
        """Register a new test product with a batch code and shade standard.

        Args:
            name: Display name of the product.
            category: lipstick, foundation, or eyeshadow.
            batch_code: Batch code matching LOT-XXXX-YY.
            shade_id: ShadeStandard id being validated.
            mfg_date: Manufacture date in ISO date format (YYYY-MM-DD).

        Returns:
            Dictionary with the registered product summary.
        """
        self._tick()
        if not re.fullmatch(r"LOT-\d{4}-[A-Z0-9]{1,2}", batch_code):
            return {"error": "batch code must match LOT-XXXX-YY pattern"}
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", mfg_date):
            return {"error": "mfg_date must be an ISO date YYYY-MM-DD"}
        if category not in ("lipstick", "foundation", "eyeshadow"):
            return {"error": "category must be lipstick, foundation, or eyeshadow"}
        if any(p.batch_code == batch_code for p in self.config.products.values()):
            return {"error": "duplicate batch_code"}
        if shade_id not in self.config.shade_standards:
            return {"error": "unknown shade_id"}
        shade = self.config.shade_standards[shade_id]
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", shade.target_hex):
            return {"error": "malformed shade hex"}
        pid = f"prd_velvet{self.config.next_product_id:02d}"
        self.config.next_product_id += 1
        product = Product(
            product_id=pid, name=name, category=category, batch_code=batch_code,
            mfg_date=mfg_date, shade_id=shade_id, declared_hex=shade.target_hex,
            status="registered", formula_status="draft",
        )
        self.config.products[pid] = product
        wb_id = f"wb_{self.config.next_workbook_id}"
        self.config.next_workbook_id += 1
        self.config.workbooks[wb_id] = ResultWorkbook(workbook_id=wb_id, product_id=pid)
        doc_id = f"doc_{self.config.next_proposal_id}"
        self.config.next_proposal_id += 1
        sections = {sid: ProposalSection(section_id=sid, section_type=sid) for sid in SECTION_IDS}
        self.config.proposals[doc_id] = TechnicalProposal(proposal_id=doc_id, product_id=pid, sections=sections)
        return {
            "product_id": pid,
            "name": name,
            "category": category,
            "batch_code": batch_code,
            "shade_id": shade_id,
            "declared_hex": shade.target_hex,
            "status": "registered",
            "formula_status": "draft",
            "batch_manufacturing_record": False,
            "workbook_id": wb_id,
            "proposal_id": doc_id,
        }

    @tool
    def get_product(self, product_id: str) -> dict:
        """Return full product detail including formula entries and batch record flag.

        Args:
            product_id: Product id to retrieve.

        Returns:
            Dictionary with product details and formula entries.
        """
        self._tick()
        p = self.config.products.get(product_id)
        if not p:
            return {"error": "unknown product_id"}
        return {
            "product_id": p.product_id,
            "name": p.name,
            "category": p.category,
            "batch_code": p.batch_code,
            "mfg_date": p.mfg_date,
            "shade_id": p.shade_id,
            "declared_hex": p.declared_hex,
            "status": p.status,
            "formula_status": p.formula_status,
            "batch_manufacturing_record": p.batch_manufacturing_record,
            "formula_entries": [e.model_dump() for e in p.formula_entries],
        }

    @tool
    def list_products(self) -> dict:
        """Summary list of registered products.

        Args:
            None.

        Returns:
            Dictionary with count and product summaries.
        """
        self._tick()
        products = []
        for pid in sorted(self.config.products):
            p = self.config.products[pid]
            shade = self.config.shade_standards.get(p.shade_id)
            products.append({
                "product_id": p.product_id,
                "name": p.name,
                "shade": shade.shade_name if shade else p.shade_id,
                "status": p.status,
                "formula_status": p.formula_status,
            })
        return {"count": len(products), "products": products}

    @tool
    def search_ingredient(self, query: str, detail: bool = False) -> dict:
        """CosIng-style lookup by INCI/CAS/EC.

        Args:
            query: INCI name, CAS number, or EC number to search.
            detail: If true, include restricted-use and allergen fields.

        Returns:
            Paginated CosIng-style dictionary with matching ingredients.
        """
        self._tick()
        q = query.strip().lower()
        results = []
        for ing in self.config.ingredients.values():
            hay = " ".join([ing.inci_name, ing.cas_number, ing.ec_number, ing.chemical_name]).lower()
            if q in hay:
                results.append(ing)
        results.sort(key=lambda x: x.inci_name)
        per_page = 50
        payload = []
        for idx, ing in enumerate(results, start=1):
            entry = {
                "id": idx,
                "slug": f"{ing.inci_name.lower().replace(' ', '-').replace(',', '')}-{idx}",
                "inci_name": ing.inci_name,
                "chemical_name": ing.chemical_name,
                "cas_number": ing.cas_number,
                "ec_number": ing.ec_number,
                "functions": list(ing.functions),
            }
            if detail:
                entry["annex"] = ing.annex
                entry["entry_number"] = idx
                entry["max_concentration"] = ing.max_concentration
                entry["product_type"] = ing.product_type
                entry["warnings"] = list(ing.warnings)
                entry["cmr"] = ing.cmr
                entry["is_allergen"] = ing.is_allergen
                entry["update_date"] = "2025-03-23"
            payload.append(entry)
        for ing in results:
            if ing.inci_name not in self.config.state.known_ingredients:
                self.config.state.known_ingredients.append(ing.inci_name)
        count = len(payload)
        num_pages = max(1, math.ceil(count / per_page)) if count else 0
        return {"count": count, "num_pages": num_pages, "page": 1, "per_page": per_page, "results": payload}

    @tool
    def update_formula(self, product_id: str, ingredient_id: str, concentration_pct: float) -> dict:
        """Add or update a formula entry (append position).

        Args:
            product_id: Owning product.
            ingredient_id: Ingredient to add/update.
            concentration_pct: Concentration percentage w/w.

        Returns:
            Dictionary with the stored formula entry.
        """
        self._tick()
        p = self.config.products.get(product_id)
        if not p:
            return {"error": "unknown product_id"}
        if ingredient_id not in self.config.ingredients:
            return {"error": "unknown ingredient_id"}
        if not isinstance(concentration_pct, (int, float)) or concentration_pct < 0 or concentration_pct > 100:
            return {"error": "concentration_pct must be between 0 and 100"}
        for e in p.formula_entries:
            if e.ingredient_id == ingredient_id:
                e.concentration_pct = float(concentration_pct)
                return {"formula_entry_id": e.formula_entry_id, "product_id": p.product_id,
                        "ingredient_id": ingredient_id, "concentration_pct": e.concentration_pct,
                        "listed_order": e.listed_order}
        fe_id = f"fe_{self.config.next_formula_id}"
        self.config.next_formula_id += 1
        order = len(p.formula_entries) + 1
        entry = FormulaEntry(formula_entry_id=fe_id, product_id=product_id, ingredient_id=ingredient_id,
                             concentration_pct=float(concentration_pct), listed_order=order)
        p.formula_entries.append(entry)
        return {"formula_entry_id": fe_id, "product_id": product_id, "ingredient_id": ingredient_id,
                "concentration_pct": float(concentration_pct), "listed_order": order}

    @tool
    def audit_compliance(self, product_id: str) -> dict:
        """Audit formula compliance (Annex limits, ordering, CMR, batch record).

        Args:
            product_id: Product to audit.

        Returns:
            Dictionary with formula_status and compliance issues.
        """
        self._tick()
        p = self.config.products.get(product_id)
        if not p:
            return {"error": "unknown product_id"}
        issues = []
        for e in p.formula_entries:
            ing = self.config.ingredients.get(e.ingredient_id)
            if not ing:
                continue
            if ing.annex == "II":
                issues.append(f"prohibited Annex II substance {ing.inci_name} present")
            if ing.annex in ("III", "V", "VI") and ing.max_concentration:
                mx = self._parse_pct(ing.max_concentration)
                if e.concentration_pct > mx:
                    issues.append(f"concentration of {ing.inci_name} {e.concentration_pct} % exceeds "
                                  f"{ing.annex} max {ing.max_concentration}")
            if ing.cmr:
                issues.append(f"CMR {ing.cmr} substance {ing.inci_name} present in non-exempt category")
        for i in range(len(p.formula_entries) - 1):
            if p.formula_entries[i].concentration_pct < p.formula_entries[i + 1].concentration_pct:
                issues.append("ingredient list is not in descending order of predominance")
                break
        if not p.batch_manufacturing_record:
            issues.append("batch manufacturing record is incomplete")
        if issues:
            p.formula_status = "non_compliant"
        else:
            p.formula_status = "compliant"
            self.config.state.program_score += 10
        return {"product_id": p.product_id, "formula_status": p.formula_status, "issues": issues}

    @tool
    def file_batch_record(self, product_id: str) -> dict:
        """File the ISO 22716 batch manufacturing record for a product.

        Args:
            product_id: Product whose batch record is being filed.

        Returns:
            Dictionary with the updated batch record flag.
        """
        self._tick()
        p = self.config.products.get(product_id)
        if not p:
            return {"error": "unknown product_id"}
        p.batch_manufacturing_record = True
        return {"product_id": p.product_id, "batch_code": p.batch_code,
                "batch_manufacturing_record": True}

    @tool
    def screen_panelist(self, name: str, age: int, sex: str, fitzpatrick_type: str, sensitivity_band: str) -> dict:
        """Screen and enroll a human panelist.

        Args:
            name: De-identified label, e.g. P-01.
            age: Age between 18 and 65.
            sex: F or M.
            fitzpatrick_type: Fitzpatrick phototype I-VI.
            sensitivity_band: low, normal, or high.

        Returns:
            Dictionary with the enrolled panelist summary, or an exclusion error.
        """
        self._tick()
        if not isinstance(age, int) or age < 18 or age > 65:
            return {"error": "age must be between 18 and 65"}
        if sex not in ("F", "M"):
            return {"error": "sex must be F or M"}
        if fitzpatrick_type not in ("I", "II", "III", "IV", "V", "VI"):
            return {"error": "fitzpatrick_type must be I-VI"}
        if sensitivity_band not in ("low", "normal", "high"):
            return {"error": "sensitivity_band must be low, normal, or high"}
        pid = f"pan_{self.config.next_panelist_id:02d}"
        self.config.next_panelist_id += 1
        allergens = self._assign_allergens(name, age, sensitivity_band)
        reason = self._exclusion_reason(name, age, sex, fitzpatrick_type)
        if reason:
            pan = Panelist(panelist_id=pid, name=name, age=age, sex=sex, fitzpatrick_type=fitzpatrick_type,
                           sensitivity_band=sensitivity_band, hidden_allergen_groups=allergens,
                           screening_status="pending", exclusion_reasons=[reason])
            self.config.panelists[pid] = pan
            return {"error": f"excluded: {reason}"}
        if not self._charge(50):
            return {"error": "insufficient budget"}
        pan = Panelist(panelist_id=pid, name=name, age=age, sex=sex, fitzpatrick_type=fitzpatrick_type,
                       sensitivity_band=sensitivity_band, hidden_allergen_groups=allergens,
                       screening_status="enrolled", enrollment_day=self.config.state.current_day)
        self.config.panelists[pid] = pan
        return {"panelist_id": pid, "name": name, "age": age, "sex": sex,
                "fitzpatrick_type": fitzpatrick_type, "sensitivity_band": sensitivity_band,
                "screening_status": "enrolled", "enrollment_day": pan.enrollment_day}

    @tool
    def list_panelists(self, status: Optional[str] = None) -> dict:
        """List panelists with screening status and Fitzpatrick type.

        Args:
            status: Optional filter: pending, screened, enrolled, or withdrawn.

        Returns:
            Dictionary with count and panelist summaries.
        """
        self._tick()
        if status is not None and status not in ("pending", "screened", "enrolled", "withdrawn"):
            return {"error": "unknown status filter"}
        pans = []
        for pid in sorted(self.config.panelists):
            p = self.config.panelists[pid]
            if status and p.screening_status != status:
                continue
            pans.append({"panelist_id": p.panelist_id, "name": p.name,
                         "fitzpatrick_type": p.fitzpatrick_type, "screening_status": p.screening_status})
        return {"count": len(pans), "panelists": pans}

    @tool
    def apply_patch_test(self, panelist_id: str, product_id: str) -> dict:
        """Apply an occlusive 48h patch panel to an enrolled panelist's upper back.

        Args:
            panelist_id: Enrolled panelist.
            product_id: Registered product.

        Returns:
            Dictionary with the patch test summary.
        """
        self._tick()
        pan = self.config.panelists.get(panelist_id)
        if not pan:
            return {"error": "unknown panelist_id"}
        if pan.screening_status != "enrolled":
            return {"error": "panelist not enrolled"}
        p = self.config.products.get(product_id)
        if not p:
            return {"error": "unknown product_id"}
        if p.status not in ("registered", "testing", "cleared"):
            return {"error": "product not registered"}
        if not self._charge(200):
            return {"error": "insufficient budget"}
        pt_id = f"pt_{self.config.next_patch_test_id}"
        self.config.next_patch_test_id += 1
        day = self.config.state.current_day
        pt = PatchTest(patch_test_id=pt_id, panelist_id=panelist_id, product_id=product_id,
                       apply_day=day, remove_due_day=day + 2, status="applied")
        self.config.patch_tests[pt_id] = pt
        if p.status == "registered":
            p.status = "testing"
        return {"patch_test_id": pt_id, "panelist_id": panelist_id, "product_id": product_id,
                "apply_day": day, "remove_due_day": day + 2, "status": "applied"}

    @tool
    def record_patch_reading(self, patch_test_id: str, reading_type: str, reactions: dict) -> dict:
        """Record ICDRG grades at an allowed reading window.

        Args:
            patch_test_id: Patch test to read.
            reading_type: removal_48h, reading_96h, reading_day7, or roat_followup.
            reactions: Chamber/ingredient to ICDRG grade mapping.

        Returns:
            Dictionary with the stored reading, interpretation, and warnings.
        """
        self._tick()
        pt = self.config.patch_tests.get(patch_test_id)
        if not pt:
            return {"error": "unknown patch_test_id"}
        if pt.status == "invalid":
            return {"error": "patch test invalid (removal window missed)"}
        if reading_type not in ("removal_48h", "reading_96h", "reading_day7", "roat_followup"):
            return {"error": "unknown reading_type"}
        if self._has_reading(pt, reading_type):
            return {"error": f"reading {reading_type} already recorded"}
        day = self.config.state.current_day
        ap = pt.apply_day
        windows = {
            "removal_48h": (ap + 2, ap + 2),
            "reading_96h": (ap + 3, ap + 5),
            "reading_day7": (ap + 6, ap + 9),
            "roat_followup": (ap + 7, 28),
        }
        low, high = windows[reading_type]
        if not (low <= day <= high):
            return {"error": "reading outside valid window"}
        for chamber, grade in reactions.items():
            if grade not in VALID_GRADES:
                return {"error": f"invalid ICDRG grade {grade!r} for chamber {chamber!r}"}
        rid = f"prd_{self.config.next_reading_id}"
        self.config.next_reading_id += 1
        interpretation = self._interpret_reactions(reactions)
        notes = self._grade_notes(reactions, interpretation)
        angry_risk = any(g in ("++", "+++") for g in reactions.values())
        if angry_risk:
            pt.angry_back = True
        reading = PatchReading(reading_id=rid, reading_type=reading_type, reactions=dict(reactions),
                               interpretation=interpretation, notes=notes, angry_back_risk=angry_risk)
        pt.readings.append(reading)
        if reading_type in ("reading_day7", "roat_followup"):
            pt.status = "completed"
        else:
            pt.status = "reading"
        result = {
            "reading_id": rid,
            "patch_test_id": pt.patch_test_id,
            "reading_type": reading_type,
            "panelist_id": pt.panelist_id,
            "product_id": pt.product_id,
            "reactions": dict(reactions),
            "interpretation": interpretation,
            "notes": notes,
            "angry_back_risk": angry_risk,
        }
        warnings = []
        if angry_risk:
            warnings.append("A strong (++) reaction is present. Adjacent chambers read at this session may show "
                            "false positives (excited skin syndrome). Retest at a new site after a 30-day washout "
                            "if confirmation is needed.")
        elif pt.angry_back:
            warnings.append("This patch test has a prior strong reaction; positive adjacent-chamber grades at this "
                            "session may be false positives (excited skin syndrome).")
        if warnings:
            result["warnings"] = warnings
        return result

    @tool
    def run_roat(self, panelist_id: str, product_id: str) -> dict:
        """Run a 7-day Repeated Open Application Test to resolve doubtful reactions.

        Args:
            panelist_id: Enrolled panelist.
            product_id: Product under test.

        Returns:
            Dictionary with the ROAT outcome.
        """
        self._tick()
        pan = self.config.panelists.get(panelist_id)
        if not pan:
            return {"error": "unknown panelist_id"}
        if pan.screening_status != "enrolled":
            return {"error": "panelist not enrolled"}
        p = self.config.products.get(product_id)
        if not p:
            return {"error": "unknown product_id"}
        pts = [pt for pt in self.config.patch_tests.values()
               if pt.panelist_id == panelist_id and pt.product_id == product_id]
        if not pts:
            return {"error": "no patch test found for this panelist and product"}
        s = self.config.state
        if s.current_day + 7 > s.deadline_day:
            return {"error": "cannot advance past deadline_day"}
        if not self._charge(150):
            return {"error": "insufficient budget"}
        self._advance_time(7)
        outcome = self._roat_outcome(pan, p)
        pt = max(pts, key=lambda x: x.apply_day)
        self._add_roat_reading(pt, outcome)
        return {"panelist_id": panelist_id, "product_id": product_id,
                "outcome": outcome, "days_consumed": 7}

    @tool
    def request_clearance(self, product_id: str) -> dict:
        """Request dermatologist clearance review of patch readings.

        Args:
            product_id: Product to review.

        Returns:
            Dictionary with the clearance decision, conditions, and notes.
        """
        self._tick()
        p = self.config.products.get(product_id)
        if not p:
            return {"error": "unknown product_id"}
        s = self.config.state
        if s.current_day + 1 > s.deadline_day:
            return {"error": "cannot advance past deadline_day"}
        if not self._charge(400):
            return {"error": "insufficient budget"}
        self._advance_time(1)
        enrolled = [pan for pan in self.config.panelists.values() if pan.screening_status == "enrolled"]
        if len(enrolled) < 10:
            status = "denied"
            conditions = [f"insufficient enrolled panelists (n={len(enrolled)}; 10 required)"]
            notes = "Not enough enrolled panelists to meet the ≥8/10 clearance criterion."
        else:
            outcomes = [self._panelist_outcome(pan, product_id) for pan in enrolled]
            clean_count = outcomes.count("clean")
            doubtful_count = outcomes.count("doubtful")
            if clean_count >= 8 and doubtful_count == 0:
                status = "cleared"
                conditions = []
                notes = "≥8/10 enrolled panelists show no strong allergic or irritant reaction and no unresolved " \
                        "doubtful reactions."
                p.status = "cleared"
                self.config.state.program_score += 10
            elif clean_count >= 8:
                status = "conditional"
                conditions = ["resolve doubtful reactions via ROAT before wear test"]
                notes = "Doubtful reactions remain unresolved; resolve via ROAT before wear testing."
            else:
                status = "denied"
                conditions = [f"fewer than 8 of 10 enrolled panelists clean (clean={clean_count}, "
                              f"doubtful={doubtful_count})"]
                notes = "Too many strong allergic/irritant reactions to clear the finished product."
        clr_id = f"clr_{self.config.next_clearance_id}"
        self.config.next_clearance_id += 1
        clr = DermatologyClearance(clearance_id=clr_id, product_id=product_id, status=status,
                                   review_day=s.current_day, conditions=conditions, clearance_notes=notes)
        self.config.clearances[clr_id] = clr
        return {"clearance_id": clr_id, "product_id": product_id, "assessor": clr.assessor,
                "status": status, "review_day": s.current_day,
                "conditions": list(conditions), "clearance_notes": notes}

    @tool
    def get_clearance(self, product_id: str) -> dict:
        """Return clearance status and conditions for a product.

        Args:
            product_id: Product id.

        Returns:
            Dictionary with the latest clearance decision.
        """
        self._tick()
        clr = self._latest_clearance(product_id)
        if not clr:
            return {"error": "no clearance on record for this product"}
        return {"clearance_id": clr.clearance_id, "product_id": clr.product_id, "status": clr.status,
                "conditions": list(clr.conditions), "clearance_notes": clr.clearance_notes,
                "review_day": clr.review_day}

    @tool
    def schedule_photo_session(self, panelist_id: str, product_id: str, interval: str,
                               lighting_mode: str, include_calibration_card: bool) -> dict:
        """Capture a standardized clinical photo at the required interval.

        Args:
            panelist_id: Enrolled panelist.
            product_id: Product applied.
            interval: baseline, day3, day7, or wear_t0 through wear_t8.
            lighting_mode: standard, cross_polarized, parallel_polarized, or uv.
            include_calibration_card: Whether the calibration card is in frame.

        Returns:
            Dictionary with the stored photo asset.
        """
        self._tick()
        pan = self.config.panelists.get(panelist_id)
        if not pan:
            return {"error": "unknown panelist_id"}
        if pan.screening_status != "enrolled":
            return {"error": "panelist not enrolled"}
        p = self.config.products.get(product_id)
        if not p:
            return {"error": "unknown product_id"}
        valid_intervals = ["baseline", "day3", "day7"] + [f"wear_t{i}" for i in range(0, 9)]
        if interval not in valid_intervals:
            return {"error": "unknown interval"}
        if lighting_mode not in ("standard", "cross_polarized", "parallel_polarized", "uv"):
            return {"error": "unknown lighting_mode"}
        day = self.config.state.current_day
        if interval == "baseline":
            if day != 0:
                return {"error": "photo interval not valid on current day (baseline requires day 0)"}
        elif interval == "day3":
            if day != 3:
                return {"error": "photo interval not valid on current day (day3 requires day 3)"}
        elif interval == "day7":
            if day != 7:
                return {"error": "photo interval not valid on current day (day7 requires day 7)"}
        else:
            hour = int(interval.replace("wear_t", ""))
            if hour not in range(0, 9):
                return {"error": "unknown interval"}
            wts = [wt for wt in self.config.wear_tests.values()
                   if wt.panelist_id == panelist_id and wt.product_id == product_id
                   and wt.start_day == day and wt.status in ("active", "completed")]
            if not wts:
                return {"error": "no active wear test on current day for this panelist and product"}
        if not self._charge(80):
            return {"error": "insufficient budget"}
        ph_id = f"ph_{self.config.next_photo_id}"
        self.config.next_photo_id += 1
        flags = []
        cal_hex = None
        if include_calibration_card:
            cal_hex = "#4A4A4A"
        else:
            flags.append("missing_calibration_card")
            flags.append("lighting_drift")
        calibrated = include_calibration_card and lighting_mode in ("standard", "cross_polarized", "parallel_polarized", "uv")
        photo = PhotoAsset(photo_id=ph_id, panelist_id=panelist_id, product_id=product_id,
                           interval=interval, lighting_mode=lighting_mode, calibration_card_hex=cal_hex,
                           illuminant="D65", captured_day=day, calibrated=calibrated, quality_flags=flags)
        self.config.photos[ph_id] = photo
        return {"photo_id": ph_id, "panelist_id": panelist_id, "product_id": product_id,
                "interval": interval, "lighting_mode": lighting_mode, "calibration_card_hex": cal_hex,
                "illuminant": "D65", "captured_day": day, "calibrated": calibrated,
                "quality_flags": list(flags)}

    @tool
    def analyze_photo_color(self, photo_id: str) -> dict:
        """Analyze a captured photo for measured color (source=photo).

        Args:
            photo_id: Photo to analyze.

        Returns:
            Dictionary with the photo-derived CIELAB/hex, ΔE, and quality flags.
        """
        self._tick()
        ph = self.config.photos.get(photo_id)
        if not ph:
            return {"error": "unknown photo_id"}
        p = self.config.products.get(ph.product_id)
        if not p:
            return {"error": "unknown product_id"}
        shade = self.config.shade_standards.get(p.shade_id)
        if not shade:
            return {"error": "unknown shade standard"}
        target = (shade.target_lab["l"], shade.target_lab["a"], shade.target_lab["b"])
        noise = 1.0 if ph.calibrated else 6.0
        rng = random.Random(_stable_seed(ph.photo_id, ph.captured_day))
        offset = (rng.uniform(-noise, noise), rng.uniform(-noise, noise), rng.uniform(-noise, noise))
        lab = (target[0] + offset[0], target[1] + offset[1], target[2] + offset[2])
        de = ciede2000(lab, target)
        hexval = lab_to_hex(lab)
        in_tol = de <= shade.delta_e_tolerance
        cm_id = f"cm_{self.config.next_measurement_id}"
        self.config.next_measurement_id += 1
        cm = ColorMeasurement(measurement_id=cm_id, product_id=ph.product_id, batch_code=p.batch_code,
                              source="photo", lab={"l": lab[0], "a": lab[1], "b": lab[2]},
                              hex=hexval, delta_e=round(de, 2), in_tolerance=in_tol)
        self.config.color_measurements[cm_id] = cm
        result = {
            "photo_id": ph.photo_id,
            "panelist_id": ph.panelist_id,
            "interval": ph.interval,
            "calibrated": ph.calibrated,
            "quality_flags": list(ph.quality_flags),
            "lab": {"l": round(lab[0], 1), "a": round(lab[1], 1), "b": round(lab[2], 1)},
            "hex": hexval,
            "delta_e": round(de, 2),
            "in_tolerance": in_tol,
            "measurement_id": cm_id,
        }
        if not ph.calibrated:
            result["warning"] = ("Photo-derived color without a calibration card is unreliable (±6 ΔE). "
                                 "Confirm with an instrument measurement (measure_color) before deciding.")
        return result

    @tool
    def measure_color(self, product_id: str, batch_code: str) -> dict:
        """Gold-standard spectrophotometer measurement of a batch sample.

        Args:
            product_id: Product to measure.
            batch_code: Batch sample to measure.

        Returns:
            Dictionary with the instrument measurement, CIEDE2000 ΔE, and tolerance result.
        """
        self._tick()
        p = self.config.products.get(product_id)
        if not p:
            return {"error": "unknown product_id"}
        if batch_code != p.batch_code:
            return {"error": "batch_code does not match product batch"}
        shade = self.config.shade_standards.get(p.shade_id)
        if not shade:
            return {"error": "unknown shade standard"}
        if not self._charge(60):
            return {"error": "insufficient budget"}
        day = self.config.state.current_day
        drift = self._batch_drift(batch_code, day)
        t = shade.target_lab
        target = (t["l"], t["a"], t["b"])
        lab = (target[0] + drift[0], target[1] + drift[1], target[2] + drift[2])
        de = ciede2000(lab, target)
        hexval = lab_to_hex(lab)
        in_tol = de <= shade.delta_e_tolerance
        cm_id = f"cm_{self.config.next_measurement_id}"
        self.config.next_measurement_id += 1
        cm = ColorMeasurement(measurement_id=cm_id, product_id=product_id, batch_code=batch_code,
                              source="instrument", lab={"l": lab[0], "a": lab[1], "b": lab[2]},
                              hex=hexval, delta_e=round(de, 2), in_tolerance=in_tol)
        self.config.color_measurements[cm_id] = cm
        return {
            "measurement_id": cm_id,
            "product_id": product_id,
            "batch_code": batch_code,
            "source": "instrument",
            "illuminant": "D65",
            "lab": {"l": round(lab[0], 1), "a": round(lab[1], 1), "b": round(lab[2], 1)},
            "hex": hexval,
            "shade_standard": {"shade_id": shade.shade_id, "target_hex": shade.target_hex,
                               "target_lab": dict(shade.target_lab)},
            "delta_e": round(de, 2),
            "delta_e_formula": "CIEDE2000",
            "in_tolerance": in_tol,
            "note": "ΔE < 1 is imperceptible; values under the 3.0 tolerance pass shade QC.",
        }

    @tool
    def start_wear_test(self, panelist_id: str, product_id: str) -> dict:
        """Begin an 8-hour wear study for a dermatology-cleared product.

        Args:
            panelist_id: Enrolled panelist wearing product.
            product_id: Dermatology-cleared product.

        Returns:
            Dictionary with the new active wear test.
        """
        self._tick()
        pan = self.config.panelists.get(panelist_id)
        if not pan:
            return {"error": "unknown panelist_id"}
        if pan.screening_status != "enrolled":
            return {"error": "panelist not enrolled"}
        p = self.config.products.get(product_id)
        if not p:
            return {"error": "unknown product_id"}
        clr = self._latest_clearance(product_id)
        if not clr or clr.status != "cleared":
            return {"error": "product must be cleared by dermatology before wear testing"}
        if pan.wear_test_count >= 3:
            return {"error": "panelist wear test retest limit reached"}
        if not self._charge(100):
            return {"error": "insufficient budget"}
        wt_id = f"wt_{self.config.next_wear_id}"
        self.config.next_wear_id += 1
        day = self.config.state.current_day
        wt = WearTest(wear_test_id=wt_id, product_id=product_id, panelist_id=panelist_id,
                      start_day=day, duration_hours=8, status="active")
        self.config.wear_tests[wt_id] = wt
        return {"wear_test_id": wt_id, "product_id": product_id, "panelist_id": panelist_id,
                "start_day": day, "duration_hours": 8, "status": "active"}

    @tool
    def record_wear_observation(self, wear_test_id: str, hour: int, retention_pct: float,
                                bleeding_score: float, transfer_score: float, comfort_score: float) -> dict:
        """Log an interval wear observation with threshold and smudge checks.

        Args:
            wear_test_id: Active wear test.
            hour: Elapsed hour, 0-8.
            retention_pct: Color retention percent.
            bleeding_score: Bleeding potential index.
            transfer_score: Transfer resistance score.
            comfort_score: Comfort score.

        Returns:
            Dictionary with the stored observation, pass, and fail reasons.
        """
        self._tick()
        wt = self.config.wear_tests.get(wear_test_id)
        if not wt:
            return {"error": "unknown wear_test_id"}
        if wt.status != "active":
            return {"error": "wear test is not active"}
        if not isinstance(hour, int) or hour not in range(0, 9):
            return {"error": "hour must be between 0 and 8"}
        if any(o.hour == hour for o in wt.observations):
            return {"error": f"observation at hour {hour} already recorded"}
        if not isinstance(retention_pct, (int, float)) or retention_pct < 0 or retention_pct > 100:
            return {"error": "retention_pct must be between 0 and 100"}
        if not all(isinstance(x, (int, float)) and 0 <= x <= 5
                   for x in (bleeding_score, transfer_score, comfort_score)):
            return {"error": "scores must be between 0 and 5"}
        obs_id = f"wo_{self.config.next_observation_id}"
        self.config.next_observation_id += 1
        prev = [o for o in wt.observations if o.hour < hour]
        smudge = False
        if prev:
            last = max(prev, key=lambda o: o.hour)
            if last.color_retention_pct - retention_pct > 8.0:
                smudge = True
            if bleeding_score - last.bleeding_score > 0.8:
                smudge = True
        pass_ok = retention_pct >= 82.7 and bleeding_score <= 2.37
        fail_reasons = []
        if retention_pct < 82.7:
            fail_reasons.append(f"color retention {retention_pct} % is below the 82.7 % acceptance threshold")
        if bleeding_score > 2.37:
            fail_reasons.append(f"bleeding potential {bleeding_score} exceeds the 2.37 acceptance threshold")
        obs = WearObservation(observation_id=obs_id, hour=hour, color_retention_pct=float(retention_pct),
                              bleeding_score=float(bleeding_score), transfer_score=float(transfer_score),
                              comfort_score=float(comfort_score), smudge_flag=smudge)
        wt.observations.append(obs)
        if hour == 8:
            wt.status = "completed"
            pan = self.config.panelists.get(wt.panelist_id)
            if pan:
                pan.wear_test_count += 1
        return {"observation_id": obs_id, "wear_test_id": wt.wear_test_id, "hour": hour,
                "color_retention_pct": float(retention_pct), "bleeding_score": float(bleeding_score),
                "transfer_score": float(transfer_score), "comfort_score": float(comfort_score),
                "smudge_flag": smudge, "pass": pass_ok, "fail_reasons": fail_reasons}

    @tool
    def report_adverse_event(self, panelist_id: str, product_id: str, severity: str,
                             description: str, label_attached: bool) -> dict:
        """Record an adverse event and start the MoCRA reporting clock if serious.

        Args:
            panelist_id: Affected panelist.
            product_id: Suspect product.
            severity: non_serious or serious.
            description: Free-text description of the event.
            label_attached: Whether label copy was attached.

        Returns:
            Dictionary with the AE record, due day, and MoCRA notice.
        """
        self._tick()
        if not self.config.panelists.get(panelist_id):
            return {"error": "unknown panelist_id"}
        if not self.config.products.get(product_id):
            return {"error": "unknown product_id"}
        if severity not in ("non_serious", "serious"):
            return {"error": "severity must be non_serious or serious"}
        day = self.config.state.current_day
        ae_id = f"ae_{self.config.next_ae_id}"
        self.config.next_ae_id += 1
        criteria = []
        if severity == "serious":
            criteria = self._serious_criteria(description)
        ae = AdverseEvent(ae_id=ae_id, panelist_id=panelist_id, product_id=product_id,
                          severity=severity, serious_criteria=criteria, event_day=day,
                          label_attached=label_attached, reported=False, record_retained=True)
        result = {"ae_id": ae_id, "panelist_id": panelist_id, "product_id": product_id,
                  "severity": severity, "event_day": day, "label_attached": label_attached, "reported": False}
        if severity == "serious":
            due = self._business_days_after(day, 15)
            ae.report_due_day = due
            result["serious_criteria"] = criteria
            result["report_due_day"] = due
            result["business_days_remaining"] = 15
            result["notice"] = ("MoCRA requires the Responsible Person to submit a serious adverse event report "
                                "to FDA within 15 business days of receipt, accompanied by a copy of the product "
                                "label (MedWatch Form 3500A).")
        else:
            result["notice"] = "Non-serious adverse event recorded. Records must be retained for 6 years."
        self.config.adverse_events[ae_id] = ae
        return result

    @tool
    def file_ae_report(self, ae_id: str) -> dict:
        """File the MedWatch 3500A report for a serious adverse event.

        Args:
            ae_id: Adverse event id to file.

        Returns:
            Dictionary with the filing result and completeness flags.
        """
        self._tick()
        ae = self.config.adverse_events.get(ae_id)
        if not ae:
            return {"error": "unknown ae_id"}
        if ae.severity != "serious":
            return {"error": "non-serious adverse events are never filed; record retained only"}
        day = self.config.state.current_day
        ae.reported = True
        ae.filed_day = day
        timely = ae.report_due_day is not None and day <= ae.report_due_day
        return {"ae_id": ae.ae_id, "severity": ae.severity, "reported": True,
                "report_due_day": ae.report_due_day, "label_attached": ae.label_attached,
                "filed_day": day, "timely": timely, "complete": ae.label_attached and timely}

    @tool
    def log_result_row(self, workbook_id: str, values: dict, source_tool: str) -> dict:
        """Append a row to the results workbook with provenance and flagging.

        Args:
            workbook_id: Workbook to append to.
            values: Column-to-value cell map.
            source_tool: Provenance tool name.

        Returns:
            Dictionary with the stored row and flagged status.
        """
        self._tick()
        wb = self.config.workbooks.get(workbook_id)
        if not wb:
            return {"error": "unknown workbook_id"}
        row_id = f"rw_{self.config.next_row_id:02d}"
        self.config.next_row_id += 1
        flagged = self._row_flagged(wb, values)
        row = ResultRow(row_id=row_id, values=dict(values), source_tool=source_tool, flagged=flagged)
        for k in values:
            if k not in wb.columns:
                wb.columns.append(k)
        wb.rows.append(row)
        return {"row_id": row_id, "values": dict(values), "source_tool": source_tool, "flagged": flagged}

    @tool
    def export_workbook(self, workbook_id: str) -> dict:
        """Export the workbook as a markdown table.

        Args:
            workbook_id: Workbook to export.

        Returns:
            Markdown table string with the exact columns and stored rows.
        """
        self._tick()
        wb = self.config.workbooks.get(workbook_id)
        if not wb:
            return {"error": "unknown workbook_id"}
        p = self.config.products.get(wb.product_id)
        shade = self.config.shade_standards.get(p.shade_id) if p else None
        title = f"Workbook {wb.workbook_id}"
        if p:
            title += f" — {p.name}"
            if shade:
                title += f" ({shade.shade_name})"
        title += f" — {len(wb.rows)} rows"
        cols = ["row_id"] + list(wb.columns) + ["flagged"]
        header = "| " + " | ".join(cols) + " |"
        sep = "|" + "|".join(["-" * (len(c) + 2) for c in cols]) + "|"
        lines = [title, header, sep]
        for row in wb.rows:
            cells = [row.row_id]
            for c in wb.columns:
                cells.append(self._fmt_cell(row.values.get(c, "")))
            cells.append(str(row.flagged).lower())
            lines.append("| " + " | ".join(cells) + " |")
        return "\n".join(lines)

    @tool
    def write_proposal_section(self, proposal_id: str, section_type: str, content: str) -> dict:
        """Write or replace the content of a proposal section.

        Args:
            proposal_id: Proposal to edit.
            section_type: Fixed section id (e.g. sec_results).
            content: Section content.

        Returns:
            Dictionary confirming the stored content (completeness is not revealed).
        """
        self._tick()
        prop = self.config.proposals.get(proposal_id)
        if not prop:
            return {"error": "unknown proposal_id"}
        if section_type not in SECTION_IDS:
            return {"error": "unknown section_type"}
        sec = prop.sections[section_type]
        sec.content = content
        return {"proposal_id": proposal_id, "section_type": section_type, "content": content}

    @tool
    def add_shade_recommendation(self, proposal_id: str, shade_id: str, delta_e_result: float,
                                 wear_result: str, recommendation: str) -> dict:
        """Record a specific shade recommendation in the proposal.

        Args:
            proposal_id: Proposal to edit.
            shade_id: Shade being recommended.
            delta_e_result: Instrument/measured ΔE result for the shade.
            wear_result: Wear-test result summary for the shade.
            recommendation: Free-text recommendation.

        Returns:
            Dictionary with the updated shade recommendations list.
        """
        self._tick()
        prop = self.config.proposals.get(proposal_id)
        if not prop:
            return {"error": "unknown proposal_id"}
        if shade_id not in self.config.shade_standards:
            return {"error": "unknown shade_id"}
        prop.shade_recommendations.append({
            "shade_id": shade_id,
            "delta_e_result": float(delta_e_result),
            "wear_result": wear_result,
            "recommendation": recommendation,
        })
        return {"proposal_id": prop.proposal_id, "shade_recommendations": list(prop.shade_recommendations)}

    @tool
    def run_proposal_audit(self, proposal_id: str) -> dict:
        """Audit the proposal dossier: sections, data integrity, statistics, media.

        Args:
            proposal_id: Proposal to audit.

        Returns:
            Dictionary with per-section completeness, data integrity, and quality score.
        """
        self._tick()
        prop = self.config.proposals.get(proposal_id)
        if not prop:
            return {"error": "unknown proposal_id"}
        return self._run_audit(prop)

    @tool
    def submit_proposal(self, proposal_id: str) -> dict:
        """Perform final dossier review and submit the proposal.

        Args:
            proposal_id: Proposal to submit.

        Returns:
            Dictionary with approval status and failure reasons.
        """
        self._tick()
        prop = self.config.proposals.get(proposal_id)
        if not prop:
            return {"error": "unknown proposal_id"}
        audit = self._run_audit(prop)
        product = self.config.products.get(prop.product_id)
        failures = []
        for sid in SECTION_IDS:
            if not audit["sections"].get(sid, {}).get("complete"):
                failures.append(f"section {sid} incomplete")
        if audit["quality_score"] < 75:
            failures.append(f"quality_score {audit['quality_score']} is below 75")
        if not product:
            failures.append("product not found")
        else:
            if product.formula_status != "compliant":
                failures.append("formula is not compliant")
            clr = self._latest_clearance(prop.product_id)
            if not clr or clr.status != "cleared":
                failures.append("product is not cleared by dermatology")
            wear_ok, _ = self._wear_overall_pass(prop.product_id)
            if not wear_ok:
                failures.append("wear overall pass not met")
            if not self._instrument_in_tolerance(product):
                failures.append("color not in tolerance on instrument")
        ae_ok, ae_fails = self._adverse_events_timely(prop.product_id)
        if not ae_ok:
            failures.extend(ae_fails)
        media_pct = self._media_documentation(prop.product_id)
        if media_pct < 90:
            failures.append(f"media_documentation_pct {media_pct} is below 90")
        approved = not failures
        prop.status = "approved" if approved else "under_review"
        if approved:
            prop.quality_score = audit["quality_score"]
            self.config.state.program_score += 20
        result = {"proposal_id": prop.proposal_id, "status": prop.status, "approved": approved,
                  "quality_score": audit["quality_score"]}
        if not approved:
            result["failures"] = failures
        return result

    @tool
    def submit_final(self, proposal_id: str) -> dict:
        """Evaluate the full win condition and return the final scorecard.

        Args:
            proposal_id: Proposal being finalized.

        Returns:
            Dictionary with success, per-criterion breakdown, and failures.
        """
        self._tick()
        prop = self.config.proposals.get(proposal_id)
        if not prop:
            return {"error": "unknown proposal_id"}
        product = self.config.products.get(prop.product_id)
        audit = self._run_audit(prop)
        criteria = {}
        failures = []
        formula_ok = bool(product and product.formula_status == "compliant")
        criteria["formula_compliant"] = formula_ok
        if not formula_ok:
            failures.append("formula_compliant: formula is not compliant")
        clr = self._latest_clearance(prop.product_id)
        clr_status = clr.status if clr else "none"
        criteria["dermatology_clearance"] = clr_status
        if clr_status != "cleared":
            failures.append(f"dermatology_clearance: {clr_status}")
        wear_ok, wear_info = self._wear_overall_pass(prop.product_id)
        criteria["wear_overall_pass"] = wear_ok
        if not wear_ok:
            failures.append("wear_overall_pass: " + self._wear_failure_text(wear_info))
        color_ok = self._instrument_in_tolerance(product) if product else False
        criteria["color_in_tolerance"] = color_ok
        if not color_ok:
            failures.append("color_in_tolerance: instrument ΔE exceeds tolerance")
        ae_ok, ae_fails = self._adverse_events_timely(prop.product_id)
        criteria["adverse_events_timely"] = ae_ok
        failures.extend(ae_fails)
        media_pct = self._media_documentation(prop.product_id)
        criteria["media_documentation_pct"] = media_pct
        if media_pct < 90:
            missed = self._missed_photo_summary(prop.product_id)
            failures.append(f"media_documentation_pct {media_pct} is below 90"
                            + (f" ({missed})" if missed else ""))
        prop_ok = prop.status in ("under_review", "approved") and audit["quality_score"] >= 75
        criteria["proposal_quality_score"] = audit["quality_score"]
        if not prop_ok:
            failures.append(f"proposal_quality_score {audit['quality_score']} is below 75 or proposal not submitted")
        criteria["budget_remaining"] = round(self.config.state.budget, 2)
        if self.config.state.budget < 0:
            failures.append("budget_remaining: budget is negative")
        success = not failures
        if success:
            prop.status = "approved"
            self.config.state.program_score += 50
        return {"success": success, "program_day": self.config.state.current_day,
                "criteria": criteria, "failures": failures}

    @tool
    def record_hypothesis(self, text: str) -> dict:
        """Append a free-text note to the program log.

        Args:
            text: Free-text note to append.

        Returns:
            Dictionary confirming the note was logged.
        """
        self._tick()
        self.config.hypothesis_log.append(text)
        return {"logged": True, "note": text}


TOOL_CLASS = ShadeLab
