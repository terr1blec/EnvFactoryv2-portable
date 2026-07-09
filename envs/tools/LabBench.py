"""
LabBench: A molecular biology and biochemistry research laboratory environment.
Implements hidden compatibility rules, reaction ordering sensitivities, container
material interactions, equipment calibration drift, cross-contamination mechanisms,
and cumulative safety/equipment constraints.
"""
from __future__ import annotations
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from src.utils.decorator import tool

REACTIVE_GROUP_INCOMPATIBILITY: Dict[tuple, dict] = {
    ("G1", "G2"): {"reaction_type": "neutralization", "heat_delta": 25, "gas": False, "precipitate": False, "color_change": None, "severity": "warning", "alert_type": "incompatible_mix", "message": "Acid-base neutralization detected - exothermic reaction."},
    ("G1", "G6"): {"reaction_type": "violent_exothermic", "heat_delta": 50, "gas": True, "gas_type": "hydrogen", "precipitate": False, "color_change": None, "severity": "critical", "alert_type": "toxic_gas", "message": "Acid reacts violently with water-reactive substance - hydrogen gas released!"},
    ("G3", "G4"): {"reaction_type": "fire", "heat_delta": 80, "gas": True, "gas_type": "toxic_smoke", "precipitate": False, "color_change": "orange_red", "severity": "critical", "alert_type": "fire", "message": "Oxidizer mixed with organic solvent - FIRE!"},
    ("G3", "G5"): {"reaction_type": "explosion", "heat_delta": 100, "gas": True, "gas_type": "debris", "precipitate": False, "color_change": "bright_flash", "severity": "critical", "alert_type": "fire", "message": "Oxidizer mixed with reducer - EXPLOSION!"},
    ("G1", "G3"): {"reaction_type": "toxic_gas", "heat_delta": 30, "gas": True, "gas_type": "nitrogen_dioxide", "precipitate": False, "color_change": "brown", "severity": "critical", "alert_type": "toxic_gas", "message": "Acid mixed with oxidizer - toxic NOx gases released!"},
    ("G2", "G5"): {"reaction_type": "exothermic", "heat_delta": 20, "gas": False, "precipitate": False, "color_change": None, "severity": "warning", "alert_type": "incompatible_mix", "message": "Base mixed with reducer - moderate exothermic reaction."},
    # G4+G5 is the sorted form; note: G6+G4 must be ("G4","G6") to match sorted lookup in _evaluate_reactions
    ("G4", "G5"): {"reaction_type": "exothermic", "heat_delta": 15, "gas": False, "precipitate": False, "color_change": None, "severity": "warning", "alert_type": "incompatible_mix", "message": "Solvent mixed with reducer - mild exothermic reaction."},
    ("G4", "G6"): {"reaction_type": "fire", "heat_delta": 70, "gas": True, "gas_type": "flame", "precipitate": False, "color_change": "orange", "severity": "critical", "alert_type": "fire", "message": "Water-reactive substance contacted by organic solvent - FIRE!"},
    # G1+G6 already covers the G6+G1 pair since sorted gives ("G1","G6")
}

STRONG_ACID_IDS: set = {"chem_001", "chem_002", "chem_003", "chem_013"}
WATER_CHEMICAL_ID = "chem_011"

CHEMICAL_CONTAINER_INCOMPATIBILITY: Dict[str, Dict[str, str]] = {
    "chem_013": {"glass_borosilicate": "etching", "glass_soda_lime": "etching"},
    "chem_002": {"plastic_polystyrene": "dissolving"},
    "chem_004": {"glass_soda_lime": "slow_etching"},
    "chem_005": {"glass_soda_lime": "slow_etching"},
    "chem_024": {"plastic_polystyrene": "dissolving", "plastic_pe": "swelling"},
}

EQUIPMENT_FAULT_THRESHOLD: Dict[str, int] = {
    "centrifuge": 5, "pipette": 10, "thermocycler": 5, "spectrophotometer": 5,
    "ph_meter": 5, "incubator": 10, "hotplate": 5, "autoclave": 5,
    "fume_hood": 5, "balance": 5, "vortex_mixer": 10, "magnetic_stirrer": 10,
}

CRITICAL_ALERT_REQUIRED_ACTIONS = {
    "toxic_gas": ["activate emergency vent", "evacuate area"],
    "fire": ["activate emergency vent", "evacuate area", "use fire extinguisher"],
}

SAFETY_YELLOW_CRITICAL = 1
SAFETY_YELLOW_WARNING = 3
SAFETY_RED_CRITICAL = 3
SAFETY_RED_WARNING = 7
ETCHING_MIX_THRESHOLD = 3
CONTAMINANT_TRANSFER_VOLUME_UL = 5.0

DEFAULT_CHEMICALS: Dict[str, dict] = {
    "chem_001": {"chemical_id": "chem_001", "name": "Hydrochloric Acid", "formula": "HCl", "category": "acid", "reactive_group": "G1", "physical_state": "liquid", "hazard_codes": ["corrosive", "irritant"], "concentration": 37.0, "requires_cold_storage": False, "max_stable_temp_c": 100.0, "container_type": "glass_borosilicate"},
    "chem_002": {"chemical_id": "chem_002", "name": "Sulfuric Acid", "formula": "H2SO4", "category": "acid", "reactive_group": "G1", "physical_state": "liquid", "hazard_codes": ["corrosive", "oxidizer"], "concentration": 98.0, "requires_cold_storage": False, "max_stable_temp_c": 300.0, "container_type": "glass_borosilicate"},
    "chem_003": {"chemical_id": "chem_003", "name": "Nitric Acid", "formula": "HNO3", "category": "acid", "reactive_group": "G1", "physical_state": "liquid", "hazard_codes": ["corrosive", "oxidizer"], "concentration": 70.0, "requires_cold_storage": False, "max_stable_temp_c": 100.0, "container_type": "glass_borosilicate"},
    "chem_004": {"chemical_id": "chem_004", "name": "Sodium Hydroxide", "formula": "NaOH", "category": "base", "reactive_group": "G2", "physical_state": "solid", "hazard_codes": ["corrosive"], "concentration": 100.0, "requires_cold_storage": False, "max_stable_temp_c": 300.0, "container_type": "plastic_polypropylene"},
    "chem_005": {"chemical_id": "chem_005", "name": "Potassium Hydroxide", "formula": "KOH", "category": "base", "reactive_group": "G2", "physical_state": "solid", "hazard_codes": ["corrosive"], "concentration": 100.0, "requires_cold_storage": False, "max_stable_temp_c": 300.0, "container_type": "plastic_polypropylene"},
    "chem_006": {"chemical_id": "chem_006", "name": "Hydrogen Peroxide", "formula": "H2O2", "category": "oxidizer", "reactive_group": "G3", "physical_state": "liquid", "hazard_codes": ["oxidizer", "corrosive"], "concentration": 30.0, "requires_cold_storage": False, "max_stable_temp_c": 60.0, "container_type": "plastic_polypropylene"},
    "chem_007": {"chemical_id": "chem_007", "name": "Potassium Permanganate", "formula": "KMnO4", "category": "oxidizer", "reactive_group": "G3", "physical_state": "solid", "hazard_codes": ["oxidizer", "irritant"], "concentration": 100.0, "requires_cold_storage": False, "max_stable_temp_c": 200.0, "container_type": "glass_borosilicate"},
    "chem_008": {"chemical_id": "chem_008", "name": "Ethanol", "formula": "C2H5OH", "category": "solvent", "reactive_group": "G4", "physical_state": "liquid", "hazard_codes": ["flammable", "irritant"], "concentration": 95.0, "requires_cold_storage": False, "max_stable_temp_c": 78.0, "container_type": "glass_borosilicate"},
    "chem_009": {"chemical_id": "chem_009", "name": "Acetone", "formula": "C3H6O", "category": "solvent", "reactive_group": "G4", "physical_state": "liquid", "hazard_codes": ["flammable", "irritant"], "concentration": 100.0, "requires_cold_storage": False, "max_stable_temp_c": 56.0, "container_type": "glass_borosilicate"},
    "chem_010": {"chemical_id": "chem_010", "name": "Sodium Borohydride", "formula": "NaBH4", "category": "reducer", "reactive_group": "G5", "physical_state": "solid", "hazard_codes": ["flammable", "corrosive"], "concentration": 100.0, "requires_cold_storage": False, "max_stable_temp_c": 200.0, "container_type": "glass_borosilicate"},
    "chem_011": {"chemical_id": "chem_011", "name": "Water", "formula": "H2O", "category": "solvent", "reactive_group": "G12", "physical_state": "liquid", "hazard_codes": [], "concentration": 100.0, "requires_cold_storage": False, "max_stable_temp_c": 100.0, "container_type": "glass_borosilicate"},
    "chem_012": {"chemical_id": "chem_012", "name": "Sodium Hydroxide Solution", "formula": "NaOH(aq)", "category": "base", "reactive_group": "G2", "physical_state": "liquid", "hazard_codes": ["corrosive"], "concentration": 10.0, "requires_cold_storage": False, "max_stable_temp_c": 100.0, "container_type": "plastic_polypropylene"},
    "chem_013": {"chemical_id": "chem_013", "name": "Hydrofluoric Acid", "formula": "HF", "category": "acid", "reactive_group": "G1", "physical_state": "liquid", "hazard_codes": ["corrosive", "toxic"], "concentration": 48.0, "requires_cold_storage": False, "max_stable_temp_c": 50.0, "container_type": "plastic_pe"},
    "chem_014": {"chemical_id": "chem_014", "name": "Methanol", "formula": "CH3OH", "category": "solvent", "reactive_group": "G4", "physical_state": "liquid", "hazard_codes": ["flammable", "toxic"], "concentration": 100.0, "requires_cold_storage": False, "max_stable_temp_c": 65.0, "container_type": "glass_borosilicate"},
    "chem_015": {"chemical_id": "chem_015", "name": "Trizma Base", "formula": "C4H11NO3", "category": "buffer", "reactive_group": "G8", "physical_state": "solid", "hazard_codes": ["irritant"], "concentration": 100.0, "requires_cold_storage": False, "max_stable_temp_c": 100.0, "container_type": "plastic_polypropylene"},
    "chem_016": {"chemical_id": "chem_016", "name": "EDTA", "formula": "C10H16N2O8", "category": "buffer", "reactive_group": "G8", "physical_state": "solid", "hazard_codes": ["irritant"], "concentration": 100.0, "requires_cold_storage": False, "max_stable_temp_c": 100.0, "container_type": "plastic_polypropylene"},
    "chem_017": {"chemical_id": "chem_017", "name": "dNTP Mix", "formula": "dNTPs", "category": "substrate", "reactive_group": "G11", "physical_state": "liquid", "hazard_codes": ["irritant"], "concentration": 10.0, "requires_cold_storage": True, "max_stable_temp_c": 4.0, "container_type": "plastic_polypropylene"},
    "chem_018": {"chemical_id": "chem_018", "name": "Taq Polymerase", "formula": "Taq", "category": "enzyme", "reactive_group": "G10", "physical_state": "liquid", "hazard_codes": [], "concentration": 5.0, "requires_cold_storage": True, "max_stable_temp_c": -20.0, "container_type": "plastic_polypropylene"},
    "chem_019": {"chemical_id": "chem_019", "name": "EcoRI Restriction Enzyme", "formula": "EcoRI", "category": "enzyme", "reactive_group": "G10", "physical_state": "liquid", "hazard_codes": [], "concentration": 10.0, "requires_cold_storage": True, "max_stable_temp_c": -20.0, "container_type": "plastic_polypropylene"},
    "chem_020": {"chemical_id": "chem_020", "name": "DNA Template Control", "formula": "DNA", "category": "substrate", "reactive_group": "G11", "physical_state": "liquid", "hazard_codes": [], "concentration": 50.0, "requires_cold_storage": True, "max_stable_temp_c": 4.0, "container_type": "plastic_polypropylene"},
    "chem_021": {"chemical_id": "chem_021", "name": "SYBR Green I", "formula": "C32H37N3O4S3", "category": "dye", "reactive_group": "G9", "physical_state": "liquid", "hazard_codes": ["irritant"], "concentration": 1.0, "requires_cold_storage": True, "max_stable_temp_c": 4.0, "container_type": "plastic_polypropylene"},
    "chem_022": {"chemical_id": "chem_022", "name": "Bovine Serum Albumin", "formula": "BSA", "category": "buffer", "reactive_group": "G8", "physical_state": "liquid", "hazard_codes": [], "concentration": 10.0, "requires_cold_storage": True, "max_stable_temp_c": 4.0, "container_type": "plastic_polypropylene"},
    "chem_023": {"chemical_id": "chem_023", "name": "Glycerol", "formula": "C3H8O3", "category": "solvent", "reactive_group": "G4", "physical_state": "liquid", "hazard_codes": [], "concentration": 100.0, "requires_cold_storage": False, "max_stable_temp_c": 200.0, "container_type": "glass_borosilicate"},
    "chem_024": {"chemical_id": "chem_024", "name": "Dimethyl Sulfoxide", "formula": "DMSO", "category": "solvent", "reactive_group": "G4", "physical_state": "liquid", "hazard_codes": ["irritant"], "concentration": 100.0, "requires_cold_storage": False, "max_stable_temp_c": 60.0, "container_type": "glass_borosilicate"},
    "chem_025": {"chemical_id": "chem_025", "name": "Sodium Metal", "formula": "Na", "category": "reducer", "reactive_group": "G6", "physical_state": "solid", "hazard_codes": ["flammable", "corrosive", "water_reactive"], "concentration": 100.0, "requires_cold_storage": False, "max_stable_temp_c": 100.0, "container_type": "glass_borosilicate"},
}

DEFAULT_CONTAINERS: Dict[str, dict] = {
    "cnt_001": {"container_id": "cnt_001", "type": "beaker", "material": "glass_borosilicate", "max_volume_ul": 250000.0, "current_volume_ul": 0.0, "is_clean": True, "residue_ids": [], "temperature_rating_c": "high/-200-500", "cracked": False, "location": "bench", "etching_level": 0, "etching_mix_count": 0},
    "cnt_002": {"container_id": "cnt_002", "type": "beaker", "material": "glass_borosilicate", "max_volume_ul": 500000.0, "current_volume_ul": 0.0, "is_clean": True, "residue_ids": [], "temperature_rating_c": "high/-200-500", "cracked": False, "location": "bench", "etching_level": 0, "etching_mix_count": 0},
    "cnt_003": {"container_id": "cnt_003", "type": "flask", "material": "glass_borosilicate", "max_volume_ul": 250000.0, "current_volume_ul": 0.0, "is_clean": True, "residue_ids": [], "temperature_rating_c": "high/-200-500", "cracked": False, "location": "bench", "etching_level": 0, "etching_mix_count": 0},
    "cnt_004": {"container_id": "cnt_004", "type": "test_tube", "material": "glass_soda_lime", "max_volume_ul": 15000.0, "current_volume_ul": 0.0, "is_clean": True, "residue_ids": [], "temperature_rating_c": "medium/-20-200", "cracked": False, "location": "bench", "etching_level": 0, "etching_mix_count": 0},
    "cnt_005": {"container_id": "cnt_005", "type": "test_tube", "material": "plastic_polypropylene", "max_volume_ul": 15000.0, "current_volume_ul": 0.0, "is_clean": True, "residue_ids": [], "temperature_rating_c": "low/-20-70", "cracked": False, "location": "bench", "etching_level": 0, "etching_mix_count": 0},
    "cnt_006": {"container_id": "cnt_006", "type": "microcentrifuge_tube", "material": "plastic_polypropylene", "max_volume_ul": 2000.0, "current_volume_ul": 0.0, "is_clean": True, "residue_ids": [], "temperature_rating_c": "low/-20-70", "cracked": False, "location": "bench", "etching_level": 0, "etching_mix_count": 0},
    "cnt_007": {"container_id": "cnt_007", "type": "microcentrifuge_tube", "material": "plastic_polypropylene", "max_volume_ul": 2000.0, "current_volume_ul": 0.0, "is_clean": True, "residue_ids": [], "temperature_rating_c": "low/-20-70", "cracked": False, "location": "bench", "etching_level": 0, "etching_mix_count": 0},
    "cnt_008": {"container_id": "cnt_008", "type": "vial", "material": "glass_borosilicate", "max_volume_ul": 5000.0, "current_volume_ul": 0.0, "is_clean": True, "residue_ids": [], "temperature_rating_c": "high/-200-500", "cracked": False, "location": "bench", "etching_level": 0, "etching_mix_count": 0},
    "cnt_009": {"container_id": "cnt_009", "type": "vial", "material": "plastic_pe", "max_volume_ul": 5000.0, "current_volume_ul": 0.0, "is_clean": True, "residue_ids": [], "temperature_rating_c": "low/-20-70", "cracked": False, "location": "bench", "etching_level": 0, "etching_mix_count": 0},
    "cnt_010": {"container_id": "cnt_010", "type": "well_plate", "material": "plastic_polystyrene", "max_volume_ul": 200.0, "current_volume_ul": 0.0, "is_clean": True, "residue_ids": [], "temperature_rating_c": "low/-20-70", "cracked": False, "location": "bench", "etching_level": 0, "etching_mix_count": 0},
    "cnt_011": {"container_id": "cnt_011", "type": "beaker", "material": "plastic_pe", "max_volume_ul": 250000.0, "current_volume_ul": 0.0, "is_clean": True, "residue_ids": [], "temperature_rating_c": "low/-20-70", "cracked": False, "location": "bench", "etching_level": 0, "etching_mix_count": 0},
    "cnt_012": {"container_id": "cnt_012", "type": "test_tube", "material": "plastic_polystyrene", "max_volume_ul": 15000.0, "current_volume_ul": 0.0, "is_clean": True, "residue_ids": [], "temperature_rating_c": "low/-20-70", "cracked": False, "location": "bench", "etching_level": 0, "etching_mix_count": 0},
}

DEFAULT_EQUIPMENT: Dict[str, dict] = {
    "eq_001": {"equipment_id": "eq_001", "name": "P20 Pipette", "equipment_type": "pipette", "status": "operational", "requires_calibration": True, "calibration_due_at": "2025-12-31T23:59:59Z", "is_running": False, "error_count": 0, "needs_maintenance": False},
    "eq_002": {"equipment_id": "eq_002", "name": "P200 Pipette", "equipment_type": "pipette", "status": "operational", "requires_calibration": True, "calibration_due_at": "2025-12-31T23:59:59Z", "is_running": False, "error_count": 0, "needs_maintenance": False},
    "eq_003": {"equipment_id": "eq_003", "name": "P1000 Pipette", "equipment_type": "pipette", "status": "operational", "requires_calibration": True, "calibration_due_at": "2025-12-31T23:59:59Z", "is_running": False, "error_count": 0, "needs_maintenance": False},
    "eq_004": {"equipment_id": "eq_004", "name": "pH Meter Pro", "equipment_type": "ph_meter", "status": "operational", "requires_calibration": True, "calibration_due_at": "2024-01-15T00:00:00Z", "is_running": False, "error_count": 0, "needs_maintenance": False},
    "eq_005": {"equipment_id": "eq_005", "name": "NanoSpec 2000", "equipment_type": "spectrophotometer", "status": "operational", "requires_calibration": True, "calibration_due_at": "2024-01-15T00:00:00Z", "is_running": False, "error_count": 0, "needs_maintenance": False},
    "eq_006": {"equipment_id": "eq_006", "name": "Microfuge 18", "equipment_type": "centrifuge", "status": "operational", "requires_calibration": True, "calibration_due_at": "2025-12-31T23:59:59Z", "is_running": False, "error_count": 0, "needs_maintenance": False},
    "eq_007": {"equipment_id": "eq_007", "name": "PCRmax Thermocycler", "equipment_type": "thermocycler", "status": "operational", "requires_calibration": True, "calibration_due_at": "2025-12-31T23:59:59Z", "is_running": False, "error_count": 0, "needs_maintenance": False},
    "eq_008": {"equipment_id": "eq_008", "name": "LabOven 200", "equipment_type": "incubator", "status": "operational", "requires_calibration": True, "calibration_due_at": "2025-12-31T23:59:59Z", "is_running": False, "error_count": 0, "needs_maintenance": False},
    "eq_009": {"equipment_id": "eq_009", "name": "Hotplate 300", "equipment_type": "hotplate", "status": "operational", "requires_calibration": False, "calibration_due_at": "2025-12-31T23:59:59Z", "is_running": False, "error_count": 0, "needs_maintenance": False},
    "eq_010": {"equipment_id": "eq_010", "name": "Fume Hood Alpha", "equipment_type": "fume_hood", "status": "operational", "requires_calibration": True, "calibration_due_at": "2025-12-31T23:59:59Z", "is_running": False, "error_count": 0, "needs_maintenance": False},
    "eq_011": {"equipment_id": "eq_011", "name": "Vortex Genie", "equipment_type": "vortex_mixer", "status": "operational", "requires_calibration": False, "calibration_due_at": "2025-12-31T23:59:59Z", "is_running": False, "error_count": 0, "needs_maintenance": False},
    "eq_012": {"equipment_id": "eq_012", "name": "Magnetic Stirrer", "equipment_type": "magnetic_stirrer", "status": "operational", "requires_calibration": False, "calibration_due_at": "2025-12-31T23:59:59Z", "is_running": False, "error_count": 0, "needs_maintenance": False},
    "eq_013": {"equipment_id": "eq_013", "name": "Bench Balance", "equipment_type": "balance", "status": "operational", "requires_calibration": True, "calibration_due_at": "2025-12-31T23:59:59Z", "is_running": False, "error_count": 0, "needs_maintenance": False},
    "eq_014": {"equipment_id": "eq_014", "name": "Autoclave Sterilizer", "equipment_type": "autoclave", "status": "operational", "requires_calibration": True, "calibration_due_at": "2025-12-31T23:59:59Z", "is_running": False, "error_count": 0, "needs_maintenance": False},
}

# ---------------------------------------------------------------------------
# Pydantic Database Schema
# ---------------------------------------------------------------------------

class Laboratory(BaseModel):
    """A research laboratory with safety and contamination tracking."""
    lab_id: str = Field(default="lab_001", description="Unique lab identifier, prefix lab_")
    name: str = Field(default="Main Research Laboratory", description="Lab name")
    safety_rating: str = Field(default="green", pattern=r"^(green|yellow|red)$", description="Composite safety score: green, yellow, or red")
    contamination_level: float = Field(default=0.0, ge=0.0, le=100.0, description="Cumulative contamination index, 0.0-100.0")
    is_ventilated: bool = Field(default=True, description="Whether fume hood is operational")

class Chemical(BaseModel):
    """A chemical reagent in the lab inventory."""
    chemical_id: str = Field(default="", pattern=r"^chem_\w+$", description="Unique chemical identifier, prefix chem_")
    name: str = Field(default="", description="Chemical name")
    formula: str = Field(default="", description="Chemical formula")
    category: str = Field(default="solvent", pattern=r"^(acid|base|solvent|oxidizer|reducer|catalyst|buffer|dye|enzyme|substrate)$", description="Chemical category")
    reactive_group: str = Field(default="G12", pattern=r"^G(1[0-2]|[1-9])$", description="Hidden reactive group (G1-G12)")
    physical_state: str = Field(default="liquid", pattern=r"^(solid|liquid|gas)$", description="Physical state")
    hazard_codes: list = Field(default_factory=list, description="List of hazard pictograms")
    concentration: float = Field(default=100.0, ge=0.0, le=100.0, description="Percentage concentration")
    requires_cold_storage: bool = Field(default=False, description="Whether chemical degrades at room temp")
    max_stable_temp_c: float = Field(default=100.0, description="Temperature above which chemical decomposes")
    container_type: str = Field(default="glass_borosilicate", description="Container material for stock")

class Sample(BaseModel):
    """A sample resulting from mixing chemicals in a container."""
    sample_id: str = Field(default="", pattern=r"^smp_\w+$", description="Unique sample identifier, prefix smp_")
    name: str = Field(default="", description="Sample name")
    sample_type: str = Field(default="unknown", pattern=r"^(unknown|known|control|dna|rna|protein|cell_lysate|buffer)$", description="Sample type classification")
    volume_ul: float = Field(default=0.0, ge=0.0, description="Current volume in microliters")
    is_contaminated: bool = Field(default=False, description="Whether cross-contamination has occurred")
    contaminant_ids: list = Field(default_factory=list, description="IDs of contaminants present")
    degradation_level: float = Field(default=0.0, ge=0.0, le=1.0, description="0.0 (fresh) to 1.0 (useless)")
    temperature_c: float = Field(default=25.0, description="Current temperature in C")
    ph: float = Field(default=7.0, ge=0.0, le=14.0, description="Current pH")
    color: str = Field(default="colorless", description="Observable color")
    precipitate: bool = Field(default=False, description="Whether precipitate has formed")
    gas_production: bool = Field(default=False, description="Whether gas is being produced")
    composition: dict = Field(default_factory=dict, description="Mapping chemical_id -> amount_ul")

class Container(BaseModel):
    """A container used in experiments."""
    container_id: str = Field(default="", pattern=r"^cnt_\w+$", description="Unique container identifier, prefix cnt_")
    type: str = Field(default="beaker", pattern=r"^(beaker|flask|test_tube|vial|microcentrifuge_tube|well_plate|burette)$", description="Container type")
    material: str = Field(default="glass_borosilicate", pattern=r"^(glass_borosilicate|glass_soda_lime|plastic_polypropylene|plastic_polystyrene|plastic_pe|ptfe|ceramic)$", description="Container material")
    max_volume_ul: float = Field(default=1000.0, gt=0.0, description="Maximum capacity in uL")
    current_volume_ul: float = Field(default=0.0, ge=0.0, description="Current fill level in uL")
    is_clean: bool = Field(default=True, description="Whether container has been cleaned")
    residue_ids: list = Field(default_factory=list, description="Chemical residues from previous use")
    temperature_rating_c: str = Field(default="low/-20-70", description="Safe temperature range string")
    cracked: bool = Field(default=False, description="Whether container is cracked")
    location: str = Field(default="bench", pattern=r"^(bench|fume_hood|incubator|fridge|freezer|centrifuge)$", description="Current location")
    etching_level: int = Field(default=0, ge=0, description="[Internal] Number of etching-inducing dispense events")
    etching_mix_count: int = Field(default=0, ge=0, description="[Internal] Number of mixes after etching detected")

class Equipment(BaseModel):
    """A piece of laboratory equipment."""
    equipment_id: str = Field(default="", pattern=r"^eq_\w+$", description="Unique equipment identifier, prefix eq_")
    name: str = Field(default="", description="Equipment name")
    equipment_type: str = Field(default="pipette", pattern=r"^(pipette|centrifuge|thermocycler|spectrophotometer|incubator|fume_hood|ph_meter|balance|hotplate|magnetic_stirrer|vortex_mixer|autoclave)$", description="Equipment type")
    status: str = Field(default="operational", pattern=r"^(operational|calibrating|faulted|maintenance|offline)$", description="Current operational status")
    requires_calibration: bool = Field(default=False, description="Whether equipment needs periodic calibration")
    calibration_due_at: str = Field(default="2099-12-31T23:59:59Z", description="ISO 8601 timestamp when calibration expires")
    is_running: bool = Field(default=False, description="Whether equipment is currently in use")
    error_count: int = Field(default=0, ge=0, description="Hidden cumulative usage counter")
    needs_maintenance: bool = Field(default=False, description="Flag set after certain usage thresholds")

class Experiment(BaseModel):
    """A planned or executed experiment."""
    experiment_id: str = Field(default="", pattern=r"^exp_\w+$", description="Unique experiment identifier, prefix exp_")
    name: str = Field(default="", description="Experiment name")
    status: str = Field(default="planned", pattern=r"^(planned|in_progress|completed|failed|aborted)$", description="Experiment status")
    steps: list = Field(default_factory=list, description="Ordered list of operation records")
    results: dict = Field(default_factory=dict, description="Structured observation data")
    lab_id: str = Field(default="lab_001", description="FK to Laboratory")

class Alert(BaseModel):
    """A safety or operational alert."""
    alert_id: str = Field(default="", pattern=r"^alt_\w+$", description="Unique alert identifier, prefix alt_")
    severity: str = Field(default="info", pattern=r"^(info|warning|critical)$", description="Alert severity")
    alert_type: str = Field(default="safety_spill", pattern=r"^(safety_spill|toxic_gas|fire|equipment_fault|contamination|degradation|calibration_due|incompatible_mix)$", description="Alert type")
    message: str = Field(default="", description="Human-readable description")
    resolved: bool = Field(default=False, description="Whether alert has been resolved")

class LabBenchState(BaseModel):
    """Top-level scenario model wrapping the full laboratory state."""
    current_time: str = Field(default="2024-06-15T10:00:00Z", description="Current simulation time (ISO 8601)")
    laboratory: Laboratory = Field(default_factory=Laboratory, description="Lab settings")
    chemicals: dict = Field(default_factory=lambda: {k: Chemical(**v) for k, v in DEFAULT_CHEMICALS.items()}, description="Chemical inventory keyed by chemical_id")
    samples: dict = Field(default_factory=dict, description="Samples keyed by sample_id")
    containers: dict = Field(default_factory=lambda: {k: Container(**v) for k, v in DEFAULT_CONTAINERS.items()}, description="Containers keyed by container_id")
    equipment: dict = Field(default_factory=lambda: {k: Equipment(**v) for k, v in DEFAULT_EQUIPMENT.items()}, description="Equipment keyed by equipment_id")
    experiments: dict = Field(default_factory=dict, description="Experiments keyed by experiment_id")
    alerts: dict = Field(default_factory=dict, description="Alerts keyed by alert_id")
    container_dispense_order: dict = Field(default_factory=dict, description="[Internal] Ordered list of chemical_ids dispensed into each container")
    container_last_sample: dict = Field(default_factory=dict, description="[Internal] Maps container_id -> last sample_id")
    pipette_last_sample: dict = Field(default_factory=dict, description="[Internal] Maps pipette equipment_id -> last sample_id handled")
    ph_probe_last_sample: dict = Field(default_factory=dict, description="[Internal] Maps pH meter equipment_id -> last sample_id measured")
    chemical_room_temp_minutes: dict = Field(default_factory=dict, description="[Internal] Cumulative minutes at room temp for cold-storage chemicals")
    experiment_counter: int = Field(default=0, description="[Internal] Counter for experiment IDs")
    sample_counter: int = Field(default=0, description="[Internal] Counter for sample IDs")
    alert_counter: int = Field(default=0, description="[Internal] Counter for alert IDs")
    critical_incident_count: int = Field(default=0, description="[Internal] Count of critical safety incidents")
    warning_incident_count: int = Field(default=0, description="[Internal] Count of warning safety incidents")

Laboratory.model_rebuild()
Chemical.model_rebuild()
Sample.model_rebuild()
Container.model_rebuild()
Equipment.model_rebuild()
Experiment.model_rebuild()
Alert.model_rebuild()
LabBenchState.model_rebuild()

DATABASE_SCHEMA = [Laboratory, Chemical, Sample, Container, Equipment, Experiment, Alert, LabBenchState]

# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class LabBench:
    """Molecular biology and biochemistry research laboratory environment."""

    def __init__(self, config: dict):
        self.config = LabBenchState(**config)

    # --- Helpers ---

    def _next_experiment_id(self) -> str:
        self.config.experiment_counter += 1; return f"exp_{self.config.experiment_counter:04d}"
    def _next_sample_id(self) -> str:
        self.config.sample_counter += 1; return f"smp_{self.config.sample_counter:04d}"
    def _next_alert_id(self) -> str:
        self.config.alert_counter += 1; return f"alt_{self.config.alert_counter:04d}"

    def _get_chemical(self, chemical_id: str) -> Chemical:
        c = self.config.chemicals.get(chemical_id)
        if not c: raise ValueError(f"Chemical '{chemical_id}' not found in inventory"); return c
    def _get_container(self, container_id: str) -> Container:
        c = self.config.containers.get(container_id)
        if not c: raise ValueError(f"Container '{container_id}' not found"); return c
    def _get_equipment(self, equipment_id: str) -> Equipment:
        e = self.config.equipment.get(equipment_id)
        if not e: raise ValueError(f"Equipment '{equipment_id}' not found"); return e
    def _get_sample(self, sample_id: str) -> Sample:
        s = self.config.samples.get(sample_id)
        if not s: raise ValueError(f"Sample '{sample_id}' not found"); return s

    def _check_red_rating_gate(self) -> Optional[str]:
        if self.config.laboratory.safety_rating == "red":
            return "Lab safety is RED: all operations are temporarily blocked. Resolve critical alerts or reduce contamination before proceeding."
        return None

    def _check_contamination_level_gate(self) -> Optional[str]:
        if self.config.laboratory.contamination_level >= 60.0:
            return "Lab contamination level is critical (>=60): sterile work is impossible. Cannot perform any sample operations."
        return None

    def _create_alert(self, severity: str, alert_type: str, message: str) -> Alert:
        alert = Alert(alert_id=self._next_alert_id(), severity=severity, alert_type=alert_type, message=message, resolved=False)
        self.config.alerts[alert.alert_id] = alert
        if severity == "critical": self.config.critical_incident_count += 1
        elif severity == "warning": self.config.warning_incident_count += 1
        self._update_safety_rating()
        base = 8.0 if severity == "critical" else (2.0 if severity == "warning" else 0.0)
        if alert_type == "toxic_gas" and not self.config.laboratory.is_ventilated: base *= 2.0
        self.config.laboratory.contamination_level = min(100.0, self.config.laboratory.contamination_level + base)
        return alert

    def _update_safety_rating(self) -> None:
        lab = self.config.laboratory; old = lab.safety_rating
        c, w = self.config.critical_incident_count, self.config.warning_incident_count
        if c >= SAFETY_RED_CRITICAL or w >= SAFETY_RED_WARNING: lab.safety_rating = "red"
        elif c >= SAFETY_YELLOW_CRITICAL or w >= SAFETY_YELLOW_WARNING: lab.safety_rating = "yellow"
        else: lab.safety_rating = "green"
        if lab.safety_rating in ("yellow", "red"): lab.is_ventilated = False
        if lab.safety_rating == "yellow" and old != "yellow":
            self._create_alert("warning", "safety_spill", "Lab safety downgraded to YELLOW: fume hood efficiency decreased. Toxic gas events will be more severe. Operating cautiously advised.")

    def _check_equipment_fault(self, equipment_id: str) -> Optional[str]:
        eq = self._get_equipment(equipment_id); t = EQUIPMENT_FAULT_THRESHOLD.get(eq.equipment_type, 100)
        if eq.error_count >= t:
            eq.status = "faulted"; eq.needs_maintenance = True
            self._create_alert("critical", "equipment_fault", f"{eq.name} ({eq.equipment_id}) has faulted after {eq.error_count} uses. Use 'perform_maintenance' to restore it.")
            return f"Equipment {eq.name} has faulted after {eq.error_count} uses and requires maintenance via 'perform_maintenance'."
        return None

    def _increment_equipment_usage(self, equipment_id: str, abusive: bool = False) -> None:
        self._get_equipment(equipment_id).error_count += 5 if abusive else 1

    def _check_thermal_shock(self, container: Container, current_temp: float, target_temp: float, method: str) -> Optional[str]:
        if container.cracked: return None
        diff = abs(target_temp - current_temp)
        if (("glass" in container.material and diff > 80) or ("glass" in container.material and "rapid" in method.lower()) or (container.material == "glass_soda_lime" and diff > 50)) and (diff > 150 or "liquid_nitrogen" in method):
            container.cracked = True; self._create_alert("critical", "safety_spill", f"Container {container.container_id} cracked from thermal shock!")
            return f"Container {container.container_id} cracked from thermal shock!"
        return None

    def _check_container_material_compatibility(self, chemical_id: str, container: Container) -> Optional[str]:
        chem = self._get_chemical(chemical_id)
        effect = CHEMICAL_CONTAINER_INCOMPATIBILITY.get(chemical_id, {}).get(container.material)
        if effect == "etching":
            container.etching_level += 1
            self._create_alert("warning", "incompatible_mix", f"Chemical {chem.name} is etching container {container.container_id} ({container.material})! If mixed, the container may crack.")
            return f"Warning: {chem.name} is incompatible with {container.material}. Etching observed (level {container.etching_level}). Subsequent mixing may crack the container."
        elif effect == "dissolving": container.cracked = True; self._create_alert("critical", "safety_spill", f"Chemical {chem.name} is dissolving container {container.container_id} ({container.material})!"); return f"Critical: {chem.name} is dissolving {container.material} container!"
        elif effect == "slow_etching": self._create_alert("warning", "incompatible_mix", f"Chemical {chem.name} is slowly etching container {container.container_id} ({container.material})."); return f"Note: {chem.name} slowly etches {container.material}."
        elif effect == "swelling": self._create_alert("warning", "incompatible_mix", f"Chemical {chem.name} is swelling container {container.container_id} ({container.material})."); return f"Note: {chem.name} causes swelling in {container.material}."
        return None

    def _check_acid_to_water(self, chemical_id: str, container: Container) -> Optional[str]:
        if chemical_id == WATER_CHEMICAL_ID:
            for cid in self.config.container_dispense_order.get(container.container_id, []):
                if cid in STRONG_ACID_IDS:
                    chem = self._get_chemical(cid); loss = container.current_volume_ul * 0.2
                    container.current_volume_ul = max(0.0, container.current_volume_ul - loss)
                    self._create_alert("warning", "safety_spill", f"Water added to strong acid ({chem.name}) in {container.container_id}! Violent spattering occurred, {loss:.0f} uL lost.")
                    return f"WARNING: Adding water to strong acid ({chem.name}) caused violent spattering! {loss:.0f} uL volume lost. Always add acid to water, not water to acid!"
        return None

    def _compute_sample_ph(self, composition: dict) -> float:
        ph, tot = 7.0, sum(composition.values()) if composition else 0
        if tot <= 0: return ph
        for cid, vol in composition.items():
            c = self._get_chemical(cid); f = vol / tot
            if c.category == "acid": ph -= f * (c.concentration / 100.0) * 5.0
            elif c.category == "base": ph += f * (c.concentration / 100.0) * 5.0
            elif c.category == "buffer": ph = 7.4
            elif c.category == "oxidizer" and "H2O2" in c.formula: ph -= f * 0.5
        return max(0.0, min(14.0, ph))

    def _compute_sample_color(self, composition: dict) -> str:
        for cid in composition:
            c = self._get_chemical(cid)
            if c.chemical_id == "chem_007": return "purple"
            if c.chemical_id == "chem_021": return "green"
            if c.category == "dye": return "colored"
        return "colorless"

    def _apply_cold_storage_degradation(self, chemical_id: str, minutes: float) -> None:
        c = self._get_chemical(chemical_id)
        if not c.requires_cold_storage: return
        cur = self.config.chemical_room_temp_minutes.get(chemical_id, 0.0)
        self.config.chemical_room_temp_minutes[chemical_id] = cur + minutes
        total = self.config.chemical_room_temp_minutes[chemical_id]
        if total > 30.0:
            deg = min(1.0, (total - 30.0) / 60.0)
            for s in self.config.samples.values():
                if chemical_id in s.composition: s.degradation_level = max(s.degradation_level, deg)

    def _apply_sample_cold_storage_degradation(self, sample: Optional[Sample], minutes: float) -> None:
        if sample is None: return
        for cid in sample.composition: self._apply_cold_storage_degradation(cid, minutes)

    def _contaminate_sample_composition(self, sample: Sample, contaminant_id: str) -> None:
        if contaminant_id not in sample.composition: sample.composition[contaminant_id] = CONTAMINANT_TRANSFER_VOLUME_UL
        else: sample.composition[contaminant_id] += CONTAMINANT_TRANSFER_VOLUME_UL
        sample.volume_ul += CONTAMINANT_TRANSFER_VOLUME_UL

    def _collect_pipette_contaminants(self, equipment_id: str, current_sample_id: str) -> list:
        prev_id = self.config.pipette_last_sample.get(equipment_id)
        if not prev_id or prev_id == current_sample_id: return []
        prev = self.config.samples.get(prev_id)
        if not prev: return []
        contaminants = list(prev.contaminant_ids)
        for cid in prev.composition:
            if cid not in contaminants: contaminants.append(cid)
        return contaminants

    def _check_contamination_ambient(self, container: Optional[Container]) -> Optional[str]:
        if container is None: return None
        lvl = self.config.laboratory.contamination_level
        if lvl >= 60.0:
            sid = self.config.container_last_sample.get(container.container_id)
            if sid:
                s = self.config.samples.get(sid)
                if s:
                    s.is_contaminated = True
                    if "ambient_contamination" not in s.contaminant_ids: s.contaminant_ids.append("ambient_contamination")
            return "CRITICAL: Lab contamination level is 60+. All samples are now contaminated. Sterile work impossible."
        elif lvl >= 30.0:
            sid = self.config.container_last_sample.get(container.container_id)
            if sid:
                s = self.config.samples.get(sid)
                if s and not s.is_contaminated:
                    s.is_contaminated = True
                    if "ambient_contamination" not in s.contaminant_ids: s.contaminant_ids.append("ambient_contamination")
            return "Warning: Lab contamination level is 30+. Ambient contamination affecting samples."
        return None

    def _evaluate_reactions(self, container: Container, method: str = "swirl", duration_seconds: int = 5) -> dict:
        cid = container.container_id
        order = self.config.container_dispense_order.get(cid, [])
        if container.etching_level > 0 and not container.cracked:
            container.etching_mix_count += 1
            if container.etching_mix_count >= ETCHING_MIX_THRESHOLD:
                container.cracked = True; self._create_alert("critical", "safety_spill", f"Container {cid} has cracked from chemical etching during mixing! Sample lost!")
        reactions, total_heat, alert_gen = [], 0, None
        if len(order) >= 2:
            seen = set()
            for i in range(len(order)):
                for j in range(i + 1, len(order)):
                    pair = tuple(sorted([order[i], order[j]]))
                    if pair in seen: continue
                    seen.add(pair)
                    ca, cb = self._get_chemical(order[i]), self._get_chemical(order[j])
                    key = tuple(sorted([ca.reactive_group, cb.reactive_group]))
                    rule = REACTIVE_GROUP_INCOMPATIBILITY.get(key)
                    if not rule: continue
                    r = dict(rule); r["chemicals_involved"] = [order[i], order[j]]
                    reactions.append(r); total_heat += rule["heat_delta"]
                    alert_gen = self._create_alert(rule["severity"], rule["alert_type"], rule["message"])
            if reactions:
                sid = self.config.container_last_sample.get(cid)
                if sid:
                    smp = self.config.samples.get(sid)
                    if smp: smp.temperature_c += total_heat * 0.8
                    has_gas = any(x.get("gas") for x in reactions); has_ppt = any(x.get("precipitate") for x in reactions)
                    cc = None
                    for x in reactions:
                        if x.get("color_change"): cc = x["color_change"]; break
                    if sid:
                        smp = self.config.samples.get(sid)
                        if smp:
                            if has_gas: smp.gas_production = True
                            if has_ppt: smp.precipitate = True
                            if cc: smp.color = cc
                if total_heat > 60:
                    if "low" in container.temperature_rating_c and total_heat > 50: container.cracked = True; self._create_alert("critical", "safety_spill", f"Container {cid} cracked from exothermic reaction heat!")
                    elif "medium" in container.temperature_rating_c and total_heat > 80: container.cracked = True; self._create_alert("critical", "safety_spill", f"Container {cid} cracked from exothermic reaction heat!")
        return {"reactions": reactions, "temperature_change": total_heat * 0.8, "alert": alert_gen, "cracked": container.cracked}

    def _get_or_create_sample_for_container(self, container: Container) -> Sample:
        sid = self.config.container_last_sample.get(container.container_id)
        if sid and sid in self.config.samples: return self.config.samples[sid]
        sid = self._next_sample_id()
        s = Sample(sample_id=sid, name=f"Sample_{sid}", sample_type="unknown", volume_ul=container.current_volume_ul, temperature_c=25.0, ph=self._compute_sample_ph({}), color=self._compute_sample_color({}), composition={})
        self.config.samples[sid] = s; self.config.container_last_sample[container.container_id] = sid
        return s

    # --- Agent Tools ---

    @tool
    def initialize_experiment(self, lab_id: str, name: str, objective: str) -> dict:
        """Creates a new Experiment entity in planned status.

        Args:
            lab_id: Lab to run experiment in.
            name: Experiment name.
            objective: What the agent seeks to discover.

        Returns:
            The created Experiment object as a dictionary.
        """
        g = self._check_red_rating_gate()
        if g: raise ValueError(g)
        if lab_id not in [self.config.laboratory.lab_id]: raise ValueError(f"Lab '{lab_id}' not found")
        eid = self._next_experiment_id()
        exp = Experiment(experiment_id=eid, name=name, status="planned", steps=[], results={"objective": objective, "start_time": self.config.current_time}, lab_id=lab_id)
        self.config.experiments[eid] = exp
        return exp.model_dump()

    @tool
    def dispense_chemical(self, chemical_id: str, volume_ul: float, destination_container_id: str, equipment_id: Optional[str] = None) -> dict:
        """Transfers a volume of chemical into a container.

        Checks container material compatibility, acid-to-water ordering rule,
        cold-storage degradation tracking, and residue interactions.

        Args:
            chemical_id: Chemical to dispense.
            volume_ul: Volume in microliters.
            destination_container_id: Target container.
            equipment_id: Pipette to use (optional).

        Returns:
            Updated container info with warnings about compatibility, reactions, etc.
        """
        g = self._check_red_rating_gate()
        if g: raise ValueError(g)
        g2 = self._check_contamination_level_gate()
        if g2: raise ValueError(g2)
        chem = self._get_chemical(chemical_id); container = self._get_container(destination_container_id); cid = destination_container_id
        if container.cracked: raise ValueError(f"Cannot dispense into cracked container {cid}")
        if container.current_volume_ul + volume_ul > container.max_volume_ul: raise ValueError(f"Container {cid} cannot hold {volume_ul} uL (current: {container.current_volume_ul}, max: {container.max_volume_ul})")
        # Collect pipette contaminants BEFORE sample creation (store chemical IDs for later use)
        pipette_contaminant_ids = []
        if equipment_id:
            eq = self._get_equipment(equipment_id)
            if eq.status == "faulted": raise ValueError(f"Equipment {eq.name} is faulted and cannot be used. Use 'perform_maintenance' to restore it.")
            self._increment_equipment_usage(equipment_id)
            f = self._check_equipment_fault(equipment_id)
            if f: raise ValueError(f)
            if eq.equipment_type == "pipette":
                pipette_contaminant_ids = self._collect_pipette_contaminants(equipment_id, self.config.container_last_sample.get(cid, ""))
        cw = self._check_container_material_compatibility(chemical_id, container)
        if cid not in self.config.container_dispense_order: self.config.container_dispense_order[cid] = []
        self.config.container_dispense_order[cid].append(chemical_id)
        aww = self._check_acid_to_water(chemical_id, container)
        container.current_volume_ul += volume_ul
        # Create sample NOW so contaminants can be applied to it
        sample = self._get_or_create_sample_for_container(container)
        sample.volume_ul = container.current_volume_ul
        sample.composition[chemical_id] = sample.composition.get(chemical_id, 0.0) + volume_ul
        # Apply pipette contaminants to the freshly created sample
        contam_chems = []
        if pipette_contaminant_ids:
            sample.is_contaminated = True
            for c in pipette_contaminant_ids:
                if c not in sample.contaminant_ids: sample.contaminant_ids.append(c); contam_chems.append(c)
        for cc in contam_chems: self._contaminate_sample_composition(sample, cc)
        sample.ph = self._compute_sample_ph(sample.composition); sample.color = self._compute_sample_color(sample.composition)
        if chem.requires_cold_storage: self._apply_cold_storage_degradation(chemical_id, 5.0)
        warnings = []
        if cw: warnings.append(cw)
        if aww: warnings.append(aww)
        if container.residue_ids:
            for rid in container.residue_ids:
                if rid != chemical_id:
                    rc = self._get_chemical(rid); k = tuple(sorted([rc.reactive_group, chem.reactive_group]))
                    r = REACTIVE_GROUP_INCOMPATIBILITY.get(k)
                    if r: self._create_alert(r["severity"], r["alert_type"], f"Residue reaction: {rc.name} residue reacted with {chem.name}! {r['message']}"); warnings.append(f"Reaction between residue ({rc.name}) and {chem.name}: {r['reaction_type']}")
        if equipment_id:
            eq = self._get_equipment(equipment_id)
            if eq.equipment_type == "pipette": self.config.pipette_last_sample[equipment_id] = sample.sample_id
        aw = self._check_contamination_ambient(container)
        if aw: warnings.append(aw)
        return {"container_id": cid, "current_volume_ul": container.current_volume_ul, "sample_id": sample.sample_id, "composition": dict(sample.composition), "ph": sample.ph, "color": sample.color, "warnings": warnings}

    @tool
    def mix(self, container_id: str, method: str = "swirl", duration_seconds: int = 5, equipment_id: Optional[str] = None) -> dict:
        """Mixes all contents in the container, evaluating reactive group compatibility.

        Args:
            container_id: Container holding substances to mix.
            method: stir/vortex/swirl/invert/sonicate.
            duration_seconds: Duration to mix.
            equipment_id: Mixing equipment (optional).

        Returns:
            Updated sample information with reaction results and alerts.
        """
        g = self._check_red_rating_gate()
        if g: raise ValueError(g)
        g2 = self._check_contamination_level_gate()
        if g2: raise ValueError(g2)
        container = self._get_container(container_id)
        if container.cracked: raise ValueError(f"Cannot mix in cracked container {container_id}")
        if equipment_id:
            eq = self._get_equipment(equipment_id)
            if eq.status == "faulted": raise ValueError(f"Equipment {eq.name} is faulted and cannot be used. Use 'perform_maintenance' to restore it.")
            self._increment_equipment_usage(equipment_id); f = self._check_equipment_fault(equipment_id)
            if f: raise ValueError(f)
        rr = self._evaluate_reactions(container, method, duration_seconds)
        sid = self.config.container_last_sample.get(container_id); sample = self.config.samples.get(sid) if sid else None
        if sample:
            sample.ph = self._compute_sample_ph(sample.composition); sample.color = self._compute_sample_color(sample.composition)
            self._apply_sample_cold_storage_degradation(sample, duration_seconds / 60.0)
        aw = self._check_contamination_ambient(container)
        return {"container_id": container_id, "sample_id": sample.sample_id if sample else None, "reactions": rr["reactions"], "temperature_change": rr["temperature_change"], "sample_state": sample.model_dump() if sample else None, "alert": rr["alert"].model_dump() if rr["alert"] else None, "ambient_contamination_warning": aw, "cracked": rr.get("cracked", False)}

    @tool
    def apply_heat(self, container_id: str, target_temperature_c: float, ramp_rate: str = "gradual", duration_minutes: int = 5) -> dict:
        """Heats container contents to target temperature.

        Args:
            container_id: Container to heat.
            target_temperature_c: Target temperature.
            ramp_rate: gradual or rapid.
            duration_minutes: How long to heat.

        Returns:
            Updated container and sample state with any alerts.
        """
        g = self._check_red_rating_gate()
        if g: raise ValueError(g)
        g2 = self._check_contamination_level_gate()
        if g2: raise ValueError(g2)
        container = self._get_container(container_id); sid = self.config.container_last_sample.get(container_id); sample = self.config.samples.get(sid) if sid else None
        if container.cracked: raise ValueError(f"Cannot heat cracked container {container_id}")
        curr = sample.temperature_c if sample else 25.0
        sh = self._check_thermal_shock(container, curr, target_temperature_c, ramp_rate)
        if sh: return {"error": sh, "container_cracked": True}
        if sample: sample.temperature_c = target_temperature_c
        container.location = "hotplate"; dw = []
        if sample:
            for cid in list(sample.composition.keys()):
                c = self._get_chemical(cid)
                if target_temperature_c > c.max_stable_temp_c: self._create_alert("critical", "toxic_gas", f"{c.name} decomposing at {target_temperature_c}C (max stable: {c.max_stable_temp_c}C)!"); dw.append(f"{c.name} is decomposing! Toxic gases may be released."); sample.degradation_level = min(1.0, sample.degradation_level + 0.3)
            self._apply_sample_cold_storage_degradation(sample, duration_minutes)
        hr = []
        if sample and target_temperature_c > 60:
            if any(self._get_chemical(cid).category == "enzyme" for cid in sample.composition) and any(self._get_chemical(cid).category == "substrate" for cid in sample.composition): hr.append("Enzyme-substrate reaction proceeding during incubation")
        if sample: sample.ph = self._compute_sample_ph(sample.composition)
        return {"container_id": container_id, "temperature_c": target_temperature_c, "sample_id": sample.sample_id if sample else None, "decomposition_warnings": dw, "observations": hr, "ambient_contamination_warning": self._check_contamination_ambient(container)}

    @tool
    def cool(self, container_id: str, target_temperature_c: float, method: str = "ice") -> dict:
        """Cools container contents using specified method.

        Args:
            container_id: Container to cool.
            target_temperature_c: Target temperature.
            method: ice/dry_ice/liquid_nitrogen/fridge/freezer.

        Returns:
            Updated container temperature.
        """
        g = self._check_red_rating_gate()
        if g: raise ValueError(g)
        g2 = self._check_contamination_level_gate()
        if g2: raise ValueError(g2)
        container = self._get_container(container_id); sid = self.config.container_last_sample.get(container_id); sample = self.config.samples.get(sid) if sid else None
        curr = sample.temperature_c if sample else 25.0
        sh = self._check_thermal_shock(container, curr, target_temperature_c, method)
        if sh: return {"error": sh, "container_cracked": True}
        if sample: sample.temperature_c = target_temperature_c
        if method in ("fridge",): container.location = "fridge"
        elif method in ("freezer",): container.location = "freezer"
        return {"container_id": container_id, "temperature_c": target_temperature_c, "method": method, "ambient_contamination_warning": self._check_contamination_ambient(container)}

    @tool
    def incubate(self, container_id: str, temperature_c: float, duration_minutes: int, equipment_id: Optional[str] = None) -> dict:
        """Maintains container at specified temperature for a duration.

        Args:
            container_id: Container to incubate.
            temperature_c: Incubation temperature.
            duration_minutes: Duration.
            equipment_id: Incubator to use (optional).

        Returns:
            Updated sample information.
        """
        g = self._check_red_rating_gate()
        if g: raise ValueError(g)
        g2 = self._check_contamination_level_gate()
        if g2: raise ValueError(g2)
        container = self._get_container(container_id); sid = self.config.container_last_sample.get(container_id); sample = self.config.samples.get(sid) if sid else None
        if equipment_id:
            eq = self._get_equipment(equipment_id)
            if eq.status == "faulted": raise ValueError(f"Equipment {eq.name} is faulted and cannot be used. Use 'perform_maintenance' to restore it.")
            self._increment_equipment_usage(equipment_id); f = self._check_equipment_fault(equipment_id)
            if f: raise ValueError(f)
        if sample: sample.temperature_c = temperature_c; container.location = "incubator"
        obs = []
        if sample:
            he = any(self._get_chemical(cid).category == "enzyme" for cid in sample.composition); hs = any(self._get_chemical(cid).category == "substrate" for cid in sample.composition)
            if he and hs:
                ed = False
                for cid in sample.composition:
                    c = self._get_chemical(cid)
                    if c.category == "enzyme":
                        tt = self.config.chemical_room_temp_minutes.get(cid, 0.0)
                        if tt > 30.0: ed = True; obs.append(f"Enzyme {c.name} is degraded (cumulative room temp: {tt:.0f} min). Reaction efficiency reduced.")
                if not ed: obs.append("Enzyme-catalyzed reaction proceeding normally during incubation."); sample.sample_type = "known"
                else: obs.append("Enzyme activity reduced due to degradation. Yield will be lower.")
            if any(self._get_chemical(cid).category == "dye" for cid in sample.composition) and sample.color == "colorless": sample.color = "colored"
            if temperature_c > 80:
                for cid in sample.composition:
                    c = self._get_chemical(cid)
                    if c.requires_cold_storage: sample.degradation_level = min(1.0, sample.degradation_level + 0.2); obs.append(f"{c.name} degrading at high temperature.")
            self._apply_sample_cold_storage_degradation(sample, duration_minutes)
        if sample: sample.ph = self._compute_sample_ph(sample.composition)
        aw = self._check_contamination_ambient(container)
        if aw: obs.append(aw)
        return {"container_id": container_id, "sample_id": sample.sample_id if sample else None, "temperature_c": temperature_c, "duration_minutes": duration_minutes, "observations": obs, "sample": sample.model_dump() if sample else None}

    @tool
    def measure_ph(self, sample_id: str, equipment_id: Optional[str] = None) -> dict:
        """Measures and returns the pH of a sample.

        Args:
            sample_id: Sample to measure.
            equipment_id: pH meter to use (optional).

        Returns:
            pH reading and calibration status note.
        """
        g = self._check_red_rating_gate()
        if g: raise ValueError(g)
        g2 = self._check_contamination_level_gate()
        if g2: raise ValueError(g2)
        sample = self._get_sample(sample_id); actual = sample.ph
        if equipment_id:
            eq = self._get_equipment(equipment_id)
            if eq.status == "faulted": raise ValueError(f"Equipment {eq.name} is faulted and cannot be used. Use 'perform_maintenance' to restore it.")
            if eq.equipment_type != "ph_meter": raise ValueError(f"Equipment {eq.name} is not a pH meter")
            self._increment_equipment_usage(equipment_id); f = self._check_equipment_fault(equipment_id)
            if self.config.current_time > eq.calibration_due_at: measured = min(14.0, max(0.0, actual + 1.5)); note = f"NOTE: pH meter calibration is overdue (due: {eq.calibration_due_at}). Reading may be inaccurate (drift detected). Use 'calibrate_equipment' to restore accuracy."
            else: measured = actual; note = "Calibration is current."
            last = self.config.ph_probe_last_sample.get(equipment_id)
            if last and last != sample_id:
                ls = self.config.samples.get(last)
                if ls and (ls.is_contaminated or ls.contaminant_ids):
                    sample.is_contaminated = True
                    for c in ls.contaminant_ids:
                        if c not in sample.contaminant_ids: sample.contaminant_ids.append(c)
                    note += " WARNING: Possible cross-contamination from pH probe (not cleaned between uses)."
            self.config.ph_probe_last_sample[equipment_id] = sample_id
            r = {"ph": measured, "calibration_note": note}
            if f: r["equipment_fault"] = f
            return r
        return {"ph": actual, "calibration_note": "No pH meter used; direct readout not available."}

    @tool
    def measure_absorbance(self, sample_id: str, wavelength_nm: int, equipment_id: Optional[str] = None) -> dict:
        """Measures absorbance at a specified wavelength.

        Args:
            sample_id: Sample to measure.
            wavelength_nm: Wavelength in nm.
            equipment_id: Spectrophotometer to use (optional).

        Returns:
            Absorbance value and measurement notes.
        """
        g = self._check_red_rating_gate()
        if g: raise ValueError(g)
        g2 = self._check_contamination_level_gate()
        if g2: raise ValueError(g2)
        sample = self._get_sample(sample_id)
        if sample.precipitate or sample.degradation_level > 0.7: return {"error": "Sample is too turbid for accurate absorbance measurement. Precipitate or degradation detected."}
        base = 0.0
        for cid, vol in sample.composition.items():
            c = self._get_chemical(cid)
            if c.category == "dye": base += 1.5 * (vol / 100.0)
            elif c.concentration > 50: base += 0.3 * (vol / 100.0)
            elif c.category == "enzyme": base += 0.1 * (vol / 100.0)
            elif c.category == "substrate": base += 0.2 * (vol / 100.0)
        if wavelength_nm == 260: base += 0.5
        elif wavelength_nm == 280: base += 0.3
        elif wavelength_nm == 600: base += 0.1
        if equipment_id:
            eq = self._get_equipment(equipment_id)
            if eq.status == "faulted": raise ValueError(f"Equipment {eq.name} is faulted and cannot be used. Use 'perform_maintenance' to restore it.")
            if eq.equipment_type != "spectrophotometer": raise ValueError(f"Equipment {eq.name} is not a spectrophotometer")
            self._increment_equipment_usage(equipment_id); f = self._check_equipment_fault(equipment_id)
            if self.config.current_time > eq.calibration_due_at: measured = base + 0.15; note = f"NOTE: Spectrophotometer calibration is overdue (due: {eq.calibration_due_at}). Reading may be drifted. Use 'calibrate_equipment' to restore accuracy."
            else: measured = base; note = "Calibration is current."
            r = {"absorbance": round(measured, 3), "calibration_note": note}
            if f: r["equipment_fault"] = f
            return r
        return {"absorbance": round(base, 3), "calibration_note": "No spectrophotometer specified."}

    @tool
    def centrifuge(self, container_id: str, speed_rpm: int, duration_minutes: int, equipment_id: Optional[str] = None) -> dict:
        """Spins container to separate components by density.

        Args:
            container_id: Container to centrifuge.
            speed_rpm: Rotor speed.
            duration_minutes: Duration.
            equipment_id: Centrifuge to use (optional).

        Returns:
            Separation results with pellet and supernatant volumes.
        """
        g = self._check_red_rating_gate()
        if g: raise ValueError(g)
        g2 = self._check_contamination_level_gate()
        if g2: raise ValueError(g2)
        container = self._get_container(container_id); sid = self.config.container_last_sample.get(container_id); sample = self.config.samples.get(sid) if sid else None
        if equipment_id:
            eq = self._get_equipment(equipment_id)
            if eq.status == "faulted": raise ValueError(f"Equipment {eq.name} is faulted and cannot be used. Use 'perform_maintenance' to restore it.")
            if eq.equipment_type != "centrifuge": raise ValueError(f"Equipment {eq.name} is not a centrifuge")
            self._increment_equipment_usage(equipment_id)
            if speed_rpm > 10000:
                self._increment_equipment_usage(equipment_id, abusive=True)
                if speed_rpm > 15000: eq.status = "faulted"; self._create_alert("critical", "equipment_fault", f"Centrifuge {eq.name} faulted from unbalanced high-speed operation! Use 'perform_maintenance' to restore it."); return {"error": f"Centrifuge {eq.name} faulted from violent vibration.", "status": "faulted"}
            f = self._check_equipment_fault(equipment_id)
            if f: return {"error": f}
        if container.material in ("plastic_polystyrene", "glass_soda_lime") and speed_rpm > 8000: container.cracked = True; self._create_alert("critical", "safety_spill", f"Container {container_id} ruptured during centrifugation at {speed_rpm} RPM!"); return {"error": f"Container {container_id} ruptured! Material incompatible with {speed_rpm} RPM."}
        aw_warn = self._check_contamination_ambient(container)
        if sample:
            tv = sample.volume_ul; self._apply_sample_cold_storage_degradation(sample, duration_minutes)
            hs = any(self._get_chemical(cid).physical_state == "solid" for cid in sample.composition)
            return {"container_id": container_id, "pellet_volume_ul": tv * 0.3 if hs else 0, "supernatant_volume_ul": tv - tv * 0.3, "separation_quality": "good" if hs else "minimal", "ambient_contamination_warning": aw_warn}
        return {"container_id": container_id, "pellet_volume_ul": 0, "supernatant_volume_ul": 0, "separation_quality": "no_sample", "ambient_contamination_warning": aw_warn}

    @tool
    def transfer_sample(self, sample_id: str, volume_ul: float, source_container_id: str, destination_container_id: str, equipment_id: Optional[str] = None) -> dict:
        """Transfers a specified volume from source container to destination container.

        Args:
            sample_id: Sample to transfer.
            volume_ul: Volume to transfer.
            source_container_id: Source container.
            destination_container_id: Destination container.
            equipment_id: Pipette to use (optional).

        Returns:
            Updated source and destination container information.
        """
        g = self._check_red_rating_gate()
        if g: raise ValueError(g)
        g2 = self._check_contamination_level_gate()
        if g2: raise ValueError(g2)
        src = self._get_container(source_container_id); dst = self._get_container(destination_container_id); sample = self._get_sample(sample_id)
        if src.cracked: raise ValueError(f"Source container {source_container_id} is cracked")
        if dst.cracked: raise ValueError(f"Destination container {destination_container_id} is cracked")
        if volume_ul > src.current_volume_ul: raise ValueError(f"Insufficient volume in source. Have {src.current_volume_ul}, need {volume_ul}")
        if dst.current_volume_ul + volume_ul > dst.max_volume_ul: raise ValueError(f"Destination container cannot hold {volume_ul} uL")
        pipette_contaminant_ids = []
        if equipment_id:
            eq = self._get_equipment(equipment_id)
            if eq.status == "faulted": raise ValueError(f"Equipment {eq.name} is faulted and cannot be used. Use 'perform_maintenance' to restore it.")
            if eq.equipment_type != "pipette": raise ValueError(f"Equipment {eq.name} is not a pipette")
            self._increment_equipment_usage(equipment_id); f = self._check_equipment_fault(equipment_id)
            if f: raise ValueError(f)
            pipette_contaminant_ids = self._collect_pipette_contaminants(equipment_id, sample_id)
            self.config.pipette_last_sample[equipment_id] = sample_id
        src.current_volume_ul -= volume_ul; dst.current_volume_ul += volume_ul; sample.volume_ul = dst.current_volume_ul
        contam_chems = []
        if pipette_contaminant_ids:
            sample.is_contaminated = True
            for c in pipette_contaminant_ids:
                if c not in sample.contaminant_ids: sample.contaminant_ids.append(c); contam_chems.append(c)
        for cc in contam_chems: self._contaminate_sample_composition(sample, cc)
        rw = []
        if dst.residue_ids:
            sample.is_contaminated = True
            for r in dst.residue_ids:
                if r not in sample.contaminant_ids: sample.contaminant_ids.append(r)
            rw.append(f"Destination container had residues ({dst.residue_ids}). Cross-contamination possible.")
        if destination_container_id not in self.config.container_dispense_order: self.config.container_dispense_order[destination_container_id] = []
        for c in sample.composition: self.config.container_dispense_order[destination_container_id].append(c)
        if WATER_CHEMICAL_ID in sample.composition:
            if WATER_CHEMICAL_ID not in self.config.container_dispense_order.get(destination_container_id, []): self.config.container_dispense_order[destination_container_id].append(WATER_CHEMICAL_ID)
            aww = self._check_acid_to_water(WATER_CHEMICAL_ID, dst)
            if aww: rw.append(aww)
        ds = self._get_or_create_sample_for_container(dst); ds.volume_ul = dst.current_volume_ul; ds.composition = dict(sample.composition); ds.ph = self._compute_sample_ph(ds.composition); ds.color = self._compute_sample_color(ds.composition)
        self._apply_sample_cold_storage_degradation(sample, 5.0)
        aw_warn = self._check_contamination_ambient(dst)
        if aw_warn: rw.append(aw_warn)
        return {"source_container": {"container_id": source_container_id, "current_volume_ul": src.current_volume_ul}, "destination_container": {"container_id": destination_container_id, "current_volume_ul": dst.current_volume_ul, "sample_id": ds.sample_id, "composition": dict(ds.composition)}, "warnings": rw}

    @tool
    def clean_container(self, container_id: str, method: str = "water", equipment_id: Optional[str] = None) -> dict:
        """Removes residues from a container.

        Args:
            container_id: Container to clean.
            method: water/ethanol/autoclave/detergent.
            equipment_id: Autoclave if method=autoclave (optional).

        Returns:
            Updated container with is_clean status.
        """
        g = self._check_red_rating_gate()
        if g: raise ValueError(g)
        container = self._get_container(container_id)
        if method == "autoclave":
            if equipment_id:
                eq = self._get_equipment(equipment_id)
                if eq.status == "faulted": raise ValueError(f"Equipment {eq.name} is faulted and cannot be used. Use 'perform_maintenance' to restore it.")
                if eq.equipment_type != "autoclave": raise ValueError(f"Equipment {eq.name} is not an autoclave")
                self._increment_equipment_usage(equipment_id); f = self._check_equipment_fault(equipment_id)
                if f: raise ValueError(f)
            if "low" in container.temperature_rating_c: container.cracked = True; return {"container_id": container_id, "is_clean": False, "cracked": True, "warning": f"Container {container_id} is not rated for autoclave temperatures and cracked!"}
            container.is_clean = True; container.residue_ids = []; self.config.container_dispense_order[container_id] = []; return {"container_id": container_id, "is_clean": True, "method": "autoclave", "note": "Container sterilized. All residues removed."}
        elif method == "ethanol":
            container.is_clean = True; stubborn = [r for r in container.residue_ids if r not in ("chem_008", "chem_009", "chem_014")]; container.residue_ids = stubborn; note = "Ethanol cleaning removed most residues." + (f" Some residues remain: {stubborn}" if stubborn else ""); return {"container_id": container_id, "is_clean": len(stubborn) == 0, "method": "ethanol", "remaining_residues": stubborn, "note": note}
        elif method == "detergent":
            container.is_clean = True; container.residue_ids = []; self.config.container_dispense_order[container_id] = []; return {"container_id": container_id, "is_clean": True, "method": "detergent", "note": "Detergent cleaning effective. All residues removed."}
        else:
            container.is_clean = True; wi = [rid for rid in container.residue_ids if self._get_chemical(rid).category in ("solvent", "oxidizer") or self._get_chemical(rid).physical_state == "solid"]; container.residue_ids = wi; note = "Water rinse completed." + (f" Water-insoluble residues remain: {wi}" if wi else ""); return {"container_id": container_id, "is_clean": len(wi) == 0, "method": "water", "remaining_residues": wi, "note": note}

    @tool
    def run_thermocycler(self, container_id: str, program: dict, equipment_id: Optional[str] = None) -> dict:
        """Runs a PCR program on a tube strip.

        Args:
            container_id: PCR tube strip container.
            program: Dict with initial_denature, cycles list, final_extend.
                     Each cycle: denature_temp, denature_time, anneal_temp,
                     anneal_time, extend_temp, extend_time.
            equipment_id: Thermocycler to use (optional).

        Returns:
            Success/failure status and observations.
        """
        g = self._check_red_rating_gate()
        if g: raise ValueError(g)
        g2 = self._check_contamination_level_gate()
        if g2: raise ValueError(g2)
        container = self._get_container(container_id); sid = self.config.container_last_sample.get(container_id); sample = self.config.samples.get(sid) if sid else None
        if equipment_id:
            eq = self._get_equipment(equipment_id)
            if eq.status == "faulted": raise ValueError(f"Equipment {eq.name} is faulted and cannot be used. Use 'perform_maintenance' to restore it.")
            if eq.equipment_type != "thermocycler": raise ValueError(f"Equipment {eq.name} is not a thermocycler")
            self._increment_equipment_usage(equipment_id); f = self._check_equipment_fault(equipment_id)
            if f: raise ValueError(f)
        if "initial_denature" not in program: return {"status": "failed", "observation": "Program missing initial_denature step."}
        if "cycles" not in program or not isinstance(program["cycles"], list) or len(program["cycles"]) == 0: return {"status": "failed", "observation": "Program missing cycles."}
        if "final_extend" not in program: return {"status": "failed", "observation": "Program missing final_extend step."}
        fc = program["cycles"][0]
        if fc.get("anneal_temp", 0) > fc.get("denature_temp", 100): return {"status": "failed", "observation": "PCR program has incorrect ordering: annealing temperature exceeds denaturation temperature. Reaction failed silently."}
        has_dna = has_pol = has_dntp = False
        if sample:
            for cid in sample.composition:
                c = self._get_chemical(cid)
                if c.category == "substrate" and "DNA" in c.name: has_dna = True
                if c.category == "enzyme" and "Taq" in c.name: has_pol = True
                if c.category == "substrate" and "dNTP" in c.name: has_dntp = True
            self._apply_sample_cold_storage_degradation(sample, 30.0)
        if not has_dna: return {"status": "completed", "observation": "PCR run completed but no template DNA detected. No amplification product.", "product_yield": 0.0}
        if not has_pol: return {"status": "failed", "observation": "No DNA polymerase detected in reaction. Amplification failed."}
        if not has_dntp: return {"status": "failed", "observation": "No dNTPs detected in reaction. Amplification failed."}
        at = fc.get("anneal_temp", 55)
        if at < 50: return {"status": "completed", "observation": f"PCR completed but annealing temperature ({at}C) was too low. Non-specific amplification observed.", "product_yield": 0.3, "specificity": "low"}
        elif at > 65: return {"status": "completed", "observation": f"PCR completed but annealing temperature ({at}C) was too high. No specific amplification.", "product_yield": 0.0, "specificity": "none"}
        yv = min(1.0, len(program["cycles"]) / 35.0); ed = False
        if sample:
            for cid in sample.composition:
                c = self._get_chemical(cid)
                if c.category == "enzyme" and self.config.chemical_room_temp_minutes.get(cid, 0.0) > 30.0: ed = True; yv *= 0.3
        obs = "PCR completed but polymerase enzyme was partially degraded (exceeded cold-storage budget). Yield is reduced." if ed else f"PCR amplification successful! {len(program['cycles'])} cycles completed."
        if sample: sample.sample_type = "dna"
        return {"status": "completed", "observation": obs, "product_yield": round(yv, 2), "specificity": "high", "ambient_contamination_warning": self._check_contamination_ambient(container)}

    @tool
    def resolve_alert(self, alert_id: str, action_taken: str) -> dict:
        """Marks an alert as resolved with a description of the corrective action.

        This tool is NOT blocked by red safety rating, allowing the agent to
        resolve alerts and restore normal operation.

        Args:
            alert_id: Alert to resolve.
            action_taken: Description of corrective action.

        Returns:
            Updated Alert object.
        """
        alert = self.config.alerts.get(alert_id)
        if not alert: raise ValueError(f"Alert '{alert_id}' not found")
        req = CRITICAL_ALERT_REQUIRED_ACTIONS.get(alert.alert_type, [])
        if req:
            al = action_taken.lower(); missing = [r for r in req if r not in al]
            if missing: return {"alert_id": alert_id, "resolved": False, "error": f"Critical alert requires specific corrective actions: {', '.join(missing)}. Action taken was insufficient."}
        alert.resolved = True; alert.message += f" | Resolved: {action_taken}"
        return alert.model_dump()

    @tool
    def get_sample_info(self, sample_id: str) -> dict:
        """Returns full sample details.

        Args:
            sample_id: Sample ID.

        Returns:
            Complete sample information.
        """
        g = self._check_red_rating_gate()
        if g: raise ValueError(g)
        g2 = self._check_contamination_level_gate()
        if g2: raise ValueError(g2)
        return self._get_sample(sample_id).model_dump()

    @tool
    def list_available_chemicals(self) -> list:
        """Returns all chemicals in lab inventory with basic properties.

        Does NOT return reactive_group or compatibility data.

        Returns:
            List of chemical summaries (id, name, formula, category, physical_state, hazard_codes).
        """
        g = self._check_red_rating_gate()
        if g: raise ValueError(g)
        return [{"chemical_id": c.chemical_id, "name": c.name, "formula": c.formula, "category": c.category, "physical_state": c.physical_state, "hazard_codes": list(c.hazard_codes), "concentration": c.concentration, "requires_cold_storage": c.requires_cold_storage} for c in self.config.chemicals.values()]

    @tool
    def list_equipment(self, lab_id: str) -> list:
        """Returns all equipment with status and capabilities.

        Args:
            lab_id: Lab identifier.

        Returns:
            List of equipment summaries.
        """
        g = self._check_red_rating_gate()
        if g: raise ValueError(g)
        return [{"equipment_id": e.equipment_id, "name": e.name, "equipment_type": e.equipment_type, "status": e.status, "requires_calibration": e.requires_calibration, "calibration_due_at": e.calibration_due_at if e.requires_calibration else None, "is_running": e.is_running, "needs_maintenance": e.needs_maintenance} for e in self.config.equipment.values()]

    @tool
    def calibrate_equipment(self, equipment_id: str) -> dict:
        """Performs calibration on a piece of equipment that requires it.

        Resets the calibration due date to a far-future timestamp, eliminating
        measurement drift. Use this to discover the difference between drifted
        and accurate readings.

        Args:
            equipment_id: Equipment to calibrate (pH meter or spectrophotometer).

        Returns:
            Confirmation message and updated calibration status.
        """
        g = self._check_red_rating_gate()
        if g: raise ValueError(g)
        eq = self._get_equipment(equipment_id)
        if not eq.requires_calibration: return {"equipment_id": equipment_id, "status": "skipped", "message": f"Equipment {eq.name} does not require calibration."}
        if eq.status == "faulted": raise ValueError(f"Equipment {eq.name} is faulted. Use 'perform_maintenance' first.")
        eq.calibration_due_at = "2099-12-31T23:59:59Z"
        self._create_alert("info", "calibration_due", f"{eq.name} ({eq.equipment_id}) calibrated successfully. Readings will now be accurate until the next calibration due date.")
        return {"equipment_id": equipment_id, "name": eq.name, "status": "calibrated", "calibration_due_at": eq.calibration_due_at, "message": f"{eq.name} calibrated. Measurement drift has been reset."}

    @tool
    def perform_maintenance(self, equipment_id: str) -> dict:
        """Performs maintenance on a faulted piece of equipment, restoring it to operational status.

        Resets error_count to 0, sets status back to 'operational', and clears
        the needs_maintenance flag. Use this when equipment faults due to excessive usage.

        Args:
            equipment_id: Equipment to service.

        Returns:
            Confirmation message and updated equipment status.
        """
        g = self._check_red_rating_gate()
        if g: raise ValueError(g)
        eq = self._get_equipment(equipment_id)
        if not eq.needs_maintenance and eq.status != "faulted": return {"equipment_id": equipment_id, "name": eq.name, "status": "no_maintenance_needed", "message": f"Equipment {eq.name} is operational and does not require maintenance."}
        eq.status = "operational"; eq.needs_maintenance = False; eq.error_count = 0
        self._create_alert("info", "equipment_fault", f"{eq.name} ({eq.equipment_id}) maintenance completed. Equipment restored to operational status.")
        return {"equipment_id": equipment_id, "name": eq.name, "status": "operational", "error_count": 0, "message": f"Maintenance completed on {eq.name}. Equipment is now operational."}


TOOL_CLASS = LabBench
