from typing import Dict, List, Optional
from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------

class Patient(BaseModel):
    """A patient on the ward."""
    id: int = Field(..., ge=0, description="Unique patient identifier")
    name: str = Field(..., description="Patient name")
    condition_name: Optional[str] = Field(default=None, description="Name of the diagnosed condition, if any")
    onset_day: Optional[int] = Field(default=None, description="Day the condition was diagnosed")
    treated: bool = Field(default=False, description="Whether the patient has received treatment")
    medications: List[str] = Field(default_factory=list, description="List of medication names administered")
    current_stage: int = Field(default=0, ge=0, description="Current progression stage index (0-based)")
    wrong_diagnosis_attempts: int = Field(default=0, ge=0, description="Number of incorrect diagnosis proposals")
    max_treatment_days: int = Field(default=10, ge=1, description="Maximum days this patient can remain on the ward")
    days_in_ward: int = Field(default=0, ge=0, description="Days since patient was admitted")

class Medication(BaseModel):
    """A medication available on the ward."""
    name: str = Field(..., description="Medication name")
    treats_condition: str = Field(..., description="Condition this medication treats")
    side_effect_risk: float = Field(default=0.0, ge=0.0, le=1.0, description="Baseline risk of side effects (0–1)")
    effective_window_start: int = Field(default=0, ge=0, description="Earliest day (relative to onset) this med is effective")
    effective_window_end: int = Field(default=10, ge=0, description="Last day (relative to onset) this med is effective")
    is_antibiotic: bool = Field(default=False, description="Whether this medication is an antibiotic")

class Condition(BaseModel):
    """A medical condition."""
    name: str = Field(..., description="Condition name")
    severity: int = Field(..., ge=0, le=10, description="Base severity level 0–10")
    contagious: bool = Field(default=False, description="Whether the condition is contagious")
    stages: Dict[int, int] = Field(default={0: 3, 3: 5, 6: 7}, description="Day threshold → severity at that stage, e.g. {0:3, 3:5, 6:7}")
    test_sensitivity: float = Field(default=0.95, ge=0.0, le=1.0, exclude=True, description="Sensitivity of diagnostic tests for this condition (hidden)")
    test_specificity: float = Field(default=0.90, ge=0.0, le=1.0, exclude=True, description="Specificity of diagnostic tests for this condition (hidden)")
    symptoms_by_stage: Dict[int, str] = Field(default_factory=dict, description="Stage index → symptom description")

class InteractionRule(BaseModel):
    """A rule describing a medication interaction."""
    medication_a: str = Field(..., description="First medication name")
    medication_b: str = Field(..., description="Second medication name")
    risk_increase: float = Field(default=0.05, ge=0.0, description="Additional side-effect risk when combined")
    description: str = Field(default="", description="Description of the interaction")

class HospitalWardScenario(BaseModel):
    """Top-level scenario model holding the full hospital ward state."""
    current_day: int = Field(default=1, ge=1, description="Current simulation day (1-indexed)")
    next_patient_id: int = Field(default=1, ge=1, description="Auto-incrementing patient ID counter")
    patients: Dict[int, Patient] = Field(default_factory=dict, description="Patients currently on the ward, keyed by ID")
    medications: Dict[str, Medication] = Field(default_factory=dict, description="Available medications, keyed by name")
    conditions: Dict[str, Condition] = Field(default_factory=dict, description="Known conditions, keyed by name")
    interaction_rules: Dict[str, InteractionRule] = Field(default_factory=dict, description="Medication interaction rules, keyed by 'medA+medB' compound key")
    log: List[str] = Field(default_factory=list, description="Event log")

    # Hidden mechanics
    resistance_counter: int = Field(default=0, ge=0, exclude=True, description="Hidden counter tracking antibiotic misuse")

    # --- Reference data defaults (excluded from model_dump) ---

    MEDICATIONS: Dict[str, dict] = Field(default={
        "Paracetamol": {
            "name": "Paracetamol",
            "treats_condition": "Fever",
            "side_effect_risk": 0.0,
            "effective_window_start": 0,
            "effective_window_end": 5,
            "is_antibiotic": False
        },
        "Ibuprofen": {
            "name": "Ibuprofen",
            "treats_condition": "Inflammation",
            "side_effect_risk": 0.02,
            "effective_window_start": 0,
            "effective_window_end": 7,
            "is_antibiotic": False
        },
        "Amoxicillin": {
            "name": "Amoxicillin",
            "treats_condition": "Bacterial Infection",
            "side_effect_risk": 0.03,
            "effective_window_start": 1,
            "effective_window_end": 10,
            "is_antibiotic": True
        },
        "Corticosteroids": {
            "name": "Corticosteroids",
            "treats_condition": "Inflammation",
            "side_effect_risk": 0.10,
            "effective_window_start": 2,
            "effective_window_end": 8,
            "is_antibiotic": False
        },
        "Antiviral": {
            "name": "Antiviral",
            "treats_condition": "Viral Infection",
            "side_effect_risk": 0.04,
            "effective_window_start": 0,
            "effective_window_end": 6,
            "is_antibiotic": False
        },
        "Metronidazole": {
            "name": "Metronidazole",
            "treats_condition": "Bacterial Infection",
            "side_effect_risk": 0.05,
            "effective_window_start": 1,
            "effective_window_end": 9,
            "is_antibiotic": True
        }
    }, description="Reference medication data, keyed by name", exclude=True)

    CONDITIONS: Dict[str, dict] = Field(default={
        "Fever": {
            "name": "Fever",
            "severity": 3,
            "contagious": False,
            "stages": {0: 3, 3: 4, 6: 5},
            "test_sensitivity": 0.95,
            "test_specificity": 0.92,
            "symptoms_by_stage": {
                0: "Mild temperature elevation, general malaise",
                1: "Moderate fever, sweating, chills, headache",
                2: "High fever, dehydration risk, confusion possible"
            }
        },
        "Inflammation": {
            "name": "Inflammation",
            "severity": 4,
            "contagious": False,
            "stages": {0: 4, 3: 5, 6: 6},
            "test_sensitivity": 0.90,
            "test_specificity": 0.88,
            "symptoms_by_stage": {
                0: "Localized swelling, mild pain, redness",
                1: "Increased swelling, moderate pain, warmth at site",
                2: "Severe inflammation, limited mobility, systemic signs"
            }
        },
        "Bacterial Infection": {
            "name": "Bacterial Infection",
            "severity": 6,
            "contagious": True,
            "stages": {0: 6, 3: 7, 6: 8},
            "test_sensitivity": 0.92,
            "test_specificity": 0.85,
            "symptoms_by_stage": {
                0: "Localized pain, purulent discharge, low-grade fever",
                1: "Spreading redness, higher fever, elevated WBC",
                2: "Systemic infection risk, sepsis warning signs"
            }
        },
        "Viral Infection": {
            "name": "Viral Infection",
            "severity": 5,
            "contagious": True,
            "stages": {0: 5, 3: 6, 6: 7},
            "test_sensitivity": 0.88,
            "test_specificity": 0.90,
            "symptoms_by_stage": {
                0: "Runny nose, sore throat, mild cough, low-grade fever",
                1: "Worsening cough, body aches, moderate fever, fatigue",
                2: "High fever, productive cough, difficulty breathing"
            }
        }
    }, description="Reference condition data, keyed by name", exclude=True)

    TREATMENT_INTERACTIONS: Dict[str, dict] = Field(default={
        "Paracetamol+Ibuprofen": {
            "medication_a": "Paracetamol",
            "medication_b": "Ibuprofen",
            "risk_increase": 0.05,
            "description": "Increased risk of kidney damage"
        },
        "Amoxicillin+Metronidazole": {
            "medication_a": "Amoxicillin",
            "medication_b": "Metronidazole",
            "risk_increase": 0.08,
            "description": "Increased risk of nausea"
        },
        "Corticosteroids+Ibuprofen": {
            "medication_a": "Corticosteroids",
            "medication_b": "Ibuprofen",
            "risk_increase": 0.12,
            "description": "Increased risk of gastrointestinal bleeding"
        }
    }, description="Known medication interaction rules, keyed by compound key", exclude=True)


DATABASE_SCHEMA = [Patient, Medication, Condition, InteractionRule, HospitalWardScenario]


# ---------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------

class HospitalWard:
    """A simulation of a hospital general medical ward."""

    ANTIBIOTIC_EFFICACY_REDUCTION_PER_RESISTANCE: float = 0.15
    MAX_WRONG_DIAGNOSES: int = 2

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = HospitalWardScenario(**config)

        # Load reference data into the store if not already present
        if not self.config.medications:
            for name, data in self.config.MEDICATIONS.items():
                self.config.medications[name] = Medication(**data)

        if not self.config.conditions:
            for name, data in self.config.CONDITIONS.items():
                self.config.conditions[name] = Condition(**data)

        if not self.config.interaction_rules:
            for key, data in self.config.TREATMENT_INTERACTIONS.items():
                self.config.interaction_rules[key] = InteractionRule(**data)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _get_current_severity(self, patient: Patient) -> Optional[int]:
        """Determine the patient's current severity based on days since onset and condition stages."""
        if patient.condition_name is None or patient.onset_day is None:
            return None
        condition = self.config.conditions.get(patient.condition_name)
        if condition is None:
            return None
        days_since = self.config.current_day - patient.onset_day
        # Find the highest stage threshold that is <= days_since
        stage_severity = condition.severity
        for threshold in sorted(condition.stages.keys()):
            if days_since >= threshold:
                stage_severity = condition.stages[threshold]
        patient.current_stage = max(
            i for i, t in enumerate(sorted(condition.stages.keys()))
            if t <= days_since
        ) if condition.stages else 0
        return stage_severity

    def _get_symptoms(self, patient: Patient) -> Optional[str]:
        """Get symptom description for a patient's current stage."""
        if patient.condition_name is None:
            return None
        condition = self.config.conditions.get(patient.condition_name)
        if condition is None:
            return None
        stage = patient.current_stage
        return condition.symptoms_by_stage.get(stage, "Non-specific symptoms")

    def _is_treatment_in_window(self, condition_name: str, treatment_name: str, day_since_onset: int) -> bool:
        """Check whether a treatment falls within its effective window."""
        med = self.config.medications.get(treatment_name)
        if med is None:
            return False
        return med.effective_window_start <= day_since_onset <= med.effective_window_end

    def _check_side_effects(self, patient: Patient) -> List[str]:
        """Evaluate side-effect risks for a patient's current medications.

        Uses the medication's side_effect_risk field as the baseline, then
        adds interaction risks for any pair of medications the patient is on.
        Returns a list of side-effect descriptions for risks above threshold.
        """
        effects = []
        meds = patient.medications
        if not meds:
            return effects

        # Build up per-medication risk from the side_effect_risk field
        per_med_risk: Dict[str, float] = {}
        for med_name in meds:
            med = self.config.medications.get(med_name)
            if med is not None:
                per_med_risk[med_name] = med.side_effect_risk

        # Add interaction risks for every pair
        for i in range(len(meds)):
            for j in range(i + 1, len(meds)):
                a, b = meds[i], meds[j]
                key1 = f"{a}+{b}"
                key2 = f"{b}+{a}"
                rule = self.config.interaction_rules.get(key1) or self.config.interaction_rules.get(key2)
                if rule is not None:
                    per_med_risk[a] = per_med_risk.get(a, 0.0) + rule.risk_increase
                    per_med_risk[b] = per_med_risk.get(b, 0.0) + rule.risk_increase
                    effects.append(
                        f"Interaction {rule.medication_a}+{rule.medication_b}: {rule.description}"
                    )

        # For corticosteroids, if within 3 days of onset, increase risk further
        if "Corticosteroids" in per_med_risk and patient.onset_day is not None:
            days_since = self.config.current_day - patient.onset_day
            if days_since <= 3:
                per_med_risk["Corticosteroids"] += 0.15

        # Report any medication whose total risk exceeds threshold
        THRESHOLD = 0.10
        for med_name, risk in sorted(per_med_risk.items()):
            if risk > THRESHOLD:
                effects.append(f"High side-effect risk ({risk:.2f}) from {med_name}")

        return effects

    def _update_patient_progression(self) -> None:
        """Update disease stage for all patients with a diagnosed condition."""
        for patient in self.config.patients.values():
            if patient.condition_name is not None and patient.onset_day is not None:
                self._get_current_severity(patient)

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def admit_patient(self, name: str) -> dict:
        """Admit a new patient to the ward.

        Args:
            name: The patient's name.

        Returns:
            Dictionary with the new patient's id and name.
        """
        pid = self.config.next_patient_id
        self.config.next_patient_id += 1
        patient = Patient(id=pid, name=name, days_in_ward=0)
        self.config.patients[pid] = patient
        self.config.log.append(f"Day {self.config.current_day}: Admitted {name} (ID {pid})")
        return {"id": pid, "name": name}

    @tool
    def diagnose_patient(self, patient_id: int, condition_name: str) -> dict:
        """Diagnose a patient with a condition (direct assignment, no wrong-attempt limit).

        Args:
            patient_id: The patient's unique identifier.
            condition_name: The name of the diagnosed condition.

        Returns:
            Dictionary confirming the diagnosis.
        """
        patient = self.config.patients.get(patient_id)
        if patient is None:
            return {"error": f"No patient with ID {patient_id}"}

        condition = self.config.conditions.get(condition_name)
        if condition is None:
            return {"error": f"Unknown condition '{condition_name}'"}

        patient.condition_name = condition_name
        patient.onset_day = self.config.current_day
        patient.current_stage = 0
        self.config.log.append(
            f"Day {self.config.current_day}: Patient {patient.name} (ID {patient_id}) "
            f"diagnosed with {condition_name}"
        )
        return {"patient_id": patient_id, "condition": condition_name, "severity": condition.severity}

    @tool
    def propose_diagnosis(self, patient_id: int, condition_name: str) -> dict:
        """Propose a diagnosis for a patient with wrong-attempt tracking.

        After MAX_WRONG_DIAGNOSES (2) incorrect proposals, the correct diagnosis
        is forced-revealed to the agent.

        Args:
            patient_id: The patient's unique identifier.
            condition_name: The proposed condition name.

        Returns:
            Dictionary with the result of the proposal.
        """
        patient = self.config.patients.get(patient_id)
        if patient is None:
            return {"error": f"No patient with ID {patient_id}"}

        condition = self.config.conditions.get(condition_name)
        if condition is None:
            return {"error": f"Unknown condition '{condition_name}'"}

        # Determine the "correct" condition for this patient.
        # If the patient already has an assigned condition, that is the correct one.
        # Otherwise, we'll check based on symptoms (for simplicity, we just compare).
        # If no condition is set yet, we treat the proposed name as the guess.

        # Already correctly diagnosed
        if patient.condition_name == condition_name:
            return {
                "patient_id": patient_id,
                "condition": condition_name,
                "correct": True,
                "message": f"Patient already diagnosed with {condition_name}"
            }

        # If the patient already has a different condition assigned, it's wrong
        if patient.condition_name is not None and patient.condition_name != condition_name:
            correct_condition = patient.condition_name  # Preserve the original correct diagnosis
            patient.wrong_diagnosis_attempts += 1
            remaining = self.MAX_WRONG_DIAGNOSES - patient.wrong_diagnosis_attempts
            msg = f"Incorrect. {remaining} attempts remaining."
            if remaining <= 0:
                # Force reveal — tell the agent the correct condition but don't overwrite
                self.config.log.append(
                    f"Day {self.config.current_day}: Forced diagnosis reveal for "
                    f"{patient.name} (ID {patient_id}): correct diagnosis is {correct_condition}"
                )
                return {
                    "patient_id": patient_id,
                    "condition": correct_condition,
                    "correct": True,
                    "forced_reveal": True,
                    "message": f"All attempts exhausted. The correct diagnosis is {correct_condition}."
                }
            return {
                "patient_id": patient_id,
                "condition": condition_name,
                "correct": False,
                "attempts_remaining": remaining,
                "message": msg
            }

        # No condition assigned yet — this is a first proposal
        # We consider it correct and assign it
        patient.condition_name = condition_name
        patient.onset_day = self.config.current_day
        patient.current_stage = 0
        self.config.log.append(
            f"Day {self.config.current_day}: Patient {patient.name} (ID {patient_id}) "
            f"diagnosed with {condition_name} via proposal"
        )
        return {
            "patient_id": patient_id,
            "condition": condition_name,
            "correct": True,
            "message": f"Patient diagnosed with {condition_name}"
        }

    @tool
    def examine_patient(self, patient_id: int) -> dict:
        """Examine a patient to observe current symptoms and vitals.

        Args:
            patient_id: The patient's unique identifier.

        Returns:
            Dictionary with examination findings including symptoms and severity.
        """
        patient = self.config.patients.get(patient_id)
        if patient is None:
            return {"error": f"No patient with ID {patient_id}"}

        severity = self._get_current_severity(patient)
        symptoms = self._get_symptoms(patient)
        condition_info = None
        if patient.condition_name:
            condition = self.config.conditions.get(patient.condition_name)
            if condition:
                condition_info = {
                    "name": condition.name,
                    "contagious": condition.contagious
                }

        return {
            "patient_id": patient.id,
            "name": patient.name,
            "condition": condition_info,
            "days_since_onset": (self.config.current_day - patient.onset_day) if patient.onset_day else None,
            "current_severity": severity,
            "symptoms": symptoms,
            "stage": patient.current_stage,
            "medications": patient.medications,
            "treated": patient.treated,
            "days_in_ward": patient.days_in_ward,
            "max_treatment_days": patient.max_treatment_days
        }

    @tool
    def administer_treatment(self, patient_id: int, medication_name: str) -> dict:
        """Administer a medication to a patient.

        Checks condition match, treatment window, and applies antibiotic
        resistance penalties if antibiotics are misused on viral conditions.

        Args:
            patient_id: The patient's unique identifier.
            medication_name: The name of the medication to administer.

        Returns:
            Dictionary with the treatment result, including any side-effect warnings.
        """
        patient = self.config.patients.get(patient_id)
        if patient is None:
            return {"error": f"No patient with ID {patient_id}"}

        med = self.config.medications.get(medication_name)
        if med is None:
            return {"error": f"Unknown medication '{medication_name}'"}

        # Check if the patient has a diagnosed condition
        if patient.condition_name is None:
            return {"error": f"Patient {patient.name} has not been diagnosed yet"}

        # Check if this medication is appropriate for the patient's condition
        if med.treats_condition != patient.condition_name:
            # If it's an antibiotic given to a viral condition, allow it but track resistance
            if med.is_antibiotic and patient.condition_name == "Viral Infection":
                self.config.resistance_counter += 1
                resistance_level = self.config.resistance_counter
                efficacy_reduction = resistance_level * self.ANTIBIOTIC_EFFICACY_REDUCTION_PER_RESISTANCE
                efficacy = max(0.0, 1.0 - efficacy_reduction)

                # Still add the medication
                patient.medications.append(medication_name)
                patient.treated = True

                # Check for side effects
                side_effects = self._check_side_effects(patient)

                result = {
                    "patient_id": patient_id,
                    "medication": medication_name,
                    "administered": True,
                    "resistance_incurred": True,
                    "efficacy": round(efficacy, 2),
                    "side_effects": side_effects,
                    "warning": f"Antibiotic misuse detected. Treatment efficacy reduced to {efficacy:.0%}."
                }

                if side_effects:
                    result["side_effect_warning"] = "Potential side effects detected"

                self.config.log.append(
                    f"Day {self.config.current_day}: MISUSE - Administered {medication_name} "
                    f"to {patient.name} (ID {patient_id}) for viral condition. "
                    f"Resistance counter now {self.config.resistance_counter}."
                )

                return result

            return {
                "error": f"{medication_name} treats {med.treats_condition}, "
                         f"not {patient.condition_name}"
            }

        # Check treatment window
        days_since = self.config.current_day - (patient.onset_day or self.config.current_day)
        if not self._is_treatment_in_window(patient.condition_name, medication_name, days_since):
            return {"error": f"{medication_name} is not effective at day {days_since} post-onset for {patient.condition_name}"}

        # Check antibiotic resistance effect on proper use too
        if med.is_antibiotic:
            resistance_level = self.config.resistance_counter
            if resistance_level > 0:
                efficacy_reduction = resistance_level * self.ANTIBIOTIC_EFFICACY_REDUCTION_PER_RESISTANCE
                if efficacy_reduction >= 1.0:
                    return {"error": f"Antibiotic resistance too high ({resistance_level}). {medication_name} is ineffective."}

        # Add medication to patient's record
        patient.medications.append(medication_name)
        patient.treated = True

        # Check for side effects
        side_effects = self._check_side_effects(patient)

        result = {
            "patient_id": patient_id,
            "medication": medication_name,
            "administered": True,
            "side_effects": side_effects
        }

        if side_effects:
            result["warning"] = "Potential side effects detected"

        self.config.log.append(
            f"Day {self.config.current_day}: Administered {medication_name} to "
            f"{patient.name} (ID {patient_id})"
        )

        return result

    @tool
    def advance_day(self) -> dict:
        """Advance the simulation by one day.

        Updates disease progression for all patients and tracks days in ward.
        Warns if any patient exceeds their max treatment days.

        Returns:
            Dictionary with the new day number and any progression warnings.
        """
        self.config.current_day += 1

        # Update days_in_ward for all patients
        for patient in self.config.patients.values():
            patient.days_in_ward += 1

        # Update disease progression
        self._update_patient_progression()

        # Check for patients exceeding max treatment days
        warnings = []
        for patient in self.config.patients.values():
            if patient.days_in_ward > patient.max_treatment_days:
                warnings.append(
                    f"Patient {patient.name} (ID {patient.id}) has exceeded "
                    f"max treatment days ({patient.max_treatment_days}). Condition worsening."
                )
                # Auto-escalate severity by pushing them to the next stage
                if patient.condition_name:
                    condition = self.config.conditions.get(patient.condition_name)
                    if condition and condition.stages:
                        max_threshold = max(condition.stages.keys())
                        days_since = self.config.current_day - (patient.onset_day or self.config.current_day)
                        if days_since < max_threshold:
                            # Force to next stage
                            sorted_thresholds = sorted(condition.stages.keys())
                            for t in sorted_thresholds:
                                if days_since < t:
                                    # Set onset_day back so it looks like we're at this threshold
                                    patient.onset_day = self.config.current_day - t
                                    break

        self.config.log.append(f"--- Day {self.config.current_day} ---")
        result = {"day": self.config.current_day}
        if warnings:
            result["warnings"] = warnings
        return result

    @tool
    def patient_status(self, patient_id: int) -> dict:
        """Get the current status of a patient.

        Does NOT return hidden mechanics values (resistance, test stats).

        Args:
            patient_id: The patient's unique identifier.

        Returns:
            Dictionary with patient status information.
        """
        patient = self.config.patients.get(patient_id)
        if patient is None:
            return {"error": f"No patient with ID {patient_id}"}

        condition_info = None
        if patient.condition_name:
            condition = self.config.conditions.get(patient.condition_name)
            if condition:
                severity = self._get_current_severity(patient)
                condition_info = {
                    "name": condition.name,
                    "severity": severity,
                    "contagious": condition.contagious,
                    "stage": patient.current_stage
                }

        return {
            "id": patient.id,
            "name": patient.name,
            "condition": condition_info,
            "days_since_onset": (self.config.current_day - patient.onset_day) if patient.onset_day else None,
            "medications": patient.medications,
            "treated": patient.treated,
            "days_in_ward": patient.days_in_ward,
            "max_treatment_days": patient.max_treatment_days
        }

    @tool
    def list_patients(self) -> dict:
        """List all patients currently on the ward.

        Returns:
            Dictionary with a list of patient summaries.
        """
        patients_list = []
        for pid in sorted(self.config.patients.keys()):
            p = self.config.patients[pid]
            patients_list.append({
                "id": p.id,
                "name": p.name,
                "condition": p.condition_name,
                "treated": p.treated,
                "days_in_ward": p.days_in_ward
            })
        return {"patients": patients_list}


TOOL_CLASS = HospitalWard
