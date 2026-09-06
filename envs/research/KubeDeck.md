# KubeDeck — Kubernetes Cluster Operations Environment

## 1. Direction
KubeDeck fills the **container-orchestration gap** in the `resource` domain: the catalogue has IaaS (CloudInfrastructure), IAM (IAManager), S3 (BucketManager), DNS (DnsManager), CDN (CloudFrontCDN) — but no workload platform. Kubernetes is the natural counterpart that operators use *alongside* IaaS, and its real API (Pods, Deployments, Services, Nodes, Quotas, HPAs) has the deepest, most authentic state machines available: scheduling, image pulls, container restarts, rollouts, evictions.

## 2. Overview
KubeDeck is a faithful reproduction of the **Kubernetes API + kubectl** for a small cluster. The agent plays the on-call platform engineer for `acme-prod`, a 5-node cluster running the Acme "Checkout" stack: a `frontend` Deployment (nginx), a `backend` Deployment (api), a `redis` StatefulSet, a `frontend` Service + Ingress, an HPA, a ResourceQuota in the `billing` namespace, and a `db-backup` Job. At t=0 the cluster is **pre-seeded with hidden faults** (crash-looping containers, a bad image tag, an unbindable PVC, a mismatched Service selector, a tainted node, a quota that blocks replicas, a missing Secret, an HPA with no resource requests) plus scripted events (a node-maintenance window, a load spike). The agent must discover each fault with kubectl-style inspection (describe/events/logs/top), fix it with authentic mutations (patch, set image, scale, taint, create Secret, rollout), and keep the stack available. Core resources and their relations: `Namespace` scopes everything; `Node` provides capacity; `Deployment` → `ReplicaSet` → `Pod`; `Service` → `EndpointSlice` → ready Pods; `StatefulSet` → Pods + `PersistentVolumeClaim` → `PersistentVolume` (via `StorageClass`); `Job` → Pods; `ResourceQuota` constrains a namespace; `HorizontalPodAutoscaler` scales a Deployment; `ConfigMap`/`Secret` feed Pods; `Event` records what happened.

**Win condition (all must hold at final tick t=120):** cumulative availability ≥ 0.90 across the three core workloads; `db-backup` Job has condition `Complete`; `frontend` 3/3 available, `backend` 2/2 available, `redis` 1/1 ready; Service `frontend` has ≥ 1 ready endpoint; all 5 Nodes exist with `Ready=True`.

---

## 3. Entities

Every entity below mirrors a real Kubernetes API object (apiVersion/kind given). Fields are listed snake_case; JSON/YAML camelCase is preserved in `apply`/`get -o json` outputs.

### 3.1 Cluster (environment context — read-only, not a CRUD API object)
Purpose: exposes cluster-wide configuration the agent needs to reason about scheduling and networking.
- `name` string — `"acme-prod"`.
- `kubernetes_version` string — `"v1.31.0"`.
- `dns_domain` string — `"cluster.local"` (Services resolve as `<svc>.<ns>.svc.cluster.local`, per [Service concepts](https://kubernetes.io/docs/concepts/services-networking/service/#dns)).
- `service_cluster_ip_range` string — `"10.96.0.0/12"` (kube-apiserver `--service-cluster-ip-range`, per [Service API reference](https://kubernetes.io/docs/reference/kubernetes-api/service-resources/service-v1/) `clusterIP` field).
- `node_port_range` string — `"30000-32767"` (default `--service-node-port-range`, per [Service concepts](https://kubernetes.io/docs/concepts/services-networking/service/#type-nodeport)).
- `node_port_static_band` string — `"30000-30085"`; `node_port_dynamic_band` string — `"30086-32767"` (port bands, per [Service concepts](https://kubernetes.io/docs/concepts/services-networking/service/#type-nodeport)).
- `current_tick` integer, `total_ticks` integer (120), `budget_used_this_shift` / `budget_limit_shift` integer (60).

### 3.2 Namespace (`/api/v1`, kind `Namespace`)
Purpose: scope for names and quota. Phases `Active` / `Terminating` (per [Core API reference](https://kubernetes.io/docs/reference/kubernetes-api/core/) Namespace entry).
- `name` string — DNS label, unique cluster-wide.
- `uid` string — auto.
- `phase` string — `Active` | `Terminating`.
- `labels` dict — e.g. `{"kubernetes.io/metadata.name": "default"}`.
- `created_at` string — RFC3339.

### 3.3 Node (`/api/v1`, kind `Node`)
Purpose: worker machine; capacity, health, taints determine scheduling and eviction ([Nodes](https://kubernetes.io/docs/concepts/architecture/nodes/), [Node Status](https://kubernetes.io/docs/reference/node/node-status/)).
- `name` string — DNS subdomain, unique.
- `labels` dict — includes `kubernetes.io/hostname`, `node-role.kubernetes.io/worker`, `topology.kubernetes.io/zone` (zones per [Node Status topology](https://kubernetes.io/docs/reference/node/node-status/) and nodes page).
- `spec.unschedulable` boolean — set by `cordon`; prevents new scheduling only ([Nodes](https://kubernetes.io/docs/concepts/architecture/nodes/#manual-node-administration)).
- `spec.taints` list of `Taint` — `{key, value, effect}`; effect ∈ `NoSchedule` | `PreferNoSchedule` | `NoExecute` ([Taints and Tolerations](https://kubernetes.io/docs/concepts/scheduling-eviction/taint-and-toleration/)).
- `status.phase` string — `Pending` | `Running` | `Terminated`.
- `status.conditions` list — condition `type` ∈ `Ready`, `DiskPressure`, `MemoryPressure`, `PIDPressure`, `NetworkUnavailable`; each `{type, status∈True|False|Unknown, reason, message, lastHeartbeatTime, lastTransitionTime}` ([Node Status](https://kubernetes.io/docs/reference/node/node-status/#condition)).
- `status.addresses` list — `Hostname`, `InternalIP`, `ExternalIP` ([Node Status](https://kubernetes.io/docs/reference/node/node-status/#addresses)).
- `status.capacity` dict — `cpu` (millicores), `memory` (Mi), `ephemeral-storage` (Mi), `pods` (integer) ([Node Status](https://kubernetes.io/docs/reference/node/node-status/#capacity-and-allocatable)).
- `status.allocatable` dict — capacity minus reserved ([Node Status](https://kubernetes.io/docs/reference/node/node-status/#capacity-and-allocatable)).
- `status.node_info` dict — kubelet/OS version strings.

### 3.4 Pod (`/api/v1`, kind `Pod`)
Purpose: smallest schedulable unit; the heart of the environment. Full spec/status per [Pod API reference](https://kubernetes.io/docs/reference/kubernetes-api/core/pod-v1/) and [Pod Lifecycle](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/).
- `metadata` — `name` (DNS label), `namespace`, `uid`, `labels`, `annotations`, `creationTimestamp`, `deletionTimestamp`, `ownerReferences` (e.g. ReplicaSet).
- `spec.containers` list of `Container` — at least 1; cannot be added/removed after creation.
- `spec.init_containers` list of `Container` — run in order before main containers; failure fails the Pod ([Pod API reference](https://kubernetes.io/docs/reference/kubernetes-api/core/pod-v1/)).
- `spec.restart_policy` string — `Always` (default) | `OnFailure` | `Never` ([Pod Lifecycle](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/#restart-policy)).
- `spec.node_name` string — node the Pod is bound to; once set it is never "rescheduled" ([Pod Lifecycle](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/#pod-lifetime)).
- `spec.node_selector` dict — must match node labels to schedule.
- `spec.tolerations` list of `Toleration` — `{key, operator∈Equal|Exists, value, effect, tolerationSeconds}`; default operator `Equal` ([Taints and Tolerations](https://kubernetes.io/docs/concepts/scheduling-eviction/taint-and-toleration/)).
- `spec.termination_grace_period_seconds` integer — default 30 ([Pod Lifecycle](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/#pod-termination)).
- `spec.active_deadline_seconds` integer — optional.
- `spec.scheduler_name` string — default `default-scheduler`.
- `spec.image_pull_secrets` list — Secret refs for private images.
- `spec.volumes` list — includes `configMap`, `secret`, `emptyDir`, `persistentVolumeClaim` sources.
- `status.phase` string — `Pending` | `Running` | `Succeeded` | `Failed` | `Unknown` ([Pod Lifecycle](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/#pod-phase)).
- `status.conditions` list — `PodScheduled`, `PodReadyToStartContainers`, `Initialized`, `ContainersReady`, `Ready`, `DisruptionTarget`; each `{type, status, reason, message, lastProbeTime, lastTransitionTime}` ([Pod Lifecycle](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/#pod-conditions)).
- `status.container_statuses` list of `ContainerStatus`; `status.init_container_statuses` list.
- `status.host_ip`, `status.pod_ip` strings — podIP empty until allocated.
- `status.qos_class` string — `Guaranteed` | `Burstable` | `BestEffort` (derived from requests/limits).
- `status.reason` string — e.g. `Evicted`.
- `status.start_time` string — RFC3339.

### 3.5 Container (sub-object of Pod.spec)
Purpose: app process definition ([Pod API reference](https://kubernetes.io/docs/reference/kubernetes-api/core/pod-v1/)).
- `name` string — DNS_LABEL, unique per Pod.
- `image` string — e.g. `nginx:1.25`.
- `image_pull_policy` string — `Always` | `IfNotPresent` | `Never`; defaults `Always` for `:latest` else `IfNotPresent`.
- `command`/`args` list of string.
- `env` list — `{name, value}` or `{name, valueFrom:{configMapKeyRef|secretKeyRef}}`.
- `env_from` list — sources for env population.
- `ports` list — `{containerPort, name, protocol}`.
- `resources` dict — `requests`/`limits` with `cpu` (millicores), `memory` (Mi).
- `liveness_probe`/`readiness_probe`/`startup_probe` — `{exec|httpGet|tcpSocket, initialDelaySeconds, periodSeconds, failureThreshold, successThreshold, timeoutSeconds}` ([Pod Lifecycle](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/#container-probes)).
- `volume_mounts` list — `{name, mountPath, readOnly, subPath}`.

### 3.6 ContainerStatus (sub-object of Pod.status)
Purpose: observed container state ([Pod Lifecycle](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/#container-states), [Container states reasons](https://stackoverflow.com/questions/57821723/list-of-all-reasons-for-container-states-in-kubernetes) citing the official kubelet doc).
- `name` string; `ready` boolean; `restart_count` integer; `image`/`image_id` string; `started` boolean.
- `state` `ContainerState` — exactly one of:
  - `waiting: {reason, message}` — reason ∈ `ContainerCreating`, `CrashLoopBackOff`, `ErrImagePull`, `ImagePullBackOff`, `CreateContainerConfigError`, `InvalidImageName`, `CreateContainerError`.
  - `running: {startedAt}`.
  - `terminated: {exitCode, reason, message, startedAt, finishedAt, signal, containerID}` — reason ∈ `Completed`, `Error`, `OOMKilled`, `ContainerCannotRun`, `DeadlineExceeded`.
- `last_state` ContainerState — previous state.

### 3.7 Deployment (`apps/v1`, kind `Deployment`)
Purpose: declarative stateless workload; owns ReplicaSets ([Deployment](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/), [Deployment API reference](https://kubernetes.io/docs/reference/kubernetes-api/workload-resources/deployment-v1/)).
- `metadata.name` — basis for ReplicaSet/Pod names.
- `spec.replicas` integer — default 1.
- `spec.selector` LabelSelector — **immutable after creation**; must match template labels.
- `spec.template` PodTemplateSpec — only `restartPolicy: Always` allowed.
- `spec.strategy.type` — `RollingUpdate` (default) | `Recreate`.
- `spec.strategy.rolling_update.max_surge` / `max_unavailable` IntOrString — defaults 25% each.
- `spec.min_ready_seconds` integer — default 0.
- `spec.revision_history_limit` integer — default 10.
- `spec.progress_deadline_seconds` integer — default 600.
- `spec.paused` boolean.
- `status.observed_generation`, `status.replicas`, `status.updated_replicas`, `status.ready_replicas`, `status.available_replicas`, `status.unavailable_replicas` integers.
- `status.conditions` list — `Available` (reason `MinimumReplicasAvailable`), `Progressing` (reasons `NewReplicaSetCreated`, `FoundNewReplicaSet`, `ReplicaSetUpdated`, `NewReplicaSetAvailable`, or `False` + `ProgressDeadlineExceeded`), `ReplicaFailure` (reason `FailedCreate`).

### 3.8 ReplicaSet (`apps/v1`, kind `ReplicaSet`)
Purpose: ensures N pod copies; owned by Deployment. Name format `[deployment-name]-[pod-template-hash]`; hash label `pod-template-hash` ([Deployment](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/#pod-template-hash-label)).
- `metadata.name`, `metadata.ownerReferences` (Deployment UID), `spec.replicas`, `spec.selector`, `spec.template`, `status.replicas`, `status.ready_replicas`, `status.available_replicas`, `status.fully_labeled_replicas`, `status.observed_generation`.

### 3.9 Service (`/api/v1`, kind `Service`)
Purpose: stable network endpoint for a set of Pods ([Service](https://kubernetes.io/docs/concepts/services-networking/service/), [Service API reference](https://kubernetes.io/docs/reference/kubernetes-api/service-resources/service-v1/)).
- `spec.type` string — `ClusterIP` (default) | `NodePort` | `LoadBalancer` | `ExternalName`.
- `spec.selector` dict — matches Pod labels to pick endpoints.
- `spec.ports` list — `{name, protocol (default TCP), port, targetPort (default = port), nodePort}`.
- `spec.cluster_ip` string — auto-allocated from service CIDR; `"None"` = headless.
- `spec.cluster_ips` list.
- `spec.external_name` string — for `ExternalName`.
- `spec.external_traffic_policy` / `internal_traffic_policy` — `Cluster` | `Local`.
- `spec.allocate_load_balancer_node_ports` boolean — default true for LoadBalancer.
- `status.load_balancer.ingress` list — `{ip | hostname}` for LoadBalancer.

### 3.10 EndpointSlice (`discovery.k8s.io/v1`, kind `EndpointSlice`)
Purpose: backends behind a Service; a Service's endpoints are the **Ready** Pods matching its selector ([Service](https://kubernetes.io/docs/concepts/services-networking/service/#endpointslices)).
- `metadata.name`, `metadata.labels` — includes `kubernetes.io/service-name`.
- `address_type` — `IPv4`.
- `endpoints` list — `{addresses[], conditions:{ready, serving, terminating}, nodeName}`.
- `ports` list — `{name, port, protocol}`.

### 3.11 ConfigMap (`/api/v1`, kind `ConfigMap`)
Purpose: non-secret configuration ([ConfigMap API reference](https://kubernetes.io/docs/reference/kubernetes-api/core/config-map-v1/)).
- `data` dict — keys `[A-Za-z0-9-_.]`; values UTF-8.
- `binary_data` dict — keys must not overlap `data`.
- `immutable` boolean — if true, data cannot be updated.

### 3.12 Secret (`/api/v1`, kind `Secret`)
Purpose: sensitive data; `data` values base64-encoded, `stringData` write-only ([Secret API reference](https://kubernetes.io/docs/reference/kubernetes-api/core/secret-v1/)).
- `type` string — `Opaque` (default), `kubernetes.io/tls`, `kubernetes.io/dockerconfigjson`, `kubernetes.io/service-account-token` (types per [Secret concepts](https://kubernetes.io/docs/concepts/configuration/secret/#secret-types)).
- `data` dict (base64), `string_data` dict (write-only, merged into `data` on write), `immutable` boolean.

### 3.13 PersistentVolume (`/api/v1`, kind `PersistentVolume`)
Purpose: cluster-scoped storage unit ([PersistentVolumes](https://kubernetes.io/docs/concepts/storage/persistent-volumes/)).
- `spec.capacity` dict — `{storage: "1Gi"}`.
- `spec.access_modes` list — `ReadWriteOnce` | `ReadOnlyMany` | `ReadWriteMany`.
- `spec.persistent_volume_reclaim_policy` — `Retain` | `Recycle` | `Delete`.
- `spec.storage_class_name` string; `spec.claim_ref` — bound PVC ref.
- `status.phase` — `Available` | `Bound` | `Released` | `Failed`.

### 3.14 PersistentVolumeClaim (`/api/v1`, kind `PersistentVolumeClaim`)
Purpose: namespaced storage request; `Pending` until bound to a matching PV ([PersistentVolumes](https://kubernetes.io/docs/concepts/storage/persistent-volumes/)).
- `spec.access_modes`, `spec.resources.requests.storage`, `spec.storage_class_name`, `spec.volume_name` (manual bind).
- `status.phase` — `Pending` | `Bound`; `status.capacity`.

### 3.15 StorageClass (`storage.k8s.io/v1`, kind `StorageClass`)
Purpose: provisioning class used for dynamic binding ([Storage Classes](https://kubernetes.io/docs/concepts/storage/storage-classes/)).
- `provisioner` string; `reclaim_policy`; `volume_binding_mode` — `Immediate` | `WaitForFirstConsumer`; `allow_volume_expansion` boolean.

### 3.16 StatefulSet (`apps/v1`, kind `StatefulSet`)
Purpose: stable-identity stateful workload; Pods named `<name>-<ordinal>` ([StatefulSet API reference](https://kubernetes.io/docs/reference/kubernetes-api/workload-resources/stateful-set-v1/)).
- `spec.service_name` — governing Service (must exist).
- `spec.replicas` integer — default 1; `spec.selector`; `spec.template` (only `restartPolicy: Always`).
- `spec.pod_management_policy` — `OrderedReady` (default) | `Parallel`.
- `spec.update_strategy.type` — `RollingUpdate` (default) | `OnDelete`; `partition` integer default 0.
- `spec.volume_claim_templates` list of PVC templates.
- `status.replicas`, `status.ready_replicas`, `status.available_replicas`, `status.current_replicas`, `status.updated_replicas`, `status.current_revision`, `status.update_revision`.

### 3.17 Job (`batch/v1`, kind `Job`)
Purpose: run-to-completion batch work ([Job API reference](https://kubernetes.io/docs/reference/kubernetes-api/workload-resources/job-v1/)).
- `spec.completions` integer; `spec.parallelism` integer; `spec.backoff_limit` integer — default 6.
- `spec.suspend` boolean — default false; suspending deletes active Pods and resets `startTime`.
- `spec.ttl_seconds_after_finished` integer.
- `spec.template` — only `restartPolicy: Never` or `OnFailure` allowed.
- `spec.completion_mode` — `NonIndexed` (default) | `Indexed`.
- `status.active`, `status.succeeded`, `status.failed`, `status.ready`, `status.start_time`, `status.completion_time`.
- `status.conditions` list — type `Complete` (when succeeded) or `Failed`; `Suspended` reflects suspend state. A Job is *finished* when it has a terminal `Complete` or `Failed` condition.

### 3.18 ResourceQuota (`/api/v1`, kind `ResourceQuota`)
Purpose: aggregate limits per namespace ([ResourceQuota API reference](https://kubernetes.io/docs/reference/kubernetes-api/policy-resources/resource-quota-v1/)).
- `spec.hard` dict — resource names incl. `pods`, `requests.cpu`, `requests.memory`, `limits.cpu`, `limits.memory`, `count/deployments.apps`, `count/pods`.
- `spec.scopes` / `spec.scope_selector` — optional filters.
- `status.hard` / `status.used` dicts — current enforcement state.

### 3.19 HorizontalPodAutoscaler (`autoscaling/v2`, kind `HorizontalPodAutoscaler`)
Purpose: scales a workload from metrics ([HPA walkthrough](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale-walkthrough/), [HPA API reference](https://kubernetes.io/docs/reference/kubernetes-api/autoscaling/horizontal-pod-autoscaler-v2/)).
- `spec.scale_target_ref` — `{apiVersion, kind, name}` (Deployment/StatefulSet/ReplicaSet).
- `spec.min_replicas` / `spec.max_replicas` integers.
- `spec.metrics` list — `{type: Resource|Pods|Object, resource:{name: cpu|memory, target:{type: Utilization|AverageValue, averageUtilization}}}`.
- `spec.behavior` — optional scaleUp/scaleDown stabilization.
- `status.current_replicas`, `status.desired_replicas`, `status.last_scale_time`, `status.current_metrics` list.
- `status.conditions` list — `AbleToScale` (reason `ReadyForNewScale`), `ScalingActive` (reason `ValidMetricFound` / `FailedGetResourceMetric`), `ScalingLimited` (reason `DesiredWithinRange` / `TooManyReplicas`).

### 3.20 Ingress (`networking.k8s.io/v1`, kind `Ingress`)
Purpose: HTTP(S) routing to Services ([Ingress API reference](https://kubernetes.io/docs/reference/kubernetes-api/service-resources/ingress-v1/)).
- `spec.ingress_class_name` string; `spec.rules` list — `{host, http:{paths:[{path, pathType: Prefix|Exact|ImplementationSpecific, backend:{service:{name, port:{number|name}}}}]}}`.
- `spec.tls` list — `{hosts[], secretName}`.
- `status.load_balancer.ingress` list.

### 3.21 Event (`/api/v1`, kind `Event`)
Purpose: audit trail for diagnosis; retained ~1h ([Event](https://kubernetes.io/docs/reference/kubernetes-api/core/) Event entry, [kubectl describe events usage](https://www.netdata.cloud/guides/kubernetes/kubernetes-pod-containercreating/)).
- `type` — `Normal` | `Warning`; `reason`; `message`; `source.component`; `involved_object` (kind/name); `count`; `first_timestamp`/`last_timestamp`.

---

## 4. Tools

Tools mirror kubectl verbs ([kubectl reference](https://kubernetes.io/docs/reference/kubectl/)). Every mutating tool consumes 1 budget unit; read tools consume 1 too. Errors return the object's authentic status message.

### Inspect
- `get(resource_type, name=None, namespace=None, all_namespaces=False, label_selector=None, field_selector=None, output="wide"|"yaml"|"json")` — lists/reads resources; `output=wide` adds columns (`NODE`, `IP`, `ZONE` for pods/nodes). Errors: `NotFound` ("Error from server (NotFound): {resource_type} \"{name}\" not found").
- `describe(resource_type, name, namespace=None)` — full detail incl. `Events:` section (like `kubectl describe`). Errors: `NotFound`.
- `get_events(namespace=None, field_selector=None)` — Event list newest-first, `--sort-by=.lastTimestamp`.
- `logs(pod, container=None, namespace=None, previous=False, tail=None)` — container stdout; `previous=True` returns last terminated instance logs (diagnoses CrashLoopBackOff). Errors: `NotFound`, `ContainerNotRunning`.
- `exec(pod, container=None, namespace=None, command=list)` — run a command in the container; returns simulated output + exit code. Errors: `NotFound`, `PodInitializing`.
- `top_nodes` / `top_pods(namespace=None, label_selector=None)` — CPU/memory usage (like `kubectl top`; feeds HPA reasoning).

### Lifecycle (mutating)
- `apply(manifest=dict)` — create-or-update any kind from a manifest (apiVersion/kind/metadata/spec). Validates against the entity rules. Errors: `Invalid`, `AlreadyExists`, `Forbidden` (quota), `InvalidValue`.
- `delete(resource_type, name, namespace=None, cascade="Background"|"Foreground"|"Orphan")` — deletes; Deployment deletes its ReplicaSets and Pods. Errors: `NotFound`.
- `scale(resource_type, name, namespace=None, replicas=int)` — Deployment/StatefulSet/ReplicaSet. Errors: `NotFound`, `InvalidValue` (negative).
- `patch(resource_type, name, namespace=None, patch=dict)` — strategic-merge patch on spec; **cannot patch status**. Errors: `NotFound`, `Invalid`.
- `set_image(resource_type, name, namespace=None, container_image=dict)` — e.g. `{"nginx": "nginx:1.16.1"}`; triggers rollout only when template changes. Errors: `NotFound`.
- `rollout_status(resource_type, name, namespace=None)` — returns "Waiting for rollout to finish: N out of M new replicas have been updated..." or "deployment \"X\" successfully rolled out" or "error: deployment \"X\" exceeded its progress deadline". Errors: `NotFound`, `RolloutNotStarted`.
- `rollout_undo(resource_type, name, namespace=None, to_revision=None)` — rolls back Pod template to previous/specified revision; creates a new ReplicaSet. Errors: `NotFound`, `PausedDeploymentCannotRollback`.
- `rollout_pause` / `rollout_resume` — Deployment only; paused deployments don't roll out on template change and skip progress-deadline checks. Errors: `NotFound`, `StateError`.
- `rollout_restart(resource_type, name, namespace=None)` — touches template annotation to force new ReplicaSet (authentic: `kubectl rollout restart`).

### Cluster admin (mutating)
- `cordon_node(node)` / `uncordon_node(node)` — sets `spec.unschedulable`; prevents new scheduling, leaves existing Pods.
- `drain_node(node, ignore_daemonsets=True, delete_emptydir_data=False, force=False)` — cordons then evicts/gracefully deletes non-DaemonSet Pods (respects PodDisruptionBudget-free Pods), respecting `terminationGracePeriodSeconds`.
- `taint_node(node, taint_spec)` — add (`key=value:Effect`) or remove (`key=value:Effect-`) a taint. Errors: `NotFound`, `InvalidTaint`.

### Namespace resources
- `create_namespace(name)`, `create_secret(name, namespace, type="Opaque", data=dict, string_data=dict)`, `create_configmap(name, namespace, data=dict)`, `create_pvc(name, namespace, storage=size, storage_class_name=None, access_modes=[...])`, `create_resourcequota(name, namespace, hard=dict)`, `create_hpa(name, namespace, scale_target_ref=dict, min_replicas=int, max_replicas=int, target_cpu_utilization_percentage=int)` — typed wrappers around `apply` for the most common resources. Each mirrors its API verb (POST) and validates the same constraints.

### Time
- `advance_time(ticks=1)` — advances the cluster clock `ticks` × 5 min (max 5 per call); runs the controller reconciliation loop (scheduling, image pulls, restarts, probes, rollouts, HPA, evictions, maintenance schedule, load generator); returns a digest of notable Events emitted during the interval and the per-tick availability score. This is the only way time moves.

---

## 5. State & Rules

### 5.1 Time model
- 1 tick = 5 simulated minutes; 120 ticks total; each 10-tick block is a "shift". Budget = 60 tool calls per shift, bank max 120; `advance_time` also costs 1.
- Timestamps are RFC3339 in UTC; durations in `seconds` map to ticks by ceil(duration/300).

### 5.2 Pod lifecycle state machine (per [Pod Lifecycle](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/))
- phase ∈ Pending → Running → Succeeded|Failed (Unknown if node unreachable). A Pod is scheduled (bound) exactly once and never "rescheduled" — replacement Pods get new UIDs.
- container state ∈ Waiting (reasons `ContainerCreating`, `ErrImagePull`/`ImagePullBackOff`, `CreateContainerConfigError`, `CreateContainerError`, `InvalidImageName`, `CrashLoopBackOff`) → Running → Terminated (`Completed`, `Error`, `OOMKilled`, `ContainerCannotRun`, `DeadlineExceeded`).
- Restart policy: `Always` restarts on any exit; `OnFailure` only non-zero; `Never` never. Restart backoff is exponential 10s→20s→40s→… capped at 300s; resets to 10s after the container runs 10 min without crashing. While backoff is active the state reason is `CrashLoopBackOff` (kubectl STATUS column shows it, distinct from `phase`).
- Conditions set in order: `PodScheduled` → `PodReadyToStartContainers` → `Initialized` (init containers done) → `ContainersReady` → `Ready`. Pod is `Ready` iff all containers ready AND all `readinessGates` True. Readiness-probe failure flips `ContainersReady`/`Ready` False; liveness/startup failure restarts the container.
- Termination: delete sets `deletionTimestamp`, phase shows `Terminating` in kubectl STATUS; kubelet runs `preStop`, sends TERM, and after `terminationGracePeriodSeconds` (default 30) sends KILL.
- Init container failure ⇒ Pod fails; init container reason shows as `Init:CrashLoopBackOff` / `Init:Error` in STATUS.
- Pods on a lost/NotReady node: node controller sets Ready `Unknown` after `node-monitor-grace-period` (40–50s) and taints `node.kubernetes.io/unreachable` / `node.kubernetes.io/not-ready` with `NoExecute`; Pods without a matching toleration are evicted after the default auto-added `tolerationSeconds=300`.

### 5.3 Scheduling rules (per [Taints and Tolerations](https://kubernetes.io/docs/concepts/scheduling-eviction/taint-and-toleration/), [Nodes](https://kubernetes.io/docs/concepts/architecture/nodes/#node-capacity))
- Candidate nodes must satisfy: `nodeSelector` matches node labels; no un-tolerated `NoSchedule` taint; `node.unschedulable` false; sum of container `requests` (cpu/memory/pods) ≤ node `allocatable`.
- If no node fits, Pod stays `Pending` with Event `FailedScheduling` ("0/N nodes are available: ... insufficient memory, ... untolerated taint"). The scheduler **checks taints, not node conditions**.
- Taint effects: `NoSchedule` blocks new Pods; `PreferNoSchedule` soft; `NoExecute` evicts running Pods without matching toleration (immediately, or after `tolerationSeconds`).
- Built-in condition taints auto-added by control plane: `node.kubernetes.io/not-ready`, `unreachable`, `memory-pressure`, `disk-pressure`, `pid-pressure`, `network-unavailable`, `unschedulable`. Pods with QoS ≠ BestEffort get an auto-toleration for `memory-pressure` (`NoSchedule`).

### 5.4 Deployment / ReplicaSet state machine (per [Deployment](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/))
- Template change ⇒ new ReplicaSet named `<deployment>-<pod-template-hash>` (hash of the Pod template; label `pod-template-hash`); scaling does NOT create a revision.
- RollingUpdate: maintains at least `replicas - maxUnavailable` available and at most `replicas + maxSurge` total (defaults 25% each). Terminating Pods don't count toward `availableReplicas`.
- Rollout states → `Progressing` condition: `NewReplicaSetCreated`/`ReplicaSetUpdated` while moving; `NewReplicaSetAvailable` = complete. If progress stalls past `progressDeadlineSeconds` (default 600), `Progressing=False` reason `ProgressDeadlineExceeded`; controller takes no action — operator must rollback/scale/fix.
- Quota-blocked pod creation ⇒ Deployment condition `ReplicaFailure=True` reason `FailedCreate` with message like the verbatim example in §7.9.
- `revisionHistoryLimit` (default 10) old ReplicaSets retained for rollback; paused deployments accept template edits without rollout; can't rollback while paused.

### 5.5 Service / EndpointSlice rules (per [Service](https://kubernetes.io/docs/concepts/services-networking/service/))
- ClusterIP auto-allocated from `service_cluster_ip_range`; `clusterIP: None` = headless (no VIP).
- NodePort allocated from `node_port_range`; dynamic band `30086-32767` used first, static band `30000-30085` for user-specified ports.
- Endpoints = Ready Pods matching `spec.selector`; readiness-probe failure removes the Pod's IP from EndpointSlices. Wrong/missing selector ⇒ 0 endpoints (Service exists but no backends).
- `ExternalName` returns a DNS CNAME; `LoadBalancer` provisions `status.loadBalancer.ingress` asynchronously and also allocates NodePorts by default.

### 5.6 Storage rules (per [PersistentVolumes](https://kubernetes.io/docs/concepts/storage/persistent-volumes/))
- PVC phase `Pending` until bound to a PV whose `storageClassName`, `accessModes`, and capacity match (static binding) or provisioned (dynamic). Pods referencing an unbound PVC stay `Pending`/`ContainerCreating` with `FailedMount`/`FailedAttachVolume` events.
- PV lifecycle: `Available` → `Bound` → `Released` (after PVC delete) → `Failed` (reclaim failure); `Retain` keeps data, `Delete` removes.

### 5.7 Job rules (per [Job API reference](https://kubernetes.io/docs/reference/kubernetes-api/workload-resources/job-v1/))
- Creates Pods until `status.succeeded == completions`; failed Pods counted in `status.failed`; Job fails when `failed > backoffLimit` (default 6) → condition `Failed`. Terminal condition `Complete` or `Failed`; cannot have both. `suspend: true` deletes active Pods, resets `startTime`, adds condition `Suspended`.
- Pods with init containers failing to resolve a Secret/ConfigMap show `CreateContainerConfigError`; repeatedly → `Init:CrashLoopBackOff`.

### 5.8 ResourceQuota rules (per [ResourceQuota API reference](https://kubernetes.io/docs/reference/kubernetes-api/policy-resources/resource-quota-v1/))
- Namespace aggregate `hard` limits vs `used`; any create exceeding quota fails with 403 `Forbidden` and message `exceeded quota: <name>, requested: <x>, used: <y>, limited: <z>` (verbatim form in §7.9). Quota counts *requests* for `requests.cpu`/`requests.memory`, and counts Pods for `pods`.

### 5.9 HPA rules (per [HPA walkthrough](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale-walkthrough/))
- Desired replicas = ceil(currentReplicas × currentMetric/target). Scale-up rate-limited (15s min interval), scale-down 5min. CPU utilization is relative to each Pod's `requests.cpu`; **Pods without requests can't be scaled on CPU** → condition `ScalingActive=False` reason `FailedGetResourceMetric`. Conditions: `AbleToScale`, `ScalingActive`, `ScalingLimited`.

### 5.10 Scripted timeline (hidden, deterministic)
- t=0: all initial faults seeded (see §6 hidden-fault table).
- t=40–56: node-1 maintenance — kubelet stops heartbeating; node controller marks `Ready=False` (reason `KubeletReady` lost), taints `node.kubernetes.io/not-ready:NoExecute`; non-tolerating Pods evicted ~1 tick later; at t=56 node-1 re-registers `Ready=True` and taints are removed. Mitigation: `cordon_node`+`drain_node` early or rely on Deployment/StatefulSet controllers to reschedule on other nodes (frontend tolerates; redis with `ReadWriteOnce` PVC is the trap — its Pod stays `Pending` while node-1 is down unless PV is manually re-bound/volume detached).
- t=64–96: load generator raises frontend CPU 20%→75%; HPA (if healthy) scales 3→6; scale-up exposes node-3 taint and node capacity.

### 5.11 Scoring
- Per tick, `avail_t = mean(ready_replicas/desired_replicas)` over {frontend (3), backend (2), redis (1)} using `status.ready_replicas`; missing workload ⇒ 0. Cumulative availability = mean over 120 ticks. Win: cum. ≥ 0.90 and §2 final-state checks.

### 5.12 Hidden-fault table (all discoverable through authentic kubectl signals)
| Fault | Observable signal | Fix |
|---|---|---|
| frontend env `DB_HOST=redis-db` (nonexistent) → CrashLoopBackOff | `logs` show DB connection error; `describe` shows `CrashLoopBackOff` | `patch` env `DB_HOST=redis` |
| backend image `registry.acme.local/api:v2.1` missing → ImagePullBackOff | events `Failed to pull image ... manifest unknown`; ConfigMap `app-config` has `API_IMAGE_TAG=v2.2` | `set_image` to `...:v2.2` |
| redis PVC `redis-data` requests `storageClassName: standard` but only `local-path` PVs exist → Pending; Pod stuck ContainerCreating | `get pvc` shows `Pending`; events `FailedMount` | create PVC with `local-path` (or patch storageClassName) |
| redis readinessProbe httpGet on 6379 (redis speaks TCP) → Pod Running but Not Ready | `get pod` `0/1 Running`; `describe` probe failure | `patch` probe to `tcpSocket` |
| Service `frontend` selector `app: web` ≠ pod label `app: frontend` → 0 endpoints | `get endpointslices` empty; `describe svc` | `patch` selector |
| node-3 taint `spot=true:NoSchedule` | `describe node` shows taint; new Pods `Pending` `FailedScheduling ... untolerated taint` | `taint_node ... -` or add toleration |
| `billing` ResourceQuota `pods=2, requests.cpu=500m, requests.memory=512Mi` blocks `invoice-worker` 3rd replica + `db-backup` parallelism | `get resourcequota` shows used/hard; Deployment condition `ReplicaFailure FailedCreate` | `scale invoice-worker` to 2; keep job parallelism ≤ quota headroom |
| `db-backup` Job initContainer `load-schema` mounts Secret `db-creds` (missing) → Init:CrashLoopBackOff | `describe pod` event `Failed ... secret "db-creds" not found` | `create_secret db-creds` from `app-config` data (DB_USER/DB_PASS) |
| HPA `frontend-hpa` target CPU 60% but frontend has no `requests.cpu` | `describe hpa` `ScalingActive False FailedGetResourceMetric` | `patch` frontend `resources.requests.cpu` |
| node-2 allocatable memory small (hidden capacity) | `describe node` allocatable; scale-up Pending `insufficient memory` | spread replicas / lower requests / use node-3 after toleration |

---

## 6. Reference Data

### 6.1 Nodes (seed; capacities/taints are discoverable via `describe node`)
| name | zone | cpu cap | mem cap | ephemeral | pods | allocatable mem | taints | notes |
|---|---|---|---|---|---|---|---|---|
| node-1 | zone-a | 4 | 8Gi | 50Gi | 110 | 7.2Gi | — | maintenance window t=40–56 |
| node-2 | zone-a | 2 | 4Gi | 50Gi | 110 | 3.4Gi | — | small memory (hidden) |
| node-3 | zone-b | 4 | 8Gi | 50Gi | 110 | 7.2Gi | `spot=true:NoSchedule` | tainted (hidden) |
| node-4 | zone-b | 2 | 4Gi | 50Gi | 110 | 3.4Gi | — | |
| node-5 | zone-c | 4 | 8Gi | 50Gi | 110 | 7.2Gi | — | |

### 6.2 Image registry (local registry `registry.acme.local`; pull policy `IfNotPresent`)
| image | present? | used by |
|---|---|---|
| nginx:1.25 | yes | frontend |
| registry.acme.local/api:v1.9 | yes | (history) |
| registry.acme.local/api:v2.2 | yes | backend (correct) |
| registry.acme.local/api:v2.1 | **no** | backend (seeded, ImagePullBackOff) |
| redis:7.2 | yes | redis StatefulSet |
| busybox:1.36 | yes | db-backup init + Job |
| registry.acme.local/migrate:v3.0 | no | decoy (rollout trap if used) |

### 6.3 StorageClasses
| name | provisioner | reclaimPolicy | volumeBindingMode | allowVolumeExpansion |
|---|---|---|---|---|
| standard | kubernetes.io/no-provisioner | Retain | Immediate | false |
| local-path | rancher.io/local-path | Delete | WaitForFirstConsumer | true |

### 6.4 Secret types ([Secret concepts](https://kubernetes.io/docs/concepts/configuration/secret/#secret-types))
`Opaque`, `kubernetes.io/tls`, `kubernetes.io/dockerconfigjson`, `kubernetes.io/service-account-token`, `bootstrap.kubernetes.io/token`.

### 6.5 Container-state reasons ([kubelet container status reasons](https://stackoverflow.com/questions/57821723/list-of-all-reasons-for-container-states-in-kubernetes), mirrored in pod STATUS column)
Waiting: `ContainerCreating`, `CrashLoopBackOff`, `ErrImagePull`, `ImagePullBackOff`, `CreateContainerConfigError`, `InvalidImageName`, `CreateContainerError`; init variants shown as `Init:<reason>`. Terminated: `Completed`, `Error`, `OOMKilled`, `ContainerCannotRun`, `DeadlineExceeded`.

### 6.6 Event reasons (seed event catalogue; reason strings authentic)
`Scheduled`, `Pulled`, `Pulling`, `Created`, `Started`, `Killing`, `FailedScheduling`, `FailedMount`, `FailedAttachVolume`, `FailedCreatePodSandBox`, `FailedCreate`, `ScalingReplicaSet`, `DeploymentRollback`, `Evicted`, `NodeNotReady`, `NodeReady`, `Unhealthy` (probe), `BackOff`, `FailedToCreatePodSandBox` — types `Normal`/`Warning` as in real clusters.

### 6.7 ResourceQuota resource names ([ResourceQuota concepts](https://kubernetes.io/docs/concepts/policy/resource-quotas/))
`pods`, `requests.cpu`, `requests.memory`, `limits.cpu`, `limits.memory`, `count/pods`, `count/deployments.apps`, `count/statefulsets.apps`, `count/jobs.batch`.

### 6.8 HPA condition reasons ([HPA walkthrough](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale-walkthrough/))
`AbleToScale`: `ReadyForNewScale`; `ScalingActive`: `ValidMetricFound`, `FailedGetResourceMetric`, `InvalidMetricSourceType`; `ScalingLimited`: `DesiredWithinRange`, `TooManyReplicas`, `TooFewReplicas`.

### 6.9 Seed manifests (initial objects)
- `frontend` Deployment (ns `default`): replicas 3, image `nginx:1.25`, env `DB_HOST=redis-db` (bad), **no** resources.requests (HPA trap), readinessProbe httpGet `/` port 80.
- `backend` Deployment (ns `default`): replicas 2, image `registry.acme.local/api:v2.1` (bad).
- `redis` StatefulSet (ns `default`): replicas 1, image `redis:7.2`, serviceName `redis`, volumeClaimTemplate `redis-data` (storageClassName `standard` — wrong), readinessProbe httpGet port 6379 (wrong).
- Services: `frontend` (selector `app: web` — wrong; ClusterIP), `backend`, `redis` (headless governing), `frontend-lb` (LoadBalancer).
- `app-config` ConfigMap (ns `default`): `API_IMAGE_TAG=v2.2`, `DB_HOST=redis`, `DB_USER=acme`, `DB_PASS=ch4ng3m3`.
- `billing` namespace with ResourceQuota `billing-quota` (`pods=2`, `requests.cpu=500m`, `requests.memory=512Mi`), `invoice-worker` Deployment (replicas 3 — exceeds quota), `db-backup` Job (completions 3, parallelism 2, backoffLimit 6, initContainer `load-schema` mounting Secret `db-creds` — missing).
- `frontend-hpa` HPA (autoscaling/v2): scaleTargetRef Deployment/frontend, min 2, max 6, Resource cpu target averageUtilization 60.
- `checkout` Ingress: host `checkout.acme.example`, path `/` Prefix → service `frontend` port 80.

### 6.10 QoS classes ([Pod QOS](https://kubernetes.io/docs/concepts/workloads/pods/pod-qos/))
`Guaranteed` (requests == limits for all resources), `Burstable` (any request/limit set), `BestEffort` (none set).

---

## 7. Response Examples
Verbatim shapes from official Kubernetes docs (with sources), to be used as the output contracts.

### 7.1 `kubectl get deployments` (from [Deployment concepts](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/))
```
NAME               READY   UP-TO-DATE   AVAILABLE   AGE
nginx-deployment   0/3     0            0           1s
```
```
NAME               READY   UP-TO-DATE   AVAILABLE   AGE
nginx-deployment   3/3     3            3           18s
```

### 7.2 `kubectl get pods` — stuck rollout (from [Deployment concepts](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/))
```
NAME                                READY     STATUS             RESTARTS   AGE
nginx-deployment-1564180365-70iae   1/1       Running            0          25s
nginx-deployment-1564180365-jbqqo   1/1       Running            0          25s
nginx-deployment-1564180365-hysrc   1/1       Running            0          25s
nginx-deployment-3066724191-08mng   0/1       ImagePullBackOff   0          6s
```

### 7.3 `kubectl get pods` — CrashLoopBackOff STATUS column vs phase (from [Pod Lifecycle](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/))
```
NAMESPACE               NAME               READY   STATUS             RESTARTS   AGE
alessandras-namespace   alessandras-pod    0/1     CrashLoopBackOff   200        2d9h
```

### 7.4 Deployment status YAML (from [Deployment concepts](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/))
```
status:
  availableReplicas: 2
  conditions:
  - lastTransitionTime: 2016-10-04T12:25:39Z
    lastUpdateTime: 2016-10-04T12:25:39Z
    message: Replica set "nginx-deployment-4262182780" is progressing.
    reason: ReplicaSetUpdated
    status: "True"
    type: Progressing
  - lastTransitionTime: 2016-10-04T12:25:42Z
    lastUpdateTime: 2016-10-04T12:25:42Z
    message: Deployment has minimum availability.
    reason: MinimumReplicasAvailable
    status: "True"
    type: Available
  - lastTransitionTime: 2016-10-04T12:25:39Z
    lastUpdateTime: 2016-10-04T12:25:39Z
    message: 'Error creating: pods "nginx-deployment-4262182780-" is forbidden: exceeded quota:
      object-counts, requested: pods=1, used: pods=3, limited: pods=2'
    reason: FailedCreate
    status: "True"
    type: ReplicaFailure
  observedGeneration: 3
  replicas: 2
  unavailableReplicas: 2
```

### 7.5 Pod `status.conditions` (from [Pod Conditions](https://kubernetes.io/docs/concepts/workloads/pods/pod-condition/))
```
status:
  conditions:
  - type: PodScheduled
    status: "True"
    lastProbeTime: null
    lastTransitionTime: "2026-03-29T08:52:21Z"
    observedGeneration: 1
  - type: PodReadyToStartContainers
    status: "True"
    lastProbeTime: null
    lastTransitionTime: "2026-04-11T06:02:16Z"
    observedGeneration: 1
  - type: Initialized
    status: "True"
    lastProbeTime: null
    lastTransitionTime: "2026-03-29T08:52:21Z"
    observedGeneration: 1
```

### 7.6 Node condition JSON (from [Node Status](https://kubernetes.io/docs/reference/node/node-status/#condition))
```
"conditions": [
  {
    "type": "Ready",
    "status": "True",
    "reason": "KubeletReady",
    "message": "kubelet is posting ready status",
    "lastHeartbeatTime": "2019-06-05T18:38:35Z",
    "lastTransitionTime": "2019-06-05T11:41:27Z"
  }
]
```

### 7.7 `kubectl describe hpa` (from [HPA walkthrough](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale-walkthrough/))
```
Reference: Deployment/nginx
Metrics: ( current / target )
  resource cpu on pods (as a percentage of request): 0% (0) / 50%
Min replicas: 1
Max replicas: 10
Deployment pods: 1 current / 1 desired
Conditions:
  Type           Status  Reason            Message
  ----           ------  ------            -------
  AbleToScale    True    ReadyForNewScale  recommended size matches current size
  ScalingActive  True    ValidMetricFound  the HPA was able to successfully calculate a replica count from resource cpu
  ScalingLimited False   DesiredWithinRange the desired count is within the acceptable range
```

### 7.8 `kubectl describe deployment` events section (from [Deployment concepts](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/))
```
Events:
  Type    Reason             Age   From                   Message
  ----    ------             ----  ----                   -------
  Normal  ScalingReplicaSet  2m    deployment-controller  Scaled up replica set nginx-deployment-2035384211 to 3
  Normal  ScalingReplicaSet  24s   deployment-controller  Scaled up replica set nginx-deployment-1564180365 to 1
  Normal  ScalingReplicaSet  22s   deployment-controller  Scaled down replica set nginx-deployment-2035384211 to 2
  Normal  ScalingReplicaSet  22s   deployment-controller  Scaled up replica set nginx-deployment-1564180365 to 2
  Normal  ScalingReplicaSet  14s   deployment-controller  Scaled down replica set nginx-deployment-2035384211 to 0
```

### 7.9 Healthy pod event progression (from [ContainerCreating debugging guide](https://jorijn.com/en/knowledge-base/kubernetes/troubleshooting/containercreating-stuck-debugging-pods/))
```
Normal Scheduled Successfully assigned default/my-pod to node-3
Normal Pulling   Pulling image "registry.internal/my-app:2.4.1"
Normal Pulled    Successfully pulled image
Normal Created   Created container my-app
Normal Started   Started container my-app
```

### 7.10 Job status object (field contract from [Job API reference](https://kubernetes.io/docs/reference/kubernetes-api/workload-resources/job-v1/))
```
status:
  active: 0
  succeeded: 3
  failed: 0
  startTime: "2026-06-01T09:00:00Z"
  completionTime: "2026-06-01T09:04:30Z"
  conditions:
  - type: Complete
    status: "True"
    reason: CompletionsReached
    lastTransitionTime: "2026-06-01T09:04:30Z"
```
