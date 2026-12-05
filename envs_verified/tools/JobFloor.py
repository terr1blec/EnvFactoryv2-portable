"""JobFloor: Ridgeway Model Lab platform-engineer job scheduling and serving console."""

from __future__ import annotations

import math
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_LIMIT = 20
MAX_LIMIT = 100
INLINE_LOG_MAX_BYTES = 65536

QUEUE_CODES = ["cpu-standard", "gpu-1xa100", "gpu-4xa100", "gpu-8xh100", "small", "multi_gpu"]

JOB_STATUSES = ["queued", "running", "succeeded", "failed"]
TERMINAL_STATUSES = ["succeeded", "failed"]

ADMISSION_REASONS = ["QUEUE_CLOSED", "QUEUE_SHAPE_UNSUPPORTED", "QUEUE_AT_CAPACITY"]
RUNTIME_REASONS = [
    "BACKOFF_LIMIT_EXCEEDED",
    "DEADLINE_EXCEEDED",
    "OOM_KILLED",
    "NODE_FAILURE",
    "TRAINING_GUARD_ABORT",
    "IMAGE_PULL_FAILED",
]
CANCELLATION_JOB_REASONS = ["CANCELLED_BEFORE_START"]
ALL_FAILURE_REASONS = ADMISSION_REASONS + CANCELLATION_JOB_REASONS + RUNTIME_REASONS

WITHDRAWAL_REASONS = [
    "WITHDRAWN_BY_RESEARCHER",
    "CONFIGURATION_ERROR",
    "DUPLICATE_REQUEST",
    "SUPERSEDED_BY_NEW_REQUEST",
]
CANCELLATION_REASONS = ["QUEUE_TAKEN_DOWN", "DUPLICATE_SUBMISSION", "OPERATOR_HOLD"]
CORRECTION_REASONS = [
    "WRONG_EXIT_CODE",
    "WRONG_LOG_REFERENCE",
    "WRONG_TIMESTAMPS",
    "WRONG_FAILURE_REASON",
    "WRONG_TERMINAL_STATUS",
]
ANNOTATION_CODES = [
    "RERUN_REQUIRED",
    "EXPECTED_FAILURE",
    "GUARD_REVIEWED",
    "QUEUE_ISSUE_CONFIRMED",
]

EVENT_TYPES = [
    "handoff_recorded",
    "handoff_withdrawn",
    "scheduled",
    "admission_refused",
    "started",
    "succeeded",
    "failed",
    "cancelled_before_start",
    "corrected",
    "outcome_note_recorded",
    "serving_status_recorded",
]

EXEC_LOG_TEMPLATE = "joblog://ridgeway/jobs/{ref}/attempt-1.log"
SCHED_LOG_TEMPLATE = "joblog://ridgeway/scheduler/{ref}.log"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _parse_instant(value: str, field: str):
    """Parse an ISO-8601 UTC instant into an aware datetime; raise ValueError."""
    from datetime import datetime, timezone

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty ISO-8601 instant.")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{field} is not a valid ISO-8601 instant: {value!r}.") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{field} must include a UTC offset, e.g. 2026-07-20T14:00:00Z.")
    return parsed.astimezone(timezone.utc)


def _fmt(moment) -> str:
    text = moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    return text


def _round_hours(seconds: int) -> Decimal:
    return (Decimal(seconds) / Decimal(3600)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _round_usd(hours: Decimal, rate: Decimal) -> Decimal:
    return (hours * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)) and math.isfinite(value)


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class ConfiguredQueue(BaseModel):
    queue_code: str = Field(description="Closed queue code.")
    display_name: str = Field(description="Human label shown in list_queues.")
    accelerator_type: str = Field(description="Accelerator class: none, a100-80gb or h100-80gb.")
    max_gpus_per_job: int = Field(ge=0, description="Largest GPU count a single job may request.")
    max_workers_per_job: int = Field(ge=1, description="Largest worker count a single job may request.")
    max_wallclock_minutes: int = Field(ge=1, description="Wall-clock ceiling per job in minutes.")
    max_concurrent_jobs: int = Field(ge=1, description="Concurrency capacity in queued+running jobs.")
    priority: int = Field(description="Scheduling priority; lower value = higher priority.")
    compute_rate_usd_per_hour: float = Field(ge=0.0, description="USD per compute hour, 2 dp.")
    state: Literal["open", "closed"] = Field(description="Queue state.")
    updated_at: str = Field(description="UTC instant of the last update_queue change.")


class MetricSpec(BaseModel):
    name: str = Field(description="Metric name.")
    unit: str = Field(description="Metric unit.")


class RunRequestHandoff(BaseModel):
    run_request_reference: str = Field(description="Opaque RunDesk reference.")
    configuration_hash: str = Field(description="Configuration hash, copied verbatim.")
    config_hash_algorithm: str = Field(description="Algorithm label of the hash.")
    dataset_revision_reference: str = Field(description="Cited dataset revision reference.")
    dataset_checksum: str = Field(description="Cited dataset SHA-256 checksum, verbatim.")
    model_revision_reference: str = Field(description="Cited model revision reference.")
    requested_queue: str = Field(description="Queue code exactly as submitted.")
    requested_gpus: int = Field(ge=0, description="GPU count requested.")
    requested_workers: int = Field(ge=1, description="Worker count requested.")
    requested_wallclock_minutes: int = Field(ge=1, description="Wall-clock minutes requested.")
    campaign: str = Field(description="Campaign label.")
    expected_artifacts: List[str] = Field(default_factory=list, description="Expected artifact names.")
    metrics: List[MetricSpec] = Field(default_factory=list, description="Display-only metric specs.")
    submitted_at: str = Field(description="UTC instant the request was submitted.")
    run_request_state: Literal["submitted", "withdrawn"] = Field(description="Handoff state.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC withdrawal instant.")
    withdrawal_reason_code: Optional[str] = Field(default=None, description="Withdrawal reason code.")
    job_reference: Optional[str] = Field(default=None, description="Job created from this handoff.")
    observed_at: str = Field(description="UTC instant JobFloor last re-recorded the fact.")


class OutcomeAnnotation(BaseModel):
    code: str = Field(description="Annotation code.")
    note: str = Field(description="Operator note.")
    recorded_at: str = Field(description="UTC instant the annotation was recorded.")


class ScheduledJob(BaseModel):
    job_reference: str = Field(description="JobFloor-local job id, JOB-######.")
    run_request_reference: str = Field(description="Handoff this job was created from.")
    configuration_hash: str = Field(description="Configuration hash copied at scheduling.")
    queue_code: str = Field(description="Queue taken from the handoff.")
    priority: int = Field(description="Queue priority snapshot at scheduling.")
    status: Literal["queued", "running", "succeeded", "failed"] = Field(description="Lifecycle status.")
    scheduled_at: str = Field(description="UTC instant the job was admitted.")
    started_at: Optional[str] = Field(default=None, description="UTC instant execution started.")
    ended_at: Optional[str] = Field(default=None, description="UTC instant execution ended.")
    elapsed_seconds: Optional[int] = Field(default=None, ge=0, description="ended_at - started_at.")
    compute_hours: float = Field(default=0.0, ge=0.0, description="Elapsed hours, 4 dp.")
    compute_rate_usd_per_hour: float = Field(ge=0.0, description="Rate snapshot at scheduling.")
    compute_cost_usd: float = Field(default=0.0, ge=0.0, description="USD charge, 2 dp.")
    exit_code: Optional[int] = Field(default=None, description="Process exit code.")
    exit_signal: Optional[str] = Field(default=None, description="Termination signal.")
    failure_reason_code: Optional[str] = Field(default=None, description="Closed failure reason code.")
    log_reference: str = Field(description="Opaque log key.")
    outcome_annotation: Optional[OutcomeAnnotation] = Field(default=None, description="Operator annotation.")
    status_correction_count: int = Field(default=0, ge=0, description="Applied corrections.")
    created_at: str = Field(description="UTC instant the job record was created.")
    updated_at: str = Field(description="UTC instant of the last change.")


class ChangedField(BaseModel):
    field: str = Field(description="Changed field name.")
    previous: Optional[Union[str, int, float, bool]] = Field(
        default=None, description="Previous value."
    )
    new: Optional[Union[str, int, float, bool]] = Field(default=None, description="New value.")


class JobEvent(BaseModel):
    event_id: str = Field(description="Event id, EVT-######.")
    event_type: str = Field(description="Event type.")
    run_request_reference: Optional[str] = Field(
        default=None, description="Run request the event belongs to."
    )
    job_reference: Optional[str] = Field(default=None, description="Job the event belongs to.")
    at: str = Field(description="UTC instant the event was appended.")
    reason_code: Optional[str] = Field(default=None, description="Reason code where applicable.")
    note: Optional[str] = Field(default=None, description="Optional operator note.")
    changed_fields: List[ChangedField] = Field(default_factory=list, description="Correction diffs.")


class JobLogObject(BaseModel):
    log_reference: str = Field(description="Reference string stored on the job.")
    run_request_reference: str = Field(description="Run request the log belongs to.")
    size_bytes: int = Field(ge=0, description="Captured size in bytes.")
    line_count: int = Field(ge=0, description="Captured line count.")
    lines: List[str] = Field(default_factory=list, description="Captured log lines.")
    captured_at: str = Field(description="UTC instant the log was captured.")
    retention_state: Literal["available", "purged"] = Field(description="Retention state.")


class DeploymentCondition(BaseModel):
    type: Literal["Available", "Progressing"] = Field(description="Condition type.")
    status: Literal["True", "False", "Unknown"] = Field(description="Condition status.")
    reason: str = Field(description="Machine-readable reason.")
    message: str = Field(description="Human-readable message.")
    last_transition_at: str = Field(description="UTC instant of the last transition.")


class ConditionSnapshot(BaseModel):
    observed_generation: int = Field(description="Observed generation of this snapshot.")
    recorded_at: str = Field(description="UTC instant this condition set was recorded.")
    conditions: List[DeploymentCondition] = Field(default_factory=list, description="Conditions.")


class ServingDeployment(BaseModel):
    deployment_code: str = Field(description="Unique deployment code.")
    name: str = Field(description="Human name.")
    model_revision_reference: str = Field(description="Cited model revision, verbatim.")
    image_reference: str = Field(description="Container image reference.")
    desired_replicas: int = Field(ge=0, description="Wanted replica count.")
    ready_replicas: int = Field(default=0, ge=0, description="Ready replicas.")
    available_replicas: int = Field(default=0, ge=0, description="Available replicas.")
    endpoint_url: Optional[str] = Field(default=None, description="Serving endpoint URL.")
    observed_generation: int = Field(default=1, ge=0, description="Observed spec generation.")
    conditions: List[DeploymentCondition] = Field(default_factory=list, description="Current conditions.")
    condition_history: List[ConditionSnapshot] = Field(
        default_factory=list, description="Every recorded condition set."
    )
    derived_status: Literal["NotReady", "Progressing", "Available"] = Field(description="Derived status.")
    created_at: str = Field(description="UTC instant the deployment was registered.")
    updated_at: str = Field(description="UTC instant of the last status recording.")


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current UTC instant of the simulator.",
    )
    time_zone: str = Field(default="America/Chicago", description="Lab time zone.")
    job_seq: int = Field(default=0, ge=0, description="Last allocated job id counter.")
    event_seq: int = Field(default=0, ge=0, description="Last allocated event id counter.")
    queues: Dict[str, ConfiguredQueue] = Field(
        default_factory=lambda: _opening_queues(), description="Configured queues."
    )
    handoffs: Dict[str, RunRequestHandoff] = Field(default_factory=dict, description="Handoff mirrors.")
    jobs: Dict[str, ScheduledJob] = Field(default_factory=dict, description="Jobs by run request ref.")
    events: Dict[str, JobEvent] = Field(default_factory=dict, description="Append-only event trail.")
    logs: Dict[str, JobLogObject] = Field(default_factory=dict, description="Log objects by reference.")
    deployments: Dict[str, ServingDeployment] = Field(
        default_factory=lambda: _opening_deployments(), description="Serving deployments."
    )


DATABASE_SCHEMA = [
    ConfiguredQueue,
    RunRequestHandoff,
    MetricSpec,
    OutcomeAnnotation,
    ScheduledJob,
    ChangedField,
    JobEvent,
    JobLogObject,
    DeploymentCondition,
    ConditionSnapshot,
    ServingDeployment,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/queues",
        "/handoffs",
        "/jobs",
        "/events",
        "/logs",
        "/deployments",
    ],
    "advance": ["/logs", "/events"],
    "protected": [
        "/current_time",
        "/time_zone",
        "/job_seq",
        "/event_seq",
        "/jobs/*/job_reference",
        "/jobs/*/run_request_reference",
        "/jobs/*/configuration_hash",
        "/jobs/*/queue_code",
        "/events/*/event_id",
        "/logs/*/log_reference",
    ],
    "collections": {
        "/queues": {"key": "queue_code"},
        "/handoffs": {"key": "run_request_reference"},
        "/jobs": {"key": "job_reference", "counter": "/job_seq", "counter_prefix": "JOB-"},
        "/events": {"key": "event_id", "counter": "/event_seq", "counter_prefix": "EVT-"},
        "/logs": {"key": "log_reference"},
        "/deployments": {"key": "deployment_code"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits (host owns path permissions)."""
    jobs = after.get("jobs", {}) or {}
    handoffs = after.get("handoffs", {}) or {}
    queues = after.get("queues", {}) or {}

    for key, job in jobs.items():
        if job.get("job_reference") != key:
            raise ValueError(
                f"jobs[{key}].job_reference must equal the key {key!r}; "
                f"got {job.get('job_reference')!r}."
            )
        if job.get("run_request_reference") not in handoffs:
            raise ValueError(
                f"jobs[{key}].run_request_reference {job.get('run_request_reference')!r} has no "
                "matching handoff; add the handoff row first."
            )
        status = job.get("status")
        if status in TERMINAL_STATUSES and not job.get("ended_at"):
            raise ValueError(f"jobs[{key}].ended_at is required for terminal status {status!r}.")
        if status == "failed" and not job.get("failure_reason_code"):
            raise ValueError(f"jobs[{key}].failure_reason_code is required for a failed job.")

    for key, handoff in handoffs.items():
        job_ref = handoff.get("job_reference")
        if job_ref and job_ref not in jobs:
            raise ValueError(
                f"handoffs[{key}].job_reference {job_ref!r} names no job; use null or an existing job."
            )
        if handoff.get("run_request_state") == "withdrawn" and not handoff.get("withdrawn_at"):
            raise ValueError(
                f"handoffs[{key}].withdrawn_at is required when run_request_state is 'withdrawn'."
            )

    for key, job in jobs.items():
        queue_code = job.get("queue_code")
        if queue_code is not None and queue_code not in queues:
            raise ValueError(
                f"jobs[{key}].queue_code {queue_code!r} is not a configured queue; "
                f"accepted codes are {sorted(queues)}."
            )


OPENING_TIME = "2026-07-20T14:00:00Z"


def _opening_queues() -> Dict[str, ConfiguredQueue]:
    rows = [
        ("cpu-standard", "CPU standard", "none", 0, 8, 720, 4, 50, 0.36),
        ("gpu-1xa100", "1x A100 80GB", "a100-80gb", 1, 4, 720, 2, 40, 2.10),
        ("gpu-4xa100", "4x A100 80GB", "a100-80gb", 4, 4, 1440, 2, 30, 8.40),
        ("gpu-8xh100", "8x H100 80GB", "h100-80gb", 8, 8, 1440, 1, 20, 24.00),
        ("small", "Small lab queue", "a100-80gb", 1, 4, 720, 4, 35, 1.80),
        ("multi_gpu", "Multi-GPU lab queue", "a100-80gb", 8, 8, 1440, 2, 25, 8.40),
    ]
    return {
        code: ConfiguredQueue(
            queue_code=code,
            display_name=label,
            accelerator_type=accel,
            max_gpus_per_job=gpus,
            max_workers_per_job=workers,
            max_wallclock_minutes=wallclock,
            max_concurrent_jobs=concurrent,
            priority=priority,
            compute_rate_usd_per_hour=rate,
            state="open",
            updated_at=OPENING_TIME,
        )
        for code, label, accel, gpus, workers, wallclock, concurrent, priority, rate in rows
    }


def _opening_deployments() -> Dict[str, ServingDeployment]:
    return {
        "sparse-attn-7b-serve": ServingDeployment(
            deployment_code="sparse-attn-7b-serve",
            name="Sparse attention 7B serving",
            model_revision_reference="MODEL-REV-0006",
            image_reference="registry.ridgeway.lab/serving/sparse-attn:1.3.0",
            desired_replicas=2,
            ready_replicas=2,
            available_replicas=2,
            endpoint_url="https://serve.ridgeway.lab/sparse-attn-7b",
            observed_generation=1,
            conditions=[
                DeploymentCondition(
                    type="Available",
                    status="True",
                    reason="MinimumReplicasAvailable",
                    message="2 of 2 replicas ready",
                    last_transition_at=OPENING_TIME,
                )
            ],
            condition_history=[
                ConditionSnapshot(
                    observed_generation=1,
                    recorded_at=OPENING_TIME,
                    conditions=[
                        DeploymentCondition(
                            type="Available",
                            status="True",
                            reason="MinimumReplicasAvailable",
                            message="2 of 2 replicas ready",
                            last_transition_at=OPENING_TIME,
                        )
                    ],
                )
            ],
            derived_status="Available",
            created_at=OPENING_TIME,
            updated_at=OPENING_TIME,
        )
    }


class JobFloor:
    """Platform-engineer job scheduling and serving-deployment console."""

    def __init__(self, config: dict):
        self.config = MainModel(**(config or {}))

    # -- internal helpers ---------------------------------------------------

    def _now(self):
        return _parse_instant(self.config.current_time, "current_time")

    def _now_text(self) -> str:
        return _fmt(self._now())

    def _next_job_reference(self) -> str:
        taken = set(self.config.jobs)
        counter = self.config.job_seq
        while True:
            counter += 1
            candidate = f"JOB-{counter:06d}"
            if candidate not in taken:
                self.config.job_seq = counter
                return candidate

    def _next_event_id(self) -> str:
        taken = set(self.config.events)
        counter = self.config.event_seq
        while True:
            counter += 1
            candidate = f"EVT-{counter:06d}"
            if candidate not in taken:
                self.config.event_seq = counter
                return candidate

    def _append_event(
        self,
        event_type: str,
        run_request_reference: Optional[str],
        job_reference: Optional[str] = None,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
        changed_fields: Optional[List[ChangedField]] = None,
    ) -> JobEvent:
        event = JobEvent(
            event_id=self._next_event_id(),
            event_type=event_type,
            run_request_reference=run_request_reference,
            job_reference=job_reference,
            at=self._now_text(),
            reason_code=reason_code,
            note=note,
            changed_fields=changed_fields or [],
        )
        self.config.events[event.event_id] = event
        return event

    def _occupancy(self, queue_code: str) -> tuple:
        queued = 0
        running = 0
        for job in self.config.jobs.values():
            if job.queue_code != queue_code:
                continue
            if job.status == "queued":
                queued += 1
            elif job.status == "running":
                running += 1
        return queued, running

    def _queue_payload(self, queue: ConfiguredQueue) -> dict:
        queued, running = self._occupancy(queue.queue_code)
        return {
            "queue_code": queue.queue_code,
            "display_name": queue.display_name,
            "accelerator_type": queue.accelerator_type,
            "max_gpus_per_job": queue.max_gpus_per_job,
            "max_workers_per_job": queue.max_workers_per_job,
            "max_wallclock_minutes": queue.max_wallclock_minutes,
            "max_concurrent_jobs": queue.max_concurrent_jobs,
            "priority": queue.priority,
            "compute_rate_usd_per_hour": queue.compute_rate_usd_per_hour,
            "state": queue.state,
            "queued_job_count": queued,
            "running_job_count": running,
            "updated_at": queue.updated_at,
        }

    def _job_payload(self, job: ScheduledJob) -> dict:
        annotation = None
        if job.outcome_annotation is not None:
            annotation = {
                "code": job.outcome_annotation.code,
                "note": job.outcome_annotation.note,
                "recorded_at": job.outcome_annotation.recorded_at,
            }
        return {
            "job_reference": job.job_reference,
            "run_request_reference": job.run_request_reference,
            "configuration_hash": job.configuration_hash,
            "queue_code": job.queue_code,
            "priority": job.priority,
            "status": job.status,
            "scheduled_at": job.scheduled_at,
            "started_at": job.started_at,
            "ended_at": job.ended_at,
            "elapsed_seconds": job.elapsed_seconds,
            "compute_hours": job.compute_hours,
            "compute_rate_usd_per_hour": job.compute_rate_usd_per_hour,
            "compute_cost_usd": job.compute_cost_usd,
            "exit_code": job.exit_code,
            "exit_signal": job.exit_signal,
            "failure_reason_code": job.failure_reason_code,
            "log_reference": job.log_reference,
            "outcome_annotation": annotation,
            "status_correction_count": job.status_correction_count,
            "created_at": job.created_at,
            "updated_at": job.updated_at,
        }

    def _handoff_payload(self, handoff: RunRequestHandoff) -> dict:
        return {
            "run_request_reference": handoff.run_request_reference,
            "configuration_hash": handoff.configuration_hash,
            "config_hash_algorithm": handoff.config_hash_algorithm,
            "dataset_revision_reference": handoff.dataset_revision_reference,
            "dataset_checksum": handoff.dataset_checksum,
            "model_revision_reference": handoff.model_revision_reference,
            "requested_queue": handoff.requested_queue,
            "requested_gpus": handoff.requested_gpus,
            "requested_workers": handoff.requested_workers,
            "requested_wallclock_minutes": handoff.requested_wallclock_minutes,
            "campaign": handoff.campaign,
            "expected_artifacts": list(handoff.expected_artifacts),
            "metrics": [{"name": m.name, "unit": m.unit} for m in handoff.metrics],
            "submitted_at": handoff.submitted_at,
            "run_request_state": handoff.run_request_state,
            "withdrawn_at": handoff.withdrawn_at,
            "withdrawal_reason_code": handoff.withdrawal_reason_code,
            "job_reference": handoff.job_reference,
            "observed_at": handoff.observed_at,
        }

    def _handoff_summary(self, handoff: RunRequestHandoff) -> dict:
        return {
            "configuration_hash": handoff.configuration_hash,
            "config_hash_algorithm": handoff.config_hash_algorithm,
            "dataset_revision_reference": handoff.dataset_revision_reference,
            "dataset_checksum": handoff.dataset_checksum,
            "model_revision_reference": handoff.model_revision_reference,
            "requested_queue": handoff.requested_queue,
            "requested_gpus": handoff.requested_gpus,
            "requested_workers": handoff.requested_workers,
            "requested_wallclock_minutes": handoff.requested_wallclock_minutes,
            "campaign": handoff.campaign,
            "expected_artifacts": list(handoff.expected_artifacts),
            "run_request_state": handoff.run_request_state,
            "submitted_at": handoff.submitted_at,
        }

    def _event_payload(self, event: JobEvent) -> dict:
        return {
            "event_id": event.event_id,
            "event_type": event.event_type,
            "run_request_reference": event.run_request_reference,
            "job_reference": event.job_reference,
            "at": event.at,
            "reason_code": event.reason_code,
            "note": event.note,
            "changed_fields": [
                {"field": c.field, "previous": c.previous, "new": c.new}
                for c in event.changed_fields
            ],
        }

    def _deployment_payload(self, dep: ServingDeployment) -> dict:
        return {
            "deployment_code": dep.deployment_code,
            "name": dep.name,
            "model_revision_reference": dep.model_revision_reference,
            "image_reference": dep.image_reference,
            "desired_replicas": dep.desired_replicas,
            "ready_replicas": dep.ready_replicas,
            "available_replicas": dep.available_replicas,
            "endpoint_url": dep.endpoint_url,
            "observed_generation": dep.observed_generation,
            "conditions": [c.model_dump() for c in dep.conditions],
            "derived_status": dep.derived_status,
            "created_at": dep.created_at,
            "updated_at": dep.updated_at,
        }

    def _deployment_summary(self, dep: ServingDeployment) -> dict:
        return {
            "deployment_code": dep.deployment_code,
            "name": dep.name,
            "model_revision_reference": dep.model_revision_reference,
            "image_reference": dep.image_reference,
            "desired_replicas": dep.desired_replicas,
            "ready_replicas": dep.ready_replicas,
            "available_replicas": dep.available_replicas,
            "endpoint_url": dep.endpoint_url,
            "observed_generation": dep.observed_generation,
            "derived_status": dep.derived_status,
            "updated_at": dep.updated_at,
        }

    def _derive_deployment_status(self, dep: ServingDeployment) -> str:
        if dep.desired_replicas == 0:
            return "NotReady"
        available_true = any(
            c.type == "Available" and c.status == "True" for c in dep.conditions
        )
        if dep.ready_replicas == dep.desired_replicas and available_true:
            return "Available"
        if any(c.type == "Progressing" and c.status == "True" for c in dep.conditions):
            return "Progressing"
        return "NotReady"

    def _paging(self, limit, offset):
        if limit is None:
            limit = DEFAULT_LIMIT
        if offset is None:
            offset = 0
        if not _is_int(limit):
            raise ValueError("limit must be an integer between 1 and 100.")
        if not _is_int(offset):
            raise ValueError("offset must be an integer of 0 or more.")
        if limit < 1 or limit > MAX_LIMIT:
            raise ValueError("limit must be between 1 and 100.")
        if offset < 0:
            raise ValueError("offset must be 0 or more.")
        return limit, offset

    # -- discovery ---------------------------------------------------------

    @tool
    def read_reference_data(self) -> dict:
        """Return the closed vocabularies and policy values used by this console.

        Returns:
            dict: current_time, time_zone, queue_codes, statuses with terminal flags,
            failure_reason_codes with their stage, withdrawal/cancellation/correction/
            annotation code lists, the compute policy, log-reference templates, the inline
            log size cap and the paging limits.
        """
        return {
            "current_time": self._now_text(),
            "time_zone": self.config.time_zone,
            "queue_codes": sorted(self.config.queues),
            "statuses": [
                {"status": status, "terminal": status in TERMINAL_STATUSES}
                for status in JOB_STATUSES
            ],
            "failure_reason_codes": (
                [{"code": c, "stage": "admission"} for c in ADMISSION_REASONS]
                + [{"code": c, "stage": "cancellation"} for c in CANCELLATION_JOB_REASONS]
                + [{"code": c, "stage": "runtime"} for c in RUNTIME_REASONS]
            ),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASONS),
            "cancellation_reason_codes": list(CANCELLATION_REASONS),
            "correction_reason_codes": list(CORRECTION_REASONS),
            "outcome_annotation_codes": list(ANNOTATION_CODES),
            "compute_policy": {
                "elapsed_seconds": "ended_at - started_at",
                "compute_hours": "elapsed_seconds / 3600 rounded to 4 dp",
                "compute_cost_usd": (
                    "round(compute_hours * compute_rate_usd_per_hour, 2) using the rate "
                    "snapshotted at scheduling"
                ),
                "failed_jobs_charged": True,
                "refusal_and_cancellation_charge_usd": 0.0,
            },
            "log_reference_templates": {
                "execution": EXEC_LOG_TEMPLATE,
                "scheduler": SCHED_LOG_TEMPLATE,
            },
            "inline_log_max_bytes": INLINE_LOG_MAX_BYTES,
            "paging": {
                "default_limit": DEFAULT_LIMIT,
                "max_limit": MAX_LIMIT,
                "style": "limit/offset",
            },
        }

    @tool
    def list_queues(
        self,
        state: Optional[Literal["open", "closed"]] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List configured queue workloads with shape limits, rate, state and live occupancy.

        Args:
            state: Optional filter, "open" or "closed"; omit to list both.
            limit: Page size 1-100, defaults to 20.
            offset: Number of matching queues to skip, defaults to 0.

        Returns:
            dict: items (queue_code, accelerator, per-job limits, priority, USD rate, state,
            queued_job_count, running_job_count, updated_at) plus total, limit, offset,
            has_more; ordered by newest updated_at first.
        """
        try:
            limit, offset = self._paging(limit, offset)
        except ValueError as exc:
            return _err("INVALID_ARGUMENT", str(exc), "limit")
        if state is not None and state not in ("open", "closed"):
            return _err("INVALID_ARGUMENT", 'state must be "open" or "closed".', "state")
        rows = [q for q in self.config.queues.values() if state is None or q.state == state]
        rows.sort(key=lambda q: (q.updated_at, q.queue_code), reverse=True)
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "items": [self._queue_payload(q) for q in page],
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + limit < total,
        }

    @tool
    def update_queue(
        self,
        queue_code: str,
        state: Optional[Literal["open", "closed"]] = None,
        priority: Optional[int] = None,
        compute_rate_usd_per_hour: Optional[float] = None,
        max_concurrent_jobs: Optional[int] = None,
        max_wallclock_minutes: Optional[int] = None,
    ) -> dict:
        """Maintain a configured queue before future jobs are scheduled onto it.

        Args:
            queue_code: Queue to update, from list_queues or read_reference_data.
            state: "open" or "closed"; a closed queue refuses new scheduling attempts.
            priority: New priority, lower value = higher priority.
            compute_rate_usd_per_hour: New USD rate per compute hour, greater than 0 with
                at most 2 decimals; applies only to jobs scheduled after this call.
            max_concurrent_jobs: New concurrency capacity, at least 1.
            max_wallclock_minutes: New wall-clock ceiling per job, at least 1 minute.

        Returns:
            dict: the updated queue with recomputed queued_job_count and running_job_count.
            Already scheduled, running and terminal jobs keep their snapshotted priority,
            rate and charge.
        """
        queue = self.config.queues.get(queue_code) if isinstance(queue_code, str) else None
        if queue is None:
            return _err(
                "NOT_FOUND",
                f"No configured queue has code {queue_code!r}; accepted codes are "
                f"{sorted(self.config.queues)}.",
                "queue_code",
            )
        if (
            state is None
            and priority is None
            and compute_rate_usd_per_hour is None
            and max_concurrent_jobs is None
            and max_wallclock_minutes is None
        ):
            return _err(
                "INVALID_ARGUMENT",
                "Provide at least one of state, priority, compute_rate_usd_per_hour, "
                "max_concurrent_jobs or max_wallclock_minutes.",
                None,
            )
        updates: dict = {}
        if state is not None:
            if state not in ("open", "closed"):
                return _err("INVALID_ARGUMENT", 'state must be "open" or "closed".', "state")
            updates["state"] = state
        if priority is not None:
            if not _is_int(priority):
                return _err("INVALID_ARGUMENT", "priority must be an integer.", "priority")
            updates["priority"] = priority
        if compute_rate_usd_per_hour is not None:
            if not _is_number(compute_rate_usd_per_hour):
                return _err(
                    "INVALID_ARGUMENT",
                    "compute_rate_usd_per_hour must be a finite number.",
                    "compute_rate_usd_per_hour",
                )
            rate = Decimal(str(compute_rate_usd_per_hour))
            if rate <= 0:
                return _err(
                    "INVALID_ARGUMENT",
                    "compute_rate_usd_per_hour must be greater than 0.",
                    "compute_rate_usd_per_hour",
                )
            if -rate.as_tuple().exponent > 2:
                return _err(
                    "INVALID_ARGUMENT",
                    "compute_rate_usd_per_hour must have at most 2 decimal places.",
                    "compute_rate_usd_per_hour",
                )
            updates["compute_rate_usd_per_hour"] = float(rate)
        if max_concurrent_jobs is not None:
            if not _is_int(max_concurrent_jobs) or max_concurrent_jobs < 1:
                return _err(
                    "INVALID_ARGUMENT",
                    "max_concurrent_jobs must be an integer of at least 1.",
                    "max_concurrent_jobs",
                )
            updates["max_concurrent_jobs"] = max_concurrent_jobs
        if max_wallclock_minutes is not None:
            if not _is_int(max_wallclock_minutes) or max_wallclock_minutes < 1:
                return _err(
                    "INVALID_ARGUMENT",
                    "max_wallclock_minutes must be an integer of at least 1.",
                    "max_wallclock_minutes",
                )
            updates["max_wallclock_minutes"] = max_wallclock_minutes
        updated = ConfiguredQueue.model_validate(
            {**queue.model_dump(), **updates, "updated_at": self._now_text()}
        )
        self.config.queues[queue_code] = updated
        return self._queue_payload(updated)

    # -- handoff intake ----------------------------------------------------

    @tool
    def record_run_request_handoff(
        self,
        run_request_reference: str,
        configuration_hash: str,
        config_hash_algorithm: str,
        dataset_revision_reference: str,
        dataset_checksum: str,
        model_revision_reference: str,
        requested_queue: str,
        requested_gpus: int,
        requested_workers: int,
        requested_wallclock_minutes: int,
        campaign: str,
        expected_artifacts: List[str],
        metrics: List[Dict[str, str]],
        submitted_at: str,
        run_request_state: Optional[Literal["submitted", "withdrawn"]] = None,
        withdrawn_at: Optional[str] = None,
        withdrawal_reason_code: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record or refresh the read-only mirror of a run request handed over from RunDesk.

        The first call stores the frozen configuration; later calls may only add a
        withdrawal (a withdrawn request can never return to submitted).

        Args:
            run_request_reference: Opaque RunDesk reference; the key every later call uses.
            configuration_hash: Hash exactly as RunDesk issued it, stored verbatim.
            config_hash_algorithm: Algorithm label of the hash, e.g. "sha256".
            dataset_revision_reference: Cited dataset revision reference, verbatim.
            dataset_checksum: Cited dataset SHA-256 checksum, preserved verbatim.
            model_revision_reference: Cited model revision reference, verbatim.
            requested_queue: Queue code exactly as submitted; an unconfigured code is kept.
            requested_gpus: GPU count requested, 0 or more.
            requested_workers: Worker count requested, 1 or more.
            requested_wallclock_minutes: Wall-clock minutes requested, 1 or more.
            campaign: Campaign label, e.g. "july-2026-sparse-attention".
            expected_artifacts: Output artifact names (strings), display only.
            metrics: Objects {"name": string, "unit": string}, display only.
            submitted_at: UTC instant RunDesk submitted the request, not later than now.
            run_request_state: "submitted" (default on first record) or "withdrawn".
            withdrawn_at: UTC withdrawal instant, required when withdrawing.
            withdrawal_reason_code: WITHDRAWN_BY_RESEARCHER, CONFIGURATION_ERROR,
                DUPLICATE_REQUEST or SUPERSEDED_BY_NEW_REQUEST.
            note: Optional operator note stored on the appended event.

        Returns:
            dict: the mirrored handoff with its frozen citations, requested shape, state,
            withdrawn_at, withdrawal_reason_code, job_reference and observed_at.
        """
        if not isinstance(run_request_reference, str) or not run_request_reference.strip():
            return _err(
                "INVALID_ARGUMENT",
                "run_request_reference must be a non-blank string.",
                "run_request_reference",
            )
        if not isinstance(configuration_hash, str) or not configuration_hash.strip():
            return _err(
                "INVALID_ARGUMENT",
                "configuration_hash must be a non-blank string.",
                "configuration_hash",
            )
        text_fields = {
            "config_hash_algorithm": config_hash_algorithm,
            "dataset_revision_reference": dataset_revision_reference,
            "dataset_checksum": dataset_checksum,
            "model_revision_reference": model_revision_reference,
            "requested_queue": requested_queue,
            "campaign": campaign,
        }
        for name, value in text_fields.items():
            if not isinstance(value, str):
                return _err("INVALID_ARGUMENT", f"{name} must be a string.", name)
        for name, value, minimum in (
            ("requested_gpus", requested_gpus, 0),
            ("requested_workers", requested_workers, 1),
            ("requested_wallclock_minutes", requested_wallclock_minutes, 1),
        ):
            if not _is_int(value) or value < minimum:
                return _err(
                    "INVALID_ARGUMENT",
                    f"{name} must be an integer of at least {minimum}.",
                    name,
                )
        if not isinstance(expected_artifacts, list) or any(
            not isinstance(item, str) for item in expected_artifacts
        ):
            return _err(
                "INVALID_ARGUMENT",
                "expected_artifacts must be a list of strings.",
                "expected_artifacts",
            )
        if not isinstance(metrics, list):
            return _err("INVALID_ARGUMENT", "metrics must be a list of objects.", "metrics")
        parsed_metrics: List[MetricSpec] = []
        for index, entry in enumerate(metrics):
            if not isinstance(entry, dict):
                return _err(
                    "INVALID_ARGUMENT",
                    f"metrics[{index}] must be an object with name and unit.",
                    "metrics",
                )
            name = entry.get("name")
            unit = entry.get("unit")
            if not isinstance(name, str) or not isinstance(unit, str):
                return _err(
                    "INVALID_ARGUMENT",
                    f"metrics[{index}] requires string name and unit.",
                    "metrics",
                )
            parsed_metrics.append(MetricSpec(name=name, unit=unit))
        try:
            submitted = _parse_instant(submitted_at, "submitted_at")
        except ValueError as exc:
            return _err("INVALID_ARGUMENT", str(exc), "submitted_at")
        now = self._now()
        if submitted > now:
            return _err(
                "INVALID_ARGUMENT",
                f"submitted_at {submitted_at!r} is later than the current instant "
                f"{self._now_text()}.",
                "submitted_at",
            )
        if run_request_state is not None and run_request_state not in (
            "submitted",
            "withdrawn",
        ):
            return _err(
                "INVALID_ARGUMENT",
                'run_request_state must be "submitted" or "withdrawn".',
                "run_request_state",
            )

        frozen = {
            "configuration_hash": configuration_hash,
            "config_hash_algorithm": config_hash_algorithm,
            "dataset_revision_reference": dataset_revision_reference,
            "dataset_checksum": dataset_checksum,
            "model_revision_reference": model_revision_reference,
            "requested_queue": requested_queue,
            "requested_gpus": requested_gpus,
            "requested_workers": requested_workers,
            "requested_wallclock_minutes": requested_wallclock_minutes,
            "campaign": campaign,
            "expected_artifacts": list(expected_artifacts),
            "metrics": [m.model_dump() for m in parsed_metrics],
        }

        existing = self.config.handoffs.get(run_request_reference)
        if existing is not None:
            for name, value in frozen.items():
                current = getattr(existing, name)
                if name == "metrics":
                    current = [m.model_dump() for m in existing.metrics]
                elif name == "expected_artifacts":
                    current = list(existing.expected_artifacts)
                if current != value:
                    return _err(
                        "HANDOFF_FROZEN_CONFLICT",
                        f"{name} is frozen after the first record ({current!r}); a corrected "
                        "configuration is a new run request from RunDesk.",
                        name,
                    )
            if _parse_instant(existing.submitted_at, "submitted_at") != submitted:
                return _err(
                    "HANDOFF_FROZEN_CONFLICT",
                    f"submitted_at is frozen at {existing.submitted_at!r}; a corrected "
                    "configuration is a new run request from RunDesk.",
                    "submitted_at",
                )

        if existing is not None and existing.run_request_state == "withdrawn":
            if run_request_state == "submitted":
                return _err(
                    "HANDOFF_STATE_CONFLICT",
                    "A withdrawn run request cannot be re-recorded as submitted.",
                    "run_request_state",
                )
            final_state = "withdrawn"
            final_withdrawn_at = existing.withdrawn_at
            final_reason = existing.withdrawal_reason_code
            if withdrawn_at is not None:
                try:
                    candidate = _fmt(_parse_instant(withdrawn_at, "withdrawn_at"))
                except ValueError as exc:
                    return _err("INVALID_ARGUMENT", str(exc), "withdrawn_at")
                if candidate != final_withdrawn_at:
                    return _err(
                        "HANDOFF_STATE_CONFLICT",
                        f"The withdrawal is already recorded at {final_withdrawn_at!r}.",
                        "withdrawn_at",
                    )
            if (
                withdrawal_reason_code is not None
                and withdrawal_reason_code != final_reason
            ):
                return _err(
                    "HANDOFF_STATE_CONFLICT",
                    f"The withdrawal reason is already recorded as {final_reason!r}.",
                    "withdrawal_reason_code",
                )
            newly_withdrawn = False
        else:
            final_state = run_request_state or "submitted"
            final_withdrawn_at = None
            final_reason = None
            newly_withdrawn = False
            if final_state == "withdrawn":
                if withdrawn_at is None:
                    return _err(
                        "INVALID_ARGUMENT",
                        "withdrawn_at is required when run_request_state is \"withdrawn\".",
                        "withdrawn_at",
                    )
                if withdrawal_reason_code is None:
                    return _err(
                        "INVALID_ARGUMENT",
                        "withdrawal_reason_code is required when withdrawing.",
                        "withdrawal_reason_code",
                    )
                if withdrawal_reason_code not in WITHDRAWAL_REASONS:
                    return _err(
                        "INVALID_ARGUMENT",
                        f"withdrawal_reason_code {withdrawal_reason_code!r} is not in the "
                        f"catalogue {WITHDRAWAL_REASONS}.",
                        "withdrawal_reason_code",
                    )
                try:
                    withdrawn_instant = _parse_instant(withdrawn_at, "withdrawn_at")
                except ValueError as exc:
                    return _err("INVALID_ARGUMENT", str(exc), "withdrawn_at")
                if withdrawn_instant < submitted:
                    return _err(
                        "INVALID_ARGUMENT",
                        f"withdrawn_at {withdrawn_at!r} is earlier than submitted_at "
                        f"{_fmt(submitted)!r}.",
                        "withdrawn_at",
                    )
                if withdrawn_instant > now:
                    return _err(
                        "INVALID_ARGUMENT",
                        f"withdrawn_at {withdrawn_at!r} is later than the current instant "
                        f"{self._now_text()}.",
                        "withdrawn_at",
                    )
                final_withdrawn_at = _fmt(withdrawn_instant)
                final_reason = withdrawal_reason_code
                newly_withdrawn = True

        record = RunRequestHandoff(
            run_request_reference=run_request_reference,
            configuration_hash=configuration_hash,
            config_hash_algorithm=config_hash_algorithm,
            dataset_revision_reference=dataset_revision_reference,
            dataset_checksum=dataset_checksum,
            model_revision_reference=model_revision_reference,
            requested_queue=requested_queue,
            requested_gpus=requested_gpus,
            requested_workers=requested_workers,
            requested_wallclock_minutes=requested_wallclock_minutes,
            campaign=campaign,
            expected_artifacts=list(expected_artifacts),
            metrics=parsed_metrics,
            submitted_at=_fmt(submitted),
            run_request_state=final_state,
            withdrawn_at=final_withdrawn_at,
            withdrawal_reason_code=final_reason,
            job_reference=existing.job_reference if existing is not None else None,
            observed_at=self._now_text(),
        )
        self.config.handoffs[run_request_reference] = record
        if newly_withdrawn:
            self._append_event(
                "handoff_withdrawn",
                run_request_reference,
                job_reference=record.job_reference,
                reason_code=final_reason,
                note=note,
            )
        else:
            self._append_event(
                "handoff_recorded",
                run_request_reference,
                job_reference=record.job_reference,
                note=note,
            )
        return self._handoff_payload(record)

    @tool
    def list_run_request_handoffs(
        self,
        run_request_state: Optional[Literal["submitted", "withdrawn"]] = None,
        scheduled: Optional[bool] = None,
        requested_queue: Optional[str] = None,
        campaign: Optional[str] = None,
        submitted_from: Optional[str] = None,
        submitted_to: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List recorded run request handoffs as the operator's work queue.

        Args:
            run_request_state: Optional filter, "submitted" or "withdrawn".
            scheduled: true for references that already have a job, false for those without.
            requested_queue: Optional filter on the queue code exactly as submitted.
            campaign: Optional filter on the campaign label.
            submitted_from: Optional inclusive lower bound on submitted_at (ISO-8601 UTC).
            submitted_to: Optional inclusive upper bound on submitted_at (ISO-8601 UTC).
            limit: Page size 1-100, defaults to 20.
            offset: Number of matching references to skip, defaults to 0.

        Returns:
            dict: items (reference, configuration hash, requested queue and shape, cited
            dataset revision/checksum, model revision, campaign, artifacts, state,
            submitted_at, observed_at, job_reference) plus total, limit, offset, has_more;
            newest submitted_at first.
        """
        try:
            limit, offset = self._paging(limit, offset)
        except ValueError as exc:
            return _err("INVALID_ARGUMENT", str(exc), "limit")
        if run_request_state is not None and run_request_state not in (
            "submitted",
            "withdrawn",
        ):
            return _err(
                "INVALID_ARGUMENT",
                'run_request_state must be "submitted" or "withdrawn".',
                "run_request_state",
            )
        if scheduled is not None and not isinstance(scheduled, bool):
            return _err("INVALID_ARGUMENT", "scheduled must be a boolean.", "scheduled")
        bounds = {}
        for name, value in (("submitted_from", submitted_from), ("submitted_to", submitted_to)):
            if value is None:
                continue
            try:
                bounds[name] = _parse_instant(value, name)
            except ValueError as exc:
                return _err("INVALID_ARGUMENT", str(exc), name)
        if (
            "submitted_from" in bounds
            and "submitted_to" in bounds
            and bounds["submitted_from"] > bounds["submitted_to"]
        ):
            return _err(
                "INVALID_ARGUMENT",
                "submitted_from must not be later than submitted_to.",
                "submitted_from",
            )
        rows = []
        for handoff in self.config.handoffs.values():
            if run_request_state is not None and handoff.run_request_state != run_request_state:
                continue
            has_job = handoff.job_reference is not None
            if scheduled is not None and has_job != scheduled:
                continue
            if requested_queue is not None and handoff.requested_queue != requested_queue:
                continue
            if campaign is not None and handoff.campaign != campaign:
                continue
            submitted = _parse_instant(handoff.submitted_at, "submitted_at")
            if "submitted_from" in bounds and submitted < bounds["submitted_from"]:
                continue
            if "submitted_to" in bounds and submitted > bounds["submitted_to"]:
                continue
            rows.append(handoff)
        rows.sort(
            key=lambda h: (
                _parse_instant(h.submitted_at, "submitted_at"),
                h.run_request_reference,
            ),
            reverse=True,
        )
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "items": [self._handoff_payload(h) for h in page],
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + limit < total,
        }

    # -- scheduling and execution ------------------------------------------

    def _derive_charge(self, started_at, ended_at, rate) -> tuple:
        if started_at is None or ended_at is None:
            return 0, 0.0, 0.0
        start = _parse_instant(started_at, "started_at")
        end = _parse_instant(ended_at, "ended_at")
        seconds = int((end - start).total_seconds())
        hours = _round_hours(seconds)
        cost = _round_usd(hours, Decimal(str(rate)))
        return seconds, float(hours), float(cost)

    def _materialize_log(self, run_request_reference: str, log_reference: str, lines: List[str]):
        captured_at = self._now_text()
        body = [line for line in lines]
        size = sum(len(line.encode("utf-8")) + 1 for line in body)
        self.config.logs[log_reference] = JobLogObject(
            log_reference=log_reference,
            run_request_reference=run_request_reference,
            size_bytes=size,
            line_count=len(body),
            lines=body,
            captured_at=captured_at,
            retention_state="available",
        )

    def _exec_lines(self, job: ScheduledJob, handoff: Optional[RunRequestHandoff]) -> List[str]:
        stamp = self._now_text()
        campaign = handoff.campaign if handoff is not None else "unknown"
        lines = [
            f"[{job.scheduled_at}] job {job.job_reference} admitted on queue {job.queue_code}",
            f"[{job.scheduled_at}] campaign={campaign} config_hash={job.configuration_hash}",
        ]
        if handoff is not None:
            lines.append(
                f"[{job.scheduled_at}] dataset={handoff.dataset_revision_reference} "
                f"model={handoff.model_revision_reference}"
            )
            lines.append(
                f"[{job.scheduled_at}] shape gpus={handoff.requested_gpus} "
                f"workers={handoff.requested_workers} wallclock={handoff.requested_wallclock_minutes}m"
            )
        if job.started_at is not None:
            lines.append(f"[{job.started_at}] execution started")
        if job.ended_at is not None:
            lines.append(
                f"[{job.ended_at}] execution ended status={job.status} exit_code={job.exit_code}"
            )
            lines.append(
                f"[{job.ended_at}] elapsed_seconds={job.elapsed_seconds} "
                f"compute_hours={job.compute_hours} compute_cost_usd={job.compute_cost_usd}"
            )
        lines.append(f"[{stamp}] log captured for run request {job.run_request_reference}")
        return lines

    def _scheduler_lines(self, job: ScheduledJob, detail: str) -> List[str]:
        return [
            f"[{job.scheduled_at}] scheduler: run request {job.run_request_reference}",
            f"[{job.scheduled_at}] scheduler: requested queue {job.queue_code}",
            f"[{self._now_text()}] scheduler: {detail}",
        ]

    @tool
    def schedule_job(self, run_request_reference: str, note: Optional[str] = None) -> dict:
        """Admit one submitted run request onto the queue its frozen configuration names.

        Hard refusals (nothing recorded): unknown reference, a job that already exists for
        the reference, or a withdrawn handoff. An unconfigured requested queue is also a
        hard refusal; a closed queue, an over-shape request or a fully occupied queue
        creates a terminal failed job carrying the admission reason code.

        Args:
            run_request_reference: Reference of the recorded handoff to schedule.
            note: Optional operator note stored on the appended event.

        Returns:
            dict: the full job record (job_reference, status, queue_code, priority, rate
            snapshot, scheduled_at, log_reference); status is queued when admitted or
            failed with failure_reason_code for an admission refusal.
        """
        if not isinstance(run_request_reference, str) or not run_request_reference.strip():
            return _err(
                "INVALID_ARGUMENT",
                "run_request_reference must be a non-blank string.",
                "run_request_reference",
            )
        handoff = self.config.handoffs.get(run_request_reference)
        if handoff is None:
            return _err(
                "NOT_FOUND",
                f"No run request handoff is recorded for {run_request_reference!r}.",
                "run_request_reference",
            )
        if self._job_for(run_request_reference) is not None:
            return _err(
                "JOB_ALREADY_EXISTS",
                "A job already exists for this run request reference; a retry requires a "
                "new run request reference.",
                "run_request_reference",
            )
        if handoff.run_request_state == "withdrawn":
            return _err(
                "HANDOFF_WITHDRAWN",
                f"Run request {run_request_reference!r} was withdrawn at "
                f"{handoff.withdrawn_at} and cannot be scheduled.",
                "run_request_reference",
            )
        queue = self.config.queues.get(handoff.requested_queue)
        if queue is None:
            return _err(
                "QUEUE_NOT_CONFIGURED",
                f"The handoff requests queue {handoff.requested_queue!r}, which is not "
                f"configured ({sorted(self.config.queues)}); the researcher must submit a "
                "corrected configuration.",
                "requested_queue",
            )

        refusal_reason = None
        if queue.state == "closed":
            refusal_reason = "QUEUE_CLOSED"
        elif (
            handoff.requested_gpus > queue.max_gpus_per_job
            or handoff.requested_workers > queue.max_workers_per_job
            or handoff.requested_wallclock_minutes > queue.max_wallclock_minutes
        ):
            refusal_reason = "QUEUE_SHAPE_UNSUPPORTED"
        else:
            queued, running = self._occupancy(queue.queue_code)
            if queued + running >= queue.max_concurrent_jobs:
                refusal_reason = "QUEUE_AT_CAPACITY"

        now_text = self._now_text()
        job_reference = self._next_job_reference()
        if refusal_reason is None:
            job = ScheduledJob(
                job_reference=job_reference,
                run_request_reference=run_request_reference,
                configuration_hash=handoff.configuration_hash,
                queue_code=queue.queue_code,
                priority=queue.priority,
                status="queued",
                scheduled_at=now_text,
                compute_rate_usd_per_hour=queue.compute_rate_usd_per_hour,
                log_reference=EXEC_LOG_TEMPLATE.format(ref=run_request_reference),
                created_at=now_text,
                updated_at=now_text,
            )
            self.config.jobs[job_reference] = job
            self.config.handoffs[run_request_reference] = handoff.model_copy(
                update={"job_reference": job_reference}
            )
            self._materialize_log(run_request_reference, job.log_reference, self._exec_lines(job, handoff))
            self._append_event(
                "scheduled",
                run_request_reference,
                job_reference=job_reference,
                note=note,
            )
            return self._job_payload(job)

        job = ScheduledJob(
            job_reference=job_reference,
            run_request_reference=run_request_reference,
            configuration_hash=handoff.configuration_hash,
            queue_code=queue.queue_code,
            priority=queue.priority,
            status="failed",
            scheduled_at=now_text,
            ended_at=now_text,
            elapsed_seconds=0,
            compute_hours=0.0,
            compute_rate_usd_per_hour=queue.compute_rate_usd_per_hour,
            compute_cost_usd=0.0,
            failure_reason_code=refusal_reason,
            log_reference=SCHED_LOG_TEMPLATE.format(ref=run_request_reference),
            created_at=now_text,
            updated_at=now_text,
        )
        self.config.jobs[job_reference] = job
        self.config.handoffs[run_request_reference] = handoff.model_copy(
            update={"job_reference": job_reference}
        )
        self._materialize_log(
            run_request_reference,
            job.log_reference,
            self._scheduler_lines(job, f"admission refused with reason {refusal_reason}"),
        )
        self._append_event(
            "admission_refused",
            run_request_reference,
            job_reference=job_reference,
            reason_code=refusal_reason,
            note=note,
        )
        return self._job_payload(job)

    @tool
    def start_job(
        self,
        run_request_reference: str,
        started_at: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Move a queued job to running and fix its start instant.

        Args:
            run_request_reference: Reference of the job to start, from list_jobs or read_job.
            started_at: Optional actual start instant (ISO-8601 UTC); must be at or after
                scheduled_at and not later than the current instant. Defaults to now.
            note: Optional operator note stored on the `started` event.

        Returns:
            dict: the updated job record with status running and started_at set; elapsed
            seconds and the USD charge stay pending until the outcome is recorded.
        """
        job = self._job_for(run_request_reference)
        if job is None:
            return _err(
                "NOT_FOUND",
                f"No job exists for run request reference {run_request_reference!r}.",
                "run_request_reference",
            )
        if job.status != "queued":
            return _err(
                "INVALID_STATUS_TRANSITION",
                f"Only a queued job can be started; this job is {job.status}.",
                "run_request_reference",
            )
        now = self._now()
        if started_at is None:
            start_instant = now
        else:
            try:
                start_instant = _parse_instant(started_at, "started_at")
            except ValueError as exc:
                return _err("INVALID_ARGUMENT", str(exc), "started_at")
        scheduled = _parse_instant(job.scheduled_at, "scheduled_at")
        if start_instant < scheduled:
            return _err(
                "INVALID_ARGUMENT",
                f"started_at {_fmt(start_instant)!r} is earlier than scheduled_at "
                f"{job.scheduled_at!r}.",
                "started_at",
            )
        if start_instant > now:
            return _err(
                "INVALID_ARGUMENT",
                f"started_at {_fmt(start_instant)!r} is later than the current instant "
                f"{self._now_text()}.",
                "started_at",
            )
        updated = job.model_copy(
            update={
                "status": "running",
                "started_at": _fmt(start_instant),
                "updated_at": self._now_text(),
            }
        )
        self.config.jobs[updated.job_reference] = updated
        handoff = self.config.handoffs.get(run_request_reference)
        self._materialize_log(
            run_request_reference, updated.log_reference, self._exec_lines(updated, handoff)
        )
        self._append_event(
            "started",
            run_request_reference,
            job_reference=updated.job_reference,
            note=note,
        )
        return self._job_payload(updated)

    @tool
    def record_job_outcome(
        self,
        run_request_reference: str,
        status: Literal["succeeded", "failed"],
        ended_at: str,
        exit_code: int,
        exit_signal: Optional[str] = None,
        failure_reason_code: Optional[str] = None,
        log_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record a running job's terminal status, exit facts and derived USD charge.

        Args:
            run_request_reference: Reference of the running job to close out.
            status: Terminal status, "succeeded" or "failed".
            ended_at: Actual end instant (ISO-8601 UTC); at or after started_at and not
                later than the current instant.
            exit_code: Process exit code reported for the run.
            exit_signal: Optional termination signal, e.g. "SIGKILL".
            failure_reason_code: Required when status is "failed": BACKOFF_LIMIT_EXCEEDED,
                DEADLINE_EXCEEDED, OOM_KILLED, NODE_FAILURE, TRAINING_GUARD_ABORT or
                IMAGE_PULL_FAILED. Must be omitted for "succeeded".
            log_reference: Log key for the execution; defaults to
                joblog://ridgeway/jobs/<run_request_reference>/attempt-1.log.
            note: Optional operator note stored on the appended event.

        Returns:
            dict: the updated job record with status, ended_at, elapsed_seconds,
            compute_hours, compute_rate_usd_per_hour and compute_cost_usd for that run.
        """
        job = self._job_for(run_request_reference)
        if job is None:
            return _err(
                "NOT_FOUND",
                f"No job exists for run request reference {run_request_reference!r}.",
                "run_request_reference",
            )
        if status not in TERMINAL_STATUSES:
            return _err(
                "INVALID_ARGUMENT",
                'status must be "succeeded" or "failed".',
                "status",
            )
        if job.status != "running":
            return _err(
                "INVALID_STATUS_TRANSITION",
                f"Only a running job can be closed out; this job is {job.status}.",
                "run_request_reference",
            )
        if not _is_int(exit_code):
            return _err("INVALID_ARGUMENT", "exit_code must be an integer.", "exit_code")
        if exit_signal is not None and not isinstance(exit_signal, str):
            return _err("INVALID_ARGUMENT", "exit_signal must be a string.", "exit_signal")
        try:
            end_instant = _parse_instant(ended_at, "ended_at")
        except ValueError as exc:
            return _err("INVALID_ARGUMENT", str(exc), "ended_at")
        now = self._now()
        if end_instant > now:
            return _err(
                "INVALID_ARGUMENT",
                f"ended_at {ended_at!r} is later than the current instant "
                f"{self._now_text()}.",
                "ended_at",
            )
        start_instant = _parse_instant(job.started_at, "started_at")
        if end_instant < start_instant:
            return _err(
                "INVALID_ARGUMENT",
                f"ended_at {_fmt(end_instant)!r} is earlier than started_at "
                f"{job.started_at!r}.",
                "ended_at",
            )
        if status == "failed":
            if failure_reason_code is None:
                return _err(
                    "INVALID_ARGUMENT",
                    "failure_reason_code is required when status is failed.",
                    "failure_reason_code",
                )
            if failure_reason_code not in RUNTIME_REASONS:
                return _err(
                    "INVALID_ARGUMENT",
                    f"failure_reason_code {failure_reason_code!r} is not a runtime reason; "
                    f"accepted values are {RUNTIME_REASONS}.",
                    "failure_reason_code",
                )
        elif failure_reason_code is not None:
            return _err(
                "INVALID_ARGUMENT",
                "failure_reason_code must be omitted when status is succeeded.",
                "failure_reason_code",
            )
        final_log = log_reference or EXEC_LOG_TEMPLATE.format(ref=run_request_reference)
        if not isinstance(final_log, str) or not final_log.strip():
            return _err(
                "INVALID_ARGUMENT", "log_reference must be a non-blank string.", "log_reference"
            )
        end_text = _fmt(end_instant)
        seconds, hours, cost = self._derive_charge(
            job.started_at, end_text, job.compute_rate_usd_per_hour
        )
        updated = job.model_copy(
            update={
                "status": status,
                "ended_at": end_text,
                "elapsed_seconds": seconds,
                "compute_hours": hours,
                "compute_cost_usd": cost,
                "exit_code": exit_code,
                "exit_signal": exit_signal,
                "failure_reason_code": failure_reason_code,
                "log_reference": final_log,
                "updated_at": self._now_text(),
            }
        )
        self.config.jobs[updated.job_reference] = updated
        handoff = self.config.handoffs.get(run_request_reference)
        self._materialize_log(run_request_reference, final_log, self._exec_lines(updated, handoff))
        self._append_event(
            status,
            run_request_reference,
            job_reference=updated.job_reference,
            reason_code=failure_reason_code,
            note=note,
        )
        return self._job_payload(updated)

    def _job_for(self, run_request_reference) -> Optional[ScheduledJob]:
        if not isinstance(run_request_reference, str):
            return None
        for job in self.config.jobs.values():
            if job.run_request_reference == run_request_reference:
                return job
        return None

    @tool
    def cancel_scheduled_job(
        self,
        run_request_reference: str,
        reason_code: Literal["QUEUE_TAKEN_DOWN", "DUPLICATE_SUBMISSION", "OPERATOR_HOLD"],
        note: Optional[str] = None,
    ) -> dict:
        """End a still-queued job before it starts, without spending compute.

        Args:
            run_request_reference: Reference of the queued job to cancel.
            reason_code: QUEUE_TAKEN_DOWN, DUPLICATE_SUBMISSION or OPERATOR_HOLD.
            note: Optional operator note stored on the `cancelled_before_start` event.

        Returns:
            dict: the updated job record with terminal status failed, failure_reason_code
            CANCELLED_BEFORE_START, zero hours and 0.0 USD; a running job must instead be
            closed out with record_job_outcome.
        """
        job = self._job_for(run_request_reference)
        if job is None:
            return _err(
                "NOT_FOUND",
                f"No job exists for run request reference {run_request_reference!r}.",
                "run_request_reference",
            )
        if reason_code not in CANCELLATION_REASONS:
            return _err(
                "INVALID_ARGUMENT",
                f"reason_code must be one of {CANCELLATION_REASONS}.",
                "reason_code",
            )
        if job.status != "queued":
            return _err(
                "INVALID_STATUS_TRANSITION",
                "Only a queued job can be cancelled before start; record an outcome for a "
                f"running job. This job is {job.status}.",
                "run_request_reference",
            )
        now_text = self._now_text()
        updated = job.model_copy(
            update={
                "status": "failed",
                "failure_reason_code": "CANCELLED_BEFORE_START",
                "ended_at": now_text,
                "elapsed_seconds": 0,
                "compute_hours": 0.0,
                "compute_cost_usd": 0.0,
                "exit_code": None,
                "exit_signal": None,
                "log_reference": SCHED_LOG_TEMPLATE.format(ref=run_request_reference),
                "updated_at": now_text,
            }
        )
        self.config.jobs[updated.job_reference] = updated
        self._materialize_log(
            run_request_reference,
            updated.log_reference,
            self._scheduler_lines(updated, f"cancelled before start with reason {reason_code}"),
        )
        self._append_event(
            "cancelled_before_start",
            run_request_reference,
            job_reference=updated.job_reference,
            reason_code=reason_code,
            note=note,
        )
        return self._job_payload(updated)

    @tool
    def record_job_outcome_note(
        self,
        run_request_reference: str,
        annotation_code: Literal[
            "RERUN_REQUIRED", "EXPECTED_FAILURE", "GUARD_REVIEWED", "QUEUE_ISSUE_CONFIRMED"
        ],
        note: str,
    ) -> dict:
        """Attach the operator's annotation to a terminal job.

        The annotation never changes status, exit facts, instants, compute hours, the rate
        snapshot, the USD charge or the log reference; a later call replaces it and the
        earlier one stays readable in the event trail.

        Args:
            run_request_reference: Reference of the terminal job to annotate.
            annotation_code: RERUN_REQUIRED, EXPECTED_FAILURE, GUARD_REVIEWED or
                QUEUE_ISSUE_CONFIRMED.
            note: Operator note explaining the decision.

        Returns:
            dict: the updated job record with outcome_annotation {code, note, recorded_at}
            and its unchanged terminal facts.
        """
        job = self._job_for(run_request_reference)
        if job is None:
            return _err(
                "NOT_FOUND",
                f"No job exists for run request reference {run_request_reference!r}.",
                "run_request_reference",
            )
        if annotation_code not in ANNOTATION_CODES:
            return _err(
                "INVALID_ARGUMENT",
                f"annotation_code must be one of {ANNOTATION_CODES}.",
                "annotation_code",
            )
        if not isinstance(note, str) or not note.strip():
            return _err("INVALID_ARGUMENT", "note must be a non-blank string.", "note")
        if job.status not in TERMINAL_STATUSES:
            return _err(
                "INVALID_STATUS_TRANSITION",
                "Only a terminal job can be annotated; this job is "
                f"{job.status}.",
                "run_request_reference",
            )
        now_text = self._now_text()
        annotation = OutcomeAnnotation(code=annotation_code, note=note, recorded_at=now_text)
        updated = job.model_copy(
            update={"outcome_annotation": annotation, "updated_at": now_text}
        )
        self.config.jobs[updated.job_reference] = updated
        self._append_event(
            "outcome_note_recorded",
            run_request_reference,
            job_reference=updated.job_reference,
            reason_code=annotation_code,
            note=note,
        )
        return self._job_payload(updated)

    @tool
    def correct_job_record(
        self,
        run_request_reference: str,
        correction_reason_code: Literal[
            "WRONG_EXIT_CODE",
            "WRONG_LOG_REFERENCE",
            "WRONG_TIMESTAMPS",
            "WRONG_FAILURE_REASON",
            "WRONG_TERMINAL_STATUS",
        ],
        status: Optional[Literal["succeeded", "failed"]] = None,
        exit_code: Optional[int] = None,
        exit_signal: Optional[str] = "__unset__",
        log_reference: Optional[str] = None,
        started_at: Optional[str] = None,
        ended_at: Optional[str] = None,
        failure_reason_code: Optional[str] = "__unset__",
        note: Optional[str] = None,
    ) -> dict:
        """Repair a wrongly recorded fact on a terminal job, append-only.

        Only the supplied fields change; the rate snapshot is never touched and elapsed
        seconds, compute hours and the USD charge are recomputed from the resulting
        instants. The previous values stay readable in the `corrected` event.

        Args:
            run_request_reference: Reference of the terminal job to correct.
            correction_reason_code: WRONG_EXIT_CODE, WRONG_LOG_REFERENCE, WRONG_TIMESTAMPS,
                WRONG_FAILURE_REASON or WRONG_TERMINAL_STATUS.
            status: Corrected terminal status, "succeeded" or "failed".
            exit_code: Corrected exit code.
            exit_signal: Corrected exit signal; omit to leave unchanged, pass null to clear.
            log_reference: Corrected log key; the earlier log stays readable.
            started_at: Corrected start instant (ISO-8601 UTC), at or after scheduled_at.
            ended_at: Corrected end instant (ISO-8601 UTC), at or after started_at.
            failure_reason_code: Corrected failure reason from the closed catalogue; omit to
                leave unchanged, pass null to clear when correcting to succeeded.
            note: Optional operator note stored on the `corrected` event.

        Returns:
            dict: the corrected job record with status_correction_count incremented and the
            recomputed elapsed_seconds, compute_hours and compute_cost_usd.
        """
        job = self._job_for(run_request_reference)
        if job is None:
            return _err(
                "NOT_FOUND",
                f"No job exists for run request reference {run_request_reference!r}.",
                "run_request_reference",
            )
        if job.status not in TERMINAL_STATUSES:
            return _err(
                "INVALID_STATUS_TRANSITION",
                "Only a terminal job can be corrected; this job is "
                f"{job.status}.",
                "run_request_reference",
            )
        if correction_reason_code not in CORRECTION_REASONS:
            return _err(
                "INVALID_ARGUMENT",
                f"correction_reason_code must be one of {CORRECTION_REASONS}.",
                "correction_reason_code",
            )
        supplied = any(
            value is not None and value != "__unset__"
            for value in (
                status,
                exit_code,
                exit_signal,
                log_reference,
                started_at,
                ended_at,
                failure_reason_code,
            )
        )
        if not supplied:
            return _err(
                "INVALID_ARGUMENT",
                "Provide at least one of status, exit_code, exit_signal, log_reference, "
                "started_at, ended_at or failure_reason_code.",
                None,
            )
        now = self._now()
        changes: List[ChangedField] = []
        updates: dict = {}

        if status is not None:
            if status not in TERMINAL_STATUSES:
                return _err(
                    "INVALID_ARGUMENT",
                    'status must be "succeeded" or "failed".',
                    "status",
                )
            if status != job.status:
                changes.append(
                    ChangedField(field="status", previous=job.status, new=status)
                )
            updates["status"] = status
        new_status = updates.get("status", job.status)

        if exit_code is not None:
            if not _is_int(exit_code):
                return _err("INVALID_ARGUMENT", "exit_code must be an integer.", "exit_code")
            if exit_code != job.exit_code:
                changes.append(
                    ChangedField(field="exit_code", previous=job.exit_code, new=exit_code)
                )
            updates["exit_code"] = exit_code

        if exit_signal != "__unset__":
            if exit_signal is not None and not isinstance(exit_signal, str):
                return _err(
                    "INVALID_ARGUMENT", "exit_signal must be a string or null.", "exit_signal"
                )
            if exit_signal != job.exit_signal:
                changes.append(
                    ChangedField(field="exit_signal", previous=job.exit_signal, new=exit_signal)
                )
            updates["exit_signal"] = exit_signal

        if log_reference is not None:
            if not isinstance(log_reference, str) or not log_reference.strip():
                return _err(
                    "INVALID_ARGUMENT",
                    "log_reference must be a non-blank string.",
                    "log_reference",
                )
            if log_reference != job.log_reference:
                changes.append(
                    ChangedField(
                        field="log_reference", previous=job.log_reference, new=log_reference
                    )
                )
            updates["log_reference"] = log_reference

        scheduled = _parse_instant(job.scheduled_at, "scheduled_at")
        new_start = job.started_at
        if started_at is not None:
            try:
                start_instant = _parse_instant(started_at, "started_at")
            except ValueError as exc:
                return _err("INVALID_ARGUMENT", str(exc), "started_at")
            if start_instant < scheduled:
                return _err(
                    "INVALID_ARGUMENT",
                    f"started_at {_fmt(start_instant)!r} is earlier than scheduled_at "
                    f"{job.scheduled_at!r}.",
                    "started_at",
                )
            if start_instant > now:
                return _err(
                    "INVALID_ARGUMENT",
                    f"started_at {_fmt(start_instant)!r} is later than the current instant "
                    f"{self._now_text()}.",
                    "started_at",
                )
            new_start = _fmt(start_instant)
            if new_start != job.started_at:
                changes.append(
                    ChangedField(field="started_at", previous=job.started_at, new=new_start)
                )
            updates["started_at"] = new_start

        new_end = job.ended_at
        if ended_at is not None:
            try:
                end_instant = _parse_instant(ended_at, "ended_at")
            except ValueError as exc:
                return _err("INVALID_ARGUMENT", str(exc), "ended_at")
            if end_instant > now:
                return _err(
                    "INVALID_ARGUMENT",
                    f"ended_at {_fmt(end_instant)!r} is later than the current instant "
                    f"{self._now_text()}.",
                    "ended_at",
                )
            new_end = _fmt(end_instant)
            if new_end != job.ended_at:
                changes.append(
                    ChangedField(field="ended_at", previous=job.ended_at, new=new_end)
                )
            updates["ended_at"] = new_end

        if new_end is None:
            return _err(
                "INVALID_ARGUMENT",
                "A terminal job needs an ended_at instant.",
                "ended_at",
            )
        if new_start is not None and _parse_instant(new_end, "ended_at") < _parse_instant(
            new_start, "started_at"
        ):
            return _err(
                "INVALID_ARGUMENT",
                f"ended_at {new_end!r} is earlier than started_at {new_start!r}.",
                "ended_at",
            )

        new_reason = job.failure_reason_code
        if failure_reason_code != "__unset__":
            if failure_reason_code is not None:
                if failure_reason_code not in ALL_FAILURE_REASONS:
                    return _err(
                        "INVALID_ARGUMENT",
                        f"failure_reason_code {failure_reason_code!r} is not in the catalogue "
                        f"{ALL_FAILURE_REASONS}.",
                        "failure_reason_code",
                    )
            if failure_reason_code != job.failure_reason_code:
                changes.append(
                    ChangedField(
                        field="failure_reason_code",
                        previous=job.failure_reason_code,
                        new=failure_reason_code,
                    )
                )
            new_reason = failure_reason_code
            updates["failure_reason_code"] = failure_reason_code

        new_signal = updates.get("exit_signal", job.exit_signal)
        if new_status == "failed" and new_reason is None:
            return _err(
                "INVALID_ARGUMENT",
                "A failed job must keep a failure_reason_code.",
                "failure_reason_code",
            )
        if new_status == "succeeded" and new_reason is not None:
            return _err(
                "INVALID_ARGUMENT",
                "A succeeded job must not carry a failure_reason_code; pass null to clear it.",
                "failure_reason_code",
            )
        if new_status == "succeeded" and new_signal is not None:
            return _err(
                "INVALID_ARGUMENT",
                "A succeeded job must not carry an exit_signal; pass null to clear it.",
                "exit_signal",
            )

        seconds, hours, cost = self._derive_charge(
            new_start, new_end, job.compute_rate_usd_per_hour
        )
        updates.update(
            {
                "elapsed_seconds": seconds,
                "compute_hours": hours,
                "compute_cost_usd": cost,
                "status_correction_count": job.status_correction_count + 1,
                "updated_at": self._now_text(),
            }
        )
        updated = ScheduledJob.model_validate({**job.model_dump(), **updates})
        self.config.jobs[updated.job_reference] = updated
        handoff = self.config.handoffs.get(run_request_reference)
        self._materialize_log(
            run_request_reference, updated.log_reference, self._exec_lines(updated, handoff)
        )
        self._append_event(
            "corrected",
            run_request_reference,
            job_reference=updated.job_reference,
            reason_code=correction_reason_code,
            note=note,
            changed_fields=changes,
        )
        return self._job_payload(updated)

    @tool
    def read_job(self, run_request_reference: str) -> dict:
        """Full readback of one job plus the frozen configuration it was scheduled from.

        Args:
            run_request_reference: Reference to read, from list_jobs, list_run_request_handoffs
                or any earlier job response.

        Returns:
            dict: the complete job record (status, instants, exit facts, failure reason, log
            reference, compute hours/rate/cost, outcome_annotation, correction count) with a
            `handoff` summary of the cited configuration and log_object metadata.
        """
        job = self._job_for(run_request_reference)
        if job is None:
            return _err(
                "NOT_FOUND",
                f"No job exists for this run request reference.",
                "run_request_reference",
            )
        payload = self._job_payload(job)
        handoff = self.config.handoffs.get(job.run_request_reference)
        payload["handoff"] = self._handoff_summary(handoff) if handoff is not None else None
        log_object = self.config.logs.get(job.log_reference)
        payload["log_object"] = (
            {
                "size_bytes": log_object.size_bytes,
                "line_count": log_object.line_count,
                "retention_state": log_object.retention_state,
            }
            if log_object is not None
            else None
        )
        return payload

    @tool
    def list_jobs(
        self,
        status: Optional[Literal["queued", "running", "succeeded", "failed"]] = None,
        queue_code: Optional[str] = None,
        campaign: Optional[str] = None,
        scheduled_from: Optional[str] = None,
        scheduled_to: Optional[str] = None,
        ended_from: Optional[str] = None,
        ended_to: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """The floor view of scheduled jobs, including admission refusals and cancellations.

        Args:
            status: Optional filter: "queued", "running", "succeeded" or "failed".
            queue_code: Optional filter on the job's queue code.
            campaign: Optional filter on the campaign of the job's run request.
            scheduled_from: Optional inclusive lower bound on scheduled_at (ISO-8601 UTC).
            scheduled_to: Optional inclusive upper bound on scheduled_at (ISO-8601 UTC).
            ended_from: Optional inclusive lower bound on ended_at; jobs without an end
                instant are excluded when this filter is given.
            ended_to: Optional inclusive upper bound on ended_at; jobs without an end instant
                are excluded when this filter is given.
            limit: Page size 1-100, defaults to 20.
            offset: Number of matching jobs to skip, defaults to 0.

        Returns:
            dict: items (job_reference, run_request_reference, queue_code, status, priority,
            instants, compute_hours, compute_cost_usd, exit_code, failure_reason_code,
            log_reference, outcome_annotation) plus total, limit, offset, has_more; newest
            scheduled_at first.
        """
        try:
            limit, offset = self._paging(limit, offset)
        except ValueError as exc:
            return _err("INVALID_ARGUMENT", str(exc), "limit")
        if status is not None and status not in JOB_STATUSES:
            return _err(
                "INVALID_ARGUMENT",
                f"status must be one of {JOB_STATUSES}.",
                "status",
            )
        bounds = {}
        for name, value in (
            ("scheduled_from", scheduled_from),
            ("scheduled_to", scheduled_to),
            ("ended_from", ended_from),
            ("ended_to", ended_to),
        ):
            if value is None:
                continue
            try:
                bounds[name] = _parse_instant(value, name)
            except ValueError as exc:
                return _err("INVALID_ARGUMENT", str(exc), name)
        for low, high in (("scheduled_from", "scheduled_to"), ("ended_from", "ended_to")):
            if low in bounds and high in bounds and bounds[low] > bounds[high]:
                return _err(
                    "INVALID_ARGUMENT",
                    f"{low} must not be later than {high}.",
                    low,
                )
        rows = []
        for job in self.config.jobs.values():
            if status is not None and job.status != status:
                continue
            if queue_code is not None and job.queue_code != queue_code:
                continue
            if campaign is not None:
                handoff = self.config.handoffs.get(job.run_request_reference)
                if handoff is None or handoff.campaign != campaign:
                    continue
            scheduled = _parse_instant(job.scheduled_at, "scheduled_at")
            if "scheduled_from" in bounds and scheduled < bounds["scheduled_from"]:
                continue
            if "scheduled_to" in bounds and scheduled > bounds["scheduled_to"]:
                continue
            if "ended_from" in bounds or "ended_to" in bounds:
                if job.ended_at is None:
                    continue
                ended = _parse_instant(job.ended_at, "ended_at")
                if "ended_from" in bounds and ended < bounds["ended_from"]:
                    continue
                if "ended_to" in bounds and ended > bounds["ended_to"]:
                    continue
            rows.append(job)
        rows.sort(
            key=lambda j: (_parse_instant(j.scheduled_at, "scheduled_at"), j.job_reference),
            reverse=True,
        )
        total = len(rows)
        page = rows[offset : offset + limit]
        items = []
        for job in page:
            items.append(
                {
                    "job_reference": job.job_reference,
                    "run_request_reference": job.run_request_reference,
                    "queue_code": job.queue_code,
                    "status": job.status,
                    "priority": job.priority,
                    "scheduled_at": job.scheduled_at,
                    "started_at": job.started_at,
                    "ended_at": job.ended_at,
                    "compute_hours": job.compute_hours,
                    "compute_cost_usd": job.compute_cost_usd,
                    "exit_code": job.exit_code,
                    "failure_reason_code": job.failure_reason_code,
                    "log_reference": job.log_reference,
                    "outcome_annotation": (
                        {
                            "code": job.outcome_annotation.code,
                            "note": job.outcome_annotation.note,
                            "recorded_at": job.outcome_annotation.recorded_at,
                        }
                        if job.outcome_annotation is not None
                        else None
                    ),
                }
            )
        return {
            "items": items,
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + limit < total,
        }

    @tool
    def list_job_events(
        self,
        run_request_reference: Optional[str] = None,
        job_reference: Optional[str] = None,
        event_type: Optional[str] = None,
        from_instant: Optional[str] = None,
        to_instant: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Show the append-only event trail for a run request or a job.

        Args:
            run_request_reference: Run request whose events to list; supply this or
                job_reference.
            job_reference: Job whose events to list; supply this or run_request_reference.
            event_type: Optional filter on the event type, e.g. "corrected".
            from_instant: Optional inclusive lower bound on the event instant (ISO-8601 UTC).
            to_instant: Optional inclusive upper bound on the event instant (ISO-8601 UTC).
            limit: Page size 1-100, defaults to 20.
            offset: Number of matching events to skip, defaults to 0.

        Returns:
            dict: items (event_id, event_type, run_request_reference, job_reference, at,
            reason_code, note, changed_fields with previous and new values) plus total,
            limit, offset, has_more; oldest first.
        """
        if (run_request_reference is None) == (job_reference is None):
            return _err(
                "INVALID_ARGUMENT",
                "Supply exactly one of run_request_reference or job_reference.",
                None,
            )
        try:
            limit, offset = self._paging(limit, offset)
        except ValueError as exc:
            return _err("INVALID_ARGUMENT", str(exc), "limit")
        if event_type is not None and event_type not in EVENT_TYPES:
            return _err(
                "INVALID_ARGUMENT",
                f"event_type must be one of {EVENT_TYPES}.",
                "event_type",
            )
        bounds = {}
        for name, value in (("from_instant", from_instant), ("to_instant", to_instant)):
            if value is None:
                continue
            try:
                bounds[name] = _parse_instant(value, name)
            except ValueError as exc:
                return _err("INVALID_ARGUMENT", str(exc), name)
        if (
            "from_instant" in bounds
            and "to_instant" in bounds
            and bounds["from_instant"] > bounds["to_instant"]
        ):
            return _err(
                "INVALID_ARGUMENT",
                "from_instant must not be later than to_instant.",
                "from_instant",
            )
        rows = []
        for event in self.config.events.values():
            if run_request_reference is not None:
                if event.run_request_reference != run_request_reference:
                    continue
            elif event.job_reference != job_reference:
                continue
            if event_type is not None and event.event_type != event_type:
                continue
            at = _parse_instant(event.at, "at")
            if "from_instant" in bounds and at < bounds["from_instant"]:
                continue
            if "to_instant" in bounds and at > bounds["to_instant"]:
                continue
            rows.append(event)
        rows.sort(key=lambda e: (_parse_instant(e.at, "at"), e.event_id))
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "items": [self._event_payload(e) for e in page],
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + limit < total,
        }

    @tool
    def read_job_log(self, run_request_reference: str, max_lines: Optional[int] = None) -> dict:
        """Resolve a job's log reference to its captured log object.

        Args:
            run_request_reference: Reference whose job log to read.
            max_lines: Maximum trailing lines to return when the object is servable, 1-2000;
                defaults to 200.

        Returns:
            dict: log_reference, size_bytes, line_count, captured_at, retention_state and,
            when the object is at or below 65536 bytes, the trailing lines with inline true;
            larger objects return metadata and the reference only.
        """
        if max_lines is None:
            max_lines = 200
        if not _is_int(max_lines) or max_lines < 1 or max_lines > 2000:
            return _err(
                "INVALID_ARGUMENT",
                "max_lines must be an integer between 1 and 2000.",
                "max_lines",
            )
        job = self._job_for(run_request_reference)
        if job is None:
            return _err(
                "NOT_FOUND",
                "No log object exists for this run request reference.",
                "run_request_reference",
            )
        log_object = self.config.logs.get(job.log_reference)
        if log_object is None:
            return _err(
                "NOT_FOUND",
                "No log object exists for this run request reference.",
                "run_request_reference",
            )
        servable = log_object.size_bytes <= INLINE_LOG_MAX_BYTES
        lines = log_object.lines[-max_lines:] if servable else []
        return {
            "run_request_reference": job.run_request_reference,
            "log_reference": log_object.log_reference,
            "size_bytes": log_object.size_bytes,
            "line_count": log_object.line_count,
            "captured_at": log_object.captured_at,
            "retention_state": log_object.retention_state,
            "inline": servable,
            "max_lines": max_lines,
            "lines": lines,
            "too_large_to_serve_inline": not servable,
        }

    # -- serving deployments ------------------------------------------------ 

    @tool
    def register_serving_deployment(
        self,
        deployment_code: str,
        name: str,
        model_revision_reference: str,
        image_reference: str,
        desired_replicas: int,
        endpoint_url: Optional[str] = None,
    ) -> dict:
        """Register a serving deployment as configured workload, independent of any job.

        Args:
            deployment_code: Unique operator-chosen code for the deployment.
            name: Human name of the deployment.
            model_revision_reference: Model revision the deployment serves, cited verbatim.
            image_reference: Container image reference.
            desired_replicas: Wanted replica count, 0 or more; 0 yields NotReady.
            endpoint_url: Optional serving endpoint URL, may be recorded later.

        Returns:
            dict: the new deployment in NotReady at observed_generation 1 with zero ready and
            available replicas; record status with record_serving_deployment_status.
        """
        if not isinstance(deployment_code, str) or not deployment_code.strip():
            return _err(
                "INVALID_ARGUMENT",
                "deployment_code must be a non-blank string.",
                "deployment_code",
            )
        if deployment_code in self.config.deployments:
            return _err(
                "DEPLOYMENT_EXISTS",
                "A deployment with this code already exists.",
                "deployment_code",
            )
        if not isinstance(name, str) or not name.strip():
            return _err("INVALID_ARGUMENT", "name must be a non-blank string.", "name")
        if not isinstance(image_reference, str) or not image_reference.strip():
            return _err(
                "INVALID_ARGUMENT",
                "image_reference must be a non-blank string.",
                "image_reference",
            )
        if not isinstance(model_revision_reference, str):
            return _err(
                "INVALID_ARGUMENT",
                "model_revision_reference must be a string.",
                "model_revision_reference",
            )
        if not _is_int(desired_replicas) or desired_replicas < 0:
            return _err(
                "INVALID_ARGUMENT",
                "desired_replicas must be an integer of 0 or more.",
                "desired_replicas",
            )
        if endpoint_url is not None and not isinstance(endpoint_url, str):
            return _err(
                "INVALID_ARGUMENT", "endpoint_url must be a string or null.", "endpoint_url"
            )
        now_text = self._now_text()
        deployment = ServingDeployment(
            deployment_code=deployment_code,
            name=name,
            model_revision_reference=model_revision_reference,
            image_reference=image_reference,
            desired_replicas=desired_replicas,
            ready_replicas=0,
            available_replicas=0,
            endpoint_url=endpoint_url,
            observed_generation=1,
            conditions=[],
            condition_history=[],
            derived_status="NotReady",
            created_at=now_text,
            updated_at=now_text,
        )
        self.config.deployments[deployment_code] = deployment
        return self._deployment_payload(deployment)

    @tool
    def record_serving_deployment_status(
        self,
        deployment_code: str,
        ready_replicas: int,
        available_replicas: int,
        observed_generation: int,
        conditions: List[Dict[str, str]],
        desired_replicas: Optional[int] = None,
        endpoint_url: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record an observed serving status for a registered deployment.

        Args:
            deployment_code: Deployment to update, from register_serving_deployment or
                list_serving_deployments.
            ready_replicas: Observed ready replicas, not greater than desired_replicas.
            available_replicas: Observed available replicas, not greater than ready_replicas.
            observed_generation: Spec generation this status observed; must not be lower than
                the stored value.
            conditions: Current conditions as objects {type: "Available"|"Progressing",
                status: "True"|"False"|"Unknown", reason: string, message: string}.
            desired_replicas: Optional new desired replica count, 0 or more.
            endpoint_url: Optional endpoint URL to record or update.
            note: Optional operator note stored on the serving_status_recorded event.

        Returns:
            dict: the deployment with its replica counts, current conditions,
            observed_generation and derived_status (Available, Progressing or NotReady).
        """
        deployment = self.config.deployments.get(deployment_code) if isinstance(
            deployment_code, str
        ) else None
        if deployment is None:
            return _err(
                "NOT_FOUND",
                "No serving deployment exists with this code.",
                "deployment_code",
            )
        for name, value in (
            ("ready_replicas", ready_replicas),
            ("available_replicas", available_replicas),
        ):
            if not _is_int(value) or value < 0:
                return _err(
                    "INVALID_ARGUMENT",
                    f"{name} must be an integer of 0 or more.",
                    name,
                )
        if not _is_int(observed_generation) or observed_generation < 0:
            return _err(
                "INVALID_ARGUMENT",
                "observed_generation must be an integer of 0 or more.",
                "observed_generation",
            )
        if desired_replicas is not None and (
            not _is_int(desired_replicas) or desired_replicas < 0
        ):
            return _err(
                "INVALID_ARGUMENT",
                "desired_replicas must be an integer of 0 or more.",
                "desired_replicas",
            )
        if endpoint_url is not None and not isinstance(endpoint_url, str):
            return _err(
                "INVALID_ARGUMENT", "endpoint_url must be a string or null.", "endpoint_url"
            )
        final_desired = (
            deployment.desired_replicas if desired_replicas is None else desired_replicas
        )
        if ready_replicas > final_desired:
            return _err(
                "INVALID_ARGUMENT",
                f"ready_replicas {ready_replicas} must not exceed desired_replicas "
                f"{final_desired}.",
                "ready_replicas",
            )
        if available_replicas > ready_replicas:
            return _err(
                "INVALID_ARGUMENT",
                f"available_replicas {available_replicas} must not exceed ready_replicas "
                f"{ready_replicas}.",
                "available_replicas",
            )
        if observed_generation < deployment.observed_generation:
            return _err(
                "STALE_OBSERVATION",
                f"observed_generation must not be lower than the stored generation "
                f"{deployment.observed_generation}.",
                "observed_generation",
            )
        if not isinstance(conditions, list):
            return _err(
                "INVALID_ARGUMENT",
                "conditions must be a list of condition objects.",
                "conditions",
            )
        now_text = self._now_text()
        parsed: List[DeploymentCondition] = []
        for index, entry in enumerate(conditions):
            if not isinstance(entry, dict):
                return _err(
                    "INVALID_ARGUMENT",
                    f"conditions[{index}] must be an object.",
                    "conditions",
                )
            ctype = entry.get("type")
            cstatus = entry.get("status")
            if ctype not in ("Available", "Progressing"):
                return _err(
                    "INVALID_ARGUMENT",
                    f"conditions[{index}].type must be Available or Progressing.",
                    "conditions",
                )
            if cstatus not in ("True", "False", "Unknown"):
                return _err(
                    "INVALID_ARGUMENT",
                    f"conditions[{index}].status must be True, False or Unknown.",
                    "conditions",
                )
            reason = entry.get("reason", "")
            message = entry.get("message", "")
            if not isinstance(reason, str) or not isinstance(message, str):
                return _err(
                    "INVALID_ARGUMENT",
                    f"conditions[{index}] requires string reason and message.",
                    "conditions",
                )
            previous = next(
                (c for c in deployment.conditions if c.type == ctype), None
            )
            transition = (
                previous.last_transition_at
                if previous is not None and previous.status == cstatus
                else now_text
            )
            parsed.append(
                DeploymentCondition(
                    type=ctype,
                    status=cstatus,
                    reason=reason,
                    message=message,
                    last_transition_at=transition,
                )
            )
        candidate = ServingDeployment.model_validate(
            {
                **deployment.model_dump(),
                "desired_replicas": final_desired,
                "ready_replicas": ready_replicas,
                "available_replicas": available_replicas,
                "observed_generation": observed_generation,
                "endpoint_url": deployment.endpoint_url if endpoint_url is None else endpoint_url,
                "conditions": [c.model_dump() for c in parsed],
                "updated_at": now_text,
            }
        )
        derived = self._derive_deployment_status(candidate)
        updated = ServingDeployment.model_validate(
            {**candidate.model_dump(), "derived_status": derived}
        )
        updated.condition_history.append(
            ConditionSnapshot(
                observed_generation=observed_generation,
                recorded_at=now_text,
                conditions=list(updated.conditions),
            )
        )
        self.config.deployments[deployment_code] = updated
        self._append_event(
            "serving_status_recorded",
            None,
            job_reference=None,
            reason_code=derived,
            note=note,
        )
        return self._deployment_payload(updated)

    @tool
    def list_serving_deployments(
        self,
        derived_status: Optional[Literal["Available", "Progressing", "NotReady"]] = None,
        model_revision_reference: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List serving deployments by derived status or cited model revision.

        Args:
            derived_status: Optional filter: "Available", "Progressing" or "NotReady".
            model_revision_reference: Optional filter on the cited model revision reference.
            limit: Page size 1-100, defaults to 20.
            offset: Number of matching deployments to skip, defaults to 0.

        Returns:
            dict: items (deployment_code, name, model revision, image, replica counts,
            endpoint_url, observed_generation, derived_status, updated_at) plus total, limit,
            offset, has_more; newest updated_at first.
        """
        try:
            limit, offset = self._paging(limit, offset)
        except ValueError as exc:
            return _err("INVALID_ARGUMENT", str(exc), "limit")
        if derived_status is not None and derived_status not in (
            "Available",
            "Progressing",
            "NotReady",
        ):
            return _err(
                "INVALID_ARGUMENT",
                "derived_status must be Available, Progressing or NotReady.",
                "derived_status",
            )
        rows = []
        for deployment in self.config.deployments.values():
            if derived_status is not None and deployment.derived_status != derived_status:
                continue
            if (
                model_revision_reference is not None
                and deployment.model_revision_reference != model_revision_reference
            ):
                continue
            rows.append(deployment)
        rows.sort(key=lambda d: (d.updated_at, d.deployment_code), reverse=True)
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "items": [self._deployment_summary(d) for d in page],
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + limit < total,
        }

    @tool
    def read_serving_deployment(self, deployment_code: str) -> dict:
        """Full readback of one serving deployment including its condition history.

        Args:
            deployment_code: Deployment to read, from list_serving_deployments or
                register_serving_deployment.

        Returns:
            dict: the deployment record with current conditions plus condition_history, an
            array of {observed_generation, recorded_at, conditions[]} snapshots.
        """
        deployment = self.config.deployments.get(deployment_code) if isinstance(
            deployment_code, str
        ) else None
        if deployment is None:
            return _err(
                "NOT_FOUND",
                "No serving deployment exists with this code.",
                "deployment_code",
            )
        payload = self._deployment_payload(deployment)
        payload["condition_history"] = [
            {
                "observed_generation": snapshot.observed_generation,
                "recorded_at": snapshot.recorded_at,
                "conditions": [c.model_dump() for c in snapshot.conditions],
            }
            for snapshot in deployment.condition_history
        ]
        return payload


TOOL_CLASS = JobFloor
