"""ModelShelf - Ridgeway Model Lab's model-revision registry.

One signed-in operator (the lab's ML engineer) registers model identities, stages
and publishes immutable numbered revisions that cite one DataVault dataset
revision, answers citable-revision reads, and supersedes, retires or reinstates
revisions without erasing earlier ones.
"""

import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


ACTOR = "ml-engineer"
DEFAULT_LIMIT = 20
MAX_LIMIT = 100

ArchitectureCode = Literal[
    "decoder_dense_mha",
    "decoder_sparse_block_local",
    "decoder_sparse_bigbird",
    "decoder_sparse_sliding_window",
    "encoder_decoder_dense",
]
TaskCode = Literal["causal_lm", "masked_lm", "seq2seq"]
ParameterCountSource = Literal["safetensors_metadata", "config_estimate", "measured"]
PublicationState = Literal["published", "superseded", "retired"]
SupersessionReasonCode = Literal[
    "lineage_next_revision", "corrected_weights", "corrected_metadata"
]
RetirementReasonCode = Literal[
    "wrong_dataset_citation",
    "corrupt_weights",
    "superseded_incorrectly",
    "withdrawn_from_campaign",
]
EventType = Literal[
    "model_registered",
    "model_updated",
    "draft_staged",
    "draft_updated",
    "draft_discarded",
    "revision_published",
    "revision_superseded",
    "revision_retired",
    "revision_reinstated",
]

ARCHITECTURE_CATALOG: List[Dict[str, str]] = [
    {
        "code": "decoder_dense_mha",
        "display_name": "Dense multi-head decoder",
        "family": "decoder",
        "attention_pattern": "dense",
        "note": "Full multi-head self-attention in every layer; the dense baseline.",
    },
    {
        "code": "decoder_sparse_block_local",
        "display_name": "Block-local sparse decoder",
        "family": "decoder",
        "attention_pattern": "block_local_global",
        "note": "Local block attention plus global tokens.",
    },
    {
        "code": "decoder_sparse_bigbird",
        "display_name": "BigBird-style sparse decoder",
        "family": "decoder",
        "attention_pattern": "bigbird_random_global",
        "note": "Random, windowed and global attention combined in every layer.",
    },
    {
        "code": "decoder_sparse_sliding_window",
        "display_name": "Sliding-window sparse decoder",
        "family": "decoder",
        "attention_pattern": "sliding_window",
        "note": "Each token attends to a fixed window of neighbouring tokens.",
    },
    {
        "code": "encoder_decoder_dense",
        "display_name": "Dense encoder-decoder",
        "family": "encoder_decoder",
        "attention_pattern": "dense",
        "note": "Dense encoder and decoder stacks for sequence-to-sequence tasks.",
    },
]
ARCHITECTURE_CODES: List[str] = [entry["code"] for entry in ARCHITECTURE_CATALOG]
ARCH_BY_CODE: Dict[str, Dict[str, str]] = {entry["code"]: entry for entry in ARCHITECTURE_CATALOG}

PUBLICATION_STATES: List[str] = ["published", "superseded", "retired"]
CITABLE_STATES = ("published", "superseded")
TASKS: List[str] = ["causal_lm", "masked_lm", "seq2seq"]
SUPERSESSION_REASONS: List[str] = [
    "lineage_next_revision", "corrected_weights", "corrected_metadata"
]
RETIREMENT_REASONS: List[str] = [
    "wrong_dataset_citation",
    "corrupt_weights",
    "superseded_incorrectly",
    "withdrawn_from_campaign",
]
PARAMETER_COUNT_SOURCES: List[str] = [
    "safetensors_metadata", "config_estimate", "measured"
]
EVENT_TYPES: List[str] = [
    "model_registered",
    "model_updated",
    "draft_staged",
    "draft_updated",
    "draft_discarded",
    "revision_published",
    "revision_superseded",
    "revision_retired",
    "revision_reinstated",
]
CHECKSUM_RE = re.compile(r"^[0-9a-f]{64}$")

# Declared provenance copied verbatim from the data steward's DataVault revision.
DS_CAMPAIGN_REF = "ds_0002"
DS_CAMPAIGN_SHA = (
    "6f1c9a2b4d7e0f138a5c2e69b0d3f7412e8a6c159d4b7f023c6e1a8d5f0b2d94"
)
DS_PRECLEAN_REF = "ds_0001"
DS_PRECLEAN_SHA = (
    "1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f708192a3b4c5d6e7f809"
)
W_REV1 = "9c1e4f8a2b7d0e3f5a8c1b4d7e0f2a5c8b1d3f6a9c2e4b7d0f3a6c9e1b4d7f2a"
W_REV2 = "4b8d2f6a0c3e7b1d5f9a2c6e8b0d4f7a1c3e5b9d2f6a8c0e4b7d1f3a5c9e2b6d"
W_REV3 = "7e2a5c8f1b4d6a9c3e0f2b5d8a1c4e7f9b2d5a8c1e4f7b0d3a6c9e2f5b8d1a4c"
W_REV4 = "c4a7e1b3d6f8029a5c8e2b4d7f1a3c6e9b2d5f8a0c4e7b1d3f6a9c2e5b8d1f4a"
W_DNLM = "2d5a8c1f4b7e0a3d6c9f2b5e8a1d4c7f0b3e6a9d2c5f8b1e4a7d0c3f6b9e2a5d"
for _name, _value in (("DS_CAMPAIGN_SHA", DS_CAMPAIGN_SHA), ("DS_PRECLEAN_SHA", DS_PRECLEAN_SHA),
                      ("W_REV1", W_REV1), ("W_REV2", W_REV2), ("W_REV3", W_REV3),
                      ("W_REV4", W_REV4), ("W_DNLM", W_DNLM)):
    if not CHECKSUM_RE.match(_value):
        raise ValueError(f"{_name} must be a lowercase 64-hex SHA-256 constant, got {len(_value)} chars")

FROZEN_REVISION_FIELDS = [
    "revision_id",
    "revision_reference",
    "model_id",
    "model_code",
    "revision_number",
    "architecture_code",
    "parameter_count",
    "parameter_count_source",
    "training_dataset_revision_reference",
    "training_dataset_checksum",
    "source_reference",
    "weights_sha256",
    "published_at",
    "published_by",
    "published_from_draft_reference",
    "notes",
]


class ArchitectureCatalogEntry(BaseModel):
    """Fixed lab reference data grounding architecture_code values."""

    code: str = Field(description="Closed catalog code, e.g. decoder_sparse_block_local.")
    display_name: str = Field(description="Human display name of the architecture.")
    family: str = Field(description="decoder or encoder_decoder.")
    attention_pattern: str = Field(description="Attention pattern label.")
    note: str = Field(description="One-line note explaining the sparse behaviour.")


class Model(BaseModel):
    """Durable identity of one model the lab trains."""

    model_id: str = Field(description="Registry identity such as mdl_0001.")
    model_code: str = Field(description="Stable uppercase unique code such as SPLM-1B.")
    name: str = Field(description="Human display name.")
    description: str = Field(default="", description="Free-text description; empty when never supplied.")
    owner: str = Field(description="Lab group accountable for the model.")
    task: TaskCode = Field(description="Closed task catalog value.")
    license_code: str = Field(default="apache-2.0", description="SPDX-style license identifier.")
    current_revision_id: Optional[str] = Field(
        default=None, description="The revision the engineer designates current, or null."
    )
    created_at: str = Field(description="UTC ISO-8601 instant of registration.")
    updated_at: str = Field(description="UTC ISO-8601 instant of the last descriptive or designation change.")


class ModelRevision(BaseModel):
    """Immutable published revision a researcher cites and RunDesk hashes verbatim."""

    revision_id: str = Field(description="Registry identity such as mrev_000001.")
    revision_reference: str = Field(description="Citable reference rev_<lowercased model_code>-<number>.")
    model_id: str = Field(description="Owning model identity.")
    model_code: str = Field(description="Code of the owning model.")
    revision_number: int = Field(ge=1, description="Monotonic per-model number assigned only at publish.")
    architecture_code: ArchitectureCode = Field(description="Closed catalog code; frozen at publish.")
    parameter_count: int = Field(gt=0, description="Total parameters as a whole number (not millions).")
    parameter_count_source: ParameterCountSource = Field(description="Where the count came from.")
    training_dataset_revision_reference: str = Field(
        description="DataVault dataset revision reference copied verbatim."
    )
    training_dataset_checksum: Optional[str] = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", description="Declared lowercase 64-hex SHA-256, or null."
    )
    source_reference: str = Field(description="Where the weights live.")
    weights_sha256: Optional[str] = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", description="Lowercase 64-hex weights checksum, or null."
    )
    publication_state: PublicationState = Field(description="published, superseded or retired.")
    published_at: str = Field(description="UTC instant recorded at publish; frozen.")
    published_by: str = Field(description="Actor recorded at publish.")
    published_from_draft_reference: str = Field(description="Draft consumed by publish_model_revision.")
    superseded_by_revision_id: Optional[str] = None
    superseded_by_revision_reference: Optional[str] = None
    superseded_at: Optional[str] = None
    supersession_reason_code: Optional[SupersessionReasonCode] = None
    supersession_note: Optional[str] = None
    retired_at: Optional[str] = None
    retirement_reason_code: Optional[RetirementReasonCode] = None
    retirement_note: Optional[str] = None
    reinstated_at: Optional[str] = None
    reinstatement_note: Optional[str] = None
    notes: str = Field(default="", description="Engineer note carried from the draft.")


class ModelRevisionDraft(BaseModel):
    """Staged, unpublished material facts; invisible to every other member."""

    draft_reference: str = Field(description="draft_000001-style reference, monotonic and never reused.")
    model_id: str = Field(description="Model the revision would be published under.")
    architecture_code: ArchitectureCode = Field(description="Closed catalog code.")
    parameter_count: int = Field(gt=0, description="Total parameters as a positive whole number.")
    parameter_count_source: ParameterCountSource = Field(description="Where the count came from.")
    training_dataset_revision_reference: str = Field(description="DataVault revision reference, stored verbatim.")
    training_dataset_checksum: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    source_reference: str = Field(description="Object-store URI or repo_id@commit_sha.")
    weights_sha256: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    notes: str = ""
    staged_by: str = Field(description="Actor that staged the draft.")
    created_at: str = Field(description="UTC instant of staging.")
    updated_at: str = Field(description="UTC instant of the last wholesale replacement.")


class ModelEvent(BaseModel):
    """Append-only audit row."""

    event_id: str = Field(description="evt_000001-style monotonic identity.")
    event_type: EventType
    model_id: Optional[str] = None
    revision_id: Optional[str] = None
    draft_reference: Optional[str] = None
    at: str = Field(description="UTC ISO-8601 instant recorded from the environment clock.")
    actor: str = Field(description="Actor that caused the event.")
    reason_code: Optional[str] = None
    note: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)


def _instant(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _page(items: List[dict], limit: int, offset: int) -> dict:
    return {
        "items": items[offset:offset + limit],
        "total": len(items),
        "limit": limit,
        "offset": offset,
    }


def _check_page(limit: int, offset: int) -> Optional[dict]:
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > MAX_LIMIT:
        return _err("invalid_request", "limit must be between 1 and 100.", "limit")
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        return _err("invalid_request", "offset must be zero or greater.", "offset")
    return None


def _model_out(model: Model) -> dict:
    return {
        "model_id": model.model_id,
        "model_code": model.model_code,
        "name": model.name,
        "description": model.description,
        "owner": model.owner,
        "task": model.task,
        "license_code": model.license_code,
        "current_revision_id": model.current_revision_id,
        "created_at": model.created_at,
        "updated_at": model.updated_at,
    }


def _revision_full(revision: ModelRevision, model: Optional[Model]) -> dict:
    entry = ARCH_BY_CODE.get(revision.architecture_code)
    return {
        "revision_id": revision.revision_id,
        "revision_reference": revision.revision_reference,
        "model_id": revision.model_id,
        "model_code": revision.model_code,
        "revision_number": revision.revision_number,
        "architecture_code": revision.architecture_code,
        "architecture_display_name": entry["display_name"] if entry else None,
        "parameter_count": revision.parameter_count,
        "parameter_count_source": revision.parameter_count_source,
        "training_dataset_revision_reference": revision.training_dataset_revision_reference,
        "training_dataset_checksum": revision.training_dataset_checksum,
        "source_reference": revision.source_reference,
        "weights_sha256": revision.weights_sha256,
        "publication_state": revision.publication_state,
        "citable": revision.publication_state in CITABLE_STATES,
        "current": bool(model is not None and model.current_revision_id == revision.revision_id),
        "published_at": revision.published_at,
        "published_by": revision.published_by,
        "published_from_draft_reference": revision.published_from_draft_reference,
        "superseded_by_revision_id": revision.superseded_by_revision_id,
        "superseded_by_revision_reference": revision.superseded_by_revision_reference,
        "superseded_at": revision.superseded_at,
        "supersession_reason_code": revision.supersession_reason_code,
        "supersession_note": revision.supersession_note,
        "retired_at": revision.retired_at,
        "retirement_reason_code": revision.retirement_reason_code,
        "retirement_note": revision.retirement_note,
        "reinstated_at": revision.reinstated_at,
        "reinstatement_note": revision.reinstatement_note,
        "notes": revision.notes,
    }


def _draft_out(draft: ModelRevisionDraft, models: Dict[str, Model]) -> dict:
    model = models.get(draft.model_id)
    return {
        "draft_reference": draft.draft_reference,
        "model_id": draft.model_id,
        "model_code": model.model_code if model is not None else None,
        "architecture_code": draft.architecture_code,
        "parameter_count": draft.parameter_count,
        "parameter_count_source": draft.parameter_count_source,
        "training_dataset_revision_reference": draft.training_dataset_revision_reference,
        "training_dataset_checksum": draft.training_dataset_checksum,
        "source_reference": draft.source_reference,
        "weights_sha256": draft.weights_sha256,
        "notes": draft.notes,
        "staged_by": draft.staged_by,
        "created_at": draft.created_at,
        "updated_at": draft.updated_at,
    }


def _event_out(event: ModelEvent) -> dict:
    return {
        "event_id": event.event_id,
        "event_type": event.event_type,
        "model_id": event.model_id,
        "revision_id": event.revision_id,
        "draft_reference": event.draft_reference,
        "at": event.at,
        "actor": event.actor,
        "reason_code": event.reason_code,
        "note": event.note,
        "changed_fields": list(event.changed_fields),
    }


def _opening_models() -> Dict[str, Model]:
    rows = [
        Model(
            model_id="mdl_0001",
            model_code="SPLM-1B",
            name="SPLM 1B sparse-attention language model",
            description="July 2026 sparse-attention campaign base.",
            owner="Ridgeway LM Group",
            task="causal_lm",
            license_code="apache-2.0",
            current_revision_id="mrev_000003",
            created_at="2026-06-02T15:10:00+00:00",
            updated_at="2026-07-16T19:40:00+00:00",
        ),
        Model(
            model_id="mdl_0002",
            model_code="SPLM-350M",
            name="SPLM 350M sparse-attention language model",
            description="Small sparse-attention variant for queue-friendly comparisons.",
            owner="Ridgeway LM Group",
            task="causal_lm",
            license_code="apache-2.0",
            current_revision_id="mrev_000004",
            created_at="2026-06-10T16:45:00+00:00",
            updated_at="2026-07-10T18:22:00+00:00",
        ),
        Model(
            model_id="mdl_0003",
            model_code="DNLM-1B",
            name="DNLM 1B dense baseline language model",
            description="Dense multi-head baseline used to calibrate sparse-attention gains.",
            owner="Ridgeway LM Group",
            task="causal_lm",
            license_code="apache-2.0",
            current_revision_id=None,
            created_at="2026-06-25T14:20:00+00:00",
            updated_at="2026-07-09T20:15:00+00:00",
        ),
    ]
    return {row.model_id: row for row in rows}


def _opening_revisions() -> Dict[str, ModelRevision]:
    rows = [
        ModelRevision(
            revision_id="mrev_000001",
            revision_reference="rev_splm-1b-1",
            model_id="mdl_0001",
            model_code="SPLM-1B",
            revision_number=1,
            architecture_code="decoder_sparse_block_local",
            parameter_count=7986122752,
            parameter_count_source="config_estimate",
            training_dataset_revision_reference=DS_CAMPAIGN_REF,
            training_dataset_checksum=DS_CAMPAIGN_SHA,
            source_reference="s3://ridgeway-models/splm-1b/rev1",
            weights_sha256=W_REV1,
            publication_state="superseded",
            published_at="2026-06-20T17:00:00+00:00",
            published_by=ACTOR,
            published_from_draft_reference="draft_000000",
            superseded_by_revision_id="mrev_000002",
            superseded_by_revision_reference="rev_splm-1b-2",
            superseded_at="2026-07-08T16:05:00+00:00",
            supersession_reason_code="lineage_next_revision",
            supersession_note="Second revision continues the sparse-attention lineage.",
            notes="First published sparse-attention revision.",
        ),
        ModelRevision(
            revision_id="mrev_000002",
            revision_reference="rev_splm-1b-2",
            model_id="mdl_0001",
            model_code="SPLM-1B",
            revision_number=2,
            architecture_code="decoder_sparse_block_local",
            parameter_count=8030261248,
            parameter_count_source="safetensors_metadata",
            training_dataset_revision_reference=DS_CAMPAIGN_REF,
            training_dataset_checksum=DS_CAMPAIGN_SHA,
            source_reference="s3://ridgeway-models/splm-1b/rev2",
            weights_sha256=W_REV2,
            publication_state="published",
            published_at="2026-07-08T16:05:00+00:00",
            published_by=ACTOR,
            published_from_draft_reference="draft_000000",
            notes="Block-local sparse decoder on the campaign dataset revision.",
        ),
        ModelRevision(
            revision_id="mrev_000003",
            revision_reference="rev_splm-1b-3",
            model_id="mdl_0001",
            model_code="SPLM-1B",
            revision_number=3,
            architecture_code="decoder_sparse_sliding_window",
            parameter_count=8030261248,
            parameter_count_source="safetensors_metadata",
            training_dataset_revision_reference=DS_CAMPAIGN_REF,
            training_dataset_checksum=DS_CAMPAIGN_SHA,
            source_reference="s3://ridgeway-models/splm-1b/rev3",
            weights_sha256=W_REV3,
            publication_state="published",
            published_at="2026-07-16T19:40:00+00:00",
            published_by=ACTOR,
            published_from_draft_reference="draft_000000",
            notes="Sliding-window sparse decoder on the campaign dataset revision.",
        ),
        ModelRevision(
            revision_id="mrev_000004",
            revision_reference="rev_splm-350m-1",
            model_id="mdl_0002",
            model_code="SPLM-350M",
            revision_number=1,
            architecture_code="decoder_sparse_bigbird",
            parameter_count=352241664,
            parameter_count_source="safetensors_metadata",
            training_dataset_revision_reference=DS_CAMPAIGN_REF,
            training_dataset_checksum=DS_CAMPAIGN_SHA,
            source_reference="ridgeway/splm-350m-bigbird@3f9c1a2b4d5e6f708192a3b4c5d6e7f8091a2b3c",
            weights_sha256=None,
            publication_state="published",
            published_at="2026-07-10T18:22:00+00:00",
            published_by=ACTOR,
            published_from_draft_reference="draft_000000",
            notes="Commit-pinned BigBird-style variant; no separate weights checksum.",
        ),
        ModelRevision(
            revision_id="mrev_000005",
            revision_reference="rev_dnlm-1b-1",
            model_id="mdl_0003",
            model_code="DNLM-1B",
            revision_number=1,
            architecture_code="decoder_dense_mha",
            parameter_count=1048576000,
            parameter_count_source="measured",
            training_dataset_revision_reference=DS_PRECLEAN_REF,
            training_dataset_checksum=DS_PRECLEAN_SHA,
            source_reference="s3://ridgeway-models/dnlm-1b/rev1",
            weights_sha256=W_DNLM,
            publication_state="retired",
            published_at="2026-07-02T16:30:00+00:00",
            published_by=ACTOR,
            published_from_draft_reference="draft_000000",
            retired_at="2026-07-09T20:15:00+00:00",
            retirement_reason_code="wrong_dataset_citation",
            retirement_note="Cited the pre-cleaning dataset revision instead of the campaign snapshot.",
            notes="Dense baseline revision.",
        ),
    ]
    return {row.revision_id: row for row in rows}


def _opening_drafts() -> Dict[str, ModelRevisionDraft]:
    rows = [
        ModelRevisionDraft(
            draft_reference="draft_000001",
            model_id="mdl_0001",
            architecture_code="decoder_sparse_sliding_window",
            parameter_count=8030261248,
            parameter_count_source="safetensors_metadata",
            training_dataset_revision_reference=DS_CAMPAIGN_REF,
            training_dataset_checksum=DS_CAMPAIGN_SHA,
            source_reference="s3://ridgeway-models/splm-1b/rev4",
            weights_sha256=W_REV4,
            notes="Fourth SPLM-1B revision staged for the July review.",
            staged_by=ACTOR,
            created_at="2026-07-17T15:20:00+00:00",
            updated_at="2026-07-17T15:20:00+00:00",
        ),
    ]
    return {row.draft_reference: row for row in rows}


def _opening_events() -> Dict[str, ModelEvent]:
    rows = [
        ("model_registered", "mdl_0001", None, None, "2026-06-02T15:10:00+00:00", None, None,
         ["model_id", "model_code", "name", "owner", "task", "created_at", "updated_at"]),
        ("model_registered", "mdl_0002", None, None, "2026-06-10T16:45:00+00:00", None, None,
         ["model_id", "model_code", "name", "owner", "task", "created_at", "updated_at"]),
        ("model_registered", "mdl_0003", None, None, "2026-06-25T14:20:00+00:00", None, None,
         ["model_id", "model_code", "name", "owner", "task", "created_at", "updated_at"]),
        ("revision_published", "mdl_0001", "mrev_000001", "draft_000000", "2026-06-20T17:00:00+00:00", None, None,
         ["revision_id", "revision_reference", "revision_number", "publication_state", "published_at"]),
        ("revision_published", "mdl_0001", "mrev_000002", "draft_000000", "2026-07-08T16:05:00+00:00", None, None,
         ["revision_id", "revision_reference", "revision_number", "publication_state", "published_at"]),
        ("revision_superseded", "mdl_0001", "mrev_000001", None, "2026-07-08T16:05:00+00:00",
         "lineage_next_revision", "Second revision continues the sparse-attention lineage.",
         ["publication_state", "superseded_by_revision_id", "superseded_by_revision_reference",
          "superseded_at", "supersession_reason_code"]),
        ("revision_published", "mdl_0002", "mrev_000004", "draft_000000", "2026-07-10T18:22:00+00:00", None, None,
         ["revision_id", "revision_reference", "revision_number", "publication_state", "published_at"]),
        ("revision_published", "mdl_0003", "mrev_000005", "draft_000000", "2026-07-02T16:30:00+00:00", None, None,
         ["revision_id", "revision_reference", "revision_number", "publication_state", "published_at"]),
        ("revision_retired", "mdl_0003", "mrev_000005", None, "2026-07-09T20:15:00+00:00",
         "wrong_dataset_citation",
         "Cited the pre-cleaning dataset revision instead of the campaign snapshot.",
         ["publication_state", "retired_at", "retirement_reason_code", "retirement_note"]),
        ("revision_published", "mdl_0001", "mrev_000003", "draft_000000", "2026-07-16T19:40:00+00:00", None, None,
         ["revision_id", "revision_reference", "revision_number", "publication_state", "published_at"]),
        ("draft_staged", "mdl_0001", None, "draft_000001", "2026-07-17T15:20:00+00:00", None,
         "Fourth SPLM-1B revision staged for the July review.",
         ["draft_reference", "model_id", "architecture_code", "parameter_count",
          "training_dataset_revision_reference", "source_reference"]),
    ]
    out: Dict[str, ModelEvent] = {}
    for index, row in enumerate(rows, start=1):
        event_id = f"evt_{index:06d}"
        event_type, model_id, revision_id, draft_reference, at, reason, note, fields = row
        out[event_id] = ModelEvent(
            event_id=event_id,
            event_type=event_type,
            model_id=model_id,
            revision_id=revision_id,
            draft_reference=draft_reference,
            at=at,
            actor=ACTOR,
            reason_code=reason,
            note=note,
            changed_fields=list(fields),
        )
    return out


def _alloc_model_id(cfg: "MainModel") -> str:
    seq = cfg.model_seq
    while True:
        seq += 1
        candidate = f"mdl_{seq:04d}"
        if candidate not in cfg.models:
            break
    cfg.model_seq = seq
    return candidate


def _alloc_revision_id(cfg: "MainModel") -> str:
    seq = cfg.revision_seq
    while True:
        seq += 1
        candidate = f"mrev_{seq:06d}"
        if candidate not in cfg.revisions:
            break
    cfg.revision_seq = seq
    return candidate


def _alloc_draft_reference(cfg: "MainModel") -> str:
    seq = cfg.draft_seq
    while True:
        seq += 1
        candidate = f"draft_{seq:06d}"
        if candidate not in cfg.drafts:
            break
    cfg.draft_seq = seq
    return candidate


def _alloc_event_id(cfg: "MainModel") -> str:
    seq = cfg.event_seq
    while True:
        seq += 1
        candidate = f"evt_{seq:06d}"
        if candidate not in cfg.events:
            break
    cfg.event_seq = seq
    return candidate


def _append_event(cfg: "MainModel", event_type: str, model_id: Optional[str],
                  revision_id: Optional[str], draft_reference: Optional[str],
                  changed_fields: List[str], reason_code: Optional[str] = None,
                  note: Optional[str] = None) -> str:
    event_id = _alloc_event_id(cfg)
    cfg.events[event_id] = ModelEvent(
        event_id=event_id,
        event_type=event_type,
        model_id=model_id,
        revision_id=revision_id,
        draft_reference=draft_reference,
        at=cfg.current_time,
        actor=ACTOR,
        reason_code=reason_code,
        note=note,
        changed_fields=list(changed_fields),
    )
    return event_id


def _touch_model(cfg: "MainModel", model_id: str) -> None:
    """Refreshes a model's updated_at to the environment clock."""
    cfg.models[model_id].updated_at = cfg.current_time


def _validate_draft_inputs(model_id: str, architecture_code: str, parameter_count: int,
                           parameter_count_source: str,
                           training_dataset_revision_reference: str,
                           source_reference: str,
                           training_dataset_checksum: Optional[str],
                           weights_sha256: Optional[str],
                           notes: Optional[str]):
    """Returns (error, payload) for the material fields of a draft."""
    if not isinstance(model_id, str) or not model_id.strip():
        return _err("invalid_request", "model_id must be a non-empty registry identity such as mdl_0001.", "model_id"), None
    if not isinstance(architecture_code, str) or architecture_code not in ARCHITECTURE_CODES:
        return _err("unknown_architecture_code",
                    f"architecture_code {architecture_code!r} is not in the architecture catalog; see get_reference_data.",
                    "architecture_code"), None
    if not isinstance(parameter_count, int) or isinstance(parameter_count, bool) or parameter_count <= 0:
        return _err("invalid_parameter_count",
                    "parameter_count must be a positive whole number of parameters, e.g. 8030261248 (not millions).",
                    "parameter_count"), None
    if not isinstance(parameter_count_source, str) or parameter_count_source not in PARAMETER_COUNT_SOURCES:
        return _err("unknown_parameter_count_source",
                    f"parameter_count_source {parameter_count_source!r} is not one of {', '.join(PARAMETER_COUNT_SOURCES)}.",
                    "parameter_count_source"), None
    if not isinstance(training_dataset_revision_reference, str) or not training_dataset_revision_reference.strip():
        return _err("invalid_training_dataset_revision_reference",
                    "training_dataset_revision_reference must be a non-empty DataVault revision reference.",
                    "training_dataset_revision_reference"), None
    if not isinstance(source_reference, str) or not source_reference.strip():
        return _err("invalid_source_reference",
                    "source_reference must be a non-empty object-store URI or repo_id@commit_sha.",
                    "source_reference"), None
    for name, value in (("training_dataset_checksum", training_dataset_checksum),
                        ("weights_sha256", weights_sha256)):
        if value is not None and (not isinstance(value, str) or not CHECKSUM_RE.match(value)):
            return _err("invalid_checksum",
                        f"{name} must be a lowercase 64-hex SHA-256 string, or omitted.",
                        name), None
    if notes is not None and not isinstance(notes, str):
        return _err("invalid_request", "notes must be a string.", "notes"), None
    payload = {
        "model_id": model_id,
        "architecture_code": architecture_code,
        "parameter_count": parameter_count,
        "parameter_count_source": parameter_count_source,
        "training_dataset_revision_reference": training_dataset_revision_reference,
        "training_dataset_checksum": training_dataset_checksum,
        "source_reference": source_reference,
        "weights_sha256": weights_sha256,
        "notes": notes if notes is not None else "",
    }
    return None, payload


class MainModel(BaseModel):
    """Complete ModelShelf state."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00",
                              description="Current UTC instant owned by the runtime.")
    models: Dict[str, Model] = Field(default_factory=_opening_models)
    revisions: Dict[str, ModelRevision] = Field(default_factory=_opening_revisions)
    drafts: Dict[str, ModelRevisionDraft] = Field(default_factory=_opening_drafts)
    events: Dict[str, ModelEvent] = Field(default_factory=_opening_events)
    model_seq: int = 3
    revision_seq: int = 5
    draft_seq: int = 1
    event_seq: int = 11


AUTHORING_POLICY = {
    "seed": ["/models", "/revisions", "/drafts", "/events"],
    "advance": [],
    "protected": ["/current_time"],
    "collections": {
        "/models": {"key": "model_id", "counter": "/model_seq", "counter_prefix": "mdl_"},
        "/revisions": {"key": "revision_id", "counter": "/revision_seq", "counter_prefix": "mrev_"},
        "/drafts": {"key": "draft_reference", "counter": "/draft_seq", "counter_prefix": "draft_"},
        "/events": {"key": "event_id", "counter": "/event_seq", "counter_prefix": "evt_"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the ModelShelf state."""
    after_models = after.get("models", {}) or {}
    after_revisions = after.get("revisions", {}) or {}
    before_revisions = before.get("revisions", {}) or {}

    seen_numbers: Dict[tuple, str] = {}
    seen_references: Dict[str, str] = {}
    for revision_id, revision in after_revisions.items():
        model_id = revision.get("model_id")
        model = after_models.get(model_id)
        if model is None:
            raise ValueError(
                f"revision {revision_id} cites model_id {model_id!r}, which is not registered; "
                f"add model {model_id!r} or cite one of {sorted(after_models)}"
            )
        if revision.get("model_code") != model.get("model_code"):
            raise ValueError(
                f"revision {revision_id} model_code {revision.get('model_code')!r} must equal "
                f"model {model_id} model_code {model.get('model_code')!r}"
            )
        number_key = (model_id, revision.get("revision_number"))
        if number_key in seen_numbers:
            raise ValueError(
                f"revision {revision_id} reuses revision_number {revision.get('revision_number')!r} "
                f"of {seen_numbers[number_key]} on model {model_id}; numbers are never reused"
            )
        seen_numbers[number_key] = revision_id
        reference = revision.get("revision_reference")
        if reference in seen_references:
            raise ValueError(
                f"revision {revision_id} reuses revision_reference {reference!r} of "
                f"{seen_references[reference]}; references are stable and unique"
            )
        seen_references[reference] = revision_id
        replacement_id = revision.get("superseded_by_revision_id")
        if replacement_id is not None:
            replacement = after_revisions.get(replacement_id)
            if replacement is None:
                raise ValueError(
                    f"revision {revision_id} cites superseded_by_revision_id {replacement_id!r}, "
                    f"which does not exist; cite one of {sorted(after_revisions)} or null"
                )
            if replacement.get("model_id") != model_id:
                raise ValueError(
                    f"revision {revision_id} is superseded by {replacement_id} of model "
                    f"{replacement.get('model_id')!r}; the replacement must belong to model {model_id}"
                )
            if revision.get("superseded_by_revision_reference") != replacement.get("revision_reference"):
                raise ValueError(
                    f"revision {revision_id} superseded_by_revision_reference "
                    f"{revision.get('superseded_by_revision_reference')!r} must equal the reference "
                    f"{replacement.get('revision_reference')!r} of {replacement_id}"
                )

    for model_id, model in after_models.items():
        current_id = model.get("current_revision_id")
        if current_id is None:
            continue
        current = after_revisions.get(current_id)
        if current is None:
            raise ValueError(
                f"model {model_id} current_revision_id {current_id!r} does not exist; "
                f"cite one of its revisions or null"
            )
        if current.get("model_id") != model_id:
            raise ValueError(
                f"model {model_id} current_revision_id {current_id} belongs to model "
                f"{current.get('model_id')!r}; the designation must be one of its own revisions"
            )
        if current.get("publication_state") == "retired":
            raise ValueError(
                f"model {model_id} current_revision_id {current_id} is retired; "
                f"point it at a citable revision or null"
            )

    for draft_reference, draft in (after.get("drafts", {}) or {}).items():
        if draft.get("model_id") not in after_models:
            raise ValueError(
                f"draft {draft_reference} targets model_id {draft.get('model_id')!r}, which is not registered; "
                f"cite one of {sorted(after_models)}"
            )

    for revision_id, old in before_revisions.items():
        new = after_revisions.get(revision_id)
        if new is None:
            raise ValueError(
                f"published revision {revision_id} cannot be deleted; retire it instead so its history stays readable"
            )
        for field_name in FROZEN_REVISION_FIELDS:
            if old.get(field_name) != new.get(field_name):
                raise ValueError(
                    f"revision {revision_id} field {field_name} is frozen at publication: "
                    f"was {old.get(field_name)!r}, cannot become {new.get(field_name)!r}; "
                    f"publish a replacement revision instead"
                )

    before_events = before.get("events", {}) or {}
    after_events = after.get("events", {}) or {}
    for event_id, event in before_events.items():
        if after_events.get(event_id) != event:
            raise ValueError(
                f"event {event_id} is append-only and cannot be edited or removed; append a new event instead"
            )


class ModelShelf:
    """Ridgeway Model Lab's model-revision registry."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _now(self) -> str:
        return self.config.current_time

    def _model_revisions(self, model_id: str) -> List[ModelRevision]:
        return [r for r in self.config.revisions.values() if r.model_id == model_id]

    def _next_revision_number(self, model_id: str) -> int:
        numbers = [r.revision_number for r in self._model_revisions(model_id)]
        return (max(numbers) + 1) if numbers else 1

    def _revision_by_reference(self, reference: str) -> Optional[ModelRevision]:
        for revision in self.config.revisions.values():
            if revision.revision_reference == reference:
                return revision
        return None

    def _highest_citable(self, model_id: str, exclude: Optional[str] = None) -> Optional[ModelRevision]:
        return self._highest_citable_in(self.config, model_id, exclude)

    def _highest_citable_in(self, cfg: MainModel, model_id: str,
                            exclude: Optional[str] = None) -> Optional[ModelRevision]:
        candidates = [
            r for r in cfg.revisions.values()
            if r.model_id == model_id and r.publication_state in CITABLE_STATES
            and r.revision_id != exclude
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda r: r.revision_number)

    def _candidate(self) -> MainModel:
        """A deep copy of the live state to mutate and validate before installing."""
        return MainModel(**self.config.model_dump())

    def _commit(self, candidate: MainModel):
        """Validate the complete candidate state and install it, or return an error."""
        try:
            checked = MainModel(**candidate.model_dump())
        except Exception as exc:  # noqa: BLE001 - any schema violation refuses the call
            return _err("invalid_state", f"The resulting state is not valid: {exc}")
        self.config = checked
        return None

    # ------------------------------------------------------------------
    # reads
    # ------------------------------------------------------------------
    @tool
    def get_reference_data(self) -> dict:
        """Returns the fixed lab reference data needed to build a valid draft and read a citation.

        Returns:
            dict: `architecture_catalog` (code, display_name, family, attention_pattern, note),
            `publication_states`, `tasks`, `supersession_reason_codes`, `retirement_reason_codes`,
            `parameter_count_sources`, `parameter_count_unit`, `revision_reference_format`,
            `checksum_rule`, `pagination` (default_limit, max_limit) and the signed-in `actor`.
        """
        return {
            "architecture_catalog": [dict(entry) for entry in ARCHITECTURE_CATALOG],
            "publication_states": list(PUBLICATION_STATES),
            "tasks": list(TASKS),
            "supersession_reason_codes": list(SUPERSESSION_REASONS),
            "retirement_reason_codes": list(RETIREMENT_REASONS),
            "parameter_count_sources": list(PARAMETER_COUNT_SOURCES),
            "parameter_count_unit": "parameters",
            "revision_reference_format": "rev_<lowercased model_code>-<revision_number>",
            "checksum_rule": "lowercase 64-hex SHA-256",
            "pagination": {"default_limit": DEFAULT_LIMIT, "max_limit": MAX_LIMIT},
            "actor": ACTOR,
        }

    @tool
    def list_models(
        self,
        query: Optional[str] = None,
        task: Optional[Literal["causal_lm", "masked_lm", "seq2seq"]] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Lists model identities newest-first with their designated current revision.

        Args:
            query: Case-insensitive substring matched against model_code and name.
            task: Restrict to one task: `causal_lm`, `masked_lm` or `seq2seq`.
            limit: Page size, 1-100; defaults to 20.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            dict: `items` rows with model identity, `current_revision_id`,
            `current_revision_reference`, `current_publication_state` and `revision_count`,
            plus `total`, `limit` and `offset` for the next page.
        """
        page_limit = DEFAULT_LIMIT if limit is None else limit
        page_offset = 0 if offset is None else offset
        problem = _check_page(page_limit, page_offset)
        if problem:
            return problem
        if task is not None and task not in TASKS:
            return _err("invalid_request", f"task {task!r} is not one of {', '.join(TASKS)}.", "task")
        if query is not None and not isinstance(query, str):
            return _err("invalid_request", "query must be a string.", "query")

        rows = list(self.config.models.values())
        if task is not None:
            rows = [row for row in rows if row.task == task]
        if query is not None and query.strip():
            needle = query.strip().lower()
            rows = [
                row for row in rows
                if needle in row.model_code.lower() or needle in row.name.lower()
            ]
        rows.sort(key=lambda row: (_instant(row.created_at), row.model_id), reverse=True)

        items = []
        for model in rows:
            current = (
                self.config.revisions.get(model.current_revision_id)
                if model.current_revision_id else None
            )
            items.append({
                "model_id": model.model_id,
                "model_code": model.model_code,
                "name": model.name,
                "task": model.task,
                "owner": model.owner,
                "current_revision_id": model.current_revision_id,
                "current_revision_reference": current.revision_reference if current else None,
                "current_publication_state": current.publication_state if current else None,
                "revision_count": len(self._model_revisions(model.model_id)),
            })
        return _page(items, page_limit, page_offset)

    @tool
    def get_model(self, model_id: str) -> dict:
        """Reads one model's identity plus a summary and ordered chain of its revisions.

        Args:
            model_id: Registry identity from register_model or list_models, e.g. `mdl_0001`.

        Returns:
            dict: `model`, `revision_summary` (counts per publication state, highest number,
            staged drafts) and `revisions` chain rows newest-number-first with reference, number,
            state, architecture and published instant.
        """
        if not isinstance(model_id, str) or not model_id.strip():
            return _err("invalid_request", "model_id must be a non-empty registry identity.", "model_id")
        model = self.config.models.get(model_id)
        if model is None:
            return _err("model_not_found", f"No model with model_id {model_id}.", "model_id")
        revisions = sorted(self._model_revisions(model_id), key=lambda r: r.revision_number, reverse=True)
        summary = {
            "published": sum(1 for r in revisions if r.publication_state == "published"),
            "superseded": sum(1 for r in revisions if r.publication_state == "superseded"),
            "retired": sum(1 for r in revisions if r.publication_state == "retired"),
            "highest_revision_number": max((r.revision_number for r in revisions), default=0),
            "staged_drafts": sum(1 for d in self.config.drafts.values() if d.model_id == model_id),
        }
        chain = [
            {
                "revision_id": r.revision_id,
                "revision_reference": r.revision_reference,
                "revision_number": r.revision_number,
                "publication_state": r.publication_state,
                "architecture_code": r.architecture_code,
                "published_at": r.published_at,
            }
            for r in revisions
        ]
        return {"model": _model_out(model), "revision_summary": summary, "revisions": chain}

    @tool
    def list_model_revisions(
        self,
        model_id: str,
        publication_state: Optional[Literal["published", "superseded", "retired"]] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Lists one model's published revisions newest-first, never including drafts.

        Args:
            model_id: Registry identity from register_model or list_models.
            publication_state: Filter to `published`, `superseded` or `retired`.
            limit: Page size, 1-100; defaults to 20.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            dict: `items` full revision objects ordered by revision_number descending with
            dataset citation, supersession and retirement pointers, plus `total`, `limit`,
            `offset` for the next page.
        """
        if not isinstance(model_id, str) or not model_id.strip():
            return _err("invalid_request", "model_id must be a non-empty registry identity.", "model_id")
        model = self.config.models.get(model_id)
        if model is None:
            return _err("model_not_found", f"No model with model_id {model_id}.", "model_id")
        page_limit = DEFAULT_LIMIT if limit is None else limit
        page_offset = 0 if offset is None else offset
        problem = _check_page(page_limit, page_offset)
        if problem:
            return problem
        if publication_state is not None and publication_state not in PUBLICATION_STATES:
            return _err("invalid_request",
                        f"publication_state {publication_state!r} is not one of {', '.join(PUBLICATION_STATES)}.",
                        "publication_state")
        rows = self._model_revisions(model_id)
        if publication_state is not None:
            rows = [r for r in rows if r.publication_state == publication_state]
        rows.sort(key=lambda r: r.revision_number, reverse=True)
        items = [_revision_full(r, model) for r in rows]
        return _page(items, page_limit, page_offset)

    @tool
    def get_model_revision(
        self,
        revision_reference: Optional[str] = None,
        revision_id: Optional[str] = None,
    ) -> dict:
        """Reads one published revision by reference or id, with its citability and pointers.

        Args:
            revision_reference: Citable reference such as `rev_splm-1b-2`, from
                list_model_revisions or verify_model_revision_citable.
            revision_id: Registry identity such as `mrev_000002`; supply exactly one of the
                two identifiers.

        Returns:
            dict: `revision` with architecture label, parameter count and source, the
            training-dataset reference and checksum exactly as stored, `publication_state`,
            `citable`, `current`, supersession and retirement/reinstatement fields.
        """
        if (revision_reference is None) == (revision_id is None):
            return _err("invalid_request",
                        "Supply exactly one of revision_reference or revision_id.",
                        "revision_reference" if revision_reference is None else "revision_id")
        if revision_reference is not None:
            if not isinstance(revision_reference, str) or not revision_reference.strip():
                return _err("invalid_request", "revision_reference must be a non-empty reference.",
                            "revision_reference")
            revision = self._revision_by_reference(revision_reference)
            if revision is None:
                return _err("revision_not_found",
                            f"No revision with revision_reference {revision_reference}.",
                            "revision_reference")
        else:
            if not isinstance(revision_id, str) or not revision_id.strip():
                return _err("invalid_request", "revision_id must be a non-empty registry identity.",
                            "revision_id")
            revision = self.config.revisions.get(revision_id)
            if revision is None:
                return _err("revision_not_found", f"No revision with revision_id {revision_id}.",
                            "revision_id")
        model = self.config.models.get(revision.model_id)
        return {"revision": _revision_full(revision, model)}

    @tool
    def verify_model_revision_citable(self, revision_reference: str) -> dict:
        """Checks whether a revision may still be cited in a run configuration.

        Args:
            revision_reference: Reference to check, e.g. `rev_splm-1b-2` or `rev_dnlm-1b-1`.

        Returns:
            dict: `citable` (true only for published or superseded), `publication_state`,
            `current`, the replacement reference when superseded, the retirement reason code
            and instant, plus the model and revision identity. Does not change state.
        """
        if not isinstance(revision_reference, str) or not revision_reference.strip():
            return _err("invalid_request", "revision_reference must be a non-empty reference.",
                        "revision_reference")
        revision = self._revision_by_reference(revision_reference)
        if revision is None:
            return _err("revision_not_found",
                        f"No revision with revision_reference {revision_reference}.",
                        "revision_reference")
        model = self.config.models.get(revision.model_id)
        return {
            "revision_reference": revision.revision_reference,
            "revision_id": revision.revision_id,
            "model_id": revision.model_id,
            "model_code": revision.model_code,
            "revision_number": revision.revision_number,
            "publication_state": revision.publication_state,
            "citable": revision.publication_state in CITABLE_STATES,
            "current": bool(model is not None and model.current_revision_id == revision.revision_id),
            "replacement_revision_reference": revision.superseded_by_revision_reference,
            "retirement_reason_code": revision.retirement_reason_code,
            "retired_at": revision.retired_at,
        }

    @tool
    def list_model_revision_drafts(
        self,
        model_id: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Lists staged revision drafts newest-first; drafts never appear in revision chains.

        Args:
            model_id: Restrict to drafts targeting this model, from register_model or list_models.
            limit: Page size, 1-100; defaults to 20.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            dict: `items` with the full staged material fields, resolved `model_code` and the
            staged/updated instants, plus `total`, `limit`, `offset` for the next page.
        """
        page_limit = DEFAULT_LIMIT if limit is None else limit
        page_offset = 0 if offset is None else offset
        problem = _check_page(page_limit, page_offset)
        if problem:
            return problem
        if model_id is not None:
            if not isinstance(model_id, str) or not model_id.strip():
                return _err("invalid_request", "model_id must be a non-empty registry identity.", "model_id")
            if model_id not in self.config.models:
                return _err("model_not_found", f"No model with model_id {model_id}.", "model_id")
        rows = list(self.config.drafts.values())
        if model_id is not None:
            rows = [row for row in rows if row.model_id == model_id]
        rows.sort(key=lambda row: (_instant(row.created_at), row.draft_reference), reverse=True)
        items = [_draft_out(row, self.config.models) for row in rows]
        return _page(items, page_limit, page_offset)

    @tool
    def list_model_events(
        self,
        model_id: Optional[str] = None,
        revision_id: Optional[str] = None,
        event_type: Optional[Literal["model_registered", "model_updated", "draft_staged",
                                     "draft_updated", "draft_discarded", "revision_published",
                                     "revision_superseded", "revision_retired",
                                     "revision_reinstated"]] = None,
        draft_reference: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Lists the append-only audit events newest-first, including superseded history.

        Args:
            model_id: Restrict to one model's events.
            revision_id: Restrict to one revision's events, e.g. `mrev_000005`.
            event_type: Restrict to one event type, e.g. `revision_retired`.
            draft_reference: Restrict to one draft's events, e.g. `draft_000001`.
            limit: Page size, 1-100; defaults to 20.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            dict: `items` with event_id, event_type, model_id, revision_id, draft_reference,
            at, actor, reason_code, note and changed_fields, plus `total`, `limit`, `offset`.
        """
        page_limit = DEFAULT_LIMIT if limit is None else limit
        page_offset = 0 if offset is None else offset
        problem = _check_page(page_limit, page_offset)
        if problem:
            return problem
        if model_id is not None and (not isinstance(model_id, str) or model_id not in self.config.models):
            return _err("model_not_found", f"No model with model_id {model_id}.", "model_id")
        if revision_id is not None and (not isinstance(revision_id, str)
                                        or revision_id not in self.config.revisions):
            return _err("revision_not_found", f"No revision with revision_id {revision_id}.", "revision_id")
        if event_type is not None and event_type not in EVENT_TYPES:
            return _err("invalid_request",
                        f"event_type {event_type!r} is not one of {', '.join(EVENT_TYPES)}.",
                        "event_type")
        rows = list(self.config.events.values())
        if model_id is not None:
            rows = [row for row in rows if row.model_id == model_id]
        if revision_id is not None:
            rows = [row for row in rows if row.revision_id == revision_id]
        if event_type is not None:
            rows = [row for row in rows if row.event_type == event_type]
        if draft_reference is not None:
            rows = [row for row in rows if row.draft_reference == draft_reference]
        rows.sort(key=lambda row: (_instant(row.at), row.event_id), reverse=True)
        items = [_event_out(row) for row in rows]
        return _page(items, page_limit, page_offset)

    # ------------------------------------------------------------------
    # model identity writes
    # ------------------------------------------------------------------
    @tool
    def register_model(
        self,
        model_code: str,
        name: str,
        task: Literal["causal_lm", "masked_lm", "seq2seq"],
        owner: str,
        description: Optional[str] = None,
        license_code: Optional[str] = None,
    ) -> dict:
        """Registers a durable model identity that published revisions hang off.

        Args:
            model_code: Stable unique code such as `SPLM-7B`; uppercased before storage and
                never changeable afterwards.
            name: Display name, e.g. `SPLM 7B sparse-attention language model`; non-empty.
            task: Closed task catalog value: `causal_lm`, `masked_lm` or `seq2seq`.
            owner: Lab group accountable for the model, e.g. `Ridgeway LM Group`; non-empty.
            description: Free-text description; stored as an empty string when omitted.
            license_code: SPDX-style license identifier; defaults to `apache-2.0`.

        Returns:
            dict: `model` with the new `model_id` (needed by every draft and revision tool),
            `model_code`, descriptive facts, `current_revision_id` (null until a publish) and
            the created/updated instants.
        """
        if not isinstance(model_code, str) or not model_code.strip():
            return _err("invalid_request", "model_code must be a non-empty code such as SPLM-7B.", "model_code")
        code = model_code.strip().upper()
        for existing in self.config.models.values():
            if existing.model_code.upper() == code:
                return _err("duplicate_model_code",
                            f"model_code {code} is already registered as {existing.model_id}.",
                            "model_code")
        if not isinstance(name, str) or not name.strip():
            return _err("invalid_request", "name must be a non-empty display name.", "name")
        if not isinstance(task, str) or task not in TASKS:
            return _err("unknown_task", f"task {task!r} is not one of {', '.join(TASKS)}.", "task")
        if not isinstance(owner, str) or not owner.strip():
            return _err("invalid_request", "owner must be a non-empty lab group name.", "owner")
        if description is not None and not isinstance(description, str):
            return _err("invalid_request", "description must be a string.", "description")
        if license_code is not None and not isinstance(license_code, str):
            return _err("invalid_request", "license_code must be a string.", "license_code")

        cfg = self._candidate()
        model_id = _alloc_model_id(cfg)
        cfg.models[model_id] = Model(
            model_id=model_id,
            model_code=code,
            name=name,
            description=description if description is not None else "",
            owner=owner,
            task=task,
            license_code=license_code if license_code is not None else "apache-2.0",
            current_revision_id=None,
            created_at=cfg.current_time,
            updated_at=cfg.current_time,
        )
        _append_event(cfg, "model_registered", model_id, None, None,
                      ["model_id", "model_code", "name", "description", "owner", "task",
                       "license_code", "created_at", "updated_at"])
        problem = self._commit(cfg)
        if problem:
            return problem
        return {"model": _model_out(self.config.models[model_id])}

    @tool
    def update_model(
        self,
        model_id: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
        owner: Optional[str] = None,
        task: Optional[Literal["causal_lm", "masked_lm", "seq2seq"]] = None,
        license_code: Optional[str] = None,
    ) -> dict:
        """Corrects descriptive model facts without touching published revisions.

        Args:
            model_id: Registry identity from register_model or list_models, e.g. `mdl_0001`.
            name: Replacement display name; non-empty.
            description: Replacement description; an empty string clears it.
            owner: Replacement owning lab group; non-empty.
            task: Replacement task: `causal_lm`, `masked_lm` or `seq2seq`.
            license_code: Replacement SPDX-style license identifier.

        Returns:
            dict: `model` with the corrected record and `changed_fields` naming what the call
            replaced; `model_code` and `current_revision_id` are unaffected.
        """
        if not isinstance(model_id, str) or not model_id.strip():
            return _err("invalid_request", "model_id must be a non-empty registry identity.", "model_id")
        if model_id not in self.config.models:
            return _err("model_not_found", f"No model with model_id {model_id}.", "model_id")
        if name is None and description is None and owner is None and task is None and license_code is None:
            return _err("no_changeable_fields",
                        "Supply at least one of name, description, owner, task, license_code.")
        if name is not None and (not isinstance(name, str) or not name.strip()):
            return _err("invalid_request", "name must be a non-empty display name.", "name")
        if description is not None and not isinstance(description, str):
            return _err("invalid_request", "description must be a string; an empty string clears it.", "description")
        if owner is not None and (not isinstance(owner, str) or not owner.strip()):
            return _err("invalid_request", "owner must be a non-empty lab group name.", "owner")
        if task is not None and task not in TASKS:
            return _err("unknown_task", f"task {task!r} is not one of {', '.join(TASKS)}.", "task")
        if license_code is not None and not isinstance(license_code, str):
            return _err("invalid_request", "license_code must be a string.", "license_code")

        cfg = self._candidate()
        target = cfg.models[model_id]
        supplied = {
            "name": name,
            "description": description,
            "owner": owner,
            "task": task,
            "license_code": license_code,
        }
        changed: List[str] = []
        for field_name, value in supplied.items():
            if value is None:
                continue
            if getattr(target, field_name) != value:
                setattr(target, field_name, value)
                changed.append(field_name)
        if not changed:
            return _err("no_changeable_fields",
                        "Supply at least one of name, description, owner, task, license_code "
                        "with a value different from the stored one.")
        _touch_model(cfg, model_id)
        _append_event(cfg, "model_updated", model_id, None, None, changed)
        problem = self._commit(cfg)
        if problem:
            return problem
        return {"model": _model_out(self.config.models[model_id]), "changed_fields": changed}

    # ------------------------------------------------------------------
    # draft writes
    # ------------------------------------------------------------------
    @tool
    def save_model_revision_draft(
        self,
        model_id: str,
        architecture_code: Literal["decoder_dense_mha", "decoder_sparse_block_local",
                                   "decoder_sparse_bigbird", "decoder_sparse_sliding_window",
                                   "encoder_decoder_dense"],
        parameter_count: int,
        parameter_count_source: Literal["safetensors_metadata", "config_estimate", "measured"],
        training_dataset_revision_reference: str,
        source_reference: str,
        training_dataset_checksum: Optional[str] = None,
        weights_sha256: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Stages a prospective revision's material facts; no revision number is consumed.

        Args:
            model_id: Model the revision would be published under, from register_model or
                list_models.
            architecture_code: Architecture catalog code from get_reference_data.
            parameter_count: Total parameters as a positive whole number, e.g. 8030261248
                (never millions).
            parameter_count_source: `safetensors_metadata`, `config_estimate` or `measured`.
            training_dataset_revision_reference: DataVault dataset revision reference the
                weights were trained on; stored verbatim, format-checked only.
            source_reference: Object-store URI or `repo_id@commit_sha` locating the weights.
            training_dataset_checksum: Declared lowercase 64-hex SHA-256 of that dataset
                revision; omit when unknown (stored null).
            weights_sha256: Lowercase 64-hex checksum of the weights file; omit for
                commit-pinned repositories (stored null).
            notes: Engineer note copied onto the revision at publish; stored empty when omitted.

        Returns:
            dict: `draft` with the new `draft_reference` (needed by update, publish and
            discard), the staged material fields, resolved `model_code` and the staged
            instants. Nothing is citable until it is published.
        """
        problem, payload = _validate_draft_inputs(
            model_id, architecture_code, parameter_count, parameter_count_source,
            training_dataset_revision_reference, source_reference,
            training_dataset_checksum, weights_sha256, notes,
        )
        if problem:
            return problem
        if model_id not in self.config.models:
            return _err("model_not_found", f"No model with model_id {model_id}.", "model_id")

        cfg = self._candidate()
        draft_reference = _alloc_draft_reference(cfg)
        cfg.drafts[draft_reference] = ModelRevisionDraft(
            draft_reference=draft_reference,
            model_id=payload["model_id"],
            architecture_code=payload["architecture_code"],
            parameter_count=payload["parameter_count"],
            parameter_count_source=payload["parameter_count_source"],
            training_dataset_revision_reference=payload["training_dataset_revision_reference"],
            training_dataset_checksum=payload["training_dataset_checksum"],
            source_reference=payload["source_reference"],
            weights_sha256=payload["weights_sha256"],
            notes=payload["notes"],
            staged_by=ACTOR,
            created_at=cfg.current_time,
            updated_at=cfg.current_time,
        )
        _append_event(cfg, "draft_staged", payload["model_id"], None, draft_reference,
                      ["draft_reference", "model_id", "architecture_code", "parameter_count",
                       "parameter_count_source", "training_dataset_revision_reference",
                       "training_dataset_checksum", "source_reference", "weights_sha256", "notes"])
        problem = self._commit(cfg)
        if problem:
            return problem
        return {"draft": _draft_out(self.config.drafts[draft_reference], self.config.models)}

    @tool
    def update_model_revision_draft(
        self,
        draft_reference: str,
        model_id: str,
        architecture_code: Literal["decoder_dense_mha", "decoder_sparse_block_local",
                                   "decoder_sparse_bigbird", "decoder_sparse_sliding_window",
                                   "encoder_decoder_dense"],
        parameter_count: int,
        parameter_count_source: Literal["safetensors_metadata", "config_estimate", "measured"],
        training_dataset_revision_reference: str,
        source_reference: str,
        training_dataset_checksum: Optional[str] = None,
        weights_sha256: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Replaces every staged material field wholesale, including the targeted model.

        Args:
            draft_reference: Draft identity from save_model_revision_draft or
                list_model_revision_drafts.
            model_id: Model the revision would be published under; may retarget the draft.
            architecture_code: Architecture catalog code from get_reference_data.
            parameter_count: Total parameters as a positive whole number (not millions).
            parameter_count_source: `safetensors_metadata`, `config_estimate` or `measured`.
            training_dataset_revision_reference: DataVault dataset revision reference, stored
                verbatim.
            source_reference: Object-store URI or `repo_id@commit_sha` locating the weights.
            training_dataset_checksum: Lowercase 64-hex dataset checksum; omit to clear it.
            weights_sha256: Lowercase 64-hex weights checksum; omit to clear it.
            notes: Engineer note; omit to clear it.

        Returns:
            dict: `draft` as now staged plus `changed_fields` naming the material fields this
            replacement altered. No revision number is consumed and no revision is created.
        """
        if not isinstance(draft_reference, str) or not draft_reference.strip():
            return _err("invalid_request", "draft_reference must be a non-empty draft identity.",
                        "draft_reference")
        if draft_reference not in self.config.drafts:
            return _err("draft_not_found",
                        f"No draft with draft_reference {draft_reference}; it may already have been "
                        f"published or discarded.",
                        "draft_reference")
        problem, payload = _validate_draft_inputs(
            model_id, architecture_code, parameter_count, parameter_count_source,
            training_dataset_revision_reference, source_reference,
            training_dataset_checksum, weights_sha256, notes,
        )
        if problem:
            return problem
        if model_id not in self.config.models:
            return _err("model_not_found", f"No model with model_id {model_id}.", "model_id")

        cfg = self._candidate()
        draft = cfg.drafts[draft_reference]
        changed: List[str] = []
        for field_name in ("model_id", "architecture_code", "parameter_count",
                           "parameter_count_source", "training_dataset_revision_reference",
                           "training_dataset_checksum", "source_reference", "weights_sha256",
                           "notes"):
            if getattr(draft, field_name) != payload[field_name]:
                setattr(draft, field_name, payload[field_name])
                changed.append(field_name)
        if not changed:
            return {"draft": _draft_out(self.config.drafts[draft_reference], self.config.models),
                    "changed_fields": []}
        draft.updated_at = cfg.current_time
        _append_event(cfg, "draft_updated", draft.model_id, None, draft_reference, changed)
        problem = self._commit(cfg)
        if problem:
            return problem
        return {"draft": _draft_out(self.config.drafts[draft_reference], self.config.models),
                "changed_fields": changed}

    @tool
    def discard_model_revision_draft(self, draft_reference: str) -> dict:
        """Abandons a staged draft without consuming a revision number.

        Args:
            draft_reference: Draft identity from save_model_revision_draft or
                list_model_revision_drafts.

        Returns:
            dict: `discarded_draft` naming the draft, its model, the discard instant, actor and
            audit `event_id`, plus `model_next_revision_number` so the engineer sees the number
            the model's next publish will still receive. Published revisions are untouched.
        """
        if not isinstance(draft_reference, str) or not draft_reference.strip():
            return _err("invalid_request", "draft_reference must be a non-empty draft identity.",
                        "draft_reference")
        draft = self.config.drafts.get(draft_reference)
        if draft is None:
            return _err("draft_not_found",
                        f"No draft with draft_reference {draft_reference}; it may already have been "
                        f"published or discarded.",
                        "draft_reference")
        cfg = self._candidate()
        removed = cfg.drafts.pop(draft_reference)
        model = cfg.models.get(removed.model_id)
        event_id = _append_event(cfg, "draft_discarded", removed.model_id, None, draft_reference,
                                 ["draft_reference"], note=removed.notes or None)
        problem = self._commit(cfg)
        if problem:
            return problem
        return {
            "discarded_draft": {
                "draft_reference": removed.draft_reference,
                "model_id": removed.model_id,
                "model_code": model.model_code if model is not None else None,
                "discarded_at": cfg.current_time,
                "discarded_by": ACTOR,
                "event_id": event_id,
            },
            "model_next_revision_number": self._next_revision_number(removed.model_id),
        }

    # ------------------------------------------------------------------
    # revision lifecycle writes
    # ------------------------------------------------------------------
    @tool
    def publish_model_revision(self, draft_reference: str) -> dict:
        """Consumes a draft as the model's next immutable numbered revision.

        Args:
            draft_reference: Draft to publish, from save_model_revision_draft or
                list_model_revision_drafts.

        Returns:
            dict: `revision` with the new `revision_reference` and `publication_state`
            (`citable` true) the researcher copies into a run configuration, plus
            `consumed_draft_reference` and `model` showing the moved current revision.
            Nothing is written when validation fails.
        """
        if not isinstance(draft_reference, str) or not draft_reference.strip():
            return _err("invalid_request", "draft_reference must be a non-empty draft identity.",
                        "draft_reference")
        draft = self.config.drafts.get(draft_reference)
        if draft is None:
            return _err("draft_not_found",
                        f"No draft with draft_reference {draft_reference}; it may already have been "
                        f"published or discarded.",
                        "draft_reference")
        model = self.config.models.get(draft.model_id)
        if model is None:
            return _err("model_not_found",
                        f"Draft {draft_reference} targets model_id {draft.model_id}, which is not registered.",
                        "model_id")
        problem, payload = _validate_draft_inputs(
            draft.model_id, draft.architecture_code, draft.parameter_count,
            draft.parameter_count_source, draft.training_dataset_revision_reference,
            draft.source_reference, draft.training_dataset_checksum, draft.weights_sha256,
            draft.notes,
        )
        if problem:
            return problem

        cfg = self._candidate()
        staged = cfg.drafts[draft_reference]
        target = cfg.models[staged.model_id]
        revision_number = self._next_revision_number(staged.model_id)
        revision_id = _alloc_revision_id(cfg)
        reference = f"rev_{target.model_code.lower()}-{revision_number}"
        revision = ModelRevision(
            revision_id=revision_id,
            revision_reference=reference,
            model_id=target.model_id,
            model_code=target.model_code,
            revision_number=revision_number,
            architecture_code=staged.architecture_code,
            parameter_count=staged.parameter_count,
            parameter_count_source=staged.parameter_count_source,
            training_dataset_revision_reference=staged.training_dataset_revision_reference,
            training_dataset_checksum=staged.training_dataset_checksum,
            source_reference=staged.source_reference,
            weights_sha256=staged.weights_sha256,
            publication_state="published",
            published_at=cfg.current_time,
            published_by=ACTOR,
            published_from_draft_reference=draft_reference,
            notes=staged.notes,
        )
        cfg.revisions[revision_id] = revision
        cfg.drafts.pop(draft_reference)
        target.current_revision_id = revision_id
        _touch_model(cfg, target.model_id)
        _append_event(cfg, "revision_published", target.model_id, revision_id, draft_reference,
                      ["revision_id", "revision_reference", "revision_number",
                       "architecture_code", "parameter_count", "parameter_count_source",
                       "training_dataset_revision_reference", "training_dataset_checksum",
                       "source_reference", "weights_sha256", "publication_state", "published_at"])
        problem = self._commit(cfg)
        if problem:
            return problem
        installed = self.config.revisions[revision_id]
        installed_model = self.config.models[installed.model_id]
        full = _revision_full(installed, installed_model)
        return {
            "revision": {
                "revision_id": full["revision_id"],
                "revision_reference": full["revision_reference"],
                "model_id": full["model_id"],
                "model_code": full["model_code"],
                "revision_number": full["revision_number"],
                "architecture_code": full["architecture_code"],
                "parameter_count": full["parameter_count"],
                "parameter_count_source": full["parameter_count_source"],
                "training_dataset_revision_reference": full["training_dataset_revision_reference"],
                "training_dataset_checksum": full["training_dataset_checksum"],
                "source_reference": full["source_reference"],
                "weights_sha256": full["weights_sha256"],
                "publication_state": full["publication_state"],
                "citable": full["citable"],
                "published_at": full["published_at"],
                "published_by": full["published_by"],
                "published_from_draft_reference": full["published_from_draft_reference"],
                "superseded_by_revision_reference": full["superseded_by_revision_reference"],
                "retired_at": full["retired_at"],
                "notes": full["notes"],
            },
            "consumed_draft_reference": draft_reference,
            "model": {
                "model_id": installed_model.model_id,
                "current_revision_id": installed_model.current_revision_id,
                "current_revision_reference": installed.revision_reference,
            },
        }

    @tool
    def supersede_model_revision(
        self,
        revision_reference: str,
        replacement_revision_reference: str,
        reason_code: Literal["lineage_next_revision", "corrected_weights", "corrected_metadata"],
        note: Optional[str] = None,
    ) -> dict:
        """Records lineage: an earlier revision is replaced but stays readable and citable.

        Args:
            revision_reference: Revision being replaced, e.g. `rev_splm-1b-2`.
            replacement_revision_reference: Replacement revision of the same model, e.g.
                `rev_splm-1b-3`.
            reason_code: `lineage_next_revision`, `corrected_weights` or `corrected_metadata`.
            note: Engineer note recorded on the supersession; stored null when omitted.

        Returns:
            dict: `revision` with `publication_state` `superseded`, `citable` still true and the
            replacement pointer, plus `model` showing the current revision after any move.
        """
        for name, value in (("revision_reference", revision_reference),
                            ("replacement_revision_reference", replacement_revision_reference)):
            if not isinstance(value, str) or not value.strip():
                return _err("invalid_request", f"{name} must be a non-empty revision reference.", name)
        if reason_code not in SUPERSESSION_REASONS:
            return _err("unknown_reason_code",
                        f"reason_code {reason_code!r} is not one of {', '.join(SUPERSESSION_REASONS)}.",
                        "reason_code")
        if note is not None and not isinstance(note, str):
            return _err("invalid_request", "note must be a string.", "note")
        earlier = self._revision_by_reference(revision_reference)
        if earlier is None:
            return self._missing_revision(revision_reference, "revision_reference")
        replacement = self._revision_by_reference(replacement_revision_reference)
        if replacement is None:
            return self._missing_revision(replacement_revision_reference, "replacement_revision_reference")
        if earlier.revision_id == replacement.revision_id:
            return _err("invalid_request",
                        "revision_reference and replacement_revision_reference must name different revisions.",
                        "replacement_revision_reference")
        if replacement.model_id != earlier.model_id:
            return _err("replacement_model_mismatch",
                        f"replacement_revision_reference {replacement_revision_reference} belongs to a "
                        f"different model ({replacement.model_code}).",
                        "replacement_revision_reference")
        if earlier.publication_state == "retired":
            return _err("revision_retired",
                        f"Revision {revision_reference} is retired; reinstate it before recording lineage.",
                        "revision_reference")
        if earlier.publication_state == "superseded":
            return _err("revision_already_superseded",
                        f"Revision {revision_reference} is already superseded by "
                        f"{earlier.superseded_by_revision_reference}.",
                        "revision_reference")
        if replacement.publication_state == "retired":
            return _err("replacement_not_citable",
                        f"Replacement {replacement_revision_reference} is retired and cannot replace "
                        f"{revision_reference}.",
                        "replacement_revision_reference")

        cfg = self._candidate()
        target = cfg.revisions[earlier.revision_id]
        target.publication_state = "superseded"
        target.superseded_by_revision_id = replacement.revision_id
        target.superseded_by_revision_reference = replacement.revision_reference
        target.superseded_at = cfg.current_time
        target.supersession_reason_code = reason_code
        target.supersession_note = note
        model = cfg.models[target.model_id]
        if model.current_revision_id == target.revision_id:
            model.current_revision_id = replacement.revision_id
        _touch_model(cfg, model.model_id)
        _append_event(cfg, "revision_superseded", model.model_id, target.revision_id, None,
                      ["publication_state", "superseded_by_revision_id",
                       "superseded_by_revision_reference", "superseded_at",
                       "supersession_reason_code", "supersession_note"],
                      reason_code=reason_code, note=note)
        problem = self._commit(cfg)
        if problem:
            return problem
        installed = self.config.revisions[earlier.revision_id]
        installed_model = self.config.models[installed.model_id]
        full = _revision_full(installed, installed_model)
        return {
            "revision": {
                "revision_id": full["revision_id"],
                "revision_reference": full["revision_reference"],
                "model_id": full["model_id"],
                "publication_state": full["publication_state"],
                "citable": full["citable"],
                "current": full["current"],
                "superseded_by_revision_id": full["superseded_by_revision_id"],
                "superseded_by_revision_reference": full["superseded_by_revision_reference"],
                "superseded_at": full["superseded_at"],
                "supersession_reason_code": full["supersession_reason_code"],
                "supersession_note": full["supersession_note"],
            },
            "model": {
                "model_id": installed_model.model_id,
                "current_revision_id": installed_model.current_revision_id,
                "current_revision_reference": (
                    self.config.revisions[installed_model.current_revision_id].revision_reference
                    if installed_model.current_revision_id else None
                ),
            },
        }

    def _missing_revision(self, reference: str, field: str) -> dict:
        if reference in self.config.drafts:
            return _err("draft_is_not_revision",
                        f"{reference} is a staged draft, not a published revision; publish it or "
                        f"discard it with discard_model_revision_draft.",
                        field)
        return _err("revision_not_found", f"No revision with revision_reference {reference}.", field)

    @tool
    def retire_model_revision(
        self,
        revision_reference: str,
        reason_code: Literal["wrong_dataset_citation", "corrupt_weights",
                             "superseded_incorrectly", "withdrawn_from_campaign"],
        note: Optional[str] = None,
    ) -> dict:
        """Makes a wrong or withdrawn revision non-citable while keeping its history readable.

        Args:
            revision_reference: Revision to retire, e.g. `rev_splm-1b-2`.
            reason_code: `wrong_dataset_citation`, `corrupt_weights`,
                `superseded_incorrectly` or `withdrawn_from_campaign`.
            note: Engineer note explaining the retirement; stored null when omitted.

        Returns:
            dict: `revision` with `publication_state` `retired`, `citable` false, the reason and
            instant, plus `model` showing the current revision after any move to the highest
            remaining citable revision.
        """
        if not isinstance(revision_reference, str) or not revision_reference.strip():
            return _err("invalid_request", "revision_reference must be a non-empty revision reference.",
                        "revision_reference")
        if reason_code not in RETIREMENT_REASONS:
            return _err("unknown_reason_code",
                        f"reason_code {reason_code!r} is not one of {', '.join(RETIREMENT_REASONS)}.",
                        "reason_code")
        if note is not None and not isinstance(note, str):
            return _err("invalid_request", "note must be a string.", "note")
        revision = self._revision_by_reference(revision_reference)
        if revision is None:
            return self._missing_revision(revision_reference, "revision_reference")
        if revision.publication_state == "retired":
            return _err("revision_already_retired",
                        f"Revision {revision_reference} is already retired.",
                        "revision_reference")

        cfg = self._candidate()
        target = cfg.revisions[revision.revision_id]
        target.publication_state = "retired"
        target.retired_at = cfg.current_time
        target.retirement_reason_code = reason_code
        target.retirement_note = note
        model = cfg.models[target.model_id]
        if model.current_revision_id == target.revision_id:
            remaining = self._highest_citable_in(cfg, model.model_id, exclude=target.revision_id)
            model.current_revision_id = remaining.revision_id if remaining else None
        _touch_model(cfg, model.model_id)
        _append_event(cfg, "revision_retired", model.model_id, target.revision_id, None,
                      ["publication_state", "retired_at", "retirement_reason_code",
                       "retirement_note"],
                      reason_code=reason_code, note=note)
        problem = self._commit(cfg)
        if problem:
            return problem
        installed = self.config.revisions[revision.revision_id]
        installed_model = self.config.models[installed.model_id]
        full = _revision_full(installed, installed_model)
        return {
            "revision": {
                "revision_id": full["revision_id"],
                "revision_reference": full["revision_reference"],
                "model_id": full["model_id"],
                "publication_state": full["publication_state"],
                "citable": full["citable"],
                "current": full["current"],
                "retired_at": full["retired_at"],
                "retirement_reason_code": full["retirement_reason_code"],
                "retirement_note": full["retirement_note"],
                "superseded_by_revision_reference": full["superseded_by_revision_reference"],
            },
            "model": {
                "model_id": installed_model.model_id,
                "current_revision_id": installed_model.current_revision_id,
                "current_revision_reference": (
                    self.config.revisions[installed_model.current_revision_id].revision_reference
                    if installed_model.current_revision_id else None
                ),
            },
        }

    @tool
    def reinstate_model_revision(self, revision_reference: str, note: str) -> dict:
        """Undoes a mistaken retirement while leaving the retirement event in the audit trail.

        Args:
            revision_reference: Retired revision to reinstate, e.g. `rev_dnlm-1b-1`.
            note: Why the retirement was mistaken; required and stored on the revision and the
                event.

        Returns:
            dict: `revision` returned to `superseded` when it records a replacement (otherwise
            `published`) with `citable` true and the retained retirement fields, plus `model`
            showing the current revision.
        """
        if not isinstance(revision_reference, str) or not revision_reference.strip():
            return _err("invalid_request", "revision_reference must be a non-empty revision reference.",
                        "revision_reference")
        if not isinstance(note, str) or not note.strip():
            return _err("invalid_request", "note must explain why the retirement was mistaken.", "note")
        revision = self._revision_by_reference(revision_reference)
        if revision is None:
            return self._missing_revision(revision_reference, "revision_reference")
        if revision.publication_state != "retired":
            return _err("revision_not_retired",
                        f"Revision {revision_reference} is {revision.publication_state}, not retired; "
                        f"nothing to reinstate.",
                        "revision_reference")
        restored = "superseded" if revision.superseded_by_revision_id else "published"

        cfg = self._candidate()
        target = cfg.revisions[revision.revision_id]
        target.publication_state = restored
        target.reinstated_at = cfg.current_time
        target.reinstatement_note = note
        model = cfg.models[target.model_id]
        if model.current_revision_id is None:
            model.current_revision_id = target.revision_id
        _touch_model(cfg, model.model_id)
        _append_event(cfg, "revision_reinstated", model.model_id, target.revision_id, None,
                      ["publication_state", "reinstated_at", "reinstatement_note"], note=note)
        problem = self._commit(cfg)
        if problem:
            return problem
        installed = self.config.revisions[revision.revision_id]
        installed_model = self.config.models[installed.model_id]
        full = _revision_full(installed, installed_model)
        return {
            "revision": {
                "revision_id": full["revision_id"],
                "revision_reference": full["revision_reference"],
                "model_id": full["model_id"],
                "publication_state": full["publication_state"],
                "citable": full["citable"],
                "current": full["current"],
                "retired_at": full["retired_at"],
                "retirement_reason_code": full["retirement_reason_code"],
                "reinstated_at": full["reinstated_at"],
                "reinstatement_note": full["reinstatement_note"],
            },
            "model": {
                "model_id": installed_model.model_id,
                "current_revision_id": installed_model.current_revision_id,
                "current_revision_reference": (
                    self.config.revisions[installed_model.current_revision_id].revision_reference
                    if installed_model.current_revision_id else None
                ),
            },
        }


DATABASE_SCHEMA = [ArchitectureCatalogEntry, Model, ModelRevision, ModelRevisionDraft, ModelEvent, MainModel]
TOOL_CLASS = ModelShelf
