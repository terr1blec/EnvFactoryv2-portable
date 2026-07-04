
import re
import json
import random
import string
import ipaddress
from typing import Dict, List, Optional, Any
from datetime import datetime, timezone

from pydantic import BaseModel, Field, field_validator, model_validator
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class Instance(BaseModel):
    """A virtual server (EC2 instance)."""
    instance_id: str = Field(..., pattern=r"^i-[0-9a-f]{8}$", description="Unique identifier, format i- followed by 8 hex characters.")
    image_id: str = Field(..., description="AMI ID used to boot the instance.")
    instance_type: str = Field(default="t2.micro", description="Hardware class (e.g., t2.micro, m5.large).")
    state: str = Field(default="pending", pattern=r"^(pending|running|stopping|stopped|shutting-down|terminated)$", description="Current lifecycle state.")
    key_name: Optional[str] = Field(default=None, description="Name of the SSH key pair associated with the instance.")
    security_group_ids: List[str] = Field(default=[], description="List of security group IDs associated with the instance.")
    private_ip_address: Optional[str] = Field(default=None, description="Primary private IPv4 address assigned to the instance.")
    public_ip_address: Optional[str] = Field(default=None, description="Public IPv4 address assigned to the instance (null when stopped).")
    launch_time: str = Field(default="", description="Timestamp when the instance was launched (ISO 8601).")
    termination_protection: bool = Field(default=False, description="Whether termination protection is enabled.")
    tags: Dict[str, str] = Field(default={}, description="User-defined metadata key-value pairs.")

    @field_validator('tags')
    @classmethod
    def validate_tags(cls, v: Dict[str, str]) -> Dict[str, str]:
        if len(v) > 10:
            raise ValueError("Tags count exceeds maximum of 10")
        for k, val in v.items():
            if len(k) > 127:
                raise ValueError(f"Tag key '{k}' exceeds 127 characters")
            if len(val) > 256:
                raise ValueError(f"Tag value for '{k}' exceeds 256 characters")
        return v


class SecurityGroupRule(BaseModel):
    """An inbound rule for a security group."""
    rule_id: str = Field(..., pattern=r"^sgr-[0-9a-f]{8}$", description="Unique identifier, format sgr- followed by 8 hex characters.")
    ip_protocol: str = Field(..., pattern=r"^(tcp|udp|icmp|-1)$", description="IP protocol: tcp, udp, icmp, or -1 (all).")
    from_port: int = Field(..., ge=0, le=65535, description="Start of port range (0-65535); for ICMP represents type code.")
    to_port: int = Field(..., ge=0, le=65535, description="End of port range (0-65535); must be >= from_port.")
    cidr_ip: str = Field(..., description="Source IPv4 CIDR block (e.g., 0.0.0.0/0).")
    description: str = Field(default="", description="Optional rule description (0-255 characters).")

    @field_validator('to_port')
    @classmethod
    def validate_port_range(cls, v: int, info) -> int:
        if 'from_port' in info.data and 'ip_protocol' in info.data:
            # For ICMP, from_port=type and to_port=code are independent fields;
            # the to_port >= from_port check does not apply.
            if info.data['ip_protocol'] == 'icmp':
                return v
            if v < info.data['from_port']:
                raise ValueError("to_port must be >= from_port")
        return v

    @field_validator('cidr_ip')
    @classmethod
    def validate_cidr(cls, v: str) -> str:
        try:
            ipaddress.IPv4Network(v, strict=False)
        except ValueError as e:
            raise ValueError(f"Invalid CIDR block '{v}': {e}")
        return v

    @field_validator('description')
    @classmethod
    def validate_description(cls, v: str) -> str:
        if len(v) > 255:
            raise ValueError("Description cannot exceed 255 characters")
        return v


class SecurityGroup(BaseModel):
    """A security group with inbound rules."""
    group_id: str = Field(..., pattern=r"^sg-[0-9a-f]{8}$", description="Unique identifier, format sg- followed by 8 hex characters.")
    group_name: str = Field(..., min_length=1, max_length=255, description="Friendly name, unique per VPC, 1-255 characters, cannot start with sg-.")
    description: str = Field(..., min_length=1, max_length=255, description="Human-readable description, 1-255 characters with allowed characters.")
    vpc_id: str = Field(default="vpc-default", description="VPC the group belongs to (default: vpc-default).")
    ingress_rules: List[SecurityGroupRule] = Field(default=[], description="List of SecurityGroupRule objects (max 50).")
    tags: Dict[str, str] = Field(default={}, description="User-defined metadata key-value pairs.")

    @field_validator('group_name')
    @classmethod
    def validate_group_name(cls, v: str) -> str:
        if v.startswith("sg-"):
            raise ValueError("Group name cannot start with 'sg-'")
        return v

    @field_validator('description')
    @classmethod
    def validate_description(cls, v: str) -> str:
        allowed = re.compile(r"^[a-zA-Z0-9 \.\_\-:/()#,@\[\]+=&;{}!$\*]+$")
        if not allowed.match(v):
            raise ValueError("Description contains disallowed characters")
        return v

    @field_validator('ingress_rules')
    @classmethod
    def validate_ingress_rules_count(cls, v: List[SecurityGroupRule]) -> List[SecurityGroupRule]:
        if len(v) > 50:
            raise ValueError("A security group can have at most 50 ingress rules")
        return v

    @field_validator('tags')
    @classmethod
    def validate_tags(cls, v: Dict[str, str]) -> Dict[str, str]:
        if len(v) > 10:
            raise ValueError("Tags count exceeds maximum of 10")
        for k, val in v.items():
            if len(k) > 127:
                raise ValueError(f"Tag key '{k}' exceeds 127 characters")
            if len(val) > 256:
                raise ValueError(f"Tag value for '{k}' exceeds 256 characters")
        return v


class KeyPair(BaseModel):
    """An SSH key pair."""
    key_name: str = Field(..., min_length=1, max_length=255, pattern=r"^[a-zA-Z0-9\-]+$", description="Unique name (1-255 characters, alphanumeric and hyphens).")
    key_fingerprint: str = Field(..., description="SHA-1 hash fingerprint in xx:xx:... format.")
    key_material: str = Field(..., description="PEM-encoded private key (returned only once on creation).")
    tags: Dict[str, str] = Field(default={}, description="User-defined metadata key-value pairs.")

    @field_validator('tags')
    @classmethod
    def validate_tags(cls, v: Dict[str, str]) -> Dict[str, str]:
        if len(v) > 10:
            raise ValueError("Tags count exceeds maximum of 10")
        for k, val in v.items():
            if len(k) > 127:
                raise ValueError(f"Tag key '{k}' exceeds 127 characters")
            if len(val) > 256:
                raise ValueError(f"Tag value for '{k}' exceeds 256 characters")
        return v


class Ami(BaseModel):
    """An Amazon Machine Image reference."""
    image_id: str = Field(..., pattern=r"^ami-[0-9a-f]+$", description="Unique AMI identifier, format ami- followed by hex characters.")
    name: str = Field(..., description="Descriptive name of the AMI.")
    description: str = Field(default="", description="Short description of the AMI.")
    architecture: str = Field(default="x86_64", pattern=r"^(x86_64|arm64)$", description="CPU architecture (x86_64 or arm64).")
    root_device_type: str = Field(default="ebs", pattern=r"^(ebs|instance-store)$", description="Root volume type (ebs or instance-store).")


class InstanceTypeInfo(BaseModel):
    """Details about an EC2 instance type."""
    instance_type: str = Field(..., description="Instance type name (e.g., t2.micro).")
    vcpu: int = Field(..., ge=1, description="Number of vCPUs.")
    memory_gb: float = Field(..., ge=0.5, description="Memory in GB.")
    network_performance: str = Field(default="Low to Moderate", description="Network performance description.")


class CloudInfraConfig(BaseModel):
    """Top-level scenario model holding the full cloud infrastructure state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as an ISO-8601 string.")
    instances: Dict[str, Instance] = Field(default={}, description="Instances keyed by instance_id.")
    security_groups: Dict[str, SecurityGroup] = Field(default={}, description="Security groups keyed by group_id.")
    key_pairs: Dict[str, KeyPair] = Field(default={}, description="Key pairs keyed by key_name.")
    images: Dict[str, Ami] = Field(default={}, description="Available AMIs keyed by image_id.")
    instance_types: Dict[str, InstanceTypeInfo] = Field(default={}, description="Available instance types keyed by type name.")
    default_sg_id: str = Field(default="sg-00000001", description="ID of the default security group.")
    instance_counter: int = Field(default=0, ge=0, description="Internal counter for generating instance IDs.")
    security_group_counter: int = Field(default=1, ge=0, description="Internal counter for generating SG IDs.")
    rule_counter: int = Field(default=0, ge=0, description="Internal counter for generating rule IDs.")


DATABASE_SCHEMA = [Instance, SecurityGroupRule, SecurityGroup, KeyPair, Ami, InstanceTypeInfo, CloudInfraConfig]


# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------

def _generate_instance_id(counter: int) -> str:
    """Generate an instance ID like i- followed by 8 hex chars."""
    return f"i-{counter:08x}"


def _generate_sg_id(counter: int) -> str:
    """Generate a security group ID like sg- followed by 8 hex chars."""
    return f"sg-{counter:08x}"


def _generate_rule_id(counter: int) -> str:
    """Generate a rule ID like sgr- followed by 8 hex chars."""
    return f"sgr-{counter:08x}"


def _generate_private_ip() -> str:
    """Generate a random private IPv4 address in the 10.0.0.0/8 range."""
    return f"10.{random.randint(0, 255)}.{random.randint(0, 255)}.{random.randint(1, 254)}"


def _generate_public_ip() -> str:
    """Generate a random public IPv4 address."""
    return f"{random.randint(1, 223)}.{random.randint(0, 255)}.{random.randint(0, 255)}.{random.randint(1, 254)}"


def _canonicalize_cidr(cidr: str) -> str:
    """Canonicalize a CIDR block (e.g., 100.68.0.18/18 -> 100.68.0.0/18)."""
    try:
        network = ipaddress.IPv4Network(cidr, strict=False)
        return str(network)
    except ValueError:
        return cidr


def _matches_rule(rule: SecurityGroupRule, ip_protocol: str, from_port: int, to_port: int, cidr_ip: str) -> bool:
    """Check if a rule matches the given parameters (canonicalized CIDR comparison)."""
    return (
        rule.ip_protocol == ip_protocol
        and rule.from_port == from_port
        and rule.to_port == to_port
        and _canonicalize_cidr(rule.cidr_ip) == _canonicalize_cidr(cidr_ip)
    )


def _now() -> str:
    """Return current UTC time as ISO 8601 string."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class CloudInfraManager:
    """Simulated AWS EC2 cloud infrastructure environment."""

    ALLOWED_INSTANCE_STATES = {"pending", "running", "stopping", "stopped", "shutting-down", "terminated"}

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        # Merge default AMIs and instance types if not provided
        if "images" not in config or not config["images"]:
            config["images"] = {
                "ami-0abcdef1234567890": Ami(
                    image_id="ami-0abcdef1234567890",
                    name="amzn2-ami-hvm-2.0.20240101-x86_64-gp2",
                    description="Amazon Linux 2 AMI 2.0.20240101 x86_64 HVM gp2",
                    architecture="x86_64",
                    root_device_type="ebs"
                ).model_dump(),
                "ami-0deadbeef12345678": Ami(
                    image_id="ami-0deadbeef12345678",
                    name="ubuntu-22.04-lts-hvm-20240101",
                    description="Ubuntu Server 22.04 LTS HVM",
                    architecture="x86_64",
                    root_device_type="ebs"
                ).model_dump(),
                "ami-0aaaaaaabbbbbbbb": Ami(
                    image_id="ami-0aaaaaaabbbbbbbb",
                    name="ami-windows-2022-core-20240101",
                    description="Windows Server 2022 Core",
                    architecture="x86_64",
                    root_device_type="ebs"
                ).model_dump(),
            }
        if "instance_types" not in config or not config["instance_types"]:
            config["instance_types"] = {
                "t2.micro": InstanceTypeInfo(instance_type="t2.micro", vcpu=1, memory_gb=1.0, network_performance="Low to Moderate").model_dump(),
                "t2.small": InstanceTypeInfo(instance_type="t2.small", vcpu=1, memory_gb=2.0, network_performance="Low to Moderate").model_dump(),
                "t2.medium": InstanceTypeInfo(instance_type="t2.medium", vcpu=2, memory_gb=4.0, network_performance="Moderate").model_dump(),
                "t2.large": InstanceTypeInfo(instance_type="t2.large", vcpu=2, memory_gb=8.0, network_performance="Moderate").model_dump(),
                "m5.large": InstanceTypeInfo(instance_type="m5.large", vcpu=2, memory_gb=8.0, network_performance="Up to 10 Gbps").model_dump(),
                "m5.xlarge": InstanceTypeInfo(instance_type="m5.xlarge", vcpu=4, memory_gb=16.0, network_performance="Up to 10 Gbps").model_dump(),
                "c5.large": InstanceTypeInfo(instance_type="c5.large", vcpu=2, memory_gb=4.0, network_performance="Up to 10 Gbps").model_dump(),
                "r5.large": InstanceTypeInfo(instance_type="r5.large", vcpu=2, memory_gb=16.0, network_performance="Up to 10 Gbps").model_dump(),
            }
        # Ensure default security group exists
        if "security_groups" not in config:
            config["security_groups"] = {}
        if config.get("default_sg_id", "sg-00000001") not in config["security_groups"]:
            config["security_groups"]["sg-00000001"] = SecurityGroup(
                group_id="sg-00000001",
                group_name="default",
                description="default VPC security group",
                vpc_id="vpc-default",
                ingress_rules=[],
                tags={}
            ).model_dump()

        self.config = CloudInfraConfig(**config)

    # -----------------------------------------------------------------------
    # Private helpers
    # -----------------------------------------------------------------------

    def _next_instance_id(self) -> str:
        """Generate the next instance ID and increment counter."""
        self.config.instance_counter += 1
        return _generate_instance_id(self.config.instance_counter)

    def _next_sg_id(self) -> str:
        """Generate the next security group ID and increment counter."""
        self.config.security_group_counter += 1
        return _generate_sg_id(self.config.security_group_counter)

    def _next_rule_id(self) -> str:
        """Generate the next rule ID and increment counter."""
        self.config.rule_counter += 1
        return _generate_rule_id(self.config.rule_counter)

    def _get_instance(self, instance_id: str) -> Optional[Instance]:
        """Get an instance by ID, or None."""
        return self.config.instances.get(instance_id)

    def _get_security_group(self, group_id: str) -> Optional[SecurityGroup]:
        """Get a security group by ID, or None."""
        return self.config.security_groups.get(group_id)

    def _get_key_pair(self, key_name: str) -> Optional[KeyPair]:
        """Get a key pair by name, or None."""
        return self.config.key_pairs.get(key_name)

    def _validate_instance_ids(self, instance_ids: List[str]) -> List[Instance]:
        """Validate that all instance IDs exist and return their objects. Raises ValueError if any is missing."""
        instances = []
        for iid in instance_ids:
            inst = self._get_instance(iid)
            if inst is None:
                raise ValueError(f"Instance '{iid}' not found")
            instances.append(inst)
        return instances

    def _check_dependency_on_sg(self, group_id: str) -> bool:
        """Check if any non-terminated instance references the given security group."""
        for inst in self.config.instances.values():
            if inst.state != "terminated" and group_id in inst.security_group_ids:
                return True
        return False

    def _check_dependency_on_key(self, key_name: str) -> bool:
        """Check if any non-terminated instance references the given key pair."""
        for inst in self.config.instances.values():
            if inst.state != "terminated" and inst.key_name == key_name:
                return True
        return False

    def _apply_filters(self, instances: List[Instance], filters: List[Dict[str, Any]]) -> List[Instance]:
        """Apply a list of filter objects to a list of instances.
        
        Each filter is a dict with 'Name' and 'Values'.
        Supported filter names:
          - instance-state-name: filter by state
          - tag:<key>: filter by tag value
          - instance-id: filter by instance ID
        """
        if not filters:
            return instances

        result = list(instances)
        for f in filters:
            name = f.get("Name", "")
            values = set(f.get("Values", []))
            if not values:
                continue

            if name == "instance-state-name":
                result = [i for i in result if i.state in values]
            elif name == "instance-id":
                result = [i for i in result if i.instance_id in values]
            elif name.startswith("tag:"):
                tag_key = name[4:]
                result = [i for i in result if i.tags.get(tag_key) in values]
            # Other filters are silently ignored

        return result

    # -----------------------------------------------------------------------
    # Agent Tools
    # -----------------------------------------------------------------------

    @tool
    def create_instance(
        self,
        image_id: str,
        instance_type: str = "t2.micro",
        key_name: Optional[str] = None,
        security_group_ids: Optional[List[str]] = None,
        min_count: int = 1,
        max_count: int = 1,
        termination_protection: bool = False,
        tags: Optional[Dict[str, str]] = None
    ) -> dict:
        """Launches one or more virtual servers.

        Validates image_id, instance_type, key_name, and security_group_ids
        against existing resources. Creates instances in pending state then
        transitions to running. Returns list of created instance details.

        Args:
            image_id: AMI ID to boot from. Must exist in the AMI reference list.
            instance_type: Hardware class (e.g., t2.micro). Must be in allowed list.
            key_name: Name of an existing key pair for SSH access. Optional.
            security_group_ids: List of existing security group IDs to associate.
            min_count: Minimum number of instances to launch (1-10).
            max_count: Maximum number of instances to launch (1-10).
            termination_protection: Enable termination protection.
            tags: Tags to assign to each instance (max 10).

        Returns:
            Dictionary with a 'instances' list containing details of created instances.
        """
        if security_group_ids is None:
            security_group_ids = []
        if tags is None:
            tags = {}

        # Validate min/max count
        if min_count < 1 or max_count < 1:
            raise ValueError("min_count and max_count must be at least 1")
        if min_count > 10 or max_count > 10:
            raise ValueError("min_count and max_count must not exceed 10")
        count = max(min_count, max_count)

        # Validate image_id
        if image_id not in self.config.images:
            raise ValueError(f"Image '{image_id}' not found")

        # Validate instance_type
        if instance_type not in self.config.instance_types:
            raise ValueError(f"Instance type '{instance_type}' not supported")

        # Validate key_name if provided
        if key_name is not None:
            if key_name not in self.config.key_pairs:
                raise ValueError(f"Key pair '{key_name}' not found")

        # Validate and resolve security groups
        resolved_sg_ids = list(security_group_ids) if security_group_ids else []
        if not resolved_sg_ids:
            # Use default security group
            resolved_sg_ids = [self.config.default_sg_id]

        for sg_id in resolved_sg_ids:
            if sg_id not in self.config.security_groups:
                raise ValueError(f"Security group '{sg_id}' not found")

        # Validate tags
        if len(tags) > 10:
            raise ValueError("Tags count exceeds maximum of 10")
        for k, v in tags.items():
            if len(k) > 127:
                raise ValueError(f"Tag key '{k}' exceeds 127 characters")
            if len(v) > 256:
                raise ValueError(f"Tag value for '{k}' exceeds 256 characters")

        created = []
        for _ in range(count):
            instance_id = self._next_instance_id()
            private_ip = _generate_private_ip()
            public_ip = _generate_public_ip()
            launch_time = _now()

            inst = Instance(
                instance_id=instance_id,
                image_id=image_id,
                instance_type=instance_type,
                state="pending",
                key_name=key_name,
                security_group_ids=resolved_sg_ids,
                private_ip_address=private_ip,
                public_ip_address=public_ip,
                launch_time=launch_time,
                termination_protection=termination_protection,
                tags=dict(tags)
            )
            self.config.instances[instance_id] = inst
            # Immediately transition to running
            inst.state = "running"
            created.append(inst.model_dump())

        return {"instances": created}

    @tool
    def describe_instances(
        self,
        instance_ids: Optional[List[str]] = None,
        filters: Optional[List[dict]] = None
    ) -> dict:
        """Retrieves details about one or more instances.

        If instance_ids is empty, returns all instances. Supports filtering
        by state, tag, etc. Unknown instance IDs are silently omitted.

        Args:
            instance_ids: Filter by instance IDs. Empty list returns all.
            filters: List of filter objects with Name and Values.

        Returns:
            Dictionary with a 'instances' list containing instance details.
        """
        if instance_ids is None:
            instance_ids = []
        if filters is None:
            filters = []

        # Collect instances
        if instance_ids:
            instances = []
            for iid in instance_ids:
                inst = self._get_instance(iid)
                if inst is not None:
                    instances.append(inst)
        else:
            instances = list(self.config.instances.values())

        # Apply filters
        instances = self._apply_filters(instances, filters)

        return {"instances": [inst.model_dump() for inst in instances]}

    @tool
    def stop_instance(self, instance_ids: List[str], force: bool = False, hibernate: bool = False) -> dict:
        """Stops one or more running instances.

        Transitions instance to stopping then stopped. Public IP is lost on stop.
        Fails if any instance is not in running state.

        Args:
            instance_ids: Instance IDs to stop.
            force: Force stop if graceful shutdown fails.
            hibernate: Hibernate instead of stop.

        Returns:
            Dictionary with 'stopping' list of instance IDs that are stopping.
        """
        instances = self._validate_instance_ids(instance_ids)

        # Check all instances are in running state
        for inst in instances:
            if inst.state != "running":
                raise ValueError(
                    f"IncorrectInstanceState: Instance '{inst.instance_id}' is in state "
                    f"'{inst.state}', expected 'running'"
                )

        # Transition all
        stopping = []
        for inst in instances:
            inst.state = "stopping"
            stopping.append(inst.instance_id)

        # Then immediately to stopped, lose public IP
        for inst in instances:
            inst.state = "stopped"
            inst.public_ip_address = None

        return {"stopping": stopping}

    @tool
    def start_instance(self, instance_ids: List[str]) -> dict:
        """Starts one or more stopped instances.

        Transitions instance to pending then running. Assigns a new public IP
        address. Fails if any instance is not in stopped state.

        Args:
            instance_ids: Instance IDs to start.

        Returns:
            Dictionary with 'starting' list of instance IDs that are starting.
        """
        instances = self._validate_instance_ids(instance_ids)

        # Check all instances are in stopped state
        for inst in instances:
            if inst.state != "stopped":
                raise ValueError(
                    f"IncorrectInstanceState: Instance '{inst.instance_id}' is in state "
                    f"'{inst.state}', expected 'stopped'"
                )

        # Transition all
        starting = []
        for inst in instances:
            inst.state = "pending"
            starting.append(inst.instance_id)

        # Then immediately to running, assign new public IP
        for inst in instances:
            inst.state = "running"
            inst.public_ip_address = _generate_public_ip()

        return {"starting": starting}

    @tool
    def terminate_instance(self, instance_ids: List[str]) -> dict:
        """Permanently deletes one or more instances.

        Transitions to shutting-down then terminated. Fails with
        OperationNotPermitted if termination protection is enabled.
        Idempotent for already terminated instances.

        Args:
            instance_ids: Instance IDs to terminate.

        Returns:
            Dictionary with 'terminating' list of instance IDs that are terminating.
        """
        instances = self._validate_instance_ids(instance_ids)

        terminating = []
        for inst in instances:
            if inst.state == "terminated":
                # Idempotent - already terminated
                continue
            if inst.termination_protection:
                raise ValueError(
                    f"OperationNotPermitted: Instance '{inst.instance_id}' has "
                    f"termination protection enabled. Disable it before terminating."
                )
            inst.state = "shutting-down"
            terminating.append(inst.instance_id)

        # Transition to terminated
        for iid in terminating:
            inst = self.config.instances[iid]
            inst.state = "terminated"
            inst.public_ip_address = None

        return {"terminating": terminating}

    @tool
    def create_security_group(self, group_name: str, description: str) -> dict:
        """Creates a new security group.

        Validates group_name uniqueness and constraints. Returns the generated
        group_id.

        Args:
            group_name: Name (1-255 characters, unique per VPC, cannot start with sg-).
            description: Description (1-255 characters, allowed: a-z A-Z 0-9 space ._-:/()#,@[]+=&;{}!$*).

        Returns:
            Dictionary with the group_id of the created security group.
        """
        # Validate group_name
        if not group_name or len(group_name) > 255:
            raise ValueError("Group name must be 1-255 characters")
        if group_name.startswith("sg-"):
            raise ValueError("Group name cannot start with 'sg-'")

        # Check uniqueness (case-insensitive) within the VPC (we only have one VPC)
        for sg in self.config.security_groups.values():
            if sg.group_name.lower() == group_name.lower() and sg.vpc_id == "vpc-default":
                raise ValueError(f"Security group '{group_name}' already exists in this VPC")

        # Validate description
        if not description or len(description) > 255:
            raise ValueError("Description must be 1-255 characters")
        allowed = re.compile(r"^[a-zA-Z0-9 \.\_\-:/()#,@\[\]+=&;{}!$\*]+$")
        if not allowed.match(description):
            raise ValueError("Description contains disallowed characters")

        # Create the group
        group_id = self._next_sg_id()
        sg = SecurityGroup(
            group_id=group_id,
            group_name=group_name,
            description=description,
            vpc_id="vpc-default",
            ingress_rules=[],
            tags={}
        )
        self.config.security_groups[group_id] = sg

        return {"group_id": group_id}

    @tool
    def describe_security_groups(
        self,
        group_ids: Optional[List[str]] = None,
        group_names: Optional[List[str]] = None
    ) -> dict:
        """Retrieves details about security groups.

        Filters by group_ids or group_names. Returns security groups with their
        ingress rules.

        Args:
            group_ids: Filter by security group IDs.
            group_names: Filter by group names.

        Returns:
            Dictionary with 'security_groups' list.
        """
        if group_ids is None:
            group_ids = []
        if group_names is None:
            group_names = []

        result = []
        if group_ids:
            for gid in group_ids:
                sg = self._get_security_group(gid)
                if sg is not None:
                    result.append(sg)
        elif group_names:
            for gname in group_names:
                for sg in self.config.security_groups.values():
                    if sg.group_name == gname:
                        result.append(sg)
        else:
            result = list(self.config.security_groups.values())

        return {"security_groups": [sg.model_dump() for sg in result]}

    @tool
    def authorize_security_group_ingress(
        self,
        group_id: str,
        ip_permissions: List[dict]
    ) -> dict:
        """Adds inbound rules to a security group.

        Validates target group existence, rule format, and duplicates
        (canonicalized CIDR). Returns rule IDs.

        Args:
            group_id: Target security group ID.
            ip_permissions: List of IpPermission objects. Each contains:
                ip_protocol (string), from_port (integer), to_port (integer),
                ip_ranges (list of {cidr_ip, description}).

        Returns:
            Dictionary with 'rule_ids' list of created rule IDs.
        """
        sg = self._get_security_group(group_id)
        if sg is None:
            raise ValueError(f"Security group '{group_id}' not found (InvalidGroupID.NotFound)")

        new_rules = []
        for perm in ip_permissions:
            ip_protocol = perm["ip_protocol"]
            from_port = perm["from_port"]
            to_port = perm["to_port"]
            ip_ranges = perm.get("ip_ranges", [])

            # Validate protocol
            if ip_protocol not in ("tcp", "udp", "icmp", "-1"):
                raise ValueError(f"Invalid ip_protocol '{ip_protocol}'")

            # Validate port range for tcp/udp
            if ip_protocol in ("tcp", "udp"):
                if from_port < 0 or from_port > 65535:
                    raise ValueError("from_port must be 0-65535")
                if to_port < 0 or to_port > 65535:
                    raise ValueError("to_port must be 0-65535")
                if from_port > to_port:
                    raise ValueError("from_port must be <= to_port")

            # For ICMP, from_port and to_port represent ICMP type and code
            if ip_protocol == "icmp":
                if from_port < 0 or from_port > 255:
                    raise ValueError("ICMP type must be 0-255")
                if to_port < 0 or to_port > 255:
                    raise ValueError("ICMP code must be 0-255")

            for ip_range in ip_ranges:
                cidr_ip = ip_range["cidr_ip"]
                description = ip_range.get("description", "")

                # Validate CIDR
                try:
                    ipaddress.IPv4Network(cidr_ip, strict=False)
                except ValueError as e:
                    raise ValueError(f"Invalid CIDR block '{cidr_ip}': {e}")

                # Check for duplicate (canonicalized comparison)
                canonical_cidr = _canonicalize_cidr(cidr_ip)
                is_duplicate = False
                for existing_rule in sg.ingress_rules:
                    if _matches_rule(existing_rule, ip_protocol, from_port, to_port, canonical_cidr):
                        is_duplicate = True
                        break

                if is_duplicate:
                    continue  # silently skip duplicates per AWS behavior

                # Check rule count limit (max 50 rules allowed)
                if len(sg.ingress_rules) + len(new_rules) > 50:
                    raise ValueError(
                        f"Security group '{group_id}' would exceed maximum of 50 ingress rules"
                    )

                rule_id = self._next_rule_id()
                rule = SecurityGroupRule(
                    rule_id=rule_id,
                    ip_protocol=ip_protocol,
                    from_port=from_port,
                    to_port=to_port,
                    cidr_ip=canonical_cidr,
                    description=description
                )
                new_rules.append(rule)

        # Add all new rules to the security group
        for rule in new_rules:
            sg.ingress_rules.append(rule)

        return {"rule_ids": [r.rule_id for r in new_rules]}

    @tool
    def revoke_security_group_ingress(
        self,
        group_id: str,
        ip_permissions: List[dict]
    ) -> dict:
        """Removes inbound rules from a security group.

        Matches by protocol, port range, and CIDR. Fails if a matching rule is
        not found.

        Args:
            group_id: Target security group ID.
            ip_permissions: List of IpPermission objects to remove (same structure
                as authorize).

        Returns:
            Dictionary with 'rule_ids' list of removed rule IDs.
        """
        sg = self._get_security_group(group_id)
        if sg is None:
            raise ValueError(f"Security group '{group_id}' not found (InvalidGroupID.NotFound)")

        removed_rules = []
        rules_to_keep = list(sg.ingress_rules)

        for perm in ip_permissions:
            ip_protocol = perm["ip_protocol"]
            from_port = perm["from_port"]
            to_port = perm["to_port"]
            ip_ranges = perm.get("ip_ranges", [])

            for ip_range in ip_ranges:
                cidr_ip = ip_range["cidr_ip"]
                canonical_cidr = _canonicalize_cidr(cidr_ip)

                # Find matching rule
                found = False
                for rule in rules_to_keep[:]:
                    if _matches_rule(rule, ip_protocol, from_port, to_port, canonical_cidr):
                        rules_to_keep.remove(rule)
                        removed_rules.append(rule)
                        found = True
                        break

                if not found:
                    raise ValueError(
                        f"Could not find matching rule: protocol={ip_protocol}, "
                        f"from_port={from_port}, to_port={to_port}, cidr={canonical_cidr}"
                    )

        # Update the security group's rules
        sg.ingress_rules = rules_to_keep

        return {"rule_ids": [r.rule_id for r in removed_rules]}

    @tool
    def delete_security_group(self, group_id: str) -> dict:
        """Deletes a security group.

        Fails with DependencyViolation if any non-terminated instance references
        this group.

        Args:
            group_id: Security group ID to delete.

        Returns:
            Dictionary indicating success.
        """
        sg = self._get_security_group(group_id)
        if sg is None:
            raise ValueError(f"Security group '{group_id}' not found")

        # Cannot delete default security group
        if group_id == self.config.default_sg_id:
            raise ValueError(f"Cannot delete the default security group '{group_id}'")

        # Check for dependent instances
        if self._check_dependency_on_sg(group_id):
            raise ValueError(
                f"DependencyViolation: Cannot delete security group '{group_id}': "
                f"it is referenced by one or more non-terminated instances"
            )

        del self.config.security_groups[group_id]
        return {"return": True}

    @tool
    def delete_key_pair(self, key_name: str) -> dict:
        """Deletes a key pair.

        Fails with DependencyViolation if any non-terminated instance references
        this key pair.

        Args:
            key_name: Key pair name to delete.

        Returns:
            Dictionary indicating success.
        """
        kp = self._get_key_pair(key_name)
        if kp is None:
            raise ValueError(f"Key pair '{key_name}' not found")

        # Check for dependent instances
        if self._check_dependency_on_key(key_name):
            raise ValueError(
                f"DependencyViolation: Cannot delete key pair '{key_name}': "
                f"it is referenced by one or more non-terminated instances"
            )

        del self.config.key_pairs[key_name]
        return {"return": True}

    @tool
    def create_key_pair(self, key_name: str) -> dict:
        """Creates an SSH key pair.

        Name must be unique. Returns the private key material (shown once) and
        fingerprint.

        Args:
            key_name: Name (1-255 characters, alphanumeric and hyphens, unique).

        Returns:
            Dictionary with key_name, key_fingerprint, and key_material.
        """
        # Validate key_name
        if not key_name or len(key_name) > 255:
            raise ValueError("Key name must be 1-255 characters")
        if not re.match(r"^[a-zA-Z0-9\-]+$", key_name):
            raise ValueError("Key name must contain only alphanumeric characters and hyphens")

        # Check uniqueness
        if key_name in self.config.key_pairs:
            raise ValueError(f"Key pair '{key_name}' already exists")

        # Generate fingerprint (simulated SHA-1 fingerprint)
        fingerprint = ":".join(f"{random.randint(0,255):02x}" for _ in range(20))

        # Generate mock PEM private key
        key_material = (
            "-----BEGIN RSA PRIVATE KEY-----\n"
            + "\n".join(
                "".join(random.choices(string.ascii_letters + string.digits + "+/", k=64))
                for _ in range(20)
            )
            + "\n-----END RSA PRIVATE KEY-----"
        )

        kp = KeyPair(
            key_name=key_name,
            key_fingerprint=fingerprint,
            key_material=key_material,
            tags={}
        )
        self.config.key_pairs[key_name] = kp

        return {
            "key_name": key_name,
            "key_fingerprint": fingerprint,
            "key_material": key_material
        }

    @tool
    def describe_key_pairs(self, key_names: Optional[List[str]] = None) -> dict:
        """Lists key pairs.

        Filters by key_names. Returns names and fingerprints (private key
        material never returned).

        Args:
            key_names: Filter by key names. Empty list returns all.

        Returns:
            Dictionary with 'key_pairs' list.
        """
        if key_names is None:
            key_names = []

        if key_names:
            result = [kp for kname, kp in self.config.key_pairs.items() if kname in key_names]
        else:
            result = list(self.config.key_pairs.values())

        # Return key_pairs without key_material (for describe - never returned)
        return {
            "key_pairs": [
                {
                    "key_name": kp.key_name,
                    "key_fingerprint": kp.key_fingerprint,
                    "tags": kp.tags
                }
                for kp in result
            ]
        }

    @tool
    def describe_images(
        self,
        image_ids: Optional[List[str]] = None,
        owners: Optional[List[str]] = None
    ) -> dict:
        """Lists available AMIs (pre-populated reference data).

        Filters by image_ids or owners.

        Args:
            image_ids: Filter by AMI IDs. Empty returns all.
            owners: Filter by owner (e.g., amazon, self).

        Returns:
            Dictionary with 'images' list.
        """
        if image_ids is None:
            image_ids = []
        if owners is None:
            owners = []

        result = list(self.config.images.values())

        if image_ids:
            result = [ami for ami in result if ami.image_id in image_ids]

        if owners:
            # Simple owner filtering: we don't have owner info in Ami model,
            # so we just return all if "amazon" or "self" is specified (simplified)
            pass

        return {"images": [ami.model_dump() for ami in result]}

    @tool
    def describe_instance_types(
        self,
        instance_types: Optional[List[str]] = None
    ) -> dict:
        """Lists available instance types with specifications.

        Filters by instance type names.

        Args:
            instance_types: Filter by instance type (e.g., t2.micro). Empty returns all.

        Returns:
            Dictionary with 'instance_types' list.
        """
        if instance_types is None:
            instance_types = []

        if instance_types:
            result = [it for it_name, it in self.config.instance_types.items() if it_name in instance_types]
        else:
            result = list(self.config.instance_types.values())

        return {"instance_types": [it.model_dump() for it in result]}


TOOL_CLASS = CloudInfraManager
