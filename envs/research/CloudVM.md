1. **Existing-Environment Analysis**

   Since this is the first environment to be generated, there are no existing environments to analyse. However, reviewing the available domains — general, resource, social_media, finance, academic, legal, health, business, security, ip, code, energy, environment, agriculture, travel, film, gaming — the **cloud infrastructure** space is notably absent while being one of the richest domains for complex tool-use environments. It naturally spans multiple domains (resource, security, code, business) and provides an ideal foundation for state machines, cross-entity dependencies, and constraint-based complexity.

2. **Proposed Research Directions**

   **Candidate 1 — CloudVM (Cloud Infrastructure Management)**
   A virtual-machine lifecycle management system inspired by AWS EC2 + Google Compute Engine. Users manage instances, disks (volumes), snapshots, images (AMIs), security groups, key pairs, and machine types across zones/regions.
   *Domain*: resource, security, code
   *Value*: Rich state machines (instance lifecycle, volume lifecycle, snapshot lifecycle), deep cross-entity dependencies (zone affinity, boot-disk requirements, snapshot→volume→instance chains), and realistic quotas/constraints.

   **Candidate 2 — TravelBooking (Multi-Segment Travel Reservations)**
   A travel booking system for flights, hotels, and car rentals with complex pricing rules, availability management, and multi-content bookings.
   *Domain*: travel
   *Value*: Multi-step booking workflows, pricing engines, cancellation policies.

   **Candidate 3 — HealthScheduler (Healthcare Appointment Scheduling)**
   A FHIR-inspired healthcare scheduling system with providers, patients, appointments, slots, and complex availability rules.
   *Domain*: health
   *Value*: Business rules (no double-booking, buffer times, provider speciality constraints).

   **Committed Direction: CloudVM (Cloud Infrastructure Management)**
   I commit to **CloudVM** because:
   - It provides the richest state machine complexity (6 instance states, 6 volume states, 4 snapshot states, image registration).
   - It has the most cross-entity dependencies (zone affinity, boot disk requirements, security group attachment, snapshot lineage).
   - It offers realistic constraints (quotas per zone, volume size limits, IOPS provisioning rules).
   - The underlying AWS EC2 + GCE APIs are mature, well-documented, and full of realistic edge cases.
   - It spans multiple domains and can be extended later (networking, load balancers, auto-scaling).

3. **Overview**

   CloudVM is a cloud infrastructure management environment where users provision and manage virtual machines and their supporting resources. The core resources form a dependency hierarchy:

   ```
   Region ── Zone ── Machine Type
                    ├── Key Pair
                    ├── Security Group ── Security Group Rule
                    ├── Image (AMI)
                    ├── Instance ── attached Volume
                    └── Volume  ── Snapshot ── Image
   ```

   **Core Resources**:
   - **Instance**: A virtual machine with a lifecycle (pending → running → stopped → terminated).
   - **Volume**: A block-storage device (EBS-like) that can be attached to an instance in the same zone.
   - **Snapshot**: A point-in-time backup of a volume.
   - **Image (AMI)**: A bootable template, created from a snapshot or from an instance.
   - **Security Group**: A virtual firewall whose rules control inbound/outbound traffic.
   - **Key Pair**: An SSH public key for instance access.
   - **Machine Type**: A predefined hardware specification (vCPU, memory) available in a zone.

4. **Research Findings**

   *Instance Lifecycle (from AWS EC2 documentation)*:
   - States: `pending` → `running` → `stopping` → `stopped` → `shutting-down` → `terminated`
   - Billing occurs only in `running` state.
   - `stopped` instances retain private IPv4, Elastic IP, and instance ID; lose instance-store data.
   - `terminated` instances are irrecoverable; root volume is deleted by default.
   - Reboot transitions through `running` → `running` (stays on same host).
   - Stop requires the instance to be in `running` or `stopped` state.
   - Start requires the instance to be in `stopped` state.

   *Volume Lifecycle (from AWS EBS documentation)*:
   - States: `creating` → `available` → `in-use` → `deleting` → `deleted` | `error`
   - Can only attach a volume in `available` state to an instance in `running` or `stopped` state.
   - Volume and instance must be in the same Availability Zone.
   - Max volumes per instance depends on instance type.
   - Volume types: `gp2`, `gp3` (general purpose SSD), `io1`, `io2` (provisioned IOPS), `st1` (throughput HDD), `sc1` (cold HDD).
   - Size range depends on type: gp3 (1–65,536 GiB), io1 (4–16,384 GiB), st1/sc1 (125–16,384 GiB).

   *Snapshot Lifecycle (from AWS EBS documentation)*:
   - States: `pending` → `completed` | `error`
   - A snapshot can be created from any volume in `available` or `in-use` state.
   - For consistent snapshots, stop the instance or unmount the volume.
   - Snapshots are incremental (only changed blocks are saved), but appear as a full copy.
   - A volume can be created from a snapshot (restore).

   *Image (AMI) Lifecycle (from AWS EC2 documentation)*:
   - An image can be registered from a snapshot of a root device volume.
   - Images have states: `pending` → `available` | `failed`.
   - Images can be used to launch instances.
   - An AMI specifies the root device, block device mappings, architecture, virtualization type.

   *Security Groups (from AWS VPC documentation)*:
   - A security group is a stateful virtual firewall.
   - Rules specify: protocol (tcp/udp/icmp/-1), port range, source (CIDR or security group).
   - Default security group allows all outbound traffic and denies all inbound traffic.
   - Up to 60 inbound and 60 outbound rules per security group (AWS quota).
   - You can reference another security group as a source (cross-group).

   *Key Pairs (from AWS EC2 documentation)*:
   - A key pair consists of a public key (stored by AWS) and a private key (downloaded by user).
   - Used for SSH access to Linux instances.
   - If no key pair is specified, you cannot connect to the instance (unless alternative auth is configured).

   *Machine Types (from AWS EC2 + GCE documentation)*:
   - Predefined combinations of vCPU, memory, networking, and cost.
   - Families: general purpose (t3, m6i), compute optimized (c6i), memory optimized (r6i), storage optimized (i3).
   - Named as `{family}.{size}`, e.g., `t3.micro` (2 vCPU, 1 GiB RAM), `m6i.large` (2 vCPU, 8 GiB RAM).

   *Regions and Zones (from Google Compute Engine documentation)*:
   - Resources are global, regional, or zonal.
   - Instances are zonal; disks are zonal; images are global; snapshots are global.
   - A zone is a deployment area within a region.
   - Resources in one zone cannot directly access resources in another zone.

5. **Entities**

   ### Region
   - **Purpose**: A geographic area containing one or more zones.
   - Fields:
     | Field | Type | Constraints | Default | Description |
     |-------|------|------------|---------|-------------|
     | `region_id` | string | PK, 3-20 chars | - | Unique region identifier (e.g., "us-east-1") |
     | `name` | string | max 50 chars | - | Human-readable name |
     | `zones` | list[string] | min 1, max 6 | - | Zone IDs in this region |

   ### Zone
   - **Purpose**: An isolated deployment area within a region.
   - Fields:
     | Field | Type | Constraints | Default | Description |
     |-------|------|------------|---------|-------------|
     | `zone_id` | string | PK, format: `{region}-{letter}` | - | e.g., "us-east-1a" |
     | `region_id` | string | FK → Region.region_id | - | Parent region |
     | `available` | bool | - | true | Whether the zone is accepting resources |

   ### MachineType
   - **Purpose**: A predefined hardware spec (vCPU, memory) available in a zone.
   - Fields:
     | Field | Type | Constraints | Default | Description |
     |-------|------|------------|---------|-------------|
     | `machine_type_id` | string | PK, format: `{family}.{size}` | - | e.g., "t3.micro" |
     | `family` | string | one of: "t3","m6i","c6i","r6i","i3" | - | Instance family |
     | `vcpu_count` | int | 1-128 | - | Number of virtual CPUs |
     | `memory_gib` | int | 0.5-1024 | - | Memory in GiB |
     | `max_volumes` | int | 1-128 | - | Max attachable EBS volumes |
     | `max_iops` | int | - | - | Max IOPS the instance supports |

   ### KeyPair
   - **Purpose**: SSH key for instance access.
   - Fields:
     | Field | Type | Constraints | Default | Description |
     |-------|------|------------|---------|-------------|
     | `key_pair_id` | string | PK, auto-generated "kp-..." | - | Unique identifier |
     | `name` | string | 1-64 chars, unique per project | - | Friendly name |
     | `public_key` | string | RSA 2048-bit, base64 | - | Public key material |
     | `fingerprint` | string | auto-computed | - | SHA-256 fingerprint of public key |
     | `created_at` | datetime | auto-set | - | Creation timestamp |

   ### SecurityGroup
   - **Purpose**: A named firewall rule container.
   - Fields:
     | Field | Type | Constraints | Default | Description |
     |-------|------|------------|---------|-------------|
     | `security_group_id` | string | PK, auto-generated "sg-..." | - | Unique identifier |
     | `name` | string | 1-255 chars, unique per VPC, not starting with "sg-" | - | Friendly name |
     | `description` | string | max 255 chars | - | Description of the group |
     | `vpc_id` | string | FK → VPC | "default" | VPC this group belongs to |
     | `created_at` | datetime | auto-set | - | Creation timestamp |

   ### SecurityGroupRule
   - **Purpose**: A single firewall rule (ingress or egress).
   - Fields:
     | Field | Type | Constraints | Default | Description |
     |-------|------|------------|---------|-------------|
     | `rule_id` | string | PK, auto-generated "sgr-..." | - | Unique identifier |
     | `security_group_id` | string | FK → SecurityGroup | - | Parent security group |
     | `direction` | enum | "ingress" | "egress" | - | Traffic direction |
     | `protocol` | enum | "tcp" | "udp" | "icmp" | "-1" (all) | - | IP protocol |
     | `from_port` | int | 0-65535 | - | Start of port range (0 = all) |
     | `to_port` | int | 0-65535 | - | End of port range (0 = all) |
     | `cidr_ipv4` | string | valid CIDR | "0.0.0.0/0" | Source/dest IPv4 CIDR |
     | `cidr_ipv6` | string | valid IPv6 CIDR | null | Source/dest IPv6 CIDR |
     | `source_group_id` | string | FK → SecurityGroup | null | Reference another SG as source |

   ### Image (AMI)
   - **Purpose**: A bootable template for launching instances.
   - Fields:
     | Field | Type | Constraints | Default | Description |
     |-------|------|------------|---------|-------------|
     | `image_id` | string | PK, auto-generated "ami-..." | - | Unique identifier |
     | `name` | string | 3-128 chars, regex: [a-zA-Z0-9()\[\] ./-@_] | - | Image name |
     | `description` | string | max 255 chars | "" | Optional description |
     | `architecture` | enum | "x86_64" | "arm64" | "i386" | - | Target architecture |
     | `root_device_name` | string | - | "/dev/sda1" | Root volume device name |
     | `source_snapshot_id` | string | FK → Snapshot | null | Snapshot used to create this AMI |
     | `source_instance_id` | string | FK → Instance | null | Instance used to create this AMI |
     | `state` | enum | "pending" | "available" | "failed" | pending | Current image state |
     | `created_at` | datetime | auto-set | - | Creation timestamp |

   ### Volume (EBS)
   - **Purpose**: A block storage device attachable to instances.
   - Fields:
     | Field | Type | Constraints | Default | Description |
     |-------|------|------------|---------|-------------|
     | `volume_id` | string | PK, auto-generated "vol-..." | - | Unique identifier |
     | `size_gib` | int | 1-65536 (depends on type) | - | Volume size in GiB |
     | `volume_type` | enum | "gp2" | "gp3" | "io1" | "io2" | "st1" | "sc1" | "gp2" | Performance type |
     | `iops` | int | depends on type and size | null | Provisioned IOPS (required for io1/io2) |
     | `throughput_mib` | int | 125-2000 (gp3 only) | null | Throughput in MiB/s (gp3 only) |
     | `zone_id` | string | FK → Zone.zone_id | - | Zone where volume lives |
     | `state` | enum | "creating" | "available" | "in-use" | "deleting" | "deleted" | "error" | creating | Current state |
     | `encrypted` | bool | - | false | Whether volume is encrypted |
     | `source_snapshot_id` | string | FK → Snapshot | null | Snapshot restored from |
     | `created_at` | datetime | auto-set | - | Creation timestamp |
     | `attached_instance_id` | string | FK → Instance | null | Currently attached instance |
     | `attachment_state` | enum | "attaching" | "attached" | "detaching" | "detached" | null | Attachment state |

   ### Snapshot
   - **Purpose**: A point-in-time backup of a volume.
   - Fields:
     | Field | Type | Constraints | Default | Description |
     |-------|------|------------|---------|-------------|
     | `snapshot_id` | string | PK, auto-generated "snap-..." | - | Unique identifier |
     | `volume_id` | string | FK → Volume | - | Source volume |
     | `description` | string | max 255 chars | "" | Human-readable description |
     | `state` | enum | "pending" | "completed" | "error" | pending | Current state |
     | `size_gib` | int | 1-65536 | - | Size of the source volume |
     | `encrypted` | bool | inherited from volume | - | Whether snapshot is encrypted |
     | `created_at` | datetime | auto-set | - | Creation timestamp |

   ### Instance
   - **Purpose**: A virtual machine.
   - Fields:
     | Field | Type | Constraints | Default | Description |
     |-------|------|------------|---------|-------------|
     | `instance_id` | string | PK, auto-generated "i-..." | - | Unique identifier |
     | `name` | string | 1-63 chars, regex: [a-z]([-a-z0-9]*[a-z0-9])? | - | Instance name |
     | `machine_type_id` | string | FK → MachineType | - | Hardware spec |
     | `zone_id` | string | FK → Zone.zone_id | - | Deployment zone |
     | `image_id` | string | FK → Image | - | Boot image (AMI) |
     | `key_pair_id` | string | FK → KeyPair | null | SSH key for access |
     | `security_group_ids` | list[string] | FKs → SecurityGroup | ["default"] | Attached security groups |
     | `state` | enum | "pending" | "running" | "stopping" | "stopped" | "shutting-down" | "terminated" | pending | Current lifecycle state |
     | `private_ip` | string | valid IPv4 | auto-assigned | Primary private IPv4 address |
     | `public_ip` | string | valid IPv4 | null | Public IPv4 address (if assigned) |
     | `disable_api_termination` | bool | - | false | Termination protection flag |
     | `instance_initiated_shutdown_behavior` | enum | "stop" | "terminate" | "stop" | Behavior when OS shuts down |
     | `created_at` | datetime | auto-set | - | Launch timestamp |
     | `launch_time` | datetime | auto-set | - | Time instance entered running |

   ### VPC (simplified)
   - **Purpose**: A virtual private network container for resources.
   - Fields:
     | Field | Type | Constraints | Default | Description |
     |-------|------|------------|---------|-------------|
     | `vpc_id` | string | PK | "default" | VPC identifier |
     | `cidr_block` | string | valid CIDR | "10.0.0.0/16" | IP address range |

6. **Tools**

   ### Instance Operations

   **run_instances**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `image_id` | string | Yes | - | AMI to boot from |
     | `instance_type` | string | Yes | - | Machine type (e.g., "t3.micro") |
     | `zone_id` | string | Yes | - | Target zone |
     | `key_pair_id` | string | No | null | SSH key name |
     | `security_group_ids` | list[string] | No | ["default"] | Security groups |
     | `min_count` | int | No | 1 | Min instances to launch |
     | `max_count` | int | No | 1 | Max instances to launch |
     | `disable_api_termination` | bool | No | false | Enables termination protection |
     | `instance_initiated_shutdown_behavior` | string | No | "stop" | "stop" or "terminate" |
     | `name` | string | No | auto-generated | Instance name |
   - **Behavior**: Launches one or more instances from the specified AMI. The image must be in `available` state. The instance enters `pending`, then `running`. If the image, machine type, or zone doesn't exist, returns an error. Returns the created instance(s) with initial state `pending`.
   - **Return**: List of `Instance` objects.
   - **Errors**: `InvalidImageId` (AMI not found or not available), `InvalidInstanceType` (machine type not found in zone), `InvalidZoneId` (zone not found), `InstanceLimitExceeded` (quota exceeded), `InsufficientCapacity` (no capacity in zone).

   **stop_instances**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `instance_ids` | list[string] | Yes | - | Instances to stop |
     | `force` | bool | No | false | Force stop (like power-off) |
   - **Behavior**: Stops running instances. Instances transition `running` → `stopping` → `stopped`. Hibernate not supported. Only EBS-backed instances can be stopped. If `force=true`, bypasses graceful shutdown.
   - **Return**: Updated `Instance` objects with state `stopping`.
   - **Errors**: `InvalidInstanceId`, `IncorrectInstanceState` (not in `running` or `stopped` state), `OperationNotPermitted` (termination protection doesn't apply here).

   **start_instances**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `instance_ids` | list[string] | Yes | - | Instances to start |
   - **Behavior**: Starts stopped instances. Instances transition `stopped` → `pending` → `running`.
   - **Return**: Updated `Instance` objects with state `pending`.
   - **Errors**: `InvalidInstanceId`, `IncorrectInstanceState` (not in `stopped`).

   **reboot_instances**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `instance_ids` | list[string] | Yes | - | Instances to reboot |
   - **Behavior**: Reboots running instances. Instance stays on same host; state remains `running` during reboot. No billing change.
   - **Return**: Confirmation.
   - **Errors**: `InvalidInstanceId`, `IncorrectInstanceState` (not in `running`).

   **terminate_instances**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `instance_ids` | list[string] | Yes | - | Instances to terminate |
   - **Behavior**: Terminates instances. Instances transition to `shutting-down` → `terminated`. If `disable_api_termination` is true, the request fails. Volumes with `delete_on_termination=true` (root volume by default) are deleted.
   - **Return**: Updated `Instance` objects with state `shutting-down`.
   - **Errors**: `InvalidInstanceId`, `OperationNotPermitted` (termination protection enabled).

   **describe_instances**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `instance_ids` | list[string] | No | all instances | Filter by IDs |
     | `filters` | map | No | {} | Filter by state, zone, etc. |
   - **Behavior**: Returns information about instances.
   - **Return**: List of `Instance` objects.

   **modify_instance_attribute**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `instance_id` | string | Yes | - | Target instance |
     | `attribute` | string | Yes | - | One of: "disable_api_termination", "instance_initiated_shutdown_behavior", "security_groups" |
     | `value` | any | Yes | - | New value for the attribute |
   - **Behavior**: Modifies a single instance attribute. For security groups, the instance must be in `running` or `stopped` state.
   - **Errors**: `InvalidInstanceId`, `IncorrectInstanceState`, `InvalidAttribute`.

   ### Volume Operations

   **create_volume**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `zone_id` | string | Yes | - | Zone for the volume |
     | `size_gib` | int | No (required if no snapshot) | - | Size in GiB |
     | `volume_type` | string | No | "gp2" | Volume type |
     | `iops` | int | No | null | Provisioned IOPS (io1/io2/gp3) |
     | `throughput_mib` | int | No | null | Throughput MiB/s (gp3) |
     | `snapshot_id` | string | No | null | Snapshot to restore from |
     | `encrypted` | bool | No | false | Enable encryption |
   - **Behavior**: Creates a new volume. State = `creating` → `available`. If snapshot_id is provided, restores from snapshot, size defaults to snapshot size but can be larger.
   - **Return**: `Volume` object.
   - **Errors**: `InvalidZoneId`, `InvalidSnapshotId`, `InvalidVolumeType`, `SizeTooSmall`, `VolumeLimitExceeded`.

   **attach_volume**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `volume_id` | string | Yes | - | Volume to attach |
     | `instance_id` | string | Yes | - | Instance to attach to |
     | `device_name` | string | Yes | - | e.g., "/dev/sdh" |
   - **Behavior**: Attaches a volume to an instance. Volume must be in `available` state. Instance must be in `running` or `stopped` state. Both must be in the same zone. State transitions: volume → `in-use`, attachment → `attaching` → `attached`.
   - **Errors**: `InvalidVolumeId`, `InvalidInstanceId`, `IncorrectInstanceState` (instance not running/stopped), `IncorrectVolumeState` (volume not available), `ZoneMismatch` (different zones), `AttachmentLimitExceeded` (max volumes reached), `DeviceNameInUse`.

   **detach_volume**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `volume_id` | string | Yes | - | Volume to detach |
     | `instance_id` | string | No | currently attached | Instance to detach from |
     | `force` | bool | No | false | Force detachment |
   - **Behavior**: Detaches a volume. Volume transitions `in-use` → `detaching` → `available`. Instance is unaffected.
   - **Errors**: `InvalidVolumeId`, `IncorrectVolumeState` (not in-use).

   **delete_volume**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `volume_id` | string | Yes | - | Volume to delete |
   - **Behavior**: Deletes a volume. Volume must be in `available` state (not attached). State: `available` → `deleting` → `deleted`.
   - **Errors**: `InvalidVolumeId`, `IncorrectVolumeState` (not available).

   **describe_volumes**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `volume_ids` | list[string] | No | all volumes | Filter by IDs |
   - **Return**: List of `Volume` objects.

   ### Snapshot Operations

   **create_snapshot**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `volume_id` | string | Yes | - | Source volume |
     | `description` | string | No | "" | Description |
   - **Behavior**: Creates a snapshot. State: `pending` → `completed`. Can be created from any volume state. For consistent snapshots, stop the instance first.
   - **Return**: `Snapshot` object with state `pending`.
   - **Errors**: `InvalidVolumeId`, `SnapshotLimitExceeded`.

   **delete_snapshot**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `snapshot_id` | string | Yes | - | Snapshot to delete |
   - **Behavior**: Deletes a snapshot. Only snapshots in `completed` or `error` state can be deleted.
   - **Errors**: `InvalidSnapshotId`, `IncorrectSnapshotState`.

   **describe_snapshots**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `snapshot_ids` | list[string] | No | all snapshots | Filter by IDs |
     | `volume_id` | string | No | null | Filter by source volume |
   - **Return**: List of `Snapshot` objects.

   ### Image Operations

   **register_image**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `name` | string | Yes | - | Image name (3-128 chars) |
     | `snapshot_id` | string | Yes | - | Root device snapshot |
     | `description` | string | No | "" | Description |
     | `architecture` | string | No | "x86_64" | Architecture |
     | `root_device_name` | string | No | "/dev/sda1" | Root device name |
   - **Behavior**: Registers an AMI from a root volume snapshot. State: `pending` → `available`. The snapshot must be in `completed` state.
   - **Return**: `Image` object with state `pending`.
   - **Errors**: `InvalidSnapshotId` (snapshot not completed), `InvalidImageName` (duplicate or invalid name).

   **create_image**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `instance_id` | string | Yes | - | Source instance |
     | `name` | string | Yes | - | Image name |
     | `description` | string | No | "" | Description |
     | `no_reboot` | bool | No | false | Skip graceful shutdown |
   - **Behavior**: Creates an AMI from a running or stopped instance. If `no_reboot=false`, the instance is stopped, snapshotted, then restarted (snapshot of root volume, registers as AMI). State: `pending` → `available`.
   - **Return**: `Image` object.
   - **Errors**: `InvalidInstanceId`, `IncorrectInstanceState`.

   **deregister_image**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `image_id` | string | Yes | - | Image to deregister |
   - **Behavior**: Deregisters an AMI. The image state changes to `deregistered`. Existing instances launched from this AMI continue to run.
   - **Errors**: `InvalidImageId`.

   **describe_images**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `image_ids` | list[string] | No | all images | Filter by IDs |
   - **Return**: List of `Image` objects.

   ### Security Group Operations

   **create_security_group**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `name` | string | Yes | - | Group name (unique per VPC) |
     | `description` | string | Yes | - | Description |
   - **Behavior**: Creates a security group. Initially has no rules (denies all inbound, allows all outbound).
   - **Return**: `SecurityGroup` object.
   - **Errors**: `InvalidGroupDuplicate` (name exists), `GroupLimitExceeded`.

   **delete_security_group**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `security_group_id` | string | Yes | - | Group to delete |
   - **Behavior**: Deletes a security group. The group must not be referenced by any other security group and must not be associated with any instances.
   - **Errors**: `InvalidGroupIdInUse`, `ReferencedByOtherGroup`.

   **authorize_security_group_ingress**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `security_group_id` | string | Yes | - | Target group |
     | `protocol` | string | Yes | - | "tcp", "udp", "icmp", or "-1" |
     | `from_port` | int | No | 0 | Start of port range |
     | `to_port` | int | No | 0 | End of port range |
     | `cidr_ipv4` | string | No | null | Source CIDR (e.g., "0.0.0.0/0") |
     | `cidr_ipv6` | string | No | null | Source IPv6 CIDR |
     | `source_group_id` | string | No | null | Source security group |
   - **Behavior**: Adds an inbound rule. At least one of `cidr_ipv4`, `cidr_ipv6`, or `source_group_id` must be specified.
   - **Errors**: `InvalidGroupId`, `InvalidPermissionDuplicate`, `RuleLimitExceeded`, `MissingSource`.

   **revoke_security_group_ingress**
   - **Parameters**: Same as authorize, used to remove a specific rule.
   - **Errors**: `InvalidPermissionNotFound`.

   **authorize_security_group_egress**
   - **Parameters**: Same as ingress, but controls outbound traffic.
   - **Behavior**: Adds an outbound rule. Default SG allows all outbound by default.
   - **Errors**: Same as ingress.

   **revoke_security_group_egress**
   - **Parameters**: Same as authorize_egress, removes outbound rules.

   **describe_security_groups**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `security_group_ids` | list[string] | No | all groups | Filter by IDs |
   - **Return**: List of `SecurityGroup` objects with their rules.

   ### Key Pair Operations

   **create_key_pair**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `name` | string | Yes | - | Key name (unique) |
   - **Behavior**: Creates a new RSA key pair. Returns the private key material (shown only once). The public key is stored.
   - **Return**: `KeyPair` object including `private_key` field (shown once).
   - **Errors**: `InvalidKeyPairDuplicate`.

   **import_key_pair**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `name` | string | Yes | - | Key name |
     | `public_key_material` | string | Yes | - | Base64-encoded RSA public key |
   - **Behavior**: Imports an existing public key.
   - **Return**: `KeyPair` object.
   - **Errors**: `InvalidKeyPairDuplicate`, `InvalidKeyFormat`.

   **delete_key_pair**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `key_pair_id` | string | Yes | - | Key to delete |
   - **Behavior**: Deletes a key pair. Instances using this key continue to run, but new instances cannot use this key.
   - **Errors**: `InvalidKeyPairId`.

   **describe_key_pairs**
   - **Parameters**:
     | Parameter | Type | Required | Default | Description |
     |-----------|------|----------|---------|-------------|
     | `key_pair_ids` | list[string] | No | all keys | Filter by IDs |
   - **Return**: List of `KeyPair` objects (without private key).

7. **Complexity Design**

   ### Resource Lifecycles & State Machines

   **Instance State Machine**:
   ```
   [pending] → [running] → [stopping] → [stopped] → [pending] → [running]
                                ↓                         ↓
                          [shutting-down] → [terminated] (terminal)
   ```
   - Only `running` and `stopped` are billable states (running is billed; stopped is not).
   - You can only attach/detach volumes when instance is `running` or `stopped`.
   - `terminated` is irreversible; the resource is eventually garbage-collected.
   - Reboot is a special transition: `running` → `running` (brief interruption).
   - Instances in `pending` or `stopping` are transitional and cannot receive actions.

   **Volume State Machine**:
   ```
   [creating] → [available] → [in-use] → [available] → [deleting] → [deleted]
                                                              ↓
                                                          [error]
   ```
   - Can only attach when `available` and instance is `running` or `stopped`.
   - Can only delete when `available`.
   - Snapshots can be created from any state (for crash-consistent), but AWS recommends stopping for application-consistent snapshots.

   **Snapshot State Machine**:
   ```
   [pending] → [completed]
       ↓
    [error]
   ```
   - `pending` means the snapshot is being created.
   - Can be used to create volumes or register images once `completed`.

   **Image State Machine**:
   ```
   [pending] → [available] → [deregistered]
       ↓
    [failed]
   ```
   - Only `available` images can launch instances.
   - `deregistered` images can no longer launch new instances, but existing instances continue.

   ### Rules

   **R1 - Boot Volume Requirement**: Every instance must have at least one volume designated as `boot=true`. This is always the root volume (device name `/dev/sda1` or `/dev/xvda`). You cannot detach the boot volume from a running or stopped instance; you must first terminate the instance.

   **R2 - Root Volume Deletion on Termination**: By default, the root volume of an instance is deleted when the instance is terminated. Non-root (data) volumes are preserved. This behavior is controlled by the `delete_on_termination` flag on each volume attachment, which defaults to `true` for boot volumes and `false` for additional volumes.

   **R3 - Zone Affinity**: A volume can only be attached to an instance in the same zone. If a user tries to attach a volume from `us-east-1a` to an instance in `us-east-1b`, the operation fails with `ZoneMismatch`.

   **R4 - Capacity Reservation**: A machine type in a zone has finite capacity. If too many instances of a given type are launched in one zone, new launch requests for that type may fail with `InsufficientInstanceCapacity`. The environment should track running instances per machine type per zone and enforce a soft limit (e.g., 20 instances per type per zone).

   **R5 - Security Group Self-Reference Protection**: A security group cannot be deleted if it is referenced as a `source_group_id` in another security group's rules, or if it is currently associated with any running or stopped instance.

   **R6 - Snapshot Consistency Warning**: When a snapshot is created from a volume attached to a running instance, the environment should log a warning that the snapshot may be crash-consistent only. A user should stop the instance first for application-consistent snapshots.

   **R7 - Termination Protection**: If `disable_api_termination` is `true` on an instance, any `terminate_instances` call targeting that instance fails with `OperationNotPermitted`. The flag must first be set to `false` via `modify_instance_attribute`.

   **R8 - IOPS-to-Size Ratio for io1/io2 Volumes**: For `io1` and `io2` volumes, the ratio of provisioned IOPS to volume size (in GiB) must not exceed 50:1 (io1) or 500:1 (io2). For example, a 100 GiB `io1` volume can have at most 5,000 IOPS. Violations return a `InvalidParameterValue` error.

   **R9 - gp3 Volume Throughput**: For `gp3` volumes, if `throughput_mib` is specified without `iops`, a default IOPS of 3,000 is assumed. Throughput must be between 125 and 2,000 MiB/s, and the ratio of throughput to IOPS has a minimum: throughput ≤ (iops / 4) + 125, approximately.

   **R10 - AMI Naming Conflict**: Two images cannot share the same name within a project. Registration of a duplicate name fails with `InvalidImageName.Duplicate`.

   ### Dependencies

   **D1 - Image Prerequisite for Instance Launch**: Before launching an instance, the specified AMI must exist and be in `available` state. If an image is `pending` or `failed`, the launch fails. This ensures an instance boot chain: Snapshot → Image → Instance.

   **D2 - Snapshot Prerequisite for Image Registration**: Registering an image requires a snapshot in `completed` state. If the snapshot is `pending` or `error`, the registration fails.

   **D3 - Volume Prerequisite for Snapshot**: Creating a snapshot requires a volume. If the volume has been deleted (state `deleted`), the snapshot creation fails with `InvalidVolumeId.NotFound`.

   **D4 - Key Pair Prerequisite for SSH Access**: If an instance is launched without a key pair (`key_pair_id = null`), the user cannot connect to the instance via SSH. This is a logical dependency—the environment itself does not enforce it as an error, but the instance is effectively unreachable.

   **D5 - Security Group Attachment**: When launching an instance, referenced security groups must exist. If a referenced security group has been deleted, the launch fails.

   **D6 - Volumes Must Be Detached Before Deletion**: A volume in `in-use` state cannot be deleted. The volume must first be detached (transition to `available`) or the instance must be terminated (which auto-detaches non-boot volumes and may delete boot volumes depending on `delete_on_termination`).

   **D7 - Instance Must Be Stopped to Change Instance Type**: The `modify_instance_attribute` for `instance_type` (if implemented) requires the instance to be in `stopped` state. This reflects the real AWS limitation.

   **D8 - Snapshot Chain**: A volume restored from a snapshot carries a lineage. Deleting a snapshot does not affect existing volumes restored from it, but new volume creations from that snapshot will fail. The snapshot can only be deleted when no active image references it.

   **D9 - Image-to-Snapshot Coupling**: If an image was registered from a snapshot, deleting that snapshot will put the image into a `failed` state (or prevent new launches from it). The environment should check: "Is this snapshot referenced by any image in `available` state?" before allowing snapshot deletion.

   ### Constraints

   **C1 - Global Quotas (per project)**:
   - Max instances: 50 (across all zones)
   - Max volumes: 100 (across all zones)
   - Max total snapshot storage: 10 TiB
   - Max security groups: 50 (per VPC)
   - Max key pairs: 50
   - Max images: 20

   **C2 - Per-Zone Instance Cap**: Max 20 instances per zone of the same machine type family. A user cannot launch their 21st `t3.micro` in `us-east-1a` if 20 already exist there.

   **C3 - Volume Size Limits by Type**:
   - `gp2`/`gp3`: 1–16,384 GiB (gp3 up to 65,536)
   - `io1`/`io2`: 4–16,384 GiB (io2 up to 65,536)
   - `st1`/`sc1`: 125–16,384 GiB
   - `standard`: 1–1,024 GiB

   **C4 - Per-Instance Volume Attachment Limit**: Depends on machine type. For `t3.micro` it's 3 EBS volumes; for `m6i.large` it's 8; for `c6i.24xlarge` it's 28. A reference table should be provided.

   **C5 - Security Group Rule Limits**: Max 60 inbound + 60 outbound rules per security group.

   **C6 - Instance Name Uniqueness**: Instance names must be unique within a project (not just within a zone), reflecting the GCE constraint that all resources in a project must have unique names.

   **C7 - Snapshot Size Inheritance**: A volume created from a snapshot cannot be smaller than the snapshot size. It can be equal or larger. If a user specifies `size_gib < snapshot_size_gib`, the operation fails.

   **C8 - Encrypted Snapshots → Encrypted Volumes**: A volume created from an encrypted snapshot must also be encrypted. If the user sets `encrypted=false` but the source snapshot is encrypted, the operation fails.

   **C9 - Minimum Billing Duration**: When an instance transitions from `stopped` to `running`, a minimum of 1 minute of billing is incurred, even if the instance is stopped again immediately.

   **C10 - Machine Type Availability per Zone**: Not all machine types are available in all zones. A reference table maps zone → available machine type families. For example, `c6i` instances may not be available in `us-west-2b`.

8. **Reference Data**

   ### Zones and Regions
   | Region | Zone IDs |
   |--------|----------|
   | us-east-1 | us-east-1a, us-east-1b, us-east-1c |
   | us-west-2 | us-west-2a, us-west-2b, us-west-2c |
   | eu-west-1 | eu-west-1a, eu-west-1b, eu-west-1c |
   | ap-southeast-1 | ap-southeast-1a, ap-southeast-1b |

   ### Machine Types
   | ID | Family | vCPU | Memory (GiB) | Max Volumes | Max IOPS |
   |----|--------|------|--------------|-------------|----------|
   | t3.nano | t3 | 2 | 0.5 | 3 | 2,085 |
   | t3.micro | t3 | 2 | 1 | 3 | 2,085 |
   | t3.small | t3 | 2 | 2 | 3 | 2,085 |
   | t3.medium | t3 | 2 | 4 | 3 | 2,085 |
   | t3.large | t3 | 2 | 8 | 3 | 2,085 |
   | m6i.large | m6i | 2 | 8 | 8 | 4,170 |
   | m6i.xlarge | m6i | 4 | 16 | 8 | 6,250 |
   | m6i.2xlarge | m6i | 8 | 32 | 8 | 8,330 |
   | c6i.large | c6i | 2 | 4 | 8 | 4,170 |
   | c6i.xlarge | c6i | 4 | 8 | 8 | 6,250 |
   | c6i.2xlarge | c6i | 8 | 16 | 8 | 8,330 |
   | r6i.large | r6i | 2 | 16 | 8 | 4,170 |
   | r6i.xlarge | r6i | 4 | 32 | 8 | 6,250 |
   | r6i.2xlarge | r6i | 8 | 64 | 8 | 8,330 |

   ### Machine Type → Zone Availability
   | Zone | Available Families |
   |------|-------------------|
   | us-east-1a | t3, m6i, c6i, r6i |
   | us-east-1b | t3, m6i, c6i |
   | us-east-1c | t3, m6i, r6i |
   | us-west-2a | t3, m6i, c6i, r6i |
   | us-west-2b | t3, c6i |
   | us-west-2c | t3, m6i |
   | eu-west-1a | t3, m6i, c6i, r6i |
   | eu-west-1b | t3, m6i |
   | eu-west-1c | t3, c6i, r6i |
   | ap-southeast-1a | t3, m6i, c6i |
   | ap-southeast-1b | t3, m6i, r6i |

   ### Volume Types
   | Type | Description | Min Size (GiB) | Max Size (GiB) | IOPS Range | Throughput (MiB/s) | Max IOPS:GiB Ratio |
   |------|-------------|----------------|----------------|------------|-------------------|-------------------|
   | gp2 | General Purpose SSD | 1 | 16,384 | 100-16,000 (3 IOPS/GiB base, burst) | N/A | N/A |
   | gp3 | General Purpose SSD v3 | 1 | 65,536 | 3,000-16,000 (baseline 3,000) | 125-2,000 | N/A |
   | io1 | Provisioned IOPS SSD | 4 | 16,384 | 100-64,000 | N/A | 50:1 |
   | io2 | Provisioned IOPS SSD v2 | 4 | 65,536 | 100-256,000 | 125-4,000 | 500:1 |
   | st1 | Throughput Optimized HDD | 125 | 16,384 | 500 max | 125 max (burst) | N/A |
   | sc1 | Cold HDD | 125 | 16,384 | 250 max | 80 max (burst) | N/A |

   ### Public Images (AMIs)
   | Image ID | Name | Architecture | Root Device | Platform |
   |----------|------|-------------|-------------|----------|
   | ami-001 | ubuntu-22.04-lts | x86_64 | /dev/sda1 | Linux/Ubuntu |
   | ami-002 | ubuntu-22.04-lts-arm | arm64 | /dev/sda1 | Linux/Ubuntu |
   | ami-003 | debian-11 | x86_64 | /dev/sda1 | Linux/Debian |
   | ami-004 | rhel-9 | x86_64 | /dev/sda1 | Linux/RHEL |
   | ami-005 | amazon-linux-2 | x86_64 | /dev/xvda | Linux/Amazon |
   | ami-006 | amazon-linux-2023 | x86_64 | /dev/xvda | Linux/Amazon |
   | ami-007 | windows-server-2022 | x86_64 | /dev/sda1 | Windows |
   | ami-008 | windows-server-2019 | x86_64 | /dev/sda1 | Windows |
   | ami-009 | suse-linux-15 | x86_64 | /dev/sda1 | Linux/SUSE |
   | ami-010 | fedora-38 | x86_64 | /dev/sda1 | Linux/Fedora |

9. **Sources**

   | URL | What it contributed |
   |-----|-------------------|
   | https://docs.cloud.google.com/compute/docs/reference/rest/v1/instances | Instance resource JSON structure, fields (name, machineType, status, zone, disks, networkInterfaces, metadata, labels, scheduling, canIpForward), status enum (PROVISIONING, STAGING, RUNNING, STOPPING, SUSPENDING, SUSPENDED, REPAIRING, TERMINATED), instance lifecycle. |
   | https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-instance-lifecycle.html | Complete EC2 instance lifecycle state machine (pending → running → stopping → stopped → shutting-down → terminated), billing per state, behavior differences between reboot/stop/hibernate/terminate. |
   | https://cloud.google.com/compute/docs/regions-zones/global-regional-zonal-resources | Resource scope: global vs regional vs zonal; list of which resources fall in each category; naming uniqueness across all resources in a project. |
   | https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_RunInstances.html | RunInstances request parameters (ImageId, InstanceType, MinCount, MaxCount, KeyName, SecurityGroupIds, SubnetId, DisableApiTermination, InstanceInitiatedShutdownBehavior, BlockDeviceMapping, TagSpecification), response elements, error conditions, examples. |
   | https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_CreateVolume.html | CreateVolume parameters (AvailabilityZone, Size, VolumeType, Iops, Throughput, SnapshotId, Encrypted, MultiAttachEnabled), volume state enum (creating, available, in-use, deleting, deleted, error), size/IOPS constraints per type. |
   | https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_AttachVolume.html | AttachVolume parameters (Device, InstanceId, VolumeId), attachment states (attaching, attached, detaching, detached, busy), zone affinity requirement, device name scheme. |
   | https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_CreateSnapshot.html | CreateSnapshot parameters (VolumeId, Description, TagSpecification), snapshot states (pending, completed, error), progress tracking, consistency guidance for in-use volumes. |
   | https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_RegisterImage.html | RegisterImage parameters (Name, BlockDeviceMapping, Architecture, Description, RootDeviceName, VirtualizationType), image creation from snapshot, AMI registration process. |
   | https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_CreateSecurityGroup.html | CreateSecurityGroup parameters (GroupName, GroupDescription, VpcId), naming constraints (case-insensitive, unique per VPC, can't start with sg-). |
   | https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_AuthorizeSecurityGroupIngress.html | Security group ingress rule parameters (CidrIp, FromPort, ToPort, IpProtocol, SourceSecurityGroupId), rule combinations, port range specification, CIDR canonicalization behavior. |
   | https://aws.amazon.com/ebs/volume-types/ | EBS volume types table (gp2, gp3, io1, io2, st1, sc1), their use cases, performance characteristics, size limits, IOPS limits, throughput limits. |
   | https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_DetachVolume.html | DetachVolume parameters, force flag, detach behavior, state transitions. |