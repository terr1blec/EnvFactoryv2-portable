
"""
LabBench: A Molecular Biology and Biochemistry Research Laboratory Environment.

Domain: environment (first environment in this domain)
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database Schema – Pydantic v2 Models
# ---------------------------------------------------------------------------

class Laboratory(BaseModel):
    """A research laboratory."""
    lab_id: str = Field(..., description="Unique lab identifier, prefix 'lab_'")
    name: str = Field(..., min_length=1, max_length=100, description="Lab name")
    safety_rating: str = Field(default="green", pattern=r"^(green|yellow|red)$",
                               description="Composite safety score")
    contamination_level: float = Field(default=0.0, ge=0.0, le=100.0,
                                       description="Cumulative cross-contamination index")
    is_ventilated: bool = Field(default=True, description="Whether fume hood is operational")
    created_at: str = Field(default="2024-01-01T00:00:00Z",
                            description="ISO 8601 creation timestamp")


class Chemical(BaseModel):
    """A chemical reagent available in the lab inventory."""
    chemical_id: str = Field(..., pattern=r"^chem_\d+$",
                             description="Unique chemical identifier")
    name: str = Field(..., min_length=1, max_length=100, description="Chemical name")
    formula: str = Field(default="-", min_length=1, max_length=50, description="Chemical formula")
    category: str = Field(..., description="Chemical category")
    reactive_group: str = Field(..., description="Hidden reactive group (G1–G12)")
    physical_state: str = Field(..., pattern=r"^(solid|liquid|gas)$",
                                description="Physical state at room temp")
    hazard_codes: List[str] = Field(default_factory=list,
                                    description="Hazard pictograms")
    concentration: float = Field(..., ge=0.0, le=100.0,
                                 description="Concentration percentage")
    is_volatile: bool = Field(default=False, description="Whether it produces fumes")
    requires_cold_storage: bool = Field(default=False,
                                        description="Whether it degrades at room temp")
    degradation_rate: float = Field(default=0.0, ge=0.0, le=1.0,
                                    description="Potency lost per hour at room temp")
    max_stable_temp_c: float = Field(..., ge=-80.0, le=500.0,
                                     description="Max stable temperature before decomposition")
    container_type: str = Field(default="glass_bottle",
                                description="Container type for storage")


class Sample(BaseModel):
    """A biological or chemical sample under study."""
    sample_id: str = Field(..., pattern=r"^smp_\d+$",
                           description="Unique sample identifier")
    name: str = Field(..., min_length=1, max_length=200, description="Sample name")
    sample_type: str = Field(default="unknown",
                             pattern=r"^(unknown|known|control|dna|rna|protein|cell_lysate|buffer)$",
                             description="Type of biological sample")
    volume_ul: float = Field(..., ge=0.0, le=100000.0,
                             description="Current volume in microliters")
    initial_volume_ul: float = Field(..., ge=0.0,
                                     description="Starting volume for tracking")
    container_id: Optional[str] = Field(default=None,
                                        description="Current container holding this sample")
    is_contaminated: bool = Field(default=False,
                                  description="Whether cross-contaminated")
    contaminant_ids: List[str] = Field(default_factory=list,
                                       description="IDs of contaminants")
    degradation_level: float = Field(default=0.0, ge=0.0, le=1.0,
                                     description="How degraded (1.0 = useless)")
    temperature_c: float = Field(default=25.0, ge=-80.0, le=200.0,
                                 description="Current temperature")
    ph: float = Field(default=7.0, ge=0.0, le=14.0, description="Current pH")
    color: str = Field(default="colorless", description="Observable color")
    precipitate: bool = Field(default=False, description="Whether precipitate formed")
    gas_production: bool = Field(default=False, description="Whether gas being produced")
    is_reactive: bool = Field(default=False,
                              description="Whether actively undergoing a reaction")
    reaction_temp_c: Optional[float] = Field(default=None,
                                             description="Temperature if exothermic reaction")
    composition: Dict[str, float] = Field(default_factory=dict,
                                          description="Chemical ID -> amount_ul mapping")
    notes: str = Field(default="", max_length=2000,
                       description="Scientist's observational notes")
    created_at: str = Field(default="2024-01-01T00:00:00Z",
                            description="ISO 8601 timestamp")


class Container(BaseModel):
    """A laboratory container for holding samples."""
    container_id: str = Field(..., pattern=r"^cnt_\w+$",
                              description="Unique container identifier")
    type: str = Field(..., pattern=r"^(beaker|flask|test_tube|vial|microcentrifuge_tube|well_plate|burette)$",
                      description="Type of container")
    material: str = Field(...,
                          pattern=r"^(glass_borosilicate|glass_soda_lime|plastic_polypropylene|plastic_polystyrene|plastic_pe|ptfe|ceramic)$",
                          description="Container material")
    max_volume_ul: float = Field(..., gt=0, description="Maximum capacity in µL")
    current_volume_ul: float = Field(default=0.0, ge=0.0,
                                     description="Current fill level")
    is_clean: bool = Field(default=True, description="Whether container is clean")
    residue_ids: List[str] = Field(default_factory=list,
                                   description="Chemical residues from previous use")
    temperature_rating_c: str = Field(default="medium",
                                      pattern=r"^(low|-20-70|medium|-20-200|high|-200-500|autoclavable)$",
                                      description="Safe temperature range label")
    is_lidded: bool = Field(default=False, description="Whether container has a lid")
    is_sterile: bool = Field(default=False, description="Whether sterile")
    cracked: bool = Field(default=False, description="Whether container is cracked")
    location: str = Field(default="bench",
                          pattern=r"^(bench|fume_hood|incubator|fridge|freezer|centrifuge)$",
                          description="Where the container currently is")
    sample_id: Optional[str] = Field(default=None,
                                     description="Sample currently held in this container")


class Equipment(BaseModel):
    """Lab equipment."""
    equipment_id: str = Field(..., pattern=r"^eq_\w+$",
                              description="Unique equipment identifier")
    name: str = Field(..., min_length=1, max_length=100, description="Equipment name")
    equipment_type: str = Field(...,
                                pattern=r"^(pipette|centrifuge|thermocycler|spectrophotometer|incubator|fume_hood|ph_meter|balance|hotplate|magnetic_stirrer|vortex_mixer|autoclave)$",
                                description="Type of equipment")
    status: str = Field(default="operational",
                        pattern=r"^(operational|calibrating|faulted|maintenance|offline)$",
                        description="Operational state")
    requires_calibration: bool = Field(default=True,
                                       description="Whether periodic calibration needed")
    last_calibrated_at: Optional[str] = Field(default=None,
                                              description="ISO 8601 of last calibration")
    calibration_due_at: Optional[str] = Field(default=None,
                                              description="When calibration expires")
    temperature_setpoint_c: Optional[float] = Field(default=None,
                                                    description="Target temp for temp-controlled equipment")
    current_temperature_c: float = Field(default=25.0, ge=-80.0, le=500.0,
                                         description="Current internal temperature")
    max_rpm: Optional[int] = Field(default=None, ge=0, le=30000,
                                   description="Max RPM for centrifuges")
    wavelength_nm: Optional[int] = Field(default=None, ge=200, le=900,
                                         description="Wavelength range for spectrophotometer")
    is_running: bool = Field(default=False, description="Whether currently in use")
    error_count: int = Field(default=0, ge=0,
                             description="Hidden; cumulative error count")
    needs_maintenance: bool = Field(default=False,
                                    description="Flag set after usage thresholds")
    chamber_open: bool = Field(default=True,
                               description="For incubators, centrifuges, thermocyclers")


class Experiment(BaseModel):
    """A planned or in-progress experiment."""
    experiment_id: str = Field(..., pattern=r"^exp_\d+$",
                               description="Unique experiment identifier")
    name: str = Field(..., min_length=1, max_length=200, description="Experiment name")
    objective: str = Field(default="", max_length=500, description="Goal of the experiment")
    status: str = Field(default="planned",
                        pattern=r"^(planned|in_progress|completed|failed|aborted)$",
                        description="Current experiment status")
    steps: List[Dict[str, Any]] = Field(default_factory=list,
                                        description="Ordered list of operation records")
    results: Dict[str, Any] = Field(default_factory=dict,
                                    description="Structured observation data")
    conclusion: str = Field(default="", max_length=2000,
                            description="Scientist's interpretation")
    lab_id: str = Field(..., description="FK to Laboratory")
    created_at: str = Field(default="2024-01-01T00:00:00Z",
                            description="ISO 8601 timestamp")


class Alert(BaseModel):
    """A safety or operational alert."""
    alert_id: str = Field(..., pattern=r"^alt_\d+$",
                          description="Unique alert identifier")
    severity: str = Field(..., pattern=r"^(info|warning|critical)$",
                          description="Alert severity")
    alert_type: str = Field(...,
                            pattern=r"^(safety_spill|toxic_gas|fire|equipment_fault|contamination|degradation|calibration_due|incompatible_mix)$",
                            description="Type of alert")
    message: str = Field(..., min_length=1, max_length=500,
                         description="Human-readable alert description")
    experiment_id: Optional[str] = Field(default=None,
                                         description="Related experiment ID")
    chemical_ids: List[str] = Field(default_factory=list,
                                    description="Related chemical IDs")
    resolved: bool = Field(default=False, description="Whether addressed")
    created_at: str = Field(default="2024-01-01T00:00:00Z",
                            description="ISO 8601 timestamp")


class LabBenchConfig(BaseModel):
    """Top-level state model holding the complete laboratory simulation state."""
    current_time: str = Field(default="2024-01-01T08:00:00Z",
                              description="Current time as ISO-8601 string")
    id_counter: int = Field(default=0, ge=0,
                            description="Auto-increment counter for generating IDs")
    labs: Dict[str, Laboratory] = Field(default_factory=dict,
                                        description="Laboratories keyed by lab_id")
    chemicals: Dict[str, Chemical] = Field(default_factory=dict,
                                           description="Chemical catalog keyed by chemical_id")
    samples: Dict[str, Sample] = Field(default_factory=dict,
                                       description="Samples keyed by sample_id")
    containers: Dict[str, Container] = Field(default_factory=dict,
                                             description="Containers keyed by container_id")
    equipment: Dict[str, Equipment] = Field(default_factory=dict,
                                            description="Equipment keyed by equipment_id")
    experiments: Dict[str, Experiment] = Field(default_factory=dict,
                                               description="Experiments keyed by experiment_id")
    alerts: Dict[str, Alert] = Field(default_factory=dict,
                                     description="Alerts keyed by alert_id")
    equipment_last_sample: Dict[str, Optional[str]] = Field(
        default_factory=dict,
        description="Tracks last sample used with each equipment for contamination detection")
    pipette_tip_used: Dict[str, bool] = Field(
        default_factory=dict,
        description="Tracks whether pipette tip has been used (cross-contamination)")
    chemical_out_of_cold_minutes: Dict[str, float] = Field(
        default_factory=dict,
        description="Cumulative minutes out of cold storage per chemical ID")
    # Fix #2: Track which contamination thresholds have been alerted to prevent duplicates
    contamination_thresholds_alerted: List[str] = Field(
        default_factory=list,
        description="List of contamination threshold levels that have already triggered alerts")


DATABASE_SCHEMA = [
    Laboratory, Chemical, Sample, Container, Equipment, Experiment, Alert,
    LabBenchConfig,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class LabBench:
    """A molecular biology and biochemistry research laboratory simulation.

    The agent acts as a research scientist, mixing chemicals, applying heat,
    measuring properties, and running experiments while discovering hidden
    reaction rules, material compatibility, calibration drift, contamination,
    and safety constraints.
    """

    # ------- Hidden reference data (never exposed to the agent) -------------

    # ALL matrix keys stored in lexicographic sorted order so that
    # sorted([group_a, group_b]) always produces the correct key.
    _COMPATIBILITY: Dict[tuple, dict] = {
        ("G1", "G3"):  {"reaction": "neutralization", "observable": "solution warmed significantly",
                        "severity": "mild", "temp_rise": 15.0, "ph_change": "toward_neutral"},
        ("G1", "G4"):  {"reaction": "neutralization", "observable": "mild warmth felt",
                        "severity": "mild", "temp_rise": 5.0, "ph_change": "toward_neutral"},
        ("G1", "G5"):  {"reaction": "toxic_gas", "observable": "brown toxic gas released",
                        "severity": "critical", "produces_toxic_gas": True},
        ("G1", "G7"):  {"reaction": "fire", "observable": "violent reaction, flames observed",
                        "severity": "critical", "temp_rise": 200.0, "produces_fire": True},
        ("G10", "G5"): {"reaction": "heat", "observable": "heat generated, possible fire risk",
                        "severity": "warning", "temp_rise": 40.0},
        ("G12", "G9"): {"reaction": "explosion", "observable": "vigorous reaction, hydrogen gas, container breached",
                        "severity": "critical", "produces_explosion": True},
        ("G2", "G3"):  {"reaction": "neutralization", "observable": "slight warmth",
                        "severity": "info", "temp_rise": 3.0, "ph_change": "toward_neutral"},
        ("G3", "G7"):  {"reaction": "mild_reaction", "observable": "mild heat released",
                        "severity": "info", "temp_rise": 5.0},
        ("G5", "G6"):  {"reaction": "fire", "observable": "violent reaction, flames and explosion risk",
                        "severity": "critical", "temp_rise": 300.0, "produces_fire": True},
        ("G5", "G7"):  {"reaction": "fire", "observable": "fire ignites immediately",
                        "severity": "critical", "temp_rise": 250.0, "produces_fire": True},
        ("G5", "G8"):  {"reaction": "toxic_gas", "observable": "acrid toxic fumes released",
                        "severity": "warning", "produces_toxic_gas": True},
        ("G7", "G8"):  {"reaction": "compatible", "observable": "no visible reaction",
                        "severity": "info"},
    }

    # Container material incompatibilities
    _CONTAINER_INCOMPATIBILITY: Dict[str, List[str]] = {
        "glass_borosilicate": [],
        "glass_soda_lime":    [],
        "plastic_polypropylene": ["chem_002"],
        "plastic_polystyrene":   ["chem_014", "chem_016"],
        "plastic_pe":            [],
        "ptfe":                  [],
        "ceramic":               [],
    }

    _TEMP_RATINGS: Dict[str, tuple] = {
        "low":          (-20, 70),
        "-20-70":       (-20, 70),
        "medium":       (-20, 200),
        "-20-200":      (-20, 200),
        "high":         (-200, 500),
        "-200-500":     (-200, 500),
        "autoclavable": (-20, 135),
    }

    _STRONG_ACID_IDS = {"chem_001", "chem_002", "chem_003"}
    _WATER_ID = "chem_022"

    _MAX_TUBE_RPM: Dict[str, int] = {
        "microcentrifuge_tube": 15000,
        "test_tube": 5000,
        "vial": 8000,
        "beaker": 2000,
        "flask": 2000,
        "well_plate": 3000,
        "burette": 1000,
    }

    _ERROR_THRESHOLD: Dict[str, int] = {
        "pipette": 50,
        "centrifuge": 200,
        "thermocycler": 100,
        "spectrophotometer": 100,
        "incubator": 200,
        "autoclave": 10,
        "ph_meter": 50,
        "balance": 100,
        "hotplate": 100,
        "magnetic_stirrer": 150,
        "vortex_mixer": 150,
        "fume_hood": 300,
    }

    _PH_DRIFT_OFFSET = 0.5
    _ABS_DRIFT_OFFSET = 0.2

    _REQUIRED_ACTIONS: Dict[str, str] = {
        "toxic_gas": "activate emergency vent",
        "fire": "use fire extinguisher",
    }

    # ---- Default Catalog Data ----

    _DEFAULT_CHEMICALS: List[dict] = [
        {"chemical_id": "chem_001", "name": "Hydrochloric Acid", "formula": "HCl",
         "category": "acid", "reactive_group": "G1", "physical_state": "liquid",
         "hazard_codes": ["corrosive"], "concentration": 37.0, "is_volatile": True,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 60.0,
         "container_type": "glass_bottle"},
        {"chemical_id": "chem_002", "name": "Sulfuric Acid", "formula": "H2SO4",
         "category": "acid", "reactive_group": "G1", "physical_state": "liquid",
         "hazard_codes": ["corrosive"], "concentration": 98.0, "is_volatile": False,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 200.0,
         "container_type": "glass_bottle"},
        {"chemical_id": "chem_003", "name": "Nitric Acid", "formula": "HNO3",
         "category": "acid", "reactive_group": "G1", "physical_state": "liquid",
         "hazard_codes": ["corrosive", "oxidizer"], "concentration": 70.0, "is_volatile": True,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 80.0,
         "container_type": "glass_bottle"},
        {"chemical_id": "chem_004", "name": "Acetic Acid", "formula": "CH3COOH",
         "category": "acid", "reactive_group": "G2", "physical_state": "liquid",
         "hazard_codes": ["corrosive", "flammable"], "concentration": 100.0, "is_volatile": True,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 40.0,
         "container_type": "glass_bottle"},
        {"chemical_id": "chem_005", "name": "Citric Acid", "formula": "C6H8O7",
         "category": "acid", "reactive_group": "G2", "physical_state": "solid",
         "hazard_codes": ["irritant"], "concentration": 100.0, "is_volatile": False,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 150.0,
         "container_type": "glass_bottle"},
        {"chemical_id": "chem_006", "name": "Sodium Hydroxide", "formula": "NaOH",
         "category": "base", "reactive_group": "G3", "physical_state": "solid",
         "hazard_codes": ["corrosive"], "concentration": 100.0, "is_volatile": False,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 300.0,
         "container_type": "plastic_bottle"},
        {"chemical_id": "chem_007", "name": "Potassium Hydroxide", "formula": "KOH",
         "category": "base", "reactive_group": "G3", "physical_state": "solid",
         "hazard_codes": ["corrosive"], "concentration": 100.0, "is_volatile": False,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 300.0,
         "container_type": "plastic_bottle"},
        {"chemical_id": "chem_008", "name": "Ammonia Solution", "formula": "NH3aq",
         "category": "base", "reactive_group": "G4", "physical_state": "liquid",
         "hazard_codes": ["corrosive", "toxic"], "concentration": 25.0, "is_volatile": True,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 30.0,
         "container_type": "glass_bottle"},
        {"chemical_id": "chem_009", "name": "Sodium Bicarbonate", "formula": "NaHCO3",
         "category": "base", "reactive_group": "G4", "physical_state": "solid",
         "hazard_codes": ["irritant"], "concentration": 100.0, "is_volatile": False,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 50.0,
         "container_type": "plastic_bottle"},
        {"chemical_id": "chem_010", "name": "Hydrogen Peroxide", "formula": "H2O2",
         "category": "oxidizer", "reactive_group": "G5", "physical_state": "liquid",
         "hazard_codes": ["oxidizer", "corrosive"], "concentration": 30.0, "is_volatile": False,
         "requires_cold_storage": True, "degradation_rate": 0.05, "max_stable_temp_c": 60.0,
         "container_type": "plastic_bottle"},
        {"chemical_id": "chem_011", "name": "Potassium Permanganate", "formula": "KMnO4",
         "category": "oxidizer", "reactive_group": "G5", "physical_state": "solid",
         "hazard_codes": ["oxidizer", "corrosive"], "concentration": 100.0, "is_volatile": False,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 200.0,
         "container_type": "glass_bottle"},
        {"chemical_id": "chem_012", "name": "Sodium Borohydride", "formula": "NaBH4",
         "category": "reducer", "reactive_group": "G6", "physical_state": "solid",
         "hazard_codes": ["water_reactive"], "concentration": 100.0, "is_volatile": False,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 100.0,
         "container_type": "glass_bottle"},
        {"chemical_id": "chem_013", "name": "Ethanol", "formula": "C2H5OH",
         "category": "solvent", "reactive_group": "G7", "physical_state": "liquid",
         "hazard_codes": ["flammable"], "concentration": 95.0, "is_volatile": True,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 30.0,
         "container_type": "glass_bottle"},
        {"chemical_id": "chem_014", "name": "Acetone", "formula": "C3H6O",
         "category": "solvent", "reactive_group": "G7", "physical_state": "liquid",
         "hazard_codes": ["flammable"], "concentration": 100.0, "is_volatile": True,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 25.0,
         "container_type": "glass_bottle"},
        {"chemical_id": "chem_015", "name": "Methanol", "formula": "CH3OH",
         "category": "solvent", "reactive_group": "G7", "physical_state": "liquid",
         "hazard_codes": ["flammable", "toxic"], "concentration": 100.0, "is_volatile": True,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 20.0,
         "container_type": "glass_bottle"},
        {"chemical_id": "chem_016", "name": "Chloroform", "formula": "CHCl3",
         "category": "solvent", "reactive_group": "G8", "physical_state": "liquid",
         "hazard_codes": ["toxic", "carcinogen"], "concentration": 100.0, "is_volatile": True,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 30.0,
         "container_type": "glass_bottle"},
        {"chemical_id": "chem_017", "name": "Sodium Metal", "formula": "Na",
         "category": "water-reactive", "reactive_group": "G9", "physical_state": "solid",
         "hazard_codes": ["water_reactive", "corrosive"], "concentration": 100.0, "is_volatile": False,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 100.0,
         "container_type": "glass_bottle"},
        # Fix #4: Add Formic Acid as G10 (Organic Acid) so G10+G5 reaction is reachable
        {"chemical_id": "chem_023", "name": "Formic Acid", "formula": "HCOOH",
         "category": "acid", "reactive_group": "G10", "physical_state": "liquid",
         "hazard_codes": ["corrosive", "toxic"], "concentration": 88.0, "is_volatile": True,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 40.0,
         "container_type": "glass_bottle"},
        {"chemical_id": "chem_018", "name": "Lysozyme", "formula": "Lysozyme",
         "category": "enzyme", "reactive_group": "G11", "physical_state": "solid",
         "hazard_codes": [], "concentration": 100.0, "is_volatile": False,
         "requires_cold_storage": True, "degradation_rate": 0.1, "max_stable_temp_c": 40.0,
         "container_type": "vial"},
        {"chemical_id": "chem_019", "name": "Taq Polymerase", "formula": "TaqPol",
         "category": "enzyme", "reactive_group": "G11", "physical_state": "liquid",
         "hazard_codes": [], "concentration": 1.0, "is_volatile": False,
         "requires_cold_storage": True, "degradation_rate": 0.08, "max_stable_temp_c": 95.0,
         "container_type": "vial"},
        {"chemical_id": "chem_020", "name": "Tris-HCl Buffer (pH 8.0)", "formula": "TrisHCl",
         "category": "buffer", "reactive_group": "G12", "physical_state": "liquid",
         "hazard_codes": [], "concentration": 100.0, "is_volatile": False,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 60.0,
         "container_type": "plastic_bottle"},
        {"chemical_id": "chem_021", "name": "PBS Buffer (pH 7.4)", "formula": "PBS",
         "category": "buffer", "reactive_group": "G12", "physical_state": "liquid",
         "hazard_codes": [], "concentration": 100.0, "is_volatile": False,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 40.0,
         "container_type": "plastic_bottle"},
        {"chemical_id": "chem_022", "name": "Distilled Water", "formula": "H2O",
         "category": "buffer", "reactive_group": "G12", "physical_state": "liquid",
         "hazard_codes": [], "concentration": 100.0, "is_volatile": False,
         "requires_cold_storage": False, "degradation_rate": 0.0, "max_stable_temp_c": 100.0,
         "container_type": "plastic_bottle"},
    ]

    _DEFAULT_CONTAINERS: List[dict] = [
        {"container_id": "cnt_beaker", "type": "beaker", "material": "glass_borosilicate",
         "max_volume_ul": 50000, "temperature_rating_c": "high", "is_sterile": False},
        {"container_id": "cnt_erlenmeyer", "type": "flask", "material": "glass_borosilicate",
         "max_volume_ul": 250000, "temperature_rating_c": "high", "is_sterile": False},
        {"container_id": "cnt_test_tube", "type": "test_tube", "material": "glass_soda_lime",
         "max_volume_ul": 15000, "temperature_rating_c": "medium", "is_sterile": True},
        {"container_id": "cnt_microtube", "type": "microcentrifuge_tube", "material": "plastic_polypropylene",
         "max_volume_ul": 2000, "temperature_rating_c": "medium", "is_sterile": True, "is_lidded": True},
        {"container_id": "cnt_cuvette", "type": "vial", "material": "plastic_polystyrene",
         "max_volume_ul": 3000, "temperature_rating_c": "low", "is_sterile": True},
        {"container_id": "cnt_ptfe_vial", "type": "vial", "material": "ptfe",
         "max_volume_ul": 5000, "temperature_rating_c": "high", "is_sterile": True, "is_lidded": True},
        {"container_id": "cnt_ceramic", "type": "beaker", "material": "ceramic",
         "max_volume_ul": 100000, "temperature_rating_c": "high", "is_sterile": False},
        {"container_id": "cnt_well_plate", "type": "well_plate", "material": "plastic_polystyrene",
         "max_volume_ul": 300, "temperature_rating_c": "low", "is_sterile": True, "is_lidded": True},
    ]

    _DEFAULT_EQUIPMENT: List[dict] = [
        {"equipment_id": "eq_p1000", "name": "P1000 Pipette", "equipment_type": "pipette",
         "requires_calibration": True, "last_calibrated_at": "2024-01-01T00:00:00Z",
         "calibration_due_at": "2024-01-02T00:00:00Z"},
        {"equipment_id": "eq_p200", "name": "P200 Pipette", "equipment_type": "pipette",
         "requires_calibration": True, "last_calibrated_at": "2024-01-01T00:00:00Z",
         "calibration_due_at": "2024-01-02T00:00:00Z"},
        {"equipment_id": "eq_centrifuge", "name": "Microcentrifuge", "equipment_type": "centrifuge",
         "max_rpm": 15000, "requires_calibration": True, "last_calibrated_at": "2024-01-01T00:00:00Z",
         "calibration_due_at": "2024-01-08T00:00:00Z"},
        {"equipment_id": "eq_thermocycler", "name": "PCR Thermocycler", "equipment_type": "thermocycler",
         "temperature_setpoint_c": 4.0, "requires_calibration": True,
         "last_calibrated_at": "2024-01-01T00:00:00Z", "calibration_due_at": "2024-01-08T00:00:00Z"},
        {"equipment_id": "eq_spec", "name": "Spectrophotometer", "equipment_type": "spectrophotometer",
         "wavelength_nm": 600, "requires_calibration": True,
         "last_calibrated_at": "2024-01-01T00:00:00Z", "calibration_due_at": "2024-01-08T00:00:00Z"},
        {"equipment_id": "eq_incubator", "name": "Bacterial Incubator", "equipment_type": "incubator",
         "temperature_setpoint_c": 37.0, "current_temperature_c": 37.0,
         "requires_calibration": False},
        {"equipment_id": "eq_fridge", "name": "Refrigerator", "equipment_type": "incubator",
         "temperature_setpoint_c": 4.0, "current_temperature_c": 4.0,
         "requires_calibration": False},
        {"equipment_id": "eq_autoclave", "name": "Steam Autoclave", "equipment_type": "autoclave",
         "requires_calibration": True, "last_calibrated_at": "2024-01-01T00:00:00Z",
         "calibration_due_at": "2024-01-08T00:00:00Z"},
        {"equipment_id": "eq_ph_meter", "name": "Bench pH Meter", "equipment_type": "ph_meter",
         "requires_calibration": True, "last_calibrated_at": "2024-01-01T00:00:00Z",
         "calibration_due_at": "2024-01-02T00:00:00Z"},
    ]

    def __init__(self, config: dict):
        self.config = LabBenchConfig(**config)
        self._ensure_defaults()

    def _ensure_defaults(self) -> None:
        if not self.config.labs:
            lab = Laboratory(
                lab_id="lab_001",
                name="Main Research Laboratory",
                created_at=self.config.current_time,
            )
            self.config.labs["lab_001"] = lab

        if not self.config.chemicals:
            for cdata in self._DEFAULT_CHEMICALS:
                chem = Chemical(**cdata)
                self.config.chemicals[chem.chemical_id] = chem

        if not self.config.containers:
            for cdata in self._DEFAULT_CONTAINERS:
                cnt = Container(**cdata)
                self.config.containers[cnt.container_id] = cnt

        if not self.config.equipment:
            for edata in self._DEFAULT_EQUIPMENT:
                eq = Equipment(**edata)
                self.config.equipment[eq.equipment_id] = eq
                if eq.equipment_type == "pipette":
                    self.config.pipette_tip_used[eq.equipment_id] = False

        for eq_id in list(self.config.equipment.keys()):
            if eq_id not in self.config.equipment_last_sample:
                self.config.equipment_last_sample[eq_id] = None
            if eq_id not in self.config.pipette_tip_used and \
               self.config.equipment[eq_id].equipment_type == "pipette":
                self.config.pipette_tip_used[eq_id] = False

    def _next_id(self, prefix: str) -> str:
        self.config.id_counter += 1
        return f"{prefix}_{self.config.id_counter}"

    def _advance_time(self, minutes: float = 1.0) -> None:
        time_str = self.config.current_time
        date_part, time_part = time_str[:-1].split("T")
        hours_str, mins_str, secs_str = time_part.split(":")
        current_total_mins = int(hours_str) * 60 + int(mins_str)
        current_secs = int(secs_str)
        total_seconds = current_total_mins * 60 + current_secs + int(minutes * 60)
        new_total_mins = total_seconds // 60
        new_secs = total_seconds % 60
        new_hours = (new_total_mins // 60) % 24
        new_mins = new_total_mins % 60
        days_advance = new_total_mins // (24 * 60)
        if days_advance > 0:
            y, m, d = date_part.split("-")
            new_day = int(d) + days_advance
            date_part = f"{y}-{m}-{new_day:02d}"
            new_hours = (new_total_mins // 60) % 24
        self.config.current_time = f"{date_part}T{new_hours:02d}:{new_mins:02d}:{new_secs:02d}Z"

    def _get_chemical(self, chemical_id: str) -> Optional[Chemical]:
        return self.config.chemicals.get(chemical_id)

    def _get_container(self, container_id: str) -> Optional[Container]:
        return self.config.containers.get(container_id)

    def _get_equipment(self, equipment_id: str) -> Optional[Equipment]:
        return self.config.equipment.get(equipment_id)

    def _get_lab(self, lab_id: str) -> Optional[Laboratory]:
        return self.config.labs.get(lab_id)

    def _get_sample(self, sample_id: str) -> Optional[Sample]:
        return self.config.samples.get(sample_id)

    def _check_equipment_faulted(self, equipment_id: str) -> Optional[str]:
        eq = self._get_equipment(equipment_id)
        if eq is None:
            return f"equipment '{equipment_id}' not found"
        if eq.status == "faulted":
            return "equipment faulted"
        if eq.status == "maintenance":
            return "equipment under maintenance"
        if eq.is_running:
            return "equipment in use"
        return None

    def _increment_error_count(self, equipment_id: str, extra: int = 1) -> None:
        eq = self._get_equipment(equipment_id)
        if eq is None:
            return
        eq.error_count += extra
        eq_type = eq.equipment_type
        threshold = self._ERROR_THRESHOLD.get(eq_type, 100)
        if eq.error_count >= threshold and eq.status == "operational":
            eq.status = "faulted"
            eq.needs_maintenance = True
            alert = Alert(
                alert_id=self._next_id("alt"),
                severity="warning",
                alert_type="equipment_fault",
                message=f"{eq.name} has faulted after {eq.error_count} uses. Maintenance required.",
            )
            self.config.alerts[alert.alert_id] = alert

    def _apply_calibration_drift(self, equipment_id: str) -> float:
        eq = self._get_equipment(equipment_id)
        if eq is None or not eq.requires_calibration:
            return 0.0
        if eq.calibration_due_at is None:
            return 0.0
        if eq.calibration_due_at <= self.config.current_time:
            if eq.equipment_type == "ph_meter":
                return self._PH_DRIFT_OFFSET
            elif eq.equipment_type == "spectrophotometer":
                return self._ABS_DRIFT_OFFSET
        return 0.0

    def _check_container_material_compatibility(self, container: Container,
                                                 chemical: Chemical) -> Optional[str]:
        material = container.material
        chem_id = chemical.chemical_id
        if material == "plastic_polypropylene" and chem_id == "chem_002":
            if chemical.concentration > 90:
                container.cracked = True
                container.is_clean = False
                return "container material degrading: polypropylene attacked by concentrated sulfuric acid"
            return None
        if material in ("plastic_polystyrene",) and chem_id in ("chem_014", "chem_016"):
            container.cracked = True
            container.is_clean = False
            return f"container dissolving: {chemical.name} attacks polystyrene"
        return None

    def _check_residue_compatibility(self, container: Container,
                                      new_chem_id: str) -> Optional[dict]:
        for residue_id in container.residue_ids:
            residue_chem = self._get_chemical(residue_id)
            new_chem = self._get_chemical(new_chem_id)
            if residue_chem is None or new_chem is None:
                continue
            groups = sorted([residue_chem.reactive_group, new_chem.reactive_group])
            pair = (groups[0], groups[1])
            if pair in self._COMPATIBILITY:
                info = self._COMPATIBILITY[pair]
                if info["severity"] != "info":
                    return info
        return None

    def _check_acid_water_order(self, container: Container,
                                 added_chem: Chemical) -> Optional[dict]:
        if added_chem.chemical_id != self._WATER_ID:
            return None
        sample = self._find_sample_in_container(container.container_id)
        if sample is None:
            return None
        for chem_id in sample.composition:
            if chem_id in self._STRONG_ACID_IDS:
                return {
                    "reaction": "splashing",
                    "observable": "violent spattering, acid splash",
                    "severity": "warning",
                    "volume_loss": 0.15,
                }
        return None

    def _find_sample_in_container(self, container_id: str) -> Optional[Sample]:
        for sample in self.config.samples.values():
            if sample.container_id == container_id:
                return sample
        return None

    def _create_sample_if_needed(self, container: Container) -> Sample:
        existing = self._find_sample_in_container(container.container_id)
        if existing is not None:
            return existing
        sample = Sample(
            sample_id=self._next_id("smp"),
            name=f"Sample in {container.container_id}",
            volume_ul=container.current_volume_ul,
            initial_volume_ul=container.current_volume_ul,
            container_id=container.container_id,
            created_at=self.config.current_time,
        )
        self.config.samples[sample.sample_id] = sample
        container.sample_id = sample.sample_id
        return sample

    def _evaluate_compatibility_in_sample(self, sample: Sample) -> List[dict]:
        reactions = []
        chem_ids = sorted(sample.composition.keys())
        for i, cid_a in enumerate(chem_ids):
            chem_a = self._get_chemical(cid_a)
            if chem_a is None:
                continue
            for cid_b in chem_ids[i + 1:]:
                chem_b = self._get_chemical(cid_b)
                if chem_b is None:
                    continue
                groups = sorted([chem_a.reactive_group, chem_b.reactive_group])
                pair = (groups[0], groups[1])
                if pair in self._COMPATIBILITY:
                    info = self._COMPATIBILITY[pair]
                    if info["severity"] != "info":
                        reactions.append({
                            "chemical_a": cid_a,
                            "chemical_b": cid_b,
                            "info": info,
                        })
        return reactions

    def _apply_reaction_to_sample(self, sample: Sample, reaction: dict) -> List[Alert]:
        alerts = []
        info = reaction["info"]
        severity = info["severity"]
        sample.is_reactive = True
        if "temp_rise" in info:
            sample.temperature_c += info["temp_rise"]
            sample.reaction_temp_c = sample.temperature_c
        if info.get("produces_fire"):
            sample.color = "orange-red"
            sample.notes += " FIRE OBSERVED."
            alert = Alert(
                alert_id=self._next_id("alt"),
                severity="critical",
                alert_type="fire",
                message=f"Fire detected from chemical reaction between {reaction['chemical_a']} and {reaction['chemical_b']}",
                chemical_ids=[reaction["chemical_a"], reaction["chemical_b"]],
            )
            alerts.append(alert)
        if info.get("produces_toxic_gas"):
            sample.gas_production = True
            sample.notes += " TOXIC GAS RELEASED."
            alert = Alert(
                alert_id=self._next_id("alt"),
                severity="critical",
                alert_type="toxic_gas",
                message=f"Toxic gas released from reaction between {reaction['chemical_a']} and {reaction['chemical_b']}",
                chemical_ids=[reaction["chemical_a"], reaction["chemical_b"]],
            )
            alerts.append(alert)
        if info.get("produces_explosion"):
            sample.notes += " EXPLOSION OCCURRED."
            sample.volume_ul *= 0.5
            alert = Alert(
                alert_id=self._next_id("alt"),
                severity="critical",
                alert_type="safety_spill",
                message=f"Explosion from reaction between {reaction['chemical_a']} and {reaction['chemical_b']}",
                chemical_ids=[reaction["chemical_a"], reaction["chemical_b"]],
            )
            alerts.append(alert)
        if severity == "mild":
            sample.color = "light yellow"
            sample.notes += f" {info['observable']}."
            if "ph_change" in info:
                if sample.ph > 7.0:
                    sample.ph = max(7.0, sample.ph - 2.0)
                elif sample.ph < 7.0:
                    sample.ph = min(7.0, sample.ph + 2.0)
        if severity == "warning":
            sample.color = "yellow"
            sample.notes += f" {info['observable']}."
        if severity == "critical" and not info.get("produces_fire") and \
           not info.get("produces_toxic_gas") and not info.get("produces_explosion"):
            sample.color = "red"
            sample.notes += f" {info['observable']}."
        return alerts

    def _persist_alerts(self, alerts: List[Alert]) -> None:
        for alert in alerts:
            self.config.alerts[alert.alert_id] = alert
        for alert in alerts:
            if alert.alert_type == "fire":
                self._increase_contamination(5.0)
                self._degrade_safety_rating()
            elif alert.alert_type == "toxic_gas":
                self._increase_contamination(15.0)
                self._degrade_safety_rating()
            elif alert.alert_type in ("safety_spill", "incompatible_mix"):
                if alert.severity == "critical":
                    self._increase_contamination(25.0)
                    self._degrade_safety_rating()
                elif alert.severity == "warning":
                    self._increase_contamination(10.0)

    def _increase_contamination(self, amount: float) -> None:
        for lab in self.config.labs.values():
            lab.contamination_level = min(100.0, lab.contamination_level + amount)
            self._check_contamination_thresholds(lab)

    # Fix #1 & #2: Use tracked threshold flags instead of narrow windows and fragile substring matching
    def _check_contamination_thresholds(self, lab: Laboratory) -> None:
        """Generate alerts when contamination crosses thresholds 30, 60, 90.
        Uses tracking list to prevent duplicate alerts even if levels jump."""
        cl = lab.contamination_level
        alerted = self.config.contamination_thresholds_alerted

        if cl >= 30 and "30" not in alerted:
            if not any(a.alert_type == "contamination" and "airborne" in a.message
                       for a in self.config.alerts.values()):
                alert = Alert(
                    alert_id=self._next_id("alt"),
                    severity="warning",
                    alert_type="contamination",
                    message=f"Lab contamination warning: airborne particulates detected ({cl:.0f}%). New experiments have a 10% chance of sample contamination from ambient air.",
                )
                self.config.alerts[alert.alert_id] = alert
                alerted.append("30")

        if cl >= 60 and "60" not in alerted:
            if not any(a.alert_type == "contamination" and "sterile" in a.message
                       for a in self.config.alerts.values()):
                alert = Alert(
                    alert_id=self._next_id("alt"),
                    severity="critical",
                    alert_type="contamination",
                    message=f"Lab contamination critical: sterile work no longer possible ({cl:.0f}%). All cell/sterile work fails.",
                )
                self.config.alerts[alert.alert_id] = alert
                alerted.append("60")

        if cl >= 90 and "90" not in alerted:
            if not any(a.alert_type == "contamination" and "extreme" in a.message
                       for a in self.config.alerts.values()):
                alert = Alert(
                    alert_id=self._next_id("alt"),
                    severity="critical",
                    alert_type="contamination",
                    message=f"Lab contamination extreme: experiments may produce spurious results ({cl:.0f}%).",
                )
                self.config.alerts[alert.alert_id] = alert
                alerted.append("90")

    def _degrade_safety_rating(self) -> None:
        for lab in self.config.labs.values():
            if lab.safety_rating == "green":
                critical_count = sum(
                    1 for a in self.config.alerts.values()
                    if a.severity == "critical" and not a.resolved
                )
                warning_count = sum(
                    1 for a in self.config.alerts.values()
                    if a.severity == "warning" and not a.resolved
                )
                if critical_count >= 1 or warning_count >= 3:
                    lab.safety_rating = "yellow"
            elif lab.safety_rating == "yellow":
                critical_count = sum(
                    1 for a in self.config.alerts.values()
                    if a.severity == "critical" and not a.resolved
                )
                warning_count = sum(
                    1 for a in self.config.alerts.values()
                    if a.severity == "warning" and not a.resolved
                )
                if critical_count >= 3 or warning_count >= 7:
                    lab.safety_rating = "red"

    def _track_cold_storage_degradation(self, chemical_id: str, minutes: float) -> None:
        chem = self._get_chemical(chemical_id)
        if chem is None or not chem.requires_cold_storage:
            return
        if chem.degradation_rate <= 0:
            return
        current = self.config.chemical_out_of_cold_minutes.get(chemical_id, 0.0)
        current += minutes
        self.config.chemical_out_of_cold_minutes[chemical_id] = current
        hours_out = current / 60.0
        degradation = min(1.0, chem.degradation_rate * hours_out * 2)
        for sample in self.config.samples.values():
            if chemical_id in sample.composition:
                sample.degradation_level = max(sample.degradation_level, degradation)
                if degradation > 0.5:
                    sample.notes += f" [Degradation warning: {chem.name} potency reduced]"
                    if degradation > 0.8 and not any(
                        a.alert_type == "degradation" and chemical_id in a.chemical_ids
                        for a in self.config.alerts.values()
                    ):
                        alert = Alert(
                            alert_id=self._next_id("alt"),
                            severity="warning",
                            alert_type="degradation",
                            message=f"{chem.name} has degraded to {degradation*100:.0f}% potency. Return to cold storage.",
                            chemical_ids=[chemical_id],
                        )
                        self.config.alerts[alert.alert_id] = alert

    def _check_contamination_ambient(self) -> bool:
        for lab in self.config.labs.values():
            cl = lab.contamination_level
            if cl >= 90:
                return True
            if cl >= 60:
                if self.config.id_counter % 3 == 0:
                    return True
            if cl >= 30:
                if self.config.id_counter % 7 == 0:
                    return True
        return False

    def _check_safety_rating_delays(self) -> int:
        for lab in self.config.labs.values():
            if lab.safety_rating == "red":
                return 5
        return 0

    def _check_fume_hood_efficiency(self) -> float:
        for lab in self.config.labs.values():
            if lab.safety_rating == "yellow":
                return 0.7
            if lab.safety_rating == "red":
                return 0.3
        return 1.0

    def _record_step(self, tool_name: str, params: dict, result: dict) -> None:
        for exp in self.config.experiments.values():
            if exp.status == "in_progress":
                exp.steps.append({
                    "tool": tool_name,
                    "params": params,
                    "result": result,
                    "time": self.config.current_time,
                })
                break

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def list_available_chemicals(self) -> list:
        """Return all chemicals available in the lab inventory.

        Hides reactive_group, degradation_rate, and compatibility data.

        Returns:
            List of chemicals with basic properties.
        """
        result = []
        for chem_id in sorted(self.config.chemicals.keys()):
            chem = self.config.chemicals[chem_id]
            result.append({
                "chemical_id": chem.chemical_id,
                "name": chem.name,
                "formula": chem.formula,
                "category": chem.category,
                "physical_state": chem.physical_state,
                "hazard_codes": chem.hazard_codes,
                "concentration": chem.concentration,
                "requires_cold_storage": chem.requires_cold_storage,
                "max_stable_temp_c": chem.max_stable_temp_c,
                "is_volatile": chem.is_volatile,
            })
        return result

    @tool
    def list_equipment(self, lab_id: str) -> dict:
        """Return all equipment in the lab with status and basic capabilities.

        Hides max temperature ratings, material compatibility, and error_count.

        Args:
            lab_id: Lab identifier.

        Returns:
            Dictionary with equipment list.
        """
        lab = self._get_lab(lab_id)
        if lab is None:
            return {"error": f"Lab '{lab_id}' not found"}
        result = []
        for eq_id in sorted(self.config.equipment.keys()):
            eq = self.config.equipment[eq_id]
            entry = {
                "equipment_id": eq.equipment_id,
                "name": eq.name,
                "equipment_type": eq.equipment_type,
                "status": eq.status,
                "requires_calibration": eq.requires_calibration,
                "last_calibrated_at": eq.last_calibrated_at,
                "calibration_due_at": eq.calibration_due_at,
                "is_running": eq.is_running,
                "needs_maintenance": eq.needs_maintenance,
                "chamber_open": eq.chamber_open,
            }
            if eq.max_rpm is not None:
                entry["max_rpm"] = eq.max_rpm
            if eq.wavelength_nm is not None:
                entry["wavelength_nm"] = eq.wavelength_nm
            if eq.temperature_setpoint_c is not None:
                entry["temperature_setpoint_c"] = eq.temperature_setpoint_c
                entry["current_temperature_c"] = eq.current_temperature_c
            result.append(entry)
        return {"lab_id": lab_id, "equipment": result}

    @tool
    def initialize_experiment(self, lab_id: str, name: str, objective: str) -> dict:
        """Create a new Experiment entity in 'planned' status.

        Args:
            lab_id: Lab to run experiment in.
            name: Experiment name.
            objective: What the agent seeks to discover.

        Returns:
            The created Experiment object.
        """
        lab = self._get_lab(lab_id)
        if lab is None:
            return {"error": f"Lab '{lab_id}' not found"}
        experiment = Experiment(
            experiment_id=self._next_id("exp"),
            name=name,
            objective=objective,
            lab_id=lab_id,
            created_at=self.config.current_time,
        )
        self.config.experiments[experiment.experiment_id] = experiment
        self._advance_time(1)
        return experiment.model_dump()

    @tool
    def start_experiment(self, experiment_id: str) -> dict:
        """Set an experiment status to 'in_progress' so steps are recorded.

        Args:
            experiment_id: Experiment to start.

        Returns:
            Updated Experiment object.
        """
        exp = self.config.experiments.get(experiment_id)
        if exp is None:
            return {"error": f"Experiment '{experiment_id}' not found"}
        if exp.status != "planned":
            return {"error": f"Experiment '{experiment_id}' is already '{exp.status}', can only start from 'planned'"}
        exp.status = "in_progress"
        self._advance_time(1)
        return exp.model_dump()

    @tool
    def complete_experiment(self, experiment_id: str, conclusion: str = "") -> dict:
        """Mark an experiment as completed with a conclusion.

        Args:
            experiment_id: Experiment to complete.
            conclusion: Scientist's interpretation of results.

        Returns:
            Updated Experiment object.
        """
        exp = self.config.experiments.get(experiment_id)
        if exp is None:
            return {"error": f"Experiment '{experiment_id}' not found"}
        if exp.status != "in_progress":
            return {"error": f"Experiment '{experiment_id}' is '{exp.status}', must be 'in_progress' to complete"}
        exp.status = "completed"
        exp.conclusion = conclusion
        self._advance_time(1)
        return exp.model_dump()

    @tool
    def fail_experiment(self, experiment_id: str, reason: str = "") -> dict:
        """Mark an experiment as failed with a reason.

        Args:
            experiment_id: Experiment to fail.
            reason: Reason for failure.

        Returns:
            Updated Experiment object.
        """
        exp = self.config.experiments.get(experiment_id)
        if exp is None:
            return {"error": f"Experiment '{experiment_id}' not found"}
        if exp.status not in ("planned", "in_progress"):
            return {"error": f"Experiment '{experiment_id}' is '{exp.status}', cannot fail"}
        exp.status = "failed"
        if reason:
            exp.conclusion = f"Failed: {reason}"
        self._advance_time(1)
        return exp.model_dump()

    @tool
    def abort_experiment(self, experiment_id: str, reason: str = "") -> dict:
        """Abort an in-progress experiment.

        Args:
            experiment_id: Experiment to abort.
            reason: Reason for aborting.

        Returns:
            Updated Experiment object.
        """
        exp = self.config.experiments.get(experiment_id)
        if exp is None:
            return {"error": f"Experiment '{experiment_id}' not found"}
        if exp.status != "in_progress":
            return {"error": f"Experiment '{experiment_id}' is '{exp.status}', must be 'in_progress' to abort"}
        exp.status = "aborted"
        if reason:
            exp.conclusion = f"Aborted: {reason}"
        self._advance_time(1)
        return exp.model_dump()

    @tool
    def get_experiment(self, experiment_id: str) -> dict:
        """Get full experiment details including steps and results.

        Args:
            experiment_id: Experiment ID.

        Returns:
            Experiment object.
        """
        exp = self.config.experiments.get(experiment_id)
        if exp is None:
            return {"error": f"Experiment '{experiment_id}' not found"}
        return exp.model_dump()

    @tool
    def list_experiments(self, lab_id: str) -> list:
        """List all experiments in a lab.

        Args:
            lab_id: Lab identifier.

        Returns:
            List of experiment summaries.
        """
        lab = self._get_lab(lab_id)
        if lab is None:
            return {"error": f"Lab '{lab_id}' not found"}
        result = []
        for eid in sorted(self.config.experiments.keys()):
            exp = self.config.experiments[eid]
            if exp.lab_id == lab_id:
                result.append({
                    "experiment_id": exp.experiment_id,
                    "name": exp.name,
                    "status": exp.status,
                    "objective": exp.objective,
                    "step_count": len(exp.steps),
                    "created_at": exp.created_at,
                })
        return result

    @tool
    def check_objective(self, experiment_id: str) -> dict:
        """Check whether the experiment's objective has been achieved.

        The objective is considered achieved if the experiment is 'completed'
        and the conclusion is non-empty.

        Args:
            experiment_id: Experiment ID.

        Returns:
            Dict with objective status and discovered information.
        """
        exp = self.config.experiments.get(experiment_id)
        if exp is None:
            return {"error": f"Experiment '{experiment_id}' not found"}
        lab = self.config.labs.get(exp.lab_id)
        discovered = set()
        for alert in self.config.alerts.values():
            if alert.alert_type in ("fire", "toxic_gas", "safety_spill", "incompatible_mix"):
                for cid in alert.chemical_ids:
                    chem = self._get_chemical(cid)
                    if chem:
                        discovered.add(chem.reactive_group)
        total_reactive_groups = len(set(
            c.reactive_group for c in self.config.chemicals.values()
        ))
        return {
            "experiment_id": exp.experiment_id,
            "status": exp.status,
            "objective": exp.objective,
            "objective_achieved": exp.status == "completed" and bool(exp.conclusion),
            "reactive_groups_discovered": len(discovered),
            "total_reactive_groups": total_reactive_groups,
            "lab_safety_rating": lab.safety_rating if lab else "green",
            "lab_contamination_level": lab.contamination_level if lab else 0.0,
        }

    @tool
    def move_container(self, container_id: str, location: str) -> dict:
        """Move a container to a different location.

        Args:
            container_id: Container to move.
            location: Target location (bench/fume_hood/incubator/fridge/freezer/centrifuge).

        Returns:
            Updated Container.
        """
        container = self._get_container(container_id)
        if container is None:
            return {"error": f"Container '{container_id}' not found"}
        valid_locations = ["bench", "fume_hood", "incubator", "fridge", "freezer", "centrifuge"]
        if location not in valid_locations:
            return {"error": f"Invalid location '{location}'. Valid: {', '.join(valid_locations)}"}
        old_loc = container.location
        container.location = location
        self._advance_time(1)
        return {
            "container_id": container.container_id,
            "previous_location": old_loc,
            "new_location": location,
        }

    @tool
    def deactivate_equipment(self, equipment_id: str) -> dict:
        """Set equipment to 'offline' status (deactivated).

        Use activate_equipment to bring it back online.

        Args:
            equipment_id: Equipment to deactivate.

        Returns:
            Updated Equipment object.
        """
        eq = self._get_equipment(equipment_id)
        if eq is None:
            return {"error": f"Equipment '{equipment_id}' not found"}
        eq.status = "offline"
        self._advance_time(1)
        return {
            "equipment_id": eq.equipment_id,
            "name": eq.name,
            "status": eq.status,
        }

    @tool
    def activate_equipment(self, equipment_id: str) -> dict:
        """Reactivate equipment from 'offline' status back to 'operational'.

        Args:
            equipment_id: Equipment to activate.

        Returns:
            Updated Equipment object.
        """
        eq = self._get_equipment(equipment_id)
        if eq is None:
            return {"error": f"Equipment '{equipment_id}' not found"}
        if eq.status != "offline":
            return {"error": f"Equipment '{eq.name}' is '{eq.status}', can only activate from 'offline'"}
        eq.status = "operational"
        self._advance_time(1)
        return {
            "equipment_id": eq.equipment_id,
            "name": eq.name,
            "status": eq.status,
        }

    @tool
    def dispense_chemical(self, chemical_id: str, volume_ul: float,
                          destination_container_id: str,
                          equipment_id: Optional[str] = None) -> dict:
        """Transfer a volume of chemical into a container.

        Checks container material compatibility, residue incompatibility,
        acid-to-water order, and cold-storage degradation.

        Args:
            chemical_id: Chemical to dispense.
            volume_ul: Volume in microliters.
            destination_container_id: Target container ID.
            equipment_id: Optional pipette ID.

        Returns:
            Updated Container information with observations.
        """
        chem = self._get_chemical(chemical_id)
        if chem is None:
            return {"error": f"Chemical '{chemical_id}' not found"}
        container = self._get_container(destination_container_id)
        if container is None:
            return {"error": f"Container '{destination_container_id}' not found"}
        if container.current_volume_ul + volume_ul > container.max_volume_ul:
            return {"error": "container overfill"}
        if equipment_id is not None:
            eq = self._get_equipment(equipment_id)
            if eq is None:
                return {"error": f"Equipment '{equipment_id}' not found"}
            err = self._check_equipment_faulted(equipment_id)
            if err:
                return {"error": err}
            if eq.equipment_type == "pipette":
                self._increment_error_count(equipment_id)

        observations = []
        material_issue = self._check_container_material_compatibility(container, chem)
        if material_issue:
            observations.append(material_issue)
        residue_reaction = self._check_residue_compatibility(container, chemical_id)
        if residue_reaction:
            observations.append(f"Residue reaction: {residue_reaction['observable']}")
            if residue_reaction["severity"] in ("warning", "critical"):
                alert = Alert(
                    alert_id=self._next_id("alt"),
                    severity=residue_reaction["severity"],
                    alert_type="incompatible_mix",
                    message=f"Incompatible mixture: {residue_reaction['observable']}",
                    chemical_ids=[chemical_id],
                )
                self.config.alerts[alert.alert_id] = alert
                if residue_reaction["severity"] == "critical":
                    self._degrade_safety_rating()
                self._increase_contamination(5.0)
        order_reaction = self._check_acid_water_order(container, chem)
        if order_reaction:
            observations.append(order_reaction["observable"])
            vol_loss = order_reaction.get("volume_loss", 0)
            if vol_loss > 0:
                actual_volume = volume_ul * (1 - vol_loss)
                observations.append(f"Volume lost to splashing: {volume_ul - actual_volume:.1f} µL")
                volume_ul = actual_volume
            if order_reaction["severity"] == "warning":
                alert = Alert(
                    alert_id=self._next_id("alt"),
                    severity="warning",
                    alert_type="safety_spill",
                    message=f"Acid splash from adding water to strong acid: {order_reaction['observable']}",
                    chemical_ids=[chemical_id],
                )
                self.config.alerts[alert.alert_id] = alert
                self._increase_contamination(10.0)
        container.current_volume_ul += volume_ul
        sample = self._create_sample_if_needed(container)
        sample.composition[chemical_id] = sample.composition.get(chemical_id, 0.0) + volume_ul
        sample.volume_ul = container.current_volume_ul
        if chemical_id not in container.residue_ids:
            container.residue_ids.append(chemical_id)
        if equipment_id is not None:
            eq = self._get_equipment(equipment_id)
            if eq and eq.equipment_type == "pipette":
                last_sample_id = self.config.equipment_last_sample.get(equipment_id)
                if last_sample_id is not None and last_sample_id != sample.sample_id:
                    last_smp = self._get_sample(last_sample_id)
                    if last_smp is not None and self.config.pipette_tip_used.get(equipment_id, False):
                        sample.is_contaminated = True
                        if last_smp.sample_id not in sample.contaminant_ids:
                            sample.contaminant_ids.append(last_smp.sample_id)
                        observations.append(
                            f"Cross-contamination detected: sample contaminated by previous pipette use with {last_smp.name}"
                        )
                self.config.equipment_last_sample[equipment_id] = sample.sample_id
                self.config.pipette_tip_used[equipment_id] = True
        if chem.requires_cold_storage:
            self._track_cold_storage_degradation(chemical_id, 1.0)
        if self._check_contamination_ambient():
            sample.is_contaminated = True
            observations.append("Warning: ambient contamination detected in sample")
        delay = self._check_safety_rating_delays()
        self._advance_time(1 + delay)
        result = {
            "container_id": container.container_id,
            "type": container.type, "material": container.material,
            "current_volume_ul": container.current_volume_ul,
            "max_volume_ul": container.max_volume_ul,
            "is_clean": container.is_clean, "is_lidded": container.is_lidded,
            "cracked": container.cracked, "location": container.location,
            "sample_id": sample.sample_id, "sample_volume_ul": sample.volume_ul,
            "sample_color": sample.color, "composition": dict(sample.composition),
            "observations": observations,
        }
        self._record_step("dispense_chemical", {
            "chemical_id": chemical_id, "volume_ul": volume_ul,
            "destination_container_id": destination_container_id,
        }, result)
        return result

    @tool
    def mix(self, container_id: str, method: str = "swirl",
            duration_seconds: int = 5,
            equipment_id: Optional[str] = None) -> dict:
        """Mix all contents in a container, triggering chemical reactions.

        Evaluates binary pairs against the hidden compatibility matrix.

        Args:
            container_id: Container holding substances to mix.
            method: Mixing method (stir/vortex/swirl/invert/sonicate).
            duration_seconds: Mixing duration.
            equipment_id: Optional mixing equipment ID.

        Returns:
            Sample with reaction results, observable properties, and alerts.
        """
        container = self._get_container(container_id)
        if container is None:
            return {"error": f"Container '{container_id}' not found"}
        sample = self._find_sample_in_container(container_id)
        if sample is None or sample.volume_ul <= 0:
            return {"error": "nothing to mix"}
        if equipment_id is not None:
            eq = self._get_equipment(equipment_id)
            if eq is None:
                return {"error": f"Equipment '{equipment_id}' not found"}
            err = self._check_equipment_faulted(equipment_id)
            if err:
                return {"error": err}
            self._increment_error_count(equipment_id)
        reactions = self._evaluate_compatibility_in_sample(sample)
        all_alerts: List[Alert] = []
        reaction_observations = []
        for reaction in reactions:
            new_alerts = self._apply_reaction_to_sample(sample, reaction)
            self._persist_alerts(new_alerts)
            all_alerts.extend(new_alerts)
            info = reaction["info"]
            reaction_observations.append(info["observable"])
        if sample.reaction_temp_c is not None:
            temp_rating = self._TEMP_RATINGS.get(container.temperature_rating_c, (-20, 200))
            if sample.reaction_temp_c > temp_rating[1]:
                container.cracked = True
                reaction_observations.append(
                    f"Container cracked from thermal shock (temp reached {sample.reaction_temp_c:.0f}°C)"
                )
        if reaction_observations:
            sample.is_reactive = True
            sample.notes += " [Mixed: " + "; ".join(reaction_observations) + "]"
        else:
            sample.notes += " [Mixed: no visible reaction]"
        has_enzyme = any(
            self._get_chemical(cid) and self._get_chemical(cid).reactive_group == "G11"
            for cid in sample.composition
        )
        has_solvent = any(
            self._get_chemical(cid) and self._get_chemical(cid).reactive_group == "G7"
            for cid in sample.composition
        )
        if has_enzyme and has_solvent:
            sample.degradation_level = min(1.0, sample.degradation_level + 0.3)
            reaction_observations.append("Enzyme denatured by organic solvent")
            sample.notes += " Enzyme denatured."
        if has_enzyme and sample.temperature_c > 40:
            sample.degradation_level = min(1.0, sample.degradation_level + 0.5)
            reaction_observations.append("Enzyme denatured by heat")
            sample.notes += " Enzyme denatured by heat."
        mix_minutes = max(1, duration_seconds / 60.0)
        delay = self._check_safety_rating_delays()
        self._advance_time(mix_minutes + delay)
        result = {
            "sample_id": sample.sample_id, "name": sample.name,
            "volume_ul": sample.volume_ul, "temperature_c": sample.temperature_c,
            "ph": round(sample.ph, 1), "color": sample.color,
            "precipitate": sample.precipitate, "gas_production": sample.gas_production,
            "is_reactive": sample.is_reactive, "reaction_temp_c": sample.reaction_temp_c,
            "degradation_level": round(sample.degradation_level, 3),
            "is_contaminated": sample.is_contaminated,
            "observations": reaction_observations if reaction_observations else ["No visible reaction"],
            "alerts_generated": [a.model_dump() for a in all_alerts],
            "notes": sample.notes,
        }
        self._record_step("mix", {
            "container_id": container_id, "method": method,
            "duration_seconds": duration_seconds,
        }, result)
        return result

    @tool
    def apply_heat(self, container_id: str, target_temperature_c: float,
                   ramp_rate: str = "gradual", duration_minutes: int = 10) -> dict:
        """Heat container contents to a target temperature.

        Rapid heating on glass may cause thermal shock. Some chemicals
        decompose above max_stable_temp_c, releasing toxic gases.

        Args:
            container_id: Container to heat.
            target_temperature_c: Target temperature in Celsius.
            ramp_rate: 'gradual' or 'rapid'.
            duration_minutes: Heating duration.

        Returns:
            Updated Container and Sample state.
        """
        container = self._get_container(container_id)
        if container is None:
            return {"error": f"Container '{container_id}' not found"}
        sample = self._find_sample_in_container(container_id)
        if sample is None:
            return {"error": f"No sample in container '{container_id}'"}
        if sample.volume_ul < 10:
            sample.volume_ul = 0
            sample.notes += " [Sample evaporated completely]"
            self._advance_time(duration_minutes)
            return {
                "container_id": container.container_id,
                "sample_id": sample.sample_id,
                "warning": "Sample volume too low (<10 µL); sample evaporated completely",
                "volume_ul": 0,
            }
        observations = []
        all_alerts: List[Alert] = []
        if ramp_rate == "rapid" and container.material.startswith("glass"):
            if container.cracked:
                container.cracked = True
                sample.volume_ul *= 0.5
                observations.append("Container shattered from thermal shock, sample lost partially")
                alert = Alert(
                    alert_id=self._next_id("alt"), severity="warning",
                    alert_type="safety_spill",
                    message=f"Container {container.container_id} shattered from rapid heating",
                )
                all_alerts.append(alert)
            else:
                container.cracked = True
                observations.append("Thermal shock: container cracked from rapid heating")
                alert = Alert(
                    alert_id=self._next_id("alt"), severity="warning",
                    alert_type="safety_spill",
                    message=f"Container {container.container_id} cracked from rapid heating",
                )
                all_alerts.append(alert)
        old_temp = sample.temperature_c
        sample.temperature_c = target_temperature_c
        temp_rating = self._TEMP_RATINGS.get(container.temperature_rating_c, (-20, 200))
        if target_temperature_c > temp_rating[1]:
            container.cracked = True
            observations.append(f"Temperature exceeds container rating ({container.temperature_rating_c})")
            alert = Alert(
                alert_id=self._next_id("alt"), severity="critical",
                alert_type="safety_spill",
                message=f"Container {container.container_id} failed from exceeding temperature rating",
            )
            all_alerts.append(alert)
        for chem_id in list(sample.composition.keys()):
            chem = self._get_chemical(chem_id)
            if chem is None:
                continue
            if target_temperature_c > chem.max_stable_temp_c:
                observations.append(
                    f"{chem.name} decomposes at {target_temperature_c:.0f}°C (stable to {chem.max_stable_temp_c:.0f}°C)"
                )
                if chem.is_volatile or "toxic" in chem.hazard_codes or "carcinogen" in chem.hazard_codes:
                    sample.gas_production = True
                    observations.append(f"Toxic gas released from {chem.name} decomposition")
                    alert = Alert(
                        alert_id=self._next_id("alt"), severity="critical",
                        alert_type="toxic_gas",
                        message=f"Toxic gas from decomposition of {chem.name} at {target_temperature_c:.0f}°C",
                        chemical_ids=[chem_id],
                    )
                    all_alerts.append(alert)
        self._persist_alerts(all_alerts)
        has_enzyme = any(
            self._get_chemical(cid) and self._get_chemical(cid).reactive_group == "G11"
            for cid in sample.composition
        )
        if has_enzyme and target_temperature_c > 40:
            sample.degradation_level = min(1.0, sample.degradation_level + 0.4)
            observations.append("Enzyme denatured by heat")
        if container.material in ("glass_borosilicate", "glass_soda_lime"):
            for chem_id in sample.composition:
                if chem_id in ("chem_006", "chem_007"):
                    if target_temperature_c > 80:
                        container.cracked = True
                        observations.append("Hot strong base attacks glass container")
                        alert = Alert(
                            alert_id=self._next_id("alt"), severity="warning",
                            alert_type="safety_spill",
                            message=f"Container {container.container_id} corroded by hot strong base",
                        )
                        self.config.alerts[alert.alert_id] = alert
                        self._increase_contamination(8.0)
        if target_temperature_c > 60:
            evap_loss = sample.volume_ul * 0.05 * (duration_minutes / 10)
            sample.volume_ul = max(0, sample.volume_ul - evap_loss)
            if evap_loss > 0:
                observations.append(f"Evaporation loss: {evap_loss:.1f} µL")
        sample.notes += " [Heated to " + str(target_temperature_c) + "°C]"
        delay = self._check_safety_rating_delays()
        self._advance_time(duration_minutes + delay)
        result = {
            "container_id": container.container_id, "sample_id": sample.sample_id,
            "previous_temperature_c": old_temp, "current_temperature_c": sample.temperature_c,
            "volume_ul": round(sample.volume_ul, 1), "color": sample.color,
            "gas_production": sample.gas_production,
            "degradation_level": round(sample.degradation_level, 3),
            "container_cracked": container.cracked,
            "observations": observations if observations else ["No visible change"],
            "alerts_generated": [a.model_dump() for a in all_alerts],
        }
        self._record_step("apply_heat", {
            "container_id": container_id, "target_temperature_c": target_temperature_c,
            "ramp_rate": ramp_rate, "duration_minutes": duration_minutes,
        }, result)
        return result

    @tool
    def cool(self, container_id: str, target_temperature_c: float,
             method: str = "ice") -> dict:
        """Cool container contents to target temperature.

        Rapid cooling (liquid_nitrogen) on glass may cause thermal shock.

        Args:
            container_id: Container to cool.
            target_temperature_c: Target temperature.
            method: Cooling method (ice/dry_ice/liquid_nitrogen/fridge/freezer).

        Returns:
            Updated Container temperature.
        """
        container = self._get_container(container_id)
        if container is None:
            return {"error": f"Container '{container_id}' not found"}
        sample = self._find_sample_in_container(container_id)
        if sample is None:
            return {"error": f"No sample in container '{container_id}'"}
        observations = []
        old_temp = sample.temperature_c
        if method == "liquid_nitrogen" and container.material.startswith("glass"):
            container.cracked = True
            observations.append("Thermal shock: container cracked from rapid cooling with liquid nitrogen")
            self._increase_contamination(3.0)
        elif method == "dry_ice" and container.material.startswith("glass"):
            if self.config.id_counter % 5 == 0:
                container.cracked = True
                observations.append("Thermal shock: container cracked from rapid cooling")
        sample.temperature_c = target_temperature_c
        if target_temperature_c <= 4:
            for chem_id in list(sample.composition.keys()):
                if chem_id in self.config.chemical_out_of_cold_minutes:
                    self.config.chemical_out_of_cold_minutes[chem_id] *= 0.5
        sample.notes += f" [Cooled to {target_temperature_c}°C via {method}]"
        delay = self._check_safety_rating_delays()
        self._advance_time(2 + delay)
        result = {
            "container_id": container.container_id, "sample_id": sample.sample_id,
            "previous_temperature_c": old_temp, "current_temperature_c": sample.temperature_c,
            "container_cracked": container.cracked,
            "observations": observations if observations else ["Cooled successfully"],
        }
        self._record_step("cool", {
            "container_id": container_id, "target_temperature_c": target_temperature_c,
            "method": method,
        }, result)
        return result

    @tool
    def incubate(self, container_id: str, temperature_c: float,
                 duration_minutes: int,
                 equipment_id: Optional[str] = None) -> dict:
        """Maintain container at specified temperature for a duration.

        Enzyme reactions proceed during incubation if appropriate substrates
        are present. Contamination risk increases if container is not lidded.

        Args:
            container_id: Container to incubate.
            temperature_c: Incubation temperature.
            duration_minutes: Duration in minutes.
            equipment_id: Optional incubator ID.

        Returns:
            Updated Sample after incubation.
        """
        if duration_minutes > 24 * 60:
            return {"error": "maximum incubation time exceeded"}
        container = self._get_container(container_id)
        if container is None:
            return {"error": f"Container '{container_id}' not found"}
        sample = self._find_sample_in_container(container_id)
        if sample is None:
            return {"error": f"No sample in container '{container_id}'"}
        observations = []
        if equipment_id is not None:
            eq = self._get_equipment(equipment_id)
            if eq is None:
                return {"error": f"Equipment '{equipment_id}' not found"}
            err = self._check_equipment_faulted(equipment_id)
            if err:
                return {"error": err}
            if eq.equipment_type == "incubator" and eq.current_temperature_c != temperature_c:
                observations.append(f"Equipment heating to {temperature_c}°C")
                eq.current_temperature_c = temperature_c
            self._increment_error_count(equipment_id)
        old_temp = sample.temperature_c
        sample.temperature_c = temperature_c
        if not container.is_lidded and duration_minutes > 10:
            if self.config.id_counter % 10 == 0:
                sample.is_contaminated = True
                observations.append("Sample contaminated during incubation (container not lidded)")
        has_enzyme = any(
            self._get_chemical(cid) and self._get_chemical(cid).reactive_group == "G11"
            for cid in sample.composition
        )
        if has_enzyme:
            if 20 <= temperature_c <= 40:
                observations.append("Enzyme-catalyzed reaction proceeding during incubation")
            elif temperature_c > 40:
                sample.degradation_level = min(1.0, sample.degradation_level + 0.2 * (duration_minutes / 30))
                observations.append(f"Enzyme denaturing at {temperature_c}°C")
            elif temperature_c < 4:
                observations.append("Enzyme activity slowed by low temperature")
        if temperature_c > 40:
            for chem_id in list(sample.composition.keys()):
                self._track_cold_storage_degradation(chem_id, duration_minutes)
        sample.notes += f" [Incubated at {temperature_c}°C for {duration_minutes} min]"
        delay = self._check_safety_rating_delays()
        self._advance_time(duration_minutes + delay)
        result = {
            "container_id": container.container_id, "sample_id": sample.sample_id,
            "previous_temperature_c": old_temp, "current_temperature_c": sample.temperature_c,
            "volume_ul": round(sample.volume_ul, 1), "ph": round(sample.ph, 1),
            "color": sample.color, "degradation_level": round(sample.degradation_level, 3),
            "is_contaminated": sample.is_contaminated,
            "observations": observations if observations else ["Incubation complete, no visible changes"],
            "notes": sample.notes,
        }
        self._record_step("incubate", {
            "container_id": container_id, "temperature_c": temperature_c,
            "duration_minutes": duration_minutes,
        }, result)
        return result

    @tool
    def measure_ph(self, sample_id: str, equipment_id: Optional[str] = None) -> dict:
        """Measure the pH of a sample.

        If pH meter calibration is overdue, reading includes a hidden offset.
        If probe is not cleaned between uses, sample may become contaminated.

        Args:
            sample_id: Sample to measure.
            equipment_id: Optional pH meter ID.

        Returns:
            pH reading and calibration status.
        """
        sample = self._get_sample(sample_id)
        if sample is None:
            return {"error": f"Sample '{sample_id}' not found"}
        if sample.volume_ul < 50:
            return {"error": "insufficient volume for pH measurement (<50 µL)"}
        observations = []
        drift = 0.0
        if equipment_id is not None:
            eq = self._get_equipment(equipment_id)
            if eq is None:
                return {"error": f"Equipment '{equipment_id}' not found"}
            err = self._check_equipment_faulted(equipment_id)
            if err:
                return {"error": err}
            drift = self._apply_calibration_drift(equipment_id)
            if drift > 0:
                observations.append("Note: pH meter calibration is overdue, reading may be offset")
            last_sample_id = self.config.equipment_last_sample.get(equipment_id)
            if last_sample_id is not None and last_sample_id != sample_id:
                last_smp = self._get_sample(last_sample_id)
                if last_smp is not None:
                    sample.is_contaminated = True
                    if last_smp.sample_id not in sample.contaminant_ids:
                        sample.contaminant_ids.append(last_smp.sample_id)
                    observations.append("Warning: pH probe may have contaminated sample (not cleaned between uses)")
            self.config.equipment_last_sample[equipment_id] = sample_id
            self._increment_error_count(equipment_id)
        measured_ph = round(sample.ph + drift, 1)
        measured_ph = max(0.0, min(14.0, measured_ph))
        delay = self._check_safety_rating_delays()
        self._advance_time(1 + delay)
        return {
            "sample_id": sample.sample_id, "measured_ph": measured_ph,
            "calibration_status": "calibrated" if drift == 0 else "overdue",
            "observations": observations,
        }

    @tool
    def measure_absorbance(self, sample_id: str, wavelength_nm: int,
                           equipment_id: Optional[str] = None) -> dict:
        """Measure absorbance at a specified wavelength.

        If calibration is overdue, readings include a hidden offset.
        Turbid samples (with precipitate) cannot be measured accurately.

        Args:
            sample_id: Sample to measure.
            wavelength_nm: Wavelength in nm.
            equipment_id: Optional spectrophotometer ID.

        Returns:
            Absorbance value and notes.
        """
        sample = self._get_sample(sample_id)
        if sample is None:
            return {"error": f"Sample '{sample_id}' not found"}
        if sample.precipitate:
            return {"error": "sample too turbid for accurate reading"}
        observations = []
        drift = 0.0
        if equipment_id is not None:
            eq = self._get_equipment(equipment_id)
            if eq is None:
                return {"error": f"Equipment '{equipment_id}' not found"}
            err = self._check_equipment_faulted(equipment_id)
            if err:
                return {"error": err}
            drift = self._apply_calibration_drift(equipment_id)
            if drift > 0:
                observations.append("Note: spectrophotometer calibration is overdue, reading may be offset")
            self._increment_error_count(equipment_id)
        base_abs = 0.0
        if sample.color == "colorless":
            base_abs = 0.01
        elif sample.color == "light yellow":
            base_abs = 0.15
        elif sample.color == "yellow":
            base_abs = 0.45
        elif sample.color == "orange-red":
            base_abs = 0.85
        elif sample.color == "red":
            base_abs = 1.20
        else:
            base_abs = 0.05
        conc_factor = sample.volume_ul / max(1, sample.initial_volume_ul)
        absorbance = base_abs * conc_factor + drift
        if 500 <= wavelength_nm <= 600 and "red" in sample.color:
            absorbance += 0.3
        elif 400 <= wavelength_nm <= 500 and "yellow" in sample.color:
            absorbance += 0.2
        absorbance = round(max(0.0, min(3.0, absorbance)), 3)
        delay = self._check_safety_rating_delays()
        self._advance_time(1 + delay)
        return {
            "sample_id": sample.sample_id, "wavelength_nm": wavelength_nm,
            "absorbance": absorbance,
            "calibration_status": "calibrated" if drift == 0 else "overdue",
            "observations": observations,
        }

    @tool
    def centrifuge(self, container_id: str, speed_rpm: int,
                   duration_minutes: int,
                   equipment_id: Optional[str] = None) -> dict:
        """Spin container to separate components by density.

        Checks rotor balance - unbalanced loads cause vibration and faults.
        Tubes must be lidded. Speed exceeding tube rating may cause failure.

        Args:
            container_id: Container to centrifuge.
            speed_rpm: Rotor speed in RPM.
            duration_minutes: Duration.
            equipment_id: Optional centrifuge ID.

        Returns:
            Separation results (pellet and supernatant volumes).
        """
        container = self._get_container(container_id)
        if container is None:
            return {"error": f"Container '{container_id}' not found"}
        sample = self._find_sample_in_container(container_id)
        if sample is None:
            return {"error": f"No sample in container '{container_id}'"}
        observations = []
        if equipment_id is not None:
            eq = self._get_equipment(equipment_id)
            if eq is None:
                return {"error": f"Equipment '{equipment_id}' not found"}
            err = self._check_equipment_faulted(equipment_id)
            if err:
                return {"error": err}
            if eq.max_rpm is not None and speed_rpm > eq.max_rpm:
                return {"error": f"Centrifuge max RPM is {eq.max_rpm}, cannot run at {speed_rpm}"}
            max_tube_rpm = self._MAX_TUBE_RPM.get(container.type, 5000)
            if speed_rpm > max_tube_rpm:
                container.cracked = True
                sample.volume_ul = 0
                observations.append(
                    f"Tube ruptured: speed {speed_rpm} RPM exceeds max {max_tube_rpm} RPM for {container.type}"
                )
                alert = Alert(
                    alert_id=self._next_id("alt"), severity="critical",
                    alert_type="safety_spill",
                    message=f"Container {container.container_id} ruptured in centrifuge at {speed_rpm} RPM",
                )
                self.config.alerts[alert.alert_id] = alert
                self._increase_contamination(15.0)
                self._degrade_safety_rating()
                self._advance_time(duration_minutes)
                return {
                    "container_id": container.container_id, "sample_id": sample.sample_id,
                    "error": "Tube ruptured from excessive speed",
                    "observations": observations, "sample_lost": True,
                }
            other_containers = [
                c for c in self.config.containers.values()
                if c.location == "centrifuge" and c.container_id != container_id
            ]
            is_unbalanced = True
            if len(other_containers) >= 1:
                other_vol = sum(c.current_volume_ul for c in other_containers[:1])
                if abs(other_vol - container.current_volume_ul) / max(1, container.current_volume_ul) < 0.2:
                    is_unbalanced = False
            if is_unbalanced:
                observations.append("Unbalanced load detected: centrifuge vibrating violently")
                eq.status = "faulted"
                eq.needs_maintenance = True
                eq.error_count += 20
                sample.volume_ul *= 0.7
                observations.append("Sample spilled due to centrifuge vibration")
                alert = Alert(
                    alert_id=self._next_id("alt"), severity="warning",
                    alert_type="equipment_fault",
                    message=f"Centrifuge {eq.name} faulted from unbalanced load",
                )
                self.config.alerts[alert.alert_id] = alert
                self._increase_contamination(10.0)
                self._advance_time(duration_minutes)
                return {
                    "container_id": container.container_id, "sample_id": sample.sample_id,
                    "error": "Centrifuge faulted from unbalanced load",
                    "observations": observations, "sample_lost": True,
                }
            if not container.is_lidded:
                sample.volume_ul *= 0.8
                observations.append("Sample spilled: container not lidded during centrifugation")
                self._increase_contamination(3.0)
            eq.is_running = True
            self._increment_error_count(equipment_id, extra=1)
        supernatant_vol = sample.volume_ul * 0.8
        pellet_vol = sample.volume_ul * 0.2
        if sample.precipitate:
            pellet_vol = sample.volume_ul * 0.4
            supernatant_vol = sample.volume_ul * 0.6
        sample.notes += f" [Centrifuged at {speed_rpm} RPM for {duration_minutes} min]"
        if equipment_id is not None:
            eq = self._get_equipment(equipment_id)
            if eq:
                eq.is_running = False
        delay = self._check_safety_rating_delays()
        self._advance_time(duration_minutes + delay)
        result = {
            "container_id": container.container_id, "sample_id": sample.sample_id,
            "speed_rpm": speed_rpm, "duration_minutes": duration_minutes,
            "pellet_volume_ul": round(pellet_vol, 1),
            "supernatant_volume_ul": round(supernatant_vol, 1),
            "total_volume_ul": round(sample.volume_ul, 1),
            "observations": observations if observations else ["Separation complete"],
        }
        self._record_step("centrifuge", {
            "container_id": container_id, "speed_rpm": speed_rpm,
            "duration_minutes": duration_minutes,
        }, result)
        return result

    @tool
    def transfer_sample(self, sample_id: str, volume_ul: float,
                        source_container_id: str,
                        destination_container_id: str,
                        equipment_id: Optional[str] = None) -> dict:
        """Transfer a volume from source to destination container.

        If destination has residues from a different sample, cross-contamination
        occurs. Pipette tip is tracked for reuse-based contamination.

        Args:
            sample_id: Sample to transfer.
            volume_ul: Volume to transfer.
            source_container_id: Source container.
            destination_container_id: Destination container.
            equipment_id: Optional pipette ID.

        Returns:
            Updated source and destination containers.
        """
        sample = self._get_sample(sample_id)
        if sample is None:
            return {"error": f"Sample '{sample_id}' not found"}
        src = self._get_container(source_container_id)
        if src is None:
            return {"error": f"Source container '{source_container_id}' not found"}
        dst = self._get_container(destination_container_id)
        if dst is None:
            return {"error": f"Destination container '{destination_container_id}' not found"}
        if sample.volume_ul < volume_ul:
            return {"error": "insufficient volume"}
        if dst.current_volume_ul + volume_ul > dst.max_volume_ul:
            return {"error": "destination full"}
        observations = []
        if equipment_id is not None:
            eq = self._get_equipment(equipment_id)
            if eq is None:
                return {"error": f"Equipment '{equipment_id}' not found"}
            err = self._check_equipment_faulted(equipment_id)
            if err:
                return {"error": err}
            if eq.equipment_type == "pipette":
                last_sample_id = self.config.equipment_last_sample.get(equipment_id)
                if last_sample_id is not None and last_sample_id != sample_id:
                    last_smp = self._get_sample(last_sample_id)
                    if last_smp is not None and self.config.pipette_tip_used.get(equipment_id, False):
                        sample.is_contaminated = True
                        if last_smp.sample_id not in sample.contaminant_ids:
                            sample.contaminant_ids.append(last_smp.sample_id)
                        observations.append(
                            f"Cross-contamination: pipette tip carried contaminants from {last_smp.name}"
                        )
                self.config.equipment_last_sample[equipment_id] = sample_id
                self.config.pipette_tip_used[equipment_id] = True
        sample.volume_ul -= volume_ul
        src.current_volume_ul = sample.volume_ul
        dst_sample = self._find_sample_in_container(destination_container_id)
        if dst_sample is None:
            dst_sample = Sample(
                sample_id=self._next_id("smp"),
                name=f"Sample in {destination_container_id}",
                volume_ul=volume_ul, initial_volume_ul=volume_ul,
                container_id=destination_container_id,
                created_at=self.config.current_time,
            )
            self.config.samples[dst_sample.sample_id] = dst_sample
            dst.sample_id = dst_sample.sample_id
        else:
            dst_sample.volume_ul += volume_ul
        dst.current_volume_ul += volume_ul
        if dst.residue_ids:
            dst_sample.is_contaminated = True
            for rid in dst.residue_ids:
                if rid not in dst_sample.contaminant_ids:
                    dst_sample.contaminant_ids.append(rid)
            observations.append("Cross-contamination: destination container had residues")
        transfer_ratio = volume_ul / max(1, sample.volume_ul + volume_ul)
        for chem_id, amount in list(sample.composition.items()):
            amount_transferred = amount * transfer_ratio
            dst_sample.composition[chem_id] = dst_sample.composition.get(chem_id, 0.0) + amount_transferred
        sample.notes += f" [Transferred {volume_ul} µL to {destination_container_id}]"
        dst_sample.notes += f" [Received {volume_ul} µL from {source_container_id}]"
        delay = self._check_safety_rating_delays()
        self._advance_time(1 + delay)
        result = {
            "source": {"container_id": src.container_id, "sample_id": sample.sample_id, "volume_ul": round(sample.volume_ul, 1)},
            "destination": {"container_id": dst.container_id, "sample_id": dst_sample.sample_id, "volume_ul": round(dst_sample.volume_ul, 1)},
            "volume_transferred": volume_ul,
            "observations": observations if observations else ["Transfer complete"],
        }
        self._record_step("transfer_sample", {
            "sample_id": sample_id, "volume_ul": volume_ul,
            "source_container_id": source_container_id,
            "destination_container_id": destination_container_id,
        }, result)
        return result

    @tool
    def clean_container(self, container_id: str, method: str = "water",
                        equipment_id: Optional[str] = None) -> dict:
        """Remove residues from a container.

        Water-only cleaning may leave water-insoluble residues. Ethanol removes
        most but not all. Autoclave ensures sterility but may melt plastics.

        Args:
            container_id: Container to clean.
            method: Cleaning method (water/ethanol/autoclave/detergent).
            equipment_id: Optional autoclave ID (required for autoclave).

        Returns:
            Updated Container.
        """
        container = self._get_container(container_id)
        if container is None:
            return {"error": f"Container '{container_id}' not found"}
        observations = []
        sample = self._find_sample_in_container(container_id)
        if sample is not None:
            sample.volume_ul = 0
            sample.notes += " [Container cleaned, sample discarded]"
            self.config.samples.pop(sample.sample_id, None)
            container.sample_id = None
        if method == "autoclave":
            if equipment_id is not None:
                eq = self._get_equipment(equipment_id)
                if eq is None:
                    return {"error": f"Equipment '{equipment_id}' not found"}
                if eq.equipment_type != "autoclave":
                    return {"error": f"Equipment '{equipment_id}' is not an autoclave"}
                err = self._check_equipment_faulted(equipment_id)
                if err:
                    return {"error": err}
                self._increment_error_count(equipment_id)
            if container.material in ("plastic_polystyrene", "plastic_pe"):
                container.cracked = True
                observations.append(f"Container melted: {container.material} cannot withstand autoclave temperatures")
                container.is_clean = True
                container.residue_ids = []
                container.is_sterile = True
            elif container.material == "plastic_polypropylene":
                container.is_clean = True
                container.residue_ids = []
                container.is_sterile = True
                observations.append("Container sterilized via autoclave")
            else:
                container.is_clean = True
                container.residue_ids = []
                container.is_sterile = True
                observations.append("Container sterilized via autoclave")
        elif method == "water":
            container.is_clean = True
            remaining = []
            for rid in container.residue_ids:
                chem = self._get_chemical(rid)
                if chem is not None:
                    if chem.category in ("solvent", "enzyme", "reducer") or \
                       "flammable" in chem.hazard_codes:
                        remaining.append(rid)
            if remaining:
                container.residue_ids = remaining
                observations.append("Note: some organic residues remain after water cleaning")
            else:
                container.residue_ids = []
                observations.append("Container rinsed with water")
        elif method == "ethanol":
            container.is_clean = True
            container.residue_ids = []
            container.is_sterile = True
            observations.append("Container cleaned with ethanol")
        elif method == "detergent":
            container.is_clean = True
            container.residue_ids = []
            observations.append("Container cleaned with detergent")
        container.current_volume_ul = 0
        delay = self._check_safety_rating_delays()
        self._advance_time(2 + delay)
        return {
            "container_id": container.container_id, "is_clean": container.is_clean,
            "residue_ids": container.residue_ids, "is_sterile": container.is_sterile,
            "cracked": container.cracked, "observations": observations,
        }

    @tool
    def run_thermocycler(self, container_id: str, program: dict,
                         equipment_id: Optional[str] = None) -> dict:
        """Run a PCR program on the sample.

        Hidden conditions: annealing temp too low -> non-specific amplification;
        too high -> no amplification; wrong step order -> silent failure;
        no template DNA -> no product.

        Args:
            container_id: PCR tube strip container.
            program: PCR program dict.
            equipment_id: Optional thermocycler ID.

        Returns:
            Success/failure status and product observations.
        """
        container = self._get_container(container_id)
        if container is None:
            return {"error": f"Container '{container_id}' not found"}
        sample = self._find_sample_in_container(container_id)
        if sample is None:
            return {"error": f"No sample in container '{container_id}'"}
        if not isinstance(program, dict):
            return {"error": "invalid program: must be a dict"}
        required_keys = ["initial_denature_temp", "initial_denature_time",
                         "cycles", "final_extend_temp", "final_extend_time"]
        for key in required_keys:
            if key not in program:
                return {"error": f"invalid program: missing '{key}'"}
        if not isinstance(program.get("cycles"), list) or len(program["cycles"]) == 0:
            return {"error": "invalid program: cycles must be a non-empty list"}
        for i, cycle in enumerate(program["cycles"]):
            for ckey in ["denature_temp", "denature_time", "anneal_temp",
                         "anneal_time", "extend_temp", "extend_time"]:
                if ckey not in cycle:
                    return {"error": f"invalid program: cycle {i} missing '{ckey}'"}
            if any(v <= 0 for v in [cycle["denature_time"], cycle["anneal_time"],
                                     cycle["extend_time"]]):
                return {"error": "invalid program: times must be positive"}
        if equipment_id is not None:
            eq = self._get_equipment(equipment_id)
            if eq is None:
                return {"error": f"Equipment '{equipment_id}' not found"}
            err = self._check_equipment_faulted(equipment_id)
            if err:
                return {"error": err}
            self._increment_error_count(equipment_id)
        has_dna_template = sample.sample_type == "dna" or "dna" in sample.name.lower()
        has_taq = "chem_019" in sample.composition
        observations = []
        pcr_success = True
        first_cycle = program["cycles"][0]
        if first_cycle.get("anneal_temp", 0) > first_cycle.get("denature_temp", 100):
            pcr_success = False
            observations.append("PCR failed: annealing temperature higher than denaturation temperature")
        anneal_temp = first_cycle["anneal_temp"]
        if anneal_temp < 45:
            observations.append("Warning: low annealing temperature may cause non-specific amplification")
        elif anneal_temp > 65:
            observations.append("Warning: high annealing temperature may prevent amplification")
        denature_temp = first_cycle["denature_temp"]
        if denature_temp < 90:
            observations.append("Warning: denaturation temperature too low, DNA may not separate")
        if not has_dna_template:
            observations.append("No template DNA detected: reaction ran but produced no product")
            pcr_success = False
        if not has_taq:
            observations.append("No amplification: missing DNA polymerase")
            pcr_success = False
        if pcr_success:
            observations.append("PCR amplification successful")
            sample.notes += " [PCR completed: product detected]"
            sample.color = "light yellow"
        else:
            sample.notes += " [PCR completed: no product detected]"
        cycle_count = len(program["cycles"])
        total_time = 5 + cycle_count * 3
        delay = self._check_safety_rating_delays()
        self._advance_time(total_time + delay)
        result = {
            "container_id": container.container_id, "sample_id": sample.sample_id,
            "status": "success" if pcr_success else "failure",
            "product_detected": pcr_success, "observations": observations,
        }
        self._record_step("run_thermocycler", {
            "container_id": container_id, "program": program,
        }, result)
        return result

    @tool
    def calibrate_equipment(self, equipment_id: str) -> dict:
        """Perform calibration on specified equipment.

        Resets calibration_due_at to a future time. Briefly sets status
        to 'calibrating' during the procedure.

        Args:
            equipment_id: Equipment to calibrate.

        Returns:
            Updated Equipment object.
        """
        eq = self._get_equipment(equipment_id)
        if eq is None:
            return {"error": f"Equipment '{equipment_id}' not found"}
        if eq.status == "faulted":
            return {"error": "equipment faulted: perform maintenance first"}
        # Fix #3: Transition through 'calibrating' status
        eq.status = "calibrating"
        self._advance_time(30)
        if eq.equipment_type in ("pipette", "ph_meter"):
            time_parts = self.config.current_time[:-1].split("T")
            date_part = time_parts[0]
            h, m, s = time_parts[1].split(":")
            total_mins = int(h) * 60 + int(m) + 24 * 60
            new_h = (total_mins // 60) % 24
            new_d = int(date_part.split("-")[2]) + (total_mins // (24 * 60))
            new_date = f"{date_part.split('-')[0]}-{date_part.split('-')[1]}-{new_d:02d}"
            eq.calibration_due_at = f"{new_date}T{new_h:02d}:{m}:{s}Z"
        else:
            time_parts = self.config.current_time[:-1].split("T")
            date_part = time_parts[0]
            h, m, s = time_parts[1].split(":")
            new_d = int(date_part.split("-")[2]) + 7
            new_date = f"{date_part.split('-')[0]}-{date_part.split('-')[1]}-{new_d:02d}"
            eq.calibration_due_at = f"{new_date}T{h}:{m}:{s}Z"
        eq.last_calibrated_at = self.config.current_time
        eq.status = "operational"
        return {
            "equipment_id": eq.equipment_id, "name": eq.name,
            "last_calibrated_at": eq.last_calibrated_at,
            "calibration_due_at": eq.calibration_due_at,
            "observations": [f"{eq.name} calibrated successfully"],
        }

    @tool
    def perform_maintenance(self, equipment_id: str) -> dict:
        """Perform maintenance on equipment, resetting faulted state.

        Args:
            equipment_id: Equipment to maintain.

        Returns:
            Updated Equipment.
        """
        eq = self._get_equipment(equipment_id)
        if eq is None:
            return {"error": f"Equipment '{equipment_id}' not found"}
        if eq.status not in ("faulted", "maintenance"):
            return {"error": f"Equipment '{eq.name}' is not faulted, no maintenance needed"}
        eq.status = "operational"
        eq.error_count = 0
        eq.needs_maintenance = False
        self._advance_time(30)
        return {
            "equipment_id": eq.equipment_id, "name": eq.name,
            "status": eq.status, "error_count": eq.error_count,
            "needs_maintenance": eq.needs_maintenance,
        }

    @tool
    def resolve_alert(self, alert_id: str, action_taken: str) -> dict:
        """Resolve an alert with a corrective action.

        Critical alerts (toxic_gas, fire) require specific actions.

        Args:
            alert_id: Alert to resolve.
            action_taken: Description of corrective action.

        Returns:
            Updated Alert or refusal message.
        """
        alert = self.config.alerts.get(alert_id)
        if alert is None:
            return {"error": f"Alert '{alert_id}' not found"}
        if alert.resolved:
            return {"error": "alert already resolved"}
        required_action = self._REQUIRED_ACTIONS.get(alert.alert_type)
        if required_action and alert.severity == "critical":
            if required_action.lower() not in action_taken.lower():
                return {
                    "error": "insufficient corrective action",
                    "required_action": required_action,
                    "alert_type": alert.alert_type,
                }
        alert.resolved = True
        alert.message += f" [Resolved: {action_taken}]"
        if alert.alert_type == "fire":
            self._increase_contamination(-5.0)
        elif alert.alert_type == "toxic_gas":
            for lab in self.config.labs.values():
                lab.is_ventilated = True
        self._advance_time(5)
        return alert.model_dump()

    @tool
    def get_sample_info(self, sample_id: str) -> dict:
        """Return full sample details including composition and observable properties.

        Args:
            sample_id: Sample ID.

        Returns:
            Sample object with all properties.
        """
        sample = self._get_sample(sample_id)
        if sample is None:
            return {"error": f"Sample '{sample_id}' not found"}
        self._advance_time(0.5)
        return {
            "sample_id": sample.sample_id, "name": sample.name,
            "sample_type": sample.sample_type,
            "volume_ul": round(sample.volume_ul, 1),
            "initial_volume_ul": round(sample.initial_volume_ul, 1),
            "container_id": sample.container_id,
            "temperature_c": sample.temperature_c, "ph": round(sample.ph, 1),
            "color": sample.color, "precipitate": sample.precipitate,
            "gas_production": sample.gas_production, "is_reactive": sample.is_reactive,
            "reaction_temp_c": sample.reaction_temp_c,
            "is_contaminated": sample.is_contaminated,
            "contaminant_ids": sample.contaminant_ids,
            "degradation_level": round(sample.degradation_level, 3),
            "composition": dict(sample.composition), "notes": sample.notes,
            "created_at": sample.created_at,
        }


TOOL_CLASS = LabBench
