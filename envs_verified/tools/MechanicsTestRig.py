"""MechanicsTestRig - the Bench 1 instrument at MechanicsLab.

The rig drives a calibrated one-dimensional mass-spring-damper bench: a known
2.0 kg carriage runs at a fixed 0.001 s timestep against hidden stiffness and
damping, and the rig publishes immutable excitation / held-out traces made of
pre-step x, v, a and applied force in SI units.  Hidden coefficients are used
only by the integrator and are never emitted by any public tool.
"""

import math
import re
from datetime import datetime, timedelta, timezone as _timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is standard on 3.9+
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None


# ---------------------------------------------------------------------------
# Bench constants (simulator choices, fixed bench properties)
# ---------------------------------------------------------------------------
_FORCE_LIMIT_N = 6.0
_TRAVEL_LIMIT_M = 0.25
_VELOCITY_LIMIT_M_PER_S = 3.0
_DT_S = 0.001
_KNOWN_MASS_KG = 2.0
_SENSOR_STEP = 1e-06
_MIN_SAMPLES = 1
_MAX_SAMPLES = 20000
_MAX_PAGE = 2000
_CAMPAIGN_START = "2026-07-20T08:00:00-06:00"
_CAMPAIGN_END = "2026-07-24T17:00:00-06:00"
_LABEL_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,64}")
_TEMPLATE_NAMES = ("mixed_step_sweep", "double_pulse", "zero_force", "short_weak_kick")
_TEMPLATE_KEYS: Dict[str, List[str]] = {
    "mixed_step_sweep": [
        "sample_count",
        "step_force_n",
        "step_duration_s",
        "chirp_amplitude_n",
        "chirp_start_hz",
        "chirp_end_hz",
    ],
    "double_pulse": ["sample_count"],
    "zero_force": ["sample_count"],
    "short_weak_kick": ["sample_count", "kick_force_n", "kick_samples"],
}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
class _Refusal(Exception):
    """A controlled refusal carrying the rig's stable error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_timezone.utc)
    return parsed


def _denver_tz():
    """America/Denver when the platform has tz data, else the July 2026 offset."""
    if ZoneInfo is not None:
        try:
            return ZoneInfo("America/Denver")
        except Exception:  # pragma: no cover - missing tz database
            pass
    return _timezone(timedelta(hours=-6))


def _local_timestamp(current_time: str) -> str:
    return _parse_instant(current_time).astimezone(_denver_tz()).isoformat(timespec="seconds")


def _quantize(value: float, resolution: float) -> float:
    """Round to the published sensor resolution, ties away from zero."""
    quantum = Decimal(repr(float(resolution)))
    rounded = Decimal(repr(float(value))).quantize(quantum, rounding=ROUND_HALF_UP)
    result = float(rounded)
    return 0.0 if result == 0.0 else result


def _as_float(value, field: str, code: str = "invalid_arguments") -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(code, f"{field} must be a number", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("non_finite_value", f"{field} must be a finite number", field)
    return number


def _as_int(value, field: str, code: str = "invalid_arguments") -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(code, f"{field} must be an integer", field)
    return int(value)


# ---------------------------------------------------------------------------
# Template expansion (deterministic generators of concrete force arrays)
# ---------------------------------------------------------------------------
def _int_param(params: Dict[str, Union[int, float]], key: str, default: int, minimum: int, maximum: int) -> int:
    if key in params:
        raw = params[key]
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise _Refusal("invalid_template_parameters", f"template_parameters.{key} must be an integer", key)
        value = int(raw)
    else:
        value = int(default)
    if value < minimum or value > maximum:
        raise _Refusal(
            "invalid_template_parameters",
            f"template_parameters.{key} must be in {minimum}..{maximum}",
            key,
        )
    return value


def _float_param(
    params: Dict[str, Union[int, float]],
    key: str,
    default: float,
    minimum: float,
    maximum: float,
) -> float:
    if key in params:
        raw = params[key]
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise _Refusal("invalid_template_parameters", f"template_parameters.{key} must be a number", key)
        value = float(raw)
    else:
        value = float(default)
    if not math.isfinite(value):
        raise _Refusal("non_finite_value", f"template_parameters.{key} must be finite", key)
    if value < minimum or value > maximum:
        raise _Refusal(
            "invalid_template_parameters",
            f"template_parameters.{key} must be in {minimum}..{maximum}",
            key,
        )
    return value


def _expand_mixed_step_sweep(params, dt: float, force_limit: float):
    count = _int_param(params, "sample_count", 3000, _MIN_SAMPLES, _MAX_SAMPLES)
    duration = count * dt
    step_force = _float_param(params, "step_force_n", 2.0, 0.0, force_limit)
    step_time = _float_param(params, "step_duration_s", 0.4, 0.0, duration)
    amplitude = _float_param(params, "chirp_amplitude_n", 3.0, 0.0, force_limit)
    start_hz = _float_param(params, "chirp_start_hz", 0.5, 0.05, 20.0)
    end_hz = _float_param(params, "chirp_end_hz", 3.0, 0.05, 20.0)
    step_samples = min(count, int(round(step_time / dt)))
    forces: List[float] = []
    for n in range(count):
        t = n * dt
        step_part = step_force if n < step_samples else 0.0
        phase = 2.0 * math.pi * (start_hz * t + (end_hz - start_hz) * t * t / (2.0 * duration))
        forces.append(step_part + amplitude * math.sin(phase))
    resolved: Dict[str, Union[int, float]] = {
        "sample_count": count,
        "step_force_n": step_force,
        "step_duration_s": step_time,
        "chirp_amplitude_n": amplitude,
        "chirp_start_hz": start_hz,
        "chirp_end_hz": end_hz,
    }
    return resolved, forces


def _expand_double_pulse(params, dt: float, force_limit: float):
    # Canonical held-out fixture shared with MechanicsTrialVerifier's
    # RUN-M4-HELD-01: a bipolar raised-cosine double pulse (positive lobe
    # samples 100-499 at +1.5 N, negative lobe samples 700-1049 at -1.2 N),
    # followed by free ring-down. Keeping this expansion identical to the
    # verifier's pinned profile makes the two members describe one experiment.
    count = _int_param(params, "sample_count", 2500, _MIN_SAMPLES, _MAX_SAMPLES)
    first_start, first_width, first_amplitude = 100, 400, 1.5
    second_start, second_width, second_amplitude = 700, 350, -1.2
    if count < second_start + second_width:
        raise _Refusal(
            "invalid_template_parameters",
            f"double_pulse canonical windows require at least "
            f"{second_start + second_width} samples; got {count}",
            "sample_count",
        )
    forces = [0.0] * count
    for index in range(first_start, first_start + first_width):
        forces[index] = first_amplitude * 0.5 * (
            1.0 - math.cos(2.0 * math.pi * (index - first_start) / first_width)
        )
    for index in range(second_start, second_start + second_width):
        forces[index] = second_amplitude * 0.5 * (
            1.0 - math.cos(2.0 * math.pi * (index - second_start) / second_width)
        )
    peak_force = max(abs(value) for value in forces)
    if peak_force > force_limit + 1e-12:
        raise _Refusal(
            "force_out_of_bounds",
            f"expanded force peak {peak_force:.6f} N exceeds {force_limit} N",
            "template_parameters",
        )
    resolved: Dict[str, Union[int, float]] = {
        "sample_count": count,
        "first_start_sample": first_start,
        "first_width_samples": first_width,
        "first_amplitude_n": first_amplitude,
        "second_start_sample": second_start,
        "second_width_samples": second_width,
        "second_amplitude_n": second_amplitude,
    }
    return resolved, forces


def _expand_zero_force(params, dt: float, force_limit: float):
    count = _int_param(params, "sample_count", 2000, _MIN_SAMPLES, _MAX_SAMPLES)
    return {"sample_count": count}, [0.0] * count


def _expand_short_weak_kick(params, dt: float, force_limit: float):
    count = _int_param(params, "sample_count", 5, _MIN_SAMPLES, _MAX_SAMPLES)
    kick_force = _float_param(params, "kick_force_n", 2.0, 0.0, force_limit)
    kick_samples = _int_param(params, "kick_samples", 5, 1, count)
    forces = [kick_force if n < kick_samples else 0.0 for n in range(count)]
    resolved: Dict[str, Union[int, float]] = {
        "sample_count": count,
        "kick_force_n": kick_force,
        "kick_samples": kick_samples,
    }
    return resolved, forces


def _expand_template(name: str, params: Dict[str, Union[int, float]], dt: float, force_limit: float):
    if name not in _TEMPLATE_KEYS:
        raise _Refusal(
            "unknown_template",
            "template_name must be one of " + ", ".join(_TEMPLATE_NAMES),
            "template_name",
        )
    allowed = _TEMPLATE_KEYS[name]
    for key in params:
        if not isinstance(key, str) or key not in allowed:
            raise _Refusal(
                "invalid_template_parameters",
                f"template_parameters.{key} is not applicable to {name}; allowed keys: {', '.join(allowed)}",
                "template_parameters",
            )
    if name == "mixed_step_sweep":
        return _expand_mixed_step_sweep(params, dt, force_limit)
    if name == "double_pulse":
        return _expand_double_pulse(params, dt, force_limit)
    if name == "zero_force":
        return _expand_zero_force(params, dt, force_limit)
    return _expand_short_weak_kick(params, dt, force_limit)


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------
class SensorResolution(BaseModel):
    """Per-channel published decimal resolution in SI units."""

    x_m: float = _SENSOR_STEP
    v_m_per_s: float = _SENSOR_STEP
    a_m_per_s2: float = _SENSOR_STEP
    force_n: float = _SENSOR_STEP


class CarriageState(BaseModel):
    """Carriage displacement and velocity."""

    x_m: float = 0.0
    v_m_per_s: float = 0.0


class Kinematics(BaseModel):
    """Neutral min/max diagnostics computed from published rows only."""

    x_min_m: float
    x_max_m: float
    v_min_m_per_s: float
    v_max_m_per_s: float
    a_min_m_per_s2: float
    a_max_m_per_s2: float


class ForceProfileSummary(BaseModel):
    """Metadata for the concrete expanded force array applied during a run."""

    source: Literal["explicit", "template"]
    template_name: Optional[str] = None
    template_parameters: Dict[str, Union[int, float]] = Field(default_factory=dict)
    min_force_n: float
    max_force_n: float


class TraceSample(BaseModel):
    """One pre-step sensor row: the state that produced that row's acceleration."""

    run_label: str
    sample_index: int = Field(ge=0)
    t_s: float
    x_m: float
    v_m_per_s: float
    a_m_per_s2: float
    force_n: float


class Bench(BaseModel):
    """Static Bench 1 facility record plus the current carriage state."""

    bench_label: str = "Bench 1"
    facility: str = "MechanicsLab, Boulder, Colorado, USA"
    timezone: str = "America/Denver"
    axis_convention: str = (
        "horizontal; positive force and positive displacement on the same axis; x=0 at rest"
    )
    dt_s: float = _DT_S
    known_mass_kg: float = _KNOWN_MASS_KG
    force_limit_n: float = _FORCE_LIMIT_N
    travel_limit_m: float = _TRAVEL_LIMIT_M
    velocity_limit_m_per_s: float = _VELOCITY_LIMIT_M_PER_S
    sensor_resolution: SensorResolution = Field(default_factory=SensorResolution)
    campaign_window_start: str = _CAMPAIGN_START
    campaign_window_end: str = _CAMPAIGN_END
    supported_run_kinds: List[Literal["excitation", "held_out"]] = Field(
        default_factory=lambda: ["excitation", "held_out"]
    )
    supported_profile_templates: List[str] = Field(default_factory=lambda: list(_TEMPLATE_NAMES))
    carriage_x_m: float = 0.0
    carriage_v_m_per_s: float = 0.0
    mounted_module_label: str = "Module 4"


class MountedModule(BaseModel):
    """The mounted client module; k and c drive the bench and are never published."""

    module_label: str = "Module 4"
    client: str = "Vantage Suspension"
    bench_label: str = "Bench 1"
    mounted_at: str = "2026-07-20T08:00:00-06:00"
    k_n_per_m: float = 80.0
    c_n_s_per_m: float = 4.0


class Run(BaseModel):
    """Immutable published experiment record with its recorded trace."""

    run_label: str
    bench_label: str = "Bench 1"
    module_label: str = "Module 4"
    client: str = "Vantage Suspension"
    kind: Literal["excitation", "held_out"]
    status: Literal["completed", "voided"] = "completed"
    created_at: str
    voided_at: Optional[str] = None
    void_reason: Optional[str] = None
    replaced_by_run_label: Optional[str] = None
    dt_s: float = _DT_S
    known_mass_kg: float = _KNOWN_MASS_KG
    sample_count: int = Field(ge=1, le=_MAX_SAMPLES)
    initial_x_m: float = 0.0
    initial_v_m_per_s: float = 0.0
    force_profile: ForceProfileSummary
    kinematics: Kinematics
    post_step_state: CarriageState
    sensor_resolution: SensorResolution = Field(default_factory=SensorResolution)
    force_n: List[float] = Field(default_factory=list)
    samples: List[TraceSample] = Field(default_factory=list)


class MainModel(BaseModel):
    """Complete rig state: bench, mounted module and every published run."""

    current_time: str = "2026-07-20T14:00:00+00:00"
    bench: Bench = Field(default_factory=Bench)
    mounted_module: MountedModule = Field(default_factory=MountedModule)
    runs: Dict[str, Run] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    SensorResolution,
    CarriageState,
    Kinematics,
    ForceProfileSummary,
    TraceSample,
    Bench,
    MountedModule,
    Run,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/bench", "/mounted_module"],
    "advance": [],
    "protected": [
        "/bench/bench_label",
        "/bench/timezone",
        "/bench/dt_s",
        "/bench/known_mass_kg",
        "/bench/sensor_resolution",
        "/mounted_module/bench_label",
        "/mounted_module/module_label",
    ],
    "collections": {},
}

_IMMUTABLE_RUN_FIELDS = (
    "bench_label",
    "module_label",
    "client",
    "kind",
    "created_at",
    "dt_s",
    "known_mass_kg",
    "sample_count",
    "initial_x_m",
    "initial_v_m_per_s",
    "force_profile",
    "kinematics",
    "post_step_state",
    "sensor_resolution",
    "force_n",
    "samples",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the rig state."""
    bench = after.get("bench") or {}
    module = after.get("mounted_module") or {}
    if module.get("bench_label") != bench.get("bench_label"):
        raise ValueError(
            f"mounted_module.bench_label {module.get('bench_label')!r} must equal "
            f"bench.bench_label {bench.get('bench_label')!r}"
        )
    stiffness = module.get("k_n_per_m")
    damping = module.get("c_n_s_per_m")
    if not isinstance(stiffness, (int, float)) or isinstance(stiffness, bool) or stiffness <= 0:
        raise ValueError(f"mounted_module.k_n_per_m must be a positive number, got {stiffness!r}")
    if not isinstance(damping, (int, float)) or isinstance(damping, bool) or damping < 0:
        raise ValueError(f"mounted_module.c_n_s_per_m must be a non-negative number, got {damping!r}")

    runs_before = before.get("runs") or {}
    runs_after = after.get("runs") or {}
    for label in runs_before:
        if label not in runs_after:
            raise ValueError(f"runs[{label!r}] cannot be deleted; void it instead of removing it")
    for label, run in runs_after.items():
        if run.get("run_label") != label:
            raise ValueError(f"runs[{label!r}].run_label must be {label!r}, got {run.get('run_label')!r}")
        count = run.get("sample_count")
        samples = run.get("samples") or []
        forces = run.get("force_n") or []
        if len(samples) != count:
            raise ValueError(f"runs[{label!r}] must keep {count} samples, found {len(samples)}")
        if len(forces) != count:
            raise ValueError(f"runs[{label!r}] must keep {count} force values, found {len(forces)}")
        for index, sample in enumerate(samples):
            if sample.get("sample_index") != index:
                raise ValueError(f"runs[{label!r}].samples[{index}] must have sample_index {index}")
            if sample.get("run_label") != label:
                raise ValueError(f"runs[{label!r}].samples[{index}].run_label must be {label!r}")
        status = run.get("status")
        if status == "voided" and not (run.get("void_reason") or "").strip():
            raise ValueError(f"runs[{label!r}] is voided and needs a non-empty void_reason")
        if status == "completed" and (run.get("void_reason") is not None or run.get("voided_at") is not None):
            raise ValueError(f"runs[{label!r}] is completed, so void_reason and voided_at must stay null")
        replacement = run.get("replaced_by_run_label")
        if replacement is not None:
            target = runs_after.get(replacement)
            if target is None:
                raise ValueError(f"runs[{label!r}].replaced_by_run_label {replacement!r} does not exist")
            if target.get("status") != "completed":
                raise ValueError(
                    f"runs[{label!r}].replaced_by_run_label {replacement!r} must be a completed run"
                )
            if target.get("kind") != run.get("kind"):
                raise ValueError(
                    f"runs[{label!r}].replaced_by_run_label {replacement!r} must have kind {run.get('kind')!r}"
                )
        previous = runs_before.get(label)
        if previous is not None:
            if previous.get("status") == "voided" and status != "voided":
                raise ValueError(f"runs[{label!r}] is already voided and cannot be re-opened")
            for field in _IMMUTABLE_RUN_FIELDS:
                if previous.get(field) != run.get(field):
                    raise ValueError(
                        f"runs[{label!r}].{field} is immutable; only status, voided_at, "
                        "void_reason and replaced_by_run_label may change"
                    )


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------
def _run_summary(run: Run) -> dict:
    return {
        "run_label": run.run_label,
        "bench_label": run.bench_label,
        "module_label": run.module_label,
        "client": run.client,
        "kind": run.kind,
        "status": run.status,
        "created_at": run.created_at,
        "voided_at": run.voided_at,
        "void_reason": run.void_reason,
        "replaced_by_run_label": run.replaced_by_run_label,
        "dt_s": run.dt_s,
        "known_mass_kg": run.known_mass_kg,
        "sample_count": run.sample_count,
        "initial_x_m": run.initial_x_m,
        "initial_v_m_per_s": run.initial_v_m_per_s,
        "force_profile": {
            "source": run.force_profile.source,
            "template_name": run.force_profile.template_name,
            "template_parameters": dict(run.force_profile.template_parameters),
            "min_force_n": run.force_profile.min_force_n,
            "max_force_n": run.force_profile.max_force_n,
        },
        "kinematics": run.kinematics.model_dump(),
        "post_step_state": run.post_step_state.model_dump(),
        "sensor_resolution": run.sensor_resolution.model_dump(),
    }


def _run_row(run: Run) -> dict:
    return {
        "run_label": run.run_label,
        "kind": run.kind,
        "status": run.status,
        "module_label": run.module_label,
        "client": run.client,
        "sample_count": run.sample_count,
        "created_at": run.created_at,
        "void_reason": run.void_reason,
        "replaced_by_run_label": run.replaced_by_run_label,
    }


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class MechanicsTestRig:
    """Bench 1 technician instrument for MechanicsLab."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- shared helpers ----------------------------------------------------
    def _lookup(self, run_label) -> Run:
        if not isinstance(run_label, str):
            raise _Refusal("invalid_run_label", "run_label must be a string", "run_label")
        run = self.config.runs.get(run_label)
        if run is None:
            raise _Refusal("run_not_found", f"no run is published under run_label {run_label!r}", "run_label")
        return run

    # -- tools -------------------------------------------------------------
    @tool
    def get_bench_status(self) -> dict:
        """Report the Bench 1 setup, limits, carriage state and mounted module.

        Read-only. Use it to learn the bench constants (dt and known mass) that the
        fit and verification members need, the force/travel/velocity limits, the
        published sensor resolution and the profile templates available to
        run_experiment. The module's stiffness and damping are never reported.

        Returns:
            dict: bench_label, facility, timezone, axis_convention, dt_s,
            known_mass_kg, force_limit_n, travel_limit_m, velocity_limit_m_per_s,
            sensor_resolution, carriage_state, mounted_module, supported_run_kinds,
            supported_profile_templates, campaign_window and as_of.
        """
        bench = self.config.bench
        module = self.config.mounted_module
        return {
            "bench_label": bench.bench_label,
            "facility": bench.facility,
            "timezone": bench.timezone,
            "axis_convention": bench.axis_convention,
            "dt_s": bench.dt_s,
            "known_mass_kg": bench.known_mass_kg,
            "force_limit_n": bench.force_limit_n,
            "travel_limit_m": bench.travel_limit_m,
            "velocity_limit_m_per_s": bench.velocity_limit_m_per_s,
            "sensor_resolution": bench.sensor_resolution.model_dump(),
            "carriage_state": {
                "x_m": bench.carriage_x_m,
                "v_m_per_s": bench.carriage_v_m_per_s,
            },
            "mounted_module": {
                "module_label": module.module_label,
                "client": module.client,
                "bench_label": module.bench_label,
                "mounted_at": module.mounted_at,
            },
            "supported_run_kinds": list(bench.supported_run_kinds),
            "supported_profile_templates": list(bench.supported_profile_templates),
            "campaign_window": {
                "start": bench.campaign_window_start,
                "end": bench.campaign_window_end,
            },
            "as_of": _local_timestamp(self.config.current_time),
        }

    @tool
    def run_experiment(
        self,
        run_label: str,
        kind: Literal["excitation", "held_out"],
        initial_x_m: float = 0.0,
        initial_v_m_per_s: float = 0.0,
        force_n: Optional[List[float]] = None,
        template_name: Optional[
            Literal["mixed_step_sweep", "double_pulse", "zero_force", "short_weak_kick"]
        ] = None,
        template_parameters: Optional[Dict[str, Union[int, float]]] = None,
    ) -> dict:
        """Drive a bounded force profile on Bench 1 and publish an immutable run.

        The carriage is reset to initial_x_m / initial_v_m_per_s, exactly
        sample_count steps run at the fixed 0.001 s bench timestep, and every
        sample is published as a pre-step row (x, v, a, applied force). Supply
        either an explicit force_n array or one of the bench templates
        (mixed_step_sweep, double_pulse, zero_force, short_weak_kick); forces are
        recorded at the 1e-6 N sensor resolution. Duplicate labels, out-of-window
        calls, out-of-bounds counts/forces/initial conditions and unknown
        templates are refused with no state change.

        Args:
            run_label: Unique caller-chosen identity, 1-64 characters from
                A-Z a-z 0-9 . _ -; a published or voided label cannot be reused.
            kind: "excitation" or "held_out"; stored and filterable only.
            initial_x_m: Initial carriage displacement in metres, within
                -0.25..0.25; omitted means 0.0.
            initial_v_m_per_s: Initial carriage velocity in m/s, within
                -3.0..3.0; omitted means 0.0.
            force_n: Explicit per-sample force array in newtons, length 1..20000,
                each value finite and |value| <= 6.0 N.
            template_name: Deterministic generator name, mutually exclusive with
                force_n.
            template_parameters: Numeric options for template_name; omitted keys
                use the documented defaults and every accepted key changes the
                expanded force array.

        Returns:
            dict: the completed run summary (run_label, kind, status, created_at,
            dt_s, known_mass_kg, sample_count, initial conditions, force_profile,
            kinematics, post_step_state, sensor_resolution) for use with
            get_run_trace. Refusals return {"success": false, "error": {...}}.
        """
        try:
            run, carriage = self._execute_run(
                run_label,
                kind,
                initial_x_m,
                initial_v_m_per_s,
                force_n,
                template_name,
                template_parameters,
            )
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive safety net
            return _Refusal("internal_error", f"run_experiment could not complete: {exc}").envelope()

        self.config.runs[run.run_label] = run
        self.config.bench.carriage_x_m = carriage.x_m
        self.config.bench.carriage_v_m_per_s = carriage.v_m_per_s
        return _run_summary(run)

    def _execute_run(
        self,
        run_label,
        kind,
        initial_x_m,
        initial_v_m_per_s,
        force_n,
        template_name,
        template_parameters,
    ):
        bench = self.config.bench
        module = self.config.mounted_module

        now = _parse_instant(self.config.current_time)
        if now < _parse_instant(bench.campaign_window_start) or now > _parse_instant(bench.campaign_window_end):
            raise _Refusal(
                "outside_campaign_window",
                "run_experiment accepts new runs only between "
                f"{bench.campaign_window_start} and {bench.campaign_window_end} (America/Denver)",
            )

        if not isinstance(run_label, str) or _LABEL_PATTERN.fullmatch(run_label) is None:
            raise _Refusal(
                "invalid_run_label",
                "run_label must be 1-64 characters from A-Z a-z 0-9 . _ -",
                "run_label",
            )
        if run_label in self.config.runs:
            raise _Refusal(
                "duplicate_run_label",
                f"run_label {run_label!r} already exists; choose a new label",
                "run_label",
            )
        if not isinstance(kind, str) or kind not in ("excitation", "held_out"):
            raise _Refusal("invalid_kind", 'kind must be "excitation" or "held_out"', "kind")

        x0 = _as_float(initial_x_m, "initial_x_m", "invalid_initial_condition")
        if abs(x0) > bench.travel_limit_m:
            raise _Refusal(
                "initial_condition_out_of_bounds",
                f"initial_x_m {x0} m is outside -{bench.travel_limit_m}..{bench.travel_limit_m} m",
                "initial_x_m",
            )
        v0 = _as_float(initial_v_m_per_s, "initial_v_m_per_s", "invalid_initial_condition")
        if abs(v0) > bench.velocity_limit_m_per_s:
            raise _Refusal(
                "initial_condition_out_of_bounds",
                f"initial_v_m_per_s {v0} m/s is outside "
                f"-{bench.velocity_limit_m_per_s}..{bench.velocity_limit_m_per_s} m/s",
                "initial_v_m_per_s",
            )

        if force_n is None and template_name is None:
            raise _Refusal(
                "missing_force_profile",
                "supply either force_n (explicit array) or template_name",
            )
        if force_n is not None and template_name is not None:
            raise _Refusal(
                "profile_selection_conflict",
                "force_n and template_name are mutually exclusive",
            )
        if template_parameters is not None and template_name is None:
            raise _Refusal(
                "invalid_arguments",
                "template_parameters requires template_name",
                "template_parameters",
            )

        template_resolved: Dict[str, Union[int, float]] = {}
        if force_n is not None:
            if not isinstance(force_n, list):
                raise _Refusal("invalid_force_array", "force_n must be an array of numbers", "force_n")
            if not (_MIN_SAMPLES <= len(force_n) <= _MAX_SAMPLES):
                raise _Refusal(
                    "sample_count_out_of_bounds",
                    f"force_n has {len(force_n)} values; sample_count must be in "
                    f"{_MIN_SAMPLES}..{_MAX_SAMPLES}",
                    "force_n",
                )
            raw_forces = []
            for index, value in enumerate(force_n):
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise _Refusal("invalid_force_array", f"force_n[{index}] must be a number", "force_n")
                number = float(value)
                if not math.isfinite(number):
                    raise _Refusal("non_finite_value", f"force_n[{index}] must be finite", "force_n")
                raw_forces.append(number)
            source: Literal["explicit", "template"] = "explicit"
            template_name_value: Optional[str] = None
        else:
            if not isinstance(template_name, str):
                raise _Refusal("unknown_template", "template_name must be a string", "template_name")
            params: Dict[str, Union[int, float]] = {}
            if template_parameters is not None:
                if not isinstance(template_parameters, dict):
                    raise _Refusal(
                        "invalid_template_parameters",
                        "template_parameters must be an object of numeric values",
                        "template_parameters",
                    )
                params = template_parameters
            template_resolved, raw_forces = _expand_template(
                template_name, params, bench.dt_s, bench.force_limit_n
            )
            source = "template"
            template_name_value = template_name

        resolution = bench.sensor_resolution.force_n
        forces = [_quantize(value, resolution) for value in raw_forces]
        for index, value in enumerate(forces):
            if abs(value) > bench.force_limit_n:
                raise _Refusal(
                    "force_out_of_bounds",
                    f"expanded force at sample {index} is {value} N; |F| must be <= {bench.force_limit_n} N",
                    "force_n",
                )

        dt = bench.dt_s
        mass = bench.known_mass_kg
        stiffness = module.k_n_per_m
        damping = module.c_n_s_per_m
        sensor = bench.sensor_resolution

        x = x0
        v = v0
        samples: List[TraceSample] = []
        for index in range(len(forces)):
            applied = forces[index]
            acceleration = (applied - damping * v - stiffness * x) / mass
            samples.append(
                TraceSample(
                    run_label=run_label,
                    sample_index=index,
                    t_s=round(index * dt, 9),
                    x_m=_quantize(x, sensor.x_m),
                    v_m_per_s=_quantize(v, sensor.v_m_per_s),
                    a_m_per_s2=_quantize(acceleration, sensor.a_m_per_s2),
                    force_n=applied,
                )
            )
            v = v + acceleration * dt
            x = x + v * dt

        post = CarriageState(
            x_m=_quantize(x, sensor.x_m),
            v_m_per_s=_quantize(v, sensor.v_m_per_s),
        )
        kinematics = Kinematics(
            x_min_m=min(sample.x_m for sample in samples),
            x_max_m=max(sample.x_m for sample in samples),
            v_min_m_per_s=min(sample.v_m_per_s for sample in samples),
            v_max_m_per_s=max(sample.v_m_per_s for sample in samples),
            a_min_m_per_s2=min(sample.a_m_per_s2 for sample in samples),
            a_max_m_per_s2=max(sample.a_m_per_s2 for sample in samples),
        )
        run = Run(
            run_label=run_label,
            bench_label=bench.bench_label,
            module_label=module.module_label,
            client=module.client,
            kind=kind,
            status="completed",
            created_at=_local_timestamp(self.config.current_time),
            dt_s=dt,
            known_mass_kg=mass,
            sample_count=len(forces),
            initial_x_m=x0,
            initial_v_m_per_s=v0,
            force_profile=ForceProfileSummary(
                source=source,
                template_name=template_name_value,
                template_parameters=template_resolved,
                min_force_n=min(forces),
                max_force_n=max(forces),
            ),
            kinematics=kinematics,
            post_step_state=post,
            sensor_resolution=sensor.model_copy(deep=True),
            force_n=list(forces),
            samples=samples,
        )
        _run_summary(run)
        return run, post

    @tool
    def list_runs(
        self,
        kind: Optional[Literal["excitation", "held_out"]] = None,
        status: Optional[Literal["completed", "voided"]] = None,
    ) -> dict:
        """List published run labels and summaries, newest first.

        Read-only discovery across completed and voided runs so an operator can
        pick the current excitation or held-out run after a replacement. No trace
        rows and no module coefficients are returned.

        Args:
            kind: Optional filter, "excitation" or "held_out"; omitted means any.
            status: Optional filter, "completed" or "voided"; omitted means any.

        Returns:
            dict: runs (items with run_label, kind, status, module_label, client,
            sample_count, created_at, void_reason, replaced_by_run_label) and
            count of matching runs.
        """
        if kind is not None and (not isinstance(kind, str) or kind not in ("excitation", "held_out")):
            return _Refusal("invalid_filter", 'kind filter must be "excitation" or "held_out"', "kind").envelope()
        if status is not None and (not isinstance(status, str) or status not in ("completed", "voided")):
            return _Refusal("invalid_filter", 'status filter must be "completed" or "voided"', "status").envelope()

        rows: List[dict] = []
        for run in reversed(list(self.config.runs.values())):
            if kind is not None and run.kind != kind:
                continue
            if status is not None and run.status != status:
                continue
            rows.append(_run_row(run))
        return {"runs": rows, "count": len(rows)}

    @tool
    def get_run(self, run_label: str) -> dict:
        """Read one run's full summary, including void status and diagnostics.

        Read-only. Works for completed and voided runs so a retirement stays
        auditable. Confirms the case identity (bench, module, client), the
        reproducibility block (dt, known mass, initial conditions), the force
        profile metadata and neutral kinematics from the published rows.

        Args:
            run_label: Run identity returned by run_experiment or list_runs.

        Returns:
            dict: the run summary with run_label, bench_label, module_label,
            client, kind, status, created_at, voided_at, void_reason,
            replaced_by_run_label, dt_s, known_mass_kg, sample_count,
            initial conditions, force_profile, kinematics, post_step_state and
            sensor_resolution.
        """
        try:
            run = self._lookup(run_label)
        except _Refusal as refusal:
            return refusal.envelope()
        return _run_summary(run)

    @tool
    def get_run_trace(self, run_label: str, from_index: int = 0, count: int = 1000) -> dict:
        """Page a run's pre-step sensor rows in index order.

        Read-only. Each row is the pre-step state that produced that row's
        acceleration, published at the recorded sensor resolution; row n has
        t_s = n * dt_s and row 0 is the run's first sample. Voided runs remain
        readable and carry status voided.

        Args:
            run_label: Run identity returned by run_experiment or list_runs.
            from_index: Zero-based first sample index, within
                0..sample_count-1; omitted means 0.
            count: Maximum rows to return, 1..2000; omitted means 1000. Fewer
                rows are returned at the end of the trace.

        Returns:
            dict: run_label, bench_label, module_label, kind, status, dt_s,
            known_mass_kg, sample_count, from_index, returned_count, rows of
            {sample_index, t_s, x_m, v_m_per_s, a_m_per_s2, force_n}, has_more
            and next_index (null when the window reaches the last sample).
        """
        try:
            run = self._lookup(run_label)
            start = _as_int(from_index, "from_index", "invalid_index")
            limit = _as_int(count, "count", "invalid_count")
            if start < 0 or start > run.sample_count - 1:
                raise _Refusal(
                    "invalid_index",
                    f"from_index {start} is outside 0..{run.sample_count - 1}",
                    "from_index",
                )
            if limit < 1 or limit > _MAX_PAGE:
                raise _Refusal("invalid_count", f"count {limit} is outside 1..{_MAX_PAGE}", "count")
        except _Refusal as refusal:
            return refusal.envelope()

        end = min(start + limit, run.sample_count)
        rows = [
            {
                "sample_index": sample.sample_index,
                "t_s": sample.t_s,
                "x_m": sample.x_m,
                "v_m_per_s": sample.v_m_per_s,
                "a_m_per_s2": sample.a_m_per_s2,
                "force_n": sample.force_n,
            }
            for sample in run.samples[start:end]
        ]
        has_more = end < run.sample_count
        return {
            "run_label": run.run_label,
            "bench_label": run.bench_label,
            "module_label": run.module_label,
            "kind": run.kind,
            "status": run.status,
            "dt_s": run.dt_s,
            "known_mass_kg": run.known_mass_kg,
            "sample_count": run.sample_count,
            "from_index": start,
            "returned_count": len(rows),
            "rows": rows,
            "has_more": has_more,
            "next_index": end if has_more else None,
        }

    @tool
    def void_run(self, run_label: str, reason: str, replaced_by_run_label: Optional[str] = None) -> dict:
        """Retire a published run as voided without deleting its rows.

        Records why the run is unusable and, optionally, which later run of the
        same bench, module and kind supersedes it, so peers can select the
        current run. Only status, voided_at, void_reason and
        replaced_by_run_label change; trace rows, forces, initial conditions, dt
        and mass stay exactly as published. Voiding stays available after the
        campaign window closes.

        Args:
            run_label: Label of the completed run to retire.
            reason: Required non-empty explanation, up to 500 characters.
            replaced_by_run_label: Optional label of a different completed run of
                the same bench, module and kind that supersedes this one.

        Returns:
            dict: the voided run summary including status, voided_at,
            void_reason and replaced_by_run_label. Refusals return
            {"success": false, "error": {...}} and change no state.
        """
        try:
            run = self._lookup(run_label)
            if run.status == "voided":
                raise _Refusal(
                    "run_already_voided",
                    f"run_label {run.run_label!r} is already voided",
                    "run_label",
                )
            if not isinstance(reason, str) or not reason.strip():
                raise _Refusal("invalid_reason", "reason must be a non-empty string", "reason")
            if len(reason) > 500:
                raise _Refusal("invalid_reason", "reason must be at most 500 characters", "reason")
            replacement: Optional[str] = None
            if replaced_by_run_label is not None:
                if not isinstance(replaced_by_run_label, str):
                    raise _Refusal(
                        "invalid_replacement",
                        "replaced_by_run_label must be a string",
                        "replaced_by_run_label",
                    )
                if replaced_by_run_label == run.run_label:
                    raise _Refusal(
                        "invalid_replacement",
                        "a run cannot replace itself",
                        "replaced_by_run_label",
                    )
                target = self.config.runs.get(replaced_by_run_label)
                if target is None:
                    raise _Refusal(
                        "invalid_replacement",
                        f"run_label {replaced_by_run_label!r} does not exist",
                        "replaced_by_run_label",
                    )
                if target.status != "completed":
                    raise _Refusal(
                        "invalid_replacement",
                        f"run_label {replaced_by_run_label!r} is voided; the replacement must be completed",
                        "replaced_by_run_label",
                    )
                if (
                    target.bench_label != run.bench_label
                    or target.module_label != run.module_label
                    or target.kind != run.kind
                ):
                    raise _Refusal(
                        "invalid_replacement",
                        "the replacement must record the same bench_label, module_label and kind",
                        "replaced_by_run_label",
                    )
                replacement = replaced_by_run_label
        except _Refusal as refusal:
            return refusal.envelope()

        run.status = "voided"
        run.voided_at = _local_timestamp(self.config.current_time)
        run.void_reason = reason
        run.replaced_by_run_label = replacement
        return _run_summary(run)


TOOL_CLASS = MechanicsTestRig
