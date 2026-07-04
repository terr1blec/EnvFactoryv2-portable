# Cloud Infrastructure Management Environment — Research Report

## 1. Existing-Environment Analysis

Since this is the **first environment to be created**, there are no existing environments to analyze for gaps. The available domains span: general, resource, social_media, finance, academic, legal, health, business, security, ip, code, energy, environment, agriculture, travel, film, and gaming.

**Opportunity**: None of the systems listed above cover **cloud infrastructure management** — the orchestration of virtual machines, firewall rules, and access credentials. This is a foundational domain that maps to the `resource` category and is adjacent to every other system (apps run on servers, data lives in storage, etc.). Cloud infrastructure APIs (exemplified by AWS EC2) are renowned for their **stateful resource lifecycles, strict inter-resource dependencies, and multi-step precondition requirements** — making them ideal for designing an agent environment with deliberate complexity.

## 2. Proposed Research Directions

### Candidate Directions

1. **CloudInfraManager (Cloud VM & Networking)** — Manage EC2 instances, security groups, key pairs, and their interlocking dependencies. Domain: `resource`.
2. **CloudStorageManager (Object & Block Storage)** — Manage S3 buckets, EBS volumes, snapshots, lifecycle policies. Domain: `resource`.
3. **CloudDNSService (DNS & Domain Management)** — Manage DNS zones, records, domain registration, health checks. Domain: `resource`.

### Committed Direction

**Name**: `CloudInfraManager`
**Domain**: `resource`

**Why**: EC2's API surface is the richest in terms of **state machine complexity** (6 instance states with 14 valid transitions), **cross-resource dependencies** (instances reference security groups and key pairs; security groups reference each other), and **precondition chains** (must create key pair and security group before launching an instance, must stop before modifying certain attributes). No other cloud system packs this much realistic multi-step orchestration into a compact tool set. It directly mirrors the "interdependent, stateful tool ecosystem" that benchmarks like ComplexMCP target, and it's a domain where LLM agents typically underperform due to the clean-slate bias (assuming empty default state).

## 3. Overview

**CloudInfraManager** is a stateful sandbox that simulates a simplified AWS EC2 cloud infrastructure. Users manage virtual machines (instances), network firewall rules (security groups with ingress rules), and SSH access credentials (key pairs).

### Core Resources & Relationships

```
KeyPair ────┐
            ├──> Instance ────> SecurityGroup
            │                      │
            └── references ────────┘ (via security_groups field)
                          
SecurityGroup ── has many ──> SecurityGroupRule (ingress rules)
```

- **Instance**: A virtual server with a lifecycle (pending → running → stopping → stopped → shutting-down → terminated). Each instance references exactly one key pair and one or more security groups.
- **SecurityGroup**: A named firewall container with a description. Groups live in a VPC and contain rules.
- **SecurityGroupRule**: An ingress (inbound) rule specifying protocol, port range, and source CIDR.
- **KeyPair**: An SSH public/private key pair used for secure instance access.

To launch an instance, a user must already have a key pair and at least one security group. To delete a security group, all referencing instances must be terminated first. These dependencies are the heart of the complexity.

## 4. Research Findings

### 4.1 Instance Lifecycle (from AWS EC2 User Guide)

The EC2 instance lifecycle has **6 named states** with strict transition rules:

| State | Code | Billable | Description |
|---|---|---|---|
| `pending` | 0 | No | Instance is booting; not yet usable |
| `running` | 16 | Yes | Instance is ready and operational |
| `stopping` | 64 | No* | Graceful shutdown in progress |
| `stopped` | 80 | No | Instance is shut down; EBS storage persists |
| `shutting-down` | 32 | No | Termination in progress |
| `terminated` | 48 | No | Instance permanently deleted |

*Exception: Hibernation billing differs, but for this simplified environment we treat stopping as non-billable.

**Valid State Transitions**:
- `pending` → `running` (boot completes)
- `running` → `stopping` (stop initiated)
- `stopping` → `stopped` (shutdown completes)
- `running` → `shutting-down` (terminate)
- `stopped` → `pending` (start initiated)
- `shutting-down` → `terminated` (deletion completes)
- `stopped` → `terminated` (terminate stopped instance)

**Invalid Transitions** (produce errors):
- Cannot stop a `stopped` or `terminated` or `pending` instance
- Cannot start a `running` or `terminated` instance
- Cannot terminate a `terminated` instance (idempotent in real AWS; we may allow or reject)
- Cannot modify anything on a `terminated` instance

### 4.2 Key API Operations (from AWS Boto3 SDK)

#### `run_instances` (launch)
**Required parameters**: `ImageId` (AMI ID), `InstanceType`, `MaxCount` (1), `MinCount` (1)
**Key optional parameters**: `KeyName` (key pair name), `SecurityGroupIds` (list of security group IDs), `SubnetId`, `UserData`
**Behavior**: Creates `MaxCount` instances in `pending` state, which transition to `running` automatically.
**Constraints**: `ImageId` must exist, `KeyName` must refer to an existing key pair, `SecurityGroupIds` must reference existing security groups.

#### `describe_instances`
**Parameters**: `InstanceIds` (optional list), `Filters` (key-value pairs)
**Returns**: List of reservations containing instances with full state info, tags, network interfaces, block device mappings.

#### `stop_instances`
**Required**: `InstanceIds`
**Optional**: `Hibernate` (bool), `Force` (bool)
**Precondition**: Instance must be in `running` state.
**Behavior**: Transitions instance to `stopping` → `stopped`.

#### `start_instances`
**Required**: `InstanceIds`
**Precondition**: Instance must be in `stopped` state.
**Behavior**: Transitions instance to `pending` → `running`.

#### `terminate_instances`
**Required**: `InstanceIds`
**Precondition**: Instance must not have termination protection enabled (simplified: we check it's not already terminated).
**Behavior**: Transitions instance to `shutting-down` → `terminated`.

#### `create_security_group`
**Required**: `GroupName`, `Description`
**Precondition**: Group name must be unique within the VPC.
**Returns**: `GroupId` (format: `sg-xxxxxxxx`)

#### `authorize_security_group_ingress`
**Parameters**: `GroupId`, `IpPermissions` (list of `{IpProtocol, FromPort, ToPort, IpRanges: [{CidrIp, Description}]}`)
**Precondition**: Security group must exist.
**Behavior**: Adds ingress rules. Duplicate rules are rejected.

#### `revoke_security_group_ingress`
**Parameters**: `GroupId`, `IpPermissions`
**Precondition**: Rules must exist.
**Behavior**: Removes matching ingress rules.

#### `delete_security_group`
**Required**: `GroupId`
**Precondition**: No running or stopped instances may reference the group. (Real AWS: no dependencies at all.)
**Behavior**: Deletes the security group.

#### `create_key_pair`
**Required**: `KeyName`
**Precondition**: Name must be unique.
**Returns**: `KeyName`, `KeyMaterial` (PEM private key — shown once), `KeyFingerprint`

#### `describe_key_pairs`
**Returns**: List of key pairs with names and fingerprints.

#### `delete_key_pair`
**Required**: `KeyName`
**Precondition**: Key pair must not be referenced by any running instance.
**Behavior**: Deletes the key pair.

### 4.3 Security Group Rules (from AWS EC2 API Reference)

Each security group rule has:
- `IpProtocol`: tcp, udp, icmp, or -1 (all)
- `FromPort` / `ToPort`: port range (for tcp/udp)
- `IpRanges`: list of `{CidrIp, Description}` where CidrIp is in CIDR notation (e.g., `0.0.0.0/0`, `203.0.113.0/24`)
- `Ipv6Ranges`, `PrefixListIds`, `UserIdGroupPairs`: additional source types

**Default behavior**: New security groups have no inbound rules (all inbound traffic denied by default) and one outbound rule allowing all traffic.

### 4.4 AMIs (Amazon Machine Images)

Pre-configured operating system images used to boot instances. Common public AMIs include:
- `ami-0abcdef1234567890` (Amazon Linux 2)
- `ami-0abcdef1234567891` (Ubuntu 22.04 LTS)
- `ami-0abcdef1234567892` (Windows Server 2022)
- `ami-0abcdef1234567893` (Red Hat Enterprise Linux 9)

## 5. Entities

### Instance
**Purpose**: A virtual server that runs applications. The central resource of the environment.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `instance_id` | string | Format: `i-` followed by 8 hex chars, auto-generated, unique | — | Unique identifier |
| `image_id` | string | Must match an AMI in reference data | — | AMI used to boot |
| `instance_type` | string | One of: `t2.micro`, `t2.small`, `t2.medium`, `t3.micro`, `t3.small`, `m5.large`, `c5.large`, `r5.large` | `t2.micro` | Hardware class |
| `state` | string | One of: `pending`, `running`, `stopping`, `stopped`, `shutting-down`, `terminated` | `pending` (on create) | Current lifecycle state |
| `key_name` | string | Must reference an existing key pair | — | SSH key pair name |
| `security_group_ids` | list[string] | Each must reference an existing security group | [] | Associated security groups |
| `private_ip_address` | string | IPv4 format, auto-assigned | — | Primary private IPv4 |
| `public_ip_address` | string | IPv4 format, auto-assigned if in default VPC | — | Public IPv4 (null if stopped) |
| `launch_time` | datetime | Auto-set on creation | — | When instance was launched |
| `termination_protection` | boolean | — | `false` | Prevents accidental termination |
| `tags` | dict(string→string) | Max 10 tags, key max 127 chars, value max 256 chars | {} | User-defined metadata |

### SecurityGroup
**Purpose**: A virtual firewall controlling inbound traffic to instances.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `group_id` | string | Format: `sg-` followed by 8 hex chars, auto-generated, unique | — | Unique identifier |
| `group_name` | string | 1-255 chars, unique per VPC, cannot start with `sg-` | — | Friendly name |
| `description` | string | 1-255 chars | — | Human-readable description |
| `vpc_id` | string | Default: `vpc-default` | `vpc-default` | VPC the group belongs to |
| `ingress_rules` | list[SecurityGroupRule] | Max 50 rules per group | [] | Inbound rules |
| `tags` | dict(string→string) | — | {} | User-defined metadata |

### SecurityGroupRule
**Purpose**: A single ingress permission within a security group.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `rule_id` | string | Format: `sgr-` followed by 8 hex chars | — | Unique rule identifier |
| `ip_protocol` | string | `tcp`, `udp`, `icmp`, or `-1` | `tcp` | IP protocol |
| `from_port` | integer | 0–65535; for ICMP, use type code | — | Start of port range |
| `to_port` | integer | 0–65535; must be ≥ `from_port`; for ICMP, use code | — | End of port range |
| `cidr_ip` | string | Valid IPv4 CIDR (e.g., `0.0.0.0/0`, `10.0.0.0/16`, `203.0.113.0/24`) | — | Source address range |
| `description` | string | 0–255 chars | — | Rule description |

### KeyPair
**Purpose**: SSH credentials for secure instance access.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `key_name` | string | 1-255 chars, unique, alphanumeric + hyphens | — | Identifier |
| `key_fingerprint` | string | Format: `xx:xx:xx:...:xx` (SHA-1 hash) | Auto-generated | Fingerprint of public key |
| `key_material` | string | PEM-encoded private key | Generated on create | Private key (only returned once) |
| `tags` | dict(string→string) | — | {} | User-defined metadata |

### Ami
**Purpose**: Reference data for available machine images (not user-creatable).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `image_id` | string | Format: `ami-` followed by hex | — | Unique AMI identifier |
| `name` | string | — | — | Descriptive name (e.g., "Amazon Linux 2") |
| `description` | string | — | — | Short description |
| `architecture` | string | `x86_64` or `arm64` | `x86_64` | CPU architecture |
| `root_device_type` | string | `ebs` or `instance-store` | `ebs` | Root volume type |

## 6. Tools

### create_instance
**Purpose**: Launch one or more virtual servers.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `image_id` | string | Yes | — | AMI ID to boot from |
| `instance_type` | string | No | `t2.micro` | Hardware class |
| `key_name` | string | No | — | Key pair name for SSH access |
| `security_group_ids` | list[string] | No | [] | Security groups to associate |
| `min_count` | integer | No | 1 | Minimum instances to launch (1-10) |
| `max_count` | integer | No | 1 | Maximum instances to launch (1-10) |
| `termination_protection` | boolean | No | `false` | Enable termination protection |
| `tags` | dict(string→string) | No | {} | Tags to assign |

**Behavior**:
1. Validates `image_id` exists in the AMI reference table. If not → `InvalidImageID.NotFound`.
2. Validates `instance_type` is in the allowed list. If not → `InvalidInstanceType.NotFound`.
3. If `key_name` is provided, validates that a KeyPair with that `key_name` exists. If not → `InvalidKeyPair.NotFound`.
4. For each `security_group_ids`, validates that a SecurityGroup with that `group_id` exists. If any missing → `InvalidSecurityGroupID.NotFound`.
5. Creates instances in `pending` state, then immediately transitions to `running`.
6. Auto-assigns `private_ip_address` (from a simulated subnet pool) and optionally `public_ip_address`.
7. Returns list of created `instance_id`s.

**Returns**: `{instances: [{instance_id, state, instance_type, image_id, key_name, launch_time, private_ip_address, public_ip_address, ...}]}`

**Errors**: `InvalidImageID.NotFound`, `InvalidInstanceType.NotFound`, `InvalidKeyPair.NotFound`, `InvalidSecurityGroupID.NotFound`, `InstanceLimitExceeded`

### describe_instances
**Purpose**: Retrieve details about one or more instances.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `instance_ids` | list[string] | No | [] | If empty, return all instances |
| `filters` | list[Filter] | No | [] | Key-value filters (e.g., `[{"Name": "instance-state-name", "Values": ["running"]}]`) |

**Behavior**: If `instance_ids` provided, returns only matching instances. Unknown IDs are silently omitted (real AWS behavior). Supports filtering by state, tag, etc.

**Returns**: `{reservations: [{instances: [...]}]}` with full instance details.

**Errors**: None (returns empty list for unknown IDs).

### stop_instance
**Purpose**: Stop a running instance (EBS-backed only).

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `instance_ids` | list[string] | Yes | — | Instances to stop |
| `force` | boolean | No | `false` | Force stop if graceful shutdown fails |
| `hibernate` | boolean | No | `false` | Hibernate instead of stop |

**Behavior**:
1. For each instance ID, validates the instance exists. If not → `InvalidInstanceID.NotFound`.
2. Validates the instance state is `running`. If not → `IncorrectInstanceState`.
3. Transitions instance to `stopping`, then to `stopped`.
4. Sets `public_ip_address` to null (loses public IP on stop in default VPC).

**Returns**: `{stopping_instances: [{instance_id, previous_state, current_state}]}`

**Errors**: `InvalidInstanceID.NotFound`, `IncorrectInstanceState`

### start_instance
**Purpose**: Start a previously stopped instance.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `instance_ids` | list[string] | Yes | — | Instances to start |

**Behavior**:
1. Validates each instance exists. If not → `InvalidInstanceID.NotFound`.
2. Validates state is `stopped`. If not → `IncorrectInstanceState`.
3. Transitions instance to `pending`, then to `running`.
4. Re-assigns a new `public_ip_address`.

**Returns**: `{starting_instances: [{instance_id, previous_state, current_state}]}`

**Errors**: `InvalidInstanceID.NotFound`, `IncorrectInstanceState`

### terminate_instance
**Purpose**: Permanently delete one or more instances.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `instance_ids` | list[string] | Yes | — | Instances to terminate |

**Behavior**:
1. Validates each instance exists. If not → `InvalidInstanceID.NotFound`.
2. If instance has `termination_protection = true` → `OperationNotPermitted`.
3. If instance state is `terminated` → operation succeeds with no change (idempotent).
4. Otherwise, transitions to `shutting-down`, then to `terminated`.
5. Removes instance from the active list (but keeps record for ~1 hour in real AWS).

**Returns**: `{terminating_instances: [{instance_id, previous_state, current_state}]}`

**Errors**: `InvalidInstanceID.NotFound`, `OperationNotPermitted`

### create_security_group
**Purpose**: Create a new security group.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `group_name` | string | Yes | — | Name (unique, 1-255 chars, no leading `sg-`) |
| `description` | string | Yes | — | Description (1-255 chars) |

**Behavior**:
1. Validates `group_name` doesn't already exist. If duplicate → `InvalidGroup.Duplicate`.
2. Validates character constraints. If invalid → `InvalidParameterValue`.
3. Creates the group with no ingress rules.
4. Auto-generates `group_id` (format: `sg-xxxxxxxx`).

**Returns**: `{group_id, tags: [], security_group_arn}`

**Errors**: `InvalidGroup.Duplicate`, `InvalidParameterValue`

### describe_security_groups
**Purpose**: Retrieve details about security groups.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `group_ids` | list[string] | No | [] | Filter by IDs. If empty, return all. |
| `group_names` | list[string] | No | [] | Filter by names. |

**Behavior**: Returns matching security groups with their ingress rules.

**Returns**: `{security_groups: [{group_id, group_name, description, vpc_id, ingress_rules, ...}]}`

**Errors**: `InvalidGroupID.NotFound` (if specific ID doesn't exist)

### authorize_security_group_ingress
**Purpose**: Add inbound rules to a security group.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `group_id` | string | Yes | — | Target security group |
| `ip_permissions` | list[IpPermission] | Yes | — | Rules to add |

**IpPermission structure**:
```
{
  "ip_protocol": "tcp" | "udp" | "icmp" | "-1",
  "from_port": integer,
  "to_port": integer,
  "ip_ranges": [{"cidr_ip": "10.0.0.0/16", "description": "..."}]
}
```

**Behavior**:
1. Validates `group_id` exists. If not → `InvalidGroupID.NotFound`.
2. For each permission, validates protocol/port/CIDR format. If invalid → `InvalidParameterValue`.
3. Checks for duplicate rules (same protocol, port range, CIDR). If duplicate → `InvalidPermission.Duplicate`.
4. Adds the rule and returns the created rule IDs.

**Returns**: `{return: true, security_group_rules: [{security_group_rule_id, ...}]}`

**Errors**: `InvalidGroupID.NotFound`, `InvalidParameterValue`, `InvalidPermission.Duplicate`, `RulesPerSecurityGroupLimitExceeded`

### revoke_security_group_ingress
**Purpose**: Remove inbound rules from a security group.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `group_id` | string | Yes | — | Target security group |
| `ip_permissions` | list[IpPermission] | Yes | — | Rules to remove (matched by protocol, port range, CIDR) |

**Behavior**:
1. Validates `group_id` exists. If not → `InvalidGroupID.NotFound`.
2. For each permission, finds matching rule. If no match → `InvalidPermission.NotFound`.
3. Removes the matching rules.

**Returns**: `{return: true}`

**Errors**: `InvalidGroupID.NotFound`, `InvalidPermission.NotFound`

### delete_security_group
**Purpose**: Delete a security group.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `group_id` | string | Yes | — | Security group to delete |

**Behavior**:
1. Validates `group_id` exists. If not → `InvalidGroupID.NotFound`.
2. Checks if any non-terminated instance references this group. If yes → `DependencyViolation`.
3. Deletes the security group and all its rules.

**Returns**: `{return: true}`

**Errors**: `InvalidGroupID.NotFound`, `DependencyViolation`

### create_key_pair
**Purpose**: Create an SSH key pair.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `key_name` | string | Yes | — | Name (1-255 chars, alphanumeric + hyphens, unique) |

**Behavior**:
1. Validates `key_name` doesn't already exist. If duplicate → `InvalidKeyPair.Duplicate`.
2. Generates key material (simulated PEM string) and fingerprint.
3. Stores the public key; returns the private key material once.

**Returns**: `{key_name, key_fingerprint, key_material: "-----BEGIN RSA PRIVATE KEY-----\n...\n-----END RSA PRIVATE KEY-----"}`

**Errors**: `InvalidKeyPair.Duplicate`

### describe_key_pairs
**Purpose**: List key pairs.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `key_names` | list[string] | No | [] | Filter by names. If empty, return all. |

**Behavior**: Returns matching key pairs (without private key material).

**Returns**: `{key_pairs: [{key_name, key_fingerprint, tags}]}`

**Errors**: `InvalidKeyPair.NotFound` (if specific name doesn't exist)

### delete_key_pair
**Purpose**: Delete a key pair.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `key_name` | string | Yes | — | Key pair to delete |

**Behavior**:
1. Validates key pair exists. If not → `InvalidKeyPair.NotFound`.
2. Checks if any non-terminated instance references this key pair. If yes → `DependencyViolation`.
3. Deletes the key pair.

**Returns**: `{return: true}`

**Errors**: `InvalidKeyPair.NotFound`, `DependencyViolation`

### describe_images
**Purpose**: List available AMIs.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `image_ids` | list[string] | No | [] | Filter by AMI IDs. If empty, return all. |
| `owners` | list[string] | No | [] | Filter by owner (e.g., `amazon`, `self`) |

**Behavior**: Returns matching AMI reference data.

**Returns**: `{images: [{image_id, name, description, architecture, root_device_type}]}`

**Errors**: `InvalidImageID.NotFound`

### describe_instance_types
**Purpose**: List available instance types with specifications.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `instance_types` | list[string] | No | [] | Filter by type. If empty, return all. |

**Behavior**: Returns instance type specs.

**Returns**: `{instance_types: [{instance_type, vcpu, memory_gib, network_performance}]}`

**Errors**: None.

## 7. Complexity Design

### Resource Lifecycles & State Machines

**Instance State Machine**:
```
                      ┌─────────────────────────────────────┐
                      │                                     │
    (create) ──> pending ──> running ──> stopping ──> stopped
                      │        │  │                        │
                      │        │  └── shutting-down ──> terminated
                      │        │           │
                      │        └── (terminate) ────────────┘
                      │                                     │
                      └─────────────────────────────────────┘
```

**Valid transitions (14 total)**:
1. `(none)` → `pending` (create_instance)
2. `pending` → `running` (automatic after boot)
3. `running` → `stopping` (stop_instance)
4. `stopping` → `stopped` (automatic after shutdown)
5. `stopped` → `pending` (start_instance)
6. `running` → `shutting-down` (terminate_instance)
7. `shutting-down` → `terminated` (automatic)
8. `stopped` → `shutting-down` (terminate_instance)
9. `terminated` → (no transitions — terminal state)

### Rules (Condition → Outcome Policies)

1. **Key Pair Uniqueness** — A user tries to create a key pair with the name "web-server-key" and succeeds. They then try to create another key pair with the same name. → The request is rejected with `InvalidKeyPair.Duplicate`. Key pair names are immutable identifiers.

2. **Security Group Name Uniqueness per VPC** — A user creates a security group named "web-sg" in the default VPC. They then try to create another group also named "web-sg" in the same VPC. → The request fails with `InvalidGroup.Duplicate`. Group names are case-insensitive and must be unique within a VPC.

3. **Security Group Description Constraint** — A user provides a description that is empty, or exceeds 255 characters, or contains disallowed characters. → The request fails with `InvalidParameterValue`. Descriptions must be 1-255 characters using only a-z, A-Z, 0-9, spaces, and `._-:/()#,@[]+=&;{}!$*`.

4. **Ingress Rule CIDR Canonicalization** — A user tries to add a rule with CIDR `100.68.0.18/18`. → The system canonicalizes it to `100.68.0.0/18`. If a rule with `100.68.0.0/18` already exists, the request fails with `InvalidPermission.Duplicate` because the canonical forms match.

5. **Instance State Transition Guard** — A user tries to stop an instance that is already in `stopped` state, or start an instance that is already in `running` state. → The request fails with `IncorrectInstanceState`. Only specific transitions are allowed per the state machine.

6. **Termination Protection** — A user enables termination protection on an important production instance. Later, they try to terminate it without disabling protection first. → The request fails with `OperationNotPermitted`. The user must first disable termination protection on the instance (via a modify operation) before termination can proceed.

7. **Terminated Instance Visibility** — A user terminates an instance. They then call `describe_instances` without filters. → The terminated instance still appears in results for a short retention period (simulated as "persistent in environment until explicitly cleaned"). This tests whether the agent filters by state when looking for "running" instances.

8. **Public IP Loss on Stop** — A user stops a running instance that has a public IP address assigned by AWS (not an Elastic IP). After the instance transitions to `stopped`, the public IP field is set to null. When they start the instance again, it receives a *new* public IP address. An agent that relies on the old IP will fail to connect.

9. **Default Security Group** — A user launches an instance without specifying any security group. → The system automatically associates the `default` security group (which exists by default with no inbound rules). The instance is accessible only by other instances in the same security group.

10. **Cleanup Ordering** — A user tries to delete a security group that is still referenced by running instances. → The request fails with `DependencyViolation`. The user must first terminate (or reassign) all referencing instances before the security group can be deleted.

### Dependencies (Cross-Entity Checks)

1. **Instance → Key Pair** — `create_instance` requires that if `key_name` is specified, a KeyPair with that name must already exist. You cannot launch an instance with a non-existent or deleted key pair.

2. **Instance → Security Group** — `create_instance` requires that all `security_group_ids` reference existing SecurityGroups. You cannot launch an instance with a non-existent security group.

3. **Security Group Deletion → Instance** — `delete_security_group` checks that no non-terminated instances reference the group. This is a reverse dependency: instances "hold a reference" to the group, blocking its deletion.

4. **Key Pair Deletion → Instance** — `delete_key_pair` checks that no non-terminated instances reference the key pair via their `key_name` field. If any running or stopped instance uses this key, deletion is blocked.

5. **Ingress Rule → Security Group** — `authorize_security_group_ingress` and `revoke_security_group_ingress` require the target security group to exist.

6. **Default Security Group Auto-Creation** — The environment ships with a pre-existing `default` security group and at least one pre-existing key pair. These are created at environment initialization and serve as the "messy" pre-existing state that tests the agent's clean-slate bias.

### Constraints (Field-Level or Structural Limits)

1. **Maximum Security Group Rules**: A single security group can have at most **50 ingress rules**. Attempting to add a 51st rule fails with `RulesPerSecurityGroupLimitExceeded`.

2. **Maximum Instance Count**: A single `create_instance` call can launch at most **10 instances** at once. Attempting `max_count=20` fails with `InstanceLimitExceeded`.

3. **Security Group Name Format**: Names cannot start with `sg-` (reserved prefix) and are limited to 255 characters. Valid characters: a-z, A-Z, 0-9, spaces, and `._-:/()#,@[]+=&;{}!$*`.

4. **Key Pair Name Format**: Key names can only contain letters, numbers, hyphens, and underscores. Length 1-255 characters.

5. **CIDR Validation**: All CIDR blocks must be valid IPv4 CIDR notation. `10.0.0.0/16` is valid; `10.0.0.0/33` or `10.0.0.0/abc` is rejected with `InvalidParameterValue`.

6. **Port Range Constraints**: For TCP/UDP rules, `from_port` must be ≤ `to_port`, both in range 0-65535. For ICMP rules, port fields represent type/code.

7. **State Transition Atomicity**: When operating on multiple instances in a single call (e.g., `stop_instance(["i-a", "i-b", "i-c"])`), if any instance is in an invalid state, the entire batch operation fails (real AWS behavior: only instances in the same AZ fail together; simplified: all fail if any fails).

8. **Tag Limits**: Each resource can have at most 10 tags. Tag keys are limited to 127 characters, values to 256 characters. Keys cannot start with `aws:`.

## 8. Reference Data

### Available AMIs (pre-populated, read-only)

| image_id | name | description | architecture | root_device_type |
|---|---|---|---|---|
| `ami-0a1b2c3d4e5f67890` | Amazon Linux 2023 | Amazon Linux 2023 AMI | x86_64 | ebs |
| `ami-0a1b2c3d4e5f67891` | Amazon Linux 2 | Amazon Linux 2 AMI with 5.10 kernel | x86_64 | ebs |
| `ami-0a1b2c3d4e5f67892` | Ubuntu 22.04 LTS | Ubuntu Server 22.04 LTS (Jammy) | x86_64 | ebs |
| `ami-0a1b2c3d4e5f67893` | Ubuntu 24.04 LTS | Ubuntu Server 24.04 LTS (Noble) | x86_64 | ebs |
| `ami-0a1b2c3d4e5f67894` | Red Hat Enterprise Linux 9 | RHEL 9 AMI | x86_64 | ebs |
| `ami-0a1b2c3d4e5f67895` | Windows Server 2022 | Windows Server 2022 Full Desktop | x86_64 | ebs |
| `ami-0a1b2c3d4e5f67896` | Windows Server 2019 | Windows Server 2019 Core | x86_64 | ebs |
| `ami-0a1b2c3d4e5f67897` | Debian 12 | Debian 12 (Bookworm) AMI | x86_64 | ebs |
| `ami-0a1b2c3d4e5f67898` | SUSE Linux Enterprise Server 15 | SLES 15 SP5 | x86_64 | ebs |
| `ami-0a1b2c3d4e5f67899` | Amazon Linux 2023 (ARM) | Amazon Linux 2023 for ARM/Graviton | arm64 | ebs |

### Available Instance Types (pre-populated, read-only)

| instance_type | vcpu | memory_gib | network_performance |
|---|---|---|---|
| `t2.micro` | 1 | 1 | Low to Moderate |
| `t2.small` | 1 | 2 | Low to Moderate |
| `t2.medium` | 2 | 4 | Moderate |
| `t3.micro` | 2 | 1 | Up to 5 Gigabit |
| `t3.small` | 2 | 2 | Up to 5 Gigabit |
| `t3.medium` | 2 | 4 | Up to 5 Gigabit |
| `m5.large` | 2 | 8 | Up to 10 Gigabit |
| `m5.xlarge` | 4 | 16 | Up to 10 Gigabit |
| `c5.large` | 2 | 4 | Up to 10 Gigabit |
| `c5.xlarge` | 4 | 8 | Up to 10 Gigabit |
| `r5.large` | 2 | 16 | Up to 10 Gigabit |
| `r5.xlarge` | 4 | 32 | Up to 10 Gigabit |
| `t4g.micro` | 2 | 1 | Up to 5 Gigabit |
| `t4g.small` | 2 | 2 | Up to 5 Gigabit |
| `m6g.large` | 2 | 8 | Up to 10 Gigabit |
| `c6g.large` | 2 | 4 | Up to 10 Gigabit |

### Pre-existing Environment State (the "messy" initial state)

| Resource Type | Name/ID | State | Notes |
|---|---|---|---|
| SecurityGroup | `default` (`sg-00000001`) | active | Default VPC security group. Contains no ingress rules. |
| SecurityGroup | `web-sg` (`sg-00000002`) | active | Pre-created "web server" group. Has SSH (22) and HTTP (80) ingress from `0.0.0.0/0`. |
| SecurityGroup | `db-sg` (`sg-00000003`) | active | Pre-created "database" group. Has MySQL (3306) ingress from `10.0.0.0/16`. |
| KeyPair | `default-key` | active | Pre-existing default key pair. Fingerprint: `12:34:56:78:9a:bc:de:f0:12:34:56:78:9a:bc:de:f0`. |
| KeyPair | `admin-key` | active | Pre-existing admin key pair. Fingerprint: `ab:cd:ef:01:23:45:67:89:ab:cd:ef:01:23:45:67:89`. |
| Instance | `i-00000001` | `running` | Running instance: t2.micro, Amazon Linux 2, key=default-key, sg=web-sg, IP=10.0.1.10 |
| Instance | `i-00000002` | `stopped` | Stopped instance: t2.small, Ubuntu 22.04, key=admin-key, sg=default, IP=null |
| Instance | `i-00000003` | `running` | Running instance: m5.large, Windows Server 2022, key=admin-key, sg=db-sg, IP=10.0.1.20, termination_protection=true |

## 9. Sources

| URL | What It Contributed |
|---|---|
| https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-instance-lifecycle.html | Complete instance state machine with all 6 states, transition rules, billing per state, and differences between stop/start/reboot/terminate |
| https://docs.aws.amazon.com/boto3/latest/reference/services/ec2/client/run_instances.html | Full RunInstances request syntax, all parameters, required vs optional fields, validation rules, error conditions |
| https://docs.aws.amazon.com/boto3/latest/reference/services/ec2/client/describe_instances.html | DescribeInstances response structure, filter syntax, pagination, state codes |
| https://docs.aws.amazon.com/boto3/latest/reference/services/ec2/client/stop_instances.html | StopInstances parameters (Hibernate, Force, SkipOsShutdown), preconditions, response schema |
| https://docs.aws.amazon.com/boto3/latest/reference/services/ec2/client/start_instances.html | StartInstances parameters, preconditions (instance must be stopped), tenancy limitations |
| https://docs.aws.amazon.com/boto3/latest/reference/services/ec2/client/terminate_instances.html | TerminateInstances behavior (idempotent, termination protection handling, cross-AZ partial failure), response with current/previous state |
| https://docs.aws.amazon.com/boto3/latest/reference/services/ec2/client/create_security_group.html | CreateSecurityGroup parameter constraints (name length, character set, VPC uniqueness), response with GroupId |
| https://docs.aws.amazon.com/boto3/latest/reference/services/ec2/client/authorize_security_group_ingress.html | IpPermissions structure, protocol/port/CIDR validation, canonicalization, duplicate detection, rule limit |
| https://docs.aws.amazon.com/boto3/latest/reference/services/ec2/client/create_key_pair.html | CreateKeyPair flow, return fields (key_material shown once), fingerprint format |
| https://arxiv.org/html/2605.10787v2 | ComplexMCP benchmark design patterns: seed-driven initialization, "clean-slate bias" failure mode, tool interdependency topology, state-based deterministic evaluation |
| https://github.com/AIDC-AI/complex-mcp | Reference implementation for interdependent tool sandboxes, 7 stateful application patterns |
| https://serverfault.com/questions/546012/how-to-determine-aws-security-group-dependencies | Security group dependency resolution: instances holding references block deletion |
| https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-ec2-securitygroup.html | CloudFormation security group resource specification, default egress rule behavior |