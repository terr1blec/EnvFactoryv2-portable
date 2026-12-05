"""RunDesk — Ridgeway Model Lab's researcher desk for reproducible experiment runs.

Mirrors published DataVault dataset revisions and ModelShelf model revisions, stages and
corrects draft configurations, freezes and hashes a submitted run request, withdraws it
before scheduling, and reads back mirrored job status with the audit trail.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Catalogues (closed vocabularies)
# ---------------------------------------------------------------------------

QUEUE_CATALOGUE: List[Dict[str, str]] = [
    {"code": "small", "display_name": "Small (single GPU)"},
    {"code": "multi_gpu", "display_name": "Multi-GPU"},
]

METRIC_UNITS: List[str] = [
    "unitless",
    "percent",
    "ratio",
    "seconds",
    "milliseconds",
    "tokens_per_second",
    "usd",
    "count",
    "bytes",
    "bytes_per_second",
]

WITHDRAWAL_REASON_CODES: List[str] = [
    "wrong_citation",
    "wrong_hyperparameters",
    "wrong_queue",
    "duplicate_submission",
    "campaign_cancelled",
    "superseded_configuration",
]

REFUSAL_CODES: List[str] = [
    "dataset_revision_unknown",
    "model_revision_unknown",
    "run_request_not_found",
    "draft_not_found",
    "draft_not_open",
    "dataset_revision_retired",
    "dataset_checksum_mismatch",
    "model_revision_unpublished",
    "model_revision_retired",
    "unknown_queue",
    "unknown_metric_unit",
    "duplicate_metric_name",
    "no_metrics_declared",
    "invalid_artifact_name",
    "duplicate_artifact_name",
    "no_artifacts_declared",
    "invalid_seed",
    "hyperparameters_invalid",
    "invalid_checksum_format",
    "invalid_snapshot_date",
    "invalid_revision_state",
    "invalid_publication_state",
    "invalid_parameter_count",
    "run_request_already_withdrawn",
    "withdrawal_window_closed",
    "run_request_withdrawn",
    "job_status_regression",
    "job_status_already_terminal",
    "job_status_unknown",
    "invalid_pagination",
    "invalid_reason_code",
    "invalid_argument_type",
]

SEED_MIN = 0
SEED_MAX = 4294967295
HYPERPARAM_MAX_ENTRIES = 100
HYPERPARAM_KEY_MAX = 256
HYPERPARAM_VALUE_MAX = 2500
ARTIFACT_NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"
HASH_ALGORITHM = "sha256-canonical-json-v1"
HASHED_FIELDS: List[str] = [
    "dataset_revision_reference",
    "dataset_checksum",
    "model_revision_reference",
    "seed",
    "hyperparameters",
    "requested_queue",
    "metrics",
    "expected_artifacts",
]
EXCLUDED_FIELDS: List[str] = [
    "dataset_access_tier",
    "dataset_row_count",
    "run_request_reference",
    "draft_reference",
    "campaign",
    "operator_notes",
    "timestamps",
    "actor",
    "mirrored revision state",
]
DEFAULT_LIMIT = 20
MAX_LIMIT = 100
ACTOR = "researcher"
EVENT_TYPES: List[str] = [
    "revision_fact_recorded",
    "draft_created",
    "draft_updated",
    "draft_discarded",
    "submitted",
    "withdrawn",
    "job_status_recorded",
]

CHECKSUM_RE = re.compile(r"^[0-9a-f]{64}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ARTIFACT_RE = re.compile(ARTIFACT_NAME_PATTERN)

JOB_STATUS_ORDER = {"queued": 0, "running": 1, "succeeded": 2, "failed": 2}


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class DeskRefusal(Exception):
    """A controlled business refusal carrying the RunDesk error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> Dict[str, object]:
        error: Dict[str, object] = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


# ---------------------------------------------------------------------------
# Nested value objects
# ---------------------------------------------------------------------------


class MetricDeclaration(BaseModel):
    name: str = Field(description="Metric name, unique within the configuration.")
    unit: Literal[
        "unitless",
        "percent",
        "ratio",
        "seconds",
        "milliseconds",
        "tokens_per_second",
        "usd",
        "count",
        "bytes",
        "bytes_per_second",
    ] = Field(description="Documented metric unit from the closed catalogue.")


class ArtifactDeclaration(BaseModel):
    name: str = Field(description="Plain output file name matching the artifact pattern.")


class ConfigurationDraft(BaseModel):
    """The eight caller-staged configuration keys, shape-validated at save time."""

    dataset_revision_reference: str = Field(description="Opaque DataVault revision reference.")
    dataset_checksum: str = Field(description="64 lowercase hex characters.")
    model_revision_reference: str = Field(description="Opaque ModelShelf revision reference.")
    seed: int = Field(ge=SEED_MIN, le=SEED_MAX, description="Random seed.")
    hyperparameters: Dict[str, str] = Field(description="String-to-string map.")
    requested_queue: Literal["small", "multi_gpu"] = Field(description="Requestable queue code.")
    metrics: List[MetricDeclaration] = Field(description="Declared metric names with units.")
    expected_artifacts: List[ArtifactDeclaration] = Field(description="Expected output file names.")


class FrozenConfiguration(BaseModel):
    """The frozen configuration object stored on a submitted run request."""

    dataset_revision_reference: str
    dataset_checksum: str
    dataset_access_tier: str
    dataset_row_count: int = Field(ge=0)
    model_revision_reference: str
    seed: int = Field(ge=SEED_MIN, le=SEED_MAX)
    hyperparameters: Dict[str, str]
    requested_queue: Literal["small", "multi_gpu"]
    metrics: List[MetricDeclaration]
    expected_artifacts: List[ArtifactDeclaration]


class WithdrawalRecord(BaseModel):
    reason_code: Literal[
        "wrong_citation",
        "wrong_hyperparameters",
        "wrong_queue",
        "duplicate_submission",
        "campaign_cancelled",
        "superseded_configuration",
    ]
    note: str
    at: str
    by: str


class JobStatusReport(BaseModel):
    status: Literal["queued", "running", "succeeded", "failed"]
    at: str
    log_reference: str
    exit_code: Optional[int] = None
    failure_reason: Optional[str] = None


class JobStatusMirror(BaseModel):
    status: Literal["queued", "running", "succeeded", "failed"]
    at: str
    log_reference: str
    exit_code: Optional[int] = None
    failure_reason: Optional[str] = None
    history: List[JobStatusReport] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Record entities
# ---------------------------------------------------------------------------


class DatasetRevisionMirror(BaseModel):
    dataset_revision_reference: str
    dataset_code: str
    dataset_name: str
    snapshot_date: str
    row_count: int = Field(ge=0)
    schema_version: str
    checksum_algorithm: Literal["SHA-256"] = "SHA-256"
    checksum_value: str
    access_tier: str
    revision_state: Literal["published", "superseded", "retired"]
    superseded_by_revision_reference: Optional[str] = None
    observed_at: str


class ModelRevisionMirror(BaseModel):
    model_revision_reference: str
    model_code: str
    revision_number: int = Field(ge=1)
    architecture_code: str
    parameter_count: int = Field(ge=1)
    training_dataset_revision_reference: str
    training_dataset_checksum: str
    publication_state: Literal["published", "superseded", "retired"]
    superseded_by_revision_reference: Optional[str] = None
    observed_at: str


class RunDraft(BaseModel):
    draft_reference: str
    status: Literal["open", "submitted", "discarded"] = "open"
    configuration: ConfigurationDraft
    campaign: Optional[str] = None
    operator_notes: Optional[str] = None
    created_at: str
    updated_at: str
    run_request_reference: Optional[str] = None
    discarded_at: Optional[str] = None


class RunRequest(BaseModel):
    run_request_reference: str
    status: Literal["submitted", "withdrawn"] = "submitted"
    configuration: FrozenConfiguration
    configuration_hash: str
    config_hash_algorithm: Literal["sha256-canonical-json-v1"] = HASH_ALGORITHM
    cited_dataset_state_at_submission: Literal["published", "superseded", "retired"]
    cited_model_state_at_submission: Literal["published", "superseded", "retired"]
    campaign: Optional[str] = None
    operator_notes: Optional[str] = None
    created_from_draft_reference: str
    submitted_at: str
    withdrawal: Optional[WithdrawalRecord] = None
    job_status_mirror: Optional[JobStatusMirror] = None


class RunRequestEvent(BaseModel):
    event_id: str
    event_type: Literal[
        "revision_fact_recorded",
        "draft_created",
        "draft_updated",
        "draft_discarded",
        "submitted",
        "withdrawn",
        "job_status_recorded",
    ]
    run_request_reference: Optional[str] = None
    draft_reference: Optional[str] = None
    at: str
    reason_code: Optional[str] = None
    note: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Main model
# ---------------------------------------------------------------------------

_OPEN_DATASET_CHECKSUM = "3f9a1c2e4b7d8056a1c9e2f4b6d8a0c2e4f6b8d0a2c4e6f8b0d2a4c6e8f0c9e1"
_TRAINING_CHECKSUM = "5b2e7d9c1a3f4068b2d4e6f8a0c2e4f6b8d0a2c4e6f8b0d2a4c6e8f0a2c4e6f8"
_OPEN_INSTANT = "2026-07-20T14:00:00+00:00"


def _opening_dataset() -> Dict[str, DatasetRevisionMirror]:
    return {
        "DSREV-WEBTEXT-2026-07-R3": DatasetRevisionMirror(
            dataset_revision_reference="DSREV-WEBTEXT-2026-07-R3",
            dataset_code="webtext-jul26",
            dataset_name="July 2026 Web Text",
            snapshot_date="2026-07-14",
            row_count=48213907,
            schema_version="v4.2",
            checksum_algorithm="SHA-256",
            checksum_value=_OPEN_DATASET_CHECKSUM,
            access_tier="internal",
            revision_state="published",
            superseded_by_revision_reference=None,
            observed_at=_OPEN_INSTANT,
        )
    }


def _opening_model() -> Dict[str, ModelRevisionMirror]:
    return {
        "MSREV-SPARSEATTN-A-1": ModelRevisionMirror(
            model_revision_reference="MSREV-SPARSEATTN-A-1",
            model_code="sparse-attn-a",
            revision_number=1,
            architecture_code="sparse_attention_transformer",
            parameter_count=1300000000,
            training_dataset_revision_reference="DSREV-WEBTEXT-2026-06-R2",
            training_dataset_checksum=_TRAINING_CHECKSUM,
            publication_state="published",
            superseded_by_revision_reference=None,
            observed_at=_OPEN_INSTANT,
        ),
        "MSREV-SPARSEATTN-B-2": ModelRevisionMirror(
            model_revision_reference="MSREV-SPARSEATTN-B-2",
            model_code="sparse-attn-b",
            revision_number=2,
            architecture_code="sparse_attention_transformer_moe",
            parameter_count=2400000000,
            training_dataset_revision_reference="DSREV-WEBTEXT-2026-06-R2",
            training_dataset_checksum=_TRAINING_CHECKSUM,
            publication_state="published",
            superseded_by_revision_reference=None,
            observed_at=_OPEN_INSTANT,
        ),
    }


class MainModel(BaseModel):
    current_time: str = _OPEN_INSTANT
    dataset_revisions: Dict[str, DatasetRevisionMirror] = Field(default_factory=_opening_dataset)
    model_revisions: Dict[str, ModelRevisionMirror] = Field(default_factory=_opening_model)
    drafts: Dict[str, RunDraft] = Field(default_factory=dict)
    run_requests: Dict[str, RunRequest] = Field(default_factory=dict)
    events: List[RunRequestEvent] = Field(default_factory=list)
    draft_seq: int = 0
    run_seq: int = 0
    event_seq: int = 0


DATABASE_SCHEMA = [
    MetricDeclaration,
    ArtifactDeclaration,
    ConfigurationDraft,
    FrozenConfiguration,
    WithdrawalRecord,
    JobStatusReport,
    JobStatusMirror,
    DatasetRevisionMirror,
    ModelRevisionMirror,
    RunDraft,
    RunRequest,
    RunRequestEvent,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/dataset_revisions",
        "/model_revisions",
    ],
    "advance": ["/current_time"],
    "protected": [
        "/drafts",
        "/run_requests",
        "/events",
        "/draft_seq",
        "/run_seq",
        "/event_seq",
    ],
    "collections": {
        "/dataset_revisions": {"key": "dataset_revision_reference"},
        "/model_revisions": {"key": "model_revision_reference"},
    },
}


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def _instant_ok(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _parse_instant(value: str) -> datetime:
    """Parse an ISO 8601 instant, treating a missing offset as UTC."""
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _canonical_hash(configuration: Dict[str, object]) -> str:
    """SHA-256 over canonical JSON of exactly the eight hashed fields."""
    payload = {
        "algorithm": HASH_ALGORITHM,
        "dataset_revision_reference": configuration["dataset_revision_reference"],
        "dataset_checksum": configuration["dataset_checksum"],
        "model_revision_reference": configuration["model_revision_reference"],
        "seed": configuration["seed"],
        "hyperparameters": {
            key: configuration["hyperparameters"][key]  # type: ignore[index]
            for key in sorted(configuration["hyperparameters"])  # type: ignore[union-attr]
        },
        "requested_queue": configuration["requested_queue"],
        "metrics": sorted(
            [
                {"name": item["name"], "unit": item["unit"]}
                for item in configuration["metrics"]  # type: ignore[union-attr]
            ],
            key=lambda item: item["name"],
        ),
        "expected_artifacts": sorted(
            [{"name": item["name"]} for item in configuration["expected_artifacts"]],  # type: ignore[union-attr]
            key=lambda item: item["name"],
        ),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _require_str(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise DeskRefusal(
            "invalid_argument_type", f"{field} must be a string.", field
        )
    return value


def _require_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise DeskRefusal(
            "invalid_argument_type", f"{field} must be an integer.", field
        )
    return value


def _check_pagination(limit: object, offset: object) -> "tuple[int, int]":
    lim = _require_int(limit, "limit")
    off = _require_int(offset, "offset")
    if lim < 1 or lim > MAX_LIMIT:
        raise DeskRefusal(
            "invalid_pagination",
            f"limit must be between 1 and {MAX_LIMIT}.",
            "limit",
        )
    if off < 0:
        raise DeskRefusal("invalid_pagination", "offset must be 0 or greater.", "offset")
    return lim, off


def _validate_shape(
    dataset_revision_reference: object,
    dataset_checksum: object,
    model_revision_reference: object,
    seed: object,
    hyperparameters: object,
    requested_queue: object,
    metrics: object,
    expected_artifacts: object,
) -> ConfigurationDraft:
    """Shape-only validation shared by save_run_draft and update_run_draft."""
    ds_ref = _require_str(dataset_revision_reference, "dataset_revision_reference")
    ds_sum = _require_str(dataset_checksum, "dataset_checksum")
    model_ref = _require_str(model_revision_reference, "model_revision_reference")

    if not CHECKSUM_RE.match(ds_sum):
        raise DeskRefusal(
            "invalid_checksum_format",
            "dataset_checksum must be 64 lowercase hexadecimal characters.",
            "dataset_checksum",
        )

    seed_value = _require_int(seed, "seed")
    if seed_value < SEED_MIN or seed_value > SEED_MAX:
        raise DeskRefusal(
            "invalid_seed",
            f"seed must be between {SEED_MIN} and {SEED_MAX}.",
            "seed",
        )

    if not isinstance(hyperparameters, dict):
        raise DeskRefusal(
            "hyperparameters_invalid",
            "hyperparameters must be an object mapping strings to strings.",
            "hyperparameters",
        )
    if len(hyperparameters) < 1 or len(hyperparameters) > HYPERPARAM_MAX_ENTRIES:
        raise DeskRefusal(
            "hyperparameters_invalid",
            f"hyperparameters must contain between 1 and {HYPERPARAM_MAX_ENTRIES} entries.",
            "hyperparameters",
        )
    clean_hp: Dict[str, str] = {}
    for key, value in hyperparameters.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise DeskRefusal(
                "hyperparameters_invalid",
                "hyperparameters keys and values must both be strings.",
                "hyperparameters",
            )
        if len(key) < 1 or len(key) > HYPERPARAM_KEY_MAX:
            raise DeskRefusal(
                "hyperparameters_invalid",
                f"hyperparameters key {key!r} must be 1 to {HYPERPARAM_KEY_MAX} characters.",
                "hyperparameters",
            )
        if len(value) < 1 or len(value) > HYPERPARAM_VALUE_MAX:
            raise DeskRefusal(
                "hyperparameters_invalid",
                f"hyperparameters value for {key!r} must be 1 to {HYPERPARAM_VALUE_MAX} characters.",
                "hyperparameters",
            )
        clean_hp[key] = value

    queue_code = _require_str(requested_queue, "requested_queue")
    if queue_code not in [entry["code"] for entry in QUEUE_CATALOGUE]:
        raise DeskRefusal(
            "unknown_queue",
            "requested_queue must be one of the documented queue codes.",
            "requested_queue",
        )

    if not isinstance(metrics, list) or len(metrics) < 1:
        raise DeskRefusal(
            "no_metrics_declared",
            "metrics must declare at least one metric name and unit.",
            "metrics",
        )
    clean_metrics: List[MetricDeclaration] = []
    seen_metric: List[str] = []
    for index, item in enumerate(metrics):
        if not isinstance(item, dict):
            raise DeskRefusal(
                "no_metrics_declared",
                f"metrics[{index}] must be an object with name and unit.",
                f"metrics[{index}]",
            )
        name = item.get("name")
        unit = item.get("unit")
        if not isinstance(name, str) or not name:
            raise DeskRefusal(
                "no_metrics_declared",
                f"metrics[{index}].name must be a non-empty string.",
                f"metrics[{index}].name",
            )
        if not isinstance(unit, str) or unit not in METRIC_UNITS:
            raise DeskRefusal(
                "unknown_metric_unit",
                f"metrics[{index}].unit must be one of the documented metric units.",
                f"metrics[{index}].unit",
            )
        if name in seen_metric:
            raise DeskRefusal(
                "duplicate_metric_name",
                f"metrics[{index}].name {name!r} is declared more than once.",
                f"metrics[{index}].name",
            )
        seen_metric.append(name)
        clean_metrics.append(MetricDeclaration(name=name, unit=unit))

    if not isinstance(expected_artifacts, list) or len(expected_artifacts) < 1:
        raise DeskRefusal(
            "no_artifacts_declared",
            "expected_artifacts must declare at least one output file name.",
            "expected_artifacts",
        )
    clean_artifacts: List[ArtifactDeclaration] = []
    seen_artifact: List[str] = []
    for index, item in enumerate(expected_artifacts):
        if not isinstance(item, dict):
            raise DeskRefusal(
                "no_artifacts_declared",
                f"expected_artifacts[{index}] must be an object with a name.",
                f"expected_artifacts[{index}]",
            )
        name = item.get("name")
        if not isinstance(name, str) or not ARTIFACT_RE.match(name):
            raise DeskRefusal(
                "invalid_artifact_name",
                f"expected_artifacts[{index}].name must match {ARTIFACT_NAME_PATTERN}.",
                f"expected_artifacts[{index}].name",
            )
        if name in seen_artifact:
            raise DeskRefusal(
                "duplicate_artifact_name",
                f"expected_artifacts[{index}].name {name!r} is declared more than once.",
                f"expected_artifacts[{index}].name",
            )
        seen_artifact.append(name)
        clean_artifacts.append(ArtifactDeclaration(name=name))

    return ConfigurationDraft(
        dataset_revision_reference=ds_ref,
        dataset_checksum=ds_sum,
        model_revision_reference=model_ref,
        seed=seed_value,
        hyperparameters=clean_hp,
        requested_queue=queue_code,
        metrics=clean_metrics,
        expected_artifacts=clean_artifacts,
    )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class RunDesk:
    """RunDesk environment: drafts, immutable run requests and mirrored facts."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _refuse(self, code: str, message: str, field: Optional[str] = None) -> Dict[str, object]:
        return DeskRefusal(code, message, field).envelope()

    def _now(self) -> str:
        return self.config.current_time

    def _next_draft_ref(self) -> str:
        while True:
            self.config.draft_seq += 1
            candidate = f"DRAFT-{self.config.draft_seq:04d}"
            if candidate not in self.config.drafts:
                return candidate

    def _next_run_ref(self) -> str:
        year = "2026"
        stamp = self.config.current_time
        if isinstance(stamp, str) and len(stamp) >= 4 and stamp[:4].isdigit():
            year = stamp[:4]
        while True:
            self.config.run_seq += 1
            candidate = f"RUN-{year}-{self.config.run_seq:04d}"
            if candidate not in self.config.run_requests:
                return candidate

    def _next_event_id(self) -> str:
        self.config.event_seq += 1
        return f"EVT-{self.config.event_seq:04d}"

    def _append_event(
        self,
        event_type: str,
        run_request_reference: Optional[str] = None,
        draft_reference: Optional[str] = None,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
        changed_fields: Optional[List[str]] = None,
    ) -> None:
        self.config.events.append(
            RunRequestEvent(
                event_id=self._next_event_id(),
                event_type=event_type,  # type: ignore[arg-type]
                run_request_reference=run_request_reference,
                draft_reference=draft_reference,
                at=self._now(),
                reason_code=reason_code,
                note=note,
                changed_fields=changed_fields or [],
            )
        )

    def _draft_payload(self, draft: RunDraft) -> Dict[str, object]:
        return {
            "draft_reference": draft.draft_reference,
            "status": draft.status,
            "configuration": draft.configuration.model_dump(),
            "campaign": draft.campaign,
            "operator_notes": draft.operator_notes,
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
            "run_request_reference": draft.run_request_reference,
            "discarded_at": draft.discarded_at,
        }

    def _dataset_payload(self, row: DatasetRevisionMirror) -> Dict[str, object]:
        return row.model_dump()

    def _model_payload(self, row: ModelRevisionMirror) -> Dict[str, object]:
        return row.model_dump()

    def _run_payload(self, run: RunRequest, include_citations: bool = False) -> Dict[str, object]:
        payload: Dict[str, object] = {
            "run_request_reference": run.run_request_reference,
            "status": run.status,
            "configuration": run.configuration.model_dump(),
            "configuration_hash": run.configuration_hash,
            "config_hash_algorithm": run.config_hash_algorithm,
            "cited_dataset_state_at_submission": run.cited_dataset_state_at_submission,
            "cited_model_state_at_submission": run.cited_model_state_at_submission,
            "campaign": run.campaign,
            "operator_notes": run.operator_notes,
            "created_from_draft_reference": run.created_from_draft_reference,
            "submitted_at": run.submitted_at,
            "withdrawal": run.withdrawal.model_dump() if run.withdrawal else None,
            "job_status_mirror": run.job_status_mirror.model_dump() if run.job_status_mirror else None,
        }
        if include_citations:
            dataset = self.config.dataset_revisions.get(
                run.configuration.dataset_revision_reference
            )
            model = self.config.model_revisions.get(run.configuration.model_revision_reference)
            payload["current_citations"] = {
                "dataset": {
                    "revision_state": dataset.revision_state if dataset else None,
                    "checksum_value": dataset.checksum_value if dataset else None,
                    "access_tier": dataset.access_tier if dataset else None,
                    "superseded_by_revision_reference": (
                        dataset.superseded_by_revision_reference if dataset else None
                    ),
                    "superseded_since_submission": bool(
                        dataset is not None
                        and dataset.revision_state != run.cited_dataset_state_at_submission
                        and dataset.revision_state in ("superseded", "retired")
                    ),
                },
                "model": {
                    "publication_state": model.publication_state if model else None,
                    "superseded_by_revision_reference": (
                        model.superseded_by_revision_reference if model else None
                    ),
                    "superseded_since_submission": bool(
                        model is not None
                        and model.publication_state != run.cited_model_state_at_submission
                        and model.publication_state in ("superseded", "retired")
                    ),
                },
            }
        return payload

    # -- discovery / reference ---------------------------------------------

    @tool
    def get_reference_data(self) -> Dict[str, object]:
        """Return the closed catalogues and field limits RunDesk enforces.

        Read-only. Documents queue codes, metric units, withdrawal reason codes, refusal
        codes, seed bounds, hyperparameter limits, the artifact file-name pattern, the
        checksum format, the configuration-hash algorithm and its hashed/excluded fields,
        reference formats and list pagination limits.

        Returns:
            A dict of catalogues and limits; use it to build a draft that validates first time.
        """
        return {
            "queue_codes": [dict(entry) for entry in QUEUE_CATALOGUE],
            "metric_units": list(METRIC_UNITS),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "refusal_codes": list(REFUSAL_CODES),
            "seed_bounds": {"min": SEED_MIN, "max": SEED_MAX},
            "hyperparameters_limits": {
                "min_entries": 1,
                "max_entries": HYPERPARAM_MAX_ENTRIES,
                "key_max_chars": HYPERPARAM_KEY_MAX,
                "value_max_chars": HYPERPARAM_VALUE_MAX,
                "values_are_strings": True,
            },
            "artifact_name_pattern": ARTIFACT_NAME_PATTERN,
            "dataset_checksum_format": "64 lowercase hexadecimal characters",
            "configuration_hash": {
                "algorithm": HASH_ALGORITHM,
                "digest": (
                    "sha256 over canonical JSON of the hashed fields, keys sorted, no "
                    "insignificant whitespace, hyperparameter keys sorted, metrics and "
                    "expected_artifacts sorted by name"
                ),
                "hashed_fields": list(HASHED_FIELDS),
                "excluded_fields": list(EXCLUDED_FIELDS),
            },
            "reference_formats": {
                "run_request_reference": "RUN-YYYY-nnnn",
                "draft_reference": "DRAFT-nnnn",
            },
            "list_pagination": {"default_limit": DEFAULT_LIMIT, "max_limit": MAX_LIMIT},
        }

    @tool
    def list_dataset_revisions(
        self,
        revision_state: Optional[
            Literal["published", "superseded", "retired"]
        ] = None,
        dataset_code: Optional[str] = None,
    ) -> Dict[str, object]:
        """List mirrored DataVault dataset revision facts, newest snapshot first.

        Args:
            revision_state: Optional filter: published, superseded or retired. A retired
                revision is visible here but cannot be cited in a submitted run.
            dataset_code: Optional exact filter on the upstream dataset code, for example
                webtext-jul26.

        Returns:
            {"items": [...], "count": n} with every mirrored field per row, including the
            exact checksum_value to copy into a draft.
        """
        if revision_state is not None and revision_state not in (
            "published",
            "superseded",
            "retired",
        ):
            return self._refuse(
                "invalid_revision_state",
                "revision_state must be published, superseded or retired.",
                "revision_state",
            )
        if dataset_code is not None and not isinstance(dataset_code, str):
            return self._refuse(
                "invalid_argument_type", "dataset_code must be a string.", "dataset_code"
            )
        rows = [row for row in self.config.dataset_revisions.values()]
        if revision_state is not None:
            rows = [row for row in rows if row.revision_state == revision_state]
        if dataset_code is not None:
            rows = [row for row in rows if row.dataset_code == dataset_code]
        rows.sort(
            key=lambda row: row.dataset_revision_reference,
        )
        rows.sort(key=lambda row: row.snapshot_date, reverse=True)
        items = [self._dataset_payload(row) for row in rows]
        return {"items": items, "count": len(items)}

    @tool
    def get_dataset_revision(self, dataset_revision_reference: str) -> Dict[str, object]:
        """Read one mirrored DataVault dataset revision fact by reference.

        Args:
            dataset_revision_reference: Opaque DataVault revision reference copied from
                list_dataset_revisions or the data steward's handoff; matched exactly.

        Returns:
            The full mirror row including checksum_value, revision_state and access_tier;
            an unknown reference returns an error envelope and changes nothing.
        """
        ref = dataset_revision_reference
        if not isinstance(ref, str):
            return self._refuse(
                "invalid_argument_type",
                "dataset_revision_reference must be a string.",
                "dataset_revision_reference",
            )
        row = self.config.dataset_revisions.get(ref)
        if row is None:
            return self._refuse(
                "dataset_revision_unknown",
                f"No dataset revision is mirrored under reference {ref}.",
                "dataset_revision_reference",
            )
        return self._dataset_payload(row)

    @tool
    def record_dataset_revision(
        self,
        dataset_revision_reference: str,
        dataset_code: str,
        dataset_name: str,
        snapshot_date: str,
        row_count: int,
        schema_version: str,
        checksum_value: str,
        access_tier: str,
        revision_state: Literal["published", "superseded", "retired"],
        superseded_by_revision_reference: Optional[str] = None,
    ) -> Dict[str, object]:
        """Mirror a DataVault dataset revision fact, creating or refreshing its row.

        Re-recording the same reference is how a supersession, retirement or tier change
        arrives; observed_at is set from the environment clock. Never edits a draft, run
        request, configuration hash or submission-time snapshot.

        Args:
            dataset_revision_reference: Opaque reference exactly as DataVault emitted it.
            dataset_code: Upstream dataset code for selection, for example webtext-jul26.
            dataset_name: Human-readable dataset name.
            snapshot_date: DataVault snapshot date in YYYY-MM-DD form.
            row_count: Snapshot row count, 0 or greater.
            schema_version: DataVault schema label, for example v4.2.
            checksum_value: SHA-256 checksum of the snapshot, 64 lowercase hex characters.
            access_tier: Access tier as reported by DataVault (public, internal, restricted).
            revision_state: published, superseded or retired; retired makes the revision
                non-citable at submission.
            superseded_by_revision_reference: Replacement revision reference when the state
                is superseded; omit or null otherwise.

        Returns:
            The stored mirror row with created and changed_fields, so a refresh is
            distinguishable from a first recording.
        """
        for name, value in (
            ("dataset_revision_reference", dataset_revision_reference),
            ("dataset_code", dataset_code),
            ("dataset_name", dataset_name),
            ("schema_version", schema_version),
            ("access_tier", access_tier),
        ):
            if not isinstance(value, str):
                return self._refuse(
                    "invalid_argument_type", f"{name} must be a string.", name
                )
        if not dataset_revision_reference:
            return self._refuse(
                "dataset_revision_unknown",
                "dataset_revision_reference must not be empty.",
                "dataset_revision_reference",
            )
        if not isinstance(checksum_value, str) or not CHECKSUM_RE.match(checksum_value):
            return self._refuse(
                "invalid_checksum_format",
                "checksum_value must be 64 lowercase hexadecimal characters.",
                "checksum_value",
            )
        if not isinstance(snapshot_date, str) or not DATE_RE.match(snapshot_date):
            return self._refuse(
                "invalid_snapshot_date",
                "snapshot_date must be a calendar date in YYYY-MM-DD form, for example 2026-07-14.",
                "snapshot_date",
            )
        try:
            parsed = date.fromisoformat(snapshot_date)
        except ValueError:
            return self._refuse(
                "invalid_snapshot_date",
                "snapshot_date must be a calendar date in YYYY-MM-DD form, for example 2026-07-14.",
                "snapshot_date",
            )
        if parsed.isoformat() != snapshot_date:
            return self._refuse(
                "invalid_snapshot_date",
                "snapshot_date must be a calendar date in YYYY-MM-DD form, for example 2026-07-14.",
                "snapshot_date",
            )
        if isinstance(row_count, bool) or not isinstance(row_count, int):
            return self._refuse(
                "invalid_argument_type", "row_count must be an integer.", "row_count"
            )
        if row_count < 0:
            return self._refuse(
                "invalid_argument_type", "row_count must be 0 or greater.", "row_count"
            )
        if revision_state not in ("published", "superseded", "retired"):
            return self._refuse(
                "invalid_revision_state",
                "revision_state must be one of published, superseded, retired.",
                "revision_state",
            )
        if superseded_by_revision_reference is not None and not isinstance(
            superseded_by_revision_reference, str
        ):
            return self._refuse(
                "invalid_argument_type",
                "superseded_by_revision_reference must be a string or null.",
                "superseded_by_revision_reference",
            )
        if revision_state == "superseded" and not superseded_by_revision_reference:
            return self._refuse(
                "invalid_revision_state",
                "A dataset revision recorded as superseded must name its replacement in "
                "superseded_by_revision_reference, for example DSREV-WEBTEXT-2026-07-R4.",
                "superseded_by_revision_reference",
            )

        previous = self.config.dataset_revisions.get(dataset_revision_reference)
        new_row = DatasetRevisionMirror(
            dataset_revision_reference=dataset_revision_reference,
            dataset_code=dataset_code,
            dataset_name=dataset_name,
            snapshot_date=snapshot_date,
            row_count=row_count,
            schema_version=schema_version,
            checksum_algorithm="SHA-256",
            checksum_value=checksum_value,
            access_tier=access_tier,
            revision_state=revision_state,
            superseded_by_revision_reference=superseded_by_revision_reference,
            observed_at=self._now(),
        )
        changed: List[str] = []
        if previous is None:
            changed = list(new_row.model_dump().keys())
        else:
            old = previous.model_dump()
            fresh = new_row.model_dump()
            for key in fresh:
                if key == "observed_at":
                    continue
                if old.get(key) != fresh[key]:
                    changed.append(key)
        self.config.dataset_revisions[dataset_revision_reference] = new_row
        self._append_event("revision_fact_recorded", changed_fields=changed)
        payload = self._dataset_payload(new_row)
        payload["created"] = previous is None
        payload["changed_fields"] = changed
        return payload

    @tool
    def list_model_revisions(
        self,
        publication_state: Optional[
            Literal["published", "superseded", "retired"]
        ] = None,
        model_code: Optional[str] = None,
    ) -> Dict[str, object]:
        """List mirrored ModelShelf model revision facts, newest observed first.

        Args:
            publication_state: Optional filter: published, superseded or retired. Only a
                published revision is citable at submission.
            model_code: Optional exact filter on the upstream model code, for example
                sparse-attn-a.

        Returns:
            {"items": [...], "count": n} with every mirrored field per row, including the
            exact model_revision_reference to copy into a draft.
        """
        if publication_state is not None and publication_state not in (
            "published",
            "superseded",
            "retired",
        ):
            return self._refuse(
                "invalid_publication_state",
                "publication_state must be published, superseded or retired.",
                "publication_state",
            )
        if model_code is not None and not isinstance(model_code, str):
            return self._refuse(
                "invalid_argument_type", "model_code must be a string.", "model_code"
            )
        rows = [row for row in self.config.model_revisions.values()]
        if publication_state is not None:
            rows = [row for row in rows if row.publication_state == publication_state]
        if model_code is not None:
            rows = [row for row in rows if row.model_code == model_code]
        rows.sort(key=lambda row: row.model_revision_reference)
        rows.sort(key=lambda row: row.observed_at, reverse=True)
        items = [self._model_payload(row) for row in rows]
        return {"items": items, "count": len(items)}

    @tool
    def get_model_revision(self, model_revision_reference: str) -> Dict[str, object]:
        """Read one mirrored ModelShelf model revision fact by reference.

        Args:
            model_revision_reference: Opaque ModelShelf revision reference copied from
                list_model_revisions or the ML engineer's handoff; matched exactly.

        Returns:
            The full mirror row including architecture_code, publication_state and the
            training-dataset citation; an unknown reference returns an error envelope.
        """
        ref = model_revision_reference
        if not isinstance(ref, str):
            return self._refuse(
                "invalid_argument_type",
                "model_revision_reference must be a string.",
                "model_revision_reference",
            )
        row = self.config.model_revisions.get(ref)
        if row is None:
            return self._refuse(
                "model_revision_unknown",
                f"No model revision is mirrored under reference {ref}.",
                "model_revision_reference",
            )
        return self._model_payload(row)

    @tool
    def record_model_revision(
        self,
        model_revision_reference: str,
        model_code: str,
        revision_number: int,
        architecture_code: str,
        parameter_count: int,
        training_dataset_revision_reference: str,
        training_dataset_checksum: str,
        publication_state: Literal["published", "superseded", "retired"],
        superseded_by_revision_reference: Optional[str] = None,
    ) -> Dict[str, object]:
        """Mirror a ModelShelf model revision fact, creating or refreshing its row.

        Re-recording the same reference is how a retirement or supersession arrives;
        observed_at is set from the environment clock. Never edits a draft, run request,
        configuration hash or submission-time snapshot.

        Args:
            model_revision_reference: Opaque reference exactly as ModelShelf emitted it.
            model_code: Upstream model code, for example sparse-attn-b.
            revision_number: Upstream revision number, 1 or greater.
            architecture_code: Architecture label from ModelShelf's own catalogue, stored
                verbatim without local validation.
            parameter_count: Parameter count reported by ModelShelf, 1 or greater.
            training_dataset_revision_reference: Dataset revision the model was trained on;
                display only, it imposes no rule on the run's own dataset citation.
            training_dataset_checksum: SHA-256 checksum of that training dataset, 64
                lowercase hex characters; display only.
            publication_state: published, superseded or retired. Only published is citable
                at submission.
            superseded_by_revision_reference: Replacement reference when the state is
                superseded; omit or null otherwise.

        Returns:
            The stored mirror row with created and changed_fields so a refresh is
            distinguishable from a first recording.
        """
        for name, value in (
            ("model_revision_reference", model_revision_reference),
            ("model_code", model_code),
            ("architecture_code", architecture_code),
            ("training_dataset_revision_reference", training_dataset_revision_reference),
        ):
            if not isinstance(value, str):
                return self._refuse(
                    "invalid_argument_type", f"{name} must be a string.", name
                )
        if not model_revision_reference:
            return self._refuse(
                "model_revision_unknown",
                "model_revision_reference must not be empty.",
                "model_revision_reference",
            )
        for name, value in (
            ("revision_number", revision_number),
            ("parameter_count", parameter_count),
        ):
            if isinstance(value, bool) or not isinstance(value, int):
                return self._refuse(
                    "invalid_argument_type", f"{name} must be an integer.", name
                )
            if value < 1:
                return self._refuse(
                    "invalid_parameter_count" if name == "parameter_count" else "invalid_argument_type",
                    f"{name} must be 1 or greater.",
                    name,
                )
        if not isinstance(training_dataset_checksum, str) or not CHECKSUM_RE.match(
            training_dataset_checksum
        ):
            return self._refuse(
                "invalid_checksum_format",
                "training_dataset_checksum must be 64 lowercase hexadecimal characters.",
                "training_dataset_checksum",
            )
        if publication_state not in ("published", "superseded", "retired"):
            return self._refuse(
                "invalid_publication_state",
                "publication_state must be one of published, superseded, retired.",
                "publication_state",
            )
        if superseded_by_revision_reference is not None and not isinstance(
            superseded_by_revision_reference, str
        ):
            return self._refuse(
                "invalid_argument_type",
                "superseded_by_revision_reference must be a string or null.",
                "superseded_by_revision_reference",
            )
        if publication_state == "superseded" and not superseded_by_revision_reference:
            return self._refuse(
                "invalid_publication_state",
                "A model revision recorded as superseded must name its replacement in "
                "superseded_by_revision_reference, for example MSREV-SPARSEATTN-B-2.",
                "superseded_by_revision_reference",
            )

        previous = self.config.model_revisions.get(model_revision_reference)
        new_row = ModelRevisionMirror(
            model_revision_reference=model_revision_reference,
            model_code=model_code,
            revision_number=revision_number,
            architecture_code=architecture_code,
            parameter_count=parameter_count,
            training_dataset_revision_reference=training_dataset_revision_reference,
            training_dataset_checksum=training_dataset_checksum,
            publication_state=publication_state,
            superseded_by_revision_reference=superseded_by_revision_reference,
            observed_at=self._now(),
        )
        changed: List[str] = []
        if previous is None:
            changed = list(new_row.model_dump().keys())
        else:
            old = previous.model_dump()
            fresh = new_row.model_dump()
            for key in fresh:
                if key == "observed_at":
                    continue
                if old.get(key) != fresh.get(key):
                    changed.append(key)
        self.config.model_revisions[model_revision_reference] = new_row
        self._append_event("revision_fact_recorded", changed_fields=changed)
        payload = self._model_payload(new_row)
        payload["created"] = previous is None
        payload["changed_fields"] = changed
        return payload

    # -- draft lifecycle ----------------------------------------------------

    @tool
    def save_run_draft(
        self,
        dataset_revision_reference: str,
        dataset_checksum: str,
        model_revision_reference: str,
        seed: int,
        hyperparameters: Dict[str, str],
        requested_queue: Literal["small", "multi_gpu"],
        metrics: List[Dict[str, str]],
        expected_artifacts: List[Dict[str, str]],
        campaign: Optional[str] = None,
        operator_notes: Optional[str] = None,
    ) -> Dict[str, object]:
        """Stage a run configuration as a new open draft, consuming no run reference.

        Validates field shapes only: unknown dataset or model references are deliberately
        accepted here so a wrong citation can be staged and corrected before submission.

        Args:
            dataset_revision_reference: Opaque DataVault revision reference to cite.
            dataset_checksum: SHA-256 checksum copied from the same revision; 64 lowercase
                hex characters.
            model_revision_reference: Opaque ModelShelf revision reference to cite.
            seed: Random seed, 0 to 4294967295 inclusive.
            hyperparameters: String-to-string map of 1 to 100 entries, keys at most 256 and
                values at most 2500 characters; numeric values are decimal strings.
            requested_queue: Queue code from the catalogue: small or multi_gpu.
            metrics: 1 or more objects {"name": ..., "unit": ...} with unique names; unit
                must come from the documented metric-unit catalogue.
            expected_artifacts: 1 or more objects {"name": ...} with unique plain file
                names, for example {"name": "eval_summary.json"}.
            campaign: Optional campaign label, excluded from the configuration hash.
            operator_notes: Optional note, excluded from the configuration hash.

        Returns:
            The draft with draft_reference, status "open", its configuration and timestamps;
            pass draft_reference to update_run_draft or submit_run_request.
        """
        if campaign is not None and not isinstance(campaign, str):
            return self._refuse(
                "invalid_argument_type", "campaign must be a string or null.", "campaign"
            )
        if operator_notes is not None and not isinstance(operator_notes, str):
            return self._refuse(
                "invalid_argument_type",
                "operator_notes must be a string or null.",
                "operator_notes",
            )
        try:
            configuration = _validate_shape(
                dataset_revision_reference,
                dataset_checksum,
                model_revision_reference,
                seed,
                hyperparameters,
                requested_queue,
                metrics,
                expected_artifacts,
            )
        except DeskRefusal as refusal:
            return refusal.envelope()

        now = self._now()
        draft_ref = self._next_draft_ref()
        draft = RunDraft(
            draft_reference=draft_ref,
            status="open",
            configuration=configuration,
            campaign=campaign,
            operator_notes=operator_notes,
            created_at=now,
            updated_at=now,
            run_request_reference=None,
            discarded_at=None,
        )
        self.config.drafts[draft_ref] = draft
        self._append_event("draft_created", draft_reference=draft_ref)
        return self._draft_payload(draft)

    @tool
    def update_run_draft(
        self,
        draft_reference: str,
        dataset_revision_reference: str,
        dataset_checksum: str,
        model_revision_reference: str,
        seed: int,
        hyperparameters: Dict[str, str],
        requested_queue: Literal["small", "multi_gpu"],
        metrics: List[Dict[str, str]],
        expected_artifacts: List[Dict[str, str]],
        campaign: Optional[str] = None,
        operator_notes: Optional[str] = None,
    ) -> Dict[str, object]:
        """Replace an open draft's configuration wholesale to fix any staging mistake.

        No run request reference is consumed. Requires an existing draft with status open;
        a submitted or discarded draft is refused and left unchanged.

        Args:
            draft_reference: Open draft to replace, from save_run_draft or list_run_requests.
            dataset_revision_reference: Corrected or unchanged DataVault revision reference.
            dataset_checksum: SHA-256 checksum copied from the cited revision; 64 lowercase
                hex characters.
            model_revision_reference: Corrected or unchanged ModelShelf revision reference.
            seed: Random seed, 0 to 4294967295 inclusive.
            hyperparameters: String-to-string map of 1 to 100 entries with the documented
                key and value length limits.
            requested_queue: Queue code from the catalogue: small or multi_gpu.
            metrics: 1 or more {"name", "unit"} objects with unique names and catalogue units.
            expected_artifacts: 1 or more {"name"} objects with unique plain file names.
            campaign: Campaign label replacing any previous value; excluded from the hash.
            operator_notes: Note replacing any previous value; excluded from the hash.

        Returns:
            The draft with its new configuration, updated_at and changed_fields; submit it
            with submit_run_request when correct.
        """
        if not isinstance(draft_reference, str):
            return self._refuse(
                "invalid_argument_type", "draft_reference must be a string.", "draft_reference"
            )
        draft = self.config.drafts.get(draft_reference)
        if draft is None:
            return self._refuse(
                "draft_not_found",
                f"No draft exists under reference {draft_reference}.",
                "draft_reference",
            )
        if draft.status != "open":
            detail = (
                f"was already submitted as {draft.run_request_reference}"
                if draft.status == "submitted"
                else "was already discarded"
            )
            return self._refuse(
                "draft_not_open",
                f"Draft {draft_reference} {detail} and can no longer be changed.",
                "draft_reference",
            )
        if campaign is not None and not isinstance(campaign, str):
            return self._refuse(
                "invalid_argument_type", "campaign must be a string or null.", "campaign"
            )
        if operator_notes is not None and not isinstance(operator_notes, str):
            return self._refuse(
                "invalid_argument_type",
                "operator_notes must be a string or null.",
                "operator_notes",
            )
        try:
            configuration = _validate_shape(
                dataset_revision_reference,
                dataset_checksum,
                model_revision_reference,
                seed,
                hyperparameters,
                requested_queue,
                metrics,
                expected_artifacts,
            )
        except DeskRefusal as refusal:
            return refusal.envelope()

        before = draft.configuration.model_dump()
        after = configuration.model_dump()
        changed: List[str] = [
            key for key in after if before.get(key) != after.get(key)
        ]
        for key, value in (("campaign", campaign), ("operator_notes", operator_notes)):
            if getattr(draft, key) != value:
                changed.append(key)
        draft.configuration = configuration
        draft.campaign = campaign
        draft.operator_notes = operator_notes
        draft.updated_at = self._now()
        self._append_event(
            "draft_updated", draft_reference=draft_reference, changed_fields=changed
        )
        payload = self._draft_payload(draft)
        payload["changed_fields"] = changed
        return payload

    @tool
    def discard_run_draft(self, draft_reference: str) -> Dict[str, object]:
        """Abandon an open draft that should never be submitted.

        Consumes no run request reference and leaves no downstream trace; the draft and its
        final configuration stay readable through list_run_requests.

        Args:
            draft_reference: Open draft to abandon, from save_run_draft or list_run_requests.

        Returns:
            The draft with status "discarded", discarded_at and its final configuration.
        """
        if not isinstance(draft_reference, str):
            return self._refuse(
                "invalid_argument_type", "draft_reference must be a string.", "draft_reference"
            )
        draft = self.config.drafts.get(draft_reference)
        if draft is None:
            return self._refuse(
                "draft_not_found",
                f"No draft exists under reference {draft_reference}.",
                "draft_reference",
            )
        if draft.status != "open":
            detail = (
                f"was already submitted as {draft.run_request_reference}"
                if draft.status == "submitted"
                else "was already discarded"
            )
            return self._refuse(
                "draft_not_open",
                f"Draft {draft_reference} {detail} and cannot be discarded.",
                "draft_reference",
            )
        draft.status = "discarded"
        draft.discarded_at = self._now()
        self._append_event("draft_discarded", draft_reference=draft_reference)
        return self._draft_payload(draft)

    # -- submission / withdrawal -------------------------------------------

    @tool
    def submit_run_request(self, draft_reference: str) -> Dict[str, object]:
        """Freeze an open draft into an immutable run request and issue its reference.

        Validates the citations against the mirrored upstream facts: the dataset revision
        must be mirrored and not retired with an exactly matching checksum; the model
        revision must be mirrored and currently published. A superseded dataset revision is
        accepted and recorded in the submission-time snapshot. A refusal consumes no run
        reference and leaves the draft open for correction. Identical configurations may be
        submitted repeatedly, yielding distinct references with equal hashes.

        Args:
            draft_reference: Open draft to freeze, from save_run_draft, update_run_draft or
                list_run_requests.

        Returns:
            The submitted request with run_request_reference, configuration_hash, the
            submission-time citation snapshots and the frozen configuration; peers key on
            run_request_reference.
        """
        if not isinstance(draft_reference, str):
            return self._refuse(
                "invalid_argument_type", "draft_reference must be a string.", "draft_reference"
            )
        draft = self.config.drafts.get(draft_reference)
        if draft is None:
            return self._refuse(
                "draft_not_found",
                f"No draft exists under reference {draft_reference}.",
                "draft_reference",
            )
        if draft.status != "open":
            detail = (
                f"was already submitted as {draft.run_request_reference}"
                if draft.status == "submitted"
                else "was already discarded"
            )
            return self._refuse(
                "draft_not_open",
                f"Draft {draft_reference} {detail} and cannot be submitted again.",
                "draft_reference",
            )

        configuration = draft.configuration
        dataset = self.config.dataset_revisions.get(
            configuration.dataset_revision_reference
        )
        if dataset is None:
            return self._refuse(
                "dataset_revision_unknown",
                "No dataset revision is mirrored under reference "
                f"{configuration.dataset_revision_reference}.",
                "dataset_revision_reference",
            )
        if dataset.revision_state == "retired":
            return self._refuse(
                "dataset_revision_retired",
                f"Dataset revision {dataset.dataset_revision_reference} is retired and must not "
                "be cited.",
                "dataset_revision_reference",
            )
        if configuration.dataset_checksum != dataset.checksum_value:
            return self._refuse(
                "dataset_checksum_mismatch",
                "The cited checksum does not match the mirrored checksum for "
                f"{dataset.dataset_revision_reference}.",
                "dataset_checksum",
            )
        model = self.config.model_revisions.get(configuration.model_revision_reference)
        if model is None:
            return self._refuse(
                "model_revision_unknown",
                "No model revision is mirrored under reference "
                f"{configuration.model_revision_reference}.",
                "model_revision_reference",
            )
        if model.publication_state == "retired":
            return self._refuse(
                "model_revision_retired",
                f"Model revision {model.model_revision_reference} is retired and cannot be cited.",
                "model_revision_reference",
            )
        if model.publication_state != "published":
            return self._refuse(
                "model_revision_unpublished",
                f"Model revision {model.model_revision_reference} is "
                f"{model.publication_state}; only a published revision is citable.",
                "model_revision_reference",
            )

        frozen = FrozenConfiguration(
            dataset_revision_reference=configuration.dataset_revision_reference,
            dataset_checksum=configuration.dataset_checksum,
            dataset_access_tier=dataset.access_tier,
            dataset_row_count=dataset.row_count,
            model_revision_reference=configuration.model_revision_reference,
            seed=configuration.seed,
            hyperparameters=dict(configuration.hyperparameters),
            requested_queue=configuration.requested_queue,
            metrics=[
                MetricDeclaration(name=item.name, unit=item.unit)
                for item in configuration.metrics
            ],
            expected_artifacts=[
                ArtifactDeclaration(name=item.name) for item in configuration.expected_artifacts
            ],
        )
        digest = _canonical_hash(frozen.model_dump())
        now = self._now()
        run_ref = self._next_run_ref()
        run = RunRequest(
            run_request_reference=run_ref,
            status="submitted",
            configuration=frozen,
            configuration_hash=digest,
            config_hash_algorithm=HASH_ALGORITHM,
            cited_dataset_state_at_submission=dataset.revision_state,
            cited_model_state_at_submission=model.publication_state,
            campaign=draft.campaign,
            operator_notes=draft.operator_notes,
            created_from_draft_reference=draft_reference,
            submitted_at=now,
            withdrawal=None,
            job_status_mirror=None,
        )
        self.config.run_requests[run_ref] = run
        draft.status = "submitted"
        draft.run_request_reference = run_ref
        draft.updated_at = now
        self._append_event("submitted", run_request_reference=run_ref, draft_reference=draft_reference)
        payload = self._run_payload(run)
        payload["cited_dataset_checksum"] = frozen.dataset_checksum
        return payload

    @tool
    def withdraw_run_request(
        self,
        run_request_reference: str,
        reason_code: Literal[
            "wrong_citation",
            "wrong_hyperparameters",
            "wrong_queue",
            "duplicate_submission",
            "campaign_cancelled",
            "superseded_configuration",
        ],
        note: str,
    ) -> Dict[str, object]:
        """Retire a submitted run request before any job status has been reported.

        The configuration, hash, submission-time snapshots and reference stay readable and
        are never re-issued; a withdrawn request is excluded from scheduling and is terminal
        in RunDesk. Once a job status has been mirrored the window is closed and the
        researcher must submit a new draft configuration instead.

        Args:
            run_request_reference: Submitted run request to retire, from submit_run_request
                or list_run_requests.
            reason_code: One of wrong_citation, wrong_hyperparameters, wrong_queue,
                duplicate_submission, campaign_cancelled, superseded_configuration.
            note: Short free-text explanation stored with the withdrawal and its audit event.

        Returns:
            The withdrawn request with its withdrawal record, hash and frozen configuration;
            submit a new draft for a corrected experiment.
        """
        if not isinstance(run_request_reference, str):
            return self._refuse(
                "invalid_argument_type",
                "run_request_reference must be a string.",
                "run_request_reference",
            )
        run = self.config.run_requests.get(run_request_reference)
        if run is None:
            return self._refuse(
                "run_request_not_found",
                f"No run request exists under reference {run_request_reference}.",
                "run_request_reference",
            )
        if reason_code not in WITHDRAWAL_REASON_CODES:
            return self._refuse(
                "invalid_reason_code",
                "reason_code must be one of the documented withdrawal reason codes.",
                "reason_code",
            )
        if not isinstance(note, str):
            return self._refuse(
                "invalid_argument_type",
                "note must be a string explaining the withdrawal.",
                "note",
            )
        if run.status == "withdrawn":
            return self._refuse(
                "run_request_already_withdrawn",
                f"Run request {run_request_reference} was already withdrawn.",
                "run_request_reference",
            )
        if run.job_status_mirror is not None:
            return self._refuse(
                "withdrawal_window_closed",
                f"{run_request_reference} already has a {run.job_status_mirror.status} status "
                "reported by JobFloor; submit a new configuration instead.",
                "run_request_reference",
            )
        now = self._now()
        run.status = "withdrawn"
        run.withdrawal = WithdrawalRecord(
            reason_code=reason_code, note=note, at=now, by=ACTOR
        )
        self._append_event(
            "withdrawn",
            run_request_reference=run_request_reference,
            draft_reference=run.created_from_draft_reference,
            reason_code=reason_code,
            note=note,
        )
        return self._run_payload(run)

    @tool
    def get_run_request(self, run_request_reference: str) -> Dict[str, object]:
        """Read one run request in full, with the current state of its cited revisions.

        The frozen configuration, hash and submission-time snapshots never change; the
        current_citations block shows each cited revision's present mirror state so a run
        now bound to a superseded dataset is visible without erasing the run.

        Args:
            run_request_reference: Run request reference from submit_run_request or
                list_run_requests.

        Returns:
            The request with configuration, configuration_hash, status, withdrawal, the
            mirrored job status with its history, and current_citations with
            superseded_since_submission flags.
        """
        if not isinstance(run_request_reference, str):
            return self._refuse(
                "invalid_argument_type",
                "run_request_reference must be a string.",
                "run_request_reference",
            )
        run = self.config.run_requests.get(run_request_reference)
        if run is None:
            return self._refuse(
                "run_request_not_found",
                f"No run request exists under reference {run_request_reference}.",
                "run_request_reference",
            )
        return self._run_payload(run, include_citations=True)

    @tool
    def verify_configuration_hash(self, run_request_reference: str) -> Dict[str, object]:
        """Recompute a run request's canonical configuration hash and compare it.

        Read-only: it never repairs or rewrites the stored hash.

        Args:
            run_request_reference: Run request reference whose hash should be verified.

        Returns:
            {match, computed_hash, stored_hash, algorithm, hashed_fields} so an analyst can
            prove the cited hash still corresponds to the frozen configuration.
        """
        if not isinstance(run_request_reference, str):
            return self._refuse(
                "invalid_argument_type",
                "run_request_reference must be a string.",
                "run_request_reference",
            )
        run = self.config.run_requests.get(run_request_reference)
        if run is None:
            return self._refuse(
                "run_request_not_found",
                f"No run request exists under reference {run_request_reference}.",
                "run_request_reference",
            )
        computed = _canonical_hash(run.configuration.model_dump())
        return {
            "run_request_reference": run.run_request_reference,
            "match": computed == run.configuration_hash,
            "computed_hash": computed,
            "stored_hash": run.configuration_hash,
            "algorithm": run.config_hash_algorithm,
            "hashed_fields": list(HASHED_FIELDS),
        }

    @tool
    def record_job_status(
        self,
        run_request_reference: str,
        status: Literal["queued", "running", "succeeded", "failed"],
        log_reference: str,
        exit_code: Optional[int] = None,
        failure_reason: Optional[str] = None,
    ) -> Dict[str, object]:
        """Mirror the platform operator's reported job status for a run request.

        The first reported status must be queued, then running, then succeeded or failed; the
        first recorded status closes the withdrawal window. RunDesk never changes the run
        request's own status, computes hours, invents metrics or registers artifacts; a
        failed status leaves the request submitted so a correction needs a new draft.

        Args:
            run_request_reference: Run request the operator reported on, matched by the same
                reference JobFloor holds.
            status: One of queued, running, succeeded, failed. The first report for a run
                request must be queued; later reports must advance past the latest status.
            log_reference: Opaque log locator as reported by the platform operator.
            exit_code: Process exit code reported with a terminal status; omit otherwise.
            failure_reason: Reason reported with a failed status, for example
                queue_refused_shape; omit otherwise.

        Returns:
            The run request with its updated job_status_mirror history and
            withdrawal_window_open, so the researcher can see the window has closed.
        """
        if not isinstance(run_request_reference, str):
            return self._refuse(
                "invalid_argument_type",
                "run_request_reference must be a string.",
                "run_request_reference",
            )
        run = self.config.run_requests.get(run_request_reference)
        if run is None:
            return self._refuse(
                "run_request_not_found",
                f"No run request exists under reference {run_request_reference}.",
                "run_request_reference",
            )
        if status not in JOB_STATUS_ORDER:
            return self._refuse(
                "job_status_unknown",
                "status must be one of queued, running, succeeded, failed.",
                "status",
            )
        if not isinstance(log_reference, str):
            return self._refuse(
                "invalid_argument_type",
                "log_reference must be a string as reported by the platform operator.",
                "log_reference",
            )
        if exit_code is not None:
            if isinstance(exit_code, bool) or not isinstance(exit_code, int):
                return self._refuse(
                    "invalid_argument_type", "exit_code must be an integer or null.", "exit_code"
                )
        if failure_reason is not None and not isinstance(failure_reason, str):
            return self._refuse(
                "invalid_argument_type",
                "failure_reason must be a string or null.",
                "failure_reason",
            )
        if run.status == "withdrawn":
            return self._refuse(
                "run_request_withdrawn",
                f"Run request {run_request_reference} is withdrawn and cannot be scheduled or "
                "reported on.",
                "run_request_reference",
            )
        mirror = run.job_status_mirror
        if mirror is None:
            if status != "queued":
                return self._refuse(
                    "job_status_regression",
                    f"The first reported status for {run_request_reference} must be queued; "
                    f"{status} would skip the scheduling event.",
                    "status",
                )
        else:
            latest = mirror.status
            if latest in ("succeeded", "failed"):
                return self._refuse(
                    "job_status_already_terminal",
                    f"{run_request_reference} already has a terminal {latest} status recorded.",
                    "status",
                )
            if JOB_STATUS_ORDER[status] <= JOB_STATUS_ORDER[latest]:
                return self._refuse(
                    "job_status_regression",
                    f"status {status} does not advance past the latest recorded status {latest}.",
                    "status",
                )

        now = self._now()
        report = JobStatusReport(
            status=status,
            at=now,
            log_reference=log_reference,
            exit_code=exit_code,
            failure_reason=failure_reason,
        )
        if mirror is None:
            run.job_status_mirror = JobStatusMirror(
                status=status,
                at=now,
                log_reference=log_reference,
                exit_code=exit_code,
                failure_reason=failure_reason,
                history=[report],
            )
        else:
            mirror.status = status
            mirror.at = now
            mirror.log_reference = log_reference
            mirror.exit_code = exit_code
            mirror.failure_reason = failure_reason
            mirror.history.append(report)
        self._append_event(
            "job_status_recorded",
            run_request_reference=run_request_reference,
            draft_reference=run.created_from_draft_reference,
        )
        return {
            "run_request_reference": run.run_request_reference,
            "status": run.status,
            "job_status_mirror": run.job_status_mirror.model_dump(),
            "withdrawal_window_open": False,
        }

    # -- listing -----------------------------------------------------------

    @tool
    def list_run_requests(
        self,
        record_type: Optional[Literal["draft", "run_request"]] = None,
        run_status: Optional[Literal["submitted", "withdrawn"]] = None,
        campaign: Optional[str] = None,
        dataset_revision_reference: Optional[str] = None,
        limit: int = DEFAULT_LIMIT,
        offset: int = 0,
    ) -> Dict[str, object]:
        """List drafts and run requests as the researcher's work queue, newest first.

        Args:
            record_type: Optional filter: draft or run_request. Omit to list both.
            run_status: Optional run-request status filter: submitted or withdrawn. Ignored
                for drafts.
            campaign: Optional exact campaign label filter.
            dataset_revision_reference: Optional exact filter on the cited dataset revision.
            limit: Page size, 1 to 100; defaults to 20.
            offset: Number of records to skip; defaults to 0.

        Returns:
            {"items": [...], "count": n, "limit": l, "offset": o}; each row carries its
            reference, type, status, configuration and, for run requests, the
            configuration_hash and has_job_status flag.
        """
        if record_type is not None and record_type not in ("draft", "run_request"):
            return self._refuse(
                "invalid_argument_type",
                "record_type must be draft or run_request.",
                "record_type",
            )
        if run_status is not None and run_status not in ("submitted", "withdrawn"):
            return self._refuse(
                "invalid_argument_type",
                "run_status must be submitted or withdrawn.",
                "run_status",
            )
        try:
            lim, off = _check_pagination(limit, offset)
        except DeskRefusal as refusal:
            return refusal.envelope()

        rows: List[Dict[str, object]] = []
        if record_type in (None, "draft"):
            for draft in self.config.drafts.values():
                rows.append(
                    {
                        "record_type": "draft",
                        "draft_reference": draft.draft_reference,
                        "run_request_reference": draft.run_request_reference,
                        "status": draft.status,
                        "configuration": draft.configuration.model_dump(),
                        "campaign": draft.campaign,
                        "operator_notes": draft.operator_notes,
                        "created_at": draft.created_at,
                        "updated_at": draft.updated_at,
                        "discarded_at": draft.discarded_at,
                    }
                )
        if record_type in (None, "run_request"):
            for run in self.config.run_requests.values():
                rows.append(
                    {
                        "record_type": "run_request",
                        "run_request_reference": run.run_request_reference,
                        "draft_reference": run.created_from_draft_reference,
                        "status": run.status,
                        "configuration_hash": run.configuration_hash,
                        "configuration": run.configuration.model_dump(),
                        "campaign": run.campaign,
                        "created_at": run.submitted_at,
                        "submitted_at": run.submitted_at,
                        "has_job_status": run.job_status_mirror is not None,
                    }
                )

        if run_status is not None:
            rows = [
                row
                for row in rows
                if row["record_type"] == "draft" or row["status"] == run_status
            ]
        if campaign is not None:
            rows = [row for row in rows if row.get("campaign") == campaign]
        if dataset_revision_reference is not None:
            rows = [
                row
                for row in rows
                if row.get("configuration", {}).get("dataset_revision_reference")  # type: ignore[union-attr]
                == dataset_revision_reference
            ]

        def sort_key(row: Dict[str, object]) -> str:
            return str(row.get("created_at") or "")

        rows.sort(key=lambda row: str(row.get("run_request_reference") or row.get("draft_reference") or ""))
        rows.sort(key=sort_key, reverse=True)
        total = len(rows)
        page = rows[off : off + lim]
        return {"items": page, "count": total, "limit": lim, "offset": off}

    @tool
    def list_run_request_events(
        self,
        run_request_reference: Optional[str] = None,
        draft_reference: Optional[str] = None,
        event_type: Optional[
            Literal[
                "revision_fact_recorded",
                "draft_created",
                "draft_updated",
                "draft_discarded",
                "submitted",
                "withdrawn",
                "job_status_recorded",
            ]
        ] = None,
        occurred_from: Optional[str] = None,
        occurred_to: Optional[str] = None,
        limit: int = DEFAULT_LIMIT,
        offset: int = 0,
    ) -> Dict[str, object]:
        """Read the append-only audit trail of drafts, submissions and mirrored statuses.

        Args:
            run_request_reference: Optional exact filter on the run request concerned.
            draft_reference: Optional exact filter on the draft concerned.
            event_type: Optional filter: revision_fact_recorded, draft_created, draft_updated,
                draft_discarded, submitted, withdrawn or job_status_recorded.
            occurred_from: Optional inclusive lower bound on the event instant, UTC ISO 8601.
            occurred_to: Optional inclusive upper bound on the event instant, UTC ISO 8601.
            limit: Page size, 1 to 100; defaults to 20.
            offset: Number of events to skip; defaults to 0.

        Returns:
            {"items": [...], "count": n, "limit": l, "offset": o} newest first; an unknown
            filter value yields an empty items array.
        """
        try:
            lim, off = _check_pagination(limit, offset)
        except DeskRefusal as refusal:
            return refusal.envelope()
        for name, value in (
            ("run_request_reference", run_request_reference),
            ("draft_reference", draft_reference),
            ("event_type", event_type),
        ):
            if value is not None and not isinstance(value, str):
                return self._refuse(
                    "invalid_argument_type", f"{name} must be a string.", name
                )
        for name, value in (("occurred_from", occurred_from), ("occurred_to", occurred_to)):
            if value is not None and not _instant_ok(value):
                return self._refuse(
                    "invalid_argument_type",
                    f"{name} must be a UTC ISO 8601 instant, for example 2026-07-20T14:00:00Z.",
                    name,
                )

        rows = list(self.config.events)
        if run_request_reference is not None:
            rows = [r for r in rows if r.run_request_reference == run_request_reference]
        if draft_reference is not None:
            rows = [r for r in rows if r.draft_reference == draft_reference]
        if event_type is not None:
            rows = [r for r in rows if r.event_type == event_type]
        if occurred_from is not None:
            low = _parse_instant(occurred_from)
            rows = [r for r in rows if _parse_instant(r.at) >= low]
        if occurred_to is not None:
            high = _parse_instant(occurred_to)
            rows = [r for r in rows if _parse_instant(r.at) <= high]
        rows.sort(key=lambda r: r.event_id, reverse=True)
        total = len(rows)
        page = rows[off : off + lim]
        return {
            "items": [row.model_dump() for row in page],
            "count": total,
            "limit": lim,
            "offset": off,
        }


# ---------------------------------------------------------------------------
# Authoring validation (Seed / Advance hook)
# ---------------------------------------------------------------------------


def _row_map(rows: List[Dict[str, object]], key: str) -> Dict[str, Dict[str, object]]:
    return {str(row[key]): row for row in rows}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of mirrored upstream facts."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'")

    dataset_rows = _row_map(after.get("dataset_revisions", {}).values(), "dataset_revision_reference")
    for ref, row in dataset_rows.items():
        checksum = row.get("checksum_value")
        if not isinstance(checksum, str) or not CHECKSUM_RE.match(checksum):
            raise ValueError(
                f"dataset revision {ref}: checksum_value must be 64 lowercase hex characters."
            )
        snapshot = row.get("snapshot_date")
        if not isinstance(snapshot, str) or not DATE_RE.match(snapshot):
            raise ValueError(
                f"dataset revision {ref}: snapshot_date must be YYYY-MM-DD, for example 2026-07-14."
            )
        try:
            if date.fromisoformat(snapshot).isoformat() != snapshot:
                raise ValueError
        except ValueError:
            raise ValueError(
                f"dataset revision {ref}: snapshot_date must be a real calendar date in "
                "YYYY-MM-DD form."
            )
        row_count = row.get("row_count")
        if isinstance(row_count, bool) or not isinstance(row_count, int) or row_count < 0:
            raise ValueError(
                f"dataset revision {ref}: row_count must be an integer of 0 or greater."
            )
        state = row.get("revision_state")
        if state not in ("published", "superseded", "retired"):
            raise ValueError(
                f"dataset revision {ref}: revision_state must be published, superseded or retired."
            )
        if row.get("checksum_algorithm") != "SHA-256":
            raise ValueError(
                f"dataset revision {ref}: checksum_algorithm must be 'SHA-256'."
            )
        pointer = row.get("superseded_by_revision_reference")
        if state == "superseded" and not pointer:
            raise ValueError(
                f"dataset revision {ref}: superseded revisions must name "
                "superseded_by_revision_reference."
            )

    model_rows = _row_map(after.get("model_revisions", {}).values(), "model_revision_reference")
    for ref, row in model_rows.items():
        count = row.get("parameter_count")
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ValueError(
                f"model revision {ref}: parameter_count must be an integer of 1 or greater."
            )
        number = row.get("revision_number")
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise ValueError(
                f"model revision {ref}: revision_number must be an integer of 1 or greater."
            )
        training_checksum = row.get("training_dataset_checksum")
        if not isinstance(training_checksum, str) or not CHECKSUM_RE.match(training_checksum):
            raise ValueError(
                f"model revision {ref}: training_dataset_checksum must be 64 lowercase hex "
                "characters."
            )
        state = row.get("publication_state")
        if state not in ("published", "superseded", "retired"):
            raise ValueError(
                f"model revision {ref}: publication_state must be published, superseded or retired."
            )
        pointer = row.get("superseded_by_revision_reference")
        if state == "superseded" and not pointer:
            raise ValueError(
                f"model revision {ref}: superseded revisions must name "
                "superseded_by_revision_reference."
            )

    for ref, row in _row_map(before.get("dataset_revisions", {}).values(), "dataset_revision_reference").items():
        new = dataset_rows.get(ref)
        if new is not None and new.get("snapshot_date") != row.get("snapshot_date"):
            raise ValueError(
                f"dataset revision {ref}: snapshot_date is fixed once mirrored; record a new "
                "revision reference instead."
            )


TOOL_CLASS = RunDesk
