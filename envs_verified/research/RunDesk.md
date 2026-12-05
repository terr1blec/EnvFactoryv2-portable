## 1. Direction

**RunDesk** — the researcher's run-configuration desk for Ridgeway Model Lab. It fills the gap between the lab's published immutable dataset revisions (DataVault) and model revisions (ModelShelf) and the platform operator's scheduler (JobFloor): nothing in the catalogue lets a researcher compose, freeze, hash, submit and (before scheduling) withdraw an experiment run request that cites exactly one dataset revision and one model revision.

This is a supplied ecosystem member, so no gap/direction discovery was performed; scope is the one signed-in researcher.

## 2. Overview

The signed-in operator is the language-model group's researcher at Ridgeway Model Lab, Northfield, Minnesota (America/Chicago, UTC-5; opening instant 2026-07-20T14:00:00+00:00). Two connected workflows:

1. **Compose → submit.** The researcher reads a mirrored DataVault dataset-revision fact (revision reference, snapshot date, row count, schema version, SHA-256 checksum, access tier) and a mirrored ModelShelf model-revision fact (reference, architecture, parameter count, training-dataset citation, publication state), stages a run configuration (dataset revision + checksum, model revision, seed, hyperparameters, requested queue, metric names with units, expected output artifact names), fixes it in draft, then submits it once. Submission freezes the configuration, computes a configuration hash and issues a run request reference that JobFloor matches and MetricsDesk/ArtifactStore/TableGate key on.
2. **Withdraw or correct.** A wrong citation, checksum, seed, queue, metric unit or artifact name is fixed **in the draft** (no run reference is consumed). After submission the configuration is immutable: the only pre-scheduling recovery is withdrawal (which retires the request but keeps its reference, configuration and hash readable); after JobFloor first reports a status the withdrawal path is closed and the researcher must submit a new configuration, which becomes a distinct run request.

**Source grounding.** RunDesk is a simulator-local system, not a vendor product, so there is no public specification for its records, tools or response envelopes. Its submission semantics are grounded in **Amazon SageMaker AI's training-job API** (`CreateTrainingJob`, `DescribeTrainingJob`, `StopTrainingJob`, `UpdateTrainingJob`, `ListTrainingJobs` in the *Amazon SageMaker API Reference* / *Developer Guide*), which documents a job whose name is unique per account/Region, whose hyperparameters and input configuration are fixed at creation, and whose status is reported through a closed `TrainingJobStatus` enum with `SecondaryStatus` transitions. The "withdraw before scheduling" window is a **simulator adaptation**; the business evidence for it is **AWS Batch**'s documented `CancelJob` behaviour (jobs in `SUBMITTED`, `PENDING` or `RUNNABLE` are cancellable; jobs that have progressed to `STARTING` or `RUNNING` are refused with a `ClientException`). That is a different product and is cited as behavioural evidence only — it is not a SageMaker endpoint and must not be presented as one.

**Scope and exclusions (stated once).** RunDesk does **not** publish dataset or model revisions (DataVault, ModelShelf), schedule jobs, hold queue capacity, record exit codes, compute hours or logs (JobFloor), record metric series (MetricsDesk), store or serve artifacts (ArtifactStore), or query the predictions table (TableGate). It stores no run results; its readback of terminal state is a **mirror** of JobFloor's reported status, not an authority.

## 3. Entities

### 3.1 DatasetRevisionMirror (carried upstream fact, read-only in RunDesk)
The local copy of the DataVault revision fact the researcher cites. Purpose: validate and cite, never re-derive.

| Field | Type / unit | Constraint / source |
|---|---|---|
| `dataset_revision_reference` | string, opaque | Emitted by DataVault (`revision_reference`); stored **verbatim** and hashed verbatim. RunDesk must not parse or reformat it. |
| `dataset_code`, `dataset_name` | string | Descriptive only, for operator selection. |
| `snapshot_date` | date (`YYYY-MM-DD`) | DataVault fact; display only, not a RunDesk rule. |
| `row_count` | integer ≥ 0 | DataVault fact; display only. |
| `schema_version` | string label | DataVault fact; display only. |
| `checksum_algorithm` | `"SHA-256"` | DataVault states checksum is SHA-256. |
| `checksum_value` | 64 lowercase hex chars | The value the researcher copies into the configuration and RunDesk compares exactly. |
| `access_tier` | string, from DataVault's tier catalogue | Copied into the run request as provenance only (see 5.6 — RunDesk has no authorised tier-refusal rule). |
| `revision_state` | `published` \| `superseded` \| `retired` (mapped from DataVault's status/supersession/retirement pointers) | Drives refusal (retired) and provenance stamping (superseded). |
| `superseded_by_revision_reference` | string, nullable | Display only. |
| `observed_at` | UTC instant | When this mirror was last recorded. |

### 3.2 ModelRevisionMirror (carried upstream fact, read-only in RunDesk)
| Field | Type / unit | Constraint / source |
|---|---|---|
| `model_revision_reference` | string, opaque | Emitted by ModelShelf; stored and hashed verbatim. |
| `model_code`, `revision_number` | string, integer | Descriptive/selection only. |
| `architecture_code` | string | From ModelShelf's closed architecture catalogue. |
| `parameter_count` | integer ≥ 1 | Display only. |
| `training_dataset_revision_reference`, `training_dataset_checksum` | string | Display only — the model's *own* training citation, **not** a constraint on the run's dataset (see 5.7). |
| `publication_state` | `published` \| `retired` \| `superseded` (mapped from ModelShelf's `publication_state` + retirement/supersession pointers) | Drives refusal of a retired/unpublished revision. |
| `superseded_by_revision_reference` | string, nullable | Display only. |
| `observed_at` | UTC instant | When mirrored. |

### 3.3 RunDraft (mutable, invisible downstream)
`draft_reference` (RunDesk-issued), `staged_by`, `created_at`, `updated_at`, plus every configuration field in 3.5. A draft consumes no run request reference, appears in no JobFloor read, and may be updated wholesale or discarded.

### 3.4 RunRequest (immutable once submitted)
| Field | Type / unit | Note |
|---|---|---|
| `run_request_reference` | string, RunDesk-issued | **The shared handoff key.** Sequential, never reused, never re-issued (e.g. `RUN-2026-0001`; format is local and Draft's choice). Peers store it opaquely. |
| `status` | `submitted` \| `withdrawn` | RunDesk's own lifecycle only. Job progress is *not* a RunDesk status. |
| `configuration` | frozen object (3.5) | Byte-identical to what was validated; never edited. |
| `configuration_hash` | 64 lowercase hex chars | SHA-256 over the canonical form of `configuration` (5.3). |
| `config_hash_algorithm` | `"sha256-canonical-json-v1"` | Versioned so a future canonicalisation change is visible. |
| `cited_dataset_checksum` / `cited_dataset_state_at_submission` / `cited_model_state_at_submission` | string | Snapshot of the mirror facts at submission, so a later supersession or tier change never rewrites this run's provenance. |
| `submitted_at`, `submitted_by` | UTC instant, actor | |
| `withdrawal` | `{reason_code, note, at, by}` or null | Present only after withdrawal. |
| `job_status_mirror` | `{status, at, log_reference, exit_code, failure_reason}` or null | Latest status **reported by JobFloor**; RunDesk never invents one. |
| `created_from_draft_reference`, `campaign` | string, nullable | `campaign` is an optional local label for the July 2026 sparse-attention comparison (source analogue: SageMaker `ExperimentConfig.ExperimentName`); it is operator metadata outside the hash. |
| `operator_notes` | string, nullable | Outside the hash. |

### 3.5 Frozen configuration (the hashed value object)
`dataset_revision_reference`, `dataset_checksum` (64 hex), `model_revision_reference`, `seed` (integer, `0 ≤ seed ≤ 4294967295`), `hyperparameters` (string→string map, SageMaker-shaped, 1–100 entries, key 1–256 chars, value 1–2500 chars; numeric values as decimal strings), `requested_queue` (code from the queue catalogue), `metrics` (1..n of `{name, unit}`, names unique, unit from the closed unit catalogue), `expected_artifacts` (1..n of `{name}`, unique, plain file names matching `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`). `access_tier` and `dataset_row_count` are copied in as provenance (local choice, see 5.6).

### 3.6 RunRequestEvent (append-only audit)
`event_id`, `event_type` (`revision_fact_recorded`, `draft_created`, `draft_updated`, `draft_discarded`, `submitted`, `submission_refused`, `withdrawn`, `job_status_recorded`), `run_request_reference` / `draft_reference`, `at` (UTC instant), `actor`, `reason_code`, `note`, `changed_fields`.

## 4. Tools

Local names, signatures, defaults and envelopes are Draft's; below are the required capabilities, their source analogue and their refusal obligations. Roughly 16 substantive operations.

**Discovery / reference**
- **`get_reference_data`** — returns the closed catalogues and formats RunDesk enforces (queue codes, metric units, reason codes, name patterns, seed bounds, hyperparameter limits, hash algorithm and canonicalisation rule, reference format, pagination limits). Source analogue: SageMaker's documented field constraints (`TrainingJobName` pattern/length, `HyperParameters` map limits, `MetricDefinition` shape).
- **`list_dataset_revisions` / `get_dataset_revision`** — browse and read mirrored DataVault facts, including state and checksum, so the researcher copies the exact pair. Must show state so a retired revision is visibly non-citable before drafting.
- **`list_model_revisions` / `get_model_revision`** — same for ModelShelf facts, including `publication_state` and the training-dataset citation.

**Carried-fact ingestion (peer-owned, read-only in RunDesk)**
- **`record_dataset_revision`** — mirror/refresh a DataVault revision fact (reference, snapshot date, row count, schema version, checksum, access tier, state, supersession pointer). Re-recording the same reference updates the mirror (a tier change or supersession legitimately arrives this way) and logs `revision_fact_recorded` with changed fields; it never edits an existing run request.
- **`record_model_revision`** — same for ModelShelf, including retirement/supersession state.

**Draft lifecycle**
- **`save_run_draft`** — stage a configuration; returns `draft_reference`. May be saved with an incomplete or wrong citation (that is the point of a draft) but must reject malformed field *shapes* (bad checksum length, unknown queue code, unknown unit, duplicate metric name, illegal artifact name, out-of-range seed).
- **`update_run_draft`** — replace the draft's configuration wholesale to fix a wrong dataset revision, wrong checksum, wrong model revision, wrong seed, wrong queue, wrong metric or wrong artifact name. This is the whole correction surface for unsubmitted work; no run reference has been consumed.
- **`discard_run_draft`** — abandon a draft that should never be submitted, leaving an audit event and consuming no run reference.
- **`list_run_requests`** (status filter includes `draft`) — the operator's work queue: drafts, open submissions, withdrawn requests.

**Submission**
- **`submit_run_request`** — validate, freeze, hash, issue `run_request_reference`, return `{run_request_reference, status: "submitted", configuration_hash, config_hash_algorithm, submitted_at, cited_dataset_checksum}`. Documented refusals in 5.4. Source analogue: `CreateTrainingJob` (unique job name, fixed hyperparameters/inputs, returns a job ARN; a duplicate name raises `ResourceInUse`).
- **`withdraw_run_request`** — withdraw a **submitted** request only while no JobFloor status has been recorded; requires `reason_code` + `note`; sets `status: "withdrawn"` with `withdrawn_at`; keeps configuration, hash and reference readable. Refuses (a) an already-withdrawn request and (b) any request whose `job_status_mirror` is present, pointing to JobFloor's stop path. Source analogue (adaptation): AWS Batch `CancelJob` accepts `SUBMITTED`/`PENDING`/`RUNNABLE` and raises `ClientException` for `STARTING`/`RUNNING`; SageMaker's own `StopTrainingJob` acts on an already-running job and does not delete it or its configuration.

**Readback / verification**
- **`get_run_request`** — full readback: frozen configuration, hash, cited snapshot, status, withdrawal record, mirrored job status/log reference, and the current state of the cited dataset/model revisions (so the operator can see a run now bound to a superseded revision **without** the stored provenance changing).
- **`list_run_request_events`** — append-only trail filtered by run reference/draft/event type/instant range.
- **`verify_configuration_hash`** — recompute the canonical hash from the stored configuration and compare with the stored value, returning `{match, computed_hash, stored_hash, algorithm}`. Source analogue: the checksum-verification pattern already used by DataVault's `verify_revision_checksum`; this is what lets an analyst prove a cited hash still corresponds to the frozen configuration.
- **`record_job_status`** — mirror the platform operator's reported status for the same run request reference (`queued` \| `running` \| `succeeded` \| `failed`), with UTC instant, `log_reference`, optional `exit_code` and `failure_reason`. Appends to `job_status_mirror`; does not change `status`, does not create metrics or artifacts, and must not be used to fabricate a terminal state that JobFloor has not reported.

**Omitted deliberately:** any create/update of dataset or model revisions, any queue-capacity or instance-shape configuration, any metric-series or artifact operations, any run execution, any result search.

## 5. State & Rules

### 5.1 Lifecycle
`draft → submitted → (withdrawn | terminal-mirrored)`. A submitted request never returns to `draft`. A withdrawn request is terminal in RunDesk and is never resubmitted or reopened; a fresh attempt requires a new draft and produces a **new run request reference** (identical configuration may legitimately yield the *same* `configuration_hash` — that equality is a feature for reproducibility, and the two requests are still distinct records). A failed job likewise leaves the request `submitted` with `job_status_mirror.status = "failed"`; the fix is a new configuration, never an edit.

### 5.2 Immutability
Once `submit_run_request` succeeds, the configuration, the hash, the cited snapshot and the run reference are immutable. Only `withdrawal` (and the job-status mirror) may be appended. Source basis: SageMaker documents a training job's hyperparameters and input configuration as fixed at creation, with `UpdateTrainingJob` limited to debugger/profiler, environment, VPC and remote-debug settings — not hyperparameters, input channels or resource configuration (confirm the exact updatable field list against the current API reference before quoting it). The local analogue is stricter: RunDesk has no post-submission update operation at all.

### 5.3 Configuration hash
- Algorithm: SHA-256 over canonical JSON of exactly the 3.5 fields, keys sorted, no insignificant whitespace, hyperparameter keys sorted, `metrics` and `expected_artifacts` sorted by name, algorithm tag `sha256-canonical-json-v1` included.
- **Excluded:** run request reference, draft reference, timestamps, actor, `campaign`, `operator_notes`, and every mirrored/current-state field. Identical configurations must hash identically across runs, days and operators.
- References are hashed **verbatim** (ModelShelf's handoff rule: RunDesk keeps the cited model revision reference verbatim in the configuration hash). No normalisation, trimming or case-folding of peer references.
- This hash is simulator-local: SageMaker returns a job ARN and exposes no configuration digest.

### 5.4 Submission validation and documented refusals
Refuse, with a reason code and no run reference consumed:
1. `dataset_revision_unknown` — reference not in the mirror.
2. `dataset_revision_retired` — mirror state is `retired` (DataVault's own rule: a retired revision "must never be cited").
3. `dataset_checksum_mismatch` — cited checksum ≠ the mirror's checksum for that reference (the explicit RunDesk refusal in the shared workflow).
4. `model_revision_unknown` / `model_revision_unpublished` / `model_revision_retired` — the explicit "RunDesk refuses a retired revision".
5. `queue_not_requestable` — code not in the queue catalogue.
6. `metric_unit_unknown`, `duplicate_metric_name`, `no_metrics_declared`.
7. `invalid_artifact_name`, `duplicate_artifact_name`, `no_artifacts_declared`.
8. `invalid_seed`, `hyperparameters_invalid` (map size/key/value bounds).
9. `draft_not_found` / `draft_already_submitted`.

Refusals are recorded as `submission_refused` events and leave the draft intact for correction.

### 5.5 Withdrawal window (adaptation)
Withdrawal is permitted from `submitted_at` until JobFloor's **first** recorded status (the `queued` transition is the scheduling event in the shared workflow). After that, `withdraw_run_request` refuses with a reason pointing to JobFloor. The window is an instant-boundary rule, not a tolerance: no clock skew and no future-event tolerance is introduced. A withdrawn request must be excluded from the set JobFloor may schedule; RunDesk's readback is how that is observed.

### 5.6 What RunDesk does *not* rule on (guardrails against invented policy)
- **Access tier.** RunDesk copies `access_tier` into the configuration as provenance and surfaces it; nothing in the brief authorises RunDesk to refuse a `restricted` revision, and no grant mechanism exists here. Do not invent one; record the tier and let the operator's authorisation live where it belongs.
- **Superseded dataset revision at submission.** Supersession does not change a revision's checksum or content. RunDesk should not refuse it (the brief's only dataset refusal is checksum mismatch) but must stamp `cited_dataset_state_at_submission` and show the current state in `get_run_request`, so MetricsDesk's "not comparable with later runs" marking has a visible cause.
- **Model's training dataset citation vs the run's dataset.** The run may legitimately train/evaluate a model on a dataset other than the one the model cites as its training data. No equality rule exists; do not add one.
- **Queue capacity / shape.** RunDesk requests a queue code only. Whether the multi-GPU queue can accept the shape is JobFloor's determination and appears as a failed job — never as a RunDesk refusal.
- **Duplicate identical submissions.** Not forbidden; allow, with distinct references and equal hashes.

### 5.7 Correction coverage
- **Unsent drafts:** wrong dataset/model reference, wrong checksum, wrong seed, wrong queue, wrong metric unit or name, wrong artifact name → `update_run_draft`, then submit; `discard_run_draft` for a draft that should never exist. Neither consumes a reference.
- **Mistaken identity/reference after submission, before scheduling:** `withdraw_run_request` (reason-coded), then a new draft/submission. A known-wrong submitted configuration is never "pushed through" as if correct, and its original is never erased.
- **After scheduling:** no correction path in RunDesk; the request stands, the run is a distinct record, and the researcher submits a new configuration.
- **Wrong mirrored upstream fact:** re-record it with `record_dataset_revision` / `record_model_revision` (peer-owned facts are corrected upstream; RunDesk only mirrors). Existing run requests keep their submission-time snapshot untouched.

### 5.8 Temporal rules
All instants are UTC ISO 8601 (`...Z`); the lab day is America/Chicago 09:00–17:30 but RunDesk stores no local-time field. `submitted_at`, `withdrawn_at`, `observed_at` are recorded, never inferred from a peer's log. Ordering for lists: newest first by creation instant, ties broken by sequence.

## 6. Reference Data

**Queue catalogue (requestable codes; prerequisite for the draft's `requested_queue`).** The lab's two open queues are the only requestable codes; RunDesk asserts no capacity or instance shape (that is JobFloor's configured workload). Representative entries:

| code | display name | note |
|---|---|---|
| `small` | Small (single GPU) | lab small queue, open |
| `multi_gpu` | Multi-GPU | lab multi-GPU queue, open |

**Metric unit catalogue (closed; needed because MetricsDesk compares only on identical name **and** unit, and the lab requires documented units).** SageMaker's `MetricDefinitions` carry a name and a regex but **no unit**, so units are a local extension, not a vendor field.

`unitless`, `percent`, `ratio`, `seconds`, `milliseconds`, `tokens_per_second`, `usd`, `count`, `bytes`, `bytes_per_second`.

**Refusal / withdrawal reason codes (closed).**
Refusals: as listed in 5.4. Withdrawal: `wrong_citation`, `wrong_hyperparameters`, `wrong_queue`, `duplicate_submission`, `campaign_cancelled`, `superseded_configuration`.

**Prerequisite data and opening state.** RunDesk opens with **zero drafts and zero run requests** ("At the start nothing has been submitted for this comparison"), the two queue codes above, and — so that the first workflow step is reachable inside this environment alone — mirrored published facts for the campaign's dataset revision(s) and the sparse-attention model revisions to be compared. Those mirrors are **carried peer records**, not seed examples of a closed eligibility catalogue: references, snapshot dates, row counts, schema versions, checksums, tiers, architectures, parameter counts and states must be whatever DataVault/ModelShelf actually emitted, arriving either in the opening mirror or later through `record_dataset_revision` / `record_model_revision`. RunDesk must treat every peer reference as an opaque string and must not invent a DataVault or ModelShelf reference format. Plausible campaign values for Draft to choose (scenario choices, not source facts): a July-2026 web-text dataset revision with a SHA-256 checksum and `internal` tier, and two published revisions of one sparse-attention model differing in architecture variant and parameter count.

## 7. Response Examples

RunDesk has no public API specification; its own record, list, pagination and error JSON is unverified and left to Draft. The verified shapes below are the **source analogue** (Amazon SageMaker AI training-job API), given only to pin down semantics RunDesk imitates; they are not RunDesk envelopes and no RunDesk field should be invented from them.

**CreateTrainingJob — request essentials (documented):** `TrainingJobName` (required, 1–63 chars, pattern `^[a-zA-Z0-9](-*[a-zA-Z0-9]){0,62}`, unique in the account/Region), `HyperParameters` (string→string map, max 100 entries, key 1–256 chars, value 1–2500 chars), `AlgorithmSpecification.TrainingInputMode` (`Pipe`|`File`|`FastFile`), `InputDataConfig[].ChannelName` (1–64 chars, `[A-Za-z0-9._-]`), `OutputDataConfig.S3OutputPath` (required), `ResourceConfig`, `StoppingCondition`, `ExperimentConfig{ExperimentName, TrialName, TrialComponentDisplayName}`, `Tags` (max 50).

**CreateTrainingJob — response:**
```json
{ "TrainingJobArn": "arn:aws:sagemaker:us-east-2:123456789012:training-job/my-training-job" }
```

**DescribeTrainingJob — trimmed response (consequential fields only; example values illustrative):**
```json
{
  "TrainingJobName": "my-training-job",
  "TrainingJobArn": "arn:aws:sagemaker:us-east-2:123456789012:training-job/my-training-job",
  "TrainingJobStatus": "InProgress",
  "SecondaryStatus": "Training",
  "FailureReason": null,
  "HyperParameters": { "epochs": "10", "learning_rate": "0.0003" },
  "ModelArtifacts": { "S3ModelArtifacts": "s3://bucket/prefix/output/model.tar.gz" },
  "CreationTime": "2026-07-20T14:02:11Z",
  "TrainingStartTime": "2026-07-20T14:05:40Z",
  "TrainingEndTime": null,
  "LastModifiedTime": "2026-07-20T14:31:02Z",
  "SecondaryStatusTransitions": [
    { "Status": "Starting", "StartTime": "2026-07-20T14:02:11Z", "EndTime": "2026-07-20T14:05:40Z", "StatusMessage": "..." }
  ]
}
```
`TrainingJobStatus` is the closed enum `InProgress` | `Completed` | `Failed` | `Stopping` | `Stopped`; `SecondaryStatus` is a finer progress enum whose documented values include `Starting`, `LaunchingMLInstances`, `PreparingTrainingStack`, `Downloading`, `Training`, `Uploading`, `Stopping`, `Stopped`, `MaxRuntimeExceeded`, `Completed`, `Failed`, `Interrupted` (confirm the complete list and `FailureReason` wording against the current API reference — not verified here). `StopTrainingJob` returns an empty object `{}` and acts only on a job that already exists.

**ListTrainingJobs — pagination shape (documented):** `{ "TrainingJobSummaries": [ ... ], "NextToken": "..." }` with `MaxResults` (default 10, maximum 100) and filters such as `NameContains`, `StatusEquals`, `CreationTimeAfter`/`CreationTimeBefore`, `SortBy`, `SortOrder`; `NextToken` is omitted on the last page. RunDesk's own list envelopes, and its refusal/error body, are unverified local shapes for Draft to define.

**Marked uncertainties (do not treat as settled):** the complete `SecondaryStatus` enum and `FailureReason` format; `ListTrainingJobs` default/maximum `MaxResults`; the exact field set `UpdateTrainingJob` accepts; SageMaker `MetricDefinition` default regex. AWS Batch's cancellable state set (`SUBMITTED`/`PENDING`/`RUNNABLE`) is used as business evidence for the withdrawal window only and is explicitly a different product.