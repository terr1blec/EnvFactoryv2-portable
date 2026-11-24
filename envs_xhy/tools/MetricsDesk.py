"""MetricsDesk: the Ridgeway Model Lab research analyst's metric-series desk.

The analyst records step/instant metric series for succeeded runs, reads them back with
effective and demoted points, and records or retires citable side-by-side run comparisons
that are refused when the runs' dataset checksums differ or the revision is superseded.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


METRIC_NAME_PATTERN = r"^[A-Za-z][A-Za-z0-9_./-]{0,127}$"
_METRIC_NAME_RE = re.compile(METRIC_NAME_PATTERN)
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
STEP_MIN = 0
STEP_MAX = 10000000
DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 200

UNIT_CATALOGUE: Dict[str, str] = {
    "ratio": "dimensionless 0-1",
    "percent": "0-100 percentage",
    "loss_nats": "cross-entropy loss in nats",
    "bits_per_token": "compression in bits per token",
    "seconds": "elapsed wall-clock seconds",
    "tokens_per_second": "throughput",
    "usd": "United States dollars",
    "count": "integer quantity",
}

RUN_TERMINAL_STATUSES: Dict[str, bool] = {
    "queued": False,
    "running": False,
    "succeeded": True,
    "failed": False,
    "cancelled": False,
}

SERIES_VOID_REASONS = [
    "wrong_run_reference",
    "wrong_unit",
    "bad_points",
    "non_succeeded_run",
    "duplicate_series",
]

COMPARISON_VOID_REASONS = [
    "wrong_run_pair",
    "wrong_metric",
    "series_voided",
    "superseded_comparison",
]

REFUSAL_CODES = [
    "run_not_known",
    "run_not_succeeded",
    "no_metric_series",
    "series_voided",
    "unit_mismatch",
    "dataset_checksum_mismatch",
    "dataset_revision_superseded",
    "same_run",
    "metric_not_declared",
    "series_already_recorded",
    "series_not_known",
    "comparison_not_known",
    "series_already_voided",
    "comparison_already_voided",
    "invalid_step",
    "invalid_value",
    "invalid_instant",
    "empty_points",
    "duplicate_step_in_request",
    "instant_out_of_window",
    "instant_in_future",
    "invalid_metric_name",
    "unit_not_in_catalogue",
    "invalid_void_reason",
    "unsupported_hash_algorithm",
    "invalid_checksum",
    "invalid_declared_metric",
    "invalid_terminal_status",
    "incomplete_terminal_status",
    "configuration_conflict",
    "series_exists_for_failed_run",
    "window_excludes_stored_points",
    "invalid_revision_state",
    "superseded_revision_not_named",
    "checksum_conflict",
]

EVENT_TYPES = [
    "run_handoff_recorded",
    "dataset_revision_state_recorded",
    "metric_series_recorded",
    "metric_points_appended",
    "metric_series_voided",
    "comparison_recorded",
    "comparison_voided",
]


def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _parse_instant(value: object) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _instant_key(value: object) -> datetime:
    parsed = _parse_instant(value)
    if parsed is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    return parsed


def _present(value: object) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return value.strip() != ""
    return True


class DeclaredMetric(BaseModel):
    """One metric declaration copied from a run configuration."""

    name: str = Field(description="Metric name matching the lab metric-name pattern.")
    unit: str = Field(description="Unit code from the lab unit catalogue.")


class RunHandoff(BaseModel):
    """Read-only mirror of one submitted run's frozen configuration and JobFloor status."""

    run_request_reference: str = Field(description="RunDesk run request reference, stored verbatim.")
    configuration_hash: str = Field(description="RunDesk configuration hash, stored verbatim.")
    config_hash_algorithm: str = Field(default="sha256", description="Hash algorithm label; always sha256.")
    dataset_revision_reference: str = Field(description="DataVault dataset revision cited by the configuration.")
    dataset_checksum: str = Field(description="SHA-256 checksum frozen in the configuration.")
    model_revision_reference: str = Field(description="ModelShelf model revision cited by the configuration.")
    campaign: str = Field(description="Campaign label used to group listings.")
    declared_metrics: List[DeclaredMetric] = Field(
        default_factory=list, description="Ordered metric name/unit declarations from the configuration."
    )
    terminal_status: Literal["queued", "running", "succeeded", "failed", "cancelled"] = Field(
        description="Status mirrored verbatim from JobFloor."
    )
    exit_code: Optional[int] = Field(default=None, description="Process exit code, null before exit.")
    log_reference: Optional[str] = Field(default=None, description="JobFloor log reference.")
    started_at: Optional[str] = Field(default=None, description="UTC instant the job started.")
    ended_at: Optional[str] = Field(default=None, description="UTC instant the job ended.")
    observed_at: str = Field(description="UTC instant this mirror was last recorded.")


class DatasetRevisionBinding(BaseModel):
    """Mirrored DataVault state for one dataset revision."""

    dataset_revision_reference: str = Field(description="DataVault dataset revision reference.")
    checksum_algorithm: str = Field(default="sha256", description="Checksum algorithm label; always sha256.")
    checksum_value: str = Field(description="SHA-256 hex of the revision; immutable once recorded.")
    revision_state: Literal["current", "superseded"] = Field(default="current", description="Mirrored revision state.")
    superseded_by_revision_reference: Optional[str] = Field(
        default=None, description="Replacement revision named when superseded."
    )
    observed_at: str = Field(description="UTC instant this state fact was last recorded.")


class MetricPoint(BaseModel):
    """One append-only observation inside a metric series."""

    sequence: int = Field(description="1-based monotonic position within the series.")
    step: int = Field(description="Training step of the observation.")
    value: float = Field(description="Finite numeric observation.")
    instant: str = Field(description="UTC instant the run observed the value.")
    recorded_at: str = Field(description="UTC instant the analyst recorded the point.")
    effective: bool = Field(default=True, description="True only for the last-recorded entry at its step.")


class SeriesVoid(BaseModel):
    """Retirement record of a metric series."""

    reason_code: str = Field(description="Series void reason code.")
    note: Optional[str] = Field(default=None, description="Short explanation.")
    at: str = Field(description="UTC instant the void was recorded.")


class MetricSeries(BaseModel):
    """One recorded metric series per run and metric name."""

    series_reference: str = Field(description="Desk-local series identifier ser_NNNNNN.")
    run_request_reference: str = Field(description="Run this series belongs to.")
    metric_name: str = Field(description="Declared metric name.")
    unit: str = Field(description="Declared unit code.")
    dataset_revision_reference: str = Field(description="Dataset revision copied from the configuration.")
    dataset_checksum: str = Field(description="Dataset checksum copied from the configuration.")
    model_revision_reference: str = Field(description="Model revision copied from the configuration.")
    campaign: str = Field(description="Campaign label copied from the run handoff.")
    series_state: Literal["live", "voided"] = Field(default="live", description="Live or voided.")
    points: List[MetricPoint] = Field(default_factory=list, description="Append-only point history.")
    point_count: int = Field(default=0, description="Number of stored points including demoted entries.")
    first_step: Optional[int] = Field(default=None, description="Smallest stored step.")
    last_step: Optional[int] = Field(default=None, description="Largest stored step.")
    correction_count: int = Field(default=0, description="Number of re-logged steps that demoted an earlier entry.")
    recorded_at: str = Field(description="UTC instant the series was created.")
    void: Optional[SeriesVoid] = Field(default=None, description="Void record when the series is voided.")


class AlignedPoint(BaseModel):
    """One step-aligned comparison value pair."""

    step: int = Field(description="Aligned training step.")
    base_value: float = Field(description="Effective value from the base series.")
    compare_value: float = Field(description="Effective value from the compare series.")
    delta: float = Field(description="compare_value - base_value.")


class ComparisonVoid(BaseModel):
    """Retirement record of a comparison."""

    reason_code: str = Field(description="Comparison void reason code.")
    note: Optional[str] = Field(default=None, description="Short explanation.")
    at: str = Field(description="UTC instant the void was recorded.")


class ComparisonRecord(BaseModel):
    """An immutable, citable side-by-side comparison of two runs on one metric."""

    comparison_reference: str = Field(description="Desk-local comparison identifier cmp_NNNNNN.")
    base_run_request_reference: str = Field(description="Run supplying base_value.")
    compare_run_request_reference: str = Field(description="Run supplying compare_value.")
    metric_name: str = Field(description="Compared metric name.")
    unit: str = Field(description="Unit shared by both series.")
    dataset_revision_reference: str = Field(description="The single dataset revision both runs cite.")
    dataset_checksum: str = Field(description="The single SHA-256 checksum both runs cite.")
    base_series_reference: str = Field(description="Series used for the base side.")
    compare_series_reference: str = Field(description="Series used for the compare side.")
    aligned_points: List[AlignedPoint] = Field(default_factory=list, description="Step-aligned value pairs.")
    common_step_count: int = Field(default=0, description="Number of aligned steps.")
    base_only_steps: List[int] = Field(default_factory=list, description="Steps only the base series holds.")
    compare_only_steps: List[int] = Field(default_factory=list, description="Steps only the compare series holds.")
    state: Literal["recorded", "voided"] = Field(default="recorded", description="Recorded or voided.")
    recorded_at: str = Field(description="UTC instant the comparison was created.")
    void: Optional[ComparisonVoid] = Field(default=None, description="Void record when the comparison is voided.")


class MetricEvent(BaseModel):
    """One append-only audit entry."""

    event_id: str = Field(description="evt_NNNNNN, monotonic in write order.")
    event_type: Literal[
        "run_handoff_recorded",
        "dataset_revision_state_recorded",
        "metric_series_recorded",
        "metric_points_appended",
        "metric_series_voided",
        "comparison_recorded",
        "comparison_voided",
    ] = Field(description="Kind of state change recorded.")
    run_request_reference: Optional[str] = Field(default=None, description="Run the event concerns.")
    series_reference: Optional[str] = Field(default=None, description="Series the event concerns.")
    comparison_reference: Optional[str] = Field(default=None, description="Comparison the event concerns.")
    dataset_revision_reference: Optional[str] = Field(default=None, description="Dataset revision the event concerns.")
    at: str = Field(description="UTC instant the event was written.")
    reason_code: Optional[str] = Field(default=None, description="Void reason code for void events.")
    note: Optional[str] = Field(default=None, description="Free-text explanation.")
    changed_fields: List[str] = Field(default_factory=list, description="Record fields the call changed.")


class MetricsDeskState(BaseModel):
    """Complete MetricsDesk state; an empty dict yields the opening world."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Desk clock as a UTC instant.")
    run_handoffs: Dict[str, RunHandoff] = Field(default_factory=dict, description="Mirrored runs keyed by run reference.")
    dataset_revision_bindings: Dict[str, DatasetRevisionBinding] = Field(
        default_factory=dict, description="Dataset revision state facts keyed by revision reference."
    )
    metric_series: Dict[str, MetricSeries] = Field(default_factory=dict, description="Series keyed by series reference.")
    comparisons: Dict[str, ComparisonRecord] = Field(
        default_factory=dict, description="Comparisons keyed by comparison reference."
    )
    events: Dict[str, MetricEvent] = Field(default_factory=dict, description="Audit trail keyed by event id.")
    series_seq: int = Field(default=0, description="Last issued series number.")
    comparison_seq: int = Field(default=0, description="Last issued comparison number.")
    event_seq: int = Field(default=0, description="Last issued event number.")


DATABASE_SCHEMA = [
    DeclaredMetric,
    RunHandoff,
    DatasetRevisionBinding,
    MetricPoint,
    SeriesVoid,
    MetricSeries,
    AlignedPoint,
    ComparisonVoid,
    ComparisonRecord,
    MetricEvent,
    MetricsDeskState,
]


AUTHORING_POLICY = {
    "seed": ["/run_handoffs", "/dataset_revision_bindings"],
    "advance": [],
    "protected": [
        "/metric_series",
        "/comparisons",
        "/events",
        "/series_seq",
        "/comparison_seq",
        "/event_seq",
    ],
    "collections": {
        "/run_handoffs": {"key": "run_request_reference"},
        "/dataset_revision_bindings": {"key": "dataset_revision_reference"},
        "/metric_series": {
            "key": "series_reference",
            "counter": "/series_seq",
            "counter_pattern": "^ser_([0-9]+)$",
        },
        "/comparisons": {
            "key": "comparison_reference",
            "counter": "/comparison_seq",
            "counter_pattern": "^cmp_([0-9]+)$",
        },
        "/events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_pattern": "^evt_([0-9]+)$",
        },
    },
}


_FROZEN_HANDOFF_FIELDS = (
    "configuration_hash",
    "config_hash_algorithm",
    "dataset_revision_reference",
    "dataset_checksum",
    "model_revision_reference",
    "campaign",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of run handoffs and revision bindings."""
    before_handoffs = before.get("run_handoffs") or {}
    after_handoffs = after.get("run_handoffs") or {}
    before_bindings = before.get("dataset_revision_bindings") or {}
    after_bindings = after.get("dataset_revision_bindings") or {}

    for key, row in after_bindings.items():
        ref = row.get("dataset_revision_reference")
        if ref != key:
            raise ValueError(
                f"dataset revision binding {key}: dataset_revision_reference must equal the row key {key!r}, got {ref!r}"
            )
        if row.get("checksum_algorithm") != "sha256":
            raise ValueError(f"dataset revision binding {key}: checksum_algorithm must be sha256")
        checksum = row.get("checksum_value")
        if not isinstance(checksum, str) or not _HEX64_RE.match(checksum):
            raise ValueError(
                f"dataset revision binding {key}: checksum_value must be 64 lowercase hexadecimal characters, got {checksum!r}"
            )
        state = row.get("revision_state")
        if state not in ("current", "superseded"):
            raise ValueError(f"dataset revision binding {key}: revision_state must be current or superseded, got {state!r}")
        if state == "superseded":
            successor = row.get("superseded_by_revision_reference")
            if not isinstance(successor, str) or not successor.strip() or successor == ref:
                raise ValueError(
                    f"dataset revision binding {key}: a superseded revision needs a different "
                    f"superseded_by_revision_reference, got {successor!r}"
                )
        previous = before_bindings.get(key)
        if previous is not None and previous.get("checksum_value") != checksum:
            raise ValueError(
                f"dataset revision binding {key}: checksum_value is immutable; "
                f"{previous.get('checksum_value')!r} cannot become {checksum!r}"
            )

    for key, row in after_handoffs.items():
        ref = row.get("run_request_reference")
        if ref != key:
            raise ValueError(
                f"run handoff {key}: run_request_reference must equal the row key {key!r}, got {ref!r}"
            )
        status = row.get("terminal_status")
        if status not in RUN_TERMINAL_STATUSES:
            raise ValueError(
                f"run handoff {key}: terminal_status must be one of {sorted(RUN_TERMINAL_STATUSES)}, got {status!r}"
            )
        for metric in row.get("declared_metrics") or []:
            if not isinstance(metric, dict) or metric.get("unit") not in UNIT_CATALOGUE:
                raise ValueError(
                    f"run handoff {key}: declared metric unit must be one of {sorted(UNIT_CATALOGUE)}, got {metric!r}"
                )
        if not isinstance(row.get("dataset_checksum"), str) or not _HEX64_RE.match(row.get("dataset_checksum") or ""):
            raise ValueError(f"run handoff {key}: dataset_checksum must be 64 lowercase hexadecimal characters")
        started = _parse_instant(row.get("started_at"))
        ended = _parse_instant(row.get("ended_at"))
        if started is not None and ended is not None and ended < started:
            raise ValueError(f"run handoff {key}: ended_at must not be earlier than started_at")
        previous = before_handoffs.get(key)
        if previous is not None:
            for field in _FROZEN_HANDOFF_FIELDS:
                if previous.get(field) != row.get(field):
                    raise ValueError(
                        f"run handoff {key}: {field} is frozen at {previous.get(field)!r} and cannot become "
                        f"{row.get(field)!r}; a changed configuration is a distinct run record"
                    )
            if (previous.get("declared_metrics") or []) != (row.get("declared_metrics") or []):
                raise ValueError(
                    f"run handoff {key}: declared_metrics is frozen at {previous.get('declared_metrics')!r}; "
                    f"a changed configuration is a distinct run record"
                )

    series_rows = after.get("metric_series") or {}
    for key, row in series_rows.items():
        run_ref = row.get("run_request_reference")
        if run_ref not in after_handoffs:
            raise ValueError(f"metric series {key}: run_request_reference {run_ref!r} does not exist in run_handoffs")
        handoff = after_handoffs[run_ref]
        if row.get("dataset_checksum") != handoff.get("dataset_checksum"):
            raise ValueError(
                f"metric series {key}: dataset_checksum must equal run {run_ref} frozen checksum "
                f"{handoff.get('dataset_checksum')!r}, got {row.get('dataset_checksum')!r}"
            )
        if row.get("dataset_revision_reference") not in after_bindings:
            raise ValueError(
                f"metric series {key}: dataset_revision_reference "
                f"{row.get('dataset_revision_reference')!r} has no dataset revision binding; record the "
                f"revision state before recording a series that cites it"
            )

    for key, row in (after.get("comparisons") or {}).items():
        for side in ("base_series_reference", "compare_series_reference"):
            if row.get(side) not in series_rows:
                raise ValueError(f"comparison {key}: {side} {row.get(side)!r} does not exist in metric_series")


class MetricsDesk:
    """The Ridgeway Model Lab research analyst's metric-series desk."""

    def __init__(self, config: dict):
        self.config = MetricsDeskState(**config)

    # ------------------------------------------------------------------ helpers

    def _emit(
        self,
        event_type: str,
        run_request_reference: Optional[str] = None,
        series_reference: Optional[str] = None,
        comparison_reference: Optional[str] = None,
        dataset_revision_reference: Optional[str] = None,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
        changed_fields: Optional[List[str]] = None,
    ) -> MetricEvent:
        number = self.config.event_seq
        while True:
            number += 1
            event_id = f"evt_{number:06d}"
            if event_id not in self.config.events:
                break
        self.config.event_seq = number
        event = MetricEvent(
            event_id=event_id,
            event_type=event_type,
            run_request_reference=run_request_reference,
            series_reference=series_reference,
            comparison_reference=comparison_reference,
            dataset_revision_reference=dataset_revision_reference,
            at=self.config.current_time,
            reason_code=reason_code,
            note=note,
            changed_fields=list(changed_fields or []),
        )
        self.config.events[event_id] = event
        return event

    def _alloc_series_reference(self) -> str:
        number = self.config.series_seq
        while True:
            number += 1
            reference = f"ser_{number:06d}"
            if reference not in self.config.metric_series:
                break
        self.config.series_seq = number
        return reference

    def _alloc_comparison_reference(self) -> str:
        number = self.config.comparison_seq
        while True:
            number += 1
            reference = f"cmp_{number:06d}"
            if reference not in self.config.comparisons:
                break
        self.config.comparison_seq = number
        return reference

    def _comparability(self, series: MetricSeries):
        """Derive (comparability_state, reason, superseding_revision_reference) for a series."""
        if series.series_state == "voided":
            return "not_comparable", "series_voided", None
        binding = self.config.dataset_revision_bindings.get(series.dataset_revision_reference)
        if binding is None:
            return "not_comparable", "dataset_revision_superseded", None
        if binding.revision_state == "superseded":
            return "not_comparable", "dataset_revision_superseded", binding.superseded_by_revision_reference
        if binding.checksum_value != series.dataset_checksum:
            return "not_comparable", "dataset_checksum_mismatch", None
        return "comparable", None, None

    def _comparison_standing(self, comparison: ComparisonRecord):
        """Derive (comparability_state, reason, superseding_revision_reference) for a comparison."""
        base = self.config.metric_series.get(comparison.base_series_reference)
        other = self.config.metric_series.get(comparison.compare_series_reference)
        reason: Optional[str] = None
        successor: Optional[str] = None
        if base is None or other is None or base.series_state == "voided" or other.series_state == "voided":
            reason = "series_voided"
        else:
            binding = self.config.dataset_revision_bindings.get(comparison.dataset_revision_reference)
            if binding is None or binding.revision_state == "superseded":
                reason = "dataset_revision_superseded"
                if binding is not None:
                    successor = binding.superseded_by_revision_reference
            elif binding.checksum_value != comparison.dataset_checksum:
                reason = "dataset_checksum_mismatch"
        if comparison.state == "voided" and reason is None:
            reason = "series_voided"
        state = "not_comparable" if reason else "comparable"
        return state, reason, successor

    def _check_points(self, points, handoff: RunHandoff):
        """Validate a points payload; return (parsed_points, error_response)."""
        if not isinstance(points, list) or not points:
            return None, _refusal(
                "empty_points",
                "points must be a non-empty array of objects with step, value and instant.",
                "points",
            )
        window_start = _parse_instant(handoff.started_at)
        window_end = _parse_instant(handoff.ended_at)
        now = _parse_instant(self.config.current_time)
        seen_steps: List[int] = []
        parsed: List[tuple] = []
        for index, raw in enumerate(points):
            field = f"points[{index}]"
            if not isinstance(raw, dict):
                return None, _refusal(
                    "invalid_step", f"{field} must be an object with step, value and instant.", field
                )
            step = raw.get("step")
            if not _is_int(step) or step < STEP_MIN or step > STEP_MAX:
                return None, _refusal(
                    "invalid_step",
                    f"{field}.step must be an integer between {STEP_MIN} and {STEP_MAX}.",
                    f"{field}.step",
                )
            value = raw.get("value")
            if not _is_number(value) or not math.isfinite(float(value)):
                return None, _refusal(
                    "invalid_value",
                    f"{field}.value must be a finite JSON number; NaN and +/-Infinity are refused.",
                    f"{field}.value",
                )
            instant = raw.get("instant")
            moment = _parse_instant(instant)
            if moment is None:
                return None, _refusal(
                    "invalid_instant",
                    f"{field}.instant must be an ISO-8601 UTC instant such as 2026-07-20T15:12:00Z.",
                    f"{field}.instant",
                )
            if now is not None and moment > now:
                return None, _refusal(
                    "instant_in_future",
                    f"{field}.instant {instant} is later than the desk's current time {self.config.current_time}.",
                    f"{field}.instant",
                )
            if window_start is not None and moment < window_start:
                return None, _refusal(
                    "instant_out_of_window",
                    f"{field}.instant {instant} is before the run's started_at {handoff.started_at}.",
                    f"{field}.instant",
                )
            if window_end is not None and moment > window_end:
                return None, _refusal(
                    "instant_out_of_window",
                    f"{field}.instant {instant} is after the run's ended_at {handoff.ended_at}.",
                    f"{field}.instant",
                )
            if step in seen_steps:
                return None, _refusal(
                    "duplicate_step_in_request",
                    f"{field}.step {step} appears more than once in this request; re-log a step in a later "
                    f"append_metric_points call.",
                    f"{field}.step",
                )
            seen_steps.append(step)
            parsed.append((step, float(value), instant))
        return parsed, None

    def _page_params(self, page, page_size):
        if not _is_int(page) or page < 1:
            return None, None, _refusal("invalid_step", "page must be an integer of at least 1.", "page")
        if not _is_int(page_size) or page_size < 1 or page_size > MAX_PAGE_SIZE:
            return None, None, _refusal(
                "invalid_step",
                f"page_size must be an integer between 1 and {MAX_PAGE_SIZE}.",
                "page_size",
            )
        return page, page_size, None

    def _paginate(self, rows: List[dict], page: int, page_size: int) -> dict:
        start = (page - 1) * page_size
        return {
            "items": rows[start:start + page_size],
            "page": page,
            "page_size": page_size,
            "total": len(rows),
        }

    def _run_series(self, run_request_reference: str) -> List[MetricSeries]:
        return [
            series
            for series in self.config.metric_series.values()
            if series.run_request_reference == run_request_reference
        ]

    def _handoff_view(self, handoff: RunHandoff) -> dict:
        live = [s for s in self._run_series(handoff.run_request_reference) if s.series_state == "live"]
        live.sort(key=lambda s: (s.metric_name, s.series_reference))
        return {
            "run_request_reference": handoff.run_request_reference,
            "configuration_hash": handoff.configuration_hash,
            "config_hash_algorithm": handoff.config_hash_algorithm,
            "dataset_revision_reference": handoff.dataset_revision_reference,
            "dataset_checksum": handoff.dataset_checksum,
            "model_revision_reference": handoff.model_revision_reference,
            "campaign": handoff.campaign,
            "declared_metrics": [{"name": m.name, "unit": m.unit} for m in handoff.declared_metrics],
            "terminal_status": handoff.terminal_status,
            "exit_code": handoff.exit_code,
            "log_reference": handoff.log_reference,
            "started_at": handoff.started_at,
            "ended_at": handoff.ended_at,
            "observed_at": handoff.observed_at,
            "live_series_count": len(live),
            "live_metric_names": [s.metric_name for s in live],
        }

    def _binding_view(self, binding: DatasetRevisionBinding) -> dict:
        bound = [
            s
            for s in self.config.metric_series.values()
            if s.series_state == "live"
            and s.dataset_revision_reference == binding.dataset_revision_reference
            and s.dataset_checksum == binding.checksum_value
        ]
        return {
            "dataset_revision_reference": binding.dataset_revision_reference,
            "checksum_algorithm": binding.checksum_algorithm,
            "checksum_value": binding.checksum_value,
            "revision_state": binding.revision_state,
            "superseded_by_revision_reference": binding.superseded_by_revision_reference,
            "observed_at": binding.observed_at,
            "bound_live_series_count": len(bound),
        }

    def _series_view(self, series: MetricSeries) -> dict:
        comparability, reason, successor = self._comparability(series)
        points = sorted(series.points, key=lambda p: (p.step, _instant_key(p.recorded_at), p.sequence))
        history: Dict[int, dict] = {}
        for point in points:
            entry = history.setdefault(
                point.step,
                {
                    "step": point.step,
                    "entry_count": 0,
                    "effective_value": None,
                    "effective_instant": None,
                },
            )
            entry["entry_count"] += 1
            if point.effective:
                entry["effective_value"] = point.value
                entry["effective_instant"] = point.instant
        return {
            "series_reference": series.series_reference,
            "run_request_reference": series.run_request_reference,
            "metric_name": series.metric_name,
            "unit": series.unit,
            "dataset_revision_reference": series.dataset_revision_reference,
            "dataset_checksum": series.dataset_checksum,
            "model_revision_reference": series.model_revision_reference,
            "campaign": series.campaign,
            "series_state": series.series_state,
            "comparability_state": comparability,
            "superseding_revision_reference": successor,
            "comparability_reason": reason,
            "point_count": series.point_count,
            "first_step": series.first_step,
            "last_step": series.last_step,
            "correction_count": series.correction_count,
            "recorded_at": series.recorded_at,
            "void": (
                None
                if series.void is None
                else {"reason_code": series.void.reason_code, "note": series.void.note, "at": series.void.at}
            ),
            "points": [
                {
                    "sequence": point.sequence,
                    "step": point.step,
                    "value": point.value,
                    "instant": point.instant,
                    "recorded_at": point.recorded_at,
                    "effective": point.effective,
                }
                for point in points
            ],
            "step_history": [history[step] for step in sorted(history)],
        }

    def _series_summary(self, series: MetricSeries) -> dict:
        comparability, _reason, _successor = self._comparability(series)
        return {
            "series_reference": series.series_reference,
            "run_request_reference": series.run_request_reference,
            "metric_name": series.metric_name,
            "unit": series.unit,
            "campaign": series.campaign,
            "dataset_revision_reference": series.dataset_revision_reference,
            "series_state": series.series_state,
            "comparability_state": comparability,
            "point_count": series.point_count,
            "last_step": series.last_step,
            "recorded_at": series.recorded_at,
        }

    def _comparison_view(self, comparison: ComparisonRecord) -> dict:
        comparability, reason, successor = self._comparison_standing(comparison)
        return {
            "comparison_reference": comparison.comparison_reference,
            "base_run_request_reference": comparison.base_run_request_reference,
            "compare_run_request_reference": comparison.compare_run_request_reference,
            "metric_name": comparison.metric_name,
            "unit": comparison.unit,
            "dataset_revision_reference": comparison.dataset_revision_reference,
            "dataset_checksum": comparison.dataset_checksum,
            "base_series_reference": comparison.base_series_reference,
            "compare_series_reference": comparison.compare_series_reference,
            "aligned_points": [
                {
                    "step": point.step,
                    "base_value": point.base_value,
                    "compare_value": point.compare_value,
                    "delta": point.delta,
                }
                for point in comparison.aligned_points
            ],
            "common_step_count": comparison.common_step_count,
            "base_only_steps": list(comparison.base_only_steps),
            "compare_only_steps": list(comparison.compare_only_steps),
            "state": comparison.state,
            "comparability_state": comparability,
            "comparability_reason": reason,
            "superseding_revision_reference": successor,
            "recorded_at": comparison.recorded_at,
            "void": (
                None
                if comparison.void is None
                else {
                    "reason_code": comparison.void.reason_code,
                    "note": comparison.void.note,
                    "at": comparison.void.at,
                }
            ),
        }

    def _comparison_campaign(self, comparison: ComparisonRecord) -> Optional[str]:
        for reference in (comparison.base_series_reference, comparison.compare_series_reference):
            series = self.config.metric_series.get(reference)
            if series is not None:
                return series.campaign
        handoff = self.config.run_handoffs.get(comparison.base_run_request_reference)
        if handoff is not None:
            return handoff.campaign
        return None

    def _comparison_summary(self, comparison: ComparisonRecord) -> dict:
        comparability, _reason, _successor = self._comparison_standing(comparison)
        return {
            "comparison_reference": comparison.comparison_reference,
            "base_run_request_reference": comparison.base_run_request_reference,
            "compare_run_request_reference": comparison.compare_run_request_reference,
            "metric_name": comparison.metric_name,
            "unit": comparison.unit,
            "campaign": self._comparison_campaign(comparison),
            "dataset_checksum": comparison.dataset_checksum,
            "common_step_count": comparison.common_step_count,
            "state": comparison.state,
            "comparability_state": comparability,
            "recorded_at": comparison.recorded_at,
        }

    # ---------------------------------------------------------------- reference

    @tool
    def get_reference_data(self) -> dict:
        """Returns the closed catalogues MetricsDesk validates against.

        Read this before recording a run handoff, a series or a comparison so no unit code,
        status value, void reason or point bound has to be guessed.

        Returns:
            A catalogue object: units with meanings, run terminal statuses with their
            admits_series flag, series and comparison states, comparability states, refusal
            codes, series and comparison void reasons, the metric-name pattern, step bounds,
            value and instant formats and the paging limits.
        """
        return {
            "units": [{"code": code, "meaning": meaning} for code, meaning in UNIT_CATALOGUE.items()],
            "run_terminal_statuses": [
                {"value": value, "admits_series": admits} for value, admits in RUN_TERMINAL_STATUSES.items()
            ],
            "series_states": ["live", "voided"],
            "comparison_states": ["recorded", "voided"],
            "comparability_states": ["comparable", "not_comparable"],
            "refusal_codes": list(REFUSAL_CODES),
            "series_void_reasons": list(SERIES_VOID_REASONS),
            "comparison_void_reasons": list(COMPARISON_VOID_REASONS),
            "event_types": list(EVENT_TYPES),
            "metric_name_pattern": METRIC_NAME_PATTERN,
            "step_bounds": {"min": STEP_MIN, "max": STEP_MAX},
            "value": "finite JSON number; NaN and +/-Infinity refused",
            "instant_format": "ISO-8601 UTC instant, e.g. 2026-07-20T15:12:00Z",
            "paging": {"default_page_size": DEFAULT_PAGE_SIZE, "max_page_size": MAX_PAGE_SIZE},
        }

    # ------------------------------------------------------------- handoff intake

    @tool
    def record_run_handoff(
        self,
        run_request_reference: str,
        configuration_hash: str,
        dataset_revision_reference: str,
        dataset_checksum: str,
        model_revision_reference: str,
        campaign: str,
        declared_metrics: List[Dict[str, str]],
        terminal_status: Literal["queued", "running", "succeeded", "failed", "cancelled"],
        config_hash_algorithm: str = "sha256",
        exit_code: Optional[int] = None,
        log_reference: Optional[str] = None,
        started_at: Optional[str] = None,
        ended_at: Optional[str] = None,
    ) -> dict:
        """Records or refreshes the mirror of one run from RunDesk and JobFloor.

        The frozen configuration facts must be identical on every refresh; only the status,
        exit code, log reference and job window are refreshed. A refresh to `failed` or
        `cancelled` is refused while a live series exists for the run (void it first), and a
        window that would exclude a stored point of a live series is refused.

        Args:
            run_request_reference: RunDesk run reference, stored verbatim.
            configuration_hash: RunDesk configuration hash, 64 lowercase hex characters.
            dataset_revision_reference: DataVault revision the configuration cites.
            dataset_checksum: SHA-256 hex checksum frozen in the configuration.
            model_revision_reference: ModelShelf revision the configuration cites.
            campaign: Campaign label, e.g. `july-2026-sparse-attention`.
            declared_metrics: Objects with `name` (metric-name pattern) and `unit` (catalogue code).
            terminal_status: `queued`, `running`, `succeeded`, `failed` or `cancelled`.
            config_hash_algorithm: Hash algorithm label; only `sha256` is accepted.
            exit_code: Process exit code; required for `succeeded` and `failed`.
            log_reference: JobFloor log reference; required for `succeeded`, `failed`, `cancelled`.
            started_at: UTC instant the job started; required once the job has started.
            ended_at: UTC instant the job ended; required for `succeeded`, `failed`, `cancelled`.

        Returns:
            The mirrored run handoff with its frozen configuration, status, exit code, log
            reference, job window, `observed_at`, `live_series_count` and `live_metric_names`.
        """
        if not _present(run_request_reference) or not isinstance(run_request_reference, str):
            return _refusal(
                "run_not_known",
                "run_request_reference must be the non-blank run request reference issued by RunDesk.",
                "run_request_reference",
            )
        if config_hash_algorithm != "sha256":
            return _refusal(
                "unsupported_hash_algorithm",
                "config_hash_algorithm must be `sha256`; this desk stores the hash verbatim without recomputing it.",
                "config_hash_algorithm",
            )
        if not isinstance(configuration_hash, str) or not _HEX64_RE.match(configuration_hash):
            return _refusal(
                "invalid_checksum",
                "configuration_hash must be 64 lowercase hexadecimal characters as issued by RunDesk.",
                "configuration_hash",
            )
        if not isinstance(dataset_checksum, str) or not _HEX64_RE.match(dataset_checksum):
            return _refusal(
                "invalid_checksum",
                "dataset_checksum must be 64 lowercase hexadecimal characters.",
                "dataset_checksum",
            )
        for name, field in (
            (dataset_revision_reference, "dataset_revision_reference"),
            (model_revision_reference, "model_revision_reference"),
            (campaign, "campaign"),
        ):
            if not _present(name) or not isinstance(name, str):
                return _refusal("invalid_declared_metric", f"{field} must be a non-blank string.", field)

        if not isinstance(declared_metrics, list) or not declared_metrics:
            return _refusal(
                "invalid_declared_metric",
                "declared_metrics must be a non-empty array of objects with name and unit.",
                "declared_metrics",
            )
        parsed_metrics: List[DeclaredMetric] = []
        seen_names: List[str] = []
        for index, raw in enumerate(declared_metrics):
            field = f"declared_metrics[{index}]"
            if not isinstance(raw, dict):
                return _refusal("invalid_declared_metric", f"{field} must be an object with name and unit.", field)
            name = raw.get("name")
            unit = raw.get("unit")
            if not isinstance(name, str) or not _METRIC_NAME_RE.match(name):
                return _refusal(
                    "invalid_declared_metric",
                    f"{field}.name must match {METRIC_NAME_PATTERN}, got {name!r}.",
                    f"{field}.name",
                )
            if unit not in UNIT_CATALOGUE:
                return _refusal(
                    "unit_not_in_catalogue",
                    f"{field}.unit {unit!r} is not a catalogue unit code.",
                    f"{field}.unit",
                )
            if name in seen_names:
                return _refusal(
                    "invalid_declared_metric",
                    f"{field}.name {name!r} is declared more than once in this configuration.",
                    f"{field}.name",
                )
            seen_names.append(name)
            parsed_metrics.append(DeclaredMetric(name=name, unit=unit))

        if terminal_status not in RUN_TERMINAL_STATUSES:
            return _refusal(
                "invalid_terminal_status",
                f"terminal_status must be one of {sorted(RUN_TERMINAL_STATUSES)}, got {terminal_status!r}.",
                "terminal_status",
            )

        requires_exit = terminal_status in ("succeeded", "failed")
        requires_log = terminal_status in ("succeeded", "failed", "cancelled")
        requires_window = terminal_status in ("succeeded", "failed", "cancelled")
        if requires_exit and not _is_int(exit_code):
            return _refusal(
                "incomplete_terminal_status",
                f"terminal_status {terminal_status} requires an integer exit_code.",
                "exit_code",
            )
        if requires_log and not _present(log_reference):
            return _refusal(
                "incomplete_terminal_status",
                f"terminal_status {terminal_status} requires a log_reference.",
                "log_reference",
            )
        if requires_window and not (_present(started_at) and _present(ended_at)):
            return _refusal(
                "incomplete_terminal_status",
                f"terminal_status {terminal_status} requires both started_at and ended_at.",
                "ended_at",
            )
        if terminal_status == "running" and not _present(started_at):
            return _refusal(
                "incomplete_terminal_status",
                "terminal_status running requires started_at.",
                "started_at",
            )

        parsed_start = _parse_instant(started_at) if _present(started_at) else None
        parsed_end = _parse_instant(ended_at) if _present(ended_at) else None
        now = _parse_instant(self.config.current_time)
        if _present(started_at) and parsed_start is None:
            return _refusal(
                "invalid_instant",
                "started_at must be an ISO-8601 UTC instant such as 2026-07-20T14:05:00Z.",
                "started_at",
            )
        if _present(ended_at) and parsed_end is None:
            return _refusal(
                "invalid_instant",
                "ended_at must be an ISO-8601 UTC instant such as 2026-07-20T15:40:00Z.",
                "ended_at",
            )
        if parsed_start is not None and parsed_end is not None and parsed_end < parsed_start:
            return _refusal(
                "invalid_instant",
                "ended_at must not be earlier than started_at.",
                "ended_at",
            )
        if parsed_end is not None and now is not None and parsed_end > now:
            return _refusal(
                "invalid_instant",
                f"ended_at {ended_at} is later than the desk's current time {self.config.current_time}.",
                "ended_at",
            )

        candidate = RunHandoff(
            run_request_reference=run_request_reference,
            configuration_hash=configuration_hash,
            config_hash_algorithm=config_hash_algorithm,
            dataset_revision_reference=dataset_revision_reference,
            dataset_checksum=dataset_checksum,
            model_revision_reference=model_revision_reference,
            campaign=campaign,
            declared_metrics=parsed_metrics,
            terminal_status=terminal_status,
            exit_code=exit_code if _is_int(exit_code) else None,
            log_reference=log_reference if _present(log_reference) else None,
            started_at=started_at if _present(started_at) else None,
            ended_at=ended_at if _present(ended_at) else None,
            observed_at=self.config.current_time,
        )

        existing = self.config.run_handoffs.get(run_request_reference)
        changed_fields: List[str] = []
        if existing is not None:
            for field in _FROZEN_HANDOFF_FIELDS:
                if getattr(existing, field) != getattr(candidate, field):
                    return _refusal(
                        "configuration_conflict",
                        f"Frozen configuration for run_request_reference {run_request_reference} already holds "
                        f"{field} {getattr(existing, field)!r}; a changed configuration is a distinct run record.",
                        field,
                    )
            if existing.declared_metrics != candidate.declared_metrics:
                return _refusal(
                    "configuration_conflict",
                    f"Frozen configuration for run_request_reference {run_request_reference} already holds "
                    f"declared_metrics {[m.name for m in existing.declared_metrics]}; a changed configuration "
                    f"is a distinct run record.",
                    "declared_metrics",
                )
            if terminal_status in ("failed", "cancelled"):
                live = [s for s in self._run_series(run_request_reference) if s.series_state == "live"]
                if live:
                    return _refusal(
                        "series_exists_for_failed_run",
                        f"Run {run_request_reference} still has live series "
                        f"{', '.join(sorted(s.series_reference for s in live))}; void them before mirroring a "
                        f"{terminal_status} status.",
                        "terminal_status",
                    )
            if parsed_start is not None or parsed_end is not None:
                for series in self._run_series(run_request_reference):
                    if series.series_state != "live":
                        continue
                    for point in series.points:
                        moment = _parse_instant(point.instant)
                        if moment is None:
                            continue
                        if (parsed_start is not None and moment < parsed_start) or (
                            parsed_end is not None and moment > parsed_end
                        ):
                            return _refusal(
                                "window_excludes_stored_points",
                                f"The new job window [{started_at}, {ended_at}] excludes stored point instant "
                                f"{point.instant} of series {series.series_reference}.",
                                "ended_at",
                            )
            for field in (
                "terminal_status",
                "exit_code",
                "log_reference",
                "started_at",
                "ended_at",
            ):
                if getattr(existing, field) != getattr(candidate, field):
                    changed_fields.append(field)
            changed_fields.append("observed_at")
        else:
            changed_fields = []

        self.config.run_handoffs[run_request_reference] = candidate
        if dataset_revision_reference not in self.config.dataset_revision_bindings:
            self.config.dataset_revision_bindings[dataset_revision_reference] = DatasetRevisionBinding(
                dataset_revision_reference=dataset_revision_reference,
                checksum_algorithm="sha256",
                checksum_value=dataset_checksum,
                revision_state="current",
                superseded_by_revision_reference=None,
                observed_at=self.config.current_time,
            )
        self._emit(
            "run_handoff_recorded",
            run_request_reference=run_request_reference,
            dataset_revision_reference=dataset_revision_reference,
            changed_fields=changed_fields,
        )
        return self._handoff_view(candidate)

    @tool
    def list_run_handoffs(
        self,
        status: Optional[Literal["queued", "running", "succeeded", "failed", "cancelled"]] = None,
        campaign: Optional[str] = None,
        dataset_revision_reference: Optional[str] = None,
        has_series: Optional[bool] = None,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> dict:
        """Lists mirrored runs: the analyst's work queue.

        Filters combine with AND; an unmatched filter value simply returns an empty page.

        Args:
            status: Filter on mirrored terminal_status.
            campaign: Filter on campaign label.
            dataset_revision_reference: Filter on the cited dataset revision.
            has_series: true keeps runs with at least one live series, false those with none.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1 to 200, default 50.

        Returns:
            `items` of run summaries ordered by `observed_at` descending, each with status,
            campaign, dataset revision and checksum, declared metrics and live_series_count,
            plus `page`, `page_size` and `total`.
        """
        page, page_size, error = self._page_params(page, page_size)
        if error is not None:
            return error
        rows = list(self.config.run_handoffs.values())
        if status is not None:
            if status not in RUN_TERMINAL_STATUSES:
                return _refusal(
                    "invalid_terminal_status",
                    f"status must be one of {sorted(RUN_TERMINAL_STATUSES)}, got {status!r}.",
                    "status",
                )
            rows = [row for row in rows if row.terminal_status == status]
        if campaign is not None:
            rows = [row for row in rows if row.campaign == campaign]
        if dataset_revision_reference is not None:
            rows = [row for row in rows if row.dataset_revision_reference == dataset_revision_reference]
        if has_series is not None:
            if not isinstance(has_series, bool):
                return _refusal("invalid_step", "has_series must be a boolean.", "has_series")
            rows = [
                row
                for row in rows
                if (any(s.series_state == "live" for s in self._run_series(row.run_request_reference)))
                == has_series
            ]
        rows.sort(key=lambda row: (_instant_key(row.observed_at), row.run_request_reference), reverse=True)
        items = []
        for row in rows:
            view = self._handoff_view(row)
            items.append(
                {
                    "run_request_reference": view["run_request_reference"],
                    "terminal_status": view["terminal_status"],
                    "campaign": view["campaign"],
                    "dataset_revision_reference": view["dataset_revision_reference"],
                    "dataset_checksum": view["dataset_checksum"],
                    "model_revision_reference": view["model_revision_reference"],
                    "configuration_hash": view["configuration_hash"],
                    "declared_metrics": view["declared_metrics"],
                    "live_series_count": view["live_series_count"],
                    "observed_at": view["observed_at"],
                }
            )
        return self._paginate(items, page, page_size)

    @tool
    def get_run_handoff(self, run_request_reference: str) -> dict:
        """Reads one mirrored run with its frozen configuration and JobFloor status.

        Args:
            run_request_reference: Run reference to read back, from list_run_handoffs or the
                researcher's submission.

        Returns:
            The full run handoff, plus `live_series` entries `{series_reference, metric_name,
            unit, series_state}` covering every series on the run including voided ones.
        """
        if not _present(run_request_reference) or not isinstance(run_request_reference, str):
            return _refusal("run_not_known", "run_request_reference must be a non-blank string.", "run_request_reference")
        handoff = self.config.run_handoffs.get(run_request_reference)
        if handoff is None:
            return _refusal(
                "run_not_known",
                f"Run {run_request_reference} is not mirrored here; record it from RunDesk and JobFloor first.",
                "run_request_reference",
            )
        view = self._handoff_view(handoff)
        series = sorted(
            self._run_series(run_request_reference), key=lambda s: (s.metric_name, s.series_reference)
        )
        view["live_series"] = [
            {
                "series_reference": s.series_reference,
                "metric_name": s.metric_name,
                "unit": s.unit,
                "series_state": s.series_state,
            }
            for s in series
        ]
        return view

    # ------------------------------------------------------- dataset revision state

    @tool
    def record_dataset_revision_state(
        self,
        dataset_revision_reference: str,
        checksum_value: str,
        revision_state: Literal["current", "superseded"],
        superseded_by_revision_reference: Optional[str] = None,
    ) -> dict:
        """Receives the DataVault supersession fact for one dataset revision.

        Marking a revision `superseded` derives `not_comparable` for every series bound to
        that revision and checksum and refuses new comparisons citing them; stored series,
        points and comparisons stay readable. Restoring `current` clears the derived mark.
        The checksum is immutable once the binding exists.

        Args:
            dataset_revision_reference: DataVault revision reference, one binding per revision.
            checksum_value: SHA-256 hex checksum of that revision, immutable once recorded.
            revision_state: `current` or `superseded`.
            superseded_by_revision_reference: Replacement revision reference; required when
                `superseded`, cleared when `current`.

        Returns:
            The binding with its state and superseding reference, plus
            `affected_live_series_count` and `affected_comparison_count` for this revision.
        """
        if not _present(dataset_revision_reference) or not isinstance(dataset_revision_reference, str):
            return _refusal(
                "invalid_revision_state",
                "dataset_revision_reference must be a non-blank string.",
                "dataset_revision_reference",
            )
        if not isinstance(checksum_value, str) or not _HEX64_RE.match(checksum_value):
            return _refusal(
                "invalid_checksum",
                "checksum_value must be 64 lowercase hexadecimal characters.",
                "checksum_value",
            )
        if revision_state not in ("current", "superseded"):
            return _refusal(
                "invalid_revision_state",
                f"revision_state must be `current` or `superseded`, got {revision_state!r}.",
                "revision_state",
            )
        successor: Optional[str] = None
        if revision_state == "superseded":
            if not _present(superseded_by_revision_reference) or not isinstance(
                superseded_by_revision_reference, str
            ):
                return _refusal(
                    "superseded_revision_not_named",
                    "revision_state superseded requires superseded_by_revision_reference naming the replacement.",
                    "superseded_by_revision_reference",
                )
            if superseded_by_revision_reference == dataset_revision_reference:
                return _refusal(
                    "superseded_revision_not_named",
                    "superseded_by_revision_reference must differ from the superseded revision itself.",
                    "superseded_by_revision_reference",
                )
            successor = superseded_by_revision_reference

        existing = self.config.dataset_revision_bindings.get(dataset_revision_reference)
        if existing is not None and existing.checksum_value != checksum_value:
            return _refusal(
                "checksum_conflict",
                f"Dataset revision {dataset_revision_reference} is bound to checksum "
                f"{existing.checksum_value}; the checksum is immutable, so {checksum_value} cannot replace it.",
                "checksum_value",
            )

        candidate = DatasetRevisionBinding(
            dataset_revision_reference=dataset_revision_reference,
            checksum_algorithm="sha256",
            checksum_value=checksum_value,
            revision_state=revision_state,
            superseded_by_revision_reference=successor,
            observed_at=self.config.current_time,
        )

        affected_live = 0
        for series in self.config.metric_series.values():
            if (
                series.series_state == "live"
                and series.dataset_revision_reference == dataset_revision_reference
                and series.dataset_checksum == checksum_value
            ):
                affected_live += 1
        affected_comparisons = 0
        for comparison in self.config.comparisons.values():
            if (
                comparison.dataset_revision_reference == dataset_revision_reference
                and comparison.dataset_checksum == checksum_value
                and comparison.state == "recorded"
            ):
                affected_comparisons += 1

        changed_fields: List[str] = []
        if existing is None:
            changed_fields = []
        else:
            for field in ("revision_state", "superseded_by_revision_reference", "observed_at"):
                if getattr(existing, field) != getattr(candidate, field):
                    changed_fields.append(field)
            if not changed_fields:
                changed_fields = ["observed_at"]

        self.config.dataset_revision_bindings[dataset_revision_reference] = candidate
        self._emit(
            "dataset_revision_state_recorded",
            dataset_revision_reference=dataset_revision_reference,
            changed_fields=changed_fields,
        )
        view = self._binding_view(candidate)
        view["affected_live_series_count"] = affected_live
        view["affected_comparison_count"] = affected_comparisons
        return view

    @tool
    def list_dataset_revision_bindings(
        self,
        revision_state: Optional[Literal["current", "superseded"]] = None,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> dict:
        """Lists the dataset revisions this desk holds with their current or superseded state.

        Args:
            revision_state: Filter on `current` or `superseded`.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1 to 200, default 50.

        Returns:
            `items` of bindings ordered by dataset revision reference ascending, each with its
            checksum, state, superseding reference and `bound_live_series_count`, plus `page`,
            `page_size` and `total`.
        """
        page, page_size, error = self._page_params(page, page_size)
        if error is not None:
            return error
        if revision_state is not None and revision_state not in ("current", "superseded"):
            return _refusal(
                "invalid_revision_state",
                f"revision_state must be `current` or `superseded`, got {revision_state!r}.",
                "revision_state",
            )
        rows = sorted(
            self.config.dataset_revision_bindings.values(), key=lambda row: row.dataset_revision_reference
        )
        if revision_state is not None:
            rows = [row for row in rows if row.revision_state == revision_state]
        return self._paginate([self._binding_view(row) for row in rows], page, page_size)

    # ------------------------------------------------------------ series lifecycle

    @tool
    def record_metric_series(
        self,
        run_request_reference: str,
        metric_name: str,
        unit: str,
        points: List[Dict[str, Union[str, int, float]]],
    ) -> dict:
        """Records the metric series a succeeded run produced, one series per declared metric.

        Dataset provenance, unit and campaign are copied from the mirrored run configuration,
        never from a caller assertion. Only a `succeeded` run admits a series, and one live
        series exists per run and metric name.

        Args:
            run_request_reference: Succeeded run the series belongs to, from list_run_handoffs.
            metric_name: One of the run's declared metric names, e.g. `eval/accuracy`.
            unit: Catalogue unit code equal to the unit declared for that name, e.g. `ratio`.
            points: Non-empty array of objects with `step` (integer 0..10000000), `value`
                (finite number) and `instant` (UTC instant inside the job window, not after the
                desk clock); steps must be unique within the request.

        Returns:
            The full recorded series with `series_reference`, unit, dataset revision and
            checksum, derived `comparability_state`, point counts and every point marked
            effective or demoted.
        """
        if not isinstance(run_request_reference, str) or not _present(run_request_reference):
            return _refusal("run_not_known", "run_request_reference must be a non-blank string.", "run_request_reference")
        handoff = self.config.run_handoffs.get(run_request_reference)
        if handoff is None:
            return _refusal(
                "run_not_known",
                f"Run {run_request_reference} is not mirrored here; record its handoff before recording a series.",
                "run_request_reference",
            )
        if handoff.terminal_status != "succeeded":
            return _refusal(
                "run_not_succeeded",
                f"Run {run_request_reference} has terminal status {handoff.terminal_status}; only a succeeded run "
                f"admits a metric series. Submit a new run configuration instead.",
                "run_request_reference",
            )
        if not isinstance(metric_name, str) or not _METRIC_NAME_RE.match(metric_name):
            return _refusal(
                "invalid_metric_name",
                f"metric_name must match {METRIC_NAME_PATTERN}, got {metric_name!r}.",
                "metric_name",
            )
        declared = {metric.name: metric.unit for metric in handoff.declared_metrics}
        if metric_name not in declared:
            return _refusal(
                "metric_not_declared",
                f"metric_name {metric_name!r} is not declared for run {run_request_reference}; declared names are "
                f"{sorted(declared)}.",
                "metric_name",
            )
        if unit not in UNIT_CATALOGUE:
            return _refusal(
                "unit_not_in_catalogue",
                f"unit {unit!r} is not a catalogue unit code; accepted codes are {sorted(UNIT_CATALOGUE)}.",
                "unit",
            )
        if unit != declared[metric_name]:
            return _refusal(
                "unit_mismatch",
                f"Run {run_request_reference} declares unit {declared[metric_name]!r} for metric {metric_name!r}; "
                f"{unit!r} is refused rather than coerced.",
                "unit",
            )
        for series in self._run_series(run_request_reference):
            if series.metric_name == metric_name and series.series_state == "live":
                return _refusal(
                    "series_already_recorded",
                    f"Run {run_request_reference} already has live series {series.series_reference} for metric "
                    f"{metric_name!r}; append points to it, or void it before recording a replacement.",
                    "metric_name",
                )
        parsed_points, error = self._check_points(points, handoff)
        if error is not None:
            return error

        reference = self._alloc_series_reference()
        now = self.config.current_time
        if handoff.dataset_revision_reference not in self.config.dataset_revision_bindings:
            self.config.dataset_revision_bindings[handoff.dataset_revision_reference] = DatasetRevisionBinding(
                dataset_revision_reference=handoff.dataset_revision_reference,
                checksum_algorithm="sha256",
                checksum_value=handoff.dataset_checksum,
                revision_state="current",
                superseded_by_revision_reference=None,
                observed_at=now,
            )
        stored: List[MetricPoint] = []
        for index, (step, value, instant) in enumerate(parsed_points):
            stored.append(
                MetricPoint(
                    sequence=index + 1,
                    step=step,
                    value=value,
                    instant=instant,
                    recorded_at=now,
                    effective=True,
                )
            )
        series = MetricSeries(
            series_reference=reference,
            run_request_reference=handoff.run_request_reference,
            metric_name=metric_name,
            unit=declared[metric_name],
            dataset_revision_reference=handoff.dataset_revision_reference,
            dataset_checksum=handoff.dataset_checksum,
            model_revision_reference=handoff.model_revision_reference,
            campaign=handoff.campaign,
            series_state="live",
            points=stored,
            point_count=len(stored),
            first_step=min(point.step for point in stored),
            last_step=max(point.step for point in stored),
            correction_count=0,
            recorded_at=now,
            void=None,
        )
        self.config.metric_series[reference] = series
        self._emit(
            "metric_series_recorded",
            run_request_reference=series.run_request_reference,
            series_reference=reference,
            dataset_revision_reference=series.dataset_revision_reference,
        )
        return self._series_view(series)

    @tool
    def append_metric_points(
        self, series_reference: str, points: List[Dict[str, Union[str, int, float]]]
    ) -> dict:
        """Appends observations to a live series, including a corrected value for a stored step.

        A re-logged step appends a new effective entry and demotes the earlier one; no stored
        point is rewritten or deleted, and `correction_count` increases per re-logged step.

        Args:
            series_reference: Live series to extend, e.g. `ser_000001`.
            points: Non-empty array of objects with `step`, `value` and `instant`, validated
                exactly as in record_metric_series against the run's job window and desk clock.

        Returns:
            The full updated series with recomputed point counts, first and last step,
            correction_count, derived comparability and every point's effective mark.
        """
        if not isinstance(series_reference, str) or not _present(series_reference):
            return _refusal("series_not_known", "series_reference must be a non-blank string.", "series_reference")
        series = self.config.metric_series.get(series_reference)
        if series is None:
            return _refusal(
                "series_not_known",
                f"Series {series_reference} is not known; find it with list_metric_series.",
                "series_reference",
            )
        if series.series_state == "voided":
            return _refusal(
                "series_voided",
                f"Series {series_reference} is voided; record a replacement series for the same run and metric name.",
                "series_reference",
            )
        handoff = self.config.run_handoffs.get(series.run_request_reference)
        if handoff is None:
            return _refusal(
                "run_not_known",
                f"Run {series.run_request_reference} is not mirrored here.",
                "run_request_reference",
            )
        if handoff.terminal_status != "succeeded":
            return _refusal(
                "run_not_succeeded",
                f"Run {handoff.run_request_reference} has terminal status {handoff.terminal_status}; its series "
                f"cannot be extended.",
                "run_request_reference",
            )
        parsed_points, error = self._check_points(points, handoff)
        if error is not None:
            return error

        now = self.config.current_time
        existing_steps = [point.step for point in series.points]
        new_points: List[MetricPoint] = []
        corrections = 0
        next_sequence = max((point.sequence for point in series.points), default=0)
        for step, value, instant in parsed_points:
            next_sequence += 1
            if step in existing_steps:
                corrections += 1
                for stored in series.points:
                    if stored.step == step and stored.effective:
                        stored.effective = False
            new_points.append(
                MetricPoint(
                    sequence=next_sequence,
                    step=step,
                    value=value,
                    instant=instant,
                    recorded_at=now,
                    effective=True,
                )
            )
        series.points.extend(new_points)
        series.point_count = len(series.points)
        series.first_step = min(point.step for point in series.points)
        series.last_step = max(point.step for point in series.points)
        series.correction_count += corrections
        self._emit(
            "metric_points_appended",
            run_request_reference=series.run_request_reference,
            series_reference=series.series_reference,
            dataset_revision_reference=series.dataset_revision_reference,
            changed_fields=["points", "point_count", "correction_count", "first_step", "last_step"],
        )
        return self._series_view(series)

    @tool
    def void_metric_series(
        self,
        series_reference: str,
        reason_code: Literal[
            "wrong_run_reference", "wrong_unit", "bad_points", "non_succeeded_run", "duplicate_series"
        ],
        note: Optional[str] = None,
    ) -> dict:
        """Retires a series while keeping it and every point readable.

        A voided series leaves live discovery and every comparison but keeps its run, metric,
        unit, points and dataset binding, and no longer blocks a replacement series for the
        same run and metric name.

        Args:
            series_reference: Live series to retire, e.g. `ser_000001`.
            reason_code: `wrong_run_reference`, `wrong_unit`, `bad_points`, `non_succeeded_run`
                or `duplicate_series`.
            note: Short explanation stored in the void record and the event trail.

        Returns:
            The voided series with `series_state` voided, its derived `comparability_state`,
            the `void` record and every retained point.
        """
        if not isinstance(series_reference, str) or not _present(series_reference):
            return _refusal("series_not_known", "series_reference must be a non-blank string.", "series_reference")
        series = self.config.metric_series.get(series_reference)
        if series is None:
            return _refusal(
                "series_not_known",
                f"Series {series_reference} is not known; find it with list_metric_series.",
                "series_reference",
            )
        if reason_code not in SERIES_VOID_REASONS:
            return _refusal(
                "invalid_void_reason",
                f"reason_code must be one of {SERIES_VOID_REASONS}, got {reason_code!r}.",
                "reason_code",
            )
        if series.series_state == "voided":
            return _refusal(
                "series_already_voided",
                f"Series {series_reference} is already voided with reason "
                f"{series.void.reason_code if series.void else None}.",
                "series_reference",
            )
        if note is not None and not isinstance(note, str):
            return _refusal("invalid_void_reason", "note must be a string when supplied.", "note")
        series.series_state = "voided"
        series.void = SeriesVoid(reason_code=reason_code, note=note, at=self.config.current_time)
        self._emit(
            "metric_series_voided",
            run_request_reference=series.run_request_reference,
            series_reference=series.series_reference,
            dataset_revision_reference=series.dataset_revision_reference,
            reason_code=reason_code,
            note=note,
            changed_fields=["series_state", "void"],
        )
        return self._series_view(series)

    # ------------------------------------------------------------------- reads

    @tool
    def get_metric_series(
        self,
        series_reference: Optional[str] = None,
        run_request_reference: Optional[str] = None,
        metric_name: Optional[str] = None,
    ) -> dict:
        """Reads one metric series with its provenance, comparability and full point history.

        Identify the series by `series_reference`, or by `run_request_reference` plus
        `metric_name` (which prefers the live series and falls back to the most recently
        recorded voided one).

        Args:
            series_reference: Series identifier, e.g. `ser_000001`.
            run_request_reference: Run reference, used with metric_name when no series
                reference is supplied.
            metric_name: Metric name, used with run_request_reference.

        Returns:
            The series header with unit, dataset revision and checksum, model revision,
            derived `comparability_state` with its reason and superseding revision, all points
            in step order with effective marks, and `step_history` per step.
        """
        series: Optional[MetricSeries] = None
        if isinstance(series_reference, str) and _present(series_reference):
            series = self.config.metric_series.get(series_reference)
            if series is None:
                return _refusal(
                    "series_not_known",
                    f"Series {series_reference} is not known; find it with list_metric_series.",
                    "series_reference",
                )
        elif (
            isinstance(run_request_reference, str)
            and _present(run_request_reference)
            and isinstance(metric_name, str)
            and _present(metric_name)
        ):
            matches = [
                candidate
                for candidate in self._run_series(run_request_reference)
                if candidate.metric_name == metric_name
            ]
            live = [candidate for candidate in matches if candidate.series_state == "live"]
            if live:
                series = sorted(live, key=lambda candidate: candidate.series_reference)[0]
            elif matches:
                series = sorted(
                    matches,
                    key=lambda candidate: (_instant_key(candidate.recorded_at), candidate.series_reference),
                )[-1]
            else:
                return _refusal(
                    "series_not_known",
                    f"Run {run_request_reference} has no series for metric {metric_name!r}.",
                    "metric_name",
                )
        else:
            return _refusal(
                "series_not_known",
                "Supply series_reference, or run_request_reference together with metric_name.",
                "series_reference",
            )
        return self._series_view(series)

    @tool
    def list_metric_series(
        self,
        run_request_reference: Optional[str] = None,
        campaign: Optional[str] = None,
        metric_name: Optional[str] = None,
        series_state: Optional[Literal["live", "voided"]] = None,
        dataset_revision_reference: Optional[str] = None,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> dict:
        """Lists recorded series, including voided ones, so a comparison can be requested.

        Filters combine with AND; an unmatched filter value returns an empty page.

        Args:
            run_request_reference: Filter on the run the series belongs to.
            campaign: Filter on campaign label.
            metric_name: Filter on metric name.
            series_state: Filter on `live` or `voided`.
            dataset_revision_reference: Filter on the cited dataset revision reference.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1 to 200, default 50.

        Returns:
            `items` of series summaries ordered by `recorded_at` descending, each with its
            unit, campaign, dataset revision, state, derived `comparability_state`,
            `point_count` and `last_step`, plus `page`, `page_size` and `total`.
        """
        page, page_size, error = self._page_params(page, page_size)
        if error is not None:
            return error
        if series_state is not None and series_state not in ("live", "voided"):
            return _refusal(
                "series_not_known",
                f"series_state must be `live` or `voided`, got {series_state!r}.",
                "series_state",
            )
        rows = list(self.config.metric_series.values())
        if run_request_reference is not None:
            rows = [row for row in rows if row.run_request_reference == run_request_reference]
        if campaign is not None:
            rows = [row for row in rows if row.campaign == campaign]
        if metric_name is not None:
            rows = [row for row in rows if row.metric_name == metric_name]
        if series_state is not None:
            rows = [row for row in rows if row.series_state == series_state]
        if dataset_revision_reference is not None:
            rows = [row for row in rows if row.dataset_revision_reference == dataset_revision_reference]
        rows.sort(key=lambda row: (_instant_key(row.recorded_at), row.series_reference), reverse=True)
        return self._paginate([self._series_summary(row) for row in rows], page, page_size)

    # -------------------------------------------------------------- comparisons

    def _live_series_for(self, run_request_reference: str, metric_name: str):
        """Return (live_series, has_any_series) for one run and metric name."""
        matches = [
            candidate
            for candidate in self._run_series(run_request_reference)
            if candidate.metric_name == metric_name
        ]
        live = [candidate for candidate in matches if candidate.series_state == "live"]
        if live:
            return sorted(live, key=lambda candidate: candidate.series_reference)[0], True
        return None, bool(matches)

    @tool
    def compare_runs(
        self,
        base_run_request_reference: str,
        compare_run_request_reference: str,
        metric_name: str,
    ) -> dict:
        """Aligns two succeeded runs' series on one metric and step and records the comparison.

        Both runs must be mirrored and succeeded, both must have live series for the metric
        with the same unit, and both must cite the same dataset revision and checksum whose
        binding is `current`; no caller value can supply or override a checksum. A refusal
        records nothing.

        Args:
            base_run_request_reference: Run supplying base_value in every aligned point.
            compare_run_request_reference: Run supplying compare_value; must differ from base.
            metric_name: Metric compared, e.g. `eval/accuracy`; a live series must exist on both.

        Returns:
            The immutable comparison record with `comparison_reference`, both run references,
            the shared dataset revision and checksum, aligned step values with deltas, common
            and one-sided step lists and the derived comparability state.
        """
        for value, field in (
            (base_run_request_reference, "base_run_request_reference"),
            (compare_run_request_reference, "compare_run_request_reference"),
        ):
            if not isinstance(value, str) or not _present(value):
                return _refusal("run_not_known", f"{field} must be a non-blank run reference.", field)
        if not isinstance(metric_name, str) or not _present(metric_name):
            return _refusal("no_metric_series", "metric_name must be a non-blank metric name.", "metric_name")
        if base_run_request_reference == compare_run_request_reference:
            return _refusal(
                "same_run",
                "base_run_request_reference and compare_run_request_reference must be two distinct runs.",
                "compare_run_request_reference",
            )
        base_handoff = self.config.run_handoffs.get(base_run_request_reference)
        if base_handoff is None:
            return _refusal(
                "run_not_known",
                f"Base run {base_run_request_reference} is not mirrored here.",
                "base_run_request_reference",
            )
        compare_handoff = self.config.run_handoffs.get(compare_run_request_reference)
        if compare_handoff is None:
            return _refusal(
                "run_not_known",
                f"Compare run {compare_run_request_reference} is not mirrored here.",
                "compare_run_request_reference",
            )
        if base_handoff.terminal_status != "succeeded":
            return _refusal(
                "run_not_succeeded",
                f"Run {base_handoff.run_request_reference} has terminal status "
                f"{base_handoff.terminal_status}; only succeeded runs can be compared.",
                "base_run_request_reference",
            )
        if compare_handoff.terminal_status != "succeeded":
            return _refusal(
                "run_not_succeeded",
                f"Run {compare_handoff.run_request_reference} has terminal status "
                f"{compare_handoff.terminal_status}; only succeeded runs can be compared.",
                "compare_run_request_reference",
            )

        base_series, base_has_any = self._live_series_for(base_handoff.run_request_reference, metric_name)
        if base_series is None:
            if base_has_any:
                return _refusal(
                    "series_voided",
                    f"Base run {base_handoff.run_request_reference} has only voided series for metric "
                    f"{metric_name!r}; record a replacement series first.",
                    "base_run_request_reference",
                )
            return _refusal(
                "no_metric_series",
                f"Base run {base_handoff.run_request_reference} has no series for metric {metric_name!r}; "
                f"record one with record_metric_series first.",
                "base_run_request_reference",
            )
        compare_series, compare_has_any = self._live_series_for(
            compare_handoff.run_request_reference, metric_name
        )
        if compare_series is None:
            if compare_has_any:
                return _refusal(
                    "series_voided",
                    f"Compare run {compare_handoff.run_request_reference} has only voided series for metric "
                    f"{metric_name!r}; record a replacement series first.",
                    "compare_run_request_reference",
                )
            return _refusal(
                "no_metric_series",
                f"Compare run {compare_handoff.run_request_reference} has no series for metric "
                f"{metric_name!r}; record one with record_metric_series first.",
                "compare_run_request_reference",
            )
        if base_series.unit != compare_series.unit:
            return _refusal(
                "unit_mismatch",
                f"Series {base_series.series_reference} records unit {base_series.unit!r} while series "
                f"{compare_series.series_reference} records unit {compare_series.unit!r}; units are never "
                f"coerced.",
                "metric_name",
            )
        if base_series.dataset_revision_reference != compare_series.dataset_revision_reference:
            return _refusal(
                "dataset_checksum_mismatch",
                f"Base run {base_handoff.run_request_reference} cites dataset revision "
                f"{base_series.dataset_revision_reference} and compare run "
                f"{compare_handoff.run_request_reference} cites "
                f"{compare_series.dataset_revision_reference}; runs on different dataset snapshots "
                f"cannot be compared.",
                "compare_run_request_reference",
            )
        if base_series.dataset_checksum != compare_series.dataset_checksum:
            return _refusal(
                "dataset_checksum_mismatch",
                f"Base run {base_handoff.run_request_reference} cites checksum "
                f"{base_series.dataset_checksum} and compare run "
                f"{compare_handoff.run_request_reference} cites {compare_series.dataset_checksum}; "
                f"runs on different dataset snapshots cannot be compared.",
                "compare_run_request_reference",
            )
        binding = self.config.dataset_revision_bindings.get(base_series.dataset_revision_reference)
        if binding is not None and binding.revision_state == "superseded":
            return _refusal(
                "dataset_revision_superseded",
                f"Dataset revision {binding.dataset_revision_reference} was superseded by "
                f"{binding.superseded_by_revision_reference}; submit a new run on the replacement "
                f"revision before comparing.",
                "base_run_request_reference",
            )
        if binding is None or binding.checksum_value != base_series.dataset_checksum:
            return _refusal(
                "dataset_checksum_mismatch",
                f"This desk holds no current binding for dataset revision "
                f"{base_series.dataset_revision_reference} with checksum {base_series.dataset_checksum}.",
                "base_run_request_reference",
            )

        base_values: Dict[int, float] = {}
        for point in sorted(base_series.points, key=lambda p: (p.step, p.sequence)):
            if point.effective:
                base_values[point.step] = point.value
        compare_values: Dict[int, float] = {}
        for point in sorted(compare_series.points, key=lambda p: (p.step, p.sequence)):
            if point.effective:
                compare_values[point.step] = point.value
        common = sorted(step for step in base_values if step in compare_values)
        base_only = sorted(step for step in base_values if step not in compare_values)
        compare_only = sorted(step for step in compare_values if step not in base_values)
        aligned = [
            AlignedPoint(
                step=step,
                base_value=base_values[step],
                compare_value=compare_values[step],
                delta=compare_values[step] - base_values[step],
            )
            for step in common
        ]

        reference = self._alloc_comparison_reference()
        comparison = ComparisonRecord(
            comparison_reference=reference,
            base_run_request_reference=base_handoff.run_request_reference,
            compare_run_request_reference=compare_handoff.run_request_reference,
            metric_name=metric_name,
            unit=base_series.unit,
            dataset_revision_reference=base_series.dataset_revision_reference,
            dataset_checksum=base_series.dataset_checksum,
            base_series_reference=base_series.series_reference,
            compare_series_reference=compare_series.series_reference,
            aligned_points=aligned,
            common_step_count=len(aligned),
            base_only_steps=base_only,
            compare_only_steps=compare_only,
            state="recorded",
            recorded_at=self.config.current_time,
            void=None,
        )
        self.config.comparisons[reference] = comparison
        self._emit(
            "comparison_recorded",
            run_request_reference=base_handoff.run_request_reference,
            series_reference=base_series.series_reference,
            comparison_reference=reference,
            dataset_revision_reference=comparison.dataset_revision_reference,
        )
        return self._comparison_view(comparison)

    @tool
    def void_comparison(
        self,
        comparison_reference: str,
        reason_code: Literal["wrong_run_pair", "wrong_metric", "series_voided", "superseded_comparison"],
        note: Optional[str] = None,
    ) -> dict:
        """Retires a comparison while keeping its values, citations and checksum readable.

        Args:
            comparison_reference: Comparison to retire, e.g. `cmp_000001`.
            reason_code: `wrong_run_pair`, `wrong_metric`, `series_voided` or
                `superseded_comparison`.
            note: Short explanation stored in the void record and the event trail.

        Returns:
            The voided comparison with its unchanged aligned points and checksum, its derived
            `comparability_state` and reason, and the `void` record.
        """
        if not isinstance(comparison_reference, str) or not _present(comparison_reference):
            return _refusal(
                "comparison_not_known",
                "comparison_reference must be a non-blank string.",
                "comparison_reference",
            )
        comparison = self.config.comparisons.get(comparison_reference)
        if comparison is None:
            return _refusal(
                "comparison_not_known",
                f"Comparison {comparison_reference} is not known; find it with list_comparisons.",
                "comparison_reference",
            )
        if reason_code not in COMPARISON_VOID_REASONS:
            return _refusal(
                "invalid_void_reason",
                f"reason_code must be one of {COMPARISON_VOID_REASONS}, got {reason_code!r}.",
                "reason_code",
            )
        if comparison.state == "voided":
            return _refusal(
                "comparison_already_voided",
                f"Comparison {comparison_reference} is already voided.",
                "comparison_reference",
            )
        if note is not None and not isinstance(note, str):
            return _refusal("invalid_void_reason", "note must be a string when supplied.", "note")
        comparison.state = "voided"
        comparison.void = ComparisonVoid(reason_code=reason_code, note=note, at=self.config.current_time)
        self._emit(
            "comparison_voided",
            run_request_reference=comparison.base_run_request_reference,
            series_reference=comparison.base_series_reference,
            comparison_reference=comparison.comparison_reference,
            dataset_revision_reference=comparison.dataset_revision_reference,
            reason_code=reason_code,
            note=note,
            changed_fields=["state", "void"],
        )
        return self._comparison_view(comparison)

    @tool
    def get_comparison(self, comparison_reference: str) -> dict:
        """Reads one comparison with its citations, aligned values and current standing.

        Args:
            comparison_reference: Comparison to read, e.g. `cmp_000001`.

        Returns:
            The stored comparison unchanged plus a derived `comparability_state` and
            `comparability_reason` (`series_voided`, `dataset_revision_superseded`,
            `dataset_checksum_mismatch` or null) with `superseding_revision_reference`.
        """
        if not isinstance(comparison_reference, str) or not _present(comparison_reference):
            return _refusal(
                "comparison_not_known",
                "comparison_reference must be a non-blank string.",
                "comparison_reference",
            )
        comparison = self.config.comparisons.get(comparison_reference)
        if comparison is None:
            return _refusal(
                "comparison_not_known",
                f"Comparison {comparison_reference} is not known; find it with list_comparisons.",
                "comparison_reference",
            )
        return self._comparison_view(comparison)

    @tool
    def list_comparisons(
        self,
        campaign: Optional[str] = None,
        run_request_reference: Optional[str] = None,
        metric_name: Optional[str] = None,
        state: Optional[Literal["recorded", "voided"]] = None,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> dict:
        """Lists comparisons, including voided ones, by campaign, run or metric.

        Filters combine with AND; `run_request_reference` matches either the base or the
        compare side.

        Args:
            campaign: Filter on the campaign of the cited runs.
            run_request_reference: Filter on a run appearing as either side.
            metric_name: Filter on compared metric name.
            state: Filter on `recorded` or `voided`.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1 to 200, default 50.

        Returns:
            `items` of comparison summaries ordered by `recorded_at` descending, each with both
            run references, metric, unit, campaign, shared checksum, common_step_count, state
            and derived `comparability_state`, plus `page`, `page_size` and `total`.
        """
        page, page_size, error = self._page_params(page, page_size)
        if error is not None:
            return error
        if state is not None and state not in ("recorded", "voided"):
            return _refusal(
                "comparison_not_known",
                f"state must be `recorded` or `voided`, got {state!r}.",
                "state",
            )
        rows = list(self.config.comparisons.values())
        if run_request_reference is not None:
            rows = [
                row
                for row in rows
                if row.base_run_request_reference == run_request_reference
                or row.compare_run_request_reference == run_request_reference
            ]
        if metric_name is not None:
            rows = [row for row in rows if row.metric_name == metric_name]
        if state is not None:
            rows = [row for row in rows if row.state == state]
        if campaign is not None:
            rows = [row for row in rows if self._comparison_campaign(row) == campaign]
        rows.sort(key=lambda row: (_instant_key(row.recorded_at), row.comparison_reference), reverse=True)
        return self._paginate([self._comparison_summary(row) for row in rows], page, page_size)

    @tool
    def list_metric_events(
        self,
        run_request_reference: Optional[str] = None,
        series_reference: Optional[str] = None,
        comparison_reference: Optional[str] = None,
        event_type: Optional[
            Literal[
                "run_handoff_recorded",
                "dataset_revision_state_recorded",
                "metric_series_recorded",
                "metric_points_appended",
                "metric_series_voided",
                "comparison_recorded",
                "comparison_voided",
            ]
        ] = None,
        dataset_revision_reference: Optional[str] = None,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> dict:
        """Reads the append-only trail of accepted state changes.

        Filters combine with AND; events are returned newest first.

        Args:
            run_request_reference: Filter on the run the event concerns.
            series_reference: Filter on the series the event concerns.
            comparison_reference: Filter on the comparison the event concerns.
            event_type: One of the seven recorded event types.
            dataset_revision_reference: Filter on the dataset revision the event concerns.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1 to 200, default 50.

        Returns:
            `items` of events ordered by `event_id` descending with their references, `at`,
            `reason_code`, `note` and `changed_fields`, plus `page`, `page_size` and `total`.
        """
        page, page_size, error = self._page_params(page, page_size)
        if error is not None:
            return error
        if event_type is not None and event_type not in EVENT_TYPES:
            return _refusal(
                "invalid_void_reason",
                f"event_type must be one of {EVENT_TYPES}, got {event_type!r}.",
                "event_type",
            )
        rows = list(self.config.events.values())
        if run_request_reference is not None:
            rows = [row for row in rows if row.run_request_reference == run_request_reference]
        if series_reference is not None:
            rows = [row for row in rows if row.series_reference == series_reference]
        if comparison_reference is not None:
            rows = [row for row in rows if row.comparison_reference == comparison_reference]
        if event_type is not None:
            rows = [row for row in rows if row.event_type == event_type]
        if dataset_revision_reference is not None:
            rows = [row for row in rows if row.dataset_revision_reference == dataset_revision_reference]
        rows.sort(key=lambda row: row.event_id, reverse=True)
        items = [
            {
                "event_id": row.event_id,
                "event_type": row.event_type,
                "run_request_reference": row.run_request_reference,
                "series_reference": row.series_reference,
                "comparison_reference": row.comparison_reference,
                "dataset_revision_reference": row.dataset_revision_reference,
                "at": row.at,
                "reason_code": row.reason_code,
                "note": row.note,
                "changed_fields": list(row.changed_fields),
            }
            for row in rows
        ]
        return self._paginate(items, page, page_size)

    # TOOL_METHODS_ANCHOR


TOOL_CLASS = MetricsDesk
