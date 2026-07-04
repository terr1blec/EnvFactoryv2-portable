
from __future__ import annotations

import hashlib
import random
import re
import secrets
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, PrivateAttr

from src.utils.decorator import tool

# ---------- Database Schema ----------

class Region(BaseModel):
    """A geographic region."""
    region_id: str = Field(..., description="Unique region identifier (e.g., us-east-1)")
    name: str = Field(..., description="Human-readable name")
    zones: List[str] = Field(default_factory=list, description="Zone IDs in this region")


class Zone(BaseModel):
    """An availability zone within a region."""
    zone_id: str = Field(..., description="e.g., us-east-1a")
    region_id: str = Field(..., description="Parent region")
    available: bool = Field(default=True, description="Whether the zone is accepting resources")


class MachineType(BaseModel):
    """An instance machine type / hardware profile."""
    machine_type_id: str = Field(..., description="e.g., t3.micro")
    family: str = Field(..., description="One of: t3, m6i, c6i, r6i, i3")
    vcpu_count: int = Field(..., ge=1, le=128, description="Number of virtual CPUs (1-128)")
    memory_gib: float = Field(..., ge=0.5, le=1024, description="Memory in GiB (0.5-1024)")
    max_volumes: int = Field(..., ge=1, le=128, description="Max attachable EBS volumes (1-128)")
    max_iops: int = Field(..., ge=0, description="Max IOPS the instance supports")


class KeyPair(BaseModel):
    """An SSH key pair."""
    key_pair_id: str = Field(..., description="Auto-generated, e.g., kp-...")
    name: str = Field(..., min_length=1, max_length=64, description="Friendly name (1-64 chars, unique per project)")
    public_key: str = Field(..., description="RSA 2048-bit, base64")
    fingerprint: str = Field(..., description="SHA-256 fingerprint of public key")
    created_at: str = Field(..., description="Creation timestamp")


class SecurityGroup(BaseModel):
    """A security group acting as a virtual firewall."""
    security_group_id: str = Field(..., description="Auto-generated, e.g., sg-...")
    name: str = Field(..., min_length=1, max_length=255, description="1-255 chars, unique per VPC, not starting with sg-")
    description: str = Field(default="", max_length=255, description="Max 255 chars")
    vpc_id: str = Field(default="default", description="Default VPC")
    created_at: str = Field(..., description="Creation timestamp")


class SecurityGroupRule(BaseModel):
    """A single rule within a security group."""
    rule_id: str = Field(..., description="Auto-generated, e.g., sgr-...")
    security_group_id: str = Field(..., description="Parent security group")
    direction: str = Field(..., description="ingress or egress")
    protocol: str = Field(..., description="tcp, udp, icmp, or -1 (all)")
    from_port: int = Field(default=0, ge=0, le=65535, description="Start of port range (0-65535, 0 = all)")
    to_port: int = Field(default=0, ge=0, le=65535, description="End of port range")
    cidr_ipv4: str = Field(default="", description="Source/dest IPv4 CIDR")
    cidr_ipv6: str = Field(default="", description="Source/dest IPv6 CIDR")
    source_group_id: str = Field(default="", description="Reference another SG as source")


class Image(BaseModel):
    """An Amazon Machine Image (AMI)."""
    image_id: str = Field(..., description="Auto-generated, e.g., ami-...")
    name: str = Field(..., min_length=3, max_length=128, description="3-128 chars")
    description: str = Field(default="", max_length=255, description="Max 255 chars, default empty")
    architecture: str = Field(default="x86_64", description="x86_64, arm64, or i386")
    root_device_name: str = Field(default="/dev/sda1", description="Default /dev/sda1")
    source_snapshot_id: str = Field(default="", description="Snapshot used, may be empty")
    source_instance_id: str = Field(default="", description="Instance used, may be empty")
    state: str = Field(default="pending", description="pending, available, failed, or deregistered")
    created_at: str = Field(..., description="Creation timestamp")


class Volume(BaseModel):
    """An EBS volume."""
    volume_id: str = Field(..., description="Auto-generated, e.g., vol-...")
    size_gib: int = Field(..., ge=1, description="Size in GiB")
    volume_type: str = Field(..., description="gp2, gp3, io1, io2, st1, sc1")
    iops: int = Field(default=0, ge=0, description="Provisioned IOPS, required for io1/io2")
    throughput_mib: int = Field(default=0, ge=0, description="Throughput in MiB/s (gp3 only)")
    zone_id: str = Field(..., description="Zone where volume lives")
    state: str = Field(default="creating", description="creating, available, in-use, deleting, deleted, error")
    encrypted: bool = Field(default=False, description="Whether volume is encrypted")
    source_snapshot_id: str = Field(default="", description="Snapshot restored from")
    created_at: str = Field(..., description="Creation timestamp")
    attached_instance_id: str = Field(default="", description="Currently attached instance")
    attachment_state: str = Field(default="detached", description="attaching, attached, detaching, detached")


class Snapshot(BaseModel):
    """An EBS snapshot."""
    snapshot_id: str = Field(..., description="Auto-generated, e.g., snap-...")
    volume_id: str = Field(..., description="Source volume")
    description: str = Field(default="", max_length=255, description="Max 255 chars, default empty")
    state: str = Field(default="pending", description="pending, completed, error")
    size_gib: int = Field(..., ge=1, description="Size of source volume")
    encrypted: bool = Field(default=False, description="Inherited from volume")
    created_at: str = Field(..., description="Creation timestamp")


class Instance(BaseModel):
    """A virtual machine instance."""
    instance_id: str = Field(..., description="Auto-generated, e.g., i-...")
    name: str = Field(..., min_length=1, max_length=63, description="1-63 chars, lowercase alphanumeric and hyphens")
    machine_type_id: str = Field(..., description="Reference to MachineType")
    zone_id: str = Field(..., description="Deployment zone")
    image_id: str = Field(..., description="Boot AMI")
    key_pair_id: str = Field(default="", description="SSH key, may be empty")
    security_group_ids: List[str] = Field(default_factory=lambda: ["default"], description="Attached security groups")
    state: str = Field(default="pending", description="pending, running, stopping, stopped, shutting-down, terminated")
    private_ip: str = Field(default="", description="Auto-assigned private IPv4")
    public_ip: str = Field(default="", description="Assigned public IPv4, may be empty")
    disable_api_termination: bool = Field(default=False, description="Termination protection flag")
    instance_initiated_shutdown_behavior: str = Field(default="stop", description="stop or terminate")
    created_at: str = Field(..., description="Launch timestamp")
    launch_time: str = Field(default="", description="Time instance entered running")


class Vpc(BaseModel):
    """A virtual private cloud."""
    vpc_id: str = Field(..., description="e.g., default")
    cidr_block: str = Field(default="10.0.0.0/16", description="IP address range")


class CloudVMScenario(BaseModel):
    """Top-level scenario holding the full cloud infrastructure state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as an ISO-8601 string")
    regions: Dict[str, Region] = Field(default_factory=dict, description="Regions keyed by region_id")
    zones: Dict[str, Zone] = Field(default_factory=dict, description="Zones keyed by zone_id")
    machine_types: Dict[str, MachineType] = Field(default_factory=dict, description="Machine types keyed by machine_type_id")
    key_pairs: Dict[str, KeyPair] = Field(default_factory=dict, description="Key pairs keyed by key_pair_id")
    security_groups: Dict[str, SecurityGroup] = Field(default_factory=dict, description="Security groups keyed by security_group_id")
    security_group_rules: Dict[str, SecurityGroupRule] = Field(default_factory=dict, description="Rules keyed by rule_id")
    images: Dict[str, Image] = Field(default_factory=dict, description="Images keyed by image_id")
    volumes: Dict[str, Volume] = Field(default_factory=dict, description="Volumes keyed by volume_id")
    snapshots: Dict[str, Snapshot] = Field(default_factory=dict, description="Snapshots keyed by snapshot_id")
    instances: Dict[str, Instance] = Field(default_factory=dict, description="Instances keyed by instance_id")
    vpcs: Dict[str, Vpc] = Field(default_factory=dict, description="VPCs keyed by vpc_id")
    # Private attribute for ID counters (not a Field)
    _id_counters: Dict[str, int] = PrivateAttr(default_factory=lambda: {
        "i": 0, "vol": 0, "snap": 0, "ami": 0, "sg": 0, "sgr": 0, "kp": 0
    })


DATABASE_SCHEMA = [
    Region, Zone, MachineType, KeyPair, SecurityGroup, SecurityGroupRule,
    Image, Volume, Snapshot, Instance, Vpc, CloudVMScenario
]


# ---------- Environment Class ----------

class CloudVM:
    """Cloud infrastructure management environment for provisioning and managing
    virtual machines, block storage, snapshots, images, security groups, and key pairs."""

    def __init__(self, config: dict):
        self.config = CloudVMScenario(**config)
        self._ensure_defaults()

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _next_id(self, prefix: str) -> str:
        """Generate the next sequential ID for a given resource prefix."""
        self.config._id_counters[prefix] += 1
        n = self.config._id_counters[prefix]
        return f"{prefix}-{n:017d}"

    def _gen_private_ip(self) -> str:
        """Generate a random private IPv4 in 10.x.x.x range."""
        return f"10.{random.randint(0, 255)}.{random.randint(0, 255)}.{random.randint(1, 254)}"

    def _gen_public_ip(self) -> str:
        """Generate a random public IPv4."""
        while True:
            a = random.randint(1, 223)
            if a == 10:
                continue
            if a == 172 and random.randint(0, 1) == 0:
                continue
            if a == 192:
                continue
            b = random.randint(0, 255)
            c = random.randint(0, 255)
            d = random.randint(1, 254)
            return f"{a}.{b}.{c}.{d}"

    def _gen_fingerprint(self, public_key: str) -> str:
        """Generate a SHA-256 fingerprint for a public key."""
        return hashlib.sha256(public_key.encode()).hexdigest()

    def _gen_private_key_material(self) -> str:
        """Simulate generating RSA 2048-bit key material."""
        return "-----BEGIN RSA PRIVATE KEY-----\n" + secrets.token_hex(256) + "\n-----END RSA PRIVATE KEY-----"

    def _gen_public_key_material(self) -> str:
        """Simulate generating RSA 2048-bit public key."""
        return "ssh-rsa " + secrets.token_hex(128)

    def _instance_count_by_family_in_zone(self, family: str, zone_id: str) -> int:
        """Count instances of a machine family in a zone."""
        mt_ids = {mt_id for mt_id, mt in self.config.machine_types.items() if mt.family == family}
        count = 0
        for inst in self.config.instances.values():
            if inst.zone_id == zone_id and inst.machine_type_id in mt_ids and inst.state not in ("terminated", "shutting-down"):
                count += 1
        return count

    def _total_instances(self) -> int:
        """Count non-terminated instances."""
        return sum(1 for i in self.config.instances.values() if i.state not in ("terminated", "shutting-down"))

    def _total_volumes(self) -> int:
        """Count non-deleted volumes."""
        return sum(1 for v in self.config.volumes.values() if v.state != "deleted")

    def _total_snapshot_storage_gib(self) -> int:
        """Total snapshot storage in GiB."""
        return sum(s.size_gib for s in self.config.snapshots.values() if s.state in ("pending", "completed"))

    def _total_images(self) -> int:
        """Count non-deregistered images."""
        return sum(1 for img in self.config.images.values() if img.state != "deregistered")

    def _total_key_pairs(self) -> int:
        return len(self.config.key_pairs)

    def _sg_count_by_vpc(self, vpc_id: str) -> int:
        return sum(1 for sg in self.config.security_groups.values() if sg.vpc_id == vpc_id)

    def _attached_volume_count(self, instance_id: str) -> int:
        return sum(1 for v in self.config.volumes.values()
                   if v.attached_instance_id == instance_id and v.state == "in-use")

    def _is_root_volume(self, volume: Volume, instance: Instance) -> bool:
        """Check if a volume is the root volume of its attached instance."""
        if not volume.source_snapshot_id:
            return False
        img = self.config.images.get(instance.image_id)
        if img and img.source_snapshot_id == volume.source_snapshot_id:
            return True
        return False

    def _ensure_defaults(self):
        """Populate default infrastructure (regions, zones, machine types, VPC, default SG)."""
        # Default VPC
        if "default" not in self.config.vpcs:
            self.config.vpcs["default"] = Vpc(vpc_id="default", cidr_block="10.0.0.0/16")

        # Default security group
        has_default_sg = any(sg.name == "default" for sg in self.config.security_groups.values())
        if not has_default_sg:
            sg_id = self._next_id("sg")
            self.config.security_groups[sg_id] = SecurityGroup(
                security_group_id=sg_id,
                name="default",
                description="Default security group",
                vpc_id="default",
                created_at=self.config.current_time
            )
            # Default outbound rule: allow all
            sgr_id = self._next_id("sgr")
            self.config.security_group_rules[sgr_id] = SecurityGroupRule(
                rule_id=sgr_id,
                security_group_id=sg_id,
                direction="egress",
                protocol="-1",
                from_port=0,
                to_port=65535,
                cidr_ipv4="0.0.0.0/0",
                cidr_ipv6="",
                source_group_id=""
            )

        # Default regions and zones
        default_region_data = [
            ("us-east-1", "US East (N. Virginia)", ["us-east-1a", "us-east-1b", "us-east-1c"]),
            ("us-west-2", "US West (Oregon)", ["us-west-2a", "us-west-2b"]),
            ("eu-west-1", "EU (Ireland)", ["eu-west-1a", "eu-west-1b"]),
        ]
        for rid, rname, zids in default_region_data:
            if rid not in self.config.regions:
                self.config.regions[rid] = Region(region_id=rid, name=rname, zones=zids)
            for zid in zids:
                if zid not in self.config.zones:
                    self.config.zones[zid] = Zone(zone_id=zid, region_id=rid, available=True)

        # Default machine types
        default_machine_types = [
            MachineType(machine_type_id="t3.micro", family="t3", vcpu_count=2, memory_gib=1.0, max_volumes=3, max_iops=5000),
            MachineType(machine_type_id="t3.small", family="t3", vcpu_count=2, memory_gib=2.0, max_volumes=3, max_iops=5000),
            MachineType(machine_type_id="t3.medium", family="t3", vcpu_count=2, memory_gib=4.0, max_volumes=3, max_iops=5000),
            MachineType(machine_type_id="m6i.large", family="m6i", vcpu_count=2, memory_gib=8.0, max_volumes=8, max_iops=16000),
            MachineType(machine_type_id="m6i.xlarge", family="m6i", vcpu_count=4, memory_gib=16.0, max_volumes=8, max_iops=16000),
            MachineType(machine_type_id="c6i.large", family="c6i", vcpu_count=2, memory_gib=4.0, max_volumes=4, max_iops=10000),
            MachineType(machine_type_id="c6i.xlarge", family="c6i", vcpu_count=4, memory_gib=8.0, max_volumes=4, max_iops=10000),
            MachineType(machine_type_id="r6i.large", family="r6i", vcpu_count=2, memory_gib=16.0, max_volumes=4, max_iops=10000),
            MachineType(machine_type_id="i3.large", family="i3", vcpu_count=2, memory_gib=15.25, max_volumes=5, max_iops=15000),
        ]
        for mt in default_machine_types:
            if mt.machine_type_id not in self.config.machine_types:
                self.config.machine_types[mt.machine_type_id] = mt

    def _validate_volume_size(self, size_gib: int, volume_type: str) -> tuple:
        """Validate volume size against type constraints. Returns (valid, message)."""
        limits = {
            "gp2": (1, 16384),
            "gp3": (1, 65536),
            "io1": (4, 16384),
            "io2": (4, 65536),
            "st1": (125, 16384),
            "sc1": (125, 16384),
        }
        lo, hi = limits.get(volume_type, (1, 16384))
        if size_gib < lo or size_gib > hi:
            return False, f"Size {size_gib} GiB out of range [{lo}, {hi}] for type {volume_type}"
        return True, ""

    def _validate_iops_ratio(self, size_gib: int, volume_type: str, iops: int) -> tuple:
        """Validate IOPS to size ratio. Returns (valid, message)."""
        if volume_type == "io1" and iops > size_gib * 50:
            return False, f"IOPS {iops} exceeds 50:1 ratio for io1 (max {size_gib * 50})"
        if volume_type == "io2" and iops > size_gib * 500:
            return False, f"IOPS {iops} exceeds 500:1 ratio for io2 (max {size_gib * 500})"
        return True, ""

    # ------------------------------------------------------------------
    # Instance tools
    # ------------------------------------------------------------------

    @tool
    def run_instances(
        self,
        image_id: str,
        instance_type: str,
        zone_id: str,
        key_pair_id: str = "",
        security_group_ids: List[str] = None,
        min_count: int = 1,
        max_count: int = 1,
        disable_api_termination: bool = False,
        instance_initiated_shutdown_behavior: str = "stop",
        name: str = ""
    ) -> dict:
        """Launches one or more instances from an AMI.

        Args:
            image_id: AMI to boot from.
            instance_type: Machine type (e.g., t3.micro).
            zone_id: Target zone.
            key_pair_id: SSH key name (may be empty).
            security_group_ids: Security groups (default ['default']).
            min_count: Min instances to launch.
            max_count: Max instances to launch.
            disable_api_termination: Enables termination protection.
            instance_initiated_shutdown_behavior: 'stop' or 'terminate'.
            name: Instance name (auto-generated if omitted).

        Returns:
            Dictionary with launched instance IDs and details.
        """
        if security_group_ids is None:
            security_group_ids = ["default"]

        # Validate image
        if image_id not in self.config.images:
            return {"error": f"Image {image_id} not found"}
        image = self.config.images[image_id]
        if image.state != "available":
            return {"error": f"Image {image_id} is not available (state: {image.state})"}

        # Validate machine type
        if instance_type not in self.config.machine_types:
            return {"error": f"Machine type {instance_type} not found"}
        machine_type = self.config.machine_types[instance_type]

        # Validate zone
        if zone_id not in self.config.zones:
            return {"error": f"Zone {zone_id} not found"}
        zone = self.config.zones[zone_id]
        if not zone.available:
            return {"error": f"Zone {zone_id} is not available"}

        # Validate key pair
        if key_pair_id and key_pair_id not in self.config.key_pairs:
            return {"error": f"Key pair {key_pair_id} not found"}

        # Validate security groups exist
        for sg_ref in security_group_ids:
            found = sg_ref in self.config.security_groups
            if not found:
                for sg in self.config.security_groups.values():
                    if sg.name == sg_ref:
                        found = True
                        break
            if not found:
                return {"error": f"Security group {sg_ref} not found"}

        # Determine count
        count = max(min(min_count, max_count), 1)

        # Check total instance limit (50)
        if self._total_instances() + count > 50:
            return {"error": "Maximum of 50 instances across all zones exceeded"}

        # Check family-per-zone limit (20)
        family_count = self._instance_count_by_family_in_zone(machine_type.family, zone_id)
        if family_count + count > 20:
            return {"error": f"InsufficientInstanceCapacity: max 20 instances of family {machine_type.family} in zone {zone_id}"}

        # Resolve security group IDs
        resolved_sg_ids = []
        for sg_ref in security_group_ids:
            if sg_ref in self.config.security_groups:
                resolved_sg_ids.append(sg_ref)
            else:
                for sg in self.config.security_groups.values():
                    if sg.name == sg_ref:
                        resolved_sg_ids.append(sg.security_group_id)
                        break

        launched = []
        for i in range(count):
            inst_id = self._next_id("i")
            inst_name = name if name else f"instance-{inst_id[-6:]}"

            # Check name uniqueness
            for existing in self.config.instances.values():
                if existing.name == inst_name and existing.state not in ("terminated", "shutting-down"):
                    inst_name = f"{inst_name}-{i + 2}"

            instance = Instance(
                instance_id=inst_id,
                name=inst_name,
                machine_type_id=instance_type,
                zone_id=zone_id,
                image_id=image_id,
                key_pair_id=key_pair_id,
                security_group_ids=resolved_sg_ids,
                state="pending",
                private_ip=self._gen_private_ip(),
                public_ip=self._gen_public_ip(),
                disable_api_termination=disable_api_termination,
                instance_initiated_shutdown_behavior=instance_initiated_shutdown_behavior,
                created_at=self.config.current_time,
                launch_time=""
            )
            self.config.instances[inst_id] = instance
            # Simulate: pending -> running
            instance.state = "running"
            instance.launch_time = self.config.current_time
            launched.append({
                "instance_id": inst_id,
                "name": inst_name,
                "state": instance.state,
                "private_ip": instance.private_ip,
                "public_ip": instance.public_ip
            })

        return {"launched": launched, "count": len(launched)}

    @tool
    def stop_instances(self, instance_ids: List[str], force: bool = False) -> dict:
        """Stops running instances.

        Args:
            instance_ids: Instances to stop.
            force: Force stop (bypasses graceful shutdown).

        Returns:
            Dictionary with stopping instance IDs and previous states.
        """
        results = []
        for iid in instance_ids:
            if iid not in self.config.instances:
                results.append({"instance_id": iid, "error": "Instance not found"})
                continue
            inst = self.config.instances[iid]
            if inst.state == "running":
                inst.state = "stopping"
                inst.state = "stopped"
                results.append({"instance_id": iid, "previous_state": "running", "current_state": "stopped"})
            elif inst.state == "stopped":
                results.append({"instance_id": iid, "previous_state": "stopped", "current_state": "stopped", "note": "Already stopped"})
            else:
                results.append({"instance_id": iid, "error": f"Cannot stop instance in state {inst.state}"})
        return {"results": results}

    @tool
    def start_instances(self, instance_ids: List[str]) -> dict:
        """Starts stopped instances.

        Args:
            instance_ids: Instances to start.

        Returns:
            Dictionary with starting instance IDs and previous states.
        """
        results = []
        for iid in instance_ids:
            if iid not in self.config.instances:
                results.append({"instance_id": iid, "error": "Instance not found"})
                continue
            inst = self.config.instances[iid]
            if inst.state == "stopped":
                inst.state = "pending"
                inst.state = "running"
                inst.launch_time = self.config.current_time
                results.append({"instance_id": iid, "previous_state": "stopped", "current_state": "running"})
            elif inst.state == "running":
                results.append({"instance_id": iid, "previous_state": "running", "current_state": "running", "note": "Already running"})
            else:
                results.append({"instance_id": iid, "error": f"Cannot start instance in state {inst.state}"})
        return {"results": results}

    @tool
    def reboot_instances(self, instance_ids: List[str]) -> dict:
        """Reboots running instances. Instance stays on same host; state remains running.

        Args:
            instance_ids: Instances to reboot.

        Returns:
            Dictionary with rebooted instance IDs.
        """
        results = []
        for iid in instance_ids:
            if iid not in self.config.instances:
                results.append({"instance_id": iid, "error": "Instance not found"})
                continue
            inst = self.config.instances[iid]
            if inst.state == "running":
                results.append({"instance_id": iid, "state": "running", "note": "Rebooted successfully"})
            else:
                results.append({"instance_id": iid, "error": f"Cannot reboot instance in state {inst.state}"})
        return {"results": results}

    @tool
    def terminate_instances(self, instance_ids: List[str]) -> dict:
        """Terminates instances.

        Args:
            instance_ids: Instances to terminate.

        Returns:
            Dictionary with terminated instance IDs.
        """
        results = []
        for iid in instance_ids:
            if iid not in self.config.instances:
                results.append({"instance_id": iid, "error": "Instance not found"})
                continue
            inst = self.config.instances[iid]
            if inst.disable_api_termination:
                results.append({"instance_id": iid, "error": "disable_api_termination is true; modify attribute first"})
                continue
            if inst.state in ("terminated", "shutting-down"):
                results.append({"instance_id": iid, "error": f"Instance already in state {inst.state}"})
                continue
            inst.state = "shutting-down"
            inst.state = "terminated"
            inst.public_ip = ""

            # Delete root volumes (whose source_snapshot_id matches the image's source_snapshot_id)
            image = self.config.images.get(inst.image_id)
            root_snap_id = image.source_snapshot_id if image else ""
            for vid, vol in list(self.config.volumes.items()):
                if vol.attached_instance_id == iid and root_snap_id and vol.source_snapshot_id == root_snap_id:
                    vol.state = "deleted"
                    vol.attachment_state = "detached"
                    vol.attached_instance_id = ""
                elif vol.attached_instance_id == iid:
                    # Detach non-root volumes
                    vol.attachment_state = "detached"
                    vol.attached_instance_id = ""
                    vol.state = "available"

            results.append({"instance_id": iid, "state": "terminated"})
        return {"results": results}

    @tool
    def describe_instances(self, instance_ids: List[str] = None, filters: Dict[str, Any] = None) -> dict:
        """Returns information about instances, optionally filtered by IDs or filters.

        Args:
            instance_ids: Filter by IDs.
            filters: Filter by state, zone, etc.

        Returns:
            Dictionary with matching instances.
        """
        if filters is None:
            filters = {}
        result = {}
        for iid, inst in self.config.instances.items():
            if instance_ids and iid not in instance_ids:
                continue
            match = True
            for key, val in filters.items():
                if key == "state" and inst.state != val:
                    match = False
                elif key == "zone_id" and inst.zone_id != val:
                    match = False
                elif key == "instance_type" and inst.machine_type_id != val:
                    match = False
                elif key == "image_id" and inst.image_id != val:
                    match = False
                if not match:
                    break
            if match:
                result[iid] = inst.model_dump()
        return {"instances": result}

    @tool
    def modify_instance_attribute(self, instance_id: str, attribute: str, value: str | bool | list) -> dict:
        """Modifies a single instance attribute.

        Args:
            instance_id: Target instance.
            attribute: One of: disable_api_termination, instance_initiated_shutdown_behavior, security_groups.
            value: New value.

        Returns:
            Dictionary with the updated attribute.
        """
        if instance_id not in self.config.instances:
            return {"error": f"Instance {instance_id} not found"}
        inst = self.config.instances[instance_id]

        if attribute == "disable_api_termination":
            inst.disable_api_termination = bool(value)
            return {"instance_id": instance_id, "disable_api_termination": inst.disable_api_termination}

        elif attribute == "instance_initiated_shutdown_behavior":
            if value not in ("stop", "terminate"):
                return {"error": "Value must be 'stop' or 'terminate'"}
            inst.instance_initiated_shutdown_behavior = value
            return {"instance_id": instance_id, "instance_initiated_shutdown_behavior": inst.instance_initiated_shutdown_behavior}

        elif attribute == "security_groups":
            if inst.state not in ("running", "stopped"):
                return {"error": "Instance must be in running or stopped state to modify security groups"}
            if isinstance(value, list):
                resolved = []
                for sg_ref in value:
                    if sg_ref in self.config.security_groups:
                        resolved.append(sg_ref)
                    else:
                        found = False
                        for sg in self.config.security_groups.values():
                            if sg.name == sg_ref:
                                resolved.append(sg.security_group_id)
                                found = True
                                break
                        if not found:
                            return {"error": f"Security group {sg_ref} not found"}
                inst.security_group_ids = resolved
                return {"instance_id": instance_id, "security_group_ids": inst.security_group_ids}
            return {"error": "Value must be a list of security group IDs or names"}

        elif attribute == "instance_type":
            if inst.state != "stopped":
                return {"error": "Instance must be in stopped state to modify instance type"}
            if value not in self.config.machine_types:
                return {"error": f"Machine type {value} not found"}
            inst.machine_type_id = value
            return {"instance_id": instance_id, "machine_type_id": inst.machine_type_id}

        else:
            return {"error": f"Unknown attribute: {attribute}"}

    # ------------------------------------------------------------------
    # Volume tools
    # ------------------------------------------------------------------

    @tool
    def create_volume(
        self,
        zone_id: str,
        size_gib: int = 0,
        volume_type: str = "gp2",
        iops: int = 0,
        throughput_mib: int = 0,
        snapshot_id: str = "",
        encrypted: bool = False
    ) -> dict:
        """Creates a new EBS volume. Can restore from snapshot.

        Args:
            zone_id: Zone for the volume.
            size_gib: Size in GiB (required if no snapshot).
            volume_type: Volume type (default gp2).
            iops: Provisioned IOPS (io1/io2/gp3).
            throughput_mib: Throughput MiB/s (gp3).
            snapshot_id: Snapshot to restore from.
            encrypted: Enable encryption.

        Returns:
            Dictionary with the created volume details.
        """
        if zone_id not in self.config.zones:
            return {"error": f"Zone {zone_id} not found"}

        if self._total_volumes() >= 100:
            return {"error": "Maximum of 100 volumes across all zones exceeded"}

        # Restore from snapshot
        if snapshot_id:
            if snapshot_id not in self.config.snapshots:
                return {"error": f"Snapshot {snapshot_id} not found"}
            snap = self.config.snapshots[snapshot_id]
            if snap.state != "completed":
                return {"error": f"Snapshot {snapshot_id} is not completed (state: {snap.state})"}
            if size_gib < snap.size_gib:
                return {"error": f"Volume size {size_gib} GiB cannot be smaller than snapshot size {snap.size_gib} GiB"}
            if snap.encrypted and not encrypted:
                return {"error": "Volume created from encrypted snapshot must also be encrypted"}
            final_size = max(size_gib, snap.size_gib)
            final_encrypted = encrypted or snap.encrypted
        else:
            if size_gib <= 0:
                return {"error": "size_gib is required when not restoring from snapshot"}
            final_size = size_gib
            final_encrypted = encrypted

        # Validate size
        valid, msg = self._validate_volume_size(final_size, volume_type)
        if not valid:
            return {"error": msg}

        # Default IOPS/throughput based on type
        if volume_type == "gp2":
            if iops == 0:
                iops = min(final_size * 3, 16000)
        if volume_type in ("io1", "io2"):
            if iops == 0:
                return {"error": "iops is required for io1/io2 volumes"}
        if volume_type == "gp3":
            if iops == 0:
                iops = 3000
            if throughput_mib == 0:
                throughput_mib = 125

        # Validate IOPS ratio
        valid, msg = self._validate_iops_ratio(final_size, volume_type, iops)
        if not valid:
            return {"error": msg}

        # Validate gp3 throughput
        if volume_type == "gp3":
            if throughput_mib < 125 or throughput_mib > 2000:
                return {"error": "gp3 throughput must be between 125 and 2000 MiB/s"}
            if throughput_mib > (iops // 4) + 125:
                return {"error": f"gp3 throughput {throughput_mib} exceeds (iops/4)+125 = {(iops // 4) + 125}"}

        vid = self._next_id("vol")
        volume = Volume(
            volume_id=vid,
            size_gib=final_size,
            volume_type=volume_type,
            iops=iops,
            throughput_mib=throughput_mib if volume_type == "gp3" else 0,
            zone_id=zone_id,
            state="creating",
            encrypted=final_encrypted,
            source_snapshot_id=snapshot_id,
            created_at=self.config.current_time,
            attached_instance_id="",
            attachment_state="detached"
        )
        volume.state = "available"
        self.config.volumes[vid] = volume
        return {"volume": volume.model_dump()}

    @tool
    def attach_volume(self, volume_id: str, instance_id: str, device_name: str) -> dict:
        """Attaches a volume to an instance. Both must be in same zone.

        Args:
            volume_id: Volume to attach.
            instance_id: Instance to attach to.
            device_name: e.g., /dev/sdh.

        Returns:
            Dictionary with attachment details.
        """
        if volume_id not in self.config.volumes:
            return {"error": f"Volume {volume_id} not found"}
        if instance_id not in self.config.instances:
            return {"error": f"Instance {instance_id} not found"}

        vol = self.config.volumes[volume_id]
        inst = self.config.instances[instance_id]

        # Zone check
        if vol.zone_id != inst.zone_id:
            return {"error": f"ZoneMismatch: volume zone {vol.zone_id} != instance zone {inst.zone_id}"}

        # Volume state
        if vol.state != "available":
            return {"error": f"Volume {volume_id} is not available (state: {vol.state})"}

        # Instance state
        if inst.state not in ("running", "stopped"):
            return {"error": f"Instance {instance_id} is not running or stopped (state: {inst.state})"}

        # Check max volumes for machine type
        mt = self.config.machine_types.get(inst.machine_type_id)
        if mt:
            attached_count = self._attached_volume_count(instance_id)
            if attached_count >= mt.max_volumes:
                return {"error": f"Instance {instance_id} already has {attached_count} volumes attached (max {mt.max_volumes})"}

        vol.attached_instance_id = instance_id
        vol.attachment_state = "attached"
        vol.state = "in-use"
        return {"volume_id": volume_id, "instance_id": instance_id, "device": device_name, "state": vol.state}

    @tool
    def detach_volume(self, volume_id: str, instance_id: str = "", force: bool = False) -> dict:
        """Detaches a volume. Volume transitions in-use -> detaching -> available.

        Args:
            volume_id: Volume to detach.
            instance_id: Instance to detach from (default currently attached).
            force: Force detachment.

        Returns:
            Dictionary with detachment details.
        """
        if volume_id not in self.config.volumes:
            return {"error": f"Volume {volume_id} not found"}

        vol = self.config.volumes[volume_id]

        if vol.state != "in-use":
            return {"error": f"Volume {volume_id} is not in-use (state: {vol.state})"}

        target_instance_id = instance_id or vol.attached_instance_id
        if target_instance_id not in self.config.instances:
            return {"error": f"Instance {target_instance_id} not found"}

        inst = self.config.instances[target_instance_id]

        # Root volume cannot be detached while instance is running or stopped
        if self._is_root_volume(vol, inst):
            if inst.state in ("running", "stopped"):
                return {"error": "Root volume cannot be detached while instance is running or stopped; terminate the instance first"}

        vol.attachment_state = "detached"
        vol.attached_instance_id = ""
        vol.state = "available"
        return {"volume_id": volume_id, "instance_id": target_instance_id, "state": vol.state}

    @tool
    def delete_volume(self, volume_id: str) -> dict:
        """Deletes a volume. Volume must be in available state.

        Args:
            volume_id: Volume to delete.

        Returns:
            Dictionary with deletion status.
        """
        if volume_id not in self.config.volumes:
            return {"error": f"Volume {volume_id} not found"}

        vol = self.config.volumes[volume_id]
        if vol.state == "in-use":
            return {"error": f"Volume {volume_id} is in-use; detach first"}
        if vol.state == "deleted":
            return {"error": f"Volume {volume_id} is already deleted"}

        vol.state = "deleted"
        vol.attachment_state = "detached"
        vol.attached_instance_id = ""
        return {"volume_id": volume_id, "state": "deleted"}

    @tool
    def describe_volumes(self, volume_ids: List[str] = None) -> dict:
        """Returns information about volumes, optionally filtered by IDs.

        Args:
            volume_ids: Filter by IDs.

        Returns:
            Dictionary with matching volumes.
        """
        result = {}
        for vid, vol in self.config.volumes.items():
            if volume_ids and vid not in volume_ids:
                continue
            result[vid] = vol.model_dump()
        return {"volumes": result}

    # ------------------------------------------------------------------
    # Snapshot tools
    # ------------------------------------------------------------------

    @tool
    def create_snapshot(self, volume_id: str, description: str = "") -> dict:
        """Creates a snapshot from a volume. Warning if volume is in-use.

        Args:
            volume_id: Source volume.
            description: Description.

        Returns:
            Dictionary with snapshot details and optional warning.
        """
        if volume_id not in self.config.volumes:
            return {"error": f"Volume {volume_id} not found"}

        vol = self.config.volumes[volume_id]
        if vol.state == "deleted":
            return {"error": f"Volume {volume_id} is in deleted state"}

        # Check total snapshot storage (10 TiB = 10240 GiB)
        if self._total_snapshot_storage_gib() + vol.size_gib > 10240:
            return {"error": "Maximum of 10 TiB of snapshot storage exceeded"}

        warning = None
        if vol.state == "in-use":
            warning = "Snapshot may be crash-consistent only (volume is in-use)"

        sid = self._next_id("snap")
        snapshot = Snapshot(
            snapshot_id=sid,
            volume_id=volume_id,
            description=description,
            state="pending",
            size_gib=vol.size_gib,
            encrypted=vol.encrypted,
            created_at=self.config.current_time
        )
        snapshot.state = "completed"
        self.config.snapshots[sid] = snapshot

        result: dict = {"snapshot": snapshot.model_dump()}
        if warning:
            result["warning"] = warning
        return result

    @tool
    def delete_snapshot(self, snapshot_id: str) -> dict:
        """Deletes a snapshot. Fails if referenced by an available image.

        Args:
            snapshot_id: Snapshot to delete.

        Returns:
            Dictionary with deletion status.
        """
        if snapshot_id not in self.config.snapshots:
            return {"error": f"Snapshot {snapshot_id} not found"}

        snap = self.config.snapshots[snapshot_id]

        if snap.state not in ("completed", "error"):
            return {"error": f"Cannot delete snapshot in state {snap.state}"}

        # Check if referenced by any available image
        for img in self.config.images.values():
            if img.source_snapshot_id == snapshot_id and img.state == "available":
                return {"error": f"Snapshot {snapshot_id} is referenced by available image {img.image_id}"}

        del self.config.snapshots[snapshot_id]
        return {"snapshot_id": snapshot_id, "deleted": True}

    @tool
    def describe_snapshots(self, snapshot_ids: List[str] = None, volume_id: str = "") -> dict:
        """Returns information about snapshots, optionally filtered by IDs or volume.

        Args:
            snapshot_ids: Filter by IDs.
            volume_id: Filter by source volume.

        Returns:
            Dictionary with matching snapshots.
        """
        result = {}
        for sid, snap in self.config.snapshots.items():
            if snapshot_ids and sid not in snapshot_ids:
                continue
            if volume_id and snap.volume_id != volume_id:
                continue
            result[sid] = snap.model_dump()
        return {"snapshots": result}

    # ------------------------------------------------------------------
    # Image tools
    # ------------------------------------------------------------------

    @tool
    def register_image(
        self,
        name: str,
        snapshot_id: str,
        description: str = "",
        architecture: str = "x86_64",
        root_device_name: str = "/dev/sda1"
    ) -> dict:
        """Registers an AMI from a root volume snapshot.

        Args:
            name: Image name (3-128 chars).
            snapshot_id: Root device snapshot.
            description: Description.
            architecture: Architecture (x86_64, arm64, i386).
            root_device_name: Root device name.

        Returns:
            Dictionary with registered image details.
        """
        if len(name) < 3 or len(name) > 128:
            return {"error": "Image name must be 3-128 characters"}

        for img in self.config.images.values():
            if img.name == name and img.state != "deregistered":
                return {"error": f"Image name '{name}' already exists"}

        if self._total_images() >= 20:
            return {"error": "Maximum of 20 images in the project"}

        if snapshot_id not in self.config.snapshots:
            return {"error": f"Snapshot {snapshot_id} not found"}
        snap = self.config.snapshots[snapshot_id]
        if snap.state != "completed":
            return {"error": f"Snapshot {snapshot_id} is not completed (state: {snap.state})"}

        if architecture not in ("x86_64", "arm64", "i386"):
            return {"error": f"Invalid architecture: {architecture}"}

        aid = self._next_id("ami")
        image = Image(
            image_id=aid,
            name=name,
            description=description,
            architecture=architecture,
            root_device_name=root_device_name,
            source_snapshot_id=snapshot_id,
            source_instance_id="",
            state="pending",
            created_at=self.config.current_time
        )
        image.state = "available"
        self.config.images[aid] = image
        return {"image": image.model_dump()}

    @tool
    def create_image(
        self,
        instance_id: str,
        name: str,
        description: str = "",
        no_reboot: bool = False
    ) -> dict:
        """Creates an AMI from a running or stopped instance.

        Args:
            instance_id: Source instance.
            name: Image name.
            description: Description.
            no_reboot: Skip graceful shutdown.

        Returns:
            Dictionary with created image details.
        """
        if instance_id not in self.config.instances:
            return {"error": f"Instance {instance_id} not found"}

        inst = self.config.instances[instance_id]
        if inst.state not in ("running", "stopped"):
            return {"error": f"Instance must be running or stopped (state: {inst.state})"}

        if len(name) < 3 or len(name) > 128:
            return {"error": "Image name must be 3-128 characters"}

        for img in self.config.images.values():
            if img.name == name and img.state != "deregistered":
                return {"error": f"Image name '{name}' already exists"}

        if self._total_images() >= 20:
            return {"error": "Maximum of 20 images in the project"}

        # If no_reboot is False and running, stop and restart
        if not no_reboot and inst.state == "running":
            inst.state = "stopped"
            inst.state = "running"
            inst.launch_time = self.config.current_time

        # Look up the source image
        source_image = self.config.images.get(inst.image_id)
        root_snap_id = source_image.source_snapshot_id if source_image else ""

        # Find root volume
        root_vol = None
        for vol in self.config.volumes.values():
            if (vol.attached_instance_id == instance_id
                    and root_snap_id
                    and vol.source_snapshot_id == root_snap_id):
                root_vol = vol
                break

        if root_vol:
            snap_result = self.create_snapshot(root_vol.volume_id, f"Snapshot for AMI {name} from {instance_id}")
            if "error" in snap_result:
                return snap_result
            new_snap_id = snap_result["snapshot"]["snapshot_id"]
        else:
            if root_snap_id and root_snap_id in self.config.snapshots:
                new_snap_id = root_snap_id
            else:
                return {"error": "No root volume snapshot available for this instance"}

        aid = self._next_id("ami")
        img = Image(
            image_id=aid,
            name=name,
            description=description,
            architecture=source_image.architecture if source_image else "x86_64",
            root_device_name=source_image.root_device_name if source_image else "/dev/sda1",
            source_snapshot_id=new_snap_id,
            source_instance_id=instance_id,
            state="pending",
            created_at=self.config.current_time
        )
        img.state = "available"
        self.config.images[aid] = img
        return {"image": img.model_dump()}

    @tool
    def deregister_image(self, image_id: str) -> dict:
        """Deregisters an AMI. State changes to deregistered.

        Args:
            image_id: Image to deregister.

        Returns:
            Dictionary with deregistration status.
        """
        if image_id not in self.config.images:
            return {"error": f"Image {image_id} not found"}

        img = self.config.images[image_id]
        if img.state == "deregistered":
            return {"error": f"Image {image_id} is already deregistered"}

        img.state = "deregistered"
        return {"image_id": image_id, "state": "deregistered"}

    @tool
    def describe_images(self, image_ids: List[str] = None) -> dict:
        """Returns information about images, optionally filtered by IDs.

        Args:
            image_ids: Filter by IDs.

        Returns:
            Dictionary with matching images.
        """
        result = {}
        for aid, img in self.config.images.items():
            if image_ids and aid not in image_ids:
                continue
            result[aid] = img.model_dump()
        return {"images": result}

    # ------------------------------------------------------------------
    # Security Group tools
    # ------------------------------------------------------------------

    @tool
    def create_security_group(self, name: str, description: str) -> dict:
        """Creates a security group. Initially denies all inbound, allows all outbound.

        Args:
            name: Group name (unique per VPC).
            description: Description.

        Returns:
            Dictionary with created security group details.
        """
        if len(name) < 1 or len(name) > 255:
            return {"error": "Name must be 1-255 characters"}
        if name.startswith("sg-"):
            return {"error": "Name cannot start with 'sg-'"}

        for sg in self.config.security_groups.values():
            if sg.name == name and sg.vpc_id == "default":
                return {"error": f"Security group name '{name}' already exists in VPC default"}

        if self._sg_count_by_vpc("default") >= 50:
            return {"error": "Maximum of 50 security groups per VPC"}

        sg_id = self._next_id("sg")
        sg = SecurityGroup(
            security_group_id=sg_id,
            name=name,
            description=description,
            vpc_id="default",
            created_at=self.config.current_time
        )
        self.config.security_groups[sg_id] = sg

        # Add default outbound rule (allow all)
        sgr_id = self._next_id("sgr")
        rule = SecurityGroupRule(
            rule_id=sgr_id,
            security_group_id=sg_id,
            direction="egress",
            protocol="-1",
            from_port=0,
            to_port=65535,
            cidr_ipv4="0.0.0.0/0",
            cidr_ipv6="",
            source_group_id=""
        )
        self.config.security_group_rules[sgr_id] = rule

        return {"security_group": sg.model_dump()}

    @tool
    def delete_security_group(self, security_group_id: str) -> dict:
        """Deletes a security group. Must not be referenced or associated.

        Args:
            security_group_id: Group to delete.

        Returns:
            Dictionary with deletion status.
        """
        if security_group_id not in self.config.security_groups:
            return {"error": f"Security group {security_group_id} not found"}

        sg = self.config.security_groups[security_group_id]
        if sg.name == "default":
            return {"error": "Cannot delete the default security group"}

        # Check if referenced as source in any other SG rule
        for rule in self.config.security_group_rules.values():
            if rule.source_group_id == security_group_id:
                return {"error": f"Security group {security_group_id} is referenced by rule {rule.rule_id}"}

        # Check if associated with any running or stopped instance
        for inst in self.config.instances.values():
            if inst.state in ("running", "stopped") and security_group_id in inst.security_group_ids:
                return {"error": f"Security group {security_group_id} is associated with instance {inst.instance_id}"}

        # Delete all rules belonging to this SG
        for rid in list(self.config.security_group_rules.keys()):
            if self.config.security_group_rules[rid].security_group_id == security_group_id:
                del self.config.security_group_rules[rid]

        del self.config.security_groups[security_group_id]
        return {"security_group_id": security_group_id, "deleted": True}

    def _add_rule(
        self,
        security_group_id: str,
        direction: str,
        protocol: str,
        from_port: int = 0,
        to_port: int = 0,
        cidr_ipv4: str = "",
        cidr_ipv6: str = "",
        source_group_id: str = ""
    ) -> dict:
        """Internal helper to add a security group rule."""
        if security_group_id not in self.config.security_groups:
            return {"error": f"Security group {security_group_id} not found"}

        if protocol not in ("tcp", "udp", "icmp", "-1"):
            return {"error": f"Invalid protocol: {protocol}"}

        if from_port < 0 or from_port > 65535:
            return {"error": "from_port must be 0-65535"}
        if to_port < 0 or to_port > 65535:
            return {"error": "to_port must be 0-65535"}

        if not cidr_ipv4 and not cidr_ipv6 and not source_group_id:
            return {"error": "At least one of cidr_ipv4, cidr_ipv6, or source_group_id must be specified"}

        # Check rule count limit (60 per direction)
        ingress_count = sum(1 for r in self.config.security_group_rules.values()
                           if r.security_group_id == security_group_id and r.direction == "ingress")
        egress_count = sum(1 for r in self.config.security_group_rules.values()
                          if r.security_group_id == security_group_id and r.direction == "egress")
        if direction == "ingress" and ingress_count >= 60:
            return {"error": "Maximum of 60 ingress rules per security group"}
        if direction == "egress" and egress_count >= 60:
            return {"error": "Maximum of 60 egress rules per security group"}

        if source_group_id and source_group_id not in self.config.security_groups:
            return {"error": f"Source/destination security group {source_group_id} not found"}

        sgr_id = self._next_id("sgr")
        rule = SecurityGroupRule(
            rule_id=sgr_id,
            security_group_id=security_group_id,
            direction=direction,
            protocol=protocol,
            from_port=from_port,
            to_port=to_port,
            cidr_ipv4=cidr_ipv4,
            cidr_ipv6=cidr_ipv6,
            source_group_id=source_group_id
        )
        self.config.security_group_rules[sgr_id] = rule
        return {"rule": rule.model_dump()}

    def _remove_rule(
        self,
        security_group_id: str,
        direction: str,
        protocol: str,
        from_port: int = 0,
        to_port: int = 0,
        cidr_ipv4: str = "",
        cidr_ipv6: str = "",
        source_group_id: str = ""
    ) -> dict:
        """Internal helper to remove a security group rule."""
        if security_group_id not in self.config.security_groups:
            return {"error": f"Security group {security_group_id} not found"}

        for rid, rule in list(self.config.security_group_rules.items()):
            if (rule.security_group_id == security_group_id
                    and rule.direction == direction
                    and rule.protocol == protocol
                    and rule.from_port == from_port
                    and rule.to_port == to_port
                    and rule.cidr_ipv4 == cidr_ipv4
                    and rule.cidr_ipv6 == cidr_ipv6
                    and rule.source_group_id == source_group_id):
                del self.config.security_group_rules[rid]
                return {"rule_id": rid, "revoked": True}
        return {"error": "No matching rule found"}

    @tool
    def authorize_security_group_ingress(
        self,
        security_group_id: str,
        protocol: str,
        from_port: int = 0,
        to_port: int = 0,
        cidr_ipv4: str = "",
        cidr_ipv6: str = "",
        source_group_id: str = ""
    ) -> dict:
        """Adds an inbound rule.

        Args:
            security_group_id: Target group.
            protocol: tcp, udp, icmp, or -1.
            from_port: Start of port range.
            to_port: End of port range.
            cidr_ipv4: Source CIDR.
            cidr_ipv6: Source IPv6 CIDR.
            source_group_id: Source security group.

        Returns:
            Dictionary with the added rule.
        """
        return self._add_rule(
            security_group_id=security_group_id,
            direction="ingress",
            protocol=protocol,
            from_port=from_port,
            to_port=to_port,
            cidr_ipv4=cidr_ipv4,
            cidr_ipv6=cidr_ipv6,
            source_group_id=source_group_id
        )

    @tool
    def revoke_security_group_ingress(
        self,
        security_group_id: str,
        protocol: str,
        from_port: int = 0,
        to_port: int = 0,
        cidr_ipv4: str = "",
        cidr_ipv6: str = "",
        source_group_id: str = ""
    ) -> dict:
        """Removes an inbound rule matching the specified parameters.

        Args:
            security_group_id: Target group.
            protocol: tcp, udp, icmp, or -1.
            from_port: Start of port range.
            to_port: End of port range.
            cidr_ipv4: Source CIDR.
            cidr_ipv6: Source IPv6 CIDR.
            source_group_id: Source security group.

        Returns:
            Dictionary with the revocation status.
        """
        return self._remove_rule(
            security_group_id=security_group_id,
            direction="ingress",
            protocol=protocol,
            from_port=from_port,
            to_port=to_port,
            cidr_ipv4=cidr_ipv4,
            cidr_ipv6=cidr_ipv6,
            source_group_id=source_group_id
        )

    @tool
    def authorize_security_group_egress(
        self,
        security_group_id: str,
        protocol: str,
        from_port: int = 0,
        to_port: int = 0,
        cidr_ipv4: str = "",
        cidr_ipv6: str = "",
        source_group_id: str = ""
    ) -> dict:
        """Adds an outbound rule.

        Args:
            security_group_id: Target group.
            protocol: tcp, udp, icmp, or -1.
            from_port: Start of port range.
            to_port: End of port range.
            cidr_ipv4: Destination CIDR.
            cidr_ipv6: Destination IPv6 CIDR.
            source_group_id: Destination security group.

        Returns:
            Dictionary with the added rule.
        """
        return self._add_rule(
            security_group_id=security_group_id,
            direction="egress",
            protocol=protocol,
            from_port=from_port,
            to_port=to_port,
            cidr_ipv4=cidr_ipv4,
            cidr_ipv6=cidr_ipv6,
            source_group_id=source_group_id
        )

    @tool
    def revoke_security_group_egress(
        self,
        security_group_id: str,
        protocol: str,
        from_port: int = 0,
        to_port: int = 0,
        cidr_ipv4: str = "",
        cidr_ipv6: str = "",
        source_group_id: str = ""
    ) -> dict:
        """Removes an outbound rule matching the specified parameters.

        Args:
            security_group_id: Target group.
            protocol: tcp, udp, icmp, or -1.
            from_port: Start of port range.
            to_port: End of port range.
            cidr_ipv4: Destination CIDR.
            cidr_ipv6: Destination IPv6 CIDR.
            source_group_id: Destination security group.

        Returns:
            Dictionary with the revocation status.
        """
        return self._remove_rule(
            security_group_id=security_group_id,
            direction="egress",
            protocol=protocol,
            from_port=from_port,
            to_port=to_port,
            cidr_ipv4=cidr_ipv4,
            cidr_ipv6=cidr_ipv6,
            source_group_id=source_group_id
        )

    @tool
    def describe_security_groups(self, security_group_ids: List[str] = None) -> dict:
        """Returns information about security groups with their rules.

        Args:
            security_group_ids: Filter by IDs.

        Returns:
            Dictionary with matching security groups and their rules.
        """
        result = {}
        for sg_id, sg in self.config.security_groups.items():
            if security_group_ids and sg_id not in security_group_ids:
                continue
            sg_data = sg.model_dump()
            sg_data["rules"] = []
            for rule in self.config.security_group_rules.values():
                if rule.security_group_id == sg_id:
                    sg_data["rules"].append(rule.model_dump())
            result[sg_id] = sg_data
        return {"security_groups": result}

    # ------------------------------------------------------------------
    # Key Pair tools
    # ------------------------------------------------------------------

    @tool
    def create_key_pair(self, name: str) -> dict:
        """Creates a new RSA key pair. Returns private key material (shown only once).

        Args:
            name: Key name (unique).

        Returns:
            Dictionary with key pair details and private key material.
        """
        if len(name) < 1 or len(name) > 64:
            return {"error": "Key name must be 1-64 characters"}

        for kp in self.config.key_pairs.values():
            if kp.name == name:
                return {"error": f"Key pair '{name}' already exists"}

        if self._total_key_pairs() >= 50:
            return {"error": "Maximum of 50 key pairs in the project"}

        public_key = self._gen_public_key_material()
        private_key = self._gen_private_key_material()

        kp_id = self._next_id("kp")
        kp = KeyPair(
            key_pair_id=kp_id,
            name=name,
            public_key=public_key,
            fingerprint=self._gen_fingerprint(public_key),
            created_at=self.config.current_time
        )
        self.config.key_pairs[kp_id] = kp

        result = kp.model_dump()
        result["private_key_material"] = private_key
        return result

    @tool
    def import_key_pair(self, name: str, public_key_material: str) -> dict:
        """Imports an existing public key.

        Args:
            name: Key name.
            public_key_material: Base64-encoded RSA public key.

        Returns:
            Dictionary with imported key pair details.
        """
        if len(name) < 1 or len(name) > 64:
            return {"error": "Key name must be 1-64 characters"}

        for kp in self.config.key_pairs.values():
            if kp.name == name:
                return {"error": f"Key pair '{name}' already exists"}

        if self._total_key_pairs() >= 50:
            return {"error": "Maximum of 50 key pairs in the project"}

        kp_id = self._next_id("kp")
        kp = KeyPair(
            key_pair_id=kp_id,
            name=name,
            public_key=public_key_material,
            fingerprint=self._gen_fingerprint(public_key_material),
            created_at=self.config.current_time
        )
        self.config.key_pairs[kp_id] = kp
        return {"key_pair": kp.model_dump()}

    @tool
    def delete_key_pair(self, key_pair_id: str) -> dict:
        """Deletes a key pair. Existing instances using this key continue to run.

        Args:
            key_pair_id: Key to delete.

        Returns:
            Dictionary with deletion status.
        """
        if key_pair_id not in self.config.key_pairs:
            return {"error": f"Key pair {key_pair_id} not found"}

        del self.config.key_pairs[key_pair_id]
        return {"key_pair_id": key_pair_id, "deleted": True}

    @tool
    def describe_key_pairs(self, key_pair_ids: List[str] = None) -> dict:
        """Returns information about key pairs (without private key material).

        Args:
            key_pair_ids: Filter by IDs.

        Returns:
            Dictionary with matching key pairs.
        """
        result = {}
        for kp_id, kp in self.config.key_pairs.items():
            if key_pair_ids and kp_id not in key_pair_ids:
                continue
            result[kp_id] = kp.model_dump()
        return {"key_pairs": result}


TOOL_CLASS = CloudVM
