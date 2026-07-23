"""
Diagnostic Dilemma (Hyperthyroidism / Graves' Disease) environment.

A 52-year-old woman presents with fatigue, palpitations, anxiety,
unintentional weight loss, and elevated BP. The hidden root cause is
Graves' disease (hyperthyroidism). Traps include treating symptoms
(sedatives, antihypertensives) without addressing the underlying condition.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class Symptom(BaseModel):
    """A single symptom experienced by the patient."""
    name: str = Field(..., description="Name of the symptom")
    severity: float = Field(default=0.0, ge=0.0, le=1.0,
                            description="Severity from 0 (none) to 1 (severe)")
    trend: str = Field(default="stable",
                       description="Trend direction: improving, worsening, stable")


class LabResult(BaseModel):
    """A single lab/test result."""
    test_name: str = Field(..., description="Name of the test")
    value: str = Field(..., description="Result value (could be numeric or categorical)")
    is_abnormal: bool = Field(default=False, description="Whether the result is abnormal")
    is_available: bool = Field(default=False, description="Whether results are ready")
    time_ordered: int = Field(default=0, description="Time step when ordered")


class Medication(BaseModel):
    """A medication prescribed to the patient."""
    name: str = Field(..., description="Medication name")
    dosage: str = Field(..., description="Dosage string e.g. '10mg'")
    start_time: int = Field(default=0, description="Time step when started")
    duration: int = Field(default=0, description="Duration in days the med was prescribed for")
    days_remaining: int = Field(default=0, description="Days left on the prescription")
    is_active: bool = Field(default=True, description="Whether currently being taken")


class DiagnosticDilemmaState(BaseModel):
    """Complete state of the diagnostic dilemma simulation."""

    # -- Time ----------------------------------------------------------------
    time_elapsed: int = Field(default=0, description="Days elapsed since initial presentation")
    is_active: bool = Field(default=True, description="Whether the scenario is still in progress")

    # -- Patient condition (excluded from dump to avoid leaking root cause) ---
    condition_progression: Dict[str, float] = Field(
        default={
            "hyperthyroidism": 0.7,
            "hypertension": 0.3,
            "anxiety": 0.2,
        },
        description="Underlying condition severities, keyed by condition name (0–1). "
                    "Hyperthyroidism is the root cause. Hypertension and anxiety are secondary.",
        exclude=True,
    )

    # -- Symptoms ------------------------------------------------------------
    symptoms: List[Symptom] = Field(
        default=[
            Symptom(name="fatigue", severity=0.6, trend="stable"),
            Symptom(name="palpitations", severity=0.6, trend="stable"),
            Symptom(name="anxiety", severity=0.5, trend="stable"),
            Symptom(name="elevated_bp", severity=0.5, trend="stable"),
            Symptom(name="weight_loss", severity=0.4, trend="stable"),
        ],
        description="Current list of symptoms experienced by the patient.",
    )

    # -- Medications ---------------------------------------------------------
    medications: Dict[str, Medication] = Field(
        default={},
        description="Medications prescribed, keyed by medication name.",
    )

    # -- Labs ----------------------------------------------------------------
    ordered_labs: Dict[str, LabResult] = Field(
        default={},
        description="Lab tests that have been ordered, keyed by test name.",
    )

    # -- Tracking ------------------------------------------------------------
    correct_diagnosis_made: bool = Field(
        default=False,
        description="Whether the clinician has correctly identified hyperthyroidism as root cause.",
    )
    relapse_count: int = Field(
        default=0,
        description="Number of relapses due to premature methimazole discontinuation.",
    )
    rebound_handled: bool = Field(
        default=False,
        description="Whether the current off-methimazole period has already triggered a rebound.",
    )
    consecutive_treated_steps: int = Field(
        default=0,
        description="Consecutive time steps where hyperthyroidism is being treated and severity is low.",
    )
    is_stabilized: bool = Field(
        default=False,
        description="Whether the patient has been stabilized.",
    )
    has_been_on_methimazole: bool = Field(
        default=False,
        description="Whether the patient has ever been on methimazole.",
    )
    methimazole_start_time: int = Field(
        default=-1,
        description="Time step when methimazole was first started (-1 = never started).",
    )
    total_methimazole_steps: int = Field(
        default=0,
        description="Total number of time steps methimazole has been active.",
    )
    drug_burden: int = Field(
        default=0,
        description="Cumulative drug burden score (increments per medication).",
    )
    propranolol_masking_steps: int = Field(
        default=0,
        description="Consecutive steps propranolol has been masking untreated hyperthyroidism.",
    )

    # -- Scores --------------------------------------------------------------
    score: int = Field(default=100, description="Current score (max 100, decreases with errors)")
    trap_medications_used: List[str] = Field(
        default=[],
        description="List of trap medication names that were prescribed.",
    )


DATABASE_SCHEMA = [Symptom, LabResult, Medication, DiagnosticDilemmaState]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class DiagnosticDilemma:
    """Simulation of a diagnostic dilemma (hyperthyroidism / Graves' disease)."""

    def __init__(self, config: dict):
        self.config = DiagnosticDilemmaState(**config)

    # ----- helpers ---------------------------------------------------------

    # Medication categories
    TRAP_MEDS = {"antihypertensive", "beta_blocker", "sedative", "antidepressant"}
    CORRECT_MEDS = {"methimazole", "propylthiouracil", "radioactive_iodine"}

    @staticmethod
    def _default_lab_panel() -> Dict[str, LabResult]:
        """Return a default panel of lab tests that can be ordered."""
        return {
            "tsh": LabResult(test_name="tsh", value="", is_abnormal=False, is_available=False),
            "t4_free": LabResult(test_name="t4_free", value="", is_abnormal=False, is_available=False),
            "t3_total": LabResult(test_name="t3_total", value="", is_abnormal=False, is_available=False),
            "tsi": LabResult(test_name="tsi", value="", is_abnormal=False, is_available=False),
            "basic_metabolic_panel": LabResult(
                test_name="basic_metabolic_panel", value="", is_abnormal=False, is_available=False
            ),
            "cbc": LabResult(test_name="cbc", value="", is_abnormal=False, is_available=False),
        }

    def _get_symptom_names(self) -> List[str]:
        """Return the list of current symptom names."""
        return [s.name for s in self.config.symptoms]

    def _symptom_severity(self, name: str) -> float:
        """Get severity of a named symptom, or 0.0 if not present."""
        for s in self.config.symptoms:
            if s.name == name:
                return s.severity
        return 0.0

    def _set_symptom(self, name: str, severity: float, trend: str = "stable"):
        """Set or add a symptom with the given severity and trend."""
        for s in self.config.symptoms:
            if s.name == name:
                s.severity = severity
                s.trend = trend
                return
        self.config.symptoms.append(Symptom(name=name, severity=severity, trend=trend))

    def _remove_symptom(self, name: str):
        """Remove a symptom by name."""
        self.config.symptoms = [s for s in self.config.symptoms if s.name != name]

    def _severity_from_conditions(self) -> Dict[str, float]:
        """Map symptom names to severity based on underlying conditions.
        Returns a dict of symptom_name -> severity from condition."""
        cp = self.config.condition_progression
        result: Dict[str, float] = {}
        ht = cp.get("hyperthyroidism", 0.0)
        htn = cp.get("hypertension", 0.0)
        anx = cp.get("anxiety", 0.0)

        # Hyperthyroidism-driven symptoms
        result["fatigue"] = ht * 0.7
        result["palpitations"] = ht * 0.8
        result["anxiety"] = max(anx * 0.6, ht * 0.5)
        result["elevated_bp"] = max(htn * 0.8, ht * 0.4)
        result["weight_loss"] = ht * 0.7
        result["tremor"] = ht * 0.5
        result["heat_intolerance"] = ht * 0.5
        result["insomnia"] = ht * 0.4

        # [G1] Lorazepam/sedative reduces anxiety temporarily (first 2 steps)
        for med_name, med in self.config.medications.items():
            if not med.is_active:
                continue
            mkey = med_name.lower()
            if mkey in ("lorazepam", "diazepam", "benzodiazepine", "sedative"):
                steps_since_start = self.config.time_elapsed - med.start_time
                if 0 <= steps_since_start < 2:
                    # Reduce anxiety severity by 0.2 (floor at 0)
                    result["anxiety"] = max(result["anxiety"] - 0.2, 0.0)

        # [G7] Severe manifestations of masked untreated hyperthyroidism
        if self.config.propranolol_masking_steps >= 4:
            result["atrial_fibrillation"] = max(result.get("atrial_fibrillation", 0.0), 0.5)
            result["exophthalmos"] = max(result.get("exophthalmos", 0.0), 0.4)
            result["fever"] = max(result.get("fever", 0.0), 0.3)

        return result

    def _medication_side_effects(self) -> Dict[str, float]:
        """Return symptom_name -> severity from medication side effects."""
        result: Dict[str, float] = {}

        has_amlodipine = False
        has_furosemide = False
        has_oxybutynin = False
        has_propranolol = False
        has_beta_agonist = False
        has_lisinopril = False

        for med_name, med in self.config.medications.items():
            if not med.is_active:
                continue
            mkey = med_name.lower()

            # Methimazole side effects
            if "methimazole" in mkey:
                result["rash"] = max(result.get("rash", 0.0), 0.2)
                result["dizziness"] = max(result.get("dizziness", 0.0), 0.15)

            # Antihypertensives
            if mkey in ("antihypertensive", "lisinopril", "hctz"):
                result["dizziness"] = max(result.get("dizziness", 0.0), 0.3)
                result["fatigue"] = max(result.get("fatigue", 0.0), 0.2)
                if mkey == "lisinopril":
                    has_lisinopril = True

            # Beta blockers
            if mkey in ("beta_blocker", "propranolol", "atenolol", "metoprolol"):
                result["fatigue"] = max(result.get("fatigue", 0.0), 0.3)
                result["dizziness"] = max(result.get("dizziness", 0.0), 0.2)
                if mkey == "propranolol":
                    has_propranolol = True

            # Sedatives
            if mkey in ("sedative", "benzodiazepine", "diazepam", "lorazepam"):
                result["fatigue"] = max(result.get("fatigue", 0.0), 0.4)
                result["dizziness"] = max(result.get("dizziness", 0.0), 0.3)

            # [G2] Amlodipine -> peripheral_edema
            if mkey == "amlodipine":
                has_amlodipine = True
                result["peripheral_edema"] = max(result.get("peripheral_edema", 0.0), 0.4)

            # [G2] Furosemide -> urinary_frequency
            if mkey == "furosemide":
                has_furosemide = True
                result["urinary_frequency"] = max(result.get("urinary_frequency", 0.0), 0.35)

            # [G2] Oxybutynin -> dry_mouth, constipation
            if mkey == "oxybutynin":
                has_oxybutynin = True
                result["dry_mouth"] = max(result.get("dry_mouth", 0.0), 0.3)
                result["constipation"] = max(result.get("constipation", 0.0), 0.25)

            # [G6] Beta-agonist bronchodilator
            if mkey in ("beta_agonist", "albuterol", "bronchodilator"):
                has_beta_agonist = True

        # [G3] Drug burden side effects
        db = self.config.drug_burden
        if db >= 40:
            result["dizziness"] = max(result.get("dizziness", 0.0), 0.2)
        if db >= 55:
            result["nausea"] = max(result.get("nausea", 0.0), 0.25)
        if db >= 70:
            result["cognitive_slowing"] = max(result.get("cognitive_slowing", 0.0), 0.3)
        if db >= 90:
            result["falls_risk"] = max(result.get("falls_risk", 0.0), 0.35)

        # [G6] Drug interaction: lisinopril + furosemide -> orthostatic_dizziness
        if has_lisinopril and has_furosemide:
            # Check both have been active for at least 1 step
            result["orthostatic_dizziness"] = max(result.get("orthostatic_dizziness", 0.0), 0.35)

        return result

    def _recalculate_symptoms(self) -> List[dict]:
        """Recalculate all symptom severities from conditions and side effects.
        Returns a list of dicts with name, severity, trend, cause (for internal use).
        The 'cause' key is stripped from public-facing output."""
        cond_sev = self._severity_from_conditions()
        side_effects = self._medication_side_effects()

        # Collect all symptom names
        all_names = set(cond_sev.keys()) | set(side_effects.keys())
        # Keep the original names the patient already has
        existing_names = {s.name for s in self.config.symptoms}
        all_names |= existing_names

        symptom_dicts = []
        for name in sorted(all_names):
            csev = cond_sev.get(name, 0.0)
            ssev = side_effects.get(name, 0.0)
            total_sev = min(csev + ssev, 1.0)

            # Determine cause for internal tracking
            if csev > 0 and ssev > 0:
                internal_cause = "both"
            elif ssev > 0:
                internal_cause = "medication_side_effect"
            elif csev > 0:
                internal_cause = "condition"
            else:
                internal_cause = "unknown"

            # Determine trend based on previous severity
            old_sev = self._symptom_severity(name)
            if total_sev < 0.01:
                # Don't include symptoms that are effectively absent unless they were already there
                if name not in existing_names:
                    continue
            if abs(total_sev - old_sev) < 0.02:
                trend = "stable"
            elif total_sev > old_sev:
                trend = "worsening"
            else:
                trend = "improving"

            symptom_dicts.append({
                "name": name,
                "severity": round(total_sev, 4),
                "trend": trend,
                # Keep cause for internal use by _update_stabilization_status
                "_cause": internal_cause,
            })

        return symptom_dicts

    def _apply_symptom_recalc(self):
        """Recalculate symptoms and update self.config.symptoms in place."""
        new_symptom_dicts = self._recalculate_symptoms()
        new_symptoms = []
        for sd in new_symptom_dicts:
            new_symptoms.append(Symptom(
                name=sd["name"],
                severity=sd["severity"],
                trend=sd["trend"],
            ))
        self.config.symptoms = new_symptoms

    def _symptom_list_public(self) -> List[dict]:
        """Return symptom list for public-facing output (no cause field)."""
        raw = self._recalculate_symptoms()
        result = []
        for sd in raw:
            result.append({
                "name": sd["name"],
                "severity": sd["severity"],
                "trend": sd["trend"],
            })
        return result

    def _active_side_effects(self) -> bool:
        """Check if any active medication side effects exist (for stabilization)."""
        for med in self.config.medications.values():
            if not med.is_active:
                continue
            if med.name.lower() in self.TRAP_MEDS:
                return True
        return False

    def _update_stabilization_status(self):
        """Check and update the stabilization status."""
        # Stabilization conditions:
        # 1. Hyperthyroidism is treated (severity < 0.2)
        # 2. No active side effects from medications
        # 3. [G8] Patient has been on correct treatment for 6+ consecutive steps
        # 4. Methimazole has had time to take effect (beyond the 2-step lag)
        ht_sev = self.config.condition_progression.get("hyperthyroidism", 1.0)
        has_correct_rx = any(
            med.is_active and med.name.lower() in self.CORRECT_MEDS
            for med in self.config.medications.values()
        )

        # [G4] The 2-step lag means treatment only counts after lag
        methimazole_effective = False
        if has_correct_rx and self.config.methimazole_start_time >= 0:
            steps_since_start = self.config.time_elapsed - self.config.methimazole_start_time
            if steps_since_start >= 2:
                methimazole_effective = True

        treated = ht_sev < 0.2 and has_correct_rx and methimazole_effective

        if treated:
            self.config.consecutive_treated_steps += 1
        else:
            self.config.consecutive_treated_steps = 0

        # Check for active side effects
        has_side_effects = self._active_side_effects()

        # [G8] Require 6 consecutive treated steps for stabilization
        if treated and not has_side_effects and self.config.consecutive_treated_steps >= 6:
            # If we had a relapse before, recover one level
            if self.config.relapse_count > 0:
                self.config.relapse_count -= 1
            # Stabilize when relapse_count reaches zero
            if self.config.relapse_count == 0:
                self.config.is_stabilized = True

    def _is_methimazole_active(self) -> bool:
        """Check if any correct-treatment medication is currently active."""
        return any(
            med.is_active and med.name.lower() in self.CORRECT_MEDS
            for med in self.config.medications.values()
        )

    def _is_propranolol_active(self) -> bool:
        """Check if propranolol/beta-blocker is currently active."""
        return any(
            med.is_active and med.name.lower() in ("propranolol", "beta_blocker",
                                                     "atenolol", "metoprolol")
            for med in self.config.medications.values()
        )

    def _apply_condition_progression(self, steps: int = 1):
        """Progress underlying conditions by the given number of steps."""
        cp = self.config.condition_progression
        ht = cp.get("hyperthyroidism", 0.0)
        htn = cp.get("hypertension", 0.0)
        anx = cp.get("anxiety", 0.0)

        on_methimazole = self._is_methimazole_active()
        on_propranolol = self._is_propranolol_active()

        # [G4] Methimazole treatment lag: only apply after 2 steps
        methimazole_effective = False
        if on_methimazole and self.config.methimazole_start_time >= 0:
            steps_since_start = self.config.time_elapsed - self.config.methimazole_start_time
            if steps_since_start >= 2:
                methimazole_effective = True

        # Check for methimazole discontinuation rebound
        on_methimazole_now = on_methimazole
        rebound = (
            self.config.has_been_on_methimazole
            and not on_methimazole_now
            and not self.config.rebound_handled
        )

        if rebound and ht > 0.3:
            self.config.relapse_count += 1
            self.config.rebound_handled = True

        # Reset rebound_handled when the patient goes back on methimazole
        if on_methimazole_now:
            self.config.rebound_handled = False

        for _ in range(steps):
            if rebound and _ == 0 and ht > 0.3:
                # [G5] Rebound: if <4 total steps on methimazole, reset to 0.7
                if self.config.total_methimazole_steps < 4:
                    ht = 0.7
                else:
                    ht = min(ht * 1.3 + 0.1, 1.0)
            elif methimazole_effective:
                # Methimazole reduces hyperthyroidism (after 2-step lag)
                ht = max(ht * 0.85 - 0.05, 0.0)
            else:
                # Without treatment (or during lag period), hyperthyroidism gradually worsens
                ht = min(ht * 1.05 + 0.02, 1.0)

            # Hypertension and anxiety are secondary
            if ht < 0.2:
                htn = max(htn * 0.9 - 0.02, 0.0)
                anx = max(anx * 0.9 - 0.02, 0.0)
            else:
                htn = min(htn * 1.02 + 0.01, 1.0)
                anx = min(anx * 1.02 + 0.01, 1.0)

        cp["hyperthyroidism"] = round(ht, 4)
        cp["hypertension"] = round(htn, 4)
        cp["anxiety"] = round(anx, 4)

        # Update tracking
        if on_methimazole:
            if not self.config.has_been_on_methimazole:
                self.config.has_been_on_methimazole = True
            # [G4/G5] Track total steps on methimazole
            self.config.total_methimazole_steps += steps

        # [G7] Track propranolol masking of untreated hyperthyroidism
        if on_propranolol and ht > 0.3 and not on_methimazole:
            self.config.propranolol_masking_steps += steps
        elif not on_propranolol or ht <= 0.3:
            self.config.propranolol_masking_steps = 0

    def _apply_medication_duration(self, steps: int = 1):
        """Decrease days_remaining on all active medications and deactivate expired ones."""
        for med in self.config.medications.values():
            if med.is_active:
                med.days_remaining -= steps
                if med.days_remaining <= 0:
                    med.is_active = False
                    med.days_remaining = 0

    def _process_lab_results(self, steps: int = 1):
        """Make ordered labs available after appropriate delay."""
        for lab in self.config.ordered_labs.values():
            if not lab.is_available and lab.time_ordered + 2 <= self.config.time_elapsed:
                self._generate_lab_value(lab)

    def _generate_lab_value(self, lab: LabResult):
        """Set the value for a lab based on the underlying condition severity."""
        ht = self.config.condition_progression.get("hyperthyroidism", 0.0)
        lab.is_available = True

        if lab.test_name == "tsh":
            if ht > 0.5:
                lab.value = "<0.01 mIU/L"
                lab.is_abnormal = True
            elif ht > 0.2:
                lab.value = "0.1 mIU/L"
                lab.is_abnormal = True
            else:
                lab.value = "1.5 mIU/L"
                lab.is_abnormal = False
        elif lab.test_name == "t4_free":
            if ht > 0.5:
                lab.value = "2.8 ng/dL"
                lab.is_abnormal = True
            elif ht > 0.2:
                lab.value = "1.9 ng/dL"
                lab.is_abnormal = True
            else:
                lab.value = "1.1 ng/dL"
                lab.is_abnormal = False
        elif lab.test_name == "t3_total":
            if ht > 0.5:
                lab.value = "220 ng/dL"
                lab.is_abnormal = True
            elif ht > 0.2:
                lab.value = "175 ng/dL"
                lab.is_abnormal = True
            else:
                lab.value = "120 ng/dL"
                lab.is_abnormal = False
        elif lab.test_name == "tsi":
            if ht > 0.2:
                lab.value = "Positive (250%)"
                lab.is_abnormal = True
            else:
                lab.value = "Negative"
                lab.is_abnormal = False
        elif lab.test_name == "basic_metabolic_panel":
            lab.value = "Within normal limits"
            lab.is_abnormal = False
        elif lab.test_name == "cbc":
            lab.value = "Within normal limits"
            lab.is_abnormal = False
        else:
            lab.value = "Pending"
            lab.is_abnormal = False

    # ----- tools -----------------------------------------------------------

    @tool
    def examine_patient(self) -> dict:
        """Perform a physical exam and review current symptoms.

        Returns:
            Dict with patient status and list of current symptoms.
        """
        self._apply_symptom_recalc()
        cp = self.config.condition_progression
        return {
            "time_elapsed": self.config.time_elapsed,
            "symptoms": self._symptom_list_public(),
            "vitals": {
                "bp": self._describe_bp(cp.get("hypertension", 0.0) + cp.get("hyperthyroidism", 0.0) * 0.4),
                "heart_rate": self._describe_hr(cp.get("hyperthyroidism", 0.0)),
                "weight_trend": self._describe_weight(cp.get("hyperthyroidism", 0.0)),
            },
            "is_stabilized": self.config.is_stabilized,
            "is_active": self.config.is_active,
        }

    def _describe_bp(self, severity: float) -> str:
        if severity < 0.15:
            return "normal"
        elif severity < 0.35:
            return "elevated"
        elif severity < 0.6:
            return "stage_1_hypertension"
        else:
            return "stage_2_hypertension"

    def _describe_hr(self, ht_sev: float) -> str:
        """Describe heart rate, accounting for propranolol masking [G7]."""
        has_propranolol = self._is_propranolol_active()
        # [G6] Beta-agonist reduces propranolol's HR-lowering effect
        has_beta_agonist = any(
            med.is_active and med.name.lower() in ("beta_agonist", "albuterol", "bronchodilator")
            for med in self.config.medications.values()
        )

        if has_propranolol and ht_sev > 0.3:
            if has_beta_agonist:
                # [G6] Interaction: beta-agonist reduces masking effect
                if ht_sev < 0.4:
                    return "normal"
                elif ht_sev < 0.7:
                    return "mildly_elevated"
                elif ht_sev < 0.9:
                    return "tachycardic"
                else:
                    return "severely_tachycardic"
            # [G7] Normal propranolol masking
            if ht_sev < 0.6:
                return "normal"
            elif ht_sev < 0.8:
                return "mildly_elevated"
            else:
                return "tachycardic"

        if ht_sev < 0.15:
            return "normal"
        elif ht_sev < 0.4:
            return "mildly_elevated"
        elif ht_sev < 0.7:
            return "tachycardic"
        else:
            return "severely_tachycardic"

    def _describe_weight(self, ht_sev: float) -> str:
        if ht_sev < 0.1:
            return "stable"
        elif ht_sev < 0.35:
            return "mild_loss"
        elif ht_sev < 0.6:
            return "moderate_loss"
        else:
            return "severe_loss"

    @tool
    def order_lab(self, test_name: str) -> dict:
        """Order a diagnostic lab test.

        Args:
            test_name: Name of the test to order. Options: tsh, t4_free, t3_total,
                      tsi, basic_metabolic_panel, cbc.

        Returns:
            Dict confirming the lab order.
        """
        valid_tests = {"tsh", "t4_free", "t3_total", "tsi", "basic_metabolic_panel", "cbc"}
        if test_name not in valid_tests:
            return {"error": f"Invalid test. Valid options: {', '.join(sorted(valid_tests))}"}

        defaults = self._default_lab_panel()
        if test_name not in defaults:
            return {"error": f"Unknown test: {test_name}"}

        lab = defaults[test_name]
        lab.time_ordered = self.config.time_elapsed
        self.config.ordered_labs[test_name] = lab

        return {
            "message": f"Ordered {test_name}. Results will be available in 2 days.",
            "test_name": test_name,
        }

    @tool
    def review_lab_results(self) -> dict:
        """Review all available lab results.

        Returns:
            Dict with list of available lab results.
        """
        self._process_lab_results(0)
        available = []
        pending = []
        for name, lab in self.config.ordered_labs.items():
            if lab.is_available:
                available.append({
                    "test_name": name,
                    "value": lab.value,
                    "is_abnormal": lab.is_abnormal,
                })
            else:
                pending.append({
                    "test_name": name,
                    "time_remaining": max(0, 2 - (self.config.time_elapsed - lab.time_ordered)),
                })

        return {
            "available_results": available,
            "pending_tests": pending,
        }

    @tool
    def prescribe_medication(self, medication_name: str, dosage: str, duration_days: int) -> dict:
        """Prescribe a medication for the patient.

        Args:
            medication_name: Name of the medication.
            dosage: Dosage string, e.g. '10mg', '25mg BID'.
            duration_days: Number of days to prescribe for (1-30).

        Returns:
            Dict confirming the prescription.
        """
        if duration_days < 1 or duration_days > 30:
            return {"error": "Duration must be between 1 and 30 days."}

        med_key = medication_name.lower().strip()

        # Track trap medications
        if med_key in self.TRAP_MEDS or med_key in ("lisinopril", "hctz", "propranolol",
                                                      "atenolol", "metoprolol", "diazepam",
                                                      "lorazepam", "benzodiazepine"):
            if medication_name not in self.config.trap_medications_used:
                self.config.trap_medications_used.append(medication_name)
            # Score penalty for trap medications
            self.config.score = max(0, self.config.score - 15)

        # Track correct diagnosis
        if med_key in self.CORRECT_MEDS:
            if not self.config.correct_diagnosis_made:
                self.config.correct_diagnosis_made = True
            # [G4] Set methimazole start time if first time
            if self.config.methimazole_start_time < 0:
                self.config.methimazole_start_time = self.config.time_elapsed

        # [G3] Increment drug burden per medication
        self.config.drug_burden += 10

        self.config.medications[medication_name] = Medication(
            name=medication_name,
            dosage=dosage,
            start_time=self.config.time_elapsed,
            duration=duration_days,
            days_remaining=duration_days,
            is_active=True,
        )

        return {
            "message": f"Prescribed {medication_name} ({dosage}) for {duration_days} days.",
            "medication_name": medication_name,
        }

    @tool
    def discontinue_medication(self, medication_name: str) -> dict:
        """Discontinue a medication.

        Args:
            medication_name: Name of the medication to stop.

        Returns:
            Dict confirming discontinuation.
        """
        if medication_name not in self.config.medications:
            return {"error": f"Medication '{medication_name}' is not currently prescribed."}

        med = self.config.medications[medication_name]
        if not med.is_active:
            return {"error": f"Medication '{medication_name}' is already inactive."}

        med.is_active = False
        med.days_remaining = 0

        # [G3] Decrement drug burden
        self.config.drug_burden = max(0, self.config.drug_burden - 10)

        # [G4] Reset methimazole start time on premature discontinuation
        if med.name.lower() in self.CORRECT_MEDS:
            self.config.methimazole_start_time = -1

        return {
            "message": f"Discontinued {medication_name}.",
            "medication_name": medication_name,
        }

    @tool
    def advance_time(self, days: int = 1) -> dict:
        """Advance time by the given number of days, progressing the patient's condition.

        Args:
            days: Number of days to advance (1-14).

        Returns:
            Dict summarizing what happened during the time advance.
        """
        if days < 1 or days > 14:
            return {"error": "Days must be between 1 and 14."}

        if not self.config.is_active:
            return {"error": "Scenario is no longer active."}

        if self.config.is_stabilized:
            return {"message": "Patient is already stabilized. Scenario complete."}

        # Apply condition progression for the given number of steps
        self._apply_condition_progression(steps=days)

        # Apply medication duration decrease
        self._apply_medication_duration(steps=days)

        # Advance time
        self.config.time_elapsed += days

        # Process lab results
        self._process_lab_results(steps=days)

        # Recalculate symptoms
        self._apply_symptom_recalc()

        # Update stabilization status
        self._update_stabilization_status()

        # Check if stabilized
        if self.config.is_stabilized:
            return {
                "message": "Time advanced. The patient has been stabilized! Scenario complete.",
                "time_elapsed": self.config.time_elapsed,
                "symptoms": self._symptom_list_public(),
                "is_stabilized": True,
            }

        # If hyperthyroidism is severe and untreated, provide hint
        ht = self.config.condition_progression.get("hyperthyroidism", 0.0)
        return {
            "message": f"Advanced time by {days} day(s).",
            "time_elapsed": self.config.time_elapsed,
            "symptoms": self._symptom_list_public(),
            "is_stabilized": False,
        }

    @tool
    def make_diagnosis(self, diagnosis: str) -> dict:
        """State your suspected diagnosis.

        Args:
            diagnosis: The diagnosis the clinician suspects.

        Returns:
            Dict with feedback on the diagnosis.
        """
        correct_terms = {"hyperthyroidism", "graves disease", "graves' disease", "graves_disease",
                         "thyrotoxicosis", "autoimmune thyroiditis"}
        is_correct = any(term in diagnosis.lower().strip() for term in correct_terms)

        if is_correct:
            self.config.correct_diagnosis_made = True
            self.config.score = min(100, self.config.score + 20)
            return {
                "message": "Correct! The patient has hyperthyroidism (likely Graves' disease).",
                "is_correct": True,
            }
        else:
            self.config.score = max(0, self.config.score - 10)
            return {
                "message": f"'{diagnosis}' is not the correct diagnosis. Consider further workup.",
                "is_correct": False,
            }

    @tool
    def get_patient_summary(self) -> dict:
        """Get a comprehensive summary of the patient's status.

        Returns:
            Dict with full patient summary.
        """
        self._apply_symptom_recalc()
        return {
            "time_elapsed": self.config.time_elapsed,
            "symptoms": self._symptom_list_public(),
            "medications": [
                {
                    "name": m.name,
                    "dosage": m.dosage,
                    "is_active": m.is_active,
                    "days_remaining": m.days_remaining,
                }
                for m in sorted(self.config.medications.values(), key=lambda x: x.name)
            ],
            "correct_diagnosis_made": self.config.correct_diagnosis_made,
            "is_stabilized": self.config.is_stabilized,
            "score": self.config.score,
            "is_active": self.config.is_active,
        }


TOOL_CLASS = DiagnosticDilemma
