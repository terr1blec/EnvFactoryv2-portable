"""KubeDeck — Kubernetes cluster operations environment.

A faithful reproduction of the Kubernetes API and kubectl for the 5-node acme-prod
cluster. The agent plays on-call platform engineer: discover pre-seeded faults with
kubectl-style inspection, fix them with authentic mutations, and keep the stack
available over 120 simulated ticks.

All state lives in self.config (a Pydantic v2 model); every tool call consumes one
budget unit; time only moves via advance_time. The implementation is fully
deterministic: no random, no wall clock, no builtin hash().
"""

import base64
import json
import math
import re
from collections import Counter
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Deterministic helpers
# ---------------------------------------------------------------------------

def _fnv1a64(s: str) -> str:
    h = 14695981039346656037
    for ch in s:
        h ^= ord(ch)
        h = (h * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return format(h, "x")[-10:]


def _stable_hash(s: str) -> str:
    return _fnv1a64(s)


def _camel_to_snake(name: str) -> str:
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1).lower()


def _deep_camel_to_snake(obj):
    if isinstance(obj, dict):
        return {_camel_to_snake(k): _deep_camel_to_snake(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_deep_camel_to_snake(x) for x in obj]
    return obj


def _parse_cpu(value) -> int:
    """Parse a CPU quantity into millicores."""
    if isinstance(value, (int, float)):
        return int(value * 1000)
    s = str(value).strip().lower()
    if s.endswith("m"):
        return int(s[:-1])
    if s.endswith("n"):
        return max(1, int(float(s[:-1]) / 1_000_000))
    if s.endswith("u"):
        return max(1, int(float(s[:-1]) / 1_000))
    return int(float(s) * 1000)


def _parse_mem(value) -> int:
    """Parse a memory quantity into Mi."""
    if isinstance(value, (int, float)):
        return int(value)
    s = str(value).strip().upper()
    if s.endswith("KI"):
        return max(1, int(s[:-2]) // 1024)
    if s.endswith("MI"):
        return int(s[:-2])
    if s.endswith("GI"):
        return int(s[:-2]) * 1024
    if s.endswith("TI"):
        return int(s[:-2]) * 1024 * 1024
    if s.endswith("K"):
        return max(1, int(s[:-1]) // 1000)
    if s.endswith("M"):
        return int(s[:-1])
    if s.endswith("G"):
        return int(s[:-1]) * 1000
    if s.endswith("T"):
        return int(s[:-1]) * 1_000_000
    return int(s)


def _format_cpu(millicores: int) -> str:
    if millicores >= 1000 and millicores % 1000 == 0:
        return str(millicores // 1000)
    return f"{millicores}m"


def _format_mem(mi: int) -> str:
    if mi >= 1024 and mi % 1024 == 0:
        return f"{mi // 1024}Gi"
    if mi >= 1024:
        val = mi / 1024.0
        s = f"{val:.1f}"
        if s.endswith(".0"):
            s = s[:-2]
        return f"{s}Gi"
    return f"{mi}Mi"


def _parse_storage_to_mi(value) -> int:
    s = str(value).strip().upper()
    if s.endswith("KI"):
        return max(1, int(s[:-2]) // 1024)
    if s.endswith("MI"):
        return int(s[:-2])
    if s.endswith("GI"):
        return int(s[:-2]) * 1024
    if s.endswith("TI"):
        return int(s[:-2]) * 1024 * 1024
    if s.endswith("K"):
        return max(1, int(s[:-1]) // 1000)
    if s.endswith("M"):
        return int(s[:-1])
    if s.endswith("G"):
        return int(s[:-1]) * 1000
    if s.endswith("T"):
        return int(s[:-1]) * 1_000_000
    return int(s)


def _parse_ts(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _fmt_ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _add_seconds(ts: str, seconds: int) -> str:
    return _fmt_ts(_parse_ts(ts) + timedelta(seconds=seconds))


def _base36(n: int) -> str:
    chars = "0123456789abcdefghijklmnopqrstuvwxyz"
    if n == 0:
        return "0"
    out = ""
    while n:
        out = chars[n % 36] + out
        n //= 36
    return out


def _pct(value: int, s) -> int:
    """Resolve an IntOrString percentage (or absolute) against a value."""
    if isinstance(s, int):
        return s
    s = str(s)
    if s.endswith("%"):
        if value == 0:
            return 0
        return max(1, math.ceil(value * int(s[:-1]) / 100.0))
    return int(s)


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2 models)
# ---------------------------------------------------------------------------

class Taint(BaseModel):
    key: str = Field(default="", description="Taint key")
    value: str = Field(default="", description="Taint value")
    effect: str = Field(default="NoSchedule", description="NoSchedule | PreferNoSchedule | NoExecute")


class Toleration(BaseModel):
    key: str = Field(default="", description="Toleration key")
    operator: str = Field(default="Equal", description="Equal | Exists")
    value: str = Field(default="", description="Toleration value")
    effect: Optional[str] = Field(default=None, description="Taint effect tolerated")
    toleration_seconds: Optional[int] = Field(default=None, ge=0, description="Seconds to tolerate before eviction")


class EnvVarSource(BaseModel):
    config_map_key_ref: Optional[Dict[str, str]] = Field(default=None, description="ConfigMap key reference")
    secret_key_ref: Optional[Dict[str, str]] = Field(default=None, description="Secret key reference")


class EnvVar(BaseModel):
    name: str = Field(default="", description="Environment variable name")
    value: Optional[str] = Field(default=None, description="Literal value")
    value_from: Optional[EnvVarSource] = Field(default=None, description="Value source")


class ContainerPort(BaseModel):
    name: str = Field(default="", description="Port name")
    container_port: int = Field(default=0, ge=0, description="Container port number")
    protocol: str = Field(default="TCP", description="Protocol (TCP/UDP)")


class ContainerResources(BaseModel):
    requests: Dict[str, str] = Field(default={}, description="Resource requests (cpu/memory)")
    limits: Dict[str, str] = Field(default={}, description="Resource limits (cpu/memory)")


class Probe(BaseModel):
    probe_type: str = Field(default="", description="exec | httpGet | tcpSocket")
    initial_delay_seconds: int = Field(default=0, ge=0, description="Initial delay before probing")
    period_seconds: int = Field(default=10, ge=1, description="Probe period")
    failure_threshold: int = Field(default=3, ge=1, description="Consecutive failures before failure")
    success_threshold: int = Field(default=1, ge=1, description="Consecutive successes before success")
    timeout_seconds: int = Field(default=1, ge=1, description="Probe timeout")
    exec_command: List[str] = Field(default=[], description="Exec probe command")
    http_get_path: str = Field(default="", description="HTTP GET path")
    http_get_port: Optional[int] = Field(default=None, ge=0, description="HTTP GET port")
    tcp_socket_port: Optional[int] = Field(default=None, ge=0, description="TCP socket port")


class VolumeMount(BaseModel):
    name: str = Field(default="", description="Volume name")
    mount_path: str = Field(default="", description="Mount path")
    read_only: bool = Field(default=False, description="Read-only mount")
    sub_path: str = Field(default="", description="Sub-path within volume")


class Volume(BaseModel):
    name: str = Field(default="", description="Volume name")
    config_map: Optional[Dict[str, str]] = Field(default=None, description="ConfigMap source")
    secret: Optional[Dict[str, str]] = Field(default=None, description="Secret source")
    empty_dir: Optional[Dict[str, str]] = Field(default=None, description="emptyDir source")
    persistent_volume_claim: Optional[Dict[str, str]] = Field(default=None, description="PVC source")


class Container(BaseModel):
    name: str = Field(default="", description="Container name")
    image: str = Field(default="", description="Image reference")
    image_pull_policy: str = Field(default="IfNotPresent", description="Always | IfNotPresent | Never")
    command: List[str] = Field(default=[], description="Entrypoint override")
    args: List[str] = Field(default=[], description="Arguments")
    env: List[EnvVar] = Field(default=[], description="Environment variables")
    env_from: List[Dict[str, str]] = Field(default=[], description="ConfigMap/Secret env sources")
    ports: List[ContainerPort] = Field(default=[], description="Container ports")
    resources: ContainerResources = Field(default_factory=ContainerResources, description="Requests/limits")
    liveness_probe: Optional[Probe] = Field(default=None, description="Liveness probe")
    readiness_probe: Optional[Probe] = Field(default=None, description="Readiness probe")
    startup_probe: Optional[Probe] = Field(default=None, description="Startup probe")
    volume_mounts: List[VolumeMount] = Field(default=[], description="Volume mounts")


class ContainerStateWaiting(BaseModel):
    reason: str = Field(default="", description="Waiting reason")
    message: str = Field(default="", description="Waiting message")


class ContainerStateRunning(BaseModel):
    started_at: str = Field(default="", description="Start timestamp")


class ContainerStateTerminated(BaseModel):
    exit_code: int = Field(default=0, ge=0, description="Exit code")
    reason: str = Field(default="", description="Termination reason")
    message: str = Field(default="", description="Termination message")
    started_at: str = Field(default="", description="Start timestamp")
    finished_at: str = Field(default="", description="Finish timestamp")
    signal: int = Field(default=0, ge=0, description="Termination signal")
    container_id: str = Field(default="", description="Container ID")


class ContainerState(BaseModel):
    waiting: Optional[ContainerStateWaiting] = Field(default=None, description="Waiting state")
    running: Optional[ContainerStateRunning] = Field(default=None, description="Running state")
    terminated: Optional[ContainerStateTerminated] = Field(default=None, description="Terminated state")


class ContainerStatus(BaseModel):
    name: str = Field(default="", description="Container name")
    ready: bool = Field(default=False, description="Readiness")
    restart_count: int = Field(default=0, ge=0, description="Restart count")
    backoff_index: int = Field(default=0, ge=0, description="Exponential crash-loop backoff level (0 = fresh, 10s)")
    image: str = Field(default="", description="Image")
    image_id: str = Field(default="", description="Image ID")
    started: bool = Field(default=False, description="Started")
    state: ContainerState = Field(default_factory=ContainerState, description="Current state")
    last_state: ContainerState = Field(default_factory=ContainerState, description="Previous state")


class PodCondition(BaseModel):
    type: str = Field(default="", description="Condition type")
    status: str = Field(default="Unknown", description="True | False | Unknown")
    reason: str = Field(default="", description="Reason")
    message: str = Field(default="", description="Message")
    last_probe_time: Optional[str] = Field(default=None, description="Last probe time")
    last_transition_time: str = Field(default="", description="Last transition time")


class PodTemplateSpec(BaseModel):
    labels: Dict[str, str] = Field(default={}, description="Template labels")
    annotations: Dict[str, str] = Field(default={}, description="Template annotations")
    containers: List[Container] = Field(default=[], description="Main containers")
    init_containers: List[Container] = Field(default=[], description="Init containers")
    restart_policy: str = Field(default="Always", description="Restart policy")
    node_selector: Dict[str, str] = Field(default={}, description="Node selector")
    tolerations: List[Toleration] = Field(default=[], description="Tolerations")
    termination_grace_period_seconds: int = Field(default=30, ge=0, description="Termination grace period")
    active_deadline_seconds: Optional[int] = Field(default=None, ge=0, description="Active deadline")
    scheduler_name: str = Field(default="default-scheduler", description="Scheduler name")
    image_pull_secrets: List[Dict[str, str]] = Field(default=[], description="Image pull secrets")
    volumes: List[Volume] = Field(default=[], description="Volumes")


class Pod(BaseModel):
    name: str = Field(default="", description="Pod name")
    namespace: str = Field(default="default", description="Namespace")
    uid: str = Field(default="", description="Unique identifier")
    labels: Dict[str, str] = Field(default={}, description="Pod labels")
    annotations: Dict[str, str] = Field(default={}, description="Pod annotations")
    owner_references: List[Dict[str, str]] = Field(default=[], description="Controller references")
    containers: List[Container] = Field(default=[], description="Main containers")
    init_containers: List[Container] = Field(default=[], description="Init containers")
    restart_policy: str = Field(default="Always", description="Restart policy")
    node_name: str = Field(default="", description="Bound node")
    node_selector: Dict[str, str] = Field(default={}, description="Node selector")
    tolerations: List[Toleration] = Field(default=[], description="Tolerations")
    termination_grace_period_seconds: int = Field(default=30, ge=0, description="Termination grace period")
    active_deadline_seconds: Optional[int] = Field(default=None, ge=0, description="Active deadline")
    scheduler_name: str = Field(default="default-scheduler", description="Scheduler name")
    image_pull_secrets: List[Dict[str, str]] = Field(default=[], description="Image pull secrets")
    volumes: List[Volume] = Field(default=[], description="Volumes")
    status_phase: str = Field(default="Pending", description="Pod phase")
    status_conditions: List[PodCondition] = Field(default=[], description="Pod conditions")
    container_statuses: List[ContainerStatus] = Field(default=[], description="Container statuses")
    init_container_statuses: List[ContainerStatus] = Field(default=[], description="Init container statuses")
    host_ip: str = Field(default="", description="Host IP")
    pod_ip: str = Field(default="", description="Pod IP")
    qos_class: str = Field(default="BestEffort", description="QoS class")
    status_reason: str = Field(default="", description="Status reason (e.g. Evicted)")
    start_time: str = Field(default="", description="Start time")
    creation_timestamp: str = Field(default="", description="Creation timestamp")
    deletion_timestamp: Optional[str] = Field(default=None, description="Deletion timestamp")


class DeploymentCondition(BaseModel):
    type: str = Field(default="", description="Condition type")
    status: str = Field(default="Unknown", description="True | False | Unknown")
    reason: str = Field(default="", description="Reason")
    message: str = Field(default="", description="Message")
    last_transition_time: str = Field(default="", description="Last transition time")
    last_update_time: str = Field(default="", description="Last update time")


class Deployment(BaseModel):
    name: str = Field(default="", description="Deployment name")
    namespace: str = Field(default="default", description="Namespace")
    uid: str = Field(default="", description="Unique identifier")
    labels: Dict[str, str] = Field(default={}, description="Labels")
    annotations: Dict[str, str] = Field(default={}, description="Annotations")
    spec_replicas: int = Field(default=1, ge=0, description="Desired replicas")
    spec_selector: Dict[str, str] = Field(default={}, description="Label selector (matchLabels)")
    spec_template: PodTemplateSpec = Field(default_factory=PodTemplateSpec, description="Pod template")
    strategy_type: str = Field(default="RollingUpdate", description="RollingUpdate | Recreate")
    max_surge: str = Field(default="25%", description="Max surge (IntOrString)")
    max_unavailable: str = Field(default="25%", description="Max unavailable (IntOrString)")
    min_ready_seconds: int = Field(default=0, ge=0, description="Min ready seconds")
    revision_history_limit: int = Field(default=10, ge=0, description="Revision history limit")
    progress_deadline_seconds: int = Field(default=600, ge=0, description="Progress deadline seconds")
    paused: bool = Field(default=False, description="Paused")
    status_replicas: int = Field(default=0, ge=0, description="Total replicas")
    status_updated_replicas: int = Field(default=0, ge=0, description="Updated replicas")
    status_ready_replicas: int = Field(default=0, ge=0, description="Ready replicas")
    status_available_replicas: int = Field(default=0, ge=0, description="Available replicas")
    status_unavailable_replicas: int = Field(default=0, ge=0, description="Unavailable replicas")
    status_conditions: List[DeploymentCondition] = Field(default=[], description="Deployment conditions")
    revision: int = Field(default=0, ge=0, description="Current revision")
    rollout_start_tick: Optional[int] = Field(default=None, description="Tick the current rollout started")
    create_error_message: str = Field(default="", description="Latest pod creation error")
    creation_timestamp: str = Field(default="", description="Creation timestamp")
    deletion_timestamp: Optional[str] = Field(default=None, description="Deletion timestamp")


class ReplicaSet(BaseModel):
    name: str = Field(default="", description="ReplicaSet name")
    namespace: str = Field(default="default", description="Namespace")
    uid: str = Field(default="", description="Unique identifier")
    owner_references: List[Dict[str, str]] = Field(default=[], description="Controller references")
    spec_replicas: int = Field(default=0, ge=0, description="Desired replicas")
    spec_selector: Dict[str, str] = Field(default={}, description="Label selector")
    spec_template: PodTemplateSpec = Field(default_factory=PodTemplateSpec, description="Pod template")
    pod_template_hash: str = Field(default="", description="Pod template hash")
    revision: int = Field(default=0, ge=0, description="Revision")
    status_replicas: int = Field(default=0, ge=0, description="Created replicas")
    status_ready_replicas: int = Field(default=0, ge=0, description="Ready replicas")
    status_available_replicas: int = Field(default=0, ge=0, description="Available replicas")
    status_fully_labeled_replicas: int = Field(default=0, ge=0, description="Fully labeled replicas")
    status_observed_generation: int = Field(default=0, ge=0, description="Observed generation")
    creation_timestamp: str = Field(default="", description="Creation timestamp")
    deletion_timestamp: Optional[str] = Field(default=None, description="Deletion timestamp")


class ServicePort(BaseModel):
    name: str = Field(default="", description="Port name")
    protocol: str = Field(default="TCP", description="Protocol (TCP/UDP)")
    port: int = Field(default=0, ge=0, description="Service port")
    target_port: Optional[Union[int, str]] = Field(default=None, description="Target port (IntOrString)")
    node_port: Optional[int] = Field(default=None, ge=0, description="Node port")


class Service(BaseModel):
    name: str = Field(default="", description="Service name")
    namespace: str = Field(default="default", description="Namespace")
    uid: str = Field(default="", description="Unique identifier")
    labels: Dict[str, str] = Field(default={}, description="Labels")
    spec_type: str = Field(default="ClusterIP", description="ClusterIP | NodePort | LoadBalancer | ExternalName")
    spec_selector: Dict[str, str] = Field(default={}, description="Selector matching Pod labels")
    spec_ports: List[ServicePort] = Field(default=[], description="Service ports")
    cluster_ip: str = Field(default="", description="Cluster IP (None = headless)")
    cluster_ips: List[str] = Field(default=[], description="All cluster IPs")
    external_name: str = Field(default="", description="External name for ExternalName services")
    external_traffic_policy: str = Field(default="Cluster", description="Cluster | Local")
    internal_traffic_policy: str = Field(default="Cluster", description="Cluster | Local")
    allocate_load_balancer_node_ports: bool = Field(default=True, description="Allocate node ports for LoadBalancer")
    load_balancer_ingress: List[Dict[str, str]] = Field(default=[], description="LoadBalancer ingress addresses")
    creation_timestamp: str = Field(default="", description="Creation timestamp")
    deletion_timestamp: Optional[str] = Field(default=None, description="Deletion timestamp")


class EndpointSliceEndpointConditions(BaseModel):
    ready: bool = Field(default=False, description="Ready")
    serving: bool = Field(default=False, description="Serving")
    terminating: bool = Field(default=False, description="Terminating")


class EndpointSliceEndpoint(BaseModel):
    addresses: List[str] = Field(default=[], description="Endpoint addresses")
    conditions: EndpointSliceEndpointConditions = Field(default_factory=EndpointSliceEndpointConditions, description="Conditions")
    node_name: str = Field(default="", description="Node name")


class EndpointSlicePort(BaseModel):
    name: str = Field(default="", description="Port name")
    port: Optional[int] = Field(default=None, description="Port number")
    protocol: str = Field(default="TCP", description="Protocol")


class EndpointSlice(BaseModel):
    name: str = Field(default="", description="Slice name")
    namespace: str = Field(default="default", description="Namespace")
    labels: Dict[str, str] = Field(default={}, description="Labels")
    address_type: str = Field(default="IPv4", description="Address type")
    endpoints: List[EndpointSliceEndpoint] = Field(default=[], description="Endpoints")
    ports: List[EndpointSlicePort] = Field(default=[], description="Ports")


class ConfigMap(BaseModel):
    name: str = Field(default="", description="ConfigMap name")
    namespace: str = Field(default="default", description="Namespace")
    uid: str = Field(default="", description="Unique identifier")
    labels: Dict[str, str] = Field(default={}, description="Labels")
    data: Dict[str, str] = Field(default={}, description="String data")
    binary_data: Dict[str, str] = Field(default={}, description="Binary data")
    immutable: bool = Field(default=False, description="Immutable")
    creation_timestamp: str = Field(default="", description="Creation timestamp")
    deletion_timestamp: Optional[str] = Field(default=None, description="Deletion timestamp")


class Secret(BaseModel):
    name: str = Field(default="", description="Secret name")
    namespace: str = Field(default="default", description="Namespace")
    uid: str = Field(default="", description="Unique identifier")
    labels: Dict[str, str] = Field(default={}, description="Labels")
    type: str = Field(default="Opaque", description="Secret type")
    data: Dict[str, str] = Field(default={}, description="Base64-encoded data")
    string_data: Dict[str, str] = Field(default={}, description="Write-only plaintext data")
    immutable: bool = Field(default=False, description="Immutable")
    creation_timestamp: str = Field(default="", description="Creation timestamp")
    deletion_timestamp: Optional[str] = Field(default=None, description="Deletion timestamp")


class PersistentVolume(BaseModel):
    name: str = Field(default="", description="PV name")
    uid: str = Field(default="", description="Unique identifier")
    spec_capacity: Dict[str, str] = Field(default={}, description="Capacity")
    spec_access_modes: List[str] = Field(default=[], description="Access modes")
    persistent_volume_reclaim_policy: str = Field(default="Retain", description="Retain | Recycle | Delete")
    storage_class_name: str = Field(default="", description="Storage class")
    claim_ref: Optional[Dict[str, str]] = Field(default=None, description="Bound PVC reference")
    status_phase: str = Field(default="Available", description="Available | Bound | Released | Failed")
    node_affinity: str = Field(default="", description="Node the PV is local to")
    creation_timestamp: str = Field(default="", description="Creation timestamp")


class PersistentVolumeClaim(BaseModel):
    name: str = Field(default="", description="PVC name")
    namespace: str = Field(default="default", description="Namespace")
    uid: str = Field(default="", description="Unique identifier")
    spec_access_modes: List[str] = Field(default=[], description="Access modes")
    resources_requests_storage: str = Field(default="", description="Requested storage")
    storage_class_name: str = Field(default="", description="Storage class")
    volume_name: str = Field(default="", description="Bound volume name")
    status_phase: str = Field(default="Pending", description="Pending | Bound")
    status_capacity: Dict[str, str] = Field(default={}, description="Bound capacity")
    creation_timestamp: str = Field(default="", description="Creation timestamp")
    deletion_timestamp: Optional[str] = Field(default=None, description="Deletion timestamp")


class StorageClass(BaseModel):
    name: str = Field(default="", description="Storage class name")
    provisioner: str = Field(default="", description="Provisioner")
    reclaim_policy: str = Field(default="Delete", description="Retain | Delete")
    volume_binding_mode: str = Field(default="Immediate", description="Immediate | WaitForFirstConsumer")
    allow_volume_expansion: bool = Field(default=False, description="Allow volume expansion")


class StatefulSet(BaseModel):
    name: str = Field(default="", description="StatefulSet name")
    namespace: str = Field(default="default", description="Namespace")
    uid: str = Field(default="", description="Unique identifier")
    labels: Dict[str, str] = Field(default={}, description="Labels")
    annotations: Dict[str, str] = Field(default={}, description="Annotations")
    service_name: str = Field(default="", description="Governing service")
    spec_replicas: int = Field(default=1, ge=0, description="Desired replicas")
    spec_selector: Dict[str, str] = Field(default={}, description="Label selector")
    spec_template: PodTemplateSpec = Field(default_factory=PodTemplateSpec, description="Pod template")
    pod_management_policy: str = Field(default="OrderedReady", description="OrderedReady | Parallel")
    update_strategy_type: str = Field(default="RollingUpdate", description="RollingUpdate | OnDelete")
    update_partition: int = Field(default=0, ge=0, description="Update partition")
    volume_claim_templates: List[PersistentVolumeClaim] = Field(default=[], description="Volume claim templates")
    status_replicas: int = Field(default=0, ge=0, description="Created replicas")
    status_ready_replicas: int = Field(default=0, ge=0, description="Ready replicas")
    status_available_replicas: int = Field(default=0, ge=0, description="Available replicas")
    status_current_replicas: int = Field(default=0, ge=0, description="Current replicas")
    status_updated_replicas: int = Field(default=0, ge=0, description="Updated replicas")
    status_current_revision: str = Field(default="", description="Current revision")
    status_update_revision: str = Field(default="", description="Update revision")
    revision: int = Field(default=0, ge=0, description="Internal revision counter")
    creation_timestamp: str = Field(default="", description="Creation timestamp")
    deletion_timestamp: Optional[str] = Field(default=None, description="Deletion timestamp")


class JobCondition(BaseModel):
    type: str = Field(default="", description="Condition type")
    status: str = Field(default="Unknown", description="True | False | Unknown")
    reason: str = Field(default="", description="Reason")
    message: str = Field(default="", description="Message")
    last_transition_time: str = Field(default="", description="Last transition time")


class Job(BaseModel):
    name: str = Field(default="", description="Job name")
    namespace: str = Field(default="default", description="Namespace")
    uid: str = Field(default="", description="Unique identifier")
    labels: Dict[str, str] = Field(default={}, description="Labels")
    annotations: Dict[str, str] = Field(default={}, description="Annotations")
    spec_completions: int = Field(default=1, ge=1, description="Required completions")
    spec_parallelism: int = Field(default=1, ge=1, description="Parallelism")
    backoff_limit: int = Field(default=6, ge=0, description="Backoff limit")
    suspend: bool = Field(default=False, description="Suspended")
    ttl_seconds_after_finished: Optional[int] = Field(default=None, ge=0, description="TTL after finished")
    spec_template: PodTemplateSpec = Field(default_factory=PodTemplateSpec, description="Pod template")
    completion_mode: str = Field(default="NonIndexed", description="NonIndexed | Indexed")
    status_active: int = Field(default=0, ge=0, description="Active pods")
    status_succeeded: int = Field(default=0, ge=0, description="Succeeded pods")
    status_failed: int = Field(default=0, ge=0, description="Failed pods")
    status_ready: int = Field(default=0, ge=0, description="Ready pods")
    start_time: Optional[str] = Field(default=None, description="Start time")
    completion_time: Optional[str] = Field(default=None, description="Completion time")
    status_conditions: List[JobCondition] = Field(default=[], description="Job conditions")
    pod_seq: int = Field(default=0, ge=0, description="Internal pod sequence counter")
    creation_timestamp: str = Field(default="", description="Creation timestamp")
    deletion_timestamp: Optional[str] = Field(default=None, description="Deletion timestamp")


class ResourceQuota(BaseModel):
    name: str = Field(default="", description="Quota name")
    namespace: str = Field(default="default", description="Namespace")
    uid: str = Field(default="", description="Unique identifier")
    labels: Dict[str, str] = Field(default={}, description="Labels")
    spec_hard: Dict[str, str] = Field(default={}, description="Hard limits")
    spec_scopes: List[str] = Field(default=[], description="Scopes")
    spec_scope_selector: Dict[str, str] = Field(default={}, description="Scope selector")
    status_hard: Dict[str, str] = Field(default={}, description="Hard limits in effect")
    status_used: Dict[str, str] = Field(default={}, description="Current usage")
    creation_timestamp: str = Field(default="", description="Creation timestamp")
    deletion_timestamp: Optional[str] = Field(default=None, description="Deletion timestamp")


class MetricTarget(BaseModel):
    type: str = Field(default="Utilization", description="Utilization | AverageValue")
    average_utilization: Optional[int] = Field(default=None, ge=0, description="Average utilization percentage")
    average_value: Optional[str] = Field(default=None, description="Average value")


class MetricResource(BaseModel):
    name: str = Field(default="cpu", description="Resource name (cpu | memory)")
    target: MetricTarget = Field(default_factory=MetricTarget, description="Target")


class HPAMetric(BaseModel):
    type: str = Field(default="Resource", description="Resource | Pods | Object")
    resource: Optional[MetricResource] = Field(default=None, description="Resource metric")
    pods: Optional[Dict[str, str]] = Field(default=None, description="Pods metric")
    object_metric: Optional[Dict[str, str]] = Field(default=None, description="Object metric")


class HPACurrentMetricResource(BaseModel):
    name: str = Field(default="cpu", description="Resource name")
    utilization: float = Field(default=0.0, ge=0, description="Current utilization percentage")


class HPACurrentMetric(BaseModel):
    type: str = Field(default="Resource", description="Metric type")
    resource: HPACurrentMetricResource = Field(default_factory=HPACurrentMetricResource, description="Resource metric")


class HPACondition(BaseModel):
    type: str = Field(default="", description="Condition type")
    status: str = Field(default="Unknown", description="True | False | Unknown")
    reason: str = Field(default="", description="Reason")
    message: str = Field(default="", description="Message")
    last_transition_time: str = Field(default="", description="Last transition time")


class HorizontalPodAutoscaler(BaseModel):
    name: str = Field(default="", description="HPA name")
    namespace: str = Field(default="default", description="Namespace")
    uid: str = Field(default="", description="Unique identifier")
    labels: Dict[str, str] = Field(default={}, description="Labels")
    scale_target_ref: Dict[str, str] = Field(default={}, description="Scale target reference")
    min_replicas: int = Field(default=1, ge=1, description="Minimum replicas")
    max_replicas: int = Field(default=10, ge=1, description="Maximum replicas")
    spec_metrics: List[HPAMetric] = Field(default=[], description="Metrics")
    spec_behavior: Dict[str, str] = Field(default={}, description="Scale behavior")
    status_current_replicas: int = Field(default=0, ge=0, description="Current replicas")
    status_desired_replicas: int = Field(default=0, ge=0, description="Desired replicas")
    last_scale_time: Optional[str] = Field(default=None, description="Last scale time")
    status_current_metrics: List[HPACurrentMetric] = Field(default=[], description="Current metrics")
    status_conditions: List[HPACondition] = Field(default=[], description="HPA conditions")
    creation_timestamp: str = Field(default="", description="Creation timestamp")
    deletion_timestamp: Optional[str] = Field(default=None, description="Deletion timestamp")


class IngressBackendServicePort(BaseModel):
    name: str = Field(default="", description="Port name")
    number: Optional[int] = Field(default=None, ge=0, description="Port number")


class IngressBackendService(BaseModel):
    name: str = Field(default="", description="Service name")
    port: IngressBackendServicePort = Field(default_factory=IngressBackendServicePort, description="Service port")


class IngressBackend(BaseModel):
    service: IngressBackendService = Field(default_factory=IngressBackendService, description="Service backend")


class HTTPIngressPath(BaseModel):
    path: str = Field(default="/", description="Path")
    path_type: str = Field(default="Prefix", description="Prefix | Exact | ImplementationSpecific")
    backend: IngressBackend = Field(default_factory=IngressBackend, description="Backend")


class HTTPIngressRuleValue(BaseModel):
    paths: List[HTTPIngressPath] = Field(default=[], description="Paths")


class IngressRule(BaseModel):
    host: str = Field(default="", description="Host")
    http: Optional[HTTPIngressRuleValue] = Field(default=None, description="HTTP rules")


class IngressTLS(BaseModel):
    hosts: List[str] = Field(default=[], description="Hosts")
    secret_name: str = Field(default="", description="TLS secret name")


class Ingress(BaseModel):
    name: str = Field(default="", description="Ingress name")
    namespace: str = Field(default="default", description="Namespace")
    uid: str = Field(default="", description="Unique identifier")
    labels: Dict[str, str] = Field(default={}, description="Labels")
    ingress_class_name: str = Field(default="", description="Ingress class name")
    spec_rules: List[IngressRule] = Field(default=[], description="Rules")
    spec_tls: List[IngressTLS] = Field(default=[], description="TLS config")
    load_balancer_ingress: List[Dict[str, str]] = Field(default=[], description="LoadBalancer ingress addresses")
    creation_timestamp: str = Field(default="", description="Creation timestamp")
    deletion_timestamp: Optional[str] = Field(default=None, description="Deletion timestamp")


class Event(BaseModel):
    type: str = Field(default="Normal", description="Normal | Warning")
    reason: str = Field(default="", description="Event reason")
    message: str = Field(default="", description="Event message")
    source_component: str = Field(default="", description="Emitting component")
    involved_object: Dict[str, str] = Field(default={}, description="Involved object")
    count: int = Field(default=1, ge=0, description="Occurrence count")
    first_timestamp: str = Field(default="", description="First occurrence")
    last_timestamp: str = Field(default="", description="Most recent occurrence")
    tick: int = Field(default=0, ge=0, description="Simulated tick of last occurrence")


class Namespace(BaseModel):
    name: str = Field(default="", description="Namespace name")
    uid: str = Field(default="", description="Unique identifier")
    phase: str = Field(default="Active", description="Active | Terminating")
    labels: Dict[str, str] = Field(default={}, description="Labels")
    created_at: str = Field(default="", description="Creation timestamp")


class NodeCondition(BaseModel):
    type: str = Field(default="", description="Condition type")
    status: str = Field(default="Unknown", description="True | False | Unknown")
    reason: str = Field(default="", description="Reason")
    message: str = Field(default="", description="Message")
    last_heartbeat_time: str = Field(default="", description="Last heartbeat")
    last_transition_time: str = Field(default="", description="Last transition")


class NodeAddress(BaseModel):
    type: str = Field(default="", description="Address type")
    address: str = Field(default="", description="Address")


class Node(BaseModel):
    name: str = Field(default="", description="Node name")
    uid: str = Field(default="", description="Unique identifier")
    labels: Dict[str, str] = Field(default={}, description="Labels")
    spec_unschedulable: bool = Field(default=False, description="Cordoned")
    spec_taints: List[Taint] = Field(default=[], description="Taints")
    status_phase: str = Field(default="Running", description="Node phase")
    status_conditions: List[NodeCondition] = Field(default=[], description="Conditions")
    status_addresses: List[NodeAddress] = Field(default=[], description="Addresses")
    status_capacity: Dict[str, str] = Field(default={}, description="Capacity")
    status_allocatable: Dict[str, str] = Field(default={}, description="Allocatable")
    status_node_info: Dict[str, str] = Field(default={}, description="Node info")
    creation_timestamp: str = Field(default="", description="Creation timestamp")


class KubeDeckState(BaseModel):
    """Top-level scenario model holding the full KubeDeck state."""
    cluster_name: str = Field(default="acme-prod", description="Fixed cluster name")
    kubernetes_version: str = Field(default="v1.31.0", description="Kubernetes version")
    dns_domain: str = Field(default="cluster.local", description="Cluster DNS domain")
    service_cluster_ip_range: str = Field(default="10.96.0.0/12", description="Service cluster IP CIDR")
    node_port_range: str = Field(default="30000-32767", description="Overall NodePort range")
    node_port_static_band: str = Field(default="30000-30085", description="Static NodePort band")
    node_port_dynamic_band: str = Field(default="30086-32767", description="Dynamic NodePort band")
    current_tick: int = Field(default=0, ge=0, description="Current simulated tick")
    total_ticks: int = Field(default=120, ge=0, description="Total ticks in the scenario")
    budget_used_this_shift: int = Field(default=0, ge=0, description="Tool calls used this shift")
    budget_limit_shift: int = Field(default=60, ge=0, description="Tool calls allowed per shift")
    budget_bank: int = Field(default=0, ge=0, description="Carried-over budget bank")
    current_time: str = Field(default="2026-06-01T08:00:00Z", description="Current simulated time (RFC3339)")
    namespaces: Dict[str, Namespace] = Field(default={}, description="Namespaces keyed by name")
    nodes: Dict[str, Node] = Field(default={}, description="Nodes keyed by name")
    pods: Dict[str, Pod] = Field(default={}, description="Pods keyed by namespace/name")
    deployments: Dict[str, Deployment] = Field(default={}, description="Deployments keyed by namespace/name")
    replicasets: Dict[str, ReplicaSet] = Field(default={}, description="ReplicaSets keyed by namespace/name")
    statefulsets: Dict[str, StatefulSet] = Field(default={}, description="StatefulSets keyed by namespace/name")
    jobs: Dict[str, Job] = Field(default={}, description="Jobs keyed by namespace/name")
    services: Dict[str, Service] = Field(default={}, description="Services keyed by namespace/name")
    endpointslices: Dict[str, EndpointSlice] = Field(default={}, description="EndpointSlices keyed by namespace/name")
    configmaps: Dict[str, ConfigMap] = Field(default={}, description="ConfigMaps keyed by namespace/name")
    secrets: Dict[str, Secret] = Field(default={}, description="Secrets keyed by namespace/name")
    pvs: Dict[str, PersistentVolume] = Field(default={}, description="PersistentVolumes keyed by name")
    pvcs: Dict[str, PersistentVolumeClaim] = Field(default={}, description="PersistentVolumeClaims keyed by namespace/name")
    storageclasses: Dict[str, StorageClass] = Field(default={}, description="StorageClasses keyed by name")
    resourcequotas: Dict[str, ResourceQuota] = Field(default={}, description="ResourceQuotas keyed by namespace/name")
    hpas: Dict[str, HorizontalPodAutoscaler] = Field(default={}, description="HPAs keyed by namespace/name")
    ingresses: Dict[str, Ingress] = Field(default={}, description="Ingresses keyed by namespace/name")
    events: List[Event] = Field(default=[], description="Event list (retained ~1 hour)")
    availability_history: List[float] = Field(default=[], description="Per-tick availability scores")
    next_uid: int = Field(default=1, ge=0, description="Next UID counter")
    next_pod_seq: int = Field(default=1, ge=0, description="Next pod name suffix counter")
    next_cluster_ip_index: int = Field(default=0, ge=0, description="Cluster IP allocation counter")
    next_node_port: int = Field(default=30086, ge=0, description="NodePort allocation counter")
    next_ip_seq: int = Field(default=1, ge=0, description="Pod IP suffix counter")


DATABASE_SCHEMA = [
    Taint, Toleration, EnvVarSource, EnvVar, ContainerPort, ContainerResources,
    Probe, VolumeMount, Volume, Container, ContainerStateWaiting, ContainerStateRunning,
    ContainerStateTerminated, ContainerState, ContainerStatus, PodCondition, PodTemplateSpec,
    Pod, DeploymentCondition, Deployment, ReplicaSet, ServicePort, Service,
    EndpointSliceEndpointConditions, EndpointSliceEndpoint, EndpointSlicePort, EndpointSlice,
    ConfigMap, Secret, PersistentVolume, PersistentVolumeClaim, StorageClass, StatefulSet,
    JobCondition, Job, ResourceQuota, MetricTarget, MetricResource, HPAMetric,
    HPACurrentMetricResource, HPACurrentMetric, HPACondition, HorizontalPodAutoscaler,
    IngressBackendServicePort, IngressBackendService, IngressBackend, HTTPIngressPath,
    HTTPIngressRuleValue, IngressRule, IngressTLS, Ingress, Event, Namespace, NodeCondition,
    NodeAddress, Node, KubeDeckState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class KubeDeck:
    """KubeDeck — Kubernetes Cluster Operations Environment."""

    RESOURCE_TYPES = {
        "deployments": ("deployment", "apps", "deployments"),
        "deployment": ("deployment", "apps", "deployments"),
        "pods": ("pod", "", "pods"),
        "pod": ("pod", "", "pods"),
        "services": ("service", "", "services"),
        "service": ("service", "", "services"),
        "nodes": ("node", "", "nodes"),
        "node": ("node", "", "nodes"),
        "namespaces": ("namespace", "", "namespaces"),
        "namespace": ("namespace", "", "namespaces"),
        "endpointslices": ("endpointslice", "discovery.k8s.io", "endpointslices"),
        "endpointslice": ("endpointslice", "discovery.k8s.io", "endpointslices"),
        "configmaps": ("configmap", "", "configmaps"),
        "configmap": ("configmap", "", "configmaps"),
        "secrets": ("secret", "", "secrets"),
        "secret": ("secret", "", "secrets"),
        "pvcs": ("persistentvolumeclaim", "", "persistentvolumeclaims"),
        "pvc": ("persistentvolumeclaim", "", "persistentvolumeclaims"),
        "persistentvolumeclaims": ("persistentvolumeclaim", "", "persistentvolumeclaims"),
        "persistentvolumeclaim": ("persistentvolumeclaim", "", "persistentvolumeclaims"),
        "pvs": ("persistentvolume", "", "persistentvolumes"),
        "pv": ("persistentvolume", "", "persistentvolumes"),
        "persistentvolumes": ("persistentvolume", "", "persistentvolumes"),
        "persistentvolume": ("persistentvolume", "", "persistentvolumes"),
        "storageclasses": ("storageclass", "storage.k8s.io", "storageclasses"),
        "storageclass": ("storageclass", "storage.k8s.io", "storageclasses"),
        "statefulsets": ("statefulset", "apps", "statefulsets"),
        "statefulset": ("statefulset", "apps", "statefulsets"),
        "jobs": ("job", "batch", "jobs"),
        "job": ("job", "batch", "jobs"),
        "resourcequotas": ("resourcequota", "", "resourcequotas"),
        "resourcequota": ("resourcequota", "", "resourcequotas"),
        "horizontalpodautoscalers": ("horizontalpodautoscaler", "autoscaling", "horizontalpodautoscalers"),
        "horizontalpodautoscaler": ("horizontalpodautoscaler", "autoscaling", "horizontalpodautoscalers"),
        "hpa": ("horizontalpodautoscaler", "autoscaling", "horizontalpodautoscalers"),
        "hpas": ("horizontalpodautoscaler", "autoscaling", "horizontalpodautoscalers"),
        "ingresses": ("ingress", "networking.k8s.io", "ingresses"),
        "ingress": ("ingress", "networking.k8s.io", "ingresses"),
        "replicasets": ("replicaset", "apps", "replicasets"),
        "replicaset": ("replicaset", "apps", "replicasets"),
        "events": ("event", "", "events"),
        "event": ("event", "", "events"),
    }

    MISSING_IMAGES = {
        "registry.acme.local/api:v2.1",
        "registry.acme.local/migrate:v3.0",
    }

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = KubeDeckState(**config)
        if not self.config.pods and not self.config.deployments and not self.config.nodes:
            self._seed()

    # ------------------------------------------------------------------
    # Budget / time bookkeeping helpers
    # ------------------------------------------------------------------

    def _spend_budget(self) -> bool:
        if self.config.budget_used_this_shift < self.config.budget_limit_shift:
            self.config.budget_used_this_shift += 1
            return True
        if self.config.budget_bank > 0:
            self.config.budget_bank -= 1
            return True
        return False

    def _shift_rollover(self) -> None:
        leftover = max(0, self.config.budget_limit_shift - self.config.budget_used_this_shift)
        self.config.budget_bank = min(120, self.config.budget_bank + leftover)
        self.config.budget_used_this_shift = 0

    def _next_uid(self) -> str:
        uid = f"{self.config.next_uid:020d}"
        self.config.next_uid += 1
        return uid

    def _now(self) -> str:
        return self.config.current_time

    def _tick_timestamp(self, tick: int) -> str:
        return _add_seconds(self.config.current_time, (tick - self.config.current_tick) * 300)

    def _age(self, ts: str) -> str:
        try:
            secs = max(0, int((_parse_ts(self._now()) - _parse_ts(ts)).total_seconds()))
        except Exception:
            return "0s"
        if secs < 60:
            return f"{secs}s"
        if secs < 3600:
            return f"{secs // 60}m"
        if secs < 86400:
            return f"{secs // 3600}h"
        return f"{secs // 86400}d"

    def _ts_delta_seconds(self, from_ts: str, to_ts: str) -> int:
        try:
            return max(0, int((_parse_ts(to_ts) - _parse_ts(from_ts)).total_seconds()))
        except Exception:
            return 0

    def _emit(self, etype: str, reason: str, message: str, involved: dict, component: str, tick: Optional[int] = None):
        if tick is None:
            tick = self.config.current_tick
        ts = self._tick_timestamp(tick)
        involved = dict(involved)
        involved.setdefault("namespace", "")
        for ev in reversed(self.config.events):
            if (ev.type == etype and ev.reason == reason and ev.message == message
                    and ev.involved_object.get("kind") == involved.get("kind")
                    and ev.involved_object.get("name") == involved.get("name")
                    and ev.source_component == component):
                ev.count += 1
                ev.last_timestamp = ts
                ev.tick = tick
                return ev
        ev = Event(type=etype, reason=reason, message=message, involved_object=involved,
                   source_component=component, count=1, first_timestamp=ts, last_timestamp=ts, tick=tick)
        self.config.events.append(ev)
        return ev

    def _purge_old_events(self, tick: int) -> None:
        cutoff = _add_seconds(self._tick_timestamp(tick), -3600)
        self.config.events = [e for e in self.config.events if e.last_timestamp >= cutoff]

    # ------------------------------------------------------------------
    # Seeding
    # ------------------------------------------------------------------

    def _seed(self) -> None:
        t = self._now()
        for ns in ["default", "kube-system", "kube-node-lease", "kube-public", "billing"]:
            self.config.namespaces[ns] = Namespace(
                name=ns, uid=self._next_uid(), phase="Active",
                labels={"kubernetes.io/metadata.name": ns}, created_at=t)

        self.config.storageclasses["standard"] = StorageClass(
            name="standard", provisioner="kubernetes.io/no-provisioner", reclaim_policy="Retain",
            volume_binding_mode="Immediate", allow_volume_expansion=False)
        self.config.storageclasses["local-path"] = StorageClass(
            name="local-path", provisioner="rancher.io/local-path", reclaim_policy="Delete",
            volume_binding_mode="WaitForFirstConsumer", allow_volume_expansion=True)

        nodes = [
            ("node-1", "zone-a", 4000, 8192, 7372, []),
            ("node-2", "zone-a", 2000, 4096, 3481, []),
            ("node-3", "zone-b", 4000, 8192, 7372, [Taint(key="spot", value="true", effect="NoSchedule")]),
            ("node-4", "zone-b", 2000, 4096, 3481, []),
            ("node-5", "zone-c", 4000, 8192, 7372, []),
        ]
        for i, (name, zone, cpu, mem, alloc_mem, taints) in enumerate(nodes):
            labels = {
                "kubernetes.io/hostname": name,
                "node-role.kubernetes.io/worker": "",
                "topology.kubernetes.io/zone": zone,
            }
            node = Node(
                name=name, uid=self._next_uid(), labels=labels, spec_taints=taints,
                status_conditions=[NodeCondition(type="Ready", status="True", reason="KubeletReady",
                                                 message="kubelet is posting ready status",
                                                 last_heartbeat_time=t, last_transition_time=t)],
                status_addresses=[
                    NodeAddress(type="Hostname", address=name),
                    NodeAddress(type="InternalIP", address=f"10.0.{i + 1}.10"),
                    NodeAddress(type="ExternalIP", address=f"203.0.{i + 1}.10"),
                ],
                status_capacity={"cpu": _format_cpu(cpu), "memory": f"{mem}Mi", "ephemeral-storage": "50Gi", "pods": "110"},
                status_allocatable={"cpu": _format_cpu(cpu), "memory": f"{alloc_mem}Mi", "ephemeral-storage": "50Gi", "pods": "110"},
                status_node_info={"kubeletVersion": "v1.31.0", "osImage": "Ubuntu 22.04.4 LTS",
                                  "containerRuntimeVersion": "containerd://1.7.18"},
                creation_timestamp=t)
            self.config.nodes[name] = node

        for i in range(1, 4):
            self.config.pvs[f"pv-local-{i}"] = PersistentVolume(
                name=f"pv-local-{i}", uid=self._next_uid(), spec_capacity={"storage": "5Gi"},
                spec_access_modes=["ReadWriteOnce"], persistent_volume_reclaim_policy="Delete",
                storage_class_name="local-path", status_phase="Available", node_affinity=f"node-{i}",
                creation_timestamp=t)

        self.config.configmaps["default/app-config"] = ConfigMap(
            name="app-config", namespace="default", uid=self._next_uid(),
            data={"API_IMAGE_TAG": "v2.2", "DB_HOST": "redis", "DB_USER": "acme", "DB_PASS": "ch4ng3m3"},
            creation_timestamp=t)

        # Services
        self.config.services["default/frontend"] = Service(
            name="frontend", namespace="default", uid=self._next_uid(),
            spec_type="ClusterIP", spec_selector={"app": "web"},
            spec_ports=[ServicePort(name="http", protocol="TCP", port=80, target_port=80)],
            creation_timestamp=t)
        self.config.services["default/backend"] = Service(
            name="backend", namespace="default", uid=self._next_uid(),
            spec_type="ClusterIP", spec_selector={"app": "backend"},
            spec_ports=[ServicePort(name="http", protocol="TCP", port=8080, target_port=8080)],
            creation_timestamp=t)
        self.config.services["default/redis"] = Service(
            name="redis", namespace="default", uid=self._next_uid(),
            spec_type="ClusterIP", cluster_ip="None", cluster_ips=["None"], spec_selector={"app": "redis"},
            spec_ports=[ServicePort(name="redis", protocol="TCP", port=6379, target_port=6379)],
            creation_timestamp=t)
        self.config.services["default/frontend-lb"] = Service(
            name="frontend-lb", namespace="default", uid=self._next_uid(),
            spec_type="LoadBalancer", spec_selector={"app": "frontend"},
            spec_ports=[ServicePort(name="http", protocol="TCP", port=80, target_port=80)],
            creation_timestamp=t)

        # frontend Deployment (bad env DB_HOST=redis-db, no resource requests)
        frontend_tpl = PodTemplateSpec(
            labels={"app": "frontend"},
            containers=[Container(
                name="nginx", image="nginx:1.25", image_pull_policy="IfNotPresent",
                env=[EnvVar(name="DB_HOST", value="redis-db")],
                ports=[ContainerPort(name="http", container_port=80, protocol="TCP")],
                readiness_probe=Probe(probe_type="httpGet", http_get_path="/", http_get_port=80,
                                      initial_delay_seconds=0, period_seconds=10,
                                      failure_threshold=3, success_threshold=1, timeout_seconds=1),
            )],
        )
        self.config.deployments["default/frontend"] = Deployment(
            name="frontend", namespace="default", uid=self._next_uid(),
            spec_replicas=3, spec_selector={"app": "frontend"}, spec_template=frontend_tpl,
            creation_timestamp=t)

        # backend Deployment (bad image v2.1)
        backend_tpl = PodTemplateSpec(
            labels={"app": "backend"},
            containers=[Container(
                name="api", image="registry.acme.local/api:v2.1", image_pull_policy="IfNotPresent",
                ports=[ContainerPort(name="http", container_port=8080, protocol="TCP")],
                resources=ContainerResources(requests={"cpu": "100m", "memory": "128Mi"}),
            )],
        )
        self.config.deployments["default/backend"] = Deployment(
            name="backend", namespace="default", uid=self._next_uid(),
            spec_replicas=2, spec_selector={"app": "backend"}, spec_template=backend_tpl,
            creation_timestamp=t)

        # redis StatefulSet (wrong storageClass + wrong readiness probe)
        redis_tpl = PodTemplateSpec(
            labels={"app": "redis"},
            containers=[Container(
                name="redis", image="redis:7.2", image_pull_policy="IfNotPresent",
                ports=[ContainerPort(name="redis", container_port=6379, protocol="TCP")],
                resources=ContainerResources(requests={"cpu": "100m", "memory": "128Mi"}),
                readiness_probe=Probe(probe_type="httpGet", http_get_path="/", http_get_port=6379,
                                      initial_delay_seconds=0, period_seconds=10,
                                      failure_threshold=3, success_threshold=1, timeout_seconds=1),
                volume_mounts=[VolumeMount(name="redis-data", mount_path="/data")],
            )],
            volumes=[Volume(name="redis-data", persistent_volume_claim={"claimName": "redis-data-redis-0"})],
        )
        self.config.statefulsets["default/redis"] = StatefulSet(
            name="redis", namespace="default", uid=self._next_uid(), service_name="redis",
            spec_replicas=1, spec_selector={"app": "redis"}, spec_template=redis_tpl,
            volume_claim_templates=[PersistentVolumeClaim(
                name="redis-data", namespace="default", spec_access_modes=["ReadWriteOnce"],
                resources_requests_storage="1Gi", storage_class_name="standard")],
            creation_timestamp=t)

        # invoice-worker Deployment (billing, 3 replicas exceeds quota)
        worker_tpl = PodTemplateSpec(
            labels={"app": "invoice-worker"},
            containers=[Container(
                name="worker", image="registry.acme.local/worker:v1", image_pull_policy="IfNotPresent",
                resources=ContainerResources(requests={"cpu": "200m", "memory": "128Mi"}),
            )],
        )
        self.config.deployments["billing/invoice-worker"] = Deployment(
            name="invoice-worker", namespace="billing", uid=self._next_uid(),
            spec_replicas=3, spec_selector={"app": "invoice-worker"}, spec_template=worker_tpl,
            creation_timestamp=t)

        # db-backup Job (billing, missing secret db-creds)
        backup_tpl = PodTemplateSpec(
            labels={"job-name": "db-backup"},
            init_containers=[Container(
                name="load-schema", image="busybox:1.36", image_pull_policy="IfNotPresent",
                command=["sh", "-c", "echo loading schema..."],
                volume_mounts=[VolumeMount(name="db-creds", mount_path="/etc/db-creds", read_only=True)],
            )],
            containers=[Container(
                name="backup", image="busybox:1.36", image_pull_policy="IfNotPresent",
                command=["sh", "-c", "echo backup ok && sleep 5"],
            )],
            restart_policy="Never",
            volumes=[Volume(name="db-creds", secret={"secretName": "db-creds"})],
        )
        self.config.jobs["billing/db-backup"] = Job(
            name="db-backup", namespace="billing", uid=self._next_uid(),
            spec_completions=3, spec_parallelism=2, backoff_limit=6, spec_template=backup_tpl,
            creation_timestamp=t)

        # billing ResourceQuota
        self.config.resourcequotas["billing/billing-quota"] = ResourceQuota(
            name="billing-quota", namespace="billing", uid=self._next_uid(),
            spec_hard={"pods": "2", "requests.cpu": "500m", "requests.memory": "512Mi"},
            creation_timestamp=t)

        # frontend HPA
        self.config.hpas["default/frontend-hpa"] = HorizontalPodAutoscaler(
            name="frontend-hpa", namespace="default", uid=self._next_uid(),
            scale_target_ref={"apiVersion": "apps/v1", "kind": "Deployment", "name": "frontend"},
            min_replicas=2, max_replicas=6,
            spec_metrics=[HPAMetric(type="Resource", resource=MetricResource(
                name="cpu", target=MetricTarget(type="Utilization", average_utilization=60)))],
            creation_timestamp=t)

        # checkout Ingress
        self.config.ingresses["default/checkout"] = Ingress(
            name="checkout", namespace="default", uid=self._next_uid(), ingress_class_name="nginx",
            spec_rules=[IngressRule(
                host="checkout.acme.example",
                http=HTTPIngressRuleValue(paths=[HTTPIngressPath(
                    path="/", path_type="Prefix",
                    backend=IngressBackend(service=IngressBackendService(
                        name="frontend", port=IngressBackendServicePort(number=80))))]))],
            creation_timestamp=t)

        # Initial reconciliation so the cluster starts in the seeded fault state.
        self._reconcile_controllers(0)
        self._schedule_pending_pods(0)
        # Pin the initial redis-0 pod to node-1 (seeded running state): redis is the
        # ReadWriteOnce-PVC trap during the node-1 maintenance window (t=40-56).
        redis_pod = self.config.pods.get("default/redis-0")
        if redis_pod is not None and redis_pod.node_name != "node-1":
            node1 = self.config.nodes["node-1"]
            redis_pod.node_name = "node-1"
            redis_pod.host_ip = next((a.address for a in node1.status_addresses if a.type == "InternalIP"), "")
            redis_pod.pod_ip = f"10.244.1.{self.config.next_ip_seq}"
            self.config.next_ip_seq += 1
            self.config.events = [e for e in self.config.events
                                  if not (e.involved_object.get("kind") == "Pod"
                                          and e.involved_object.get("name") == "redis-0"
                                          and e.reason == "Scheduled")]
            self._emit("Normal", "Scheduled", "Successfully assigned default/redis-0 to node-1",
                       {"kind": "Pod", "name": "redis-0", "namespace": "default"},
                       "default-scheduler", 0)
        self._run_kubelet(0)
        self._reconcile_hpas(0)
        self._reconcile_services(0)
        self._recompute_all_quotas()
        self.config.availability_history.append(self._availability())

    # ------------------------------------------------------------------
    # Small internal helpers
    # ------------------------------------------------------------------

    def _template_hash(self, template: PodTemplateSpec) -> str:
        data = json.dumps(template.model_dump(exclude_none=True), sort_keys=True, separators=(",", ":"))
        return _stable_hash(data)

    def _qos_class(self, containers: List[Container]) -> str:
        if not containers:
            return "BestEffort"
        for c in containers:
            req = c.resources.requests or {}
            lim = c.resources.limits or {}
            if not req and not lim:
                return "BestEffort"
            if not req or not lim:
                return "Burstable"
            if set(req.keys()) != set(lim.keys()):
                return "Burstable"
            for k in req:
                if req[k] != lim.get(k):
                    return "Burstable"
        return "Guaranteed"

    def _image_present(self, image: str) -> bool:
        return image not in self.MISSING_IMAGES

    def _tolerates(self, pod: Pod, taint: Taint) -> bool:
        for tol in pod.tolerations:
            if tol.operator == "Exists":
                if tol.key != "" and tol.key != taint.key:
                    continue
                if tol.effect is not None and tol.effect != taint.effect:
                    continue
                return True
            else:
                if tol.key != taint.key:
                    continue
                if tol.value != taint.value:
                    continue
                if tol.effect is not None and tol.effect != taint.effect:
                    continue
                return True
        return False

    def _pod_requests(self, pod: Pod):
        cpu = 0
        mem = 0
        for c in list(pod.containers) + list(pod.init_containers):
            cpu += _parse_cpu(c.resources.requests.get("cpu", "0"))
            mem += _parse_mem(c.resources.requests.get("memory", "0"))
        return cpu, mem

    def _node_used(self, node_name: str):
        cpu = 0
        mem = 0
        pods = 0
        for p in self.config.pods.values():
            if p.node_name != node_name or p.deletion_timestamp:
                continue
            if p.status_phase in ("Succeeded", "Failed"):
                continue
            c, m = self._pod_requests(p)
            cpu += c
            mem += m
            pods += 1
        return cpu, mem, pods

    def _node_ready(self, node: Node) -> bool:
        for cond in node.status_conditions:
            if cond.type == "Ready":
                return cond.status == "True"
        return False

    def _labels_match(self, labels: dict, selector: dict) -> bool:
        return all(labels.get(k) == v for k, v in selector.items())

    def _container_cpu_request(self, c: Container) -> int:
        return _parse_cpu(c.resources.requests.get("cpu", "0"))

    def _pod_cpu_usage_m(self, pod: Pod, tick: int) -> int:
        req = sum(self._container_cpu_request(c) for c in pod.containers)
        if pod.labels.get("app") == "frontend":
            ratio = self._frontend_cpu_ratio(tick)
            if req > 0:
                return int(req * ratio)
            return int(100 * ratio)
        if req > 0:
            return req
        return 20

    def _pod_mem_usage_m(self, pod: Pod) -> int:
        req = sum(_parse_mem(c.resources.requests.get("memory", "0")) for c in pod.containers)
        if req > 0:
            return req
        return 50

    def _frontend_cpu_ratio(self, tick: int) -> float:
        if tick < 64:
            return 0.20
        if tick <= 96:
            return 0.20 + (tick - 64) / 32.0 * 0.55
        return 0.20

    def _next_cluster_ip(self) -> str:
        idx = self.config.next_cluster_ip_index
        self.config.next_cluster_ip_index += 1
        return f"10.96.{idx // 246}.{10 + idx % 246}"

    def _next_node_port(self) -> int:
        p = self.config.next_node_port
        self.config.next_node_port += 1
        return p

    # ------------------------------------------------------------------
    # Parser helpers (manifest / patch -> internal)
    # ------------------------------------------------------------------

    def _parse_probe(self, p) -> Optional[Probe]:
        if not p:
            return None
        probe = Probe()
        if "exec" in p:
            probe.probe_type = "exec"
            probe.exec_command = list(p["exec"].get("command", []))
        elif "httpGet" in p:
            probe.probe_type = "httpGet"
            probe.http_get_path = p["httpGet"].get("path", "/")
            probe.http_get_port = p["httpGet"].get("port")
        elif "tcpSocket" in p:
            probe.probe_type = "tcpSocket"
            probe.tcp_socket_port = p["tcpSocket"].get("port")
        for key in ("initialDelaySeconds", "periodSeconds", "failureThreshold", "successThreshold", "timeoutSeconds"):
            if key in p:
                setattr(probe, _camel_to_snake(key), p[key])
        return probe

    def _parse_container(self, c: dict) -> Container:
        env = []
        for e in c.get("env", []):
            ve = EnvVar(name=e.get("name", ""))
            if "value" in e:
                ve.value = e.get("value")
            if "valueFrom" in e:
                vf = _deep_camel_to_snake(e.get("valueFrom", {}))
                ve.value_from = EnvVarSource(
                    config_map_key_ref=vf.get("config_map_key_ref"),
                    secret_key_ref=vf.get("secret_key_ref"))
            env.append(ve)
        ports = [ContainerPort(name=p.get("name", ""), container_port=p.get("containerPort", 0),
                               protocol=p.get("protocol", "TCP")) for p in c.get("ports", [])]
        res = c.get("resources", {})
        resources = ContainerResources(requests=res.get("requests", {}), limits=res.get("limits", {}))
        vms = [VolumeMount(name=vm.get("name", ""), mount_path=vm.get("mountPath", ""),
                           read_only=vm.get("readOnly", False), sub_path=vm.get("subPath", ""))
               for vm in c.get("volumeMounts", [])]
        image = c.get("image", "")
        ipp = c.get("imagePullPolicy", "")
        if not ipp:
            ipp = "Always" if image.endswith(":latest") or ":" not in image else "IfNotPresent"
        return Container(
            name=c.get("name", ""), image=image, image_pull_policy=ipp,
            command=list(c.get("command", [])), args=list(c.get("args", [])),
            env=env, env_from=list(c.get("envFrom", [])), ports=ports, resources=resources,
            liveness_probe=self._parse_probe(c.get("livenessProbe")),
            readiness_probe=self._parse_probe(c.get("readinessProbe")),
            startup_probe=self._parse_probe(c.get("startupProbe")),
            volume_mounts=vms)

    def _parse_volume(self, v: dict) -> Volume:
        vol = Volume(name=v.get("name", ""))
        if "configMap" in v:
            vol.config_map = dict(v["configMap"])
        if "secret" in v:
            vol.secret = dict(v["secret"])
        if "emptyDir" in v:
            vol.empty_dir = dict(v["emptyDir"])
        if "persistentVolumeClaim" in v:
            vol.persistent_volume_claim = dict(v["persistentVolumeClaim"])
        return vol

    def _parse_toleration(self, t: dict) -> Toleration:
        return Toleration(
            key=t.get("key", ""), operator=t.get("operator", "Equal"), value=t.get("value", ""),
            effect=t.get("effect"), toleration_seconds=t.get("tolerationSeconds"))

    def _parse_template(self, tpl: dict) -> PodTemplateSpec:
        spec = tpl.get("spec", tpl) if isinstance(tpl, dict) else {}
        meta = tpl.get("metadata", {}) if isinstance(tpl, dict) else {}
        containers = [self._parse_container(c) for c in spec.get("containers", [])]
        init_containers = [self._parse_container(c) for c in spec.get("initContainers", [])]
        volumes = [self._parse_volume(v) for v in spec.get("volumes", [])]
        tolerations = [self._parse_toleration(t) for t in spec.get("tolerations", [])]
        return PodTemplateSpec(
            labels=dict(meta.get("labels", {})), annotations=dict(meta.get("annotations", {})),
            containers=containers, init_containers=init_containers,
            restart_policy=spec.get("restartPolicy", "Always"),
            node_selector=dict(spec.get("nodeSelector", {})),
            tolerations=tolerations,
            termination_grace_period_seconds=spec.get("terminationGracePeriodSeconds", 30),
            active_deadline_seconds=spec.get("activeDeadlineSeconds"),
            scheduler_name=spec.get("schedulerName", "default-scheduler"),
            image_pull_secrets=list(spec.get("imagePullSecrets", [])),
            volumes=volumes)

    # ------------------------------------------------------------------
    # Pod lifecycle helpers
    # ------------------------------------------------------------------

    def _init_done(self, pod: Pod) -> bool:
        return all(st.state.terminated and st.state.terminated.reason == "Completed"
                   for st in pod.init_container_statuses)

    def _pod_ready(self, pod: Pod) -> bool:
        if not pod.node_name or pod.deletion_timestamp:
            return False
        if pod.status_phase != "Running":
            return False
        if not self._init_done(pod):
            return False
        if not pod.containers:
            return False
        return all(st.ready for st in pod.container_statuses)

    def _pod_status_column(self, pod: Pod) -> str:
        if pod.deletion_timestamp:
            return "Terminating"
        for st in pod.init_container_statuses:
            if st.state.waiting:
                return "Init:" + st.state.waiting.reason
            if st.state.terminated and st.state.terminated.reason != "Completed":
                return "Init:Error"
        if pod.status_phase == "Succeeded":
            return "Completed"
        if pod.status_phase == "Failed":
            return "Error"
        for st in pod.container_statuses:
            if st.state.waiting:
                return st.state.waiting.reason
            if st.state.terminated and st.state.terminated.reason not in ("Completed",):
                return st.state.terminated.reason
        if pod.status_phase == "Running" and pod.containers and all(st.ready for st in pod.container_statuses):
            return "Running"
        if pod.status_phase == "Running":
            return "Running"
        return pod.status_phase

    def _ensure_container_statuses(self, pod: Pod) -> None:
        while len(pod.init_container_statuses) < len(pod.init_containers):
            c = pod.init_containers[len(pod.init_container_statuses)]
            pod.init_container_statuses.append(ContainerStatus(
                name=c.name, image=c.image, image_id=c.image,
                state=ContainerState(waiting=ContainerStateWaiting(reason="ContainerCreating", message=""))))
        while len(pod.container_statuses) < len(pod.containers):
            c = pod.containers[len(pod.container_statuses)]
            pod.container_statuses.append(ContainerStatus(
                name=c.name, image=c.image, image_id=c.image,
                state=ContainerState(waiting=ContainerStateWaiting(reason="ContainerCreating", message=""))))

    def _volume_issue(self, pod: Pod, c: Container):
        """Return (issue_code, message) or (None, '') when volumes are OK."""
        for vm in c.volume_mounts:
            vol = next((v for v in pod.volumes if v.name == vm.name), None)
            if not vol:
                continue
            if vol.secret:
                sname = vol.secret.get("secretName") or vol.secret.get("name")
                if not sname or f"{pod.namespace}/{sname}" not in self.config.secrets:
                    return "secret_missing", f'Error: secret "{sname}" not found'
            if vol.config_map:
                cname = vol.config_map.get("name")
                if not cname or f"{pod.namespace}/{cname}" not in self.config.configmaps:
                    return "cm_missing", f'Error: configmap "{cname}" not found'
            if vol.persistent_volume_claim:
                claim = vol.persistent_volume_claim.get("claimName")
                pvc = self.config.pvcs.get(f"{pod.namespace}/{claim}") if claim else None
                if not pvc or pvc.status_phase != "Bound":
                    sc = pvc.storage_class_name if pvc else "unknown"
                    return "pvc_not_bound", (f'Unable to attach or mount volumes: unmounted volumes=[{vol.name}], '
                                             f'unattached volumes=[]: failed to mount volume, storageclass {sc} not found')
                pv = self.config.pvs.get(pvc.volume_name) if pvc.volume_name else None
                if pv and pv.node_affinity and pv.node_affinity != pod.node_name:
                    aff_node = self.config.nodes.get(pv.node_affinity)
                    if aff_node and not self._node_ready(aff_node):
                        return "pvc_attach", (f'Unable to attach or mount volumes: timed out waiting for the condition: '
                                              f'attachment of volume "{pv.name}" to node "{pod.node_name}" failed: '
                                              f'volume is still attached to node "{pv.node_affinity}"')
        return None, ""

    def _container_crash(self, pod: Pod, c: Container) -> bool:
        if c.image.startswith("nginx"):
            envs = {e.name: (e.value or "") for e in c.env}
            if envs.get("DB_HOST") == "redis-db":
                return True
        return False

    def _container_completes(self, pod: Pod, c: Container) -> bool:
        return pod.restart_policy in ("Never", "OnFailure") and c.image.startswith("busybox")

    def _probe_succeeds(self, pod: Pod, c: Container) -> bool:
        pr = c.readiness_probe
        if not pr:
            return True
        if pr.probe_type == "httpGet":
            if c.image.startswith("redis"):
                return False
            return True
        if pr.probe_type == "tcpSocket":
            return True
        if pr.probe_type == "exec":
            return True
        return True

    def _start_main_container(self, pod: Pod, idx: int, tick: int) -> None:
        c = pod.containers[idx]
        st = pod.container_statuses[idx]
        st.state = ContainerState(running=ContainerStateRunning(started_at=self._tick_timestamp(tick)))
        st.started = True
        obj = {"kind": "Pod", "name": pod.name, "namespace": pod.namespace}
        self._emit("Normal", "Pulled", f'Successfully pulled image "{c.image}"', obj, "kubelet", tick)
        self._emit("Normal", "Created", f"Created container {c.name}", obj, "kubelet", tick)
        self._emit("Normal", "Started", f"Started container {c.name}", obj, "kubelet", tick)
        if self._container_crash(pod, c):
            self._crash_main_container(pod, idx, tick)

    def _backoff_delay(self, n: int) -> int:
        """Return the crash-loop backoff delay in seconds for the n-th restart."""
        if n <= 0:
            return 10
        return min(300, 10 * (2 ** (n - 1)))

    def _crash_main_container(self, pod: Pod, idx: int, tick: int) -> None:
        c = pod.containers[idx]
        st = pod.container_statuses[idx]
        ts = self._tick_timestamp(tick)
        delay = self._backoff_delay(st.backoff_index + 1)
        st.backoff_index += 1
        st.last_state = ContainerState(terminated=ContainerStateTerminated(
            exit_code=1, reason="Error", message="Error", started_at=ts, finished_at=ts))
        st.state = ContainerState(waiting=ContainerStateWaiting(
            reason="CrashLoopBackOff", message=f"Back-off {delay}s: failed container {c.name}"))
        st.restart_count += 1
        st.ready = False
        obj = {"kind": "Pod", "name": pod.name, "namespace": pod.namespace}
        self._emit("Warning", "BackOff",
                   f'Back-off restarting failed container {c.name} in pod {pod.name}_{pod.namespace}({pod.uid})',
                   obj, "kubelet", tick)

    def _process_main_container(self, pod: Pod, idx: int, tick: int) -> None:
        c = pod.containers[idx]
        st = pod.container_statuses[idx]
        obj = {"kind": "Pod", "name": pod.name, "namespace": pod.namespace}
        if st.state.terminated and st.state.terminated.reason == "Completed":
            return
        if st.state.waiting:
            reason = st.state.waiting.reason
            if reason == "ContainerCreating":
                issue, msg = self._volume_issue(pod, c)
                if issue:
                    if issue in ("pvc_not_bound", "pvc_attach"):
                        st.state.waiting.reason = "ContainerCreating"
                        st.state.waiting.message = msg
                        ev_reason = "FailedMount" if issue == "pvc_not_bound" else "FailedAttachVolume"
                        self._emit("Warning", ev_reason, msg, obj, "kubelet", tick)
                    else:
                        st.state = ContainerState(waiting=ContainerStateWaiting(
                            reason="CreateContainerConfigError", message=msg))
                        self._emit("Warning", "Failed", msg, obj, "kubelet", tick)
                    return
                if not self._image_present(c.image):
                    st.state.waiting.reason = "ErrImagePull"
                    st.state.waiting.message = f"Back-off pulling image \"{c.image}\""
                    self._emit("Warning", "Failed",
                               f'Failed to pull image "{c.image}": manifest unknown', obj, "kubelet", tick)
                    return
                self._start_main_container(pod, idx, tick)
                return
            if reason == "ErrImagePull":
                st.state.waiting.reason = "ImagePullBackOff"
                st.state.waiting.message = f"Back-off pulling image \"{c.image}\""
                return
            if reason == "ImagePullBackOff":
                return
            if reason == "CreateContainerConfigError":
                issue, _ = self._volume_issue(pod, c)
                if not issue and self._image_present(c.image):
                    self._start_main_container(pod, idx, tick)
                return
            if reason == "CrashLoopBackOff":
                if not self._container_crash(pod, c):
                    self._start_main_container(pod, idx, tick)
                    return
                crash_ts = (st.last_state.terminated.finished_at or None) if (st.last_state and st.last_state.terminated) else None
                if crash_ts is None or self._ts_delta_seconds(crash_ts, self._now()) >= self._backoff_delay(st.backoff_index):
                    self._start_main_container(pod, idx, tick)
                return
        if st.state.running:
            if self._container_crash(pod, c):
                self._crash_main_container(pod, idx, tick)
                return
            if st.backoff_index > 0 and self._ts_delta_seconds(st.state.running.started_at, self._now()) >= 600:
                st.backoff_index = 0
            if self._container_completes(pod, c):
                st.state = ContainerState(terminated=ContainerStateTerminated(
                    exit_code=0, reason="Completed", started_at=st.state.running.started_at,
                    finished_at=self._tick_timestamp(tick)))
                st.ready = False
                self._emit("Normal", "Started", f"Completed container {c.name}", obj, "kubelet", tick)
                return
            if self._probe_succeeds(pod, c):
                st.ready = True
            else:
                st.ready = False
                self._emit("Warning", "Unhealthy",
                           "Readiness probe failed: HTTP probe failed with statuscode: 502", obj, "kubelet", tick)
            return

    def _run_init_containers(self, pod: Pod, tick: int) -> None:
        obj = {"kind": "Pod", "name": pod.name, "namespace": pod.namespace}
        for idx, c in enumerate(pod.init_containers):
            st = pod.init_container_statuses[idx]
            if st.state.terminated and st.state.terminated.reason == "Completed":
                continue
            issue, msg = self._volume_issue(pod, c)
            if issue:
                if issue in ("secret_missing", "cm_missing"):
                    if st.state.waiting.reason == "CreateContainerConfigError":
                        st.state.waiting.reason = "CrashLoopBackOff"
                    else:
                        st.state.waiting.reason = "CreateContainerConfigError"
                    st.state.waiting.message = msg
                    self._emit("Warning", "Failed", msg, obj, "kubelet", tick)
                else:
                    st.state = ContainerState(waiting=ContainerStateWaiting(reason="ContainerCreating", message=msg))
                    self._emit("Warning", "FailedMount", msg, obj, "kubelet", tick)
                return
            if not self._image_present(c.image):
                if st.state.waiting.reason == "ErrImagePull":
                    st.state.waiting.reason = "ImagePullBackOff"
                else:
                    st.state.waiting.reason = "ErrImagePull"
                st.state.waiting.message = f"Back-off pulling image \"{c.image}\""
                self._emit("Warning", "Failed",
                           f'Failed to pull image "{c.image}": manifest unknown', obj, "kubelet", tick)
                return
            if st.state.running:
                st.state = ContainerState(terminated=ContainerStateTerminated(
                    exit_code=0, reason="Completed", started_at=st.state.running.started_at,
                    finished_at=self._tick_timestamp(tick)))
                self._emit("Normal", "Started", f"Started container {c.name}", obj, "kubelet", tick)
            else:
                st.state = ContainerState(running=ContainerStateRunning(started_at=self._tick_timestamp(tick)))
                st.started = True
                self._emit("Normal", "Pulled", f'Successfully pulled image "{c.image}"', obj, "kubelet", tick)
                self._emit("Normal", "Created", f"Created container {c.name}", obj, "kubelet", tick)
            return

    def _update_pod_phase(self, pod: Pod, tick: int) -> None:
        if pod.deletion_timestamp:
            return
        if pod.status_phase in ("Succeeded", "Failed"):
            return
        if pod.containers:
            all_completed = all(st.state.terminated and st.state.terminated.reason == "Completed"
                                for st in pod.container_statuses)
            if all_completed and pod.restart_policy in ("Never", "OnFailure"):
                pod.status_phase = "Succeeded"
                if not pod.start_time:
                    pod.start_time = pod.creation_timestamp
                return
            any_error = any(st.state.terminated and st.state.terminated.reason != "Completed"
                            for st in pod.container_statuses)
            if any_error and pod.restart_policy == "Never":
                pod.status_phase = "Failed"
                return
        started = any(st.started or st.restart_count > 0 or st.state.running or st.state.terminated
                      for st in pod.container_statuses)
        if pod.node_name and started:
            pod.status_phase = "Running"
        elif pod.node_name:
            pod.status_phase = "Pending"

    def _update_pod_conditions(self, pod: Pod, tick: int) -> None:
        ts = self._tick_timestamp(tick)

        def set_cond(ctype: str, status: str, reason: str = "", message: str = ""):
            for cond in pod.status_conditions:
                if cond.type == ctype:
                    if cond.status != status:
                        cond.status = status
                        cond.reason = reason
                        cond.message = message
                        cond.last_transition_time = ts
                    return
            pod.status_conditions.append(PodCondition(
                type=ctype, status=status, reason=reason, message=message, last_transition_time=ts))

        if pod.node_name:
            set_cond("PodScheduled", "True", "Scheduled", "Successfully assigned")
            set_cond("PodReadyToStartContainers", "True", "PodReadyToStartContainers", "")
        else:
            set_cond("PodScheduled", "False", "", "pod has not been scheduled")
        init_done = self._init_done(pod)
        set_cond("Initialized", "True" if init_done else "False",
                 "Completed" if init_done else "ContainersNotInitialized", "")
        all_ready = bool(pod.containers) and init_done and pod.node_name and all(
            st.ready for st in pod.container_statuses)
        set_cond("ContainersReady", "True" if all_ready else "False", "", "")
        set_cond("Ready", "True" if all_ready else "False", "", "")

    def _run_kubelet(self, tick: int) -> None:
        for pod in list(self.config.pods.values()):
            if pod.deletion_timestamp:
                continue
            if pod.node_name == "":
                continue
            if pod.status_phase in ("Succeeded", "Failed"):
                continue
            self._ensure_container_statuses(pod)
            if not self._init_done(pod):
                self._run_init_containers(pod, tick)
            else:
                for idx in range(len(pod.containers)):
                    self._process_main_container(pod, idx, tick)
            self._update_pod_phase(pod, tick)
            self._update_pod_conditions(pod, tick)

    # ------------------------------------------------------------------
    # Scheduling
    # ------------------------------------------------------------------

    def _find_feasible_node(self, pod: Pod):
        reasons = []
        nodes = sorted(self.config.nodes.values(), key=lambda n: n.name)
        best = None
        best_load = None
        for node in nodes:
            if node.spec_unschedulable:
                reasons.append("unschedulable")
                continue
            if pod.node_selector and not all(node.labels.get(k) == v for k, v in pod.node_selector.items()):
                reasons.append("nodeSelector")
                continue
            untolerated = [t for t in node.spec_taints
                           if t.effect in ("NoSchedule", "NoExecute") and not self._tolerates(pod, t)]
            if untolerated:
                t = untolerated[0]
                reasons.append(f"untolerated taint {{{t.key}={t.value}: {t.effect}}}")
                continue
            req_cpu, req_mem = self._pod_requests(pod)
            used_cpu, used_mem, used_pods = self._node_used(node.name)
            alloc_cpu = _parse_cpu(node.status_allocatable.get("cpu", "0"))
            alloc_mem = _parse_mem(node.status_allocatable.get("memory", "0"))
            alloc_pods = int(node.status_allocatable.get("pods", "110"))
            if used_cpu + req_cpu > alloc_cpu:
                reasons.append("Insufficient cpu")
                continue
            if used_mem + req_mem > alloc_mem:
                reasons.append("InsufficientMemory")
                continue
            if used_pods + 1 > alloc_pods:
                reasons.append("TooManyPods")
                continue
            # Least-loaded spread (by pod count, then cpu, then memory), deterministic.
            load = (used_pods, used_cpu, used_mem)
            if best is None or load < best_load:
                best = node
                best_load = load
        if best is not None:
            return best, None
        return None, self._scheduling_failure_message(reasons, len(self.config.nodes))

    def _scheduling_failure_message(self, reasons: List[str], total: int) -> str:
        if not reasons:
            return f"0/{total} nodes are available"
        counter = Counter(reasons)
        parts = []
        for reason, count in counter.items():
            if reason.startswith("untolerated"):
                parts.append(f"{count} node(s) had {reason}")
            elif reason == "InsufficientMemory":
                parts.append(f"{count} InsufficientMemory")
            elif reason == "Insufficient cpu":
                parts.append(f"{count} Insufficient cpu")
            elif reason == "TooManyPods":
                parts.append(f"{count} TooManyPods")
            elif reason == "unschedulable":
                parts.append(f"{count} node(s) were unschedulable")
            else:
                parts.append(f"{count} node(s) {reason}")
        parts.sort()
        return f"0/{total} nodes are available: {', '.join(parts)}. preemption: 0/{total} nodes available."

    def _schedule_pending_pods(self, tick: int) -> None:
        for pod in list(self.config.pods.values()):
            if pod.node_name or pod.deletion_timestamp:
                continue
            if pod.status_phase in ("Succeeded", "Failed"):
                continue
            node, failure = self._find_feasible_node(pod)
            if node:
                pod.node_name = node.name
                pod.host_ip = next((a.address for a in node.status_addresses if a.type == "InternalIP"), "")
                seq = self.config.next_ip_seq
                self.config.next_ip_seq += 1
                idx = int(re.sub(r"\D", "", node.name) or "1")
                pod.pod_ip = f"10.244.{idx}.{seq % 250}"
                self._emit("Normal", "Scheduled",
                           f"Successfully assigned {pod.namespace}/{pod.name} to {node.name}",
                           {"kind": "Pod", "name": pod.name, "namespace": pod.namespace},
                           "default-scheduler", tick)
            else:
                self._emit("Warning", "FailedScheduling", failure,
                           {"kind": "Pod", "name": pod.name, "namespace": pod.namespace},
                           "default-scheduler", tick)

    # ------------------------------------------------------------------
    # Quota
    # ------------------------------------------------------------------

    def _quota_message(self, rq: ResourceQuota, resource: str, requested: str, used: str, limited: str) -> str:
        return f"exceeded quota: {rq.name}, requested: {resource}={requested}, used: {resource}={used}, limited: {resource}={limited}"

    def _recompute_quota(self, ns: str) -> None:
        for rq in [rq for rq in self.config.resourcequotas.values() if rq.namespace == ns]:
            pods = [p for p in self.config.pods.values() if p.namespace == ns and not p.deletion_timestamp]
            req_cpu = sum(_parse_cpu(c.resources.requests.get("cpu", "0"))
                          for p in pods for c in p.containers)
            req_mem = sum(_parse_mem(c.resources.requests.get("memory", "0"))
                          for p in pods for c in p.containers)
            lim_cpu = sum(_parse_cpu(c.resources.limits.get("cpu", "0"))
                          for p in pods for c in p.containers)
            lim_mem = sum(_parse_mem(c.resources.limits.get("memory", "0"))
                          for p in pods for c in p.containers)
            used: Dict[str, str] = {}
            for key in rq.spec_hard:
                if key in ("pods", "count/pods"):
                    used[key] = str(len(pods))
                elif key == "requests.cpu":
                    used[key] = _format_cpu(req_cpu)
                elif key == "requests.memory":
                    used[key] = _format_mem(req_mem)
                elif key == "limits.cpu":
                    used[key] = _format_cpu(lim_cpu)
                elif key == "limits.memory":
                    used[key] = _format_mem(lim_mem)
                elif key.startswith("count/"):
                    kind = key.split("/", 1)[1].split(".")[0]
                    used[key] = str(self._count_kind_in_ns(kind, ns))
                else:
                    used[key] = "0"
            rq.status_used = used
            rq.status_hard = dict(rq.spec_hard)

    def _recompute_all_quotas(self) -> None:
        ns_set = {rq.namespace for rq in self.config.resourcequotas.values()}
        for ns in ns_set:
            self._recompute_quota(ns)

    def _count_kind_in_ns(self, kind: str, ns: str) -> int:
        if kind in ("deployments", "deployment"):
            return sum(1 for d in self.config.deployments.values() if d.namespace == ns and not d.deletion_timestamp)
        if kind in ("statefulsets", "statefulset"):
            return sum(1 for s in self.config.statefulsets.values() if s.namespace == ns and not s.deletion_timestamp)
        if kind in ("jobs", "job"):
            return sum(1 for j in self.config.jobs.values() if j.namespace == ns and not j.deletion_timestamp)
        if kind in ("pods", "pod"):
            return sum(1 for p in self.config.pods.values() if p.namespace == ns and not p.deletion_timestamp)
        return 0

    def _try_create_pod(self, pod: Pod):
        ns = pod.namespace
        self._recompute_quota(ns)
        req_cpu = sum(_parse_cpu(c.resources.requests.get("cpu", "0")) for c in pod.containers)
        req_mem = sum(_parse_mem(c.resources.requests.get("memory", "0")) for c in pod.containers)
        lim_cpu = sum(_parse_cpu(c.resources.limits.get("cpu", "0")) for c in pod.containers)
        lim_mem = sum(_parse_mem(c.resources.limits.get("memory", "0")) for c in pod.containers)
        for rq in sorted([r for r in self.config.resourcequotas.values() if r.namespace == ns],
                         key=lambda r: (r.namespace, r.name)):
            used = rq.status_used
            hard = rq.spec_hard
            if "pods" in hard and int(used.get("pods", "0")) + 1 > int(hard["pods"]):
                return False, self._quota_message(rq, "pods", "1", used.get("pods", "0"), hard["pods"])
            if "count/pods" in hard and int(used.get("count/pods", "0")) + 1 > int(hard["count/pods"]):
                return False, self._quota_message(rq, "count/pods", "1", used.get("count/pods", "0"), hard["count/pods"])
            if "requests.cpu" in hard and _parse_cpu(used.get("requests.cpu", "0")) + req_cpu > _parse_cpu(hard["requests.cpu"]):
                return False, self._quota_message(rq, "requests.cpu", _format_cpu(req_cpu),
                                                  used.get("requests.cpu", "0"), hard["requests.cpu"])
            if "requests.memory" in hard and _parse_mem(used.get("requests.memory", "0")) + req_mem > _parse_mem(hard["requests.memory"]):
                return False, self._quota_message(rq, "requests.memory", _format_mem(req_mem),
                                                  used.get("requests.memory", "0"), hard["requests.memory"])
            if "limits.cpu" in hard and _parse_cpu(used.get("limits.cpu", "0")) + lim_cpu > _parse_cpu(hard["limits.cpu"]):
                return False, self._quota_message(rq, "limits.cpu", _format_cpu(lim_cpu),
                                                  used.get("limits.cpu", "0"), hard["limits.cpu"])
            if "limits.memory" in hard and _parse_mem(used.get("limits.memory", "0")) + lim_mem > _parse_mem(hard["limits.memory"]):
                return False, self._quota_message(rq, "limits.memory", _format_mem(lim_mem),
                                                  used.get("limits.memory", "0"), hard["limits.memory"])
        key = f"{ns}/{pod.name}"
        self.config.pods[key] = pod
        self._recompute_quota(ns)
        return True, ""

    # ------------------------------------------------------------------
    # Controller reconciliation
    # ------------------------------------------------------------------

    def _reconcile_controllers(self, tick: int) -> None:
        self._reconcile_storage(tick)
        self._reconcile_deployments(tick)
        self._reconcile_statefulsets(tick)
        self._reconcile_jobs(tick)

    def _new_pod_from_template(self, base_name: str, ns: str, template: PodTemplateSpec,
                               owner_refs: List[Dict[str, str]], extra_labels: Optional[dict] = None) -> Pod:
        seq = self.config.next_pod_seq
        self.config.next_pod_seq += 1
        name = f"{base_name}-{_base36(seq).zfill(5)}"
        labels = {**template.labels, **(extra_labels or {})}
        containers = [Container(**c.model_dump()) for c in template.containers]
        init_containers = [Container(**c.model_dump()) for c in template.init_containers]
        volumes = [Volume(**v.model_dump()) for v in template.volumes]
        qos = self._qos_class(containers + init_containers)
        return Pod(
            name=name, namespace=ns, uid=self._next_uid(), labels=labels,
            annotations=dict(template.annotations), owner_references=owner_refs,
            containers=containers, init_containers=init_containers,
            restart_policy=template.restart_policy, node_selector=dict(template.node_selector),
            tolerations=[Toleration(**t.model_dump()) for t in template.tolerations],
            termination_grace_period_seconds=template.termination_grace_period_seconds,
            active_deadline_seconds=template.active_deadline_seconds,
            scheduler_name=template.scheduler_name,
            image_pull_secrets=[dict(x) for x in template.image_pull_secrets],
            volumes=volumes, status_phase="Pending", qos_class=qos,
            creation_timestamp=self._now())

    def _pod_owner_rs(self, pod: Pod) -> str:
        for ref in pod.owner_references:
            if ref.get("kind") == "ReplicaSet":
                return ref.get("name", "")
        return ""

    def _pod_owner_sts(self, pod: Pod) -> str:
        for ref in pod.owner_references:
            if ref.get("kind") == "StatefulSet":
                return ref.get("name", "")
        return ""

    def _pod_owner_job(self, pod: Pod) -> str:
        for ref in pod.owner_references:
            if ref.get("kind") == "Job":
                return ref.get("name", "")
        return ""

    def _delete_pod(self, pod: Pod, tick: int, reason: str = "") -> None:
        if pod.deletion_timestamp:
            return
        pod.deletion_timestamp = self._now()
        self._emit("Normal", "Killing", "Stopping container",
                   {"kind": "Pod", "name": pod.name, "namespace": pod.namespace}, "kubelet", tick)

    def _sync_rs_pods(self, rs: ReplicaSet, dep: Optional[Deployment], tick: int) -> None:
        pods_owned = [p for p in self.config.pods.values()
                      if p.namespace == rs.namespace and self._pod_owner_rs(p) == rs.name and not p.deletion_timestamp]
        target = rs.spec_replicas
        if len(pods_owned) > target:
            excess = sorted(pods_owned, key=lambda p: (p.namespace, p.name))[target:]
            for pod in excess:
                self._delete_pod(pod, tick)
        while len([p for p in pods_owned if not p.deletion_timestamp]) < target:
            pod = self._new_pod_from_template(
                rs.name, rs.namespace, rs.spec_template,
                owner_refs=[{"kind": "ReplicaSet", "name": rs.name, "uid": rs.uid}],
                extra_labels={"pod-template-hash": rs.pod_template_hash})
            ok, msg = self._try_create_pod(pod)
            if not ok:
                if dep is not None:
                    dep.create_error_message = msg
                    full = f'Error creating: pods "{pod.name}" is forbidden: {msg}'
                    self._emit("Warning", "FailedCreate", full,
                               {"kind": "Deployment", "name": dep.name, "namespace": dep.namespace},
                               "deployment-controller", tick)
                else:
                    self._emit("Warning", "FailedCreate", f'Error creating: pods "{pod.name}" is forbidden: {msg}',
                               {"kind": "ReplicaSet", "name": rs.name, "namespace": rs.namespace},
                               "replicaset-controller", tick)
                break
            pods_owned.append(pod)
        alive = [p for p in pods_owned if not p.deletion_timestamp]
        ready = sum(1 for p in alive if self._pod_ready(p))
        rs.status_replicas = len(alive)
        rs.status_ready_replicas = ready
        rs.status_available_replicas = ready
        rs.status_fully_labeled_replicas = len(alive)
        rs.status_observed_generation += 1

    def _rs_owned_by(self, rs: ReplicaSet, dep: Deployment) -> bool:
        if rs.namespace != dep.namespace:
            return False
        return any(ref.get("kind") == "Deployment" and ref.get("name") == dep.name for ref in rs.owner_references)

    def _reconcile_deployments(self, tick: int) -> None:
        for dep in list(self.config.deployments.values()):
            if dep.deletion_timestamp:
                continue
            if dep.paused:
                self._update_deployment_status(dep, tick)
                continue
            owned = [rs for rs in self.config.replicasets.values() if self._rs_owned_by(rs, dep)]
            owned.sort(key=lambda r: (r.revision, r.name))
            current_hash = self._template_hash(dep.spec_template)
            new_rs = next((rs for rs in owned if rs.pod_template_hash == current_hash), None)
            had_rs = bool(owned)
            if new_rs is None:
                dep.revision += 1
                new_rs = ReplicaSet(
                    name=f"{dep.name}-{current_hash}", namespace=dep.namespace, uid=self._next_uid(),
                    owner_references=[{"kind": "Deployment", "name": dep.name, "uid": dep.uid}],
                    spec_selector={**dep.spec_selector, "pod-template-hash": current_hash},
                    spec_template=dep.spec_template.model_copy(deep=True),
                    pod_template_hash=current_hash, revision=dep.revision,
                    creation_timestamp=self._now())
                self.config.replicasets[f"{dep.namespace}/{new_rs.name}"] = new_rs
                if had_rs:
                    dep.rollout_start_tick = tick
                    self._emit("Normal", "NewReplicaSetCreated",
                               f'Created new replica set "{new_rs.name}"',
                               {"kind": "Deployment", "name": dep.name, "namespace": dep.namespace},
                               "deployment-controller", tick)
            old_rs = [rs for rs in owned if rs.pod_template_hash != current_hash]
            desired = dep.spec_replicas
            surge = _pct(desired, dep.max_surge)
            if not old_rs:
                if new_rs.spec_replicas != desired:
                    new_rs.spec_replicas = desired
                self._sync_rs_pods(new_rs, dep, tick)
            else:
                total = sum(rs.spec_replicas for rs in owned)
                cap = desired + surge
                if new_rs.spec_replicas < desired:
                    if total < cap:
                        new_rs.spec_replicas += 1
                        self._sync_rs_pods(new_rs, dep, tick)
                    else:
                        for o in sorted(old_rs, key=lambda r: (r.revision, r.name)):
                            if o.spec_replicas > 0:
                                o.spec_replicas -= 1
                                self._sync_rs_pods(o, dep, tick)
                                break
                else:
                    reduced = False
                    for o in sorted(old_rs, key=lambda r: (r.revision, r.name)):
                        if o.spec_replicas > 0:
                            o.spec_replicas -= 1
                            self._sync_rs_pods(o, dep, tick)
                            reduced = True
                            break
                    if not reduced:
                        total = sum(rs.spec_replicas for rs in owned)
                        if total > desired:
                            reduction = min(new_rs.spec_replicas, total - desired)
                            new_rs.spec_replicas = max(0, new_rs.spec_replicas - reduction)
                self._sync_rs_pods(new_rs, dep, tick)
            self._update_deployment_status(dep, tick)

    def _deployment_rollout_in_progress(self, dep: Deployment) -> bool:
        owned = [rs for rs in self.config.replicasets.values() if self._rs_owned_by(rs, dep)]
        current_hash = self._template_hash(dep.spec_template)
        new_rs = next((rs for rs in owned if rs.pod_template_hash == current_hash), None)
        if new_rs is None:
            return False
        if new_rs.spec_replicas != dep.spec_replicas:
            return True
        if new_rs.status_ready_replicas < dep.spec_replicas:
            return True
        for rs in owned:
            if rs.pod_template_hash != current_hash and rs.spec_replicas > 0:
                return True
        return False

    def _update_deployment_status(self, dep: Deployment, tick: int) -> None:
        owned = [rs for rs in self.config.replicasets.values() if self._rs_owned_by(rs, dep)]
        pods_owned = []
        for rs in owned:
            pods_owned += [p for p in self.config.pods.values()
                           if p.namespace == dep.namespace and self._pod_owner_rs(p) == rs.name and not p.deletion_timestamp]
        total = len(pods_owned)
        ready = sum(1 for p in pods_owned if self._pod_ready(p))
        current_hash = self._template_hash(dep.spec_template)
        new_rs = next((rs for rs in owned if rs.pod_template_hash == current_hash), None)
        updated = 0
        if new_rs is not None:
            updated = sum(1 for p in pods_owned if self._pod_owner_rs(p) == new_rs.name)
        dep.status_replicas = total
        dep.status_updated_replicas = updated
        dep.status_ready_replicas = ready
        dep.status_available_replicas = ready
        dep.status_unavailable_replicas = max(0, total - ready)
        ts = self._tick_timestamp(tick)

        def set_cond(ctype: str, status: str, reason: str, message: str):
            for cond in dep.status_conditions:
                if cond.type == ctype:
                    if cond.status != status or cond.reason != reason or cond.message != message:
                        cond.status = status
                        cond.reason = reason
                        cond.message = message
                        cond.last_transition_time = ts
                        cond.last_update_time = ts
                    return
            dep.status_conditions.append(DeploymentCondition(
                type=ctype, status=status, reason=reason, message=message,
                last_transition_time=ts, last_update_time=ts))

        if ready >= dep.spec_replicas:
            set_cond("Available", "True", "MinimumReplicasAvailable", "Deployment has minimum availability.")
        else:
            set_cond("Available", "False", "MinimumReplicasAvailable", "Deployment does not have minimum availability.")

        in_progress = self._deployment_rollout_in_progress(dep)
        if in_progress:
            deadline_ticks = max(2, math.ceil(dep.progress_deadline_seconds / 300))
            exceeded = dep.rollout_start_tick is not None and (tick - dep.rollout_start_tick) > deadline_ticks
            if exceeded:
                rs_name = new_rs.name if new_rs else dep.name
                set_cond("Progressing", "False", "ProgressDeadlineExceeded",
                         f'ReplicaSet "{rs_name}" has timed out progressing.')
            else:
                set_cond("Progressing", "True", "ReplicaSetUpdated",
                         f'Replica set "{new_rs.name}" is progressing.')
        else:
            set_cond("Progressing", "True", "NewReplicaSetAvailable",
                     f'Deployment "{dep.name}" has successfully progressed.')

        if dep.create_error_message:
            set_cond("ReplicaFailure", "True", "FailedCreate", dep.create_error_message)
            dep.create_error_message = ""
        else:
            for cond in dep.status_conditions:
                if cond.type == "ReplicaFailure":
                    dep.status_conditions.remove(cond)
                    break

    def _reconcile_statefulsets(self, tick: int) -> None:
        for sts in list(self.config.statefulsets.values()):
            if sts.deletion_timestamp:
                continue
            current_hash = self._template_hash(sts.spec_template)
            # Rolling update: delete pods whose template revision differs from current.
            for pod in [p for p in self.config.pods.values()
                        if p.namespace == sts.namespace and self._pod_owner_sts(p) == sts.name
                        and not p.deletion_timestamp]:
                if pod.labels.get("controller-revision-hash") != current_hash:
                    self._delete_pod(pod, tick, "StatefulSet rolling update")
            sts.status_current_revision = current_hash
            sts.status_update_revision = current_hash
            for i in range(sts.spec_replicas):
                pod_name = f"{sts.name}-{i}"
                key = f"{sts.namespace}/{pod_name}"
                if key in self.config.pods:
                    # Wait for a terminating pod to be fully removed before recreating.
                    continue
                if sts.pod_management_policy == "OrderedReady" and i > 0:
                    prev_key = f"{sts.namespace}/{sts.name}-{i - 1}"
                    prev = self.config.pods.get(prev_key)
                    if prev and not self._pod_ready(prev):
                        break
                for vct in sts.volume_claim_templates:
                    pvc_name = f"{vct.name}-{sts.name}-{i}"
                    pvc_key = f"{sts.namespace}/{pvc_name}"
                    if pvc_key not in self.config.pvcs:
                        self.config.pvcs[pvc_key] = PersistentVolumeClaim(
                            name=pvc_name, namespace=sts.namespace, uid=self._next_uid(),
                            spec_access_modes=list(vct.spec_access_modes),
                            resources_requests_storage=vct.resources_requests_storage,
                            storage_class_name=vct.storage_class_name, status_phase="Pending",
                            creation_timestamp=self._now())
                template = sts.spec_template
                containers = [Container(**c.model_dump()) for c in template.containers]
                volumes = [Volume(**v.model_dump()) for v in template.volumes]
                pod = Pod(
                    name=pod_name, namespace=sts.namespace, uid=self._next_uid(),
                    labels={**dict(template.labels), "controller-revision-hash": current_hash},
                    annotations=dict(template.annotations),
                    owner_references=[{"kind": "StatefulSet", "name": sts.name, "uid": sts.uid}],
                    containers=containers,
                    init_containers=[Container(**c.model_dump()) for c in template.init_containers],
                    restart_policy=template.restart_policy, node_selector=dict(template.node_selector),
                    tolerations=[Toleration(**t.model_dump()) for t in template.tolerations],
                    termination_grace_period_seconds=template.termination_grace_period_seconds,
                    active_deadline_seconds=template.active_deadline_seconds,
                    scheduler_name=template.scheduler_name,
                    image_pull_secrets=[dict(x) for x in template.image_pull_secrets],
                    volumes=volumes, qos_class=self._qos_class(containers),
                    creation_timestamp=self._now())
                ok, msg = self._try_create_pod(pod)
                if not ok:
                    self._emit("Warning", "FailedCreate",
                               f'Error creating: pods "{pod.name}" is forbidden: {msg}',
                               {"kind": "StatefulSet", "name": sts.name, "namespace": sts.namespace},
                               "statefulset-controller", tick)
                    break
            sts_pods = [p for p in self.config.pods.values()
                        if p.namespace == sts.namespace and self._pod_owner_sts(p) == sts.name and not p.deletion_timestamp]
            ready = sum(1 for p in sts_pods if self._pod_ready(p))
            sts.status_replicas = len(sts_pods)
            sts.status_ready_replicas = ready
            sts.status_available_replicas = ready
            sts.status_current_replicas = len(sts_pods)
            sts.status_updated_replicas = len(sts_pods)

    def _new_job_pod(self, job: Job) -> Pod:
        job.pod_seq += 1
        if job.completion_mode == "Indexed":
            name = f"{job.name}-{job.pod_seq - 1}"
        else:
            name = f"{job.name}-{_base36(job.pod_seq).zfill(5)}"
        template = job.spec_template
        containers = [Container(**c.model_dump()) for c in template.containers]
        init_containers = [Container(**c.model_dump()) for c in template.init_containers]
        volumes = [Volume(**v.model_dump()) for v in template.volumes]
        qos = self._qos_class(containers + init_containers)
        return Pod(
            name=name, namespace=job.namespace, uid=self._next_uid(),
            labels={**template.labels, "job-name": job.name},
            annotations=dict(template.annotations),
            owner_references=[{"kind": "Job", "name": job.name, "uid": job.uid}],
            containers=containers, init_containers=init_containers,
            restart_policy=template.restart_policy, node_selector=dict(template.node_selector),
            tolerations=[Toleration(**t.model_dump()) for t in template.tolerations],
            termination_grace_period_seconds=template.termination_grace_period_seconds,
            active_deadline_seconds=template.active_deadline_seconds,
            scheduler_name=template.scheduler_name,
            image_pull_secrets=[dict(x) for x in template.image_pull_secrets],
            volumes=volumes, qos_class=qos, creation_timestamp=self._now())

    def _job_finished(self, job: Job) -> bool:
        return any(c.type in ("Complete", "Failed") and c.status == "True" for c in job.status_conditions)

    def _set_job_condition(self, job: Job, ctype: str, status: str, reason: str, message: str, tick: int) -> None:
        ts = self._tick_timestamp(tick)
        for cond in job.status_conditions:
            if cond.type == ctype:
                cond.status = status
                cond.reason = reason
                cond.message = message
                cond.last_transition_time = ts
                return
        job.status_conditions.append(JobCondition(
            type=ctype, status=status, reason=reason, message=message, last_transition_time=ts))

    def _remove_job_condition(self, job: Job, ctype: str) -> None:
        job.status_conditions = [c for c in job.status_conditions if c.type != ctype]

    def _reconcile_jobs(self, tick: int) -> None:
        for job in list(self.config.jobs.values()):
            if job.deletion_timestamp:
                continue
            if self._job_finished(job):
                continue
            obj = {"kind": "Job", "name": job.name, "namespace": job.namespace}
            if job.suspend:
                for p in [p for p in self.config.pods.values()
                          if p.namespace == job.namespace and self._pod_owner_job(p) == job.name and not p.deletion_timestamp]:
                    self._delete_pod(p, tick, "Job suspended")
                job.start_time = None
                self._set_job_condition(job, "Suspended", "True", "JobSuspended", "The job is suspended.", tick)
                self._update_job_status(job, tick)
                continue
            self._remove_job_condition(job, "Suspended")
            active = [p for p in self.config.pods.values()
                      if p.namespace == job.namespace and self._pod_owner_job(p) == job.name
                      and not p.deletion_timestamp and p.status_phase not in ("Succeeded", "Failed")]
            while len(active) < job.spec_parallelism and job.status_succeeded < job.spec_completions:
                pod = self._new_job_pod(job)
                ok, msg = self._try_create_pod(pod)
                if not ok:
                    self._emit("Warning", "FailedCreate",
                               f'Error creating: pods "{pod.name}" is forbidden: {msg}', obj,
                               "job-controller", tick)
                    break
                if job.start_time is None:
                    job.start_time = self._now()
                active.append(pod)
            self._update_job_status(job, tick)

    def _update_job_status(self, job: Job, tick: int) -> None:
        job_pods = [p for p in self.config.pods.values()
                    if p.namespace == job.namespace and self._pod_owner_job(p) == job.name and not p.deletion_timestamp]
        job.status_active = sum(1 for p in job_pods if p.status_phase in ("Pending", "Running"))
        job.status_ready = sum(1 for p in job_pods if self._pod_ready(p))
        job.status_succeeded = sum(1 for p in job_pods if p.status_phase == "Succeeded")
        job.status_failed = sum(1 for p in job_pods if p.status_phase == "Failed")
        obj = {"kind": "Job", "name": job.name, "namespace": job.namespace}
        if job.status_succeeded >= job.spec_completions:
            job.completion_time = self._now()
            self._set_job_condition(job, "Complete", "True", "CompletionsReached",
                                    f'The job has completed successfully.', tick)
            for p in job_pods:
                if p.status_phase in ("Pending", "Running"):
                    self._delete_pod(p, tick, "Job completed")
        elif job.status_failed > job.backoff_limit:
            job.completion_time = self._now()
            self._set_job_condition(job, "Failed", "True", "BackoffLimitExceeded",
                                    'Job has reached the specified backoff limit', tick)
            for p in job_pods:
                if p.status_phase in ("Pending", "Running"):
                    self._delete_pod(p, tick, "Job failed")

    def _reconcile_storage(self, tick: int) -> None:
        for pvc in list(self.config.pvcs.values()):
            if pvc.deletion_timestamp or pvc.status_phase == "Bound":
                continue
            consumers = [p for p in self.config.pods.values()
                         if p.namespace == pvc.namespace and not p.deletion_timestamp
                         and any((v.persistent_volume_claim or {}).get("claimName") == pvc.name for v in p.volumes)
                         and p.node_name]
            for pv in sorted(self.config.pvs.values(), key=lambda x: x.name):
                if pv.status_phase != "Available":
                    continue
                if pv.storage_class_name != pvc.storage_class_name:
                    continue
                if not set(pvc.spec_access_modes).issubset(set(pv.spec_access_modes)):
                    continue
                if _parse_storage_to_mi(pv.spec_capacity.get("storage", "0")) < _parse_storage_to_mi(pvc.resources_requests_storage):
                    continue
                sc = self.config.storageclasses.get(pvc.storage_class_name)
                if sc and sc.volume_binding_mode == "WaitForFirstConsumer" and pv.node_affinity:
                    if not consumers:
                        continue
                    if not any(p.node_name == pv.node_affinity for p in consumers):
                        continue
                pv.status_phase = "Bound"
                pv.claim_ref = {"kind": "PersistentVolumeClaim", "namespace": pvc.namespace, "name": pvc.name, "uid": pvc.uid}
                pvc.volume_name = pv.name
                pvc.status_phase = "Bound"
                pvc.status_capacity = dict(pv.spec_capacity)
                self._emit("Normal", "ProvisioningSucceeded",
                           f"Successfully provisioned volume {pv.name}",
                           {"kind": "PersistentVolumeClaim", "name": pvc.name, "namespace": pvc.namespace},
                           "persistentvolume-controller", tick)
                break

    def _reconcile_hpas(self, tick: int) -> None:
        for hpa in list(self.config.hpas.values()):
            if hpa.deletion_timestamp:
                continue
            target = self._find_hpa_target(hpa)
            if target is None:
                continue
            pods = self._target_pods(hpa, target)
            ready_pods = [p for p in pods if self._pod_ready(p)]
            have_requests = bool(ready_pods) and all(
                sum(self._container_cpu_request(c) for c in p.containers) > 0 for p in ready_pods)

            def set_cond(ctype: str, status: str, reason: str, message: str):
                ts = self._tick_timestamp(tick)
                for cond in hpa.status_conditions:
                    if cond.type == ctype:
                        cond.status = status
                        cond.reason = reason
                        cond.message = message
                        cond.last_transition_time = ts
                        return
                hpa.status_conditions.append(HPACondition(
                    type=ctype, status=status, reason=reason, message=message, last_transition_time=ts))

            set_cond("AbleToScale", "True", "ReadyForNewScale", "recommended size matches current size")
            current_replicas = target.spec_replicas
            hpa.status_current_replicas = current_replicas
            if not have_requests:
                hpa.status_desired_replicas = current_replicas
                set_cond("ScalingActive", "False", "FailedGetResourceMetric",
                         "the HPA was unable to compute the replica count: failed to get cpu utilization: missing request for cpu")
                set_cond("ScalingLimited", "False", "DesiredWithinRange", "the desired count is within the acceptable range")
                continue
            usages = []
            for p in ready_pods:
                req = sum(self._container_cpu_request(c) for c in p.containers)
                usage = self._pod_cpu_usage_m(p, tick)
                if req > 0:
                    usages.append(usage / req * 100.0)
            current_metric = sum(usages) / len(usages) if usages else 0.0
            target_util = self._hpa_target_util(hpa)
            if target_util:
                desired = math.ceil(current_replicas * current_metric / target_util)
            else:
                desired = current_replicas
            desired = max(hpa.min_replicas, min(hpa.max_replicas, desired))
            hpa.status_desired_replicas = desired
            hpa.status_current_metrics = [HPACurrentMetric(
                type="Resource",
                resource=HPACurrentMetricResource(name="cpu", utilization=round(current_metric, 2)))]
            set_cond("ScalingActive", "True", "ValidMetricFound",
                     "the HPA was able to successfully calculate a replica count from resource cpu")
            if desired > hpa.max_replicas:
                set_cond("ScalingLimited", "True", "TooManyReplicas",
                         "the desired replica count is more than the maximum replica count")
            elif desired < hpa.min_replicas:
                set_cond("ScalingLimited", "True", "TooFewReplicas",
                         "the desired replica count is less than the minimum replica count")
            else:
                set_cond("ScalingLimited", "False", "DesiredWithinRange",
                         "the desired count is within the acceptable range")
            if desired != current_replicas:
                hpa.last_scale_time = self._now()
                target.spec_replicas = desired
                self._emit("Normal", "ScalingReplicaSet",
                           f"New size: {desired}; reason: cpu resource utilization (percentage of request)",
                           {"kind": "HorizontalPodAutoscaler", "name": hpa.name, "namespace": hpa.namespace},
                           "horizontal-pod-autoscaler", tick)

    def _find_hpa_target(self, hpa: HorizontalPodAutoscaler):
        ref = hpa.scale_target_ref
        kind = ref.get("kind", "")
        name = ref.get("name", "")
        key = f"{hpa.namespace}/{name}"
        if kind == "Deployment":
            return self.config.deployments.get(key)
        if kind == "StatefulSet":
            return self.config.statefulsets.get(key)
        if kind == "ReplicaSet":
            return self.config.replicasets.get(key)
        return None

    def _target_pods(self, hpa: HorizontalPodAutoscaler, target):
        if isinstance(target, Deployment):
            owned = [rs for rs in self.config.replicasets.values() if self._rs_owned_by(rs, target)]
            return [p for p in self.config.pods.values()
                    if p.namespace == hpa.namespace and any(self._pod_owner_rs(p) == rs.name for rs in owned)
                    and not p.deletion_timestamp]
        if isinstance(target, StatefulSet):
            return [p for p in self.config.pods.values()
                    if p.namespace == hpa.namespace and self._pod_owner_sts(p) == target.name and not p.deletion_timestamp]
        if isinstance(target, ReplicaSet):
            return [p for p in self.config.pods.values()
                    if p.namespace == hpa.namespace and self._pod_owner_rs(p) == target.name and not p.deletion_timestamp]
        return []

    def _hpa_target_util(self, hpa: HorizontalPodAutoscaler) -> Optional[int]:
        for metric in hpa.spec_metrics:
            if metric.type == "Resource" and metric.resource and metric.resource.name == "cpu":
                return metric.resource.target.average_utilization
        return None

    def _reconcile_services(self, tick: int) -> None:
        for svc in list(self.config.services.values()):
            if svc.deletion_timestamp:
                continue
            if not svc.cluster_ip and svc.spec_type != "ExternalName":
                if svc.cluster_ips and svc.cluster_ips[0] == "None":
                    svc.cluster_ip = "None"
                else:
                    ip = self._next_cluster_ip()
                    svc.cluster_ip = ip
                    svc.cluster_ips = [ip]
            if svc.spec_type in ("NodePort", "LoadBalancer"):
                for port in svc.spec_ports:
                    if port.node_port is None:
                        port.node_port = self._next_node_port()
            if svc.spec_type == "LoadBalancer" and not svc.load_balancer_ingress:
                svc.load_balancer_ingress = [{"ip": "203.0.113.10"}]
            self._update_endpoints(svc, tick)

    def _update_endpoints(self, svc: Service, tick: int) -> None:
        if svc.spec_type == "ExternalName":
            return
        ready_pods = []
        for pod in self.config.pods.values():
            if pod.namespace != svc.namespace or pod.deletion_timestamp:
                continue
            if not self._pod_ready(pod):
                continue
            if not self._labels_match(pod.labels, svc.spec_selector):
                continue
            ready_pods.append(pod)
        ready_pods.sort(key=lambda p: (p.namespace, p.name))
        endpoints = []
        for p in ready_pods:
            endpoints.append(EndpointSliceEndpoint(
                addresses=[p.pod_ip] if p.pod_ip else [],
                conditions=EndpointSliceEndpointConditions(ready=True, serving=True, terminating=False),
                node_name=p.node_name))
        ports = [EndpointSlicePort(name=pt.name,
                                   port=pt.target_port if isinstance(pt.target_port, int) else pt.port,
                                   protocol=pt.protocol) for pt in svc.spec_ports]
        slice_name = f"{svc.name}-{_stable_hash(json.dumps(svc.spec_selector, sort_keys=True))[:8]}"
        self.config.endpointslices[f"{svc.namespace}/{slice_name}"] = EndpointSlice(
            name=slice_name, namespace=svc.namespace,
            labels={"kubernetes.io/service-name": svc.name},
            address_type="IPv4", endpoints=endpoints, ports=ports)

    # ------------------------------------------------------------------
    # Evictions / cleanup / maintenance / availability
    # ------------------------------------------------------------------

    def _apply_maintenance_window(self, tick: int) -> None:
        node = self.config.nodes.get("node-1")
        if not node:
            return
        ready_cond = next((c for c in node.status_conditions if c.type == "Ready"), None)
        if ready_cond is None:
            ready_cond = NodeCondition(type="Ready", status="True")
            node.status_conditions.append(ready_cond)
        if 40 <= tick < 56:
            if ready_cond.status != "False":
                ready_cond.status = "False"
                ready_cond.reason = "KubeletReady"
                ready_cond.message = "kubelet has not posted node status for 1m0s"
                ready_cond.last_heartbeat_time = self._tick_timestamp(tick)
                ready_cond.last_transition_time = self._tick_timestamp(tick)
                self._emit("Warning", "NodeNotReady", f"Node {node.name} status is now: NodeNotReady",
                           {"kind": "Node", "name": node.name}, "node-controller", tick)
            if not any(t.key == "node.kubernetes.io/not-ready" for t in node.spec_taints):
                node.spec_taints.append(Taint(key="node.kubernetes.io/not-ready", value="", effect="NoExecute"))
        else:
            if ready_cond.status != "True":
                ready_cond.status = "True"
                ready_cond.reason = "KubeletReady"
                ready_cond.message = "kubelet is posting ready status"
                ready_cond.last_heartbeat_time = self._tick_timestamp(tick)
                ready_cond.last_transition_time = self._tick_timestamp(tick)
                self._emit("Normal", "NodeReady", f"Node {node.name} status is now: NodeReady",
                           {"kind": "Node", "name": node.name}, "node-controller", tick)
            node.spec_taints = [t for t in node.spec_taints if t.key != "node.kubernetes.io/not-ready"]

    def _handle_evictions(self, tick: int) -> None:
        for node in sorted(self.config.nodes.values(), key=lambda n: n.name):
            for taint in node.spec_taints:
                if taint.effect != "NoExecute":
                    continue
                for pod in list(self.config.pods.values()):
                    if pod.node_name != node.name or pod.deletion_timestamp:
                        continue
                    if self._tolerates(pod, taint):
                        continue
                    if taint.key in ("node.kubernetes.io/not-ready", "node.kubernetes.io/unreachable"):
                        if tick <= 40:
                            continue
                        if self._node_ready(node):
                            continue
                    pod.deletion_timestamp = self._now()
                    pod.status_reason = "Evicted"
                    self._emit("Warning", "Evicted",
                               f"Pod {pod.name} evicted from node {node.name}",
                               {"kind": "Pod", "name": pod.name, "namespace": pod.namespace}, "kubelet", tick)

    def _cleanup_terminated(self, tick: int) -> None:
        for key, pod in list(self.config.pods.items()):
            if pod.deletion_timestamp:
                if self._ts_delta_seconds(pod.deletion_timestamp, self._now()) >= max(0, pod.termination_grace_period_seconds):
                    del self.config.pods[key]
        for key, pvc in list(self.config.pvcs.items()):
            if pvc.deletion_timestamp:
                if pvc.volume_name:
                    pv = self.config.pvs.get(pvc.volume_name)
                    if pv:
                        if pv.persistent_volume_reclaim_policy == "Delete":
                            del self.config.pvs[pvc.volume_name]
                        else:
                            pv.status_phase = "Released"
                            pv.claim_ref = None
                del self.config.pvcs[key]
        for key, ns in list(self.config.namespaces.items()):
            if ns.phase == "Terminating":
                self._delete_namespaced_resources(ns.name)
                del self.config.namespaces[key]

    def _delete_namespaced_resources(self, ns: str) -> None:
        for store in (self.config.pods, self.config.deployments, self.config.replicasets,
                      self.config.statefulsets, self.config.jobs, self.config.services,
                      self.config.endpointslices, self.config.configmaps, self.config.secrets,
                      self.config.pvcs, self.config.resourcequotas, self.config.hpas,
                      self.config.ingresses):
            for key in list(store.keys()):
                if key.startswith(f"{ns}/"):
                    del store[key]

    def _availability(self) -> float:
        fe = self.config.deployments.get("default/frontend")
        be = self.config.deployments.get("default/backend")
        rd = self.config.statefulsets.get("default/redis")
        scores = []
        if fe is None:
            scores.append(0.0)
        else:
            scores.append(min(1.0, fe.status_ready_replicas / 3.0))
        if be is None:
            scores.append(0.0)
        else:
            scores.append(min(1.0, be.status_ready_replicas / 2.0))
        if rd is None:
            scores.append(0.0)
        else:
            scores.append(min(1.0, rd.status_ready_replicas / 1.0))
        return round(sum(scores) / 3.0, 4)

    # ------------------------------------------------------------------
    # K8s JSON builders (get -o yaml/json)
    # ------------------------------------------------------------------

    def _probe_to_k8s(self, pr: Probe) -> dict:
        d = {"initialDelaySeconds": pr.initial_delay_seconds, "periodSeconds": pr.period_seconds,
             "failureThreshold": pr.failure_threshold, "successThreshold": pr.success_threshold,
             "timeoutSeconds": pr.timeout_seconds}
        if pr.probe_type == "httpGet":
            d["httpGet"] = {"path": pr.http_get_path, "port": pr.http_get_port or 80}
        elif pr.probe_type == "tcpSocket":
            d["tcpSocket"] = {"port": pr.tcp_socket_port or 0}
        elif pr.probe_type == "exec":
            d["exec"] = {"command": pr.exec_command}
        return d

    def _container_to_k8s(self, c: Container) -> dict:
        d = {"name": c.name, "image": c.image, "imagePullPolicy": c.image_pull_policy}
        if c.command:
            d["command"] = list(c.command)
        if c.args:
            d["args"] = list(c.args)
        if c.env:
            envs = []
            for e in c.env:
                ed = {"name": e.name}
                if e.value is not None:
                    ed["value"] = e.value
                if e.value_from:
                    vf = {}
                    if e.value_from.config_map_key_ref:
                        vf["configMapKeyRef"] = e.value_from.config_map_key_ref
                    if e.value_from.secret_key_ref:
                        vf["secretKeyRef"] = e.value_from.secret_key_ref
                    ed["valueFrom"] = vf
                envs.append(ed)
            d["env"] = envs
        if c.ports:
            d["ports"] = [{"name": p.name, "containerPort": p.container_port, "protocol": p.protocol}
                          for p in c.ports]
        if c.resources.requests or c.resources.limits:
            d["resources"] = {"requests": dict(c.resources.requests), "limits": dict(c.resources.limits)}
        if c.readiness_probe:
            d["readinessProbe"] = self._probe_to_k8s(c.readiness_probe)
        if c.liveness_probe:
            d["livenessProbe"] = self._probe_to_k8s(c.liveness_probe)
        if c.startup_probe:
            d["startupProbe"] = self._probe_to_k8s(c.startup_probe)
        if c.volume_mounts:
            d["volumeMounts"] = [{"name": vm.name, "mountPath": vm.mount_path, "readOnly": vm.read_only,
                                  "subPath": vm.sub_path} for vm in c.volume_mounts]
        return d

    def _template_to_k8s(self, tpl: PodTemplateSpec) -> dict:
        spec = {
            "containers": [self._container_to_k8s(c) for c in tpl.containers],
            "initContainers": [self._container_to_k8s(c) for c in tpl.init_containers],
            "restartPolicy": tpl.restart_policy,
        }
        if tpl.node_selector:
            spec["nodeSelector"] = dict(tpl.node_selector)
        if tpl.tolerations:
            spec["tolerations"] = [{"key": t.key, "operator": t.operator, "value": t.value,
                                    "effect": t.effect, "tolerationSeconds": t.toleration_seconds}
                                   for t in tpl.tolerations]
        spec["terminationGracePeriodSeconds"] = tpl.termination_grace_period_seconds
        spec["schedulerName"] = tpl.scheduler_name
        if tpl.image_pull_secrets:
            spec["imagePullSecrets"] = [dict(x) for x in tpl.image_pull_secrets]
        if tpl.volumes:
            vols = []
            for v in tpl.volumes:
                vd = {"name": v.name}
                if v.config_map is not None:
                    vd["configMap"] = dict(v.config_map)
                if v.secret is not None:
                    vd["secret"] = dict(v.secret)
                if v.empty_dir is not None:
                    vd["emptyDir"] = dict(v.empty_dir)
                if v.persistent_volume_claim is not None:
                    vd["persistentVolumeClaim"] = dict(v.persistent_volume_claim)
                vols.append(vd)
            spec["volumes"] = vols
        return {"metadata": {"labels": dict(tpl.labels), "annotations": dict(tpl.annotations)}, "spec": spec}

    def _meta_to_k8s(self, name: str, ns: str, uid: str, labels: dict, annotations: dict,
                     creation: str, owner_refs: Optional[List[dict]] = None) -> dict:
        meta = {"name": name, "uid": uid}
        if ns:
            meta["namespace"] = ns
        if labels:
            meta["labels"] = dict(labels)
        if annotations:
            meta["annotations"] = dict(annotations)
        if creation:
            meta["creationTimestamp"] = creation
        if owner_refs:
            meta["ownerReferences"] = [dict(x) for x in owner_refs]
        return meta

    def _k8s_object(self, resource_type: str, obj) -> dict:
        rt = (resource_type or "").lower()
        if rt in ("pods", "pod"):
            return self._k8s_pod(obj)
        if rt in ("deployments", "deployment"):
            return self._k8s_deployment(obj)
        if rt in ("replicasets", "replicaset"):
            return self._k8s_replicaset(obj)
        if rt in ("services", "service"):
            return self._k8s_service(obj)
        if rt in ("nodes", "node"):
            return self._k8s_node(obj)
        if rt in ("statefulsets", "statefulset"):
            return self._k8s_statefulset(obj)
        if rt in ("jobs", "job"):
            return self._k8s_job(obj)
        if rt in ("pvcs", "pvc", "persistentvolumeclaims", "persistentvolumeclaim"):
            return self._k8s_pvc(obj)
        if rt in ("pvs", "pv", "persistentvolumes", "persistentvolume"):
            return self._k8s_pv(obj)
        if rt in ("hpa", "hpas", "horizontalpodautoscalers", "horizontalpodautoscaler"):
            return self._k8s_hpa(obj)
        if rt in ("resourcequotas", "resourcequota"):
            return self._k8s_resourcequota(obj)
        if rt in ("configmaps", "configmap"):
            return self._k8s_configmap(obj)
        if rt in ("secrets", "secret"):
            return self._k8s_secret(obj)
        if rt in ("endpointslices", "endpointslice"):
            return self._k8s_endpointslice(obj)
        if rt in ("namespaces", "namespace"):
            return self._k8s_namespace(obj)
        if rt in ("storageclasses", "storageclass"):
            return self._k8s_storageclass(obj)
        if rt in ("ingresses", "ingress"):
            return self._k8s_ingress(obj)
        return {"kind": rt, "metadata": {"name": obj.name}}

    def _k8s_pod(self, pod: Pod) -> dict:
        conditions = [{"type": c.type, "status": c.status, "reason": c.reason, "message": c.message,
                       "lastProbeTime": c.last_probe_time, "lastTransitionTime": c.last_transition_time}
                      for c in pod.status_conditions]
        container_statuses = []
        for st in pod.container_statuses:
            cs = {"name": st.name, "ready": st.ready, "restartCount": st.restart_count,
                  "image": st.image, "imageID": st.image_id, "started": st.started,
                  "state": self._container_state_to_k8s(st.state),
                  "lastState": self._container_state_to_k8s(st.last_state)}
            container_statuses.append(cs)
        init_statuses = []
        for st in pod.init_container_statuses:
            init_statuses.append({"name": st.name, "ready": st.ready, "restartCount": st.restart_count,
                                  "image": st.image, "imageID": st.image_id, "started": st.started,
                                  "state": self._container_state_to_k8s(st.state),
                                  "lastState": self._container_state_to_k8s(st.last_state)})
        tpl = PodTemplateSpec(labels=pod.labels, annotations=pod.annotations, containers=pod.containers,
                              init_containers=pod.init_containers, restart_policy=pod.restart_policy,
                              node_selector=pod.node_selector, tolerations=pod.tolerations,
                              termination_grace_period_seconds=pod.termination_grace_period_seconds,
                              active_deadline_seconds=pod.active_deadline_seconds,
                              scheduler_name=pod.scheduler_name, image_pull_secrets=pod.image_pull_secrets,
                              volumes=pod.volumes)
        spec = self._template_to_k8s(tpl)["spec"]
        spec["nodeName"] = pod.node_name or None
        status = {"phase": pod.status_phase, "conditions": conditions,
                  "containerStatuses": container_statuses, "initContainerStatuses": init_statuses,
                  "qosClass": pod.qos_class}
        if pod.host_ip:
            status["hostIP"] = pod.host_ip
        if pod.pod_ip:
            status["podIP"] = pod.pod_ip
        if pod.start_time:
            status["startTime"] = pod.start_time
        if pod.status_reason:
            status["reason"] = pod.status_reason
        return {"apiVersion": "v1", "kind": "Pod",
                "metadata": self._meta_to_k8s(pod.name, pod.namespace, pod.uid, pod.labels, pod.annotations,
                                              pod.creation_timestamp, pod.owner_references),
                "spec": spec, "status": status}

    def _container_state_to_k8s(self, st: ContainerState) -> dict:
        if st.waiting:
            return {"waiting": {"reason": st.waiting.reason, "message": st.waiting.message}}
        if st.running:
            return {"running": {"startedAt": st.running.started_at}}
        if st.terminated:
            return {"terminated": {"exitCode": st.terminated.exit_code, "reason": st.terminated.reason,
                                   "message": st.terminated.message, "startedAt": st.terminated.started_at,
                                   "finishedAt": st.terminated.finished_at, "signal": st.terminated.signal,
                                   "containerID": st.terminated.container_id}}
        return {}

    def _k8s_deployment(self, dep: Deployment) -> dict:
        return {"apiVersion": "apps/v1", "kind": "Deployment",
                "metadata": self._meta_to_k8s(dep.name, dep.namespace, dep.uid, dep.labels, dep.annotations,
                                              dep.creation_timestamp),
                "spec": {
                    "replicas": dep.spec_replicas,
                    "selector": {"matchLabels": dict(dep.spec_selector)},
                    "template": self._template_to_k8s(dep.spec_template),
                    "strategy": {"type": dep.strategy_type,
                                 "rollingUpdate": {"maxSurge": dep.max_surge, "maxUnavailable": dep.max_unavailable}},
                    "minReadySeconds": dep.min_ready_seconds,
                    "revisionHistoryLimit": dep.revision_history_limit,
                    "progressDeadlineSeconds": dep.progress_deadline_seconds,
                    "paused": dep.paused,
                },
                "status": {
                    "replicas": dep.status_replicas, "updatedReplicas": dep.status_updated_replicas,
                    "readyReplicas": dep.status_ready_replicas, "availableReplicas": dep.status_available_replicas,
                    "unavailableReplicas": dep.status_unavailable_replicas, "observedGeneration": dep.revision,
                    "conditions": [{"type": c.type, "status": c.status, "reason": c.reason, "message": c.message,
                                    "lastTransitionTime": c.last_transition_time, "lastUpdateTime": c.last_update_time}
                                   for c in dep.status_conditions],
                }}

    def _k8s_replicaset(self, rs: ReplicaSet) -> dict:
        return {"apiVersion": "apps/v1", "kind": "ReplicaSet",
                "metadata": self._meta_to_k8s(rs.name, rs.namespace, rs.uid, rs.spec_selector, {}, rs.creation_timestamp,
                                              rs.owner_references),
                "spec": {"replicas": rs.spec_replicas, "selector": {"matchLabels": dict(rs.spec_selector)},
                         "template": self._template_to_k8s(rs.spec_template)},
                "status": {"replicas": rs.status_replicas, "readyReplicas": rs.status_ready_replicas,
                           "availableReplicas": rs.status_available_replicas,
                           "fullyLabeledReplicas": rs.status_fully_labeled_replicas,
                           "observedGeneration": rs.status_observed_generation}}

    def _k8s_service(self, svc: Service) -> dict:
        ports = []
        for p in svc.spec_ports:
            pd = {"name": p.name, "protocol": p.protocol, "port": p.port}
            if p.target_port is not None:
                pd["targetPort"] = p.target_port
            if p.node_port is not None:
                pd["nodePort"] = p.node_port
            ports.append(pd)
        spec = {"type": svc.spec_type, "selector": dict(svc.spec_selector), "ports": ports}
        if svc.cluster_ip:
            spec["clusterIP"] = svc.cluster_ip
        if svc.cluster_ips:
            spec["clusterIPs"] = list(svc.cluster_ips)
        if svc.external_name:
            spec["externalName"] = svc.external_name
        if svc.spec_type == "LoadBalancer":
            spec["allocateLoadBalancerNodePorts"] = svc.allocate_load_balancer_node_ports
        status = {}
        if svc.load_balancer_ingress:
            status["loadBalancer"] = {"ingress": [dict(x) for x in svc.load_balancer_ingress]}
        return {"apiVersion": "v1", "kind": "Service",
                "metadata": self._meta_to_k8s(svc.name, svc.namespace, svc.uid, svc.labels, {}, svc.creation_timestamp),
                "spec": spec, "status": status}

    def _k8s_node(self, node: Node) -> dict:
        return {"apiVersion": "v1", "kind": "Node",
                "metadata": self._meta_to_k8s(node.name, "", node.uid, node.labels, {}, node.creation_timestamp),
                "spec": {"unschedulable": node.spec_unschedulable,
                         "taints": [{"key": t.key, "value": t.value, "effect": t.effect} for t in node.spec_taints]},
                "status": {
                    "phase": node.status_phase,
                    "conditions": [{"type": c.type, "status": c.status, "reason": c.reason, "message": c.message,
                                    "lastHeartbeatTime": c.last_heartbeat_time,
                                    "lastTransitionTime": c.last_transition_time} for c in node.status_conditions],
                    "addresses": [{"type": a.type, "address": a.address} for a in node.status_addresses],
                    "capacity": dict(node.status_capacity),
                    "allocatable": dict(node.status_allocatable),
                    "nodeInfo": dict(node.status_node_info),
                }}

    def _k8s_statefulset(self, sts: StatefulSet) -> dict:
        return {"apiVersion": "apps/v1", "kind": "StatefulSet",
                "metadata": self._meta_to_k8s(sts.name, sts.namespace, sts.uid, sts.labels, sts.annotations, sts.creation_timestamp),
                "spec": {"serviceName": sts.service_name, "replicas": sts.spec_replicas,
                         "selector": {"matchLabels": dict(sts.spec_selector)},
                         "template": self._template_to_k8s(sts.spec_template),
                         "podManagementPolicy": sts.pod_management_policy,
                         "updateStrategy": {"type": sts.update_strategy_type},
                         "volumeClaimTemplates": [{
                             "metadata": {"name": v.name, "namespace": v.namespace},
                             "spec": {"accessModes": list(v.spec_access_modes),
                                      "resources": {"requests": {"storage": v.resources_requests_storage}},
                                      "storageClassName": v.storage_class_name}} for v in sts.volume_claim_templates]},
                "status": {"replicas": sts.status_replicas, "readyReplicas": sts.status_ready_replicas,
                           "availableReplicas": sts.status_available_replicas,
                           "currentReplicas": sts.status_current_replicas, "updatedReplicas": sts.status_updated_replicas,
                           "currentRevision": sts.status_current_revision, "updateRevision": sts.status_update_revision}}

    def _k8s_job(self, job: Job) -> dict:
        spec = {"completions": job.spec_completions, "parallelism": job.spec_parallelism,
                "backoffLimit": job.backoff_limit, "completionMode": job.completion_mode,
                "template": self._template_to_k8s(job.spec_template)}
        if job.suspend:
            spec["suspend"] = True
        if job.ttl_seconds_after_finished is not None:
            spec["ttlSecondsAfterFinished"] = job.ttl_seconds_after_finished
        status = {"active": job.status_active, "succeeded": job.status_succeeded, "failed": job.status_failed}
        if job.start_time:
            status["startTime"] = job.start_time
        if job.completion_time:
            status["completionTime"] = job.completion_time
        if job.status_conditions:
            status["conditions"] = [{"type": c.type, "status": c.status, "reason": c.reason,
                                     "message": c.message, "lastTransitionTime": c.last_transition_time}
                                    for c in job.status_conditions]
        return {"apiVersion": "batch/v1", "kind": "Job",
                "metadata": self._meta_to_k8s(job.name, job.namespace, job.uid, job.labels, job.annotations, job.creation_timestamp),
                "spec": spec, "status": status}

    def _k8s_pvc(self, pvc: PersistentVolumeClaim) -> dict:
        return {"apiVersion": "v1", "kind": "PersistentVolumeClaim",
                "metadata": self._meta_to_k8s(pvc.name, pvc.namespace, pvc.uid, {}, {}, pvc.creation_timestamp),
                "spec": {"accessModes": list(pvc.spec_access_modes),
                         "resources": {"requests": {"storage": pvc.resources_requests_storage}},
                         "storageClassName": pvc.storage_class_name,
                         "volumeName": pvc.volume_name},
                "status": {"phase": pvc.status_phase, "capacity": dict(pvc.status_capacity)}}

    def _k8s_pv(self, pv: PersistentVolume) -> dict:
        spec = {"capacity": dict(pv.spec_capacity), "accessModes": list(pv.spec_access_modes),
                "persistentVolumeReclaimPolicy": pv.persistent_volume_reclaim_policy,
                "storageClassName": pv.storage_class_name}
        if pv.claim_ref:
            spec["claimRef"] = dict(pv.claim_ref)
        return {"apiVersion": "v1", "kind": "PersistentVolume",
                "metadata": self._meta_to_k8s(pv.name, "", pv.uid, {}, {}, pv.creation_timestamp),
                "spec": spec, "status": {"phase": pv.status_phase}}

    def _k8s_hpa(self, hpa: HorizontalPodAutoscaler) -> dict:
        metrics = []
        for m in hpa.spec_metrics:
            md = {"type": m.type}
            if m.resource:
                md["resource"] = {"name": m.resource.name,
                                  "target": {"type": m.resource.target.type,
                                             "averageUtilization": m.resource.target.average_utilization}}
            metrics.append(md)
        return {"apiVersion": "autoscaling/v2", "kind": "HorizontalPodAutoscaler",
                "metadata": self._meta_to_k8s(hpa.name, hpa.namespace, hpa.uid, hpa.labels, {}, hpa.creation_timestamp),
                "spec": {"scaleTargetRef": dict(hpa.scale_target_ref), "minReplicas": hpa.min_replicas,
                         "maxReplicas": hpa.max_replicas, "metrics": metrics},
                "status": {"currentReplicas": hpa.status_current_replicas,
                           "desiredReplicas": hpa.status_desired_replicas,
                           "lastScaleTime": hpa.last_scale_time,
                           "currentMetrics": [{"type": m.type,
                                                "resource": {"name": m.resource.name,
                                                              "utilization": m.resource.utilization}}
                                               for m in hpa.status_current_metrics],
                           "conditions": [{"type": c.type, "status": c.status, "reason": c.reason,
                                           "message": c.message, "lastTransitionTime": c.last_transition_time}
                                          for c in hpa.status_conditions]}}

    def _k8s_resourcequota(self, rq: ResourceQuota) -> dict:
        return {"apiVersion": "v1", "kind": "ResourceQuota",
                "metadata": self._meta_to_k8s(rq.name, rq.namespace, rq.uid, rq.labels, {}, rq.creation_timestamp),
                "spec": {"hard": dict(rq.spec_hard)},
                "status": {"hard": dict(rq.status_hard), "used": dict(rq.status_used)}}

    def _k8s_configmap(self, cm: ConfigMap) -> dict:
        d = {"apiVersion": "v1", "kind": "ConfigMap",
             "metadata": self._meta_to_k8s(cm.name, cm.namespace, cm.uid, cm.labels, {}, cm.creation_timestamp)}
        if cm.data:
            d["data"] = dict(cm.data)
        if cm.binary_data:
            d["binaryData"] = dict(cm.binary_data)
        return d

    def _k8s_secret(self, sec: Secret) -> dict:
        return {"apiVersion": "v1", "kind": "Secret",
                "metadata": self._meta_to_k8s(sec.name, sec.namespace, sec.uid, sec.labels, {}, sec.creation_timestamp),
                "type": sec.type, "data": dict(sec.data)}

    def _k8s_endpointslice(self, eps: EndpointSlice) -> dict:
        return {"apiVersion": "discovery.k8s.io/v1", "kind": "EndpointSlice",
                "metadata": self._meta_to_k8s(eps.name, eps.namespace, "", eps.labels, {}, ""),
                "addressType": eps.address_type,
                "endpoints": [{"addresses": list(e.addresses),
                               "conditions": {"ready": e.conditions.ready, "serving": e.conditions.serving,
                                              "terminating": e.conditions.terminating},
                               "nodeName": e.node_name} for e in eps.endpoints],
                "ports": [{"name": p.name, "port": p.port, "protocol": p.protocol} for p in eps.ports]}

    def _k8s_namespace(self, ns: Namespace) -> dict:
        return {"apiVersion": "v1", "kind": "Namespace",
                "metadata": self._meta_to_k8s(ns.name, "", ns.uid, ns.labels, {}, ns.created_at),
                "status": {"phase": ns.phase}}

    def _k8s_storageclass(self, sc: StorageClass) -> dict:
        return {"apiVersion": "storage.k8s.io/v1", "kind": "StorageClass",
                "metadata": self._meta_to_k8s(sc.name, "", "", {}, {}, ""),
                "provisioner": sc.provisioner, "reclaimPolicy": sc.reclaim_policy,
                "volumeBindingMode": sc.volume_binding_mode,
                "allowVolumeExpansion": sc.allow_volume_expansion}

    def _k8s_ingress(self, ing: Ingress) -> dict:
        spec = {}
        if ing.ingress_class_name:
            spec["ingressClassName"] = ing.ingress_class_name
        if ing.spec_rules:
            rules = []
            for r in ing.spec_rules:
                rd = {}
                if r.host:
                    rd["host"] = r.host
                if r.http:
                    paths = []
                    for p in r.http.paths:
                        port_dict = {}
                        if p.backend.service.port.number is not None:
                            port_dict["number"] = p.backend.service.port.number
                        if p.backend.service.port.name:
                            port_dict["name"] = p.backend.service.port.name
                        paths.append({"path": p.path, "pathType": p.path_type,
                                      "backend": {"service": {"name": p.backend.service.name,
                                                              "port": port_dict}}})
                    rd["http"] = {"paths": paths}
                rules.append(rd)
            spec["rules"] = rules
        if ing.spec_tls:
            spec["tls"] = [{"hosts": list(t.hosts), "secretName": t.secret_name} for t in ing.spec_tls]
        status = {}
        if ing.load_balancer_ingress:
            status["loadBalancer"] = {"ingress": [dict(x) for x in ing.load_balancer_ingress]}
        return {"apiVersion": "networking.k8s.io/v1", "kind": "Ingress",
                "metadata": self._meta_to_k8s(ing.name, ing.namespace, ing.uid, ing.labels, {}, ing.creation_timestamp),
                "spec": spec, "status": status}

    # ------------------------------------------------------------------
    # Find / list helpers
    # ------------------------------------------------------------------

    def _find(self, resource_type: str, name: str, namespace: Optional[str]):
        rt = (resource_type or "").lower()
        if rt in ("nodes", "node"):
            return self.config.nodes.get(name)
        if rt in ("namespaces", "namespace"):
            return self.config.namespaces.get(name)
        if rt in ("pvs", "pv", "persistentvolumes", "persistentvolume"):
            return self.config.pvs.get(name)
        if rt in ("storageclasses", "storageclass"):
            return self.config.storageclasses.get(name)
        if rt in ("events", "event"):
            return None
        ns = namespace or "default"
        key = f"{ns}/{name}"
        if rt in ("pods", "pod"):
            return self.config.pods.get(key)
        if rt in ("deployments", "deployment"):
            return self.config.deployments.get(key)
        if rt in ("replicasets", "replicaset"):
            return self.config.replicasets.get(key)
        if rt in ("statefulsets", "statefulset"):
            return self.config.statefulsets.get(key)
        if rt in ("jobs", "job"):
            return self.config.jobs.get(key)
        if rt in ("services", "service"):
            return self.config.services.get(key)
        if rt in ("endpointslices", "endpointslice"):
            return self.config.endpointslices.get(key)
        if rt in ("configmaps", "configmap"):
            return self.config.configmaps.get(key)
        if rt in ("secrets", "secret"):
            return self.config.secrets.get(key)
        if rt in ("pvcs", "pvc", "persistentvolumeclaims", "persistentvolumeclaim"):
            return self.config.pvcs.get(key)
        if rt in ("resourcequotas", "resourcequota"):
            return self.config.resourcequotas.get(key)
        if rt in ("hpa", "hpas", "horizontalpodautoscalers", "horizontalpodautoscaler"):
            return self.config.hpas.get(key)
        if rt in ("ingresses", "ingress"):
            return self.config.ingresses.get(key)
        return None

    def _list_objects(self, resource_type: str, namespace: Optional[str], all_namespaces: bool):
        rt = (resource_type or "").lower()
        if rt in ("nodes", "node"):
            return sorted(self.config.nodes.values(), key=lambda o: o.name)
        if rt in ("namespaces", "namespace"):
            return sorted(self.config.namespaces.values(), key=lambda o: o.name)
        if rt in ("pvs", "pv", "persistentvolumes", "persistentvolume"):
            return sorted(self.config.pvs.values(), key=lambda o: o.name)
        if rt in ("storageclasses", "storageclass"):
            return sorted(self.config.storageclasses.values(), key=lambda o: o.name)
        if rt in ("events", "event"):
            return sorted(self.config.events, key=lambda e: e.last_timestamp)
        ns = namespace or ("__all__" if all_namespaces else "default")
        stores = {
            "pods": self.config.pods, "deployments": self.config.deployments,
            "replicasets": self.config.replicasets, "statefulsets": self.config.statefulsets,
            "jobs": self.config.jobs, "services": self.config.services,
            "endpointslices": self.config.endpointslices, "configmaps": self.config.configmaps,
            "secrets": self.config.secrets, "pvcs": self.config.pvcs,
            "resourcequotas": self.config.resourcequotas, "hpas": self.config.hpas,
            "ingresses": self.config.ingresses,
        }
        key = None
        for alias_group, store in stores.items():
            if rt in alias_group or rt == alias_group or (
                    rt in ("pvc", "pvcs", "persistentvolumeclaims", "persistentvolumeclaim") and alias_group == "pvcs") or (
                    rt in ("hpa", "hpas", "horizontalpodautoscalers", "horizontalpodautoscaler") and alias_group == "hpas"):
                key = alias_group
                break
        if key is None:
            return []
        store = stores[key]
        objs = []
        for k, v in store.items():
            if ns == "__all__":
                objs.append(v)
            elif k.startswith(f"{ns}/"):
                objs.append(v)
        return sorted(objs, key=lambda o: (getattr(o, "namespace", ""), o.name))

    def _parse_label_selector(self, selector: Optional[str]) -> dict:
        if not selector:
            return {}
        result = {}
        for part in selector.split(","):
            part = part.strip()
            if not part:
                continue
            if "=" in part:
                k, v = part.split("=", 1)
                result[k.strip()] = v.strip()
            elif "==" in part:
                k, v = part.split("==", 1)
                result[k.strip()] = v.strip()
        return result

    def _matches_field_selector(self, obj, selector: Optional[str]) -> bool:
        if not selector:
            return True
        for part in selector.split(","):
            part = part.strip()
            if "=" not in part:
                continue
            k, v = part.split("=", 1)
            k = k.strip()
            v = v.strip()
            if k == "metadata.name" and getattr(obj, "name", None) != v:
                return False
            if k == "metadata.namespace" and getattr(obj, "namespace", None) != v:
                return False
            if k == "status.phase" and getattr(obj, "status_phase", None) != v:
                return False
        return True

    # ------------------------------------------------------------------
    # Agent tools
    # ------------------------------------------------------------------

    @tool
    def get(self, resource_type: str = None, name: Optional[str] = None, namespace: Optional[str] = None,
            all_namespaces: bool = False, label_selector: Optional[str] = None,
            field_selector: Optional[str] = None, output: str = "wide") -> dict:
        """List or read resources like kubectl get.

        Args:
            resource_type: Kind of resource (deployments, pods, services, nodes, ...).
            name: Optional object name; when omitted lists matching objects.
            namespace: Namespace scope.
            all_namespaces: List across all namespaces.
            label_selector: Label selector, e.g. "app=frontend".
            field_selector: Field selector, e.g. "metadata.name=foo".
            output: wide | yaml | json.

        Returns:
            Dictionary with a kubectl table (wide) or full object representation.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not resource_type:
            return self._err("Error: resource type is required")
        rt = resource_type.lower()
        if rt not in self.RESOURCE_TYPES:
            return self._err(f"Error from server (BadRequest): the server does not allow this method on the requested resource (get {rt})")
        if name:
            obj = self._find(rt, name, namespace)
            if obj is None:
                return self._err(self._not_found_message(rt, name))
            if output in ("yaml", "json"):
                return self._k8s_object(rt, obj)
            return {"table": self._single_table(rt, obj)}
        objs = self._list_objects(rt, namespace, all_namespaces)
        selector = self._parse_label_selector(label_selector)
        if selector:
            filtered = []
            for o in objs:
                labels = getattr(o, "labels", {}) or {}
                if all(labels.get(k) == v for k, v in selector.items()):
                    filtered.append(o)
            objs = filtered
        objs = [o for o in objs if self._matches_field_selector(o, field_selector)]
        if not objs:
            if rt in ("nodes", "namespaces", "pvs", "storageclasses"):
                return {"table": "No resources found"}
            ns_label = "all namespaces" if all_namespaces else (f"namespace {namespace or 'default'}")
            return {"table": f"No resources found in {ns_label}."}
        if output in ("yaml", "json"):
            return {"items": [self._k8s_object(rt, o) for o in objs]}
        return {"table": self._table(rt, objs, all_namespaces or namespace is not None)}

    @tool
    def describe(self, resource_type: str = None, name: str = None, namespace: Optional[str] = None) -> dict:
        """Return full object detail like kubectl describe.

        Args:
            resource_type: Kind of resource.
            name: Object name.
            namespace: Namespace scope.

        Returns:
            Dictionary with a describe-style text block.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not resource_type or not name:
            return self._err("Error: resource_type and name are required")
        rt = resource_type.lower()
        if rt not in self.RESOURCE_TYPES:
            return self._err(f"Error from server (BadRequest): unknown resource type {rt}")
        if rt in ("events", "event"):
            return {"text": "Cannot describe an individual event."}
        obj = self._find(rt, name, namespace)
        if obj is None:
            return self._err(self._not_found_message(rt, name))
        return {"text": self._describe_text(rt, obj)}

    @tool
    def get_events(self, namespace: Optional[str] = None, field_selector: Optional[str] = None) -> dict:
        """Return the Event list newest-first.

        Args:
            namespace: Namespace scope.
            field_selector: Field selector over event fields.

        Returns:
            Dictionary with an events list.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        events = sorted(self.config.events, key=lambda e: e.last_timestamp, reverse=True)
        if namespace:
            events = [e for e in events if e.involved_object.get("namespace") == namespace]
        if field_selector:
            parts = [p.strip() for p in field_selector.split(",")]
            filtered = []
            for e in events:
                ok = True
                for part in parts:
                    if "=" not in part:
                        continue
                    k, v = part.split("=", 1)
                    k = k.strip()
                    v = v.strip()
                    if k == "type" and e.type != v:
                        ok = False
                    elif k == "reason" and e.reason != v:
                        ok = False
                    elif k == "involvedObject.name" and e.involved_object.get("name") != v:
                        ok = False
                    elif k == "involvedObject.kind" and e.involved_object.get("kind") != v:
                        ok = False
                if ok:
                    filtered.append(e)
            events = filtered
        return {"events": [{
            "type": e.type, "reason": e.reason, "message": e.message,
            "source_component": e.source_component,
            "involved_object": dict(e.involved_object), "count": e.count,
            "first_timestamp": e.first_timestamp, "last_timestamp": e.last_timestamp,
        } for e in events]}

    @tool
    def logs(self, pod: str = None, container: Optional[str] = None, namespace: Optional[str] = None,
             previous: bool = False, tail: Optional[int] = None) -> dict:
        """Return simulated container stdout for a Pod.

        Args:
            pod: Pod name.
            container: Container name (required for multi-container Pods).
            namespace: Namespace scope.
            previous: Return logs of the previous terminated container.
            tail: Maximum number of lines.

        Returns:
            Dictionary with log lines.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not pod:
            return self._err("Error: pod name is required")
        ns = namespace or "default"
        p = self.config.pods.get(f"{ns}/{pod}")
        if p is None:
            return self._err(f'Error from server (NotFound): pods "{pod}" not found')
        cname = container
        if cname is None:
            if len(p.containers) == 1:
                cname = p.containers[0].name
            elif len(p.containers) > 1:
                return self._err(f'Error from server (BadRequest): a container name must be specified for pod {pod}, choose one of: {", ".join(c.name for c in p.containers)}')
            else:
                return self._err(f'Error from server (BadRequest): pod {pod} has no containers')
        st = next((s for s in p.container_statuses if s.name == cname), None)
        if st is None:
            return self._err(f'Error from server (BadRequest): container "{cname}" not found in pod "{pod}"')
        lines = self._container_log_lines(p, cname, st, previous)
        if isinstance(lines, str):
            return self._err(lines)
        if tail is not None and tail >= 0:
            lines = lines[-tail:]
        return {"lines": lines, "container": cname}

    def _container_log_lines(self, pod: Pod, cname: str, st: ContainerStatus, previous: bool):
        if previous:
            if st.last_state.terminated:
                return self._terminated_log_lines(pod, cname)
            return f'Error from server (BadRequest): previous terminated container "{cname}" in pod "{pod.name}" not found'
        if st.state.waiting:
            if st.state.waiting.reason == "CrashLoopBackOff":
                return self._crash_log_lines(pod, cname)
            return (f'container "{cname}" in pod "{pod.name}" is waiting to start: {st.state.waiting.reason}')
        if st.state.terminated:
            return self._terminated_log_lines(pod, cname)
        return self._running_log_lines(pod, cname)

    def _crash_log_lines(self, pod: Pod, cname: str) -> List[str]:
        c = next((x for x in pod.containers if x.name == cname), None)
        if c and c.image.startswith("nginx"):
            base = self._tick_timestamp(self.config.current_tick)
            return [
                f"{_add_seconds(base, -300)} ERROR DB connection failed: unknown host redis-db",
                f"{_add_seconds(base, -299)} ERROR retrying...",
            ]
        return [f"{self._now()} ERROR process exited with code 1"]

    def _running_log_lines(self, pod: Pod, cname: str) -> List[str]:
        c = next((x for x in pod.containers if x.name == cname), None)
        base = self._now()
        if c and c.image.startswith("redis"):
            return [f"{base} 1:M * Ready to accept connections tcp"]
        if c and c.image.startswith("nginx"):
            return [f"{base} [notice] 1#1: start worker processes"]
        if c and c.image.startswith("busybox"):
            return [f"{base} backup ok"]
        return [f"{base} (stdout from {cname})"]

    def _terminated_log_lines(self, pod: Pod, cname: str) -> List[str]:
        c = next((x for x in pod.containers if x.name == cname), None)
        base = self._now()
        if c and c.image.startswith("nginx"):
            return [f"{_add_seconds(base, -300)} ERROR DB connection failed: unknown host redis-db",
                    f"{_add_seconds(base, -299)} ERROR retrying..."]
        if c and c.image.startswith("busybox"):
            return [f"{base} backup ok"]
        return [f"{base} (previous instance of {cname})"]

    @tool
    def exec(self, pod: str = None, container: Optional[str] = None, namespace: Optional[str] = None,
             command: Optional[list] = None) -> dict:
        """Run a command inside a container (simulated).

        Args:
            pod: Pod name.
            container: Container name.
            namespace: Namespace scope.
            command: Command and arguments.

        Returns:
            Dictionary with simulated stdout and exit code.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not pod:
            return self._err("Error: pod name is required")
        ns = namespace or "default"
        p = self.config.pods.get(f"{ns}/{pod}")
        if p is None:
            return self._err(f'Error from server (NotFound): pods "{pod}" not found')
        cname = container
        if cname is None:
            if len(p.containers) == 1:
                cname = p.containers[0].name
            else:
                return self._err(f'Error from server (BadRequest): a container name must be specified for pod {pod}')
        st = next((s for s in p.container_statuses if s.name == cname), None)
        if st is None or (st.state.waiting is not None and not st.started):
            return self._err(f'error: unable to upgrade connection: container not found ("{cname}")')
        cmd = command or []
        if cmd and cmd[0] == "redis-cli" and "ping" in cmd:
            return {"stdout": "PONG\n", "exit_code": 0}
        if cmd and cmd[0] == "sh" and cmd[-1] == "env":
            env_lines = "\n".join(f"{e.name}={e.value or ''}" for e in p.containers[0].env if e.value is not None)
            return {"stdout": env_lines + "\n", "exit_code": 0}
        return {"stdout": f"PID 1 {cname}\n", "exit_code": 0}

    @tool
    def top_nodes(self) -> dict:
        """Return CPU and memory usage per node like kubectl top nodes.

        Returns:
            Dictionary with a usage table.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        rows = []
        for node in sorted(self.config.nodes.values(), key=lambda n: n.name):
            used_cpu = 0
            used_mem = 0
            for p in self.config.pods.values():
                if p.node_name != node.name or p.deletion_timestamp:
                    continue
                used_cpu += self._pod_cpu_usage_m(p, self.config.current_tick)
                used_mem += self._pod_mem_usage_m(p)
            alloc_cpu = _parse_cpu(node.status_allocatable.get("cpu", "0"))
            alloc_mem = _parse_mem(node.status_allocatable.get("memory", "0"))
            cpu_pct = int(used_cpu * 100 / alloc_cpu) if alloc_cpu else 0
            mem_pct = int(used_mem * 100 / alloc_mem) if alloc_mem else 0
            rows.append(f"{node.name:<8} {used_cpu}m   {cpu_pct}%   {used_mem}Mi   {mem_pct}%")
        return {"table": "NAME     CPU(cores)   CPU%   MEMORY(bytes)   MEMORY%\n" + "\n".join(rows)}

    @tool
    def top_pods(self, namespace: Optional[str] = None, label_selector: Optional[str] = None) -> dict:
        """Return CPU and memory usage per Pod like kubectl top pods.

        Args:
            namespace: Namespace scope.
            label_selector: Label selector.

        Returns:
            Dictionary with a usage table.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        ns = namespace or "default"
        selector = self._parse_label_selector(label_selector)
        pods = []
        for p in self.config.pods.values():
            if p.namespace != ns or p.deletion_timestamp:
                continue
            if selector and not all(p.labels.get(k) == v for k, v in selector.items()):
                continue
            pods.append(p)
        pods.sort(key=lambda p: p.name)
        rows = []
        for p in pods:
            rows.append(f"{p.name:<32} {self._pod_cpu_usage_m(p, self.config.current_tick)}m   {self._pod_mem_usage_m(p)}Mi")
        return {"table": "NAME                             CPU(cores)   MEMORY(bytes)\n" + "\n".join(rows)}

    @tool
    def apply(self, manifest: dict = None) -> dict:
        """Create or update any kind from a manifest.

        Args:
            manifest: Full manifest {apiVersion, kind, metadata, spec}.

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not manifest or not isinstance(manifest, dict):
            return self._err("Error from server (Invalid): manifest is required")
        kind = manifest.get("kind", "")
        meta = manifest.get("metadata", {}) or {}
        spec = manifest.get("spec", {}) or {}
        name = meta.get("name")
        ns = meta.get("namespace", "default")
        if not name:
            return self._err("Error from server (Invalid): metadata.name is required")
        rt = kind.lower() + "s"
        if kind == "Deployment":
            return self._apply_deployment(name, ns, meta, spec, manifest)
        if kind == "StatefulSet":
            return self._apply_statefulset(name, ns, meta, spec)
        if kind == "Job":
            return self._apply_job(name, ns, meta, spec)
        if kind == "Pod":
            return self._apply_pod(name, ns, meta, spec)
        if kind == "Service":
            return self._apply_service(name, ns, meta, spec)
        if kind == "ConfigMap":
            return self._apply_configmap(name, ns, meta, spec)
        if kind == "Secret":
            return self._apply_secret(name, ns, meta, spec)
        if kind == "PersistentVolumeClaim":
            return self._apply_pvc(name, ns, meta, spec)
        if kind == "ResourceQuota":
            return self._apply_resourcequota(name, ns, meta, spec)
        if kind == "HorizontalPodAutoscaler":
            return self._apply_hpa(name, ns, meta, spec)
        if kind == "Ingress":
            return self._apply_ingress(name, ns, meta, spec)
        if kind == "Namespace":
            return self._apply_namespace(name, meta, spec)
        if kind in ("PersistentVolume",):
            return self._err("Error from server (Invalid): PersistentVolume creation via apply is not supported")
        return self._err(f"Error from server (Invalid): unsupported kind {kind}")

    def _apply_deployment(self, name: str, ns: str, meta: dict, spec: dict, manifest: dict) -> dict:
        key = f"{ns}/{name}"
        existing = self.config.deployments.get(key)
        replicas = int(spec.get("replicas", 1))
        sel_raw = spec.get("selector", {})
        selector = dict(sel_raw.get("matchLabels", sel_raw)) if isinstance(sel_raw, dict) else {}
        template = self._parse_template(spec.get("template", {}))
        if selector and template.labels and not all(template.labels.get(k) == v for k, v in selector.items()):
            return self._err("Error from server (Invalid): spec.template.metadata.labels: Invalid value: "
                             "`selector` does not match template `labels`")
        if existing is not None:
            if selector and existing.spec_selector != selector:
                return self._err("Error from server (Invalid): spec.selector is immutable")
            existing.spec_replicas = replicas
            existing.spec_template = template
            existing.strategy_type = spec.get("strategy", {}).get("type", "RollingUpdate")
            ru = spec.get("strategy", {}).get("rollingUpdate", {})
            existing.max_surge = str(ru.get("maxSurge", existing.max_surge))
            existing.max_unavailable = str(ru.get("maxUnavailable", existing.max_unavailable))
            existing.min_ready_seconds = int(spec.get("minReadySeconds", existing.min_ready_seconds))
            existing.revision_history_limit = int(spec.get("revisionHistoryLimit", existing.revision_history_limit))
            existing.progress_deadline_seconds = int(spec.get("progressDeadlineSeconds", existing.progress_deadline_seconds))
            existing.paused = bool(spec.get("paused", existing.paused))
            return {"message": f"deployment.apps/{name} configured"}
        dep = Deployment(
            name=name, namespace=ns, uid=self._next_uid(),
            labels=dict(meta.get("labels", {})), annotations=dict(meta.get("annotations", {})),
            spec_replicas=replicas, spec_selector=selector, spec_template=template,
            strategy_type=spec.get("strategy", {}).get("type", "RollingUpdate"),
            min_ready_seconds=int(spec.get("minReadySeconds", 0)),
            revision_history_limit=int(spec.get("revisionHistoryLimit", 10)),
            progress_deadline_seconds=int(spec.get("progressDeadlineSeconds", 600)),
            paused=bool(spec.get("paused", False)),
            creation_timestamp=self._now())
        ru = spec.get("strategy", {}).get("rollingUpdate", {})
        dep.max_surge = str(ru.get("maxSurge", "25%"))
        dep.max_unavailable = str(ru.get("maxUnavailable", "25%"))
        self.config.deployments[key] = dep
        return {"message": f"deployment.apps/{name} created"}

    def _apply_statefulset(self, name: str, ns: str, meta: dict, spec: dict) -> dict:
        key = f"{ns}/{name}"
        existing = self.config.statefulsets.get(key)
        selector = dict((spec.get("selector", {}) or {}).get("matchLabels", {}))
        template = self._parse_template(spec.get("template", {}))
        vcts = []
        for vct in spec.get("volumeClaimTemplates", []):
            vmeta = vct.get("metadata", {}) or {}
            vspec = vct.get("spec", {}) or {}
            vcts.append(PersistentVolumeClaim(
                name=vmeta.get("name", ""), namespace=ns,
                spec_access_modes=list(vspec.get("accessModes", [])),
                resources_requests_storage=(vspec.get("resources", {}).get("requests", {}) or {}).get("storage", ""),
                storage_class_name=vspec.get("storageClassName", "")))
        if existing is not None:
            existing.spec_replicas = int(spec.get("replicas", existing.spec_replicas))
            existing.spec_template = template
            existing.service_name = spec.get("serviceName", existing.service_name)
            existing.volume_claim_templates = vcts or existing.volume_claim_templates
            return {"message": f"statefulset.apps/{name} configured"}
        sts = StatefulSet(
            name=name, namespace=ns, uid=self._next_uid(),
            labels=dict(meta.get("labels", {})), annotations=dict(meta.get("annotations", {})),
            service_name=spec.get("serviceName", ""), spec_replicas=int(spec.get("replicas", 1)),
            spec_selector=selector, spec_template=template,
            pod_management_policy=spec.get("podManagementPolicy", "OrderedReady"),
            update_strategy_type=spec.get("updateStrategy", {}).get("type", "RollingUpdate"),
            volume_claim_templates=vcts, creation_timestamp=self._now())
        self.config.statefulsets[key] = sts
        return {"message": f"statefulset.apps/{name} created"}

    def _apply_job(self, name: str, ns: str, meta: dict, spec: dict) -> dict:
        key = f"{ns}/{name}"
        if key in self.config.jobs:
            return self._err(f'Error from server (AlreadyExists): jobs.batch "{name}" already exists')
        template = self._parse_template(spec.get("template", {}))
        if template.restart_policy not in ("Never", "OnFailure"):
            return self._err("Error from server (Invalid): spec.template.spec.restartPolicy: Invalid value: "
                             "only 'Never' or 'OnFailure' is allowed for jobs")
        job = Job(
            name=name, namespace=ns, uid=self._next_uid(),
            labels=dict(meta.get("labels", {})), annotations=dict(meta.get("annotations", {})),
            spec_completions=int(spec.get("completions", 1)), spec_parallelism=int(spec.get("parallelism", 1)),
            backoff_limit=int(spec.get("backoffLimit", 6)), suspend=bool(spec.get("suspend", False)),
            ttl_seconds_after_finished=spec.get("ttlSecondsAfterFinished"),
            spec_template=template, completion_mode=spec.get("completionMode", "NonIndexed"),
            creation_timestamp=self._now())
        self.config.jobs[key] = job
        return {"message": f"job.batch/{name} created"}

    def _apply_pod(self, name: str, ns: str, meta: dict, spec: dict) -> dict:
        key = f"{ns}/{name}"
        if key in self.config.pods:
            return self._err(f'Error from server (AlreadyExists): pods "{name}" already exists')
        template = self._parse_template({"spec": spec, "metadata": meta})
        containers = [Container(**c.model_dump()) for c in template.containers]
        pod = Pod(
            name=name, namespace=ns, uid=self._next_uid(), labels=dict(template.labels),
            annotations=dict(template.annotations), containers=containers,
            init_containers=[Container(**c.model_dump()) for c in template.init_containers],
            restart_policy=template.restart_policy, node_selector=dict(template.node_selector),
            tolerations=[Toleration(**t.model_dump()) for t in template.tolerations],
            termination_grace_period_seconds=template.termination_grace_period_seconds,
            active_deadline_seconds=template.active_deadline_seconds,
            scheduler_name=template.scheduler_name,
            image_pull_secrets=[dict(x) for x in template.image_pull_secrets],
            volumes=[Volume(**v.model_dump()) for v in template.volumes],
            qos_class=self._qos_class(containers), creation_timestamp=self._now())
        ok, msg = self._try_create_pod(pod)
        if not ok:
            return self._err(f'Error from server (Forbidden): error when creating "/manifest.yaml": '
                             f'pods "{pod.name}" is forbidden: {msg}')
        return {"message": f"pod/{name} created"}

    def _apply_service(self, name: str, ns: str, meta: dict, spec: dict) -> dict:
        key = f"{ns}/{name}"
        ports = []
        for p in spec.get("ports", []):
            ports.append(ServicePort(
                name=p.get("name", ""), protocol=p.get("protocol", "TCP"), port=int(p.get("port", 0)),
                target_port=p.get("targetPort"), node_port=p.get("nodePort")))
        selector = dict(spec.get("selector", {}))
        stype = spec.get("type", "ClusterIP")
        existing = self.config.services.get(key)
        if existing is not None:
            existing.spec_type = stype
            existing.spec_selector = selector
            existing.spec_ports = ports
            existing.external_name = spec.get("externalName", existing.external_name)
            return {"message": f"service/{name} configured"}
        svc = Service(
            name=name, namespace=ns, uid=self._next_uid(),
            labels=dict(meta.get("labels", {})), spec_type=stype, spec_selector=selector,
            spec_ports=ports, external_name=spec.get("externalName", ""),
            allocate_load_balancer_node_ports=spec.get("allocateLoadBalancerNodePorts", True),
            creation_timestamp=self._now())
        if spec.get("clusterIP") == "None":
            svc.cluster_ip = "None"
            svc.cluster_ips = ["None"]
        self.config.services[key] = svc
        return {"message": f"service/{name} created"}

    def _apply_configmap(self, name: str, ns: str, meta: dict, spec: dict) -> dict:
        key = f"{ns}/{name}"
        existing = self.config.configmaps.get(key)
        if existing is not None:
            if existing.immutable:
                return self._err(f'Error from server (Forbidden): configmaps "{name}" is forbidden: cannot update immutable ConfigMap')
            existing.data = dict(spec.get("data", {}))
            existing.binary_data = dict(spec.get("binaryData", {}))
            return {"message": f"configmap/{name} configured"}
        cm = ConfigMap(name=name, namespace=ns, uid=self._next_uid(),
                       labels=dict(meta.get("labels", {})), data=dict(spec.get("data", {})),
                       binary_data=dict(spec.get("binaryData", {})),
                       immutable=bool(spec.get("immutable", False)), creation_timestamp=self._now())
        self.config.configmaps[key] = cm
        return {"message": f"configmap/{name} created"}

    def _apply_secret(self, name: str, ns: str, meta: dict, spec: dict) -> dict:
        key = f"{ns}/{name}"
        existing = self.config.secrets.get(key)
        data = dict(spec.get("data", {}))
        string_data = dict(spec.get("stringData", {}))
        if set(data.keys()) & set(string_data.keys()):
            return self._err("Error from server (InvalidValue): stringData keys cannot also appear in data")
        merged = {}
        for k, v in data.items():
            merged[k] = v if _looks_base64(v) else base64.b64encode(str(v).encode()).decode()
        for k, v in string_data.items():
            merged[k] = base64.b64encode(str(v).encode()).decode()
        if existing is not None:
            if existing.immutable:
                return self._err(f'Error from server (Forbidden): secrets "{name}" is forbidden: cannot update immutable Secret')
            existing.type = spec.get("type", existing.type)
            existing.data = merged
            existing.string_data = dict(string_data)
            return {"message": f"secret/{name} configured"}
        sec = Secret(name=name, namespace=ns, uid=self._next_uid(), labels=dict(meta.get("labels", {})),
                     type=spec.get("type", "Opaque"), data=merged, string_data=dict(string_data),
                     immutable=bool(spec.get("immutable", False)), creation_timestamp=self._now())
        self.config.secrets[key] = sec
        return {"message": f"secret/{name} created"}

    def _apply_pvc(self, name: str, ns: str, meta: dict, spec: dict) -> dict:
        key = f"{ns}/{name}"
        if key in self.config.pvcs:
            return self._err(f'Error from server (AlreadyExists): persistentvolumeclaims "{name}" already exists')
        storage = (spec.get("resources", {}).get("requests", {}) or {}).get("storage", "")
        if not storage or _parse_storage_to_mi(storage) <= 0:
            return self._err('Error from server (InvalidValue): spec.resources.requests.storage: Invalid value: "0": must be positive')
        access_modes = list(spec.get("accessModes", []))
        pvc = PersistentVolumeClaim(
            name=name, namespace=ns, uid=self._next_uid(), spec_access_modes=access_modes,
            resources_requests_storage=storage, storage_class_name=spec.get("storageClassName", ""),
            status_phase="Pending", creation_timestamp=self._now())
        self.config.pvcs[key] = pvc
        return {"message": f"persistentvolumeclaim/{name} created"}

    def _apply_resourcequota(self, name: str, ns: str, meta: dict, spec: dict) -> dict:
        key = f"{ns}/{name}"
        if key in self.config.resourcequotas:
            return self._err(f'Error from server (AlreadyExists): resourcequotas "{name}" already exists')
        hard = {k: str(v) for k, v in (spec.get("hard", {}) or {}).items()}
        for res in hard:
            if res not in ("pods", "requests.cpu", "requests.memory", "limits.cpu", "limits.memory",
                           "count/pods", "count/deployments.apps", "count/statefulsets.apps", "count/jobs.batch"):
                return self._err(f'Error from server (InvalidValue): spec.hard[{res}]: Invalid value: unsupported resource name')
        rq = ResourceQuota(name=name, namespace=ns, uid=self._next_uid(),
                           labels=dict(meta.get("labels", {})), spec_hard=hard, status_hard=dict(hard),
                           creation_timestamp=self._now())
        self.config.resourcequotas[key] = rq
        self._recompute_quota(ns)
        return {"message": f"resourcequota/{name} created"}

    def _apply_hpa(self, name: str, ns: str, meta: dict, spec: dict) -> dict:
        key = f"{ns}/{name}"
        if key in self.config.hpas:
            return self._err(f'Error from server (AlreadyExists): horizontalpodautoscalers.autoscaling "{name}" already exists')
        target = dict(spec.get("scaleTargetRef", {}))
        min_r = int(spec.get("minReplicas", 1))
        max_r = int(spec.get("maxReplicas", 10))
        if min_r < 1 or max_r < 1 or min_r > max_r:
            return self._err(f'Error from server (InvalidValue): spec.maxReplicas: Invalid value: {max_r}: '
                             f'must be greater than or equal to spec.minReplicas ({min_r})')
        metrics = []
        for m in spec.get("metrics", []):
            if m.get("type") == "Resource" and "resource" in m:
                res = m["resource"]
                target_dict = res.get("target", {})
                metrics.append(HPAMetric(type="Resource", resource=MetricResource(
                    name=res.get("name", "cpu"),
                    target=MetricTarget(type=target_dict.get("type", "Utilization"),
                                        average_utilization=target_dict.get("averageUtilization")))))
        hpa = HorizontalPodAutoscaler(
            name=name, namespace=ns, uid=self._next_uid(), labels=dict(meta.get("labels", {})),
            scale_target_ref=target, min_replicas=min_r, max_replicas=max_r,
            spec_metrics=metrics, creation_timestamp=self._now())
        self.config.hpas[key] = hpa
        return {"message": f"horizontalpodautoscaler.autoscaling/{name} created"}

    def _apply_ingress(self, name: str, ns: str, meta: dict, spec: dict) -> dict:
        key = f"{ns}/{name}"
        if key in self.config.ingresses:
            return self._err(f'Error from server (AlreadyExists): ingresses.networking.k8s.io "{name}" already exists')
        spec_int = _deep_camel_to_snake(spec)
        rules = []
        for r in spec_int.get("rules", []):
            http = r.get("http")
            http_model = None
            if http:
                paths = []
                for p in http.get("paths", []):
                    backend = p.get("backend", {})
                    service = backend.get("service", {})
                    port = service.get("port", {})
                    paths.append(HTTPIngressPath(
                        path=p.get("path", "/"), path_type=p.get("path_type", "Prefix"),
                        backend=IngressBackend(service=IngressBackendService(
                            name=service.get("name", ""),
                            port=IngressBackendServicePort(name=port.get("name", ""),
                                                           number=port.get("number"))))))
                http_model = HTTPIngressRuleValue(paths=paths)
            rules.append(IngressRule(host=r.get("host", ""), http=http_model))
        tls = [IngressTLS(hosts=list(t.get("hosts", [])), secret_name=t.get("secret_name", ""))
               for t in spec_int.get("tls", [])]
        ing = Ingress(name=name, namespace=ns, uid=self._next_uid(), labels=dict(meta.get("labels", {})),
                      ingress_class_name=spec.get("ingressClassName", ""),
                      spec_rules=rules, spec_tls=tls, creation_timestamp=self._now())
        self.config.ingresses[key] = ing
        return {"message": f"ingress.networking.k8s.io/{name} created"}

    def _apply_namespace(self, name: str, meta: dict, spec: dict) -> dict:
        if name in self.config.namespaces:
            return self._err(f'Error from server (AlreadyExists): namespaces "{name}" already exists')
        ns = Namespace(name=name, uid=self._next_uid(), phase="Active",
                       labels=dict(meta.get("labels", {})), created_at=self._now())
        self.config.namespaces[name] = ns
        return {"message": f"namespace/{name} created"}

    @tool
    def delete(self, resource_type: str = None, name: str = None, namespace: Optional[str] = None,
               cascade: str = "Background") -> dict:
        """Delete a resource by type/name.

        Args:
            resource_type: Kind of resource.
            name: Object name.
            namespace: Namespace scope.
            cascade: Background | Foreground | Orphan.

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not resource_type or not name:
            return self._err("Error: resource_type and name are required")
        rt = resource_type.lower()
        obj = self._find(rt, name, namespace)
        if obj is None:
            return self._err(self._not_found_message(rt, name))
        singular, group, _ = self.RESOURCE_TYPES[rt]
        ns = namespace or "default"
        if rt in ("deployments", "deployment"):
            dep = obj
            owned = [rs for rs in self.config.replicasets.values() if self._rs_owned_by(rs, dep)]
            del self.config.deployments[f"{ns}/{dep.name}"]
            if cascade == "Orphan":
                return {"message": f"deployment.apps \"{name}\" deleted"}
            for rs in owned:
                pods = [p for p in self.config.pods.values()
                        if p.namespace == dep.namespace and self._pod_owner_rs(p) == rs.name]
                for p in pods:
                    self._delete_pod(p, self.config.current_tick)
                self.config.replicasets.pop(f"{dep.namespace}/{rs.name}", None)
            return {"message": f"deployment.apps \"{name}\" deleted"}
        if rt in ("pods", "pod"):
            self._delete_pod(obj, self.config.current_tick)
            return {"message": f"pod \"{name}\" deleted"}
        if rt in ("services", "service"):
            del self.config.services[f"{ns}/{name}"]
            for k in list(self.config.endpointslices.keys()):
                eps = self.config.endpointslices[k]
                if eps.namespace == ns and eps.labels.get("kubernetes.io/service-name") == name:
                    del self.config.endpointslices[k]
            return {"message": f"service \"{name}\" deleted"}
        if rt in ("statefulsets", "statefulset"):
            sts = obj
            del self.config.statefulsets[f"{ns}/{name}"]
            if cascade != "Orphan":
                for p in [p for p in self.config.pods.values()
                          if p.namespace == ns and self._pod_owner_sts(p) == name]:
                    self._delete_pod(p, self.config.current_tick)
            return {"message": f"statefulset.apps \"{name}\" deleted"}
        if rt in ("jobs", "job"):
            job = obj
            del self.config.jobs[f"{ns}/{name}"]
            if cascade != "Orphan":
                for p in [p for p in self.config.pods.values()
                          if p.namespace == ns and self._pod_owner_job(p) == name]:
                    self._delete_pod(p, self.config.current_tick)
            return {"message": f"job.batch \"{name}\" deleted"}
        if rt in ("pvcs", "pvc", "persistentvolumeclaims", "persistentvolumeclaim"):
            obj.deletion_timestamp = self._now()
            return {"message": f"persistentvolumeclaim \"{name}\" deleted"}
        if rt in ("configmaps", "configmap"):
            del self.config.configmaps[f"{ns}/{name}"]
            return {"message": f"configmap \"{name}\" deleted"}
        if rt in ("secrets", "secret"):
            del self.config.secrets[f"{ns}/{name}"]
            return {"message": f"secret \"{name}\" deleted"}
        if rt in ("resourcequotas", "resourcequota"):
            del self.config.resourcequotas[f"{ns}/{name}"]
            self._recompute_quota(ns)
            return {"message": f"resourcequota \"{name}\" deleted"}
        if rt in ("hpa", "hpas", "horizontalpodautoscalers", "horizontalpodautoscaler"):
            del self.config.hpas[f"{ns}/{name}"]
            return {"message": f"horizontalpodautoscaler.autoscaling \"{name}\" deleted"}
        if rt in ("ingresses", "ingress"):
            del self.config.ingresses[f"{ns}/{name}"]
            return {"message": f"ingress.networking.k8s.io \"{name}\" deleted"}
        if rt in ("namespaces", "namespace"):
            self.config.namespaces[name].phase = "Terminating"
            return {"message": f"namespace \"{name}\" deleted"}
        if rt in ("nodes", "node"):
            return self._err(f"Error from server (Forbidden): nodes \"{name}\" is forbidden: node is required by the cluster")
        return self._err(f"Error from server (BadRequest): unsupported delete for {rt}")

    @tool
    def scale(self, resource_type: str = None, name: str = None, namespace: Optional[str] = None,
              replicas: int = None) -> dict:
        """Set spec.replicas on a Deployment, StatefulSet, or ReplicaSet.

        Args:
            resource_type: deployments | statefulsets | replicasets.
            name: Object name.
            namespace: Namespace scope.
            replicas: New desired replica count.

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not resource_type or not name:
            return self._err("Error: resource_type and name are required")
        if replicas is None or replicas < 0:
            return self._err("Error from server (InvalidValue): spec.replicas: Invalid value: "
                             f"{replicas}: must be greater than or equal to 0")
        rt = resource_type.lower()
        obj = self._find(rt, name, namespace)
        if obj is None:
            return self._err(self._not_found_message(rt, name))
        obj.spec_replicas = replicas
        return {"message": f"{rt}.apps/{name} scaled to {replicas}"}

    @tool
    def patch(self, resource_type: str = None, name: str = None, namespace: Optional[str] = None,
              patch: dict = None) -> dict:
        """Apply a strategic-merge patch to the object's spec.

        Args:
            resource_type: Kind of resource.
            name: Object name.
            namespace: Namespace scope.
            patch: Strategic merge patch (camelCase JSON shape).

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not resource_type or not name or not isinstance(patch, dict):
            return self._err("Error: resource_type, name and patch are required")
        rt = resource_type.lower()
        obj = self._find(rt, name, namespace)
        if obj is None:
            return self._err(self._not_found_message(rt, name))
        if "status" in patch:
            return self._err("Error from server (Invalid): status: Invalid value: cannot patch status")
        ns = namespace or "default"
        if rt in ("deployments", "deployment"):
            err = self._patch_deployment(obj, patch)
            if err:
                return self._err(err)
            return {"message": f"deployment.apps/{name} patched"}
        if rt in ("statefulsets", "statefulset"):
            err = self._patch_statefulset(obj, patch)
            if err:
                return self._err(err)
            return {"message": f"statefulset.apps/{name} patched"}
        if rt in ("services", "service"):
            self._patch_service(obj, patch)
            return {"message": f"service/{name} patched"}
        if rt in ("pvcs", "pvc", "persistentvolumeclaims", "persistentvolumeclaim"):
            self._patch_pvc(obj, patch)
            return {"message": f"persistentvolumeclaim/{name} patched"}
        if rt in ("nodes", "node"):
            self._patch_node(obj, patch)
            return {"message": f"node/{name} patched"}
        if rt in ("hpa", "hpas", "horizontalpodautoscalers", "horizontalpodautoscaler"):
            self._patch_hpa(obj, patch)
            return {"message": f"horizontalpodautoscaler.autoscaling/{name} patched"}
        if rt in ("secrets", "secret"):
            err = self._patch_secret(obj, patch)
            if err:
                return self._err(err)
            return {"message": f"secret/{name} patched"}
        if rt in ("configmaps", "configmap"):
            err = self._patch_configmap(obj, patch)
            if err:
                return self._err(err)
            return {"message": f"configmap/{name} patched"}
        if rt in ("jobs", "job"):
            if "spec" in patch:
                sp = patch["spec"]
                if "parallelism" in sp:
                    obj.spec_parallelism = max(1, int(sp["parallelism"]))
                if "completions" in sp:
                    obj.spec_completions = int(sp["completions"])
                if "suspend" in sp:
                    obj.suspend = bool(sp["suspend"])
            return {"message": f"job.batch/{name} patched"}
        if rt in ("resourcequotas", "resourcequota"):
            if "spec" in patch and "hard" in patch.get("spec", {}):
                for k, v in patch["spec"]["hard"].items():
                    obj.spec_hard[k] = str(v)
                self._recompute_quota(ns)
            return {"message": f"resourcequota/{name} patched"}
        return self._err(f"Error from server (Invalid): cannot patch resource type {rt}")

    def _merge_container(self, existing: Container, pc: dict) -> Container:
        new = existing.model_dump()
        if "image" in pc:
            new["image"] = pc["image"]
            new["image_pull_policy"] = pc.get("imagePullPolicy", "")
            if not new["image_pull_policy"]:
                new["image_pull_policy"] = "Always" if (pc["image"].endswith(":latest") or ":" not in pc["image"]) else "IfNotPresent"
        if "imagePullPolicy" in pc:
            new["image_pull_policy"] = pc["imagePullPolicy"]
        if "command" in pc:
            new["command"] = list(pc["command"])
        if "args" in pc:
            new["args"] = list(pc["args"])
        if "env" in pc:
            envs = {e["name"]: e for e in new["env"]}
            for e in pc["env"]:
                ename = e.get("name", "")
                if ename in envs:
                    if "value" in e:
                        envs[ename] = {**envs[ename], "name": ename, "value": e["value"], "value_from": None}
                    elif "valueFrom" in e:
                        vf = _deep_camel_to_snake(e["valueFrom"])
                        envs[ename] = {**envs[ename], "name": ename, "value": None, "value_from": {
                            "config_map_key_ref": vf.get("config_map_key_ref"),
                            "secret_key_ref": vf.get("secret_key_ref")}}
                else:
                    ed = {"name": ename}
                    if "value" in e:
                        ed["value"] = e["value"]
                    if "valueFrom" in e:
                        vf = _deep_camel_to_snake(e["valueFrom"])
                        ed["value_from"] = {"config_map_key_ref": vf.get("config_map_key_ref"),
                                            "secret_key_ref": vf.get("secret_key_ref")}
                    envs[ename] = ed
            new["env"] = list(envs.values())
        if "resources" in pc:
            res = dict(new.get("resources", {}))
            for kind in ("requests", "limits"):
                if kind in pc["resources"]:
                    res[kind] = {**res.get(kind, {}), **pc["resources"][kind]}
            new["resources"] = res
        if "readinessProbe" in pc:
            new["readiness_probe"] = self._merge_probe(existing.readiness_probe, pc["readinessProbe"]).model_dump()
        if "livenessProbe" in pc:
            new["liveness_probe"] = self._merge_probe(existing.liveness_probe, pc["livenessProbe"]).model_dump()
        if "startupProbe" in pc:
            new["startup_probe"] = self._merge_probe(existing.startup_probe, pc["startupProbe"]).model_dump()
        if "ports" in pc:
            ports = {p.get("name", ""): p for p in new["ports"]}
            for p in pc["ports"]:
                pname = p.get("name", "")
                if pname in ports:
                    ports[pname] = {**ports[pname], "name": pname, "container_port": p.get("containerPort", ports[pname].get("container_port", 0)),
                                    "protocol": p.get("protocol", ports[pname].get("protocol", "TCP"))}
                else:
                    ports[pname] = {"name": pname, "container_port": p.get("containerPort", 0),
                                    "protocol": p.get("protocol", "TCP")}
            new["ports"] = list(ports.values())
        if "volumeMounts" in pc:
            vms = {vm.get("mountPath", ""): vm for vm in new["volume_mounts"]}
            for vm in pc["volumeMounts"]:
                mp = vm.get("mountPath", "")
                if mp in vms:
                    vms[mp] = {**vms[mp], "name": vm.get("name", vms[mp].get("name", "")), "mount_path": mp,
                               "read_only": vm.get("readOnly", vms[mp].get("read_only", False)),
                               "sub_path": vm.get("subPath", vms[mp].get("sub_path", ""))}
                else:
                    vms[mp] = {"name": vm.get("name", ""), "mount_path": mp,
                               "read_only": vm.get("readOnly", False), "sub_path": vm.get("subPath", "")}
            new["volume_mounts"] = list(vms.values())
        return Container(**new)

    def _merge_probe(self, existing: Optional[Probe], pp: dict) -> Probe:
        cur = existing.model_dump() if existing else {}
        if "httpGet" in pp:
            cur["probe_type"] = "httpGet"
            cur["http_get_path"] = pp["httpGet"].get("path", "/")
            cur["http_get_port"] = pp["httpGet"].get("port")
            cur["tcp_socket_port"] = None
            cur["exec_command"] = []
        if "tcpSocket" in pp:
            cur["probe_type"] = "tcpSocket"
            cur["tcp_socket_port"] = pp["tcpSocket"].get("port")
            cur["http_get_path"] = ""
            cur["http_get_port"] = None
            cur["exec_command"] = []
        if "exec" in pp:
            cur["probe_type"] = "exec"
            cur["exec_command"] = list(pp["exec"].get("command", []))
            cur["http_get_path"] = ""
            cur["http_get_port"] = None
            cur["tcp_socket_port"] = None
        for key in ("initialDelaySeconds", "periodSeconds", "failureThreshold", "successThreshold", "timeoutSeconds"):
            if key in pp:
                cur[_camel_to_snake(key)] = pp[key]
        return Probe(**cur)

    def _patch_deployment(self, dep: Deployment, patch: dict) -> Optional[str]:
        spec = patch.get("spec", {})
        if "selector" in spec:
            sel = dict(spec["selector"].get("matchLabels", spec["selector"]))
            if sel != dep.spec_selector:
                return "Error from server (Invalid): spec.selector is immutable"
        if "replicas" in spec:
            dep.spec_replicas = int(spec["replicas"])
        if "paused" in spec:
            dep.paused = bool(spec["paused"])
        if "minReadySeconds" in spec:
            dep.min_ready_seconds = int(spec["minReadySeconds"])
        if "strategy" in spec:
            st = spec["strategy"]
            dep.strategy_type = st.get("type", dep.strategy_type)
            ru = st.get("rollingUpdate", {})
            if "maxSurge" in ru:
                dep.max_surge = str(ru["maxSurge"])
            if "maxUnavailable" in ru:
                dep.max_unavailable = str(ru["maxUnavailable"])
        if "template" in spec:
            tpl = dep.spec_template.model_dump()
            pt = spec["template"]
            pmeta = pt.get("metadata", {})
            if "labels" in pmeta:
                tpl["labels"] = {**tpl.get("labels", {}), **pmeta["labels"]}
            if "annotations" in pmeta:
                tpl["annotations"] = {**tpl.get("annotations", {}), **pmeta["annotations"]}
            pspec = pt.get("spec", {})
            if "containers" in pspec:
                containers = {c["name"]: c for c in tpl["containers"]}
                for pc in pspec["containers"]:
                    cname = pc.get("name", "")
                    if cname in containers:
                        existing_container = next((c for c in dep.spec_template.containers if c.name == cname), None)
                        if existing_container:
                            containers[cname] = self._merge_container(existing_container, pc).model_dump()
                        else:
                            containers[cname] = self._parse_container(pc).model_dump()
                    else:
                        containers[cname] = self._parse_container(pc).model_dump()
                tpl["containers"] = list(containers.values())
            if "initContainers" in pspec:
                inits = {c["name"]: c for c in tpl["init_containers"]}
                for pc in pspec["initContainers"]:
                    cname = pc.get("name", "")
                    inits[cname] = self._parse_container(pc).model_dump()
                tpl["init_containers"] = list(inits.values())
            if "restartPolicy" in pspec:
                tpl["restart_policy"] = pspec["restartPolicy"]
            if "nodeSelector" in pspec:
                tpl["node_selector"] = {**tpl.get("node_selector", {}), **pspec["nodeSelector"]}
            if "tolerations" in pspec:
                tpl["tolerations"] = [self._parse_toleration(t).model_dump() for t in pspec["tolerations"]]
            if "terminationGracePeriodSeconds" in pspec:
                tpl["termination_grace_period_seconds"] = pspec["terminationGracePeriodSeconds"]
            if "volumes" in pspec:
                vols = {v["name"]: v for v in tpl["volumes"]}
                for pv in pspec["volumes"]:
                    vols[pv.get("name", "")] = self._parse_volume(pv).model_dump()
                tpl["volumes"] = list(vols.values())
            dep.spec_template = PodTemplateSpec(**tpl)
        return None

    def _patch_statefulset(self, sts: StatefulSet, patch: dict) -> Optional[str]:
        spec = patch.get("spec", {})
        if "replicas" in spec:
            sts.spec_replicas = int(spec["replicas"])
        if "template" in spec:
            dep = Deployment(name=sts.name, namespace=sts.namespace, spec_template=sts.spec_template)
            err = self._patch_deployment(dep, {"spec": {"template": spec["template"]}})
            if err:
                return err
            sts.spec_template = dep.spec_template
        if "volumeClaimTemplates" in spec:
            vcts = {v.name: v for v in sts.volume_claim_templates}
            for pv in spec["volumeClaimTemplates"]:
                vname = pv.get("metadata", {}).get("name", "")
                vspec = pv.get("spec", {})
                if vname in vcts:
                    if "storageClassName" in vspec:
                        vcts[vname].storage_class_name = vspec["storageClassName"]
                    if "accessModes" in vspec:
                        vcts[vname].spec_access_modes = list(vspec["accessModes"])
                else:
                    vcts[vname] = PersistentVolumeClaim(
                        name=vname, namespace=sts.namespace,
                        spec_access_modes=list(vspec.get("accessModes", [])),
                        resources_requests_storage=(vspec.get("resources", {}).get("requests", {}) or {}).get("storage", ""),
                        storage_class_name=vspec.get("storageClassName", ""))
            sts.volume_claim_templates = list(vcts.values())
        return None

    def _patch_service(self, svc: Service, patch: dict) -> None:
        spec = patch.get("spec", {})
        if "selector" in spec:
            svc.spec_selector = dict(spec["selector"])
        if "type" in spec:
            svc.spec_type = spec["type"]
        if "ports" in spec:
            ports = {p.name: p for p in svc.spec_ports}
            for pp in spec["ports"]:
                pname = pp.get("name", "")
                if pname in ports:
                    if "port" in pp:
                        ports[pname].port = int(pp["port"])
                    if "targetPort" in pp:
                        ports[pname].target_port = pp["targetPort"]
                    if "nodePort" in pp:
                        ports[pname].node_port = int(pp["nodePort"])
                    if "protocol" in pp:
                        ports[pname].protocol = pp["protocol"]
                else:
                    ports[pname] = ServicePort(name=pname, port=int(pp.get("port", 0)),
                                               target_port=pp.get("targetPort"), protocol=pp.get("protocol", "TCP"))
            svc.spec_ports = list(ports.values())

    def _patch_pvc(self, pvc: PersistentVolumeClaim, patch: dict) -> None:
        spec = patch.get("spec", {})
        if "storageClassName" in spec:
            pvc.storage_class_name = spec["storageClassName"]
            pvc.status_phase = "Pending"
            pvc.volume_name = ""
            pvc.status_capacity = {}
        if "accessModes" in spec:
            pvc.spec_access_modes = list(spec["accessModes"])
        if "resources" in spec and "requests" in spec["resources"] and "storage" in spec["resources"]["requests"]:
            pvc.resources_requests_storage = spec["resources"]["requests"]["storage"]

    def _patch_node(self, node: Node, patch: dict) -> None:
        spec = patch.get("spec", {})
        if "unschedulable" in spec:
            node.spec_unschedulable = bool(spec["unschedulable"])
        if "taints" in spec:
            node.spec_taints = [Taint(key=t.get("key", ""), value=t.get("value", ""), effect=t.get("effect", "NoSchedule"))
                                for t in spec["taints"]]

    def _patch_hpa(self, hpa: HorizontalPodAutoscaler, patch: dict) -> None:
        spec = patch.get("spec", {})
        if "minReplicas" in spec:
            hpa.min_replicas = int(spec["minReplicas"])
        if "maxReplicas" in spec:
            hpa.max_replicas = int(spec["maxReplicas"])
        if "targetCPUUtilizationPercentage" in spec:
            for metric in hpa.spec_metrics:
                if metric.type == "Resource" and metric.resource and metric.resource.name == "cpu":
                    metric.resource.target.average_utilization = int(spec["targetCPUUtilizationPercentage"])

    def _patch_secret(self, sec: Secret, patch: dict) -> Optional[str]:
        if sec.immutable:
            return f'Error from server (Forbidden): secrets "{sec.name}" is forbidden: cannot update immutable Secret'
        spec = patch.get("spec", {})
        data = dict(spec.get("data", {}))
        string_data = dict(spec.get("stringData", {}))
        if set(data.keys()) & set(string_data.keys()):
            return 'Error from server (InvalidValue): stringData keys cannot also appear in data'
        for k, v in data.items():
            sec.data[k] = v if _looks_base64(v) else base64.b64encode(str(v).encode()).decode()
        for k, v in string_data.items():
            sec.data[k] = base64.b64encode(str(v).encode()).decode()
        sec.string_data.update(string_data)
        return None

    def _patch_configmap(self, cm: ConfigMap, patch: dict) -> Optional[str]:
        if cm.immutable:
            return f'Error from server (Forbidden): configmaps "{cm.name}" is forbidden: cannot update immutable ConfigMap'
        spec = patch.get("spec", {})
        if "data" in spec:
            cm.data = {**cm.data, **{k: str(v) for k, v in spec["data"].items()}}
        return None

    @tool
    def set_image(self, resource_type: str = None, name: str = None, namespace: Optional[str] = None,
                  container_image: dict = None) -> dict:
        """Update the image of one or more containers.

        Args:
            resource_type: deployments | statefulsets | replicasets.
            name: Object name.
            namespace: Namespace scope.
            container_image: Map of container name to new image.

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not resource_type or not name or not isinstance(container_image, dict):
            return self._err("Error: resource_type, name and container_image are required")
        rt = resource_type.lower()
        obj = self._find(rt, name, namespace)
        if obj is None:
            return self._err(self._not_found_message(rt, name))
        changed = False
        for cname, image in container_image.items():
            container = next((c for c in obj.spec_template.containers if c.name == cname), None)
            if container is None:
                return self._err(f'Error from server (NotFound): container "{cname}" not found in pod template')
            if container.image != image:
                container.image = image
                container.image_pull_policy = "Always" if (image.endswith(":latest") or ":" not in image) else "IfNotPresent"
                changed = True
        return {"message": f"{rt}.apps/{name} image updated"}

    @tool
    def rollout_status(self, resource_type: str = None, name: str = None, namespace: Optional[str] = None) -> dict:
        """Report rollout progress for a workload.

        Args:
            resource_type: deployments | statefulsets.
            name: Object name.
            namespace: Namespace scope.

        Returns:
            Dictionary with a rollout status message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not resource_type or not name:
            return self._err("Error: resource_type and name are required")
        rt = resource_type.lower()
        obj = self._find(rt, name, namespace)
        if obj is None:
            return self._err(self._not_found_message(rt, name))
        if rt in ("statefulsets", "statefulset"):
            if obj.status_update_revision == "" or obj.status_current_revision == "":
                return self._err(f'error: statefulset "{name}" not started')
            if obj.status_ready_replicas < obj.spec_replicas:
                return {"message": f"Waiting for statefulset spec update to be observed...\n{obj.status_ready_replicas} out of {obj.spec_replicas} new pods have been updated"}
            return {"message": f"statefulset \"{name}\" successfully rolled out"}
        dep = obj
        owned = [rs for rs in self.config.replicasets.values() if self._rs_owned_by(rs, dep)]
        current_hash = self._template_hash(dep.spec_template)
        new_rs = next((rs for rs in owned if rs.pod_template_hash == current_hash), None)
        if new_rs is None:
            return self._err(f"error: deployment \"{name}\" not started")
        for cond in dep.status_conditions:
            if cond.type == "Progressing" and cond.status == "False" and cond.reason == "ProgressDeadlineExceeded":
                return {"message": f"error: deployment \"{name}\" exceeded its progress deadline"}
        if self._deployment_rollout_in_progress(dep):
            updated = dep.status_updated_replicas
            desired = dep.spec_replicas
            return {"message": f"Waiting for rollout to finish: {updated} out of {desired} new replicas have been updated..."}
        return {"message": f"deployment \"{name}\" successfully rolled out"}

    @tool
    def rollout_undo(self, resource_type: str = None, name: str = None, namespace: Optional[str] = None,
                     to_revision: Optional[int] = None) -> dict:
        """Roll back the Pod template to the previous (or specified) revision.

        Args:
            resource_type: deployments | statefulsets.
            name: Object name.
            namespace: Namespace scope.
            to_revision: Explicit revision to roll back to.

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not resource_type or not name:
            return self._err("Error: resource_type and name are required")
        rt = resource_type.lower()
        obj = self._find(rt, name, namespace)
        if obj is None:
            return self._err(self._not_found_message(rt, name))
        if rt in ("statefulsets", "statefulset"):
            if obj.revision > 0:
                obj.spec_template = obj.spec_template.model_copy(deep=True)
            return {"message": f"statefulset.apps/{name} rolled back"}
        dep = obj
        if dep.paused:
            return self._err(f'error: deployment "{name}" is paused: cannot rollback')
        owned = sorted([rs for rs in self.config.replicasets.values() if self._rs_owned_by(rs, dep)],
                       key=lambda r: (r.revision, r.name))
        if len(owned) < 2:
            return self._err(f'error: deployment "{name}" has no previous revision to roll back to')
        target = owned[-2] if to_revision is None else next((rs for rs in owned if rs.revision == to_revision), None)
        if target is None:
            return self._err(f'error: unable to find specified revision {to_revision}')
        dep.spec_template = target.spec_template.model_copy(deep=True)
        self._emit("Normal", "DeploymentRollback", f'Rolled back deployment "{name}" to revision {target.revision}',
                   {"kind": "Deployment", "name": name, "namespace": dep.namespace}, "deployment-controller",
                   self.config.current_tick)
        return {"message": f"deployment.apps/{name} rolled back"}

    @tool
    def rollout_pause(self, resource_type: str = None, name: str = None, namespace: Optional[str] = None) -> dict:
        """Pause a Deployment rollout.

        Args:
            resource_type: deployments.
            name: Deployment name.
            namespace: Namespace scope.

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not resource_type or not name:
            return self._err("Error: resource_type and name are required")
        rt = resource_type.lower()
        obj = self._find(rt, name, namespace)
        if obj is None:
            return self._err(self._not_found_message(rt, name))
        if rt not in ("deployments", "deployment"):
            return self._err(f'error: no deployment found for {rt} "{name}"')
        if obj.paused:
            return self._err(f'error: deployment "{name}" is already paused')
        obj.paused = True
        return {"message": f"deployment.apps/{name} paused"}

    @tool
    def rollout_resume(self, resource_type: str = None, name: str = None, namespace: Optional[str] = None) -> dict:
        """Resume a paused Deployment rollout.

        Args:
            resource_type: deployments.
            name: Deployment name.
            namespace: Namespace scope.

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not resource_type or not name:
            return self._err("Error: resource_type and name are required")
        rt = resource_type.lower()
        obj = self._find(rt, name, namespace)
        if obj is None:
            return self._err(self._not_found_message(rt, name))
        if rt not in ("deployments", "deployment"):
            return self._err(f'error: no deployment found for {rt} "{name}"')
        if not obj.paused:
            return self._err(f'error: deployment "{name}" is not paused')
        obj.paused = False
        return {"message": f"deployment.apps/{name} resumed"}

    @tool
    def rollout_restart(self, resource_type: str = None, name: str = None, namespace: Optional[str] = None) -> dict:
        """Force a new ReplicaSet by touching a template annotation.

        Args:
            resource_type: deployments | statefulsets.
            name: Object name.
            namespace: Namespace scope.

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not resource_type or not name:
            return self._err("Error: resource_type and name are required")
        rt = resource_type.lower()
        obj = self._find(rt, name, namespace)
        if obj is None:
            return self._err(self._not_found_message(rt, name))
        annotation_key = "kubectl.kubernetes.io/restartedAt"
        obj.spec_template.annotations[annotation_key] = self._now()
        return {"message": f"{rt}.apps/{name} restarted"}

    @tool
    def cordon_node(self, node: str = None) -> dict:
        """Mark a node as unschedulable.

        Args:
            node: Node name.

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        n = self.config.nodes.get(node or "")
        if n is None:
            return self._err(f'Error from server (NotFound): nodes "{node}" not found')
        n.spec_unschedulable = True
        return {"message": f"node/{node} cordoned"}

    @tool
    def uncordon_node(self, node: str = None) -> dict:
        """Mark a node as schedulable.

        Args:
            node: Node name.

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        n = self.config.nodes.get(node or "")
        if n is None:
            return self._err(f'Error from server (NotFound): nodes "{node}" not found')
        n.spec_unschedulable = False
        return {"message": f"node/{node} uncordoned"}

    @tool
    def drain_node(self, node: str = None, ignore_daemonsets: bool = True,
                   delete_emptydir_data: bool = False, force: bool = False) -> dict:
        """Cordon a node and evict its non-DaemonSet Pods.

        Args:
            node: Node name.
            ignore_daemonsets: Leave DaemonSet Pods in place.
            delete_emptydir_data: Allow eviction of Pods using emptyDir volumes.
            force: Continue despite unmanaged Pods.

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        n = self.config.nodes.get(node or "")
        if n is None:
            return self._err(f'Error from server (NotFound): nodes "{node}" not found')
        n.spec_unschedulable = True
        pods = [p for p in self.config.pods.values() if p.node_name == node and not p.deletion_timestamp
                and p.status_phase not in ("Succeeded", "Failed")]
        if not delete_emptydir_data:
            emptydir_pods = [p for p in pods if any(v.empty_dir is not None for v in p.volumes)]
            if emptydir_pods and not force:
                return self._err('error: unable to drain node "' + node + '", aborting command...\n'
                                 'There are pending nodes to be drained: ' + node + '\n'
                                 'cannot delete Pods with local storage (use --delete-emptydir-data to override)')
        unmanaged = [p for p in pods if not p.owner_references]
        if unmanaged and not force:
            return self._err(f'error: unable to drain node "{node}", aborting command...\n'
                             f'error: pods {", ".join(p.name for p in unmanaged)} are not managed by a controller')
        for p in pods:
            self._delete_pod(p, self.config.current_tick)
        return {"message": f"node/{node} drained"}

    def _parse_taint_spec(self, taint_spec: str):
        """Parse a kubectl taint spec into (key, value, effect, remove).

        Accepts both '=' and ':' as the key/value separator, with an optional
        trailing ':Effect' (NoSchedule | PreferNoSchedule | NoExecute). A trailing
        '-' marks removal. Returns None for structurally invalid specs.
        """
        if not taint_spec:
            return None
        spec = taint_spec.strip()
        if not spec:
            return None
        remove = spec.endswith("-")
        if remove:
            spec = spec[:-1].rstrip()
        if not spec:
            return None
        key = ""
        value = ""
        effect = None
        if "=" in spec:
            head, _, rest = spec.partition("=")
            key = head
            if ":" in rest:
                value, _, effect = rest.partition(":")
            else:
                value = rest
        else:
            parts = spec.split(":")
            if len(parts) > 3:
                return None
            key = parts[0]
            if len(parts) >= 2:
                value = parts[1]
            if len(parts) >= 3:
                effect = parts[2]
        key = key.strip()
        value = value.strip()
        if not key:
            return None
        if effect is not None:
            effect = effect.strip()
            if not effect:
                effect = None
        return key, value, effect, remove

    @tool
    def taint_node(self, node: str = None, taint_spec: str = None) -> dict:
        """Add or remove a taint on a node.

        Args:
            node: Node name.
            taint_spec: e.g. "spot=true:NoSchedule" to add or "spot=true:NoSchedule-" to remove.

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        n = self.config.nodes.get(node or "")
        if n is None:
            return self._err(f'Error from server (NotFound): nodes "{node}" not found')
        if not taint_spec:
            return self._err("Error from server (InvalidTaint): invalid taint spec: empty")
        parsed = self._parse_taint_spec(taint_spec)
        if parsed is None:
            return self._err(f"Error from server (InvalidTaint): invalid taint spec: {taint_spec}")
        key, value, effect, remove = parsed
        if effect is not None and effect not in ("NoSchedule", "PreferNoSchedule", "NoExecute"):
            return self._err(f"Error from server (InvalidTaint): invalid taint effect: {effect}")
        if effect is None and not remove:
            return self._err(f"Error from server (InvalidTaint): invalid taint spec: {taint_spec} (effect is required)")
        if remove:
            new_taints = []
            removed = False
            for t in n.spec_taints:
                if t.key == key and (effect is None or t.effect == effect):
                    removed = True
                    continue
                new_taints.append(t)
            if not removed:
                return self._err(f'Error from server (NotFound): node "{node}" does not have taint {key}')
            n.spec_taints = new_taints
            return {"message": f"node/{node} untainted"}
        if any(t.key == key and t.effect == effect for t in n.spec_taints):
            return {"message": f"node/{node} already tainted"}
        n.spec_taints.append(Taint(key=key, value=value, effect=effect or "NoSchedule"))
        return {"message": f"node/{node} tainted"}

    @tool
    def create_namespace(self, name: str = None) -> dict:
        """Create a Namespace.

        Args:
            name: Namespace name.

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not name:
            return self._err("Error: namespace name is required")
        if name in self.config.namespaces:
            return self._err(f'Error from server (AlreadyExists): namespaces "{name}" already exists')
        if not re.match(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$", name):
            return self._err(f'Error from server (InvalidValue): metadata.name: Invalid value: "{name}": a lowercase RFC 1123 subdomain must consist of lower case alphanumeric characters')
        ns = Namespace(name=name, uid=self._next_uid(), phase="Active",
                       labels={"kubernetes.io/metadata.name": name}, created_at=self._now())
        self.config.namespaces[name] = ns
        return {"message": f"namespace/{name} created"}

    @tool
    def create_secret(self, name: str = None, namespace: str = "default", type: str = "Opaque",
                      data: dict = None, string_data: dict = None) -> dict:
        """Create a Secret.

        Args:
            name: Secret name.
            namespace: Namespace.
            type: Secret type.
            data: Plain key/value pairs (base64-encoded for storage).
            string_data: Plaintext values merged into data on write.

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not name:
            return self._err("Error: secret name is required")
        key = f"{namespace}/{name}"
        if key in self.config.secrets:
            return self._err(f'Error from server (AlreadyExists): secrets "{name}" already exists')
        data = data or {}
        string_data = string_data or {}
        if set(data.keys()) & set(string_data.keys()):
            return self._err("Error from server (InvalidValue): stringData keys cannot also appear in data")
        merged = {}
        for k, v in data.items():
            merged[k] = base64.b64encode(str(v).encode()).decode()
        for k, v in string_data.items():
            merged[k] = base64.b64encode(str(v).encode()).decode()
        sec = Secret(name=name, namespace=namespace, uid=self._next_uid(), type=type,
                     data=merged, string_data=dict(string_data), creation_timestamp=self._now())
        self.config.secrets[key] = sec
        return {"message": f"secret/{name} created"}

    @tool
    def create_configmap(self, name: str = None, namespace: str = "default", data: dict = None) -> dict:
        """Create a ConfigMap.

        Args:
            name: ConfigMap name.
            namespace: Namespace.
            data: String data.

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not name:
            return self._err("Error: configmap name is required")
        key = f"{namespace}/{name}"
        if key in self.config.configmaps:
            return self._err(f'Error from server (AlreadyExists): configmaps "{name}" already exists')
        cm = ConfigMap(name=name, namespace=namespace, uid=self._next_uid(),
                       data={k: str(v) for k, v in (data or {}).items()}, creation_timestamp=self._now())
        self.config.configmaps[key] = cm
        return {"message": f"configmap/{name} created"}

    @tool
    def create_pvc(self, name: str = None, namespace: str = "default", storage: str = None,
                   storage_class_name: Optional[str] = None, access_modes: Optional[list] = None) -> dict:
        """Create a PersistentVolumeClaim.

        Args:
            name: PVC name.
            namespace: Namespace.
            storage: Requested size, e.g. "1Gi".
            storage_class_name: Storage class to match or provision from.
            access_modes: Access modes, e.g. ["ReadWriteOnce"].

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not name:
            return self._err("Error: pvc name is required")
        key = f"{namespace}/{name}"
        if key in self.config.pvcs:
            return self._err(f'Error from server (AlreadyExists): persistentvolumeclaims "{name}" already exists')
        if not storage or _parse_storage_to_mi(storage) <= 0:
            return self._err('Error from server (InvalidValue): spec.resources.requests.storage: Invalid value: "0": must be positive')
        modes = access_modes or ["ReadWriteOnce"]
        pvc = PersistentVolumeClaim(name=name, namespace=namespace, uid=self._next_uid(),
                                    spec_access_modes=modes, resources_requests_storage=storage,
                                    storage_class_name=storage_class_name or "", status_phase="Pending",
                                    creation_timestamp=self._now())
        self.config.pvcs[key] = pvc
        return {"message": f"persistentvolumeclaim/{name} created"}

    @tool
    def create_resourcequota(self, name: str = None, namespace: str = "default", hard: dict = None) -> dict:
        """Create a ResourceQuota.

        Args:
            name: Quota name.
            namespace: Namespace to enforce the quota in.
            hard: Hard limits dict.

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not name:
            return self._err("Error: resourcequota name is required")
        key = f"{namespace}/{name}"
        if key in self.config.resourcequotas:
            return self._err(f'Error from server (AlreadyExists): resourcequotas "{name}" already exists')
        hard = {k: str(v) for k, v in (hard or {}).items()}
        for res in hard:
            if res not in ("pods", "requests.cpu", "requests.memory", "limits.cpu", "limits.memory",
                           "count/pods", "count/deployments.apps", "count/statefulsets.apps", "count/jobs.batch"):
                return self._err(f'Error from server (InvalidValue): spec.hard[{res}]: Invalid value: unsupported resource name')
        rq = ResourceQuota(name=name, namespace=namespace, uid=self._next_uid(),
                           spec_hard=hard, status_hard=dict(hard), creation_timestamp=self._now())
        self.config.resourcequotas[key] = rq
        self._recompute_quota(namespace)
        return {"message": f"resourcequota/{name} created"}

    @tool
    def create_hpa(self, name: str = None, namespace: str = "default", scale_target_ref: dict = None,
                   min_replicas: int = None, max_replicas: int = None,
                   target_cpu_utilization_percentage: int = None) -> dict:
        """Create a HorizontalPodAutoscaler.

        Args:
            name: HPA name.
            namespace: Namespace.
            scale_target_ref: {apiVersion, kind, name} of the scaled workload.
            min_replicas: Minimum replicas.
            max_replicas: Maximum replicas.
            target_cpu_utilization_percentage: Target CPU utilization percentage.

        Returns:
            Dictionary with a kubectl message.
        """
        if not self._spend_budget():
            return self._err("Error: shift budget exhausted (60 tool calls used). Advance time to the next shift.")
        if not name:
            return self._err("Error: hpa name is required")
        key = f"{namespace}/{name}"
        if key in self.config.hpas:
            return self._err(f'Error from server (AlreadyExists): horizontalpodautoscalers.autoscaling "{name}" already exists')
        if min_replicas is None or max_replicas is None:
            return self._err("Error: min_replicas and max_replicas are required")
        if min_replicas < 1 or max_replicas < 1 or min_replicas > max_replicas:
            return self._err(f'Error from server (InvalidValue): spec.maxReplicas: Invalid value: {max_replicas}: '
                             f'must be greater than or equal to spec.minReplicas ({min_replicas})')
        metrics = []
        if target_cpu_utilization_percentage:
            metrics.append(HPAMetric(type="Resource", resource=MetricResource(
                name="cpu", target=MetricTarget(type="Utilization",
                                                average_utilization=target_cpu_utilization_percentage))))
        hpa = HorizontalPodAutoscaler(
            name=name, namespace=namespace, uid=self._next_uid(),
            scale_target_ref=dict(scale_target_ref or {}), min_replicas=min_replicas, max_replicas=max_replicas,
            spec_metrics=metrics, creation_timestamp=self._now())
        self.config.hpas[key] = hpa
        return {"message": f"horizontalpodautoscaler.autoscaling/{name} created"}

    @tool
    def advance_time(self, ticks: int = 1) -> dict:
        """Advance the cluster clock and run the controller reconciliation loop.

        Args:
            ticks: Number of ticks to advance (1..5), each 5 simulated minutes.

        Returns:
            Dictionary with advanced tick count, notable events, and availability scores.
        """
        # advance_time is always permitted so an exhausted shift budget can roll over.
        if self.config.budget_used_this_shift < self.config.budget_limit_shift:
            self.config.budget_used_this_shift += 1
        elif self.config.budget_bank > 0:
            self.config.budget_bank -= 1
        if ticks < 1 or ticks > 5:
            return self._err("Error: ticks must be between 1 and 5")
        start_tick = self.config.current_tick
        per_tick = []
        notable = []
        for i in range(ticks):
            tick = self.config.current_tick
            self._apply_maintenance_window(tick)
            self._reconcile_controllers(tick)
            self._schedule_pending_pods(tick)
            self._run_kubelet(tick)
            self._reconcile_hpas(tick)
            self._handle_evictions(tick)
            self._cleanup_terminated(tick)
            self._recompute_all_quotas()
            self._reconcile_services(tick)
            self._purge_old_events(tick)
            score = self._availability()
            self.config.availability_history.append(score)
            per_tick.append(score)
            self.config.current_tick += 1
            self.config.current_time = _add_seconds(self.config.current_time, 300)
            if self.config.current_tick % 10 == 0:
                self._shift_rollover()
        for ev in self.config.events:
            if start_tick <= ev.tick < start_tick + ticks:
                notable.append({
                    "tick": ev.tick,
                    "type": ev.type,
                    "reason": ev.reason,
                    "involved_object": dict(ev.involved_object),
                    "message": ev.message,
                    "count": ev.count,
                })
        notable.sort(key=lambda e: (e["tick"], e["type"], e["reason"], e["involved_object"].get("name", "")))
        history = self.config.availability_history
        cumulative = round(sum(history) / len(history), 4) if history else 0.0
        return {
            "advanced_ticks": ticks,
            "current_tick": self.config.current_tick,
            "events_emitted": notable,
            "availability": {"per_tick": per_tick, "cumulative": cumulative},
        }

    # ------------------------------------------------------------------
    # Output formatting helpers
    # ------------------------------------------------------------------

    def _err(self, message: str) -> dict:
        return {"message": message}

    def _not_found_message(self, resource_type: str, name: str) -> str:
        singular, _, _ = self.RESOURCE_TYPES.get(resource_type.lower(), (resource_type, "", resource_type))
        return f'Error from server (NotFound): {singular}s "{name}" not found'

    def _single_table(self, resource_type: str, obj) -> str:
        rt = resource_type.lower()
        if rt in ("pods", "pod"):
            return self._pod_table([obj], False)
        if rt in ("deployments", "deployment"):
            return self._deployment_table([obj])
        if rt in ("nodes", "node"):
            return self._node_table([obj])
        if rt in ("services", "service"):
            return self._service_table([obj])
        if rt in ("pvcs", "pvc", "persistentvolumeclaims", "persistentvolumeclaim"):
            return self._pvc_table([obj])
        if rt in ("pvs", "pv", "persistentvolumes", "persistentvolume"):
            return self._pv_table([obj])
        if rt in ("statefulsets", "statefulset"):
            return self._statefulset_table([obj])
        if rt in ("jobs", "job"):
            return self._job_table([obj])
        if rt in ("hpa", "hpas", "horizontalpodautoscalers", "horizontalpodautoscaler"):
            return self._hpa_table([obj])
        if rt in ("resourcequotas", "resourcequota"):
            return self._resourcequota_table([obj])
        if rt in ("configmaps", "configmap"):
            return self._configmap_table([obj])
        if rt in ("secrets", "secret"):
            return self._secret_table([obj])
        if rt in ("namespaces", "namespace"):
            return self._namespace_table([obj])
        if rt in ("storageclasses", "storageclass"):
            return self._storageclass_table([obj])
        if rt in ("endpointslices", "endpointslice"):
            return self._endpointslice_table([obj])
        if rt in ("ingresses", "ingress"):
            return self._ingress_table([obj])
        if rt in ("replicasets", "replicaset"):
            return self._replicaset_table([obj])
        return f"NAME\n{obj.name}"

    def _table(self, resource_type: str, objs, include_ns: bool) -> str:
        rt = resource_type.lower()
        if rt in ("pods", "pod"):
            return self._pod_table(objs, include_ns)
        if rt in ("deployments", "deployment"):
            return self._deployment_table(objs)
        if rt in ("nodes", "node"):
            return self._node_table(objs)
        if rt in ("services", "service"):
            return self._service_table(objs)
        if rt in ("pvcs", "pvc", "persistentvolumeclaims", "persistentvolumeclaim"):
            return self._pvc_table(objs)
        if rt in ("pvs", "pv", "persistentvolumes", "persistentvolume"):
            return self._pv_table(objs)
        if rt in ("statefulsets", "statefulset"):
            return self._statefulset_table(objs)
        if rt in ("jobs", "job"):
            return self._job_table(objs)
        if rt in ("hpa", "hpas", "horizontalpodautoscalers", "horizontalpodautoscaler"):
            return self._hpa_table(objs)
        if rt in ("resourcequotas", "resourcequota"):
            return self._resourcequota_table(objs)
        if rt in ("configmaps", "configmap"):
            return self._configmap_table(objs)
        if rt in ("secrets", "secret"):
            return self._secret_table(objs)
        if rt in ("namespaces", "namespace"):
            return self._namespace_table(objs)
        if rt in ("storageclasses", "storageclass"):
            return self._storageclass_table(objs)
        if rt in ("endpointslices", "endpointslice"):
            return self._endpointslice_table(objs)
        if rt in ("ingresses", "ingress"):
            return self._ingress_table(objs)
        if rt in ("replicasets", "replicaset"):
            return self._replicaset_table(objs)
        if rt in ("events", "event"):
            return self._events_table(objs)
        return "NAME\n" + "\n".join(o.name for o in objs)

    def _pod_table(self, pods, include_ns: bool) -> str:
        header = []
        if include_ns:
            header.append("NAMESPACE")
        header += ["NAME", "READY", "STATUS", "RESTARTS", "AGE", "IP", "NODE"]
        rows = ["  ".join(header)]
        for p in sorted(pods, key=lambda x: (x.namespace, x.name)):
            ready = sum(1 for s in p.container_statuses if s.ready)
            restarts = sum(s.restart_count for s in p.container_statuses)
            row = []
            if include_ns:
                row.append(p.namespace)
            row += [p.name, f"{ready}/{len(p.containers)}", self._pod_status_column(p), str(restarts),
                    self._age(p.creation_timestamp), p.pod_ip or "<none>", p.node_name or "<none>"]
            rows.append("  ".join(row))
        return "\n".join(rows)

    def _deployment_table(self, deps) -> str:
        rows = ["NAME   READY   UP-TO-DATE   AVAILABLE   AGE"]
        for d in sorted(deps, key=lambda x: (x.namespace, x.name)):
            rows.append(f"{d.name}   {d.status_ready_replicas}/{d.spec_replicas}   {d.status_updated_replicas}   "
                        f"{d.status_available_replicas}   {self._age(d.creation_timestamp)}")
        return "\n".join(rows)

    def _node_table(self, nodes) -> str:
        rows = ["NAME   STATUS   ROLES   AGE   VERSION"]
        for n in sorted(nodes, key=lambda x: x.name):
            status = "Ready" if self._node_ready(n) else ("NotReady" if not self._node_ready(n) else "Unknown")
            rows.append(f"{n.name}   {status}   worker   {self._age(n.creation_timestamp)}   v1.31.0")
        return "\n".join(rows)

    def _service_table(self, services) -> str:
        rows = ["NAME   TYPE   CLUSTER-IP   EXTERNAL-IP   PORT(S)   AGE"]
        for s in sorted(services, key=lambda x: (x.namespace, x.name)):
            ext = "<none>"
            if s.spec_type == "LoadBalancer" and s.load_balancer_ingress:
                ext = s.load_balancer_ingress[0].get("ip", s.load_balancer_ingress[0].get("hostname", "<pending>"))
            ports = ",".join(f"{p.port}/{p.protocol}" + (f":{p.node_port}" if p.node_port else "") for p in s.spec_ports)
            rows.append(f"{s.name}   {s.spec_type}   {s.cluster_ip or '<none>'}   {ext}   {ports}   {self._age(s.creation_timestamp)}")
        return "\n".join(rows)

    def _pvc_table(self, pvcs) -> str:
        rows = ["NAME   STATUS   VOLUME   CAPACITY   ACCESS MODES   STORAGECLASS   AGE"]
        for p in sorted(pvcs, key=lambda x: (x.namespace, x.name)):
            cap = p.status_capacity.get("storage", "")
            rows.append(f"{p.name}   {p.status_phase}   {p.volume_name or ''}   {cap}   "
                        f"{','.join(p.spec_access_modes)}   {p.storage_class_name}   {self._age(p.creation_timestamp)}")
        return "\n".join(rows)

    def _pv_table(self, pvs) -> str:
        rows = ["NAME   CAPACITY   ACCESS MODES   RECLAIM POLICY   STATUS   CLAIM   STORAGECLASS   AGE"]
        for p in sorted(pvs, key=lambda x: x.name):
            claim = ""
            if p.claim_ref:
                claim = f"{p.claim_ref.get('namespace', '')}/{p.claim_ref.get('name', '')}"
            rows.append(f"{p.name}   {p.spec_capacity.get('storage', '')}   {','.join(p.spec_access_modes)}   "
                        f"{p.persistent_volume_reclaim_policy}   {p.status_phase}   {claim}   {p.storage_class_name}   {self._age(p.creation_timestamp)}")
        return "\n".join(rows)

    def _statefulset_table(self, stss) -> str:
        rows = ["NAME   READY   AGE"]
        for s in sorted(stss, key=lambda x: (x.namespace, x.name)):
            rows.append(f"{s.name}   {s.status_ready_replicas}/{s.spec_replicas}   {self._age(s.creation_timestamp)}")
        return "\n".join(rows)

    def _job_table(self, jobs) -> str:
        rows = ["NAME   COMPLETIONS   DURATION   AGE"]
        for j in sorted(jobs, key=lambda x: (x.namespace, x.name)):
            comp = f"{j.status_succeeded}/{j.spec_completions}"
            duration = "-"
            if j.start_time and j.completion_time:
                duration = self._age(j.start_time) if self._ts_delta_seconds(j.start_time, j.completion_time) < 86400 else "-"
            rows.append(f"{j.name}   {comp}   {duration}   {self._age(j.creation_timestamp)}")
        return "\n".join(rows)

    def _hpa_table(self, hpas) -> str:
        rows = ["NAME   REFERENCE   TARGETS   MINPODS   MAXPODS   REPLICAS   AGE"]
        for h in sorted(hpas, key=lambda x: (x.namespace, x.name)):
            ref = f"{h.scale_target_ref.get('kind', '')}/{h.scale_target_ref.get('name', '')}"
            util = self._hpa_target_util(h)
            if util is None:
                targets = "<unknown>"
            else:
                current = "<unknown>"
                for cond in h.status_conditions:
                    if cond.type == "ScalingActive" and cond.status == "False":
                        current = "<unknown>"
                        break
                else:
                    if h.status_current_metrics:
                        current = f"{h.status_current_metrics[0].resource.utilization}%"
                    else:
                        current = "0%"
                targets = f"{current}/{util}%"
            reps = f"{h.status_current_replicas}/{h.status_desired_replicas}"
            rows.append(f"{h.name}   {ref}   {targets}   {h.min_replicas}   {h.max_replicas}   {reps}   {self._age(h.creation_timestamp)}")
        return "\n".join(rows)

    def _resourcequota_table(self, rqs) -> str:
        rows = ["NAME   AGE"]
        for r in sorted(rqs, key=lambda x: (x.namespace, x.name)):
            rows.append(f"{r.name}   {self._age(r.creation_timestamp)}")
        return "\n".join(rows)

    def _configmap_table(self, cms) -> str:
        rows = ["NAME   DATA   AGE"]
        for c in sorted(cms, key=lambda x: (x.namespace, x.name)):
            rows.append(f"{c.name}   {len(c.data) + len(c.binary_data)}   {self._age(c.creation_timestamp)}")
        return "\n".join(rows)

    def _secret_table(self, secs) -> str:
        rows = ["NAME   TYPE   DATA   AGE"]
        for s in sorted(secs, key=lambda x: (x.namespace, x.name)):
            rows.append(f"{s.name}   {s.type}   {len(s.data)}   {self._age(s.creation_timestamp)}")
        return "\n".join(rows)

    def _namespace_table(self, nss) -> str:
        rows = ["NAME   STATUS   AGE"]
        for n in sorted(nss, key=lambda x: x.name):
            rows.append(f"{n.name}   {n.phase}   {self._age(n.created_at)}")
        return "\n".join(rows)

    def _storageclass_table(self, scs) -> str:
        rows = ["NAME   PROVISIONER   RECLAIMPOLICY   VOLUMEBINDINGMODE   ALLOWVOLUMEEXPANSION   AGE"]
        for s in sorted(scs, key=lambda x: x.name):
            rows.append(f"{s.name}   {s.provisioner}   {s.reclaim_policy}   {s.volume_binding_mode}   {s.allow_volume_expansion}   -")
        return "\n".join(rows)

    def _endpointslice_table(self, epss) -> str:
        rows = ["NAME   ADDRESSTYPE   PORTS   ENDPOINTS   AGE"]
        for e in sorted(epss, key=lambda x: (x.namespace, x.name)):
            ports = ",".join(str(p.port or "") for p in e.ports)
            endpoints = ",".join(ep.addresses[0] for ep in e.endpoints if ep.addresses)
            rows.append(f"{e.name}   {e.address_type}   {ports}   {endpoints}   -")
        return "\n".join(rows)

    def _ingress_table(self, ings) -> str:
        rows = ["NAME   CLASS   HOSTS   ADDRESS   PORTS   AGE"]
        for i in sorted(ings, key=lambda x: (x.namespace, x.name)):
            hosts = ",".join(str(r.host) for r in i.spec_rules if r.host)
            addr = ""
            if i.load_balancer_ingress:
                addr = i.load_balancer_ingress[0].get("ip", i.load_balancer_ingress[0].get("hostname", ""))
            rows.append(f"{i.name}   {i.ingress_class_name or '<none>'}   {hosts}   {addr}   80   {self._age(i.creation_timestamp)}")
        return "\n".join(rows)

    def _replicaset_table(self, rss) -> str:
        rows = ["NAME   DESIRED   CURRENT   READY   AGE"]
        for r in sorted(rss, key=lambda x: (x.namespace, x.name)):
            rows.append(f"{r.name}   {r.spec_replicas}   {r.status_replicas}   {r.status_ready_replicas}   {self._age(r.creation_timestamp)}")
        return "\n".join(rows)

    def _events_table(self, events) -> str:
        rows = ["LAST SEEN   TYPE   REASON   OBJECT   MESSAGE"]
        for e in sorted(events, key=lambda x: x.last_timestamp, reverse=True):
            obj = f"{e.involved_object.get('kind', '')}/{e.involved_object.get('name', '')}"
            rows.append(f"{self._age(e.last_timestamp)}   {e.type}   {e.reason}   {obj}   {e.message}")
        return "\n".join(rows)

    # ------------------------------------------------------------------
    # describe
    # ------------------------------------------------------------------

    def _describe_text(self, resource_type: str, obj) -> str:
        rt = resource_type.lower()
        if rt in ("pods", "pod"):
            return self._describe_pod(obj)
        if rt in ("deployments", "deployment"):
            return self._describe_deployment(obj)
        if rt in ("replicasets", "replicaset"):
            return self._describe_replicaset(obj)
        if rt in ("nodes", "node"):
            return self._describe_node(obj)
        if rt in ("services", "service"):
            return self._describe_service(obj)
        if rt in ("statefulsets", "statefulset"):
            return self._describe_statefulset(obj)
        if rt in ("jobs", "job"):
            return self._describe_job(obj)
        if rt in ("pvcs", "pvc", "persistentvolumeclaims", "persistentvolumeclaim"):
            return self._describe_pvc(obj)
        if rt in ("pvs", "pv", "persistentvolumes", "persistentvolume"):
            return self._describe_pv(obj)
        if rt in ("hpa", "hpas", "horizontalpodautoscalers", "horizontalpodautoscaler"):
            return self._describe_hpa(obj)
        if rt in ("resourcequotas", "resourcequota"):
            return self._describe_resourcequota(obj)
        if rt in ("configmaps", "configmap"):
            return self._describe_configmap(obj)
        if rt in ("secrets", "secret"):
            return self._describe_secret(obj)
        if rt in ("namespaces", "namespace"):
            return self._describe_namespace(obj)
        if rt in ("storageclasses", "storageclass"):
            return self._describe_storageclass(obj)
        if rt in ("ingresses", "ingress"):
            return self._describe_ingress(obj)
        if rt in ("endpointslices", "endpointslice"):
            return self._describe_endpointslice(obj)
        return f"Name: {getattr(obj, 'name', '')}"

    def _events_section(self, kind: str, name: str, namespace: str = "") -> str:
        lines = ["Events:"]
        events = [e for e in self.config.events
                  if e.involved_object.get("kind") == kind and e.involved_object.get("name") == name
                  and (not namespace or e.involved_object.get("namespace") == namespace)]
        events.sort(key=lambda e: e.last_timestamp, reverse=True)
        if not events:
            lines.append("  <none>")
        else:
            lines.append("  Type    Reason             Age   From                   Message")
            lines.append("  ----    ------             ----  ----                   -------")
            for e in events[:12]:
                lines.append(f"  {e.type:<7} {e.reason:<18} {self._age(e.last_timestamp):<6} "
                             f"{e.source_component:<20} {e.message}")
        return "\n".join(lines)

    def _describe_pod(self, pod: Pod) -> str:
        lines = [f"Name:             {pod.name}",
                 f"Namespace:        {pod.namespace}",
                 f"Priority:         0",
                 f"Node:             {pod.node_name or '<none>'}/" + (pod.host_ip or ""),
                 f"Start Time:       {pod.start_time or '<none>'}",
                 f"Labels:           {self._format_labels(pod.labels)}",
                 f"Annotations:      {self._format_labels(pod.annotations)}",
                 f"Status:           {pod.status_phase}",
                 f"IP:               {pod.pod_ip or '<none>'}",
                 f"IPs:              {pod.pod_ip or '<none>'}",
                 "Containers:"]
        for c, st in zip(pod.containers, pod.container_statuses):
            state_line = self._container_state_line(st.state)
            lines.append(f"  {c.name}:")
            lines.append(f"    Image:         {c.image}")
            lines.append(f"    State:         {state_line}")
            lines.append(f"    Ready:         {st.ready}")
            lines.append(f"    Restart Count: {st.restart_count}")
            if c.readiness_probe:
                pr = c.readiness_probe
                probe_desc = f"{pr.probe_type} {self._probe_target(pr)} delay={pr.initial_delay_seconds}s timeout={pr.timeout_seconds}s period={pr.period_seconds}s #success={pr.success_threshold} #failure={pr.failure_threshold}"
                lines.append(f"    Readiness:     {probe_desc}")
            if c.env:
                lines.append("    Environment:")
                for e in c.env:
                    if e.value is not None:
                        lines.append(f"      {e.name}:  {e.value}")
                    elif e.value_from:
                        src = e.value_from.config_map_key_ref or e.value_from.secret_key_ref or {}
                        lines.append(f"      {e.name}:  <set to the key '{src.get('key', '')}' of config map/secret>")
        lines.append("Conditions:")
        lines.append("  Type              Status")
        for cond in pod.status_conditions:
            lines.append(f"  {cond.type:<18} {cond.status}")
        lines.append("")
        lines.append(self._events_section("Pod", pod.name, pod.namespace))
        return "\n".join(lines)

    def _container_state_line(self, st: ContainerState) -> str:
        if st.waiting:
            return f"Waiting\n      Reason:      {st.waiting.reason}"
        if st.running:
            return f"Running\n      Started:     {st.running.started_at}"
        if st.terminated:
            return f"Terminated\n      Reason:      {st.terminated.reason}\n      Exit Code:   {st.terminated.exit_code}"
        return "Unknown"

    def _probe_target(self, pr: Probe) -> str:
        if pr.probe_type == "httpGet":
            return f"http://:{pr.http_get_port or 80}{pr.http_get_path or '/'}"
        if pr.probe_type == "tcpSocket":
            return f"tcpSocket :{pr.tcp_socket_port or 0}"
        if pr.probe_type == "exec":
            return "exec"
        return ""

    def _describe_deployment(self, dep: Deployment) -> str:
        lines = [f"Name:                   {dep.name}",
                 f"Namespace:              {dep.namespace}",
                 f"CreationTimestamp:      {dep.creation_timestamp}",
                 f"Labels:                 {self._format_labels(dep.labels)}",
                 f"Annotations:            {self._format_labels(dep.annotations)}",
                 f"Selector:               {self._format_labels(dep.spec_selector)}",
                 f"Replicas:               {dep.spec_replicas} desired | {dep.status_replicas} total | {dep.status_updated_replicas} updated | {dep.status_ready_replicas} ready | {dep.status_available_replicas} available | {dep.status_unavailable_replicas} unavailable",
                 f"StrategyType:           {dep.strategy_type}",
                 f"MinReadySeconds:        {dep.min_ready_seconds}",
                 f"RollingUpdateStrategy:  {dep.max_unavailable} max unavailable, {dep.max_surge} max surge",
                 f"ProgressDeadlineSeconds: {dep.progress_deadline_seconds}",
                 "Pod Template:",
                 f"  Labels:       {self._format_labels(dep.spec_template.labels)}",
                 "  Containers:"]
        for c in dep.spec_template.containers:
            lines.append(f"    {c.name}:")
            lines.append(f"      Image:        {c.image}")
            if c.env:
                lines.append("      Environment:")
                for e in c.env:
                    if e.value is not None:
                        lines.append(f"        {e.name}:  {e.value}")
                    elif e.value_from:
                        lines.append(f"        {e.name}:  <from configmap/secret>")
            if c.resources.requests:
                lines.append(f"      Requests:     {self._format_labels(c.resources.requests)}")
            if c.resources.limits:
                lines.append(f"      Limits:       {self._format_labels(c.resources.limits)}")
            if c.readiness_probe:
                pr = c.readiness_probe
                lines.append(f"      Readiness:    {pr.probe_type} {self._probe_target(pr)} delay={pr.initial_delay_seconds}s period={pr.period_seconds}s")
        lines.append("Conditions:")
        lines.append("  Type           Status  Reason")
        for cond in dep.status_conditions:
            lines.append(f"  {cond.type:<14} {cond.status:<7} {cond.reason}")
        lines.append("")
        lines.append(self._events_section("Deployment", dep.name, dep.namespace))
        return "\n".join(lines)

    def _describe_replicaset(self, rs: ReplicaSet) -> str:
        lines = [f"Name:           {rs.name}",
                 f"Namespace:      {rs.namespace}",
                 f"Selector:       {self._format_labels(rs.spec_selector)}",
                 f"Replicas:       {rs.spec_replicas} desired | {rs.status_replicas} current | {rs.status_ready_replicas} ready",
                 f"Pods Status:    {rs.status_ready_replicas} Running / {max(0, rs.status_replicas - rs.status_ready_replicas)} Waiting / 0 Succeeded / 0 Failed",
                 ""]
        lines.append(self._events_section("ReplicaSet", rs.name, rs.namespace))
        return "\n".join(lines)

    def _describe_node(self, node: Node) -> str:
        lines = [f"Name:               {node.name}",
                 f"Roles:              worker",
                 f"Labels:             {self._format_labels(node.labels)}",
                 f"Annotations:        <none>",
                 f"CreationTimestamp:  {node.creation_timestamp}",
                 f"Taints:             {self._format_taints(node.spec_taints)}",
                 f"Unschedulable:      {node.spec_unschedulable}",
                 "Conditions:"]
        for cond in node.status_conditions:
            lines.append(f"  Type             Status  LastHeartbeatTime                 LastTransitionTime                Reason   Message")
            lines.append(f"  {cond.type:<16} {cond.status:<6} {cond.last_heartbeat_time:<35} {cond.last_transition_time:<35} {cond.reason:<8} {cond.message}")
        lines.append("Addresses:")
        for a in node.status_addresses:
            lines.append(f"  {a.type}: {a.address}")
        lines.append("Capacity:")
        for k, v in node.status_capacity.items():
            lines.append(f"  {k}: {v}")
        lines.append("Allocatable:")
        for k, v in node.status_allocatable.items():
            lines.append(f"  {k}: {v}")
        lines.append("System Info:")
        for k, v in node.status_node_info.items():
            lines.append(f"  {k}: {v}")
        lines.append("")
        lines.append(self._events_section("Node", node.name))
        return "\n".join(lines)

    def _describe_service(self, svc: Service) -> str:
        lines = [f"Name:              {svc.name}",
                 f"Namespace:         {svc.namespace}",
                 f"Labels:            {self._format_labels(svc.labels)}",
                 f"Annotations:       <none>",
                 f"Selector:          {self._format_labels(svc.spec_selector)}",
                 f"Type:              {svc.spec_type}",
                 f"IP Family Policy:  SingleStack",
                 f"IP Families:       IPv4",
                 f"IP:                {svc.cluster_ip or '<none>'}",
                 f"IPs:               {', '.join(svc.cluster_ips) if svc.cluster_ips else '<none>'}",
                 f"External Name:     {svc.external_name or '<none>'}",
                 f"LoadBalancer Ingress: {self._format_labels({i.get('ip', i.get('hostname', '')): '' for i in svc.load_balancer_ingress}) if svc.load_balancer_ingress else '<none>'}",
                 "Ports:"]
        for p in svc.spec_ports:
            lines.append(f"  {p.name}  {p.protocol}  {p.port}:{p.target_port or p.port}/TCP" + (f"  NodePort: {p.node_port}" if p.node_port else ""))
        # endpoints
        ready = []
        for pod in self.config.pods.values():
            if pod.namespace == svc.namespace and not pod.deletion_timestamp and self._pod_ready(pod) \
                    and self._labels_match(pod.labels, svc.spec_selector):
                ready.append(pod)
        lines.append("Endpoints:")
        if not ready:
            lines.append("  <none>")
        else:
            for pod in sorted(ready, key=lambda p: p.name):
                lines.append(f"  {pod.pod_ip}:{svc.spec_ports[0].port if svc.spec_ports else 0}")
        lines.append("")
        lines.append(self._events_section("Service", svc.name, svc.namespace))
        return "\n".join(lines)

    def _describe_statefulset(self, sts: StatefulSet) -> str:
        lines = [f"Name:               {sts.name}",
                 f"Namespace:          {sts.namespace}",
                 f"Selector:           {self._format_labels(sts.spec_selector)}",
                 f"Labels:             {self._format_labels(sts.labels)}",
                 f"Replicas:           {sts.spec_replicas} desired | {sts.status_replicas} total | {sts.status_ready_replicas} ready",
                 f"Pod Management Policy:  {sts.pod_management_policy}",
                 f"Update Strategy:    {sts.update_strategy_type}",
                 f"Service Name:       {sts.service_name}",
                 "Volume Claims:"]
        for v in sts.volume_claim_templates:
            lines.append(f"  Name:          {v.name}")
            lines.append(f"  StorageClass:  {v.storage_class_name}")
            lines.append(f"  Access Modes:  {','.join(v.spec_access_modes)}")
            lines.append(f"  Capacity:      {v.resources_requests_storage}")
        lines.append("")
        lines.append(self._events_section("StatefulSet", sts.name, sts.namespace))
        return "\n".join(lines)

    def _describe_job(self, job: Job) -> str:
        lines = [f"Name:           {job.name}",
                 f"Namespace:      {job.namespace}",
                 f"Labels:         {self._format_labels(job.labels)}",
                 f"Parallelism:    {job.spec_parallelism}",
                 f"Completions:    {job.spec_completions}",
                 f"Backoff Limit:  {job.backoff_limit}",
                 f"Start Time:     {job.start_time or '<none>'}",
                 f"Completion Time: {job.completion_time or '<none>'}",
                 f"Pods Statuses:  {job.status_active} Active / {job.status_succeeded} Succeeded / {job.status_failed} Failed",
                 "Conditions:"]
        for c in job.status_conditions:
            lines.append(f"  Type     Status  Reason")
            lines.append(f"  {c.type:<8} {c.status:<6} {c.reason}")
        lines.append("")
        lines.append(self._events_section("Job", job.name, job.namespace))
        return "\n".join(lines)

    def _describe_pvc(self, pvc: PersistentVolumeClaim) -> str:
        lines = [f"Name:          {pvc.name}",
                 f"Namespace:     {pvc.namespace}",
                 f"StorageClass:  {pvc.storage_class_name or ''}",
                 f"Status:        {pvc.status_phase}",
                 f"Volume:        {pvc.volume_name or ''}",
                 f"Labels:        <none>",
                 f"Capacity:      {pvc.status_capacity.get('storage', '') if pvc.status_capacity else ''}",
                 f"Access Modes:  {','.join(pvc.spec_access_modes)}",
                 f"Requested:     {pvc.resources_requests_storage}",
                 ""]
        lines.append(self._events_section("PersistentVolumeClaim", pvc.name, pvc.namespace))
        return "\n".join(lines)

    def _describe_pv(self, pv: PersistentVolume) -> str:
        claim = ""
        if pv.claim_ref:
            claim = f"{pv.claim_ref.get('namespace', '')}/{pv.claim_ref.get('name', '')}"
        return "\n".join([
            f"Name:            {pv.name}",
            f"Labels:          <none>",
            f"StorageClass:    {pv.storage_class_name}",
            f"Status:          {pv.status_phase}",
            f"Claim:           {claim}",
            f"Reclaim Policy:  {pv.persistent_volume_reclaim_policy}",
            f"Access Modes:    {','.join(pv.spec_access_modes)}",
            f"Capacity:        {pv.spec_capacity.get('storage', '')}",
            "",
            self._events_section("PersistentVolume", pv.name),
        ])

    def _describe_hpa(self, hpa: HorizontalPodAutoscaler) -> str:
        lines = [f"Reference: {hpa.scale_target_ref.get('kind', '')}/{hpa.scale_target_ref.get('name', '')}",
                 "Metrics: ( current / target )"]
        target_util = self._hpa_target_util(hpa)
        current_metric = 0.0
        for m in hpa.status_current_metrics:
            current_metric = m.resource.utilization
        if target_util is not None:
            scaling_active = True
            for cond in hpa.status_conditions:
                if cond.type == "ScalingActive" and cond.status == "False":
                    scaling_active = False
            current_disp = f"{current_metric}%" if scaling_active else "<unknown>"
            lines.append(f"  resource cpu on pods (as a percentage of request): {current_disp} / {target_util}%")
        lines.append(f"Min replicas: {hpa.min_replicas}")
        lines.append(f"Max replicas: {hpa.max_replicas}")
        lines.append(f"Deployment pods: {hpa.status_current_replicas} current / {hpa.status_desired_replicas} desired")
        lines.append("Conditions:")
        lines.append("  Type           Status  Reason            Message")
        for cond in hpa.status_conditions:
            lines.append(f"  {cond.type:<14} {cond.status:<6} {cond.reason:<18} {cond.message}")
        lines.append("")
        lines.append(self._events_section("HorizontalPodAutoscaler", hpa.name, hpa.namespace))
        return "\n".join(lines)

    def _describe_resourcequota(self, rq: ResourceQuota) -> str:
        lines = [f"Name:       {rq.name}",
                 f"Namespace:  {rq.namespace}",
                 "Resource    Used  Hard",
                 "--------    ----  ----"]
        for res in rq.status_hard:
            lines.append(f"{res:<10} {rq.status_used.get(res, '0'):<5} {rq.status_hard.get(res, '0')}")
        lines.append("")
        lines.append(self._events_section("ResourceQuota", rq.name, rq.namespace))
        return "\n".join(lines)

    def _describe_configmap(self, cm: ConfigMap) -> str:
        lines = [f"Name:         {cm.name}",
                 f"Namespace:    {cm.namespace}",
                 "Data:"]
        if not cm.data:
            lines.append("  <none>")
        else:
            for k, v in sorted(cm.data.items()):
                lines.append(f"  {k}: {v}")
        return "\n".join(lines)

    def _describe_secret(self, sec: Secret) -> str:
        lines = [f"Name:         {sec.name}",
                 f"Namespace:    {sec.namespace}",
                 f"Type:         {sec.type}",
                 "Data:"]
        if not sec.data:
            lines.append("  <none>")
        else:
            for k in sorted(sec.data.keys()):
                lines.append(f"  {k}: {len(sec.data[k])} bytes")
        return "\n".join(lines)

    def _describe_namespace(self, ns: Namespace) -> str:
        return "\n".join([
            f"Name:         {ns.name}",
            f"Labels:       {self._format_labels(ns.labels)}",
            f"Status:       {ns.phase}",
        ])

    def _describe_storageclass(self, sc: StorageClass) -> str:
        return "\n".join([
            f"Name:                  {sc.name}",
            f"IsDefaultClass:        No",
            f"Provisioner:           {sc.provisioner}",
            f"ReclaimPolicy:         {sc.reclaim_policy}",
            f"VolumeBindingMode:     {sc.volume_binding_mode}",
            f"AllowVolumeExpansion:  {sc.allow_volume_expansion}",
        ])

    def _describe_ingress(self, ing: Ingress) -> str:
        lines = [f"Name:         {ing.name}",
                 f"Namespace:    {ing.namespace}",
                 f"Class:        {ing.ingress_class_name or '<none>'}",
                 "Rules:"]
        for r in ing.spec_rules:
            host = r.host or "*"
            if r.http:
                for p in r.http.paths:
                    port = p.backend.service.port.number if p.backend.service.port.number is not None else p.backend.service.port.name
                    lines.append(f"  Host: {host}  Path: {p.path}  ({p.path_type}) -> {p.backend.service.name}:{port}")
        return "\n".join(lines)

    def _describe_endpointslice(self, eps: EndpointSlice) -> str:
        lines = [f"Name:         {eps.name}",
                 f"Namespace:    {eps.namespace}",
                 f"AddressType:  {eps.address_type}",
                 "Endpoints:"]
        if not eps.endpoints:
            lines.append("  <none>")
        else:
            for ep in eps.endpoints:
                lines.append(f"  {','.join(ep.addresses)} (node: {ep.node_name or '<none>'}, ready: {ep.conditions.ready})")
        return "\n".join(lines)

    def _format_labels(self, labels: dict) -> str:
        if not labels:
            return "<none>"
        return ",".join(f"{k}={v}" for k, v in sorted(labels.items()))

    def _format_taints(self, taints: List[Taint]) -> str:
        if not taints:
            return "<none>"
        return ", ".join(f"{t.key}={t.value}:{t.effect}" for t in taints)


def _looks_base64(value: str) -> bool:
    """Best-effort check for already-base64-looking secret data values."""
    if not isinstance(value, str):
        return False
    if len(value) % 4 != 0:
        return False
    try:
        decoded = base64.b64decode(value, validate=True)
        re_encoded = base64.b64encode(decoded).decode()
        return re_encoded == value
    except Exception:
        return False


TOOL_CLASS = KubeDeck
