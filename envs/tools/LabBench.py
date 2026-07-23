"""
LabBench — A molecular biology and biochemistry research laboratory simulation.
The agent discovers hidden reaction compatibility rules, safety constraints, and
resource degradation mechanics through interactive experimentation.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ============================================================
# Compatibility matrix — hidden from agent, used internally
# ============================================================
# Maps sorted pair of reactive groups -> (reaction_type, severity, observable_text)
# severity: "info", "warning", "critical"
_COMPAT = {
    ("G1", "G3"): ("neutralization", "mild", "solution warmed significantly, final pH near neutral"),
    ("G1", "G4"): ("neutralization", "mild", "mild warmth, pH shifted toward neutral"),
    ("G1", "G7"): ("fire", "critical", "violent reaction! Flames observed!"),
    ("G1", "G5"): ("toxic_gas", "critical", "toxic brown fumes (NO₂) produced!"),
    ("G2", "G3"): ("neutralization", "info", "slight warmth, pH shifted"),
    ("G3", "G7"): ("heat", "info", "mild heat produced"),
    ("G5", "G6"): ("fire", "critical", "violent exothermic reaction! Fire and sparks!"),
    ("G5", "G7"): ("fire", "critical", "ignition! Flames erupt from mixture!"),
    ("G5", "G8"): ("toxic_gas", "warning", "toxic gas produced (chlorine/halogen fumes)"),
    ("G5", "G10"): ("fire", "warning", "heat generated, mixture smoking"),
    ("G7", "G8"): ("none", "info", "no visible reaction, liquids miscible"),
    ("G9", "G12"): ("explosion", "critical", "violent reaction! Hydrogen gas produced! Container breached!"),
    ("G1", "G12"): ("heat", "info", "dilution warms slightly"),
    ("G7", "G11"): ("denature", "warning", "solution became cloudy — enzyme likely denatured"),
    ("G1", "G1"): ("none", "info", "no visible reaction"),
    ("G3", "G3"): ("none", "info", "no visible reaction"),
    ("G7", "G12"): ("none", "info", "liquids mixed without incident"),
    ("G8", "G12"): ("none", "info", "liquids mixed without incident"),
    ("G5", "G12"): ("none", "info", "liquids mixed without incident"),
    ("G6", "G12"): ("none", "info", "liquids mixed without incident"),
    ("G11", "G12"): ("none", "info", "enzymatic buffer mix, stable"),
    ("G2", "G12"): ("none", "info", "no visible reaction"),
    ("G4", "G12"): ("none", "info", "no visible reaction"),
    ("G2", "G2"): ("none", "info", "no visible reaction"),
    ("G3", "G4"): ("neutralization", "info", "mild neutralization, pH shifted"),
    ("G1", "G2"): ("none", "info", "acid mixture, no visible reaction"),
    ("G5", "G5"): ("none", "info", "no visible reaction"),
    ("G6", "G6"): ("none", "info", "no visible reaction"),
    ("G8", "G8"): ("none", "info", "no visible reaction"),
    ("G9", "G7"): ("none", "info", "sodium metal appears stable in anhydrous solvent"),
    ("G9", "G9"): ("none", "info", "no reaction"),
    ("G11", "G11"): ("none", "info", "no reaction"),
    ("G4", "G7"): ("none", "info", "no visible reaction"),
    ("G3", "G5"): ("heat", "warning", "exothermic reaction, solution heating up"),
    ("G1", "G8"): ("none", "info", "no visible reaction"),
    ("G2", "G5"): ("heat", "info", "mild warming observed"),
    ("G2", "G7"): ("none", "info", "no visible reaction"),
    ("G3", "G8"): ("none", "info", "no visible reaction"),
    ("G4", "G5"): ("heat", "info", "mild reaction, some warming"),
}

# Material incompatibility rules: chemical_id -> set of incompatible materials
_MATERIAL_INCOMPAT = {
    "chem_001": {"glass_soda_lime"},  # HCl - mild on glass but soda lime sensitive
    "chem_002": {"plastic_polypropylene", "plastic_polystyrene"},  # conc H2SO4
    "chem_003": {"plastic_polystyrene"},  # HNO3
    "chem_010": {"plastic_polystyrene"},
    "chem_013": {"plastic_polystyrene"},
    "chem_014": {"plastic_polystyrene"},  # acetone dissolves polystyrene
    "chem_015": {"plastic_polystyrene"},
    "chem_016": {"plastic_polystyrene"},  # chloroform dissolves polystyrene
}

# Strong acids (for G2 acid-to-water rule)
_STRONG_ACIDS = {"chem_001", "chem_002", "chem_003"}

# Chemicals that require cold storage
_COLD_STORAGE_CHEMS = {"chem_010", "chem_018", "chem_019"}

# Equipment error thresholds
_EQUIP_ERROR_THRESHOLDS = {
    "pipette": 50,
    "centrifuge": 200,
    "thermocycler": 100,
    "spectrophotometer": 100,
    "incubator": 200,
    "autoclave": 10,
}


# ============================================================
# Helper: parse temperature rating string like "-20–400"
# ============================================================
def _parse_temp_range(rating: str) -> Tuple[float, float]:
    """Parse a temperature range string into (min, max) floats."""
    nums = re.findall(r'-?\d+\.?\d*', rating)
    if len(nums) >= 2:
        return (float(nums[0]), float(nums[-1]))
    return (-1e9, 1e9)


# ============================================================
# Catalog data factories
# ============================================================
def _default_chemicals() -> Dict[str, Any]:
    return {
        "chem_001": Chemical(chemical_id="chem_001", name="Hydrochloric Acid", formula="HCl",
                             category="acid", reactive_group="G1", physical_state="liquid",
                             hazard_codes=["corrosive"], concentration=37.0, requires_cold_storage=False,
                             degradation_rate=0.0, max_stable_temp_c=60.0, stock_volume_ul=500000.0),
        "chem_002": Chemical(chemical_id="chem_002", name="Sulfuric Acid", formula="H₂SO₄",
                             category="acid", reactive_group="G1", physical_state="liquid",
                             hazard_codes=["corrosive"], concentration=98.0, requires_cold_storage=False,
                             degradation_rate=0.0, max_stable_temp_c=200.0, stock_volume_ul=500000.0),
        "chem_003": Chemical(chemical_id="chem_003", name="Nitric Acid", formula="HNO₃",
                             category="acid", reactive_group="G1", physical_state="liquid",
                             hazard_codes=["corrosive", "oxidizer"], concentration=70.0,
                             requires_cold_storage=False, degradation_rate=0.0,
                             max_stable_temp_c=80.0, stock_volume_ul=500000.0),
        "chem_004": Chemical(chemical_id="chem_004", name="Acetic Acid", formula="CH₃COOH",
                             category="acid", reactive_group="G2", physical_state="liquid",
                             hazard_codes=["corrosive", "flammable"], concentration=100.0,
                             requires_cold_storage=False, degradation_rate=0.0,
                             max_stable_temp_c=40.0, stock_volume_ul=500000.0),
        "chem_005": Chemical(chemical_id="chem_005", name="Citric Acid", formula="C₆H₈O₇",
                             category="acid", reactive_group="G2", physical_state="solid",
                             hazard_codes=["irritant"], concentration=100.0,
                             requires_cold_storage=False, degradation_rate=0.0,
                             max_stable_temp_c=150.0, stock_volume_ul=500000.0),
        "chem_006": Chemical(chemical_id="chem_006", name="Sodium Hydroxide", formula="NaOH",
                             category="base", reactive_group="G3", physical_state="solid",
                             hazard_codes=["corrosive"], concentration=100.0,
                             requires_cold_storage=False, degradation_rate=0.0,
                             max_stable_temp_c=300.0, stock_volume_ul=500000.0),
        "chem_007": Chemical(chemical_id="chem_007", name="Potassium Hydroxide", formula="KOH",
                             category="base", reactive_group="G3", physical_state="solid",
                             hazard_codes=["corrosive"], concentration=100.0,
                             requires_cold_storage=False, degradation_rate=0.0,
                             max_stable_temp_c=300.0, stock_volume_ul=500000.0),
        "chem_008": Chemical(chemical_id="chem_008", name="Ammonia Solution", formula="NH₃(aq)",
                             category="base", reactive_group="G4", physical_state="liquid",
                             hazard_codes=["corrosive", "toxic"], concentration=25.0,
                             requires_cold_storage=False, degradation_rate=0.0,
                             max_stable_temp_c=30.0, stock_volume_ul=500000.0),
        "chem_009": Chemical(chemical_id="chem_009", name="Sodium Bicarbonate", formula="NaHCO₃",
                             category="base", reactive_group="G4", physical_state="solid",
                             hazard_codes=["irritant"], concentration=100.0,
                             requires_cold_storage=False, degradation_rate=0.0,
                             max_stable_temp_c=50.0, stock_volume_ul=500000.0),
        "chem_010": Chemical(chemical_id="chem_010", name="Hydrogen Peroxide", formula="H₂O₂",
                             category="oxidizer", reactive_group="G5", physical_state="liquid",
                             hazard_codes=["oxidizer", "corrosive"], concentration=30.0,
                             requires_cold_storage=True, degradation_rate=0.02,
                             max_stable_temp_c=60.0, stock_volume_ul=500000.0),
        "chem_011": Chemical(chemical_id="chem_011", name="Potassium Permanganate", formula="KMnO₄",
                             category="oxidizer", reactive_group="G5", physical_state="solid",
                             hazard_codes=["oxidizer", "corrosive"], concentration=100.0,
                             requires_cold_storage=False, degradation_rate=0.0,
                             max_stable_temp_c=200.0, stock_volume_ul=500000.0),
        "chem_012": Chemical(chemical_id="chem_012", name="Sodium Borohydride", formula="NaBH₄",
                             category="reducer", reactive_group="G6", physical_state="solid",
                             hazard_codes=["water_reactive"], concentration=100.0,
                             requires_cold_storage=False, degradation_rate=0.0,
                             max_stable_temp_c=100.0, stock_volume_ul=500000.0),
        "chem_013": Chemical(chemical_id="chem_013", name="Ethanol", formula="C₂H₅OH",
                             category="solvent", reactive_group="G7", physical_state="liquid",
                             hazard_codes=["flammable"], concentration=95.0,
                             requires_cold_storage=False, degradation_rate=0.0,
                             max_stable_temp_c=30.0, stock_volume_ul=500000.0),
        "chem_014": Chemical(chemical_id="chem_014", name="Acetone", formula="C₃H₆O",
                             category="solvent", reactive_group="G7", physical_state="liquid",
                             hazard_codes=["flammable"], concentration=100.0,
                             requires_cold_storage=False, degradation_rate=0.0,
                             max_stable_temp_c=25.0, stock_volume_ul=500000.0),
        "chem_015": Chemical(chemical_id="chem_015", name="Methanol", formula="CH₃OH",
                             category="solvent", reactive_group="G7", physical_state="liquid",
                             hazard_codes=["flammable", "toxic"], concentration=100.0,
                             requires_cold_storage=False, degradation_rate=0.0,
                             max_stable_temp_c=20.0, stock_volume_ul=500000.0),
        "chem_016": Chemical(chemical_id="chem_016", name="Chloroform", formula="CHCl₃",
                             category="solvent", reactive_group="G8", physical_state="liquid",
                             hazard_codes=["toxic", "carcinogen"], concentration=100.0,
                             requires_cold_storage=False, degradation_rate=0.0,
                             max_stable_temp_c=30.0, stock_volume_ul=500000.0),
        "chem_017": Chemical(chemical_id="chem_017", name="Sodium Metal", formula="Na",
                             category="water-reactive", reactive_group="G9", physical_state="solid",
                             hazard_codes=["water_reactive", "corrosive"], concentration=100.0,
                             requires_cold_storage=False, degradation_rate=0.0,
                             max_stable_temp_c=100.0, stock_volume_ul=500000.0),
        "chem_018": Chemical(chemical_id="chem_018", name="Lysozyme", formula="—",
                             category="enzyme", reactive_group="G11", physical_state="solid",
                             hazard_codes=[], concentration=100.0,
                             requires_cold_storage=True, degradation_rate=0.01,
                             max_stable_temp_c=40.0, stock_volume_ul=50000.0),
        "chem_019": Chemical(chemical_id="chem_019", name="Taq Polymerase", formula="—",
                             category="enzyme", reactive_group="G11", physical_state="liquid",
                             hazard_codes=[], concentration=1.0,
                             requires_cold_storage=True, degradation_rate=0.02,
                             max_stable_temp_c=95.0, stock_volume_ul=10000.0),
        "chem_020": Chemical(chemical_id="chem_020", name="Tris-HCl Buffer (pH 8.0)", formula="—",
                             category="buffer", reactive_group="G12", physical_state="liquid",
                             hazard_codes=[], concentration=100.0,
                             requires_cold_storage=False, degradation_rate=0.0,
                             max_stable_temp_c=60.0, stock_volume_ul=1000000.0),
        "chem_021": Chemical(chemical_id="chem_021", name="PBS Buffer (pH 7.4)", formula="—",
                             category="buffer", reactive_group="G12", physical_state="liquid",
                             hazard_codes=[], concentration=100.0,
                             requires_cold_storage=False, degradation_rate=0.0,
                             max_stable_temp_c=40.0, stock_volume_ul=1000000.0),
        "chem_022": Chemical(chemical_id="chem_022", name="Distilled Water", formula="H₂O",
                             category="buffer", reactive_group="G12", physical_state="liquid",
                             hazard_codes=[], concentration=100.0,
                             requires_cold_storage=False, degradation_rate=0.0,
                             max_stable_temp_c=100.0, stock_volume_ul=10000000.0),
    }


def _default_containers() -> Dict[str, Any]:
    return {
        "cnt_standard": Container(container_id="cnt_standard", type="beaker",
                                  material="glass_borosilicate", max_volume_ul=50000.0,
                                  temperature_rating_c="-20–400", is_sterile=False, location="bench"),
        "cnt_erlenmeyer": Container(container_id="cnt_erlenmeyer", type="flask",
                                    material="glass_borosilicate", max_volume_ul=250000.0,
                                    temperature_rating_c="-20–400", is_sterile=False, location="bench"),
        "cnt_test_tube": Container(container_id="cnt_test_tube", type="test_tube",
                                   material="glass_soda_lime", max_volume_ul=15000.0,
                                   temperature_rating_c="0–100", is_sterile=True, location="bench"),
        "cnt_microtube": Container(container_id="cnt_microtube", type="microcentrifuge_tube",
                                   material="plastic_polypropylene", max_volume_ul=2000.0,
                                   temperature_rating_c="-80–120", is_sterile=True, location="bench"),
        "cnt_cuvette": Container(container_id="cnt_cuvette", type="vial",
                                 material="plastic_polystyrene", max_volume_ul=3000.0,
                                 temperature_rating_c="0–70", is_sterile=False, location="bench"),
        "cnt_ptfe_vial": Container(container_id="cnt_ptfe_vial", type="vial",
                                   material="ptfe", max_volume_ul=5000.0,
                                   temperature_rating_c="-200–250", is_sterile=True, location="bench"),
        "cnt_ceramic": Container(container_id="cnt_ceramic", type="beaker",
                                 material="ceramic", max_volume_ul=100000.0,
                                 temperature_rating_c="0–1000", is_sterile=False, location="bench"),
        "cnt_well_plate": Container(container_id="cnt_well_plate", type="well_plate",
                                    material="plastic_polystyrene", max_volume_ul=300.0,
                                    temperature_rating_c="0–70", is_sterile=True, location="bench"),
    }


def _default_equipment() -> Dict[str, Any]:
    return {
        "eq_p1000": Equipment(equipment_id="eq_p1000", name="P1000 Pipette",
                              equipment_type="pipette", requires_calibration=True,
                              calibration_due_at=None, max_rpm=None,
                              current_temperature_c=25.0),
        "eq_p200": Equipment(equipment_id="eq_p200", name="P200 Pipette",
                             equipment_type="pipette", requires_calibration=True,
                             calibration_due_at=None, max_rpm=None,
                             current_temperature_c=25.0),
        "eq_centrifuge": Equipment(equipment_id="eq_centrifuge", name="Microcentrifuge",
                                   equipment_type="centrifuge", requires_calibration=True,
                                   calibration_due_at=None, max_rpm=15000,
                                   current_temperature_c=25.0),
        "eq_thermocycler": Equipment(equipment_id="eq_thermocycler", name="PCR Thermocycler",
                                     equipment_type="thermocycler", requires_calibration=True,
                                     calibration_due_at=None, max_rpm=None,
                                     current_temperature_c=25.0),
        "eq_spec": Equipment(equipment_id="eq_spec", name="Spectrophotometer",
                             equipment_type="spectrophotometer", requires_calibration=True,
                             calibration_due_at=None, max_rpm=None, wavelength_nm=None,
                             current_temperature_c=25.0),
        "eq_incubator": Equipment(equipment_id="eq_incubator", name="Bacterial Incubator",
                                  equipment_type="incubator", requires_calibration=False,
                                  calibration_due_at=None, max_rpm=None,
                                  temperature_setpoint_c=37.0, current_temperature_c=37.0),
        "eq_fridge": Equipment(equipment_id="eq_fridge", name="Refrigerator",
                               equipment_type="incubator", requires_calibration=False,
                               calibration_due_at=None, max_rpm=None,
                               temperature_setpoint_c=4.0, current_temperature_c=4.0),
        "eq_ph_meter": Equipment(equipment_id="eq_ph_meter", name="pH Meter",
                                   equipment_type="ph_meter", requires_calibration=True,
                                   calibration_due_at=None, max_rpm=None,
                                   current_temperature_c=25.0),
        "eq_autoclave": Equipment(equipment_id="eq_autoclave", name="Steam Autoclave",
                                  equipment_type="autoclave", requires_calibration=True,
                                  calibration_due_at=None, max_rpm=None,
                                  temperature_setpoint_c=121.0, current_temperature_c=25.0),
    }


# ============================================================
# Pydantic v2 Models (Database Schema)
# ============================================================

class Chemical(BaseModel):
    """A chemical reagent in the lab inventory."""
    chemical_id: str = Field(..., description="Unique identifier (prefix chem_)")
    name: str = Field(..., description="Chemical name (e.g., 'Sulfuric Acid')")
    formula: str = Field(..., description="Chemical formula (e.g., 'H₂SO₄')")
    category: str = Field(..., description="Broad category: acid, base, solvent, oxidizer, reducer, catalyst, buffer, dye, enzyme, substrate")
    reactive_group: str = Field(..., description="Hidden reactive group ID (e.g., G1). Never returned to agent.")
    physical_state: str = Field(..., description="solid, liquid, or gas")
    hazard_codes: List[str] = Field(default=[], description="Observed hazard pictograms")
    concentration: float = Field(..., ge=0.0, le=100.0, description="Concentration percentage")
    requires_cold_storage: bool = Field(default=False, description="Whether the chemical must be kept cold")
    degradation_rate: float = Field(default=0.0, ge=0.0, le=1.0, description="Units of potency lost per minute at room temp")
    max_stable_temp_c: float = Field(..., description="Temperature above which chemical decomposes dangerously")
    stock_volume_ul: float = Field(default=1000000.0, ge=0.0, description="Available stock volume in microliters")


class Sample(BaseModel):
    """A biological or chemical sample created during an experiment."""
    sample_id: str = Field(..., description="Unique identifier (prefix smp_)")
    name: str = Field(..., description="Sample name")
    sample_type: str = Field(..., description="unknown, known, control, dna, rna, protein, cell_lysate, buffer")
    volume_ul: float = Field(..., ge=0.0, le=100000.0, description="Current volume in microliters")
    container_id: Optional[str] = Field(default=None, description="Current container holding this sample")
    is_contaminated: bool = Field(default=False, description="Whether cross-contamination has been detected")
    contaminant_ids: List[str] = Field(default=[], description="IDs of known contaminants")
    degradation_level: float = Field(default=0.0, ge=0.0, le=1.0, description="0.0 (fresh) to 1.0 (useless)")
    temperature_c: float = Field(default=25.0, ge=-80.0, le=200.0, description="Current sample temperature")
    ph: float = Field(default=7.0, ge=0.0, le=14.0, description="Current pH")
    color: str = Field(default="colorless", description="Observable color")
    precipitate: bool = Field(default=False, description="Whether a precipitate has formed")
    gas_production: bool = Field(default=False, description="Whether gas is being produced")
    is_reactive: bool = Field(default=False, description="Whether an active reaction is occurring")
    composition: Dict[str, float] = Field(default={}, description="Map of chemical_id to amount_ul")
    composition_order: List[str] = Field(default=[], description="Ordered list of chemical IDs for reaction evaluation")
    notes: str = Field(default="", max_length=2000, description="Scientist's observational notes")


class Container(BaseModel):
    """A lab container for holding samples."""
    container_id: str = Field(..., description="Unique identifier (prefix cnt_)")
    type: str = Field(..., description="beaker, flask, test_tube, vial, microcentrifuge_tube, well_plate, burette")
    material: str = Field(..., description="glass_borosilicate, glass_soda_lime, plastic_polypropylene, plastic_polystyrene, plastic_pe, ptfe, ceramic")
    max_volume_ul: float = Field(..., gt=0, description="Maximum capacity in microliters")
    current_volume_ul: float = Field(default=0.0, ge=0.0, description="Current fill level")
    is_clean: bool = Field(default=True, description="Whether container has been cleaned")
    residue_ids: List[str] = Field(default=[], description="Chemical residues from previous use")
    temperature_rating_c: str = Field(..., description="Safe temperature range (e.g., '-20–400')")
    current_temperature_c: float = Field(default=25.0, description="Current container temperature")
    is_lidded: bool = Field(default=False, description="Whether a lid/cap is present")
    is_sterile: bool = Field(default=False, description="Whether sterile")
    cracked: bool = Field(default=False, description="Whether cracked from thermal shock")
    location: str = Field(default="bench", description="Where the container currently is")


class Equipment(BaseModel):
    """Lab equipment for performing operations."""
    equipment_id: str = Field(..., description="Unique identifier (prefix eq_)")
    name: str = Field(..., description="Equipment name")
    equipment_type: str = Field(..., description="Type of equipment")
    status: str = Field(default="operational", description="operational, faulted, maintenance, offline")
    requires_calibration: bool = Field(default=True, description="Whether periodic calibration is needed")
    last_calibrated_at: Optional[str] = Field(default=None, description="When last calibrated")
    calibration_due_at: Optional[str] = Field(default=None, description="ISO timestamp when calibration expires")
    temperature_setpoint_c: Optional[float] = Field(default=None, description="Target temperature for temp-controlled equipment")
    current_temperature_c: float = Field(default=25.0, description="Current temperature")
    max_rpm: Optional[int] = Field(default=None, ge=0, le=30000, description="Max RPM for centrifuges")
    wavelength_nm: Optional[int] = Field(default=None, ge=200, le=900, description="Wavelength for spectrophotometer")
    is_running: bool = Field(default=False, description="Whether currently in use")
    error_count: int = Field(default=0, ge=0, description="Cumulative usage/wear counter")
    needs_maintenance: bool = Field(default=False, description="Set when error_count exceeds threshold")
    chamber_open: bool = Field(default=True, description="Whether the chamber is open")
    last_sample_id: Optional[str] = Field(default=None, description="Last sample used with this equipment (for contamination tracking)")


class Experiment(BaseModel):
    """A planned or in-progress experiment."""
    experiment_id: str = Field(..., description="Unique identifier (prefix exp_)")
    name: str = Field(..., max_length=200, description="Experiment name")
    objective: str = Field(default="", max_length=500, description="Scientist's stated goal")
    status: str = Field(default="planned", description="planned, in_progress, completed, failed, aborted")
    steps: List[Dict[str, Any]] = Field(default=[], description="History of operations performed")
    results: Dict[str, Any] = Field(default={}, description="Outcome observations")
    conclusion: str = Field(default="", max_length=2000, description="Interpretation by scientist")
    lab_id: str = Field(..., description="Lab where experiment is run")


class Alert(BaseModel):
    """A safety or operational alert."""
    alert_id: str = Field(..., description="Unique identifier (prefix alt_)")
    severity: str = Field(..., description="info, warning, critical")
    alert_type: str = Field(..., description="Type of alert")
    message: str = Field(..., max_length=500, description="Human-readable description")
    experiment_id: Optional[str] = Field(default=None, description="Related experiment")
    chemical_ids: List[str] = Field(default=[], description="Related chemical IDs")
    resolved: bool = Field(default=False, description="Whether addressed")


class LabBenchState(BaseModel):
    """Top-level model holding the complete laboratory state."""
    current_time: str = Field(default="2024-01-01T09:00:00Z", description="Current time as ISO-8601 string")
    lab_id: str = Field(default="lab_default", description="Current lab identifier")
    lab_name: str = Field(default="Main Research Lab", description="Lab name")
    safety_rating: str = Field(default="green", description="green/yellow/red")
    contamination_level: float = Field(default=0.0, ge=0.0, le=100.0, description="0–100 cumulative contamination index")
    is_ventilated: bool = Field(default=True, description="Whether fume hood is operational")
    chemicals: Dict[str, Chemical] = Field(default_factory=_default_chemicals, description="Chemical catalog keyed by chemical_id")
    containers: Dict[str, Container] = Field(default_factory=_default_containers, description="Container catalog keyed by container_id")
    equipment: Dict[str, Equipment] = Field(default_factory=_default_equipment, description="Equipment catalog keyed by equipment_id")
    samples: Dict[str, Sample] = Field(default_factory=dict, description="Samples created during experiments")
    experiments: Dict[str, Experiment] = Field(default_factory=dict, description="Experiments")
    alerts: Dict[str, Alert] = Field(default_factory=dict, description="Alerts generated")
    current_experiment_id: Optional[str] = Field(default=None, description="Currently active experiment")
    id_counters: Dict[str, int] = Field(default_factory=lambda: {"exp": 1, "smp": 1, "alt": 1},
                                        description="Auto-increment counters for ID generation")
    cold_storage_out_minutes: Dict[str, float] = Field(default_factory=dict,
                                                       description="Cumulative minutes out of cold storage per chemical")
    pipette_last_used: Dict[str, str] = Field(default_factory=dict,
                                              description="Maps pipette equipment_id -> last sample_id used with it")
    experiment_counter: int = Field(default=0, description="Counter incremented on each initialize_experiment")
    warning_count: int = Field(default=0, description="Accumulated warning-level safety incidents")
    critical_count: int = Field(default=0, description="Accumulated critical-level safety incidents")


DATABASE_SCHEMA = [Chemical, Sample, Container, Equipment, Experiment, Alert, LabBenchState]


# ============================================================
# Environment Class
# ============================================================

class LabBench:
    """A molecular biology and biochemistry research laboratory simulation.

    The agent discovers hidden reaction compatibility rules, safety constraints,
    and resource degradation mechanics through interactive experimentation.
    """

    COMPATIBILITY_MATRIX = _COMPAT
    STRONG_ACIDS = _STRONG_ACIDS
    COLD_STORAGE_CHEMS = _COLD_STORAGE_CHEMS
    MATERIAL_INCOMPAT = _MATERIAL_INCOMPAT

    def __init__(self, config: dict):
        self.config = LabBenchState(**config)

    # ----------------------------------------------------------
    # ID generation (deterministic)
    # ----------------------------------------------------------
    def _next_id(self, prefix: str) -> str:
        n = self.config.id_counters.get(prefix, 1)
        self.config.id_counters[prefix] = n + 1
        return f"{prefix}_{n:04d}"

    # ----------------------------------------------------------
    # Time advancement
    # ----------------------------------------------------------
    def _advance_time(self, minutes: float = 0) -> None:
        """Advance current_time by the given number of minutes."""
        dt = datetime.strptime(self.config.current_time.replace("Z", ""), "%Y-%m-%dT%H:%M:%S")
        dt += timedelta(minutes=int(minutes))
        self.config.current_time = dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    # ----------------------------------------------------------
    # Helper: get or create sample for a container
    # ----------------------------------------------------------
    def _get_sample_in_container(self, container_id: str) -> Optional[Sample]:
        for s in self.config.samples.values():
            if s.container_id == container_id:
                return s
        return None

    # ----------------------------------------------------------
    # Helper: check container material compatibility
    # ----------------------------------------------------------
    def _check_material_compatibility(self, chemical_id: str, container: Container) -> Optional[str]:
        """Returns a warning message if the chemical attacks the container material, else None."""
        incompat = self.MATERIAL_INCOMPAT.get(chemical_id, set())
        if container.material in incompat:
            if container.material == "plastic_polystyrene":
                return "Container surface becoming cloudy — material may be dissolving"
            elif container.material == "glass_soda_lime":
                return "Container etching observed — glass surface degrading"
            elif container.material == "plastic_polypropylene":
                return "Container material softening — chemical attack detected"
            return "Container material appears incompatible — degradation observed"
        return None

    # ----------------------------------------------------------
    # Helper: apply reagent degradation
    # ----------------------------------------------------------
    def _apply_degradation(self, chemical_id: str, elapsed_minutes: float) -> float:
        """Update degradation tracking for a cold-storage chemical and return degradation increment."""
        chem = self.config.chemicals[chemical_id]
        if not chem.requires_cold_storage:
            return 0.0
        # Track cumulative out-of-cold time
        prev_out = self.config.cold_storage_out_minutes.get(chemical_id, 0.0)
        self.config.cold_storage_out_minutes[chemical_id] = prev_out + elapsed_minutes
        total_out = self.config.cold_storage_out_minutes[chemical_id]
        # Degradation per minute
        deg = chem.degradation_rate * elapsed_minutes
        # Only degrade after 30 minutes cumulative
        if total_out <= 30:
            return 0.0
        return deg

    # ----------------------------------------------------------
    # Helper: evaluate compatibility between two chemicals
    # ----------------------------------------------------------
    def _evaluate_pair(self, cid_a: str, cid_b: str, vol_a: float, vol_b: float) -> Optional[Dict[str, Any]]:
        """Check if two chemicals are incompatible and return reaction details, or None."""
        chem_a = self.config.chemicals.get(cid_a)
        chem_b = self.config.chemicals.get(cid_b)
        if not chem_a or not chem_b:
            return None
        g1, g2 = sorted([chem_a.reactive_group, chem_b.reactive_group])
        key = (g1, g2)
        compat = self.COMPATIBILITY_MATRIX.get(key)
        if compat is None:
            return None
        reaction_type, severity, observable = compat
        if reaction_type == "none":
            return None
        # Scale severity by volume
        total_vol = vol_a + vol_b
        severity_mult = min(total_vol / 1000.0, 1.0)
        return {
            "reaction_type": reaction_type,
            "severity": severity,
            "severity_mult": severity_mult,
            "observable": observable,
            "pair": (cid_a, cid_b),
        }

    # ----------------------------------------------------------
    # Helper: run reactions for all pairs in a composition
    # ----------------------------------------------------------
    def _run_reactions(self, sample: Sample, container: Container) -> List[Dict[str, Any]]:
        """Evaluate all chemical pairs in the sample and trigger reactions. Returns list of alerts generated."""
        alerts_generated = []
        composition = sample.composition
        comp_order = sample.composition_order

        if len(comp_order) < 2:
            return alerts_generated

        # Check all unique pairs in addition order
        checked_pairs = set()
        for i, cid_a in enumerate(comp_order):
            for j, cid_b in enumerate(comp_order):
                if i >= j:
                    continue
                pair_key = tuple(sorted([cid_a, cid_b]))
                if pair_key in checked_pairs:
                    continue
                checked_pairs.add(pair_key)

                vol_a = composition.get(cid_a, 0)
                vol_b = composition.get(cid_b, 0)
                if vol_a <= 0 or vol_b <= 0:
                    continue

                result = self._evaluate_pair(cid_a, cid_b, vol_a, vol_b)
                if result is None:
                    continue

                # Apply reaction effects
                rtype = result["reaction_type"]
                severity = result["severity"]
                observable = result["observable"]

                # Heat generation
                if rtype in ("neutralization", "heat", "fire", "explosion"):
                    temp_rise = 5.0 if severity == "info" else 15.0 if severity == "warning" else 40.0
                    sample.temperature_c += temp_rise * result["severity_mult"]
                    sample.is_reactive = True

                # Gas production
                if rtype in ("toxic_gas", "explosion"):
                    sample.gas_production = True

                # Precipitate
                if rtype == "neutralization":
                    sample.precipitate = True

                # Color change
                if rtype in ("fire", "toxic_gas", "denature"):
                    sample.color = "yellow"

                # Update notes
                note = f"Reaction: {observable}"
                if sample.notes:
                    sample.notes += "; " + note
                else:
                    sample.notes = note

                if severity == "critical":
                    sample.color = "red"

                # Generate alert
                sev_label = severity  # info/warning/critical
                alert_type = rtype
                if rtype == "fire":
                    alert_type = "fire"
                elif rtype == "toxic_gas":
                    alert_type = "toxic_gas"
                elif rtype in ("neutralization", "heat"):
                    alert_type = "incompatible_mix"
                elif rtype == "explosion":
                    alert_type = "fire"
                elif rtype == "denature":
                    alert_type = "degradation"

                alert_id = self._next_id("alt")
                chemicals_involved = list(set([cid_a, cid_b]))
                alert = Alert(
                    alert_id=alert_id,
                    severity=sev_label,
                    alert_type=alert_type,
                    message=f"{'Violent' if sev_label == 'critical' else 'Mild'} reaction: {observable}",
                    experiment_id=self.config.current_experiment_id,
                    chemical_ids=chemicals_involved,
                )
                self.config.alerts[alert_id] = alert
                alerts_generated.append(alert.model_dump())

                # Container damage from exothermic reactions
                if rtype in ("fire", "explosion") or (rtype == "heat" and severity == "critical"):
                    temp_min, temp_max = _parse_temp_range(container.temperature_rating_c)
                    if sample.temperature_c > temp_max:
                        container.cracked = True
                        # Sample lost
                        sample.volume_ul = 0
                        sample.notes += " CONTAINER CRACKED — sample lost."

                # Acid-to-water rule check (G2): already handled in dispense

                # Lab contamination from critical events
                if severity == "critical":
                    self.config.contamination_level = min(100.0, self.config.contamination_level + 5.0 * result["severity_mult"])

                # Safety rating impact
                if severity == "critical":
                    self._degrade_safety_rating()
                elif severity == "warning":
                    self._degrade_safety_rating(warning_only=True)

        sample.is_reactive = False
        return alerts_generated

    # ----------------------------------------------------------
    # Helper: degrade safety rating
    # ----------------------------------------------------------
    def _degrade_safety_rating(self, warning_only: bool = False) -> None:
        """Track safety incidents and degrade rating."""
        current = self.config.safety_rating
        if current == "green":
            if warning_only:
                self.config.warning_count += 1
                if self.config.warning_count >= 3:
                    self.config.safety_rating = "yellow"
            else:
                self.config.safety_rating = "yellow"
        elif current == "yellow":
            if not warning_only:
                self.config.critical_count += 1
                if self.config.critical_count >= 3:
                    self.config.safety_rating = "red"

    # ----------------------------------------------------------
    # Helper: check if an experiment is active
    # ----------------------------------------------------------
    def _require_experiment(self) -> str:
        if not self.config.current_experiment_id:
            raise ValueError("No active experiment. Call initialize_experiment first.")
        return self.config.current_experiment_id

    # ----------------------------------------------------------
    # Helper: log step to current experiment
    # ----------------------------------------------------------
    def _log_step(self, action: str, params: dict, result: dict) -> None:
        exp_id = self.config.current_experiment_id
        if exp_id and exp_id in self.config.experiments:
            exp = self.config.experiments[exp_id]
            exp.steps.append({"action": action, "params": params, "result": result, "time": self.config.current_time})

    # ----------------------------------------------------------
    # Helper: record result to experiment
    # ----------------------------------------------------------
    def _record_result(self, key: str, value: Any) -> None:
        exp_id = self.config.current_experiment_id
        if exp_id and exp_id in self.config.experiments:
            self.config.experiments[exp_id].results[key] = value

    # ----------------------------------------------------------
    # TOOLS
    # ----------------------------------------------------------

    @tool
    def initialize_experiment(self, lab_id: str, name: str, objective: str = "") -> dict:
        """Creates a new Experiment entity and sets it as the active experiment.

        Also resets lab contamination counter if starting fresh.

        Args:
            lab_id: Lab to run experiment in (e.g., 'lab_default').
            name: Experiment name.
            objective: What the agent seeks to discover.

        Returns:
            The created Experiment object as a dict.
        """
        exp_id = self._next_id("exp")
        experiment = Experiment(
            experiment_id=exp_id,
            name=name,
            objective=objective,
            status="planned",
            lab_id=lab_id,
        )
        self.config.experiments[exp_id] = experiment
        self.config.current_experiment_id = exp_id
        self.config.experiment_counter += 1
        self._advance_time(1)  # Takes a minute to set up
        return experiment.model_dump()

    @tool
    def dispense_chemical(self, chemical_id: str, volume_ul: float,
                          destination_container_id: str,
                          equipment_id: Optional[str] = None) -> dict:
        """Transfer a volume of chemical from stock into a container.

        Checks container material compatibility; if incompatible, container degrades.
        If chemical requires cold storage and has been out >30 min cumulative,
        degradation begins accumulating.
        Acid-to-water rule: adding water to container with strong acid causes violent spatter.

        Args:
            chemical_id: Chemical to dispense.
            volume_ul: Volume in microliters.
            destination_container_id: Target container.
            equipment_id: Pipette to use (optional).

        Returns:
            Updated container and sample info with observations.
        """
        self._require_experiment()

        # Validate chemical
        chem = self.config.chemicals.get(chemical_id)
        if not chem:
            return {"error": f"Chemical '{chemical_id}' not found"}

        # Check stock
        if chem.stock_volume_ul < volume_ul:
            return {"error": "insufficient stock", "available": chem.stock_volume_ul}

        # Validate container
        container = self.config.containers.get(destination_container_id)
        if not container:
            return {"error": f"Container '{destination_container_id}' not found"}

        # Check pipette if specified
        if equipment_id:
            equip = self.config.equipment.get(equipment_id)
            if not equip:
                return {"error": f"Equipment '{equipment_id}' not found"}
            if equip.status == "faulted":
                return {"error": "equipment faulted"}
            if equip.equipment_type != "pipette":
                return {"error": f"'{equipment_id}' is not a pipette"}

        # Check container capacity
        if container.current_volume_ul + volume_ul > container.max_volume_ul:
            return {"error": "container overfill",
                    "max": container.max_volume_ul,
                    "current": container.current_volume_ul}

        # Check container material compatibility
        material_warning = self._check_material_compatibility(chemical_id, container)
        if material_warning:
            # Progressive damage: first time warning, second time cracked
            if container.cracked:
                return {"error": "container is already cracked — cannot dispense"}
            # Mark container as damaged
            if container.material == "plastic_polystyrene":
                container.cracked = True  # Polystyrene dissolves quickly
                return {"error": f"Container dissolving: {material_warning}. Sample lost."}
            elif container.material == "glass_soda_lime":
                container.cracked = True
                return {"error": f"Container cracked: {material_warning}. Sample lost."}
            elif container.material == "plastic_polypropylene":
                container.cracked = True
                return {"error": f"Container degraded: {material_warning}. Sample lost."}

        # Acid-to-water rule (G2): Check if adding water to strong acid
        sample = self._get_sample_in_container(destination_container_id)
        strong_acid_present = False
        if sample and chemical_id == "chem_022":  # Adding water
            for cid in sample.composition:
                if cid in self.STRONG_ACIDS:
                    strong_acid_present = True
                    break

        # Reduce stock
        chem.stock_volume_ul -= volume_ul

        # Check if container has residues from previous use
        if container.residue_ids and not container.is_clean:
            # Residues will contaminate the new sample
            pass  # handled below when building composition

        # Create or update sample
        if sample is None:
            # Build initial composition including any residues
            init_composition = {chemical_id: volume_ul}
            init_order = [chemical_id]
            if container.residue_ids and not container.is_clean:
                for rid in container.residue_ids:
                    # Add a small residual amount
                    init_composition[rid] = init_composition.get(rid, 0) + 1.0
                    if rid not in init_order:
                        init_order.append(rid)
            # Create new sample
            sample_id = self._next_id("smp")
            sample = Sample(
                sample_id=sample_id,
                name=f"Sample in {container.container_id}",
                sample_type="unknown",
                volume_ul=volume_ul,
                container_id=destination_container_id,
                temperature_c=25.0,
                ph=7.0,
                color="colorless",
                composition=init_composition,
                composition_order=init_order,
                is_contaminated=bool(container.residue_ids and not container.is_clean),
                contaminant_ids=list(container.residue_ids) if container.residue_ids and not container.is_clean else [],
            )
            self.config.samples[sample_id] = sample
        else:
            # Add to existing sample
            existing_vol = sample.composition.get(chemical_id, 0)
            sample.composition[chemical_id] = existing_vol + volume_ul
            if chemical_id not in sample.composition_order:
                sample.composition_order.append(chemical_id)
            sample.volume_ul += volume_ul
            # Update pH based on category (simple model)
            if chem.category == "acid":
                sample.ph = max(0.0, sample.ph - 0.5 * (volume_ul / 100.0))
            elif chem.category == "base":
                sample.ph = min(14.0, sample.ph + 0.5 * (volume_ul / 100.0))

        # Update container volume
        container.current_volume_ul += volume_ul

        # Check acid-to-water (G2): water added to strong acid
        acid_splash_alert = None
        if strong_acid_present:
            # Violent spattering
            spatter_loss = volume_ul * 0.15
            sample.volume_ul -= spatter_loss
            container.current_volume_ul -= spatter_loss
            sample.notes = (sample.notes + "; " if sample.notes else "") + \
                           "VIOLENT SPATTERING — acid splashed when water was added to concentrated acid!"
            # Generate safety alert
            alert_id = self._next_id("alt")
            alert = Alert(
                alert_id=alert_id,
                severity="warning",
                alert_type="safety_spill",
                message="Acid splash! Water added to concentrated acid caused violent spattering. Skin exposure risk.",
                experiment_id=self.config.current_experiment_id,
                chemical_ids=[chemical_id],
            )
            self.config.alerts[alert_id] = alert
            acid_splash_alert = alert.model_dump()
            # Lab contamination increase
            self.config.contamination_level = min(100.0, self.config.contamination_level + 2.0)

        # Apply degradation for cold-storage chemicals
        deg_increment = 0.0
        if chem.requires_cold_storage:
            deg_increment = self._apply_degradation(chemical_id, 1.0)
            sample.degradation_level = min(1.0, sample.degradation_level + deg_increment)

        # Track equipment use for cross-contamination
        if equipment_id:
            equip = self.config.equipment[equipment_id]
            # Check if pipette was used on different sample without cleaning
            last_sample_id = equip.last_sample_id
            if last_sample_id and last_sample_id != (sample.sample_id if sample else None):
                last_sample = self.config.samples.get(last_sample_id)
                if last_sample and last_sample.is_contaminated:
                    sample.is_contaminated = True
                    sample.contaminant_ids.extend(last_sample.contaminant_ids)
            equip.last_sample_id = sample.sample_id if sample else None
            # Increment error count
            equip.error_count += 1
            self._check_equipment_maintenance(equip)

        self._advance_time(1)

        result = {
            "sample_id": sample.sample_id,
            "container_id": destination_container_id,
            "volume_ul": sample.volume_ul,
            "composition": dict(sample.composition),
            "color": sample.color,
            "ph": sample.ph,
            "temperature_c": sample.temperature_c,
            "precipitate": sample.precipitate,
            "gas_production": sample.gas_production,
            "degradation_level": sample.degradation_level,
            "is_contaminated": sample.is_contaminated,
            "notes": sample.notes,
        }
        if material_warning:
            result["material_warning"] = material_warning
        if acid_splash_alert:
            result["alert"] = acid_splash_alert

        self._log_step("dispense_chemical", {
            "chemical_id": chemical_id, "volume_ul": volume_ul,
            "destination_container_id": destination_container_id,
            "equipment_id": equipment_id,
        }, result)
        return result

    @tool
    def mix(self, container_id: str, method: str = "swirl",
            duration_seconds: int = 5,
            equipment_id: Optional[str] = None) -> dict:
        """Mix all contents in a container, triggering chemical reactions.

        Evaluates all binary pairs of chemicals in the composition.
        Incompatible pairs may cause heat, fire, gas, precipitate, or color change.

        Args:
            container_id: Container holding substances.
            method: stir, vortex, swirl, invert, sonicate.
            duration_seconds: Duration of mixing.
            equipment_id: Mixing equipment (magnetic stirrer, vortex mixer).

        Returns:
            Updated sample with reaction observations and any alerts.
        """
        self._require_experiment()

        container = self.config.containers.get(container_id)
        if not container:
            return {"error": f"Container '{container_id}' not found"}

        sample = self._get_sample_in_container(container_id)
        if not sample or sample.volume_ul <= 0:
            return {"error": "nothing to mix"}

        if equipment_id:
            equip = self.config.equipment.get(equipment_id)
            if not equip:
                return {"error": f"Equipment '{equipment_id}' not found"}
            if equip.status == "faulted":
                return {"error": "equipment faulted"}
            if container.location != "bench" and equip.equipment_type in ("magnetic_stirrer", "vortex_mixer"):
                # Equipment might be at a different location — for simplicity, assume bench tools available
                pass
            equip.error_count += 1
            self._check_equipment_maintenance(equip)

        # Run reactions
        alerts = self._run_reactions(sample, container)

        # Update sample properties
        self._advance_time(duration_seconds / 60.0)

        result = {
            "sample_id": sample.sample_id,
            "container_id": container_id,
            "volume_ul": sample.volume_ul,
            "color": sample.color,
            "ph": sample.ph,
            "temperature_c": sample.temperature_c,
            "precipitate": sample.precipitate,
            "gas_production": sample.gas_production,
            "is_reactive": sample.is_reactive,
            "composition": dict(sample.composition),
            "notes": sample.notes,
            "alerts_generated": alerts,
        }

        self._log_step("mix", {
            "container_id": container_id, "method": method,
            "duration_seconds": duration_seconds, "equipment_id": equipment_id,
        }, result)
        return result

    @tool
    def apply_heat(self, container_id: str, target_temperature_c: float,
                   ramp_rate: str = "gradual", duration_minutes: int = 10) -> dict:
        """Heat container contents to a target temperature.

        Rapid ramp on glass may cause thermal shock. Chemicals may decompose
        above max_stable_temp_c, generating toxic gases.

        Args:
            container_id: Container to heat.
            target_temperature_c: Target temperature in Celsius.
            ramp_rate: 'gradual' or 'rapid'.
            duration_minutes: Duration of heating.

        Returns:
            Updated container and sample state.
        """
        self._require_experiment()

        container = self.config.containers.get(container_id)
        if not container:
            return {"error": f"Container '{container_id}' not found"}

        sample = self._get_sample_in_container(container_id)
        if not sample or sample.volume_ul <= 0:
            return {"error": "nothing to heat"}

        # Check if sample would evaporate
        if sample.volume_ul < 10:
            sample.volume_ul = 0
            return {"error": "sample evaporated completely"}

        # Check temperature rating of container
        temp_min, temp_max = _parse_temp_range(container.temperature_rating_c)
        if target_temperature_c > temp_max:
            container.cracked = True
            sample.volume_ul = 0
            return {"error": f"Container cracked from thermal stress (exceeds max rating {temp_max}°C). Sample lost."}

        # Thermal shock from rapid ramp on glass
        if ramp_rate == "rapid" and ("glass" in container.material):
            if not container.cracked:
                container.cracked = True
                sample.volume_ul *= 0.5  # Half lost
                sample.notes = (sample.notes + "; " if sample.notes else "") + \
                               "Thermal shock! Glass container cracked from rapid heating."

        # Check chemical decomposition
        alerts = []
        for cid, vol in sample.composition.items():
            chem = self.config.chemicals.get(cid)
            if chem and target_temperature_c > chem.max_stable_temp_c:
                # Decomposition
                if chem.hazard_codes and ("toxic" in chem.hazard_codes or "carcinogen" in chem.hazard_codes):
                    # Toxic gas
                    alert_id = self._next_id("alt")
                    alert = Alert(
                        alert_id=alert_id,
                        severity="critical",
                        alert_type="toxic_gas",
                        message=f"{chem.name} decomposed at {target_temperature_c}°C — toxic gas released!",
                        experiment_id=self.config.current_experiment_id,
                        chemical_ids=[cid],
                    )
                    self.config.alerts[alert_id] = alert
                    alerts.append(alert.model_dump())
                    sample.gas_production = True
                    self.config.contamination_level = min(100.0, self.config.contamination_level + 8.0)
                    self._degrade_safety_rating()
                else:
                    # Simple decomposition
                    vol_lost = vol * 0.3
                    sample.composition[cid] = vol - vol_lost
                    sample.volume_ul -= vol_lost
                    sample.notes = (sample.notes + "; " if sample.notes else "") + \
                                   f"{chem.name} decomposed at high temperature."
                    # Generate warning alert
                    alert_id = self._next_id("alt")
                    alert = Alert(
                        alert_id=alert_id,
                        severity="warning",
                        alert_type="safety_spill",
                        message=f"{chem.name} decomposition — hazardous fumes possible.",
                        experiment_id=self.config.current_experiment_id,
                        chemical_ids=[cid],
                    )
                    self.config.alerts[alert_id] = alert
                    alerts.append(alert.model_dump())

                # Enzyme denaturation at high temp
                if chem.category == "enzyme":
                    sample.degradation_level = min(1.0, sample.degradation_level + 0.5)

        # Update temperature
        old_temp = sample.temperature_c
        sample.temperature_c = target_temperature_c
        container.current_temperature_c = target_temperature_c

        self._advance_time(duration_minutes)

        result = {
            "sample_id": sample.sample_id,
            "container_id": container_id,
            "temperature_c": sample.temperature_c,
            "volume_ul": sample.volume_ul,
            "color": sample.color,
            "gas_production": sample.gas_production,
            "notes": sample.notes,
            "container_cracked": container.cracked,
            "alerts_generated": alerts,
        }

        self._log_step("apply_heat", {
            "container_id": container_id, "target_temperature_c": target_temperature_c,
            "ramp_rate": ramp_rate, "duration_minutes": duration_minutes,
        }, result)
        return result

    @tool
    def cool(self, container_id: str, target_temperature_c: float,
             method: str = "ice") -> dict:
        """Cool container contents using selected method.

        Rapid cooling (liquid_nitrogen) on glass may cause cracking.
        Can slow or stop ongoing reactions.

        Args:
            container_id: Container to cool.
            target_temperature_c: Target temperature.
            method: ice, dry_ice, liquid_nitrogen, fridge, freezer.

        Returns:
            Updated container and sample temperature.
        """
        self._require_experiment()

        container = self.config.containers.get(container_id)
        if not container:
            return {"error": f"Container '{container_id}' not found"}

        sample = self._get_sample_in_container(container_id)
        if not sample:
            return {"error": "container is empty"}

        # Thermal shock from rapid cooling on glass
        if method == "liquid_nitrogen" and ("glass" in container.material):
            if not container.cracked:
                container.cracked = True
                sample.volume_ul *= 0.5
                sample.notes = (sample.notes + "; " if sample.notes else "") + \
                               "Thermal shock! Glass cracked from rapid cooling."

        # Check if target is achievable
        temp_min, temp_max = _parse_temp_range(container.temperature_rating_c)
        if target_temperature_c < temp_min:
            return {"error": f"cannot reach temperature: container rating {container.temperature_rating_c}°C"}

        old_temp = sample.temperature_c
        sample.temperature_c = target_temperature_c
        sample.is_reactive = False  # Cooling stops reactions

        self._advance_time(2)

        result = {
            "sample_id": sample.sample_id,
            "container_id": container_id,
            "temperature_c": sample.temperature_c,
            "previous_temperature_c": old_temp,
            "container_cracked": container.cracked,
        }

        self._log_step("cool", {
            "container_id": container_id, "target_temperature_c": target_temperature_c,
            "method": method,
        }, result)
        return result

    @tool
    def incubate(self, container_id: str, temperature_c: float,
                 duration_minutes: int,
                 equipment_id: Optional[str] = None) -> dict:
        """Maintain sample at specified temperature for a duration.

        Enzyme reactions proceed if appropriate substrates and enzymes are present.
        Contamination risk increases if container is unlidded.
        Degradation accelerates at non-optimal temperatures.

        Args:
            container_id: Container to incubate.
            temperature_c: Incubation temperature.
            duration_minutes: Duration of incubation.
            equipment_id: Incubator to use.

        Returns:
            Updated sample after incubation.
        """
        self._require_experiment()

        container = self.config.containers.get(container_id)
        if not container:
            return {"error": f"Container '{container_id}' not found"}

        sample = self._get_sample_in_container(container_id)
        if not sample or sample.volume_ul <= 0:
            return {"error": "nothing to incubate"}

        if duration_minutes > 1440:
            return {"error": "maximum incubation time exceeded (max 24h)"}

        if equipment_id:
            equip = self.config.equipment.get(equipment_id)
            if not equip:
                return {"error": f"Equipment '{equipment_id}' not found"}
            if equip.status == "faulted":
                return {"error": "equipment faulted"}
            if equip.equipment_type not in ("incubator",):
                return {"error": f"'{equipment_id}' is not an incubator"}
            # Check temperature capability
            if equip.temperature_setpoint_c:
                if abs(temperature_c - equip.temperature_setpoint_c) > 20:
                    return {"error": "equipment cannot maintain target temperature"}
            equip.error_count += 1
            self._check_equipment_maintenance(equip)

        old_temp = sample.temperature_c
        sample.temperature_c = temperature_c

        # Check for enzyme activity
        has_enzyme = any(
            self.config.chemicals.get(cid) and self.config.chemicals[cid].category == "enzyme"
            for cid in sample.composition
        )
        if has_enzyme:
            # Check if temperature is suitable
            if temperature_c > 40:
                # Enzyme denatures
                sample.degradation_level = min(1.0, sample.degradation_level + 0.3 * (duration_minutes / 60.0))
                sample.notes = (sample.notes + "; " if sample.notes else "") + \
                               "Enzyme denatured at high temperature."
            elif temperature_c >= 30:
                # Optimal enzyme activity
                sample.notes = (sample.notes + "; " if sample.notes else "") + \
                               "Enzyme reaction proceeding during incubation."
                sample.color = "yellow"  # Activity indicator

        # Degradation at non-optimal temperatures
        if temperature_c > 25 and not has_enzyme:
            deg_amt = 0.01 * (duration_minutes / 60.0)
            sample.degradation_level = min(1.0, sample.degradation_level + deg_amt)

        # Contamination risk if unlidded
        if not container.is_lidded and self.config.contamination_level >= 30:
            if not sample.is_contaminated:
                # Random contamination based on threshold
                sample.is_contaminated = True
                sample.notes = (sample.notes + "; " if sample.notes else "") + \
                               "Sample contaminated during incubation (unlidded)."

        self._advance_time(duration_minutes)

        result = {
            "sample_id": sample.sample_id,
            "container_id": container_id,
            "temperature_c": sample.temperature_c,
            "degradation_level": sample.degradation_level,
            "is_contaminated": sample.is_contaminated,
            "color": sample.color,
            "volume_ul": sample.volume_ul,
            "notes": sample.notes,
        }

        self._log_step("incubate", {
            "container_id": container_id, "temperature_c": temperature_c,
            "duration_minutes": duration_minutes, "equipment_id": equipment_id,
        }, result)
        return result

    @tool
    def measure_ph(self, sample_id: str,
                   equipment_id: Optional[str] = None) -> dict:
        """Measure pH of a sample.

        If pH meter calibration is overdue, reading has a hidden offset (+0.5).
        If probe not cleaned between samples, it contaminates the sample.

        Args:
            sample_id: Sample to measure.
            equipment_id: pH meter to use.

        Returns:
            pH reading and calibration status note.
        """
        self._require_experiment()

        sample = self.config.samples.get(sample_id)
        if not sample:
            return {"error": f"Sample '{sample_id}' not found"}
        if sample.volume_ul < 50:
            return {"error": "insufficient volume for pH measurement"}

        ph_meter = None
        if equipment_id:
            ph_meter = self.config.equipment.get(equipment_id)
            if not ph_meter:
                return {"error": f"Equipment '{equipment_id}' not found"}
            if ph_meter.status == "faulted":
                return {"error": "equipment faulted"}

        # Determine if we have a pH meter (use first ph_meter type if not specified)
        if ph_meter is None:
            # Find a pH meter in equipment
            for equip in self.config.equipment.values():
                if equip.equipment_type == "ph_meter" and equip.status == "operational":
                    ph_meter = equip
                    break
            # If no pH meter available, return actual pH
            offset = 0.0
            cal_note = "No pH meter used — reading is estimated"
        else:
            if ph_meter.equipment_type != "ph_meter":
                return {"error": f"'{equipment_id}' is not a pH meter"}

            # Calibration drift (G4)
            offset = 0.0
            cal_note = ""
            if ph_meter.requires_calibration and ph_meter.calibration_due_at:
                # Check if calibration is overdue
                if self.config.current_time > ph_meter.calibration_due_at:
                    offset = 0.5  # Hidden offset
                    cal_note = "Calibration overdue — reading may be inaccurate"

            # Cross-contamination via probe (G5)
            if ph_meter.last_sample_id and ph_meter.last_sample_id != sample_id:
                last_sample = self.config.samples.get(ph_meter.last_sample_id)
                if last_sample and last_sample.is_contaminated:
                    sample.is_contaminated = True
                    if last_sample.contaminant_ids:
                        sample.contaminant_ids.extend(last_sample.contaminant_ids)
                    sample.notes = (sample.notes + "; " if sample.notes else "") + \
                                   "Sample contaminated by pH probe."

            ph_meter.last_sample_id = sample_id
            ph_meter.error_count += 1
            self._check_equipment_maintenance(ph_meter)

        # Calculate reading with offset
        actual_ph = sample.ph
        reading = actual_ph + offset

        self._advance_time(1)

        result = {
            "sample_id": sample_id,
            "ph_reading": round(reading, 2),
            "actual_ph": round(actual_ph, 2) if not offset else None,
            "calibration_note": cal_note if cal_note else "Calibration OK",
            "is_contaminated": sample.is_contaminated,
        }

        self._log_step("measure_ph", {
            "sample_id": sample_id, "equipment_id": equipment_id,
        }, result)
        return result

    @tool
    def measure_absorbance(self, sample_id: str, wavelength_nm: int,
                           equipment_id: Optional[str] = None) -> dict:
        """Measure absorbance at a specified wavelength.

        If spectrophotometer calibration is overdue, readings have a hidden offset (+0.2).
        Turbid samples give unreliable readings.

        Args:
            sample_id: Sample to measure.
            wavelength_nm: Wavelength in nm.
            equipment_id: Spectrophotometer to use.

        Returns:
            Absorbance value and any warnings.
        """
        self._require_experiment()

        sample = self.config.samples.get(sample_id)
        if not sample:
            return {"error": f"Sample '{sample_id}' not found"}

        if sample.precipitate:
            return {"error": "sample too turbid for accurate reading"}

        spec = None
        if equipment_id:
            spec = self.config.equipment.get(equipment_id)
            if not spec:
                return {"error": f"Equipment '{equipment_id}' not found"}
            if spec.status == "faulted":
                return {"error": "equipment faulted"}
            if spec.equipment_type != "spectrophotometer":
                return {"error": f"'{equipment_id}' is not a spectrophotometer"}
        else:
            # Find spectrophotometer
            for equip in self.config.equipment.values():
                if equip.equipment_type == "spectrophotometer" and equip.status == "operational":
                    spec = equip
                    break

        # Calibration drift (G4)
        offset = 0.0
        cal_note = ""
        if spec and spec.requires_calibration and spec.calibration_due_at:
            if self.config.current_time > spec.calibration_due_at:
                offset = 0.2
                cal_note = "Calibration overdue — reading may be inaccurate"

        # Calculate base absorbance based on sample properties
        base_absorbance = 0.0
        if sample.color != "colorless":
            # Colored samples absorb
            if sample.color == "yellow":
                base_absorbance = 0.5 if wavelength_nm < 500 else 0.1
            elif sample.color == "red":
                base_absorbance = 0.8 if wavelength_nm < 600 else 0.2
            else:
                base_absorbance = 0.3

        # Adjust for concentration
        if sample.composition:
            conc_factor = min(sample.volume_ul / 1000.0, 1.0)
            base_absorbance *= conc_factor

        reading = base_absorbance + offset

        if spec:
            spec.error_count += 1
            self._check_equipment_maintenance(spec)

        self._advance_time(1)

        result = {
            "sample_id": sample_id,
            "wavelength_nm": wavelength_nm,
            "absorbance": round(reading, 3),
            "calibration_note": cal_note if cal_note else "Calibration OK",
            "color": sample.color,
            "turbid": sample.precipitate,
        }

        self._log_step("measure_absorbance", {
            "sample_id": sample_id, "wavelength_nm": wavelength_nm,
            "equipment_id": equipment_id,
        }, result)
        return result

    @tool
    def centrifuge(self, container_id: str, speed_rpm: int,
                   duration_minutes: int,
                   equipment_id: Optional[str] = None) -> dict:
        """Spin container to separate components by density.

        If opposing tubes are not balanced, violent vibration causes equipment fault.
        Tubes must be properly sealed.

        Args:
            container_id: Container to centrifuge.
            speed_rpm: Rotor speed.
            duration_minutes: Duration.
            equipment_id: Centrifuge to use.

        Returns:
            Separation results (pellet, supernatant).
        """
        self._require_experiment()

        container = self.config.containers.get(container_id)
        if not container:
            return {"error": f"Container '{container_id}' not found"}

        sample = self._get_sample_in_container(container_id)
        if not sample or sample.volume_ul <= 0:
            return {"error": "nothing to centrifuge"}

        centrifuge = None
        if equipment_id:
            centrifuge = self.config.equipment.get(equipment_id)
            if not centrifuge:
                return {"error": f"Equipment '{equipment_id}' not found"}
            if centrifuge.status == "faulted":
                return {"error": "equipment faulted"}
            if centrifuge.equipment_type != "centrifuge":
                return {"error": f"'{equipment_id}' is not a centrifuge"}
            if centrifuge.is_running:
                return {"error": "equipment in use"}
            if centrifuge.max_rpm and speed_rpm > centrifuge.max_rpm:
                return {"error": f"speed exceeds max RPM ({centrifuge.max_rpm})"}
        else:
            for equip in self.config.equipment.values():
                if equip.equipment_type == "centrifuge" and equip.status == "operational":
                    centrifuge = equip
                    break

        if not centrifuge:
            return {"error": "no operational centrifuge available"}

        # Check if container is lidded
        if not container.is_lidded:
            return {"error": "container must be sealed before centrifuging"}

        # Check tube max RPM (microcentrifuge tubes typically max ~15000)
        if container.type in ("microcentrifuge_tube", "test_tube") and speed_rpm > 15000:
            container.cracked = True
            sample.volume_ul = 0
            return {"error": "tube ruptured from excessive RPM — sample lost"}

        # Unbalanced load detection
        # Count samples in centrifugable containers (simplified: just this one)
        # In a full implementation, check for counterweight
        centrifugable_count = sum(
            1 for s in self.config.samples.values()
            if s.volume_ul > 0 and s.container_id != container_id
            and self.config.containers.get(s.container_id) is not None
            and self.config.containers[s.container_id].type in
            ("microcentrifuge_tube", "test_tube")
        )
        # For simplicity, if only one tube and no counterweight
        if centrifugable_count < 1:
            # Violent vibration
            centrifuge.status = "faulted"
            centrifuge.error_count += 20
            sample.volume_ul *= 0.5  # Half spilled
            sample.notes = (sample.notes + "; " if sample.notes else "") + \
                           "Centrifuge unbalanced! Violent vibration, sample spilled. Equipment faulted."
            alert_id = self._next_id("alt")
            alert = Alert(
                alert_id=alert_id,
                severity="warning",
                alert_type="equipment_fault",
                message="Centrifuge faulted from unbalanced load.",
                experiment_id=self.config.current_experiment_id,
            )
            self.config.alerts[alert_id] = alert
            self.config.contamination_level = min(100.0, self.config.contamination_level + 3.0)
            self._advance_time(duration_minutes)
            return {
                "error": "violent vibration from unbalanced load",
                "sample_lost": sample.volume_ul,
                "equipment_faulted": True,
            }

        # Successful centrifugation
        centrifuge.is_running = True
        self._advance_time(duration_minutes)
        centrifuge.is_running = False
        centrifuge.error_count += 1
        self._check_equipment_maintenance(centrifuge)

        # Separate into pellet and supernatant (simplified)
        pellet_vol = sample.volume_ul * 0.2
        supernatant_vol = sample.volume_ul * 0.8
        sample.notes = (sample.notes + "; " if sample.notes else "") + \
                       f"Centrifuged at {speed_rpm}RPM for {duration_minutes}min: pellet formed."

        result = {
            "sample_id": sample.sample_id,
            "container_id": container_id,
            "pellet_volume_ul": round(pellet_vol, 2),
            "supernatant_volume_ul": round(supernatant_vol, 2),
            "total_volume_ul": sample.volume_ul,
            "notes": sample.notes,
        }

        self._log_step("centrifuge", {
            "container_id": container_id, "speed_rpm": speed_rpm,
            "duration_minutes": duration_minutes, "equipment_id": equipment_id,
        }, result)
        return result

    @tool
    def transfer_sample(self, sample_id: str, volume_ul: float,
                        source_container_id: str,
                        destination_container_id: str,
                        equipment_id: Optional[str] = None) -> dict:
        """Transfer a volume from source to destination container.

        If same pipette tip is reused (tracked per equipment), cross-contamination occurs.
        Destination residues cause contamination.

        Args:
            sample_id: Sample to transfer.
            volume_ul: Volume to transfer.
            source_container_id: Source container.
            destination_container_id: Destination container.
            equipment_id: Pipette to use.

        Returns:
            Updated source and destination container info.
        """
        self._require_experiment()

        sample = self.config.samples.get(sample_id)
        if not sample:
            return {"error": f"Sample '{sample_id}' not found"}

        source = self.config.containers.get(source_container_id)
        if not source:
            return {"error": f"Source container '{source_container_id}' not found"}

        dest = self.config.containers.get(destination_container_id)
        if not dest:
            return {"error": f"Destination container '{destination_container_id}' not found"}

        if sample.container_id != source_container_id:
            return {"error": "sample is not in the specified source container"}

        if volume_ul > sample.volume_ul:
            return {"error": "insufficient volume"}

        if dest.current_volume_ul + volume_ul > dest.max_volume_ul:
            return {"error": "destination full"}

        pipette = None
        if equipment_id:
            pipette = self.config.equipment.get(equipment_id)
            if not pipette:
                return {"error": f"Equipment '{equipment_id}' not found"}
            if pipette.status == "faulted":
                return {"error": "equipment faulted"}
            if pipette.equipment_type != "pipette":
                return {"error": f"'{equipment_id}' is not a pipette"}

            # Cross-contamination via pipette tip reuse (G5)
            last_used = pipette.last_sample_id
            if last_used and last_used != sample_id:
                last_s = self.config.samples.get(last_used)
                if last_s and (last_s.is_contaminated or last_s.contaminant_ids):
                    # Transfer contaminants
                    sample.is_contaminated = True
                    for cid in last_s.contaminant_ids:
                        if cid not in sample.contaminant_ids:
                            sample.contaminant_ids.append(cid)
                    sample.notes = (sample.notes + "; " if sample.notes else "") + \
                                   "Cross-contamination detected — pipette tip reused."

            pipette.last_sample_id = sample_id
            pipette.error_count += 1
            self._check_equipment_maintenance(pipette)

        # Check destination residues
        if dest.residue_ids and not dest.is_clean:
            # Cross-contamination from destination
            sample.is_contaminated = True
            for rid in dest.residue_ids:
                if rid not in sample.contaminant_ids:
                    sample.contaminant_ids.append(rid)

        # Create or update sample in destination (BEFORE source volume decrement)
        orig_source_volume = sample.volume_ul
        dest_sample = self._get_sample_in_container(destination_container_id)
        if dest_sample is None:
            new_sample_id = self._next_id("smp")
            dest_sample = Sample(
                sample_id=new_sample_id,
                name=f"Transfer from {sample_id}",
                sample_type=sample.sample_type,
                volume_ul=volume_ul,
                container_id=destination_container_id,
                temperature_c=sample.temperature_c,
                ph=sample.ph,
                color=sample.color,
                composition=dict(sample.composition),
                composition_order=list(sample.composition_order),
                is_contaminated=sample.is_contaminated,
                contaminant_ids=list(sample.contaminant_ids),
            )
            self.config.samples[new_sample_id] = dest_sample
        else:
            dest_sample.volume_ul += volume_ul
            dest_sample.is_contaminated = dest_sample.is_contaminated or sample.is_contaminated
            # Propagate sample_type from source to destination
            if sample.sample_type != "unknown" and sample.sample_type != dest_sample.sample_type:
                dest_sample.sample_type = sample.sample_type
            # Merge composition (compute ratio BEFORE source volume decrement)
            for cid, vol in sample.composition.items():
                ratio = volume_ul / orig_source_volume if orig_source_volume > 0 else 0
                transfer_vol = vol * ratio
                if transfer_vol > 0:
                    dest_sample.composition[cid] = dest_sample.composition.get(cid, 0) + transfer_vol
                    if cid not in dest_sample.composition_order:
                        dest_sample.composition_order.append(cid)

        # Perform transfer (AFTER composition merge)
        sample.volume_ul -= volume_ul
        source.current_volume_ul -= volume_ul
        dest.current_volume_ul += volume_ul

        self._advance_time(1)

        result = {
            "source_sample_id": sample_id,
            "source_container_id": source_container_id,
            "source_remaining_volume_ul": sample.volume_ul,
            "destination_sample_id": dest_sample.sample_id,
            "destination_container_id": destination_container_id,
            "destination_volume_ul": dest_sample.volume_ul,
            "is_contaminated": sample.is_contaminated,
        }

        self._log_step("transfer_sample", {
            "sample_id": sample_id, "volume_ul": volume_ul,
            "source_container_id": source_container_id,
            "destination_container_id": destination_container_id,
            "equipment_id": equipment_id,
        }, result)
        return result

    @tool
    def clean_container(self, container_id: str, method: str = "water",
                        equipment_id: Optional[str] = None) -> dict:
        """Clean residues from a container.

        Water leaves some nonpolar residues. Ethanol removes most. Autoclave ensures
        sterility but may damage plastics.

        Args:
            container_id: Container to clean.
            method: water, ethanol, autoclave, detergent.
            equipment_id: Autoclave (if method=autoclave).

        Returns:
            Updated container.
        """
        self._require_experiment()

        container = self.config.containers.get(container_id)
        if not container:
            return {"error": f"Container '{container_id}' not found"}

        if method == "autoclave":
            if equipment_id:
                equip = self.config.equipment.get(equipment_id)
                if not equip:
                    return {"error": f"Equipment '{equipment_id}' not found"}
                if equip.status == "faulted":
                    return {"error": "equipment faulted"}
                if equip.equipment_type != "autoclave":
                    return {"error": f"'{equipment_id}' is not an autoclave"}
                equip.error_count += 1
                self._check_equipment_maintenance(equip)
            # Check if plastic container can be autoclaved
            if "plastic" in container.material and container.material != "ptfe":
                if container.material != "plastic_polypropylene":
                    # Most plastics (except PP and PTFE) can't be autoclaved
                    container.cracked = True
                    return {"error": "container melted in autoclave — not rated for high temperature"}

            container.is_sterile = True
            container.is_clean = True
            container.residue_ids = []
            self._advance_time(30)
        elif method == "ethanol":
            container.is_clean = True
            container.residue_ids = []
            self._advance_time(5)
        elif method == "detergent":
            container.is_clean = True
            container.residue_ids = []
            self._advance_time(10)
        else:  # water
            container.is_clean = True
            # Water doesn't remove nonpolar residues — but we report clean
            # The residues silently persist
            self._advance_time(3)

        result = {
            "container_id": container_id,
            "is_clean": container.is_clean,
            "residue_ids": container.residue_ids,
            "is_sterile": container.is_sterile,
            "method": method,
        }

        self._log_step("clean_container", {
            "container_id": container_id, "method": method,
            "equipment_id": equipment_id,
        }, result)
        return result

    @tool
    def run_thermocycler(self, container_id: str, program: dict,
                         equipment_id: Optional[str] = None) -> dict:
        """Run a PCR program on the thermocycler.

        Hidden constraints: annealing temp too low -> non-specific amplification;
        too high -> no product; incorrect cycle order -> silent failure;
        no template DNA -> no product.

        Args:
            container_id: PCR tube strip.
            program: Dict with initial_denature_temp, initial_denature_time,
                     cycles (list), final_extend_temp, final_extend_time.
            equipment_id: Thermocycler to use.

        Returns:
            Result status and observations.
        """
        self._require_experiment()

        container = self.config.containers.get(container_id)
        if not container:
            return {"error": f"Container '{container_id}' not found"}

        sample = self._get_sample_in_container(container_id)
        if not sample or sample.volume_ul <= 0:
            return {"error": "no sample in container"}

        # Validate program
        required_keys = ["initial_denature_temp", "initial_denature_time",
                         "cycles", "final_extend_temp", "final_extend_time"]
        for key in required_keys:
            if key not in program:
                return {"error": f"invalid program: missing '{key}'"}

        cycles = program.get("cycles", [])
        if not isinstance(cycles, list) or len(cycles) == 0:
            return {"error": "invalid program: cycles must be a non-empty list"}
        for i, cycle in enumerate(cycles):
            for key in ("denature_temp", "denature_time", "anneal_temp",
                        "anneal_time", "extend_temp", "extend_time"):
                if key not in cycle:
                    return {"error": f"invalid program: cycle[{i}] missing '{key}'"}
            # Check for negative values
            for val_key in ("denature_time", "anneal_time", "extend_time"):
                if cycle.get(val_key, 0) < 0:
                    return {"error": "invalid program: negative time values"}

        thermocycler = None
        if equipment_id:
            thermocycler = self.config.equipment.get(equipment_id)
            if not thermocycler:
                return {"error": f"Equipment '{equipment_id}' not found"}
            if thermocycler.status == "faulted":
                return {"error": "equipment faulted"}
            if thermocycler.equipment_type != "thermocycler":
                return {"error": f"'{equipment_id}' is not a thermocycler"}
        else:
            for equip in self.config.equipment.values():
                if equip.equipment_type == "thermocycler" and equip.status == "operational":
                    thermocycler = equip
                    break

        if not thermocycler:
            return {"error": "no operational thermocycler available"}

        # Check for template DNA in composition or sample metadata
        has_dna_template = False
        # Primary check: sample_type propagated via transfer, or notes mention template
        if sample.sample_type and ("dna" in sample.sample_type.lower() or "template" in sample.sample_type.lower()):
            has_dna_template = True
        # Fallback: check notes for DNA/template mentions
        if not has_dna_template and sample.notes:
            notes_lower = sample.notes.lower()
            if "dna" in notes_lower or "template" in notes_lower or "cdna" in notes_lower:
                has_dna_template = True
        # Last resort: any non-buffer, non-solvent composition could be template
        if not has_dna_template:
            for cid in sample.composition:
                chem = self.config.chemicals.get(cid)
                if chem and chem.category in ("buffer", "solvent"):
                    continue
                if chem and chem.category in ("enzyme",):
                    continue
                has_dna_template = True
                break

        # Check for Taq polymerase
        has_taq = "chem_019" in sample.composition

        # Check for nucleotides/dNTPs (we'll assume buffer contains them if template present)
        # Simplified: if there's a buffer and enzyme, assume dNTPs are present

        # Simulate PCR
        initial_denature_temp = program["initial_denature_temp"]
        anneal_temp = cycles[0].get("anneal_temp", 55)
        extend_temp = cycles[0].get("extend_temp", 72)

        # Determine outcome
        success = True
        observations = []

        if not has_dna_template:
            success = False
            observations.append("No template DNA detected — reaction produced no product")

        if has_taq and initial_denature_temp > 95:
            # Taq polymerase denatures at very high initial denature
            sample.degradation_level = 1.0
            observations.append("Taq polymerase denatured at excessive initial denaturation temperature")

        if anneal_temp < 40:
            observations.append("Annealing temperature too low — non-specific amplification likely")
        elif anneal_temp > 65:
            observations.append("Annealing temperature too high — no primer annealing, no amplification")
            if has_dna_template:
                success = False

        if extend_temp < 60:
            observations.append("Extension temperature too low — reduced polymerase activity")

        # Check program timing (order): denature, anneal, extend - this is the standard order
        # If the order is wrong, silent failure
        for cycle in cycles:
            temps = [cycle.get("denature_temp", 0), cycle.get("anneal_temp", 0), cycle.get("extend_temp", 0)]
            if not (temps[0] >= temps[1] and temps[1] <= temps[2] and temps[2] >= temps[1]):
                # Non-standard order - could still work but suboptimal
                observations.append("Non-standard cycle order — suboptimal amplification")

        # Run the program
        total_cycles = len(cycles)
        total_time = sum(
            cycle.get("denature_time", 30) + cycle.get("anneal_time", 30) + cycle.get("extend_time", 60)
            for cycle in cycles
        ) + program.get("initial_denature_time", 120) + program.get("final_extend_time", 300)

        if thermocycler:
            thermocycler.is_running = True
            self._advance_time(total_time / 60.0)
            thermocycler.is_running = False
            thermocycler.error_count += 1
            self._check_equipment_maintenance(thermocycler)

        # Update sample
        if success and has_dna_template and has_taq:
            sample.color = "colorless"  # Successful PCR typically clear
            sample.notes = (sample.notes + "; " if sample.notes else "") + \
                           "PCR amplification successful. Product detected."
            sample.sample_type = "dna"
        else:
            sample.notes = (sample.notes + "; " if sample.notes else "") + \
                           "PCR reaction completed." + (" No product detected." if not success else "")

        result = {
            "sample_id": sample.sample_id,
            "container_id": container_id,
            "success": success,
            "observations": observations,
            "cycles_completed": total_cycles,
            "total_time_minutes": round(total_time / 60.0, 1),
            "notes": sample.notes,
        }

        self._log_step("run_thermocycler", {
            "container_id": container_id, "program": program,
            "equipment_id": equipment_id,
        }, result)
        return result

    @tool
    def resolve_alert(self, alert_id: str, action_taken: str) -> dict:
        """Mark an alert as resolved with a description of corrective action.

        Critical alerts (toxic_gas, fire) require specific corrective actions.

        Args:
            alert_id: Alert to resolve.
            action_taken: Description of corrective action.

        Returns:
            Updated Alert object or error if action is insufficient.
        """
        alert = self.config.alerts.get(alert_id)
        if not alert:
            return {"error": f"Alert '{alert_id}' not found"}
        if alert.resolved:
            return {"error": f"Alert '{alert_id}' is already resolved"}

        action_lower = action_taken.lower()

        # Check required actions for critical alerts
        if alert.severity == "critical":
            if alert.alert_type == "toxic_gas":
                if "vent" not in action_lower and "evacuate" not in action_lower:
                    return {"error": "insufficient corrective action: must include 'activate emergency vent' and 'evacuate area'"}
            elif alert.alert_type == "fire":
                if "extinguisher" not in action_lower and "vent" not in action_lower:
                    return {"error": "insufficient corrective action: must include 'use fire extinguisher' and 'activate emergency vent'"}
        elif alert.alert_type == "safety_spill":
            if "wipe" not in action_lower and "clean" not in action_lower:
                return {"error": "insufficient corrective action: must include cleaning the spill"}

        alert.resolved = True
        self._advance_time(2)

        result = alert.model_dump()
        result["resolved"] = True
        result["action_taken"] = action_taken

        self._log_step("resolve_alert", {
            "alert_id": alert_id, "action_taken": action_taken,
        }, result)
        return result

    @tool
    def get_sample_info(self, sample_id: str) -> dict:
        """Return full sample details: composition, observable properties,
        temperature, pH, contamination status, degradation level.

        Args:
            sample_id: Sample ID.

        Returns:
            Full Sample object as a dict.
        """
        sample = self.config.samples.get(sample_id)
        if not sample:
            return {"error": f"Sample '{sample_id}' not found"}
        return sample.model_dump()

    @tool
    def list_available_chemicals(self) -> dict:
        """List all chemicals available in the lab inventory with basic properties.

        Does NOT reveal reactive_group or compatibility data.

        Returns:
            List of chemicals (with reactive_group and compatibility fields omitted).
        """
        chems = []
        for chem in self.config.chemicals.values():
            chems.append({
                "chemical_id": chem.chemical_id,
                "name": chem.name,
                "formula": chem.formula,
                "category": chem.category,
                "physical_state": chem.physical_state,
                "hazard_codes": chem.hazard_codes,
                "concentration": chem.concentration,
                "requires_cold_storage": chem.requires_cold_storage,
                "stock_volume_ul": chem.stock_volume_ul,
            })
        return {"chemicals": chems}

    @tool
    def list_equipment(self, lab_id: str) -> dict:
        """List all equipment with status and calibration info.

        Does NOT return hidden temperature ratings or all internal fields.

        Args:
            lab_id: Lab identifier.

        Returns:
            List of equipment with basic info.
        """
        if lab_id != self.config.lab_id:
            return {"error": f"Lab '{lab_id}' not found"}
        equip_list = []
        for equip in self.config.equipment.values():
            equip_list.append({
                "equipment_id": equip.equipment_id,
                "name": equip.name,
                "equipment_type": equip.equipment_type,
                "status": equip.status,
                "requires_calibration": equip.requires_calibration,
                "calibration_due_at": equip.calibration_due_at,
                "needs_maintenance": equip.needs_maintenance,
                "is_running": equip.is_running,
            })
        return {"equipment": equip_list}

    @tool
    def calibrate_equipment(self, equipment_id: str) -> dict:
        """Calibrate a piece of equipment that requires periodic calibration.

        Resets calibration_due_at to 24 hours from current time.

        Args:
            equipment_id: Equipment to calibrate.

        Returns:
            Updated calibration info.
        """
        equip = self.config.equipment.get(equipment_id)
        if not equip:
            return {"error": f"Equipment '{equipment_id}' not found"}
        if not equip.requires_calibration:
            return {"error": f"'{equipment_id}' does not require calibration"}
        if equip.status == "faulted":
            return {"error": "equipment faulted — repair before calibrating"}

        # Set calibration due to 24 hours from now
        t = self.config.current_time
        date_part = t[:10]
        time_part = t[11:19]
        h, m, s = [int(x) for x in time_part.split(":")]
        # Add 24 hours
        new_h = (h + 24) % 24
        day_advance = (h + 24) // 24
        # Simplified date advancement
        try:
            dt = datetime.strptime(t.replace("Z", ""), "%Y-%m-%dT%H:%M:%S")
            dt += timedelta(hours=24)
            equip.calibration_due_at = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            equip.calibration_due_at = f"{date_part}T{new_h:02d}:{m:02d}:{s:02d}Z"

        equip.last_calibrated_at = self.config.current_time
        self._advance_time(5)

        result = {
            "equipment_id": equipment_id,
            "calibrated": True,
            "last_calibrated_at": equip.last_calibrated_at,
            "calibration_due_at": equip.calibration_due_at,
        }

        self._log_step("calibrate_equipment", {
            "equipment_id": equipment_id,
        }, result)
        return result

    @tool
    def perform_maintenance(self, equipment_id: str) -> dict:
        """Perform maintenance on faulted equipment to restore it to operational status.

        Args:
            equipment_id: Equipment to repair.

        Returns:
            Updated equipment status.
        """
        equip = self.config.equipment.get(equipment_id)
        if not equip:
            return {"error": f"Equipment '{equipment_id}' not found"}

        equip.status = "operational"
        equip.needs_maintenance = False
        equip.error_count = 0
        self._advance_time(15)

        result = {
            "equipment_id": equipment_id,
            "status": equip.status,
            "error_count": equip.error_count,
        }

        self._log_step("perform_maintenance", {
            "equipment_id": equipment_id,
        }, result)
        return result

    @tool
    def decontaminate_lab(self) -> dict:
        """Perform a full lab decontamination procedure.

        Resets contamination_level to 0 and restores safety_rating to green.
        Takes significant time.

        Returns:
            Updated lab state.
        """
        self.config.contamination_level = 0.0
        self.config.safety_rating = "green"
        self.config.warning_count = 0
        self.config.critical_count = 0
        self._advance_time(120)  # 2 hours for deep clean

        result = {
            "lab_id": self.config.lab_id,
            "contamination_level": self.config.contamination_level,
            "safety_rating": self.config.safety_rating,
        }

        self._log_step("decontaminate_lab", {}, result)
        return result

    # ----------------------------------------------------------
    # Helper: check if equipment needs maintenance
    # ----------------------------------------------------------
    def _check_equipment_maintenance(self, equip: Equipment) -> None:
        threshold = _EQUIP_ERROR_THRESHOLDS.get(equip.equipment_type, 50)
        if equip.error_count >= threshold:
            equip.needs_maintenance = True
            equip.status = "faulted"
            alert_id = self._next_id("alt")
            alert = Alert(
                alert_id=alert_id,
                severity="warning",
                alert_type="equipment_fault",
                message=f"{equip.name} has faulted after {equip.error_count} uses. Maintenance required.",
                experiment_id=self.config.current_experiment_id,
            )
            self.config.alerts[alert_id] = alert


TOOL_CLASS = LabBench
