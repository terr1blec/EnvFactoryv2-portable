"""
CloudInfrastructure — A simulated AWS-like cloud platform.

Users manage VPCs, subnets, security groups, EC2 instances, EBS volumes,
snapshots, and key pairs. Resources have lifecycle states, dependencies,
and quota limits. The agent must reason about the dependency graph and
state-machine orchestration.
"""

import hashlib
import random
import re
import struct
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# CIDR / IP helpers (deterministic, no external deps)
# ---------------------------------------------------------------------------

def _ip_to_int(ip: str) -> int:
    """Convert dotted IPv4 string to an integer."""
    parts = ip.split(".")
    return (int(parts[0]) << 24) | (int(parts[1]) << 16) | (int(parts[2]) << 8) | int(parts[3])

def _int_to_ip(val: int) -> str:
    """Convert an integer back to dotted IPv4 string."""
    return ".".join(str((val >> shift) & 0xFF) for shift in (24, 16, 8, 0))

def _cidr_to_range(cidr: str):
    """Return (network_int, broadcast_int, prefix_len) for a CIDR block."""
    m = re.match(r'^(\d+\.\d+\.\d+\.\d+)/(\d+)$', cidr)
    if not m:
        raise ValueError(f"Invalid CIDR: {cidr}")
    ip_int = _ip_to_int(m.group(1))
    prefix_len = int(m.group(2))
    mask = (0xFFFFFFFF << (32 - prefix_len)) & 0xFFFFFFFF
    network = ip_int & mask
    broadcast = network | (0xFFFFFFFF >> prefix_len)
    return network, broadcast, prefix_len

def _is_cidr_subnet_of(subnet_cidr: str, vpc_cidr: str) -> bool:
    """Return True if subnet_cidr is fully contained within vpc_cidr."""
    net_s, broad_s, prefix_s = _cidr_to_range(subnet_cidr)
    net_v, broad_v, prefix_v = _cidr_to_range(vpc_cidr)
    return prefix_s >= prefix_v and net_s >= net_v and broad_s <= broad_v

def _cidrs_overlap(cidr1: str, cidr2: str) -> bool:
    """Return True if two CIDR blocks overlap."""
    n1, b1, _ = _cidr_to_range(cidr1)
    n2, b2, _ = _cidr_to_range(cidr2)
    return n1 <= b2 and n2 <= b1

def _available_ip_count(cidr: str) -> int:
    """Return number of usable IPs in a CIDR (AWS reserves 5 per subnet)."""
    _, _, prefix = _cidr_to_range(cidr)
    total = (1 << (32 - prefix))
    # AWS reserves first 4 and last 1 in each subnet
    usable = total - 5
    return max(usable, 0)

def _next_available_ip(subnet_cidr: str, used_ips: set) -> Optional[str]:
    """Find the next available private IP in a subnet CIDR."""
    net, broad, prefix = _cidr_to_range(subnet_cidr)
    # AWS reserves: network, network+1, network+2, network+3, broadcast
    start = net + 4  # first usable is network+4
    end = broad - 1   # last usable is broadcast-1
    for ip_int in range(start, end + 1):
        ip_str = _int_to_ip(ip_int)
        if ip_str not in used_ips:
            return ip_str
    return None

def _is_valid_cidr_format(cidr: str) -> bool:
    """Validate CIDR format and prefix range /16-/28."""
    m = re.match(r'^(\d+\.\d+\.\d+\.\d+)/(\d+)$', cidr)
    if not m:
        return False
    prefix = int(m.group(2))
    if prefix < 16 or prefix > 28:
        return False
    # Validate each octet
    for octet in m.group(1).split("."):
        val = int(octet)
        if val < 0 or val > 255:
            return False
    # Verify the host bits are zero
    ip_int = _ip_to_int(m.group(1))
    mask = (0xFFFFFFFF << (32 - prefix)) & 0xFFFFFFFF
    if (ip_int & ~mask) != 0:
        return False
    return True

# ---------------------------------------------------------------------------
# Helper: generate deterministic hex ID
# ---------------------------------------------------------------------------

def _hex_id(prefix: str, counter: int, length: int = 8) -> str:
    """Generate a deterministic resource ID like 'vpc-00000001'."""
    return f"{prefix}-{counter:0{length}x}"

# ---------------------------------------------------------------------------
# Helper: compute MD5 fingerprint for SSH keys
# ---------------------------------------------------------------------------

def _compute_fingerprint(public_key: str) -> str:
    """Compute an MD5 fingerprint for an SSH RSA public key."""
    # Extract the base64-encoded key part
    parts = public_key.strip().split()
    if len(parts) >= 2:
        key_bytes = parts[1].encode("ascii")
    else:
        key_bytes = public_key.encode("ascii")
    # Try base64 decoding
    import base64
    try:
        decoded = base64.b64decode(key_bytes)
    except Exception:
        decoded = key_bytes
    md5 = hashlib.md5(decoded).hexdigest()
    return ":".join(md5[i:i+2] for i in range(0, len(md5), 2))

# ---------------------------------------------------------------------------
# Reference-data models (embedded in state, never mutated)
# ---------------------------------------------------------------------------

class ReferenceInstanceType(BaseModel):
    """An instance type specification (reference data)."""
    type_name: str = Field(..., description="Instance type code, e.g. 't2.micro'")
    vcpus: int = Field(..., ge=1, description="Number of vCPUs")
    memory_gib: float = Field(..., ge=0.5, description="Memory in GiB")
    network_performance: str = Field(default="Moderate", description="Network performance description")
    ebs_optimized: bool = Field(default=False, description="Whether EBS optimization is supported by default")

class ReferenceAmi(BaseModel):
    """An AMI image specification (reference data)."""
    image_id: str = Field(..., description="AMI ID, e.g. 'ami-0abcdef1234567890'")
    name: str = Field(..., description="Image name, e.g. 'ubuntu-22.04-lts'")
    platform: str = Field(default="Linux", description="Operating system platform")
    root_device_type: str = Field(default="ebs", description="Root device type")
    description: str = Field(default="", description="Image description")

# ---------------------------------------------------------------------------
# Entity models
# ---------------------------------------------------------------------------

class Region(BaseModel):
    """A geographical region containing resources. Immutable reference data."""
    region_name: str = Field(..., description="AWS-style region code, e.g. 'us-east-1'")
    display_name: str = Field(..., max_length=100, description="Human-readable name")
    is_active: bool = Field(default=True, description="Whether new resources can be created here")

class AvailabilityZone(BaseModel):
    """An isolated location within a region."""
    zone_id: str = Field(..., description="AZ identifier, e.g. 'us-east-1a'")
    region_name: str = Field(..., description="Parent region")
    is_active: bool = Field(default=True, description="Whether new resources can use this AZ")

class Vpc(BaseModel):
    """A logically isolated virtual network."""
    vpc_id: str = Field(..., description="Auto-generated unique identifier")
    name: Optional[str] = Field(default=None, max_length=128, description="User-assigned name tag")
    cidr_block: str = Field(..., description="Primary IPv4 CIDR block, /16 to /28")
    region_name: str = Field(..., description="Region this VPC belongs to")
    state: str = Field(default="pending", pattern="^(pending|available)$", description="Lifecycle state")
    instance_tenancy: str = Field(default="default", pattern="^(default|dedicated)$", description="Tenancy of launched instances")
    is_default: bool = Field(default=False, description="Whether this is the region default VPC")
    enable_dns_support: bool = Field(default=True, description="DNS resolution enabled")
    enable_dns_hostnames: bool = Field(default=False, description="DNS hostnames assigned")
    created_at: str = Field(default="", description="ISO 8601 timestamp")

class Subnet(BaseModel):
    """A segmented IP range within a VPC, tied to one availability zone."""
    subnet_id: str = Field(..., description="Auto-generated unique identifier")
    name: Optional[str] = Field(default=None, max_length=128, description="User-assigned name tag")
    vpc_id: str = Field(..., description="Parent VPC")
    cidr_block: str = Field(..., description="IPv4 CIDR block")
    availability_zone: str = Field(..., description="AZ zone ID")
    map_public_ip_on_launch: bool = Field(default=False, description="Auto-assign public IP to instances")
    available_ip_count: int = Field(default=0, description="Number of usable IPs")
    state: str = Field(default="pending", pattern="^(pending|available)$", description="Lifecycle state")
    created_at: str = Field(default="", description="ISO 8601 timestamp")

class SecurityGroup(BaseModel):
    """A virtual firewall controlling traffic to/from resources."""
    security_group_id: str = Field(..., description="Auto-generated unique identifier")
    name: str = Field(..., max_length=255, description="Security group name, unique within VPC")
    description: str = Field(..., max_length=255, description="Human-readable description")
    vpc_id: str = Field(..., description="VPC this SG belongs to")
    is_default: bool = Field(default=False, description="Whether this is the VPC default SG")
    created_at: str = Field(default="", description="ISO 8601 timestamp")

class SecurityGroupRule(BaseModel):
    """A single allow rule for inbound or outbound traffic."""
    rule_id: str = Field(..., description="Auto-generated unique identifier")
    security_group_id: str = Field(..., description="Parent security group")
    is_egress: bool = Field(default=False, description="false=inbound, true=outbound")
    ip_protocol: str = Field(default="tcp", pattern="^(tcp|udp|icmp|-1)$", description="Protocol")
    from_port: int = Field(default=0, ge=0, le=65535, description="Start of port range")
    to_port: int = Field(default=65535, ge=0, le=65535, description="End of port range")
    cidr_ipv4: Optional[str] = Field(default=None, description="Source/dest CIDR")
    referenced_sg_id: Optional[str] = Field(default=None, description="Source/dest security group ID")
    description: Optional[str] = Field(default=None, max_length=255, description="Rule description")

class KeyPair(BaseModel):
    """An SSH public key used for instance access."""
    key_name: str = Field(..., description="Unique key pair name")
    public_key: str = Field(..., description="SSH RSA public key")
    fingerprint: str = Field(default="", description="MD5 hash of public key")
    created_at: str = Field(default="", description="ISO 8601 timestamp")

class Instance(BaseModel):
    """A virtual machine (EC2-like)."""
    instance_id: str = Field(..., description="Auto-generated unique identifier")
    name: Optional[str] = Field(default=None, max_length=128, description="User-assigned name tag")
    instance_type: str = Field(default="t2.micro", description="Hardware specification")
    image_id: str = Field(..., description="Machine image used to boot")
    state: str = Field(default="pending", pattern="^(pending|running|stopping|stopped|shutting-down|terminated)$", description="Lifecycle state")
    vpc_id: str = Field(..., description="VPC this instance belongs to")
    subnet_id: str = Field(..., description="Subnet for primary ENI")
    security_group_ids: List[str] = Field(default_factory=list, description="SGs applied at launch")
    key_name: Optional[str] = Field(default=None, description="SSH key for access")
    private_ip_address: str = Field(default="", description="Primary private IPv4")
    public_ip_address: Optional[str] = Field(default=None, description="Public IPv4")
    availability_zone: str = Field(default="", description="AZ where the instance runs")
    root_device_type: str = Field(default="ebs", description="Root volume type")
    disable_api_termination: bool = Field(default=False, description="Termination protection")
    instance_initiated_shutdown_behavior: str = Field(default="stop", pattern="^(stop|terminate)$", description="Behavior on OS shutdown")
    launch_time: str = Field(default="", description="ISO 8601 timestamp")

class Volume(BaseModel):
    """A block storage device (EBS-like)."""
    volume_id: str = Field(..., description="Auto-generated unique identifier")
    name: Optional[str] = Field(default=None, max_length=128, description="User-assigned name tag")
    size_gb: int = Field(default=8, ge=1, le=65536, description="Size in GiB")
    volume_type: str = Field(default="gp2", pattern="^(gp2|gp3|io1|io2|st1|sc1)$", description="Performance type")
    iops: Optional[int] = Field(default=None, description="Provisioned IOPS")
    throughput: Optional[int] = Field(default=None, description="Throughput in MiB/s (gp3 only)")
    availability_zone: str = Field(default="", description="AZ")
    state: str = Field(default="creating", pattern="^(creating|available|in-use|deleting|deleted|error)$", description="Lifecycle state")
    encrypted: bool = Field(default=False, description="Encryption at rest")
    snapshot_id: Optional[str] = Field(default=None, description="Source snapshot ID")
    multi_attach_enabled: bool = Field(default=False, description="Allow attach to multiple instances")
    delete_on_termination: bool = Field(default=True, description="Auto-delete when instance terminates")
    created_at: str = Field(default="", description="ISO 8601 timestamp")

class VolumeAttachment(BaseModel):
    """Links a volume to an instance at a device name."""
    attachment_id: str = Field(..., description="Auto-generated unique identifier")
    volume_id: str = Field(..., description="The volume")
    instance_id: str = Field(..., description="The instance")
    device: str = Field(default="/dev/sdf", description="Block device name")
    state: str = Field(default="attaching", pattern="^(attaching|attached|detaching|detached)$", description="Attachment state")
    attach_time: str = Field(default="", description="ISO 8601 timestamp")
    delete_on_termination: bool = Field(default=False, description="Whether to delete volume with instance")

class Snapshot(BaseModel):
    """A point-in-time backup of a volume."""
    snapshot_id: str = Field(..., description="Auto-generated unique identifier")
    name: Optional[str] = Field(default=None, max_length=128, description="User-assigned name tag")
    volume_id: str = Field(..., description="Source volume")
    size_gb: int = Field(default=0, ge=0, description="Size of source volume at snapshot time")
    state: str = Field(default="pending", pattern="^(pending|completed|error)$", description="Lifecycle state")
    description: Optional[str] = Field(default=None, max_length=255, description="User-provided description")
    encrypted: bool = Field(default=False, description="Encryption status")
    start_time: str = Field(default="", description="ISO 8601 timestamp")
    completed_time: Optional[str] = Field(default=None, description="ISO 8601 timestamp when completed")

class Tag(BaseModel):
    """A key-value label attached to any resource."""
    resource_type: str = Field(..., pattern="^(vpc|subnet|security_group|instance|volume|snapshot)$", description="Type of tagged resource")
    resource_id: str = Field(..., description="ID of the tagged resource")
    key: str = Field(..., max_length=128, description="Tag key")
    value: str = Field(default="", max_length=256, description="Tag value")

# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------

class CloudInfrastructureScenario(BaseModel):
    """Top-level scenario model holding the full cloud infrastructure state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current simulation time (ISO-8601)")

    # ID generation counters
    vpc_counter: int = Field(default=0, ge=0)
    subnet_counter: int = Field(default=0, ge=0)
    sg_counter: int = Field(default=0, ge=0)
    sgr_counter: int = Field(default=0, ge=0)
    instance_counter: int = Field(default=0, ge=0)
    volume_counter: int = Field(default=0, ge=0)
    attachment_counter: int = Field(default=0, ge=0)
    snapshot_counter: int = Field(default=0, ge=0)
    keypair_counter: int = Field(default=0, ge=0)
    # For deterministic public IP generation
    public_ip_counter: int = Field(default=0, ge=0)

    # Random seed for deterministic "chance" operations
    random_seed: int = Field(default=42, ge=0)

    # Reference data
    regions: Dict[str, Region] = Field(default_factory=lambda: {
        "us-east-1": Region(region_name="us-east-1", display_name="US East (N. Virginia)", is_active=True),
        "us-west-2": Region(region_name="us-west-2", display_name="US West (Oregon)", is_active=True),
        "eu-west-1": Region(region_name="eu-west-1", display_name="EU West (Ireland)", is_active=True),
        "eu-central-1": Region(region_name="eu-central-1", display_name="EU Central (Frankfurt)", is_active=True),
    })
    availability_zones: Dict[str, AvailabilityZone] = Field(default_factory=lambda: {
        "us-east-1a": AvailabilityZone(zone_id="us-east-1a", region_name="us-east-1", is_active=True),
        "us-east-1b": AvailabilityZone(zone_id="us-east-1b", region_name="us-east-1", is_active=True),
        "us-east-1c": AvailabilityZone(zone_id="us-east-1c", region_name="us-east-1", is_active=True),
        "us-west-2a": AvailabilityZone(zone_id="us-west-2a", region_name="us-west-2", is_active=True),
        "us-west-2b": AvailabilityZone(zone_id="us-west-2b", region_name="us-west-2", is_active=True),
        "us-west-2c": AvailabilityZone(zone_id="us-west-2c", region_name="us-west-2", is_active=True),
        "eu-west-1a": AvailabilityZone(zone_id="eu-west-1a", region_name="eu-west-1", is_active=True),
        "eu-west-1b": AvailabilityZone(zone_id="eu-west-1b", region_name="eu-west-1", is_active=True),
        "eu-west-1c": AvailabilityZone(zone_id="eu-west-1c", region_name="eu-west-1", is_active=True),
        "eu-central-1a": AvailabilityZone(zone_id="eu-central-1a", region_name="eu-central-1", is_active=True),
        "eu-central-1b": AvailabilityZone(zone_id="eu-central-1b", region_name="eu-central-1", is_active=True),
        "eu-central-1c": AvailabilityZone(zone_id="eu-central-1c", region_name="eu-central-1", is_active=True),
    })
    instance_types: Dict[str, ReferenceInstanceType] = Field(default_factory=lambda: {
        "t2.micro": ReferenceInstanceType(type_name="t2.micro", vcpus=1, memory_gib=1.0, network_performance="Low to Moderate", ebs_optimized=False),
        "t2.small": ReferenceInstanceType(type_name="t2.small", vcpus=1, memory_gib=2.0, network_performance="Low to Moderate", ebs_optimized=False),
        "t2.medium": ReferenceInstanceType(type_name="t2.medium", vcpus=2, memory_gib=4.0, network_performance="Low to Moderate", ebs_optimized=False),
        "t2.large": ReferenceInstanceType(type_name="t2.large", vcpus=2, memory_gib=8.0, network_performance="Low to Moderate", ebs_optimized=False),
        "m5.large": ReferenceInstanceType(type_name="m5.large", vcpus=2, memory_gib=8.0, network_performance="Up to 10 Gbps", ebs_optimized=True),
        "m5.xlarge": ReferenceInstanceType(type_name="m5.xlarge", vcpus=4, memory_gib=16.0, network_performance="Up to 10 Gbps", ebs_optimized=True),
        "m5.2xlarge": ReferenceInstanceType(type_name="m5.2xlarge", vcpus=8, memory_gib=32.0, network_performance="Up to 10 Gbps", ebs_optimized=True),
        "c5.large": ReferenceInstanceType(type_name="c5.large", vcpus=2, memory_gib=4.0, network_performance="Up to 10 Gbps", ebs_optimized=True),
        "c5.xlarge": ReferenceInstanceType(type_name="c5.xlarge", vcpus=4, memory_gib=8.0, network_performance="Up to 10 Gbps", ebs_optimized=True),
        "r5.large": ReferenceInstanceType(type_name="r5.large", vcpus=2, memory_gib=16.0, network_performance="Up to 10 Gbps", ebs_optimized=True),
    })
    ami_images: Dict[str, ReferenceAmi] = Field(default_factory=lambda: {
        "ami-0abcdef1234567890": ReferenceAmi(image_id="ami-0abcdef1234567890", name="ubuntu-22.04-lts", platform="Linux", root_device_type="ebs", description="Ubuntu 22.04 LTS (Jammy)"),
        "ami-1abcdef1234567891": ReferenceAmi(image_id="ami-1abcdef1234567891", name="ubuntu-24.04-lts", platform="Linux", root_device_type="ebs", description="Ubuntu 24.04 LTS (Noble)"),
        "ami-2abcdef1234567892": ReferenceAmi(image_id="ami-2abcdef1234567892", name="amazon-linux-2023", platform="Linux", root_device_type="ebs", description="Amazon Linux 2023"),
        "ami-3abcdef1234567893": ReferenceAmi(image_id="ami-3abcdef1234567893", name="rhel-9", platform="Linux", root_device_type="ebs", description="Red Hat Enterprise Linux 9"),
        "ami-4abcdef1234567894": ReferenceAmi(image_id="ami-4abcdef1234567894", name="windows-server-2022", platform="Windows", root_device_type="ebs", description="Windows Server 2022"),
        "ami-5abcdef1234567895": ReferenceAmi(image_id="ami-5abcdef1234567895", name="debian-12", platform="Linux", root_device_type="ebs", description="Debian 12 (Bookworm)"),
    })

    # User-created resources
    vpcs: Dict[str, Vpc] = Field(default_factory=dict)
    subnets: Dict[str, Subnet] = Field(default_factory=dict)
    security_groups: Dict[str, SecurityGroup] = Field(default_factory=dict)
    security_group_rules: Dict[str, SecurityGroupRule] = Field(default_factory=dict)
    key_pairs: Dict[str, KeyPair] = Field(default_factory=dict)
    instances: Dict[str, Instance] = Field(default_factory=dict)
    volumes: Dict[str, Volume] = Field(default_factory=dict)
    volume_attachments: Dict[str, VolumeAttachment] = Field(default_factory=dict)
    snapshots: Dict[str, Snapshot] = Field(default_factory=dict)
    tags: List[Tag] = Field(default_factory=list)

    # Track used private IPs per subnet for deterministic allocation
    used_private_ips: Dict[str, List[str]] = Field(default_factory=dict)

DATABASE_SCHEMA = [
    Region, AvailabilityZone, ReferenceInstanceType, ReferenceAmi,
    Vpc, Subnet, SecurityGroup, SecurityGroupRule, KeyPair,
    Instance, Volume, VolumeAttachment, Snapshot, Tag,
    CloudInfrastructureScenario,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

def _advance_time(current: str) -> str:
    """Advance time deterministically by one second."""
    # Parse basic ISO format YYYY-MM-DDTHH:MM:SSZ
    m = re.match(r'^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}):(\d{2})Z$', current)
    if m:
        sec = int(m.group(2))
        sec += 1
        if sec >= 60:
            sec = 0
        return f"{m.group(1)}:{sec:02d}Z"
    return current  # fallback


class CloudInfrastructure:
    """A simulated AWS-like cloud platform.

    Users manage VPCs, subnets, security groups, EC2 instances, EBS volumes,
    snapshots, and key pairs. Resources have lifecycle states, dependencies
    on other resources, and quota limits.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CloudInfrastructureScenario(**config)

    # -----------------------------------------------------------------------
    # Internal helpers
    # -----------------------------------------------------------------------

    def _rng(self) -> random.Random:
        """Deterministic random generator seeded from state."""
        return random.Random(self.config.random_seed)

    def _now(self) -> str:
        """Return current simulation time."""
        return self.config.current_time

    def _tick(self):
        """Advance simulation time by one step."""
        self.config.current_time = _advance_time(self.config.current_time)

    def _get_region(self, region_name: str) -> Region:
        """Look up a region, raising an error if not found."""
        region = self.config.regions.get(region_name)
        if region is None:
            raise ValueError(f"InvalidRegion.NotFound: Region '{region_name}' not found")
        return region

    def _get_vpc(self, vpc_id: str) -> Vpc:
        """Look up a VPC, raising an error if not found."""
        vpc = self.config.vpcs.get(vpc_id)
        if vpc is None:
            raise ValueError(f"InvalidVpcId.NotFound: VPC '{vpc_id}' not found")
        return vpc

    def _get_subnet(self, subnet_id: str) -> Subnet:
        """Look up a subnet, raising an error if not found."""
        subnet = self.config.subnets.get(subnet_id)
        if subnet is None:
            raise ValueError(f"InvalidSubnetId.NotFound: Subnet '{subnet_id}' not found")
        return subnet

    def _get_security_group(self, sg_id: str) -> SecurityGroup:
        """Look up a security group, raising an error if not found."""
        sg = self.config.security_groups.get(sg_id)
        if sg is None:
            raise ValueError(f"InvalidGroup.NotFound: Security group '{sg_id}' not found")
        return sg

    def _get_instance(self, instance_id: str) -> Instance:
        """Look up an instance, raising an error if not found."""
        inst = self.config.instances.get(instance_id)
        if inst is None:
            raise ValueError(f"InvalidInstanceId.NotFound: Instance '{instance_id}' not found")
        return inst

    def _get_volume(self, volume_id: str) -> Volume:
        """Look up a volume, raising an error if not found."""
        vol = self.config.volumes.get(volume_id)
        if vol is None:
            raise ValueError(f"InvalidVolume.NotFound: Volume '{volume_id}' not found")
        return vol

    def _get_snapshot(self, snapshot_id: str) -> Snapshot:
        """Look up a snapshot, raising an error if not found."""
        snap = self.config.snapshots.get(snapshot_id)
        if snap is None:
            raise ValueError(f"InvalidSnapshot.NotFound: Snapshot '{snapshot_id}' not found")
        return snap

    def _get_key_pair(self, key_name: str) -> KeyPair:
        """Look up a key pair, raising an error if not found."""
        kp = self.config.key_pairs.get(key_name)
        if kp is None:
            raise ValueError(f"InvalidKeyPair.NotFound: Key pair '{key_name}' not found")
        return kp

    def _vpc_count_in_region(self, region_name: str) -> int:
        """Count VPCs in a given region."""
        return sum(1 for v in self.config.vpcs.values() if v.region_name == region_name)

    def _instances_in_subnet(self, subnet_id: str) -> List[Instance]:
        """Return all non-terminated instances in a subnet."""
        return [
            inst for inst in self.config.instances.values()
            if inst.subnet_id == subnet_id and inst.state != "terminated"
        ]

    def _instances_using_key(self, key_name: str) -> List[Instance]:
        """Return all running instances using a given key pair."""
        return [
            inst for inst in self.config.instances.values()
            if inst.key_name == key_name and inst.state in ("pending", "running", "stopping", "stopped")
        ]

    def _instances_with_sg(self, sg_id: str) -> List[Instance]:
        """Return all non-terminated instances associated with a security group."""
        return [
            inst for inst in self.config.instances.values()
            if sg_id in inst.security_group_ids and inst.state != "terminated"
        ]

    def _sgs_referencing(self, sg_id: str) -> List[SecurityGroupRule]:
        """Return all rules in any SG that reference the given SG ID."""
        return [
            rule for rule in self.config.security_group_rules.values()
            if rule.referenced_sg_id == sg_id
        ]

    def _tags_for_resource(self, resource_type: str, resource_id: str) -> Dict[str, str]:
        """Get all tags for a resource as a dict."""
        result = {}
        for t in self.config.tags:
            if t.resource_type == resource_type and t.resource_id == resource_id:
                result[t.key] = t.value
        return result

    def _count_tags_for_resource(self, resource_type: str, resource_id: str) -> int:
        """Count tags on a specific resource."""
        return sum(1 for t in self.config.tags
                   if t.resource_type == resource_type and t.resource_id == resource_id)

    def _tag_resource(self, resource_type: str, resource_id: str, key: str, value: str):
        """Add or overwrite a tag on a resource."""
        # Remove existing tag with same key
        self.config.tags = [
            t for t in self.config.tags
            if not (t.resource_type == resource_type and t.resource_id == resource_id and t.key == key)
        ]
        self.config.tags.append(Tag(
            resource_type=resource_type,
            resource_id=resource_id,
            key=key,
            value=value,
        ))

    def _delete_tag(self, resource_type: str, resource_id: str, key: str):
        """Delete a specific tag from a resource."""
        self.config.tags = [
            t for t in self.config.tags
            if not (t.resource_type == resource_type and t.resource_id == resource_id and t.key == key)
        ]

    def _resource_type_from_id(self, resource_id: str) -> Optional[str]:
        """Infer resource type from its ID prefix."""
        if resource_id.startswith("vpc-"):
            return "vpc"
        elif resource_id.startswith("subnet-"):
            return "subnet"
        elif resource_id.startswith("sg-"):
            return "security_group"
        elif resource_id.startswith("i-"):
            return "instance"
        elif resource_id.startswith("vol-"):
            return "volume"
        elif resource_id.startswith("snap-"):
            return "snapshot"
        return None

    def _resource_exists(self, resource_id: str) -> bool:
        """Check if a resource exists by its ID."""
        rtype = self._resource_type_from_id(resource_id)
        if rtype is None:
            return False
        if rtype == "vpc":
            return resource_id in self.config.vpcs
        elif rtype == "subnet":
            return resource_id in self.config.subnets
        elif rtype == "security_group":
            return resource_id in self.config.security_groups
        elif rtype == "instance":
            return resource_id in self.config.instances
        elif rtype == "volume":
            return resource_id in self.config.volumes
        elif rtype == "snapshot":
            return resource_id in self.config.snapshots
        return False

    def _validate_volume_type_params(self, volume_type: str, size_gb: int, iops: Optional[int], throughput: Optional[int]):
        """Validate volume type constraints."""
        if volume_type == "gp2":
            if size_gb < 1 or size_gb > 16384:
                raise ValueError(f"InvalidParameterValue: gp2 size must be 1-16384 GiB")
        elif volume_type == "gp3":
            if size_gb < 1 or size_gb > 65536:
                raise ValueError(f"InvalidParameterValue: gp3 size must be 1-65536 GiB")
            if iops is not None and (iops < 3000 or iops > 80000):
                raise ValueError(f"InvalidParameterValue: gp3 iops must be 3000-80000")
            if throughput is not None and (throughput < 125 or throughput > 2000):
                raise ValueError(f"InvalidParameterValue: gp3 throughput must be 125-2000 MiB/s")
        elif volume_type in ("io1", "io2"):
            if size_gb < 4 or size_gb > 16384:
                raise ValueError(f"InvalidParameterValue: {volume_type} size must be 4-16384 GiB")
            if iops is None:
                raise ValueError(f"InvalidParameterValue: {volume_type} requires iops")
            if volume_type == "io1" and (iops < 100 or iops > 64000):
                raise ValueError(f"InvalidParameterValue: io1 iops must be 100-64000")
            if volume_type == "io2" and (iops < 100 or iops > 256000):
                raise ValueError(f"InvalidParameterValue: io2 iops must be 100-256000")
        elif volume_type == "st1":
            if size_gb < 125 or size_gb > 16384:
                raise ValueError(f"InvalidParameterValue: st1 size must be 125-16384 GiB")
        elif volume_type == "sc1":
            if size_gb < 125 or size_gb > 16384:
                raise ValueError(f"InvalidParameterValue: sc1 size must be 125-16384 GiB")

    def _make_vpc_defaults(self, vpc: Vpc):
        """Create default resources for a new VPC."""
        # Create default security group
        sg_counter = self.config.sg_counter + 1
        self.config.sg_counter = sg_counter
        sg_id = _hex_id("sg", sg_counter)
        default_sg = SecurityGroup(
            security_group_id=sg_id,
            name="default",
            description=f"default VPC security group for {vpc.vpc_id}",
            vpc_id=vpc.vpc_id,
            is_default=True,
            created_at=self._now(),
        )
        self.config.security_groups[sg_id] = default_sg

        # Create default egress rule (allow all outbound)
        sgr_counter = self.config.sgr_counter + 1
        self.config.sgr_counter = sgr_counter
        rule_id = _hex_id("sgr", sgr_counter)
        egress_rule = SecurityGroupRule(
            rule_id=rule_id,
            security_group_id=sg_id,
            is_egress=True,
            ip_protocol="-1",
            from_port=0,
            to_port=65535,
            cidr_ipv4="0.0.0.0/0",
            description="Default outbound allow all",
        )
        self.config.security_group_rules[rule_id] = egress_rule

    def _assign_public_ip(self, subnet: Subnet) -> Optional[str]:
        """Deterministically assign a public IP if the subnet maps public IP on launch."""
        if not subnet.map_public_ip_on_launch:
            return None
        self.config.public_ip_counter += 1
        # Use the 203.0.113.0/24 documentation range
        base = _ip_to_int("203.0.113.0")
        ip_int = base + (self.config.public_ip_counter % 254) + 1
        return _int_to_ip(ip_int)

    # -----------------------------------------------------------------------
    # Tools
    # -----------------------------------------------------------------------

    @tool
    def describe_regions(self) -> list:
        """Lists all regions and their statuses.

        Returns:
            List of Region objects.
        """
        result = []
        for r in sorted(self.config.regions.values(), key=lambda x: x.region_name):
            result.append(r.model_dump())
        return result

    @tool
    def describe_availability_zones(self, region_name: Optional[str] = None) -> list:
        """Lists availability zones, optionally filtered by region.

        Args:
            region_name: If provided, only return AZs in this region.

        Returns:
            List of AvailabilityZone objects.
        """
        if region_name is not None and region_name not in self.config.regions:
            raise ValueError(f"InvalidRegion.NotFound: Region '{region_name}' not found")
        result = []
        for az in sorted(self.config.availability_zones.values(), key=lambda x: x.zone_id):
            if region_name is None or az.region_name == region_name:
                result.append(az.model_dump())
        return result

    @tool
    def create_vpc(
        self,
        cidr_block: str,
        name: Optional[str] = None,
        instance_tenancy: str = "default",
        enable_dns_support: bool = True,
        enable_dns_hostnames: bool = False,
    ) -> dict:
        """Creates a VPC with the specified CIDR block.

        Args:
            cidr_block: IPv4 CIDR (e.g., '10.0.0.0/16'); must be /16 to /28.
            name: Optional name tag, max 128 chars.
            instance_tenancy: 'default' or 'dedicated'.
            enable_dns_support: Enable DNS resolution.
            enable_dns_hostnames: Enable DNS hostnames.

        Returns:
            The created VPC object.
        """
        # Validate CIDR format
        if not _is_valid_cidr_format(cidr_block):
            raise ValueError(f"InvalidCidrBlock: '{cidr_block}' is not a valid /16-/28 CIDR")

        # Determine region (use us-east-1 as default since no region param)
        # For simplicity, pick the first active region
        active_regions = [r for r in self.config.regions.values() if r.is_active]
        if not active_regions:
            raise ValueError("No active regions available")
        region_name = active_regions[0].region_name

        # Check VPC quota: max 5 per region
        if self._vpc_count_in_region(region_name) >= 5:
            raise ValueError(f"VpcLimitExceeded: Maximum 5 VPCs per region in {region_name}")

        # Validate instance_tenancy
        if instance_tenancy not in ("default", "dedicated"):
            raise ValueError(f"InvalidParameterValue: instance_tenancy must be 'default' or 'dedicated'")

        # Create VPC
        self.config.vpc_counter += 1
        vpc_id = _hex_id("vpc", self.config.vpc_counter)
        self._tick()
        now = self._now()

        vpc = Vpc(
            vpc_id=vpc_id,
            name=name,
            cidr_block=cidr_block,
            region_name=region_name,
            state="pending",
            instance_tenancy=instance_tenancy,
            is_default=False,
            enable_dns_support=enable_dns_support,
            enable_dns_hostnames=enable_dns_hostnames,
            created_at=now,
        )
        self.config.vpcs[vpc_id] = vpc

        # Auto-transition to available
        vpc.state = "available"

        # Create default security group and default route table (G1)
        self._make_vpc_defaults(vpc)

        self._tick()
        return vpc.model_dump()

    @tool
    def delete_vpc(self, vpc_id: str) -> dict:
        """Deletes a VPC.

        Args:
            vpc_id: VPC to delete.

        Returns:
            Confirmation dict.
        """
        vpc = self._get_vpc(vpc_id)

        # G2: Check dependencies
        # Check subnets
        subnets_in_vpc = [s for s in self.config.subnets.values() if s.vpc_id == vpc_id]
        if subnets_in_vpc:
            raise ValueError(f"DependencyViolation: Cannot delete VPC '{vpc_id}' while {len(subnets_in_vpc)} subnet(s) exist")

        # Check instances
        instances_in_vpc = [i for i in self.config.instances.values() if i.vpc_id == vpc_id and i.state != "terminated"]
        if instances_in_vpc:
            raise ValueError(f"DependencyViolation: Cannot delete VPC '{vpc_id}' while {len(instances_in_vpc)} instance(s) exist")

        # Check non-default security groups
        non_default_sgs = [sg for sg in self.config.security_groups.values() if sg.vpc_id == vpc_id and not sg.is_default]
        if non_default_sgs:
            raise ValueError(f"DependencyViolation: Cannot delete VPC '{vpc_id}' while {len(non_default_sgs)} non-default security group(s) exist")

        # Delete default security group and its rules
        default_sgs = [sg for sg in self.config.security_groups.values() if sg.vpc_id == vpc_id and sg.is_default]
        for sg in default_sgs:
            # Remove all rules for this SG
            self.config.security_group_rules = {
                rid: r for rid, r in self.config.security_group_rules.items()
                if r.security_group_id != sg.security_group_id
            }
            del self.config.security_groups[sg.security_group_id]

        # Remove VPC
        del self.config.vpcs[vpc_id]

        self._tick()
        return {"message": f"Successfully deleted VPC '{vpc_id}'"}

    @tool
    def describe_vpcs(
        self,
        vpc_ids: Optional[list] = None,
        filters: Optional[dict] = None,
    ) -> list:
        """Lists VPCs with optional filters.

        Args:
            vpc_ids: Filter by specific VPC IDs.
            filters: Key-value filter pairs (e.g., state='available').

        Returns:
            List of VPC objects.
        """
        result = []
        for vpc in self.config.vpcs.values():
            if vpc_ids is not None and vpc.vpc_id not in vpc_ids:
                continue
            if filters is not None:
                match = True
                for key, val in filters.items():
                    if key == "state" and vpc.state != val:
                        match = False
                        break
                    elif key == "isDefault" and vpc.is_default != bool(val):
                        match = False
                        break
                    elif key == "vpcId" and vpc.vpc_id != val:
                        match = False
                        break
                if not match:
                    continue
            result.append(vpc.model_dump())
        # Sort for determinism
        result.sort(key=lambda x: x["vpc_id"])
        return result

    @tool
    def create_subnet(
        self,
        vpc_id: str,
        cidr_block: str,
        availability_zone: str,
        name: Optional[str] = None,
        map_public_ip_on_launch: bool = False,
    ) -> dict:
        """Creates a subnet within a VPC.

        Args:
            vpc_id: Parent VPC.
            cidr_block: IPv4 CIDR within VPC CIDR.
            availability_zone: AZ zone ID.
            name: Optional name tag.
            map_public_ip_on_launch: Auto-assign public IP.

        Returns:
            The created Subnet object.
        """
        vpc = self._get_vpc(vpc_id)

        # G33: VPC must be available
        if vpc.state != "available":
            raise ValueError(f"IncorrectVpcState: VPC '{vpc_id}' is in '{vpc.state}' state, must be 'available'")

        # Validate CIDR format
        if not re.match(r'^(\d+\.\d+\.\d+\.\d+)/(\d+)$', cidr_block):
            raise ValueError(f"InvalidCidrBlock: '{cidr_block}' is not a valid CIDR")

        # G8: CIDR must be within VPC CIDR
        if not _is_cidr_subnet_of(cidr_block, vpc.cidr_block):
            raise ValueError(f"InvalidCidrBlock: Subnet CIDR '{cidr_block}' is not within VPC CIDR '{vpc.cidr_block}'")

        # G7: CIDR must not overlap existing subnets
        for subnet in self.config.subnets.values():
            if subnet.vpc_id == vpc_id and _cidrs_overlap(cidr_block, subnet.cidr_block):
                raise ValueError(f"InvalidCidrBlock: CIDR '{cidr_block}' overlaps with existing subnet '{subnet.subnet_id}' ({subnet.cidr_block})")

        # G30: AZ must belong to VPC's region
        az = self.config.availability_zones.get(availability_zone)
        if az is None:
            raise ValueError(f"InvalidAvailabilityZone: AZ '{availability_zone}' not found")
        if az.region_name != vpc.region_name:
            raise ValueError(
                f"InvalidAvailabilityZone: AZ '{availability_zone}' is in region '{az.region_name}', "
                f"but VPC is in region '{vpc.region_name}'"
            )

        # G24: Subnet quota check
        subnets_in_vpc = sum(1 for s in self.config.subnets.values() if s.vpc_id == vpc_id)
        if subnets_in_vpc >= 200:
            raise ValueError(f"SubnetLimitExceeded: Maximum 200 subnets per VPC")

        # Create subnet
        self.config.subnet_counter += 1
        subnet_id = _hex_id("subnet", self.config.subnet_counter)
        self._tick()
        now = self._now()
        avail_ip_count = _available_ip_count(cidr_block)

        subnet = Subnet(
            subnet_id=subnet_id,
            name=name,
            vpc_id=vpc_id,
            cidr_block=cidr_block,
            availability_zone=availability_zone,
            map_public_ip_on_launch=map_public_ip_on_launch,
            available_ip_count=avail_ip_count,
            state="pending",
            created_at=now,
        )
        self.config.subnets[subnet_id] = subnet

        # Auto-transition to available
        subnet.state = "available"

        # Initialize used IP tracking for this subnet
        if subnet_id not in self.config.used_private_ips:
            self.config.used_private_ips[subnet_id] = []

        self._tick()
        return subnet.model_dump()

    @tool
    def delete_subnet(self, subnet_id: str) -> dict:
        """Deletes a subnet.

        Args:
            subnet_id: Subnet to delete.

        Returns:
            Confirmation dict.
        """
        subnet = self._get_subnet(subnet_id)

        # G3: No instances in subnet
        instances = self._instances_in_subnet(subnet_id)
        if instances:
            raise ValueError(
                f"DependencyViolation: Cannot delete subnet '{subnet_id}' while "
                f"{len(instances)} instance(s) exist in it"
            )

        # Clean up used IP tracking
        if subnet_id in self.config.used_private_ips:
            del self.config.used_private_ips[subnet_id]

        del self.config.subnets[subnet_id]
        self._tick()
        return {"message": f"Successfully deleted subnet '{subnet_id}'"}

    @tool
    def describe_subnets(
        self,
        subnet_ids: Optional[list] = None,
        filters: Optional[dict] = None,
    ) -> list:
        """Lists subnets with optional filters.

        Args:
            subnet_ids: Filter by subnet IDs.
            filters: Key-value filter pairs (e.g., vpcId, availabilityZone, state).

        Returns:
            List of Subnet objects.
        """
        result = []
        for subnet in self.config.subnets.values():
            if subnet_ids is not None and subnet.subnet_id not in subnet_ids:
                continue
            if filters is not None:
                match = True
                for key, val in filters.items():
                    if key == "vpcId" and subnet.vpc_id != val:
                        match = False
                        break
                    elif key == "availabilityZone" and subnet.availability_zone != val:
                        match = False
                        break
                    elif key == "state" and subnet.state != val:
                        match = False
                        break
                    elif key == "subnetId" and subnet.subnet_id != val:
                        match = False
                        break
                if not match:
                    continue
            result.append(subnet.model_dump())
        result.sort(key=lambda x: x["subnet_id"])
        return result

    @tool
    def create_security_group(
        self,
        name: str,
        description: str,
        vpc_id: str,
    ) -> dict:
        """Creates a security group.

        Args:
            name: SG name, unique within VPC, cannot start with 'sg-'.
            description: Description, max 255 chars.
            vpc_id: VPC to create in.

        Returns:
            The created SecurityGroup object.
        """
        vpc = self._get_vpc(vpc_id)

        # Validate name doesn't start with sg-
        if name.startswith("sg-"):
            raise ValueError(f"InvalidParameterValue: Security group name cannot start with 'sg-'")

        # Validate description length
        if len(description) > 255:
            raise ValueError(f"InvalidParameterValue: Description max 255 characters")

        # G6: Name must be unique within VPC
        for sg in self.config.security_groups.values():
            if sg.vpc_id == vpc_id and sg.name == name:
                raise ValueError(f"InvalidGroup.Duplicate: Security group '{name}' already exists in VPC '{vpc_id}'")

        # Check SG quota per region (simplified: check total SGs in VPC's region)
        sgs_in_region = sum(1 for sg in self.config.security_groups.values()
                           if self.config.vpcs.get(sg.vpc_id) and self.config.vpcs[sg.vpc_id].region_name == vpc.region_name)
        if sgs_in_region >= 2500:
            raise ValueError(f"SecurityGroupLimitExceeded: Maximum 2500 security groups per region")

        # Create SG
        self.config.sg_counter += 1
        sg_id = _hex_id("sg", self.config.sg_counter)
        self._tick()
        now = self._now()

        sg = SecurityGroup(
            security_group_id=sg_id,
            name=name,
            description=description,
            vpc_id=vpc_id,
            is_default=False,
            created_at=now,
        )
        self.config.security_groups[sg_id] = sg

        self._tick()
        return sg.model_dump()

    @tool
    def delete_security_group(self, security_group_id: str) -> dict:
        """Deletes a security group.

        Args:
            security_group_id: Security group to delete.

        Returns:
            Confirmation dict.
        """
        sg = self._get_security_group(security_group_id)

        # G4: Cannot delete default SG
        if sg.is_default:
            raise ValueError(f"CannotDeleteDefaultSecurityGroup: Cannot delete the default security group for VPC '{sg.vpc_id}'")

        # G4/G5: Check if any instance is associated with it
        associated_instances = self._instances_with_sg(security_group_id)
        if associated_instances:
            raise ValueError(
                f"DependencyViolation: Cannot delete security group '{security_group_id}' while "
                f"{len(associated_instances)} instance(s) are associated with it"
            )

        # G4/G5: Check if any rule in any other SG references this SG
        referencing_rules = self._sgs_referencing(security_group_id)
        if referencing_rules:
            raise ValueError(
                f"DependencyViolation: Cannot delete security group '{security_group_id}' while "
                f"{len(referencing_rules)} rule(s) in other security groups reference it"
            )

        # Remove all rules belonging to this SG
        self.config.security_group_rules = {
            rid: r for rid, r in self.config.security_group_rules.items()
            if r.security_group_id != security_group_id
        }

        del self.config.security_groups[security_group_id]
        self._tick()
        return {"message": f"Successfully deleted security group '{security_group_id}'"}

    @tool
    def describe_security_groups(
        self,
        security_group_ids: Optional[list] = None,
        filters: Optional[dict] = None,
    ) -> list:
        """Lists security groups with optional filters.

        Args:
            security_group_ids: Filter by SG IDs.
            filters: Key-value filter pairs (e.g., vpcId, name, isDefault).

        Returns:
            List of SecurityGroup objects with their rules included.
        """
        result = []
        for sg in self.config.security_groups.values():
            if security_group_ids is not None and sg.security_group_id not in security_group_ids:
                continue
            if filters is not None:
                match = True
                for key, val in filters.items():
                    if key == "vpcId" and sg.vpc_id != val:
                        match = False
                        break
                    elif key == "name" and sg.name != val:
                        match = False
                        break
                    elif key == "isDefault" and sg.is_default != bool(val):
                        match = False
                        break
                    elif key == "groupId" and sg.security_group_id != val:
                        match = False
                        break
                if not match:
                    continue
            sg_dict = sg.model_dump()
            # Include rules
            rules = []
            for rule in self.config.security_group_rules.values():
                if rule.security_group_id == sg.security_group_id:
                    rules.append(rule.model_dump())
            rules.sort(key=lambda x: x["rule_id"])
            sg_dict["rules"] = rules
            result.append(sg_dict)
        result.sort(key=lambda x: x["security_group_id"])
        return result

    def _authorize_rule(self, security_group_id: str, rules: list, is_egress: bool) -> dict:
        """Internal helper for authorizing ingress/egress rules."""
        sg = self._get_security_group(security_group_id)

        # Count existing rules of this direction
        existing_count = sum(
            1 for r in self.config.security_group_rules.values()
            if r.security_group_id == security_group_id and r.is_egress == is_egress
        )

        # G25: Check rule quota
        if existing_count + len(rules) > 60:
            raise ValueError(
                f"RulesPerSecurityGroupLimitExceeded: Maximum 60 {'outbound' if is_egress else 'inbound'} rules per security group"
            )

        # C6 fix: validate ALL rules before writing ANY
        validated_rules = []
        for rule_spec in rules:
            ip_protocol = rule_spec.get("ip_protocol", "tcp")
            from_port = rule_spec.get("from_port", 0)
            to_port = rule_spec.get("to_port", 65535)
            cidr_ipv4 = rule_spec.get("cidr_ipv4")
            referenced_sg_id = rule_spec.get("referenced_sg_id")
            description = rule_spec.get("description")

            # Validate protocol
            if ip_protocol not in ("tcp", "udp", "icmp", "-1"):
                raise ValueError(f"InvalidParameterValue: Invalid protocol '{ip_protocol}'")

            # Validate port range
            if not (0 <= from_port <= 65535 and 0 <= to_port <= 65535 and to_port >= from_port):
                raise ValueError(f"InvalidParameterValue: Invalid port range {from_port}-{to_port}")

            # Must specify one of cidr_ipv4 or referenced_sg_id
            if not cidr_ipv4 and not referenced_sg_id:
                raise ValueError(f"InvalidParameterValue: Each rule must specify either cidr_ipv4 or referenced_sg_id")

            if cidr_ipv4 and not re.match(r'^(\d+\.\d+\.\d+\.\d+)/(\d+)$', cidr_ipv4):
                raise ValueError(f"InvalidParameterValue: Invalid CIDR '{cidr_ipv4}'")

            # Validate referenced SG exists in same VPC
            if referenced_sg_id:
                ref_sg = self.config.security_groups.get(referenced_sg_id)
                if ref_sg is None:
                    raise ValueError(f"InvalidSecurityGroup.NotFound: Referenced security group '{referenced_sg_id}' not found")
                if ref_sg.vpc_id != sg.vpc_id:
                    raise ValueError(
                        f"InvalidParameterValue: Referenced security group '{referenced_sg_id}' is in a different VPC"
                    )

            validated_rules.append(rule_spec)

        # All validations passed — now write the rules atomically
        added_rules = []
        for rule_spec in validated_rules:
            ip_protocol = rule_spec.get("ip_protocol", "tcp")
            from_port = rule_spec.get("from_port", 0)
            to_port = rule_spec.get("to_port", 65535)
            cidr_ipv4 = rule_spec.get("cidr_ipv4")
            referenced_sg_id = rule_spec.get("referenced_sg_id")
            description = rule_spec.get("description")

            self.config.sgr_counter += 1
            rule_id = _hex_id("sgr", self.config.sgr_counter)
            rule = SecurityGroupRule(
                rule_id=rule_id,
                security_group_id=security_group_id,
                is_egress=is_egress,
                ip_protocol=ip_protocol,
                from_port=from_port,
                to_port=to_port,
                cidr_ipv4=cidr_ipv4,
                referenced_sg_id=referenced_sg_id,
                description=description,
            )
            self.config.security_group_rules[rule_id] = rule
            added_rules.append(rule.model_dump())

        self._tick()
        return {"message": "Rules added successfully", "rules": added_rules}

    def _revoke_rule(self, security_group_id: str, rules: list, is_egress: bool) -> dict:
        """Internal helper for revoking ingress/egress rules."""
        sg = self._get_security_group(security_group_id)

        # C6 fix: validate all rules exist before removing any
        to_remove_ids = []
        for rule_spec in rules:
            ip_protocol = rule_spec.get("ip_protocol", "tcp")
            from_port = rule_spec.get("from_port", 0)
            to_port = rule_spec.get("to_port", 65535)
            cidr_ipv4 = rule_spec.get("cidr_ipv4")
            referenced_sg_id = rule_spec.get("referenced_sg_id")

            # Find matching rules
            found = False
            for rid, r in self.config.security_group_rules.items():
                if r.security_group_id != security_group_id:
                    continue
                if r.is_egress != is_egress:
                    continue
                if r.ip_protocol != ip_protocol:
                    continue
                if r.from_port != from_port or r.to_port != to_port:
                    continue
                if r.cidr_ipv4 != cidr_ipv4:
                    continue
                if r.referenced_sg_id != referenced_sg_id:
                    continue
                to_remove_ids.append(rid)
                found = True

            if not found:
                raise ValueError(f"InvalidParameterValue: No matching rule found for revoke")

        # All validations passed — now remove the rules
        removed_rules = []
        for rid in to_remove_ids:
            removed_rules.append(self.config.security_group_rules[rid].model_dump())
            del self.config.security_group_rules[rid]

        self._tick()
        return {"message": "Rules removed successfully", "rules": removed_rules}

    @tool
    def authorize_security_group_ingress(self, security_group_id: str, rules: list) -> dict:
        """Adds inbound rules to a security group.

        Args:
            security_group_id: Target security group.
            rules: List of rule dicts.

        Returns:
            Confirmation with added rules.
        """
        return self._authorize_rule(security_group_id, rules, is_egress=False)

    @tool
    def authorize_security_group_egress(self, security_group_id: str, rules: list) -> dict:
        """Adds outbound rules to a security group.

        Args:
            security_group_id: Target security group.
            rules: List of rule dicts.

        Returns:
            Confirmation with added rules.
        """
        return self._authorize_rule(security_group_id, rules, is_egress=True)

    @tool
    def revoke_security_group_ingress(self, security_group_id: str, rules: list) -> dict:
        """Removes inbound rules from a security group.

        Args:
            security_group_id: Target security group.
            rules: List of rule dicts to match and remove.

        Returns:
            Confirmation with removed rules.
        """
        return self._revoke_rule(security_group_id, rules, is_egress=False)

    @tool
    def revoke_security_group_egress(self, security_group_id: str, rules: list) -> dict:
        """Removes outbound rules from a security group.

        Args:
            security_group_id: Target security group.
            rules: List of rule dicts to match and remove.

        Returns:
            Confirmation with removed rules.
        """
        return self._revoke_rule(security_group_id, rules, is_egress=True)

    @tool
    def create_key_pair(self, key_name: str) -> dict:
        """Creates an SSH key pair.

        Args:
            key_name: Name for the key pair, alphanumeric and hyphens only.

        Returns:
            Dict with private key, public key, and key pair object.
        """
        if not re.match(r'^[a-zA-Z0-9\-]+$', key_name):
            raise ValueError(f"InvalidParameterValue: Key name must contain only alphanumeric characters and hyphens")

        if key_name in self.config.key_pairs:
            raise ValueError(f"InvalidKeyPair.Duplicate: Key pair '{key_name}' already exists")

        self.config.keypair_counter += 1
        self._tick()
        now = self._now()

        # Generate deterministic RSA-like key material (simulated)
        # We generate a deterministic "private key" and "public key" for testing
        seed = f"rsa-key-{key_name}-{self.config.random_seed}"
        rng = random.Random(seed)
        # Generate a deterministic "key" representation
        key_id = hashlib.sha256(seed.encode()).hexdigest()[:32]
        # Use the key_id as the "key material"
        import base64
        key_bytes = key_id.encode()
        b64_key = base64.b64encode(key_bytes).decode()

        public_key = f"ssh-rsa {b64_key} simulated-key@{key_name}"
        fingerprint = _compute_fingerprint(public_key)

        kp = KeyPair(
            key_name=key_name,
            public_key=public_key,
            fingerprint=fingerprint,
            created_at=now,
        )
        self.config.key_pairs[key_name] = kp

        # Private key shown only once
        private_key = (
            f"-----BEGIN RSA PRIVATE KEY-----\n"
            f"{b64_key}\n"
            f"-----END RSA PRIVATE KEY-----\n"
        )

        self._tick()
        return {
            "key_pair": kp.model_dump(),
            "private_key": private_key,
        }

    @tool
    def import_key_pair(self, key_name: str, public_key_material: str) -> dict:
        """Imports an existing public key.

        Args:
            key_name: Name for the key pair.
            public_key_material: RSA public key in OpenSSH format.

        Returns:
            The imported KeyPair object.
        """
        if not re.match(r'^[a-zA-Z0-9\-]+$', key_name):
            raise ValueError(f"InvalidParameterValue: Key name must contain only alphanumeric characters and hyphens")

        if key_name in self.config.key_pairs:
            raise ValueError(f"InvalidKeyPair.Duplicate: Key pair '{key_name}' already exists")

        # Validate format (must start with ssh-rsa)
        if not public_key_material.strip().startswith("ssh-rsa "):
            raise ValueError(f"InvalidKeyPair.Format: Public key must be in OpenSSH format (starts with 'ssh-rsa ')")

        # Compute fingerprint
        try:
            fingerprint = _compute_fingerprint(public_key_material)
        except Exception as e:
            raise ValueError(f"InvalidKeyPair.Format: Could not compute fingerprint: {e}")

        self._tick()
        now = self._now()
        kp = KeyPair(
            key_name=key_name,
            public_key=public_key_material.strip(),
            fingerprint=fingerprint,
            created_at=now,
        )
        self.config.key_pairs[key_name] = kp

        self._tick()
        return kp.model_dump()

    @tool
    def describe_key_pairs(
        self,
        key_names: Optional[list] = None,
        filters: Optional[dict] = None,
    ) -> list:
        """Lists key pairs with optional filters.

        Args:
            key_names: Filter by key pair names.
            filters: Key-value filter pairs (e.g., keyName).

        Returns:
            List of KeyPair objects.
        """
        result = []
        for kp in self.config.key_pairs.values():
            if key_names is not None and kp.key_name not in key_names:
                continue
            if filters is not None:
                match = True
                for key, val in filters.items():
                    if key == "keyName" and kp.key_name != val:
                        match = False
                        break
                if not match:
                    continue
            result.append(kp.model_dump())
        result.sort(key=lambda x: x["key_name"])
        return result

    @tool
    def delete_key_pair(self, key_name: str) -> dict:
        """Deletes a key pair.

        Args:
            key_name: Key pair to delete.

        Returns:
            Confirmation dict.
        """
        self._get_key_pair(key_name)

        # G29: Check no running instances use this key
        instances_using = self._instances_using_key(key_name)
        if instances_using:
            raise ValueError(
                f"DependencyViolation: Cannot delete key pair '{key_name}' while "
                f"{len(instances_using)} instance(s) are using it"
            )

        del self.config.key_pairs[key_name]
        self._tick()
        return {"message": f"Successfully deleted key pair '{key_name}'"}

    @tool
    def run_instances(
        self,
        image_id: str,
        subnet_id: str,
        instance_type: str = "t2.micro",
        security_group_ids: Optional[list] = None,
        key_name: Optional[str] = None,
        min_count: int = 1,
        max_count: int = 1,
        disable_api_termination: bool = False,
        instance_initiated_shutdown_behavior: str = "stop",
        private_ip_address: Optional[str] = None,
        block_device_mappings: Optional[list] = None,
        name: Optional[str] = None,
    ) -> list:
        """Launches one or more EC2 instances.

        Args:
            image_id: AMI ID from reference table.
            subnet_id: Subnet to launch into.
            instance_type: Instance type from reference table.
            security_group_ids: List of security group IDs (max 5).
            key_name: Optional SSH key pair name.
            min_count: Minimum number of instances (1-10).
            max_count: Maximum number of instances (1-10).
            disable_api_termination: Enable termination protection.
            instance_initiated_shutdown_behavior: 'stop' or 'terminate'.
            private_ip_address: Specific primary IPv4 (must be from subnet range).
            block_device_mappings: Additional EBS volumes to attach at launch.
            name: Name tag for the instances.

        Returns:
            List of created Instance objects.
        """
        # Validate AMI
        ami = self.config.ami_images.get(image_id)
        if ami is None:
            raise ValueError(f"InvalidParameterValue: Image ID '{image_id}' not found")

        # Validate instance type
        itype = self.config.instance_types.get(instance_type)
        if itype is None:
            raise ValueError(f"InvalidParameterValue: Instance type '{instance_type}' not found")

        # Validate subnet
        subnet = self._get_subnet(subnet_id)
        if subnet.state != "available":
            raise ValueError(f"InvalidSubnetId.NotFound: Subnet '{subnet_id}' is not available")

        # Validate and resolve security groups
        if security_group_ids is None:
            # Use VPC default SG
            vpc = self._get_vpc(subnet.vpc_id)
            default_sgs = [sg for sg in self.config.security_groups.values()
                          if sg.vpc_id == subnet.vpc_id and sg.is_default]
            if default_sgs:
                security_group_ids = [default_sgs[0].security_group_id]
            else:
                security_group_ids = []
        else:
            # G26: Max 5 SGs
            if len(security_group_ids) > 5:
                raise ValueError(f"InvalidParameterValue: Maximum 5 security groups per instance")
            # Validate each SG exists and belongs to same VPC
            for sg_id in security_group_ids:
                sg = self.config.security_groups.get(sg_id)
                if sg is None:
                    raise ValueError(f"InvalidGroup.NotFound: Security group '{sg_id}' not found")
                if sg.vpc_id != subnet.vpc_id:
                    raise ValueError(
                        f"InvalidGroup.NotFound: Security group '{sg_id}' does not belong to VPC '{subnet.vpc_id}'"
                    )

        # Validate key if provided
        if key_name is not None and key_name not in self.config.key_pairs:
            raise ValueError(f"InvalidKeyPair.NotFound: Key pair '{key_name}' not found")

        # Validate min/max count
        if min_count < 1 or max_count < 1 or min_count > 10 or max_count > 10:
            raise ValueError(f"InvalidParameterValue: min_count and max_count must be between 1 and 10")
        if min_count > max_count:
            raise ValueError(f"InvalidParameterValue: min_count cannot exceed max_count")

        actual_count = max(min_count, max_count)  # simplified: launch max_count

        # Check instance quota (max 20 per region)
        vpc = self._get_vpc(subnet.vpc_id)
        instances_in_region = sum(
            1 for i in self.config.instances.values()
            if self.config.vpcs.get(i.vpc_id) and self.config.vpcs[i.vpc_id].region_name == vpc.region_name
            and i.state != "terminated"
        )
        if instances_in_region + actual_count > 20:
            raise ValueError(f"InstanceLimitExceeded: Cannot launch {actual_count} instances, would exceed limit of 20 in region")

        # G27: 5% chance of insufficient capacity (deterministic)
        rng = self._rng()
        if rng.random() < 0.05:
            raise ValueError(f"InsufficientInstanceCapacity: Insufficient capacity for instance type '{instance_type}' in availability zone")

        # Validate private IP if specified
        if private_ip_address is not None:
            # Check it's within subnet range
            net, broad, _ = _cidr_to_range(subnet.cidr_block)
            ip_int = _ip_to_int(private_ip_address)
            if ip_int < net + 4 or ip_int > broad - 1:
                raise ValueError(f"InvalidParameterValue: Private IP '{private_ip_address}' is not in subnet CIDR '{subnet.cidr_block}'")
            # Check it's not already in use
            used_ips = set(self.config.used_private_ips.get(subnet_id, []))
            if private_ip_address in used_ips:
                raise ValueError(f"InvalidParameterValue: Private IP '{private_ip_address}' is already in use")

        launched = []
        used_ips = set(self.config.used_private_ips.get(subnet_id, []))

        for _ in range(actual_count):
            self.config.instance_counter += 1
            instance_id = _hex_id("i", self.config.instance_counter)
            self._tick()
            now = self._now()

            # Assign private IP
            if private_ip_address is not None:
                priv_ip = private_ip_address
            else:
                priv_ip = _next_available_ip(subnet.cidr_block, used_ips)
                if priv_ip is None:
                    raise ValueError(f"InsufficientFreeAddresses: No available IP addresses in subnet '{subnet_id}'")

            used_ips.add(priv_ip)

            # Assign public IP if subnet maps it
            pub_ip = self._assign_public_ip(subnet)

            inst = Instance(
                instance_id=instance_id,
                name=name,
                instance_type=instance_type,
                image_id=image_id,
                state="pending",
                vpc_id=subnet.vpc_id,
                subnet_id=subnet_id,
                security_group_ids=list(security_group_ids),
                key_name=key_name,
                private_ip_address=priv_ip,
                public_ip_address=pub_ip,
                availability_zone=subnet.availability_zone,
                root_device_type="ebs",
                disable_api_termination=disable_api_termination,
                instance_initiated_shutdown_behavior=instance_initiated_shutdown_behavior,
                launch_time=now,
            )
            self.config.instances[instance_id] = inst

            # Auto-transition to running
            inst.state = "running"

            # Create root volume (8 GiB gp2)
            self.config.volume_counter += 1
            vol_id = _hex_id("vol", self.config.volume_counter)
            root_vol = Volume(
                volume_id=vol_id,
                name=f"root-{instance_id}",
                size_gb=8,
                volume_type="gp2",
                availability_zone=subnet.availability_zone,
                state="creating",
                encrypted=False,
                delete_on_termination=True,
                created_at=now,
            )
            self.config.volumes[vol_id] = root_vol
            root_vol.state = "available"

            # Attach root volume
            self.config.attachment_counter += 1
            att_id = _hex_id("att", self.config.attachment_counter)
            attachment = VolumeAttachment(
                attachment_id=att_id,
                volume_id=vol_id,
                instance_id=instance_id,
                device="/dev/sda1",
                state="attached",
                attach_time=now,
                delete_on_termination=True,
            )
            self.config.volume_attachments[att_id] = attachment
            root_vol.state = "in-use"

            # Handle block_device_mappings for additional volumes
            if block_device_mappings:
                for bdm in block_device_mappings:
                    bdm_size = bdm.get("size_gb", 8)
                    bdm_device = bdm.get("device", "/dev/sdf")
                    bdm_delete = bdm.get("delete_on_termination", False)
                    bdm_type = bdm.get("volume_type", "gp2")

                    self.config.volume_counter += 1
                    extra_vol_id = _hex_id("vol", self.config.volume_counter)
                    extra_vol = Volume(
                        volume_id=extra_vol_id,
                        name=f"data-{instance_id}",
                        size_gb=bdm_size,
                        volume_type=bdm_type,
                        availability_zone=subnet.availability_zone,
                        state="creating",
                        encrypted=False,
                        delete_on_termination=bdm_delete,
                        created_at=now,
                    )
                    self.config.volumes[extra_vol_id] = extra_vol
                    extra_vol.state = "available"

                    # Attach additional volume
                    self.config.attachment_counter += 1
                    att_id2 = _hex_id("att", self.config.attachment_counter)
                    att2 = VolumeAttachment(
                        attachment_id=att_id2,
                        volume_id=extra_vol_id,
                        instance_id=instance_id,
                        device=bdm_device,
                        state="attached",
                        attach_time=now,
                        delete_on_termination=bdm_delete,
                    )
                    self.config.volume_attachments[att_id2] = att2
                    extra_vol.state = "in-use"

            launched.append(inst.model_dump())

        # Update used IPs tracking
        self.config.used_private_ips[subnet_id] = list(used_ips)

        self._tick()
        return launched

    @tool
    def stop_instances(self, instance_ids: list, force: bool = False) -> list:
        """Stops one or more running instances.

        Args:
            instance_ids: Instances to stop.
            force: Force stop, skip OS shutdown.

        Returns:
            List of updated Instance objects.
        """
        results = []
        for iid in instance_ids:
            inst = self._get_instance(iid)

            # G18: Must be running
            if inst.state != "running":
                raise ValueError(f"IncorrectInstanceState: Instance '{iid}' is in '{inst.state}' state (must be 'running')")

            # Transition: running -> stopping -> stopped
            inst.state = "stopping"
            self._tick()
            inst.state = "stopped"
            results.append(inst.model_dump())

        self._tick()
        return results

    @tool
    def start_instances(self, instance_ids: list) -> list:
        """Starts one or more stopped instances.

        Args:
            instance_ids: Instances to start.

        Returns:
            List of updated Instance objects.
        """
        results = []
        for iid in instance_ids:
            inst = self._get_instance(iid)

            # G19: Must be stopped
            if inst.state != "stopped":
                raise ValueError(f"IncorrectInstanceState: Instance '{iid}' is in '{inst.state}' state (must be 'stopped')")

            # G22: Public IP changes on start (if auto-assigned)
            subnet = self.config.subnets.get(inst.subnet_id)
            if subnet and subnet.map_public_ip_on_launch:
                inst.public_ip_address = self._assign_public_ip(subnet)

            # Transition: stopped -> pending -> running
            inst.state = "pending"
            self._tick()
            inst.state = "running"
            results.append(inst.model_dump())

        self._tick()
        return results

    @tool
    def terminate_instances(self, instance_ids: list) -> list:
        """Terminates one or more instances.

        Args:
            instance_ids: Instances to terminate.

        Returns:
            List of updated Instance objects.
        """
        results = []
        for iid in instance_ids:
            inst = self._get_instance(iid)

            # G20: Check termination protection
            if inst.disable_api_termination:
                raise ValueError(f"OperationNotPermitted: Instance '{iid}' has termination protection enabled")

            # Check state
            if inst.state == "terminated":
                raise ValueError(f"IncorrectInstanceState: Instance '{iid}' is already terminated")
            if inst.state not in ("running", "stopped", "stopping"):
                raise ValueError(f"IncorrectInstanceState: Instance '{iid}' is in '{inst.state}' state (must be 'running' or 'stopped')")

            # G21: Handle root and attached volumes
            attachments_to_remove = []
            for att in list(self.config.volume_attachments.values()):
                if att.instance_id == iid:
                    vol = self.config.volumes.get(att.volume_id)
                    if vol:
                        if att.delete_on_termination:
                            # Delete the volume
                            vol.state = "deleting"
                            self._tick()
                            vol.state = "deleted"
                            del self.config.volumes[att.volume_id]
                        else:
                            # Detach but don't delete
                            vol.state = "available"
                    attachments_to_remove.append(att.attachment_id)

            for aid in attachments_to_remove:
                del self.config.volume_attachments[aid]

            # Transition
            inst.state = "shutting-down"
            self._tick()
            inst.state = "terminated"
            results.append(inst.model_dump())

        self._tick()
        return results

    @tool
    def describe_instances(
        self,
        instance_ids: Optional[list] = None,
        filters: Optional[dict] = None,
    ) -> list:
        """Lists instances with optional filters.

        Args:
            instance_ids: Filter by instance IDs.
            filters: Key-value filter pairs (e.g., state, vpcId, subnetId, instanceType).

        Returns:
            List of Instance objects.
        """
        result = []
        for inst in self.config.instances.values():
            if instance_ids is not None and inst.instance_id not in instance_ids:
                continue
            if filters is not None:
                match = True
                for key, val in filters.items():
                    if key == "state" and inst.state != val:
                        match = False
                        break
                    elif key == "vpcId" and inst.vpc_id != val:
                        match = False
                        break
                    elif key == "subnetId" and inst.subnet_id != val:
                        match = False
                        break
                    elif key == "instanceType" and inst.instance_type != val:
                        match = False
                        break
                    elif key == "instanceId" and inst.instance_id != val:
                        match = False
                        break
                if not match:
                    continue
            result.append(inst.model_dump())
        result.sort(key=lambda x: x["instance_id"])
        return result

    @tool
    def create_volume(
        self,
        availability_zone: str,
        size_gb: Optional[int] = None,
        volume_type: str = "gp2",
        iops: Optional[int] = None,
        throughput: Optional[int] = None,
        snapshot_id: Optional[str] = None,
        encrypted: bool = False,
        name: Optional[str] = None,
    ) -> dict:
        """Creates an EBS volume.

        Args:
            availability_zone: AZ for the volume.
            size_gb: Size in GiB.
            volume_type: Performance type.
            iops: Provisioned IOPS.
            throughput: Throughput in MiB/s (gp3 only).
            snapshot_id: Source snapshot to create from.
            encrypted: Enable encryption.
            name: Name tag.

        Returns:
            The created Volume object.
        """
        # Validate AZ
        az = self.config.availability_zones.get(availability_zone)
        if az is None:
            raise ValueError(f"InvalidParameterValue: Availability zone '{availability_zone}' not found")

        # G28: If creating from snapshot, use snapshot's size as default
        if snapshot_id is not None:
            snap = self._get_snapshot(snapshot_id)
            if snap.state != "completed":
                raise ValueError(f"InvalidSnapshot.NotFound: Snapshot '{snapshot_id}' is in '{snap.state}' state")
            encrypted = encrypted or snap.encrypted
            if size_gb is None:
                size_gb = snap.size_gb
        if size_gb is None:
            size_gb = 8

        # Validate volume type parameters
        self._validate_volume_type_params(volume_type, size_gb, iops, throughput)

        # Create volume
        self.config.volume_counter += 1
        vol_id = _hex_id("vol", self.config.volume_counter)
        self._tick()
        now = self._now()

        # Set default IOPS for io1/io2 if not specified
        if volume_type in ("io1", "io2") and iops is None:
            iops = max(100, min(size_gb * 50, 64000 if volume_type == "io1" else 256000))

        vol = Volume(
            volume_id=vol_id,
            name=name,
            size_gb=size_gb,
            volume_type=volume_type,
            iops=iops,
            throughput=throughput,
            availability_zone=availability_zone,
            state="creating",
            encrypted=encrypted,
            snapshot_id=snapshot_id,
            multi_attach_enabled=(volume_type in ("io1", "io2")),
            created_at=now,
        )
        self.config.volumes[vol_id] = vol

        # Auto-transition to available
        vol.state = "available"

        self._tick()
        return vol.model_dump()

    @tool
    def delete_volume(self, volume_id: str) -> dict:
        """Deletes a volume.

        Args:
            volume_id: Volume to delete.

        Returns:
            Confirmation dict.
        """
        vol = self._get_volume(volume_id)

        # G14: Cannot delete if in-use
        if vol.state == "in-use":
            raise ValueError(f"DependencyViolation: Cannot delete volume '{volume_id}' while it is attached to an instance")

        if vol.state == "deleting" or vol.state == "deleted":
            raise ValueError(f"InvalidVolume.NotFound: Volume '{volume_id}' is already being deleted")

        # G16: Transition any pending snapshots of this volume to error
        for snap in list(self.config.snapshots.values()):
            if snap.volume_id == volume_id and snap.state == "pending":
                snap.state = "error"
                snap.completed_time = self._now()

        # Transition states
        vol.state = "deleting"
        self._tick()
        vol.state = "deleted"
        del self.config.volumes[volume_id]

        self._tick()
        return {"message": f"Successfully deleted volume '{volume_id}'"}

    @tool
    def attach_volume(
        self,
        volume_id: str,
        instance_id: str,
        device: str = "/dev/sdf",
    ) -> dict:
        """Attaches a volume to an instance.

        Args:
            volume_id: Volume to attach.
            instance_id: Instance to attach to.
            device: Block device name.

        Returns:
            The created VolumeAttachment object.
        """
        vol = self._get_volume(volume_id)
        inst = self._get_instance(instance_id)

        # G9: AZ must match
        if vol.availability_zone != inst.availability_zone:
            raise ValueError(
                f"InvalidParameterValue: Volume is in AZ '{vol.availability_zone}' "
                f"but instance is in AZ '{inst.availability_zone}'"
            )

        # G10: Volume must be available
        if vol.state != "available":
            raise ValueError(f"IncorrectVolumeState: Volume '{volume_id}' is in '{vol.state}' state (must be 'available')")

        # G12: Instance must be running or stopped
        if inst.state not in ("running", "stopped"):
            raise ValueError(f"IncorrectInstanceState: Instance '{instance_id}' is in '{inst.state}' state (must be 'running' or 'stopped')")

        # G11: Check if volume is already attached
        existing_attachments = [
            att for att in self.config.volume_attachments.values()
            if att.volume_id == volume_id and att.state in ("attaching", "attached")
        ]
        if existing_attachments and not vol.multi_attach_enabled:
            raise ValueError(f"VolumeInUse: Volume '{volume_id}' is already attached to another instance")

        # Check device name not already in use on this instance
        instance_devices = {
            att.device for att in self.config.volume_attachments.values()
            if att.instance_id == instance_id and att.state in ("attaching", "attached")
        }
        if device in instance_devices:
            raise ValueError(f"InvalidParameterValue: Device '{device}' is already in use on instance '{instance_id}'")

        # Create attachment
        self.config.attachment_counter += 1
        att_id = _hex_id("att", self.config.attachment_counter)
        self._tick()
        now = self._now()

        vol.state = "attaching"
        attachment = VolumeAttachment(
            attachment_id=att_id,
            volume_id=volume_id,
            instance_id=instance_id,
            device=device,
            state="attaching",
            attach_time=now,
            delete_on_termination=False,
        )
        self.config.volume_attachments[att_id] = attachment

        # Complete transition
        vol.state = "in-use"
        attachment.state = "attached"

        self._tick()
        return attachment.model_dump()

    @tool
    def detach_volume(
        self,
        volume_id: str,
        instance_id: Optional[str] = None,
        force: bool = False,
    ) -> dict:
        """Detaches a volume from an instance.

        Args:
            volume_id: Volume to detach.
            instance_id: Specific instance (for multi-attach volumes).
            force: Force detachment.

        Returns:
            The updated VolumeAttachment object (detached state).
        """
        vol = self._get_volume(volume_id)

        # Find matching attachment
        attachments = [
            att for att in self.config.volume_attachments.values()
            if att.volume_id == volume_id
        ]

        if instance_id:
            attachments = [a for a in attachments if a.instance_id == instance_id]

        if not attachments:
            raise ValueError(f"VolumeNotAttached: Volume '{volume_id}' is not attached")

        attachment = attachments[0]  # Use first matching attachment

        # Transition
        vol.state = "detaching"
        attachment.state = "detaching"
        self._tick()

        vol.state = "available"
        attachment.state = "detached"

        # Remove the attachment record
        del self.config.volume_attachments[attachment.attachment_id]

        self._tick()
        return attachment.model_dump()

    @tool
    def describe_volumes(
        self,
        volume_ids: Optional[list] = None,
        filters: Optional[dict] = None,
    ) -> list:
        """Lists volumes with optional filters.

        Args:
            volume_ids: Filter by volume IDs.
            filters: Key-value filter pairs (e.g., state, availabilityZone, instanceId).

        Returns:
            List of Volume objects.
        """
        result = []
        for vol in self.config.volumes.values():
            if volume_ids is not None and vol.volume_id not in volume_ids:
                continue
            if filters is not None:
                match = True
                for key, val in filters.items():
                    if key == "state" and vol.state != val:
                        match = False
                        break
                    elif key == "availabilityZone" and vol.availability_zone != val:
                        match = False
                        break
                    elif key == "volumeId" and vol.volume_id != val:
                        match = False
                        break
                    elif key == "instanceId":
                        # Check if volume is attached to this instance
                        attached = any(
                            att.volume_id == vol.volume_id and att.instance_id == val
                            for att in self.config.volume_attachments.values()
                        )
                        if not attached:
                            match = False
                            break
                if not match:
                    continue
            result.append(vol.model_dump())
        result.sort(key=lambda x: x["volume_id"])
        return result

    @tool
    def create_snapshot(
        self,
        volume_id: str,
        description: Optional[str] = None,
        name: Optional[str] = None,
    ) -> dict:
        """Creates a snapshot of a volume.

        Args:
            volume_id: Source volume.
            description: Snapshot description.
            name: Name tag.

        Returns:
            The created Snapshot object (stays in 'pending' state).
        """
        vol = self._get_volume(volume_id)

        # G17: Check concurrent snapshot limit (max 5 pending per volume)
        pending_snapshots = sum(
            1 for snap in self.config.snapshots.values()
            if snap.volume_id == volume_id and snap.state == "pending"
        )
        if pending_snapshots >= 5:
            raise ValueError(
                f"ConcurrentSnapshotLimitExceeded: Volume '{volume_id}' already has {pending_snapshots} pending snapshots"
            )

        # G15: Snapshots allowed even if volume is in-use

        self.config.snapshot_counter += 1
        snap_id = _hex_id("snap", self.config.snapshot_counter)
        self._tick()
        now = self._now()

        snap = Snapshot(
            snapshot_id=snap_id,
            name=name,
            volume_id=volume_id,
            size_gb=vol.size_gb,
            state="pending",
            description=description,
            encrypted=vol.encrypted,
            start_time=now,
            completed_time=None,
        )
        self.config.snapshots[snap_id] = snap

        # Do NOT auto-complete — snapshot stays in 'pending' state so that
        # G16 (error on volume delete) and G17 (concurrent limit) work.
        # The user can call complete_snapshot to transition it to 'completed'.

        self._tick()
        return snap.model_dump()

    @tool
    def complete_snapshot(self, snapshot_id: str) -> dict:
        """Transitions a pending snapshot to 'completed' state.

        Args:
            snapshot_id: Snapshot to complete.

        Returns:
            The completed Snapshot object.
        """
        snap = self._get_snapshot(snapshot_id)
        if snap.state != "pending":
            raise ValueError(f"IncorrectSnapshotState: Snapshot '{snapshot_id}' is in '{snap.state}' state (must be 'pending')")
        snap.state = "completed"
        snap.completed_time = self._now()
        self._tick()
        return snap.model_dump()

    @tool
    def delete_snapshot(self, snapshot_id: str) -> dict:
        """Deletes a snapshot.

        Args:
            snapshot_id: Snapshot to delete.

        Returns:
            Confirmation dict.
        """
        snap = self._get_snapshot(snapshot_id)

        del self.config.snapshots[snapshot_id]
        self._tick()
        return {"message": f"Successfully deleted snapshot '{snapshot_id}'"}

    @tool
    def describe_snapshots(
        self,
        snapshot_ids: Optional[list] = None,
        filters: Optional[dict] = None,
    ) -> list:
        """Lists snapshots with optional filters.

        Args:
            snapshot_ids: Filter by snapshot IDs.
            filters: Key-value filter pairs (e.g., volumeId, state).

        Returns:
            List of Snapshot objects.
        """
        result = []
        for snap in self.config.snapshots.values():
            if snapshot_ids is not None and snap.snapshot_id not in snapshot_ids:
                continue
            if filters is not None:
                match = True
                for key, val in filters.items():
                    if key == "state" and snap.state != val:
                        match = False
                        break
                    elif key == "volumeId" and snap.volume_id != val:
                        match = False
                        break
                    elif key == "snapshotId" and snap.snapshot_id != val:
                        match = False
                        break
                if not match:
                    continue
            result.append(snap.model_dump())
        result.sort(key=lambda x: x["snapshot_id"])
        return result

    @tool
    def modify_instance_attribute(
        self,
        instance_id: str,
        attribute: str,
        value: dict,
    ) -> dict:
        """Modifies an attribute of an instance.

        Args:
            instance_id: The instance to modify.
            attribute: The attribute to modify ('disableApiTermination',
                       'instanceInitiatedShutdownBehavior', 'securityGroups').
            value: The new value as a dict with the appropriate key.
                   For 'disableApiTermination': {"value": True/False}.
                   For 'instanceInitiatedShutdownBehavior': {"value": "stop"|"terminate"}.
                   For 'securityGroups': {"groupIds": ["sg-xxx", ...]}.

        Returns:
            The updated Instance object.
        """
        inst = self._get_instance(instance_id)

        if attribute == "disableApiTermination":
            val = value.get("value")
            if val is None:
                raise ValueError("InvalidParameterValue: 'value' key required")
            inst.disable_api_termination = bool(val)

        elif attribute == "instanceInitiatedShutdownBehavior":
            val = value.get("value")
            if val not in ("stop", "terminate"):
                raise ValueError("InvalidParameterValue: Must be 'stop' or 'terminate'")
            inst.instance_initiated_shutdown_behavior = val

        elif attribute == "securityGroups":
            group_ids = value.get("groupIds", [])
            if len(group_ids) > 5:
                raise ValueError("InvalidParameterValue: Maximum 5 security groups per instance")
            # Validate each SG exists and belongs to same VPC
            for sg_id in group_ids:
                sg = self.config.security_groups.get(sg_id)
                if sg is None:
                    raise ValueError(f"InvalidGroup.NotFound: Security group '{sg_id}' not found")
                if sg.vpc_id != inst.vpc_id:
                    raise ValueError(
                        f"InvalidGroup.NotFound: Security group '{sg_id}' does not belong "
                        f"to VPC '{inst.vpc_id}'"
                    )
            inst.security_group_ids = list(group_ids)

        else:
            raise ValueError(f"InvalidParameterValue: Unknown attribute '{attribute}'")

        self._tick()
        return inst.model_dump()

    @tool
    def create_tags(self, resources: list, tags: dict) -> dict:
        """Adds or overwrites tags on resources.

        Args:
            resources: List of resource IDs (mixed types allowed).
            tags: Key-value pairs to set.

        Returns:
            Confirmation dict.
        """
        # Validate all resources exist
        for resource_id in resources:
            if not self._resource_exists(resource_id):
                raise ValueError(f"InvalidResource.NotFound: Resource '{resource_id}' not found")

        for resource_id in resources:
            rtype = self._resource_type_from_id(resource_id)
            if rtype is None:
                continue

            # G32: Check tag limit per resource
            current_count = self._count_tags_for_resource(rtype, resource_id)
            new_keys = [k for k in tags.keys() if k not in self._tags_for_resource(rtype, resource_id)]
            if current_count + len(new_keys) > 50:
                raise ValueError(
                    f"TagLimitExceeded: Resource '{resource_id}' would exceed the maximum of 50 tags"
                )

            # Apply tags
            for key, value in tags.items():
                if len(key) > 128:
                    raise ValueError(f"InvalidParameterValue: Tag key '{key}' exceeds 128 characters")
                if len(value) > 256:
                    raise ValueError(f"InvalidParameterValue: Tag value exceeds 256 characters")
                self._tag_resource(rtype, resource_id, key, value)

        self._tick()
        return {"message": f"Tags applied to {len(resources)} resource(s)"}

    @tool
    def delete_tags(self, resources: list, keys: list) -> dict:
        """Deletes tags from resources.

        Args:
            resources: List of resource IDs.
            keys: Tag keys to delete.

        Returns:
            Confirmation dict.
        """
        for resource_id in resources:
            if not self._resource_exists(resource_id):
                raise ValueError(f"InvalidResource.NotFound: Resource '{resource_id}' not found")

            rtype = self._resource_type_from_id(resource_id)
            if rtype is None:
                continue

            for key in keys:
                self._delete_tag(rtype, resource_id, key)

        self._tick()
        return {"message": f"Tags deleted from {len(resources)} resource(s)"}

    @tool
    def describe_tags(self, filters: Optional[dict] = None) -> list:
        """Lists tags with optional filters.

        Args:
            filters: Key-value filter pairs (e.g., resourceId, key, value).

        Returns:
            List of Tag objects.
        """
        result = []
        for tag in self.config.tags:
            if filters is not None:
                match = True
                for key, val in filters.items():
                    if key == "resourceId" and tag.resource_id != val:
                        match = False
                        break
                    elif key == "key" and tag.key != val:
                        match = False
                        break
                    elif key == "value" and tag.value != val:
                        match = False
                        break
                    elif key == "resourceType" and tag.resource_type != val:
                        match = False
                        break
                if not match:
                    continue
            result.append(tag.model_dump())
        result.sort(key=lambda x: (x["resource_type"], x["resource_id"], x["key"]))
        return result


TOOL_CLASS = CloudInfrastructure
