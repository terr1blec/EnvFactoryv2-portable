"""MechanicsTrialVerifier — held-out verification station for MechanicsLab Bench 1.

The verification engineer submits the identification engineer's fitted (k, c) pair with
its published diagnostics, the station rolls the candidate over Bench 1's published
held-out load profile with semi-implicit Euler, compares sample by sample against the
private measured positions and publishes an immutable pass/fail verdict.  Hidden bench
coefficients and held-out measured positions are never exposed by any public tool.
"""

import hashlib
import math
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Shared, fixed facts
# --------------------------------------------------------------------------- #
DT_S = 0.001
KNOWN_MASS_KG = 2.0
EXCITATION_SAMPLE_COUNT = 3000
HELDOUT_SAMPLE_COUNT = 2500
HIDDEN_K_N_PER_M = 80.0
HIDDEN_C_N_S_PER_M = 4.0
DIVERGENCE_LIMIT_M = 1000.0
COEFFICIENT_MAGNITUDE_LIMIT = 1.0e9
ALIGNMENT_TOLERANCE = 1.0e-12
TOLERANCE_MAX_ABS_M = 0.001
TOLERANCE_RMS_M = 0.0005
MAX_PAGE_COUNT = 1000
DEFAULT_PAGE_COUNT = 200
OPENING_TIME = "2026-07-20T14:00:00+00:00"

FIT_STATUSES = ("identified", "rejected_insufficient_excitation")
CRITERION_TEXT = "max_abs_error_m <= 1.0e-3 AND rms_error_m <= 5.0e-4"

# --------------------------------------------------------------------------- #
# Small deterministic helpers
# --------------------------------------------------------------------------- #
def _is_number(value: Any) -> bool:
    """True only for real JSON numbers (bool is not a number here)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _sample_time(sample_index: int, dt_s: float) -> float:
    return round(sample_index * dt_s, 9)


def _finite_or_none(value: float) -> Optional[float]:
    number = float(value)
    return number if math.isfinite(number) else None


def _metadata_digest(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).digest().hex()


def _run_digest(force_n: List[float], dt_s: float, initial_x_m: float, initial_v_m_per_s: float) -> str:
    hasher = hashlib.sha256()
    hasher.update(
        f"force|{len(force_n)}|{dt_s!r}|{initial_x_m!r}|{initial_v_m_per_s!r}|".encode("utf-8")
    )
    for value in force_n:
        hasher.update(f"{value!r},".encode("utf-8"))
    return "sha256:" + hasher.digest().hex()


def _trace_digest(label: str, values: List[float]) -> str:
    hasher = hashlib.sha256()
    hasher.update(f"{label}|{len(values)}|".encode("utf-8"))
    for value in values:
        hasher.update(f"{value!r},".encode("utf-8"))
    return "sha256:" + hasher.digest().hex()


def _error(code: str, message: str, field: Optional[str] = None) -> Dict[str, Any]:
    body: Dict[str, Any] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _check_page(from_index: Any, count: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(from_index, int) or isinstance(from_index, bool) or from_index < 0:
        return _error("invalid_pagination", "from_index must be an integer >= 0.", "from_index")
    if (
        not isinstance(count, int)
        or isinstance(count, bool)
        or count < 1
        or count > MAX_PAGE_COUNT
    ):
        return _error(
            "invalid_pagination",
            f"count must be an integer between 1 and {MAX_PAGE_COUNT}.",
            "count",
        )
    return None


def _rollout(
    force_n: List[float],
    dt_s: float,
    mass_kg: float,
    initial_x_m: float,
    initial_v_m_per_s: float,
    k_n_per_m: float,
    c_n_s_per_m: float,
) -> Tuple[List[float], List[float], Optional[Tuple[int, float, float]]]:
    """Semi-implicit Euler: acceleration from the pre-step state, then v, then x.

    Returns the recorded pre-step samples plus the first divergent sample index/state.
    """
    xs: List[float] = []
    vs: List[float] = []
    x = float(initial_x_m)
    v = float(initial_v_m_per_s)
    divergence: Optional[Tuple[int, float, float]] = None
    for index, applied_force in enumerate(force_n):
        if not math.isfinite(x) or not math.isfinite(v) or abs(x) > DIVERGENCE_LIMIT_M:
            divergence = (index, x, v)
            break
        xs.append(x)
        vs.append(v)
        acceleration = (float(applied_force) - c_n_s_per_m * v - k_n_per_m * x) / mass_kg
        v = v + acceleration * dt_s
        x = x + v * dt_s
    return xs, vs, divergence


def _profile_stats(force_n: List[float]) -> Dict[str, Any]:
    total = float(len(force_n))
    mean = math.fsum(force_n) / total
    rms = math.sqrt(math.fsum(value * value for value in force_n) / total)
    peak_index = 0
    peak_abs = -1.0
    for index, value in enumerate(force_n):
        if abs(value) > peak_abs:
            peak_abs = abs(value)
            peak_index = index
    return {
        "min_force_n": min(force_n),
        "max_force_n": max(force_n),
        "mean_force_n": mean,
        "rms_force_n": rms,
        "peak_abs_force_index": peak_index,
        "peak_abs_force_n": peak_abs,
    }


def _double_pulse_force() -> List[float]:
    """Deterministic raised-cosine double pulse, genuinely different from the sweep."""
    force = [0.0] * HELDOUT_SAMPLE_COUNT
    for index in range(100, 500):
        force[index] = 1.5 * 0.5 * (1.0 - math.cos(2.0 * math.pi * (index - 100) / 400.0))
    for index in range(700, 1050):
        force[index] = -1.2 * 0.5 * (1.0 - math.cos(2.0 * math.pi * (index - 700) / 350.0))
    return force


# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #
class Tolerance(BaseModel):
    max_abs_error_m: float = Field(default=TOLERANCE_MAX_ABS_M, description="Maximum |x_pred - x_held| allowed, in m.")
    max_abs_error_mm: float = Field(default=1.0, description="The same tolerance in mm.")
    rms_error_m: float = Field(default=TOLERANCE_RMS_M, description="Maximum RMS position error allowed, in m.")
    rms_error_mm: float = Field(default=0.5, description="The same tolerance in mm.")


class CaseFile(BaseModel):
    case_label: str = Field(default="CASE-M4-0001", description="Local case identifier.")
    bench_label: str = Field(default="BENCH-1", description="Bench identifier.")
    facility: str = Field(
        default="MechanicsLab bench facility, Boulder, Colorado, USA",
        description="Facility where the bench lives.",
    )
    timezone: str = Field(default="America/Denver", description="Bench timezone, UTC-6 in July.")
    campaign_start: str = Field(default="2026-07-20T08:00:00-06:00", description="Campaign opening instant.")
    campaign_end: str = Field(default="2026-07-24T17:00:00-06:00", description="Campaign closing instant.")
    module_label: str = Field(default="Module 4", description="Module under verification.")
    client: str = Field(default="Vantage Suspension", description="Client awaiting the module.")
    axis_convention: str = Field(
        default="Horizontal bench; positive force and positive displacement on the same axis.",
        description="Sign convention of the bench axis.",
    )
    dt_s: float = Field(default=DT_S, description="Fixed bench timestep in s.")
    known_mass_kg: float = Field(default=KNOWN_MASS_KG, description="Known moving mass in kg.")
    rest_initial_x_m: float = Field(default=0.0, description="Rest initial displacement in m.")
    rest_initial_v_per_s: float = Field(default=0.0, description="Rest initial velocity in m/s.")
    tolerance_max_abs_m: float = Field(default=TOLERANCE_MAX_ABS_M, description="Pass threshold for max |dx| in m.")
    tolerance_rms_m: float = Field(default=TOLERANCE_RMS_M, description="Pass threshold for RMS dx in m.")
    status: Literal["open", "passed"] = Field(default="open", description="open until the first pass verdict.")
    latest_verdict_label: Optional[str] = Field(default=None, description="Most recently published verdict label.")
    verdict_labels: List[str] = Field(default_factory=list, description="Published verdict labels in order.")


class EvidenceRun(BaseModel):
    run_label: str = Field(description="Registered run label.")
    kind: Literal["excitation", "held_out"] = Field(description="excitation | held_out.")
    status: Literal["published", "voided"] = Field(default="published", description="published | voided.")
    bench_label: str = Field(default="BENCH-1", description="Bench identifier.")
    module_label: str = Field(default="Module 4", description="Module identifier.")
    client: str = Field(default="Vantage Suspension", description="Client identifier.")
    dt_s: float = Field(default=DT_S, description="Run timestep in s.")
    known_mass_kg: float = Field(default=KNOWN_MASS_KG, description="Known moving mass in kg.")
    sample_count: int = Field(default=0, ge=0, description="Recorded sample count.")
    initial_x_m: float = Field(default=0.0, description="Initial displacement in m.")
    initial_v_m_per_s: float = Field(default=0.0, description="Initial velocity in m/s.")
    profile_description: str = Field(description="Human readable load-profile description.")
    published_at: str = Field(default=OPENING_TIME, description="Publication timestamp.")
    digest: str = Field(description="Deterministic digest over load profile, initial conditions and dt.")
    force_n: List[float] = Field(default_factory=list, description="Held-out applied force per sample in N (public via pages).")
    measured_x_m: List[float] = Field(default_factory=list, description="Private measured pre-step position per sample in m.")
    hidden_k_n_per_m: Optional[float] = Field(default=None, description="Private stiffness used only to materialize the measured trace.")
    hidden_c_n_s_per_m: Optional[float] = Field(default=None, description="Private damping used only to materialize the measured trace.")


class CandidateModel(BaseModel):
    k_hat_n_per_m: float = Field(description="Fitted stiffness in N/m.")
    c_hat_n_s_per_m: float = Field(description="Fitted damping in N.s/m.")
    fit_dt_s: float = Field(description="Timestep the fit used, in s.")
    fit_known_mass_kg: float = Field(description="Known mass the fit used, in kg.")
    excitation_run_label: str = Field(description="Provenance excitation run label.")
    fit_status: Literal["identified"] = Field(description="Fit status; only identified reaches a verdict.")
    fit_residual_rms_n: float = Field(description="Fit residual RMS in N.")
    fit_sample_count: int = Field(description="Samples used by the fit.")
    fit_condition_number: float = Field(description="Design-matrix condition diagnostic.")


class ComparedWindow(BaseModel):
    first_index: int = Field(description="First compared sample index.")
    last_index: int = Field(description="Last compared sample index.")
    sample_count: int = Field(description="Number of compared samples.")
    t_first_s: float = Field(description="Time of the first compared sample in s.")
    t_last_s: float = Field(description="Time of the last compared sample in s.")


class VerdictMetrics(BaseModel):
    max_abs_error_m: float = Field(description="max |x_pred - x_held| in m.")
    max_abs_error_mm: float = Field(description="max |x_pred - x_held| in mm.")
    index_of_max_error: int = Field(description="Sample index of the maximum absolute error.")
    rms_error_m: float = Field(description="RMS position error in m.")
    rms_error_mm: float = Field(description="RMS position error in mm.")
    max_abs_predicted_x_m: float = Field(description="Largest absolute predicted position in m.")


class VerdictChecks(BaseModel):
    timestep_aligned: bool = Field(description="Submitted fit timestep matched the evidence timestep.")
    mass_aligned: bool = Field(description="Submitted fit mass matched the evidence mass.")
    load_profile_sample_count: bool = Field(description="The held-out load profile was complete and finite.")
    model_schema_valid: bool = Field(description="Candidate coefficients were finite and physical.")
    fit_identified: bool = Field(description="The submitted fit status was identified.")


class DivergenceState(BaseModel):
    x_m: Optional[float] = Field(default=None, description="Pre-step displacement at divergence in m, null if non-finite.")
    v_m_per_s: Optional[float] = Field(default=None, description="Pre-step velocity at divergence in m/s, null if non-finite.")


class Divergence(BaseModel):
    index: int = Field(description="First divergent sample index.")
    state: DivergenceState = Field(description="Pre-step state at the divergence index.")


class VerificationVerdict(BaseModel):
    verdict_label: str = Field(description="Local verdict identifier.")
    verdict: Literal["pass", "fail"] = Field(description="pass | fail.")
    verdict_reason: Literal["within_tolerance", "tolerance_exceeded", "candidate_model_unstable"] = Field(
        description="Why the verdict was reached."
    )
    case_label: str = Field(description="Case identifier.")
    bench_label: str = Field(description="Bench identifier.")
    module_label: str = Field(description="Module identifier.")
    client: str = Field(description="Client identifier.")
    heldout_run_label: str = Field(description="Held-out run compared against.")
    excitation_run_label: str = Field(description="Provenance excitation run.")
    candidate_model: CandidateModel = Field(description="Candidate model and fit diagnostics recorded verbatim.")
    compared_window: Optional[ComparedWindow] = Field(default=None, description="Compared sample window.")
    metrics: Optional[VerdictMetrics] = Field(default=None, description="Error metrics; null for an unstable rollout.")
    tolerance: Tolerance = Field(default_factory=Tolerance, description="Accepted tolerance.")
    criterion: str = Field(default=CRITERION_TEXT, description="Pass criterion applied.")
    checks: VerdictChecks = Field(description="Alignment and schema checks that passed.")
    divergence: Optional[Divergence] = Field(default=None, description="Divergence detail, null for a completed comparison.")
    created_at: str = Field(description="Publication timestamp from current_time.")
    published: bool = Field(default=True, description="Always true for a stored verdict.")


def _default_evidence_runs() -> Dict[str, EvidenceRun]:
    """Materialize the member-local evidence register for Bench 1 / Module 4."""
    excitation = EvidenceRun(
        run_label="RUN-M4-EXC-01",
        kind="excitation",
        status="published",
        sample_count=EXCITATION_SAMPLE_COUNT,
        profile_description="Mixed step-and-sweep at 1 kHz; trace held on the rig, metadata only.",
        published_at=OPENING_TIME,
        digest=_metadata_digest("RUN-M4-EXC-01|mixed step-and-sweep|3000|0.001|metadata-only"),
    )
    force_n = _double_pulse_force()
    xs, _vs, divergence = _rollout(
        force_n, DT_S, KNOWN_MASS_KG, 0.0, 0.0, HIDDEN_K_N_PER_M, HIDDEN_C_N_S_PER_M
    )
    if divergence is not None:
        raise ValueError(
            "held-out evidence fixture would diverge; a stable bench module is required for the opening world"
        )
    held_out = EvidenceRun(
        run_label="RUN-M4-HELD-01",
        kind="held_out",
        status="published",
        sample_count=len(force_n),
        profile_description=(
            "Deterministic raised-cosine double pulse: +1.5 N samples 100-499, "
            "-1.2 N samples 700-1049, free ring-down to 2499."
        ),
        published_at=OPENING_TIME,
        digest=_run_digest(force_n, DT_S, 0.0, 0.0),
        force_n=force_n,
        measured_x_m=xs,
        hidden_k_n_per_m=HIDDEN_K_N_PER_M,
        hidden_c_n_s_per_m=HIDDEN_C_N_S_PER_M,
    )
    return {excitation.run_label: excitation, held_out.run_label: held_out}


class MechanicsTrialVerifierState(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Current instant, ISO-8601, runtime-owned.")
    case: CaseFile = Field(default_factory=CaseFile, description="The Bench 1 / Module 4 case register.")
    evidence_runs: Dict[str, EvidenceRun] = Field(
        default_factory=_default_evidence_runs, description="Registered evidence runs keyed by run label."
    )
    verdicts: Dict[str, VerificationVerdict] = Field(
        default_factory=dict, description="Published verdicts keyed by verdict label."
    )
    verdict_seq: int = Field(default=0, ge=0, description="Last issued verdict sequence number.")


DATABASE_SCHEMA = [
    Tolerance,
    CaseFile,
    EvidenceRun,
    CandidateModel,
    ComparedWindow,
    VerdictMetrics,
    VerdictChecks,
    DivergenceState,
    Divergence,
    VerificationVerdict,
    MechanicsTrialVerifierState,
]


# --------------------------------------------------------------------------- #
# Authoring policy
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": [
        "/case/client",
        "/case/facility",
        "/case/timezone",
        "/case/campaign_start",
        "/case/campaign_end",
        "/case/axis_convention",
        "/case/tolerance_max_abs_m",
        "/case/tolerance_rms_m",
        "/evidence_runs",
        "/evidence_runs/*/status",
    ],
    "advance": [],
    "protected": [
        "/case/case_label",
        "/case/bench_label",
        "/case/module_label",
        "/case/dt_s",
        "/case/known_mass_kg",
        "/case/rest_initial_x_m",
        "/case/rest_initial_v_per_s",
        "/case/status",
        "/case/latest_verdict_label",
        "/case/verdict_labels",
        "/verdicts",
        "/verdict_seq",
        "/evidence_runs/*/run_label",
        "/evidence_runs/*/kind",
        "/evidence_runs/*/bench_label",
        "/evidence_runs/*/module_label",
        "/evidence_runs/*/dt_s",
        "/evidence_runs/*/known_mass_kg",
        "/evidence_runs/*/sample_count",
        "/evidence_runs/*/initial_x_m",
        "/evidence_runs/*/initial_v_m_per_s",
        "/evidence_runs/*/force_n",
        "/evidence_runs/*/measured_x_m",
        "/evidence_runs/*/hidden_k_n_per_m",
        "/evidence_runs/*/hidden_c_n_s_per_m",
        "/evidence_runs/*/digest",
    ],
    "collections": {
        "/verdicts": {"key": "verdict_label", "counter": "/verdict_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance: immutable published history and immutable evidence."""
    before_verdicts = before.get("verdicts") or {}
    after_verdicts = after.get("verdicts") or {}
    for label, record in before_verdicts.items():
        if after_verdicts.get(label) != record:
            raise ValueError(
                f"verdict {label}: published verdicts are append-only and cannot be edited, voided or removed; "
                "submit a corrected candidate instead to obtain a new verdict label"
            )
    case = after.get("case") or {}
    labels = list(after_verdicts.keys())
    if case.get("verdict_labels") != labels:
        raise ValueError(
            f"case {case.get('case_label')!r}: verdict_labels must list every published verdict in publication "
            f"order {labels!r}"
        )
    expected_latest = labels[-1] if labels else None
    if case.get("latest_verdict_label") != expected_latest:
        raise ValueError(
            f"case {case.get('case_label')!r}: latest_verdict_label must be {expected_latest!r}, "
            "the last published verdict label"
        )
    expected_status = "passed" if any(v.get("verdict") == "pass" for v in after_verdicts.values()) else "open"
    if case.get("status") != expected_status:
        raise ValueError(
            f"case {case.get('case_label')!r}: status must be {expected_status!r} for the published verdicts; "
            "a pass verdict is required to close the case"
        )

    before_runs = before.get("evidence_runs") or {}
    after_runs = after.get("evidence_runs") or {}
    for label, record in before_runs.items():
        updated = after_runs.get(label)
        if updated is None:
            raise ValueError(
                f"evidence run {label}: registered evidence runs cannot be removed; register a new run label instead"
            )
        changed = [
            key
            for key, value in record.items()
            if key != "status" and updated.get(key) != value
        ]
        if changed:
            raise ValueError(
                f"evidence run {label}: field(s) {sorted(changed)} are immutable; register a new run label instead "
                "of rewriting a published run"
            )
        if record.get("status") == "voided" and updated.get("status") != "voided":
            raise ValueError(
                f"evidence run {label}: a voided run cannot be republished; register a fresh run label"
            )

    for label, record in after_runs.items():
        if label in before_runs:
            continue
        if record.get("run_label") != label:
            raise ValueError(
                f"evidence run {label}: run_label must equal its registry key {label!r}"
            )
        if record.get("kind") != "held_out":
            continue
        force_n = record.get("force_n") or []
        measured = record.get("measured_x_m") or []
        if record.get("sample_count") != len(force_n) or len(measured) != len(force_n):
            raise ValueError(
                f"evidence run {label}: sample_count ({record.get('sample_count')}), force_n "
                f"({len(force_n)}) and measured_x_m ({len(measured)}) must all agree"
            )
        k_value = record.get("hidden_k_n_per_m")
        c_value = record.get("hidden_c_n_s_per_m")
        if k_value is None or c_value is None:
            raise ValueError(
                f"evidence run {label}: a held_out fixture needs hidden_k_n_per_m and hidden_c_n_s_per_m so that "
                "measured_x_m can be derived from the recorded force profile"
            )
        if not all(math.isfinite(value) for value in force_n):
            raise ValueError(
                f"evidence run {label}: force_n must contain only finite forces in N"
            )
        xs, _vs, divergence = _rollout(
            force_n,
            float(record.get("dt_s", DT_S)),
            float(record.get("known_mass_kg", KNOWN_MASS_KG)),
            float(record.get("initial_x_m", 0.0)),
            float(record.get("initial_v_m_per_s", 0.0)),
            float(k_value),
            float(c_value),
        )
        if divergence is not None:
            raise ValueError(
                f"evidence run {label}: the recorded force profile would diverge at sample {divergence[0]}; "
                "a stable bench fixture is required"
            )
        for index, (expected, actual) in enumerate(zip(xs, measured)):
            if abs(expected - actual) > 1.0e-9:
                raise ValueError(
                    f"evidence run {label}: measured_x_m[{index}] = {actual} does not match the "
                    f"force-profile rollout {expected}; regenerate the trace with the recorded hidden coefficients"
                )


# --------------------------------------------------------------------------- #
# Public serializers
# --------------------------------------------------------------------------- #
def _public_case(case: CaseFile) -> Dict[str, Any]:
    return {
        "case_label": case.case_label,
        "bench_label": case.bench_label,
        "facility": case.facility,
        "timezone": case.timezone,
        "campaign_start": case.campaign_start,
        "campaign_end": case.campaign_end,
        "module_label": case.module_label,
        "client": case.client,
        "axis_convention": case.axis_convention,
        "dt_s": case.dt_s,
        "known_mass_kg": case.known_mass_kg,
        "rest_initial_x_m": case.rest_initial_x_m,
        "rest_initial_v_per_s": case.rest_initial_v_per_s,
        "tolerance_max_abs_m": case.tolerance_max_abs_m,
        "tolerance_rms_m": case.tolerance_rms_m,
        "status": case.status,
        "latest_verdict_label": case.latest_verdict_label,
        "verdict_labels": list(case.verdict_labels),
    }


def _public_run_metadata(run: EvidenceRun) -> Dict[str, Any]:
    return {
        "run_label": run.run_label,
        "kind": run.kind,
        "status": run.status,
        "bench_label": run.bench_label,
        "module_label": run.module_label,
        "client": run.client,
        "dt_s": run.dt_s,
        "known_mass_kg": run.known_mass_kg,
        "sample_count": run.sample_count,
        "initial_x_m": run.initial_x_m,
        "initial_v_m_per_s": run.initial_v_m_per_s,
        "profile_description": run.profile_description,
        "published_at": run.published_at,
        "digest": run.digest,
    }


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
class MechanicsTrialVerifier:
    """Held-out verification station for MechanicsLab Bench 1 / Module 4."""

    def __init__(self, config: dict):
        self.config = MechanicsTrialVerifierState(**config)

    # ------------------------------------------------------------------ reads
    @tool
    def get_case_file(self) -> Dict[str, Any]:
        """Read the Bench 1 / Module 4 case register and the registered evidence-run metadata.

        Returns the case identity, alignment constants, tolerance, current status and published verdict labels,
        plus metadata for both registered runs. Refused submissions are stateless and are not recorded here. It
        never returns the bench's hidden coefficients or any held-out measured position.

        Returns:
            A dict with as_of, case and evidence_runs (metadata only).
        """
        case = self.config.case
        return {
            "as_of": self.config.current_time,
            "case": _public_case(case),
            "evidence_runs": [
                _public_run_metadata(self.config.evidence_runs[label])
                for label in sorted(self.config.evidence_runs)
            ],
        }

    @tool
    def get_heldout_evidence(
        self, run_label: str, from_index: int = 0, count: int = DEFAULT_PAGE_COUNT
    ) -> Dict[str, Any]:
        """Page the public load profile of a registered run; measured positions are never returned.

        Use run_label from get_case_file. A held_out run returns its metadata, profile statistics and a bounded
        page of (sample_index, t_s, force_n) rows, so the load profile can be confirmed different from the
        excitation sweep; an excitation run returns metadata only (trace_available false) because the verifier
        holds no excitation trace.

        Args:
            run_label: Registered run label, for example RUN-M4-HELD-01.
            from_index: Zero-based sample index where the page starts; defaults to 0.
            count: Number of force rows to return, 1 to 1000; defaults to 200.

        Returns:
            A dict with run (metadata, trace_available, profile_stats), page (from_index, count, has_more) and
            force_rows. An unknown run or invalid pagination returns an error envelope.
        """
        if not isinstance(run_label, str) or run_label not in self.config.evidence_runs:
            return _error(
                "unknown_run",
                "run_label is not registered in the evidence register; read the registered labels from get_case_file.",
                "run_label",
            )
        page_error = _check_page(from_index, count)
        if page_error is not None:
            return page_error

        run = self.config.evidence_runs[run_label]
        run_view = _public_run_metadata(run)
        if run.kind != "held_out" or not run.force_n:
            run_view["trace_available"] = False
            run_view["profile_stats"] = None
            rows: List[Dict[str, Any]] = []
            has_more = False
        else:
            run_view["trace_available"] = True
            run_view["profile_stats"] = _profile_stats(run.force_n)
            start = min(from_index, len(run.force_n))
            end = min(start + count, len(run.force_n))
            rows = [
                {
                    "sample_index": index,
                    "t_s": _sample_time(index, run.dt_s),
                    "force_n": run.force_n[index],
                }
                for index in range(start, end)
            ]
            has_more = end < len(run.force_n)
        return {
            "run": run_view,
            "page": {"from_index": from_index, "count": len(rows), "has_more": has_more},
            "force_rows": rows,
        }

    @tool
    def get_verdict(self, verdict_label: str) -> Dict[str, Any]:
        """Read one published verification verdict in full; verdicts are immutable and cannot be edited or voided.

        Args:
            verdict_label: Published verdict label from get_case_file, for example VER-M4-0001.

        Returns:
            The full verdict report: verdict and reason, recorded candidate model and fit diagnostics,
            compared_window, metrics, tolerance, criterion, checks, divergence and created_at. Redirects to an
            error envelope for an unknown label.
        """
        if not isinstance(verdict_label, str) or verdict_label not in self.config.verdicts:
            return _error(
                "unknown_verdict",
                "verdict_label is not a published verdict; read published labels from get_case_file.",
                "verdict_label",
            )
        return self.config.verdicts[verdict_label].model_dump()

    # ------------------------------------------------------- predicted rollout
    @tool
    def roll_candidate(
        self,
        heldout_run_label: str,
        k_hat_n_per_m: float,
        c_hat_n_s_per_m: float,
        from_index: int = 0,
        count: int = DEFAULT_PAGE_COUNT,
    ) -> Dict[str, Any]:
        """Preview a candidate model's predicted kinematics over the held-out force profile; no comparison, no state change.

        The forward roll starts from the held-out run's recorded initial state at its recorded dt and mass,
        using a = (F - c_hat*v - k_hat*x)/m from the pre-step sample, then v <- v + a*dt, then x <- x + v*dt.
        Nothing is persisted and the held-out measured positions are never used, so this cannot fit held-out
        actuals; a pass/fail decision requires submit_verification.

        Args:
            heldout_run_label: Registered held_out run label from get_case_file.
            k_hat_n_per_m: Candidate stiffness in N/m; finite and > 0.
            c_hat_n_s_per_m: Candidate damping in N.s/m; finite and >= 0.
            from_index: Zero-based sample index where the page starts; defaults to 0.
            count: Number of predicted rows to return, 1 to 1000; defaults to 200.

        Returns:
            A dict with candidate_model, dt_s, known_mass_kg, initial state, page (from_index, count, has_more),
            rows of (sample_index, t_s, predicted_x_m, predicted_v_m_per_s), summary (max and final predicted x
            plus trace digest), stable and divergence.
        """
        if not isinstance(heldout_run_label, str) or heldout_run_label not in self.config.evidence_runs:
            return _error(
                "unknown_run",
                "heldout_run_label is not registered; read the registered labels from get_case_file.",
                "heldout_run_label",
            )
        page_error = _check_page(from_index, count)
        if page_error is not None:
            return page_error
        run = self.config.evidence_runs[heldout_run_label]
        if run.kind != "held_out":
            return _error(
                "run_kind_mismatch",
                "This run is not a held_out run; only a held_out run carries a public force profile to roll over.",
                "heldout_run_label",
            )
        if run.status != "published":
            return _error(
                "run_voided",
                "This run has been voided by the rig technician and cannot be used for a rollout.",
                "heldout_run_label",
            )
        if run.sample_count < 2 or len(run.force_n) != run.sample_count:
            return _error(
                "degenerate_evidence",
                "This run's published force profile is incomplete and cannot be rolled over.",
                "heldout_run_label",
            )
        if (
            not _is_number(k_hat_n_per_m)
            or not _is_number(c_hat_n_s_per_m)
            or not math.isfinite(float(k_hat_n_per_m))
            or not math.isfinite(float(c_hat_n_s_per_m))
            or float(k_hat_n_per_m) <= 0.0
            or float(c_hat_n_s_per_m) < 0.0
            or float(k_hat_n_per_m) > COEFFICIENT_MAGNITUDE_LIMIT
            or float(c_hat_n_s_per_m) > COEFFICIENT_MAGNITUDE_LIMIT
        ):
            return _error(
                "invalid_coefficients",
                "Candidate coefficients must be finite real numbers with 0 < k_hat_n_per_m <= 1e9 and "
                "0 <= c_hat_n_s_per_m <= 1e9.",
                "k_hat_n_per_m",
            )

        k_hat = float(k_hat_n_per_m)
        c_hat = float(c_hat_n_s_per_m)
        xs, vs, divergence = _rollout(
            run.force_n,
            run.dt_s,
            run.known_mass_kg,
            run.initial_x_m,
            run.initial_v_m_per_s,
            k_hat,
            c_hat,
        )
        if divergence is None:
            stable = True
            divergence_view = None
            summary: Optional[Dict[str, Any]] = {
                "max_abs_predicted_x_m": max((abs(value) for value in xs), default=0.0),
                "final_predicted_x_m": xs[-1] if xs else run.initial_x_m,
                "predicted_trace_digest": _trace_digest("predicted_x_m", xs),
            }
        else:
            stable = False
            divergence_view = {
                "index": divergence[0],
                "state": {
                    "x_m": _finite_or_none(divergence[1]),
                    "v_m_per_s": _finite_or_none(divergence[2]),
                },
            }
            summary = None

        start = min(from_index, len(xs))
        end = min(start + count, len(xs))
        rows = [
            {
                "sample_index": index,
                "t_s": _sample_time(index, run.dt_s),
                "predicted_x_m": xs[index],
                "predicted_v_m_per_s": vs[index],
            }
            for index in range(start, end)
        ]
        return {
            "heldout_run_label": run.run_label,
            "candidate_model": {"k_hat_n_per_m": k_hat, "c_hat_n_s_per_m": c_hat},
            "dt_s": run.dt_s,
            "known_mass_kg": run.known_mass_kg,
            "initial_x_m": run.initial_x_m,
            "initial_v_m_per_s": run.initial_v_m_per_s,
            "sample_count": run.sample_count,
            "page": {"from_index": from_index, "count": len(rows), "has_more": end < run.sample_count},
            "rows": rows,
            "summary": summary,
            "stable": stable,
            "divergence": divergence_view,
        }

    # ----------------------------------------------------------- verdict write
    @tool
    def submit_verification(
        self,
        bench_label: str,
        module_label: str,
        heldout_run_label: str,
        excitation_run_label: str,
        fit_status: Literal["identified", "rejected_insufficient_excitation"],
        k_hat_n_per_m: Optional[float],
        c_hat_n_s_per_m: Optional[float],
        fit_dt_s: float,
        fit_known_mass_kg: float,
        fit_residual_rms_n: Optional[float],
        fit_sample_count: int,
        fit_condition_number: Optional[float],
    ) -> Dict[str, Any]:
        """Roll an identified fit over the published held-out run, compare against the private measured trace and publish an immutable verdict.

        Supply the fit engineer's public report verbatim: coefficients in N/m and N.s/m, the fit's dt and mass,
        residual RMS in N, sample count and conditioning diagnostic, plus the excitation run label it came from.
        Alignment (dt, mass), physical coefficients, an identified fit and a published held_out run are required;
        a submission that fails any check is refused with an error envelope whose code names the failed check and
        leaves the case register and every published verdict completely unchanged. A pass requires
        max |x_pred - x_held| <= 1.0 mm and RMS <= 0.5 mm over every sample index.

        Args:
            bench_label: Bench identifier from get_case_file; must be BENCH-1.
            module_label: Module identifier from get_case_file; must be Module 4.
            heldout_run_label: Registered held_out run label, published.
            excitation_run_label: Registered excitation run label used as provenance.
            fit_status: identified or rejected_insufficient_excitation; only identified can publish a verdict.
            k_hat_n_per_m: Fitted stiffness in N/m, finite and > 0 when identified; null on rejection.
            c_hat_n_s_per_m: Fitted damping in N.s/m, finite and >= 0 when identified; null on rejection.
            fit_dt_s: Timestep the fit used in s; must match the held-out evidence dt within 1e-12.
            fit_known_mass_kg: Known mass the fit used in kg; must match the evidence mass within 1e-12.
            fit_residual_rms_n: Fit residual RMS in N, finite and >= 0 when identified; null on rejection.
            fit_sample_count: Samples used by the fit; at least 3 when identified.
            fit_condition_number: Design-matrix condition diagnostic, finite and >= 1 when identified; null on rejection.

        Returns:
            The published verdict (label, verdict, reason, recorded candidate, compared_window, metrics, tolerance,
            checks, divergence) with published and deduplicated flags; an exact repeat of an already published
            submission returns that verdict with deduplicated true. A refused submission returns an error envelope.
        """
        case = self.config.case
        if (
            not isinstance(bench_label, str)
            or not isinstance(module_label, str)
            or bench_label != case.bench_label
            or module_label != case.module_label
        ):
            return _error(
                "unknown_case",
                "Bench and module do not resolve to a registered case; read bench_label and module_label from get_case_file.",
                "module_label",
            )

        # Whole-request validation first: every refusal returns before any state is touched.
        run: Optional[EvidenceRun] = None
        refusal: Optional[Dict[str, Any]] = None

        if not isinstance(heldout_run_label, str) or heldout_run_label not in self.config.evidence_runs:
            refusal = _error(
                "unknown_heldout_run",
                "heldout_run_label is not registered in the evidence register; read the registered held-out "
                "run label from get_case_file.",
                "heldout_run_label",
            )
        else:
            candidate_run = self.config.evidence_runs[heldout_run_label]
            if candidate_run.status != "published":
                refusal = _error(
                    "heldout_run_voided",
                    "This held-out run was voided by the rig technician and cannot be compared against; use a "
                    "published held-out run.",
                    "heldout_run_label",
                )
            elif candidate_run.kind != "held_out":
                refusal = _error(
                    "heldout_run_kind_mismatch",
                    "This run is not a held_out run; verification compares against a registered held-out run.",
                    "heldout_run_label",
                )
            elif (
                candidate_run.sample_count < 2
                or len(candidate_run.force_n) != candidate_run.sample_count
                or len(candidate_run.measured_x_m) != candidate_run.sample_count
                or not all(math.isfinite(value) for value in candidate_run.force_n)
            ):
                refusal = _error(
                    "degenerate_evidence",
                    "This held-out run's published force profile or measured trace is incomplete; use a complete "
                    "published run.",
                    "heldout_run_label",
                )
            else:
                run = candidate_run

        if refusal is None:
            if not isinstance(excitation_run_label, str) or excitation_run_label not in self.config.evidence_runs:
                refusal = _error(
                    "excitation_run_unknown",
                    "excitation_run_label is not registered in the evidence register; read the registered "
                    "excitation run label from get_case_file.",
                    "excitation_run_label",
                )
            elif self.config.evidence_runs[excitation_run_label].kind != "excitation":
                refusal = _error(
                    "excitation_run_not_excitation",
                    "excitation_run_label must name a run of kind excitation; a held-out run cannot be the "
                    "provenance of a fitted model.",
                    "excitation_run_label",
                )

        if refusal is None:
            if not isinstance(fit_status, str) or fit_status not in FIT_STATUSES:
                refusal = _error(
                    "fit_status_unknown",
                    "fit_status must be identified or rejected_insufficient_excitation.",
                    "fit_status",
                )
            elif fit_status != "identified":
                refusal = _error(
                    "fit_not_identified",
                    "The fit reported rejected_insufficient_excitation, so there are no coefficients to roll "
                    "forward; book a richer excitation run and resubmit an identified fit.",
                    "fit_status",
                )

        if refusal is None:
            if k_hat_n_per_m is None or c_hat_n_s_per_m is None:
                refusal = _error(
                    "candidate_coefficients_missing",
                    "An identified fit must supply k_hat_n_per_m and c_hat_n_s_per_m.",
                    "k_hat_n_per_m",
                )
            elif not _is_number(k_hat_n_per_m) or not _is_number(c_hat_n_s_per_m):
                refusal = _error(
                    "candidate_model_schema_invalid",
                    "k_hat_n_per_m and c_hat_n_s_per_m must be JSON numbers in N/m and N.s/m.",
                    "k_hat_n_per_m",
                )
            else:
                submitted_k = float(k_hat_n_per_m)
                submitted_c = float(c_hat_n_s_per_m)
                if not (math.isfinite(submitted_k) and math.isfinite(submitted_c)):
                    refusal = _error(
                        "candidate_model_schema_invalid",
                        "k_hat_n_per_m and c_hat_n_s_per_m must be finite.",
                        "k_hat_n_per_m",
                    )
                elif not (
                    submitted_k > 0.0
                    and submitted_c >= 0.0
                    and submitted_k <= COEFFICIENT_MAGNITUDE_LIMIT
                    and submitted_c <= COEFFICIENT_MAGNITUDE_LIMIT
                ):
                    refusal = _error(
                        "candidate_model_schema_invalid",
                        "Candidate coefficients must satisfy 0 < k_hat_n_per_m <= 1e9 and "
                        "0 <= c_hat_n_s_per_m <= 1e9.",
                        "k_hat_n_per_m",
                    )

        if refusal is None:
            if not _is_number(fit_dt_s) or not _is_number(fit_known_mass_kg):
                refusal = _error(
                    "candidate_model_schema_invalid",
                    "fit_dt_s and fit_known_mass_kg must be JSON numbers in s and kg.",
                    "fit_dt_s",
                )
            elif not (math.isfinite(float(fit_dt_s)) and math.isfinite(float(fit_known_mass_kg))):
                refusal = _error(
                    "candidate_model_schema_invalid",
                    "fit_dt_s and fit_known_mass_kg must be finite.",
                    "fit_dt_s",
                )
            elif abs(float(fit_dt_s) - run.dt_s) > ALIGNMENT_TOLERANCE:
                refusal = _error(
                    "timestep_mismatch",
                    f"The fit used dt = {fit_dt_s} s but the held-out run was recorded at dt = {run.dt_s} s; "
                    "fit and compare at the bench timestep.",
                    "fit_dt_s",
                )
            elif abs(float(fit_known_mass_kg) - run.known_mass_kg) > ALIGNMENT_TOLERANCE:
                refusal = _error(
                    "mass_mismatch",
                    f"The fit used m = {fit_known_mass_kg} kg but the held-out run was recorded at m = "
                    f"{run.known_mass_kg} kg; use the same known moving mass.",
                    "fit_known_mass_kg",
                )

        if refusal is None:
            if not isinstance(fit_sample_count, int) or isinstance(fit_sample_count, bool):
                refusal = _error(
                    "fit_diagnostics_invalid",
                    "fit_sample_count must be an integer number of samples, at least 3.",
                    "fit_sample_count",
                )
            elif not _is_number(fit_residual_rms_n) or not _is_number(fit_condition_number):
                refusal = _error(
                    "fit_diagnostics_invalid",
                    "An identified fit must report numeric fit_residual_rms_n and fit_condition_number.",
                    "fit_residual_rms_n",
                )
            else:
                residual_rms = float(fit_residual_rms_n)
                condition_number = float(fit_condition_number)
                if not (math.isfinite(residual_rms) and math.isfinite(condition_number)):
                    refusal = _error(
                        "fit_diagnostics_invalid",
                        "fit_residual_rms_n and fit_condition_number must be finite.",
                        "fit_residual_rms_n",
                    )
                elif residual_rms < 0.0 or fit_sample_count < 3 or condition_number < 1.0:
                    refusal = _error(
                        "fit_diagnostics_invalid",
                        "fit_residual_rms_n must be >= 0 N, fit_sample_count >= 3 and "
                        "fit_condition_number >= 1.",
                        "fit_residual_rms_n",
                    )

        if refusal is not None:
            return refusal

        k_value = float(k_hat_n_per_m)
        c_value = float(c_hat_n_s_per_m)
        candidate_signature = {
            "k_hat_n_per_m": k_value,
            "c_hat_n_s_per_m": c_value,
            "fit_dt_s": float(fit_dt_s),
            "fit_known_mass_kg": float(fit_known_mass_kg),
            "excitation_run_label": excitation_run_label,
            "fit_status": "identified",
            "fit_residual_rms_n": float(fit_residual_rms_n),
            "fit_sample_count": int(fit_sample_count),
            "fit_condition_number": float(fit_condition_number),
        }
        for label in case.verdict_labels:
            existing = self.config.verdicts[label]
            if (
                existing.bench_label == bench_label
                and existing.module_label == module_label
                and existing.heldout_run_label == heldout_run_label
                and existing.candidate_model.model_dump() == candidate_signature
            ):
                replay = existing.model_dump()
                replay["deduplicated"] = True
                return replay

        checks = VerdictChecks(
            timestep_aligned=True,
            mass_aligned=True,
            load_profile_sample_count=True,
            model_schema_valid=True,
            fit_identified=True,
        )
        candidate = CandidateModel(
            k_hat_n_per_m=k_value,
            c_hat_n_s_per_m=c_value,
            fit_dt_s=float(fit_dt_s),
            fit_known_mass_kg=float(fit_known_mass_kg),
            excitation_run_label=excitation_run_label,
            fit_status="identified",
            fit_residual_rms_n=float(fit_residual_rms_n),
            fit_sample_count=int(fit_sample_count),
            fit_condition_number=float(fit_condition_number),
        )

        xs, _vs, divergence = _rollout(
            run.force_n,
            run.dt_s,
            run.known_mass_kg,
            run.initial_x_m,
            run.initial_v_m_per_s,
            k_value,
            c_value,
        )

        compared_window: Optional[ComparedWindow] = None
        metrics: Optional[VerdictMetrics] = None
        divergence_view: Optional[Divergence] = None

        if divergence is not None:
            verdict_value = "fail"
            reason_value = "candidate_model_unstable"
            divergence_view = Divergence(
                index=divergence[0],
                state=DivergenceState(
                    x_m=_finite_or_none(divergence[1]),
                    v_m_per_s=_finite_or_none(divergence[2]),
                ),
            )
        else:
            sample_count = len(run.measured_x_m)
            max_abs_error = -1.0
            index_of_max_error = 0
            sum_of_squares = 0.0
            for index in range(sample_count):
                delta = xs[index] - run.measured_x_m[index]
                magnitude = abs(delta)
                if magnitude > max_abs_error:
                    max_abs_error = magnitude
                    index_of_max_error = index
                sum_of_squares += delta * delta
            rms_error = math.sqrt(sum_of_squares / sample_count)
            passed = (
                max_abs_error <= case.tolerance_max_abs_m
                and rms_error <= case.tolerance_rms_m
            )
            verdict_value = "pass" if passed else "fail"
            reason_value = "within_tolerance" if passed else "tolerance_exceeded"
            compared_window = ComparedWindow(
                first_index=0,
                last_index=sample_count - 1,
                sample_count=sample_count,
                t_first_s=_sample_time(0, run.dt_s),
                t_last_s=_sample_time(sample_count - 1, run.dt_s),
            )
            metrics = VerdictMetrics(
                max_abs_error_m=max_abs_error,
                max_abs_error_mm=max_abs_error * 1000.0,
                index_of_max_error=index_of_max_error,
                rms_error_m=rms_error,
                rms_error_mm=rms_error * 1000.0,
                max_abs_predicted_x_m=max((abs(value) for value in xs), default=0.0),
            )

        state = self.config.model_copy(deep=True)
        sequence = state.verdict_seq + 1
        while f"VER-M4-{sequence:04d}" in state.verdicts:
            sequence += 1
        verdict_label = f"VER-M4-{sequence:04d}"
        verdict = VerificationVerdict(
            verdict_label=verdict_label,
            verdict=verdict_value,
            verdict_reason=reason_value,
            case_label=case.case_label,
            bench_label=case.bench_label,
            module_label=case.module_label,
            client=case.client,
            heldout_run_label=run.run_label,
            excitation_run_label=excitation_run_label,
            candidate_model=candidate,
            compared_window=compared_window,
            metrics=metrics,
            tolerance=Tolerance(),
            criterion=CRITERION_TEXT,
            checks=checks,
            divergence=divergence_view,
            created_at=state.current_time,
            published=True,
        )
        state.verdict_seq = sequence
        state.verdicts[verdict_label] = verdict
        state.case.verdict_labels = list(state.case.verdict_labels) + [verdict_label]
        state.case.latest_verdict_label = verdict_label
        if verdict_value == "pass":
            state.case.status = "passed"
        validated = MechanicsTrialVerifierState(**state.model_dump())
        self.config = validated

        response = verdict.model_dump()
        response["deduplicated"] = False
        return response

TOOL_CLASS = MechanicsTrialVerifier
