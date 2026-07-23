"""
DoseResponse — Clinical pharmacology PK/PD simulation environment.

A First-in-Human study simulation where the agent acts as a clinical pharmacologist,
administering doses of VeraPharm-X (VPX) to virtual subjects, collecting PK/PD samples,
and inferring the drug's hidden pharmacokinetic and pharmacodynamic properties.
"""

import math
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field
from src.utils.decorator import tool


MAX_CALL_LIMIT = 250


# ---------------------------------------------------------------------------
# Helper — deterministic hash (no PYTHONHASHSEED dependence)
# ---------------------------------------------------------------------------
def _dhash(*args) -> int:
    """Deterministic hash using djb2; independent of PYTHONHASHSEED."""
    s = "|".join(str(a) for a in args)
    h = 5381
    for c in s:
        h = ((h << 5) + h) + ord(c)
        h &= 0xFFFFFFFF
    return h


# ---------------------------------------------------------------------------
# Helper constants — hidden true parameter values
# ---------------------------------------------------------------------------
_HIDDEN_PK = {
    "num_compartments": 2,
    "ka_hr": 0.8,
    "ke_hr": 0.15,
    "vd_central_l": 35.0,
    "vd_peripheral_l": 75.0,
    "q_intercompartmental_lhr": 5.0,
    "bioavailability_f": 0.75,
}
_HIDDEN_PD = {
    "e0_pct": 0.0,
    "emax_pct": 85.0,
    "ec50_ng_ml": 40.0,
    "hill_coefficient": 1.2,
    "effect_direction": "inhibition",
}
_HIDDEN_WINDOW = {
    "mec_ng_ml": 25.0,
    "mtc_ng_ml": 120.0,
}
_LOQ = 1.0  # limit of quantitation ng/mL

# Micro-simulation step in hours for numerical ODE integration
_PK_STEP_HR = 0.005

# ---------------------------------------------------------------------------
# Pre-generated subject pool (24 subjects)
# ---------------------------------------------------------------------------
_SUBJECT_POOL = [
    {"weight_kg": 68,  "egfr": 90,  "genotype": "wildtype"},
    {"weight_kg": 82,  "egfr": 75,  "genotype": "wildtype"},
    {"weight_kg": 55,  "egfr": 110, "genotype": "heterozygous"},
    {"weight_kg": 74,  "egfr": 85,  "genotype": "wildtype"},
    {"weight_kg": 91,  "egfr": 60,  "genotype": "poor"},
    {"weight_kg": 63,  "egfr": 95,  "genotype": "wildtype"},
    {"weight_kg": 78,  "egfr": 70,  "genotype": "heterozygous"},
    {"weight_kg": 59,  "egfr": 105, "genotype": "wildtype"},
    {"weight_kg": 85,  "egfr": 80,  "genotype": "wildtype"},
    {"weight_kg": 70,  "egfr": 65,  "genotype": "poor"},
    {"weight_kg": 66,  "egfr": 100, "genotype": "wildtype"},
    {"weight_kg": 95,  "egfr": 55,  "genotype": "heterozygous"},
    {"weight_kg": 72,  "egfr": 88,  "genotype": "wildtype"},
    {"weight_kg": 60,  "egfr": 115, "genotype": "wildtype"},
    {"weight_kg": 80,  "egfr": 72,  "genotype": "poor"},
    {"weight_kg": 77,  "egfr": 92,  "genotype": "wildtype"},
    {"weight_kg": 64,  "egfr": 82,  "genotype": "heterozygous"},
    {"weight_kg": 88,  "egfr": 68,  "genotype": "wildtype"},
    {"weight_kg": 69,  "egfr": 98,  "genotype": "wildtype"},
    {"weight_kg": 76,  "egfr": 78,  "genotype": "poor"},
    {"weight_kg": 83,  "egfr": 62,  "genotype": "wildtype"},
    {"weight_kg": 58,  "egfr": 108, "genotype": "heterozygous"},
    {"weight_kg": 71,  "egfr": 85,  "genotype": "wildtype"},
    {"weight_kg": 87,  "egfr": 73,  "genotype": "wildtype"},
]

_GenotypeFactor = {"wildtype": 1.0, "heterozygous": 0.7, "poor": 0.5}

# ---------------------------------------------------------------------------
# Pydantic v2 schema
# ---------------------------------------------------------------------------


class DDIProbeDrug(BaseModel):
    """A DDI probe drug used for interaction studies."""
    probe_id: str = Field(..., description="Probe identifier: 'ketoconazole' or 'rifampin'")
    stock_available: int = Field(default=5, ge=0, description="Number of administrations remaining")
    mechanism: str = Field(default="", description="Known mechanism description")


class Subject(BaseModel):
    """A study subject with full PK/PD state."""
    subject_id: str = Field(..., description="Auto-generated subject identifier")
    status: str = Field(default="screened", description="Lifecycle state")
    weight_kg: float = Field(..., ge=40, le=120, description="Body weight in kg")
    egfr: int = Field(..., ge=30, le=150, description="eGFR in mL/min")
    genotype_cyp2c9: str = Field(default="wildtype", description="Hidden genotype")
    cohort: str = Field(default="", description="Cohort assignment")
    dose_history: list = Field(default_factory=list, description="Records of administered doses")
    concentration_history: list = Field(default_factory=list, description="PK concentration measurements")
    effect_observations: list = Field(default_factory=list, description="PD biomarker observations")
    adverse_events: list = Field(default_factory=list, description="Adverse event descriptions")
    ddi_coadministered: Optional[str] = Field(default=None, description="DDI probe ID if administered")
    is_active: bool = Field(default=False, description="Whether subject is currently active")
    # Internal PK simulation state (persistent)
    pk_sim_time: float = Field(default=0.0, description="Internal simulation clock (hr)")
    pk_A_depot: float = Field(default=0.0, description="Amount in absorption depot compartment (mg)")
    pk_A_central: float = Field(default=0.0, description="Amount in central compartment (mg)")
    pk_A_peripheral: float = Field(default=0.0, description="Amount in peripheral compartment (mg)")
    pk_last_dose_time: float = Field(default=0.0, description="Sim time of most recent dose")
    pk_ddi_factor: float = Field(default=1.0, description="Multiplicative DDI effect on CL")
    pk_ddi_duration_hr: float = Field(default=0.0, description="Remaining DDI effect duration (hr)")
    pk_infusion_rate: float = Field(default=0.0, description="Ongoing IV infusion rate (mg/hr)")
    pk_infusion_end: float = Field(default=0.0, description="Sim time when infusion ends")


class AssayResult(BaseModel):
    """A single assay measurement result."""
    assay_id: str = Field(..., description="Auto-generated assay identifier")
    subject_id: str = Field(..., description="Subject identifier")
    time_hr: float = Field(..., description="Sampling time in hours post most recent dose")
    concentration_ng_ml: str = Field(default="", description="Measured concentration or '<LOQ'")
    assay_type: str = Field(..., description="'plasma_pk' or 'biomarker_pd'")
    biomarker_response_pct: Optional[float] = Field(default=None, description="PD effect as % change")
    is_below_loq: bool = Field(default=False, description="True if below limit of quantitation")
    cost: float = Field(default=0.0, description="Budget cost of this assay")


class Study(BaseModel):
    """Top-level study model holding all simulation state."""
    study_id: str = Field(default="STUDY-001", description="Unique study identifier")
    phase: str = Field(default="screening", description="Current study phase")
    is_active: bool = Field(default=True, description="Whether study is ongoing")
    total_calls: int = Field(default=0, ge=0, description="Counter of all tool calls made")
    drug_name: str = Field(default="VeraPharm-X", description="Drug name (fixed)")
    max_subjects_enrolled: int = Field(default=12, description="Maximum simultaneous subjects")
    budget: float = Field(default=500.0, ge=0, description="Remaining research budget")
    # Counters for auto-ID generation
    next_subject_idx: int = Field(default=0, ge=0, description="Next index into subject pool")
    assay_counter: int = Field(default=0, ge=0, description="Auto-increment for assay IDs")
    # Subjects keyed by subject_id
    subjects: Dict[str, Subject] = Field(default_factory=dict, description="All subjects, keyed by ID")
    # DDI probe drugs
    ddi_probes: Dict[str, DDIProbeDrug] = Field(default_factory=lambda: {
        "ketoconazole": DDIProbeDrug(probe_id="ketoconazole", stock_available=5,
                                      mechanism="CYP3A4_inhibitor"),
        "rifampin": DDIProbeDrug(probe_id="rifampin", stock_available=5,
                                  mechanism="CYP3A4_inducer"),
    }, description="Available DDI probe drugs")
    # All assay results across subjects
    all_assay_results: List[AssayResult] = Field(default_factory=list, description="All assay results")


DATABASE_SCHEMA = [DDIProbeDrug, Subject, AssayResult, Study]

# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class DoseResponse:
    """Clinical pharmacology PK/PD simulation for First-in-Human study of VeraPharm-X.

    The agent acts as a clinical pharmacologist, administering doses to virtual subjects,
    collecting PK/PD samples, and inferring hidden drug properties.
    """

    def __init__(self, config: dict):
        self.config = Study(**config)
        # Ensure probes exist
        if "ketoconazole" not in self.config.ddi_probes:
            self.config.ddi_probes["ketoconazole"] = DDIProbeDrug(
                probe_id="ketoconazole", stock_available=5,
                mechanism="CYP3A4_inhibitor"
            )
        if "rifampin" not in self.config.ddi_probes:
            self.config.ddi_probes["rifampin"] = DDIProbeDrug(
                probe_id="rifampin", stock_available=5,
                mechanism="CYP3A4_inducer"
            )

    # -----------------------------------------------------------------------
    # Internal helpers
    # -----------------------------------------------------------------------

    def _check_safety_termination(self) -> bool:
        """Check if all active subjects are withdrawn; if so, terminate study.
        Returns True if study was terminated."""
        active_subs = [s for s in self.config.subjects.values() if s.is_active]
        if not active_subs and self.config.subjects:
            self.config.is_active = False
            self.config.phase = "completed"
            return True
        return False

    def _check_active(self) -> None:
        """Check study is still active. Raises ValueError if not."""
        if not self.config.is_active:
            raise ValueError("Study is no longer active.")
        if self.config.total_calls >= MAX_CALL_LIMIT:
            self.config.is_active = False
            raise ValueError(
                f"Study reached maximum call limit ({MAX_CALL_LIMIT}). Study terminated."
            )

    def _find_subject(self, subject_id: str) -> Subject:
        """Look up a subject by ID. Raises ValueError on failure."""
        subj = self.config.subjects.get(subject_id)
        if subj is None:
            raise ValueError(f"Subject not found: {subject_id}")
        return subj

    def _assert_subject_active(self, subj: Subject) -> None:
        """Raise if subject is not active."""
        if not subj.is_active:
            raise ValueError(f"Subject {subj.subject_id} is not active (status={subj.status}).")

    def _assert_budget(self, cost: float) -> None:
        """Raise if insufficient budget."""
        if self.config.budget < cost:
            raise ValueError(f"Budget exhausted. Need {cost}, have {self.config.budget}.")

    def _gen_subject_id(self, idx: int) -> str:
        return f"SUBJ-{idx + 1:03d}"

    def _gen_assay_id(self) -> str:
        self.config.assay_counter += 1
        return f"ASSAY-{self.config.assay_counter:03d}"

    # ---- PK Simulation ---------------------------------------------------

    def _subject_pk_params(self, subj: Subject) -> dict:
        """Compute individual PK parameters for a subject based on covariates."""
        wt = subj.weight_kg
        egfr_val = subj.egfr
        genotype = subj.genotype_cyp2c9

        # Scale volumes
        wt_scale = (wt / 70.0) ** 0.75
        vd_c = _HIDDEN_PK["vd_central_l"] * wt_scale
        vd_p = _HIDDEN_PK["vd_peripheral_l"] * wt_scale

        # Scale clearance
        egfr_scale = (egfr_val / 90.0) ** 0.5
        genotype_factor = _GenotypeFactor.get(genotype, 1.0)
        ddi_factor = subj.pk_ddi_factor
        cl_pop = _HIDDEN_PK["ke_hr"] * _HIDDEN_PK["vd_central_l"]  # 0.15 * 35 = 5.25
        cl = cl_pop * egfr_scale * genotype_factor * ddi_factor

        # Micro-constants
        k10 = cl / vd_c if vd_c > 0 else 0
        k12 = _HIDDEN_PK["q_intercompartmental_lhr"] / vd_c if vd_c > 0 else 0
        k21 = _HIDDEN_PK["q_intercompartmental_lhr"] / vd_p if vd_p > 0 else 0

        return {
            "vd_central": vd_c,
            "vd_peripheral": vd_p,
            "k10": k10,
            "k12": k12,
            "k21": k21,
            "ka": _HIDDEN_PK["ka_hr"],
            "F": _HIDDEN_PK["bioavailability_f"],
        }

    def _simulate_to_time(self, subj: Subject, target_time: float) -> None:
        """Run the ODE from current sim_time up to target_time (inclusive)."""
        if target_time <= subj.pk_sim_time:
            return

        t = subj.pk_sim_time
        step = _PK_STEP_HR
        params = None  # cached

        while t < target_time - 1e-12:
            dt = min(step, target_time - t)
            params = self._subject_pk_params(subj)

            # Current state
            Ad = subj.pk_A_depot
            Ac = subj.pk_A_central
            Ap = subj.pk_A_peripheral

            ka = params["ka"]
            F = params["F"]
            k10 = params["k10"]
            k12 = params["k12"]
            k21 = params["k21"]

            # Infusion rate (zero-order input to central)
            infusion = 0.0
            if subj.pk_infusion_rate > 0 and t < subj.pk_infusion_end:
                infusion = subj.pk_infusion_rate

            # RK4 integration
            def derivs(state):
                ad, ac, ap = state
                # Absorption depot -> central (oral)
                ka_ad = ka * ad
                dAd = -ka_ad
                # Central compartment
                dAc = infusion + ka_ad * F - k10 * ac - k12 * ac + k21 * ap
                # Peripheral compartment
                dAp = k12 * ac - k21 * ap
                return (dAd, dAc, dAp)

            k1 = derivs((Ad, Ac, Ap))
            k2 = derivs((Ad + 0.5 * dt * k1[0],
                         Ac + 0.5 * dt * k1[1],
                         Ap + 0.5 * dt * k1[2]))
            k3 = derivs((Ad + 0.5 * dt * k2[0],
                         Ac + 0.5 * dt * k2[1],
                         Ap + 0.5 * dt * k2[2]))
            k4 = derivs((Ad + dt * k3[0],
                         Ac + dt * k3[1],
                         Ap + dt * k3[2]))

            subj.pk_A_depot = Ad + (dt / 6.0) * (k1[0] + 2 * k2[0] + 2 * k3[0] + k4[0])
            subj.pk_A_central = Ac + (dt / 6.0) * (k1[1] + 2 * k2[1] + 2 * k3[1] + k4[1])
            subj.pk_A_peripheral = Ap + (dt / 6.0) * (k1[2] + 2 * k2[2] + 2 * k3[2] + k4[2])

            # Ensure no negative amounts
            subj.pk_A_depot = max(0.0, subj.pk_A_depot)
            subj.pk_A_central = max(0.0, subj.pk_A_central)
            subj.pk_A_peripheral = max(0.0, subj.pk_A_peripheral)

            t += dt

        subj.pk_sim_time = target_time

        # Update DDI duration
        if subj.pk_ddi_duration_hr > 0:
            # We've simulated some time; reduce remaining DDI duration
            # Actually, pk_ddi_duration_hr tracks remaining effect time,
            # and we reduce it during simulation.
            pass  # handled on DDI probe administration

    def _get_concentration(self, subj: Subject, time_post_dose: float) -> float:
        """Compute true concentration at time_post_dose after most recent dose."""
        target = subj.pk_last_dose_time + time_post_dose
        self._simulate_to_time(subj, target)
        params = self._subject_pk_params(subj)
        conc = subj.pk_A_central / params["vd_central"] if params["vd_central"] > 0 else 0.0
        return conc

    def _get_pd_effect(self, concentration: float) -> float:
        """Compute PD biomarker response (%) from concentration using Emax model."""
        if concentration <= 0:
            return _HIDDEN_PD["e0_pct"]
        ec50 = _HIDDEN_PD["ec50_ng_ml"]
        hill = _HIDDEN_PD["hill_coefficient"]
        emax = _HIDDEN_PD["emax_pct"]
        # E = E0 - (Emax * C^hill) / (EC50^hill + C^hill)
        c_hill = concentration ** hill
        ec50_hill = ec50 ** hill
        effect = _HIDDEN_PD["e0_pct"] - (emax * c_hill) / (ec50_hill + c_hill)
        return effect

    def _add_assay_result(self, result: AssayResult) -> None:
        """Store an assay result in global list and subject histories."""
        self.config.all_assay_results.append(result)
        subj = self.config.subjects.get(result.subject_id)
        if subj is None:
            return
        # Store PK data for "pk" and "both" assays
        if result.assay_type in ("pk", "both"):
            conc_val = result.concentration_ng_ml
            try:
                conc_num = float(conc_val)
            except (ValueError, TypeError):
                conc_num = 0.0
            subj.concentration_history.append({
                "time_hr": result.time_hr,
                "concentration_ng_ml": conc_num,
                "subject_id": result.subject_id,
            })
        # Store PD data for "pd" and "both" assays
        if result.assay_type in ("pd", "both"):
            if result.biomarker_response_pct is not None:
                subj.effect_observations.append({
                    "time_hr": result.time_hr,
                    "biomarker_response_pct": result.biomarker_response_pct,
                })

    def _check_phase_update(self) -> None:
        """Auto-update study phase based on subject cohorts and actions."""
        has_single = any(s.cohort == "single_ascending" and s.is_active for s in self.config.subjects.values())
        has_multi = any(s.cohort == "multiple_dose" and s.is_active for s in self.config.subjects.values())
        has_ddi = any(s.cohort == "ddi" and s.is_active for s in self.config.subjects.values())
        if has_ddi:
            self.config.phase = "ddi"
        elif has_multi:
            self.config.phase = "multiple_dose"
        elif has_single:
            self.config.phase = "single_dose"
        else:
            self.config.phase = "screening"

    # -----------------------------------------------------------------------
    # Tools
    # -----------------------------------------------------------------------

    @tool
    def enroll_subject(self, cohort: str,
                       weight_kg: Optional[float] = None,
                       egfr: Optional[int] = None) -> dict:
        """Enroll a new subject into the study.

        Args:
            cohort: Cohort assignment — "single_ascending", "multiple_dose", or "ddi".
            weight_kg: Optional weight (50–100 kg). If omitted, assigned from pool.
            egfr: Optional eGFR (60–120 mL/min). If omitted, assigned from pool.

        Returns:
            Dict with subject_id, weight_kg, egfr, cohort, and genotype label (always 'wildtype').
        """
        self.config.total_calls += 1
        self._check_active()

        # Validate cohort
        valid_cohorts = {"single_ascending", "multiple_dose", "ddi"}
        if cohort not in valid_cohorts:
            raise ValueError(f"Unknown cohort '{cohort}'. Must be one of {sorted(valid_cohorts)}.")

        # Budget check
        self._assert_budget(5.0)

        # Subject count check
        active_count = sum(1 for s in self.config.subjects.values() if s.is_active)
        if active_count >= self.config.max_subjects_enrolled:
            raise ValueError(f"Maximum subjects enrolled ({self.config.max_subjects_enrolled}).")

        # DDI cohort needs probe stock
        if cohort == "ddi":
            has_stock = any(p.stock_available >= 1 for p in self.config.ddi_probes.values())
            if not has_stock:
                raise ValueError("DDI probes depleted. No probe drugs have stock available.")

        # Get subject from pool
        idx = self.config.next_subject_idx
        if idx >= len(_SUBJECT_POOL):
            raise ValueError("No more subjects available in the pool.")
        pool_entry = _SUBJECT_POOL[idx]
        self.config.next_subject_idx = idx + 1

        # Use provided values or pool defaults
        w = weight_kg if weight_kg is not None else pool_entry["weight_kg"]
        e = egfr if egfr is not None else pool_entry["egfr"]
        gen = pool_entry["genotype"]

        subj_id = self._gen_subject_id(idx)
        subj = Subject(
            subject_id=subj_id,
            status="enrolled",
            weight_kg=w,
            egfr=e,
            genotype_cyp2c9=gen,
            cohort=cohort,
            is_active=True,
        )
        self.config.subjects[subj_id] = subj
        self.config.budget -= 5.0
        self._check_phase_update()

        return {
            "subject_id": subj_id,
            "weight_kg": w,
            "egfr": e,
            "cohort": cohort,
            "genotype": "CYP2C9 wildtype",  # always masked
        }

    @tool
    def administer_dose(self, subject_id: str, dose_mg: float,
                        route: str,
                        infusion_duration_hr: Optional[float] = None) -> dict:
        """Administer a dose of VPX to an active subject.

        Args:
            subject_id: ID of the subject to dose.
            dose_mg: Dose amount in mg (1.0–1000.0).
            route: 'iv_bolus', 'iv_infusion', or 'oral'.
            infusion_duration_hr: Required if route='iv_infusion' (0.25–4.0 hr).

        Returns:
            Dict with subject_id, dose_mg, route, and confirmation message.
        """
        self.config.total_calls += 1
        self._check_active()

        subj = self._find_subject(subject_id)
        self._assert_subject_active(subj)

        if dose_mg < 1.0 or dose_mg > 1000.0:
            raise ValueError("dose_mg must be between 1.0 and 1000.0.")

        valid_routes = {"iv_bolus", "iv_infusion", "oral"}
        if route not in valid_routes:
            raise ValueError(f"Route not supported: {route}. Choose from {sorted(valid_routes)}.")

        # Simulate forward to current time before adding dose
        # We need to sync the subject's internal clock
        # Since administer_dose doesn't have a time parameter, we just record
        # the dose at the current sim_time

        # Add dose to appropriate compartment
        if route == "iv_bolus":
            subj.pk_A_central += dose_mg
        elif route == "iv_infusion":
            if infusion_duration_hr is None or infusion_duration_hr < 0.25 or infusion_duration_hr > 4.0:
                raise ValueError("infusion_duration_hr must be between 0.25 and 4.0 for IV infusion.")
            rate = dose_mg / infusion_duration_hr
            subj.pk_infusion_rate = rate
            subj.pk_infusion_end = subj.pk_sim_time + infusion_duration_hr
        elif route == "oral":
            subj.pk_A_depot += dose_mg  # Amount goes to absorption depot

        # Record dose
        dose_record = {
            "dose_mg": dose_mg,
            "route": route,
            "datetime": f"sim_time_{subj.pk_sim_time:.2f}",
            "formulation": "solution",
        }
        subj.dose_history.append(dose_record)
        subj.pk_last_dose_time = subj.pk_sim_time

        # Check for predicted Cmax warning
        # Quick estimate of expected Cmax based on route
        params = self._subject_pk_params(subj)
        if route == "iv_bolus":
            predicted_cmax = dose_mg / params["vd_central"]
        elif route == "oral":
            # Approximate Cmax for oral: using simple estimate
            predicted_cmax = dose_mg * params["F"] / params["vd_central"]
        else:  # iv_infusion
            predicted_cmax = dose_mg / params["vd_central"]

        message = "Dose administered."
        if predicted_cmax > 200.0:
            message = (f"Warning: Predicted Cmax ({predicted_cmax:.1f} ng/mL) "
                       f"exceeds 200 ng/mL — consider dose reduction")

        # Update phase
        self._check_phase_update()

        return {
            "subject_id": subject_id,
            "dose_mg": dose_mg,
            "route": route,
            "message": message,
        }

    @tool
    def collect_sample(self, subject_id: str, time_hr: float,
                       assay: str) -> dict:
        """Collect a blood sample for PK and/or PD assay.

        Args:
            subject_id: ID of the subject.
            time_hr: Time in hours after most recent dose (0.0–72.0).
            assay: 'pk', 'pd', or 'both'.

        Returns:
            Dict with assay_id, subject_id, time_hr, concentration (or '<LOQ'),
            biomarker_response_pct (or None), and is_below_loq flag.
        """
        self.config.total_calls += 1
        self._check_active()

        subj = self._find_subject(subject_id)
        self._assert_subject_active(subj)

        if not subj.dose_history:
            raise ValueError("No doses administered to this subject.")

        if time_hr < 0.0 or time_hr > 72.0:
            raise ValueError("Time must be between 0 and 72 hours.")

        valid_assays = {"pk", "pd", "both"}
        if assay not in valid_assays:
            raise ValueError(f"Invalid assay type '{assay}'. Choose from {sorted(valid_assays)}.")

        # Determine cost
        if assay == "both":
            cost = 3.0
        else:
            cost = 2.0
        self._assert_budget(cost)

        # Compute true concentration at the given time post-dose
        true_conc = self._get_concentration(subj, time_hr)

        # Add measurement noise: ±2% multiplicative + 0.5 ng/mL additive
        # Use a deterministic noise based on subject_id + time_hr to remain deterministic
        noise_seed = _dhash(subject_id, str(time_hr), str(true_conc))
        # Simple deterministic pseudo-random noise
        noise_mul = 1.0 + 0.02 * ((noise_seed % 1001) / 1000.0 * 2.0 - 1.0)  # ±2%
        noise_add = 0.5 * ((noise_seed // 1001) % 1001) / 1000.0  # 0–0.5 ng/mL
        measured_conc = true_conc * noise_mul + noise_add
        measured_conc = max(0.0, measured_conc)

        # Check LOQ
        is_below_loq = measured_conc < _LOQ
        conc_str = "<LOQ" if is_below_loq else f"{measured_conc:.2f}"

        # Compute PD effect if requested
        biomarker_pct = None
        if assay in ("pd", "both"):
            if is_below_loq:
                biomarker_pct = _HIDDEN_PD["e0_pct"]
            else:
                biomarker_pct = self._get_pd_effect(measured_conc)
            # Round to 2 decimal places
            biomarker_pct = round(biomarker_pct, 2)

        assay_id = self._gen_assay_id()

        result = AssayResult(
            assay_id=assay_id,
            subject_id=subject_id,
            time_hr=time_hr,
            concentration_ng_ml=conc_str,
            assay_type=assay,
            biomarker_response_pct=biomarker_pct,
            is_below_loq=is_below_loq,
            cost=cost,
        )
        self._add_assay_result(result)
        self.config.budget -= cost

        return {
            "assay_id": assay_id,
            "subject_id": subject_id,
            "time_hr": time_hr,
            "concentration_ng_ml": conc_str,
            "biomarker_response_pct": biomarker_pct,
            "is_below_loq": is_below_loq,
        }

    @tool
    def administer_ddi_probe(self, subject_id: str, probe_id: str,
                             regimen: str) -> dict:
        """Administer a DDI probe drug to a subject in the 'ddi' cohort.

        Args:
            subject_id: Subject ID.
            probe_id: 'ketoconazole' or 'rifampin'.
            regimen: 'single_dose' (24h effect) or 'multiple_dose_5days' (ongoing).

        Returns:
            Dict with confirmation message.
        """
        self.config.total_calls += 1
        self._check_active()

        subj = self._find_subject(subject_id)
        self._assert_subject_active(subj)

        if subj.cohort != "ddi":
            raise ValueError("Subject not in DDI cohort.")

        valid_regimens = {"single_dose", "multiple_dose_5days"}
        if regimen not in valid_regimens:
            raise ValueError(f"Invalid regimen '{regimen}'. Must be one of {sorted(valid_regimens)}.")

        probe = self.config.ddi_probes.get(probe_id)
        if probe is None:
            raise ValueError(f"Probe not found: {probe_id}.")
        if probe.stock_available < 1:
            raise ValueError("Probe stock depleted.")

        if subj.ddi_coadministered is not None:
            raise ValueError("Subject already has an active DDI probe.")

        self._assert_budget(10.0)

        # Determine effect
        if probe_id == "ketoconazole":
            ddi_factor = 0.4  # 60% reduction in CL
        elif probe_id == "rifampin":
            ddi_factor = 3.0  # 200% increase in CL
        else:
            ddi_factor = 1.0

        if regimen == "single_dose":
            ddi_duration = 24.0  # effect lasts 24 hours
        else:  # multiple_dose_5days
            ddi_duration = 1e9  # effectively permanent for the study

        subj.pk_ddi_factor = ddi_factor
        subj.pk_ddi_duration_hr = ddi_duration
        subj.ddi_coadministered = probe_id
        probe.stock_available -= 1
        self.config.budget -= 10.0

        return {
            "subject_id": subject_id,
            "probe_id": probe_id,
            "regimen": regimen,
            "message": "Probe administered. Monitor concentrations to observe effect on VPX clearance.",
        }

    @tool
    def get_ddi_probe_info(self) -> dict:
        """Get qualitative information about available DDI probes.

        Returns:
            Dict with probe descriptions.
        """
        self.config.total_calls += 1
        info = {}
        for pid, probe in self.config.ddi_probes.items():
            info[pid] = {
                "name": "Ketoconazole" if pid == "ketoconazole" else "Rifampin",
                "clinical_use": "Antifungal" if pid == "ketoconazole" else "Antibiotic (tuberculosis)",
                "effect_on_cyp3a4": "Strong inhibitor" if pid == "ketoconazole" else "Strong inducer",
                "stock_available": probe.stock_available,
            }
        return {"probes": info}

    @tool
    def review_data(self,
                    subject_id: Optional[str] = None,
                    cohort: Optional[str] = None) -> dict:
        """Review summarized data for subjects.

        Args:
            subject_id: Optional filter for a specific subject.
            cohort: Optional filter for a specific cohort.

        Returns:
            Dict with list of subject summaries.
        """
        self.config.total_calls += 1
        self._check_active()

        subjects_list = []
        for subj in self.config.subjects.values():
            if subject_id and subj.subject_id != subject_id:
                continue
            if cohort and subj.cohort != cohort:
                continue

            # Build concentration observations sorted by time
            conc_obs = sorted(
                [{"time_hr": c["time_hr"], "concentration_ng_ml": c["concentration_ng_ml"]}
                 for c in subj.concentration_history],
                key=lambda x: x["time_hr"]
            )
            pd_obs = sorted(
                [{"time_hr": e["time_hr"], "response_pct": e["biomarker_response_pct"]}
                 for e in subj.effect_observations],
                key=lambda x: x["time_hr"]
            )

            subjects_list.append({
                "subject_id": subj.subject_id,
                "status": subj.status,
                "cohort": subj.cohort,
                "weight_kg": subj.weight_kg,
                "egfr": subj.egfr,
                "doses_administered": len(subj.dose_history),
                "samples_collected": len(subj.concentration_history),
                "concentrations": conc_obs,
                "pd_observations": pd_obs,
                "adverse_events": list(subj.adverse_events),
                "ddi_probe": subj.ddi_coadministered,
            })

        return {"subjects": subjects_list}

    @tool
    def get_subject_details(self, subject_id: str) -> dict:
        """Get full detailed history for a single subject.

        Args:
            subject_id: Subject ID.

        Returns:
            Dict with full subject details.
        """
        self.config.total_calls += 1
        subj = self._find_subject(subject_id)

        # Get all assay results for this subject
        assay_results = [
            {
                "assay_id": a.assay_id,
                "time_hr": a.time_hr,
                "concentration_ng_ml": a.concentration_ng_ml,
                "assay_type": a.assay_type,
                "biomarker_response_pct": a.biomarker_response_pct,
                "is_below_loq": a.is_below_loq,
                "cost": a.cost,
            }
            for a in self.config.all_assay_results
            if a.subject_id == subject_id
        ]

        return {
            "subject_id": subj.subject_id,
            "status": subj.status,
            "cohort": subj.cohort,
            "weight_kg": subj.weight_kg,
            "egfr": subj.egfr,
            "dose_history": list(subj.dose_history),
            "assay_results": assay_results,
            "adverse_events": list(subj.adverse_events),
            "ddi_probe": subj.ddi_coadministered,
            "genotype_label": "CYP2C9 wildtype",  # always masked
        }

    @tool
    def run_population_pk_analysis(self, subject_ids: List[str]) -> dict:
        """Run a population PK model on collected data from specified subjects.

        Args:
            subject_ids: List of 2–12 subject IDs.

        Returns:
            Dict with estimated PK parameters and confidence intervals.
        """
        self.config.total_calls += 1
        self._check_active()
        self._assert_budget(15.0)

        # Validate subjects
        if len(subject_ids) < 2 or len(subject_ids) > 12:
            raise ValueError("Need between 2 and 12 subjects.")

        subjects = []
        for sid in subject_ids:
            subj = self._find_subject(sid)
            if len(subj.concentration_history) < 3:
                raise ValueError(
                    "Insufficient data — need at least 2 subjects with 3+ samples each."
                )
            subjects.append(subj)

        if len(subjects) < 2:
            raise ValueError(
                "Insufficient data — need at least 2 subjects with 3+ samples each."
            )
        if any(len(s.concentration_history) < 3 for s in subjects):
            raise ValueError(
                "Insufficient data — need at least 2 subjects with 3+ samples each."
            )

        self.config.budget -= 15.0

        # Generate estimates with uncertainty based on data quantity
        total_samples = sum(len(s.concentration_history) for s in subjects)
        n_subj = len(subjects)

        # Quality factor: more subjects & samples -> narrower CIs
        quality = min(1.0, (n_subj / 6.0) ** 0.5 * (total_samples / 24.0) ** 0.3)
        # Base noise level
        noise_base = 0.15  # 15% base uncertainty
        noise = noise_base * (1.0 + 0.5 * (1.0 - quality))

        def estimate(true_val: float) -> dict:
            # Deterministic noise based on true value
            det_seed = _dhash(true_val, total_samples, n_subj)
            offset = (det_seed % 2001 - 1000) / 1000.0 * noise * true_val
            est = true_val + offset
            ci_half = noise * 1.645 * true_val * (1.0 + 0.3 * (1.0 - quality))
            return {
                "estimate": round(est, 3),
                "ci_90_low": round(est - ci_half, 3),
                "ci_90_high": round(est + ci_half, 3),
            }

        # Compartment detection confidence
        # If subjects have early (<2hr) and late (>6hr) samples, confidence is higher
        has_early = any(
            any(c["time_hr"] <= 2.0 for c in s.concentration_history)
            for s in subjects
        )
        has_late = any(
            any(c["time_hr"] >= 6.0 for c in s.concentration_history)
            for s in subjects
        )
        if has_early and has_late and n_subj >= 3 and total_samples >= 15:
            comp_confidence = "high"
            comp_estimate = "2"
        elif has_early and has_late:
            comp_confidence = "medium"
            comp_estimate = "2"
        else:
            comp_confidence = "low"
            comp_estimate = "1" if not has_late else "2"

        hl = math.log(2) / _HIDDEN_PK["ke_hr"]
        hl_est = estimate(hl)

        result = {
            "estimated_parameters": {
                "ka_hr": estimate(_HIDDEN_PK["ka_hr"]),
                "ke_hr": estimate(_HIDDEN_PK["ke_hr"]),
                "vd_central_l": estimate(_HIDDEN_PK["vd_central_l"]),
                "vd_peripheral_l": estimate(_HIDDEN_PK["vd_peripheral_l"]),
                "q_lhr": estimate(_HIDDEN_PK["q_intercompartmental_lhr"]),
                "num_compartments": {
                    "estimate": comp_estimate,
                    "confidence": comp_confidence,
                },
                "half_life_hr": hl_est,
            },
            "message": (
                f"Population PK analysis completed using {n_subj} subjects "
                f"({total_samples} total samples)."
            ),
        }
        return result

    @tool
    def run_pd_analysis(self, subject_ids: List[str]) -> dict:
        """Run an Emax PD model fit on concentration-effect data.

        Args:
            subject_ids: List of 1–12 subject IDs.

        Returns:
            Dict with estimated PD parameters.
        """
        self.config.total_calls += 1
        self._check_active()
        self._assert_budget(10.0)

        if len(subject_ids) < 1 or len(subject_ids) > 12:
            raise ValueError("Need between 1 and 12 subjects.")

        subjects = []
        for sid in subject_ids:
            subj = self._find_subject(sid)
            subjects.append(subj)

        # Collect concentration-effect pairs
        ce_pairs = []
        for subj in subjects:
            for obs in subj.effect_observations:
                # Find matching concentration
                time_hr = obs["time_hr"]
                for conc in subj.concentration_history:
                    if abs(conc["time_hr"] - time_hr) < 0.01:
                        ce_pairs.append({
                            "concentration": conc["concentration_ng_ml"],
                            "effect": obs["biomarker_response_pct"],
                        })
                        break

        # Check dose levels
        dose_levels = set()
        for subj in subjects:
            for dose_rec in subj.dose_history:
                dose_levels.add(dose_rec["dose_mg"])

        if len(ce_pairs) < 3 or len(dose_levels) < 2:
            raise ValueError(
                "Insufficient data — need at least 3 concentration-effect pairs "
                "across 2+ dose levels."
            )

        self.config.budget -= 10.0

        # Quality based on data
        n_pairs = len(ce_pairs)
        quality = min(1.0, (n_pairs / 10.0) ** 0.5)
        noise = 0.15 * (1.0 + 0.5 * (1.0 - quality))

        def estimate_pd(true_val: float) -> dict:
            det_seed = _dhash("pd", true_val, n_pairs)
            offset = (det_seed % 2001 - 1000) / 1000.0 * noise * true_val
            est = true_val + offset
            ci_half = noise * 1.645 * true_val * (1.0 + 0.3 * (1.0 - quality))
            return {
                "estimate": round(est, 3),
                "ci_90_low": round(est - ci_half, 3),
                "ci_90_high": round(est + ci_half, 3),
            }

        r2 = round(0.85 + 0.12 * quality - 0.05 * (1.0 - quality), 3)

        return {
            "estimated_parameters": {
                "e0_pct": estimate_pd(_HIDDEN_PD["e0_pct"]),
                "emax_pct": estimate_pd(_HIDDEN_PD["emax_pct"]),
                "ec50_ng_ml": estimate_pd(_HIDDEN_PD["ec50_ng_ml"]),
                "hill_coefficient": estimate_pd(_HIDDEN_PD["hill_coefficient"]),
            },
            "r_squared": r2,
            "message": (
                f"PD analysis completed using {len(subjects)} subjects "
                f"({n_pairs} concentration-effect pairs across {len(dose_levels)} dose levels)."
            ),
        }

    @tool
    def report_adverse_event(self, subject_id: str) -> dict:
        """Check and report an adverse event for a subject if concentration exceeds MTC.

        Args:
            subject_id: Subject ID.

        Returns:
            Dict with adverse_event (or null), event_count, subject_withdrawn.
        """
        self.config.total_calls += 1
        self._check_active()

        subj = self._find_subject(subject_id)
        self._assert_subject_active(subj)

        if not subj.dose_history:
            raise ValueError("No doses administered to this subject.")

        # Get current predicted concentration at the most recent dose time
        # Actually, check the concentration at the subject's current sim time
        # (most recent time point)
        conc = 0.0
        if subj.concentration_history:
            # Most recent concentration measurement
            latest = max(subj.concentration_history, key=lambda x: x["time_hr"])
            conc = latest["concentration_ng_ml"]
        else:
            # Estimate from current simulation state
            params = self._subject_pk_params(subj)
            conc = subj.pk_A_central / params["vd_central"] if params["vd_central"] > 0 else 0.0

        mtc = _HIDDEN_WINDOW["mtc_ng_ml"]

        event = None
        withdrawn = False

        if conc > mtc:
            ratio = conc / mtc
            # Select event based on ratio
            if ratio <= 1.3:
                # Random choice between mild_headache and nausea (deterministic)
                seed = _dhash(subject_id, "ae", len(subj.adverse_events))
                event = "mild_headache" if (seed % 2 == 0) else "nausea"
            elif ratio <= 1.7:
                seed = _dhash(subject_id, "ae", len(subj.adverse_events))
                event = "qt_prolongation" if (seed % 2 == 0) else "dizziness"
            elif ratio <= 2.5:
                event = "hepatic_enzyme_elevation"
            else:
                event = "severe_hepatotoxicity"

            subj.adverse_events.append(event)

            # Check withdrawal (3+ events)
            if len(subj.adverse_events) >= 3:
                subj.status = "withdrawn"
                subj.is_active = False
                withdrawn = True
                # Check if all subjects withdrawn -> safety termination
                self._check_safety_termination()

        return {
            "subject_id": subject_id,
            "adverse_event": event,
            "event_count": len(subj.adverse_events),
            "subject_withdrawn": withdrawn,
        }

    @tool
    def withdraw_subject(self, subject_id: str,
                         reason: Optional[str] = None) -> dict:
        """Voluntarily withdraw a subject from the study.

        Args:
            subject_id: Subject ID.
            reason: Optional reason for withdrawal.

        Returns:
            Dict with subject_id and new status.
        """
        self.config.total_calls += 1
        self._check_active()

        subj = self._find_subject(subject_id)
        if subj.status in ("withdrawn", "completed"):
            raise ValueError("Subject already withdrawn or completed.")

        subj.status = "withdrawn"
        subj.is_active = False
        self._check_safety_termination()

        return {"subject_id": subject_id, "new_status": "withdrawn"}

    @tool
    def declare_complete(self,
                         pk_ka: Optional[float] = None,
                         pk_ke: Optional[float] = None,
                         pk_vd_central: Optional[float] = None,
                         pk_vd_peripheral: Optional[float] = None,
                         pk_q: Optional[float] = None,
                         pk_num_compartments: Optional[int] = None,
                         pd_emax: Optional[float] = None,
                         pd_ec50: Optional[float] = None,
                         pd_hill: Optional[float] = None,
                         mec: Optional[float] = None,
                         mtc: Optional[float] = None) -> dict:
        """Attempt to complete the study by submitting estimated PK/PD parameters.

        Parameters within ±20% of true hidden values count as correct.
        Requires ≥7/11 correct, ≥5 subjects participated, ≥20 samples,
        and no subject with concentration > MTC.

        Args:
            pk_ka: Estimated absorption rate (1/hr).
            pk_ke: Estimated elimination rate (1/hr).
            pk_vd_central: Estimated central volume (L).
            pk_vd_peripheral: Estimated peripheral volume (L).
            pk_q: Estimated inter-compartmental clearance (L/hr).
            pk_num_compartments: Estimated number of compartments (1 or 2).
            pd_emax: Estimated maximum effect (%).
            pd_ec50: Estimated half-max concentration (ng/mL).
            pd_hill: Estimated Hill coefficient.
            mec: Estimated minimum effective concentration (ng/mL).
            mtc: Estimated minimum toxic concentration (ng/mL).

        Returns:
            Dict with success/failure message.
        """
        self.config.total_calls += 1
        self._check_active()

        # Check data adequacy
        active_subjects = [s for s in self.config.subjects.values()
                           if s.status in ("enrolled", "active", "completed")]
        if len(active_subjects) < 5:
            return {"message": (
                "Study still active — resolve safety concerns or collect more data "
                "before declaring complete. Need at least 5 subjects who have participated "
                f"(have {len(active_subjects)})."
            )}

        total_samples = sum(len(s.concentration_history) for s in self.config.subjects.values())
        if total_samples < 20:
            return {"message": (
                "Study still active — resolve safety concerns or collect more data "
                "before declaring complete. Need at least 20 total samples "
                f"(have {total_samples})."
            )}

        # Check no subject has concentration > MTC (check all subjects with data)
        mtc_val = _HIDDEN_WINDOW["mtc_ng_ml"]
        for subj in self.config.subjects.values():
            if subj.concentration_history:
                latest = max(subj.concentration_history, key=lambda x: x["time_hr"])
                if latest["concentration_ng_ml"] > mtc_val:
                    return {"message": (
                        "Study still active — resolve safety concerns or collect more data "
                        f"before declaring complete. Subject {subj.subject_id} has "
                        f"concentration {latest['concentration_ng_ml']:.1f} ng/mL exceeding MTC."
                    )}

        # Check parameters within ±20%
        true_params = {
            "pk_ka": _HIDDEN_PK["ka_hr"],
            "pk_ke": _HIDDEN_PK["ke_hr"],
            "pk_vd_central": _HIDDEN_PK["vd_central_l"],
            "pk_vd_peripheral": _HIDDEN_PK["vd_peripheral_l"],
            "pk_q": _HIDDEN_PK["q_intercompartmental_lhr"],
            "pk_num_compartments": _HIDDEN_PK["num_compartments"],
            "pd_emax": _HIDDEN_PD["emax_pct"],
            "pd_ec50": _HIDDEN_PD["ec50_ng_ml"],
            "pd_hill": _HIDDEN_PD["hill_coefficient"],
            "mec": _HIDDEN_WINDOW["mec_ng_ml"],
            "mtc": _HIDDEN_WINDOW["mtc_ng_ml"],
        }
        submitted = {
            "pk_ka": pk_ka,
            "pk_ke": pk_ke,
            "pk_vd_central": pk_vd_central,
            "pk_vd_peripheral": pk_vd_peripheral,
            "pk_q": pk_q,
            "pk_num_compartments": pk_num_compartments,
            "pd_emax": pd_emax,
            "pd_ec50": pd_ec50,
            "pd_hill": pd_hill,
            "mec": mec,
            "mtc": mtc,
        }

        correct_count = 0
        wrong_params = []
        for param, true_val in true_params.items():
            sub_val = submitted[param]
            if sub_val is None:
                wrong_params.append(param)
                continue
            # Compute tolerance
            if isinstance(true_val, int):
                # For integer params (num_compartments), exact match needed
                if sub_val == true_val:
                    correct_count += 1
                else:
                    wrong_params.append(param)
            else:
                tolerance = 0.20 * abs(true_val)
                if abs(sub_val - true_val) <= tolerance:
                    correct_count += 1
                else:
                    wrong_params.append(param)

        if correct_count >= 7:
            self.config.is_active = False
            self.config.phase = "completed"
            return {
                "message": (
                    f"SUCCESS — PK/PD profile of VeraPharm-X successfully characterized. "
                    f"Parameters correct: {correct_count}/11. Study complete."
                )
            }
        else:
            return {
                "message": (
                    f"Study still active — resolve safety concerns or collect more data "
                    f"before declaring complete. Parameters correct: {correct_count}/11. "
                    f"Incorrect or missing parameters: {', '.join(wrong_params)}. "
                    "Review analysis outputs and refine your estimates."
                )
            }


TOOL_CLASS = DoseResponse
