"""MechanicsParameterFit: identification station of the MechanicsLab bench-dynamics lab.

Bench 1 is a calibrated one-dimensional mass-spring-damper bench (known 2.0 kg moving
mass, fixed 0.001 s timestep, hidden stiffness and damping).  This member ingests one
rig-published excitation trace, fits k and c by an auditable two-variable linear least
squares on the residual r = (F - m*a) - c*v - k*x, and publishes either identified
coefficients with rank/conditioning diagnostics or a stored insufficient-excitation
rejection that carries no coefficients.
"""

import json
import math
from hashlib import sha256
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


JsonScalar = Union[str, int, float, bool, None]


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------
class ExcitationSample(BaseModel):
    """One row of a rig-published trace: the pre-step state that produced force_n."""

    index: int = Field(description="Sample index counted from the run's first sample (0-based, contiguous).")
    x_m: float = Field(description="Pre-step displacement from rest on the force axis, in m.")
    v_m_per_s: float = Field(description="Pre-step velocity, in m/s.")
    a_m_per_s2: float = Field(description="Pre-step acceleration used for that row's force balance, in m/s^2.")
    force_n: float = Field(description="Applied force for that step, in N.")


class ExcitationSubmission(BaseModel):
    """Immutable member-local copy of one rig-published excitation trace (a draft)."""

    draft_id: str = Field(description="Member-local ID such as DRAFT-000001.")
    run_label: str = Field(description="Opaque rig-assigned run label, copied unchanged.")
    bench: str = Field(description="Bench name; always Bench 1.")
    module: str = Field(description="Module name, e.g. Module 4.")
    run_role: Literal["excitation"] = Field(description="Stored drafts are always excitation runs.")
    dt_s: float = Field(description="Fixed timestep in s; provenance only for the fit.")
    mass_kg: float = Field(description="Known moving mass in kg, used in b_i = F_i - m*a_i.")
    samples: List[ExcitationSample] = Field(description="Ordered sample rows in SI units; every row is a pre-step sample.")
    sample_count: int = Field(description="Number of sample rows.")
    index_first: int = Field(description="First sample index, always 0.")
    index_last: int = Field(description="Last sample index, sample_count - 1.")
    digest: str = Field(description="SHA-256 digest of the run identity, dt, mass and rows.")
    submitted_at: str = Field(description="Member clock timestamp when stored (ISO 8601 with offset).")
    state: Literal["unfitted", "fitted"] = Field(description="unfitted until a fit consumes it.")
    fit_id: Optional[str] = Field(default=None, description="FitRecord created from this draft, or null.")
    fit_revision: Optional[int] = Field(default=None, description="Revision of that FitRecord, or null.")


class FitRef(BaseModel):
    """Reference to one published FitRecord revision."""

    fit_id: str = Field(description="Fit ID of the referenced revision.")
    revision: int = Field(description="Revision number of the referenced revision.")


class FitDiagnostics(BaseModel):
    """Identifiability and residual diagnostics embedded in every FitRecord."""

    sample_count: int = Field(description="Number of rows used.")
    max_abs_x_m: float = Field(description="max |x_i| in m, compared with the 1e-4 m excitation floor.")
    max_abs_v_m_per_s: float = Field(description="max |v_i| in m/s, compared with the 1e-3 m/s excitation floor.")
    rms_x_m: float = Field(description="sqrt(mean(x_i^2)) in m.")
    rms_v_m_per_s: float = Field(description="sqrt(mean(v_i^2)) in m/s.")
    singular_value_max: float = Field(description="Larger singular value of the column-equilibrated design matrix.")
    singular_value_min: float = Field(description="Smaller equilibrated singular value; 0 when rank deficient.")
    condition_number: Optional[float] = Field(default=None, description="sigma_max / sigma_min, null when sigma_min is 0.")
    numerical_rank: int = Field(description="0, 1 or 2 equilibrated singular values that are positive.")
    determinant_of_gram: float = Field(description="Raw sum(x^2)*sum(v^2) - sum(x*v)^2.")
    reason_code: Optional[Literal["too_few_samples", "no_motion", "rank_deficient", "ill_conditioned"]] = Field(
        default=None, description="Rejection reason, null when identified."
    )
    max_abs_residual_n: Optional[float] = Field(default=None, description="max |r_i| in N for identified records, else null.")
    relative_residual: Optional[float] = Field(default=None, description="residual RMS / RMS(F - m*a), else null.")


class FitRecord(BaseModel):
    """Published identification revision; the member's public result."""

    fit_id: str = Field(description="Member-local ID such as FIT-000001.")
    revision: int = Field(description="1-based revision within the run identity (bench, module, run_label).")
    run_label: str = Field(description="Run label copied from the source draft.")
    bench: str = Field(description="Bench name copied from the source draft.")
    module: str = Field(description="Module name copied from the source draft.")
    sample_count: int = Field(description="Rows used by the fit.")
    mass_kg: float = Field(description="Known moving mass used in the residual, in kg.")
    dt_s: float = Field(description="Declared timestep, provenance only, in s.")
    status: Literal["identified", "rejected_insufficient_excitation"] = Field(description="Computed identification status.")
    k_hat_N_per_m: Optional[float] = Field(default=None, description="Estimated stiffness in N/m; null when rejected.")
    c_hat_N_per_s_per_m: Optional[float] = Field(default=None, description="Estimated damping in N.s/m; null when rejected.")
    residual_rms_n: Optional[float] = Field(default=None, description="RMS of the force residual in N; null when rejected.")
    diagnostics: FitDiagnostics = Field(description="Identifiability and residual diagnostics.")
    method_version: str = Field(description="Estimator version, e.g. mechanics-fit-2var-v1.")
    fitted_at: str = Field(description="Member clock timestamp of publication (ISO 8601 with offset).")
    lifecycle: Literal["current", "superseded"] = Field(description="Only one current revision per run identity.")
    supersedes: Optional[FitRef] = Field(default=None, description="Immediately prior current revision, null for revision 1.")
    correction_reason: Optional[str] = Field(default=None, description="Reason given when superseding a prior revision.")
    source_draft_id: str = Field(description="Draft consumed by this revision.")
    source_digest: str = Field(description="Digest of that draft, tying the coefficients to the exact evidence.")


class BenchReference(BaseModel):
    """Static calibration record for Bench 1; never written by a public tool."""

    bench: str = Field(default="Bench 1", description="Bench name.")
    mass_kg: float = Field(default=2.0, description="Known moving mass in kg.")
    dt_s: float = Field(default=0.001, description="Fixed timestep in s.")
    relative_tolerance: float = Field(default=1e-9, description="Relative tolerance for mass and dt matching.")


class MethodPolicy(BaseModel):
    """Fixed identification policy and thresholds published in the method card."""

    method_version: str = Field(default="mechanics-fit-2var-v1", description="Estimator version string.")
    max_samples_accepted: int = Field(default=200000, description="Largest accepted trace length.")
    min_samples_for_identification: int = Field(default=100, description="Smallest trace that may be identified.")
    x_excitation_floor_m: float = Field(default=1e-4, description="max |x| floor in m.")
    v_excitation_floor_m_per_s: float = Field(default=1e-3, description="max |v| floor in m/s.")
    condition_ceiling: float = Field(default=1e6, description="Largest accepted equilibrated condition number.")
    plausible_x_max_m: float = Field(default=1.0, description="Largest plausible |x| in m.")
    plausible_v_max_m_per_s: float = Field(default=100.0, description="Largest plausible |v| in m/s.")
    plausible_a_max_m_per_s2: float = Field(default=1e4, description="Largest plausible |a| in m/s^2.")
    plausible_force_max_n: float = Field(default=1e4, description="Largest plausible |F| in N.")


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------
class MechanicsParameterFitState(BaseModel):
    """Complete state of the identification station."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Member clock, ISO 8601.")
    bench_reference: BenchReference = Field(default_factory=BenchReference, description="Static Bench 1 calibration.")
    method_policy: MethodPolicy = Field(default_factory=MethodPolicy, description="Fixed identification policy.")
    drafts: Dict[str, ExcitationSubmission] = Field(default_factory=dict, description="Stored drafts keyed by draft_id.")
    fits: Dict[str, FitRecord] = Field(default_factory=dict, description="Published fit revisions keyed by fit_id.")
    draft_seq: int = Field(default=0, description="Last issued draft number.")
    fit_seq: int = Field(default=0, description="Last issued fit number.")


DATABASE_SCHEMA = [
    ExcitationSample,
    ExcitationSubmission,
    FitRef,
    FitDiagnostics,
    FitRecord,
    BenchReference,
    MethodPolicy,
    MechanicsParameterFitState,
]


AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": ["/bench_reference", "/method_policy"],
    "collections": {
        "/drafts": {"key": "draft_id", "counter": "/draft_seq", "counter_prefix": "DRAFT-", "counter_offset": 0},
        "/fits": {"key": "fit_id", "counter": "/fit_seq", "counter_prefix": "FIT-", "counter_offset": 0},
    },
}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _error(code: str, message: str, field: Optional[str] = None) -> Dict[str, Dict[str, str]]:
    """Build the member's native error envelope."""
    body: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _is_number(value: JsonScalar) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_nonempty_str(value: JsonScalar) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _sha256_hex(text: str) -> str:
    """Lowercase hex SHA-256 of UTF-8 text, encoded byte by byte from the raw digest."""
    hasher = sha256(text.encode("utf-8"))
    raw = hasher.digest()
    return "".join(f"{byte:02x}" for byte in raw)


def _trace_digest(
    run_label: str,
    bench: str,
    module: str,
    dt_s: float,
    mass_kg: float,
    rows: List[ExcitationSample],
) -> str:
    """SHA-256 over the canonical JSON of run identity, dt, mass and every row."""
    payload = {
        "run_label": run_label,
        "bench": bench,
        "module": module,
        "dt_s": dt_s,
        "mass_kg": mass_kg,
        "samples": [[row.index, row.x_m, row.v_m_per_s, row.a_m_per_s2, row.force_n] for row in rows],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return "sha256:" + _sha256_hex(canonical)


def _identify(
    rows: List[ExcitationSample],
    mass_kg: float,
    policy: MethodPolicy,
) -> Tuple[FitDiagnostics, Optional[float], Optional[float], Optional[float]]:
    """Two-variable linear least squares of k and c with an explicit identifiability test.

    Columns of A = [[x_i, v_i]] are equilibrated by their Euclidean norms so the Gram
    matrix of the scaled columns is [[1, rho], [rho, 1]] and its singular values are
    sqrt(1 +/- |rho|).  Rejection precedence: too_few_samples, no_motion,
    rank_deficient, ill_conditioned.
    """
    n = len(rows)
    sxx = 0.0
    svv = 0.0
    sxv = 0.0
    max_abs_x = 0.0
    max_abs_v = 0.0
    for sample in rows:
        x = sample.x_m
        v = sample.v_m_per_s
        sxx += x * x
        svv += v * v
        sxv += x * v
        ax = abs(x)
        av = abs(v)
        if ax > max_abs_x:
            max_abs_x = ax
        if av > max_abs_v:
            max_abs_v = av

    rms_x = math.sqrt(sxx / n) if n > 0 else 0.0
    rms_v = math.sqrt(svv / n) if n > 0 else 0.0
    determinant = sxx * svv - sxv * sxv

    nx = math.sqrt(sxx)
    nv = math.sqrt(svv)
    rho = 0.0
    if nx > 0.0 and nv > 0.0:
        rho = sxv / (nx * nv)
        if rho > 1.0:
            rho = 1.0
        elif rho < -1.0:
            rho = -1.0
        sigma_max = math.sqrt(1.0 + abs(rho))
        remainder = 1.0 - abs(rho)
        sigma_min = math.sqrt(remainder) if remainder > 0.0 else 0.0
        rank = 2 if sigma_min > 0.0 else 1
    elif nx > 0.0 or nv > 0.0:
        sigma_max = 1.0
        sigma_min = 0.0
        rank = 1
    else:
        sigma_max = 0.0
        sigma_min = 0.0
        rank = 0

    condition: Optional[float] = (sigma_max / sigma_min) if sigma_min > 0.0 else None

    reason: Optional[str] = None
    if n < policy.min_samples_for_identification:
        reason = "too_few_samples"
    elif max_abs_x < policy.x_excitation_floor_m and max_abs_v < policy.v_excitation_floor_m_per_s:
        reason = "no_motion"
    elif rank < 2:
        reason = "rank_deficient"
    elif condition is None or condition > policy.condition_ceiling:
        reason = "ill_conditioned"

    k_hat: Optional[float] = None
    c_hat: Optional[float] = None
    residual_rms: Optional[float] = None
    max_abs_residual: Optional[float] = None
    relative_residual: Optional[float] = None

    if reason is None:
        response: List[float] = []
        bx = 0.0
        bv = 0.0
        for sample in rows:
            b = sample.force_n - mass_kg * sample.a_m_per_s2
            response.append(b)
            bx += (sample.x_m / nx) * b
            bv += (sample.v_m_per_s / nv) * b
        denominator = 1.0 - rho * rho
        if denominator <= 0.0:
            reason = "ill_conditioned"
        else:
            k_scaled = (bx - rho * bv) / denominator
            c_scaled = (bv - rho * bx) / denominator
            k = k_scaled / nx
            c = c_scaled / nv
            if not (math.isfinite(k) and math.isfinite(c)):
                reason = "ill_conditioned"
            else:
                sum_sq = 0.0
                worst = 0.0
                for sample, b in zip(rows, response):
                    r = b - c * sample.v_m_per_s - k * sample.x_m
                    sum_sq += r * r
                    ar = abs(r)
                    if ar > worst:
                        worst = ar
                sum_b_sq = 0.0
                for b in response:
                    sum_b_sq += b * b
                rms_b = math.sqrt(sum_b_sq / n)
                residual_rms = math.sqrt(sum_sq / n)
                max_abs_residual = worst
                relative_residual = (residual_rms / rms_b) if rms_b > 0.0 else 0.0
                if not (math.isfinite(residual_rms) and math.isfinite(relative_residual)):
                    reason = "ill_conditioned"
                    residual_rms = None
                    max_abs_residual = None
                    relative_residual = None
                else:
                    k_hat = k
                    c_hat = c

    diagnostics = FitDiagnostics(
        sample_count=n,
        max_abs_x_m=max_abs_x,
        max_abs_v_m_per_s=max_abs_v,
        rms_x_m=rms_x,
        rms_v_m_per_s=rms_v,
        singular_value_max=sigma_max,
        singular_value_min=sigma_min,
        condition_number=condition,
        numerical_rank=rank,
        determinant_of_gram=determinant,
        reason_code=reason,
        max_abs_residual_n=max_abs_residual,
        relative_residual=relative_residual,
    )
    return diagnostics, k_hat, c_hat, residual_rms


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring; path permissions belong to the host."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance'; received {mode!r}")

    for collection in ("drafts", "fits"):
        if before.get(collection, {}) != after.get(collection, {}):
            raise ValueError(
                f"/{collection} is written only by the public tools "
                f"(submit_excitation_trace, fit_parameters, discard_excitation_trace); "
                f"Seed/Advance may not add, rewrite or delete rows there"
            )

    for counter in ("draft_seq", "fit_seq"):
        old = before.get(counter, 0)
        new = after.get(counter, 0)
        if not isinstance(new, int) or isinstance(new, bool) or new < 0 or new < old:
            raise ValueError(
                f"/{counter} must be a non-negative integer that never decreases; "
                f"{old!r} -> {new!r} is not allowed"
            )

    drafts = after.get("drafts", {}) or {}
    fits = after.get("fits", {}) or {}
    current_by_identity: Dict[Tuple[str, str, str], str] = {}
    for fit_id, record in fits.items():
        source = record.get("source_draft_id")
        draft = drafts.get(source)
        if draft is None:
            raise ValueError(
                f"fit {fit_id}.source_draft_id {source!r} must name an existing draft in /drafts; "
                f"a published revision cannot lose its evidence"
            )
        if draft.get("fit_id") != fit_id:
            raise ValueError(
                f"draft {source}.fit_id must be {fit_id!r} for published fit {fit_id}; "
                f"received {draft.get('fit_id')!r}"
            )
        if record.get("lifecycle") == "current":
            identity = (record.get("bench", ""), record.get("module", ""), record.get("run_label", ""))
            if identity in current_by_identity:
                raise ValueError(
                    f"identity {identity} already has current fit {current_by_identity[identity]}; "
                    f"fit {fit_id} cannot also be current for the same (bench, module, run_label)"
                )
            current_by_identity[identity] = fit_id


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class MechanicsParameterFit:
    """MechanicsParameterFit: the identification station of the MechanicsLab bench lab."""

    def __init__(self, config: dict):
        self.config = MechanicsParameterFitState(**config)

    # -- private helpers ---------------------------------------------------
    def _allocate_draft_id(self) -> Tuple[str, int]:
        seq = self.config.draft_seq + 1
        candidate = f"DRAFT-{seq:06d}"
        while candidate in self.config.drafts:
            seq += 1
            candidate = f"DRAFT-{seq:06d}"
        return candidate, seq

    def _allocate_fit_id(self) -> Tuple[str, int]:
        seq = self.config.fit_seq + 1
        candidate = f"FIT-{seq:06d}"
        while candidate in self.config.fits:
            seq += 1
            candidate = f"FIT-{seq:06d}"
        return candidate, seq

    def _current_fit(self, bench: str, module: str, run_label: str) -> Optional[FitRecord]:
        for fit_id in sorted(self.config.fits):
            record = self.config.fits[fit_id]
            if (
                record.lifecycle == "current"
                and record.bench == bench
                and record.module == module
                and record.run_label == run_label
            ):
                return record
        return None

    @staticmethod
    def _draft_summary(draft: ExcitationSubmission) -> dict:
        return {
            "draft_id": draft.draft_id,
            "run_label": draft.run_label,
            "bench": draft.bench,
            "module": draft.module,
            "run_role": draft.run_role,
            "dt_s": draft.dt_s,
            "mass_kg": draft.mass_kg,
            "sample_count": draft.sample_count,
            "index_first": draft.index_first,
            "index_last": draft.index_last,
            "digest": draft.digest,
            "submitted_at": draft.submitted_at,
            "state": draft.state,
            "fit_id": draft.fit_id,
            "fit_revision": draft.fit_revision,
        }

    @staticmethod
    def _fit_summary(record: FitRecord) -> dict:
        return {
            "fit_id": record.fit_id,
            "revision": record.revision,
            "run_label": record.run_label,
            "bench": record.bench,
            "module": record.module,
            "sample_count": record.sample_count,
            "status": record.status,
            "k_hat_N_per_m": record.k_hat_N_per_m,
            "c_hat_N_per_s_per_m": record.c_hat_N_per_s_per_m,
            "residual_rms_n": record.residual_rms_n,
            "lifecycle": record.lifecycle,
            "fitted_at": record.fitted_at,
        }

    # -- public tools ------------------------------------------------------
    @tool
    def submit_excitation_trace(
        self,
        run_label: str,
        bench: str,
        module: str,
        run_role: Literal["excitation", "held_out"],
        dt_s: float,
        mass_kg: float,
        samples: List[Dict[str, Union[int, float]]],
    ) -> dict:
        """Store one rig-published Bench 1 excitation trace as an immutable unfitted draft.

        The trace must be the rig's excitation run: held_out traces are refused. The declared
        bench must be `Bench 1` and dt_s/mass_kg must match the bench reference 0.001 s and
        2.0 kg within 1e-9 relative. Sample indices must be contiguous from 0, values finite and
        plausible (|x|<=1 m, |v|<=100 m/s, |a|<=1e4 m/s^2, |F|<=1e4 N). Refusals store nothing.

        Args:
            run_label: Opaque rig-assigned run label, copied unchanged; identifies the run.
            bench: Bench name; must be exactly `Bench 1`.
            module: Module name, e.g. `Module 4`; copied unchanged.
            run_role: `excitation` to store the run; `held_out` is refused and stores nothing.
            dt_s: Fixed timestep in seconds; must equal 0.001 (provenance only for the fit).
            mass_kg: Known moving mass in kg; must equal 2.0 and forms b_i = F_i - m*a_i.
            samples: Ordered rows of {index, x_m, v_m_per_s, a_m_per_s2, force_n} in SI units,
                indices contiguous from 0, each row the pre-step state that produced its force.

        Returns:
            The draft summary (draft_id, digest, sample_count, index span, state `unfitted`, null
            fit link) plus a validation block; no coefficients and no FitRecord are produced.
        """
        for name, value in (("run_label", run_label), ("bench", bench), ("module", module), ("run_role", run_role)):
            if not _is_nonempty_str(value):
                return _error("value_out_of_plausible_range", f"{name} must be a non-empty string", name)
        if run_role == "held_out":
            return _error(
                "held_out_run_refused",
                "held_out traces are not accepted for fitting; submit the excitation run",
                "run_role",
            )
        if run_role != "excitation":
            return _error("value_out_of_plausible_range", "run_role must be excitation or held_out", "run_role")

        reference = self.config.bench_reference
        policy = self.config.method_policy

        if bench != reference.bench:
            return _error(
                "bench_reference_mismatch",
                f"bench must be exactly {reference.bench!r}; this station fits Bench 1 traces only",
                "bench",
            )

        if not _is_number(dt_s) or not math.isfinite(float(dt_s)):
            return _error("value_out_of_plausible_range", "dt_s must be a finite number of seconds", "dt_s")
        if float(dt_s) <= 0.0:
            return _error("negative_or_zero_dt", "dt_s must be greater than 0 s", "dt_s")
        if abs(float(dt_s) - reference.dt_s) > reference.relative_tolerance * abs(reference.dt_s):
            return _error(
                "bench_reference_mismatch",
                f"dt_s must equal the Bench 1 timestep {reference.dt_s} s within "
                f"{reference.relative_tolerance:g} relative; received {dt_s}",
                "dt_s",
            )

        if not _is_number(mass_kg) or not math.isfinite(float(mass_kg)):
            return _error("value_out_of_plausible_range", "mass_kg must be a finite number of kilograms", "mass_kg")
        if float(mass_kg) <= 0.0:
            return _error("negative_or_zero_mass", "mass_kg must be greater than 0 kg", "mass_kg")
        if abs(float(mass_kg) - reference.mass_kg) > reference.relative_tolerance * abs(reference.mass_kg):
            return _error(
                "bench_reference_mismatch",
                f"mass_kg must equal the Bench 1 moving mass {reference.mass_kg} kg within "
                f"{reference.relative_tolerance:g} relative; received {mass_kg}",
                "mass_kg",
            )

        if not isinstance(samples, list):
            return _error("value_out_of_plausible_range", "samples must be a list of sample rows", "samples")
        count = len(samples)
        if count < 1 or count > policy.max_samples_accepted:
            return _error(
                "sample_count_out_of_bounds",
                f"samples must contain 1..{policy.max_samples_accepted} rows; received {count}",
                "samples",
            )

        limits = (
            ("x_m", policy.plausible_x_max_m),
            ("v_m_per_s", policy.plausible_v_max_m_per_s),
            ("a_m_per_s2", policy.plausible_a_max_m_per_s2),
            ("force_n", policy.plausible_force_max_n),
        )
        rows: List[ExcitationSample] = []
        for position, row in enumerate(samples):
            if not isinstance(row, dict):
                return _error(
                    "missing_field",
                    f"samples[{position}] must be an object with index, x_m, v_m_per_s, a_m_per_s2 and force_n",
                    f"samples[{position}]",
                )
            if "index" not in row:
                return _error("missing_field", f"samples[{position}].index is required", f"samples[{position}].index")
            index = row["index"]
            if not isinstance(index, int) or isinstance(index, bool):
                return _error(
                    "value_out_of_plausible_range",
                    f"samples[{position}].index must be an integer sample index counted from 0",
                    f"samples[{position}].index",
                )
            if index != position:
                return _error(
                    "non_monotone_or_duplicate_index",
                    f"samples[{position}].index must be {position} (contiguous from 0); received {index}",
                    f"samples[{position}].index",
                )
            values: Dict[str, float] = {}
            for field_name, limit in limits:
                if field_name not in row:
                    return _error(
                        "missing_field",
                        f"samples[{position}].{field_name} is required",
                        f"samples[{position}].{field_name}",
                    )
                value = row[field_name]
                if not _is_number(value):
                    return _error(
                        "value_out_of_plausible_range",
                        f"samples[{position}].{field_name} must be a finite number",
                        f"samples[{position}].{field_name}",
                    )
                numeric = float(value)
                if not math.isfinite(numeric):
                    return _error(
                        "non_finite_sample",
                        f"samples[{position}].{field_name} must be finite",
                        f"samples[{position}].{field_name}",
                    )
                if abs(numeric) > limit:
                    return _error(
                        "value_out_of_plausible_range",
                        f"samples[{position}].{field_name} must satisfy |{field_name}| <= {limit}",
                        f"samples[{position}].{field_name}",
                    )
                values[field_name] = numeric
            rows.append(
                ExcitationSample(
                    index=index,
                    x_m=values["x_m"],
                    v_m_per_s=values["v_m_per_s"],
                    a_m_per_s2=values["a_m_per_s2"],
                    force_n=values["force_n"],
                )
            )

        dt_value = float(dt_s)
        mass_value = float(mass_kg)
        draft_id, draft_seq = self._allocate_draft_id()
        record = ExcitationSubmission(
            draft_id=draft_id,
            run_label=run_label,
            bench=bench,
            module=module,
            run_role="excitation",
            dt_s=dt_value,
            mass_kg=mass_value,
            samples=rows,
            sample_count=count,
            index_first=0,
            index_last=count - 1,
            digest=_trace_digest(run_label, bench, module, dt_value, mass_value, rows),
            submitted_at=self.config.current_time,
            state="unfitted",
            fit_id=None,
            fit_revision=None,
        )
        self.config.drafts[draft_id] = record
        self.config.draft_seq = draft_seq
        summary = self._draft_summary(record)
        summary["validation"] = {
            "samples_in_range": True,
            "bench_reference_match": True,
            "index_contiguous": True,
        }
        return summary

    @tool
    def read_excitation_traces(
        self,
        draft_id: Optional[str] = None,
        state: Optional[Literal["unfitted", "fitted"]] = None,
        run_label: Optional[str] = None,
        bench: Optional[str] = None,
        module: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read one stored draft with all its sample rows, or list draft summaries.

        With draft_id the exact stored draft is returned including every sample row; draft_id
        cannot be combined with any filter or pagination argument. Without draft_id the stored
        drafts are filtered, ordered by submitted_at descending then draft_id ascending, and
        paged. This read never changes state.

        Args:
            draft_id: Draft ID from submit_excitation_trace; selects single-draft mode.
            state: Optional list filter, `unfitted` or `fitted`.
            run_label: Optional list filter for the rig run label.
            bench: Optional list filter for the bench name.
            module: Optional list filter for the module name.
            limit: Page size 1..200, default 50; only used when draft_id is omitted.
            offset: Page offset >= 0, default 0; only used when draft_id is omitted.

        Returns:
            The full draft (with samples) when draft_id is given, otherwise {drafts, total, limit,
            offset} of draft summaries ordered newest first.
        """
        if draft_id is not None:
            if (
                state is not None
                or run_label is not None
                or bench is not None
                or module is not None
                or limit != 50
                or offset != 0
            ):
                return _error(
                    "value_out_of_plausible_range",
                    "draft_id cannot be combined with state, run_label, bench, module, limit or offset",
                    "draft_id",
                )
            if not isinstance(draft_id, str) or draft_id not in self.config.drafts:
                return _error("unknown_draft", "no draft with that id", "draft_id")
            draft = self.config.drafts[draft_id]
            detail = self._draft_summary(draft)
            detail["samples"] = [sample.model_dump() for sample in draft.samples]
            return detail

        if state is not None and state not in ("unfitted", "fitted"):
            return _error("value_out_of_plausible_range", "state must be unfitted or fitted", "state")
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 200:
            return _error("value_out_of_plausible_range", "limit must be an integer in 1..200", "limit")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _error("value_out_of_plausible_range", "offset must be an integer >= 0", "offset")

        records = [self.config.drafts[key] for key in sorted(self.config.drafts)]
        records.sort(key=lambda item: item.submitted_at, reverse=True)
        selected = []
        for record in records:
            if state is not None and record.state != state:
                continue
            if run_label is not None and record.run_label != run_label:
                continue
            if bench is not None and record.bench != bench:
                continue
            if module is not None and record.module != module:
                continue
            selected.append(record)
        page = selected[offset : offset + limit]
        return {
            "drafts": [self._draft_summary(record) for record in page],
            "total": len(selected),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def fit_parameters(self, draft_id: str, correction_reason: Optional[str] = None) -> dict:
        """Identify stiffness and damping from one unfitted excitation draft by least squares.

        Forms b_i = F_i - m*a_i and solves the two-unknown system in (k, c) with columns
        equilibrated by their Euclidean norms. The trace must first clear the identifiability
        test; otherwise a stored `rejected_insufficient_excitation` revision with null
        coefficients is published. A new draft for the same (bench, module, run_label)
        supersedes the current revision as revision n+1, and superseding an `identified`
        revision requires a non-blank correction_reason or nothing changes.

        Args:
            draft_id: Draft ID of an unfitted stored excitation trace.
            correction_reason: Reason for superseding a current fit; required when the current
                fit is identified, optional when it is rejected, ignored on revision 1.

        Returns:
            The published FitRecord: status, k_hat_N_per_m, c_hat_N_per_s_per_m, residual_rms_n,
            embedded diagnostics (excitation measures, rank, condition, reason_code), revision,
            lifecycle and the source draft id and digest.
        """
        if not isinstance(draft_id, str) or draft_id not in self.config.drafts:
            return _error("unknown_draft", "no draft with that id", "draft_id")
        if correction_reason is not None and not isinstance(correction_reason, str):
            return _error("value_out_of_plausible_range", "correction_reason must be a string", "correction_reason")

        draft = self.config.drafts[draft_id]
        if draft.state != "unfitted":
            return _error(
                "draft_already_fitted",
                f"draft {draft_id} is already published as {draft.fit_id}; submit a new draft for a correction",
                "draft_id",
            )

        current = self._current_fit(draft.bench, draft.module, draft.run_label)
        reason_text: Optional[str] = None
        if current is not None:
            if current.status == "identified" and not _is_nonempty_str(correction_reason):
                return _error(
                    "correction_reason_required",
                    "a correction reason is required when superseding an identified fit",
                    "correction_reason",
                )
            if _is_nonempty_str(correction_reason):
                reason_text = correction_reason
        revision = 1 if current is None else current.revision + 1
        supersedes = None if current is None else FitRef(fit_id=current.fit_id, revision=current.revision)

        diagnostics, k_hat, c_hat, residual_rms = _identify(
            draft.samples, draft.mass_kg, self.config.method_policy
        )
        fit_id, fit_seq = self._allocate_fit_id()
        status: Literal["identified", "rejected_insufficient_excitation"] = (
            "identified" if diagnostics.reason_code is None else "rejected_insufficient_excitation"
        )
        record = FitRecord(
            fit_id=fit_id,
            revision=revision,
            run_label=draft.run_label,
            bench=draft.bench,
            module=draft.module,
            sample_count=draft.sample_count,
            mass_kg=draft.mass_kg,
            dt_s=draft.dt_s,
            status=status,
            k_hat_N_per_m=k_hat if status == "identified" else None,
            c_hat_N_per_s_per_m=c_hat if status == "identified" else None,
            residual_rms_n=residual_rms if status == "identified" else None,
            diagnostics=diagnostics,
            method_version=self.config.method_policy.method_version,
            fitted_at=self.config.current_time,
            lifecycle="current",
            supersedes=supersedes,
            correction_reason=reason_text,
            source_draft_id=draft.draft_id,
            source_digest=draft.digest,
        )
        updated_draft = draft.model_copy(
            update={"state": "fitted", "fit_id": fit_id, "fit_revision": revision}
        )

        if current is not None:
            self.config.fits[current.fit_id] = current.model_copy(update={"lifecycle": "superseded"})
        self.config.fits[fit_id] = record
        self.config.drafts[draft_id] = updated_draft
        self.config.fit_seq = fit_seq
        return record.model_dump()

    @tool
    def get_fit(self, fit_id: str) -> dict:
        """Read one published FitRecord, including superseded revisions and full diagnostics.

        The record carries its status, coefficients (null when rejected), residual RMS,
        diagnostics, lifecycle, supersedes link, correction reason and source evidence ids.

        Args:
            fit_id: Fit ID from fit_parameters or list_fits.

        Returns:
            The exact FitRecord for that id; an `unknown_fit` refusal when no such id exists.
            Use list_fits with run_label, bench and module to discover the current revision.
        """
        if not isinstance(fit_id, str) or fit_id not in self.config.fits:
            return _error("unknown_fit", "no fit with that id", "fit_id")
        return self.config.fits[fit_id].model_dump()

    @tool
    def list_fits(
        self,
        status: Optional[Literal["identified", "rejected_insufficient_excitation"]] = None,
        run_label: Optional[str] = None,
        bench: Optional[str] = None,
        module: Optional[str] = None,
        sample_count: Optional[int] = None,
        include_superseded: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Discover published fits for a case without knowing fit IDs; read a revision chain.

        Only current revisions are listed unless include_superseded is true. Records are ordered
        by fitted_at descending then fit_id ascending. This read never changes state.

        Args:
            status: Optional filter, `identified` or `rejected_insufficient_excitation`.
            run_label: Optional filter for the rig run label.
            bench: Optional filter for the bench name.
            module: Optional filter for the module name.
            sample_count: Optional filter for the fit's copied sample count.
            include_superseded: When true, superseded revisions are listed too; default false.
            limit: Page size 1..200, default 50.
            offset: Page offset >= 0, default 0.

        Returns:
            {fits, total, limit, offset} of fit summaries (fit_id, revision, status, coefficients,
            residual RMS, lifecycle, fitted_at); call get_fit for full diagnostics.
        """
        if status is not None and status not in ("identified", "rejected_insufficient_excitation"):
            return _error(
                "value_out_of_plausible_range",
                "status must be identified or rejected_insufficient_excitation",
                "status",
            )
        if sample_count is not None and (
            not isinstance(sample_count, int) or isinstance(sample_count, bool) or sample_count < 0
        ):
            return _error("value_out_of_plausible_range", "sample_count must be an integer >= 0", "sample_count")
        if not isinstance(include_superseded, bool):
            return _error("value_out_of_plausible_range", "include_superseded must be a boolean", "include_superseded")
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 200:
            return _error("value_out_of_plausible_range", "limit must be an integer in 1..200", "limit")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _error("value_out_of_plausible_range", "offset must be an integer >= 0", "offset")

        records = [self.config.fits[key] for key in sorted(self.config.fits)]
        records.sort(key=lambda item: item.fitted_at, reverse=True)
        selected = []
        for record in records:
            if not include_superseded and record.lifecycle != "current":
                continue
            if status is not None and record.status != status:
                continue
            if run_label is not None and record.run_label != run_label:
                continue
            if bench is not None and record.bench != bench:
                continue
            if module is not None and record.module != module:
                continue
            if sample_count is not None and record.sample_count != sample_count:
                continue
            selected.append(record)
        page = selected[offset : offset + limit]
        return {
            "fits": [self._fit_summary(record) for record in page],
            "total": len(selected),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def discard_excitation_trace(self, draft_id: str) -> dict:
        """Void an unfitted draft so a mistyped or unwanted trace never reaches identification.

        A fitted draft is immutable evidence: once a FitRecord exists it is refused with
        draft_already_fitted and nothing changes; corrections go through a new draft and a new
        revision. An unfitted draft is deleted, its run_label becomes reusable and no FitRecord
        is created or changed.

        Args:
            draft_id: Draft ID from submit_excitation_trace or read_excitation_traces.

        Returns:
            {draft_id, deleted, run_label, bench, module, sample_count} for the removed draft,
            or a `draft_already_fitted` refusal naming the published fit_id.
        """
        if not isinstance(draft_id, str) or draft_id not in self.config.drafts:
            return _error("unknown_draft", "no draft with that id", "draft_id")
        draft = self.config.drafts[draft_id]
        if draft.state != "unfitted":
            return _error(
                "draft_already_fitted",
                f"draft {draft_id} is already published as {draft.fit_id}; a fitted draft is immutable, "
                f"submit a new draft for a correction",
                "draft_id",
            )
        removed = self._draft_summary(draft)
        del self.config.drafts[draft_id]
        return {
            "draft_id": removed["draft_id"],
            "deleted": True,
            "run_label": removed["run_label"],
            "bench": removed["bench"],
            "module": removed["module"],
            "sample_count": removed["sample_count"],
        }


TOOL_CLASS = MechanicsParameterFit
