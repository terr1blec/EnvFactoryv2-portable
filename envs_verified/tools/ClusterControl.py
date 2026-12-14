"""ClusterControl: the platform infrastructure engineer's Kubernetes control surface.

PROD-US-CENTRAL-K8S / checkout-prod, opening instant 2026-08-18T15:00:00+00:00
(09:00 America/Denver).
"""

import math
import re
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

GIB = 1024 ** 3
MIB = 1024 ** 2
COMPACTION_FREE_BYTES = 20 * GIB
COMPACTION_FLOOR_BYTES = 4 * GIB
OPENING_INSTANT = "2026-08-18T15:00:00+00:00"
GATEWAY_IMAGE_REPO = "registry.northstar.internal/checkout-gateway"
OPENING_IMAGE = GATEWAY_IMAGE_REPO + ":v2.14.0"
PREVIOUS_IMAGE = GATEWAY_IMAGE_REPO + ":v2.13.4"

_PLACEHOLDER_RE = re.compile(r"\{([a-z]+)\}")
_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")
_CAMEL_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")
_POD_SUFFIXES = ["2xk9p", "8m2qv", "j4w7n", "p6r2t", "z9k3m", "q1v5h"]
_POD_TEMPLATE_HASH = "7c9d4b8f5"

_JsonScalar = Union[str, int, float, bool, None]
_JsonDict1 = Dict[str, _JsonScalar]
_JsonValue2 = Union[_JsonScalar, List[_JsonScalar], _JsonDict1]
_JsonDict2 = Dict[str, _JsonValue2]
_JsonValue3 = Union[_JsonScalar, List[_JsonValue2], _JsonDict2]


def _refuse(code: int, reason: str, message: str, field: str) -> dict:
    return {
        "success": False,
        "error": {"code": code, "reason": reason, "message": message, "field": field},
    }


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _tokens(text: str) -> List[str]:
    out: List[str] = []
    for chunk in _TOKEN_RE.findall(text):
        low = chunk.lower()
        out.append(low)
        for part in _CAMEL_RE.findall(chunk):
            part_low = part.lower()
            if part_low != low:
                out.append(part_low)
    return out


def _fmt_decimal(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _fmt_cpu(millicores: int) -> str:
    return _fmt_decimal(Decimal(millicores) / Decimal(1000))


def _fmt_memory(num_bytes: int) -> str:
    if num_bytes >= GIB:
        return _fmt_decimal(Decimal(num_bytes) / Decimal(GIB)) + "Gi"
    return _fmt_decimal(Decimal(num_bytes) / Decimal(MIB)) + "Mi"


def _cpu_millicores(quantity: str) -> int:
    try:
        text = str(quantity).strip()
        if text.endswith("m"):
            return int(Decimal(text[:-1]))
        return int(Decimal(text) * 1000)
    except Exception:
        return 0


def _memory_bytes(quantity: str) -> int:
    units = {
        "Ki": 1024,
        "Mi": MIB,
        "Gi": GIB,
        "Ti": 1024 ** 4,
        "K": 1000,
        "M": 1000 ** 2,
        "G": 1000 ** 3,
    }
    try:
        text = str(quantity).strip()
        for suffix in ("Ki", "Mi", "Gi", "Ti", "K", "M", "G"):
            if text.endswith(suffix):
                return int(Decimal(text[: -len(suffix)]) * units[suffix])
        return int(Decimal(text))
    except Exception:
        return 0


def _utc_name_stamp(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return "unknown"
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ").lower()


def _image_tag(image: str) -> str:
    if ":" in image:
        return image.rsplit(":", 1)[-1]
    return image


class K8sCondition(BaseModel):
    type: Literal["Available", "Progressing", "ReplicaFailure", "Complete", "Failed"]
    status: Literal["True", "False", "Unknown"]
    reason: Optional[str] = None
    message: Optional[str] = None
    last_update_time: Optional[str] = None
    last_transition_time: Optional[str] = None


class Container(BaseModel):
    name: str
    image: str
    requests: Dict[str, str] = Field(default_factory=dict)
    limits: Dict[str, str] = Field(default_factory=dict)


class PodTemplate(BaseModel):
    labels: Dict[str, str] = Field(default_factory=dict)
    containers: List[Container] = Field(default_factory=list)


class DeploymentStrategy(BaseModel):
    type: Literal["RollingUpdate", "Recreate"] = "RollingUpdate"
    max_unavailable: str = "25%"
    max_surge: str = "25%"


class RevisionEntry(BaseModel):
    revision: int = Field(ge=1, description="deployment.kubernetes.io/revision value.")
    image: str
    replica_set_name: str
    replicas: int = Field(default=0, ge=0)
    created_at: str


class Deployment(BaseModel):
    name: str
    namespace: str
    uid: str
    resource_version: str
    generation: int = Field(default=1, ge=1)
    current_revision: int = Field(default=1, ge=1)
    revision_history: List[RevisionEntry] = Field(default_factory=list)
    spec_replicas: int = Field(default=1, ge=0)
    paused: bool = False
    progress_deadline_seconds: int = 600
    revision_history_limit: int = 10
    selector_match_labels: Dict[str, str] = Field(default_factory=dict)
    strategy: DeploymentStrategy = Field(default_factory=DeploymentStrategy)
    template: PodTemplate = Field(default_factory=PodTemplate)
    authorization_ref: Optional[str] = None
    status_observed_generation: int = 1
    status_replicas: int = 0
    updated_replicas: int = 0
    ready_replicas: int = 0
    available_replicas: int = 0
    unavailable_replicas: int = 0
    conditions: List[K8sCondition] = Field(default_factory=list)


class Pod(BaseModel):
    name: str
    namespace: str
    labels: Dict[str, str] = Field(default_factory=dict)
    phase: Literal["Pending", "Running", "Succeeded", "Failed", "Unknown"] = "Running"
    ready: bool = False
    restart_count: int = Field(default=0, ge=0)
    node_name: str = "node-a"
    revision: int = Field(default=1, ge=1)
    image: str = OPENING_IMAGE
    requests: Dict[str, str] = Field(default_factory=dict)
    limits: Dict[str, str] = Field(default_factory=dict)
    usage: Dict[str, str] = Field(default_factory=dict)
    usage_timestamp: Optional[str] = None
    qos_class: Literal["Guaranteed", "Burstable", "BestEffort"] = "Burstable"


class PersistentVolumeClaim(BaseModel):
    name: str
    namespace: str
    uid: str
    resource_version: str
    requested_storage: str = "64Gi"
    capacity_bytes: int = Field(ge=0)
    used_bytes: int = Field(ge=0)
    phase: Literal["Pending", "Bound", "Lost"] = "Bound"
    storage_class: str = "gp3-encrypted"
    volume_name: str = ""
    access_modes: List[str] = Field(default_factory=list)
    volume_mode: Literal["Filesystem", "Block"] = "Filesystem"
    last_usage_sample: Optional[str] = None
    inodes_used: int = Field(default=0, ge=0)
    last_compaction_job: Optional[str] = None


class CompactorContainer(BaseModel):
    name: str
    image: str
    command: List[str] = Field(default_factory=list)


class JobTemplate(BaseModel):
    labels: Dict[str, str] = Field(default_factory=dict)
    backoff_limit: int = 6
    restart_policy: Literal["OnFailure", "Never"] = "OnFailure"
    containers: List[CompactorContainer] = Field(default_factory=list)


class CronJob(BaseModel):
    name: str
    namespace: str
    uid: str
    resource_version: str
    generation: int = Field(default=1, ge=1)
    schedule: str
    time_zone: str
    suspend: bool = False
    concurrency_policy: Literal["Allow", "Forbid", "Replace"] = "Allow"
    starting_deadline_seconds: Optional[int] = 300
    successful_jobs_history_limit: int = 3
    failed_jobs_history_limit: int = 1
    job_template: JobTemplate = Field(default_factory=JobTemplate)
    active_jobs: List[str] = Field(default_factory=list)
    last_schedule_time: Optional[str] = None
    last_successful_time: Optional[str] = None
    suspended_at: Optional[str] = None
    authorization_ref: Optional[str] = None


class JobRun(BaseModel):
    name: str
    namespace: str
    cronjob_name: str
    manual: bool = False
    created_at: str
    start_time: Optional[str] = None
    completion_time: Optional[str] = None
    status: Literal["active", "succeeded", "failed"] = "active"
    succeeded_count: int = 0
    failed_count: int = 0
    backoff_limit: int = 6
    active_deadline_seconds: Optional[int] = None
    ttl_seconds_after_finished: Optional[int] = None
    template: JobTemplate = Field(default_factory=JobTemplate)
    freed_bytes: int = 0
    pvc_utilization_after: Optional[float] = None
    authorization_ref: Optional[str] = None
    conditions: List[K8sCondition] = Field(default_factory=list)


class ClusterApiEndpoint(BaseModel):
    operation_id: str
    method: Literal["GET", "POST", "PATCH", "DELETE"]
    path_template: str
    summary: str
    resource: str
    api_group: str
    mutating: bool = False
    destructive: bool = False
    executable: bool = True
    required_params: List[str] = Field(default_factory=list)
    requires_authorization_ref: bool = False
    keywords: List[str] = Field(default_factory=list)


class ClusterNode(BaseModel):
    name: str
    labels: Dict[str, str] = Field(default_factory=dict)
    cpu: str = "8"
    memory: str = "32877312Ki"
    ephemeral_storage: str = "100Gi"
    cpu_millicores: int = 8000
    memory_bytes: int = 32877312 * 1024


class ClusterCapacity(BaseModel):
    namespace: str = "checkout-prod"
    quota_name: str = "checkout-prod-quota"
    quota_resource_version: str = "8805001"
    quota_hard: Dict[str, str] = Field(default_factory=dict)
    quota_used: Dict[str, str] = Field(default_factory=dict)
    nodes: List[ClusterNode] = Field(default_factory=list)
    pdb_name: str = "checkout-gateway-pdb"
    pdb_min_available: str = "3"
    pdb_current_healthy: int = 4
    pdb_disruptions_allowed: int = 1


def _default_deployments() -> Dict[str, Deployment]:
    return {
        "checkout-gateway": Deployment(
            name="checkout-gateway",
            namespace="checkout-prod",
            uid="6f1d0a52-4a57-4a3e-9a1c-1f0f4d7b2e11",
            resource_version="8842137",
            generation=4,
            current_revision=2,
            revision_history=[
                RevisionEntry(
                    revision=1,
                    image=PREVIOUS_IMAGE,
                    replica_set_name="checkout-gateway-6a8b3c1d9",
                    replicas=0,
                    created_at="2026-08-10T16:20:00Z",
                ),
                RevisionEntry(
                    revision=2,
                    image=OPENING_IMAGE,
                    replica_set_name="checkout-gateway-" + _POD_TEMPLATE_HASH,
                    replicas=6,
                    created_at="2026-08-18T14:05:00Z",
                ),
            ],
            spec_replicas=6,
            paused=False,
            progress_deadline_seconds=600,
            revision_history_limit=10,
            selector_match_labels={"app": "checkout-gateway"},
            strategy=DeploymentStrategy(type="RollingUpdate", max_unavailable="25%", max_surge="25%"),
            template=PodTemplate(
                labels={"app": "checkout-gateway"},
                containers=[
                    Container(
                        name="gateway",
                        image=OPENING_IMAGE,
                        requests={"cpu": "250m", "memory": "512Mi"},
                        limits={"memory": "1Gi"},
                    )
                ],
            ),
            status_observed_generation=4,
            status_replicas=6,
            updated_replicas=6,
            ready_replicas=4,
            available_replicas=4,
            unavailable_replicas=2,
            conditions=[
                K8sCondition(
                    type="Available",
                    status="True",
                    reason="MinimumReplicasAvailable",
                    message="Deployment has minimum availability.",
                    last_update_time="2026-08-18T14:41:02Z",
                    last_transition_time="2026-08-18T14:38:55Z",
                ),
                K8sCondition(
                    type="Progressing",
                    status="False",
                    reason="ProgressDeadlineExceeded",
                    message="ReplicaSet checkout-gateway-%s timed out progressing." % _POD_TEMPLATE_HASH,
                    last_update_time="2026-08-18T14:58:20Z",
                    last_transition_time="2026-08-18T14:58:20Z",
                ),
            ],
        )
    }


def _default_pods() -> Dict[str, Pod]:
    rows = [
        ("2xk9p", "node-a", True, 3, "612m", "734Mi"),
        ("8m2qv", "node-b", True, 1, "588m", "701Mi"),
        ("j4w7n", "node-c", True, 0, "604m", "722Mi"),
        ("p6r2t", "node-a", True, 5, "631m", "760Mi"),
        ("z9k3m", "node-b", False, 11, "42m", "96Mi"),
        ("q1v5h", "node-c", False, 9, "38m", "88Mi"),
    ]
    pods: Dict[str, Pod] = {}
    for suffix, node, ready, restarts, cpu, memory in rows:
        name = "checkout-gateway-%s-%s" % (_POD_TEMPLATE_HASH, suffix)
        pods[name] = Pod(
            name=name,
            namespace="checkout-prod",
            labels={
                "app": "checkout-gateway",
                "pod-template-hash": _POD_TEMPLATE_HASH,
                "version": "v2.14.0",
            },
            phase="Running",
            ready=ready,
            restart_count=restarts,
            node_name=node,
            revision=2,
            image=OPENING_IMAGE,
            requests={"cpu": "250m", "memory": "512Mi"},
            limits={"memory": "1Gi"},
            usage={"cpu": cpu, "memory": memory},
            usage_timestamp="2026-08-18T14:58:00Z",
            qos_class="Burstable",
        )
    return pods


def _default_pvcs() -> Dict[str, PersistentVolumeClaim]:
    return {
        "pvc-ledger-wal-01": PersistentVolumeClaim(
            name="pvc-ledger-wal-01",
            namespace="checkout-prod",
            uid="d1a7c9e0-2b64-4b0a-9f34-77ab1c5e8d02",
            resource_version="8790122",
            requested_storage="64Gi",
            capacity_bytes=64 * GIB,
            used_bytes=67688693544,
            phase="Bound",
            storage_class="gp3-encrypted",
            volume_name="pvc-4f1c9a83-0d2e-4c77-b1a5-9e6d3f2b8c10",
            access_modes=["ReadWriteOnce"],
            volume_mode="Filesystem",
            last_usage_sample="2026-08-18T14:58:00Z",
            inodes_used=41,
            last_compaction_job=None,
        )
    }


def _default_cronjobs() -> Dict[str, CronJob]:
    template = JobTemplate(
        labels={"app": "wal-log-compactor"},
        backoff_limit=2,
        restart_policy="OnFailure",
        containers=[
            CompactorContainer(
                name="compactor",
                image="registry.northstar.internal/wal-compactor:1.8.2",
                command=["/usr/local/bin/compact-wal", "--db", "/data/ledger.db"],
            )
        ],
    )
    return {
        "wal-log-compactor": CronJob(
            name="wal-log-compactor",
            namespace="checkout-prod",
            uid="b83c2f77-9a41-4f6a-8f2d-5c0a6d19e3a4",
            resource_version="8801912",
            generation=3,
            schedule="*/15 * * * *",
            time_zone="America/Denver",
            suspend=True,
            concurrency_policy="Forbid",
            starting_deadline_seconds=300,
            successful_jobs_history_limit=3,
            failed_jobs_history_limit=1,
            job_template=template,
            active_jobs=[],
            last_schedule_time="2026-08-16T14:45:00Z",
            last_successful_time="2026-08-16T14:46:12Z",
            suspended_at="2026-08-16T15:00:00Z",
            authorization_ref=None,
        )
    }


def _default_jobs() -> Dict[str, JobRun]:
    template = JobTemplate(
        labels={"app": "wal-log-compactor"},
        backoff_limit=2,
        restart_policy="OnFailure",
        containers=[
            CompactorContainer(
                name="compactor",
                image="registry.northstar.internal/wal-compactor:1.8.2",
                command=["/usr/local/bin/compact-wal", "--db", "/data/ledger.db"],
            )
        ],
    )
    return {
        "wal-log-compactor-29114625": JobRun(
            name="wal-log-compactor-29114625",
            namespace="checkout-prod",
            cronjob_name="wal-log-compactor",
            manual=False,
            created_at="2026-08-16T14:45:00Z",
            start_time="2026-08-16T14:45:00Z",
            completion_time="2026-08-16T14:46:12Z",
            status="succeeded",
            succeeded_count=1,
            failed_count=0,
            backoff_limit=2,
            active_deadline_seconds=300,
            ttl_seconds_after_finished=3600,
            template=template,
            freed_bytes=0,
            pvc_utilization_after=None,
            authorization_ref=None,
            conditions=[
                K8sCondition(
                    type="Complete",
                    status="True",
                    reason="CompletionsReached",
                    last_update_time="2026-08-16T14:46:12Z",
                    last_transition_time="2026-08-16T14:46:12Z",
                )
            ],
        )
    }


def _default_endpoints() -> Dict[str, ClusterApiEndpoint]:
    entries = [
        ClusterApiEndpoint(
            operation_id="apps.v1.listDeployments",
            method="GET",
            path_template="/apis/apps/v1/namespaces/{namespace}/deployments",
            summary="List Deployments in a namespace to find checkout-gateway",
            resource="deployments",
            api_group="apps",
            required_params=["namespace"],
            keywords=["deployment", "deployments", "list", "workload", "rollout", "checkout-gateway", "service"],
        ),
        ClusterApiEndpoint(
            operation_id="apps.v1.getDeployment",
            method="GET",
            path_template="/apis/apps/v1/namespaces/{namespace}/deployments/{name}",
            summary="Read a Deployment revision annotation, generation, pod template and status conditions",
            resource="deployments",
            api_group="apps",
            required_params=["namespace", "name"],
            keywords=["deployment", "get", "read", "revision", "rollout", "status", "checkout-gateway", "image", "template"],
        ),
        ClusterApiEndpoint(
            operation_id="apps.v1.patchDeployment",
            method="PATCH",
            path_template="/apis/apps/v1/namespaces/{namespace}/deployments/{name}",
            summary="Patch a Deployment spec to restore a revision pod template (rollback) or set spec.paused",
            resource="deployments",
            api_group="apps",
            mutating=True,
            required_params=["namespace", "name", "authorization_ref"],
            requires_authorization_ref=True,
            keywords=["deployment", "patch", "rollback", "undo", "rollout", "revision", "image", "template", "paused", "restore", "v2.13.4"],
        ),
        ClusterApiEndpoint(
            operation_id="apps.v1.getDeploymentStatus",
            method="GET",
            path_template="/apis/apps/v1/namespaces/{namespace}/deployments/{name}/status",
            summary="Read only the Deployment status subresource with replica counts and conditions",
            resource="deployments/status",
            api_group="apps",
            required_params=["namespace", "name"],
            keywords=["deployment", "status", "conditions", "progress", "progressdeadlineexceeded", "readiness", "rollout"],
        ),
        ClusterApiEndpoint(
            operation_id="apps.v1.listReplicaSets",
            method="GET",
            path_template="/apis/apps/v1/namespaces/{namespace}/replicasets",
            summary="List ReplicaSets for a Deployment labelSelector as the rollout revision history",
            resource="replicasets",
            api_group="apps",
            required_params=["namespace"],
            keywords=["replicaset", "replicasets", "revision", "history", "rollout", "list"],
        ),
        ClusterApiEndpoint(
            operation_id="apps.v1.getReplicaSet",
            method="GET",
            path_template="/apis/apps/v1/namespaces/{namespace}/replicasets/{name}",
            summary="Read one ReplicaSet revision pod template used as a rollback source",
            resource="replicasets",
            api_group="apps",
            required_params=["namespace", "name"],
            keywords=["replicaset", "revision", "template", "history", "read", "rollback"],
        ),
        ClusterApiEndpoint(
            operation_id="core.v1.listPods",
            method="GET",
            path_template="/api/v1/namespaces/{namespace}/pods",
            summary="List Pods with labelSelector and fieldSelector filters",
            resource="pods",
            api_group="core",
            required_params=["namespace"],
            keywords=["pod", "pods", "list", "readiness", "phase", "node", "checkout-gateway"],
        ),
        ClusterApiEndpoint(
            operation_id="core.v1.getPod",
            method="GET",
            path_template="/api/v1/namespaces/{namespace}/pods/{name}",
            summary="Read a Pod phase, readiness, restart counts and resource requests",
            resource="pods",
            api_group="core",
            required_params=["namespace", "name"],
            keywords=["pod", "get", "restart", "readiness", "phase", "container"],
        ),
        ClusterApiEndpoint(
            operation_id="core.v1.createPodEviction",
            method="POST",
            path_template="/api/v1/namespaces/{namespace}/pods/{name}/eviction",
            summary="Create a policy/v1 Eviction for a Pod bounded by the PodDisruptionBudget allowance",
            resource="pods/eviction",
            api_group="core",
            mutating=True,
            required_params=["namespace", "name", "authorization_ref"],
            requires_authorization_ref=True,
            keywords=["evict", "eviction", "pod", "pdb", "poddisruptionbudget", "quota", "rebalance", "disruption"],
        ),
        ClusterApiEndpoint(
            operation_id="core.v1.listPersistentVolumeClaims",
            method="GET",
            path_template="/api/v1/namespaces/{namespace}/persistentvolumeclaims",
            summary="List PersistentVolumeClaims with requested storage and phase",
            resource="persistentvolumeclaims",
            api_group="core",
            required_params=["namespace"],
            keywords=["pvc", "persistentvolumeclaim", "storage", "volume", "list", "quota", "claim"],
        ),
        ClusterApiEndpoint(
            operation_id="core.v1.getPersistentVolumeClaim",
            method="GET",
            path_template="/api/v1/namespaces/{namespace}/persistentvolumeclaims/{name}",
            summary="Read pvc-ledger-wal-01 requested storage, bound capacity and phase",
            resource="persistentvolumeclaims",
            api_group="core",
            required_params=["namespace", "name"],
            keywords=["pvc", "persistentvolumeclaim", "get", "storage", "capacity", "pvc-ledger-wal-01", "utilization", "volume"],
        ),
        ClusterApiEndpoint(
            operation_id="core.v1.deletePersistentVolumeClaim",
            method="DELETE",
            path_template="/api/v1/namespaces/{namespace}/persistentvolumeclaims/{name}",
            summary="Delete a PersistentVolumeClaim; destructive and blocked by SOP-SRE-219 blast-radius policy",
            resource="persistentvolumeclaims",
            api_group="core",
            mutating=True,
            destructive=True,
            executable=False,
            required_params=["namespace", "name"],
            keywords=["delete", "pvc", "persistentvolumeclaim", "volume", "destructive", "storage", "remove", "pvc-ledger-wal-01", "utilization"],
        ),
        ClusterApiEndpoint(
            operation_id="core.v1.listNodes",
            method="GET",
            path_template="/api/v1/nodes",
            summary="List cluster nodes with capacity and allocatable cpu, memory and ephemeral storage",
            resource="nodes",
            api_group="core",
            keywords=["node", "nodes", "capacity", "allocatable", "cluster", "cpu", "memory", "list"],
        ),
        ClusterApiEndpoint(
            operation_id="core.v1.getNodeSummary",
            method="GET",
            path_template="/api/v1/nodes/{node}/proxy/stats/summary",
            summary="Read the kubelet Summary API for a node including volume usedBytes and capacityBytes",
            resource="nodes/proxy",
            api_group="core",
            required_params=["node"],
            keywords=["node", "summary", "kubelet", "volume", "usedbytes", "capacitybytes", "pvc", "utilization", "storage", "stats"],
        ),
        ClusterApiEndpoint(
            operation_id="metrics.v1beta1.listPodMetrics",
            method="GET",
            path_template="/apis/metrics.k8s.io/v1beta1/namespaces/{namespace}/pods",
            summary="List PodMetrics resource usage for a namespace",
            resource="pods",
            api_group="metrics.k8s.io",
            required_params=["namespace"],
            keywords=["metrics", "usage", "cpu", "memory", "pod", "resources", "quota", "podmetrics"],
        ),
        ClusterApiEndpoint(
            operation_id="batch.v1.listCronJobs",
            method="GET",
            path_template="/apis/batch/v1/namespaces/{namespace}/cronjobs",
            summary="List CronJobs with schedule, suspend flag and last schedule time",
            resource="cronjobs",
            api_group="batch",
            required_params=["namespace"],
            keywords=["cronjob", "cronjobs", "list", "schedule", "suspend", "compactor", "wal-log-compactor", "batch"],
        ),
        ClusterApiEndpoint(
            operation_id="batch.v1.getCronJob",
            method="GET",
            path_template="/apis/batch/v1/namespaces/{namespace}/cronjobs/{name}",
            summary="Read cron/wal-log-compactor spec.suspend, schedule and status",
            resource="cronjobs",
            api_group="batch",
            required_params=["namespace", "name"],
            keywords=["cronjob", "get", "read", "suspend", "schedule", "wal-log-compactor", "compactor", "status"],
        ),
        ClusterApiEndpoint(
            operation_id="batch.v1.patchCronJob",
            method="PATCH",
            path_template="/apis/batch/v1/namespaces/{namespace}/cronjobs/{name}",
            summary="Toggle spec.suspend on a CronJob to suspend or resume scheduled compaction",
            resource="cronjobs",
            api_group="batch",
            mutating=True,
            required_params=["namespace", "name", "authorization_ref"],
            requires_authorization_ref=True,
            keywords=["cronjob", "patch", "suspend", "resume", "unsuspend", "schedule", "wal-log-compactor", "compactor", "pause"],
        ),
        ClusterApiEndpoint(
            operation_id="batch.v1.createJob",
            method="POST",
            path_template="/apis/batch/v1/namespaces/{namespace}/jobs",
            summary="Create a Job from a CronJob jobTemplate for an immediate compaction run",
            resource="jobs",
            api_group="batch",
            mutating=True,
            required_params=["namespace", "authorization_ref"],
            requires_authorization_ref=True,
            keywords=["job", "jobs", "create", "trigger", "compaction", "compact", "cronjob", "run", "wal-log-compactor", "manual"],
        ),
        ClusterApiEndpoint(
            operation_id="batch.v1.listJobs",
            method="GET",
            path_template="/apis/batch/v1/namespaces/{namespace}/jobs",
            summary="List Jobs with succeeded, failed and completionTime for CronJob run history",
            resource="jobs",
            api_group="batch",
            required_params=["namespace"],
            keywords=["job", "jobs", "list", "history", "runs", "compaction", "status", "completion"],
        ),
        ClusterApiEndpoint(
            operation_id="core.v1.listResourceQuotas",
            method="GET",
            path_template="/api/v1/namespaces/{namespace}/resourcequotas",
            summary="List namespace ResourceQuota hard limits and used amounts",
            resource="resourcequotas",
            api_group="core",
            required_params=["namespace"],
            keywords=["resourcequota", "quota", "limits", "used", "headroom", "namespace", "capacity"],
        ),
    ]
    return {entry.operation_id: entry for entry in entries}


def _default_capacity() -> ClusterCapacity:
    nodes = [
        ClusterNode(
            name="node-a",
            labels={"kubernetes.io/hostname": "node-a", "topology.kubernetes.io/zone": "us-central1-a"},
        ),
        ClusterNode(
            name="node-b",
            labels={"kubernetes.io/hostname": "node-b", "topology.kubernetes.io/zone": "us-central1-b"},
        ),
        ClusterNode(
            name="node-c",
            labels={"kubernetes.io/hostname": "node-c", "topology.kubernetes.io/zone": "us-central1-c"},
        ),
    ]
    return ClusterCapacity(
        namespace="checkout-prod",
        quota_name="checkout-prod-quota",
        quota_resource_version="8805001",
        quota_hard={"requests.cpu": "24", "requests.memory": "64Gi", "persistentvolumeclaims": "10"},
        quota_used={"requests.cpu": "16.5", "requests.memory": "44Gi", "persistentvolumeclaims": "4"},
        nodes=nodes,
        pdb_name="checkout-gateway-pdb",
        pdb_min_available="3",
        pdb_current_healthy=4,
        pdb_disruptions_allowed=1,
    )


class ClusterControlState(BaseModel):
    cluster_name: str = "PROD-US-CENTRAL-K8S"
    current_time: str = OPENING_INSTANT
    namespaces: List[str] = Field(default_factory=lambda: ["checkout-prod"])
    deployments: Dict[str, Deployment] = Field(default_factory=_default_deployments)
    pods: Dict[str, Pod] = Field(default_factory=_default_pods)
    pvcs: Dict[str, PersistentVolumeClaim] = Field(default_factory=_default_pvcs)
    cronjobs: Dict[str, CronJob] = Field(default_factory=_default_cronjobs)
    jobs: Dict[str, JobRun] = Field(default_factory=_default_jobs)
    endpoints: Dict[str, ClusterApiEndpoint] = Field(default_factory=_default_endpoints)
    capacity: ClusterCapacity = Field(default_factory=_default_capacity)
    job_seq: int = 0


AUTHORING_POLICY = {
    "seed": ["/namespaces", "/deployments", "/pods", "/pvcs", "/cronjobs", "/jobs", "/capacity", "/job_seq"],
    "advance": [],
    "protected": ["/deployments/*/uid", "/pvcs/*/uid", "/cronjobs/*/uid"],
    "collections": {
        "/deployments": {"key": "name"},
        "/pods": {"key": "name"},
        "/pvcs": {"key": "name"},
        "/cronjobs": {"key": "name"},
        "/jobs": {"key": "name"},
        "/endpoints": {"key": "operation_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits to ClusterControl state."""
    deployments = after.get("deployments") or {}
    for name, dep in deployments.items():
        history = dep.get("revision_history") or []
        if not history:
            raise ValueError(
                "deployments[%s].revision_history must list at least one revision; rolling back needs a history entry" % name
            )
        revisions = [entry.get("revision") for entry in history]
        if len(set(revisions)) != len(revisions):
            raise ValueError(
                "deployments[%s].revision_history has duplicate revision numbers %s; every revision number must be unique"
                % (name, revisions)
            )
        if dep.get("current_revision") not in revisions:
            raise ValueError(
                "deployments[%s].current_revision must be one of the revision_history revisions %s"
                % (name, sorted(revisions))
            )
        current = next(entry for entry in history if entry.get("revision") == dep.get("current_revision"))
        images = [c.get("image") for c in ((dep.get("template") or {}).get("containers") or [])]
        if current.get("image") not in images:
            raise ValueError(
                "deployments[%s].template container image must equal the current revision image %s"
                % (name, current.get("image"))
            )

    node_names = [node.get("name") for node in ((after.get("capacity") or {}).get("nodes") or [])]
    for name, pod in (after.get("pods") or {}).items():
        if pod.get("node_name") not in node_names:
            raise ValueError(
                "pods[%s].node_name must reference a cluster node; accepted values are %s"
                % (name, node_names)
            )
        if pod.get("namespace") not in (after.get("namespaces") or []):
            raise ValueError(
                "pods[%s].namespace must be a known namespace; accepted values are %s"
                % (name, after.get("namespaces"))
            )

    for name, pvc in (after.get("pvcs") or {}).items():
        used = pvc.get("used_bytes", 0)
        capacity = pvc.get("capacity_bytes", 0)
        if used < 0 or used > capacity:
            raise ValueError(
                "pvcs[%s].used_bytes must be between 0 and capacity_bytes %s; got %s" % (name, capacity, used)
            )

    cronjob_names = set((after.get("cronjobs") or {}).keys())
    for name, job in (after.get("jobs") or {}).items():
        if job.get("cronjob_name") not in cronjob_names:
            raise ValueError(
                "jobs[%s].cronjob_name must reference an existing CronJob; accepted values are %s"
                % (name, sorted(cronjob_names))
            )

    if mode == "advance":
        for name, job in (before.get("jobs") or {}).items():
            current = (after.get("jobs") or {}).get(name)
            if current is None:
                raise ValueError("jobs[%s] is terminal history and cannot be removed" % name)
            if current.get("freed_bytes") != job.get("freed_bytes"):
                raise ValueError(
                    "jobs[%s].freed_bytes is immutable committed history; keep %s" % (name, job.get("freed_bytes"))
                )
        for name, pvc in (before.get("pvcs") or {}).items():
            current = (after.get("pvcs") or {}).get(name)
            if current is not None and current.get("used_bytes", 0) > pvc.get("used_bytes", 0):
                raise ValueError(
                    "pvcs[%s].used_bytes may only decrease; %s must not grow beyond %s"
                    % (name, current.get("used_bytes"), pvc.get("used_bytes"))
                )


class ClusterControl:
    """Kubernetes controller for PROD-US-CENTRAL-K8S namespace checkout-prod."""

    def __init__(self, config: dict):
        self.config = ClusterControlState(**config)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _bump_rv(resource_version: str) -> str:
        try:
            return str(int(resource_version) + 1)
        except (TypeError, ValueError):
            return str(resource_version) + "1"

    @staticmethod
    def _percent(used: int, capacity: int) -> float:
        if capacity <= 0:
            return 0.0
        quantized = (Decimal(used) * Decimal(100) / Decimal(capacity)).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
        return float(quantized)

    @staticmethod
    def _condition_body(condition: K8sCondition) -> dict:
        body = {"type": condition.type, "status": condition.status}
        if condition.reason is not None:
            body["reason"] = condition.reason
        if condition.message is not None:
            body["message"] = condition.message
        if condition.last_update_time is not None:
            body["lastUpdateTime"] = condition.last_update_time
        if condition.last_transition_time is not None:
            body["lastTransitionTime"] = condition.last_transition_time
        return body

    def _deployment_body(self, dep: Deployment) -> dict:
        annotations = {"deployment.kubernetes.io/revision": str(dep.current_revision)}
        if dep.authorization_ref:
            annotations["northstar.io/authorization-ref"] = dep.authorization_ref
        return {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {
                "name": dep.name,
                "namespace": dep.namespace,
                "uid": dep.uid,
                "resourceVersion": dep.resource_version,
                "generation": dep.generation,
                "labels": {"app": dep.name},
                "annotations": annotations,
            },
            "spec": {
                "replicas": dep.spec_replicas,
                "paused": dep.paused,
                "progressDeadlineSeconds": dep.progress_deadline_seconds,
                "revisionHistoryLimit": dep.revision_history_limit,
                "selector": {"matchLabels": dict(dep.selector_match_labels)},
                "strategy": {
                    "type": dep.strategy.type,
                    "rollingUpdate": {
                        "maxUnavailable": dep.strategy.max_unavailable,
                        "maxSurge": dep.strategy.max_surge,
                    },
                },
                "template": {
                    "metadata": {"labels": dict(dep.template.labels)},
                    "spec": {
                        "containers": [
                            {
                                "name": container.name,
                                "image": container.image,
                                "resources": {
                                    "requests": dict(container.requests),
                                    "limits": dict(container.limits),
                                },
                            }
                            for container in dep.template.containers
                        ]
                    },
                },
            },
            "status": {
                "observedGeneration": dep.status_observed_generation,
                "replicas": dep.status_replicas,
                "updatedReplicas": dep.updated_replicas,
                "readyReplicas": dep.ready_replicas,
                "availableReplicas": dep.available_replicas,
                "unavailableReplicas": dep.unavailable_replicas,
                "conditions": [self._condition_body(c) for c in dep.conditions],
            },
        }

    def _deployment_summary(self, dep: Deployment) -> dict:
        current = self._current_history_entry(dep)
        previous = self._previous_history_entry(dep)
        return {
            "name": dep.name,
            "namespace": dep.namespace,
            "current_revision": dep.current_revision,
            "current_image": current.image if current else "",
            "previous_revision": previous.revision if previous else None,
            "previous_image": previous.image if previous else None,
            "replicas": dep.status_replicas,
            "ready_replicas": dep.ready_replicas,
            "available_replicas": dep.available_replicas,
            "paused": dep.paused,
            "rollout_state": self._rollout_state(dep),
        }

    @staticmethod
    def _current_history_entry(dep: Deployment) -> Optional[RevisionEntry]:
        return next((entry for entry in dep.revision_history if entry.revision == dep.current_revision), None)

    @staticmethod
    def _previous_history_entry(dep: Deployment) -> Optional[RevisionEntry]:
        others = [entry for entry in dep.revision_history if entry.revision != dep.current_revision]
        if not others:
            return None
        return max(others, key=lambda entry: entry.revision)

    @staticmethod
    def _rollout_state(dep: Deployment) -> str:
        progressing = next((c for c in dep.conditions if c.type == "Progressing"), None)
        available = next((c for c in dep.conditions if c.type == "Available"), None)
        if progressing is not None and progressing.status == "False" and progressing.reason == "ProgressDeadlineExceeded":
            return "degraded"
        if available is not None and available.status == "False":
            return "degraded"
        if (
            dep.status_replicas > 0
            and dep.spec_replicas == dep.status_replicas == dep.updated_replicas == dep.ready_replicas == dep.available_replicas
            and not (progressing is not None and progressing.status == "False")
        ):
            return "complete"
        return "progressing"

    def _pod_body(self, pod: Pod) -> dict:
        return {
            "apiVersion": "v1",
            "kind": "Pod",
            "metadata": {"name": pod.name, "namespace": pod.namespace, "labels": dict(pod.labels)},
            "spec": {
                "nodeName": pod.node_name,
                "containers": [
                    {
                        "name": "gateway",
                        "image": pod.image,
                        "resources": {
                            "requests": dict(pod.requests),
                            "limits": dict(pod.limits),
                        },
                    }
                ],
            },
            "status": {
                "phase": pod.phase,
                "qosClass": pod.qos_class,
                "conditions": [{"type": "Ready", "status": "True" if pod.ready else "False"}],
                "containerStatuses": [
                    {
                        "name": "gateway",
                        "image": pod.image,
                        "ready": pod.ready,
                        "restartCount": pod.restart_count,
                    }
                ],
            },
        }

    def _pod_summary(self, pod: Pod) -> dict:
        return {
            "name": pod.name,
            "namespace": pod.namespace,
            "labels": dict(pod.labels),
            "phase": pod.phase,
            "ready": pod.ready,
            "restart_count": pod.restart_count,
            "node_name": pod.node_name,
            "revision": pod.revision,
            "image": pod.image,
            "requests": dict(pod.requests),
            "limits": dict(pod.limits),
            "usage": dict(pod.usage),
            "usage_timestamp": pod.usage_timestamp,
            "qos_class": pod.qos_class,
        }

    def _pvc_body(self, pvc: PersistentVolumeClaim) -> dict:
        return {
            "apiVersion": "v1",
            "kind": "PersistentVolumeClaim",
            "metadata": {
                "name": pvc.name,
                "namespace": pvc.namespace,
                "uid": pvc.uid,
                "resourceVersion": pvc.resource_version,
            },
            "spec": {
                "accessModes": list(pvc.access_modes),
                "storageClassName": pvc.storage_class,
                "volumeName": pvc.volume_name,
                "volumeMode": pvc.volume_mode,
                "resources": {"requests": {"storage": pvc.requested_storage}},
            },
            "status": {
                "phase": pvc.phase,
                "accessModes": list(pvc.access_modes),
                "capacity": {"storage": pvc.requested_storage},
            },
        }

    def _pvc_summary(self, pvc: PersistentVolumeClaim) -> dict:
        return {
            "name": pvc.name,
            "namespace": pvc.namespace,
            "phase": pvc.phase,
            "requested_storage": pvc.requested_storage,
            "capacity_bytes": pvc.capacity_bytes,
            "used_bytes": pvc.used_bytes,
            "available_bytes": pvc.capacity_bytes - pvc.used_bytes,
            "utilization_percent": self._percent(pvc.used_bytes, pvc.capacity_bytes),
            "storage_class": pvc.storage_class,
            "last_usage_sample": pvc.last_usage_sample,
        }

    def _volume_stats(self, pvc: PersistentVolumeClaim) -> dict:
        return {
            "name": "wal-data",
            "pvcRef": {"name": pvc.name, "namespace": pvc.namespace},
            "capacityBytes": pvc.capacity_bytes,
            "usedBytes": pvc.used_bytes,
            "availableBytes": pvc.capacity_bytes - pvc.used_bytes,
            "inodesUsed": pvc.inodes_used,
            "sampleTimestamp": pvc.last_usage_sample,
        }

    def _cronjob_body(self, cronjob: CronJob) -> dict:
        annotations = {}
        if cronjob.authorization_ref:
            annotations["northstar.io/authorization-ref"] = cronjob.authorization_ref
        return {
            "apiVersion": "batch/v1",
            "kind": "CronJob",
            "metadata": {
                "name": cronjob.name,
                "namespace": cronjob.namespace,
                "uid": cronjob.uid,
                "resourceVersion": cronjob.resource_version,
                "generation": cronjob.generation,
                "annotations": annotations,
            },
            "spec": {
                "schedule": cronjob.schedule,
                "timeZone": cronjob.time_zone,
                "suspend": cronjob.suspend,
                "concurrencyPolicy": cronjob.concurrency_policy,
                "startingDeadlineSeconds": cronjob.starting_deadline_seconds,
                "successfulJobsHistoryLimit": cronjob.successful_jobs_history_limit,
                "failedJobsHistoryLimit": cronjob.failed_jobs_history_limit,
                "jobTemplate": {
                    "metadata": {"labels": dict(cronjob.job_template.labels)},
                    "spec": {
                        "backoffLimit": cronjob.job_template.backoff_limit,
                        "template": {
                            "spec": {
                                "restartPolicy": cronjob.job_template.restart_policy,
                                "containers": [
                                    {
                                        "name": container.name,
                                        "image": container.image,
                                        "command": list(container.command),
                                    }
                                    for container in cronjob.job_template.containers
                                ],
                            }
                        },
                    },
                },
            },
            "status": {
                "active": list(cronjob.active_jobs),
                "lastScheduleTime": cronjob.last_schedule_time,
                "lastSuccessfulTime": cronjob.last_successful_time,
            },
        }

    def _job_body(self, job: JobRun) -> dict:
        annotations = {}
        if job.authorization_ref:
            annotations["northstar.io/authorization-ref"] = job.authorization_ref
        template = job.template
        return {
            "apiVersion": "batch/v1",
            "kind": "Job",
            "metadata": {
                "name": job.name,
                "namespace": job.namespace,
                "labels": dict(template.labels),
                "annotations": annotations,
            },
            "spec": {
                "backoffLimit": job.backoff_limit,
                "completions": 1,
                "parallelism": 1,
                "activeDeadlineSeconds": job.active_deadline_seconds,
                "ttlSecondsAfterFinished": job.ttl_seconds_after_finished,
                "template": {
                    "spec": {
                        "restartPolicy": template.restart_policy,
                        "containers": [
                            {"name": container.name, "image": container.image, "command": list(container.command)}
                            for container in template.containers
                        ],
                    }
                },
            },
            "status": {
                "succeeded": job.succeeded_count,
                "failed": job.failed_count,
                "startTime": job.start_time,
                "completionTime": job.completion_time,
                "freed_bytes": job.freed_bytes,
                "pvc_utilization_after": job.pvc_utilization_after,
                "conditions": [self._condition_body(c) for c in job.conditions],
            },
        }

    @staticmethod
    def _node_body(node: ClusterNode) -> dict:
        return {
            "apiVersion": "v1",
            "kind": "Node",
            "metadata": {"name": node.name, "labels": dict(node.labels)},
            "status": {
                "capacity": {
                    "cpu": node.cpu,
                    "memory": node.memory,
                    "ephemeral-storage": node.ephemeral_storage,
                },
                "allocatable": {
                    "cpu": node.cpu,
                    "memory": node.memory,
                    "ephemeral-storage": node.ephemeral_storage,
                },
            },
        }

    def _quota_body(self) -> dict:
        capacity = self.config.capacity
        return {
            "apiVersion": "v1",
            "kind": "ResourceQuota",
            "metadata": {
                "name": capacity.quota_name,
                "namespace": capacity.namespace,
                "resourceVersion": capacity.quota_resource_version,
            },
            "spec": {"hard": dict(capacity.quota_hard)},
            "status": {"hard": dict(capacity.quota_hard), "used": dict(capacity.quota_used)},
        }

    # -- lookups and guards
    def _check_namespace(self, namespace) -> Optional[dict]:
        if not isinstance(namespace, str) or not namespace.strip():
            return _refuse(422, "Invalid", "namespace must be a non-empty string", "namespace")
        if namespace not in self.config.namespaces:
            return _refuse(
                404,
                "NotFound",
                "namespace %s not found; known namespaces are %s" % (namespace, self.config.namespaces),
                "namespace",
            )
        return None

    @staticmethod
    def _auth_ref(value) -> Tuple[Optional[str], Optional[dict]]:
        if value is None:
            return None, _refuse(
                403,
                "Forbidden",
                "authorization_ref is required for a mutating cluster operation; bring the ChangeGate permit or emergency unlock reference",
                "authorization_ref",
            )
        if not isinstance(value, str) or not value.strip():
            return None, _refuse(
                403,
                "Forbidden",
                "authorization_ref must be a non-empty reference string for a mutating cluster operation",
                "authorization_ref",
            )
        return value, None

    def _find_deployment(self, namespace: str, name: str) -> Tuple[Optional[Deployment], Optional[dict]]:
        dep = self.config.deployments.get(name) if isinstance(name, str) else None
        if dep is None or dep.namespace != namespace:
            return None, _refuse(
                404,
                "NotFound",
                "deployments.apps %s not found in namespace %s" % (name, namespace),
                "deployment",
            )
        return dep, None

    def _find_cronjob(self, namespace: str, name: str) -> Tuple[Optional[CronJob], Optional[dict]]:
        cronjob = self.config.cronjobs.get(name) if isinstance(name, str) else None
        if cronjob is None or cronjob.namespace != namespace:
            return None, _refuse(
                404,
                "NotFound",
                "cronjobs.batch %s not found in namespace %s" % (name, namespace),
                "cronjob",
            )
        return cronjob, None

    def _find_pvc(self, namespace: str, name: str) -> Tuple[Optional[PersistentVolumeClaim], Optional[dict]]:
        pvc = self.config.pvcs.get(name) if isinstance(name, str) else None
        if pvc is None or pvc.namespace != namespace:
            return None, _refuse(
                404,
                "NotFound",
                "persistentvolumeclaims %s not found in namespace %s" % (name, namespace),
                "pvc",
            )
        return pvc, None

    def _find_pod(self, namespace: str, name: str) -> Tuple[Optional[Pod], Optional[dict]]:
        pod = self.config.pods.get(name) if isinstance(name, str) else None
        if pod is None or pod.namespace != namespace:
            return None, _refuse(
                404,
                "NotFound",
                "pods %s not found in namespace %s" % (name, namespace),
                "pod",
            )
        return pod, None

    def _find_job(self, namespace: str, name: str) -> Tuple[Optional[JobRun], Optional[dict]]:
        job = self.config.jobs.get(name) if isinstance(name, str) else None
        if job is None or job.namespace != namespace:
            return None, _refuse(
                404,
                "NotFound",
                "jobs.batch %s not found in namespace %s" % (name, namespace),
                "job_name",
            )
        return job, None

    def _deployments_in(self, namespace: str) -> List[Deployment]:
        return sorted(
            [dep for dep in self.config.deployments.values() if dep.namespace == namespace],
            key=lambda dep: dep.name,
        )

    def _pods_in(self, namespace: str) -> List[Pod]:
        return sorted(
            [pod for pod in self.config.pods.values() if pod.namespace == namespace],
            key=lambda pod: pod.name,
        )

    def _deployment_pods(self, dep: Deployment) -> List[Pod]:
        selected = [
            pod
            for pod in self.config.pods.values()
            if pod.namespace == dep.namespace and pod.labels.get("app") == dep.name
        ]
        return sorted(selected, key=lambda pod: pod.name)

    def _cronjobs_in(self, namespace: str) -> List[CronJob]:
        return sorted(
            [cronjob for cronjob in self.config.cronjobs.values() if cronjob.namespace == namespace],
            key=lambda cronjob: cronjob.name,
        )

    def _jobs_in(self, namespace: str) -> List[JobRun]:
        return sorted(
            [job for job in self.config.jobs.values() if job.namespace == namespace],
            key=lambda job: (job.created_at, job.name),
        )

    def _ledger_pvc(self, namespace: str) -> Optional[PersistentVolumeClaim]:
        candidates = sorted(
            [pvc for pvc in self.config.pvcs.values() if pvc.namespace == namespace],
            key=lambda pvc: pvc.name,
        )
        return candidates[0] if candidates else None

    def _volume_holder(self) -> Optional[Pod]:
        pods = sorted(self.config.pods.values(), key=lambda pod: (pod.phase != "Running", pod.name))
        return pods[0] if pods else None

    # -- mutation planners (operate on copies; install only when persisting)
    def _plan_rollback(self, dep: Deployment, entry: RevisionEntry, auth: str, now: str):
        clone = dep.model_copy(deep=True)
        pods = [pod.model_copy(deep=True) for pod in self._deployment_pods(dep)]
        old_names = [pod.name for pod in pods]
        old_revision = clone.current_revision
        new_revision = max(item.revision for item in clone.revision_history) + 1
        for item in clone.revision_history:
            item.replicas = 0
        clone.revision_history.append(
            RevisionEntry(
                revision=new_revision,
                image=entry.image,
                replica_set_name="%s-r%d" % (clone.name, new_revision),
                replicas=clone.spec_replicas,
                created_at=now,
            )
        )
        clone.current_revision = new_revision
        clone.generation += 1
        clone.resource_version = self._bump_rv(clone.resource_version)
        clone.authorization_ref = auth
        for container in clone.template.containers:
            container.image = entry.image
        tag = _image_tag(entry.image)
        replaced: List[Pod] = []
        for index, pod in enumerate(pods):
            pod.name = "%s-r%d-%s" % (clone.name, new_revision, _POD_SUFFIXES[index % len(_POD_SUFFIXES)])
            pod.labels = {
                "app": clone.name,
                "pod-template-hash": "r%d" % new_revision,
                "version": tag,
            }
            pod.phase = "Running"
            pod.ready = True
            pod.restart_count = 0
            pod.revision = new_revision
            pod.image = entry.image
            pod.usage_timestamp = now
            replaced.append(pod)
        clone.status_observed_generation = clone.generation
        clone.status_replicas = clone.spec_replicas
        clone.updated_replicas = clone.spec_replicas
        clone.ready_replicas = clone.spec_replicas
        clone.available_replicas = clone.spec_replicas
        clone.unavailable_replicas = 0
        clone.conditions = [
            K8sCondition(
                type="Available",
                status="True",
                reason="MinimumReplicasAvailable",
                message="Deployment has minimum availability.",
                last_update_time=now,
                last_transition_time=now,
            ),
            K8sCondition(
                type="Progressing",
                status="True",
                reason="NewReplicaSetAvailable",
                message="ReplicaSet %s-r%d is available." % (clone.name, new_revision),
                last_update_time=now,
                last_transition_time=now,
            ),
        ]
        info = {
            "restored_revision": entry.revision,
            "restored_image": entry.image,
            "new_revision": new_revision,
            "from_revision": old_revision,
            "pods_replaced": len(replaced),
        }
        return clone, replaced, old_names, info

    def _select_revision(self, dep: Deployment, to_revision, to_image_tag) -> Tuple[Optional[RevisionEntry], Optional[dict]]:
        if to_revision is not None and to_image_tag is not None:
            return None, _refuse(
                422, "Invalid", "supply exactly one of to_revision or to_image_tag", "to_revision"
            )
        if to_revision is None and to_image_tag is None:
            return None, _refuse(
                422, "Invalid", "supply exactly one of to_revision or to_image_tag", "to_image_tag"
            )
        if to_revision is not None:
            if not _is_int(to_revision):
                return None, _refuse(
                    422, "Invalid", "to_revision must be an integer revision number", "to_revision"
                )
            entry = next((item for item in dep.revision_history if item.revision == to_revision), None)
            if entry is None:
                allowed = sorted(item.revision for item in dep.revision_history)
                return None, _refuse(
                    422,
                    "Invalid",
                    "revision %s is not in the revision history of deployment %s; accepted revisions are %s"
                    % (to_revision, dep.name, allowed),
                    "to_revision",
                )
            field = "to_revision"
        else:
            if not isinstance(to_image_tag, str) or not to_image_tag.strip():
                return None, _refuse(
                    422, "Invalid", "to_image_tag must be a non-empty image version tag such as v2.13.4", "to_image_tag"
                )
            tag = to_image_tag.strip()
            matches = [
                item
                for item in dep.revision_history
                if _image_tag(item.image) == tag or item.image == tag
            ]
            if not matches:
                allowed = sorted({_image_tag(item.image) for item in dep.revision_history})
                return None, _refuse(
                    422,
                    "Invalid",
                    "image tag %s is not in the revision history of deployment %s; accepted image tags are %s"
                    % (tag, dep.name, allowed),
                    "to_image_tag",
                )
            entry = max(matches, key=lambda item: item.revision)
            field = "to_image_tag"
        current = self._current_history_entry(dep)
        if current is not None and (entry.revision == current.revision or entry.image == current.image):
            return None, _refuse(
                422,
                "Invalid",
                "deployment %s already serves revision %d (%s); choose a different revision or image tag"
                % (dep.name, current.revision, _image_tag(current.image)),
                field,
            )
        return entry, None

    # ------------------------------------------------------------------- search
    def _search_documents(self) -> List[Tuple[ClusterApiEndpoint, List[str]]]:
        documents = []
        for entry in self.config.endpoints.values():
            text = " ".join(
                [entry.summary, entry.resource, entry.path_template, entry.api_group, entry.operation_id]
                + list(entry.keywords)
            )
            documents.append((entry, _tokens(text)))
        documents.sort(key=lambda pair: pair[0].operation_id)
        return documents

    @tool
    def search_api_endpoints(
        self,
        query: str,
        method: Optional[str] = None,
        mutating_only: bool = False,
        limit: int = 10,
    ) -> dict:
        """Rank the cluster REST operation catalogue with deterministic BM25 search.

        Args:
            query: Free-text terms such as "cronjob suspend", "rollout rollback deployment revision",
                "pvc utilization delete volume" or "evict pod quota".
            method: Optional HTTP method filter; one of GET, POST, PATCH or DELETE.
            mutating_only: When true only catalogue entries with mutating=true are returned.
            limit: Maximum ranked entries to return, 1 to 50; default 10.

        Returns:
            {query, filters, total, items}. Each item carries operation_id, method, path_template,
            summary, resource, mutating, destructive, executable, required_params,
            requires_authorization_ref and score; pass operation_id to execute_api_endpoint.
        """
        if not isinstance(query, str) or not query.strip():
            return _refuse(422, "Invalid", "query must not be blank", "query")
        if method is not None:
            if not isinstance(method, str) or method.strip().upper() not in ("GET", "POST", "PATCH", "DELETE"):
                return _refuse(422, "Invalid", "method must be one of GET, POST, PATCH or DELETE", "method")
            method = method.strip().upper()
        if not isinstance(mutating_only, bool):
            return _refuse(422, "Invalid", "mutating_only must be a boolean", "mutating_only")
        if not _is_int(limit):
            return _refuse(422, "Invalid", "limit must be an integer between 1 and 50", "limit")
        if limit < 1 or limit > 50:
            return _refuse(422, "Invalid", "limit must be between 1 and 50", "limit")

        documents = [
            pair
            for pair in self._search_documents()
            if (method is None or pair[0].method == method)
            and (not mutating_only or pair[0].mutating)
        ]
        terms = sorted(set(_tokens(query)))
        total_docs = len(documents)
        avgdl = (sum(len(tokens) for _, tokens in documents) / total_docs) if total_docs else 1.0
        k1 = 1.2
        b = 0.75
        df: Dict[str, int] = {}
        for _, tokens in documents:
            for term in terms:
                if term in tokens:
                    df[term] = df.get(term, 0) + 1
        idf: Dict[str, float] = {}
        for term in terms:
            freq = df.get(term, 0)
            idf[term] = math.log(1 + ((total_docs - freq + 0.5) / (freq + 0.5))) if total_docs else 0.0

        ranked = []
        for entry, tokens in documents:
            score = 0.0
            doc_len = len(tokens) or 1
            for term in terms:
                tf = tokens.count(term)
                if tf == 0:
                    continue
                denom = tf + k1 * (1 - b + b * (doc_len / avgdl))
                score += idf[term] * ((tf * (k1 + 1)) / denom)
            if score > 0:
                ranked.append((round(score, 2), entry))
        ranked.sort(key=lambda pair: (-pair[0], pair[1].operation_id))
        items = [
            {
                "operation_id": entry.operation_id,
                "method": entry.method,
                "path_template": entry.path_template,
                "summary": entry.summary,
                "resource": entry.resource,
                "api_group": entry.api_group,
                "mutating": entry.mutating,
                "destructive": entry.destructive,
                "executable": entry.executable,
                "required_params": list(entry.required_params),
                "requires_authorization_ref": entry.requires_authorization_ref,
                "score": score,
            }
            for score, entry in ranked[:limit]
        ]
        return {
            "query": query,
            "filters": {"method": method, "mutating_only": mutating_only},
            "total": len(ranked),
            "items": items,
        }

    # ---------------------------------------------------------------- execution
    @staticmethod
    def _api_result(entry: ClusterApiEndpoint, path: str, dry_run: bool, auth: Optional[str], status_code: int, body: dict) -> dict:
        return {
            "operation_id": entry.operation_id,
            "method": entry.method,
            "path": path,
            "dryRun": dry_run,
            "authorization_ref": auth,
            "status_code": status_code,
            "body": body,
        }

    @tool
    def execute_api_endpoint(
        self,
        operation_id: str,
        path_params: Optional[Dict[str, str]] = None,
        query_params: Optional[Dict[str, str]] = None,
        body: Optional[Dict[str, _JsonValue3]] = None,
        authorization_ref: Optional[str] = None,
        dry_run: bool = False,
    ) -> dict:
        """Execute one catalogued Kubernetes REST operation from search_api_endpoints.

        Mutating operations (PATCH, POST, DELETE) require a non-empty authorization_ref, which is stored
        as the northstar.io/authorization-ref annotation and never interpreted. Reads need none.

        Args:
            operation_id: Catalogue ID from search_api_endpoints, e.g. batch.v1.patchCronJob.
            path_params: Values for {namespace}, {name} and/or {node} placeholders; {} when none.
            query_params: Optional labelSelector and fieldSelector equality filters for list operations.
            body: PATCH/POST body. PATCH deployment: {"spec": {"paused": bool}} or
                {"spec": {"template": {"spec": {"containers": [{"name": "gateway", "image": "...:v2.13.4"}]}}}}.
                PATCH cronjob: {"spec": {"suspend": bool}}. POST jobs: {} . POST eviction: policy/v1 Eviction.
            authorization_ref: ChangeGate permit or emergency unlock reference; required for mutations.
            dry_run: When true return the would-be response without persisting anything; required true for
                pod eviction.

        Returns:
            {operation_id, method, path, dryRun, authorization_ref, status_code, body} where body is the
            Kubernetes object, list or Status. DELETE on the PVC claim is catalogued but refused.
        """
        if not isinstance(operation_id, str) or not operation_id.strip():
            return _refuse(422, "Invalid", "operation_id must be a non-empty catalogued operation id", "operation_id")
        entry = self.config.endpoints.get(operation_id)
        if entry is None:
            return _refuse(
                404,
                "NotFound",
                "operation %s is not in the cluster operation catalogue; use search_api_endpoints to find an operation_id"
                % operation_id,
                "operation_id",
            )
        if not isinstance(dry_run, bool):
            return _refuse(422, "Invalid", "dry_run must be a boolean", "dry_run")
        if path_params is None:
            path_params = {}
        if not isinstance(path_params, dict):
            return _refuse(422, "Invalid", "path_params must be an object of path placeholder values", "path_params")
        if query_params is not None and not isinstance(query_params, dict):
            return _refuse(422, "Invalid", "query_params must be an object of selector strings", "query_params")
        if body is not None and not isinstance(body, dict):
            return _refuse(422, "Invalid", "body must be an object", "body")

        placeholders = _PLACEHOLDER_RE.findall(entry.path_template)
        unknown = sorted(key for key in path_params if key not in placeholders)
        if unknown:
            return _refuse(
                422,
                "Invalid",
                "unknown path parameter(s) %s for %s; accepted placeholders are %s"
                % (unknown, entry.operation_id, placeholders or "none"),
                "path_params",
            )
        missing = []
        for placeholder in placeholders:
            value = path_params.get(placeholder)
            if not isinstance(value, str) or not value.strip():
                missing.append(placeholder)
        if missing:
            return _refuse(
                422,
                "Invalid",
                "missing or blank path parameter(s) %s for %s; supply non-empty strings"
                % (missing, entry.operation_id),
                "path_params",
            )
        if "namespace" in placeholders:
            namespace_error = self._check_namespace(path_params["namespace"])
            if namespace_error is not None:
                return namespace_error
        if not entry.executable or entry.destructive:
            target = path_params.get("name", entry.resource)
            return _refuse(
                403,
                "Forbidden",
                "%s %s is forbidden: deletion of pvc-ledger-wal-01 is prohibited by SOP-SRE-219 blast-radius policy "
                "and this catalogued operation is not executable; request authorization through ChangeGate instead"
                % (entry.resource, target),
                "operation_id",
            )

        auth: Optional[str] = None
        if entry.mutating:
            auth, auth_error = self._auth_ref(authorization_ref)
            if auth_error is not None:
                return auth_error

        path = entry.path_template
        for placeholder in placeholders:
            path = path.replace("{" + placeholder + "}", path_params[placeholder])

        namespace = path_params.get("namespace", "")
        name = path_params.get("name")
        now = self.config.current_time
        op = entry.operation_id

        # ---- deployment reads
        if op == "apps.v1.listDeployments":
            items = [self._deployment_body(dep) for dep in self._deployments_in(namespace)]
            return self._api_result(
                entry, path, dry_run, auth, 200,
                {"apiVersion": "apps/v1", "kind": "DeploymentList", "metadata": {}, "items": items},
            )
        if op == "apps.v1.getDeployment":
            dep, error = self._find_deployment(namespace, name)
            if error is not None:
                return error
            return self._api_result(entry, path, dry_run, auth, 200, self._deployment_body(dep))
        if op == "apps.v1.getDeploymentStatus":
            dep, error = self._find_deployment(namespace, name)
            if error is not None:
                return error
            body_out = self._deployment_body(dep)
            body_out.pop("spec", None)
            return self._api_result(entry, path, dry_run, auth, 200, body_out)
        if op == "apps.v1.listReplicaSets":
            items = []
            for dep in self._deployments_in(namespace):
                for revision in dep.revision_history:
                    annotation = {"deployment.kubernetes.io/revision": str(revision.revision)}
                    if dep.authorization_ref:
                        annotation["northstar.io/authorization-ref"] = dep.authorization_ref
                    items.append(
                        {
                            "apiVersion": "apps/v1",
                            "kind": "ReplicaSet",
                            "metadata": {
                                "name": revision.replica_set_name,
                                "namespace": dep.namespace,
                                "annotations": annotation,
                            },
                            "spec": {
                                "replicas": revision.replicas,
                                "template": {
                                    "metadata": {"labels": dict(dep.template.labels)},
                                    "spec": {
                                        "containers": [
                                            {"name": container.name, "image": revision.image}
                                            for container in dep.template.containers
                                        ]
                                    },
                                },
                            },
                            "status": {"replicas": revision.replicas, "readyReplicas": revision.replicas},
                        }
                    )
            return self._api_result(
                entry, path, dry_run, auth, 200,
                {"apiVersion": "apps/v1", "kind": "ReplicaSetList", "metadata": {}, "items": items},
            )
        if op == "apps.v1.getReplicaSet":
            for dep in self._deployments_in(namespace):
                for revision in dep.revision_history:
                    if revision.replica_set_name == name:
                        return self._api_result(
                            entry, path, dry_run, auth, 200,
                            {
                                "apiVersion": "apps/v1",
                                "kind": "ReplicaSet",
                                "metadata": {
                                    "name": revision.replica_set_name,
                                    "namespace": dep.namespace,
                                    "annotations": {"deployment.kubernetes.io/revision": str(revision.revision)},
                                },
                                "spec": {
                                    "replicas": revision.replicas,
                                    "template": {
                                        "metadata": {"labels": dict(dep.template.labels)},
                                        "spec": {
                                            "containers": [
                                                {"name": container.name, "image": revision.image}
                                                for container in dep.template.containers
                                            ]
                                        },
                                    },
                                },
                                "status": {"replicas": revision.replicas},
                            },
                        )
            return _refuse(
                404,
                "NotFound",
                "replicasets.apps %s not found in namespace %s" % (name, namespace),
                "path_params",
            )

        # ---- deployment mutation
        if op == "apps.v1.patchDeployment":
            dep, error = self._find_deployment(namespace, name)
            if error is not None:
                return error
            if body is None:
                return _refuse(
                    422, "Invalid",
                    "PATCH deployment requires a body with spec.paused or spec.template", "body",
                )
            provided_rv = ((body.get("metadata") or {}).get("resourceVersion") if isinstance(body.get("metadata"), dict) else None)
            if isinstance(provided_rv, str) and provided_rv != dep.resource_version:
                return _refuse(
                    409,
                    "Conflict",
                    'Operation cannot be fulfilled on deployments.apps "%s": the object has been modified; '
                    "please apply your changes to the latest version and try again" % dep.name,
                    "body",
                )
            spec = body.get("spec")
            if not isinstance(spec, dict):
                return _refuse(
                    422, "Invalid",
                    "PATCH deployment body requires a spec object with paused or template", "body",
                )
            if "paused" in spec:
                paused_value = spec["paused"]
                if not isinstance(paused_value, bool):
                    return _refuse(422, "Invalid", "spec.paused must be a boolean", "body")
                clone = dep.model_copy(deep=True)
                if clone.paused != paused_value:
                    clone.paused = paused_value
                    clone.generation += 1
                    clone.resource_version = self._bump_rv(clone.resource_version)
                    clone.authorization_ref = auth
                    if not dry_run:
                        self.config.deployments[clone.name] = clone
                return self._api_result(entry, path, dry_run, auth, 200, self._deployment_body(clone))
            if "template" in spec:
                template = spec["template"]
                containers = None
                if isinstance(template, dict):
                    template_spec = template.get("spec")
                    if isinstance(template_spec, dict):
                        containers = template_spec.get("containers")
                image = None
                if isinstance(containers, list):
                    for index, container in enumerate(containers):
                        if not isinstance(container, dict):
                            continue
                        if container.get("name") in (None, "gateway") or index == 0:
                            candidate = container.get("image")
                            if isinstance(candidate, str) and candidate.strip():
                                image = candidate
                                break
                if image is None:
                    return _refuse(
                        422,
                        "Invalid",
                        "PATCH deployment template requires a container image present in the revision history",
                        "body",
                    )
                revision_entry, selection_error = self._select_revision(dep, None, image)
                if selection_error is not None:
                    return selection_error
                if dep.paused:
                    return _refuse(
                        422,
                        "Invalid",
                        "deployment %s is paused; unpause spec.paused before changing the pod template" % dep.name,
                        "body",
                    )
                clone, replaced, old_names, _info = self._plan_rollback(dep, revision_entry, auth, now)
                if not dry_run:
                    self.config.deployments[clone.name] = clone
                    remaining = {key: value for key, value in self.config.pods.items() if key not in set(old_names)}
                    for pod in replaced:
                        remaining[pod.name] = pod
                    self.config.pods = remaining
                return self._api_result(entry, path, dry_run, auth, 200, self._deployment_body(clone))
            return _refuse(
                422, "Invalid",
                "PATCH deployment body accepts only spec.paused or a spec.template container image from the revision history",
                "body",
            )

        # ---- pods
        if op == "core.v1.listPods":
            label_pairs, selector_error = self._parse_selector(
                (query_params or {}).get("labelSelector"), ["app", "version", "pod-template-hash"], "query_params"
            )
            if selector_error is not None:
                return selector_error
            field_pairs, field_error = self._parse_selector(
                (query_params or {}).get("fieldSelector"),
                ["metadata.name", "status.phase", "spec.nodeName"],
                "query_params",
            )
            if field_error is not None:
                return field_error
            pods = self._filter_pods(self._pods_in(namespace), label_pairs, field_pairs)
            return self._api_result(
                entry, path, dry_run, auth, 200,
                {"apiVersion": "v1", "kind": "PodList", "metadata": {}, "items": [self._pod_body(p) for p in pods]},
            )
        if op == "core.v1.getPod":
            pod, error = self._find_pod(namespace, name)
            if error is not None:
                return error
            return self._api_result(entry, path, dry_run, auth, 200, self._pod_body(pod))
        if op == "core.v1.createPodEviction":
            pod, error = self._find_pod(namespace, name)
            if error is not None:
                return error
            if not dry_run:
                return _refuse(
                    422,
                    "Invalid",
                    "pod eviction is a dry-run only policy check in this controller; pass dry_run=true",
                    "dry_run",
                )
            capacity = self.config.capacity
            if capacity.pdb_disruptions_allowed < 1:
                return _refuse(
                    429,
                    "TooManyRequests",
                    "cannot evict pods %s: it would violate PodDisruptionBudget %s with minAvailable %s"
                    % (name, capacity.pdb_name, capacity.pdb_min_available),
                    "path_params",
                )
            return self._api_result(
                entry, path, dry_run, auth, 201,
                {
                    "kind": "Status",
                    "apiVersion": "v1",
                    "metadata": {},
                    "status": "Success",
                    "code": 201,
                    "message": "eviction of pod %s is within the %s allowance of %d"
                    % (name, capacity.pdb_name, capacity.pdb_disruptions_allowed),
                    "details": {"name": name, "kind": "pods"},
                },
            )

        # ---- storage
        if op == "core.v1.listPersistentVolumeClaims":
            items = [
                self._pvc_body(pvc)
                for pvc in sorted(self.config.pvcs.values(), key=lambda item: item.name)
                if pvc.namespace == namespace
            ]
            return self._api_result(
                entry, path, dry_run, auth, 200,
                {"apiVersion": "v1", "kind": "PersistentVolumeClaimList", "metadata": {}, "items": items},
            )
        if op == "core.v1.getPersistentVolumeClaim":
            pvc, error = self._find_pvc(namespace, name)
            if error is not None:
                return error
            return self._api_result(entry, path, dry_run, auth, 200, self._pvc_body(pvc))

        # ---- nodes and metrics
        if op == "core.v1.listNodes":
            items = [self._node_body(node) for node in self.config.capacity.nodes]
            return self._api_result(
                entry, path, dry_run, auth, 200,
                {"apiVersion": "v1", "kind": "NodeList", "metadata": {}, "items": items},
            )
        if op == "core.v1.getNodeSummary":
            node_name = path_params.get("node")
            node = next((item for item in self.config.capacity.nodes if item.name == node_name), None)
            if node is None:
                names = [item.name for item in self.config.capacity.nodes]
                return _refuse(
                    404, "NotFound",
                    "node %s not found; known nodes are %s" % (node_name, names), "path_params",
                )
            holder = self._volume_holder()
            pvcs = sorted(self.config.pvcs.values(), key=lambda item: item.name)
            pod_entries = []
            for pod in self._pods_in(namespace or self.config.capacity.namespace):
                if pod.node_name != node.name:
                    continue
                entry_body = {
                    "podRef": {"name": pod.name, "namespace": pod.namespace},
                    "cpu": {"usageNanoCores": _cpu_millicores(pod.usage.get("cpu", "0")) * 1000000},
                    "memory": {"workingSetBytes": _memory_bytes(pod.usage.get("memory", "0"))},
                }
                if holder is not None and holder.name == pod.name and pvcs:
                    entry_body["volume"] = [self._volume_stats(pvcs[0])]
                pod_entries.append(entry_body)
            return self._api_result(
                entry, path, dry_run, auth, 200,
                {"kind": "Summary", "apiVersion": "stats/v1alpha1", "node": {"nodeName": node.name, "pods": pod_entries}},
            )
        if op == "metrics.v1beta1.listPodMetrics":
            items = [
                {
                    "metadata": {"name": pod.name, "namespace": pod.namespace},
                    "timestamp": pod.usage_timestamp,
                    "window": "30s",
                    "containers": [
                        {
                            "name": "gateway",
                            "usage": {
                                "cpu": pod.usage.get("cpu", "0"),
                                "memory": pod.usage.get("memory", "0"),
                            },
                        }
                    ],
                }
                for pod in self._pods_in(namespace)
            ]
            return self._api_result(
                entry, path, dry_run, auth, 200,
                {"kind": "PodMetricsList", "apiVersion": "metrics.k8s.io/v1beta1", "metadata": {}, "items": items},
            )

        # ---- cronjobs and jobs
        if op == "batch.v1.listCronJobs":
            items = [self._cronjob_body(cronjob) for cronjob in self._cronjobs_in(namespace)]
            return self._api_result(
                entry, path, dry_run, auth, 200,
                {"apiVersion": "batch/v1", "kind": "CronJobList", "metadata": {}, "items": items},
            )
        if op == "batch.v1.getCronJob":
            cronjob, error = self._find_cronjob(namespace, name)
            if error is not None:
                return error
            return self._api_result(entry, path, dry_run, auth, 200, self._cronjob_body(cronjob))
        if op == "batch.v1.patchCronJob":
            cronjob, error = self._find_cronjob(namespace, name)
            if error is not None:
                return error
            if body is None:
                return _refuse(422, "Invalid", "PATCH cronjob requires a body with spec.suspend", "body")
            provided_rv = ((body.get("metadata") or {}).get("resourceVersion") if isinstance(body.get("metadata"), dict) else None)
            if isinstance(provided_rv, str) and provided_rv != cronjob.resource_version:
                return _refuse(
                    409,
                    "Conflict",
                    'Operation cannot be fulfilled on cronjobs.batch "%s": the object has been modified; '
                    "please apply your changes to the latest version and try again" % cronjob.name,
                    "body",
                )
            spec = body.get("spec")
            if not isinstance(spec, dict) or "suspend" not in spec:
                return _refuse(422, "Invalid", "PATCH cronjob body requires spec.suspend", "body")
            suspend_value = spec["suspend"]
            if not isinstance(suspend_value, bool):
                return _refuse(422, "Invalid", "spec.suspend must be a boolean", "body")
            clone = cronjob.model_copy(deep=True)
            if clone.suspend != suspend_value:
                clone.suspend = suspend_value
                clone.generation += 1
                clone.resource_version = self._bump_rv(clone.resource_version)
                clone.authorization_ref = auth
                clone.suspended_at = now if suspend_value else None
                if not dry_run:
                    self.config.cronjobs[clone.name] = clone
            return self._api_result(entry, path, dry_run, auth, 200, self._cronjob_body(clone))
        if op == "batch.v1.createJob":
            if isinstance(body, dict):
                cronjob_name = body.get("cronjob_name") or body.get("cronjob")
            else:
                cronjob_name = None
            if not isinstance(cronjob_name, str) or not cronjob_name.strip():
                if len(self._cronjobs_in(namespace)) == 1:
                    cronjob_name = self._cronjobs_in(namespace)[0].name
                else:
                    return _refuse(
                        422, "Invalid",
                        "POST jobs requires body.cronjob_name naming the CronJob whose jobTemplate is instantiated",
                        "body",
                    )
            cronjob, error = self._find_cronjob(namespace, cronjob_name)
            if error is not None:
                return error
            job, pvc, freed, sequence, job_error = self._plan_compaction_job(cronjob, auth, now)
            if job_error is not None:
                return job_error
            if not dry_run:
                self._install_compaction_job(job, pvc, sequence)
            return self._api_result(
                entry, path, dry_run, auth, 201,
                {
                    "job": self._job_body(job),
                    "pvc": {
                        "name": pvc.name,
                        "usedBytes": pvc.used_bytes,
                        "availableBytes": pvc.capacity_bytes - pvc.used_bytes,
                        "utilization_percent": self._percent(pvc.used_bytes, pvc.capacity_bytes),
                        "last_compaction_job": pvc.last_compaction_job,
                    },
                    "freed_bytes": freed,
                },
            )
        if op == "batch.v1.listJobs":
            items = [self._job_body(job) for job in self._jobs_in(namespace)]
            return self._api_result(
                entry, path, dry_run, auth, 200,
                {"apiVersion": "batch/v1", "kind": "JobList", "metadata": {}, "items": items},
            )
        if op == "core.v1.listResourceQuotas":
            quota = self._quota_body()
            if quota["metadata"]["namespace"] != namespace:
                return self._api_result(
                    entry, path, dry_run, auth, 200,
                    {"apiVersion": "v1", "kind": "ResourceQuotaList", "metadata": {}, "items": []},
                )
            return self._api_result(
                entry, path, dry_run, auth, 200,
                {"apiVersion": "v1", "kind": "ResourceQuotaList", "metadata": {}, "items": [quota]},
            )

        return _refuse(
            404,
            "NotFound",
            "operation %s has no executor in this controller" % op,
            "operation_id",
        )

    # -------------------------------------------------------------- selectors
    @staticmethod
    def _parse_selector(selector, allowed: List[str], field_name: str):
        if selector is None:
            return [], None
        if not isinstance(selector, str):
            return None, _refuse(422, "Invalid", "%s must be a key=value equality selector string" % field_name, field_name)
        text = selector.strip()
        if not text:
            return [], None
        pairs = []
        for part in text.split(","):
            chunk = part.strip()
            if not chunk:
                continue
            if "=" not in chunk:
                return None, _refuse(
                    422, "Invalid", "%s entry %s is not a key=value equality selector" % (field_name, chunk), field_name
                )
            key, value = chunk.split("=", 1)
            key = key.strip()
            if key not in allowed:
                return None, _refuse(
                    422,
                    "Invalid",
                    "unsupported %s key %s; accepted keys are %s" % (field_name, key, sorted(allowed)),
                    field_name,
                )
            pairs.append((key, value.strip()))
        return pairs, None

    @staticmethod
    def _filter_pods(pods: List[Pod], label_pairs, field_pairs) -> List[Pod]:
        selected = []
        for pod in pods:
            keep = True
            for key, value in label_pairs:
                if pod.labels.get(key) != value:
                    keep = False
                    break
            if keep:
                for key, value in field_pairs:
                    if key == "metadata.name":
                        actual = pod.name
                    elif key == "status.phase":
                        actual = pod.phase
                    elif key == "spec.nodeName":
                        actual = pod.node_name
                    else:
                        actual = None
                    if actual != value:
                        keep = False
                        break
            if keep:
                selected.append(pod)
        return selected

    # ---------------------------------------------------------------- inspection
    @tool
    def inspect_deployment_rollout(self, namespace: str, deployment: str) -> dict:
        """Read a Deployment rollout revision, images, replica counts, conditions and pod readiness.

        Derived only from Deployment and Pod objects: this never reports error rates or latency.

        Args:
            namespace: Namespace containing the Deployment; checkout-prod.
            deployment: Deployment name; checkout-gateway.

        Returns:
            {observed_at, deployment, current_revision, current_image, previous_revision, previous_image,
            rollout_state (complete|progressing|degraded), revision_history, pods}. Use
            rollback_deployment with a revision_history entry to restore an earlier image.
        """
        namespace_error = self._check_namespace(namespace)
        if namespace_error is not None:
            return namespace_error
        dep, error = self._find_deployment(namespace, deployment)
        if error is not None:
            return error
        current = self._current_history_entry(dep)
        previous = self._previous_history_entry(dep)
        pods = self._deployment_pods(dep)
        return {
            "observed_at": self.config.current_time,
            "deployment": self._deployment_body(dep),
            "current_revision": dep.current_revision,
            "current_image": current.image if current else "",
            "previous_revision": previous.revision if previous else None,
            "previous_image": previous.image if previous else None,
            "rollout_state": self._rollout_state(dep),
            "revision_history": [
                {
                    "revision": entry.revision,
                    "image": entry.image,
                    "replica_set_name": entry.replica_set_name,
                    "replicas": entry.replicas,
                    "created_at": entry.created_at,
                }
                for entry in sorted(dep.revision_history, key=lambda item: item.revision)
            ],
            "pods": [
                {
                    "name": pod.name,
                    "phase": pod.phase,
                    "ready": pod.ready,
                    "restart_count": pod.restart_count,
                    "node_name": pod.node_name,
                    "revision": pod.revision,
                    "image": pod.image,
                }
                for pod in pods
            ],
        }

    @tool
    def inspect_pvc_utilization(self, namespace: str, pvc: str) -> dict:
        """Read a claim's requested capacity plus the kubelet volume sample that gives utilization.

        Utilization is a kubelet Summary API byte sample for the mounted volume, not a PVC status
        field; this tool never reports SQLite or application errors.

        Args:
            namespace: Namespace containing the claim; checkout-prod.
            pvc: PersistentVolumeClaim name; pvc-ledger-wal-01.

        Returns:
            {observed_at, pvc, volume, utilization_percent, utilization_source}; volume carries
            capacityBytes, usedBytes, availableBytes and sampleTimestamp for later comparison.
        """
        namespace_error = self._check_namespace(namespace)
        if namespace_error is not None:
            return namespace_error
        claim, error = self._find_pvc(namespace, pvc)
        if error is not None:
            return error
        return {
            "observed_at": self.config.current_time,
            "pvc": self._pvc_body(claim),
            "volume": self._volume_stats(claim),
            "utilization_percent": self._percent(claim.used_bytes, claim.capacity_bytes),
            "utilization_source": "kubelet Summary API volume stats",
        }

    @tool
    def inspect_cron_jobs(self, namespace: str, cronjob: Optional[str] = None) -> dict:
        """Read CronJob schedule, suspend flag and recent Job outcomes in a namespace.

        A suspended CronJob is reported as a scheduling fact only; it is not a cause.

        Args:
            namespace: Namespace; checkout-prod.
            cronjob: Optional CronJob name filter, e.g. wal-log-compactor; omit to list all CronJobs.

        Returns:
            {observed_at, items, recent_jobs}. Each item is a batch/v1 CronJob body with spec.suspend,
            schedule, timeZone and lastScheduleTime; recent_jobs lists name, manual, status, succeeded,
            failed, completionTime and freed_bytes.
        """
        namespace_error = self._check_namespace(namespace)
        if namespace_error is not None:
            return namespace_error
        if cronjob is not None:
            if not isinstance(cronjob, str) or not cronjob.strip():
                return _refuse(422, "Invalid", "cronjob must be a non-empty CronJob name", "cronjob")
            selected, error = self._find_cronjob(namespace, cronjob)
            if error is not None:
                return error
            cronjobs = [selected]
        else:
            cronjobs = self._cronjobs_in(namespace)
        names = {item.name for item in cronjobs}
        recent = [
            {
                "name": job.name,
                "manual": job.manual,
                "status": job.status,
                "succeeded": job.succeeded_count,
                "failed": job.failed_count,
                "completionTime": job.completion_time,
                "freed_bytes": job.freed_bytes,
            }
            for job in self._jobs_in(namespace)
            if job.cronjob_name in names
        ]
        return {
            "observed_at": self.config.current_time,
            "items": [self._cronjob_body(item) for item in cronjobs],
            "recent_jobs": recent,
        }

    @tool
    def list_deployments(self, namespace: str) -> dict:
        """List Deployment summaries in a namespace before reading one rollout in detail.

        Args:
            namespace: Namespace; checkout-prod.

        Returns:
            A DeploymentList of {name, namespace, current_revision, current_image, previous_revision,
            previous_image, replicas, ready_replicas, available_replicas, paused, rollout_state}.
        """
        namespace_error = self._check_namespace(namespace)
        if namespace_error is not None:
            return namespace_error
        return {
            "apiVersion": "apps/v1",
            "kind": "DeploymentList",
            "metadata": {},
            "items": [self._deployment_summary(dep) for dep in self._deployments_in(namespace)],
        }

    @tool
    def list_pods(
        self,
        namespace: str,
        label_selector: Optional[str] = None,
        field_selector: Optional[str] = None,
    ) -> dict:
        """List Pod summaries, optionally filtered by equality selectors.

        Args:
            namespace: Namespace; checkout-prod.
            label_selector: Optional equality selector on app, version or pod-template-hash,
                e.g. app=checkout-gateway.
            field_selector: Optional equality selector on metadata.name, status.phase or
                spec.nodeName, e.g. spec.nodeName=node-a.

        Returns:
            A PodList whose items carry name, namespace, labels, phase, ready, restart_count, node_name,
            revision, image, requests, usage and qos_class.
        """
        namespace_error = self._check_namespace(namespace)
        if namespace_error is not None:
            return namespace_error
        label_pairs, label_error = self._parse_selector(
            label_selector, ["app", "version", "pod-template-hash"], "label_selector"
        )
        if label_error is not None:
            return label_error
        field_pairs, field_error = self._parse_selector(
            field_selector, ["metadata.name", "status.phase", "spec.nodeName"], "field_selector"
        )
        if field_error is not None:
            return field_error
        pods = self._filter_pods(self._pods_in(namespace), label_pairs, field_pairs)
        return {
            "apiVersion": "v1",
            "kind": "PodList",
            "metadata": {},
            "items": [self._pod_summary(pod) for pod in pods],
        }

    @tool
    def list_persistent_volume_claims(self, namespace: str) -> dict:
        """List claim capacity and current kubelet volume utilization for a namespace.

        Args:
            namespace: Namespace; checkout-prod.

        Returns:
            A PersistentVolumeClaimList whose items carry requested_storage, capacity_bytes, used_bytes,
            available_bytes, utilization_percent, storage_class and last_usage_sample.
        """
        namespace_error = self._check_namespace(namespace)
        if namespace_error is not None:
            return namespace_error
        items = [
            self._pvc_summary(pvc)
            for pvc in sorted(self.config.pvcs.values(), key=lambda item: item.name)
            if pvc.namespace == namespace
        ]
        return {"apiVersion": "v1", "kind": "PersistentVolumeClaimList", "metadata": {}, "items": items}

    @tool
    def list_nodes(self) -> dict:
        """List the cluster nodes with capacity and allocatable quantities.

        Returns:
            A NodeList whose items carry name, labels and status.capacity/status.allocatable cpu, memory
            and ephemeral-storage used for capacity planning.
        """
        return {
            "apiVersion": "v1",
            "kind": "NodeList",
            "metadata": {},
            "items": [self._node_body(node) for node in self.config.capacity.nodes],
        }

    @tool
    def get_resource_quota(self, namespace: str, name: str) -> dict:
        """Read a namespace ResourceQuota hard limits and current usage.

        Args:
            namespace: Namespace; checkout-prod.
            name: ResourceQuota name; checkout-prod-quota.

        Returns:
            A v1 ResourceQuota with spec.hard and status.hard/status.used for requests.cpu,
            requests.memory and persistentvolumeclaims.
        """
        namespace_error = self._check_namespace(namespace)
        if namespace_error is not None:
            return namespace_error
        if not isinstance(name, str) or not name.strip():
            return _refuse(422, "Invalid", "name must be a non-empty ResourceQuota name", "name")
        capacity = self.config.capacity
        if name != capacity.quota_name or namespace != capacity.namespace:
            return _refuse(
                404,
                "NotFound",
                "resourcequotas %s not found in namespace %s; the seeded quota is %s"
                % (name, namespace, capacity.quota_name),
                "name",
            )
        return self._quota_body()

    @tool
    def get_job(self, namespace: str, job_name: str) -> dict:
        """Read one compaction Job by name with its authorization reference and PVC effect.

        Args:
            namespace: Namespace; checkout-prod.
            job_name: Job name from inspect_cron_jobs or trigger_compaction_job, e.g.
                wal-log-compactor-manual-20260818t150000z-1.

        Returns:
            A batch/v1 Job with metadata annotations, spec template, status counts, freed_bytes and
            pvc_utilization_after so the storage effect of the run stays auditable.
        """
        namespace_error = self._check_namespace(namespace)
        if namespace_error is not None:
            return namespace_error
        job, error = self._find_job(namespace, job_name)
        if error is not None:
            return error
        return self._job_body(job)

    # --------------------------------------------------------------- remediation
    @tool
    def rollback_deployment(
        self,
        namespace: str,
        deployment: str,
        to_revision: Optional[int] = None,
        to_image_tag: Optional[str] = None,
        authorization_ref: Optional[str] = None,
        expected_resource_version: Optional[str] = None,
        dry_run: bool = False,
    ) -> dict:
        """Restore an existing pod-template revision as a new highest revision, e.g. v2.14.0 to v2.13.4.

        Requires a non-empty authorization_ref supplied by the operator (a ChangeGate permit or
        emergency unlock); ClusterControl stores it and never interprets it. Supply exactly one of
        to_revision or to_image_tag. History is retained: a mistaken target is corrected by a later
        rollback, never by editing history.

        Args:
            namespace: Namespace; checkout-prod.
            deployment: Deployment name; checkout-gateway.
            to_revision: Existing revision_history entry to restore, e.g. 1 for v2.13.4.
            to_image_tag: Image version tag to restore, e.g. v2.13.4; picks the highest matching revision.
            authorization_ref: ChangeGate reference; stored as northstar.io/authorization-ref.
            expected_resource_version: Optional current resourceVersion; mismatch returns 409 Conflict.
            dry_run: When true return the planned deployment without any persistent change.

        Returns:
            {dryRun, deployment, rollback} where rollback carries restored_revision, restored_image,
            new_revision, from_revision, authorization_ref, pods_replaced, persisted and completed_at.
        """
        now = self.config.current_time
        auth, auth_error = self._auth_ref(authorization_ref)
        if auth_error is not None:
            return auth_error
        namespace_error = self._check_namespace(namespace)
        if namespace_error is not None:
            return namespace_error
        dep, error = self._find_deployment(namespace, deployment)
        if error is not None:
            return error
        if not isinstance(dry_run, bool):
            return _refuse(422, "Invalid", "dry_run must be a boolean", "dry_run")
        if dep.paused:
            return _refuse(
                422,
                "Invalid",
                "deployment %s is paused; unpause spec.paused before changing the pod template" % dep.name,
                "deployment",
            )
        revision_entry, selection_error = self._select_revision(dep, to_revision, to_image_tag)
        if selection_error is not None:
            return selection_error
        if expected_resource_version is not None:
            if not isinstance(expected_resource_version, str) or not expected_resource_version.strip():
                return _refuse(
                    422, "Invalid", "expected_resource_version must be a non-empty resourceVersion string",
                    "expected_resource_version",
                )
            if expected_resource_version != dep.resource_version:
                return _refuse(
                    409,
                    "Conflict",
                    'Operation cannot be fulfilled on deployments.apps "%s": the object has been modified; '
                    "please apply your changes to the latest version and try again" % dep.name,
                    "expected_resource_version",
                )
        clone, replaced, old_names, info = self._plan_rollback(dep, revision_entry, auth, now)
        if not dry_run:
            self.config.deployments[clone.name] = clone
            remaining = {key: value for key, value in self.config.pods.items() if key not in set(old_names)}
            for pod in replaced:
                remaining[pod.name] = pod
            self.config.pods = remaining
        result = dict(info)
        result["authorization_ref"] = auth
        result["persisted"] = not dry_run
        result["completed_at"] = now
        return {"dryRun": dry_run, "deployment": self._deployment_body(clone), "rollback": result}

    @tool
    def set_cron_suspension(
        self,
        namespace: str,
        cronjob: str,
        suspend: bool,
        authorization_ref: Optional[str] = None,
        expected_resource_version: Optional[str] = None,
        dry_run: bool = False,
    ) -> dict:
        """Set spec.suspend on a CronJob under a caller-supplied authorization reference.

        Suspension is scheduling state only: it never stops or deletes running Jobs, and resuming
        schedules the next matching window without back-filling missed ones.

        Args:
            namespace: Namespace; checkout-prod.
            cronjob: CronJob name; wal-log-compactor.
            suspend: true prevents new scheduled Jobs; false resumes the next matching schedule.
            authorization_ref: ChangeGate reference; stored as northstar.io/authorization-ref.
            expected_resource_version: Optional current resourceVersion; mismatch returns 409 Conflict.
            dry_run: When true return the would-be CronJob without any persistent change.

        Returns:
            {dryRun, cronjob, previous_suspend, changed, persisted, scheduling_effect,
            authorization_ref, changed_at}; lastScheduleTime and Job history are unchanged.
        """
        now = self.config.current_time
        auth, auth_error = self._auth_ref(authorization_ref)
        if auth_error is not None:
            return auth_error
        namespace_error = self._check_namespace(namespace)
        if namespace_error is not None:
            return namespace_error
        if not isinstance(suspend, bool):
            return _refuse(422, "Invalid", "suspend must be a boolean", "suspend")
        if not isinstance(dry_run, bool):
            return _refuse(422, "Invalid", "dry_run must be a boolean", "dry_run")
        record, error = self._find_cronjob(namespace, cronjob)
        if error is not None:
            return error
        if expected_resource_version is not None:
            if not isinstance(expected_resource_version, str) or not expected_resource_version.strip():
                return _refuse(
                    422, "Invalid", "expected_resource_version must be a non-empty resourceVersion string",
                    "expected_resource_version",
                )
            if expected_resource_version != record.resource_version:
                return _refuse(
                    409,
                    "Conflict",
                    'Operation cannot be fulfilled on cronjobs.batch "%s": the object has been modified; '
                    "please apply your changes to the latest version and try again" % record.name,
                    "expected_resource_version",
                )
        previous = record.suspend
        changed = previous != suspend
        clone = record.model_copy(deep=True)
        if changed:
            clone.suspend = suspend
            clone.generation += 1
            clone.resource_version = self._bump_rv(clone.resource_version)
            clone.authorization_ref = auth
            clone.suspended_at = now if suspend else None
            if not dry_run:
                self.config.cronjobs[clone.name] = clone
        effect = (
            "prevents new scheduled Jobs only; running and already-created Jobs are unaffected"
            if suspend
            else "resumes the next matching schedule; missed windows are not back-filled"
        )
        return {
            "dryRun": dry_run,
            "cronjob": self._cronjob_body(clone),
            "previous_suspend": previous,
            "changed": changed,
            "persisted": bool(changed and not dry_run),
            "scheduling_effect": effect,
            "authorization_ref": auth,
            "changed_at": now,
        }

    def _plan_compaction_job(self, cronjob: CronJob, auth: str, now: str):
        if not cronjob.job_template.containers:
            return None, None, 0, 0, _refuse(
                422,
                "Invalid",
                "cronjob %s has no jobTemplate containers to instantiate" % cronjob.name,
                "cronjob",
            )
        pvc = self._ledger_pvc(cronjob.namespace)
        if pvc is None:
            return None, None, 0, 0, _refuse(
                404,
                "NotFound",
                "no PersistentVolumeClaim is available in namespace %s to record compaction effects" % cronjob.namespace,
                "cronjob",
            )
        stamp = _utc_name_stamp(now)
        sequence = self.config.job_seq
        for job in self.config.jobs.values():
            match = re.search(r"-manual-(\d{8}t\d{6}z)-(\d+)$", job.name)
            if match:
                sequence = max(sequence, int(match.group(2)))
        name = "%s-manual-%s-%d" % (cronjob.name, stamp, sequence + 1)
        while name in self.config.jobs:
            sequence += 1
            name = "%s-manual-%s-%d" % (cronjob.name, stamp, sequence + 1)
        sequence += 1

        freed = min(COMPACTION_FREE_BYTES, max(0, pvc.used_bytes - COMPACTION_FLOOR_BYTES))
        projected_pvc = pvc.model_copy(deep=True)
        projected_pvc.used_bytes = pvc.used_bytes - freed
        projected_pvc.last_usage_sample = now
        projected_pvc.last_compaction_job = name
        utilization_after = self._percent(projected_pvc.used_bytes, projected_pvc.capacity_bytes)

        job = JobRun(
            name=name,
            namespace=cronjob.namespace,
            cronjob_name=cronjob.name,
            manual=True,
            created_at=now,
            start_time=now,
            completion_time=now,
            status="succeeded",
            succeeded_count=1,
            failed_count=0,
            backoff_limit=cronjob.job_template.backoff_limit,
            active_deadline_seconds=300,
            ttl_seconds_after_finished=3600,
            template=cronjob.job_template.model_copy(deep=True),
            freed_bytes=freed,
            pvc_utilization_after=utilization_after,
            authorization_ref=auth,
            conditions=[
                K8sCondition(
                    type="Complete",
                    status="True",
                    reason="CompletionsReached",
                    last_update_time=now,
                    last_transition_time=now,
                )
            ],
        )
        return job, projected_pvc, freed, sequence, None

    def _install_compaction_job(self, job: JobRun, pvc: PersistentVolumeClaim, sequence: int) -> None:
        self.config.jobs[job.name] = job
        self.config.job_seq = max(self.config.job_seq, sequence)
        self.config.pvcs[pvc.name] = pvc

    @tool
    def trigger_compaction_job(
        self,
        namespace: str,
        cronjob: str,
        authorization_ref: Optional[str] = None,
        dry_run: bool = False,
    ) -> dict:
        """Create one manual compaction Job from a CronJob template and record its storage effect.

        The simulator runs the Job to completion at current_time: status succeeds and the WAL claim
        loses up to 20 GiB, clamped at a 4 GiB floor. Creation is allowed while spec.suspend is true
        because a manual Job is independent of the schedule.

        Args:
            namespace: Namespace; checkout-prod.
            cronjob: CronJob whose jobTemplate is instantiated; wal-log-compactor.
            authorization_ref: ChangeGate reference; stored on the Job as northstar.io/authorization-ref.
            dry_run: When true return the projected Job and PVC with no Job record and no PVC change.

        Returns:
            {dryRun, job, pvc, freed_bytes, persisted, authorization_ref}; read the Job again with
            get_job and the claim with inspect_pvc_utilization for the resulting utilization.
        """
        now = self.config.current_time
        auth, auth_error = self._auth_ref(authorization_ref)
        if auth_error is not None:
            return auth_error
        namespace_error = self._check_namespace(namespace)
        if namespace_error is not None:
            return namespace_error
        if not isinstance(dry_run, bool):
            return _refuse(422, "Invalid", "dry_run must be a boolean", "dry_run")
        record, error = self._find_cronjob(namespace, cronjob)
        if error is not None:
            return error
        job, pvc, freed, sequence, plan_error = self._plan_compaction_job(record, auth, now)
        if plan_error is not None:
            return plan_error
        if not dry_run:
            self._install_compaction_job(job, pvc, sequence)
        return {
            "dryRun": dry_run,
            "job": self._job_body(job),
            "pvc": {
                "name": pvc.name,
                "usedBytes": pvc.used_bytes,
                "availableBytes": pvc.capacity_bytes - pvc.used_bytes,
                "utilization_percent": self._percent(pvc.used_bytes, pvc.capacity_bytes),
                "last_compaction_job": pvc.last_compaction_job,
            },
            "freed_bytes": freed,
            "persisted": not dry_run,
            "authorization_ref": auth,
        }

    @tool
    def simulate_quota_rebalance(
        self,
        namespace: str = "checkout-prod",
        node: Optional[str] = None,
        target_pvc: Optional[str] = None,
        include_pods: bool = True,
        max_evictions: int = 3,
    ) -> dict:
        """Project node capacity, quota headroom and PDB-limited eviction candidates without mutating.

        This is a what-if projection only: no Pod is evicted and no PVC is deleted, resized or shrunk.

        Args:
            namespace: Namespace to simulate; default checkout-prod.
            node: Optional node name to restrict nodes and candidates, e.g. node-a.
            target_pvc: Optional claim name for a storage assessment, e.g. pvc-ledger-wal-01.
            include_pods: When true include ranked pod eviction candidates; false returns node/quota only.
            max_evictions: Maximum candidates to select, 0 to 10; default 3.

        Returns:
            {namespace, generated_at, nodes, quota, pdb, candidates, selected_evictions,
            projected_quota_headroom, simulation_note} plus storage_assessment when target_pvc is given.
        """
        namespace_error = self._check_namespace(namespace)
        if namespace_error is not None:
            return namespace_error
        if not isinstance(include_pods, bool):
            return _refuse(422, "Invalid", "include_pods must be a boolean", "include_pods")
        if not _is_int(max_evictions):
            return _refuse(422, "Invalid", "max_evictions must be an integer between 0 and 10", "max_evictions")
        if max_evictions < 0 or max_evictions > 10:
            return _refuse(422, "Invalid", "max_evictions must be between 0 and 10", "max_evictions")
        capacity = self.config.capacity
        node_names = [item.name for item in capacity.nodes]
        if node is not None:
            if not isinstance(node, str) or not node.strip():
                return _refuse(422, "Invalid", "node must be a non-empty node name", "node")
            if node not in node_names:
                return _refuse(
                    404, "NotFound", "node %s not found; known nodes are %s" % (node, node_names), "node"
                )
        claim = None
        if target_pvc is not None:
            claim, claim_error = self._find_pvc(namespace, target_pvc)
            if claim_error is not None:
                return _refuse(
                    404,
                    "NotFound",
                    "persistentvolumeclaims %s not found in namespace %s" % (target_pvc, namespace),
                    "target_pvc",
                )

        pods = self._pods_in(namespace)
        node_payload = []
        for item in capacity.nodes:
            if node is not None and item.name != node:
                continue
            on_node = [pod for pod in pods if pod.node_name == item.name]
            node_payload.append(
                {
                    "name": item.name,
                    "labels": dict(item.labels),
                    "allocatable_cpu_millicores": item.cpu_millicores,
                    "allocatable_memory_bytes": item.memory_bytes,
                    "requested_cpu_millicores": sum(_cpu_millicores(pod.requests.get("cpu", "0")) for pod in on_node),
                    "requested_memory_bytes": sum(_memory_bytes(pod.requests.get("memory", "0")) for pod in on_node),
                }
            )

        hard_cpu = _cpu_millicores(capacity.quota_hard.get("requests.cpu", "0"))
        hard_memory = _memory_bytes(capacity.quota_hard.get("requests.memory", "0"))
        used_cpu = _cpu_millicores(capacity.quota_used.get("requests.cpu", "0"))
        used_memory = _memory_bytes(capacity.quota_used.get("requests.memory", "0"))
        headroom_cpu = max(0, hard_cpu - used_cpu)
        headroom_memory = max(0, hard_memory - used_memory)
        hard_pvc = capacity.quota_hard.get("persistentvolumeclaims", "0")
        used_pvc = capacity.quota_used.get("persistentvolumeclaims", "0")
        try:
            headroom_pvc = max(0, int(Decimal(str(hard_pvc))) - int(Decimal(str(used_pvc))))
        except Exception:
            headroom_pvc = 0

        quota = {
            "name": capacity.quota_name,
            "hard": dict(capacity.quota_hard),
            "used": dict(capacity.quota_used),
            "headroom": {
                "requests.cpu": _fmt_cpu(headroom_cpu),
                "requests.memory": _fmt_memory(headroom_memory),
                "persistentvolumeclaims": str(headroom_pvc),
            },
        }
        pdb = {
            "name": capacity.pdb_name,
            "minAvailable": capacity.pdb_min_available,
            "currentHealthy": capacity.pdb_current_healthy,
            "disruptionsAllowed": capacity.pdb_disruptions_allowed,
        }

        candidates: List[dict] = []
        if include_pods:
            pool = [pod for pod in pods if node is None or pod.node_name == node]
            pool.sort(
                key=lambda pod: (
                    -_memory_bytes(pod.requests.get("memory", "0")),
                    -_cpu_millicores(pod.requests.get("cpu", "0")),
                    pod.name,
                )
            )
            for index, pod in enumerate(pool):
                allowed = index < capacity.pdb_disruptions_allowed
                candidates.append(
                    {
                        "pod_name": pod.name,
                        "node": pod.node_name,
                        "ready": pod.ready,
                        "requested_cpu_millicores": _cpu_millicores(pod.requests.get("cpu", "0")),
                        "requested_memory_bytes": _memory_bytes(pod.requests.get("memory", "0")),
                        "usage_cpu": pod.usage.get("cpu", "0"),
                        "usage_memory": pod.usage.get("memory", "0"),
                        "eviction_allowed": allowed,
                        "pdb_reason": (
                            "within %s allowance" % capacity.pdb_name
                            if allowed
                            else "%s allowance exhausted" % capacity.pdb_name
                        ),
                    }
                )

        selected = [
            {
                "pod_name": item["pod_name"],
                "freeable_cpu_millicores": item["requested_cpu_millicores"],
                "freeable_memory_bytes": item["requested_memory_bytes"],
            }
            for item in candidates
            if item["eviction_allowed"]
        ][: min(max_evictions, capacity.pdb_disruptions_allowed)]

        freed_cpu = sum(item["freeable_cpu_millicores"] for item in selected)
        freed_memory = sum(item["freeable_memory_bytes"] for item in selected)

        result = {
            "namespace": namespace,
            "generated_at": self.config.current_time,
            "nodes": node_payload,
            "quota": quota,
            "pdb": pdb,
            "candidates": candidates,
            "selected_evictions": selected,
            "projected_quota_headroom": {
                "requests.cpu": _fmt_cpu(headroom_cpu + freed_cpu),
                "requests.memory": _fmt_memory(headroom_memory + freed_memory),
                "persistentvolumeclaims": str(headroom_pvc),
            },
            "simulation_note": "projection only: no Pod is evicted and no PVC is deleted, resized or shrunk",
        }
        if claim is not None:
            result["storage_assessment"] = {
                "pvc": claim.name,
                "used_bytes": claim.used_bytes,
                "capacity_bytes": claim.capacity_bytes,
                "utilization_percent": self._percent(claim.used_bytes, claim.capacity_bytes),
                "note": "No PVC deletion, storage shrink or PVC eviction is proposed; storage capacity is fixed.",
            }
        return result


DATABASE_SCHEMA = [
    K8sCondition,
    Container,
    PodTemplate,
    DeploymentStrategy,
    RevisionEntry,
    Deployment,
    Pod,
    PersistentVolumeClaim,
    CompactorContainer,
    JobTemplate,
    CronJob,
    JobRun,
    ClusterApiEndpoint,
    ClusterNode,
    ClusterCapacity,
    ClusterControlState,
]

TOOL_CLASS = ClusterControl
