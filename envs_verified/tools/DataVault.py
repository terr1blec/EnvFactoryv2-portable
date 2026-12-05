"""DataVault - Ridgeway Model Lab's immutable dataset-revision registry."""

import difflib
import hashlib
import json
import re
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata present in the host image
    from zoneinfo import ZoneInfo

    _CHICAGO = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover - CDT fallback (UTC-5)
    _CHICAGO = timezone(timedelta(hours=-5))

ACTOR = "data-steward"
INITIAL_TIME = "2026-07-20T14:00:00+00:00"

AccessTier = Literal["open", "internal", "restricted"]
DataType = Literal["string", "int64", "float64", "bool", "date", "timestamp", "category"]
DatasetStatus = Literal["active", "retired"]
RevisionStatus = Literal["published", "superseded", "retired"]
SupersessionReason = Literal[
    "corrected_extract", "metadata_error", "schema_change", "licence_change", "other"
]
RevisionRetirementReason = Literal[
    "wrong_dataset", "corrupt_content", "recorded_in_error", "licence_withdrawn", "other"
]
DatasetRetirementReason = Literal[
    "dataset_obsolete", "licence_withdrawn", "registered_in_error", "other"
]
EventType = Literal[
    "dataset_registered",
    "dataset_updated",
    "dataset_retired",
    "schema_version_registered",
    "draft_staged",
    "draft_updated",
    "draft_discarded",
    "revision_published",
    "revision_superseded",
    "revision_retired",
    "access_tier_changed",
]

ACCESS_TIERS = ("open", "internal", "restricted")
SCHEMA_DATA_TYPES = ("string", "int64", "float64", "bool", "date", "timestamp", "category")
SUPERSESSION_REASONS = (
    "corrected_extract",
    "metadata_error",
    "schema_change",
    "licence_change",
    "other",
)
REVISION_RETIREMENT_REASONS = (
    "wrong_dataset",
    "corrupt_content",
    "recorded_in_error",
    "licence_withdrawn",
    "other",
)
DATASET_RETIREMENT_REASONS = (
    "dataset_obsolete",
    "licence_withdrawn",
    "registered_in_error",
    "other",
)
EVENT_TYPES = (
    "dataset_registered",
    "dataset_updated",
    "dataset_retired",
    "schema_version_registered",
    "draft_staged",
    "draft_updated",
    "draft_discarded",
    "revision_published",
    "revision_superseded",
    "revision_retired",
    "access_tier_changed",
)

CHECKSUM_RE = re.compile(r"^[0-9a-f]{64}$")
DATASET_CODE_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
DEFAULT_LIMIT = 20
MAX_LIMIT = 100


class _Refusal(Exception):
    """Internal refusal carrying the public error envelope."""

    def __init__(self, code, message, field=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self):
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


def _parse_instant(value, field):
    if not isinstance(value, str) or value.strip() == "":
        raise _Refusal(
            "invalid_instant",
            "`%s` must be a UTC ISO 8601 instant such as 2026-07-20T14:00:00Z." % field,
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_instant",
            "`%s` must be a UTC ISO 8601 instant such as 2026-07-20T14:00:00Z; received %r."
            % (field, value),
            field,
        )
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _parse_calendar_date(value, field):
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_date", "`%s` must be a YYYY-MM-DD calendar date." % field, field
        )
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise _Refusal(
            "invalid_date",
            "`%s` must be a YYYY-MM-DD calendar date; received %r." % (field, value),
            field,
        )
    if parsed.isoformat() != value:
        raise _Refusal(
            "invalid_date",
            "`%s` must be a YYYY-MM-DD calendar date; received %r." % (field, value),
            field,
        )
    return parsed


def _as_str(value, field, allow_blank=False):
    if not isinstance(value, str):
        raise _Refusal("invalid_type", "`%s` must be a string." % field, field)
    if not allow_blank and value.strip() == "":
        raise _Refusal("invalid_value", "`%s` must not be blank." % field, field)
    return value


def _as_int(value, field, minimum=None, maximum=None):
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_type", "`%s` must be an integer." % field, field)
    if minimum is not None and value < minimum:
        raise _Refusal(
            "invalid_value", "`%s` must be at least %d." % (field, minimum), field
        )
    if maximum is not None and value > maximum:
        raise _Refusal(
            "invalid_value", "`%s` must be at most %d." % (field, maximum), field
        )
    return value


def _as_page_args(limit, offset):
    page_limit = DEFAULT_LIMIT if limit is None else _as_int(limit, "limit", 1, MAX_LIMIT)
    page_offset = 0 if offset is None else _as_int(offset, "offset", 0)
    return page_limit, page_offset


def _schema_digest(columns):
    lines = [
        "%s:%s:%s" % (col.name, col.data_type, "true" if col.nullable else "false")
        for col in columns
    ]
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def _manifest_digest(files):
    lines = ["%s\t%d\t%s" % (f.path, f.size_bytes, f.sha256) for f in files]
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def _revision_reference(dataset_code, revision_number):
    return "dsv-%s@r%d" % (dataset_code, revision_number)


class SchemaColumn(BaseModel):
    position: int = Field(description="1-based position of the column in the manifest.")
    name: str = Field(description="Column name.")
    data_type: DataType = Field(description="One of the closed schema data types.")
    nullable: bool = Field(description="Whether the column accepts null values.")
    description: Optional[str] = Field(default=None, description="Optional column note.")


class SchemaVersion(BaseModel):
    schema_version_id: str = Field(description="Opaque local schema identifier.")
    dataset_id: str = Field(description="Dataset that owns this manifest.")
    schema_version: str = Field(description="Label unique within the dataset, e.g. v1.")
    columns: List[SchemaColumn] = Field(description="Ordered column manifest.")
    key_columns: List[str] = Field(default_factory=list, description="Record key columns.")
    schema_digest: str = Field(description="SHA-256 over the ordered name:type:nullable lines.")
    created_at: str = Field(description="UTC instant the manifest was registered.")
    created_by: str = Field(description="Actor that registered the manifest.")


class RevisionFile(BaseModel):
    path: str = Field(description="Relative object path inside the snapshot.")
    size_bytes: int = Field(description="Stored size of the file in bytes.")
    sha256: str = Field(description="Per-file SHA-256, 64 lowercase hex characters.")


class SplitRowCount(BaseModel):
    split: str = Field(description="Split name, e.g. train.")
    row_count: int = Field(description="Rows in the split.")


class DatasetRevision(BaseModel):
    revision_id: str = Field(description="Opaque local revision identifier.")
    revision_reference: str = Field(description="Citable reference dsv-<code>@r<n>.")
    dataset_id: str = Field(description="Dataset that owns the revision.")
    revision_number: int = Field(description="Monotonic per-dataset sequence starting at 1.")
    snapshot_date: str = Field(description="As-of calendar date of the extracted data.")
    row_count: int = Field(description="Rows summed across all splits.")
    split_row_counts: List[SplitRowCount] = Field(
        default_factory=list, description="Optional per-split row counts."
    )
    total_bytes: Optional[int] = Field(default=None, description="Total snapshot size in bytes.")
    schema_version: str = Field(description="Label of the cited schema version.")
    files: List[RevisionFile] = Field(
        default_factory=list, description="Ordered content manifest."
    )
    checksum_algorithm: Literal["sha256"] = Field(
        default="sha256", description="Checksum algorithm, always sha256."
    )
    checksum_value: str = Field(description="64 lowercase hex characters.")
    access_tier: AccessTier = Field(description="Revision-scoped access tier.")
    access_tier_changed_at: Optional[str] = Field(default=None)
    access_tier_change_reason: Optional[str] = Field(default=None)
    status: RevisionStatus = Field(description="published, superseded or retired.")
    published_at: str = Field(description="UTC instant of publication.")
    published_by: str = Field(description="Actor that published the revision.")
    published_from_draft_reference: Optional[str] = Field(default=None)
    superseded_by_revision_id: Optional[str] = Field(default=None)
    superseded_at: Optional[str] = Field(default=None)
    supersession_reason_code: Optional[SupersessionReason] = Field(default=None)
    supersession_note: Optional[str] = Field(default=None)
    retired_at: Optional[str] = Field(default=None)
    retirement_reason_code: Optional[RevisionRetirementReason] = Field(default=None)
    retirement_note: Optional[str] = Field(default=None)
    notes: Optional[str] = Field(default=None)


class RevisionDraft(BaseModel):
    draft_reference: str = Field(description="Staged identifier such as draft_01.")
    dataset_id: str = Field(description="Dataset the candidate revision belongs to.")
    snapshot_date: str = Field(description="Proposed as-of calendar date.")
    row_count: int = Field(description="Proposed total rows across splits.")
    split_row_counts: List[SplitRowCount] = Field(default_factory=list)
    total_bytes: Optional[int] = Field(default=None)
    schema_version: str = Field(description="Label of a registered schema version.")
    checksum_value: str = Field(description="Staged SHA-256.")
    access_tier: AccessTier = Field(description="Proposed access tier.")
    files: List[RevisionFile] = Field(default_factory=list)
    notes: Optional[str] = Field(default=None)
    created_at: str = Field(description="UTC instant the draft was staged.")
    updated_at: str = Field(description="UTC instant of the last replacement.")
    staged_by: str = Field(description="Actor that staged the draft.")


class ConsumedDraft(BaseModel):
    draft_reference: str = Field(description="Draft that left the staging area.")
    dataset_id: str = Field(description="Dataset the draft was staged for.")
    outcome: Literal["published", "discarded"] = Field(
        description="Whether the draft became a revision or was abandoned."
    )
    revision_id: Optional[str] = Field(default=None)
    revision_reference: Optional[str] = Field(default=None)
    at: str = Field(description="UTC instant the draft was consumed.")
    reason: Optional[str] = Field(default=None)


class RevisionEvent(BaseModel):
    event_id: str = Field(description="Monotonic identifier in append order.")
    event_type: EventType = Field(description="Documented audit event type.")
    dataset_id: str = Field(description="Dataset the event concerns.")
    revision_id: Optional[str] = Field(default=None)
    draft_reference: Optional[str] = Field(default=None)
    at: str = Field(description="UTC instant of the event.")
    actor: str = Field(description="Actor recorded for the event.")
    reason_code: Optional[str] = Field(default=None)
    note: Optional[str] = Field(default=None)
    changed_fields: Dict[str, Dict[str, Optional[Union[str, int, bool, float]]]] = Field(
        default_factory=dict, description="Field name to {from, to}."
    )


class Dataset(BaseModel):
    dataset_id: str = Field(description="Opaque local dataset identifier.")
    dataset_code: str = Field(description="Stable lowercase human-citable slug.")
    name: str = Field(description="Human display name.")
    description: str = Field(description="Purpose and content of the dataset.")
    owner: str = Field(description="Accountable owner.")
    license_code: str = Field(description="Short licence code.")
    status: DatasetStatus = Field(description="active or retired.")
    current_revision_id: Optional[str] = Field(default=None)
    created_at: str = Field(description="UTC instant of registration.")
    updated_at: str = Field(description="UTC instant of the last correction.")
    retired_at: Optional[str] = Field(default=None)
    retirement_reason_code: Optional[DatasetRetirementReason] = Field(default=None)
    retirement_note: Optional[str] = Field(default=None)


def _seed_datasets():
    return {
        "ds_01": Dataset(
            dataset_id="ds_01",
            dataset_code="longctx-pile-2026.06",
            name="Long-context pretraining pile (June 2026 extract)",
            description="Sparse-attention pretraining corpus extracted 2026-06-30.",
            owner="Ridgeway language-model group",
            license_code="lab-internal",
            status="active",
            current_revision_id="rv_01",
            created_at="2026-07-06T15:12:00+00:00",
            updated_at="2026-07-14T16:40:00+00:00",
        ),
        "ds_02": Dataset(
            dataset_id="ds_02",
            dataset_code="eval-longbench-lite-2026.07",
            name="LongBench-Lite evaluation set (July 2026 snapshot)",
            description="Held-out long-context evaluation set for the July 2026 sparse-attention comparison.",
            owner="Ridgeway language-model group",
            license_code="cc-by-4.0",
            status="active",
            current_revision_id="rv_02",
            created_at="2026-07-12T14:05:00+00:00",
            updated_at="2026-07-13T18:20:00+00:00",
        ),
    }


def _seed_schema_versions():
    pile_columns = [
        SchemaColumn(
            position=1,
            name="doc_id",
            data_type="string",
            nullable=False,
            description="Stable document identifier",
        ),
        SchemaColumn(position=2, name="text", data_type="string", nullable=False),
        SchemaColumn(position=3, name="token_count", data_type="int64", nullable=False),
        SchemaColumn(position=4, name="source", data_type="category", nullable=True),
    ]
    eval_columns = [
        SchemaColumn(
            position=1,
            name="example_id",
            data_type="string",
            nullable=False,
            description="Stable evaluation example identifier",
        ),
        SchemaColumn(position=2, name="prompt", data_type="string", nullable=False),
        SchemaColumn(position=3, name="target", data_type="string", nullable=False),
        SchemaColumn(position=4, name="context_length", data_type="int64", nullable=False),
        SchemaColumn(position=5, name="task", data_type="category", nullable=True),
    ]
    return {
        "sv_01": SchemaVersion(
            schema_version_id="sv_01",
            dataset_id="ds_01",
            schema_version="v1",
            columns=pile_columns,
            key_columns=["doc_id"],
            schema_digest=_schema_digest(pile_columns),
            created_at="2026-07-06T15:20:00+00:00",
            created_by=ACTOR,
        ),
        "sv_02": SchemaVersion(
            schema_version_id="sv_02",
            dataset_id="ds_02",
            schema_version="v1",
            columns=eval_columns,
            key_columns=["example_id"],
            schema_digest=_schema_digest(eval_columns),
            created_at="2026-07-12T14:10:00+00:00",
            created_by=ACTOR,
        ),
    }


def _seed_revisions():
    return {
        "rv_01": DatasetRevision(
            revision_id="rv_01",
            revision_reference="dsv-longctx-pile-2026.06@r1",
            dataset_id="ds_01",
            revision_number=1,
            snapshot_date="2026-06-30",
            row_count=24850000,
            split_row_counts=[
                SplitRowCount(split="train", row_count=24700000),
                SplitRowCount(split="validation", row_count=150000),
            ],
            total_bytes=41234567890,
            schema_version="v1",
            checksum_value="3b7e1c9a4d5f60812b3c4d5e6f708192a3b4c5d6e7f80912a2b3c4d5e6f70819",
            access_tier="internal",
            status="published",
            published_at="2026-07-14T16:40:00+00:00",
            published_by=ACTOR,
            notes="June extract for the sparse-attention comparison.",
        ),
        "rv_02": DatasetRevision(
            revision_id="rv_02",
            revision_reference="dsv-eval-longbench-lite-2026.07@r1",
            dataset_id="ds_02",
            revision_number=1,
            snapshot_date="2026-07-10",
            row_count=1200,
            split_row_counts=[
                SplitRowCount(split="test", row_count=1000),
                SplitRowCount(split="validation", row_count=200),
            ],
            total_bytes=58720256,
            schema_version="v1",
            checksum_value="b41f8e2d9c0a7b635d2e1f048a9b7c6d1e2f3a4b5c6d7e8f90123456789abcde",
            access_tier="open",
            status="published",
            published_at="2026-07-13T18:20:00+00:00",
            published_by=ACTOR,
            notes="July 2026 evaluation snapshot for the sparse-attention comparison.",
        ),
    }


def _seed_events():
    rows = [
        ("evt_0001", "dataset_registered", "ds_01", None, "2026-07-06T15:12:00+00:00"),
        (
            "evt_0002",
            "schema_version_registered",
            "ds_01",
            None,
            "2026-07-06T15:20:00+00:00",
        ),
        ("evt_0003", "revision_published", "ds_01", "rv_01", "2026-07-14T16:40:00+00:00"),
        ("evt_0004", "dataset_registered", "ds_02", None, "2026-07-12T14:05:00+00:00"),
        (
            "evt_0005",
            "schema_version_registered",
            "ds_02",
            None,
            "2026-07-12T14:10:00+00:00",
        ),
        ("evt_0006", "revision_published", "ds_02", "rv_02", "2026-07-13T18:20:00+00:00"),
    ]
    return {
        event_id: RevisionEvent(
            event_id=event_id,
            event_type=event_type,
            dataset_id=dataset_id,
            revision_id=revision_id,
            at=at,
            actor=ACTOR,
        )
        for event_id, event_type, dataset_id, revision_id, at in rows
    }


class MainModel(BaseModel):
    current_time: str = Field(default=INITIAL_TIME, description="Member clock, UTC ISO 8601.")
    dataset_seq: int = Field(default=2, description="Last issued dataset id number.")
    schema_seq: int = Field(default=2, description="Last issued schema version id number.")
    revision_seq: int = Field(default=2, description="Last issued revision id number.")
    draft_seq: int = Field(default=0, description="Last issued draft reference number.")
    event_seq: int = Field(default=6, description="Last issued event id number.")
    datasets: Dict[str, Dataset] = Field(default_factory=_seed_datasets)
    schema_versions: Dict[str, SchemaVersion] = Field(default_factory=_seed_schema_versions)
    revisions: Dict[str, DatasetRevision] = Field(default_factory=_seed_revisions)
    drafts: Dict[str, RevisionDraft] = Field(default_factory=dict)
    consumed_drafts: Dict[str, ConsumedDraft] = Field(default_factory=dict)
    events: Dict[str, RevisionEvent] = Field(default_factory=_seed_events)


AUTHORING_POLICY = {
    "seed": [
        "/datasets",
        "/schema_versions",
        "/revisions",
        "/drafts",
        "/consumed_drafts",
        "/events",
    ],
    "advance": [],
    "protected": [
        "/datasets/*/dataset_id",
        "/datasets/*/dataset_code",
        "/schema_versions/*/schema_version_id",
        "/revisions/*/revision_id",
        "/revisions/*/revision_reference",
        "/drafts/*/draft_reference",
        "/consumed_drafts/*/draft_reference",
        "/events/*/event_id",
    ],
    "collections": {
        "/datasets": {
            "key": "dataset_id",
            "counter": "/dataset_seq",
            "counter_prefix": "ds_",
            "counter_offset": 0,
        },
        "/schema_versions": {
            "key": "schema_version_id",
            "counter": "/schema_seq",
            "counter_prefix": "sv_",
            "counter_offset": 0,
        },
        "/revisions": {
            "key": "revision_id",
            "counter": "/revision_seq",
            "counter_prefix": "rv_",
            "counter_offset": 0,
        },
        "/drafts": {
            "key": "draft_reference",
            "counter": "/draft_seq",
            "counter_prefix": "draft_",
            "counter_offset": 0,
        },
        "/consumed_drafts": {"key": "draft_reference"},
        "/events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "evt_",
            "counter_offset": 0,
        },
    },
}

_MATERIAL_REVISION_FIELDS = (
    "revision_id",
    "revision_reference",
    "dataset_id",
    "revision_number",
    "snapshot_date",
    "row_count",
    "split_row_counts",
    "schema_version",
    "files",
    "checksum_algorithm",
    "checksum_value",
    "published_at",
    "published_from_draft_reference",
)

_ALLOWED_REVISION_STATUS = {
    "published": ("published", "superseded", "retired"),
    "superseded": ("superseded",),
    "retired": ("retired",),
}


def _check_state(state):
    codes = {}
    for dataset in state.datasets.values():
        if dataset.dataset_code in codes:
            raise ValueError(
                "dataset %s: dataset_code `%s` is already used by %s; codes are unique"
                % (dataset.dataset_id, dataset.dataset_code, codes[dataset.dataset_code])
            )
        codes[dataset.dataset_code] = dataset.dataset_id
        if dataset.status == "retired" and not dataset.retired_at:
            raise ValueError(
                "dataset %s: status `retired` requires retired_at" % dataset.dataset_id
            )
        if dataset.current_revision_id is not None:
            current = state.revisions.get(dataset.current_revision_id)
            if current is None:
                raise ValueError(
                    "dataset %s: current_revision_id `%s` does not exist"
                    % (dataset.dataset_id, dataset.current_revision_id)
                )
            if current.dataset_id != dataset.dataset_id:
                raise ValueError(
                    "dataset %s: current_revision_id `%s` belongs to dataset %s"
                    % (dataset.dataset_id, current.revision_id, current.dataset_id)
                )
            if current.status != "published":
                raise ValueError(
                    "dataset %s: current_revision_id `%s` has status `%s`; only a published revision can be current"
                    % (dataset.dataset_id, current.revision_id, current.status)
                )

    schema_labels = {}
    for schema in state.schema_versions.values():
        if schema.dataset_id not in state.datasets:
            raise ValueError(
                "schema version %s: dataset_id `%s` does not exist"
                % (schema.schema_version_id, schema.dataset_id)
            )
        key = (schema.dataset_id, schema.schema_version)
        if key in schema_labels:
            raise ValueError(
                "schema version %s: label `%s` is already used on dataset %s"
                % (schema.schema_version_id, schema.schema_version, schema.dataset_id)
            )
        schema_labels[key] = schema.schema_version_id
        if schema.schema_digest != _schema_digest(schema.columns):
            raise ValueError(
                "schema version %s: schema_digest does not match the ordered column manifest"
                % schema.schema_version_id
            )

    numbers = {}
    references = {}
    for revision in state.revisions.values():
        dataset = state.datasets.get(revision.dataset_id)
        if dataset is None:
            raise ValueError(
                "revision %s: dataset_id `%s` does not exist"
                % (revision.revision_id, revision.dataset_id)
            )
        if (revision.dataset_id, revision.schema_version) not in schema_labels:
            raise ValueError(
                "revision %s: schema_version `%s` is not registered on dataset %s"
                % (revision.revision_id, revision.schema_version, dataset.dataset_code)
            )
        expected = _revision_reference(dataset.dataset_code, revision.revision_number)
        if revision.revision_reference != expected:
            raise ValueError(
                "revision %s: revision_reference must be `%s`, not `%s`"
                % (revision.revision_id, expected, revision.revision_reference)
            )
        if not CHECKSUM_RE.match(revision.checksum_value):
            raise ValueError(
                "revision %s: checksum_value must be 64 lowercase hex characters"
                % revision.revision_id
            )
        if revision.row_count < 1:
            raise ValueError(
                "revision %s: row_count must be at least 1" % revision.revision_id
            )
        if revision.split_row_counts:
            total = sum(split.row_count for split in revision.split_row_counts)
            if total != revision.row_count:
                raise ValueError(
                    "revision %s: split_row_counts sum to %d but row_count is %d"
                    % (revision.revision_id, total, revision.row_count)
                )
        if revision.revision_number in numbers.get(revision.dataset_id, {}):
            raise ValueError(
                "revision %s: revision_number %d is already used on dataset %s"
                % (revision.revision_id, revision.revision_number, dataset.dataset_code)
            )
        numbers.setdefault(revision.dataset_id, {})[revision.revision_number] = True
        if revision.revision_reference in references:
            raise ValueError(
                "revision %s: revision_reference `%s` is already used"
                % (revision.revision_id, revision.revision_reference)
            )
        references[revision.revision_reference] = True
        if revision.status == "superseded":
            replacement = state.revisions.get(revision.superseded_by_revision_id or "")
            if replacement is None:
                raise ValueError(
                    "revision %s: status `superseded` requires superseded_by_revision_id naming an existing revision"
                    % revision.revision_id
                )
            if replacement.dataset_id != revision.dataset_id:
                raise ValueError(
                    "revision %s: superseded_by_revision_id `%s` belongs to another dataset"
                    % (revision.revision_id, replacement.revision_id)
                )
            if replacement.status == "superseded":
                raise ValueError(
                    "revision %s: superseded_by_revision_id `%s` is itself superseded; point at the surviving replacement"
                    % (revision.revision_id, replacement.revision_id)
                )
            if not revision.superseded_at or not revision.supersession_reason_code:
                raise ValueError(
                    "revision %s: status `superseded` requires superseded_at and supersession_reason_code"
                    % revision.revision_id
                )
        elif revision.superseded_by_revision_id is not None:
            raise ValueError(
                "revision %s: superseded_by_revision_id is only allowed when status is `superseded`"
                % revision.revision_id
            )
        if revision.status == "retired":
            if not revision.retired_at or not revision.retirement_reason_code:
                raise ValueError(
                    "revision %s: status `retired` requires retired_at and retirement_reason_code"
                    % revision.revision_id
                )

    for draft in state.drafts.values():
        dataset = state.datasets.get(draft.dataset_id)
        if dataset is None:
            raise ValueError(
                "draft %s: dataset_id `%s` does not exist"
                % (draft.draft_reference, draft.dataset_id)
            )
        if dataset.status != "active":
            raise ValueError(
                "draft %s: dataset %s is retired; no draft may be staged for it"
                % (draft.draft_reference, dataset.dataset_code)
            )
        if (draft.dataset_id, draft.schema_version) not in schema_labels:
            raise ValueError(
                "draft %s: schema_version `%s` is not registered on dataset %s"
                % (draft.draft_reference, draft.schema_version, dataset.dataset_code)
            )
        if draft.draft_reference in state.consumed_drafts:
            raise ValueError(
                "draft %s: is already recorded as %s and cannot be staged again"
                % (draft.draft_reference, state.consumed_drafts[draft.draft_reference].outcome)
            )

    for event in state.events.values():
        if event.dataset_id not in state.datasets:
            raise ValueError(
                "event %s: dataset_id `%s` does not exist"
                % (event.event_id, event.dataset_id)
            )
        if event.revision_id is not None and event.revision_id not in state.revisions:
            raise ValueError(
                "event %s: revision_id `%s` does not exist"
                % (event.event_id, event.revision_id)
            )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed and Advance edits of the DataVault state."""
    state = MainModel(**after)
    _check_state(state)
    prior = MainModel(**before)

    for dataset_id, old in prior.datasets.items():
        new = state.datasets.get(dataset_id)
        if new is None:
            raise ValueError(
                "dataset %s: published datasets cannot be removed; retire it instead" % dataset_id
            )
        if new.dataset_code != old.dataset_code:
            raise ValueError(
                "dataset %s: dataset_code is immutable (`%s` -> `%s`); register a new dataset instead"
                % (dataset_id, old.dataset_code, new.dataset_code)
            )
        if old.status == "retired" and new.status != "retired":
            raise ValueError(
                "dataset %s: status `retired` is terminal; it cannot return to `%s`"
                % (dataset_id, new.status)
            )

    for schema_id, old in prior.schema_versions.items():
        new = state.schema_versions.get(schema_id)
        if new is None:
            raise ValueError(
                "schema version %s: registered manifests are immutable and cannot be removed" % schema_id
            )
        if new.model_dump() != old.model_dump():
            raise ValueError(
                "schema version %s: manifests are immutable; register a corrected manifest under a new label"
                % schema_id
            )

    for revision_id, old in prior.revisions.items():
        new = state.revisions.get(revision_id)
        if new is None:
            raise ValueError(
                "revision %s: published revisions cannot be removed; supersede or retire it instead"
                % revision_id
            )
        for field in _MATERIAL_REVISION_FIELDS:
            if getattr(new, field) != getattr(old, field):
                raise ValueError(
                    "revision %s: field `%s` is immutable after publication (%r -> %r)"
                    % (revision_id, field, getattr(old, field), getattr(new, field))
                )
        if new.status not in _ALLOWED_REVISION_STATUS[old.status]:
            raise ValueError(
                "revision %s: status cannot move from `%s` to `%s`"
                % (revision_id, old.status, new.status)
            )
        if new.access_tier != old.access_tier and new.access_tier_changed_at is None:
            raise ValueError(
                "revision %s: an access_tier change from `%s` to `%s` requires access_tier_changed_at and access_tier_change_reason"
                % (revision_id, old.access_tier, new.access_tier)
            )

    for event_id, old in prior.events.items():
        new = state.events.get(event_id)
        if new is None or new.model_dump() != old.model_dump():
            raise ValueError(
                "event %s: the audit log is append-only; existing events cannot be edited or removed"
                % event_id
            )

    for draft_reference, old in prior.consumed_drafts.items():
        new = state.consumed_drafts.get(draft_reference)
        if new is None or new.model_dump() != old.model_dump():
            raise ValueError(
                "consumed draft %s: the record of a published or discarded draft is append-only"
                % draft_reference
            )


def _jsonable(value):
    """Reduce a value to a JSON scalar for audit change records."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, BaseModel):
        value = value.model_dump()
    return json.dumps(value, sort_keys=True, default=str)


class DataVault:
    """Ridgeway Model Lab's immutable dataset-revision registry."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self):
        return self.config.current_time

    def _local_date(self):
        return _parse_instant(self.config.current_time, "current_time").astimezone(
            _CHICAGO
        ).date().isoformat()

    def _stage(self):
        return self.config.model_copy(deep=True)

    def _install(self, candidate):
        _check_state(candidate)
        self.config = candidate

    @contextmanager
    def _atomic(self):
        """Roll the state back if any part of a write refuses or fails."""
        snapshot = self.config.model_dump()
        try:
            yield
            try:
                _check_state(self.config)
            except ValueError as exc:
                raise _Refusal("invalid_state", "The change was refused: %s" % exc)
        except BaseException:
            self.config = MainModel(**snapshot)
            raise

    def _next_id(self, sequence_field, table, prefix, width):
        number = getattr(self.config, sequence_field)
        while True:
            number += 1
            candidate_id = "%s%0*d" % (prefix, width, number)
            if candidate_id not in table:
                break
        setattr(self.config, sequence_field, number)
        return candidate_id

    def _next_draft_reference(self):
        number = self.config.draft_seq
        while True:
            number += 1
            reference = "draft_%02d" % number
            if reference not in self.config.drafts and reference not in self.config.consumed_drafts:
                break
        self.config.draft_seq = number
        return reference

    def _draft(self, draft_reference):
        value = _as_str(draft_reference, "draft_reference")
        draft = self.config.drafts.get(value)
        if draft is not None:
            return draft
        consumed = self.config.consumed_drafts.get(value)
        if consumed is not None and consumed.outcome == "published":
            raise _Refusal(
                "draft_already_published",
                "Draft `%s` was already published as %s; a changed dataset needs a new draft."
                % (value, consumed.revision_reference),
                "draft_reference",
            )
        raise _Refusal(
            "draft_not_found",
            "No editable draft matches `%s`; it was discarded or never staged. Use list_revision_drafts to find a current draft_reference."
            % value,
            "draft_reference",
        )

    def _normalize_columns(self, columns):
        if not isinstance(columns, list) or not columns:
            raise _Refusal(
                "invalid_columns",
                "`columns` must be a non-empty ordered array of column objects.",
                "columns",
            )
        result = []
        names = []
        for index, entry in enumerate(columns, start=1):
            if not isinstance(entry, dict):
                raise _Refusal(
                    "invalid_type",
                    "Each `columns` entry must be an object with position, name, data_type, nullable and optional description.",
                    "columns",
                )
            position = _as_int(entry.get("position"), "columns[].position", 1)
            if position != index:
                raise _Refusal(
                    "invalid_column_position",
                    "columns[].position must be contiguous starting at 1; entry %d carries position %d."
                    % (index, position),
                    "columns",
                )
            name = _as_str(entry.get("name"), "columns[].name")
            if name in names:
                raise _Refusal(
                    "duplicate_column_name",
                    "Column name `%s` appears more than once; every column name must be unique." % name,
                    "columns",
                )
            data_type = entry.get("data_type")
            if data_type not in SCHEMA_DATA_TYPES:
                raise _Refusal(
                    "invalid_data_type",
                    "Column `%s` has data_type %r; accepted types are %s."
                    % (name, data_type, ", ".join(SCHEMA_DATA_TYPES)),
                    "columns",
                )
            nullable = entry.get("nullable")
            if not isinstance(nullable, bool):
                raise _Refusal(
                    "invalid_type",
                    "Column `%s` requires a boolean `nullable`." % name,
                    "columns",
                )
            description = entry.get("description")
            if description is not None and not isinstance(description, str):
                raise _Refusal(
                    "invalid_type",
                    "Column `%s` description must be a string or null." % name,
                    "columns",
                )
            names.append(name)
            result.append(
                SchemaColumn(
                    position=position,
                    name=name,
                    data_type=data_type,
                    nullable=nullable,
                    description=description,
                )
            )
        return result

    def _closest_dataset_codes(self, text):
        codes = sorted(d.dataset_code for d in self.config.datasets.values())
        if isinstance(text, str) and text:
            matches = difflib.get_close_matches(text, codes, n=3, cutoff=0.3)
            if matches:
                return matches
        return codes[:3]

    def _dataset(self, dataset):
        value = _as_str(dataset, "dataset")
        for record in self.config.datasets.values():
            if record.dataset_id == value or record.dataset_code == value:
                return record
        raise _Refusal(
            "dataset_not_found",
            "No dataset matches `%s`; known dataset codes: %s."
            % (value, ", ".join(sorted(d.dataset_code for d in self.config.datasets.values())) or "none"),
            "dataset",
        )

    def _dataset_code_of(self, dataset_id):
        record = self.config.datasets.get(dataset_id)
        return record.dataset_code if record else None

    def _revision(self, revision):
        value = _as_str(revision, "revision")
        for record in self.config.revisions.values():
            if record.revision_id == value or record.revision_reference == value:
                return record
        references = sorted(r.revision_reference for r in self.config.revisions.values())
        matches = difflib.get_close_matches(value, references, n=3, cutoff=0.3)
        hint = matches or [r.revision_reference for r in self._dataset_revisions_ordered()[:3]]
        raise _Refusal(
            "revision_not_found",
            "No revision matches `%s`; closest dataset codes: %s; known revision references include: %s."
            % (
                value,
                ", ".join(self._closest_dataset_codes(value)),
                ", ".join(hint) if hint else "none",
            ),
            "revision",
        )

    def _dataset_revisions_ordered(self):
        rows = list(self.config.revisions.values())
        rows.sort(key=lambda r: (-r.revision_number, r.revision_id))
        return rows

    def _revision_reference_of(self, revision_id):
        record = self.config.revisions.get(revision_id) if revision_id else None
        return record.revision_reference if record else None

    def _current_revision(self, dataset):
        if dataset.current_revision_id is None:
            return None
        return self.config.revisions.get(dataset.current_revision_id)

    def _emit(self, event_type, dataset_id, revision_id=None, draft_reference=None,
              reason_code=None, note=None, changed_fields=None):
        event_id = self._next_id("event_seq", self.config.events, "evt_", 4)
        self.config.events[event_id] = RevisionEvent(
            event_id=event_id,
            event_type=event_type,
            dataset_id=dataset_id,
            revision_id=revision_id,
            draft_reference=draft_reference,
            at=self._now(),
            actor=ACTOR,
            reason_code=reason_code,
            note=note,
            changed_fields=changed_fields or {},
        )
        return event_id

    def _diff(self, before, after, fields):
        changed = {}
        for field in fields:
            old = before.get(field)
            new = after.get(field)
            if old != new:
                changed[field] = {"from": _jsonable(old), "to": _jsonable(new)}
        return changed

    def _check_snapshot_date(self, snapshot_date):
        parsed = _parse_calendar_date(snapshot_date, "snapshot_date")
        latest = self._local_date()
        if parsed.isoformat() > latest:
            raise _Refusal(
                "snapshot_date_in_future",
                "snapshot_date `%s` is later than the current America/Chicago date %s; a snapshot cannot be dated in the future."
                % (snapshot_date, latest),
                "snapshot_date",
            )
        return parsed.isoformat()

    def _normalize_files(self, files):
        if files is None:
            return []
        if not isinstance(files, list):
            raise _Refusal(
                "invalid_type", "`files` must be an array of {path, size_bytes, sha256} objects.", "files"
            )
        result = []
        seen = []
        for entry in files:
            if not isinstance(entry, dict):
                raise _Refusal(
                    "invalid_type", "Each `files` entry must be an object with path, size_bytes and sha256.", "files"
                )
            path = _as_str(entry.get("path"), "files[].path")
            if path in seen:
                raise _Refusal(
                    "duplicate_manifest_path",
                    "Manifest path `%s` appears more than once; every path must be unique." % path,
                    "files",
                )
            seen.append(path)
            size = _as_int(entry.get("size_bytes"), "files[].size_bytes", 0)
            sha = entry.get("sha256")
            if not isinstance(sha, str) or not CHECKSUM_RE.match(sha):
                raise _Refusal(
                    "invalid_checksum",
                    "files[].sha256 for `%s` must be 64 lowercase hex characters." % path,
                    "files",
                )
            result.append(RevisionFile(path=path, size_bytes=size, sha256=sha))
        return result

    def _normalize_splits(self, split_row_counts, row_count):
        if split_row_counts is None:
            return []
        if not isinstance(split_row_counts, list):
            raise _Refusal(
                "invalid_type",
                "`split_row_counts` must be an array of {split, row_count} objects.",
                "split_row_counts",
            )
        result = []
        for entry in split_row_counts:
            if not isinstance(entry, dict):
                raise _Refusal(
                    "invalid_type",
                    "Each `split_row_counts` entry must be an object with split and row_count.",
                    "split_row_counts",
                )
            name = _as_str(entry.get("split"), "split_row_counts[].split")
            count = _as_int(entry.get("row_count"), "split_row_counts[].row_count", 0)
            result.append(SplitRowCount(split=name, row_count=count))
        total = sum(item.row_count for item in result)
        if result and total != row_count:
            raise _Refusal(
                "split_row_counts_mismatch",
                "split_row_counts sum to %d but row_count is %d; they must agree." % (total, row_count),
                "split_row_counts",
            )
        return result

    def _validate_material(self, dataset, snapshot_date, row_count, schema_version,
                           checksum_value, access_tier, files, split_row_counts, total_bytes):
        if dataset.status != "active":
            raise _Refusal(
                "dataset_retired",
                "Dataset `%s` is retired; no new revision can be staged or published for it."
                % dataset.dataset_code,
                "dataset",
            )
        date_value = self._check_snapshot_date(snapshot_date)
        rows = _as_int(row_count, "row_count", 1)
        label = _as_str(schema_version, "schema_version")
        known = [
            s for s in self.config.schema_versions.values()
            if s.dataset_id == dataset.dataset_id and s.schema_version == label
        ]
        if not known:
            available = sorted(
                s.schema_version for s in self.config.schema_versions.values()
                if s.dataset_id == dataset.dataset_id
            )
            raise _Refusal(
                "schema_version_not_found",
                "Dataset `%s` has no schema version `%s`; registered labels: %s."
                % (dataset.dataset_code, label, ", ".join(available) or "none"),
                "schema_version",
            )
        if not isinstance(checksum_value, str) or not CHECKSUM_RE.match(checksum_value):
            raise _Refusal(
                "invalid_checksum",
                "checksum_value must be 64 lowercase hex characters (SHA-256).",
                "checksum_value",
            )
        if access_tier not in ACCESS_TIERS:
            raise _Refusal(
                "invalid_access_tier",
                "access_tier must be one of %s." % ", ".join(ACCESS_TIERS),
                "access_tier",
            )
        manifest = self._normalize_files(files)
        splits = self._normalize_splits(split_row_counts, rows)
        derived_bytes = sum(f.size_bytes for f in manifest) if manifest else None
        declared_bytes = None
        if total_bytes is not None:
            declared_bytes = _as_int(total_bytes, "total_bytes", 0)
        if derived_bytes is not None:
            if declared_bytes is not None and declared_bytes != derived_bytes:
                raise _Refusal(
                    "total_bytes_mismatch",
                    "total_bytes %d conflicts with the manifest total %d bytes; omit total_bytes when `files` is supplied."
                    % (declared_bytes, derived_bytes),
                    "total_bytes",
                )
            declared_bytes = derived_bytes
            digest = _manifest_digest(manifest)
            if digest != checksum_value:
                raise _Refusal(
                    "checksum_manifest_mismatch",
                    "checksum_value does not match the digest derived from the supplied file manifest.",
                    "checksum_value",
                )
        current = self._current_revision(dataset)
        if current is not None and current.checksum_value == checksum_value:
            raise _Refusal(
                "content_unchanged",
                "Checksum equals the dataset's current revision checksum; publish a revision only when the snapshot content changed.",
                "checksum_value",
            )
        return {
            "snapshot_date": date_value,
            "row_count": rows,
            "schema_version": label,
            "checksum_value": checksum_value,
            "access_tier": access_tier,
            "files": manifest,
            "split_row_counts": splits,
            "total_bytes": declared_bytes,
        }

    # ------------------------------------------------------------- serializers
    def _dataset_public(self, dataset):
        current = self._current_revision(dataset)
        return {
            "dataset_id": dataset.dataset_id,
            "dataset_code": dataset.dataset_code,
            "name": dataset.name,
            "description": dataset.description,
            "owner": dataset.owner,
            "license_code": dataset.license_code,
            "status": dataset.status,
            "current_revision_id": dataset.current_revision_id,
            "current_revision_reference": current.revision_reference if current else None,
            "created_at": dataset.created_at,
            "updated_at": dataset.updated_at,
            "retired_at": dataset.retired_at,
            "retirement_reason_code": dataset.retirement_reason_code,
            "retirement_note": dataset.retirement_note,
        }

    def _dataset_list_item(self, dataset):
        current = self._current_revision(dataset)
        revisions = [r for r in self.config.revisions.values() if r.dataset_id == dataset.dataset_id]
        return {
            "dataset_id": dataset.dataset_id,
            "dataset_code": dataset.dataset_code,
            "name": dataset.name,
            "owner": dataset.owner,
            "license_code": dataset.license_code,
            "status": dataset.status,
            "current_revision_reference": current.revision_reference if current else None,
            "current_checksum_value": current.checksum_value if current else None,
            "current_access_tier": current.access_tier if current else None,
            "current_snapshot_date": current.snapshot_date if current else None,
            "revision_count": len(revisions),
        }

    def _schema_public(self, schema):
        return {
            "schema_version_id": schema.schema_version_id,
            "dataset_id": schema.dataset_id,
            "dataset_code": self._dataset_code_of(schema.dataset_id),
            "schema_version": schema.schema_version,
            "columns": [c.model_dump() for c in schema.columns],
            "key_columns": list(schema.key_columns),
            "schema_digest": schema.schema_digest,
            "created_at": schema.created_at,
            "created_by": schema.created_by,
        }

    def _schema_for(self, revision):
        for schema in self.config.schema_versions.values():
            if (
                schema.dataset_id == revision.dataset_id
                and schema.schema_version == revision.schema_version
            ):
                return schema
        return None

    def _revision_summary(self, revision):
        dataset = self.config.datasets.get(revision.dataset_id)
        return {
            "revision_id": revision.revision_id,
            "revision_reference": revision.revision_reference,
            "revision_number": revision.revision_number,
            "snapshot_date": revision.snapshot_date,
            "row_count": revision.row_count,
            "schema_version": revision.schema_version,
            "checksum_value": revision.checksum_value,
            "access_tier": revision.access_tier,
            "status": revision.status,
            "is_current": bool(dataset and dataset.current_revision_id == revision.revision_id),
            "published_at": revision.published_at,
            "superseded_by_revision_reference": self._revision_reference_of(
                revision.superseded_by_revision_id
            ),
        }

    def _events_for(self, revision_id):
        rows = [e for e in self.config.events.values() if e.revision_id == revision_id]
        rows.sort(key=lambda e: (e.at, e.event_id))
        return [
            {
                "event_id": e.event_id,
                "event_type": e.event_type,
                "at": e.at,
                "actor": e.actor,
                "reason_code": e.reason_code,
                "note": e.note,
                "changed_fields": e.changed_fields,
            }
            for e in rows
        ]

    def _revision_full(self, revision):
        dataset = self.config.datasets[revision.dataset_id]
        schema = self._schema_for(revision)
        return {
            "revision_id": revision.revision_id,
            "revision_reference": revision.revision_reference,
            "dataset_id": revision.dataset_id,
            "dataset_code": dataset.dataset_code,
            "revision_number": revision.revision_number,
            "snapshot_date": revision.snapshot_date,
            "row_count": revision.row_count,
            "split_row_counts": [s.model_dump() for s in revision.split_row_counts],
            "total_bytes": revision.total_bytes,
            "schema_version": revision.schema_version,
            "schema": (
                {
                    "schema_version": schema.schema_version,
                    "columns": [c.model_dump() for c in schema.columns],
                    "key_columns": list(schema.key_columns),
                    "schema_digest": schema.schema_digest,
                }
                if schema
                else None
            ),
            "checksum_algorithm": revision.checksum_algorithm,
            "checksum_value": revision.checksum_value,
            "access_tier": revision.access_tier,
            "access_tier_changed_at": revision.access_tier_changed_at,
            "access_tier_change_reason": revision.access_tier_change_reason,
            "status": revision.status,
            "is_current": dataset.current_revision_id == revision.revision_id,
            "published_at": revision.published_at,
            "published_by": revision.published_by,
            "published_from_draft_reference": revision.published_from_draft_reference,
            "files": [f.model_dump() for f in revision.files],
            "superseded_by_revision_id": revision.superseded_by_revision_id,
            "superseded_by_revision_reference": self._revision_reference_of(
                revision.superseded_by_revision_id
            ),
            "superseded_at": revision.superseded_at,
            "supersession_reason_code": revision.supersession_reason_code,
            "supersession_note": revision.supersession_note,
            "retired_at": revision.retired_at,
            "retirement_reason_code": revision.retirement_reason_code,
            "retirement_note": revision.retirement_note,
            "notes": revision.notes,
            "events": self._events_for(revision.revision_id),
        }

    def _draft_public(self, draft):
        return {
            "draft_reference": draft.draft_reference,
            "dataset_id": draft.dataset_id,
            "dataset_code": self._dataset_code_of(draft.dataset_id),
            "snapshot_date": draft.snapshot_date,
            "row_count": draft.row_count,
            "split_row_counts": [s.model_dump() for s in draft.split_row_counts],
            "total_bytes": draft.total_bytes,
            "schema_version": draft.schema_version,
            "checksum_value": draft.checksum_value,
            "access_tier": draft.access_tier,
            "files": [f.model_dump() for f in draft.files],
            "notes": draft.notes,
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
            "staged_by": draft.staged_by,
        }

    def _event_public(self, event):
        return {
            "event_id": event.event_id,
            "event_type": event.event_type,
            "dataset_id": event.dataset_id,
            "dataset_code": self._dataset_code_of(event.dataset_id),
            "revision_id": event.revision_id,
            "revision_reference": self._revision_reference_of(event.revision_id),
            "draft_reference": event.draft_reference,
            "at": event.at,
            "actor": event.actor,
            "reason_code": event.reason_code,
            "note": event.note,
            "changed_fields": event.changed_fields,
        }

    def _page(self, rows, limit, offset):
        return {
            "items": rows[offset: offset + limit],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }

    # ------------------------------------------------------------- reference read
    @tool
    def get_reference_data(self) -> dict:
        """Return DataVault's closed vocabularies and formats.

        Read-only: access tiers, schema data types, the SHA-256 checksum and
        manifest-digest rule, status and reason-code catalogues, the revision
        reference format, snapshot-date and row-count rules, pagination limits,
        the member clock and the latest citable America/Chicago local date.

        Returns:
            A dict of reference blocks plus `current_time` and `local_date`, the
            latest snapshot_date a publication may cite.
        """
        return {
            "time_zone": "America/Chicago",
            "current_time": self._now(),
            "local_date": self._local_date(),
            "workday_local": "09:00-17:30",
            "instant_format": "UTC ISO 8601, e.g. 2026-07-20T14:00:00Z",
            "snapshot_date_format": "YYYY-MM-DD (as-of date of the extracted data; must not be later than the local publication date; never the publication instant)",
            "row_count_unit": "rows (records) summed across all splits; publication requires at least 1",
            "revision_reference_format": "dsv-<dataset_code>@r<revision_number>",
            "access_tiers": [
                {
                    "code": "open",
                    "meaning": "publishable outside the lab",
                    "downstream_effect": "any lab member may cite",
                },
                {
                    "code": "internal",
                    "meaning": "lab members only",
                    "downstream_effect": "citable inside Ridgeway only",
                },
                {
                    "code": "restricted",
                    "meaning": "named project or DUA only",
                    "downstream_effect": "citable only for the approved project; the citing configuration must be refused otherwise",
                },
            ],
            "schema_data_types": list(SCHEMA_DATA_TYPES),
            "checksum": {
                "algorithm": "sha256",
                "value_format": "64 lowercase hex characters",
                "manifest_digest": "SHA-256 over the UTF-8 string formed by joining one line per file, in manifest order, of `path` + TAB + `size_bytes` + TAB + per-file `sha256`, joined by newline with no trailing newline (lab policy; local definition)",
            },
            "dataset_statuses": ["active", "retired"],
            "schema_version_statuses": ["draft", "active", "retired"],
            "revision_statuses": ["published", "superseded", "retired"],
            "supersession_reason_codes": list(SUPERSESSION_REASONS),
            "revision_retirement_reason_codes": list(REVISION_RETIREMENT_REASONS),
            "dataset_retirement_reason_codes": list(DATASET_RETIREMENT_REASONS),
            "event_types": list(EVENT_TYPES),
            "pagination": {"default_limit": DEFAULT_LIMIT, "max_limit": MAX_LIMIT},
        }

    # --------------------------------------------------------------- dataset reads
    @tool
    def list_datasets(
        self,
        query: Optional[str] = None,
        status: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List registered datasets with their current citable revision facts.

        Read-only, ordered by dataset_code ascending and including retired
        datasets. Use it to find a dataset_code and the current revision
        reference, checksum, access tier and snapshot date to cite.

        Args:
            query: Optional case-insensitive free text matched against
                dataset_code, name, description and owner.
            status: Optional exact filter, `active` or `retired`.
            limit: Page size, default 20, maximum 100.
            offset: Number of datasets to skip, default 0.

        Returns:
            `items` of dataset summaries with current revision facts plus
            `total`, `limit` and `offset` for paging.
        """
        try:
            page_limit, page_offset = _as_page_args(limit, offset)
            if status is not None and status not in ("active", "retired"):
                raise _Refusal(
                    "invalid_status", "status must be `active` or `retired`.", "status"
                )
            needle = (
                query.strip().lower() if isinstance(query, str) and query.strip() else None
            )
            rows = []
            for dataset in sorted(self.config.datasets.values(), key=lambda d: d.dataset_code):
                if status is not None and dataset.status != status:
                    continue
                if needle is not None:
                    haystack = " ".join(
                        [dataset.dataset_code, dataset.name, dataset.description, dataset.owner]
                    ).lower()
                    if needle not in haystack:
                        continue
                rows.append(self._dataset_list_item(dataset))
            return self._page(rows, page_limit, page_offset)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def get_dataset(self, dataset: str) -> dict:
        """Read one dataset with its schema versions and revision history.

        Read-only full readback by dataset_code or dataset_id, including the
        ordered column manifest of every registered schema version and a
        newest-first revision summary. A retired dataset is returned with its
        status rather than refused.

        Args:
            dataset: dataset_code (e.g. `longctx-pile-2026.06`) or dataset_id
                (e.g. `ds_01`).

        Returns:
            `dataset` facts with `current_revision_reference`, a `schema_versions`
            list and a newest-first `revisions` summary list.
        """
        try:
            record = self._dataset(dataset)
        except _Refusal as exc:
            return exc.envelope()
        schemas = [
            self._schema_public(s) for s in sorted(
                (s for s in self.config.schema_versions.values() if s.dataset_id == record.dataset_id),
                key=lambda s: s.created_at,
            )
        ]
        revisions = [
            self._revision_summary(r) for r in sorted(
                (r for r in self.config.revisions.values() if r.dataset_id == record.dataset_id),
                key=lambda r: -r.revision_number,
            )
        ]
        return {
            "dataset": self._dataset_public(record),
            "schema_versions": schemas,
            "revisions": revisions,
        }

    @tool
    def list_dataset_revisions(
        self,
        dataset: str,
        status: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List one dataset's revision history, newest revision first.

        Read-only: includes superseded and retired revisions with their status,
        checksum, access tier, publication instant and supersession pointer, so a
        caller can see which revision is current and what replaced what.

        Args:
            dataset: dataset_code or dataset_id whose history to list.
            status: Optional exact filter, `published`, `superseded` or `retired`.
            limit: Page size, default 20, maximum 100.
            offset: Number of revisions to skip, default 0.

        Returns:
            `dataset_code` and newest-first `items` of revision summaries, with
            `total`, `limit` and `offset`; an empty `items` list when none match.
        """
        try:
            page_limit, page_offset = _as_page_args(limit, offset)
            if status is not None and status not in (
                "published",
                "superseded",
                "retired",
            ):
                raise _Refusal(
                    "invalid_status",
                    "status must be `published`, `superseded` or `retired`.",
                    "status",
                )
            record = self._dataset(dataset)
        except _Refusal as exc:
            return exc.envelope()
        rows = [
            self._revision_summary(r)
            for r in sorted(
                (r for r in self.config.revisions.values() if r.dataset_id == record.dataset_id),
                key=lambda r: -r.revision_number,
            )
            if status is None or r.status == status
        ]
        page = self._page(rows, page_limit, page_offset)
        return {
            "dataset_code": record.dataset_code,
            "items": page["items"],
            "total": page["total"],
            "limit": page["limit"],
            "offset": page["offset"],
        }

    @tool
    def get_dataset_revision(self, revision: str) -> dict:
        """Read one dataset revision by reference or id, whatever its status.

        Read-only citable read: snapshot date, row count, split counts, schema
        manifest, SHA-256 checksum, access tier, status, supersession or
        retirement pointers, the content manifest and that revision's audit
        events. Superseded and retired revisions are returned normally with
        their status, never refused.

        Args:
            revision: revision_reference such as `dsv-longctx-pile-2026.06@r1`,
                or a revision_id such as `rv_01`.

        Returns:
            The full revision record including `checksum_value`, `status`,
            `is_current`, `superseded_by_revision_reference` and `events`.
        """
        try:
            record = self._revision(revision)
        except _Refusal as exc:
            return exc.envelope()
        return self._revision_full(record)

    @tool
    def verify_revision_checksum(self, revision: str, checksum_value: str) -> dict:
        """Compare a caller-held SHA-256 with the checksum stored on a revision.

        Read-only check for a citing configuration. A mismatch, or a revision
        that is superseded or retired, is a normal successful result: DataVault
        reports it and the citing member refuses the configuration.

        Args:
            revision: revision_reference or revision_id to verify against.
            checksum_value: The SHA-256 the caller holds, 64 lowercase hex
                characters, compared case-sensitively with the stored value.

        Returns:
            `matches`, `stored_checksum_value`, `submitted_checksum_value`,
            `revision_status`, `is_current`, `snapshot_date`, `row_count`,
            `access_tier` and `checked_at`; an error envelope only for an
            unknown revision or a malformed checksum.
        """
        try:
            record = self._revision(revision)
            if not isinstance(checksum_value, str) or not CHECKSUM_RE.match(checksum_value):
                raise _Refusal(
                    "invalid_checksum",
                    "checksum_value must be 64 lowercase hex characters (SHA-256).",
                    "checksum_value",
                )
        except _Refusal as exc:
            return exc.envelope()
        dataset = self.config.datasets[record.dataset_id]
        return {
            "revision_reference": record.revision_reference,
            "dataset_code": dataset.dataset_code,
            "checksum_algorithm": record.checksum_algorithm,
            "stored_checksum_value": record.checksum_value,
            "submitted_checksum_value": checksum_value,
            "matches": record.checksum_value == checksum_value,
            "revision_status": record.status,
            "is_current": dataset.current_revision_id == record.revision_id,
            "snapshot_date": record.snapshot_date,
            "row_count": record.row_count,
            "access_tier": record.access_tier,
            "checked_at": self._now(),
        }

    @tool
    def list_revision_events(
        self,
        dataset: Optional[str] = None,
        revision: Optional[str] = None,
        event_type: Optional[str] = None,
        from_instant: Optional[str] = None,
        to_instant: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List the append-only audit events, newest first.

        Read-only explanation of why a revision stopped being current: filter by
        dataset, by revision, by event type and by an inclusive instant range.

        Args:
            dataset: Optional dataset_code or dataset_id to restrict events.
            revision: Optional revision_reference or revision_id to restrict
                events.
            event_type: Optional exact type such as `revision_superseded`,
                `revision_retired` or `access_tier_changed`.
            from_instant: Optional inclusive lower bound, UTC ISO 8601 instant
                (the `from` filter).
            to_instant: Optional inclusive upper bound, UTC ISO 8601 instant.
            limit: Page size, default 20, maximum 100.
            offset: Number of events to skip, default 0.

        Returns:
            Newest-first `items` with `event_type`, `at`, `reason_code`,
            `changed_fields` and the parent dataset and revision references,
            plus `total`, `limit` and `offset`.
        """
        try:
            page_limit, page_offset = _as_page_args(limit, offset)
            if event_type is not None and event_type not in EVENT_TYPES:
                raise _Refusal(
                    "invalid_event_type",
                    "event_type must be one of: %s." % ", ".join(EVENT_TYPES),
                    "event_type",
                )
            dataset_id = self._dataset(dataset).dataset_id if dataset is not None else None
            revision_id = self._revision(revision).revision_id if revision is not None else None
            lower = _parse_instant(from_instant, "from") if from_instant is not None else None
            upper = _parse_instant(to_instant, "to") if to_instant is not None else None
        except _Refusal as exc:
            return exc.envelope()
        rows = []
        for event in self.config.events.values():
            if dataset_id is not None and event.dataset_id != dataset_id:
                continue
            if revision_id is not None and event.revision_id != revision_id:
                continue
            if event_type is not None and event.event_type != event_type:
                continue
            at = _parse_instant(event.at, "at")
            if lower is not None and at < lower:
                continue
            if upper is not None and at > upper:
                continue
            rows.append(event)
        rows.sort(key=lambda e: (_parse_instant(e.at, "at"), e.event_id), reverse=True)
        page = self._page([self._event_public(e) for e in rows], page_limit, page_offset)
        return page

    @tool
    def list_revision_drafts(
        self,
        dataset: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List staged, unpublished revision drafts, newest first.

        Read-only view of the staging area so the steward can recover a
        draft_reference, confirm a correction landed, or check that nothing is
        pending. Drafts carry no revision reference and are invisible to other
        members.

        Args:
            dataset: Optional dataset_code or dataset_id to restrict the list.
            limit: Page size, default 20, maximum 100.
            offset: Number of drafts to skip, default 0.

        Returns:
            `items` of full draft records with their material fields and `files`,
            plus `total`, `limit` and `offset`.
        """
        try:
            page_limit, page_offset = _as_page_args(limit, offset)
            dataset_id = self._dataset(dataset).dataset_id if dataset is not None else None
        except _Refusal as exc:
            return exc.envelope()
        rows = [
            d for d in self.config.drafts.values()
            if dataset_id is None or d.dataset_id == dataset_id
        ]
        rows.sort(key=lambda d: (d.created_at, d.draft_reference), reverse=True)
        page = self._page([self._draft_public(d) for d in rows], page_limit, page_offset)
        return page

    # --------------------------------------------------------------- dataset writes
    @tool
    def register_dataset(
        self,
        dataset_code: str,
        name: str,
        description: str,
        owner: str,
        license_code: str,
    ) -> dict:
        """Register a durable dataset identity that revisions will hang off.

        Creates the dataset in status `active` with no current revision. The
        dataset_code becomes part of every revision reference of this dataset
        and is never reused, including after retirement.

        Args:
            dataset_code: Stable lowercase slug of letters, digits, dots,
                hyphens and underscores, e.g. `longctx-pile-2026.07`.
            name: Human display name of the dataset.
            description: Purpose of the dataset and what its snapshots contain.
            owner: Accountable owner, e.g. `Ridgeway language-model group`.
            license_code: Short licence code such as `lab-internal` or
                `cc-by-4.0`.

        Returns:
            The created dataset with `dataset_id`, `dataset_code`, status
            `active` and `current_revision_id` null; register a schema version
            next before staging a revision.
        """
        try:
            with self._atomic():
                code = _as_str(dataset_code, "dataset_code")
                if not DATASET_CODE_RE.match(code):
                    raise _Refusal(
                        "invalid_dataset_code",
                        "dataset_code must be a lowercase slug of letters, digits, dots, hyphens and underscores, e.g. `longctx-pile-2026.07`; received %r."
                        % dataset_code,
                        "dataset_code",
                    )
                for existing in self.config.datasets.values():
                    if existing.dataset_code == code:
                        raise _Refusal(
                            "dataset_code_taken",
                            "Dataset code `%s` is already registered as %s and codes are never reused."
                            % (code, existing.dataset_id),
                            "dataset_code",
                        )
                display_name = _as_str(name, "name")
                purpose = _as_str(description, "description")
                accountable = _as_str(owner, "owner")
                licence = _as_str(license_code, "license_code")
                dataset_id = self._next_id(
                    "dataset_seq", self.config.datasets, "ds_", 2
                )
                now = self._now()
                record = Dataset(
                    dataset_id=dataset_id,
                    dataset_code=code,
                    name=display_name,
                    description=purpose,
                    owner=accountable,
                    license_code=licence,
                    status="active",
                    current_revision_id=None,
                    created_at=now,
                    updated_at=now,
                )
                self.config.datasets[dataset_id] = record
                self._emit("dataset_registered", dataset_id)
                response = self._dataset_public(record)
            return response
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def update_dataset(
        self,
        dataset: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
        owner: Optional[str] = None,
        license_code: Optional[str] = None,
    ) -> dict:
        """Correct a dataset's descriptive facts without touching any revision.

        Only the supplied fields change; omitted fields keep their values. A
        published revision's material facts are never edited here. A retired
        dataset cannot be corrected.

        Args:
            dataset: dataset_code or dataset_id of the dataset to correct.
            name: Replacement display name; omit to keep the current one.
            description: Replacement description; omit to keep the current one.
            owner: Replacement accountable owner; omit to keep the current one.
            license_code: Replacement licence code; omit to keep the current one.

        Returns:
            The updated dataset record plus `changed_fields` mapping each edited
            field to its before and after values.
        """
        try:
            with self._atomic():
                record = self._dataset(dataset)
                if record.status == "retired":
                    raise _Refusal(
                        "dataset_retired",
                        "Dataset `%s` is retired; its descriptive facts are frozen."
                        % record.dataset_code,
                        "dataset",
                    )
                before = record.model_dump()
                updates = {}
                for field, value in (
                    ("name", name),
                    ("description", description),
                    ("owner", owner),
                    ("license_code", license_code),
                ):
                    if value is not None:
                        updates[field] = _as_str(value, field)
                if not updates:
                    raise _Refusal(
                        "no_changes_supplied",
                        "Supply at least one of name, description, owner or license_code to correct.",
                        "dataset",
                    )
                for field, value in updates.items():
                    setattr(record, field, value)
                record.updated_at = self._now()
                changed = self._diff(before, record.model_dump(), list(updates))
                self._emit("dataset_updated", record.dataset_id, changed_fields=changed)
                response = self._dataset_public(record)
                response["changed_fields"] = changed
            return response
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def retire_dataset(
        self,
        dataset: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Retire a whole dataset so it can never receive another revision.

        Every published, superseded and retired revision stays readable. The
        dataset must have no current published revision first: retire that
        revision with retire_dataset_revision, which clears the current pointer.
        Retirement is terminal.

        Args:
            dataset: dataset_code or dataset_id to retire.
            reason_code: One of `dataset_obsolete`, `licence_withdrawn`,
                `registered_in_error`, `other`.
            note: Optional steward explanation stored with the retirement.

        Returns:
            The retired dataset with status `retired`, `retired_at`,
            `retirement_reason_code` and `retirement_note`.
        """
        try:
            with self._atomic():
                record = self._dataset(dataset)
                if reason_code not in DATASET_RETIREMENT_REASONS:
                    raise _Refusal(
                        "invalid_reason_code",
                        "reason_code must be one of: %s."
                        % ", ".join(DATASET_RETIREMENT_REASONS),
                        "reason_code",
                    )
                if note is not None:
                    _as_str(note, "note", allow_blank=True)
                if record.status == "retired":
                    raise _Refusal(
                        "dataset_already_retired",
                        "Dataset `%s` is already retired." % record.dataset_code,
                        "dataset",
                    )
                if record.current_revision_id is not None:
                    current = self.config.revisions[record.current_revision_id]
                    raise _Refusal(
                        "dataset_has_current_revision",
                        "Dataset `%s` still has current revision %s; retire that revision first with retire_dataset_revision."
                        % (record.dataset_code, current.revision_reference),
                        "dataset",
                    )
                before = record.model_dump()
                record.status = "retired"
                record.retired_at = self._now()
                record.retirement_reason_code = reason_code
                record.retirement_note = note
                record.updated_at = self._now()
                changed = self._diff(
                    before,
                    record.model_dump(),
                    ["status", "retired_at", "retirement_reason_code", "retirement_note"],
                )
                self._emit(
                    "dataset_retired",
                    record.dataset_id,
                    reason_code=reason_code,
                    note=note,
                    changed_fields=changed,
                )
                response = self._dataset_public(record)
            return response
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def register_schema_version(
        self,
        dataset: str,
        schema_version: str,
        columns: List[dict],
        key_columns: Optional[List[str]] = None,
    ) -> dict:
        """Register an immutable ordered column manifest for a dataset.

        The returned label is what a revision draft cites. Positions must be
        contiguous from 1, names unique, and data types from the closed
        catalogue. A corrected manifest is registered under a new label; an
        identical column set or a reused label is refused.

        Args:
            dataset: dataset_code or dataset_id the manifest belongs to.
            schema_version: Label unique within the dataset, e.g. `v2`.
            columns: Ordered array of {position, name, data_type, nullable,
                description}; data_type is one of string, int64, float64, bool,
                date, timestamp, category.
            key_columns: Optional ordered column names forming the record key;
                defaults to an empty array.

        Returns:
            The created manifest with `schema_version`, `columns`,
            `key_columns` and `schema_digest`; cite its label when staging a
            revision draft.
        """
        try:
            with self._atomic():
                record = self._dataset(dataset)
                if record.status != "active":
                    raise _Refusal(
                        "dataset_retired",
                        "Dataset `%s` is retired; no new schema version can be registered."
                        % record.dataset_code,
                        "dataset",
                    )
                label = _as_str(schema_version, "schema_version")
                normalized = self._normalize_columns(columns)
                digest = _schema_digest(normalized)
                siblings = [
                    s for s in self.config.schema_versions.values()
                    if s.dataset_id == record.dataset_id
                ]
                for sibling in siblings:
                    if sibling.schema_version == label:
                        raise _Refusal(
                            "schema_version_taken",
                            "Dataset `%s` already uses schema version label `%s`."
                            % (record.dataset_code, label),
                            "schema_version",
                        )
                    if sibling.schema_digest == digest:
                        raise _Refusal(
                            "schema_manifest_duplicate",
                            "An identical column manifest already exists on dataset `%s` as %s; register only a changed manifest."
                            % (record.dataset_code, sibling.schema_version),
                            "columns",
                        )
                keys = []
                if key_columns is not None:
                    if not isinstance(key_columns, list):
                        raise _Refusal(
                            "invalid_type",
                            "`key_columns` must be an array of column names.",
                            "key_columns",
                        )
                    names = [c.name for c in normalized]
                    for key in key_columns:
                        name = _as_str(key, "key_columns[]")
                        if name not in names:
                            raise _Refusal(
                                "unknown_key_column",
                                "key_columns entry `%s` is not a column of this manifest; known columns: %s."
                                % (name, ", ".join(names)),
                                "key_columns",
                            )
                        if name not in keys:
                            keys.append(name)
                schema_id = self._next_id(
                    "schema_seq", self.config.schema_versions, "sv_", 2
                )
                schema = SchemaVersion(
                    schema_version_id=schema_id,
                    dataset_id=record.dataset_id,
                    schema_version=label,
                    columns=normalized,
                    key_columns=keys,
                    schema_digest=digest,
                    created_at=self._now(),
                    created_by=ACTOR,
                )
                self.config.schema_versions[schema_id] = schema
                self._emit("schema_version_registered", record.dataset_id)
                response = self._schema_public(schema)
            return response
        except _Refusal as exc:
            return exc.envelope()

    # ---------------------------------------------------------------- draft writes
    @tool
    def save_revision_draft(
        self,
        dataset: str,
        snapshot_date: str,
        row_count: int,
        schema_version: str,
        checksum_value: str,
        access_tier: Literal["open", "internal", "restricted"],
        files: Optional[List[dict]] = None,
        split_row_counts: Optional[List[dict]] = None,
        total_bytes: Optional[int] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Stage a candidate revision; publishes nothing and consumes no number.

        Validates the snapshot date against the current America/Chicago date,
        the schema label against the dataset, the SHA-256 format, split counts
        against row_count, and a supplied manifest against checksum_value and
        total_bytes. A checksum equal to the dataset's current revision is
        refused as unchanged content. Drafts are invisible to other members.

        Args:
            dataset: dataset_code or dataset_id of an active dataset.
            snapshot_date: As-of calendar date of the extracted data,
                YYYY-MM-DD, not later than today in America/Chicago.
            row_count: Total rows across all splits; at least 1.
            schema_version: Label of a schema version registered on this
                dataset, e.g. `v1`.
            checksum_value: SHA-256 over the canonical content manifest, 64
                lowercase hex characters.
            access_tier: One of `open`, `internal`, `restricted`.
            files: Optional ordered manifest of {path, size_bytes, sha256} used
                to derive total_bytes and to verify checksum_value.
            split_row_counts: Optional array of {split, row_count} summing to
                row_count.
            total_bytes: Optional total size in bytes; omit it when `files` is
                supplied because it is derived from the manifest.
            notes: Optional note carried onto the published revision.

        Returns:
            The staged draft with its `draft_reference`, material fields and
            `files`; pass that reference to publish_dataset_revision.
        """
        try:
            with self._atomic():
                record = self._dataset(dataset)
                if notes is not None:
                    _as_str(notes, "notes", allow_blank=True)
                material = self._validate_material(
                    record,
                    snapshot_date,
                    row_count,
                    schema_version,
                    checksum_value,
                    access_tier,
                    files,
                    split_row_counts,
                    total_bytes,
                )
                reference = self._next_draft_reference()
                now = self._now()
                draft = RevisionDraft(
                    draft_reference=reference,
                    dataset_id=record.dataset_id,
                    snapshot_date=material["snapshot_date"],
                    row_count=material["row_count"],
                    split_row_counts=material["split_row_counts"],
                    total_bytes=material["total_bytes"],
                    schema_version=material["schema_version"],
                    checksum_value=material["checksum_value"],
                    access_tier=material["access_tier"],
                    files=material["files"],
                    notes=notes,
                    created_at=now,
                    updated_at=now,
                    staged_by=ACTOR,
                )
                self.config.drafts[reference] = draft
                self._emit("draft_staged", record.dataset_id, draft_reference=reference)
                response = self._draft_public(draft)
            return response
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def update_revision_draft(
        self,
        draft_reference: str,
        dataset: str,
        snapshot_date: str,
        row_count: int,
        schema_version: str,
        checksum_value: str,
        access_tier: Literal["open", "internal", "restricted"],
        files: Optional[List[dict]] = None,
        split_row_counts: Optional[List[dict]] = None,
        total_bytes: Optional[int] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Replace every material field of a staged draft before publication.

        Use it to fix a mistyped checksum, snapshot date, row count, schema
        label, access tier, manifest, or even the dataset the snapshot belongs
        to. Omitted optional fields are cleared. The same validations as staging
        apply, and the draft_reference is unchanged.

        Args:
            draft_reference: Draft to replace, e.g. `draft_01`.
            dataset: dataset_code or dataset_id the corrected snapshot actually
                belongs to.
            snapshot_date: Corrected as-of date, YYYY-MM-DD, not later than
                today in America/Chicago.
            row_count: Corrected total rows across splits; at least 1.
            schema_version: Corrected schema label registered on the target
                dataset.
            checksum_value: Corrected SHA-256, 64 lowercase hex characters.
            access_tier: One of `open`, `internal`, `restricted`.
            files: Optional replacement manifest of {path, size_bytes, sha256}.
            split_row_counts: Optional replacement {split, row_count} array
                summing to row_count.
            total_bytes: Optional replacement total size in bytes.
            notes: Optional replacement note.

        Returns:
            The replaced draft with its unchanged `draft_reference`, the current
            material fields and `changed_fields` showing before and after.
        """
        try:
            with self._atomic():
                draft = self._draft(draft_reference)
                record = self._dataset(dataset)
                if notes is not None:
                    _as_str(notes, "notes", allow_blank=True)
                material = self._validate_material(
                    record,
                    snapshot_date,
                    row_count,
                    schema_version,
                    checksum_value,
                    access_tier,
                    files,
                    split_row_counts,
                    total_bytes,
                )
                before = self._draft_public(draft)
                draft.dataset_id = record.dataset_id
                draft.snapshot_date = material["snapshot_date"]
                draft.row_count = material["row_count"]
                draft.split_row_counts = material["split_row_counts"]
                draft.total_bytes = material["total_bytes"]
                draft.schema_version = material["schema_version"]
                draft.checksum_value = material["checksum_value"]
                draft.access_tier = material["access_tier"]
                draft.files = material["files"]
                draft.notes = notes
                draft.updated_at = self._now()
                after = self._draft_public(draft)
                changed = self._diff(
                    before,
                    after,
                    [
                        "dataset_code",
                        "snapshot_date",
                        "row_count",
                        "split_row_counts",
                        "total_bytes",
                        "schema_version",
                        "checksum_value",
                        "access_tier",
                        "files",
                        "notes",
                    ],
                )
                self._emit(
                    "draft_updated",
                    record.dataset_id,
                    draft_reference=draft.draft_reference,
                    changed_fields=changed,
                )
                after["changed_fields"] = changed
            return after
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def discard_revision_draft(self, draft_reference: str, reason: str) -> dict:
        """Abandon an unpublished draft, leaving an audit event.

        The draft leaves the staging area and can no longer be updated or
        published; no revision number or revision reference is consumed.

        Args:
            draft_reference: Draft to discard, e.g. `draft_01`.
            reason: Why the draft is being abandoned; stored on the
                draft_discarded event.

        Returns:
            `draft_reference`, `dataset_id`, `dataset_code`, `discarded_at` and
            `reason`, with `revision_reference` null because nothing was
            published.
        """
        try:
            with self._atomic():
                reason_text = _as_str(reason, "reason", allow_blank=True)
                draft = self._draft(draft_reference)
                dataset = self.config.datasets[draft.dataset_id]
                self.config.consumed_drafts[draft.draft_reference] = ConsumedDraft(
                    draft_reference=draft.draft_reference,
                    dataset_id=draft.dataset_id,
                    outcome="discarded",
                    at=self._now(),
                    reason=reason_text,
                )
                del self.config.drafts[draft.draft_reference]
                self._emit(
                    "draft_discarded",
                    dataset.dataset_id,
                    draft_reference=draft.draft_reference,
                    note=reason_text,
                )
                response = {
                    "draft_reference": draft.draft_reference,
                    "dataset_id": dataset.dataset_id,
                    "dataset_code": dataset.dataset_code,
                    "discarded_at": self._now(),
                    "reason": reason_text,
                    "revision_reference": None,
                }
            return response
        except _Refusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------ revision writes
    @tool
    def publish_dataset_revision(self, draft_reference: str) -> dict:
        """Publish a staged draft as the dataset's next immutable revision.

        Re-validates the draft at publication: the dataset must still be active,
        the schema label must exist on it, the snapshot date must not be later
        than today in America/Chicago, and the checksum must differ from the
        current revision. The new revision becomes current; the previous
        revision stays `published` until supersede_dataset_revision names it.
        The draft is consumed and can never be published twice.

        Args:
            draft_reference: Draft to publish, e.g. `draft_01`, from
                save_revision_draft or list_revision_drafts.

        Returns:
            The published revision with `revision_reference`, `revision_number`,
            `checksum_value`, `status`, `is_current`, `published_at` and the
            previous current revision reference and status.
        """
        try:
            with self._atomic():
                draft = self._draft(draft_reference)
                dataset = self.config.datasets[draft.dataset_id]
                material = self._validate_material(
                    dataset,
                    draft.snapshot_date,
                    draft.row_count,
                    draft.schema_version,
                    draft.checksum_value,
                    draft.access_tier,
                    [f.model_dump() for f in draft.files],
                    [s.model_dump() for s in draft.split_row_counts],
                    draft.total_bytes,
                )
                previous = self._current_revision(dataset)
                numbers = [
                    r.revision_number for r in self.config.revisions.values()
                    if r.dataset_id == dataset.dataset_id
                ]
                number = (max(numbers) if numbers else 0) + 1
                revision_id = self._next_id(
                    "revision_seq", self.config.revisions, "rv_", 2
                )
                reference = _revision_reference(dataset.dataset_code, number)
                while reference in {r.revision_reference for r in self.config.revisions.values()}:
                    number += 1
                    reference = _revision_reference(dataset.dataset_code, number)
                revision = DatasetRevision(
                    revision_id=revision_id,
                    revision_reference=reference,
                    dataset_id=dataset.dataset_id,
                    revision_number=number,
                    snapshot_date=material["snapshot_date"],
                    row_count=material["row_count"],
                    split_row_counts=material["split_row_counts"],
                    total_bytes=material["total_bytes"],
                    schema_version=material["schema_version"],
                    files=material["files"],
                    checksum_value=material["checksum_value"],
                    access_tier=material["access_tier"],
                    status="published",
                    published_at=self._now(),
                    published_by=ACTOR,
                    published_from_draft_reference=draft.draft_reference,
                    notes=draft.notes,
                )
                self.config.revisions[revision_id] = revision
                self.config.consumed_drafts[draft.draft_reference] = ConsumedDraft(
                    draft_reference=draft.draft_reference,
                    dataset_id=dataset.dataset_id,
                    outcome="published",
                    revision_id=revision_id,
                    revision_reference=reference,
                    at=self._now(),
                )
                del self.config.drafts[draft.draft_reference]
                dataset.current_revision_id = revision_id
                self._emit(
                    "revision_published", dataset.dataset_id, revision_id=revision_id
                )
                response = {
                    "revision_id": revision.revision_id,
                    "revision_reference": revision.revision_reference,
                    "dataset_id": dataset.dataset_id,
                    "dataset_code": dataset.dataset_code,
                    "revision_number": revision.revision_number,
                    "snapshot_date": revision.snapshot_date,
                    "row_count": revision.row_count,
                    "schema_version": revision.schema_version,
                    "checksum_algorithm": revision.checksum_algorithm,
                    "checksum_value": revision.checksum_value,
                    "access_tier": revision.access_tier,
                    "status": revision.status,
                    "is_current": True,
                    "published_at": revision.published_at,
                    "published_by": revision.published_by,
                    "published_from_draft_reference": revision.published_from_draft_reference,
                    "superseded_by_revision_id": None,
                    "previous_current_revision_reference": (
                        previous.revision_reference if previous else None
                    ),
                    "previous_current_revision_status": (
                        previous.status if previous else None
                    ),
                }
            return response
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def supersede_dataset_revision(
        self,
        revision: str,
        replacement_revision: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Record that an earlier published revision has been replaced.

        The earlier revision must be `published` and the replacement must be a
        published revision of the same dataset that is neither superseded nor
        retired. Supersession is not reversible: repair a mistaken supersession
        by superseding or retiring the wrong replacement, never by un-superseding.
        The earlier revision keeps its reference, checksum, row count, snapshot
        date and events, and downstream readers see the new status at once.

        Args:
            revision: revision_reference or revision_id of the earlier revision
                being replaced.
            replacement_revision: revision_reference or revision_id of the
                published replacement of the same dataset.
            reason_code: One of `corrected_extract`, `metadata_error`,
                `schema_change`, `licence_change`, `other`.
            note: Optional steward explanation stored on the superseded
                revision.

        Returns:
            The superseded revision with `superseded_by_revision_reference`,
            `superseded_at`, `supersession_reason_code` and the dataset's
            current revision reference.
        """
        try:
            with self._atomic():
                earlier = self._revision(revision)
                replacement = self._revision(replacement_revision)
                if reason_code not in SUPERSESSION_REASONS:
                    raise _Refusal(
                        "invalid_reason_code",
                        "reason_code must be one of: %s."
                        % ", ".join(SUPERSESSION_REASONS),
                        "reason_code",
                    )
                if note is not None:
                    _as_str(note, "note", allow_blank=True)
                if earlier.revision_id == replacement.revision_id:
                    raise _Refusal(
                        "revision_is_replacement",
                        "A revision cannot supersede itself; name a different published replacement.",
                        "replacement_revision",
                    )
                if earlier.dataset_id != replacement.dataset_id:
                    raise _Refusal(
                        "replacement_dataset_mismatch",
                        "Replacement %s belongs to another dataset; a replacement must be a published revision of the same dataset."
                        % replacement.revision_reference,
                        "replacement_revision",
                    )
                if earlier.status != "published":
                    raise _Refusal(
                        "revision_not_supersedable",
                        "Revision `%s` is already %s; supersession is not reversible. Repair a mistaken supersession by superseding or retiring the wrong replacement."
                        % (earlier.revision_reference, earlier.status),
                        "revision",
                    )
                if replacement.status != "published":
                    raise _Refusal(
                        "replacement_not_published",
                        "Replacement `%s` is %s; only a published revision can replace another."
                        % (replacement.revision_reference, replacement.status),
                        "replacement_revision",
                    )
                now = self._now()
                if _parse_instant(now, "current_time") < _parse_instant(
                    earlier.published_at, "published_at"
                ):
                    raise _Refusal(
                        "superseded_before_publication",
                        "The member clock %s is earlier than the revision's published_at %s."
                        % (now, earlier.published_at),
                        "revision",
                    )
                dataset = self.config.datasets[earlier.dataset_id]
                earlier.status = "superseded"
                earlier.superseded_by_revision_id = replacement.revision_id
                earlier.superseded_at = now
                earlier.supersession_reason_code = reason_code
                earlier.supersession_note = note
                if dataset.current_revision_id == earlier.revision_id:
                    dataset.current_revision_id = replacement.revision_id
                self._emit(
                    "revision_superseded",
                    dataset.dataset_id,
                    revision_id=earlier.revision_id,
                    reason_code=reason_code,
                    note=note,
                    changed_fields={
                        "status": {"from": "published", "to": "superseded"},
                        "superseded_by_revision_id": {
                            "from": None,
                            "to": replacement.revision_id,
                        },
                    },
                )
                current = self._current_revision(dataset)
                response = {
                    "revision_id": earlier.revision_id,
                    "revision_reference": earlier.revision_reference,
                    "dataset_code": dataset.dataset_code,
                    "status": earlier.status,
                    "is_current": dataset.current_revision_id == earlier.revision_id,
                    "superseded_by_revision_id": earlier.superseded_by_revision_id,
                    "superseded_by_revision_reference": replacement.revision_reference,
                    "superseded_at": earlier.superseded_at,
                    "supersession_reason_code": earlier.supersession_reason_code,
                    "supersession_note": earlier.supersession_note,
                    "checksum_value": earlier.checksum_value,
                    "dataset_current_revision_reference": (
                        current.revision_reference if current else None
                    ),
                }
            return response
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def retire_dataset_revision(
        self, revision: str, reason_code: str, note: Optional[str] = None
    ) -> dict:
        """Retire a published revision that must never be cited again.

        Terminal and replacement-free: use it for a wrong dataset, corrupt
        content or a record created in error. A superseded or already retired
        revision is refused. When the retired revision was current, the dataset
        is left with no citable revision until a valid one is published.

        Args:
            revision: revision_reference or revision_id of the revision to
                retire.
            reason_code: One of `wrong_dataset`, `corrupt_content`,
                `recorded_in_error`, `licence_withdrawn`, `other`.
            note: Optional steward explanation stored on the retired revision.

        Returns:
            The retired revision with `status`, `retired_at`,
            `retirement_reason_code`, `checksum_value` and the dataset's current
            revision reference (null when none remains).
        """
        try:
            with self._atomic():
                record = self._revision(revision)
                if reason_code not in REVISION_RETIREMENT_REASONS:
                    raise _Refusal(
                        "invalid_reason_code",
                        "reason_code must be one of: %s."
                        % ", ".join(REVISION_RETIREMENT_REASONS),
                        "reason_code",
                    )
                if note is not None:
                    _as_str(note, "note", allow_blank=True)
                if record.status != "published":
                    raise _Refusal(
                        "revision_not_retirable",
                        "Revision `%s` is already %s; a superseded revision has a replacement and a retired one is final."
                        % (record.revision_reference, record.status),
                        "revision",
                    )
                dataset = self.config.datasets[record.dataset_id]
                record.status = "retired"
                record.retired_at = self._now()
                record.retirement_reason_code = reason_code
                record.retirement_note = note
                if dataset.current_revision_id == record.revision_id:
                    dataset.current_revision_id = None
                self._emit(
                    "revision_retired",
                    dataset.dataset_id,
                    revision_id=record.revision_id,
                    reason_code=reason_code,
                    note=note,
                    changed_fields={
                        "status": {"from": "published", "to": "retired"}
                    },
                )
                current = self._current_revision(dataset)
                response = {
                    "revision_id": record.revision_id,
                    "revision_reference": record.revision_reference,
                    "dataset_code": dataset.dataset_code,
                    "status": record.status,
                    "is_current": dataset.current_revision_id == record.revision_id,
                    "retired_at": record.retired_at,
                    "retirement_reason_code": record.retirement_reason_code,
                    "retirement_note": record.retirement_note,
                    "dataset_current_revision_reference": (
                        current.revision_reference if current else None
                    ),
                    "checksum_value": record.checksum_value,
                }
            return response
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def reclassify_revision_access_tier(
        self,
        revision: str,
        access_tier: Literal["open", "internal", "restricted"],
        reason: str,
    ) -> dict:
        """Change the access tier of the dataset's current published revision.

        Only access_tier, access_tier_changed_at and access_tier_change_reason
        change; checksum, snapshot date, row count and schema stay untouched and
        the change is recorded as an audit event. A non-current, superseded or
        retired revision is refused because its citability is historical, and a
        requested tier equal to the current tier is refused as unchanged so no
        reclassification is recorded for a no-op.

        Args:
            revision: revision_reference or revision_id of the current published
                revision.
            access_tier: New tier, one of `open`, `internal`, `restricted`.
            reason: Why the tier is being changed; stored on the revision and
                the event.

        Returns:
            The revision with its new `access_tier`, `access_tier_changed_at`,
            `access_tier_change_reason` and unchanged content facts.
        """
        try:
            with self._atomic():
                record = self._revision(revision)
                reason_text = _as_str(reason, "reason")
                if access_tier not in ACCESS_TIERS:
                    raise _Refusal(
                        "invalid_access_tier",
                        "access_tier must be one of %s." % ", ".join(ACCESS_TIERS),
                        "access_tier",
                    )
                dataset = self.config.datasets[record.dataset_id]
                if dataset.current_revision_id != record.revision_id:
                    raise _Refusal(
                        "revision_not_reclassifiable",
                        "Revision `%s` is %s and not the dataset's current revision; only the current published revision can be reclassified."
                        % (record.revision_reference, record.status),
                        "revision",
                    )
                if record.status != "published":
                    raise _Refusal(
                        "revision_not_reclassifiable",
                        "Revision `%s` is %s; only the current published revision can be reclassified."
                        % (record.revision_reference, record.status),
                        "revision",
                    )
                previous_tier = record.access_tier
                if access_tier == previous_tier:
                    raise _Refusal(
                        "access_tier_unchanged",
                        "Revision `%s` already has access tier `%s`; supply a different tier to record a reclassification."
                        % (record.revision_reference, previous_tier),
                        "access_tier",
                    )
                record.access_tier = access_tier
                record.access_tier_changed_at = self._now()
                record.access_tier_change_reason = reason_text
                self._emit(
                    "access_tier_changed",
                    dataset.dataset_id,
                    revision_id=record.revision_id,
                    note=reason_text,
                    changed_fields={
                        "access_tier": {"from": previous_tier, "to": access_tier}
                    },
                )
                response = {
                    "revision_reference": record.revision_reference,
                    "dataset_code": dataset.dataset_code,
                    "status": record.status,
                    "is_current": True,
                    "access_tier": record.access_tier,
                    "access_tier_changed_at": record.access_tier_changed_at,
                    "access_tier_change_reason": record.access_tier_change_reason,
                    "checksum_value": record.checksum_value,
                    "snapshot_date": record.snapshot_date,
                    "row_count": record.row_count,
                    "schema_version": record.schema_version,
                }
            return response
        except _Refusal as exc:
            return exc.envelope()


DATABASE_SCHEMA = [
    SchemaColumn,
    SchemaVersion,
    RevisionFile,
    SplitRowCount,
    DatasetRevision,
    RevisionDraft,
    ConsumedDraft,
    RevisionEvent,
    Dataset,
    MainModel,
]

TOOL_CLASS = DataVault
