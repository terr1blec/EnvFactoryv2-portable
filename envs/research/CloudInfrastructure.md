# CloudInfrastructure — Full Research Report

## 1. Existing-Environment Analysis

### Covered Domains

| Domain | Environments | Depth |
|---|---|---|
| **travel** | ActivityBooking, CarRental, CorporateTravelBooking, FlightBooking, HotelBooking | 5 environments — very saturated |
| **finance** | PaymentProcessing | 1 environment — thin |

### Gaps Identified

1. **Domain gaps** — Entire domains have zero coverage: `resource`, `health`, `business`, `security`, `legal`, `gaming`, `social_media`, `energy`, `environment`, `agriculture`
2. **Counterpart gap** — PaymentProcessing has no upstream billing/invoicing counterpart
3. **Complexity type gap** — All existing environments are **booking/payment**-style CRUD systems with search→reserve→pay→cancel flows. None test **dependency-graph reasoning** where deleting one resource fails because another resource references it. None test **state-transition orchestration** with asynchrony (pending→running→stopping→stopped).

### What's Missing Most

The biggest gap is a system whose difficulty comes from **resource topology and dependency ordering** rather than pricing rules, policy enforcement, or cancellation penalty math. All existing travel+finance environments are "search → pick → book → pay → cancel." A cloud infrastructure environment would force an agent to reason about what depends on what, in what order operations must happen, and why an operation fails (DependencyViolation).

## 2. Proposed Research Directions

### Direction A — CloudInfrastructure (Domain: resource)
A simulated AWS-like cloud platform where users manage VPCs, subnets, security groups, EC2 instances, EBS volumes, and snapshots. Resources have rich lifecycle states, dependencies on other resources, and quota limits. Deleting a VPC requires deleting all subnets, security groups, instances, and network interfaces first — the agent must reason about the dependency graph.

**Why**: Completely new domain (resource). Fundamentally different complexity type — not pricing/policy math but **topological reasoning and state-machine orchestration**. Highly realistic and well-documented (AWS, GCP, Azure all have excellent API docs).

### Direction B — InvoicingAndBilling (Domain: finance/business)
A billing platform with invoices, credit notes, recurring subscriptions, usage tracking, tax computation (multi-jurisdiction), dunning, and revenue recognition. The natural upstream counterpart to PaymentProcessing.

**Why**: Adjacent to PaymentProcessing, tests accounting rules and proration logic. But the complexity type (formulaic calculations, date arithmetic) is similar to existing travel environments.

### Direction C — EventTicketing (Domain: travel/gaming)
A concert/sports/conference ticketing platform with seat maps (venue layouts), dynamic pricing, ticket transfers/resale, VIP packages, and queue management.

**Why**: Richer variant of ActivityBooking, but stays in the saturated travel domain.

### Commitment

I commit to **CloudInfrastructure** (domain: resource). It is the only direction that opens a new domain and introduces a fundamentally different reasoning challenge (dependency-graph topology + state-machine orchestration) that none of the existing environments test.

## 3. Overview

CloudInfrastructure simulates an AWS-like cloud provider. Users create a virtual private cloud (VPC), divide it into subnets (each in a specific availability zone), define security groups with ingress/egress rules, launch EC2 instances into subnets, attach EBS block-storage volumes, and create snapshots for backup.

### Core Resources and Relationships

```
Region (container)
 └── VPC (virtual network boundary)
      ├── Subnet (IP range in one AZ)
      ├── SecurityGroup (firewall rules)
      │    └── SecurityGroupRule (inbound/outbound)
      ├── Instance (virtual machine, in one subnet)
      │    └── VolumeAttachment (links Volume → Instance)
      ├── Volume (block storage, in one AZ)
      │    └── Snapshot (point-in-time backup of a Volume)
      └── KeyPair (SSH public key for instance access)
```

**Key relationships:**
- A VPC **contains** subnets, security groups, instances, and volumes (by AZ)
- A subnet **belongs to** exactly one VPC and one availability zone
- An instance **launches into** one subnet, but can have multiple security groups
- A volume **attaches to** at most one instance (or up to 16 with multi-attach); the volume and instance must be in the same AZ
- A security group rule **references** a source/destination CIDR, a port range, and optionally another security group
- A snapshot **is created from** a volume; you can create a volume from a snapshot

## 4. Research Findings

### Instance Lifecycle (from AWS EC2 docs)

The EC2 instance lifecycle has 6 states:
- **pending** → instance is launching, not billable
- **running** → instance is ready, billable
- **stopping** → instance shutting down, not billable (except hibernation)
- **stopped** → instance shut down, can be started later, not billable (EBS storage still billed)
- **shutting-down** → instance terminating, not billable
- **terminated** → instance deleted, cannot be recovered, not billable

Transitions: pending → running → stopping → stopped → pending (start again) or shutting-down → terminated

**Critical rules from AWS:**
- You cannot stop an instance with instance-store root volume (only EBS-backed)
- You cannot terminate an instance with termination protection enabled
- Stopping does not preserve instance-store data; starting moves to a new host
- Private IPv4 and Elastic IP are preserved across stop/start; public IPv4 changes
- Billing stops at "stopping" state (except hibernation)
- Each stop→start incurs a minimum 1-minute billing charge

### VPC & Subnet Dependencies (from AWS VPC docs)

**To delete a VPC you must first delete (in order):**
1. All EC2 instances in the VPC
2. All network interfaces (ENIs) in the VPC (including those attached to instances)
3. All security groups (except default) — but only if no rules reference them
4. All subnets
5. All route tables (except main) — but main can only be deleted with the VPC
6. All internet/NAT/VPN gateways attached
7. Only then can the VPC be deleted

**To delete a security group:**
1. The SG must not be associated with any resource (instances, ENIs)
2. The SG must not be referenced by any rule in another SG
3. The SG must not be the default SG for the VPC

**Subnet deletion requires:**
- No network interfaces present in the subnet (i.e., all instances in the subnet must be terminated)

### Security Group Rules (from AWS docs)

- A security group has separate inbound and outbound rule sets
- Each rule specifies: protocol (tcp/udp/icmp/-1), port range (or single port), and source (CIDR, prefix list, or security group ID)
- Default: all outbound traffic allowed, no inbound traffic
- Up to 60 inbound + 60 outbound rules per SG (adjustable)
- Rules are **permissive** (allow only; no deny rules)

### EBS Volume Lifecycle (from AWS EBS docs)

States: `creating` → `available` → `in-use` → `available` (after detach) → `deleting` → `deleted`

Key rules:
- A volume can only attach to instances in the **same availability zone**
- A volume can only be deleted when in `available` state (not attached)
- Root volumes: default `deleteOnTermination=true`; additional volumes: default `false`
- Volume types: gp2, gp3 (general purpose SSD), io1, io2 (provisioned IOPS), st1 (throughput HDD), sc1 (cold HDD)

### Service Quotas (from AWS docs)

| Resource | Default Quota |
|---|---|
| VPCs per Region | 5 |
| Subnets per VPC | 200 |
| Security groups per Region | 2,500 |
| Rules per security group (inbound or outbound) | 60 |
| Security groups per network interface | 5 |
| Elastic IPs per Region | 5 |
| Instances per Region | varies by vCPU (e.g., 5-20 for t2.micro) |

## 5. Entities

### Region
A geographical region containing resources. Immutable reference data.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| region_name | string | PK; one of: us-east-1, us-west-2, eu-west-1, eu-central-1, ap-southeast-1 | — | AWS-style region code |
| display_name | string | max 100 chars | — | Human-readable name (e.g., "US East (N. Virginia)") |
| is_active | boolean | — | true | Whether new resources can be created here |

### AvailabilityZone
An isolated location within a region.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| zone_id | string | PK; pattern `{region}{letter}` e.g. us-east-1a | — | AZ identifier |
| region_name | string | FK → Region.region_name | — | Parent region |
| is_active | boolean | — | true | Whether new resources can use this AZ |

### Vpc
A logically isolated virtual network.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| vpc_id | string | PK; auto-generated prefix `vpc-` + 8 hex chars | — | Unique identifier |
| name | string | max 128 chars | null | User-assigned name tag |
| cidr_block | string | Valid IPv4 CIDR (e.g., 10.0.0.0/16); /16 to /28 | — | Primary IPv4 CIDR block |
| region_name | string | FK → Region.region_name | — | Region this VPC lives in |
| state | string | pending, available | pending | Current lifecycle state |
| instance_tenancy | string | default, dedicated | default | Tenancy of launched instances |
| is_default | boolean | — | false | Whether this is the region default VPC |
| enable_dns_support | boolean | — | true | DNS resolution enabled |
| enable_dns_hostnames | boolean | — | false | DNS hostnames assigned |
| created_at | string | ISO 8601 timestamp | — | Creation time |

### Subnet
A segmented IP range within a VPC, tied to one availability zone.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| subnet_id | string | PK; auto-generated prefix `subnet-` + 8 hex | — | Unique identifier |
| name | string | max 128 chars | null | User-assigned name tag |
| vpc_id | string | FK → Vpc.vpc_id | — | Parent VPC |
| cidr_block | string | Valid IPv4 CIDR; must be within VPC CIDR; no overlap with other subnets | — | IP range for this subnet |
| availability_zone | string | FK → AvailabilityZone.zone_id | — | AZ where this subnet lives |
| map_public_ip_on_launch | boolean | — | false | Auto-assign public IP to instances |
| available_ip_count | integer | computed | — | Number of usable IPs in the CIDR |
| state | string | pending, available | pending | Lifecycle state |
| created_at | string | ISO 8601 | — | Creation time |

### SecurityGroup
A virtual firewall controlling traffic to/from resources.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| security_group_id | string | PK; auto-generated prefix `sg-` + 8 hex | — | Unique identifier |
| name | string | Unique within VPC; max 255 chars; cannot start with `sg-` | — | Security group name |
| description | string | max 255 chars | — | Human-readable description |
| vpc_id | string | FK → Vpc.vpc_id | — | VPC this SG belongs to |
| is_default | boolean | — | false | Whether this is the VPC default SG |
| created_at | string | ISO 8601 | — | Creation time |

### SecurityGroupRule
A single allow rule for inbound or outbound traffic.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| rule_id | string | PK; auto-generated `sgr-` + 8 hex | — | Unique identifier |
| security_group_id | string | FK → SecurityGroup.security_group_id | — | Parent SG |
| is_egress | boolean | — | false | false=inbound, true=outbound |
| ip_protocol | string | tcp, udp, icmp, -1 (all) | tcp | Protocol |
| from_port | integer | 0-65535 | 0 | Start of port range |
| to_port | integer | 0-65535; must be ≥ from_port | 65535 | End of port range |
| cidr_ipv4 | string | Valid IPv4 CIDR (e.g., "0.0.0.0/0") | null | Source/dest CIDR (one of cidr_ipv4 or referenced_sg_id required) |
| referenced_sg_id | string | FK → SecurityGroup.security_group_id | null | Source/dest SG reference (self-referencing allowed) |
| description | string | max 255 chars | null | Rule description |

### KeyPair
An SSH public key used for instance access.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| key_name | string | PK; unique per region; alphanumeric + hyphens | — | Key pair name |
| public_key | string | SSH RSA public key format; 2048+ bits | — | Public key material |
| fingerprint | string | MD5 hash of public key, computed | — | Key fingerprint (e.g., "12:34:56:78:9a:bc:de:f0:...") |
| created_at | string | ISO 8601 | — | Creation time |

### Instance
A virtual machine (EC2-like).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| instance_id | string | PK; auto-generated prefix `i-` + 8 hex | — | Unique identifier |
| name | string | max 128 chars | null | User-assigned name tag |
| instance_type | string | From reference table (e.g., t2.micro, m5.large) | t2.micro | Hardware specification |
| image_id | string | From reference table (e.g., ami-xxxx) | — | Machine image used to boot |
| state | string | pending, running, stopping, stopped, shutting-down, terminated | pending | Current lifecycle state |
| vpc_id | string | FK → Vpc.vpc_id | — | VPC this instance belongs to |
| subnet_id | string | FK → Subnet.subnet_id | — | Subnet for primary ENI |
| security_group_ids | list[string] | FK → SecurityGroup; max 5 per ENI | — | SGs applied at launch |
| key_name | string | FK → KeyPair.key_name; nullable | null | SSH key for access |
| private_ip_address | string | IPv4; auto-assigned from subnet if not specified | — | Primary private IPv4 |
| public_ip_address | string | IPv4; nullable; assigned if subnet.map_public_ip_on_launch | null | Public IPv4 (changes on stop/start) |
| availability_zone | string | Must match subnet's AZ | — | AZ where the instance runs |
| root_device_type | string | ebs | ebs | Root volume type |
| disable_api_termination | boolean | — | false | Termination protection |
| instance_initiated_shutdown_behavior | string | stop, terminate | stop | Behavior on OS shutdown |
| launch_time | string | ISO 8601 | — | When the instance was launched |
| termination_protection | boolean | — | false | Prevent termination via API |

### Volume
A block storage device (EBS-like).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| volume_id | string | PK; auto-generated prefix `vol-` + 8 hex | — | Unique identifier |
| name | string | max 128 chars | null | User-assigned name tag |
| size_gb | integer | 1-16384 (gp2); 1-65536 (gp3); 4-16384 (io1) | 8 | Size in GiB |
| volume_type | string | gp2, gp3, io1, io2, st1, sc1 | gp2 | Performance type |
| iops | integer | gp3: 3000-80000; io1: 100-64000; io2: 100-256000 | volume-type dependent | Provisioned IOPS |
| throughput | integer | gp3: 125-2000; other types: null | null | MiB/s throughput (gp3 only) |
| availability_zone | string | FK → AvailabilityZone | — | AZ (must match attached instance's AZ) |
| state | string | creating, available, in-use, deleting, deleted, error | creating | Lifecycle state |
| encrypted | boolean | — | false | Whether the volume is encrypted |
| snapshot_id | string | FK → Snapshot.snapshot_id; nullable | null | Source snapshot if created from snapshot |
| multi_attach_enabled | boolean | Only for io1/io2 | false | Allow attach to multiple instances |
| delete_on_termination | boolean | — | true for root, false for additional | Auto-delete when instance terminates |
| created_at | string | ISO 8601 | — | Creation time |

### VolumeAttachment
Links a volume to an instance at a device name.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| attachment_id | string | PK; auto-generated | — | Unique identifier |
| volume_id | string | FK → Volume.volume_id | — | The volume |
| instance_id | string | FK → Instance.instance_id | — | The instance |
| device | string | e.g., /dev/sdf, /dev/sdg, /dev/xvdb | /dev/sdf | Block device name |
| state | string | attaching, attached, detaching, detached | attaching | Attachment state |
| attach_time | string | ISO 8601 | — | When attachment was initiated |
| delete_on_termination | boolean | — | false | Whether to delete volume with instance |

### Snapshot
A point-in-time backup of a volume.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| snapshot_id | string | PK; auto-generated prefix `snap-` + 8 hex | — | Unique identifier |
| name | string | max 128 chars | null | User-assigned name tag |
| volume_id | string | FK → Volume.volume_id | — | Source volume |
| size_gb | integer | 1-65536 | — | Size of the source volume at snapshot time |
| state | string | pending, completed, error | pending | Lifecycle state |
| description | string | max 255 chars | null | User-provided description |
| encrypted | boolean | — | inherited from volume | Encryption status |
| start_time | string | ISO 8601 | — | When snapshot was initiated |
| completed_time | string | ISO 8601; nullable | null | When snapshot completed |

### Tag
A key-value label attached to any resource.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| resource_type | string | vpc, subnet, security_group, instance, volume, snapshot | — | Type of tagged resource |
| resource_id | string | FK to the resource's ID | — | ID of the tagged resource |
| key | string | max 128 chars; unique per resource | — | Tag key |
| value | string | max 256 chars | "" | Tag value |

## 6. Tools

### create_vpc
Creates a VPC with the specified CIDR block. Returns the VPC object.

| Parameter | Type | Default | Description |
|---|---|---|---|
| cidr_block | string | required | IPv4 CIDR (e.g., "10.0.0.0/16"); must be /16 to /28 |
| name | string | null | Name tag |
| instance_tenancy | string | "default" | "default" or "dedicated" |
| enable_dns_support | boolean | true | Enable DNS resolution |
| enable_dns_hostnames | boolean | false | Enable DNS hostnames |

**Behavior:** Validates CIDR format and range. Generates vpc_id. Sets state to `pending`, then transitions to `available`. Creates a default security group and default route table automatically.

**Errors:** `InvalidCidrBlock` (bad CIDR format/range), `VpcLimitExceeded` (quota: 5 VPCs per region).

### delete_vpc
Deletes a VPC. Returns confirmation.

| Parameter | Type | Default | Description |
|---|---|---|---|
| vpc_id | string | required | VPC to delete |

**Behavior:** Checks that VPC has no subnets, no EC2 instances, no security groups (except default which is auto-deleted with VPC), no network interfaces, no attached gateways. If any dependencies exist, fails with `DependencyViolation`.

**Errors:** `DependencyViolation` (subnets, instances, or other resources still exist), `InvalidVpcId.NotFound`.

### describe_vpcs
Lists VPCs with optional filters.

| Parameter | Type | Default | Description |
|---|---|---|---|
| vpc_ids | list[string] | null | Filter by specific VPC IDs |
| filters | dict | null | Key-value filters (e.g., state=available, isDefault=true) |

### create_subnet
Creates a subnet within a VPC.

| Parameter | Type | Default | Description |
|---|---|---|---|
| vpc_id | string | required | Parent VPC |
| cidr_block | string | required | IPv4 CIDR; must be within VPC CIDR |
| availability_zone | string | required | AZ (e.g., "us-east-1a") |
| name | string | null | Name tag |
| map_public_ip_on_launch | boolean | false | Auto-assign public IP |

**Behavior:** Validates CIDR is within VPC CIDR range and doesn't overlap existing subnets. Validates AZ exists in the VPC's region. Creates subnet in `pending` state, then transitions to `available`.

**Errors:** `InvalidCidrBlock` (outside VPC range or overlaps existing), `InvalidAvailabilityZone`, `SubnetLimitExceeded` (200 per VPC).

### delete_subnet
Deletes a subnet.

| Parameter | Type | Default | Description |
|---|---|---|---|
| subnet_id | string | required | Subnet to delete |

**Behavior:** Checks that no instances exist in the subnet (no network interfaces). Fails if any are found.

**Errors:** `DependencyViolation` (instances still running in subnet), `InvalidSubnetId.NotFound`.

### describe_subnets
Lists subnets with optional filters.

| Parameter | Type | Default | Description |
|---|---|---|---|
| subnet_ids | list[string] | null | Filter by specific subnet IDs |
| filters | dict | null | e.g., vpcId, availabilityZone, state |

### create_security_group
Creates a security group.

| Parameter | Type | Default | Description |
|---|---|---|---|
| name | string | required | Unique within VPC; cannot start with "sg-" |
| description | string | required | Max 255 chars |
| vpc_id | string | required | VPC to create in |

**Behavior:** Validates name uniqueness within VPC. Creates empty SG (no inbound rules, default outbound allow-all). Every VPC has a default SG that cannot be deleted.

**Errors:** `InvalidGroup.Duplicate` (name exists in VPC), `SecurityGroupLimitExceeded`.

### delete_security_group
Deletes a security group.

| Parameter | Type | Default | Description |
|---|---|---|---|
| security_group_id | string | required | SG to delete |

**Behavior:** Checks: (1) SG is not the default SG for the VPC; (2) SG is not associated with any resource (instances, ENIs); (3) SG is not referenced by any rule in any other SG. Fails on any of these.

**Errors:** `DependencyViolation` (in use or referenced), `CannotDeleteDefaultSecurityGroup`, `InvalidGroup.NotFound`.

### describe_security_groups
Lists security groups.

| Parameter | Type | Default | Description |
|---|---|---|---|
| security_group_ids | list[string] | null | Filter by IDs |
| filters | dict | null | e.g., vpcId, name, isDefault |

### authorize_security_group_ingress
Adds inbound rules to a security group.

| Parameter | Type | Default | Description |
|---|---|---|---|
| security_group_id | string | required | Target SG |
| rules | list[dict] | required | List of rule objects: {ip_protocol, from_port, to_port, cidr_ipv4? | referenced_sg_id?, description?} |

**Behavior:** Adds each rule. If `referenced_sg_id` is specified, validates the referenced SG exists in the same VPC (self-referencing is allowed).

**Errors:** `InvalidGroup.NotFound`, `InvalidParameterValue` (bad port/protocol), `RulesPerSecurityGroupLimitExceeded` (max 60 inbound), `InvalidSecurityGroup.NotFound` (referenced SG doesn't exist).

### authorize_security_group_egress
Adds outbound rules. Same parameters and behavior as ingress but for egress.

### revoke_security_group_ingress / revoke_security_group_egress
Removes existing rules. Same parameter structure.

### create_key_pair
Creates an SSH key pair.

| Parameter | Type | Default | Description |
|---|---|---|---|
| key_name | string | required | Unique per region; alphanumeric and hyphens |

**Behavior:** Generates an RSA 2048-bit key pair. Returns both the private key (shown once) and public key. Stores the public key.

**Errors:** `InvalidKeyPair.Duplicate`.

### import_key_pair
Imports an existing public key.

| Parameter | Type | Default | Description |
|---|---|---|---|
| key_name | string | required | Unique per region |
| public_key_material | string | required | RSA public key in OpenSSH format |

**Behavior:** Validates public key format. Computes fingerprint.

**Errors:** `InvalidKeyPair.Duplicate`, `InvalidKeyPair.Format`.

### delete_key_pair
Deletes a key pair.

| Parameter | Type | Default | Description |
|---|---|---|---|
| key_name | string | required | Key pair to delete |

**Behavior:** Only allowed if no running instance uses this key. (In real AWS, this is not enforced; but we add this as complexity.)

**Errors:** `DependencyViolation` (instances using this key still running).

### run_instances
Launches one or more EC2 instances.

| Parameter | Type | Default | Description |
|---|---|---|---|
| image_id | string | required | AMI identifier from reference table |
| instance_type | string | "t2.micro" | Hardware type from reference table |
| subnet_id | string | required | Subnet to launch into |
| security_group_ids | list[string] | VPC default SG | SGs to assign (max 5) |
| key_name | string | null | SSH key pair name |
| min_count | integer | 1 | Minimum instances to launch (1-10) |
| max_count | integer | 1 | Maximum instances to launch (1-10) |
| disable_api_termination | boolean | false | Enable termination protection |
| instance_initiated_shutdown_behavior | string | "stop" | "stop" or "terminate" |
| private_ip_address | string | null | Specific primary IPv4 (must be from subnet range) |
| block_device_mappings | list[dict] | null | Additional EBS volumes to attach at launch |
| name | string | null | Name tag |

**Behavior:** Validates image_id and instance_type exist in reference tables. Validates subnet exists and is in `available` state. Validates all SGs belong to the same VPC as the subnet. Checks instance quota. Launches instances: creates in `pending` state, transitions to `running`. Auto-assigns private IP from subnet range. Assigns public IP if subnet.map_public_ip_on_launch is true. Creates a root EBS volume (default 8 GiB gp2).

**Errors:** `InvalidParameterValue` (bad instance_type, image_id), `InvalidSubnetId.NotFound`, `InvalidGroup.NotFound` (SG doesn't exist or wrong VPC), `InstanceLimitExceeded`, `InsufficientInstanceCapacity` (simulated 5% chance).

### stop_instances
Stops one or more running instances.

| Parameter | Type | Default | Description |
|---|---|---|---|
| instance_ids | list[string] | required | Instances to stop |
| force | boolean | false | Force stop (skip OS shutdown) |

**Behavior:** Transition: running → stopping → stopped. Only EBS-backed instances can be stopped. If force=true and instance doesn't gracefully shut down within timeout, force-stop.

**Errors:** `IncorrectInstanceState` (not running), `UnsupportedOperation` (instance-store backed).

### start_instances
Starts one or more stopped instances.

| Parameter | Type | Default | Description |
|---|---|---|---|
| instance_ids | list[string] | required | Instances to start |

**Behavior:** Transition: stopped → pending → running. New public IP may be assigned (if subnet.map_public_ip_on_launch). Private IP and Elastic IP preserved.

**Errors:** `IncorrectInstanceState` (not stopped).

### terminate_instances
Terminates one or more instances.

| Parameter | Type | Default | Description |
|---|---|---|---|
| instance_ids | list[string] | required | Instances to terminate |

**Behavior:** Respects disable_api_termination (termination protection). Transition: running/stopped → shutting-down → terminated. Root volumes with delete_on_termination=true are deleted; other volumes are detached but preserved.

**Errors:** `OperationNotPermitted` (termination protection enabled), `IncorrectInstanceState` (already terminated).

### describe_instances
Lists instances with filters.

| Parameter | Type | Default | Description |
|---|---|---|---|
| instance_ids | list[string] | null | Filter by IDs (including terminated instances, visibile briefly) |
| filters | dict | null | e.g., state, vpcId, subnetId, instanceType |

### create_volume
Creates an EBS volume.

| Parameter | Type | Default | Description |
|---|---|---|---|
| size_gb | integer | 8 | Size in GiB |
| availability_zone | string | required | AZ for the volume |
| volume_type | string | "gp2" | gp2, gp3, io1, io2, st1, sc1 |
| iops | integer | null | Required for io1/io2; optional for gp3 |
| throughput | integer | null | gp3 only; 125-2000 MiB/s |
| snapshot_id | string | null | Create from snapshot (size defaults to snapshot size) |
| encrypted | boolean | false | Encryption at rest |
| name | string | null | Name tag |

**Behavior:** Validates volume type constraints (IOPS ranges, size ranges). Creates in `creating` state, transitions to `available`.

**Errors:** `InvalidParameterValue` (bad volume type, IOPS out of range), `VolumeLimitExceeded`.

### delete_volume
Deletes a volume.

| Parameter | Type | Default | Description |
|---|---|---|---|
| volume_id | string | required | Volume to delete |

**Behavior:** Only allowed when volume state is `available` (not attached). If in `in-use`, fails with `DependencyViolation`.

**Errors:** `DependencyViolation` (volume is attached), `InvalidVolume.NotFound`.

### attach_volume
Attaches a volume to an instance.

| Parameter | Type | Default | Description |
|---|---|---|---|
| volume_id | string | required | Volume to attach |
| instance_id | string | required | Target instance |
| device | string | "/dev/sdf" | Block device name |

**Behavior:** Validates: (1) volume and instance are in the same AZ; (2) volume state is `available`; (3) instance state is `running` or `stopped`; (4) device name is not already in use. State transitions: volume → `attaching` → `in-use`. Creates VolumeAttachment record.

**Errors:** `InvalidParameterValue` (AZ mismatch), `IncorrectInstanceState` (instance not running/stopped), `VolumeInUse` (already attached to another instance, unless multi-attach enabled).

### detach_volume
Detaches a volume from an instance.

| Parameter | Type | Default | Description |
|---|---|---|---|
| volume_id | string | required | Volume to detach |
| instance_id | string | null | Specific instance (for multi-attach) |
| force | boolean | false | Force detachment |

**Behavior:** Volume transitions: `in-use` → `detaching` → `available`. Removes VolumeAttachment record.

### describe_volumes
Lists volumes with filters.

| Parameter | Type | Default | Description |
|---|---|---|---|
| volume_ids | list[string] | null | Filter by IDs |
| filters | dict | null | e.g., state, availabilityZone, instanceId |

### create_snapshot
Creates a snapshot of a volume.

| Parameter | Type | Default | Description |
|---|---|---|---|
| volume_id | string | required | Source volume |
| description | string | null | Description |
| name | string | null | Name tag |

**Behavior:** Creates snapshot in `pending` state. For volumes in-use, snapshots are still allowed (crash-consistent). Transitions to `completed` after a simulated delay.

**Errors:** `InvalidVolume.NotFound`.

### delete_snapshot
Deletes a snapshot.

| Parameter | Type | Default | Description |
|---|---|---|---|
| snapshot_id | string | required | Snapshot to delete |

**Behavior:** Deletes the snapshot regardless of state (pending snapshots can be cancelled).

**Errors:** `InvalidSnapshot.NotFound`.

### describe_snapshots
Lists snapshots with filters.

| Parameter | Type | Default | Description |
|---|---|---|---|
| snapshot_ids | list[string] | null | Filter by IDs |
| filters | dict | null | e.g., volumeId, state |

### create_tags
Adds or overwrites tags on resources.

| Parameter | Type | Default | Description |
|---|---|---|---|
| resources | list[string] | required | Resource IDs to tag (mixed types allowed) |
| tags | dict | required | Key-value pairs (max 50 per resource) |

**Behavior:** Tags are applied to all specified resources. If a key already exists, its value is overwritten.

**Errors:** `InvalidResource.NotFound`.

### delete_tags
Deletes tags from resources.

| Parameter | Type | Default | Description |
|---|---|---|---|
| resources | list[string] | required | Resource IDs |
| keys | list[string] | required | Tag keys to delete |

### describe_tags
Lists tags with filters.

| Parameter | Type | Default | Description |
|---|---|---|---|
| filters | dict | null | e.g., resourceId, key, value |

## 7. Complexity Design

### Resource Lifecycles & State Machines

#### Instance State Machine
```
         run_instances
              │
              ▼
         ┌──────────┐
         │ PENDING  │  (not billed)
         └────┬─────┘
              │ (auto)
              ▼
         ┌──────────┐
    ┌───▶│ RUNNING  │◀─────────────┐  (billed)
    │    └────┬─────┘              │
    │         │ stop_instances     │ start_instances
    │         ▼                    │
    │    ┌──────────┐              │
    │    │ STOPPING │  (not billed)│
    │    └────┬─────┘              │
    │         │ (auto)             │
    │         ▼                    │
    │    ┌──────────┐              │
    │    │ STOPPED  │──────────────┘  (not billed, EBS billed)
    │    └──────────┘
    │
    │    terminate_instances (from running or stopped)
    │         │
    │         ▼
    │    ┌──────────────┐
    │    │ SHUTTING-DOWN│  (not billed)
    │    └──────┬───────┘
    │           │ (auto)
    │           ▼
    │    ┌──────────────┐
    └────│  TERMINATED  │  (not billed, cannot be recovered)
         └──────────────┘
```

#### Volume State Machine
```
create_volume          attach_volume         detach_volume
    │                       │                    │
    ▼                       ▼                    ▼
┌──────────┐        ┌──────────┐          ┌──────────┐
│ CREATING │ ──auto──▶│AVAILABLE│──attach──▶│ IN-USE  │──detach──▶│AVAILABLE│
└──────────┘        └──────────┘          └────┬─────┘          └──────────┘
                     │     ▲                   │                    │
                     │     │                   │ delete_volume      │ delete_volume
                     │     │                   ▼                    ▼
                     │     │              ┌──────────┐         ┌──────────┐
                     │     └──────────────│ DELETING │         │ DELETING │
                     │                    └────┬─────┘         └────┬─────┘
                     │                         │ (auto)            │ (auto)
                     │                         ▼                   ▼
                     │                    ┌──────────┐        ┌──────────┐
                     └───────────────────│  DELETED  │        │  DELETED  │
                                          └──────────┘        └──────────┘
```

### Rules

**R1: VPC deletion dependency chain.** A VPC cannot be deleted until every subnet, security group (except default), EC2 instance, and network interface within it has been deleted. This forces the agent to walk the dependency tree and clean up resources in the correct order.

**R2: Subnet deletion requires empty subnet.** A subnet cannot be deleted while it contains any running or stopped EC2 instances (any network interface). All instances must be terminated first.

**R3: Security group dependency.** A security group cannot be deleted if (a) any EC2 instance is associated with it, or (b) any rule in any other security group references it (e.g., another SG has a rule like `source = sg-xxxxxx`). Self-referencing rules also count.

**R4: Default security group cannot be deleted.** Every VPC has a default security group that is automatically created and cannot be deleted. It is only deleted when the VPC itself is deleted.

**R5: Volume-instance AZ constraint.** A volume can only be attached to an instance in the same availability zone. An agent creating a volume and an instance in different AZs will get an error and must re-create one of them.

**R6: Volume must be detached before deletion.** A volume in `in-use` state cannot be deleted. The agent must first detach it from the instance.

**R7: Stop protection on instances.** An instance with `disable_api_termination=true` cannot be terminated via the API. The agent must first disable termination protection (use `modify_instance_attribute`) and then terminate.

**R8: Instance type compatibility.** Not all instance types support all volume types. For example, `t2.micro` does not support more than 1 attached volume (besides root). This is a simplified constraint but mirrors real AWS Nitro vs. non-Nitro differences.

**R9: Snapshot state progression.** Creating a snapshot from a volume is always permitted (even if the volume is in-use), but the snapshot transitions through `pending` before reaching `completed`. If the volume is deleted before the snapshot completes, the snapshot transitions to `error`.

**R10: CIDR overlap prohibition.** Subnet CIDRs within a VPC must not overlap. The agent must plan IP allocations carefully when creating multiple subnets.

**R11: Public IP on stop/start.** When a running instance is stopped and started again, any auto-assigned public IPv4 address changes. Only Elastic IPs (not implemented in the base set) would persist. This means the agent cannot rely on a public IP address persisting across stop/start cycles.

### Dependencies

**D1: Instance → Subnet.** An instance cannot exist without a subnet. The subnet must be in `available` state. The subnet must exist in the same region. If the subnet is deleted, an error is raised until the instance is terminated first.

**D2: Subnet → VPC.** A subnet belongs to exactly one VPC. The subnet's CIDR must be a subset of the VPC's CIDR.

**D3: Security group → VPC.** A security group belongs to exactly one VPC. All rules referencing other SGs must reference SGs within the same VPC.

**D4: Security group rule → Security group (cross-reference).** A rule can reference another security group as source/destination. This creates a dependency: the referenced SG cannot be deleted while this rule exists.

**D5: Volume → Availability zone.** A volume is created in a specific AZ and can only attach to instances in that same AZ. A volume snapshot stores the source AZ but the resulting volume can be created in any AZ.

**D6: Snapshot → Volume.** A snapshot references its source volume. Deleting the source volume does not delete the snapshot, but if the snapshot was still `pending` when the volume is deleted, it transitions to `error`.

**D7: Instance → Security groups (association).** Each instance must have at least one security group. The associated SGs cannot be deleted while the instance exists.

**D8: Volume → Instance (attachment).** A volume in `in-use` state is linked to an instance. The attachment must be removed before the volume can be deleted or attached elsewhere (unless multi-attach is enabled for io1/io2).

### Constraints

**C1: VPC quota: 5 per region.** An agent cannot create a 6th VPC. They must delete existing VPCs (and their entire dependency tree) first.

**C2: Subnet quota: 200 per VPC.** Realistic upper bound; testing unlikely to hit this but should be present for correctness.

**C3: Security group quota: 2,500 per region.** Realistic upper bound.

**C4: Rules per security group: 60 inbound + 60 outbound.** An agent adding too many rules gets `RulesPerSecurityGroupLimitExceeded`.

**C5: Security groups per instance: 5.** An instance can only have up to 5 security groups assigned.

**C6: Instance quota: 20 instances per region (simplified).** A lower default to make quota limits reachable during testing.

**C7: Volume size: 1 GiB minimum, 16 TiB maximum for gp2.** Enforced on create_volume and create_snapshot (restore).

**C8: Tags per resource: 50 max.** Enforced on create_tags.

**C9: Concurrent snapshot limit: 5 snapshots per volume.** A volume can have at most 5 snapshots being created simultaneously.

**C10: Instance name uniqueness is per-account, not enforced.** Tag-based naming has no uniqueness constraint — the agent must implement their own naming convention (this is realistic: AWS does not enforce unique instance names).

**C11: CIDR blocks per VPC: 5 max (including primary).** An agent can add secondary CIDR blocks (via modify_vpc), but only 5 CIDRs total per VPC.

## 8. Reference Data

### Instance Types (10 entries)

| Type | vCPUs | Memory (GiB) | Network Performance | EBS Optimized |
|---|---|---|---|---|
| t2.micro | 1 | 1 | Low to Moderate | false |
| t2.small | 1 | 2 | Low to Moderate | false |
| t2.medium | 2 | 4 | Low to Moderate | false |
| t2.large | 2 | 8 | Low to Moderate | false |
| m5.large | 2 | 8 | Up to 10 Gbps | true |
| m5.xlarge | 4 | 16 | Up to 10 Gbps | true |
| m5.2xlarge | 8 | 32 | Up to 10 Gbps | true |
| c5.large | 2 | 4 | Up to 10 Gbps | true |
| c5.xlarge | 4 | 8 | Up to 10 Gbps | true |
| r5.large | 2 | 16 | Up to 10 Gbps | true |

### AMI Images (6 entries)

| Image ID | Name | Platform | Root Device Type | Description |
|---|---|---|---|---|
| ami-0abcdef1234567890 | ubuntu-22.04-lts | Linux | ebs | Ubuntu 22.04 LTS (Jammy) |
| ami-1abcdef1234567891 | ubuntu-24.04-lts | Linux | ebs | Ubuntu 24.04 LTS (Noble) |
| ami-2abcdef1234567892 | amazon-linux-2023 | Linux | ebs | Amazon Linux 2023 |
| ami-3abcdef1234567893 | rhel-9 | Linux | ebs | Red Hat Enterprise Linux 9 |
| ami-4abcdef1234567894 | windows-server-2022 | Windows | ebs | Windows Server 2022 |
| ami-5abcdef1234567895 | debian-12 | Linux | ebs | Debian 12 (Bookworm) |

### Regions & Availability Zones (4 regions, 2-3 AZs each)

| Region | AZs |
|---|---|
| us-east-1 | us-east-1a, us-east-1b, us-east-1c |
| us-west-2 | us-west-2a, us-west-2b, us-west-2c |
| eu-west-1 | eu-west-1a, eu-west-1b, eu-west-1c |
| eu-central-1 | eu-central-1a, eu-central-1b, eu-central-1c |

### CIDR Recommendation Table (helper for agent planning)

| Prefix | Usable IPs | Typical Use |
|---|---|---|
| /16 | 65,536 | Large VPC |
| /20 | 4,096 | Medium VPC |
| /24 | 256 | Small VPC or large subnet |
| /26 | 62 | Small subnet |
| /28 | 14 | Tiny subnet (AWS reserves 5, leaves 11) |

## 9. Sources

| URL | Contribution |
|---|---|
| https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-instance-lifecycle.html | Instance lifecycle states (pending→running→stopping→stopped→shutting-down→terminated), billing rules per state |
| https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_RunInstances.html | RunInstances full parameter list (50+ params), response structure, error types, examples |
| https://docs.aws.amazon.com/vpc/latest/userguide/amazon-vpc-limits.html | All VPC service quotas (5 VPCs/region, 200 subnets/VPC, 2500 SGs/region, 60 rules/SG, 5 SGs/ENI) |
| https://docs.aws.amazon.com/vpc/latest/userguide/deleting-security-groups.html | Conditions for SG deletion (no associations, no references, not default) |
| https://docs.aws.amazon.com/ebs/latest/userguide/ebs-volume-lifecycle.html | EBS volume lifecycle (creating→available→in-use→deleting→deleted), attachment rules |
| https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_CreateVolume.html | CreateVolume parameters (type, size, IOPS, throughput, AZ, encryption), valid ranges |
| https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_CreateVpc.html | CreateVpc parameters (CIDR, tenancy), VPC state model |
| https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_CreateSecurityGroup.html | CreateSecurityGroup parameters, default SG behavior |
| https://docs.aws.amazon.com/vpc/latest/userguide/WorkWithRouteTables.html | Subnet→route table association, main route table |
| https://repost.aws/knowledge-center/troubleshoot-dependency-error-delete-vpc | VPC dependency chain for deletion (order of resource cleanup) |
| https://docs.cloud.google.com/compute/docs/instances/instance-lifecycle | GCP instance lifecycle (additional perspective on provisioning states) |
| https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_AuthorizeSecurityGroupIngress.html | Security group rule structure (protocol, ports, CIDR, SG reference) |
| https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_CreateTags.html | Tag format (key-value, 50 per resource, unique keys) |
| https://github.com/jsonmaur/aws-regions | Region and AZ mapping data |