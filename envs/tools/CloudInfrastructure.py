
import json
import re
import hashlib
import uuid
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field, field_validator, model_validator
from src.utils.decorator import tool

# ============================================================
# Database Schema
# ============================================================

class Region(BaseModel):
    """An AWS region where resources can be created."""
    region_name: str = Field(..., description="AWS-style region code (e.g., us-east-1)")
    display_name: str = Field(..., description="Human-readable name")
    is_active: bool = Field(default=True, description="Whether new resources can be created here")


class AvailabilityZone(BaseModel):
    """An availability zone within a region."""
    zone_id: str = Field(..., description="AZ identifier (e.g., us-east-1a)")
    region_name: str = Field(..., description="Parent region")
    is_active: bool = Field(default=True, description="Whether new resources can use this AZ")


class Vpc(BaseModel):
    """A Virtual Private Cloud."""
    vpc_id: str = Field(..., description="Unique identifier (vpc-xxxxxxxx)")
    name: str = Field(default="", description="User-assigned name tag")
    cidr_block: str = Field(..., description="Primary IPv4 CIDR block")
    region_name: str = Field(..., description="Region this VPC lives in")
    state: str = Field(default="pending", description="pending or available")
    instance_tenancy: str = Field(default="default", description="default or dedicated")
    is_default: bool = Field(default=False, description="Whether this is the region default VPC")
    enable_dns_support: bool = Field(default=True, description="DNS resolution enabled")
    enable_dns_hostnames: bool = Field(default=False, description="DNS hostnames assigned")
    created_at: str = Field(..., description="Creation timestamp")


class Subnet(BaseModel):
    """A subnet within a VPC."""
    subnet_id: str = Field(..., description="Unique identifier (subnet-xxxxxxxx)")
    name: str = Field(default="", description="User-assigned name tag")
    vpc_id: str = Field(..., description="Parent VPC")
    cidr_block: str = Field(..., description="IP range for this subnet")
    availability_zone: str = Field(..., description="AZ where this subnet lives")
    map_public_ip_on_launch: bool = Field(default=False, description="Auto-assign public IP to instances")
    available_ip_count: int = Field(default=0, ge=0, description="Number of usable IPs")
    state: str = Field(default="pending", description="pending or available")
    created_at: str = Field(..., description="Creation timestamp")


class SecurityGroup(BaseModel):
    """A security group for controlling traffic."""
    security_group_id: str = Field(..., description="Unique identifier (sg-xxxxxxxx)")
    name: str = Field(..., description="Security group name (unique within VPC)")
    description: str = Field(..., description="Human-readable description")
    vpc_id: str = Field(..., description="VPC this SG belongs to")
    is_default: bool = Field(default=False, description="Whether this is the VPC default SG")
    created_at: str = Field(..., description="Creation timestamp")


class SecurityGroupRule(BaseModel):
    """A rule within a security group."""
    rule_id: str = Field(..., description="Unique identifier (sgr-xxxxxxxx)")
    security_group_id: str = Field(..., description="Parent SG")
    is_egress: bool = Field(..., description="false=inbound, true=outbound")
    ip_protocol: str = Field(..., description="tcp, udp, icmp, -1")
    from_port: int = Field(..., ge=0, description="Start of port range")
    to_port: int = Field(..., ge=0, description="End of port range")
    cidr_ipv4: Optional[str] = Field(default=None, description="Source/dest CIDR (nullable)")
    referenced_sg_id: Optional[str] = Field(default=None, description="Source/dest SG reference (nullable)")
    description: str = Field(default="", description="Rule description")


class KeyPair(BaseModel):
    """An SSH key pair."""
    key_name: str = Field(..., description="Key pair name (unique per region)")
    public_key: str = Field(..., description="SSH RSA public key")
    fingerprint: str = Field(..., description="MD5 hash fingerprint")
    created_at: str = Field(..., description="Creation timestamp")


class Instance(BaseModel):
    """An EC2 virtual machine."""
    instance_id: str = Field(..., description="Unique identifier (i-xxxxxxxx)")
    name: str = Field(default="", description="User-assigned name tag")
    instance_type: str = Field(..., description="Hardware specification")
    image_id: str = Field(..., description="Machine image ID")
    state: str = Field(default="pending", description="Lifecycle state")
    vpc_id: str = Field(..., description="VPC this instance belongs to")
    subnet_id: str = Field(..., description="Subnet for primary ENI")
    security_group_ids: List[str] = Field(default_factory=list, description="SGs applied at launch (max 5)")
    key_name: Optional[str] = Field(default=None, description="SSH key pair name (nullable)")
    private_ip_address: str = Field(..., description="Primary private IPv4")
    public_ip_address: Optional[str] = Field(default=None, description="Public IPv4 (nullable)")
    availability_zone: str = Field(..., description="AZ where the instance runs")
    root_device_type: str = Field(default="ebs", description="Always ebs")
    disable_api_termination: bool = Field(default=False, description="Termination protection")
    instance_initiated_shutdown_behavior: str = Field(default="stop", description="stop or terminate")
    launch_time: str = Field(..., description="Launch timestamp")


class Volume(BaseModel):
    """An EBS block storage volume."""
    volume_id: str = Field(..., description="Unique identifier (vol-xxxxxxxx)")
    name: str = Field(default="", description="User-assigned name tag")
    size_gb: int = Field(..., ge=1, description="Size in GiB")
    volume_type: str = Field(..., description="gp2, gp3, io1, io2, st1, sc1")
    iops: int = Field(default=0, ge=0, description="Provisioned IOPS")
    throughput: int = Field(default=0, ge=0, description="MiB/s throughput (gp3 only)")
    availability_zone: str = Field(..., description="AZ where volume resides")
    state: str = Field(default="creating", description="creating, available, in-use, deleting, deleted, error")
    encrypted: bool = Field(default=False, description="Encryption status")
    snapshot_id: Optional[str] = Field(default=None, description="Source snapshot (nullable)")
    multi_attach_enabled: bool = Field(default=False, description="Allow attach to multiple instances")
    delete_on_termination: bool = Field(default=False, description="Auto-delete with instance")
    created_at: str = Field(..., description="Creation timestamp")


class VolumeAttachment(BaseModel):
    """An attachment of a volume to an instance."""
    attachment_id: str = Field(..., description="Unique identifier")
    volume_id: str = Field(..., description="The volume")
    instance_id: str = Field(..., description="The instance")
    device: str = Field(..., description="Block device name (e.g., /dev/sdf)")
    state: str = Field(default="attaching", description="attaching, attached, detaching, detached")
    attach_time: str = Field(..., description="When attachment was initiated")
    delete_on_termination: bool = Field(default=False, description="Whether to delete volume with instance")


class Snapshot(BaseModel):
    """A point-in-time snapshot of an EBS volume."""
    snapshot_id: str = Field(..., description="Unique identifier (snap-xxxxxxxx)")
    name: str = Field(default="", description="User-assigned name tag")
    volume_id: str = Field(..., description="Source volume")
    size_gb: int = Field(..., ge=0, description="Size of source volume at snapshot time")
    state: str = Field(default="pending", description="pending, completed, error")
    description: str = Field(default="", description="User-provided description")
    encrypted: bool = Field(default=False, description="Encryption status")
    start_time: str = Field(..., description="When snapshot was initiated")
    completed_time: Optional[str] = Field(default=None, description="When snapshot completed (nullable)")


class Tag(BaseModel):
    """A key-value tag attached to a resource."""
    resource_type: str = Field(..., description="Type of tagged resource")
    resource_id: str = Field(..., description="ID of the tagged resource")
    key: str = Field(..., max_length=128, description="Tag key (max 128 chars)")
    value: str = Field(..., max_length=256, description="Tag value (max 256 chars)")


class CloudInfrastructureScenario(BaseModel):
    """Top-level scenario model holding the full cloud infrastructure state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as an ISO-8601 string")
    
    # Reference data
    regions: Dict[str, Region] = Field(default={
        "us-east-1": Region(region_name="us-east-1", display_name="US East (N. Virginia)", is_active=True),
        "us-west-2": Region(region_name="us-west-2", display_name="US West (Oregon)", is_active=True),
        "eu-west-1": Region(region_name="eu-west-1", display_name="EU (Ireland)", is_active=True),
    }, description="Available regions")
    
    availability_zones: Dict[str, AvailabilityZone] = Field(default={
        "us-east-1a": AvailabilityZone(zone_id="us-east-1a", region_name="us-east-1", is_active=True),
        "us-east-1b": AvailabilityZone(zone_id="us-east-1b", region_name="us-east-1", is_active=True),
        "us-east-1c": AvailabilityZone(zone_id="us-east-1c", region_name="us-east-1", is_active=True),
        "us-west-2a": AvailabilityZone(zone_id="us-west-2a", region_name="us-west-2", is_active=True),
        "us-west-2b": AvailabilityZone(zone_id="us-west-2b", region_name="us-west-2", is_active=True),
        "eu-west-1a": AvailabilityZone(zone_id="eu-west-1a", region_name="eu-west-1", is_active=True),
        "eu-west-1b": AvailabilityZone(zone_id="eu-west-1b", region_name="eu-west-1", is_active=True),
        "eu-west-1c": AvailabilityZone(zone_id="eu-west-1c", region_name="eu-west-1", is_active=True),
    }, description="Available availability zones")
    
    # Instance types reference
    # max_volumes represents the total allowed volumes (including root).
    # t2.micro: root + 1 extra = 2 total; m5.large: root + 3 extra = 4 total.
    instance_types: Dict[str, Dict[str, Any]] = Field(default={
        "t2.micro": {"vcpus": 1, "memory_gb": 1, "max_volumes": 2, "description": "Burstable, 1 vCPU, 1 GiB RAM"},
        "t2.small": {"vcpus": 1, "memory_gb": 2, "max_volumes": 2, "description": "Burstable, 1 vCPU, 2 GiB RAM"},
        "t2.medium": {"vcpus": 2, "memory_gb": 4, "max_volumes": 2, "description": "Burstable, 2 vCPU, 4 GiB RAM"},
        "t2.large": {"vcpus": 2, "memory_gb": 8, "max_volumes": 2, "description": "Burstable, 2 vCPU, 8 GiB RAM"},
        "m5.large": {"vcpus": 2, "memory_gb": 8, "max_volumes": 4, "description": "General purpose, 2 vCPU, 8 GiB RAM"},
        "m5.xlarge": {"vcpus": 4, "memory_gb": 16, "max_volumes": 4, "description": "General purpose, 4 vCPU, 16 GiB RAM"},
    }, description="Reference instance type specifications")
    
    # Resources
    vpcs: Dict[str, Vpc] = Field(default={}, description="VPCs keyed by vpc_id")
    subnets: Dict[str, Subnet] = Field(default={}, description="Subnets keyed by subnet_id")
    security_groups: Dict[str, SecurityGroup] = Field(default={}, description="Security groups keyed by sg_id")
    security_group_rules: Dict[str, SecurityGroupRule] = Field(default={}, description="Security group rules keyed by rule_id")
    key_pairs: Dict[str, KeyPair] = Field(default={}, description="Key pairs keyed by key_name")
    instances: Dict[str, Instance] = Field(default={}, description="EC2 instances keyed by instance_id")
    volumes: Dict[str, Volume] = Field(default={}, description="EBS volumes keyed by volume_id")
    volume_attachments: Dict[str, VolumeAttachment] = Field(default={}, description="Volume attachments keyed by attachment_id")
    snapshots: Dict[str, Snapshot] = Field(default={}, description="Snapshots keyed by snapshot_id")
    tags: List[Tag] = Field(default_factory=list, description="All resource tags")
    
    # Counters for generating IDs — stored INSIDE the config for single-source-of-truth
    vpc_counter: int = Field(default=0, ge=0, description="Counter for VPC ID generation")
    subnet_counter: int = Field(default=0, ge=0, description="Counter for subnet ID generation")
    sg_counter: int = Field(default=0, ge=0, description="Counter for security group ID generation")
    sgr_counter: int = Field(default=0, ge=0, description="Counter for security group rule ID generation")
    instance_counter: int = Field(default=0, ge=0, description="Counter for instance ID generation")
    volume_counter: int = Field(default=0, ge=0, description="Counter for volume ID generation")
    attachment_counter: int = Field(default=0, ge=0, description="Counter for attachment ID generation")
    snapshot_counter: int = Field(default=0, ge=0, description="Counter for snapshot ID generation")


DATABASE_SCHEMA = [
    Region, AvailabilityZone, Vpc, Subnet, SecurityGroup, SecurityGroupRule,
    KeyPair, Instance, Volume, VolumeAttachment, Snapshot, Tag,
    CloudInfrastructureScenario
]


# ============================================================
# Helper Functions
# ============================================================

def _cidr_to_prefix_len(cidr: str) -> int:
    """Extract prefix length from CIDR notation."""
    return int(cidr.split('/')[1])


def _ip_to_int(ip: str) -> int:
    """Convert an IPv4 address string to an integer."""
    parts = [int(x) for x in ip.split('.')]
    return (parts[0] << 24) + (parts[1] << 16) + (parts[2] << 8) + parts[3]


def _int_to_ip(val: int) -> str:
    """Convert an integer to an IPv4 address string."""
    return f"{(val >> 24) & 0xFF}.{(val >> 16) & 0xFF}.{(val >> 8) & 0xFF}.{val & 0xFF}"


def _network_address(cidr: str) -> int:
    """Get the network address as integer from a CIDR block."""
    ip_str, prefix_str = cidr.split('/')
    prefix = int(prefix_str)
    ip_int = _ip_to_int(ip_str)
    mask = (0xFFFFFFFF << (32 - prefix)) & 0xFFFFFFFF
    return ip_int & mask


def _broadcast_address(cidr: str) -> int:
    """Get the broadcast address as integer from a CIDR block."""
    ip_str, prefix_str = cidr.split('/')
    prefix = int(prefix_str)
    ip_int = _ip_to_int(ip_str)
    mask = (0xFFFFFFFF << (32 - prefix)) & 0xFFFFFFFF
    return ip_int | (~mask & 0xFFFFFFFF)


def _is_cidr_subset(sub_cidr: str, super_cidr: str) -> bool:
    """Check if sub_cidr is a subset of (or equal to) super_cidr."""
    super_net = _network_address(super_cidr)
    super_broadcast = _broadcast_address(super_cidr)
    sub_net = _network_address(sub_cidr)
    sub_broadcast = _broadcast_address(sub_cidr)
    
    # Sub prefix must be >= super prefix (smaller network)
    sub_prefix = _cidr_to_prefix_len(sub_cidr)
    super_prefix = _cidr_to_prefix_len(super_cidr)
    if sub_prefix < super_prefix:
        return False
    
    return super_net <= sub_net and sub_broadcast <= super_broadcast


def _cidrs_overlap(cidr1: str, cidr2: str) -> bool:
    """Check if two CIDR blocks overlap."""
    net1 = _network_address(cidr1)
    bcast1 = _broadcast_address(cidr1)
    net2 = _network_address(cidr2)
    bcast2 = _broadcast_address(cidr2)
    return not (bcast1 < net2 or bcast2 < net1)


def _validate_cidr(cidr: str) -> None:
    """Validate CIDR format and range (must be /16 to /28)."""
    pattern = r'^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})/(\d{1,2})$'
    m = re.match(pattern, cidr)
    if not m:
        raise ValueError(f"Invalid CIDR format: {cidr}")
    for i in range(4):
        val = int(m.group(i + 1))
        if val < 0 or val > 255:
            raise ValueError(f"Invalid CIDR octet: {cidr}")
    prefix = int(m.group(5))
    if prefix < 16 or prefix > 28:
        raise ValueError(f"Prefix length must be between /16 and /28, got /{prefix}")


def _compute_fingerprint(public_key: str) -> str:
    """Compute MD5 fingerprint from an RSA public key."""
    parts = public_key.strip().split()
    if len(parts) >= 2:
        key_material = parts[1].encode('ascii')
    else:
        key_material = public_key.strip().encode('ascii')
    
    import base64
    try:
        decoded = base64.b64decode(key_material)
    except Exception:
        decoded = key_material
    
    md5 = hashlib.md5(decoded).hexdigest()
    return ':'.join(md5[i:i+2] for i in range(0, len(md5), 2))


def _generate_private_key() -> str:
    """Generate a simulated RSA private key material."""
    import random
    import string
    chars = string.ascii_letters + string.digits + '+/'
    key_body = ''.join(random.choice(chars) for _ in range(300))
    return f"-----BEGIN RSA PRIVATE KEY-----\n{key_body}\n-----END RSA PRIVATE KEY-----"


def _generate_public_key() -> str:
    """Generate a simulated RSA public key in OpenSSH format."""
    import random
    import string
    chars = string.ascii_letters + string.digits + '+/'
    key_body = ''.join(random.choice(chars) for _ in range(200))
    return f"ssh-rsa {key_body} simulated-key@example.com"


def _get_timestamp() -> str:
    """Get a simulated current timestamp."""
    return "2024-06-15T12:00:00Z"


# ============================================================
# Environment Class
# ============================================================

class CloudInfrastructure:
    """A simulated AWS-like cloud provider environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CloudInfrastructureScenario(**config)

    # ----------------------------------------------------------
    # ID generation helpers — all counters live in self.config
    # ----------------------------------------------------------

    def _next_vpc_id(self) -> str:
        self.config.vpc_counter += 1
        return f"vpc-{self.config.vpc_counter:08x}"

    def _next_subnet_id(self) -> str:
        self.config.subnet_counter += 1
        return f"subnet-{self.config.subnet_counter:08x}"

    def _next_sg_id(self) -> str:
        self.config.sg_counter += 1
        return f"sg-{self.config.sg_counter:08x}"

    def _next_sgr_id(self) -> str:
        self.config.sgr_counter += 1
        return f"sgr-{self.config.sgr_counter:08x}"

    def _next_instance_id(self) -> str:
        self.config.instance_counter += 1
        return f"i-{self.config.instance_counter:08x}"

    def _next_volume_id(self) -> str:
        self.config.volume_counter += 1
        return f"vol-{self.config.volume_counter:08x}"

    def _next_attachment_id(self) -> str:
        self.config.attachment_counter += 1
        return f"attach-{self.config.attachment_counter:08x}"

    def _next_snapshot_id(self) -> str:
        self.config.snapshot_counter += 1
        return f"snap-{self.config.snapshot_counter:08x}"

    # ----------------------------------------------------------
    # Miscellaneous helpers
    # ----------------------------------------------------------

    def _get_region_for_vpc(self, vpc_id: str) -> str:
        """Get the region name for a VPC."""
        vpc = self.config.vpcs.get(vpc_id)
        if not vpc:
            raise ValueError(f"VPC not found: {vpc_id}")
        return vpc.region_name

    def _get_tags_for_resource(self, resource_type: str, resource_id: str) -> Dict[str, str]:
        """Get all tags for a specific resource as a dict."""
        result = {}
        for tag in self.config.tags:
            if tag.resource_type == resource_type and tag.resource_id == resource_id:
                result[tag.key] = tag.value
        return result

    def _vpc_count_in_region(self, region_name: str) -> int:
        """Count VPCs in a region."""
        return sum(1 for v in self.config.vpcs.values() if v.region_name == region_name)

    def _instance_count_in_region(self, region_name: str) -> int:
        """Count instances in a region (non-terminated)."""
        count = 0
        for inst in self.config.instances.values():
            if inst.state not in ("terminated",):
                vpc = self.config.vpcs.get(inst.vpc_id)
                if vpc and vpc.region_name == region_name:
                    count += 1
        return count

    def _count_subnets_in_vpc(self, vpc_id: str) -> int:
        """Count subnets in a VPC."""
        return sum(1 for s in self.config.subnets.values() if s.vpc_id == vpc_id)

    def _count_instances_in_subnet(self, subnet_id: str) -> int:
        """Count non-terminated instances in a subnet."""
        return sum(1 for i in self.config.instances.values() 
                   if i.subnet_id == subnet_id and i.state not in ("terminated",))

    def _count_attachments_for_volume(self, volume_id: str) -> int:
        """Count active attachments for a volume."""
        return sum(1 for a in self.config.volume_attachments.values()
                   if a.volume_id == volume_id and a.state in ("attaching", "attached"))

    def _count_attachments_for_instance(self, instance_id: str) -> int:
        """Count active attachments for an instance."""
        return sum(1 for a in self.config.volume_attachments.values()
                   if a.instance_id == instance_id and a.state in ("attaching", "attached"))

    def _count_pending_snapshots_for_volume(self, volume_id: str) -> int:
        """Count pending snapshots for a volume."""
        return sum(1 for s in self.config.snapshots.values()
                   if s.volume_id == volume_id and s.state == "pending")

    def _get_available_ip_count(self, cidr: str) -> int:
        """Calculate available IPs in a subnet CIDR (network + broadcast + AWS reserved)."""
        prefix = _cidr_to_prefix_len(cidr)
        total = 2 ** (32 - prefix)
        return total - 5

    # ============================================================
    # VPC Tools
    # ============================================================

    @tool
    def create_vpc(self, cidr_block: str, name: str = "", instance_tenancy: str = "default",
                   enable_dns_support: bool = True, enable_dns_hostnames: bool = False) -> dict:
        """Create a VPC with the specified CIDR block.

        Args:
            cidr_block: IPv4 CIDR (e.g., 10.0.0.0/16); must be /16 to /28.
            name: Name tag for the VPC.
            instance_tenancy: 'default' or 'dedicated'.
            enable_dns_support: Enable DNS resolution.
            enable_dns_hostnames: Enable DNS hostnames.

        Returns:
            The created VPC object as a dictionary.
        """
        # Validate CIDR
        _validate_cidr(cidr_block)

        # Validate tenancy
        if instance_tenancy not in ("default", "dedicated"):
            raise ValueError(f"Instance tenancy must be 'default' or 'dedicated', got '{instance_tenancy}'")

        # Find a default region (us-east-1 if active)
        region_name = None
        for rname, region in self.config.regions.items():
            if region.is_active:
                region_name = rname
                break
        if not region_name:
            raise ValueError("No active region available")

        # Check VPC quota per region
        if self._vpc_count_in_region(region_name) >= 5:
            raise ValueError(f"Cannot create more than 5 VPCs in region {region_name}")

        # Create VPC
        vpc_id = self._next_vpc_id()
        now = _get_timestamp()
        vpc = Vpc(
            vpc_id=vpc_id,
            name=name,
            cidr_block=cidr_block,
            region_name=region_name,
            state="available",
            instance_tenancy=instance_tenancy,
            is_default=False,
            enable_dns_support=enable_dns_support,
            enable_dns_hostnames=enable_dns_hostnames,
            created_at=now
        )
        self.config.vpcs[vpc_id] = vpc

        # Create default security group
        sg_id = self._next_sg_id()
        default_sg = SecurityGroup(
            security_group_id=sg_id,
            name="default",
            description=f"default VPC security group for vpc-{vpc_id.split('-')[1]}",
            vpc_id=vpc_id,
            is_default=True,
            created_at=now
        )
        self.config.security_groups[sg_id] = default_sg

        # Add default egress allow-all rule
        rule_id = self._next_sgr_id()
        default_egress = SecurityGroupRule(
            rule_id=rule_id,
            security_group_id=sg_id,
            is_egress=True,
            ip_protocol="-1",
            from_port=0,
            to_port=65535,
            cidr_ipv4="0.0.0.0/0",
            referenced_sg_id=None,
            description="default egress allow all"
        )
        self.config.security_group_rules[rule_id] = default_egress

        return vpc.model_dump()

    @tool
    def delete_vpc(self, vpc_id: str) -> dict:
        """Delete a VPC.

        Args:
            vpc_id: VPC to delete.

        Returns:
            Confirmation message.
        """
        vpc = self.config.vpcs.get(vpc_id)
        if not vpc:
            raise ValueError(f"VPC not found: {vpc_id}")

        # Check for subnets
        subnets_in_vpc = [s for s in self.config.subnets.values() if s.vpc_id == vpc_id]
        if subnets_in_vpc:
            raise ValueError(f"Cannot delete VPC {vpc_id}: it has {len(subnets_in_vpc)} subnet(s) still active. Delete them first.")

        # Check for instances
        instances_in_vpc = [i for i in self.config.instances.values() if i.vpc_id == vpc_id and i.state not in ("terminated",)]
        if instances_in_vpc:
            raise ValueError(f"Cannot delete VPC {vpc_id}: it has {len(instances_in_vpc)} instance(s) still active.")

        # Check for non-default security groups
        non_default_sgs = [sg for sg in self.config.security_groups.values() 
                          if sg.vpc_id == vpc_id and not sg.is_default]
        if non_default_sgs:
            raise ValueError(f"Cannot delete VPC {vpc_id}: it has {len(non_default_sgs)} non-default security group(s). Delete them first.")

        # Remove default SG and its rules
        default_sgs = [sg for sg in self.config.security_groups.values() 
                      if sg.vpc_id == vpc_id and sg.is_default]
        for sg in default_sgs:
            rules_to_delete = [r for r in self.config.security_group_rules.values()
                              if r.security_group_id == sg.security_group_id]
            for r in rules_to_delete:
                del self.config.security_group_rules[r.rule_id]
            del self.config.security_groups[sg.security_group_id]

        # Remove tags for the VPC
        self.config.tags = [t for t in self.config.tags if not (t.resource_type == "vpc" and t.resource_id == vpc_id)]

        # Delete the VPC
        del self.config.vpcs[vpc_id]

        return {"message": f"Successfully deleted VPC {vpc_id}"}

    @tool
    def describe_vpcs(self, vpc_ids: Optional[List[str]] = None, filters: Optional[Dict[str, str]] = None) -> dict:
        """List VPCs with optional filters.

        Args:
            vpc_ids: Filter by specific VPC IDs.
            filters: Key-value filters (e.g., state=available).

        Returns:
            Dictionary with list of VPCs.
        """
        result = list(self.config.vpcs.values())

        if vpc_ids:
            result = [v for v in result if v.vpc_id in vpc_ids]

        if filters:
            for key, value in filters.items():
                if key == "state":
                    result = [v for v in result if v.state == value]
                elif key in ("is-default", "is_default"):
                    val = value.lower() == "true"
                    result = [v for v in result if v.is_default == val]
                elif key in ("cidr", "cidr-block", "cidr_block"):
                    result = [v for v in result if v.cidr_block == value]
                elif key in ("region", "region-name", "region_name"):
                    result = [v for v in result if v.region_name == value]
                elif key in ("tag:Name", "name"):
                    result = [v for v in result if v.name == value]
                else:
                    tag_key = key
                    if key.startswith("tag:"):
                        tag_key = key[4:]
                    filtered = []
                    for v in result:
                        tags = self._get_tags_for_resource("vpc", v.vpc_id)
                        if tag_key in tags and tags[tag_key] == value:
                            filtered.append(v)
                    result = filtered

        return {"vpcs": [v.model_dump() for v in result]}

    # ============================================================
    # Subnet Tools
    # ============================================================

    @tool
    def create_subnet(self, vpc_id: str, cidr_block: str, availability_zone: str,
                      name: str = "", map_public_ip_on_launch: bool = False) -> dict:
        """Create a subnet within a VPC.

        Args:
            vpc_id: Parent VPC ID.
            cidr_block: IPv4 CIDR within VPC CIDR.
            availability_zone: AZ (e.g., us-east-1a).
            name: Name tag.
            map_public_ip_on_launch: Auto-assign public IP.

        Returns:
            The created subnet object as a dictionary.
        """
        vpc = self.config.vpcs.get(vpc_id)
        if not vpc:
            raise ValueError(f"VPC not found: {vpc_id}")

        if vpc.state != "available":
            raise ValueError(f"VPC {vpc_id} is not available (state: {vpc.state})")

        # Validate CIDR format
        _validate_cidr(cidr_block)

        # Validate CIDR is within VPC CIDR
        if not _is_cidr_subset(cidr_block, vpc.cidr_block):
            raise ValueError(f"CIDR {cidr_block} is not within VPC CIDR {vpc.cidr_block}")

        # Check for overlap with existing subnets
        for sub in self.config.subnets.values():
            if sub.vpc_id == vpc_id:
                if _cidrs_overlap(cidr_block, sub.cidr_block):
                    raise ValueError(f"CIDR {cidr_block} overlaps with existing subnet {sub.subnet_id} ({sub.cidr_block})")

        # Validate AZ exists and is active in the VPC's region
        az = self.config.availability_zones.get(availability_zone)
        if not az:
            raise ValueError(f"Availability zone not found: {availability_zone}")
        if not az.is_active:
            raise ValueError(f"Availability zone {availability_zone} is not active")
        if az.region_name != vpc.region_name:
            raise ValueError(f"AZ {availability_zone} is not in region {vpc.region_name}")

        # Check subnet quota per VPC
        if self._count_subnets_in_vpc(vpc_id) >= 200:
            raise ValueError(f"Cannot create more than 200 subnets in VPC {vpc_id}")

        # Create subnet
        subnet_id = self._next_subnet_id()
        now = _get_timestamp()
        available_ips = self._get_available_ip_count(cidr_block)

        subnet = Subnet(
            subnet_id=subnet_id,
            name=name,
            vpc_id=vpc_id,
            cidr_block=cidr_block,
            availability_zone=availability_zone,
            map_public_ip_on_launch=map_public_ip_on_launch,
            available_ip_count=available_ips,
            state="available",
            created_at=now
        )
        self.config.subnets[subnet_id] = subnet

        return subnet.model_dump()

    @tool
    def delete_subnet(self, subnet_id: str) -> dict:
        """Delete a subnet.

        Args:
            subnet_id: Subnet to delete.

        Returns:
            Confirmation message.
        """
        subnet = self.config.subnets.get(subnet_id)
        if not subnet:
            raise ValueError(f"Subnet not found: {subnet_id}")

        # Check for instances in the subnet
        instances = [i for i in self.config.instances.values()
                     if i.subnet_id == subnet_id and i.state not in ("terminated",)]
        if instances:
            raise ValueError(f"Cannot delete subnet {subnet_id}: it has {len(instances)} instance(s) still active. Terminate them first.")

        # Remove tags
        self.config.tags = [t for t in self.config.tags 
                           if not (t.resource_type == "subnet" and t.resource_id == subnet_id)]

        del self.config.subnets[subnet_id]
        return {"message": f"Successfully deleted subnet {subnet_id}"}

    @tool
    def describe_subnets(self, subnet_ids: Optional[List[str]] = None, 
                         filters: Optional[Dict[str, str]] = None) -> dict:
        """List subnets with optional filters.

        Args:
            subnet_ids: Filter by subnet IDs.
            filters: Key-value filters.

        Returns:
            Dictionary with list of subnets.
        """
        result = list(self.config.subnets.values())

        if subnet_ids:
            result = [s for s in result if s.subnet_id in subnet_ids]

        if filters:
            for key, value in filters.items():
                if key in ("vpc-id", "vpc_id"):
                    result = [s for s in result if s.vpc_id == value]
                elif key == "state":
                    result = [s for s in result if s.state == value]
                elif key in ("availability-zone", "availability_zone", "zone"):
                    result = [s for s in result if s.availability_zone == value]
                elif key in ("cidr", "cidr-block", "cidr_block"):
                    result = [s for s in result if s.cidr_block == value]
                else:
                    tag_key = key
                    if key.startswith("tag:"):
                        tag_key = key[4:]
                    filtered = []
                    for s in result:
                        tags = self._get_tags_for_resource("subnet", s.subnet_id)
                        if tag_key in tags and tags[tag_key] == value:
                            filtered.append(s)
                    result = filtered

        return {"subnets": [s.model_dump() for s in result]}

    # ============================================================
    # Security Group Tools
    # ============================================================

    @tool
    def create_security_group(self, name: str, description: str, vpc_id: str) -> dict:
        """Create a security group in a VPC.

        Args:
            name: Name (unique within VPC, cannot start with sg-).
            description: Description (max 255 chars).
            vpc_id: VPC to create in.

        Returns:
            The created security group object as a dictionary.
        """
        vpc = self.config.vpcs.get(vpc_id)
        if not vpc:
            raise ValueError(f"VPC not found: {vpc_id}")

        if name.startswith("sg-"):
            raise ValueError("Security group name cannot start with 'sg-'")

        if len(description) > 255:
            raise ValueError("Description must be 255 characters or fewer")

        # Check name uniqueness within VPC
        for sg in self.config.security_groups.values():
            if sg.vpc_id == vpc_id and sg.name == name:
                raise ValueError(f"Security group with name '{name}' already exists in VPC {vpc_id}")

        # Check SG quota per region
        region_sgs = sum(1 for sg in self.config.security_groups.values() 
                        if sg.vpc_id in self.config.vpcs and 
                        self.config.vpcs[sg.vpc_id].region_name == vpc.region_name)
        if region_sgs >= 2500:
            raise ValueError(f"Cannot create more than 2500 security groups in region {vpc.region_name}")

        sg_id = self._next_sg_id()
        now = _get_timestamp()
        sg = SecurityGroup(
            security_group_id=sg_id,
            name=name,
            description=description,
            vpc_id=vpc_id,
            is_default=False,
            created_at=now
        )
        self.config.security_groups[sg_id] = sg

        # Add default egress allow-all rule
        rule_id = self._next_sgr_id()
        default_egress = SecurityGroupRule(
            rule_id=rule_id,
            security_group_id=sg_id,
            is_egress=True,
            ip_protocol="-1",
            from_port=0,
            to_port=65535,
            cidr_ipv4="0.0.0.0/0",
            referenced_sg_id=None,
            description="default egress allow all"
        )
        self.config.security_group_rules[rule_id] = default_egress

        return sg.model_dump()

    @tool
    def delete_security_group(self, security_group_id: str) -> dict:
        """Delete a security group.

        Args:
            security_group_id: SG to delete.

        Returns:
            Confirmation message.
        """
        sg = self.config.security_groups.get(security_group_id)
        if not sg:
            raise ValueError(f"Security group not found: {security_group_id}")

        if sg.is_default:
            raise ValueError(f"Cannot delete default security group {security_group_id}")

        # Check if any instance references this SG
        for inst in self.config.instances.values():
            if inst.state not in ("terminated",) and security_group_id in inst.security_group_ids:
                raise ValueError(f"Cannot delete security group {security_group_id}: it is associated with instance {inst.instance_id}")

        # Check if any SG rule in another SG references this SG
        for rule in self.config.security_group_rules.values():
            if rule.referenced_sg_id == security_group_id:
                raise ValueError(f"Cannot delete security group {security_group_id}: it is referenced by rule {rule.rule_id} in SG {rule.security_group_id}")

        # Remove all rules for this SG
        rules_to_delete = [r for r in self.config.security_group_rules.values()
                          if r.security_group_id == security_group_id]
        for r in rules_to_delete:
            del self.config.security_group_rules[r.rule_id]

        # Remove tags
        self.config.tags = [t for t in self.config.tags 
                           if not (t.resource_type == "security-group" and t.resource_id == security_group_id)]

        del self.config.security_groups[security_group_id]
        return {"message": f"Successfully deleted security group {security_group_id}"}

    @tool
    def describe_security_groups(self, security_group_ids: Optional[List[str]] = None,
                                  filters: Optional[Dict[str, str]] = None) -> dict:
        """List security groups with optional filters.

        Args:
            security_group_ids: Filter by IDs.
            filters: Key-value filters.

        Returns:
            Dictionary with list of security groups.
        """
        result = list(self.config.security_groups.values())

        if security_group_ids:
            result = [sg for sg in result if sg.security_group_id in security_group_ids]

        if filters:
            for key, value in filters.items():
                if key in ("vpc-id", "vpc_id"):
                    result = [sg for sg in result if sg.vpc_id == value]
                elif key in ("group-name", "group_name", "name"):
                    result = [sg for sg in result if sg.name == value]
                elif key in ("is-default", "is_default"):
                    val = value.lower() == "true"
                    result = [sg for sg in result if sg.is_default == val]
                else:
                    tag_key = key
                    if key.startswith("tag:"):
                        tag_key = key[4:]
                    filtered = []
                    for sg in result:
                        tags = self._get_tags_for_resource("security-group", sg.security_group_id)
                        if tag_key in tags and tags[tag_key] == value:
                            filtered.append(sg)
                    result = filtered

        # Include rules in each SG
        result_data = []
        for sg in result:
            sg_dict = sg.model_dump()
            sg_rules = [r.model_dump() for r in self.config.security_group_rules.values()
                       if r.security_group_id == sg.security_group_id]
            sg_dict["rules"] = sg_rules
            result_data.append(sg_dict)

        return {"security_groups": result_data}

    # ============================================================
    # Security Group Rule Tools
    # ============================================================

    def _add_rules(self, security_group_id: str, rules: List[Dict[str, Any]], is_egress: bool) -> dict:
        """Internal helper to add rules to a security group."""
        sg = self.config.security_groups.get(security_group_id)
        if not sg:
            raise ValueError(f"Security group not found: {security_group_id}")

        # Check rule count limits
        existing_rules = [r for r in self.config.security_group_rules.values()
                         if r.security_group_id == security_group_id and r.is_egress == is_egress]
        max_rules = 60
        if len(existing_rules) + len(rules) > max_rules:
            raise ValueError(f"Cannot add {len(rules)} rules: security group {security_group_id} already has {len(existing_rules)} {'egress' if is_egress else 'ingress'} rules (max {max_rules})")

        added_rules = []
        for rule_spec in rules:
            ip_protocol = rule_spec.get("ip_protocol", "-1")
            from_port = rule_spec.get("from_port", 0)
            to_port = rule_spec.get("to_port", 65535)
            cidr_ipv4 = rule_spec.get("cidr_ipv4")
            referenced_sg_id = rule_spec.get("referenced_sg_id")
            description = rule_spec.get("description", "")

            if not cidr_ipv4 and not referenced_sg_id:
                raise ValueError("Each rule must specify either cidr_ipv4 or referenced_sg_id")

            if referenced_sg_id:
                ref_sg = self.config.security_groups.get(referenced_sg_id)
                if not ref_sg:
                    raise ValueError(f"Referenced security group not found: {referenced_sg_id}")
                if ref_sg.vpc_id != sg.vpc_id:
                    raise ValueError(f"Referenced SG {referenced_sg_id} is not in the same VPC ({sg.vpc_id})")

            rule_id = self._next_sgr_id()
            rule = SecurityGroupRule(
                rule_id=rule_id,
                security_group_id=security_group_id,
                is_egress=is_egress,
                ip_protocol=ip_protocol,
                from_port=from_port,
                to_port=to_port,
                cidr_ipv4=cidr_ipv4,
                referenced_sg_id=referenced_sg_id,
                description=description
            )
            self.config.security_group_rules[rule_id] = rule
            added_rules.append(rule.model_dump())

        return {"rules": added_rules}

    def _remove_rules(self, security_group_id: str, rules: List[Dict[str, Any]], is_egress: bool) -> dict:
        """Internal helper to remove rules from a security group."""
        sg = self.config.security_groups.get(security_group_id)
        if not sg:
            raise ValueError(f"Security group not found: {security_group_id}")

        removed_rules = []
        for rule_spec in rules:
            ip_protocol = rule_spec.get("ip_protocol", "-1")
            from_port = rule_spec.get("from_port", 0)
            to_port = rule_spec.get("to_port", 65535)
            cidr_ipv4 = rule_spec.get("cidr_ipv4")
            referenced_sg_id = rule_spec.get("referenced_sg_id")

            matching_rules = []
            for r in self.config.security_group_rules.values():
                if (r.security_group_id == security_group_id and 
                    r.is_egress == is_egress and
                    r.ip_protocol == ip_protocol and
                    r.from_port == from_port and
                    r.to_port == to_port and
                    r.cidr_ipv4 == cidr_ipv4 and
                    r.referenced_sg_id == referenced_sg_id):
                    matching_rules.append(r)

            for r in matching_rules:
                removed_rules.append(r.model_dump())
                del self.config.security_group_rules[r.rule_id]

        return {"removed_rules": removed_rules}

    @tool
    def authorize_security_group_ingress(self, security_group_id: str, 
                                          rules: List[Dict[str, Any]]) -> dict:
        """Add inbound rules to a security group.

        Args:
            security_group_id: Target SG.
            rules: List of rule dicts with ip_protocol, from_port, to_port, 
                   cidr_ipv4 or referenced_sg_id, and optional description.

        Returns:
            Dictionary with added rules.
        """
        return self._add_rules(security_group_id, rules, is_egress=False)

    @tool
    def authorize_security_group_egress(self, security_group_id: str,
                                         rules: List[Dict[str, Any]]) -> dict:
        """Add outbound rules to a security group.

        Args:
            security_group_id: Target SG.
            rules: List of rule dicts.

        Returns:
            Dictionary with added rules.
        """
        return self._add_rules(security_group_id, rules, is_egress=True)

    @tool
    def revoke_security_group_ingress(self, security_group_id: str,
                                       rules: List[Dict[str, Any]]) -> dict:
        """Remove inbound rules from a security group.

        Args:
            security_group_id: SG to modify.
            rules: Rules to remove.

        Returns:
            Dictionary with removed rules.
        """
        return self._remove_rules(security_group_id, rules, is_egress=False)

    @tool
    def revoke_security_group_egress(self, security_group_id: str,
                                      rules: List[Dict[str, Any]]) -> dict:
        """Remove outbound rules from a security group.

        Args:
            security_group_id: SG to modify.
            rules: Rules to remove.

        Returns:
            Dictionary with removed rules.
        """
        return self._remove_rules(security_group_id, rules, is_egress=True)

    # ============================================================
    # Key Pair Tools
    # ============================================================

    @tool
    def create_key_pair(self, key_name: str) -> dict:
        """Create an SSH key pair.

        Args:
            key_name: Unique per region; alphanumeric and hyphens.

        Returns:
            Dictionary with key pair details including private key.
        """
        if not re.match(r'^[a-zA-Z0-9\-]+$', key_name):
            raise ValueError(f"Key name '{key_name}' can only contain alphanumeric characters and hyphens")

        if key_name in self.config.key_pairs:
            raise ValueError(f"Key pair '{key_name}' already exists in this region")

        private_key = _generate_private_key()
        public_key = _generate_public_key()
        fingerprint = _compute_fingerprint(public_key)
        now = _get_timestamp()

        kp = KeyPair(
            key_name=key_name,
            public_key=public_key,
            fingerprint=fingerprint,
            created_at=now
        )
        self.config.key_pairs[key_name] = kp

        return {
            "key_name": key_name,
            "fingerprint": fingerprint,
            "private_key": private_key,
            "created_at": now
        }

    @tool
    def import_key_pair(self, key_name: str, public_key_material: str) -> dict:
        """Import an existing public key.

        Args:
            key_name: Unique per region.
            public_key_material: RSA public key in OpenSSH format.

        Returns:
            Dictionary with key pair details (no private key).
        """
        if not re.match(r'^[a-zA-Z0-9\-]+$', key_name):
            raise ValueError(f"Key name '{key_name}' can only contain alphanumeric characters and hyphens")

        if key_name in self.config.key_pairs:
            raise ValueError(f"Key pair '{key_name}' already exists in this region")

        if not public_key_material.strip().startswith("ssh-rsa"):
            raise ValueError("Public key material must be in OpenSSH format (starts with 'ssh-rsa')")

        fingerprint = _compute_fingerprint(public_key_material)
        now = _get_timestamp()

        kp = KeyPair(
            key_name=key_name,
            public_key=public_key_material,
            fingerprint=fingerprint,
            created_at=now
        )
        self.config.key_pairs[key_name] = kp

        return {
            "key_name": key_name,
            "fingerprint": fingerprint,
            "created_at": now
        }

    @tool
    def delete_key_pair(self, key_name: str) -> dict:
        """Delete a key pair.

        Args:
            key_name: Key pair to delete.

        Returns:
            Confirmation message.
        """
        kp = self.config.key_pairs.get(key_name)
        if not kp:
            raise ValueError(f"Key pair not found: {key_name}")

        # Check if any running instance uses this key
        for inst in self.config.instances.values():
            if inst.key_name == key_name and inst.state not in ("terminated", "shutting-down"):
                raise ValueError(f"Cannot delete key pair '{key_name}': it is used by running instance {inst.instance_id}")

        del self.config.key_pairs[key_name]
        return {"message": f"Successfully deleted key pair {key_name}"}

    # ============================================================
    # Instance Tools
    # ============================================================

    @tool
    def run_instances(self, image_id: str, instance_type: str = "t2.micro",
                      subnet_id: str = None, security_group_ids: Optional[List[str]] = None,
                      key_name: Optional[str] = None, min_count: int = 1, max_count: int = 1,
                      disable_api_termination: bool = False,
                      instance_initiated_shutdown_behavior: str = "stop",
                      private_ip_address: Optional[str] = None,
                      block_device_mappings: Optional[List[Dict[str, Any]]] = None,
                      name: str = "") -> dict:
        """Launch one or more EC2 instances.

        Args:
            image_id: AMI identifier.
            instance_type: Hardware type.
            subnet_id: Subnet to launch into.
            security_group_ids: SGs to assign (max 5, at least 1 required).
            key_name: SSH key pair name.
            min_count: Minimum instances (1-10).
            max_count: Maximum instances (1-10).
            disable_api_termination: Enable termination protection.
            instance_initiated_shutdown_behavior: stop or terminate.
            private_ip_address: Specific primary IPv4 (must be from subnet range).
            block_device_mappings: Additional EBS volumes to attach at launch.
            name: Name tag.

        Returns:
            Dictionary with list of created instances.
        """
        # Validate instance type
        if instance_type not in self.config.instance_types:
            raise ValueError(f"Unknown instance type: {instance_type}")

        # Validate subnet
        subnet = self.config.subnets.get(subnet_id)
        if not subnet:
            raise ValueError(f"Subnet not found: {subnet_id}")
        if subnet.state != "available":
            raise ValueError(f"Subnet {subnet_id} is not available (state: {subnet.state})")

        # Validate min/max count
        if min_count < 1 or min_count > 10:
            raise ValueError("min_count must be between 1 and 10")
        if max_count < 1 or max_count > 10:
            raise ValueError("max_count must be between 1 and 10")
        if min_count > max_count:
            raise ValueError("min_count cannot exceed max_count")

        # Validate shutdown behavior
        if instance_initiated_shutdown_behavior not in ("stop", "terminate"):
            raise ValueError("instance_initiated_shutdown_behavior must be 'stop' or 'terminate'")

        # --- Rubric 21: At least one security group is required ---
        sg_ids = security_group_ids or []
        if len(sg_ids) < 1:
            raise ValueError("At least one security group is required to launch an instance")
        if len(sg_ids) > 5:
            raise ValueError("Cannot assign more than 5 security groups to an instance")

        # Validate SGs exist and belong to same VPC as subnet
        vpc = self.config.vpcs.get(subnet.vpc_id)
        if not vpc:
            raise ValueError(f"VPC not found for subnet {subnet_id}")
        
        for sg_id in sg_ids:
            sg = self.config.security_groups.get(sg_id)
            if not sg:
                raise ValueError(f"Security group not found: {sg_id}")
            if sg.vpc_id != subnet.vpc_id:
                raise ValueError(f"Security group {sg_id} is not in the same VPC as subnet {subnet_id}")

        # Validate key pair if provided
        if key_name and key_name not in self.config.key_pairs:
            raise ValueError(f"Key pair not found: {key_name}")

        # Validate private IP if provided
        if private_ip_address:
            ip_int = _ip_to_int(private_ip_address)
            net = _network_address(subnet.cidr_block)
            bcast = _broadcast_address(subnet.cidr_block)
            if ip_int <= net or ip_int >= bcast:
                raise ValueError(f"Private IP {private_ip_address} is outside subnet CIDR {subnet.cidr_block}")

        # Check region instance quota
        region_name = vpc.region_name
        current_instances = self._instance_count_in_region(region_name)
        if current_instances + max_count > 20:
            raise ValueError(f"Cannot launch {max_count} more instances: region {region_name} already has {current_instances} (max 20)")

        # Get AZ from subnet
        az = subnet.availability_zone

        # Instance type volume limit
        instance_type_info = self.config.instance_types.get(instance_type, {})
        max_volumes = instance_type_info.get("max_volumes", 2)

        # Build instances
        created_instances = []
        count = max_count

        for i in range(count):
            instance_id = self._next_instance_id()
            now = _get_timestamp()

            # Generate private IP
            if private_ip_address and i == 0:
                priv_ip = private_ip_address
            else:
                net = _network_address(subnet.cidr_block)
                bcast = _broadcast_address(subnet.cidr_block)
                offset = 10 + i
                candidate = net + offset
                if candidate >= bcast:
                    candidate = net + 10 + i
                priv_ip = _int_to_ip(candidate)

            # Generate public IP
            pub_ip = _int_to_ip((10 << 24) + (i + 1))

            inst = Instance(
                instance_id=instance_id,
                name=name if not i else f"{name}-{i}" if name else "",
                instance_type=instance_type,
                image_id=image_id,
                state="running",
                vpc_id=subnet.vpc_id,
                subnet_id=subnet_id,
                security_group_ids=sg_ids,
                key_name=key_name,
                private_ip_address=priv_ip,
                public_ip_address=pub_ip,
                availability_zone=az,
                root_device_type="ebs",
                disable_api_termination=disable_api_termination,
                instance_initiated_shutdown_behavior=instance_initiated_shutdown_behavior,
                launch_time=now
            )
            self.config.instances[instance_id] = inst

            # Create root volume (8 GiB gp2)
            vol_id = self._next_volume_id()
            root_vol = Volume(
                volume_id=vol_id,
                name=f"root-{instance_id}",
                size_gb=8,
                volume_type="gp2",
                iops=100,
                throughput=0,
                availability_zone=az,
                state="in-use",
                encrypted=False,
                snapshot_id=None,
                multi_attach_enabled=False,
                delete_on_termination=True,
                created_at=now
            )
            self.config.volumes[vol_id] = root_vol

            # Create root volume attachment
            attach_id = self._next_attachment_id()
            root_attach = VolumeAttachment(
                attachment_id=attach_id,
                volume_id=vol_id,
                instance_id=instance_id,
                device="/dev/sda1",
                state="attached",
                attach_time=now,
                delete_on_termination=True
            )
            self.config.volume_attachments[attach_id] = root_attach

            # Track total volumes attached to this instance (including root)
            total_volumes_for_instance = 1  # root

            # Process additional block device mappings
            extra_volumes_attached = 0
            if block_device_mappings:
                for bdm in block_device_mappings:
                    # --- Rubric 12: enforce volume limit per instance type ---
                    if total_volumes_for_instance + 1 > max_volumes:
                        raise ValueError(
                            f"Instance type '{instance_type}' supports at most {max_volumes} total volumes "
                            f"(including root). Cannot attach more."
                        )
                    
                    device_name = bdm.get("device_name", "/dev/sdf")
                    vol_size = bdm.get("volume_size", 8)
                    delete_on_term = bdm.get("delete_on_termination", True)
                    
                    extra_vol_id = self._next_volume_id()
                    extra_vol = Volume(
                        volume_id=extra_vol_id,
                        name=f"data-{instance_id}-{device_name.replace('/', '_')}",
                        size_gb=vol_size,
                        volume_type="gp2",
                        iops=100,
                        throughput=0,
                        availability_zone=az,
                        state="in-use",
                        encrypted=False,
                        snapshot_id=None,
                        multi_attach_enabled=False,
                        delete_on_termination=delete_on_term,
                        created_at=now
                    )
                    self.config.volumes[extra_vol_id] = extra_vol

                    extra_attach_id = self._next_attachment_id()
                    extra_attach = VolumeAttachment(
                        attachment_id=extra_attach_id,
                        volume_id=extra_vol_id,
                        instance_id=instance_id,
                        device=device_name,
                        state="attached",
                        attach_time=now,
                        delete_on_termination=delete_on_term
                    )
                    self.config.volume_attachments[extra_attach_id] = extra_attach
                    total_volumes_for_instance += 1
                    extra_volumes_attached += 1

            created_instances.append(inst.model_dump())

        return {"instances": created_instances}

    @tool
    def stop_instances(self, instance_ids: List[str], force: bool = False) -> dict:
        """Stop one or more running instances.

        Args:
            instance_ids: Instances to stop.
            force: Force stop (skip OS shutdown).

        Returns:
            Dictionary with updated instances.
        """
        stopped = []
        for inst_id in instance_ids:
            inst = self.config.instances.get(inst_id)
            if not inst:
                raise ValueError(f"Instance not found: {inst_id}")
            
            # --- Rubric 33: verify EBS-backed ---
            if inst.root_device_type != "ebs":
                raise ValueError(f"Instance {inst_id} has root device type '{inst.root_device_type}'. Only EBS-backed instances can be stopped.")
            
            if inst.state == "stopped":
                stopped.append(inst.model_dump())
                continue
            if inst.state != "running":
                raise ValueError(f"Cannot stop instance {inst_id} in state '{inst.state}'")
            
            inst.state = "stopping"
            inst.state = "stopped"
            stopped.append(inst.model_dump())

        return {"stopping_instances": stopped}

    @tool
    def start_instances(self, instance_ids: List[str]) -> dict:
        """Start one or more stopped instances.

        Args:
            instance_ids: Instances to start.

        Returns:
            Dictionary with updated instances.
        """
        started = []
        for inst_id in instance_ids:
            inst = self.config.instances.get(inst_id)
            if not inst:
                raise ValueError(f"Instance not found: {inst_id}")
            if inst.state == "running":
                started.append(inst.model_dump())
                continue
            if inst.state != "stopped":
                raise ValueError(f"Cannot start instance {inst_id} in state '{inst.state}'")
            
            inst.state = "pending"
            inst.state = "running"
            # May change public IP
            import random
            new_ip = _int_to_ip((10 << 24) + random.randint(1, 254))
            inst.public_ip_address = new_ip
            started.append(inst.model_dump())

        return {"starting_instances": started}

    @tool
    def terminate_instances(self, instance_ids: List[str]) -> dict:
        """Terminate one or more instances.

        Args:
            instance_ids: Instances to terminate.

        Returns:
            Dictionary with terminated instances.
        """
        terminated = []
        for inst_id in instance_ids:
            inst = self.config.instances.get(inst_id)
            if not inst:
                raise ValueError(f"Instance not found: {inst_id}")
            if inst.state in ("terminated", "shutting-down"):
                terminated.append(inst.model_dump())
                continue

            # Check termination protection
            if inst.disable_api_termination:
                raise ValueError(f"Instance {inst_id} has termination protection enabled. Disable it first.")

            # Transition
            inst.state = "shutting-down"
            inst.state = "terminated"

            # Handle volumes with delete_on_termination
            attachments_to_remove = [a for a in self.config.volume_attachments.values()
                                    if a.instance_id == inst_id]
            for attach in attachments_to_remove:
                vol = self.config.volumes.get(attach.volume_id)
                if vol and attach.delete_on_termination:
                    vol.state = "deleting"
                    vol.state = "deleted"
                    self.config.volume_attachments.pop(attach.attachment_id, None)
                    self.config.volumes.pop(attach.volume_id, None)
                elif vol:
                    self.config.volume_attachments.pop(attach.attachment_id, None)
                    vol.state = "available"

            terminated.append(inst.model_dump())

        return {"terminating_instances": terminated}

    @tool
    def modify_instance_attribute(self, instance_id: str, attribute: str, value: bool) -> dict:
        """Modify an instance attribute.

        Args:
            instance_id: Instance ID.
            attribute: Attribute to modify (e.g., disableApiTermination).
            value: New value.

        Returns:
            Dictionary with updated attribute.
        """
        inst = self.config.instances.get(instance_id)
        if not inst:
            raise ValueError(f"Instance not found: {instance_id}")

        if attribute in ("disableApiTermination", "disable_api_termination"):
            inst.disable_api_termination = bool(value)
            return {"instance_id": instance_id, "attribute": "disableApiTermination", "value": inst.disable_api_termination}
        else:
            raise ValueError(f"Unknown attribute: {attribute}")

    @tool
    def describe_instances(self, instance_ids: Optional[List[str]] = None,
                           filters: Optional[Dict[str, str]] = None) -> dict:
        """List instances with optional filters.

        Args:
            instance_ids: Filter by IDs.
            filters: Key-value filters.

        Returns:
            Dictionary with list of instances.
        """
        result = list(self.config.instances.values())

        if instance_ids:
            result = [i for i in result if i.instance_id in instance_ids]

        if filters:
            for key, value in filters.items():
                if key in ("state", "instance-state-name"):
                    result = [i for i in result if i.state == value]
                elif key in ("vpc-id", "vpc_id"):
                    result = [i for i in result if i.vpc_id == value]
                elif key in ("subnet-id", "subnet_id"):
                    result = [i for i in result if i.subnet_id == value]
                elif key in ("instance-type", "instance_type"):
                    result = [i for i in result if i.instance_type == value]
                elif key in ("image-id", "image_id"):
                    result = [i for i in result if i.image_id == value]
                elif key in ("availability-zone", "availability_zone"):
                    result = [i for i in result if i.availability_zone == value]
                else:
                    tag_key = key
                    if key.startswith("tag:"):
                        tag_key = key[4:]
                    filtered = []
                    for inst in result:
                        tags = self._get_tags_for_resource("instance", inst.instance_id)
                        if tag_key in tags and tags[tag_key] == value:
                            filtered.append(inst)
                    result = filtered

        return {"instances": [i.model_dump() for i in result]}

    # ============================================================
    # Volume Tools
    # ============================================================

    @tool
    def create_volume(self, size_gb: int = 8, availability_zone: str = None,
                      volume_type: str = "gp2", iops: Optional[int] = None,
                      throughput: Optional[int] = None, snapshot_id: Optional[str] = None,
                      encrypted: bool = False, name: str = "") -> dict:
        """Create an EBS volume.

        Args:
            size_gb: Size in GiB.
            availability_zone: AZ for the volume.
            volume_type: gp2, gp3, io1, io2, st1, sc1.
            iops: IOPS (required for io1/io2; optional for gp3).
            throughput: gp3 only (125-2000 MiB/s).
            snapshot_id: Create from snapshot.
            encrypted: Encryption at rest.
            name: Name tag.

        Returns:
            The created volume object as a dictionary.
        """
        if not availability_zone:
            for az in self.config.availability_zones.values():
                if az.is_active:
                    availability_zone = az.zone_id
                    break
            if not availability_zone:
                raise ValueError("No active availability zone available")

        az = self.config.availability_zones.get(availability_zone)
        if not az:
            raise ValueError(f"Availability zone not found: {availability_zone}")
        if not az.is_active:
            raise ValueError(f"Availability zone {availability_zone} is not active")

        if size_gb < 1:
            raise ValueError("Volume size must be at least 1 GiB")
        if size_gb > 16384:
            raise ValueError("Volume size must be at most 16 TiB (16384 GiB)")

        valid_types = ["gp2", "gp3", "io1", "io2", "st1", "sc1"]
        if volume_type not in valid_types:
            raise ValueError(f"Invalid volume type: {volume_type}. Must be one of {valid_types}")

        iops_value = iops or 0
        if volume_type in ("io1", "io2"):
            if not iops or iops < 100:
                raise ValueError(f"Volume type {volume_type} requires at least 100 IOPS")
        elif volume_type == "gp3":
            if iops is not None and (iops < 3000 or iops > 16000):
                raise ValueError("gp3 IOPS must be between 3000 and 16000")
            if iops is None:
                iops_value = 3000
        elif volume_type == "gp2":
            iops_value = min(100 + (size_gb * 3), 16000)
            if iops is not None:
                iops_value = iops

        if throughput is not None:
            if volume_type != "gp3":
                raise ValueError("Throughput is only supported for gp3 volumes")
            if throughput < 125 or throughput > 2000:
                raise ValueError("gp3 throughput must be between 125 and 2000 MiB/s")
        else:
            throughput = 125 if volume_type == "gp3" else 0

        if snapshot_id:
            snap = self.config.snapshots.get(snapshot_id)
            if not snap:
                raise ValueError(f"Snapshot not found: {snapshot_id}")
            if snap.state != "completed":
                raise ValueError(f"Snapshot {snapshot_id} is not in completed state (state: {snap.state})")
            if self._count_pending_snapshots_for_volume(snap.volume_id) >= 5:
                raise ValueError(f"Volume {snap.volume_id} already has 5 pending snapshots")

        vol_id = self._next_volume_id()
        now = _get_timestamp()

        volume = Volume(
            volume_id=vol_id,
            name=name,
            size_gb=size_gb,
            volume_type=volume_type,
            iops=iops_value,
            throughput=throughput,
            availability_zone=availability_zone,
            state="available",
            encrypted=encrypted,
            snapshot_id=snapshot_id,
            multi_attach_enabled=(volume_type in ("io1", "io2")),
            delete_on_termination=False,
            created_at=now
        )
        self.config.volumes[vol_id] = volume

        return volume.model_dump()

    @tool
    def delete_volume(self, volume_id: str) -> dict:
        """Delete a volume.

        Args:
            volume_id: Volume to delete.

        Returns:
            Confirmation message.
        """
        vol = self.config.volumes.get(volume_id)
        if not vol:
            raise ValueError(f"Volume not found: {volume_id}")

        if vol.state == "in-use":
            raise ValueError(f"Cannot delete volume {volume_id}: it is currently in-use. Detach it first.")
        if vol.state not in ("available", "creating", "error"):
            raise ValueError(f"Cannot delete volume {volume_id} in state '{vol.state}'")

        vol.state = "deleting"
        self.config.tags = [t for t in self.config.tags 
                           if not (t.resource_type == "volume" and t.resource_id == volume_id)]
        vol.state = "deleted"
        del self.config.volumes[volume_id]

        return {"message": f"Successfully deleted volume {volume_id}"}

    @tool
    def attach_volume(self, volume_id: str, instance_id: str, device: str = "/dev/sdf") -> dict:
        """Attach a volume to an instance.

        Args:
            volume_id: Volume to attach.
            instance_id: Target instance.
            device: Block device name.

        Returns:
            The created volume attachment object as a dictionary.
        """
        vol = self.config.volumes.get(volume_id)
        if not vol:
            raise ValueError(f"Volume not found: {volume_id}")

        inst = self.config.instances.get(instance_id)
        if not inst:
            raise ValueError(f"Instance not found: {instance_id}")

        if vol.availability_zone != inst.availability_zone:
            raise ValueError(f"Volume is in {vol.availability_zone} but instance is in {inst.availability_zone}. Must be in the same AZ.")

        if vol.state == "in-use" and not vol.multi_attach_enabled:
            raise ValueError(f"Volume {volume_id} is already in-use and multi-attach is not enabled")
        if vol.state not in ("available", "in-use"):
            raise ValueError(f"Volume {volume_id} is in state '{vol.state}', cannot attach")

        if inst.state not in ("running", "stopped"):
            raise ValueError(f"Instance {instance_id} is in state '{inst.state}'. Must be running or stopped.")

        # Check device name not in use
        for attach in self.config.volume_attachments.values():
            if attach.instance_id == instance_id and attach.device == device and attach.state in ("attaching", "attached"):
                raise ValueError(f"Device {device} is already in use on instance {instance_id}")

        # --- Rubric 12: enforce volume limit per instance type ---
        instance_type_info = self.config.instance_types.get(inst.instance_type, {})
        max_volumes = instance_type_info.get("max_volumes", 2)
        current_attachments = self._count_attachments_for_instance(instance_id)
        if current_attachments + 1 > max_volumes:
            raise ValueError(
                f"Instance {instance_id} of type {inst.instance_type} supports at most {max_volumes} total volumes "
                f"(including root). Currently has {current_attachments} attached."
            )

        now = _get_timestamp()
        attach_id = self._next_attachment_id()

        attachment = VolumeAttachment(
            attachment_id=attach_id,
            volume_id=volume_id,
            instance_id=instance_id,
            device=device,
            state="attached",
            attach_time=now,
            delete_on_termination=vol.delete_on_termination
        )
        self.config.volume_attachments[attach_id] = attachment

        vol.state = "in-use"

        return attachment.model_dump()

    @tool
    def detach_volume(self, volume_id: str, instance_id: Optional[str] = None,
                      force: bool = False) -> dict:
        """Detach a volume from an instance.

        Args:
            volume_id: Volume to detach.
            instance_id: Specific instance (for multi-attach).
            force: Force detachment.

        Returns:
            Updated volume attachment state.
        """
        vol = self.config.volumes.get(volume_id)
        if not vol:
            raise ValueError(f"Volume not found: {volume_id}")

        attachments = []
        for a in self.config.volume_attachments.values():
            if a.volume_id == volume_id and a.state in ("attaching", "attached"):
                if instance_id and a.instance_id != instance_id:
                    continue
                attachments.append(a)

        if not attachments:
            raise ValueError(f"Volume {volume_id} is not attached to any instance" + 
                           (f" matching {instance_id}" if instance_id else ""))

        for attach in attachments:
            attach.state = "detaching"
            attach.state = "detached"
            self.config.volume_attachments.pop(attach.attachment_id, None)

        remaining = self._count_attachments_for_volume(volume_id)
        if remaining == 0:
            vol.state = "available"

        return {"message": f"Successfully detached volume {volume_id}"}

    @tool
    def describe_volumes(self, volume_ids: Optional[List[str]] = None,
                         filters: Optional[Dict[str, str]] = None) -> dict:
        """List volumes with optional filters.

        Args:
            volume_ids: Filter by IDs.
            filters: Key-value filters.

        Returns:
            Dictionary with list of volumes.
        """
        result = list(self.config.volumes.values())

        if volume_ids:
            result = [v for v in result if v.volume_id in volume_ids]

        if filters:
            for key, value in filters.items():
                if key == "state":
                    result = [v for v in result if v.state == value]
                elif key in ("availability-zone", "availability_zone"):
                    result = [v for v in result if v.availability_zone == value]
                elif key in ("volume-type", "volume_type"):
                    result = [v for v in result if v.volume_type == value]
                elif key == "encrypted":
                    val = value.lower() == "true"
                    result = [v for v in result if v.encrypted == val]
                else:
                    tag_key = key
                    if key.startswith("tag:"):
                        tag_key = key[4:]
                    filtered = []
                    for vol in result:
                        tags = self._get_tags_for_resource("volume", vol.volume_id)
                        if tag_key in tags and tags[tag_key] == value:
                            filtered.append(vol)
                    result = filtered

        result_data = []
        for vol in result:
            vol_dict = vol.model_dump()
            attachments = [a.model_dump() for a in self.config.volume_attachments.values()
                          if a.volume_id == vol.volume_id]
            vol_dict["attachments"] = attachments
            result_data.append(vol_dict)

        return {"volumes": result_data}

    # ============================================================
    # Snapshot Tools
    # ============================================================

    @tool
    def create_snapshot(self, volume_id: str, description: str = "", name: str = "") -> dict:
        """Create a snapshot of a volume.

        Args:
            volume_id: Source volume.
            description: Description.
            name: Name tag.

        Returns:
            The created snapshot object as a dictionary.
        """
        vol = self.config.volumes.get(volume_id)
        if not vol:
            raise ValueError(f"Volume not found: {volume_id}")

        pending_count = self._count_pending_snapshots_for_volume(volume_id)
        if pending_count >= 5:
            raise ValueError(f"Volume {volume_id} already has {pending_count} pending snapshots (max 5)")

        snap_id = self._next_snapshot_id()
        now = _get_timestamp()

        snapshot = Snapshot(
            snapshot_id=snap_id,
            name=name,
            volume_id=volume_id,
            size_gb=vol.size_gb,
            state="pending",
            description=description,
            encrypted=vol.encrypted,
            start_time=now,
            completed_time=None
        )
        self.config.snapshots[snap_id] = snapshot

        # Simulate completion — if source volume still exists
        if vol.volume_id in self.config.volumes:
            snapshot.state = "completed"
            snapshot.completed_time = _get_timestamp()
        else:
            snapshot.state = "error"

        return snapshot.model_dump()

    @tool
    def delete_snapshot(self, snapshot_id: str) -> dict:
        """Delete a snapshot.

        Args:
            snapshot_id: Snapshot to delete.

        Returns:
            Confirmation message.
        """
        snap = self.config.snapshots.get(snapshot_id)
        if not snap:
            raise ValueError(f"Snapshot not found: {snapshot_id}")

        self.config.tags = [t for t in self.config.tags 
                           if not (t.resource_type == "snapshot" and t.resource_id == snapshot_id)]

        del self.config.snapshots[snapshot_id]
        return {"message": f"Successfully deleted snapshot {snapshot_id}"}

    @tool
    def describe_snapshots(self, snapshot_ids: Optional[List[str]] = None,
                           filters: Optional[Dict[str, str]] = None) -> dict:
        """List snapshots with optional filters.

        Args:
            snapshot_ids: Filter by IDs.
            filters: Key-value filters.

        Returns:
            Dictionary with list of snapshots.
        """
        result = list(self.config.snapshots.values())

        if snapshot_ids:
            result = [s for s in result if s.snapshot_id in snapshot_ids]

        if filters:
            for key, value in filters.items():
                if key == "state":
                    result = [s for s in result if s.state == value]
                elif key in ("volume-id", "volume_id"):
                    result = [s for s in result if s.volume_id == value]
                elif key == "encrypted":
                    val = value.lower() == "true"
                    result = [s for s in result if s.encrypted == val]
                else:
                    tag_key = key
                    if key.startswith("tag:"):
                        tag_key = key[4:]
                    filtered = []
                    for snap in result:
                        tags = self._get_tags_for_resource("snapshot", snap.snapshot_id)
                        if tag_key in tags and tags[tag_key] == value:
                            filtered.append(snap)
                    result = filtered

        return {"snapshots": [s.model_dump() for s in result]}

    # ============================================================
    # Tag Tools
    # ============================================================

    @tool
    def create_tags(self, resources: List[str], tags: Dict[str, str]) -> dict:
        """Add or overwrite tags on resources.

        Args:
            resources: Resource IDs to tag.
            tags: Key-value pairs (max 50 per resource).

        Returns:
            Confirmation message.
        """
        if len(tags) > 50:
            raise ValueError("Cannot add more than 50 tags per resource")

        for resource_id in resources:
            found = False
            for res_type, res_dict in [
                ("vpc", self.config.vpcs),
                ("subnet", self.config.subnets),
                ("security-group", self.config.security_groups),
                ("instance", self.config.instances),
                ("volume", self.config.volumes),
                ("snapshot", self.config.snapshots),
            ]:
                if resource_id in res_dict:
                    found = True
                    break
            if not found:
                raise ValueError(f"Resource not found: {resource_id}")

        applied_count = 0
        for resource_id in resources:
            resource_type = "unknown"
            if resource_id.startswith("vpc-"):
                resource_type = "vpc"
            elif resource_id.startswith("subnet-"):
                resource_type = "subnet"
            elif resource_id.startswith("sg-"):
                resource_type = "security-group"
            elif resource_id.startswith("i-"):
                resource_type = "instance"
            elif resource_id.startswith("vol-"):
                resource_type = "volume"
            elif resource_id.startswith("snap-"):
                resource_type = "snapshot"

            # Remove existing tags with same keys
            self.config.tags = [t for t in self.config.tags 
                               if not (t.resource_id == resource_id and t.key in tags)]

            for key, value in tags.items():
                if len(key) > 128:
                    raise ValueError(f"Tag key '{key}' exceeds 128 characters")
                if len(value) > 256:
                    raise ValueError(f"Tag value for '{key}' exceeds 256 characters")
                
                tag = Tag(
                    resource_type=resource_type,
                    resource_id=resource_id,
                    key=key,
                    value=value
                )
                self.config.tags.append(tag)
                applied_count += 1

            resource_tags = [t for t in self.config.tags if t.resource_id == resource_id]
            if len(resource_tags) > 50:
                raise ValueError(f"Resource {resource_id} would exceed 50 tags. Remove some tags first.")

        return {"message": f"Successfully applied {applied_count} tag(s)"}

    @tool
    def delete_tags(self, resources: List[str], keys: List[str]) -> dict:
        """Delete tags from resources.

        Args:
            resources: Resource IDs.
            keys: Tag keys to delete.

        Returns:
            Confirmation message.
        """
        before = len(self.config.tags)
        self.config.tags = [t for t in self.config.tags 
                           if not (t.resource_id in resources and t.key in keys)]
        removed = before - len(self.config.tags)
        return {"message": f"Successfully removed {removed} tag(s)"}

    @tool
    def describe_tags(self, filters: Optional[Dict[str, str]] = None) -> dict:
        """List tags with filters.

        Args:
            filters: Key-value filters.

        Returns:
            Dictionary with list of tags.
        """
        result = list(self.config.tags)

        if filters:
            for key, value in filters.items():
                if key in ("resource-id", "resource_id"):
                    result = [t for t in result if t.resource_id == value]
                elif key in ("resource-type", "resource_type"):
                    result = [t for t in result if t.resource_type == value]
                elif key == "key":
                    result = [t for t in result if t.key == value]
                elif key == "value":
                    result = [t for t in result if t.value == value]
                else:
                    result = [t for t in result if t.key == key and t.value == value]

        return {"tags": [t.model_dump() for t in result]}


TOOL_CLASS = CloudInfrastructure
