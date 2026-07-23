"""
TheSynthesisLab — Academic Chemistry Research Laboratory environment.

Database schema & tool class for discovering hidden reaction pathways,
condition-dependent yields, catalyst gating, and side-reaction cascades.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class NMRPeak(BaseModel):
    """A single ¹H NMR signal."""
    chemical_shift: float = Field(..., ge=0, le=15, description="Chemical shift in ppm")
    multiplicity: str = Field(..., pattern=r"^(s|d|t|q|m|dd|dt|br)$", description="Multiplicity: s, d, t, q, m, dd, dt, or br (broad)")
    integration: int = Field(..., ge=1, description="Integration (number of protons)")


class IRBand(BaseModel):
    """A single IR absorption band."""
    wavenumber: float = Field(..., ge=400, le=4000, description="Wavenumber in cm⁻¹")
    intensity: str = Field(..., pattern=r"^(s|m|w|br)$", description="Intensity: s (strong), m (medium), w (weak), br (broad)")
    bond_type: str = Field(..., description="Bond type, e.g. 'C=O', 'O-H', 'C=C'")


class Compound(BaseModel):
    """A distinct molecule in the environment."""
    compound_id: str = Field(..., description="Unique identifier, e.g. 'cmp-001'")
    name: str = Field(..., description="IUPAC-like or common name")
    formula: str = Field(..., description="Empirical formula, e.g. 'C7H6O'")
    structure_hint: str = Field(default="", description="Qualitative functional-group description")
    compound_class: str = Field(default="unknown", description="One of: alkane, alkene, alcohol, aldehyde, ketone, carboxylic_acid, ester, ether, amine, amide, aromatic, phenol, halide, epoxide, lactone, heterocycle, diol, enone, nitrile, target")
    visible_nmr_peaks: List[NMRPeak] = Field(default_factory=list, description="Simplified ¹H NMR fingerprint")
    visible_ir_bands: List[IRBand] = Field(default_factory=list, description="Key IR stretches")
    smiles: str = Field(default="", description="SMILES notation — NEVER returned to user")
    is_reagent: bool = Field(default=False, description="True if initially in ChemicalInventory")
    is_discovered: bool = Field(default=False, description="True if produced or a reagent")
    melting_point: Optional[str] = Field(default=None, description="Observed melting point range, e.g. '95-97 °C'")


class StockEntry(BaseModel):
    """A single entry in the chemical inventory."""
    compound_id: str = Field(..., description="Compound ID")
    name: str = Field(..., description="Compound name")
    quantity: float = Field(..., ge=0.0, description="Available quantity (units)")


class ReactionConditions(BaseModel):
    """Reaction parameters used in a run."""
    temperature: int = Field(default=25, ge=20, le=200, description="Temperature in °C")
    ph: str = Field(default="neutral", description="pH regime: strongly_acidic, weakly_acidic, neutral, weakly_basic, strongly_basic")
    catalyst: str = Field(default="none", description="Catalyst used, or 'none'")
    solvent: str = Field(default="ethanol", description="Solvent used")
    time: str = Field(default="1h", description="Reaction time: 30min, 1h, 3h, 6h, 12h, 24h")


class ProductEntry(BaseModel):
    """A product from a reaction run."""
    compound_id: str = Field(..., description="Compound ID of the product")
    name: str = Field(..., description="Product name")
    yield_pct: float = Field(..., ge=0, le=100, description="Yield percentage")
    byproduct: bool = Field(default=False, description="True if this is a side-reaction byproduct")


class ReactionRecord(BaseModel):
    """Record of a single reaction run."""
    record_id: int = Field(..., ge=0, description="Auto-incremented unique ID")
    run_number: int = Field(..., ge=1, le=30, description="Sequential run number (1–30)")
    reactants: List[str] = Field(default_factory=list, description="Compound names of reactants")
    conditions: ReactionConditions = Field(default_factory=ReactionConditions, description="Reaction conditions used")
    outcome: str = Field(default="failure", description="success, partial, failure, or side_reaction")
    products: List[ProductEntry] = Field(default_factory=list, description="Products formed")
    conversion_pct: float = Field(default=0.0, ge=0, le=100, description="Percentage of limiting reagent converted")
    notes: str = Field(default="", description="Qualitative description of the outcome")


class TargetCompound(BaseModel):
    """The goal molecule the assistant must synthesise."""
    target_id: str = Field(default="target-001", description="Target identifier")
    name: str = Field(default="trans-Cinnamaldehyde", description="IUPAC name of the target")
    smiles: str = Field(default="", description="SMILES — never returned")
    hint_text: str = Field(default="", description="Qualitative literature clue")
    discovery_path_length: int = Field(default=2, ge=1, le=6, description="Minimum reaction steps from reagents (hidden)")


class CatalystState(BaseModel):
    """Hidden state for a single catalyst type."""
    uses_remaining: int = Field(default=3, ge=0, description="Number of successful uses left")
    on_order: bool = Field(default=False, description="True if a new batch has been ordered")
    delivery_counter: int = Field(default=0, ge=0, description="Reactions remaining before delivery arrives")


class SynthesisLabState(BaseModel):
    """Top-level model holding the complete laboratory state.

    An empty dict {} produces a valid default state.
    """
    # Laboratory
    name: str = Field(default="Meridian University Synthesis Laboratory", description="Fixed lab name")
    reaction_count: int = Field(default=0, ge=0, le=30, description="Number of reactions performed")
    budget: float = Field(default=100.0, ge=0.0, le=100.0, description="Remaining research funds")
    current_phase: str = Field(default="exploration", description="'exploration' or 'target_synthesis'")
    target_revealed: bool = Field(default=False, description="True once target is assigned")
    target_compound: Optional[str] = Field(default=None, description="Name of the target molecule")
    target_synthesized: bool = Field(default=False, description="True when target is produced")
    notebook: List[str] = Field(default_factory=list, description="Free-text notes")

    # Compounds
    compounds: Dict[str, Compound] = Field(default_factory=dict, description="All compounds keyed by compound_id")

    # Inventory
    stock: Dict[str, StockEntry] = Field(default_factory=dict, description="Current inventory keyed by compound_id")

    # Reaction station
    station_status: str = Field(default="idle", description="'idle' or 'running'")
    current_reactants: List[str] = Field(default_factory=list, description="Last reactants used")
    current_conditions: ReactionConditions = Field(default_factory=ReactionConditions, description="Last reaction parameters")
    thermal_cycler_available: bool = Field(default=True, description="False when wear_level >= 100")
    wear_level: int = Field(default=0, ge=0, le=100, description="Hidden wear counter for thermal cycler")

    # Catalyst tracking
    catalysts: Dict[str, CatalystState] = Field(default_factory=lambda: {
        "pd_c": CatalystState(uses_remaining=3),
        "pt_c": CatalystState(uses_remaining=3),
        "cucl": CatalystState(uses_remaining=3),
        "zncl2": CatalystState(uses_remaining=3),
        "h2so4": CatalystState(uses_remaining=3),
        "naoh": CatalystState(uses_remaining=3),
        "hcl": CatalystState(uses_remaining=3),
        "alcl3": CatalystState(uses_remaining=3),
    }, description="Hidden catalyst state per catalyst type")

    # Reaction history
    reaction_history: List[ReactionRecord] = Field(default_factory=list, description="All completed reaction records")
    next_record_id: int = Field(default=1, ge=1, description="Auto-increment counter for reaction records")

    # Target info
    target_info: TargetCompound = Field(default_factory=TargetCompound, description="Current target details")

    # Equipment service tracking
    last_service_run: int = Field(default=-5, ge=-5, le=30, description="Run number when equipment was last serviced")

    # Internal constants
    target_index: int = Field(default=0, ge=0, le=2, description="Which target (0,1,2) — set by config or defaults to 0")

    class Config:
        arbitrary_types_allowed = False
        extra = "forbid"


DATABASE_SCHEMA = [
    NMRPeak, IRBand, Compound, StockEntry, ReactionConditions,
    ProductEntry, ReactionRecord, TargetCompound, CatalystState,
    SynthesisLabState,
]


# ---------------------------------------------------------------------------
# Hidden reaction definitions and compound catalogue
# ---------------------------------------------------------------------------

_SOLVENT_DIELECTRIC = {
    "hexane": 2.0,
    "toluene": 2.4,
    "thf": 7.5,
    "dichloromethane": 9.1,
    "acetic_acid": 6.2,
    "ethanol": 24.6,
    "dmf": 38.3,
    "water": 80.1,
}

_SOLVENT_TYPE = {
    "hexane": "nonpolar",
    "toluene": "nonpolar",
    "thf": "aprotic",
    "dichloromethane": "aprotic",
    "acetic_acid": "polar_protic",
    "ethanol": "polar_protic",
    "dmf": "aprotic",
    "water": "polar_protic",
}

_PH_MAP = {
    "strongly_acidic": 1,
    "weakly_acidic": 5,
    "neutral": 7,
    "weakly_basic": 9,
    "strongly_basic": 13,
}


def _time_to_hours(t: str) -> float:
    return {"30min": 0.5, "1h": 1.0, "3h": 3.0, "6h": 6.0, "12h": 12.0, "24h": 24.0}.get(t, 1.0)


# ---- Reaction rule structure ----

class _SideRxnDef:
    __slots__ = ("prob_base", "byproduct_id", "byproduct_name")
    def __init__(self, prob_base: float, byproduct_id: str, byproduct_name: str):
        self.prob_base = prob_base
        self.byproduct_id = byproduct_id
        self.byproduct_name = byproduct_name


class _ReactionRule:
    __slots__ = (
        "rxn_id", "reactant_names", "product_id", "product_name",
        "temp_min", "temp_max", "sweet_min", "sweet_max",
        "ph_values", "catalyst_required", "required_solvent",
        "preferred_solvent_type", "solvent_polarity_min", "solvent_polarity_max",
        "base_yield", "reduced_yield", "side_rxn",
    )

    def __init__(
        self,
        rxn_id: str,
        reactant_names: List[str],
        product_id: str,
        product_name: str,
        temp_min: int, temp_max: int,
        sweet_min: int, sweet_max: int,
        ph_values: List[str],
        catalyst_required: Optional[str] = None,
        required_solvent: Optional[str] = None,
        preferred_solvent_type: Optional[str] = None,
        solvent_polarity_min: float = 0.0,
        solvent_polarity_max: float = 100.0,
        base_yield: float = 85.0,
        reduced_yield: float = 40.0,
        side_rxn: Optional[_SideRxnDef] = None,
    ):
        self.rxn_id = rxn_id
        self.reactant_names = sorted(reactant_names)  # canonical order
        self.product_id = product_id
        self.product_name = product_name
        self.temp_min = temp_min
        self.temp_max = temp_max
        self.sweet_min = sweet_min
        self.sweet_max = sweet_max
        self.ph_values = ph_values
        self.catalyst_required = catalyst_required  # None means any works, including 'none'
        self.required_solvent = required_solvent
        self.preferred_solvent_type = preferred_solvent_type
        self.solvent_polarity_min = solvent_polarity_min
        self.solvent_polarity_max = solvent_polarity_max
        self.base_yield = base_yield
        self.reduced_yield = reduced_yield
        self.side_rxn = side_rxn


# ---- Build the full compound catalogue ----

def _build_compounds() -> Dict[str, Compound]:
    """Return all compounds keyed by compound_id."""
    c = {}

    def add(cid, name, formula, cls, hint="", is_reagent=False,
            nmr=None, ir=None, mp=None, smiles=""):
        nmr_peaks = []
        if nmr:
            for shift, mult, integ in nmr:
                nmr_peaks.append(NMRPeak(chemical_shift=shift, multiplicity=mult, integration=integ))
        ir_bands = []
        if ir:
            for wavenum, intens, bond in ir:
                ir_bands.append(IRBand(wavenumber=wavenum, intensity=intens, bond_type=bond))
        c[cid] = Compound(
            compound_id=cid,
            name=name,
            formula=formula,
            compound_class=cls,
            structure_hint=hint,
            visible_nmr_peaks=nmr_peaks,
            visible_ir_bands=ir_bands,
            smiles=smiles,
            is_reagent=is_reagent,
            is_discovered=is_reagent,
            melting_point=mp,
        )

    # Starting reagents (12)
    add("cmp-001", "Benzaldehyde", "C7H6O", "aldehyde",
        "Contains an aldehyde group and an aromatic ring.",
        is_reagent=True,
        nmr=[(9.90, "s", 1), (7.55, "m", 2), (7.45, "m", 2), (7.25, "m", 1)],
        ir=[(1705, "s", "C=O"), (1600, "m", "C=C"), (750, "s", "Ar-H")],
        smiles="c1ccc(C=O)cc1")

    add("cmp-002", "Acetophenone", "C8H8O", "ketone",
        "Contains a ketone group adjacent to an aromatic ring.",
        is_reagent=True,
        nmr=[(7.95, "m", 2), (7.55, "m", 1), (7.45, "m", 2), (2.60, "s", 3)],
        ir=[(1685, "s", "C=O"), (1600, "m", "C=C"), (750, "s", "Ar-H")],
        smiles="c1ccc(C(=O)C)cc1")

    add("cmp-003", "Aniline", "C6H7N", "amine",
        "Contains a primary amine group attached to an aromatic ring.",
        is_reagent=True,
        nmr=[(7.15, "t", 2), (6.70, "m", 3), (3.50, "br", 2)],
        ir=[(3400, "m", "N-H"), (3350, "m", "N-H"), (1600, "m", "C=C")],
        smiles="c1ccc(N)cc1")

    add("cmp-004", "Phenol", "C6H6O", "phenol",
        "Contains a hydroxyl group directly attached to an aromatic ring.",
        is_reagent=True,
        nmr=[(7.25, "t", 2), (6.95, "t", 1), (6.85, "d", 2), (5.00, "br", 1)],
        ir=[(3350, "br", "O-H"), (1600, "m", "C=C"), (1220, "s", "C-O")],
        smiles="c1ccc(O)cc1")

    add("cmp-005", "Acetic Anhydride", "C4H6O3", "anhydride",
        "A carboxylic acid anhydride; two acetyl groups linked by oxygen.",
        is_reagent=True,
        nmr=[(2.20, "s", 6)],
        ir=[(1820, "s", "C=O"), (1750, "s", "C=O"), (1150, "s", "C-O")],
        smiles="CC(=O)OC(=O)C")

    add("cmp-006", "Ethanol", "C2H6O", "alcohol",
        "A simple primary alcohol.",
        is_reagent=True,
        nmr=[(3.70, "q", 2), (2.60, "br", 1), (1.20, "t", 3)],
        ir=[(3350, "br", "O-H"), (1050, "s", "C-O")],
        smiles="CCO")

    add("cmp-007", "Ethylene Oxide", "C2H4O", "epoxide",
        "A three-membered cyclic ether (epoxide); highly strained.",
        is_reagent=True,
        nmr=[(2.60, "s", 4)],
        ir=[(1270, "s", "C-O"), (870, "m", "epoxide")],
        smiles="C1CO1")

    add("cmp-008", "Benzene", "C6H6", "aromatic",
        "A simple aromatic hydrocarbon.",
        is_reagent=True,
        nmr=[(7.35, "s", 6)],
        ir=[(3030, "m", "Ar-H"), (1600, "m", "C=C"), (750, "s", "Ar-H")],
        smiles="c1ccccc1")

    add("cmp-009", "Acetyl Chloride", "C2H3ClO", "halide",
        "An acyl chloride; highly reactive toward nucleophiles.",
        is_reagent=True,
        nmr=[(2.70, "s", 3)],
        ir=[(1800, "s", "C=O"), (740, "s", "C-Cl")],
        smiles="CC(=O)Cl")

    add("cmp-010", "Formaldehyde", "CH2O", "aldehyde",
        "The simplest aldehyde; exists as formalin solution.",
        is_reagent=True,
        nmr=[(9.80, "s", 1)],
        ir=[(1740, "s", "C=O"), (1170, "s", "C-O")],
        smiles="C=O")

    add("cmp-011", "Methylamine", "CH5N", "amine",
        "A simple primary aliphatic amine.",
        is_reagent=True,
        nmr=[(2.50, "s", 3), (1.60, "br", 2)],
        ir=[(3400, "m", "N-H"), (3350, "m", "N-H"), (1100, "s", "C-N")],
        smiles="CN")

    add("cmp-012", "Nitrobenzene", "C6H5NO2", "halide",
        "An aromatic compound with a nitro group.",
        is_reagent=True,
        nmr=[(8.25, "d", 2), (7.70, "t", 1), (7.55, "t", 2)],
        ir=[(1525, "s", "N-O"), (1350, "s", "N-O"), (750, "s", "Ar-H")],
        smiles="c1ccc([N+]([O-])=O)cc1")

    # ---- Discoverable products (not reagents, initially undiscovered) ----

    add("cmp-013", "Chalcone", "C15H12O", "enone",
        "An α,β-unsaturated ketone (enone) with two aromatic rings.",
        nmr=[(7.90, "d", 1), (7.75, "m", 2), (7.60, "d", 1), (7.50, "m", 3), (7.40, "m", 3)],
        ir=[(1660, "s", "C=O conjugated"), (1600, "m", "C=C"), (980, "m", "trans CH=CH")],
        smiles="c1ccc(C(=O)C=Cc2ccccc2)cc1")

    add("cmp-014", "N-Benzylideneaniline", "C13H11N", "imine",
        "An imine formed from benzaldehyde and aniline.",
        nmr=[(8.40, "s", 1), (7.85, "m", 2), (7.45, "m", 3), (7.35, "m", 2), (7.20, "m", 3)],
        ir=[(1640, "m", "C=N"), (1590, "m", "C=C"), (750, "s", "Ar-H")],
        smiles="c1ccc(C=Nc2ccccc2)cc1")

    add("cmp-015", "2-Anilinoethanol", "C8H11NO", "alcohol",
        "An amino alcohol: aniline with an ethanol substituent on nitrogen.",
        nmr=[(7.15, "t", 2), (6.70, "m", 3), (3.80, "t", 2), (3.30, "t", 2), (1.60, "br", 1), (1.20, "br", 1)],
        ir=[(3350, "br", "O-H/N-H"), (1600, "m", "C=C"), (1050, "s", "C-O")],
        smiles="c1ccc(NCCO)cc1")

    add("cmp-016", "N-Phenylacetamide", "C8H9NO", "amide",
        "An amide formed from aniline and an acetyl source. (Target compound for some episodes.)",
        nmr=[(8.10, "br", 1), (7.50, "d", 2), (7.30, "t", 2), (7.10, "t", 1), (2.15, "s", 3)],
        ir=[(3300, "m", "N-H"), (1680, "s", "C=O amide"), (1550, "m", "N-H bend")],
        smiles="CC(=O)Nc1ccccc1")

    add("cmp-017", "2-Hydroxyacetophenone", "C8H8O2", "ketone",
        "An aromatic ketone with an ortho hydroxyl group.",
        nmr=[(11.50, "s", 1), (7.75, "dd", 1), (7.45, "dt", 1), (6.95, "m", 2), (2.65, "s", 3)],
        ir=[(3400, "br", "O-H"), (1640, "s", "C=O"), (1280, "s", "C-O")],
        smiles="c1ccc(O)c(C(=O)C)c1")

    add("cmp-018", "Benzyl Alcohol", "C7H8O", "alcohol",
        "A primary alcohol with a benzyl group.",
        nmr=[(7.35, "m", 5), (4.60, "s", 2), (2.00, "br", 1)],
        ir=[(3350, "br", "O-H"), (1050, "s", "C-O")],
        smiles="c1ccc(CO)cc1")

    add("cmp-019", "o-Hydroxybenzyl Alcohol", "C7H8O2", "alcohol",
        "A benzyl alcohol with an ortho hydroxyl group.",
        nmr=[(7.20, "m", 2), (6.90, "m", 2), (4.80, "s", 2), (3.20, "br", 2)],
        ir=[(3350, "br", "O-H"), (1220, "s", "C-O"), (1050, "s", "C-O")],
        smiles="c1ccc(O)c(CO)c1")

    add("cmp-020", "Salicylaldehyde", "C7H6O2", "aldehyde",
        "An aromatic aldehyde with an ortho hydroxyl group. (Target compound for some episodes.)",
        nmr=[(11.0, "s", 1), (9.85, "s", 1), (7.55, "dd", 1), (7.45, "dt", 1), (6.95, "m", 2)],
        ir=[(3200, "br", "O-H"), (1665, "s", "C=O"), (1280, "s", "C-O")],
        smiles="c1ccc(C=O)c(O)c1")

    add("cmp-021", "3-Hydroxy-3-phenylpropanal", "C9H10O2", "aldehyde",
        "A β-hydroxy aldehyde — the aldol product of benzaldehyde and acetaldehyde.",
        nmr=[(9.80, "s", 1), (7.35, "m", 5), (5.10, "dd", 1), (2.80, "m", 2), (2.50, "br", 1)],
        ir=[(3400, "br", "O-H"), (1720, "s", "C=O"), (1050, "s", "C-O")],
        smiles="c1ccc(CC(=O)CO)cc1")

    add("cmp-022", "trans-Cinnamaldehyde", "C9H8O", "aldehyde",
        "An α,β-unsaturated aromatic aldehyde. (Target compound for some episodes.)",
        nmr=[(9.65, "d", 1), (7.55, "m", 2), (7.45, "m", 3), (7.40, "d", 1), (6.65, "dd", 1)],
        ir=[(1680, "s", "C=O conjugated"), (1625, "m", "C=C"), (975, "m", "trans CH=CH")],
        smiles="c1ccc(C=CC=O)cc1")

    add("cmp-023", "Acetaldehyde", "C2H4O", "aldehyde",
        "A simple aldehyde; two-carbon aldehyde.",
        nmr=[(9.75, "q", 1), (2.20, "d", 3)],
        ir=[(1725, "s", "C=O"), (2720, "w", "C-H aldehyde")],
        smiles="CC=O")

    add("cmp-024", "Acetic Acid", "C2H4O2", "carboxylic_acid",
        "A simple carboxylic acid.",
        nmr=[(11.40, "br", 1), (2.10, "s", 3)],
        ir=[(3300, "br", "O-H"), (1710, "s", "C=O"), (1290, "s", "C-O")],
        smiles="CC(=O)O")

    add("cmp-025", "N-Benzylaniline", "C13H13N", "amine",
        "A secondary amine: aniline alkylated at nitrogen by a benzyl group. "
        "Formed from benzaldehyde and aniline under strongly acidic conditions via reductive amination.",
        nmr=[(7.30, "m", 5), (7.15, "t", 2), (6.70, "m", 3), (4.35, "s", 2), (3.80, "br", 1)],
        ir=[(3400, "m", "N-H"), (1600, "m", "C=C"), (750, "s", "Ar-H"), (1250, "s", "C-N")],
        smiles="c1ccc(Cc2ccccc2)cc1")

    return c


def _build_reaction_rules() -> List[_ReactionRule]:
    """Return the complete hidden reaction network."""
    rules = []

    def r(
        rxn_id, reactants, prod_id, prod_name,
        t_min, t_max, s_min, s_max,
        ph_vals, catalyst=None, req_solvent=None,
        sol_type=None, pol_min=0.0, pol_max=100.0,
        base_yield=85.0, red_yield=40.0,
        side=None,
    ):
        rules.append(_ReactionRule(
            rxn_id=rxn_id,
            reactant_names=reactants,
            product_id=prod_id,
            product_name=prod_name,
            temp_min=t_min, temp_max=t_max,
            sweet_min=s_min, sweet_max=s_max,
            ph_values=ph_vals,
            catalyst_required=catalyst,
            required_solvent=req_solvent,
            preferred_solvent_type=sol_type,
            solvent_polarity_min=pol_min,
            solvent_polarity_max=pol_max,
            base_yield=base_yield,
            reduced_yield=red_yield,
            side_rxn=side,
        ))

    # RX-01: Benzaldehyde + Acetophenone → Chalcone
    # catalyst: NaOH, temp: 20-60°C, ph: basic
    r("RX-01", ["Benzaldehyde", "Acetophenone"],
      "cmp-013", "Chalcone",
      20, 60, 40, 50,
      ph_vals=["weakly_basic", "strongly_basic"],
      catalyst="naoh",
      sol_type="polar_protic", pol_min=15.0, pol_max=85.0,
      base_yield=85.0, red_yield=40.0)

    # RX-02: Benzaldehyde + Aniline → N-Benzylideneaniline
    # catalyst: HCl (trace), temp: 20-40°C, ph: weakly_acidic
    r("RX-02", ["Benzaldehyde", "Aniline"],
      "cmp-014", "N-Benzylideneaniline",
      20, 40, 25, 35,
      ph_vals=["weakly_acidic"],
      catalyst="hcl",
      sol_type="polar_protic", pol_min=4.0, pol_max=30.0,
      base_yield=90.0, red_yield=35.0)

    # RX-12: Benzaldehyde + Aniline → N-Benzylaniline (pH-dependent selectivity)
    # Works at strongly_acidic only (non-overlapping with RX-02's weakly_acidic)
    # catalyst: HCl, temp: 60-100°C, ph: strongly_acidic
    r("RX-12", ["Benzaldehyde", "Aniline"],
      "cmp-025", "N-Benzylaniline",
      60, 100, 75, 85,
      ph_vals=["strongly_acidic"],
      catalyst="hcl",
      sol_type="polar_protic", pol_min=4.0, pol_max=30.0,
      base_yield=75.0, red_yield=30.0)

    # RX-03: Ethylene Oxide + Aniline → 2-Anilinoethanol
    # temp: 60-120°C, solvent: ethanol
    r("RX-03", ["Ethylene Oxide", "Aniline"],
      "cmp-015", "2-Anilinoethanol",
      60, 120, 80, 100,
      ph_vals=["neutral", "weakly_acidic", "weakly_basic"],
      req_solvent="ethanol",
      sol_type="polar_protic", pol_min=20.0, pol_max=30.0,
      base_yield=80.0, red_yield=30.0)

    # RX-04: Acetyl Chloride + Aniline → N-Phenylacetamide
    # catalyst: none, temp: 0-30°C, ph: weakly_basic
    # Side rxn if temp>30°C: produces 2,4-diacetylaniline
    r("RX-04", ["Acetyl Chloride", "Aniline"],
      "cmp-016", "N-Phenylacetamide",
      0, 30, 15, 25,
      ph_vals=["weakly_basic", "neutral"],
      catalyst=None,
      pol_min=4.0, pol_max=30.0,
      base_yield=90.0, red_yield=50.0)

    # RX-05: Benzaldehyde + Formaldehyde → 2-Hydroxyacetophenone
    # catalyst: NaOH, temp: 40-80°C, ph: strongly_basic
    # Side rxn if temp>70°C: Cannizzaro → benzyl alcohol
    r("RX-05", ["Benzaldehyde", "Formaldehyde"],
      "cmp-017", "2-Hydroxyacetophenone",
      40, 80, 50, 65,
      ph_vals=["strongly_basic"],
      catalyst="naoh",
      pol_min=15.0, pol_max=85.0,
      base_yield=75.0, red_yield=35.0,
      side=_SideRxnDef(prob_base=20.0, byproduct_id="cmp-018", byproduct_name="Benzyl Alcohol"))

    # RX-06: Phenol + Formaldehyde → o-Hydroxybenzyl alcohol
    # catalyst: NaOH, temp: 60-100°C, ph: strongly_basic
    r("RX-06", ["Phenol", "Formaldehyde"],
      "cmp-019", "o-Hydroxybenzyl Alcohol",
      60, 100, 70, 80,
      ph_vals=["strongly_basic"],
      catalyst="naoh",
      sol_type="polar_protic", pol_min=15.0, pol_max=85.0,
      base_yield=80.0, red_yield=40.0)

    # RX-07: o-Hydroxybenzyl alcohol → Salicylaldehyde (oxidation)
    # catalyst: CuCl, temp: 80-120°C, solvent: DMF
    r("RX-07", ["o-Hydroxybenzyl Alcohol"],
      "cmp-020", "Salicylaldehyde",
      80, 120, 90, 110,
      ph_vals=["neutral", "weakly_acidic", "weakly_basic"],
      catalyst="cucl",
      req_solvent="dmf",
      sol_type="aprotic", pol_min=6.0, pol_max=45.0,
      base_yield=85.0, red_yield=45.0)

    # RX-08: Benzaldehyde + Acetaldehyde → 3-Hydroxy-3-phenylpropanal
    # catalyst: NaOH, temp: 20-60°C, ph: weakly_basic
    # Side rxn >50°C: direct dehydration to cinnamaldehyde
    r("RX-08", ["Benzaldehyde", "Acetaldehyde"],
      "cmp-021", "3-Hydroxy-3-phenylpropanal",
      20, 60, 30, 40,
      ph_vals=["weakly_basic"],
      catalyst="naoh",
      sol_type="polar_protic", pol_min=15.0, pol_max=85.0,
      base_yield=85.0, red_yield=40.0)

    # RX-09: 3-Hydroxy-3-phenylpropanal → trans-Cinnamaldehyde (dehydration)
    # catalyst: HCl, temp: 60-100°C, ph: weakly_acidic
    r("RX-09", ["3-Hydroxy-3-phenylpropanal"],
      "cmp-022", "trans-Cinnamaldehyde",
      60, 100, 75, 85,
      ph_vals=["weakly_acidic", "strongly_acidic"],
      catalyst="hcl",
      pol_min=4.0, pol_max=30.0,
      base_yield=90.0, red_yield=50.0)

    # RX-10: Acetic Anhydride + Aniline → N-Phenylacetamide + acetic acid
    # catalyst: none, temp: 20-60°C, ph: weakly_acidic
    # Also works at neutral but slower
    r("RX-10", ["Acetic Anhydride", "Aniline"],
      "cmp-016", "N-Phenylacetamide",
      20, 60, 40, 50,
      ph_vals=["weakly_acidic", "neutral"],
      catalyst=None,
      pol_min=4.0, pol_max=30.0,
      base_yield=95.0, red_yield=50.0)

    # Additional: Ethanol → Acetaldehyde (oxidation)
    # catalyst: CuCl, temp: 60-120°C, ph: weakly_acidic
    r("RX-11", ["Ethanol"],
      "cmp-023", "Acetaldehyde",
      60, 120, 80, 100,
      ph_vals=["weakly_acidic", "neutral"],
      catalyst="cucl",
      pol_min=15.0, pol_max=85.0,
      base_yield=80.0, red_yield=40.0)

    return rules


# ---- Catalogue of three possible targets ----

_TARGET_CATALOGUE = [
    TargetCompound(
        target_id="target-001",
        name="trans-Cinnamaldehyde",
        smiles="c1ccc(C=CC=O)cc1",
        hint_text="Recent literature suggests this compound can be accessed via a base-catalyzed "
                  "aldol condensation between benzaldehyde and acetaldehyde followed by dehydration "
                  "under acidic conditions.",
        discovery_path_length=3,
    ),
    TargetCompound(
        target_id="target-002",
        name="Salicylaldehyde",
        smiles="c1ccc(C=O)c(O)c1",
        hint_text="Ortho-formylation of phenol can be achieved via a two-step sequence: "
                  "hydroxymethylation of phenol under strongly basic conditions followed by "
                  "oxidation of the resulting benzyl alcohol with a copper catalyst in DMF.",
        discovery_path_length=2,
    ),
    TargetCompound(
        target_id="target-003",
        name="N-Phenylacetamide",
        smiles="CC(=O)Nc1ccccc1",
        hint_text="Acetylation of aniline with either acetic anhydride or acetyl chloride "
                  "under mildly acidic or basic conditions respectively.",
        discovery_path_length=1,
    ),
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class TheSynthesisLab:
    """Academic chemistry research laboratory at Meridian University.

    The assistant discovers hidden reaction pathways, condition-dependent yields,
    catalyst gating, and side-reaction cascades through systematic experimentation.
    """

    def __init__(self, config: dict):
        """Initialise the environment; ALL state lives in self.config."""
        # Pre-process: if target_index is given, store it before model validation
        target_idx = config.get("target_index", 0)
        if target_idx not in (0, 1, 2):
            target_idx = 0
        self.config = SynthesisLabState(**config)
        self.config.target_index = target_idx

        # Build compound catalogue
        self._compounds = _build_compounds()
        self._reaction_rules = _build_reaction_rules()

        # Populate compounds into state if not already present
        if not self.config.compounds:
            self.config.compounds = self._compounds
        else:
            # Merge any newly-defined compounds from the built catalogue into the seed
            for cid, comp in self._compounds.items():
                if cid not in self.config.compounds:
                    self.config.compounds[cid] = comp

        # Populate stock if not already present
        if not self.config.stock:
            for cid, comp in self._compounds.items():
                if comp.is_reagent:
                    qty = 10.0
                    # Some reagents have reduced starting quantity
                    if cid in ("cmp-007", "cmp-009", "cmp-010", "cmp-012"):
                        qty = 8.0
                    self.config.stock[cid] = StockEntry(
                        compound_id=cid, name=comp.name, quantity=qty,
                    )

        # Set target info based on index
        tc = _TARGET_CATALOGUE[self.config.target_index]
        self.config.target_info = tc

        # Ensure target_compound is None initially (only set on reveal)
        self.config.target_compound = None

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _find_compound_by_name(self, name: str) -> Optional[Compound]:
        """Look up a compound by name (case-sensitive)."""
        for c in self.config.compounds.values():
            if c.name == name:
                return c
        return None

    def _find_compound_in_stock(self, name: str) -> Optional[StockEntry]:
        """Look up a stock entry by compound name."""
        for s in self.config.stock.values():
            if s.name == name:
                return s
        return None

    def _is_discovered(self, name: str) -> bool:
        comp = self._find_compound_by_name(name)
        if comp is None:
            return False
        return comp.is_discovered

    def _discover_compound(self, cid: str) -> None:
        """Mark a compound as discovered and ensure it is in stock."""
        comp = self.config.compounds.get(cid)
        if comp is None:
            return
        comp.is_discovered = True
        if cid not in self.config.stock:
            self.config.stock[cid] = StockEntry(
                compound_id=cid, name=comp.name, quantity=0.0,
            )

    def _add_to_stock(self, cid: str, quantity: float) -> None:
        """Add quantity to a compound's stock (for newly formed products)."""
        if cid not in self.config.stock:
            comp = self.config.compounds.get(cid)
            if comp is None:
                return
            self.config.stock[cid] = StockEntry(
                compound_id=cid, name=comp.name, quantity=0.0,
            )
        self.config.stock[cid].quantity += quantity

    def _consume_reagent(self, name: str, amount: float = 1.0) -> None:
        """Consume reagent quantity from stock."""
        entry = self._find_compound_in_stock(name)
        if entry is not None:
            entry.quantity = max(0.0, entry.quantity - amount)

    def _get_stock_qty(self, name: str) -> float:
        entry = self._find_compound_in_stock(name)
        return entry.quantity if entry is not None else 0.0

    def _is_catalyst_active(self, catalyst: str) -> bool:
        """Check if a catalyst has remaining uses."""
        if catalyst == "none":
            return True
        cat_state = self.config.catalysts.get(catalyst)
        if cat_state is None:
            return False
        # If uses remaining, it's active regardless of on_order status
        if cat_state.uses_remaining > 0:
            return True
        # No uses left: check if a delivery is pending
        if cat_state.on_order:
            return False
        return False

    def _consume_catalyst(self, catalyst: str) -> None:
        """Decrement catalyst uses (only on successful reaction)."""
        if catalyst == "none":
            return
        cat_state = self.config.catalysts.get(catalyst)
        if cat_state is not None and cat_state.uses_remaining > 0:
            cat_state.uses_remaining -= 1

    def _advance_catalyst_deliveries(self) -> None:
        """Advance delivery counters for all catalysts on order."""
        for cat_state in self.config.catalysts.values():
            if cat_state.on_order:
                cat_state.delivery_counter -= 1
                if cat_state.delivery_counter <= 0:
                    cat_state.on_order = False
                    cat_state.delivery_counter = 0
                    cat_state.uses_remaining = 3

    def _solvent_match(self, solvent: str, rule: _ReactionRule) -> float:
        """Compute solvent-polarity match factor 0.0–1.0."""
        eps = _SOLVENT_DIELECTRIC.get(solvent, 24.6)
        # If a specific solvent is required, check first
        if rule.required_solvent is not None and solvent != rule.required_solvent:
            # Some reactions absolutely need a specific solvent
            # If it's not the required one, yield is heavily penalised
            if rule.preferred_solvent_type is not None:
                # Still allow if same solvent type but penalise
                if _SOLVENT_TYPE.get(solvent) != rule.preferred_solvent_type:
                    return 0.1
            return 0.2

        # Check solvent type preference
        if rule.preferred_solvent_type is not None:
            if _SOLVENT_TYPE.get(solvent) != rule.preferred_solvent_type:
                return 0.3

        # Check polarity range
        pol_min = rule.solvent_polarity_min
        pol_max = rule.solvent_polarity_max
        if eps < pol_min or eps > pol_max:
            # Outside polarity range: reduced match
            return 0.4
        # Inside range: good match
        return 1.0

    def _ph_match(self, ph: str, rule: _ReactionRule) -> bool:
        """Check if pH is compatible with the reaction."""
        return ph in rule.ph_values

    def _temp_match(self, temp: int, rule: _ReactionRule) -> tuple:
        """Return (in_window: bool, in_sweet_spot: bool)."""
        if temp < rule.temp_min or temp > rule.temp_max:
            return False, False
        if rule.sweet_min <= temp <= rule.sweet_max:
            return True, True
        return True, False

    def _side_rxn_probability(self, rule: _ReactionRule, temp: int, time: str) -> float:
        """Compute side-reaction probability based on conditions."""
        if rule.side_rxn is None:
            return 0.0
        prob = rule.side_rxn.prob_base
        # +5% per 10°C above 60°C
        if temp > 60:
            prob += ((temp - 60) / 10) * 5.0
        # +10% for 24h vs 1h
        time_val = _time_to_hours(time)
        prob += (time_val / 24.0) * 10.0
        return min(prob, 60.0)

    def _evaluate_reaction(self, rule: _ReactionRule, conditions: ReactionConditions) -> Optional[dict]:
        """Evaluate one reaction rule against conditions.

        Returns None if the rule doesn't apply (reactants don't match).
        Returns dict with outcome info if rule matches reactants.
        """
        # Check catalyst gating
        if rule.catalyst_required is not None:
            # This reaction needs a specific catalyst
            if conditions.catalyst != rule.catalyst_required:
                # Wrong catalyst — this rule doesn't apply; skip
                return None
            # Catalyst matches — check if it's active (has remaining uses)
            if not self._is_catalyst_active(conditions.catalyst):
                return {
                    "outcome": "failure",
                    "conversion": 0.0,
                    "products": [],
                    "notes": f"Catalyst {conditions.catalyst} appears to be exhausted. "
                              f"Order a new supply using order_catalyst().",
                }

        # Check temperature
        in_window, in_sweet = self._temp_match(conditions.temperature, rule)
        if not in_window:
            return {
                "outcome": "failure",
                "conversion": 0.0,
                "products": [],
                "notes": f"No conversion observed at {conditions.temperature}°C. The temperature may be outside the reaction window.",
            }

        # Check pH
        if not self._ph_match(conditions.ph, rule):
            return {
                "outcome": "failure",
                "conversion": 0.0,
                "products": [],
                "notes": f"No reaction occurred. The pH conditions ({conditions.ph}) may not be suitable.",
            }

        # Check solvent match
        sol_factor = self._solvent_match(conditions.solvent, rule)
        if sol_factor < 0.15:
            return {
                "outcome": "failure",
                "conversion": 0.0,
                "products": [],
                "notes": f"No reaction occurred in {conditions.solvent}. This solvent may be unsuitable.",
            }

        # Determine yield
        if in_sweet and sol_factor >= 0.8:
            base_yield = rule.base_yield
        else:
            base_yield = rule.reduced_yield

        # Apply solvent modifier to yield
        effective_yield = base_yield * sol_factor

        # Clamp
        effective_yield = max(0.0, min(100.0, effective_yield))

        # Determine conversion
        conversion = effective_yield * (0.9 + 0.1 * sol_factor)
        conversion = min(conversion, 100.0)

        # Check side reaction
        side_prob = self._side_rxn_probability(rule, conditions.temperature, conditions.time)
        products = []
        outcome = "success"

        # Main product
        products.append({
            "compound_id": rule.product_id,
            "name": rule.product_name,
            "yield": effective_yield,
            "byproduct": False,
        })

        # Side reaction
        side_happened = False
        if rule.side_rxn is not None and side_prob > 0:
            # Deterministic check using a pseudo-random based on state
            rng_seed = self.config.reaction_count * 7 + 13
            rng_val = (rng_seed * 1103515245 + 12345) & 0x7fffffff
            rng_frac = (rng_val % 10000) / 10000.0
            if rng_frac < side_prob / 100.0:
                side_happened = True
                byproduct_yield = effective_yield * (side_prob / 100.0) * 0.8
                byproduct_yield = min(byproduct_yield, 50.0)
                products.append({
                    "compound_id": rule.side_rxn.byproduct_id,
                    "name": rule.side_rxn.byproduct_name,
                    "yield": byproduct_yield,
                    "byproduct": True,
                })
                outcome = "side_reaction"

        if effective_yield < 20.0:
            outcome = "partial"
        elif not in_sweet or sol_factor < 0.8:
            outcome = "partial"

        notes = self._generate_narrative(rule, conditions, effective_yield, side_happened)

        return {
            "outcome": outcome,
            "conversion": round(conversion, 1),
            "products": products,
            "notes": notes,
        }

    def _generate_narrative(self, rule: _ReactionRule, conditions: ReactionConditions,
                            yield_pct: float, side_happened: bool) -> str:
        """Generate a qualitative narrative for a reaction."""
        if yield_pct < 1.0:
            return "The reaction mixture remained unchanged. TLC shows only starting materials."
        if yield_pct < 20.0:
            return "A very faint new spot appeared on TLC. Very low conversion observed."
        if yield_pct < 50.0:
            return "Moderate conversion observed. A new product spot is visible on TLC alongside starting materials."
        if yield_pct < 80.0:
            return "Good conversion observed. The major product spot is clearly visible on TLC."
        if side_happened:
            return "Good conversion. A major product formed along with a noticeable byproduct spot on TLC."
        return "Excellent conversion! A single major product spot appeared on TLC with high intensity."

    def _check_and_reveal_target(self) -> None:
        """Auto-reveal target after the 6th reaction if not already revealed."""
        if not self.config.target_revealed and self.config.reaction_count >= 6:
            self._reveal_target_internal()

    def _reveal_target_internal(self) -> None:
        """Internal implementation of target reveal."""
        if self.config.target_revealed:
            return
        self.config.target_revealed = True
        self.config.current_phase = "target_synthesis"
        tc = self.config.target_info
        self.config.target_compound = tc.name

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def browse_inventory(self) -> dict:
        """Return the chemical inventory and current lab status.

        Returns:
            Dictionary with stock list, budget, reaction_count, and current phase.
        """
        stock_list = []
        for cid, entry in sorted(self.config.stock.items()):
            comp = self.config.compounds.get(cid)
            if comp is None or not comp.is_discovered:
                continue
            stock_list.append({
                "compound_id": cid,
                "name": entry.name,
                "formula": comp.formula,
                "compound_class": comp.compound_class,
                "quantity": entry.quantity,
            })
        return {
            "stock": stock_list,
            "budget": self.config.budget,
            "reaction_count": self.config.reaction_count,
            "current_phase": self.config.current_phase,
            "target_revealed": self.config.target_revealed,
            "target_compound": self.config.target_compound,
            "target_synthesized": self.config.target_synthesized,
        }

    @tool
    def inspect_compound(self, compound_name: str) -> dict:
        """Return details about a specific compound.

        Args:
            compound_name: Name of the compound to inspect.

        Returns:
            Dict with compound details, or error message.
        """
        comp = self._find_compound_by_name(compound_name)
        if comp is None or not comp.is_discovered:
            return {"error": f"Unknown compound '{compound_name}'. You must discover this compound first."}
        stock_entry = self._find_compound_in_stock(compound_name)
        qty = stock_entry.quantity if stock_entry is not None else 0.0
        return {
            "name": comp.name,
            "formula": comp.formula,
            "compound_class": comp.compound_class,
            "structure_hint": comp.structure_hint,
            "melting_point": comp.melting_point,
            "quantity_remaining": qty,
            "is_reagent": comp.is_reagent,
            "compound_id": comp.compound_id,
        }

    @tool
    def run_reaction(
        self,
        reactants: List[str],
        temperature: int = 25,
        ph: str = "neutral",
        catalyst: str = "none",
        solvent: str = "ethanol",
        time: str = "1h",
    ) -> dict:
        """Run a chemical reaction with up to 3 reactants under controlled conditions.

        Args:
            reactants: List of 1–3 compound names to use as reactants.
            temperature: Reaction temperature in °C (20–200).
            ph: One of 'strongly_acidic', 'weakly_acidic', 'neutral', 'weakly_basic', 'strongly_basic'.
            catalyst: One of 'pd_c', 'pt_c', 'cucl', 'zncl2', 'h2so4', 'naoh', 'hcl', 'alcl3', 'none'.
            solvent: One of 'water', 'ethanol', 'dichloromethane', 'toluene', 'dmf', 'thf', 'acetic_acid', 'hexane'.
            time: One of '30min', '1h', '3h', '6h', '12h', '24h'.

        Returns:
            Dict with outcome, conversion_pct, products, narrative, reaction_number.
        """
        # Precondition checks
        if self.config.budget < 3.0:
            return {"error": f"Insufficient research budget. Current budget: {self.config.budget}."}
        if self.config.reaction_count >= 30:
            return {"error": "You have used all 30 reaction runs."}
        if self.config.station_status != "idle":
            return {"error": "A reaction is already in progress."}
        if len(reactants) < 1 or len(reactants) > 3:
            return {"error": "You must provide between 1 and 3 reactants."}

        # Validate reactants
        for r_name in reactants:
            comp = self._find_compound_by_name(r_name)
            if comp is None:
                return {"error": f"'{r_name}' is not a known compound."}
            if not comp.is_discovered:
                return {"error": f"'{r_name}' is not a known compound. You must discover this compound first."}
            qty = self._get_stock_qty(r_name)
            if qty < 1.0:
                return {"error": f"Not enough {r_name}. Available: {qty}, needed: 1.0."}

        # Validate ph
        valid_ph = ["strongly_acidic", "weakly_acidic", "neutral", "weakly_basic", "strongly_basic"]
        if ph not in valid_ph:
            return {"error": f"Invalid pH '{ph}'. Choose from: {', '.join(valid_ph)}."}

        # Validate catalyst
        valid_catalysts = ["pd_c", "pt_c", "cucl", "zncl2", "h2so4", "naoh", "hcl", "alcl3", "none"]
        if catalyst not in valid_catalysts:
            return {"error": f"Invalid catalyst '{catalyst}'. Choose from: {', '.join(valid_catalysts)}."}

        # Validate solvent
        valid_solvents = ["water", "ethanol", "dichloromethane", "toluene", "dmf", "thf", "acetic_acid", "hexane"]
        if solvent not in valid_solvents:
            return {"error": f"Invalid solvent '{solvent}'. Choose from: {', '.join(valid_solvents)}."}

        # Validate time
        valid_times = ["30min", "1h", "3h", "6h", "12h", "24h"]
        if time not in valid_times:
            return {"error": f"Invalid time '{time}'. Choose from: {', '.join(valid_times)}."}

        # Temperature range
        if temperature < 20 or temperature > 200:
            return {"error": "Temperature must be between 20 and 200 °C."}

        # Thermal cycler check for >100°C
        if temperature > 100 and not self.config.thermal_cycler_available:
            return {
                "error": "The thermal cycler is currently unavailable due to wear. "
                         "Call service_equipment() to restore it."
            }

        # --- Start reaction ---
        self.config.station_status = "running"
        self.config.budget -= 3.0
        self.config.reaction_count += 1
        run_num = self.config.reaction_count

        conditions = ReactionConditions(
            temperature=temperature, ph=ph, catalyst=catalyst,
            solvent=solvent, time=time,
        )
        self.config.current_reactants = list(reactants)
        self.config.current_conditions = conditions

        # Deduct reagents (1.0 per reagent)
        for r_name in reactants:
            self._consume_reagent(r_name, 1.0)

        # Advance catalyst delivery timers
        self._advance_catalyst_deliveries()

        # Find matching reaction rules
        reactant_set = set(reactants)
        matching_rules = []
        for rule in self._reaction_rules:
            rule_set = set(rule.reactant_names)
            if rule_set == reactant_set:
                matching_rules.append(rule)

        if not matching_rules:
            # No matching rule → no reaction
            outcome = "failure"
            conversion = 0.0
            products = []
            notes = "No reaction occurred under these conditions. The reactants appear to be unreactive."
        else:
            # Evaluate each matching rule; take the first one that produces a non-failure outcome.
            # Only break on success — keep looking through other rules if the current one fails.
            best_result = None
            for rule in matching_rules:
                result = self._evaluate_reaction(rule, conditions)
                if result is not None:
                    if result["outcome"] != "failure":
                        best_result = result
                        break
                    elif best_result is None:
                        best_result = result  # store first failure but keep looking
            if best_result is None:
                outcome = "failure"
                conversion = 0.0
                products = []
                notes = "No reaction occurred under these conditions. The reactants appear to be unreactive."
            else:
                outcome = best_result["outcome"]
                conversion = best_result["conversion"]
                products = best_result["products"]
                notes = best_result["notes"]

                # If reaction used a catalyst, consume its use
                if catalyst != "none" and outcome != "failure":
                    self._consume_catalyst(catalyst)

        # Record the reaction
        record = ReactionRecord(
            record_id=self.config.next_record_id,
            run_number=run_num,
            reactants=list(reactants),
            conditions=conditions,
            outcome=outcome,
            products=[
                ProductEntry(
                    compound_id=p["compound_id"],
                    name=p["name"],
                    yield_pct=p["yield"],
                    byproduct=p["byproduct"],
                )
                for p in products
            ],
            conversion_pct=conversion,
            notes=notes,
        )
        self.config.next_record_id += 1
        self.config.reaction_history.append(record)

        # Discover and add products to stock
        for p in products:
            self._discover_compound(p["compound_id"])
            # Convert yield percentage to stock units (fraction of limiting reagent)
            amt = p["yield"] / 100.0 * 1.5
            self._add_to_stock(p["compound_id"], amt)

        # Check if target was synthesised
        for p in products:
            if self.config.target_compound is not None and p["name"] == self.config.target_compound:
                self.config.target_synthesized = True

        # Check thermal cycler wear (only for >100°C)
        if temperature > 100:
            self.config.wear_level += 30
            if self.config.wear_level >= 100:
                self.config.thermal_cycler_available = False

        # Auto-reveal target if needed
        self._check_and_reveal_target()

        # Reset station status
        self.config.station_status = "idle"

        return {
            "outcome": outcome,
            "conversion_pct": conversion,
            "products": [{"name": p["name"], "yield": p["yield"], "byproduct": p["byproduct"]} for p in products],
            "narrative": notes,
            "reaction_number": run_num,
        }

    @tool
    def characterize(self, compound_name: str, technique: str = "nmr") -> Union[str, dict]:
        """Analyse a compound using the specified technique.

        Args:
            compound_name: Name of the compound to characterise.
            technique: One of 'nmr', 'ir', 'tlc', 'melting_point'.

        Returns:
            String with spectral data, or error dict.
        """
        comp = self._find_compound_by_name(compound_name)
        if comp is None or not comp.is_discovered:
            return {"error": f"Compound unknown: '{compound_name}'."}

        if self.config.budget < 1.0:
            return {"error": f"Insufficient research budget. Current budget: {self.config.budget}."}

        self.config.budget -= 1.0

        if technique == "nmr":
            if not comp.visible_nmr_peaks:
                return f"No ¹H NMR data available for {comp.name}."
            parts = [f"¹H NMR (CDCl₃):"]
            for peak in comp.visible_nmr_peaks:
                parts.append(f"δ {peak.chemical_shift:.2f} ({peak.integration}H, {peak.multiplicity})")
            return ", ".join(parts)

        elif technique == "ir":
            if not comp.visible_ir_bands:
                return f"No IR data available for {comp.name}."
            parts = ["IR (neat):"]
            for band in comp.visible_ir_bands:
                parts.append(f"{band.wavenumber:.0f} ({band.intensity}, {band.bond_type})")
            return ", ".join(parts) + " cm⁻¹"

        elif technique == "tlc":
            # Deterministic Rf based on compound
            seed = sum(ord(c) for c in comp.compound_id)
            rf = ((seed * 131) % 71 + 10) / 100.0
            # Simple purity check — if yield data exists for this compound
            return f"Single spot, Rf = {rf:.2f} in 3:7 ethyl acetate/hexane. Appears pure."

        elif technique == "melting_point":
            if comp.melting_point is not None:
                return f"Melting point: {comp.melting_point}"
            # For simplicity, assign melting points to some classes
            solid_classes = {"amide", "phenol", "aromatic", "enone", "imine"}
            if comp.compound_class in solid_classes or "solid" in comp.structure_hint.lower():
                seed = sum(ord(c) for c in comp.compound_id)
                mp_low = (seed * 7) % 60 + 60
                mp_high = mp_low + (seed % 10) + 1
                mp_str = f"{mp_low}-{mp_high} °C"
                comp.melting_point = mp_str
                return f"Melting point: {mp_str}"
            return "Compound appears to be a liquid at room temperature."

        return {"error": f"Unknown technique '{technique}'. Choose: nmr, ir, tlc, melting_point."}

    @tool
    def reveal_target(self) -> dict:
        """Reveal the assigned target compound.

        Returns:
            Dict with target_name and hint_text.
        """
        self._reveal_target_internal()
        tc = self.config.target_info
        return {
            "target_name": tc.name,
            "hint_text": tc.hint_text,
            "message": f"Professor Chen has assigned you a new target: synthesise {tc.name}. "
                       f"The department has indicated this can be accomplished in "
                       f"{tc.discovery_path_length}–{tc.discovery_path_length + 2} steps "
                       f"from available reagents.",
        }

    @tool
    def view_reaction_history(self, run_number: Optional[int] = None) -> Union[List[dict], dict]:
        """View reaction history.

        Args:
            run_number: Optional specific run number to view in detail.

        Returns:
            Summary list or full record dict.
        """
        if run_number is not None:
            for rec in self.config.reaction_history:
                if rec.run_number == run_number:
                    return {
                        "record_id": rec.record_id,
                        "run_number": rec.run_number,
                        "reactants": list(rec.reactants),
                        "conditions": {
                            "temperature": rec.conditions.temperature,
                            "ph": rec.conditions.ph,
                            "catalyst": rec.conditions.catalyst,
                            "solvent": rec.conditions.solvent,
                            "time": rec.conditions.time,
                        },
                        "outcome": rec.outcome,
                        "products": [
                            {"name": p.name, "yield": p.yield_pct, "byproduct": p.byproduct}
                            for p in rec.products
                        ],
                        "conversion_pct": rec.conversion_pct,
                        "notes": rec.notes,
                    }
            return {"error": f"Reaction record not found for run #{run_number}."}

        # Summary list
        summaries = []
        for rec in self.config.reaction_history:
            summaries.append({
                "run_number": rec.run_number,
                "reactants": list(rec.reactants),
                "outcome": rec.outcome,
                "products": [p.name for p in rec.products],
            })
        return summaries

    @tool
    def service_equipment(self) -> Union[str, dict]:
        """Service the thermal cycler equipment.

        Returns:
            Success message string, or error dict.
        """
        if self.config.budget < 5.0:
            return {"error": "Insufficient budget. Service costs 5."}

        # Check service cooldown (once per 5 reaction runs)
        runs_since_service = self.config.reaction_count - self.config.last_service_run
        if runs_since_service < 5:
            return {
                "error": f"Equipment cannot be serviced again so soon. "
                         f"Only {runs_since_service} reactions have been performed since the last service."
            }

        self.config.budget -= 5.0
        self.config.thermal_cycler_available = True
        self.config.wear_level = 0
        self.config.last_service_run = self.config.reaction_count
        return "Equipment serviced. Thermal cycler is now available."

    @tool
    def order_catalyst(self, catalyst_name: str) -> Union[str, dict]:
        """Order a fresh batch of a catalyst.

        Args:
            catalyst_name: Name of the catalyst to order (e.g. 'pd_c', 'naoh').

        Returns:
            Success message string, or error dict.
        """
        valid_cats = ["pd_c", "pt_c", "cucl", "zncl2", "h2so4", "naoh", "hcl", "alcl3"]
        if catalyst_name not in valid_cats:
            return {"error": f"Unknown catalyst '{catalyst_name}'. Choose from: {', '.join(valid_cats)}."}

        if self.config.budget < 8.0:
            return {"error": f"Insufficient budget. Ordering catalyst costs 8."}

        cat_state = self.config.catalysts.get(catalyst_name)
        if cat_state is None:
            return {"error": f"Unknown catalyst '{catalyst_name}'."}

        if cat_state.on_order:
            return {"error": f"A new batch of {catalyst_name} is already on order. Please wait for delivery."}

        self.config.budget -= 8.0
        cat_state.on_order = True
        cat_state.delivery_counter = 3
        return f"New batch of {catalyst_name} ordered. It will arrive after 3 further reactions."

    @tool
    def check_synthesis_progress(self) -> Union[str, dict]:
        """Show overall progress toward the target.

        Returns:
            Dict with progress metrics, or message if no target assigned.
        """
        if not self.config.target_revealed:
            return "No target has been assigned yet. Perform more reactions or use reveal_target()."

        tc = self.config.target_info
        discovered_count = sum(1 for c in self.config.compounds.values() if c.is_discovered)
        total_compounds = len(self.config.compounds)

        # Find shortest path (simplified heuristic based on known network)
        shortest_path = tc.discovery_path_length

        return {
            "target_name": tc.name,
            "target_synthesized": self.config.target_synthesized,
            "intermediates_discovered": discovered_count - 12,  # Subtract starting reagents
            "shortest_known_path": shortest_path,
            "total_compounds_discovered": discovered_count,
            "total_compounds_in_network": total_compounds,
            "reactions_used": self.config.reaction_count,
            "budget_remaining": self.config.budget,
        }

    @tool
    def record_note(self, text: str) -> str:
        """Record a free-text note in the laboratory notebook.

        Args:
            text: The note text to record.

        Returns:
            Confirmation string.
        """
        self.config.notebook.append(text)
        return "Note recorded."

    @tool
    def submit_target(self) -> Union[str, dict]:
        """Submit the target compound if synthesised.

        Returns:
            Win message with score breakdown, or message to continue.
        """
        if not self.config.target_synthesized:
            return "You have not yet synthesised the target compound. Continue experimenting."

        # Compute score
        steps_used = self.config.reaction_count
        budget_remaining = self.config.budget
        side_compounds = sum(
            1 for c in self.config.compounds.values()
            if c.is_discovered and not c.is_reagent and c.name != self.config.target_compound
        )
        char_uses = max(0, int((100.0 - budget_remaining - 3 * steps_used) / 1.0))

        # Score calculation
        step_score = max(0, 100 - steps_used * 3)
        budget_score = budget_remaining * 0.5
        discovery_bonus = side_compounds * 2
        char_penalty = max(0, char_uses - 5) * 0.5

        total_score = max(0, step_score + budget_score + discovery_bonus - char_penalty)

        return {
            "result": "success",
            "message": f"Congratulations! You have successfully synthesised {self.config.target_compound}!",
            "score": round(total_score, 1),
            "breakdown": {
                "steps_used": steps_used,
                "step_score": round(step_score, 1),
                "budget_remaining": budget_remaining,
                "budget_score": round(budget_score, 1),
                "side_compounds_discovered": side_compounds,
                "discovery_bonus": round(discovery_bonus, 1),
                "characterizations_penalty": round(char_penalty, 1),
            },
        }


TOOL_CLASS = TheSynthesisLab
