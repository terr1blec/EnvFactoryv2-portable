## 1. Direction

**JobFloor** — Ridgeway Model Lab's platform-engineer job-scheduling and serving-deployment console. It fills the scheduling/execution gap in the ModelLab ecosystem: the only member that owns *configured queue workloads*, *job lifecycle records* (queued → running → succeeded/failed, with exit code, compute hours in USD and a log reference) and *serving deployment status*, keyed by the researcher-owned run request reference.

## 2. Overview

The signed-in operator is a **platform engineer** at Ridgeway Model Lab, Northfield, Minnesota (America/Chicago, opening instant `2026-07-20T14:00:00+00:00`, lab workday 09:00–17:30 local). The operator mirrors a submitted run request handed over from RunDesk (reference + configuration hash + cited dataset revision/checksum + cited model revision + requested queue + expected artifacts), admits it against a configured queue, schedules it, and records the status transitions through to a terminal `succeeded` or `failed` with UTC start/end instants, exit code, elapsed compute hours priced in USD and a log reference. In parallel the operator maintains serving deployments (model revision, desired/ready replicas, endpoint, conditions) as ordinary configured-workload state, not as job state.

Scope is deliberately narrow: **one job per run request reference**, one queue per configuration, one terminal status per job, plus a correction path and a pre-start cancellation path. Excluded (owned by peers): composing or editing the configuration (RunDesk), metric series and comparability judgement (MetricsDesk), artifact registration and file serving (ArtifactStore), SQL result sets (TableGate), dataset/model revision state (DataVault/ModelShelf). JobFloor never recomputes a configuration hash and never re-derives a cited checksum.

Source basis and limitation: there is no single public "model-lab job floor" API. Field naming and state semantics below are grounded in two documented batch-execution APIs — the **Kubernetes `batch/v1` Job and `apps/v1` Deployment status objects** (Kubernetes API reference) and **Slurm's job-state/accounting model (`sbatch`/`squeue`/`sacct`, `ExitCode`, `Elapsed`, `Reason`, `TRES`/`gres/gpu`, `Partition`)** — and in the Kubernetes **Kueue** queue API (`ClusterQueue`/`LocalQueue`, `spec.resourceGroups[].coveredResources`, `nominalQuota`) for "configured queue workloads". No vendor endpoint is claimed for JobFloor; every tool surface below is a **simulator-local adaptation** unless a fact is explicitly attributed to those specifications.

## 3. Entities

**ConfiguredQueue** — the queue/partition catalogue the operator maintains (source analogue: Slurm partition configuration and Kueue `ClusterQueue` quota). Fields: `queue_code` (closed code, e.g. `gpu-4xa100`), `display_name`, `accelerator_type` (e.g. `a100-80gb`, `none`), `max_gpus_per_job` (integer, 0 for CPU-only), `max_workers_per_job` (integer), `max_wallclock_minutes` (integer), `priority` (integer, lower = higher priority, as in Slurm), `compute_rate_usd_per_hour` (decimal USD, 2 dp), `state` (`open` | `closed`), `schedulable_job_count`/`running_job_count` (derived counts, read-only), `updated_at`. Queues are configuration, not per-job facts: changing a rate or closing a queue affects only jobs scheduled afterwards; already-computed `compute_cost_usd` on a terminal job never changes.

**RunRequestHandoff** — JobFloor's read-only mirror of the submitted run request (peer-owned by RunDesk). Purpose: the operator identifies the same case downstream by `run_request_reference` and sees the frozen configuration without being able to edit it. Fields: `run_request_reference` (opaque stable key), `configuration_hash`, `config_hash_algorithm` (e.g. `sha256`), `dataset_revision_reference`, `dataset_checksum` (SHA-256, preserved verbatim), `model_revision_reference`, `requested_queue` (code as submitted), `campaign`, `expected_artifacts` (list of names), `metrics` (name/unit pairs, display only), `submitted_at` (UTC instant), `run_request_state` (`submitted` | `withdrawn`), `withdrawn_at`, `withdrawal_reason_code`, `observed_at` (when JobFloor last re-recorded the fact). Re-recording the same reference is the legitimate arrival path for a **withdrawal**; nothing else about a submitted request may be altered here, and JobFloor has no tool that changes `requested_queue`, hash or citations.

**ScheduledJob** — one execution record per run request reference. Fields: `job_reference` (local, e.g. `JOB-…`), `run_request_reference` (1:1), `configuration_hash` (copied verbatim at scheduling), `queue_code` (taken from the handoff, never operator-chosen), `priority` (snapshot of queue priority at scheduling), `status` (`queued` | `running` | `succeeded` | `failed`), `scheduled_at` (UTC), `started_at` (UTC, nullable until running), `ended_at` (UTC, nullable until terminal), `elapsed_seconds` (integer, nullable), `compute_hours` (decimal hours, 4 dp), `compute_rate_usd_per_hour` (snapshot of the queue rate at scheduling), `compute_cost_usd` (decimal USD, 2 dp), `exit_code` (integer, nullable; absent for admission refusals and pre-start cancellations), `exit_signal` (string, nullable, e.g. `SIGKILL`), `failure_reason_code` (nullable, closed catalogue), `log_reference` (opaque string), `status_correction_count`, `created_at`, `updated_at`. Relationship: many jobs may exist in a queue; at most one job per run request reference, and a retry after failure is a **new run request reference** and therefore a distinct job.

**JobEvent** — append-only audit trail: `event_id`, `event_type` (`handoff_recorded`, `handoff_withdrawn`, `scheduled`, `admission_refused`, `started`, `succeeded`, `failed`, `cancelled_before_start`, `corrected`, `serving_status_recorded`, …), `run_request_reference`/`job_reference`, `at` (UTC), `reason_code`, `note`, `changed_fields` with previous values. Corrections never delete prior values; they add an event carrying both old and new.

**JobLogObject** — the log artifact a job's `log_reference` resolves to (local adaptation of Slurm `StdOut`/`WorkDir` and Kubernetes pod logs): `log_reference`, `size_bytes`, `line_count`, `captured_at`, `retention_state` (`available` | `purged`). No tool edits a log; a wrong log reference is corrected on the job.

**ServingDeployment** — the second kind of configured workload: `deployment_code`, `name`, `model_revision_reference` (cited for traceability only), `image_reference`, `desired_replicas` (integer ≥ 0), `ready_replicas` (integer), `available_replicas` (integer), `endpoint_url`, `observed_generation` (integer), `conditions` (list of `{type, status, reason, message, last_transition_at}` with `type` in `Available` | `Progressing`, as in the Kubernetes Deployment condition model), `derived_status` (`NotReady` | `Progressing` | `Available`), `created_at`, `updated_at`. Deployments are independent of jobs: a deployment is never created or changed by a job transition.

## 4. Tools

Capability descriptions only; local names, argument spelling, envelopes and paging belong to Draft. Every tool is simulator-local; source analogues are named where they inform a field or a refusal.

**Discovery / configuration**

- **Read reference data** (no inputs): returns the closed queue catalogue, the status vocabulary with which statuses are terminal, the failure-reason catalogue, compute-unit and rounding policy, the log-reference format, and paging limits. Needed before scheduling or recording an outcome so no operator guesses a code.
- **List configured queues** (filters: state; paging): each queue with accelerator, `max_gpus_per_job`, `max_workers_per_job`, `max_wallclock_minutes`, priority, USD rate per compute hour, state and current scheduled/running counts. This is the "configured workload" read the operator compares the requested queue against. Precondition: none. Effect: read only.

**Handoff intake and work queue**

- **Record run request handoff** (run request reference, configuration hash, hash algorithm, dataset revision reference and checksum, model revision reference, requested queue, campaign, expected artifacts, metrics, submitted instant, run request state, withdrawal code/instant, note): upserts the mirror. Refusals: blank reference; missing configuration hash; a `withdrawn` state without a withdrawal instant; a `submitted` re-record that would contradict an existing withdrawal (a withdrawn request cannot be un-withdrawn — the researcher must submit a new one). Records an `handoff_recorded`/`handoff_withdrawn` event. An unrecognised `requested_queue` code is **accepted and preserved** (it is a peer fact) but makes the request unschedulable until the queue exists or the researcher submits a corrected configuration — JobFloor does not silently retarget it.
- **List run request handoffs** (filters: run request state, whether a job exists, requested queue, campaign, submitted-from/to; paging): the operator's work queue for "what is submitted and not yet scheduled", showing the reference, hash, requested queue and cited dataset checksum.

**Scheduling and execution**

- **Schedule job** (run request reference, optional operator note): the single scheduling action. Admission checks, in order: reference exists; no job yet for that reference; handoff state is `submitted`; `requested_queue` is a configured queue in state `open`; requested accelerator shape within `max_gpus_per_job`/`max_workers_per_job`/`max_wallclock_minutes`. On success creates the job with status `queued`, `scheduled_at` = now, the queue-derived priority and rate snapshot, and an event `scheduled`. On a **queue-shape, capacity or closed-queue refusal** it creates the job directly in terminal `failed` with a `failure_reason_code` from the closed catalogue (`QUEUE_SHAPE_UNSUPPORTED`, `QUEUE_AT_CAPACITY`, `QUEUE_CLOSED`), `compute_hours = 0`, `compute_cost_usd = 0.00`, no exit code and a scheduler-log `log_reference`, plus an `admission_refused` event — so the run reference stays resolvable downstream and the researcher must submit a new configuration (grounded in the ecosystem's "multi-GPU queue refuses the requested shape" path; the failed-job-with-reason shape follows Kubernetes `status.conditions[type=Failed].reason` and Slurm's `Reason` field). Hard refusals (no job created, nothing recorded): unknown reference, job already exists for that reference (duplicate scheduling), withdrawn handoff, queue code not configured.
- **Start job** (run request reference, optional actual start instant, note): `queued` → `running`, sets `started_at` (defaults to now; a supplied instant must be ≥ `scheduled_at` and not later than now — no future-event tolerance). Refuses for any non-`queued` job.
- **Record job outcome** (run request reference, terminal status `succeeded` | `failed`, end instant, exit code, optional exit signal, failure reason code — required for `failed`, log reference, note): `running` → terminal. Derives `elapsed_seconds` from the recorded instants, `compute_hours`, and `compute_cost_usd` at the job's rate snapshot. Refuses: job not `running`; `ended_at` earlier than `started_at`; missing/unknown failure reason code; unknown status. Follows the batch-accounting convention that a failed job still accrues elapsed compute (Slurm `sacct` reports `Elapsed` and `ExitCode` for failed jobs; Kubernetes sets `status.completionTime` on both `Complete` and `Failed` conditions).
- **Cancel scheduled job** (run request reference, reason code, note): `queued` → terminal `failed` with `failure_reason_code = CANCELLED_BEFORE_START`, zero compute, scheduler-log reference, `cancelled_before_start` event. Refuses for `running` or already-terminal jobs (a running job ends by recording an outcome). This exists because a queued job can become unwanted (queue taken down, duplicate submission found) while the researcher's own withdrawal window has already closed.
- **Correct job record** (run request reference, fields to correct — exit code, exit signal, log reference, start instant, end instant, failure reason code, note — plus a correction reason and note): appends a `corrected` event carrying previous and new values, recomputes `elapsed_seconds`/`compute_hours`/`compute_cost_usd` from the corrected instants and the unchanged rate snapshot, and increments `status_correction_count`. A wrongly recorded **terminal status** is corrected only through the same tool with an explicit correction reason; the previous status and its event remain readable, and the run's downstream readers must re-read status by the same reference. Refuses corrections that would leave a failed job without a failure reason or an end instant before the start instant. No tool can edit the configuration hash, citations, `requested_queue`, `scheduled_at`, or delete an event.
- **Read job** (run request reference): full readback — status, all instants, exit code/signal, failure reason, log reference, compute hours/rate/cost, queue, plus the handoff summary (hash, dataset reference and checksum, model reference, requested queue, expected artifacts) and correction count.
- **List jobs** (filters: status, queue code, campaign, scheduled/ended instant range; paging): the operator's floor view, newest first.
- **List job events** (run request reference or job reference, event type, instant range; paging): the append-only trail proving scheduling, refusal, transitions, cancellation and corrections.
- **Read job log** (run request reference, optional max lines): returns the log reference, `size_bytes`, `line_count`, `retention_state`, and the trailing lines when the object is under a size cap, otherwise a "too large to serve inline" result with the reference only. Local adaptation of inspecting a job's captured output (Slurm `StdOut` path; Kubernetes pod log subresource); the operator cannot modify or void a log.

**Serving deployments**

- **Register serving deployment** (deployment code, name, model revision reference, image reference, desired replicas, optional endpoint URL): creates the deployment in `NotReady` with `observed_generation = 1`. Refuses duplicate deployment codes.
- **Record serving deployment status** (deployment code, optional desired replicas, ready replicas, available replicas, observed generation, conditions, endpoint URL, note): appends a status event, derives `Progressing`/`Available`/`NotReady` from replicas and conditions, and updates `updated_at`. Refuses `ready_replicas > desired_replicas`, `available_replicas > ready_replicas`, or an `observed_generation` lower than the stored one (stale observation). The Kubernetes Deployment status contract supplies the field set and the `Available`/`Progressing` condition model; no rule is imposed on the cited model revision's publication state, which JobFloor does not know.
- **List serving deployments** (filters: derived status, model revision reference; paging) and **Read serving deployment** (deployment code, including condition history).

## 5. State & Rules

**Lifecycle.** `handoff recorded (submitted)` → `scheduled` (`queued`) → `started` (`running`) → `succeeded` | `failed`. Alternate terminal entries: `admission_refused` (created straight to `failed` at scheduling) and `cancelled_before_start` (from `queued`). `succeeded` and `failed` are terminal; there is no reopen, no re-run in place, and no second job for a reference. A retry is a **new run request reference** from RunDesk and therefore a new, independently visible job record — JobFloor holds no "retry of" mutation.

**Admission rules** (all sourced from the frozen configuration plus the queue catalogue): the queue is the one in the handoff; the operator cannot substitute a queue, resize a job, or change the hash — those are configuration edits the researcher must make by submitting a new request. A request whose `requested_queue` is not configured, or whose shape exceeds the queue's GPU/worker/wall-clock limits, or whose queue is `closed`, is scheduled to a terminal `failed` with the matching reason code and zero compute, so MetricsDesk's "failed run shows terminal status and log reference but no metrics" holds without a dangling reference. A `withdrawn` handoff is a hard scheduling refusal (no job, nothing downstream); a handoff withdrawal arriving after a job exists is recorded on the mirror but changes nothing about the job (the peer's withdrawal window is its own rule).

**Time rules.** All instants are UTC and stored as instants; the operator's working day is 09:00–17:30 America/Chicago (opening instant 2026-07-20T14:00:00Z = 09:00 CDT), but job run instants are not confined to it — a job may start or finish outside working hours and may span midnight. Ordering constraints: `submitted_at ≤ scheduled_at ≤ started_at ≤ ended_at`, and no recorded instant may be later than the current instant. No clock skew or future tolerance is introduced.

**Compute and charge policy (simulator choice, labelled).** `elapsed_seconds = ended_at − started_at`; `compute_hours = elapsed_seconds / 3600` rounded to 4 decimals; `compute_cost_usd = round(compute_hours × compute_rate_usd_per_hour, 2)` using the rate snapshotted when the job was scheduled. Real batch accounting charges elapsed wall time regardless of exit status (Slurm `sacct` `Elapsed` is populated for failed/cancelled jobs), so failed jobs carry a cost; admission refusals and pre-start cancellations carry 0 hours and 0.00 USD. JobFloor does not track a campaign budget balance — only per-job USD charges.

**Correction coverage.** Mistaken inputs are covered for: a mis-keyed exit code or signal, a wrong log reference, wrong start/end instants (hence wrong hours and USD), a wrong failure reason code, and a wrong terminal status. Each correction is append-only with previous values retained, and a corrected terminal status does not silently rewrite history. Out of scope and explicitly not corrected here: the cited dataset reference/checksum, model reference, seed, queue or metric list (peer-owned configuration — the researcher must withdraw or submit anew), and the artifact set (ArtifactStore).

**Supersession and comparability are not JobFloor's judgement.** If DataVault supersedes a revision, the job's `configuration_hash`, cited checksum and terminal status stay exactly as recorded; JobFloor does not flag the job and does not expose a "comparable" verdict — that is MetricsDesk's rule. Likewise a retired model revision is invisible to JobFloor (it holds only the reference string).

**Serving deployment rules.** `ready_replicas ≤ desired_replicas`, `available_replicas ≤ ready_replicas`, `observed_generation` monotonic. Derived status: `Available` when `ready_replicas == desired_replicas` and a current `Available` condition holds; `Progressing` when a current `Progressing` condition holds; otherwise `NotReady`. A deployment with `desired_replicas = 0` is `NotReady` and not an error. Deployment status changes are recorded as their own events and never alter job records.

**Unknowns left to Draft.** (a) The exact closed set of queue codes and the metric-name/unit vocabulary are RunDesk's; JobFloor's queue catalogue must accept the same codes RunDesk offers in `requested_queue` and both sides must implement the same closed set — this is an alignment item, not a conflict. (b) RunDesk's `record_job_status` wire accepts `status`, `log_reference`, `exit_code`, `failure_reason` only, so JobFloor's public status values should stay within `queued | running | succeeded | failed` and the operator maps the four fields; compute hours/USD stay in JobFloor and are not pushed onto that wire. (c) Whether the opening fixture includes one pre-existing serving deployment is a local choice; if seeded it must cite a model revision that ModelShelf had already published at the opening instant, and no job or handoff may be seeded (nothing has been submitted for this comparison).

## 6. Reference Data

**Configured queues** (simulator-local values, at most 10; all `open` at opening, rates in USD per compute hour):

| queue_code | accelerator_type | max_gpus_per_job | max_workers_per_job | max_wallclock_minutes | priority | rate |
|---|---|---|---|---|---|---|
| `cpu-standard` | none | 0 | 8 | 720 | 50 | 0.36 |
| `gpu-1xa100` | a100-80gb | 1 | 4 | 720 | 40 | 2.10 |
| `gpu-4xa100` | a100-80gb | 4 | 4 | 1440 | 30 | 8.40 |
| `gpu-8xh100` | h100-80gb | 8 | 8 | 1440 | 20 | 24.00 |

Needed by: scheduling admission (shape, capacity, closed-queue checks) and the rate snapshot that fixes a job's USD charge.

**Job status vocabulary** (closed): `queued`, `running`, `succeeded` (terminal), `failed` (terminal). Source analogue: Slurm states `PENDING`/`RUNNING`/`COMPLETED`/`FAILED` collapsed to the four shared statuses, matching what RunDesk mirrors.

**Failure reason codes** (closed, at most 10): `QUEUE_SHAPE_UNSUPPORTED`, `QUEUE_AT_CAPACITY`, `QUEUE_CLOSED`, `BACKOFF_LIMIT_EXCEEDED`, `DEADLINE_EXCEEDED`, `OOM_KILLED`, `NODE_FAILURE`, `TRAINING_GUARD_ABORT`, `IMAGE_PULL_FAILED`, `CANCELLED_BEFORE_START`. Grounded in Kubernetes Job failure reasons (`BackoffLimitExceeded`, `DeadlineExceeded`), pod termination reasons (`OOMKilled`, `Error`), node events (`NodeFailed`) and Slurm pending/terminal reasons (`Resources`, `QOSMaxGRESPerUser`, `PartitionNodeLimit`, `NodeFail`), renamed to the lab's local codes.

**Compute units**: `compute_hours` in decimal hours (4 dp), `compute_rate_usd_per_hour` (2 dp), `compute_cost_usd` (2 dp); `elapsed_seconds` integer. Slurm's `Elapsed` is the elapsed-time analogue (whole seconds, rendered `[DD-]HH:MM:SS`); the USD conversion is lab policy, not a Slurm or Kubernetes fact.

**Log reference format** (simulator-local): `joblog://ridgeway/jobs/<run_request_reference>/attempt-1.log`; admission refusals use `joblog://ridgeway/scheduler/<run_request_reference>.log`.

**Prerequisite / opening data**: four open queues and zero handoffs/jobs (nothing submitted for the July 2026 sparse-attention comparison); optionally one serving deployment citing an already-published model revision. No metric catalogue, dataset revision table or artifact list is duplicated here — those are peer-owned and arrive only as the frozen references inside a handoff.

## 7. Response Examples

Source shapes below are **documented source behaviour** from the Kubernetes API reference and Slurm accounting documentation, reproduced minimally to fix field names, nullability and vocabulary. They are *not* JobFloor's wire format; Draft designs JobFloor's own record/list/error JSON.

Kubernetes `batch/v1` Job status (abridged) — note `startTime`/`completionTime` are optional and both are set on failure; `conditions[].reason` carries the closed failure vocabulary:

```json
{
  "status": {
    "startTime": "2026-07-20T15:04:11Z",
    "completionTime": "2026-07-20T17:42:03Z",
    "succeeded": 0,
    "failed": 3,
    "conditions": [
      {"type": "Failed", "status": "True", "reason": "BackoffLimitExceeded",
       "message": "Job has reached the specified backoff limit", "lastTransitionTime": "2026-07-20T17:42:03Z"}
    ]
  }
}
```

Kubernetes `apps/v1` Deployment status (abridged) — the source of the replica and condition model used for serving deployments; `observedGeneration` is what makes a stale observation detectable:

```json
{
  "status": {
    "observedGeneration": 4,
    "replicas": 2, "updatedReplicas": 2, "readyReplicas": 1, "availableReplicas": 1,
    "conditions": [
      {"type": "Available", "status": "False", "reason": "MinimumReplicasUnavailable", "lastTransitionTime": "2026-07-20T14:31:00Z"},
      {"type": "Progressing", "status": "True", "reason": "ReplicaSetUpdated", "lastTransitionTime": "2026-07-20T14:12:00Z"}
    ]
  }
}
```

Slurm `sacct` accounting fields (one row, tab-separated), the source analogue for exit code, elapsed time and pending/terminal reasons — `ExitCode` is `exit:signal`, `Elapsed` is `[DD-]HH:MM:SS`:

```
JobID|State|ExitCode|Elapsed|Start|End|Partition|ReqTRES|Reason
4182|FAILED|1:0|02:37:52|2026-07-20T15:04:11|2026-07-20T17:42:03|gpu-4xa100|gres/gpu=4|NodeFail
```

Unverified / not claimed: no public specification defines JobFloor's own request or response envelopes, its compute-hour-to-USD rounding, its queue catalogue values or its log-reference scheme. Those remain simulator-local, and the derived fields (`elapsed_seconds`, `compute_hours`, `compute_cost_usd`) and every list/pagination/error shape are left to Draft, with the business fields and consequences fixed in Entities and State & Rules above.