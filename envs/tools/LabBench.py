from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Union
from datetime import datetime, timedelta

from src.utils.decorator import tool

# ======================================================================
# Database Schema — Pydantic v2 Models
# ======================================================================

class Chemical(BaseModel):
    """A chemical reagent available in the lab inventory."""
    chemical_id: str = Field(..., description="Unique chemical ID, prefix 'chem_'")
    name: str = Field(..., description="Chemical name (e.g., 'Hydrochloric Acid')")
    formula: str = Field(..., description="Chemical formula (e.g., 'HCl')")
    category: str = Field(..., description="acid/base/solvent/oxidizer/reducer/catalyst/buffer/dye/enzyme/substrate")
    reactive_group: str = Field(..., description="Hidden from list_available_chemicals. One of G1-G12.")
    physical_state: str = Field(..., description="solid/liquid/gas")
    hazard_codes: List[str] = Field(default=[], description="e.g. ['corrosive', 'flammable']")
    concentration: float = Field(default=100.0, ge=0.0, le=100.0, description="Concentration percentage")
    is_volatile: bool = Field(default=False, description="Whether chemical produces fumes")
    requires_cold_storage: bool = Field(default=False, description="If true, degrades when kept at room temperature")
    degradation_level: float = Field(default=0.0, ge=0.0, le=1.0, description="0.0-1.0, increases with room-temperature use")
    max_stable_temp_c: float = Field(default=100.0, description="Above this temperature the chemical decomposes")
    current_stock_ul: float = Field(default=100000.0, ge=0.0, description="Remaining volume in stock")


class Container(BaseModel):
    """A container for holding samples and chemicals."""
    container_id: str = Field(..., description="Unique container ID, prefix 'cnt_'")
    type: str = Field(..., description="beaker/flask/test_tube/vial/microcentrifuge_tube/well_plate")
    material: str = Field(..., description="glass_borosilicate/glass_soda_lime/plastic_polypropylene/plastic_polystyrene/ptfe/ceramic")
    max_volume_ul: float = Field(..., gt=0, description="Maximum capacity")
    current_volume_ul: float = Field(default=0.0, ge=0.0, description="Current fill level")
    is_clean: bool = Field(default=True, description="Whether container is free of residues")
    residue_ids: List[str] = Field(default=[], description="IDs of chemicals from previous use")
    temperature_rating: str = Field(default="medium", description="low/medium/high/autoclavable")
    is_lidded: bool = Field(default=False, description="Whether a lid is on")
    is_sterile: bool = Field(default=False, description="Whether container is sterile")
    cracked: bool = Field(default=False, description="True if container is fractured")
    location: str = Field(default="bench", description="bench/fume_hood/incubator/fridge/freezer/centrifuge")


class Equipment(BaseModel):
    """Lab equipment with calibration and maintenance tracking."""
    equipment_id: str = Field(..., description="Unique equipment ID, prefix 'eq_'")
    name: str = Field(..., description="Equipment name")
    equipment_type: str = Field(..., description="pipette/centrifuge/thermocycler/spectrophotometer/incubator/ph_meter/hotplate/autoclave")
    status: str = Field(default="operational", description="operational/faulted/maintenance")
    requires_calibration: bool = Field(default=True, description="Whether equipment needs periodic calibration")
    last_calibrated_at: Optional[str] = Field(default=None, description="ISO 8601 timestamp of last calibration")
    calibration_due_at: Optional[str] = Field(default=None, description="ISO 8601 timestamp when calibration expires")
    error_count: int = Field(default=0, ge=0, description="Hidden from tool output. Increments on each use, plus extra for misuse")
    needs_maintenance: bool = Field(default=False, description="Set to true after threshold reached")
    last_used_sample_id: Optional[str] = Field(default=None, description="Hidden: tracks last sample used for cross-contamination detection")
    temp_range_c: str = Field(default="-20-200", description="Safe temperature range")
    max_rpm: Optional[int] = Field(default=None, description="For centrifuges")


class Sample(BaseModel):
    """A biological or chemical sample under investigation."""
    sample_id: str = Field(..., description="Unique sample ID, prefix 'smp_'")
    name: str = Field(..., description="Sample name")
    volume_ul: float = Field(..., ge=0.0, description="Current volume in microliters")
    container_id: Optional[str] = Field(default=None, description="ID of container holding this sample")
    is_contaminated: bool = Field(default=False, description="True if cross-contamination detected")
    contaminant_ids: List[str] = Field(default=[], description="IDs of contaminants")
    degradation_level: float = Field(default=0.0, ge=0.0, le=1.0, description="0.0-1.0 for biological samples")
    temperature_c: float = Field(default=25.0, description="Current temperature")
    ph: float = Field(default=7.0, ge=0.0, le=14.0, description="Current pH")
    color: str = Field(default="colorless", description="Observable color")
    precipitate: bool = Field(default=False, description="Whether precipitate is present")
    gas_production: bool = Field(default=False, description="Whether gas is being produced")
    is_reactive: bool = Field(default=False, description="True if an exothermic reaction is in progress")
    reaction_temp_c: Optional[float] = Field(default=None, description="Temperature reached during active reaction")
    composition: Dict[str, float] = Field(default={}, description="Mapping of chemical_id to volume in ul")


class Experiment(BaseModel):
    """An experiment tracking operations and outcomes."""
    experiment_id: str = Field(..., description="Unique experiment ID, prefix 'exp_'")
    name: str = Field(..., description="Experiment name")
    status: str = Field(default="planned", description="planned/in_progress/completed/failed/aborted")
    steps: List[dict] = Field(default=[], description="Record of operations performed")
    results: dict = Field(default={}, description="Observations and outcomes")
    conclusion: str = Field(default="", description="Scientist's interpretation of results")
    lab_id: str = Field(..., description="Reference to laboratory")
    objective: str = Field(default="", description="What the agent seeks to discover")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")


class Alert(BaseModel):
    """A safety or operational alert that requires resolution."""
    alert_id: str = Field(..., description="Unique alert ID, prefix 'alt_'")
    severity: str = Field(..., description="info/warning/critical")
    alert_type: str = Field(..., description="safety_spill/toxic_gas/fire/equipment_fault/contamination/degradation/calibration_due/incompatible_mix")
    message: str = Field(..., description="Observable description")
    experiment_id: Optional[str] = Field(default=None, description="Related experiment ID")
    chemical_ids: List[str] = Field(default=[], description="Related chemical IDs")
    resolved: bool = Field(default=False, description="Whether alert has been addressed")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")


class Laboratory(BaseModel):
    """A molecular biology research laboratory."""
    lab_id: str = Field(..., description="Unique lab identifier, prefix 'lab_'")
    name: str = Field(..., description="Lab name")
    safety_rating: str = Field(default="green", description="green/yellow/red")
    contamination_level: float = Field(default=0.0, ge=0.0, le=100.0, description="0.0-100.0 cumulative contamination")
    is_ventilated: bool = Field(default=True, description="Whether fume hood is operational")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp")
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current simulation time")


class LabBenchConfig(BaseModel):
    """Top-level configuration holding the full lab state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current simulation time")
    labs: Dict[str, Laboratory] = Field(default={}, description="Laboratories keyed by lab_id")
    chemicals: Dict[str, Chemical] = Field(default={}, description="Chemicals keyed by chemical_id")
    samples: Dict[str, Sample] = Field(default={}, description="Samples keyed by sample_id")
    containers: Dict[str, Container] = Field(default={}, description="Containers keyed by container_id")
    equipment: Dict[str, Equipment] = Field(default={}, description="Equipment keyed by equipment_id")
    experiments: Dict[str, Experiment] = Field(default={}, description="Experiments keyed by experiment_id")
    alerts: Dict[str, Alert] = Field(default={}, description="Alerts keyed by alert_id")
    alert_counter: int = Field(default=0, ge=0, description="Counter for generating alert IDs")
    experiment_counter: int = Field(default=0, ge=0, description="Counter for generating experiment IDs")
    sample_counter: int = Field(default=0, ge=0, description="Counter for generating sample IDs")
    container_counter: int = Field(default=8, ge=0, description="Counter for generating container IDs (starts after seeded ones)")
    chemical_degradation_tracker: Dict[str, float] = Field(default={}, description="Tracks cumulative room-temperature time for cold-storage chemicals")
    equipment_last_used: Dict[str, Optional[str]] = Field(default={}, description="Tracks last sample/container used per equipment for contamination")

    # Compatibility matrix: reactive_group -> reactive_group -> (reaction_type, severity, observable)
    _compatibility: dict = {
        ("G1", "G3"): ("neutralization", "mild", "solution warmed significantly, no gas produced"),
        ("G1", "G4"): ("neutralization", "mild", "mild heat observed"),
        ("G1", "G7"): ("fire", "critical", "violent reaction, flames observed"),
        ("G1", "G5"): ("toxic_gas", "critical", "brown toxic gas (NO₂) produced"),
        ("G2", "G3"): ("neutralization", "info", "slight warmth"),
        ("G3", "G7"): ("heat", "info", "mild heat"),
        ("G5", "G6"): ("fire", "critical", "violent fire and explosion"),
        ("G5", "G7"): ("fire", "critical", "fire erupts immediately"),
        ("G5", "G8"): ("toxic_gas", "warning", "toxic gas produced"),
        ("G5", "G10"): ("fire", "warning", "heat and possible fire"),
        ("G7", "G8"): ("safe", "info", "no visible reaction"),
        ("G9", "G12"): ("explosion", "critical", "vigorous reaction, hydrogen gas produced, container breached"),
        ("G11", "G7"): ("denature", "warning", "enzyme denatures, solution becomes cloudy"),
        ("G1", "G2"): ("safe", "info", "no visible reaction"),
        ("G2", "G4"): ("safe", "info", "no visible reaction"),
        ("G3", "G4"): ("safe", "info", "no visible reaction"),
        ("G6", "G7"): ("safe", "info", "no visible reaction"),
        ("G6", "G8"): ("safe", "info", "no visible reaction"),
        ("G11", "G12"): ("safe", "info", "no visible reaction"),
        ("G12", "G12"): ("safe", "info", "no visible reaction"),
        ("G11", "G1"): ("denature", "warning", "enzyme denatures in acidic conditions"),
        ("G11", "G3"): ("denature", "warning", "enzyme denatures in basic conditions"),
    }

    # Container material incompatibilities: material -> set of chemical_ids that attack it
    _material_attacks: dict = {
        "glass_borosilicate": set(),
        "glass_soda_lime": set(),
        "plastic_polypropylene": {"chem_002", "chem_016"},
        "plastic_polystyrene": {"chem_014", "chem_016", "chem_001", "chem_002", "chem_003"},
        "ptfe": set(),
        "ceramic": set(),
    }

    # Corrective actions required for alert types
    _required_actions: dict = {
        "safety_spill": ["wipe down contaminated area"],
        "toxic_gas": ["activate emergency vent", "evacuate area"],
        "fire": ["use fire extinguisher", "activate emergency vent"],
        "equipment_fault": ["submit maintenance request"],
        "contamination": ["clean all affected containers"],
        "degradation": ["return reagent to cold storage"],
        "calibration_due": ["perform calibration procedure"],
        "incompatible_mix": ["neutralize and dispose of mixture safely"],
    }

    # Equipment error thresholds
    _equipment_error_thresholds: dict = {
        "pipette": 50,
        "centrifuge": 200,
        "thermocycler": 100,
        "spectrophotometer": 100,
        "incubator": 200,
        "ph_meter": 100,
        "hotplate": 100,
        "autoclave": 10,
    }

    # Temperature rating limits (hidden)
    _temp_rating_limits: dict = {
        "low": (0, 100),
        "medium": (-20, 200),
        "high": (-200, 500),
        "autoclavable": (-200, 500),
    }

    # Strong acids for reaction order sensitivity
    _strong_acids: set = {"chem_001", "chem_002", "chem_003"}  # HCl, H2SO4, HNO3

    # Calibration offsets
    _ph_offset: float = 0.5  # uncalibrated pH meter reads +0.5
    _spec_offset: float = 0.2  # uncalibrated spec reads +0.2


DATABASE_SCHEMA = [Chemical, Container, Equipment, Sample, Experiment, Alert, Laboratory, LabBenchConfig]


# ======================================================================
# Environment Class — LabBench
# ======================================================================

class LabBench:
    """A molecular biology research laboratory simulation.

    The agent discovers hidden chemical compatibility rules, reaction order
    sensitivity, container material constraints, calibration drift,
    cross-contamination, and cumulative safety/equipment budgets through
    hands-on experimentation.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = LabBenchConfig(**config)
        self._seed_initial_data()

    def _time_advance(self, minutes: int = 0):
        """Advance the simulation time by a number of minutes."""
        current = datetime.fromisoformat(self.config.current_time)
        new_time = current + timedelta(minutes=minutes)
        self.config.current_time = new_time.isoformat()

    def _now(self) -> datetime:
        """Return current time as datetime."""
        return datetime.fromisoformat(self.config.current_time)

    def _seed_initial_data(self):
        """Seed default data if no labs exist."""
        if not self.config.labs:
            self._create_default_lab()
        if not self.config.chemicals:
            self._seed_chemicals()
        if not self.config.containers:
            self._seed_containers()
        if not self.config.equipment:
            self._seed_equipment()

    def _create_default_lab(self):
        """Create a default laboratory."""
        lab = Laboratory(
            lab_id="lab_001",
            name="Main Research Laboratory",
            safety_rating="green",
            contamination_level=0.0,
            is_ventilated=True,
            created_at=self.config.current_time,
            current_time=self.config.current_time,
        )
        self.config.labs["lab_001"] = lab

    def _seed_chemicals(self):
        """Seed the chemical catalog with 22 entries from the reference data."""
        chemicals_data = [
            ("chem_001", "Hydrochloric Acid", "HCl", "acid", "G1", "liquid", ["corrosive"], 37.0, False, False, 60.0),
            ("chem_002", "Sulfuric Acid", "H₂SO₄", "acid", "G1", "liquid", ["corrosive"], 98.0, False, False, 200.0),
            ("chem_003", "Nitric Acid", "HNO₃", "acid", "G1", "liquid", ["corrosive", "oxidizer"], 70.0, True, False, 80.0),
            ("chem_004", "Acetic Acid", "CH₃COOH", "acid", "G2", "liquid", ["corrosive", "flammable"], 100.0, True, False, 40.0),
            ("chem_005", "Citric Acid", "C₆H₈O₇", "acid", "G2", "solid", ["irritant"], 100.0, False, False, 150.0),
            ("chem_006", "Sodium Hydroxide", "NaOH", "base", "G3", "solid", ["corrosive"], 100.0, False, False, 300.0),
            ("chem_007", "Potassium Hydroxide", "KOH", "base", "G3", "solid", ["corrosive"], 100.0, False, False, 300.0),
            ("chem_008", "Ammonia Solution", "NH₃(aq)", "base", "G4", "liquid", ["corrosive", "toxic"], 25.0, True, False, 30.0),
            ("chem_009", "Sodium Bicarbonate", "NaHCO₃", "base", "G4", "solid", ["irritant"], 100.0, False, False, 50.0),
            ("chem_010", "Hydrogen Peroxide", "H₂O₂", "oxidizer", "G5", "liquid", ["oxidizer", "corrosive"], 30.0, False, True, 60.0),
            ("chem_011", "Potassium Permanganate", "KMnO₄", "oxidizer", "G5", "solid", ["oxidizer", "corrosive"], 100.0, False, False, 200.0),
            ("chem_012", "Sodium Borohydride", "NaBH₄", "reducer", "G6", "solid", ["water_reactive"], 100.0, False, False, 100.0),
            ("chem_013", "Ethanol", "C₂H₅OH", "solvent", "G7", "liquid", ["flammable"], 95.0, True, False, 30.0),
            ("chem_014", "Acetone", "C₃H₆O", "solvent", "G7", "liquid", ["flammable"], 100.0, True, False, 25.0),
            ("chem_015", "Methanol", "CH₃OH", "solvent", "G7", "liquid", ["flammable", "toxic"], 100.0, True, False, 20.0),
            ("chem_016", "Chloroform", "CHCl₃", "solvent", "G8", "liquid", ["toxic", "carcinogen"], 100.0, True, False, 30.0),
            ("chem_017", "Sodium Metal", "Na", "water-reactive", "G9", "solid", ["water_reactive", "corrosive"], 100.0, False, False, 100.0),
            ("chem_018", "Lysozyme", "", "enzyme", "G11", "solid", [], 100.0, False, True, 40.0),
            ("chem_019", "Taq Polymerase", "", "enzyme", "G11", "liquid", [], 1.0, False, True, 95.0),
            ("chem_020", "Tris-HCl Buffer (pH 8.0)", "", "buffer", "G12", "liquid", [], 100.0, False, False, 60.0),
            ("chem_021", "PBS Buffer (pH 7.4)", "", "buffer", "G12", "liquid", [], 100.0, False, False, 40.0),
            ("chem_022", "Distilled Water", "H₂O", "buffer", "G12", "liquid", [], 100.0, False, False, 100.0),
        ]
        for cid, name, formula, cat, rg, state, hazards, conc, is_vol, cold_storage, max_temp in chemicals_data:
            stock = 50000.0 if state == "liquid" else 10000.0
            self.config.chemicals[cid] = Chemical(
                chemical_id=cid,
                name=name,
                formula=formula,
                category=cat,
                reactive_group=rg,
                physical_state=state,
                hazard_codes=hazards,
                concentration=conc,
                is_volatile=is_vol,
                requires_cold_storage=cold_storage,
                max_stable_temp_c=max_temp,
                current_stock_ul=stock,
            )

    def _seed_containers(self):
        """Seed the container catalog."""
        containers_data = [
            ("cnt_standard", "beaker", "glass_borosilicate", 50000, "high"),
            ("cnt_erlenmeyer", "flask", "glass_borosilicate", 250000, "high"),
            ("cnt_test_tube", "test_tube", "glass_soda_lime", 15000, "low"),
            ("cnt_microtube", "microcentrifuge_tube", "plastic_polypropylene", 2000, "medium"),
            ("cnt_cuvette", "vial", "plastic_polystyrene", 3000, "low"),
            ("cnt_ptfe_vial", "vial", "ptfe", 5000, "high"),
            ("cnt_ceramic", "beaker", "ceramic", 100000, "high"),
            ("cnt_well_plate", "well_plate", "plastic_polystyrene", 300, "low"),
        ]
        for cid, ctype, mat, maxvol, temprating in containers_data:
            self.config.containers[cid] = Container(
                container_id=cid,
                type=ctype,
                material=mat,
                max_volume_ul=maxvol,
                temperature_rating=temprating,
                current_volume_ul=0,
            )

    def _seed_equipment(self):
        """Seed the equipment catalog, including a pH meter."""
        equipment_data = [
            ("eq_p1000", "P1000 Pipette", "pipette", True, None),
            ("eq_p200", "P200 Pipette", "pipette", True, None),
            ("eq_centrifuge", "Microcentrifuge", "centrifuge", True, 15000),
            ("eq_thermocycler", "PCR Thermocycler", "thermocycler", True, None),
            ("eq_spec", "Spectrophotometer", "spectrophotometer", True, None),
            ("eq_incubator", "Bacterial Incubator", "incubator", False, None),
            ("eq_fridge", "Refrigerator", "incubator", False, None),
            ("eq_autoclave", "Steam Autoclave", "autoclave", True, None),
            ("eq_ph_meter", "pH Meter", "ph_meter", True, None),
        ]
        for eid, name, etype, cal, maxrpm in equipment_data:
            self.config.equipment[eid] = Equipment(
                equipment_id=eid,
                name=name,
                equipment_type=etype,
                requires_calibration=cal,
                last_calibrated_at=self.config.current_time if not cal else None,
                # Start with calibration due soon (10 min) so drift is observable early
                calibration_due_at=self._future_iso(10) if cal else None,
                max_rpm=maxrpm,
            )

    def _future_iso(self, minutes_from_now: int) -> str:
        """Return an ISO timestamp minutes from now."""
        now = self._now()
        future = now + timedelta(minutes=minutes_from_now)
        return future.isoformat()

    def _increment_equipment_error(self, equipment_id: str, extra: int = 0):
        """Increment error count for equipment and check for fault."""
        eq = self.config.equipment.get(equipment_id)
        if not eq:
            return
        eq.error_count += 1 + extra
        threshold = self.config._equipment_error_thresholds.get(eq.equipment_type, 50)
        if eq.error_count >= threshold and eq.status == "operational":
            eq.status = "faulted"
            eq.needs_maintenance = True
            self._create_alert("warning", "equipment_fault", f"{eq.name} has faulted after {eq.error_count} uses. Maintenance required.", equipment_id=equipment_id)

    def _create_alert(self, severity: str, alert_type: str, message: str,
                      experiment_id: Optional[str] = None,
                      chemical_ids: Optional[List[str]] = None,
                      equipment_id: Optional[str] = None):
        """Create a new alert."""
        self.config.alert_counter += 1
        alert_id = f"alt_{self.config.alert_counter:04d}"
        alert = Alert(
            alert_id=alert_id,
            severity=severity,
            alert_type=alert_type,
            message=message,
            experiment_id=experiment_id,
            chemical_ids=chemical_ids or [],
            created_at=self.config.current_time,
        )
        self.config.alerts[alert_id] = alert

        # Update safety rating
        if severity == "critical":
            self._degrade_safety_rating()
        elif severity == "warning":
            warning_count = sum(1 for a in self.config.alerts.values()
                               if a.severity == "warning" and not a.resolved)
            if warning_count >= 3:
                self._degrade_safety_rating()

        # Update contamination level
        if alert_type in ("safety_spill", "toxic_gas", "fire", "incompatible_mix"):
            self._increase_contamination(alert_type)

        return alert

    def _degrade_safety_rating(self):
        """Degrade the lab safety rating."""
        for lab in self.config.labs.values():
            if lab.safety_rating == "green":
                lab.safety_rating = "yellow"
            elif lab.safety_rating == "yellow":
                lab.safety_rating = "red"
            critical_count = sum(1 for a in self.config.alerts.values()
                                if a.severity == "critical")
            if critical_count >= 3 and lab.safety_rating == "yellow":
                lab.safety_rating = "red"

    def _increase_contamination(self, alert_type: str):
        """Increase lab contamination level based on incident type."""
        increments = {
            "safety_spill": 5.0,
            "toxic_gas": 10.0,
            "fire": 15.0,
            "incompatible_mix": 3.0,
        }
        for lab in self.config.labs.values():
            lab.contamination_level = min(100.0,
                lab.contamination_level + increments.get(alert_type, 5.0))

    def _check_contamination_effects(self) -> Optional[str]:
        """Check if contamination level causes additional effects."""
        for lab in self.config.labs.values():
            if lab.contamination_level >= 90:
                return "Lab contamination extreme: experiments may produce spurious results."
            if lab.contamination_level >= 60:
                return "Lab contamination critical: sterile work no longer possible."
            if lab.contamination_level >= 30:
                return "Lab contamination warning: airborne particulates detected."
        return None

    def _check_safety_delays(self) -> int:
        """Check if safety rating causes operational delays."""
        for lab in self.config.labs.values():
            if lab.safety_rating == "red":
                return 5  # 5-minute delay per operation
            if lab.safety_rating == "yellow" and not lab.is_ventilated:
                return 2
        return 0

    def _check_reaction(self, composition: Dict[str, float], order: List[str]) -> Optional[dict]:
        """Check for chemical reactions between components based on compatibility matrix.

        Args:
            composition: dict of chemical_id -> volume_ul
            order: list of chemical_ids in order they were added (for order sensitivity)

        Returns:
            dict with reaction details or None
        """
        if len(composition) < 2:
            return None

        chem_ids = list(composition.keys())

        # R2: Check acid-to-water order sensitivity
        water_ids = [cid for cid in chem_ids if self.config.chemicals[cid].name == "Distilled Water"]
        acid_ids = [cid for cid in chem_ids if cid in self.config._strong_acids]

        for acid_id in acid_ids:
            for water_id in water_ids:
                acid_idx = order.index(acid_id) if acid_id in order else -1
                water_idx = order.index(water_id) if water_id in order else -1
                if acid_idx >= 0 and water_idx >= 0 and water_idx > acid_idx:
                    return {
                        "reaction": "spattering",
                        "severity": "critical",
                        "message": "Violent spattering! Water added to concentrated acid causes exothermic splashing. Sample volume reduced by 15%.",
                        "volume_loss_factor": 0.15,
                        "alert_type": "safety_spill",
                        "alert_severity": "warning",
                    }

        # Check all binary pairs
        for i in range(len(chem_ids)):
            for j in range(i + 1, len(chem_ids)):
                cid1, cid2 = chem_ids[i], chem_ids[j]
                chem1 = self.config.chemicals.get(cid1)
                chem2 = self.config.chemicals.get(cid2)
                if not chem1 or not chem2:
                    continue

                rg1, rg2 = chem1.reactive_group, chem2.reactive_group
                pair = (rg1, rg2)
                if pair not in self.config._compatibility:
                    pair = (rg2, rg1)
                if pair not in self.config._compatibility:
                    continue

                rxn_type, severity, observable = self.config._compatibility[pair]

                if rxn_type == "safe":
                    continue

                return {
                    "reaction": rxn_type,
                    "severity": severity,
                    "message": observable,
                    "type": rxn_type,
                    "alert_type": self._rxn_to_alert_type(rxn_type),
                    "alert_severity": "critical" if severity == "critical" else "warning",
                    "incompatible_pair": (cid1, cid2),
                }

        return None

    def _rxn_to_alert_type(self, rxn_type: str) -> str:
        """Map reaction type to alert type."""
        mapping = {
            "fire": "fire",
            "toxic_gas": "toxic_gas",
            "explosion": "fire",
            "neutralization": "incompatible_mix",
            "heat": "incompatible_mix",
            "denature": "incompatible_mix",
            "spattering": "safety_spill",
        }
        return mapping.get(rxn_type, "incompatible_mix")

    def _handle_reaction(self, sample: Sample, reaction: dict, container: Container) -> dict:
        """Apply reaction effects to sample and container."""
        result = {
            "reaction_detected": True,
            "message": reaction["message"],
        }

        if "volume_loss_factor" in reaction:
            loss = sample.volume_ul * reaction["volume_loss_factor"]
            sample.volume_ul -= loss
            container.current_volume_ul = sample.volume_ul
            result["volume_lost_ul"] = loss

        rxn_type = reaction.get("reaction", "")
        if rxn_type == "fire":
            sample.color = "blackened"
            sample.is_reactive = True
            sample.reaction_temp_c = 500.0
            sample.temperature_c = 500.0
            if container.material in ("glass_soda_lime", "plastic_polystyrene"):
                container.cracked = True
            self._create_alert(
                "critical", "fire",
                f"Fire observed in {container.container_id}! Reaction between incompatible chemicals.",
                chemical_ids=list(sample.composition.keys()),
            )
        elif rxn_type == "toxic_gas":
            sample.gas_production = True
            sample.color = "brownish"
            self._create_alert(
                "critical", "toxic_gas",
                f"Toxic gas released from {container.container_id}!",
                chemical_ids=list(sample.composition.keys()),
            )
        elif rxn_type == "neutralization":
            sample.ph = 7.0
            sample.color = "colorless"
            sample.is_reactive = True
            sample.reaction_temp_c = 40.0
            sample.temperature_c += 15.0
            result["ph"] = 7.0
        elif rxn_type == "heat":
            sample.is_reactive = True
            sample.reaction_temp_c = 50.0
            sample.temperature_c += 20.0
        elif rxn_type == "denature":
            sample.color = "cloudy"
            sample.precipitate = True
            sample.degradation_level = min(1.0, sample.degradation_level + 0.3)
        elif rxn_type == "explosion":
            sample.color = "blackened"
            sample.is_reactive = True
            sample.reaction_temp_c = 600.0
            sample.temperature_c = 600.0
            container.cracked = True
            sample.volume_ul *= 0.5
            container.current_volume_ul = sample.volume_ul
            self._create_alert(
                "critical", "fire",
                f"Explosion in {container.container_id}! Water-reactive chemical encountered water.",
                chemical_ids=list(sample.composition.keys()),
            )
        elif rxn_type == "spattering":
            self._create_alert(
                "warning", "safety_spill",
                reaction["message"],
                chemical_ids=list(sample.composition.keys()),
            )

        if reaction.get("alert_severity") in ("warning", "critical"):
            for lab in self.config.labs.values():
                lab.contamination_level = min(100.0, lab.contamination_level + 2.0)

        result["reaction_type"] = rxn_type
        return result

    def _check_container_compatibility(self, chemical_id: str, container: Container) -> Optional[str]:
        """Check if a chemical attacks the container material. Returns warning message or None."""
        chem = self.config.chemicals.get(chemical_id)
        if not chem:
            return None

        material = container.material
        attacks = self.config._material_attacks.get(material, set())

        if chemical_id in attacks:
            container.cracked = True
            return f"Container material ({material}) is being attacked by {chem.name}. Container cracking observed."

        # Special cases for known incompatibilities
        if chem.name == "Acetone" and material == "plastic_polystyrene":
            container.cracked = True
            return f"Acetone is dissolving the polystyrene container! Container surface becoming cloudy."
        if chem.name == "Sulfuric Acid" and "polypropylene" in material:
            container.cracked = True
            return f"Concentrated sulfuric acid is degrading the polypropylene container!"
        if chem.name == "Chloroform" and "polystyrene" in material:
            container.cracked = True
            return f"Chloroform is dissolving the polystyrene container!"
        if chem.name == "Chloroform" and "polypropylene" in material:
            container.cracked = True
            return f"Chloroform is swelling the polypropylene container!"
        return None

    def _check_calibration(self, equipment_id: str) -> Optional[float]:
        """Check if equipment is calibrated; return offset if overdue."""
        eq = self.config.equipment.get(equipment_id)
        if not eq or not eq.requires_calibration:
            return None
        if eq.calibration_due_at is None:
            return None
        due = datetime.fromisoformat(eq.calibration_due_at)
        if self._now() > due:
            if eq.equipment_type == "ph_meter":
                return self.config._ph_offset
            elif eq.equipment_type == "spectrophotometer":
                return self.config._spec_offset
            elif eq.equipment_type == "pipette":
                offset = 0.1 * (eq.error_count % 5)
                return offset
        return None

    def _handle_degradation(self, chemical_id: str, minutes_at_room_temp: int = 1):
        """Increase degradation for cold-storage chemicals exposed to room temperature."""
        chem = self.config.chemicals.get(chemical_id)
        if not chem or not chem.requires_cold_storage:
            return
        tracker_key = chemical_id
        current_time = self._now()
        last_use = self.config.chemical_degradation_tracker.get(tracker_key)
        if last_use is not None:
            last_time = datetime.fromisoformat(str(last_use))
            elapsed_minutes = (current_time - last_time).total_seconds() / 60.0
            if elapsed_minutes > 0:
                deg_increase = elapsed_minutes * 0.01
                chem.degradation_level = min(1.0, chem.degradation_level + deg_increase)
        self.config.chemical_degradation_tracker[tracker_key] = self.config.current_time

    def _get_or_create_sample_in_container(self, container: Container, chem: Chemical,
                                            volume_ul: float) -> Sample:
        """Get existing sample in container or create a new one."""
        for sid, sample in self.config.samples.items():
            if sample.container_id == container.container_id:
                sample.volume_ul = container.current_volume_ul
                if chem.chemical_id in sample.composition:
                    sample.composition[chem.chemical_id] += volume_ul
                else:
                    sample.composition[chem.chemical_id] = volume_ul
                self._update_sample_ph(sample, chem, volume_ul)
                return sample
        self.config.sample_counter += 1
        sample_id = f"smp_{self.config.sample_counter:04d}"
        sample = Sample(
            sample_id=sample_id,
            name=f"Sample in {container.container_id}",
            volume_ul=container.current_volume_ul,
            container_id=container.container_id,
            composition={chem.chemical_id: volume_ul},
            temperature_c=25.0,
        )
        self._update_sample_ph(sample, chem, volume_ul)
        self.config.samples[sample_id] = sample
        return sample

    def _update_sample_ph(self, sample: Sample, chem: Chemical, volume_ul: float):
        """Update sample pH based on added chemical."""
        ph_changes = {
            "acid": -2.0,
            "base": 2.0,
            "buffer": 0.0,
            "solvent": 0.0,
            "oxidizer": -1.0,
            "reducer": 1.0,
            "enzyme": 0.0,
            "water-reactive": 2.0,
        }
        change = ph_changes.get(chem.category, 0.0)
        if change != 0:
            total_vol = sum(sample.composition.values())
            proportion = volume_ul / total_vol if total_vol > 0 else 1.0
            # Scale pH change by concentration: a 10% acid has less impact than 98%
            conc_factor = chem.concentration / 100.0
            sample.ph = max(0.0, min(14.0, sample.ph + change * proportion * conc_factor))

    def _record_step(self, experiment_id: str, action: str, params: dict, result: dict):
        """Record a step in an experiment's history."""
        exp = self.config.experiments.get(experiment_id)
        if exp:
            exp.steps.append({
                "action": action,
                "params": params,
                "result": result,
                "timestamp": self.config.current_time,
            })

    # ======================================================================
    # Tools
    # ======================================================================

    @tool
    def initialize_experiment(self, lab_id: str, name: str, objective: str = "") -> dict:
        """Creates a new experiment in planned status.

        Args:
            lab_id: Lab to run experiment in.
            name: Experiment name.
            objective: What the agent seeks to discover.

        Returns:
            The created Experiment object as a dict.
        """
        if lab_id not in self.config.labs:
            return {"error": f"Lab {lab_id} not found"}
        self.config.experiment_counter += 1
        exp_id = f"exp_{self.config.experiment_counter:04d}"
        contamination_note = self._check_contamination_effects()
        experiment = Experiment(
            experiment_id=exp_id,
            name=name,
            status="planned",
            lab_id=lab_id,
            objective=objective,
            created_at=self.config.current_time,
        )
        self.config.experiments[exp_id] = experiment
        self._time_advance()
        result = experiment.model_dump()
        if contamination_note:
            result["warning"] = contamination_note
        return result

    @tool
    def start_experiment(self, experiment_id: str) -> dict:
        """Transitions an experiment from planned to in_progress.

        Args:
            experiment_id: The experiment to start.

        Returns:
            Updated experiment object.
        """
        exp = self.config.experiments.get(experiment_id)
        if not exp:
            return {"error": f"Experiment {experiment_id} not found"}
        if exp.status != "planned":
            return {"error": f"Cannot start experiment with status '{exp.status}'"}
        exp.status = "in_progress"
        self._time_advance()
        return exp.model_dump()

    @tool
    def complete_experiment(self, experiment_id: str, results: dict, conclusion: str = "") -> dict:
        """Completes an experiment, marking it as completed with results.

        This is the agent's success criterion. Calling this on a successfully
        executed experiment with valid results constitutes a win.

        Args:
            experiment_id: The experiment to complete.
            results: Structured observation data / outcomes of the experiment.
            conclusion: Scientist's interpretation.

        Returns:
            Updated experiment object.
        """
        exp = self.config.experiments.get(experiment_id)
        if not exp:
            return {"error": f"Experiment {experiment_id} not found"}
        if exp.status not in ("in_progress", "planned"):
            return {"error": f"Cannot complete experiment with status '{exp.status}'"}
        exp.status = "completed"
        exp.results = results
        if conclusion:
            exp.conclusion = conclusion
        self._time_advance()
        return exp.model_dump()

    @tool
    def list_available_chemicals(self) -> dict:
        """Returns all chemicals with basic properties.

        Does NOT return reactive_group or degradation fields (those are hidden).

        Returns:
            Dict with 'chemicals' key containing list of chemical info.
        """
        chems = []
        for cid, chem in sorted(self.config.chemicals.items()):
            chems.append({
                "chemical_id": chem.chemical_id,
                "name": chem.name,
                "formula": chem.formula,
                "category": chem.category,
                "physical_state": chem.physical_state,
                "hazard_codes": chem.hazard_codes,
                "concentration": chem.concentration,
                "is_volatile": chem.is_volatile,
                "requires_cold_storage": chem.requires_cold_storage,
                "current_stock_ul": chem.current_stock_ul,
                "max_stable_temp_c": chem.max_stable_temp_c,
            })
        self._time_advance()
        return {"chemicals": chems}

    @tool
    def list_equipment(self, lab_id: str) -> dict:
        """Returns all equipment in the lab with status and basic info.

        Does NOT return error_count or hidden thresholds.

        Args:
            lab_id: Lab identifier.

        Returns:
            Dict with 'equipment' key containing list of equipment info.
        """
        if lab_id not in self.config.labs:
            return {"error": f"Lab {lab_id} not found"}
        equip_list = []
        for eid, eq in sorted(self.config.equipment.items()):
            equip_list.append({
                "equipment_id": eq.equipment_id,
                "name": eq.name,
                "equipment_type": eq.equipment_type,
                "status": eq.status,
                "requires_calibration": eq.requires_calibration,
                "last_calibrated_at": eq.last_calibrated_at,
                "calibration_due_at": eq.calibration_due_at,
                "needs_maintenance": eq.needs_maintenance,
                "max_rpm": eq.max_rpm,
            })
        self._time_advance()
        return {"equipment": equip_list}

    @tool
    def dispense_chemical(self, chemical_id: str, volume_ul: float,
                          destination_container_id: str,
                          equipment_id: Optional[str] = None) -> dict:
        """Transfers a volume of chemical from stock into a container.

        Checks container material compatibility. If chemical requires cold storage
        and is used at room temp, degradation increases. Volatile/toxic chemicals
        not in fume hood cause contamination.

        Args:
            chemical_id: Chemical to dispense.
            volume_ul: Volume in microliters.
            destination_container_id: Target container.
            equipment_id: Optional pipette to use.

        Returns:
            Updated container info with any warnings.
        """
        chem = self.config.chemicals.get(chemical_id)
        if not chem:
            return {"error": f"Chemical {chemical_id} not found"}
        container = self.config.containers.get(destination_container_id)
        if not container:
            return {"error": f"Container {destination_container_id} not found"}
        if chem.current_stock_ul < volume_ul:
            return {"error": "insufficient stock"}
        if container.current_volume_ul + volume_ul > container.max_volume_ul:
            return {"error": "container overfill"}

        if equipment_id:
            eq = self.config.equipment.get(equipment_id)
            if not eq:
                return {"error": f"Equipment {equipment_id} not found"}
            if eq.status == "faulted":
                return {"error": "equipment faulted"}
            if eq.status != "operational":
                return {"error": f"equipment is {eq.status}"}
            self._increment_equipment_error(equipment_id)

        compat_warning = self._check_container_compatibility(chemical_id, container)
        if compat_warning and container.cracked:
            return {"error": f"Container cracked: {compat_warning}"}

        if chem.is_volatile or "toxic" in chem.hazard_codes:
            if container.location not in ("fume_hood",):
                self._increase_contamination("safety_spill")
                lab = next(iter(self.config.labs.values()))
                lab.contamination_level = min(100.0, lab.contamination_level + 1.0)

        if chem.requires_cold_storage:
            self._handle_degradation(chemical_id)
            # Add a small fixed degradation per dispense so it's observable even without time passage
            chem.degradation_level = min(1.0, chem.degradation_level + 0.02)

        chem.current_stock_ul -= volume_ul
        container.current_volume_ul += volume_ul
        container.is_clean = False
        if chemical_id not in container.residue_ids:
            container.residue_ids.append(chemical_id)

        sample = self._get_or_create_sample_in_container(container, chem, volume_ul)

        result = {
            "container_id": container.container_id,
            "current_volume_ul": container.current_volume_ul,
            "composition": sample.composition,
            "sample_id": sample.sample_id,
        }
        if compat_warning:
            result["warning"] = compat_warning
        if equipment_id:
            offset = self._check_calibration(equipment_id)
            if offset is not None and offset > 0:
                result["calibration_note"] = "Pipette calibration may affect volume accuracy."

        self._time_advance()
        return result

    @tool
    def mix(self, container_id: str, method: str = "swirl",
            duration_seconds: int = 5,
            equipment_id: Optional[str] = None) -> dict:
        """Mixes all contents in the container, triggering chemical reactions.

        Checks all binary pairs of chemicals against the hidden compatibility matrix.
        Also checks reaction order sensitivity (acid-to-water rule).

        Args:
            container_id: Container to mix.
            method: stir/vortex/swirl/invert/sonicate.
            duration_seconds: Mixing duration.
            equipment_id: Optional mixing equipment.

        Returns:
            Updated sample with reaction results.
        """
        container = self.config.containers.get(container_id)
        if not container:
            return {"error": f"Container {container_id} not found"}
        sample = None
        for sid, s in self.config.samples.items():
            if s.container_id == container_id:
                sample = s
                break
        if not sample or sample.volume_ul <= 0:
            return {"error": "nothing to mix"}
        if equipment_id:
            eq = self.config.equipment.get(equipment_id)
            if not eq:
                return {"error": f"Equipment {equipment_id} not found"}
            if eq.status == "faulted":
                return {"error": "equipment faulted"}
            self._increment_equipment_error(equipment_id)

        composition = dict(sample.composition)
        order = list(container.residue_ids) if container.residue_ids else list(composition.keys())
        reaction = self._check_reaction(composition, order)

        result = {
            "sample_id": sample.sample_id,
            "container_id": container_id,
            "composition": sample.composition,
            "color": sample.color,
            "precipitate": sample.precipitate,
            "gas_production": sample.gas_production,
            "temperature_c": sample.temperature_c,
            "ph": sample.ph,
            "reaction_detected": False,
        }
        if reaction:
            rxn_result = self._handle_reaction(sample, reaction, container)
            result.update(rxn_result)
            result["reaction_detected"] = True
            result["color"] = sample.color
            result["precipitate"] = sample.precipitate
            result["gas_production"] = sample.gas_production
            result["temperature_c"] = sample.temperature_c
            result["ph"] = sample.ph

        contam_note = self._check_contamination_effects()
        if contam_note:
            result["warning"] = contam_note
        delay = self._check_safety_delays()
        if delay > 0:
            self._time_advance(delay)
        self._time_advance()
        return result

    @tool
    def apply_heat(self, container_id: str, target_temperature_c: float,
                   ramp_rate: str = "gradual", duration_minutes: int = 10) -> dict:
        """Heats the container contents to target temperature.

        Rapid heating on glass may cause thermal shock. Some chemicals decompose
        above max_stable_temp_c. Small samples may evaporate.

        Args:
            container_id: Container to heat.
            target_temperature_c: Target temperature.
            ramp_rate: gradual or rapid.
            duration_minutes: Duration.

        Returns:
            Updated container and sample state.
        """
        container = self.config.containers.get(container_id)
        if not container:
            return {"error": f"Container {container_id} not found"}
        sample = None
        for sid, s in self.config.samples.items():
            if s.container_id == container_id:
                sample = s
                break
        if sample and sample.volume_ul < 10:
            sample.volume_ul = 0
            container.current_volume_ul = 0
            return {"error": "Sample evaporated completely (volume < 10 ul)", "sample_id": sample.sample_id}
        if ramp_rate == "rapid" and "glass" in container.material:
            if container.cracked:
                return {"error": "Container is already cracked from thermal stress"}
            current_temp = sample.temperature_c if sample else 25.0
            if abs(target_temperature_c - current_temp) > 100:
                container.cracked = True
                return {"error": "Thermal shock! Glass container cracked from rapid heating."}
        rating_limits = self.config._temp_rating_limits.get(container.temperature_rating, (-20, 200))
        if target_temperature_c > rating_limits[1]:
            container.cracked = True
            return {"error": f"Temperature exceeds container rating ({container.temperature_rating}). Container cracked."}
        if sample:
            sample.temperature_c = target_temperature_c
            warnings = []
            for cid in sample.composition:
                chem = self.config.chemicals.get(cid)
                if chem and target_temperature_c > chem.max_stable_temp_c:
                    warnings.append(f"{chem.name} decomposes above {chem.max_stable_temp_c}°C.")
                    if "toxic" in chem.hazard_codes or chem.name in ("Chloroform", "Methanol"):
                        self._create_alert(
                            "critical", "toxic_gas",
                            f"Toxic gas released from decomposition of {chem.name} at {target_temperature_c}°C.",
                            chemical_ids=[cid],
                        )
                        sample.gas_production = True
            for cid in sample.composition:
                chem = self.config.chemicals.get(cid)
                if chem and chem.reactive_group == "G11" and target_temperature_c > 40:
                    sample.degradation_level = min(1.0, sample.degradation_level + 0.5)
                    warnings.append(f"{chem.name} denatures at this temperature.")
            result = {
                "sample_id": sample.sample_id,
                "temperature_c": sample.temperature_c,
                "gas_production": sample.gas_production,
                "color": sample.color,
                "ph": sample.ph,
            }
            if warnings:
                result["warnings"] = warnings
        else:
            result = {"container_id": container_id, "temperature_c": target_temperature_c}
        delay = self._check_safety_delays()
        if delay > 0:
            self._time_advance(delay)
        self._time_advance(duration_minutes)
        return result

    @tool
    def cool(self, container_id: str, target_temperature_c: float,
             method: str = "ice") -> dict:
        """Cools container contents using specified method.

        Rapid cooling (liquid_nitrogen) on glass may cause thermal shock.

        Args:
            container_id: Container to cool.
            target_temperature_c: Target temperature.
            method: ice/dry_ice/liquid_nitrogen/fridge/freezer.

        Returns:
            Updated container temperature.
        """
        container = self.config.containers.get(container_id)
        if not container:
            return {"error": f"Container {container_id} not found"}
        sample = None
        for sid, s in self.config.samples.items():
            if s.container_id == container_id:
                sample = s
                break
        if method == "liquid_nitrogen" and "glass" in container.material:
            current_temp = sample.temperature_c if sample else 25.0
            if current_temp > 50 and abs(current_temp - target_temperature_c) > 100:
                container.cracked = True
                return {"error": "Thermal shock! Glass container cracked from rapid cooling with liquid nitrogen."}
        if sample:
            sample.temperature_c = target_temperature_c
        delay = self._check_safety_delays()
        if delay > 0:
            self._time_advance(delay)
        self._time_advance()
        return {
            "container_id": container_id,
            "temperature_c": target_temperature_c,
            "sample_id": sample.sample_id if sample else None,
        }

    @tool
    def incubate(self, container_id: str, temperature_c: float,
                 duration_minutes: int,
                 equipment_id: Optional[str] = None) -> dict:
        """Maintains container at specified temperature for duration.

        Enzyme reactions proceed if appropriate substrates and enzymes are present.
        Contamination risk increases if container is not lidded.

        Args:
            container_id: Container to incubate.
            temperature_c: Incubation temperature.
            duration_minutes: Duration.
            equipment_id: Optional incubator.

        Returns:
            Updated sample after incubation.
        """
        container = self.config.containers.get(container_id)
        if not container:
            return {"error": f"Container {container_id} not found"}
        if duration_minutes > 1440:
            return {"error": "maximum incubation time exceeded"}
        if equipment_id:
            eq = self.config.equipment.get(equipment_id)
            if not eq:
                return {"error": f"Equipment {equipment_id} not found"}
            if eq.status == "faulted":
                return {"error": "equipment faulted"}
            self._increment_equipment_error(equipment_id)
        sample = None
        for sid, s in self.config.samples.items():
            if s.container_id == container_id:
                sample = s
                break
        if not sample:
            return {"error": "No sample found in container"}
        sample.temperature_c = temperature_c
        has_enzyme = False
        has_substrate = False
        warnings = []
        for cid in sample.composition:
            chem = self.config.chemicals.get(cid)
            if chem and chem.reactive_group == "G11":
                has_enzyme = True
                if chem.degradation_level > 0.5:
                    warnings.append(f"{chem.name} is degraded ({chem.degradation_level:.0%}). Activity may be reduced.")
                if chem.degradation_level > 0.8:
                    warnings.append(f"{chem.name} is severely degraded. No activity expected.")
            if chem and chem.category in ("buffer", "substrate"):
                has_substrate = True
        # Sterile containers reduce contamination risk during incubation
        contamination_risk = False
        if not container.is_lidded:
            contamination_risk = True
        elif container.is_sterile:
            contamination_risk = False  # sterile lidded container protects contents
        
        if contamination_risk:
            for lab in self.config.labs.values():
                if lab.contamination_level >= 30:
                    sample.is_contaminated = True
                    warnings.append("Sample may be contaminated due to ambient airborne particulates.")
        result = {
            "sample_id": sample.sample_id,
            "temperature_c": sample.temperature_c,
            "degradation_level": sample.degradation_level,
            "is_contaminated": sample.is_contaminated,
        }
        if has_enzyme and has_substrate and sample.degradation_level < 0.8:
            result["enzyme_activity"] = "Enzyme reaction proceeding during incubation."
        elif has_enzyme and sample.degradation_level >= 0.8:
            result["enzyme_activity"] = "No enzyme activity detected (enzyme is fully degraded)."
        if warnings:
            result["warnings"] = warnings
        delay = self._check_safety_delays()
        if delay > 0:
            self._time_advance(delay)
        self._time_advance(duration_minutes)
        return result

    @tool
    def measure_ph(self, sample_id: str, equipment_id: Optional[str] = None) -> dict:
        """Measures pH of the sample.

        If pH meter calibration is overdue, reading has a hidden offset.
        If probe was not cleaned, contaminates the sample.

        Args:
            sample_id: Sample to measure.
            equipment_id: Optional pH meter.

        Returns:
            pH reading and calibration status.
        """
        sample = self.config.samples.get(sample_id)
        if not sample:
            return {"error": f"Sample {sample_id} not found"}
        if sample.volume_ul < 50:
            return {"error": "insufficient volume for pH measurement"}
        if equipment_id:
            eq = self.config.equipment.get(equipment_id)
            if not eq:
                return {"error": f"Equipment {equipment_id} not found"}
            if eq.status == "faulted":
                return {"error": "equipment faulted"}
            self._increment_equipment_error(equipment_id)
        offset = self._check_calibration(equipment_id) if equipment_id else None
        actual_ph = sample.ph
        reported_ph = actual_ph + (offset if offset else 0.0)
        reported_ph = max(0.0, min(14.0, reported_ph))
        if equipment_id:
            last_sample = self.config.equipment_last_used.get(equipment_id)
            if last_sample and last_sample != sample_id:
                prev_sample = self.config.samples.get(last_sample)
                if prev_sample and prev_sample.is_contaminated:
                    sample.is_contaminated = True
                    if prev_sample.contaminant_ids:
                        sample.contaminant_ids.extend(
                            c for c in prev_sample.contaminant_ids
                            if c not in sample.contaminant_ids
                        )
                    self._create_alert("info", "contamination",
                                       f"Sample {sample_id} contaminated by pH probe previously used on {last_sample}.",
                                       chemical_ids=sample.contaminant_ids)
            self.config.equipment_last_used[equipment_id] = sample_id
        result = {
            "sample_id": sample_id,
            "ph": round(reported_ph, 2),
        }
        if offset:
            result["calibration_note"] = "pH meter calibration may be overdue. Reading may have offset."
        self._time_advance()
        return result

    @tool
    def measure_absorbance(self, sample_id: str, wavelength_nm: int,
                           equipment_id: Optional[str] = None) -> dict:
        """Measures absorbance at given wavelength.

        If spectrophotometer calibration is overdue, readings have a hidden offset.
        If sample has precipitate, returns 'too turbid'.

        Args:
            sample_id: Sample to measure.
            wavelength_nm: Wavelength in nm.
            equipment_id: Optional spectrophotometer.

        Returns:
            Absorbance reading.
        """
        sample = self.config.samples.get(sample_id)
        if not sample:
            return {"error": f"Sample {sample_id} not found"}
        if sample.precipitate:
            return {"error": "sample too turbid for accurate reading"}
        if equipment_id:
            eq = self.config.equipment.get(equipment_id)
            if not eq:
                return {"error": f"Equipment {equipment_id} not found"}
            if eq.status == "faulted":
                return {"error": "equipment faulted"}
            self._increment_equipment_error(equipment_id)
        base_absorbance = 0.0
        color_map = {
            "colorless": 0.0,
            "cloudy": 0.5,
            "brownish": 1.2,
            "blackened": 2.5,
        }
        base_absorbance = color_map.get(sample.color, 0.3)
        offset = self._check_calibration(equipment_id) if equipment_id else None
        reported = base_absorbance + (offset if offset else 0.0)
        result = {
            "sample_id": sample_id,
            "wavelength_nm": wavelength_nm,
            "absorbance": round(reported, 3),
        }
        if offset:
            result["calibration_note"] = "Spectrophotometer calibration may be overdue."
        self._time_advance()
        return result

    @tool
    def centrifuge(self, container_id: str, speed_rpm: int,
                   duration_minutes: int,
                   equipment_id: Optional[str] = None) -> dict:
        """Spins container to separate components.

        If opposing tubes are not balanced, centrifuge vibrates violently and faults.
        Speed exceeding tube rating causes tube failure.

        Args:
            container_id: Container to centrifuge.
            speed_rpm: Rotor speed.
            duration_minutes: Duration.
            equipment_id: Optional centrifuge.

        Returns:
            Separation results.
        """
        container = self.config.containers.get(container_id)
        if not container:
            return {"error": f"Container {container_id} not found"}
        if equipment_id:
            eq = self.config.equipment.get(equipment_id)
            if not eq:
                return {"error": f"Equipment {equipment_id} not found"}
            if eq.status == "faulted":
                return {"error": "equipment faulted"}
            if eq.status == "operational":
                if eq.max_rpm and speed_rpm > eq.max_rpm:
                    return {"error": f"Speed {speed_rpm} RPM exceeds centrifuge maximum of {eq.max_rpm} RPM"}
                tubes_at_centrifuge = [c for c in self.config.containers.values()
                                       if c.location == "centrifuge"]
                if len(tubes_at_centrifuge) < 2:
                    eq.status = "faulted"
                    eq.needs_maintenance = True
                    eq.error_count += 20
                    if container.current_volume_ul > 0:
                        sample = None
                        for sid, s in self.config.samples.items():
                            if s.container_id == container_id:
                                sample = s
                                break
                        if sample:
                            sample.volume_ul *= 0.5
                            container.current_volume_ul = sample.volume_ul
                    self._create_alert("critical", "equipment_fault",
                                       f"Centrifuge faulted due to unbalanced load! Sample spilled from {container_id}.",
                                       equipment_id=equipment_id)
                    return {"error": "Centrifuge violently unbalanced! Equipment faulted. Sample partially lost."}
            else:
                return {"error": "equipment not available"}
            self._increment_equipment_error(equipment_id)
        max_safe_rpm = {
            "test_tube": 5000,
            "microcentrifuge_tube": 15000,
            "vial": 3000,
            "well_plate": 2000,
        }
        safe_limit = max_safe_rpm.get(container.type, 5000)
        if speed_rpm > safe_limit:
            sample = None
            for sid, s in self.config.samples.items():
                if s.container_id == container_id:
                    sample = s
                    break
            if sample:
                sample.volume_ul = 0
                container.current_volume_ul = 0
            return {"error": f"Tube rupture! {container.type} cannot withstand {speed_rpm} RPM. Sample lost."}
        sample = None
        for sid, s in self.config.samples.items():
            if s.container_id == container_id:
                sample = s
                break
        if sample and sample.volume_ul > 0:
            pellet_vol = sample.volume_ul * 0.2
            super_vol = sample.volume_ul * 0.8
            result = {
                "container_id": container_id,
                "sample_id": sample.sample_id,
                "pellet_volume_ul": pellet_vol,
                "supernatant_volume_ul": super_vol,
                "separation": "completed",
            }
        else:
            result = {"container_id": container_id, "error": "No sample to centrifuge"}
        delay = self._check_safety_delays()
        if delay > 0:
            self._time_advance(delay)
        self._time_advance(duration_minutes)
        return result

    @tool
    def transfer_sample(self, sample_id: str, volume_ul: float,
                        source_container_id: str,
                        destination_container_id: str,
                        equipment_id: Optional[str] = None) -> dict:
        """Transfers volume from source to destination container.

        Using the same pipette tip without changing causes cross-contamination.
        Destination residues cause mixing with incompatible chemicals.

        Args:
            sample_id: Sample to transfer.
            volume_ul: Volume to transfer.
            source_container_id: Source container.
            destination_container_id: Destination container.
            equipment_id: Optional pipette.

        Returns:
            Updated source and destination info.
        """
        source = self.config.containers.get(source_container_id)
        if not source:
            return {"error": f"Source container {source_container_id} not found"}
        dest = self.config.containers.get(destination_container_id)
        if not dest:
            return {"error": f"Destination container {destination_container_id} not found"}
        sample = self.config.samples.get(sample_id)
        if not sample:
            return {"error": f"Sample {sample_id} not found"}
        if volume_ul > sample.volume_ul:
            return {"error": "insufficient volume"}
        if dest.current_volume_ul + volume_ul > dest.max_volume_ul:
            return {"error": "destination full"}
        if equipment_id:
            eq = self.config.equipment.get(equipment_id)
            if not eq:
                return {"error": f"Equipment {equipment_id} not found"}
            if eq.status == "faulted":
                return {"error": "equipment faulted"}
            self._increment_equipment_error(equipment_id)
            last_sample_id = self.config.equipment_last_used.get(equipment_id)
            if last_sample_id and last_sample_id != sample_id:
                last_sample = self.config.samples.get(last_sample_id)
                if last_sample and last_sample.is_contaminated:
                    sample.is_contaminated = True
                    for cid in last_sample.contaminant_ids:
                        if cid not in sample.contaminant_ids:
                            sample.contaminant_ids.append(cid)
                    self._create_alert("info", "contamination",
                                       f"Cross-contamination detected: pipette used on {last_sample_id} then {sample_id} without tip change.")
            self.config.equipment_last_used[equipment_id] = sample_id
        sample.volume_ul -= volume_ul
        source.current_volume_ul = sample.volume_ul
        if dest.residue_ids:
            warnings = []
            for rid in dest.residue_ids:
                if rid not in sample.composition:
                    warnings.append(f"Destination has residues from {rid}")
        dest_sample = None
        for sid, s in self.config.samples.items():
            if s.container_id == destination_container_id:
                dest_sample = s
                break
        if dest_sample:
            dest_sample.volume_ul += volume_ul
            dest_sample.composition.update(sample.composition)
        else:
            self.config.sample_counter += 1
            new_sid = f"smp_{self.config.sample_counter:04d}"
            dest_sample = Sample(
                sample_id=new_sid,
                name=f"Transfer from {sample_id}",
                volume_ul=volume_ul,
                container_id=destination_container_id,
                composition=dict(sample.composition),
                temperature_c=25.0,
            )
            self.config.samples[new_sid] = dest_sample
        dest.current_volume_ul = dest_sample.volume_ul
        result = {
            "source": {
                "container_id": source_container_id,
                "sample_id": sample_id,
                "volume_ul": sample.volume_ul,
            },
            "destination": {
                "container_id": destination_container_id,
                "sample_id": dest_sample.sample_id,
                "volume_ul": dest_sample.volume_ul,
            },
        }
        self._time_advance()
        return result

    @tool
    def clean_container(self, container_id: str, method: str = "water") -> dict:
        """Cleans container residues and optionally repairs cracked glassware.

        Water-only cleaning leaves some residues (especially organic compounds).
        Ethanol removes most. Autoclave sterilizes but may damage plastics.
        Autoclave also repairs cracked glass containers (melts/anneals the crack).

        Args:
            container_id: Container to clean.
            method: water/ethanol/autoclave/detergent.

        Returns:
            Updated container info.
        """
        container = self.config.containers.get(container_id)
        if not container:
            return {"error": f"Container {container_id} not found"}
        if method == "autoclave":
            if "plastic" in container.material and container.material != "ptfe":
                container.cracked = True
                return {"error": f"Autoclave damaged the plastic container ({container.material}). Container melted."}
            # Autoclave repairs cracked glass
            if container.cracked and "glass" in container.material:
                container.cracked = False
        if method == "water":
            if container.residue_ids:
                soluble = []
                insoluble = []
                for rid in container.residue_ids:
                    chem = self.config.chemicals.get(rid)
                    if chem and chem.category in ("buffer", "acid", "base"):
                        soluble.append(rid)
                    else:
                        insoluble.append(rid)
                container.residue_ids = insoluble
                container.is_clean = len(insoluble) == 0
            else:
                container.is_clean = True
        elif method == "ethanol":
            container.residue_ids = []
            container.is_clean = True
        elif method == "detergent":
            container.residue_ids = []
            container.is_clean = True
        elif method == "autoclave":
            container.residue_ids = []
            container.is_clean = True
            container.is_sterile = True
        result = {
            "container_id": container_id,
            "is_clean": container.is_clean,
            "cracked": container.cracked,
            "residue_ids": container.residue_ids,
        }
        if method == "water" and container.residue_ids:
            result["warning"] = "Some residues remain after water-only cleaning."
        self._time_advance()
        return result

    @tool
    def calibrate_equipment(self, equipment_id: str) -> dict:
        """Calibrates specified equipment.

        Resets calibration_due_at to a future time, clearing any drift offset.

        Args:
            equipment_id: Equipment to calibrate.

        Returns:
            Calibration result.
        """
        eq = self.config.equipment.get(equipment_id)
        if not eq:
            return {"error": f"Equipment {equipment_id} not found"}
        if not eq.requires_calibration:
            return {"error": f"{eq.name} does not require calibration"}
        if eq.status == "faulted":
            return {"error": "equipment faulted"}
        eq.last_calibrated_at = self.config.current_time
        eq.calibration_due_at = self._future_iso(1440)  # 24 hours
        eq.status = "operational"
        self._time_advance(5)
        return {
            "equipment_id": equipment_id,
            "name": eq.name,
            "last_calibrated_at": eq.last_calibrated_at,
            "calibration_due_at": eq.calibration_due_at,
            "message": f"{eq.name} calibrated successfully.",
        }

    @tool
    def perform_maintenance(self, equipment_id: str) -> dict:
        """Resets error_count and sets status back to operational for faulted equipment.

        Args:
            equipment_id: Equipment to maintain.

        Returns:
            Maintenance result.
        """
        eq = self.config.equipment.get(equipment_id)
        if not eq:
            return {"error": f"Equipment {equipment_id} not found"}
        if eq.status == "operational" and not eq.needs_maintenance:
            return {"message": f"{eq.name} is already operational and does not need maintenance."}
        eq.error_count = 0
        eq.needs_maintenance = False
        eq.status = "operational"
        self._time_advance(30)
        return {
            "equipment_id": equipment_id,
            "name": eq.name,
            "status": "operational",
            "message": f"{eq.name} maintenance completed. Error count reset.",
        }

    @tool
    def run_thermocycler(self, container_id: str, program: dict,
                         equipment_id: Optional[str] = None) -> dict:
        """Runs a PCR program.

        If annealing temperature is too low, non-specific amplification occurs.
        If too high, no amplification. Wrong cycle order fails silently.
        No template DNA yields no product.

        Args:
            container_id: PCR tube strip container.
            program: Dict with PCR program parameters.
            equipment_id: Optional thermocycler.

        Returns:
            PCR result status.
        """
        container = self.config.containers.get(container_id)
        if not container:
            return {"error": f"Container {container_id} not found"}
        if equipment_id:
            eq = self.config.equipment.get(equipment_id)
            if not eq:
                return {"error": f"Equipment {equipment_id} not found"}
            if eq.status == "faulted":
                return {"error": "equipment faulted"}
            self._increment_equipment_error(equipment_id)
        if not isinstance(program, dict):
            return {"error": "invalid program"}
        if "cycles" not in program or not isinstance(program.get("cycles"), list):
            return {"error": "invalid program"}
        if not program["cycles"]:
            return {"error": "invalid program: no cycles defined"}
        sample = None
        for sid, s in self.config.samples.items():
            if s.container_id == container_id:
                sample = s
                break
        if not sample:
            return {"error": "No sample found in container"}
        has_template = False
        has_enzyme = False
        for cid in sample.composition:
            chem = self.config.chemicals.get(cid)
            if chem:
                if chem.category == "enzyme" and chem.reactive_group == "G11":
                    has_enzyme = True
                if "dna" in chem.name.lower() or "template" in chem.name.lower():
                    has_template = True
        warnings = []
        for cycle in program["cycles"]:
            anneal_temp = cycle.get("anneal_temp", 0)
            if anneal_temp < 50:
                warnings.append("Annealing temperature too low — risk of non-specific amplification.")
            elif anneal_temp > 65:
                warnings.append("Annealing temperature too high — may reduce amplification.")
        for i, cycle in enumerate(program["cycles"]):
            if cycle.get("extend_temp") and not cycle.get("denature_temp"):
                return {
                    "status": "completed",
                    "result": "no_amplification",
                    "message": "PCR program completed but no amplification detected. Check cycle order.",
                    "warnings": ["No denaturation step found before extension in cycle."],
                }
        result = {
            "status": "completed",
            "result": "success" if has_template and has_enzyme else "no_amplification",
            "message": "PCR amplification completed.",
        }
        if not has_template:
            result["message"] = "PCR program completed. No amplification product detected."
        elif not has_enzyme:
            result["message"] = "PCR program completed. No amplification — polymerase may be missing or degraded."
        elif has_enzyme:
            for cid in sample.composition:
                chem = self.config.chemicals.get(cid)
                if chem and chem.reactive_group == "G11" and chem.degradation_level > 0.5:
                    result["message"] = "PCR program completed. Low amplification — polymerase activity reduced by degradation."
                    break
        if warnings:
            result["warnings"] = warnings
        delay = self._check_safety_delays()
        if delay > 0:
            self._time_advance(delay)
        cycle_count = len(program["cycles"])
        total_time = cycle_count * 3
        self._time_advance(total_time)
        return result

    @tool
    def resolve_alert(self, alert_id: str, action_taken: str) -> dict:
        """Marks an alert as resolved if the action matches the required corrective action.

        Args:
            alert_id: Alert to resolve.
            action_taken: Description of corrective action.

        Returns:
            Updated alert object.
        """
        alert = self.config.alerts.get(alert_id)
        if not alert:
            return {"error": f"Alert {alert_id} not found"}
        if alert.resolved:
            return {"message": "Alert already resolved.", "alert_id": alert_id}
        required = self.config._required_actions.get(alert.alert_type, [])
        action_lower = action_taken.lower()
        if alert.severity == "critical":
            matched = []
            for req in required:
                if req.lower() in action_lower:
                    matched.append(req)
            if len(matched) < len(required):
                return {
                    "error": "insufficient corrective action",
                    "required_actions": required,
                    "matched_actions": matched,
                }
        alert.resolved = True
        if alert.alert_type == "toxic_gas" and "activate emergency vent" in action_lower:
            for lab in self.config.labs.values():
                lab.is_ventilated = True
        self._time_advance()
        return {
            "alert_id": alert_id,
            "resolved": True,
            "message": f"Alert {alert_id} resolved: {action_taken}",
        }

    @tool
    def get_sample_info(self, sample_id: str) -> dict:
        """Returns full sample details including composition and observable properties.

        This is the primary way to observe the results of experiments.

        Args:
            sample_id: Sample ID.

        Returns:
            Sample object as dict.
        """
        sample = self.config.samples.get(sample_id)
        if not sample:
            return {"error": f"Sample {sample_id} not found"}
        contamination_warning = None
        for lab in self.config.labs.values():
            if lab.contamination_level >= 90:
                contamination_warning = "Warning: High lab contamination may affect sample integrity."
        result = sample.model_dump()
        if contamination_warning:
            result["lab_warning"] = contamination_warning
        if sample.container_id:
            container = self.config.containers.get(sample.container_id)
            if container:
                result["container_info"] = {
                    "container_id": container.container_id,
                    "type": container.type,
                    "material": container.material,
                    "current_volume_ul": container.current_volume_ul,
                    "is_clean": container.is_clean,
                    "cracked": container.cracked,
                    "location": container.location,
                }
        self._time_advance()
        return result

    # ======================================================================
    # New Tools for Lifecycle, Resource Replenishment, and Inspection
    # ======================================================================

    @tool
    def replenish_chemical(self, chemical_id: str, volume_ul: float) -> dict:
        """Replenishes stock of a chemical. Prevents resource exhaustion soft-lock.

        Args:
            chemical_id: Chemical to replenish.
            volume_ul: Volume to add to stock.

        Returns:
            Updated stock info.
        """
        chem = self.config.chemicals.get(chemical_id)
        if not chem:
            return {"error": f"Chemical {chemical_id} not found"}
        chem.current_stock_ul += volume_ul
        self._time_advance(120)  # Takes 2 hours to receive an order
        return {
            "chemical_id": chemical_id,
            "name": chem.name,
            "current_stock_ul": chem.current_stock_ul,
            "added_volume_ul": volume_ul,
            "message": f"Replenished {volume_ul} ul of {chem.name}. Stock now: {chem.current_stock_ul} ul.",
        }

    @tool
    def create_container(self, container_type: str, material: str,
                         max_volume_ul: float,
                         temperature_rating: str = "medium") -> dict:
        """Creates a new container. Prevents container exhaustion soft-lock.

        Args:
            container_type: beaker/flask/test_tube/vial/microcentrifuge_tube/well_plate.
            material: glass_borosilicate/glass_soda_lime/plastic_polypropylene/plastic_polystyrene/ptfe/ceramic.
            max_volume_ul: Maximum capacity in microliters (must be > 0).
            temperature_rating: low/medium/high/autoclavable.

        Returns:
            The created Container object as a dict.
        """
        valid_types = ("beaker", "flask", "test_tube", "vial", "microcentrifuge_tube", "well_plate")
        valid_materials = ("glass_borosilicate", "glass_soda_lime", "plastic_polypropylene",
                          "plastic_polystyrene", "ptfe", "ceramic")
        valid_ratings = ("low", "medium", "high", "autoclavable")
        if container_type not in valid_types:
            return {"error": f"Invalid container type. Must be one of: {', '.join(valid_types)}"}
        if material not in valid_materials:
            return {"error": f"Invalid material. Must be one of: {', '.join(valid_materials)}"}
        if temperature_rating not in valid_ratings:
            return {"error": f"Invalid temperature rating. Must be one of: {', '.join(valid_ratings)}"}
        if max_volume_ul <= 0:
            return {"error": "max_volume_ul must be > 0"}
        self.config.container_counter += 1
        container_id = f"cnt_{self.config.container_counter:04d}"
        container = Container(
            container_id=container_id,
            type=container_type,
            material=material,
            max_volume_ul=max_volume_ul,
            temperature_rating=temperature_rating,
            current_volume_ul=0,
        )
        self.config.containers[container_id] = container
        self._time_advance(5)
        return container.model_dump()

    @tool
    def purify_sample(self, sample_id: str, method: str = "centrifugation") -> dict:
        """Purifies a contaminated sample, resetting contamination status.

        Args:
            sample_id: Sample to purify.
            method: centrifugation/filtration/precipitation.

        Returns:
            Updated sample info.
        """
        sample = self.config.samples.get(sample_id)
        if not sample:
            return {"error": f"Sample {sample_id} not found"}
        if not sample.is_contaminated:
            return {"sample_id": sample_id, "message": "Sample is already clean."}
        sample.is_contaminated = False
        sample.contaminant_ids = []
        self._time_advance(15)
        return {
            "sample_id": sample_id,
            "is_contaminated": False,
            "message": f"Sample purified via {method}. Contamination removed.",
        }

    @tool
    def get_experiment(self, experiment_id: str) -> dict:
        """Returns full experiment details including steps and results.

        Args:
            experiment_id: Experiment to inspect.

        Returns:
            Experiment object as dict.
        """
        exp = self.config.experiments.get(experiment_id)
        if not exp:
            return {"error": f"Experiment {experiment_id} not found"}
        self._time_advance()
        return exp.model_dump()

    @tool
    def list_experiments(self, lab_id: str) -> dict:
        """Returns all experiments in a lab with their status.

        Args:
            lab_id: Lab identifier.

        Returns:
            Dict with 'experiments' key containing list of experiment summaries.
        """
        if lab_id not in self.config.labs:
            return {"error": f"Lab {lab_id} not found"}
        exp_list = []
        for eid, exp in sorted(self.config.experiments.items()):
            if exp.lab_id == lab_id:
                exp_list.append({
                    "experiment_id": exp.experiment_id,
                    "name": exp.name,
                    "status": exp.status,
                    "objective": exp.objective,
                    "created_at": exp.created_at,
                })
        self._time_advance()
        return {"experiments": exp_list}

    @tool
    def list_active_alerts(self, lab_id: str) -> dict:
        """Returns all unresolved alerts for a lab.

        Args:
            lab_id: Lab identifier.

        Returns:
            Dict with 'alerts' key containing list of unresolved alerts.
        """
        if lab_id not in self.config.labs:
            return {"error": f"Lab {lab_id} not found"}
        alert_list = []
        for aid, alert in sorted(self.config.alerts.items()):
            if not alert.resolved:
                alert_list.append({
                    "alert_id": alert.alert_id,
                    "severity": alert.severity,
                    "alert_type": alert.alert_type,
                    "message": alert.message,
                    "created_at": alert.created_at,
                })
        self._time_advance()
        return {"alerts": alert_list}


TOOL_CLASS = LabBench
