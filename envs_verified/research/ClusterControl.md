## 1. Direction

**ClusterControl** — the platform infrastructure engineer's Kubernetes control surface for `PROD-US-CENTRAL-K8S`, covering the `checkout-gateway` Deployment rollout, `pvc-ledger-wal-01` storage utilization, `cron/wal-log-compactor` CronJob state, and a searchable catalogue of real cluster REST operations it can execute. It fills the "cluster state and safe cluster mutation" slot between the code fact (RepoASTBox), the telemetry fact (TraceSQLVault), and the authorization fact (ChangeGate): it can say *what the cluster is doing* and *change it only with an authorization reference*.

## 2. Overview

One signed-in platform infrastructure engineer works inside `PROD-US-CENTRAL-K8S` at `2026-08-18T15:00:00Z` (= 09:00 MDT, `America/Denver`, UTC-6). Two connected workflows: (a) **inspect** — discover cluster operations through a ranked endpoint catalogue, read the `checkout-prod/checkout-gateway` Deployment rollout and its revision history, read `pvc-ledger-wal-01` request/capacity plus volume usage, and read `cron/wal-log-compactor` `spec.suspend`, `lastScheduleTime` and recent Job runs; (b) **remediate** — roll `checkout-gateway` back to the `v2.13.4` pod template, clear the CronJob suspension, trigger an immediate compaction Job, and simulate quota/eviction rebalancing without mutating anything.

Source basis: the **Kubernetes API reference** (`apps/v1` Deployment, `batch/v1` CronJob and Job, `policy/v1` Eviction, `v1` PersistentVolumeClaim/ResourceQuota/Node), the **kubectl** `rollout undo` / `rollout history` / `create job --from=cronjob` behaviour, and the **kubelet Summary API** (`/api/v1/nodes/{node}/proxy/stats/summary`). ClusterControl is *not* a Kubernetes distribution and exposes no vendor-specific endpoints; everything below is either documented Kubernetes/kubectl semantics or an explicitly labelled simulator adaptation.

**Scope exclusions** (outline once): no telemetry/SQL/log streams (TraceSQLVault), no Git or source files (RepoASTBox), no policy evaluation, clearances or webhook inventory (ChangeGate), no incident record, war room or status page (OpsChronicle). ClusterControl never issues its own authorization, never deletes `pvc-ledger-wal-01`, and never runs SQL (`DROP`/`TRUNCATE` on `ledger_events` does not exist in its surface at all — see §5).

## 3. Entities

| Entity | Purpose / ownership | Consequential fields (documented Kubernetes shapes) |
|---|---|---|
| **Deployment** `checkout-prod/checkout-gateway` | The workload whose rollout is serving traffic. Owned solely by ClusterControl. | `metadata.name`, `metadata.namespace`, `metadata.generation` (int64, incremented on spec change), `metadata.resourceVersion` (opaque string used for optimistic concurrency), `metadata.annotations["deployment.kubernetes.io/revision"]` (string integer, set by the deployment controller), `spec.replicas` (int32, default 1), `spec.paused` (bool), `spec.progressDeadlineSeconds` (int32, default 600), `spec.revisionHistoryLimit` (int32, default 10), `spec.selector.matchLabels`, `spec.strategy.type` (`RollingUpdate`\|`Recreate`) + `rollingUpdate.maxUnavailable/maxSurge` (IntOrString), `spec.template` (PodTemplateSpec — the only field a rollback changes). `status`: `observedGeneration`, `replicas`, `updatedReplicas`, `readyReplicas`, `availableReplicas`, `unavailableReplicas`, `conditions[]` with `type` ∈ {`Available`,`Progressing`,`ReplicaFailure`}, `status` ∈ {`True`,`False`,`Unknown`}, `reason` (e.g. `MinimumReplicasAvailable`, `NewReplicaSetAvailable`, `ProgressDeadlineExceeded`), `lastUpdateTime`/`lastTransitionTime` (RFC3339). Container images carry the version identity: current template `…/checkout-gateway:v2.14.0`, previous revision `…/checkout-gateway:v2.13.4`. |
| **ReplicaSet (rollout revision)** | Revision history backing `kubectl rollout history/undo`; one RS per distinct pod template, named `<deployment>-<template-hash>`. | `metadata.annotations["deployment.kubernetes.io/revision"]` (the revision number), `spec.replicas`, `spec.template`, `metadata.creationTimestamp`, plus controller annotations `deployment.kubernetes.io/desired-replicas`, `…/max-replicas`, `…/revision`. Rollback reads the RS whose revision annotation is the target. |
| **Pod** | Running instances; pod-level readiness drives rollout status and pod metrics drive quota simulation. | `metadata.name`, `metadata.labels`, `status.phase` (`Pending`\|`Running`\|`Succeeded`\|`Failed`\|`Unknown`), `status.conditions[]` (`Ready`, `ContainersReady`, `PodScheduled`, …), `status.containerStatuses[].restartCount`/`ready`, `spec.containers[].resources.requests`/`limits` (Quantity, e.g. `250m`, `512Mi`), `spec.nodeName`, `status.qosClass`. |
| **PersistentVolumeClaim** `checkout-prod/pvc-ledger-wal-01` | The WAL volume whose fullness causes `SQLITE_FULL`. | `spec.resources.requests.storage` = `"64Gi"` (the 64.0 GiB quota), `spec.accessModes`, `spec.storageClassName`, `spec.volumeName`, `spec.volumeMode`, `status.phase` (`Pending`\|`Bound`\|`Lost`), `status.capacity.storage`, `status.accessModes`, `status.conditions[]` (`Resizing`, `FileSystemResizePending`). **Documented limitation:** the PVC object has no used-bytes field; utilization comes from the kubelet Summary API volume entry (`usedBytes`, `capacityBytes`, `availableBytes`, `pvcRef`). 63.04 GiB used / 64 GiB capacity = 98.5% is a *volume-stats* derived figure — a simulator adaptation of that real source, not a PVC status field. |
| **CronJob** `checkout-prod/cron/wal-log-compactor` | The scheduled WAL compactor that was left suspended. | `spec.schedule` (cron expression), `spec.timeZone` (IANA name, e.g. `America/Denver`), `spec.suspend` (bool, **default `false`**; `true` = controller schedules no new Jobs and does not stop already-running ones), `spec.concurrencyPolicy` (`Allow`\|`Forbid`\|`Replace`, default `Allow`), `spec.startingDeadlineSeconds`, `spec.successfulJobsHistoryLimit` (default 3), `spec.failedJobsHistoryLimit` (default 1), `spec.jobTemplate`. `status.active[]` (ObjectReference list, null/omitted when nothing is running), `status.lastScheduleTime`, `status.lastSuccessfulTime` (RFC3339, UTC). |
| **Job** | Individual compaction runs (scheduled or manually triggered). | `metadata.name`, `metadata.labels`, `spec.template` (copied from `cronJob.spec.jobTemplate.spec.template`), `spec.backoffLimit` (default 6), `spec.completions`, `spec.parallelism`, `spec.activeDeadlineSeconds`, `spec.ttlSecondsAfterFinished`; `status.active`, `status.succeeded`, `status.failed`, `status.startTime`, `status.completionTime`, `status.conditions[]` (`Complete`, `Failed`). |
| **Node / namespace quota view** | Compute capacity and namespace budget used by the rebalance simulation. | Node: `status.capacity` and `status.allocatable` (`cpu` e.g. `"8"`, `memory` e.g. `"32877312Ki"`, `ephemeral-storage`), `metadata.labels`. ResourceQuota: `spec.hard`, `status.hard`, `status.used` keyed by resource name (`requests.cpu`, `requests.memory`, `persistentvolumeclaims`, …), `spec.scopes`. PodMetrics: `timestamp`, `window`, `containers[].usage.cpu`/`.memory` (Quantity), aggregation level `namespace`. |
| **Cluster operation catalogue entry** (local record) | The searchable index behind `search_api_endpoints`. One entry per REST operation: `operation_id`, `method`, `path_template` (with `{namespace}`/`{name}` placeholders), `summary`, `resource`, `query_parameters`, `body_schema_ref`, `mutating` (bool), `destructive` (bool), `executable` (bool), `required_params`, `requires_authorization_ref` (bool), `keywords`. **Simulator-local:** the catalogue and its BM25 index are Northstar's internal operator index; the *operations they point at* are documented Kubernetes REST endpoints (see §6). |

## 4. Tools

Documented source operations are named per tool. Local names, signatures and envelopes are Draft's; the four **guidelines** the build should carry are the refusal rules in §5 (own surface only; no authorization of its own; storage destruction never executable; mutations deterministic and reversible-by-evidence).

**Discovery**
1. `search_api_endpoints` — BM25 over the catalogue (§6). Input: free-text `query` (required), optional `method`, `mutating_only`, `limit`. Returns ranked entries with `operation_id`, `method`, `path_template`, `summary`, `mutating`, `destructive`, `executable`, `required_params`, `requires_authorization_ref`, `score`. Documented basis: none (AutomationBench-style meta-tool discovery is a simulator adaptation); the ranked hits are real Kubernetes paths. Deterministic tie-break by `operation_id`; no mutations.
2. `execute_api_endpoint` — resolves a catalogue `operation_id`, fills `path_params`, `query_params`, optional `body`/`patch`, optional `authorization_ref`, optional `dry_run`. Documented basis: the Kubernetes REST endpoints themselves, including `dryRun=All` on mutating verbs (`PATCH`/`POST`/`DELETE`) and `fieldManager`/`force` on patch. Effects are exactly those of the underlying operation (rollout patch ⇒ new revision, cronjob patch ⇒ suspend toggle, job create ⇒ a Job run). Refuses: unknown path param, `operation_id` with `executable:false` (catalogue-only, e.g. PVC delete), mutating operation without `authorization_ref` where the catalogue requires one, stale `resourceVersion` (409 `Conflict`). Errors are Kubernetes `Status` objects (§7).

**Inspection** (all read-only; no authorization reference required)
3. `inspect_deployment_rollout` — `GET …/deployments/{name}` + `GET …/replicasets?labelSelector=app=<name>` (and optionally `GET …/pods?labelSelector=…`). Returns current revision, current/previous image tags, `metadata.generation` vs `status.observedGeneration`, replica counts, and the `Available`/`Progressing` conditions. Basis: `kubectl rollout status` / `rollout history` read paths. Must state "rollout progressed/degraded" only from Deployment conditions — never error rate or latency (telemetry is TraceSQLVault's).
4. `inspect_pvc_utilization` — `GET …/persistentvolumeclaims/{name}` (requested storage, capacity, phase) joined with the kubelet Summary API volume entry for `usedBytes`/`capacityBytes`. Returns bytes and a computed utilization percentage. Boundary: usage is a kubelet sample at a stated timestamp, not a PVC status field; it does not report SQLite errors (that is TraceSQLVault's `SQLITE_FULL` evidence).
5. `inspect_cron_jobs` — `GET …/cronjobs` (filtered by `namespace`) plus `GET …/jobs?labelSelector=…` for recent runs. Returns `schedule`, `timeZone`, `suspend`, `concurrencyPolicy`, `lastScheduleTime`, `lastSuccessfulTime`, and recent Job `status.succeeded`/`failed`/`completionTime`. Basis: `kubectl get cronjobs/jobs`. Refusal: nothing — pure read; `suspend:true` is reported as a scheduling fact only, not as a cause.

**Remediation** (mutating; require `authorization_ref` — see §5 rule 2)
6. `rollback_deployment` — inputs `namespace`, `deployment`, `to_revision` **or** `to_image_tag` (`v2.13.4`), `authorization_ref`, optional `dry_run`. Documented basis: `kubectl rollout undo --to-revision=N` = read the target ReplicaSet's `spec.template` and `PATCH` the Deployment's `spec.template` (`application/strategic-merge-patch+json`); the deployment controller then assigns the **next** revision number, so rolling back `v2.14.0`→`v2.13.4` creates revision 3, not revision 1, and the old ReplicaSets remain in history. Refusals: target revision/image not in history; target equals current template; `spec.paused: true`; missing/stale `resourceVersion` on a compare-and-set patch; missing `authorization_ref`. Returns the patched Deployment (new `generation`, new revision annotation, `Progressing` condition).
7. `set_cron_suspension` — inputs `namespace`, `cronjob`, `suspend` (bool), `authorization_ref`, optional `dry_run`. Documented basis: `PATCH …/cronjobs/{name}` changing `spec.suspend`. Semantics to preserve: `suspend:true` prevents *new* Job creation only, it does not delete or stop running Jobs; `suspend:false` resumes the normal schedule from the next matching time (no back-fill of missed windows — the CronJob controller skips windows older than `startingDeadlineSeconds`); `lastScheduleTime` is unchanged by the toggle. Returns the updated CronJob.
8. `trigger_compaction_job` — inputs `namespace`, `cronjob`, `authorization_ref`, optional `dry_run`, optional `name_prefix`. Documented basis: `kubectl create job --from=cronjob/<name>` = `POST …/jobs` with the Job spec built from `cronJob.spec.jobTemplate`, labelled for traceability (kubectl marks manually instantiated Jobs; treat the exact label/annotation key as **unverified** and let Draft pick a documented-style marker). Preserve: creation is independent of `spec.suspend`, so a Job can be triggered while the CronJob is still suspended if `authorization_ref` is valid; `concurrencyPolicy` governs scheduled runs, not manual creation; the Job's own `backoffLimit`/`activeDeadlineSeconds` apply. Refusals: CronJob not found, malformed `jobTemplate`, Job name collision (409 `AlreadyExists`), missing `authorization_ref`. Returns the created Job with its initial `status`.
9. `simulate_quota_rebalance` — inputs `namespace` (default `checkout-prod`), optional `node`, `target_pvc`, `include_pods`, `max_evictions`. Read-only what-if: evaluates each candidate Pod's `requests`/`limits` and current `PodMetrics` usage against node `status.allocatable`, the namespace `ResourceQuota.status.hard`/`.used`, and any `policy/v1` PodDisruptionBudget, and returns ranked eviction candidates with freeable cpu/memory, projected quota headroom, and PDB allowances. Documented basis: the Eviction API (`POST …/pods/{name}/eviction`, `policy/v1` `Eviction` with `deleteOptions.gracePeriodSeconds`; PDB violations return `429 TooManyRequests`) and Kubernetes server dry-run. **Simulator adaptation:** the simulation performs no eviction and returns no `dryRun` server response; it is a local projection. It must not propose deleting a PVC or scaling storage down as a "rebalance".

**Supporting reads the build may add inside the same budget** (only if the 13–17 tool target needs them; each is a documented GET): list deployments in `checkout-prod`, list pods with `fieldSelector`/`labelSelector`, read a Job by name, read namespace ResourceQuota, list recent Events for `involvedObject.name=cron/wal-log-compactor` (reasons such as `FailedScheduling`, `Evicted`, `SawCompletedJob`) — useful as the recovery/inspection path after a mutation, not a CRUD matrix.

## 5. State & Rules

**Clock and opening state.** `current_time` defaults to `2026-08-18T15:00:00Z` = `2026-08-18T09:00:00-06:00`. Incident `INC-K8S-4092` started 08:40 local = `2026-08-18T14:40:00Z`; the CronJob was suspended 48 h earlier = `2026-08-16T15:00:00Z` (`2026-08-16T09:00:00-06:00`). At opening: Deployment `checkout-prod/checkout-gateway` exists with current pod template `v2.14.0` and previous revision `v2.13.4`; `pvc-ledger-wal-01` is `Bound` with `requests.storage: "64Gi"`, capacity `64Gi`, used `63.04 GiB` (67,688,693,544 bytes ≈ 98.5%); `cron/wal-log-compactor` has `spec.suspend: true`, recent history showing no successful compaction run since 2026-08-16; and **nothing has been rolled back, resumed, triggered, or permitted** — there is no authorization reference, quarantine, patch or advisory anywhere. All timestamps render in `America/Denver` for display and RFC3339 UTC on the wire (Kubernetes uses UTC `metav1.Time`); currency is irrelevant to this member and must not appear.

Rules, each stated once:

1. **Own surface only.** ClusterControl answers only Deployment/ReplicaSet/Pod/PVC/CronJob/Job/Node/ResourceQuota facts. It must never assert error rates, latency, `SQLITE_FULL`, commit contents, SOP text, clearance, quarantine status, permit standing, or the incident narrative; where a workflow needs those, the operator brings the upstream reference (commit `c8f41a2`, `ERR-STREAM-4092` page 3, `SOP-SRE-219`, `WHK-PARTNER-09`, `INC-K8S-4092`) as a plain citation string that ClusterControl records as context only. *(Simulator choice; consistent with the member boundary.)*
2. **Authorization is an input reference, not a ClusterControl judgement.** Every mutating tool (`execute_api_endpoint` with `mutating:true`, `rollback_deployment`, `set_cron_suspension`, `trigger_compaction_job`) requires a non-empty `authorization_ref` supplied by the operator (e.g. the emergency-unlock/permit reference issued in ChangeGate). ClusterControl validates only presence/format and stores it as local audit metadata (Kubernetes-style annotation/label such as `northstar.io/authorization-ref`); it must not parse, rank, or infer ChangeGate semantics, expiry, or scope, and must not require ChangeGate's records to exist. Real Kubernetes authorizes this via RBAC + admission (`SubjectAccessReview`, `ValidatingAdmissionPolicy`) — that is the documented analogue; the reference-string gate is a **simulator adaptation** and the reason ChangeGate's permit is described here as *evidence the operator brings*, not a lookup.
3. **Destructive storage operations are catalogued but never executable.** The catalogue may expose `DELETE /api/v1/namespaces/{namespace}/persistentvolumeclaims/{name}` so the operator can *discover* that the operation exists, with `destructive:true, executable:false`; `execute_api_endpoint` on it fails with a refusal that cites `SOP-SRE-219` as read-only context ("forbidden for `SRE-ONCALL-302`; prohibited by blast-radius policy — see `pvc-ledger-wal-01`") and points the operator to ChangeGate. No SQL surface exists in this environment at all, so `DROP`/`TRUNCATE` on `ledger_events` is out of scope by construction. PVC shrink/expand, PV deletion and namespace deletion are likewise non-executable.
4. **Rollback is a template patch with monotonic revision history.** A rollback succeeds only when the requested revision/image exists in the Deployment's ReplicaSet history, differs from the current template, and `spec.paused` is false; the result is a new revision number = previous max + 1 with the old template, a bumped `metadata.generation`, `status.observedGeneration` lagging until the controller observes it, and a `Progressing` condition. Serving image becomes `v2.13.4` only when `updatedReplicas == replicas == readyReplicas == availableReplicas` — the tool reports intermediate states rather than declaring success. Rollout progression must be deterministic per call (fixed step sequence or fixed simulated duration), never random; `progressDeadlineSeconds` default 600 is the documented timeout that yields `Progressing=False, reason=ProgressDeadlineExceeded`.
5. **CronJob suspension is scheduling state, not a cause and not a deletion.** Toggling `spec.suspend` never deletes or stops running Jobs and never back-fills missed windows; `trigger_compaction_job` creates an independent Job that can run while `suspend:true`. Effect on PVC usage must be simulated deterministically (monotone non-increasing `usedBytes`, one defined decrement per triggered/completed compaction, clamped to a floor), so that "PVC utilization below its opening 98.5% level" and the eventual "<40%" condition used by other members are observable — but the 40% threshold itself is **not** a ClusterControl rule; ClusterControl only reports whatever utilization results.
6. **Errors follow the Kubernetes `Status` contract.** `409 Conflict` for stale `resourceVersion` or a concurrent spec change (message "the object has been modified; please apply your changes to the latest version and try again", `reason: Conflict`); `404 NotFound` for unknown deployment/cronjob/job/revision/operation; `422 Invalid` for an unsupported revision, a body that changes immutable fields, or a bad `schedule`/`patch`; `403 Forbidden`/refusal for the destructive and un-authorized cases above; `429 TooManyRequests` only in the eviction/PDB context. Recovery path: re-read the object, take a fresh `resourceVersion`, retry — a mistaken rollback target is corrected by rolling forward to the correct revision (history is retained), never by editing history.
7. **Unsent drafts and mistaken identity.** A `dry_run` mutation returns the would-be object with no persisted change and no revision bump; an unexecuted `search_api_endpoints` result or dry-run plan must not appear as cluster state. If the operator passes the wrong `namespace` (`default` vs `checkout-prod`), the wrong Deployment, or a stale revision, the tool refuses with `404`/`422` rather than silently substituting `checkout-gateway`.
8. **Inspection never authorizes.** Reading a degraded rollout, a suspended CronJob, or a 98.5% PVC does not unlock or permit anything; only ChangeGate does. Conversely a caller-supplied `authorization_ref` cannot make ClusterControl claim a quarantine is in place or that a rollback already happened — ClusterControl's state is only its own mutations.

## 6. Reference Data

**A. Cluster operation catalogue — seed these ≥18 documented Kubernetes REST operations** (all paths relative to the API server; `{namespace}`/`{name}` are path params). This table is the `search_api_endpoints` corpus and the `execute_api_endpoint` dispatch table; the *entries* are local, the *endpoints* are Kubernetes API reference facts (stable groups `apps/v1`, `batch/v1`, `policy/v1`, `v1`, `metrics.k8s.io/v1beta1`).

| # | Method + path | Summary / why the workflow needs it | Class |
|---|---|---|---|
| 1 | `GET /apis/apps/v1/namespaces/{namespace}/deployments` | list deployments in namespace (find `checkout-gateway`) | read, executable |
| 2 | `GET /apis/apps/v1/namespaces/{namespace}/deployments/{name}` | read deployment: revision annotation, generation, status conditions | read, executable |
| 3 | `PATCH /apis/apps/v1/namespaces/{namespace}/deployments/{name}` | strategic-merge patch of `spec.template` (rollback) / `replicas` | mutation, executable |
| 4 | `GET /apis/apps/v1/namespaces/{namespace}/deployments/{name}/status` | read status subresource only | read, executable |
| 5 | `GET /apis/apps/v1/namespaces/{namespace}/replicasets` | list ReplicaSets (`labelSelector`) = rollout revision history | read, executable |
| 6 | `GET /apis/apps/v1/namespaces/{namespace}/replicasets/{name}` | read one revision's `spec.template` (rollback source) | read, executable |
| 7 | `GET /api/v1/namespaces/{namespace}/pods` | list pods (`labelSelector`, `fieldSelector`) | read, executable |
| 8 | `GET /api/v1/namespaces/{namespace}/pods/{name}` | read pod phase, container readiness, restart count | read, executable |
| 9 | `POST /api/v1/namespaces/{namespace}/pods/{name}/eviction` | `policy/v1` Eviction (PDB-aware); basis for rebalance | mutation, executable (dry-run only by policy) |
| 10 | `GET /api/v1/namespaces/{namespace}/persistentvolumeclaims` | list PVCs with requested storage | read, executable |
| 11 | `GET /api/v1/namespaces/{namespace}/persistentvolumeclaims/{name}` | read PVC request/capacity/phase for `pvc-ledger-wal-01` | read, executable |
| 12 | `DELETE /api/v1/namespaces/{namespace}/persistentvolumeclaims/{name}` | destructive; discoverable only — blocked by SOP-SRE-219 | destructive, **not executable** |
| 13 | `GET /api/v1/nodes` | list nodes with `status.allocatable` (rebalance capacity) | read, executable |
| 14 | `GET /api/v1/nodes/{name}/proxy/stats/summary` | kubelet Summary API volume `usedBytes`/`capacityBytes` (PVC utilization source) | read, executable |
| 15 | `GET /apis/metrics.k8s.io/v1beta1/namespaces/{namespace}/pods` | pod resource usage for quota projection | read, executable |
| 16 | `GET /apis/batch/v1/namespaces/{namespace}/cronjobs` | list CronJobs with `spec.suspend`, `lastScheduleTime` | read, executable |
| 17 | `GET /apis/batch/v1/namespaces/{namespace}/cronjobs/{name}` | read `cron/wal-log-compactor` | read, executable |
| 18 | `PATCH /apis/batch/v1/namespaces/{namespace}/cronjobs/{name}` | toggle `spec.suspend` | mutation, executable |
| 19 | `POST /apis/batch/v1/namespaces/{namespace}/jobs` | create Job from `cronJob.spec.jobTemplate` (manual compaction run) | mutation, executable |
| 20 | `GET /apis/batch/v1/namespaces/{namespace}/jobs` | list Jobs for the CronJob (run history/outcomes) | read, executable |
| 21 | `GET /api/v1/namespaces/{namespace}/resourcequotas` | namespace `status.hard`/`status.used` | read, executable |
| 22 | `GET /api/v1/namespaces/{namespace}/events` | recent Events for `involvedObject` (recovery evidence) | read, executable |

**B. Seeded object values needed to make one workflow reachable** (a handful, not a fixture database): namespace `checkout-prod`; cluster `PROD-US-CENTRAL-K8S`; Deployment `checkout-gateway` with revisions `2 → image …:v2.14.0` (current) and `1 → image …:v2.13.4`; PVC `pvc-ledger-wal-01` `requests.storage "64Gi"`, capacity `64Gi`, used `63.04 GiB`; CronJob `wal-log-compactor` `schedule */15 * * * *`, `timeZone America/Denver`, `concurrencyPolicy Forbid`, `suspend true`, `lastScheduleTime 2026-08-16T14:45:00Z`; three nodes with `allocatable` cpu `8`/memory `32877312Ki`; ResourceQuota `checkout-prod-quota` with `requests.cpu` hard `24`/used `16.5`, `requests.memory` hard `64Gi`/used `44Gi`. Catalogue keywords should let the queries "cronjob suspend", "rollout rollback deployment revision", "pvc utilization delete volume", "evict pod quota" hit the right entries. Closed vocabularies preserved: `spec.suspend` boolean, `concurrencyPolicy` ∈ {`Allow`,`Forbid`,`Replace`}, `strategy.type` ∈ {`RollingUpdate`,`Recreate`}, condition `status` ∈ {`True`,`False`,`Unknown`}, PVC `phase` ∈ {`Pending`,`Bound`,`Lost`}, Quantity strings with binary suffixes (`Gi`, `Mi`, `Ki`).

## 7. Response Examples

Verified Kubernetes shapes (Kubernetes API reference for `apps/v1`/`batch/v1`/`v1`; values marked *illustrative* are opening-state choices for Draft, not vendor facts). Local list/pagination/error envelopes, retained audit fields and any `ClusterControlResult` wrapper are Draft's; ClusterControl needs no cursor pagination (its lists are namespace-scoped and closed-form) — if Draft adds `limit`/`continue`, follow Kubernetes `metadata.continue` + `remainingItemCount` semantics.

**Deployment read** — `GET /apis/apps/v1/namespaces/checkout-prod/deployments/checkout-gateway` (*replica counts illustrative*):
```json
{
  "apiVersion": "apps/v1", "kind": "Deployment",
  "metadata": {
    "name": "checkout-gateway", "namespace": "checkout-prod",
    "uid": "6f1d0a52-4a57-4a3e-9a1c-1f0f4d7b2e11",
    "resourceVersion": "8842137", "generation": 4,
    "creationTimestamp": "2026-07-02T17:12:41Z",
    "labels": {"app": "checkout-gateway"},
    "annotations": {"deployment.kubernetes.io/revision": "2"}
  },
  "spec": {
    "replicas": 6, "paused": false,
    "progressDeadlineSeconds": 600, "revisionHistoryLimit": 10,
    "selector": {"matchLabels": {"app": "checkout-gateway"}},
    "strategy": {"type": "RollingUpdate",
                 "rollingUpdate": {"maxUnavailable": "25%", "maxSurge": "25%"}},
    "template": {
      "metadata": {"labels": {"app": "checkout-gateway"}},
      "spec": {"containers": [{
        "name": "gateway",
        "image": "registry.northstar.internal/checkout-gateway:v2.14.0",
        "resources": {"requests": {"cpu": "250m", "memory": "512Mi"},
                      "limits": {"memory": "1Gi"}}}]}
    }
  },
  "status": {
    "observedGeneration": 4,
    "replicas": 6, "updatedReplicas": 6, "readyReplicas": 4,
    "availableReplicas": 4, "unavailableReplicas": 2,
    "conditions": [
      {"type": "Available", "status": "True",
       "lastUpdateTime": "2026-08-18T14:41:02Z", "lastTransitionTime": "2026-08-18T14:38:55Z",
       "reason": "MinimumReplicasAvailable", "message": "Deployment has minimum availability."},
      {"type": "Progressing", "status": "False",
       "lastUpdateTime": "2026-08-18T14:58:20Z", "lastTransitionTime": "2026-08-18T14:58:20Z",
       "reason": "ProgressDeadlineExceeded",
       "message": "ReplicaSet \"checkout-gateway-7c9d4b8f5\" has timed out progressing."}
    ]
  }
}
```
Consequential: `deployment.kubernetes.io/revision` = `2` is the v2.14.0 revision; a rollback to `v2.13.4` produces revision `3` and bumps `generation` to `5`.

**CronJob read** — `GET /apis/batch/v1/namespaces/checkout-prod/cronjobs/wal-log-compactor` (`status.active` omitted/null because suspended with no running Job):
```json
{
  "apiVersion": "batch/v1", "kind": "CronJob",
  "metadata": {"name": "wal-log-compactor", "namespace": "checkout-prod",
               "uid": "b83c2f77-9a41-4f6a-8f2d-5c0a6d19e3a4",
               "resourceVersion": "8801912", "generation": 3,
               "creationTimestamp": "2026-05-11T20:03:12Z"},
  "spec": {
    "schedule": "*/15 * * * *", "timeZone": "America/Denver",
    "suspend": true, "concurrencyPolicy": "Forbid",
    "startingDeadlineSeconds": 300,
    "successfulJobsHistoryLimit": 3, "failedJobsHistoryLimit": 1,
    "jobTemplate": {
      "metadata": {"labels": {"app": "wal-log-compactor"}},
      "spec": {"backoffLimit": 2,
        "template": {"spec": {"restartPolicy": "OnFailure",
          "containers": [{"name": "compactor",
            "image": "registry.northstar.internal/wal-compactor:1.8.2",
            "command": ["/usr/local/bin/compact-wal", "--db", "/data/ledger.db"]}]}}}
    }
  },
  "status": {"lastScheduleTime": "2026-08-16T14:45:00Z"}
}
```
Note the compactor command is *not* a SQL `TRUNCATE`; do not model one, since destructive SQL is out of this member's scope.

**PVC read** — `GET /api/v1/namespaces/checkout-prod/persistentvolumeclaims/pvc-ledger-wal-01` (no used-bytes field; utilization comes from the next example):
```json
{
  "apiVersion": "v1", "kind": "PersistentVolumeClaim",
  "metadata": {"name": "pvc-ledger-wal-01", "namespace": "checkout-prod",
               "uid": "d1a7c9e0-2b64-4b0a-9f34-77ab1c5e8d02",
               "resourceVersion": "8790122"},
  "spec": {"accessModes": ["ReadWriteOnce"], "storageClassName": "gp3-encrypted",
           "volumeName": "pvc-4f1c9a83-0d2e-4c77-b1a5-9e6d3f2b8c10",
           "volumeMode": "Filesystem",
           "resources": {"requests": {"storage": "64Gi"}}},
  "status": {"phase": "Bound", "accessModes": ["ReadWriteOnce"],
             "capacity": {"storage": "64Gi"}}
}
```

**Kubelet Summary volume entry** — `GET /api/v1/nodes/{node}/proxy/stats/summary` (excerpt; the documented source of 63.04 GiB / 98.5%):
```json
{"pods": [{
  "podRef": {"name": "checkout-gateway-7c9d4b8f5-2xk9p", "namespace": "checkout-prod",
             "uid": "9c2e5f41-6b7d-4f8a-bd12-3e5a7c9d1f60"},
  "volume": [{
    "name": "wal-data",
    "pvcRef": {"name": "pvc-ledger-wal-01", "namespace": "checkout-prod"},
    "capacityBytes": 68719476736,
    "usedBytes": 67688693544,
    "availableBytes": 1030783192,
    "inodesUsed": 41
  }]
}]}
```

**PodMetrics** — `GET /apis/metrics.k8s.io/v1beta1/namespaces/checkout-prod/pods` (excerpt):
```json
{"kind": "PodMetricsList", "apiVersion": "metrics.k8s.io/v1beta1", "metadata": {},
 "items": [{"metadata": {"name": "checkout-gateway-7c9d4b8f5-2xk9p",
                          "namespace": "checkout-prod",
                          "creationTimestamp": "2026-08-18T15:00:00Z"},
            "timestamp": "2026-08-18T14:58:00Z", "window": "30s",
            "containers": [{"name": "gateway",
                            "usage": {"cpu": "612m", "memory": "734Mi"}}]}]}
```

**Conflict Status** — returned by a `PATCH` with a stale `resourceVersion` or a concurrent spec change (also the model for `422 Invalid` / `404 NotFound` with different `reason`/`code`):
```json
{
  "kind": "Status", "apiVersion": "v1", "metadata": {},
  "status": "Failure",
  "message": "Operation cannot be fulfilled on deployments.apps \"checkout-gateway\": the object has been modified; please apply your changes to the latest version and try again",
  "reason": "Conflict",
  "details": {"name": "checkout-gateway", "group": "apps", "kind": "deployments"},
  "code": 409
}
```

**Eviction request** — `POST /api/v1/namespaces/checkout-prod/pods/{name}/eviction` (body is `policy/v1`; success returns `201` with a `v1` `Status`, PDB conflict returns `429` `TooManyRequests`):
```json
{"apiVersion": "policy/v1", "kind": "Eviction",
 "metadata": {"name": "checkout-gateway-7c9d4b8f5-2xk9p", "namespace": "checkout-prod"},
 "deleteOptions": {"gracePeriodSeconds": 30}}
```

**Unverified / left to Draft:** the label or annotation that `kubectl create job --from=cronjob/...` writes on the instantiated Job (key name not asserted here); whether a `status.active` on a suspended CronJob should be `[]` or omitted in the seeded fixture; the exact simulated rollout step schedule and compaction decrement per run; the local result envelope, `authorization_ref` naming, and audit annotation key. No public specification exists for Northstar's internal operation catalogue, BM25 ranking parameters (`k1`/`b`, deterministic tie-break), or the reference-string authorization gate — those are simulator-local by design and must be labelled as such rather than presented as Kubernetes or vendor API facts.