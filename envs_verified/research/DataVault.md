1. **Direction**
DataVault — the Ridgeway Model Lab data steward's immutable **dataset-revision registry**: it publishes a new dataset revision with its snapshot date, row count, schema version, SHA-256 checksum and access tier, answers revision lookups by reference, and supersedes or retires a revision so every downstream run can be traced to exactly one revision. It fills the ecosystem's upstream gap: no member yet owns the dataset snapshot facts (revision identity, content checksum, schema, row count, access tier) that RunDesk must copy and MetricsDesk must mark non-comparable.

2. **Overview**
Operator: the signed-in **data steward** of Ridgeway Model Lab (Northfield, Minnesota; America/Chicago; opening instant 2026-07-20T14:00:00Z). Two connected workflows: (a) *publish-and-cite* — register/confirm a dataset and its schema version, stage a revision draft, publish it as an immutable numbered revision whose reference + checksum the researcher copies into a RunDesk configuration, and answer `get_dataset_revision`/`verify_revision_checksum` reads by that reference; (b) *supersede-and-retire* — when a corrected extract arrives, publish the corrective revision and supersede the earlier one (earlier stays readable, loses current status, so MetricsDesk marks series bound to it non-comparable), or retire a revision that must never be cited, and reclassify a revision's access tier.

No vendor product is named in the brief, so this member is a **simulator-local API over real dataset-versioning semantics**. The verified primary source used for field semantics is the **Hugging Face Hub datasets API** (commit-SHA revision identity, `lastModified`, `private`/`gated` access flags, per-file LFS SHA-256 object ids) plus the **datasets-server `/info`** schema/row-count endpoint; **MLflow 2.x dataset tracking** (dataset `digest`, `source`, `schema`, `profile.num_rows`) and **MLCommons Croissant 1.0** (`cr:sha256`, `cr:contentSize`, `cr:Field`/`cr:dataType`) supply the checksum/schema/row-count vocabulary, and **DVC** supplies the "pin the dependency by content hash so a changed dataset forces a new run" convention. This run had no web access; those documents are named from knowledge and anything uncertain is flagged below. Local envelopes, tool names, revision-reference format and ID allocation are Draft's choices, not vendor facts.

Scope exclusions (deliberate): DataVault does **not** store run configurations (RunDesk), job status/logs (JobFloor), metric series (MetricsDesk), output artifacts (ArtifactStore), table grants/queries (TableGate) or model revisions (ModelShelf). It does not execute, download or re-hash dataset files, and it does not read or validate another member's records.

3. **Entities**

**Dataset** — one logical dataset the lab trains or evaluates on (e.g. the sparse-attention pretraining corpus, an evaluation set). Durable identity that outlives revisions; owns schema versions and revisions.
- Fields: `dataset_id` (opaque local id), `dataset_code` (stable human-citable slug, unique, lowercase, e.g. `longctx-pile-2026.06`), `name`, `description`/purpose, `owner` (steward or research group), `license_code` (short code such as `cc-by-4.0`, `lab-internal`), `status` (`active` | `retired`), `current_revision_id`, `created_at`, `updated_at`.
- Relationship: 1 Dataset → many SchemaVersion → many DatasetRevision; at most one revision is `current`.
- Source grounding: HF Hub repo identity (`id`, `cardData.license`, `tags` such as `license:...`, `private`/`gated`); Croissant `sc:name`/`sc:license`/`cr:includedInDataCatalog`. Local fields `dataset_code`, `owner`, `status` are simulation choices.

**SchemaVersion** — the ordered column manifest a revision was produced under; the object that makes "schema version" a checkable fact rather than a free-text label.
- Fields: `schema_version_id`, `dataset_id`, `schema_version` (label, e.g. `v1`, `v2`; unique per dataset), `columns` (ordered array of `{position, name, data_type, nullable, description?}`), `key_columns` (optional), `schema_digest` (optional SHA-256 over the canonical column manifest), `status` (`draft` | `active` | `retired`), `created_at`.
- Rule: immutable once any published revision cites it (see State & Rules).
- Source grounding: HF datasets-server `dataset_info.features` (ordered map of column name → `{"dtype": "string"}` or `{"dtype": {"class_label": {"names": [...]}}}`); MLflow `MLSchema` = ordered list of `MLSchemaField(name, type)`; Croissant `cr:RecordSet`/`cr:Field` with `cr:dataType` (`sc:Text`, `sc:Integer`, `sc:Float`, `sc:Boolean`, `sc:Date`, `sc:DateTime`). Local `nullable`, `key_columns`, `schema_digest`, `schema_version` labels are simulation choices.

**DatasetRevision** — the immutable record every downstream member cites. One row per published snapshot; the object RunDesk copies and MetricsDesk binds to.
- Fields: `revision_id` (opaque local id), `revision_reference` (citable, stable, unique, e.g. `dsv-longctx-pile-2026.06@r2`; never reused), `dataset_id`, `revision_number` (monotonic per dataset, starts at 1), `snapshot_date` (**calendar date** `YYYY-MM-DD`, the as-of date of the extracted data — not the publication instant), `row_count` (integer ≥ 0, **unit: records/rows across all splits of the snapshot**), `schema_version` (label of the cited SchemaVersion), `checksum_algorithm` (`sha256`, closed to that value), `checksum_value` (64 lowercase hex chars), `access_tier` (see Reference Data), `total_bytes` (optional integer, bytes), `file_count` (optional integer), `split_row_counts` (optional array of `{split, row_count}`), `notes`, `status` (`published` | `superseded` | `retired`), `published_at` (UTC instant), `published_by`, `superseded_by_revision_id`, `superseded_at`, `supersession_reason_code`, `supersession_note`, `retired_at`, `retirement_reason_code`, `retirement_note`, `access_tier_changed_at`, `access_tier_change_reason`.
- Relationship: exactly one `schema_version`; `superseded_by_revision_id` must be a published revision of the same dataset; a revision is superseded at most once and retired at most once, and never both.
- Source grounding: HF revision identity is the **commit SHA** returned as `sha` by `GET /api/datasets/{repo_id}[/revision/{revision}]`, with `lastModified` as the ISO-8601 modification instant — i.e. revision identity is separate from content checksum, and `lastModified` is not the data's snapshot date. Content checksums in HF are **per-file LFS SHA-256** (`lfs.oid`) with `lfs.size`; Croissant attaches `cr:sha256` and `cr:contentSize` per file object. MLflow's dataset `digest` is the dataset identity used in run inputs, with `source`, `schema` and `profile` (`num_rows`, `num_elements`) recorded alongside — the closest documented analogue of "row count + schema + checksum travel together". **Adaptation to flag:** the single `checksum_value` per revision over a canonical content manifest is a simulator design (HF hashes files, not a dataset manifest); `snapshot_date`, `access_tier` per revision, and `revision_number` are local.

**RevisionDraft** (optional, recommended) — a staged, not-yet-published revision so a mistyped row count, checksum or snapshot date is fixed before it becomes immutable and before a revision number is consumed.
- Fields: `draft_reference`, `dataset_id`, same material fields as DatasetRevision plus `created_at`, `updated_at`, `staged_by`. Invisible to every other member; carries no `revision_reference`.

**RevisionEvent** — append-only audit entry for every revision/dataset state change so supersession, retirement, reclassification and draft discards are never silent.
- Fields: `event_id`, `dataset_id`, `revision_id`/`draft_reference` (nullable), `event_type` (`dataset_registered`, `dataset_updated`, `dataset_retired`, `schema_version_registered`, `draft_staged`, `draft_updated`, `draft_discarded`, `revision_published`, `revision_superseded`, `revision_retired`, `access_tier_changed`), `at` (UTC instant), `actor`, `reason_code`, `note`, `changed_fields` (before/after).

4. **Tools**
Local names/signatures are Draft's; each capability below is what the workflow needs. Reads are the researcher's path to the upstream fact; writes are the steward's.

Discovery and reads
- **get_reference_data** — one read-only call returning: time zone and instant format, lab workday, the closed access-tier catalog, the closed field-type catalog, the checksum algorithm/spec and accepted checksum format, revision/schema/dataset status vocabularies, supersession and retirement reason codes, snapshot-date format and rule, row-count unit, pagination limits. Prevents the steward and researcher guessing a vocabulary.
- **list_datasets** — find a dataset by free text, `dataset_code`, owner or status; returns each dataset's current revision reference, current checksum, current `access_tier` and revision count so the researcher knows what is citable before copying anything.
- **get_dataset** — full readback of one dataset: descriptive fields, license, status, schema versions (labels + column manifests) and a revision summary list.
- **list_dataset_revisions** — one dataset's revision history newest first with per-revision status, `snapshot_date`, `row_count`, `schema_version`, checksum, access tier, publication instant and supersession pointer — the "which revision is current / what did this replace" view.
- **get_dataset_revision** — the citable read by `revision_reference` (or `revision_id`): dataset code, revision number, `snapshot_date`, `row_count`, `schema_version` with its column manifest, `checksum_algorithm` + `checksum_value`, `access_tier`, status, `published_at`, supersession/retirement pointers and reasons, and that revision's audit events. Must return a superseded or retired revision with its status rather than 404, because RunDesk and MetricsDesk still cite it.
- **verify_revision_checksum** — the counterpart check for the RunDesk validation path: caller supplies a revision reference and a SHA-256 value it holds; returns `matches` (boolean), the stored checksum, the algorithm, the revision status and whether it is current. A mismatch is a **normal result, not an error** (RunDesk, not DataVault, refuses the configuration).
- **list_revision_events** — filtered audit read (by dataset, revision, event type, time range) so a supersession, retirement or tier change can be explained after the fact.

Writes — dataset and schema
- **register_dataset** — creates the durable dataset identity (`dataset_code`, name, description, owner, `license_code`) and returns `dataset_id`; the only way a new dataset code comes into existence.
- **update_dataset** — corrects descriptive fields (name, description, owner, `license_code`) or retires the dataset with a reason so no further revision can be published, while every published revision stays readable. Refuses material changes to published revision facts (those go through supersession).
- **register_schema_version** — records the next schema version for a dataset with its ordered columns, data types, nullability and key columns; returns the `schema_version` label that a revision must cite. Refuses duplicate labels and duplicate column sets for the same dataset.

Writes — revision lifecycle
- **save_revision_draft** — stages a candidate revision (dataset, `snapshot_date`, `row_count`, `schema_version`, `checksum_value`, `access_tier`, optional bytes/file count/split counts, notes) and returns a `draft_reference`; validates formats and that the schema version belongs to the dataset; publishes nothing.
- **update_revision_draft** — replaces a draft's material fields wholesale with a reason, so a mis-keyed checksum, wrong snapshot date or wrong dataset is fixed before publication.
- **discard_revision_draft** — deletes a never-published draft; leaves an audit event and consumes no revision number.
- **publish_dataset_revision** — the core write: turns a validated draft (or a complete inline field set) into the dataset's next numbered **immutable** revision, sets it `current`, moves the previous current revision to `superseded` only when the caller also names it as superseded (see rules), and returns the `revision_reference`, revision number, checksum and status. Refusals: dataset unknown/retired; schema version unknown or not of that dataset; checksum not 64 lowercase hex; `snapshot_date` later than the publication date; `row_count` < 0 (local policy: refuse 0); checksum identical to the dataset's current revision checksum (content unchanged); duplicate draft already published.
- **supersede_dataset_revision** — the steward's explicit act: names the earlier revision, the replacement revision and a reason code/note, sets `superseded_by_revision_id`, `superseded_at` (UTC now) and status `superseded`. Refusals: replacement not of the same dataset, not published, or itself superseded/retired; earlier revision already superseded or retired; earlier == replacement; `superseded_at` earlier than the earlier revision's `published_at`. Effect visible immediately through `get_dataset_revision`, `list_dataset_revisions` and `get_dataset` (current pointer).
- **retire_dataset_revision** — retires a revision that must never be cited (wrong dataset, corrupt upload, recorded in error) **without** naming a replacement; terminal. Refuses retiring a revision that is already superseded, and refuses publishing/superseding anything against a retired revision.
- **reclassify_revision_access_tier** — changes the `access_tier` of the dataset's current published revision with a reason code and note, recorded as an event; does not change the checksum, `snapshot_date`, `row_count` or `schema_version`. Refuses non-current, superseded or retired revisions.

Trim if budget is tight: `list_revision_events` (events are also embedded in `get_dataset_revision`) and `get_dataset` (largely re-derivable from `list_datasets` + `list_dataset_revisions`) are the least load-bearing.

5. **State & Rules**

Lifecycle and immutability
- **DatasetRevision lifecycle:** (draft, optional) → `published` → `superseded` **or** → `retired`. `published` is immutable in every material field (`revision_reference`, `revision_number`, `snapshot_date`, `row_count`, `schema_version`, `checksum_value`, `access_tier`); the only permitted post-publication changes are `access_tier` via the dedicated reclassification tool, supersession, and retirement. *(Sourced: the brief's "dataset and model revisions are immutable once published"; grounded in HF's commit-SHA revision model, where a commit is an immutable snapshot and branch names move — HF docs, Hub API "Datasets" endpoints; DVC's content-hash pinning in `.dvc`/`dvc.lock`.)*
- **One current revision per dataset.** A dataset is `active` with a current revision or `retired`; a retired dataset accepts no new schema versions or revisions.
- **No draft leakage.** A RevisionDraft is absent from every other member's read; only `publish_dataset_revision` makes it citable. An abandoned draft is discarded, never published.

Eligibility and input constraints (publication gate)
- `dataset_code` must exist and be `active`; `schema_version` must exist on that dataset.
- `checksum_algorithm` is exactly `sha256`; `checksum_value` must be 64 lowercase hex characters. *(Grounding: Croissant 1.0 `cr:sha256`; HF LFS `oid` is the SHA-256 of the stored object.)* The local definition of what the digest covers — a canonical manifest over the ordered file list (path, size, per-file SHA-256) — is a **simulator choice** and must be stated in reference data, because HF hashes files individually, not a dataset manifest.
- `snapshot_date` is a calendar date in `YYYY-MM-DD`, is the as-of date of the extracted data, and must not be later than the publication date in America/Chicago. It is deliberately **not** the publication instant; do not substitute `published_at`. *(Grounding: HF's `lastModified` is a repository modification instant and does not express data currency; Datasheets for Datasets recommends recording collection/snapshot timing explicitly.)*
- `row_count` is a non-negative integer in **rows**; local policy refuses 0 for publication and requires `split_row_counts`, when supplied, to sum to `row_count`.
- `access_tier` must be in the closed catalog. A tier is revision-scoped here; HF's `private`/`gated` flags are repository-scoped and mutable without a new commit, so per-revision tier plus per-revision reclassification is an **adaptation**.
- Duplicate-content refusal: a revision whose checksum equals the dataset's current revision checksum is refused ("content unchanged") so a fake new version cannot be minted. Superseding revisions normally share `snapshot_date` with the revision they replace and differ in checksum and/or `row_count`.

Supersession, retirement and downstream effect
- **Supersession** is the only way an earlier revision stops being current while remaining citable as history. The superseded revision keeps its `revision_reference`, checksum, row count and events; it gains `superseded_by_revision_id`, `superseded_at` and a reason code. Downstream effect: **MetricsDesk marks series bound to a superseded revision non-comparable with later runs, and comparisons against runs on the new revision are refused until a new run is submitted** — DataVault's obligation is only that the status change is visible immediately by the same `revision_reference`. *(Brief: "DataVault → MetricsDesk (supersession)".)*
- **Retirement** is terminal and replacement-free (wrong dataset, corrupt content, record created in error). A retired revision must never be cited by a new run configuration; a retired revision cannot be superseded, and a dataset whose only revision is retired leaves nothing citable until a valid revision is published.
- **Incorrect supersession** is repaired by publishing a corrective revision and superseding the wrong replacement, or by retiring the wrong replacement — not by un-superseding the earlier revision (supersession is not reversible). State this as the recovery path in the tool result.

Corrections and stale/incorrect inputs
- Wrong *draft* field → `update_revision_draft` (audited), then publish.
- Wrong *published* material field (mis-transcribed checksum, wrong row count, wrong schema version, wrong snapshot date) → publish a corrective revision carrying the corrected facts and supersede the wrong one with reason code `metadata_error`. The wrong revision is superseded, never erased, and any run that cited it keeps its own record but becomes bound to a superseded revision.
- Wrong *dataset* on a published revision → retire it (`wrong_dataset`) and publish the same snapshot under the correct dataset; do not silently move it.
- Mistaken *reference* in a lookup → `get_dataset_revision` returns not-found with the closest matching `dataset_code`s; a caller assertion that a revision exists cannot override a known absent or retired record.
- **Unsent drafts** must exist without a published revision: an abandoned draft leaves no `revision_reference` and no citable fact.
- **Time inputs:** all stored instants are UTC instants; `superseded_at`/`retired_at`/`published_at` come from the member clock at 2026-07-20T14:00:00Z and later. No clock-skew tolerance and no processing of a future-dated event. `snapshot_date` is a date, not an instant, and must not be conflated with `published_at`.
- Nothing in this member validates another member's state: DataVault never inspects RunDesk configurations, job logs or metric series, and a caller's claim that a revision "is used by run X" carries no authority.

Uncertain / to settle in Draft
- Whether a RevisionDraft stage exists at all (recommended for correction coverage, but the brief only requires publish/supersede/lookup).
- Exact revision-reference format and whether `revision_number` appears in it.
- Whether a superseding publish must name the superseded revision in the same call or is always a separate `supersede_dataset_revision` call (the latter keeps the two audit acts distinct and is recommended).
- Whether `total_bytes`, `file_count` and `split_row_counts` are stored at all (source-grounded but not required by the brief).
- Whether the checksum manifest definition is exposed as a documented algorithm in reference data (recommended).

6. **Reference Data**

Required lookups (small, closed; needed by every publish and read):

**Access tiers** (closed catalog; drives downstream citability)

| code | meaning | downstream effect |
|---|---|---|
| `open` | publishable outside the lab; no use restriction beyond licence | any lab member may cite |
| `internal` | lab members only | citable inside Ridgeway only |
| `restricted` | named project/DUA only; steward approval per use | citable only for the approved project; RunDesk must refuse otherwise |

**Schema field data types** (closed; used by `register_schema_version` and shown on every revision read): `string`, `int64`, `float64`, `bool`, `date` (`YYYY-MM-DD`), `timestamp` (ISO 8601 UTC instant), `category` (enumerated labels). Grounding: HF `features.dtype` values and Croissant `cr:dataType` (`sc:Text`, `sc:Integer`, `sc:Float`, `sc:Boolean`, `sc:Date`, `sc:DateTime`) and MLflow `MLSchemaField.type`; the reduced set plus `nullable` is a local simplification.

**Checksum spec:** algorithm `sha256` only; 64 lowercase hex characters; computed over the canonical content manifest (ordered `path`, `size_bytes`, per-file `sha256`), documented in reference data. No other algorithms accepted.

**Statuses and reason codes:** dataset `active`/`retired`; schema version `draft`/`active`/`retired`; revision `published`/`superseded`/`retired`. Supersession reason codes: `corrected_extract`, `metadata_error`, `schema_change`, `licence_change`, `other`. Retirement reason codes: `wrong_dataset`, `corrupt_content`, `recorded_in_error`, `licence_withdrawn`, `other`.

**Time and formats:** America/Chicago (CDT, UTC-5) on Monday 20 July 2026; lab workday 09:00–17:30 local; all recorded instants in UTC ISO 8601 (`2026-07-20T14:00:00Z`); `snapshot_date` as `YYYY-MM-DD`; pagination limit default 20, max 100.

**Prerequisite opening data (illustrative, not a fixture catalog):** two active datasets with published revisions and no drafts for the July 2026 sparse-attention comparison, e.g. `longctx-pile-2026.06` (pretraining corpus, schema `v2`: `doc_id` string, `text` string, `token_count` int64, `source` category; licence `lab-internal`) with a current revision at revision number 1 or 2, `row_count` in the tens of millions, tier `internal`; and `eval-longbench-lite-2026.07` (evaluation set, schema `v1`, tier `open`). A later corrective extract for the pretraining corpus is the natural supersession case, and a revision recorded against the wrong dataset is the natural retirement case. Concrete revision references, checksums, row counts and snapshot dates are Draft's to fix; they must be internally consistent (checksum unique per dataset, `snapshot_date` ≤ 2026-07-20) and none may presuppose a run already existing.

No metric names, units, compute charges or queue catalogs belong here — those are MetricsDesk's and JobFloor's.

7. **Response Examples**

Source shapes below are **verified vendor shapes** kept only to show which fields carry the consequential facts; the local DataVault record/list/error envelopes, pagination objects and revision-reference strings are Draft's and are deliberately not specified here.

Hugging Face Hub, dataset info pinned to a revision (`GET /api/datasets/{repo_id}/revision/{revision}`) — revision identity and access flags:
```json
{
  "id": "nyu-mll/glue",
  "author": "nyu-mll",
  "sha": "bcdcba7a0b2c3d4e5f60718293a4b5c6d7e8f901",
  "lastModified": "2023-11-02T14:31:07.000Z",
  "private": false,
  "gated": false,
  "disabled": false,
  "downloads": 1234567,
  "likes": 210,
  "tags": ["task_categories:text-classification", "modality:text", "license:cc-by-4.0"],
  "cardData": { "license": "cc-by-4.0" },
  "siblings": [{ "rfilename": "README.md" }, { "rfilename": "data/train.parquet" }]
}
```
Take-aways for DataVault: `sha` is the immutable revision identity (a commit SHA, **not** a content checksum); `lastModified` is an instant, not a data snapshot date; `private`/`gated` are repository-level, mutable, and not per-revision.

Hugging Face Hub, expanded tree entry (`GET /api/datasets/{repo_id}/tree/{revision}?recursive=true&expand=true`) — per-file SHA-256 and size:
```json
{
  "type": "file",
  "path": "data/train.parquet",
  "size": 987654,
  "oid": "3f9c1e...git-blob-sha1",
  "lfs": { "oid": "9f2c...64-hex-sha256", "size": 987654, "pointerSize": 134 }
}
```

Hugging Face datasets-server `GET /info?dataset=...` — schema and row counts:
```json
{
  "dataset_info": {
    "description": "...",
    "license": "cc-by-4.0",
    "features": {
      "sentence": { "dtype": "string" },
      "label": { "dtype": { "class_label": { "names": ["entailment", "neutral", "contradiction"] } } },
      "idx": { "dtype": "int32" }
    },
    "splits": {
      "train": { "name": "train", "num_bytes": 5123456, "num_examples": 42000 },
      "validation": { "name": "validation", "num_bytes": 651234, "num_examples": 5200 }
    },
    "download_size": 6100000,
    "dataset_size": 5774690
  },
  "partial": false
}
```
Take-aways: `features` is the ordered schema; `splits[*].num_examples` is the row count per split — hence DataVault's `row_count` unit (total rows across splits) and optional `split_row_counts`.

MLflow 2.x dataset entity as logged on a run input (documented fields of `mlflow.data.Dataset`, surfaced as run input tags such as `mlflow.data.digest`, `mlflow.data.source`, `mlflow.data.schema`, `mlflow.data.profile`, `mlflow.data.context`): `name`, `digest`, `source_type`, `source`, `schema` (ordered `MLSchemaField(name, type)`), `profile` (e.g. `{"num_rows": 42000, "num_elements": 126000}`), `created_time`, `last_updated_time`. Take-away: checksum/digest, schema and row count travel **with** the dataset identity and are copied into the consuming record — the pattern DataVault's revision readback and RunDesk's configuration copy follow. *(Exact tag-name spelling is from memory of the MLflow 2.x docs and is unverified this run; treat the field set, not the tag strings, as the evidence.)*

MLCommons Croissant 1.0 excerpt — checksum and typed fields on file/record-set objects:
```json
{
  "@type": "cr:FileObject",
  "cr:name": "train.parquet",
  "cr:contentUrl": "data/train.parquet",
  "cr:contentSize": "987654",
  "cr:sha256": "9f2c...64-hex-sha256",
  "cr:encodingFormat": "application/x-parquet"
}
```
plus `cr:RecordSet` → `cr:field` → `cr:Field {cr:name, cr:dataType}` where `cr:dataType` is a schema.org type (`sc:Text`, `sc:Integer`, `sc:Float`, `sc:Boolean`, `sc:Date`, `sc:DateTime`).

**Limitation statement:** none of these is DataVault's own API. No public specification exists for a "Ridgeway Model Lab dataset registry", and no vendor product was named to imitate, so DataVault's endpoints, request/response envelopes, error codes, revision-reference format, draft stage and per-revision access tier are **simulation adaptations** grounded in the business facts above. Draft should define them, keep the checksum/reference/status semantics fixed, and mark the manifest-digest definition as local policy in reference data.