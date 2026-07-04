# IAManager — AWS Identity and Access Management Environment

## 1. Existing-Environment Analysis

**Covered domains:**

| Domain | Environments | Coverage |
|--------|-------------|----------|
| finance | PaymentGate, PaymentGateway, PaymentHub, SubManager | **Heavy** — 4 environments, all Stripe-based payment processing & billing. |
| ip | DnsManager (AWS Route 53) | **Thin** — 1 environment, DNS only. |
| resource | CloudFrontCDN, CloudInfraManager, CloudVM | **Moderate** — 3 environments, all cloud infrastructure (compute, CDN). |

**Domains with zero coverage:** social_media, academic, legal, health, business, **security**, code, energy, environment, agriculture, travel, film, gaming.

**Gap identified:** The **security** domain is completely absent. Access control and identity management is a natural adjacent system to both the finance environments (who can create payments?) and the resource environments (who can launch instances?). AWS IAM is one of the most widely-used, complex, and rule-dense APIs in cloud computing, with a rich state machine, cross-entity dependencies, and a policy evaluation engine that produces non-trivial reasoning tasks — ideal for a complex environment.

## 2. Proposed Research Directions

### Candidate 1: **IAManager** (security domain)
AWS Identity and Access Management — manage Users, Groups, Roles, Policies, Access Keys, and simulate policy evaluation to determine whether an action is allowed or denied.

### Candidate 2: **CertManager** (security domain)
AWS Certificate Manager / SSL/TLS certificate lifecycle — request, validate, renew, and deploy certificates with domain validation, email validation, and expiry rules.

### Candidate 3: **SecretVault** (security domain)
AWS Secrets Manager / HashiCorp Vault — store, rotate, and access secrets with automatic rotation schedules, versioning, and access auditing.

**Commitment: IAManager (security domain)** — IAM is the richest API of the three: it has 7+ entity types, multiple policy types (identity-based, resource-based, permissions boundaries, SCPs), a multi-step policy evaluation engine, versioned policies, and real-world puzzles (the "Learn AWS IAM" benchmark has 12 interactive levels testing precisely the evaluation logic). It also pairs naturally with the existing CloudInfraManager and CloudVM environments — an agent could create an IAM user, attach a policy, then use that user's credentials to launch an EC2 instance.

## 3. Overview

**IAManager** is a simulated AWS Identity and Access Management (IAM) environment. It models the full IAM API for managing access to AWS resources. The core resources are:

- **User** — A person or application that can authenticate and make API calls.
- **Group** — A collection of users; policies attached to a group apply to all members.
- **Role** — An identity with permissions that can be assumed by trusted entities.
- **Policy** — A JSON document defining permissions (managed: reusable; inline: embedded in a single entity).
- **PolicyVersion** — Versioned snapshots of a managed policy (max 5 versions, one default).
- **AccessKey** — Long-term credentials for programmatic access by a user.
- **GroupMembership** — The relationship between a user and a group.

The central complexity driver is the **policy evaluation engine**: the `simulate_principal_policy` tool evaluates whether a given action (e.g., `s3:GetObject`) on a given resource (e.g., `arn:aws:s3:::my-bucket`) is `allowed`, `explicitDeny`, or `implicitDeny` based on the intersection of identity-based policies, resource-based policies, permissions boundaries, and session policies — applying the rules: (1) explicit deny overrides any allow, (2) by default everything is implicitly denied, (3) an action must be explicitly allowed somewhere.

## 4. Research Findings

### 4.1 Policy Evaluation Logic (Core Complexity)
- **Default**: All requests are implicitly denied (except root user).
- **Explicit Deny** overrides **Explicit Allow** — found anywhere in the policy chain.
- **Identity-based policies** attached to user, groups the user belongs to, or role.
- **Resource-based policies** (role trust policies) — allow principals to assume a role.
- **Permissions Boundaries** — a managed policy that caps the maximum permissions an identity-based policy can grant. Result = intersection of identity-based policy and boundary.
- **SCPs** (service control policies) — organization-level guardrails. Result = intersection of all policy types.
- **Session policies** — passed when assuming a role. Intersection with identity-based policies.
- **Evaluation order**: (1) Check explicit deny → if found, deny. (2) Check SCPs → if no allow, deny. (3) Check resource-based policies → if allow, allow. (4) Check identity-based + permissions boundary + session policy intersection.

### 4.2 Key Quotas (from AWS docs)
- Managed policies per account: 1,500 (default), max 10,000
- Groups per account: 300
- Roles per account: 1,000
- Managed policies per role: 10 (default), max 25
- Managed policies per user: 10 (default), max 20
- Managed policies per group: 10 (max, non-adjustable)
- Policy document size: 6,144 characters (managed), 2,048 (user inline), 10,240 (role inline)
- Role trust policy length: 2,048 chars (default), 8,192 (max)
- Policy versions per managed policy: 5 (max, non-adjustable)
- Access keys per user: 2 (max)
- Groups a user can belong to: 10 (max)

### 4.3 Naming Constraints
- Names: alphanumeric with `+=,.@-_`, max 64 chars (user, role), 128 chars (group, policy)
- Case-insensitive uniqueness: cannot create both "Admin" and "admin"
- Path: max 512 chars, must start and end with `/`

### 4.4 Evaluation Result Schema
The `SimulatePrincipalPolicy` API returns:
- `EvalDecision`: `allowed` | `explicitDeny` | `implicitDeny`
- `EvalActionName`: the action being tested
- `EvalResourceName`: the resource ARN
- `MatchedStatements`: which policy statements matched
- `MissingContextValues`: condition keys required but not provided
- `PermissionsBoundaryDecisionDetail`: `{AllowedByPermissionsBoundary: bool}`
- `OrganizationsDecisionDetail`: `{AllowedByOrganizations: bool}`
- `EvalDecisionDetails`: per-policy-type breakdown (for cross-account)

### 4.5 Puzzle Benchmarks
The "Learn AWS IAM" project (12 levels) demonstrates the kind of reasoning tasks IAM creates:
- Level 1-3: Identity-based and resource-based policy basics
- Level 4-6: Cross-account access patterns
- Level 7-9: ABAC with tags (condition keys)
- Level 10-11: Service Control Policies
- Level 12: Permissions boundaries

Each level gives a scenario, existing policies, and the agent must write/edit JSON policy documents until `simulate_principal_policy` returns the expected decision.

## 5. Entities

### User
**Purpose:** Represents a person or application identity. Can have passwords, access keys, and policies attached directly or via group membership.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| user_id | string | Auto-generated, prefix `AIDA` + 16+ alphanumeric | (auto) | Stable unique identifier |
| user_name | string | 1-64 chars, pattern `[\w+=,.@-]+`, unique per account | (required) | Friendly name |
| path | string | 1-512 chars, must start/end with `/`, default `/` | "/" | Hierarchical path in IAM namespace |
| arn | string | Auto-generated format `arn:aws:iam::<account>:user/<path><name>` | (auto) | Amazon Resource Name |
| create_date | string (ISO 8601) | Auto-generated | (auto) | Creation timestamp |
| password_last_used | string (ISO 8601) or null | Nullable | null | Last console sign-in |
| permissions_boundary | dict or null | Nullable, contains `{policy_arn, policy_name}` | null | ARN of the managed policy used as permissions boundary |
| tags | list[dict] | Max 50 items, each with key (1-128 chars) and value (0-256 chars) | [] | Key-value metadata |
| is_deleted | boolean | Read-only | false | Soft-delete flag |

### Group
**Purpose:** A container for users. Policies attached to a group apply to all members. Groups cannot be nested.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| group_id | string | Auto-generated, prefix `AGPA` + 16+ alphanumeric | (auto) | Stable unique identifier |
| group_name | string | 1-128 chars, pattern `[\w+=,.@-]+`, unique per account | (required) | Friendly name |
| path | string | 1-512 chars, must start/end with `/`, default `/` | "/" | Hierarchical path |
| arn | string | Auto-generated | (auto) | Amazon Resource Name |
| create_date | string (ISO 8601) | Auto-generated | (auto) | Creation timestamp |
| tags | list[dict] | Max 50 items | [] | Key-value metadata |

### Role
**Purpose:** An identity with permissions that can be assumed by trusted entities (users, services, or federated identities). Has a trust policy that defines who can assume it.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| role_id | string | Auto-generated, prefix `AROA` + 16+ alphanumeric | (auto) | Stable unique identifier |
| role_name | string | 1-64 chars, pattern `[\w+=,.@-]+`, unique per account | (required) | Friendly name |
| path | string | 1-512 chars, must start/end with `/`, default `/` | "/" | Hierarchical path |
| arn | string | Auto-generated | (auto) | Amazon Resource Name |
| create_date | string (ISO 8601) | Auto-generated | (auto) | Creation timestamp |
| assume_role_policy_document | string (JSON) | 1-131072 chars, valid JSON policy | (required) | Trust policy — defines who can assume this role |
| description | string | 0-1000 chars | "" | Human-readable description |
| max_session_duration | integer | 3600-43200 seconds | 3600 | Max session length when role is assumed |
| permissions_boundary | dict or null | Nullable, contains `{policy_arn, policy_name}` | null | ARN of managed policy used as permissions boundary |
| tags | list[dict] | Max 50 items | [] | Key-value metadata |

### ManagedPolicy
**Purpose:** A standalone, reusable policy document that can be attached to multiple users, groups, or roles. Has up to 5 versions with one designated as default.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| policy_id | string | Auto-generated, prefix `ANPA` + 16+ alphanumeric | (auto) | Stable unique identifier |
| policy_name | string | 1-128 chars, pattern `[\w+=,.@-]+`, unique per account | (required) | Friendly name |
| path | string | 1-512 chars, pattern `((/[A-Za-z0-9.,+@=_-]+)*)/`, default `/` | "/" | Hierarchical path |
| arn | string | Auto-generated | (auto) | Amazon Resource Name |
| description | string | 0-1000 chars, immutable after creation | "" | Human-readable description |
| policy_document | string (JSON) | 1-6144 chars (effective), valid IAM policy JSON | (required) | The JSON policy document for the default version |
| default_version_id | string | Auto-generated, pattern `v[1-9][0-9]*` | "v1" | The version designated as default |
| attachment_count | integer | 0+, read-only | 0 | Number of entities this policy is attached to |
| permissions_boundary_usage_count | integer | 0+, read-only | 0 | Number of entities using this as permissions boundary |
| is_attachable | boolean | Read-only | true | Whether policy can be attached |
| create_date | string (ISO 8601) | Auto-generated | (auto) | Creation timestamp |
| update_date | string (ISO 8601) | Auto-generated | (auto) | Last modification timestamp |
| tags | list[dict] | Max 50 items | [] | Key-value metadata |

### PolicyVersion
**Purpose:** A versioned snapshot of a managed policy document. Each managed policy can have up to 5 versions. One version is the default (active) version.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| policy_id | string | FK to ManagedPolicy | (required) | Parent managed policy |
| version_id | string | Auto-generated, `v1`-`v5` | (auto) | Version identifier |
| document | string (JSON) | 1-6144 chars | (required) | The JSON policy document |
| is_default_version | boolean | Exactly one version per policy is default | false | Whether this is the active version |
| create_date | string (ISO 8601) | Auto-generated | (auto) | When this version was created |

### AccessKey
**Purpose:** Long-term credentials for programmatic API access. Each user can have up to 2 access keys.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| access_key_id | string | Auto-generated, 16-128 chars, pattern `[\w]+`, prefix `AKIA` | (auto) | The access key ID |
| secret_access_key | string | Auto-generated, returned only on creation | (auto) | The secret key for signing requests |
| user_name | string | FK to User | (required) | The user this key belongs to |
| status | string | `Active` or `Inactive` | "Active" | Whether the key can be used for API calls |
| create_date | string (ISO 8601) | Auto-generated | (auto) | Creation timestamp |

### InlinePolicy
**Purpose:** A policy embedded directly in a single user, group, or role. Deleted when the parent entity is deleted. Not versioned.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| policy_name | string | 1-128 chars, unique per parent entity | (required) | Name of the inline policy |
| parent_type | string | `user`, `group`, or `role` | (required) | Type of parent entity |
| parent_name | string | FK to the named entity | (required) | Name of the parent entity (user_name, group_name, or role_name) |
| policy_document | string (JSON) | Valid JSON policy; size limit depends on parent type | (required) | The JSON policy document |

### SimulationResult
**Purpose:** The outcome of a policy simulation for a single action+resource pair.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| eval_action_name | string | 3-128 chars, format `service:action` (e.g. `s3:GetObject`) | (required) | The API operation tested |
| eval_resource_name | string | 1-2048 chars | (required) | The ARN of the resource |
| eval_decision | string | `allowed`, `explicitDeny`, or `implicitDeny` | (required) | The final authorization decision |
| eval_decision_details | dict | Contains per-policy-type decision breakdown | {} | How each policy type evaluated |
| matched_statements | list[dict] | List of `{source_policy_id, source_policy_type, start_position, end_position}` | [] | Which policy statements matched |
| missing_context_values | list[string] | Condition keys required but not supplied | [] | Context keys absent from simulation input |
| permissions_boundary_decision | dict | `{allowed_by_permissions_boundary: bool}` | (auto) | Effect of permissions boundary |
| organizations_decision | dict | `{allowed_by_organizations: bool}` | (auto) | Effect of SCPs (if any) |
| resource_specific_results | list[dict] | Per-resource breakdown | [] | Detailed results for each resource |

## 6. Tools

### User Management

**`create_user`**
- Parameters: `user_name` (required, 1-64 chars), `path` (default "/"), `tags` (optional, max 50), `permissions_boundary` (optional, ARN string or null), `tags` (optional)
- Behavior: Creates a new user. Auto-generates user_id and ARN. Validates name uniqueness, path format, tags constraints. If permissions_boundary is provided, the policy must exist and be attachable.
- Returns: User object
- Errors: `EntityAlreadyExists` (409), `InvalidInput` (400), `LimitExceeded` (409), `NoSuchEntity` (404 if permissions boundary policy not found), `MalformedPolicyDocument` (400 if boundary is malformed)

**`get_user`**
- Parameters: `user_name` (required)
- Returns: User object
- Errors: `NoSuchEntity` (404)

**`update_user`**
- Parameters: `user_name` (required), `new_user_name` (optional), `new_path` (optional)
- Behavior: Updates mutable fields. `new_user_name` must be unique across account. Returns updated User.
- Errors: `NoSuchEntity` (404), `EntityAlreadyExists` (409 if new name taken), `ConcurrentModification` (409)

**`delete_user`**
- Parameters: `user_name` (required)
- Behavior: Deletes the user. Fails if the user still has access keys, inline policies, or is a member of any group. (Must clean up dependencies first.) Returns: `{deleted: true, user_name: ...}`
- Errors: `NoSuchEntity` (404), `DeleteConflict` (409 if dependencies exist)

**`list_users`**
- Parameters: `path_prefix` (optional, default "/"), `max_items` (1-1000, default 100), `marker` (optional)
- Returns: `{users: [User...], is_truncated: bool, marker: string (if truncated)}`

### Group Management

**`create_group`**
- Parameters: `group_name` (required, 1-128 chars), `path` (default "/"), `tags` (optional)
- Behavior: Creates a new group. Validates uniqueness and constraints.
- Returns: Group object
- Errors: `EntityAlreadyExists` (409), `LimitExceeded` (409)

**`get_group`**
- Parameters: `group_name` (required)
- Returns: Group object with list of member users
- Errors: `NoSuchEntity` (404)

**`update_group`**
- Parameters: `group_name` (required), `new_group_name` (optional), `new_path` (optional)
- Returns: Updated Group object
- Errors: `NoSuchEntity` (404), `EntityAlreadyExists` (409)

**`delete_group`**
- Parameters: `group_name` (required)
- Behavior: Deletes the group. Fails if group still has members or inline policies.
- Returns: `{deleted: true, group_name: ...}`
- Errors: `NoSuchEntity` (404), `DeleteConflict` (409)

**`list_groups`**
- Parameters: `path_prefix` (optional, "/"), `max_items`, `marker`
- Returns: `{groups: [Group...], is_truncated, marker}`

**`add_user_to_group`**
- Parameters: `user_name` (required), `group_name` (required)
- Behavior: Adds user to group. Fails if user already in group, group is full (max members), or user would exceed 10 group memberships.
- Errors: `NoSuchEntity` (404), `LimitExceeded` (409), `EntityAlreadyExists` (409)

**`remove_user_from_group`**
- Parameters: `user_name` (required), `group_name` (required)
- Behavior: Removes user from group. Fails if user not in group.
- Errors: `NoSuchEntity` (404)

**`list_groups_for_user`**
- Parameters: `user_name` (required), `max_items`, `marker`
- Returns: `{groups: [Group...], is_truncated, marker}`
- Errors: `NoSuchEntity` (404)

### Role Management

**`create_role`**
- Parameters: `role_name` (required, 1-64 chars), `assume_role_policy_document` (required, valid JSON trust policy), `path` (default "/"), `description` (default ""), `max_session_duration` (3600-43200, default 3600), `permissions_boundary` (optional, ARN or null), `tags` (optional)
- Behavior: Creates a role. The trust policy (assume_role_policy_document) defines which principals can assume this role. It must have a `Principal` element.
- Returns: Role object
- Errors: `EntityAlreadyExists` (409), `MalformedPolicyDocument` (400), `LimitExceeded` (409), `InvalidInput` (400)

**`get_role`**
- Parameters: `role_name` (required)
- Returns: Role object
- Errors: `NoSuchEntity` (404)

**`update_role`**
- Parameters: `role_name` (required), `description` (optional), `max_session_duration` (optional)
- Returns: Updated Role object
- Errors: `NoSuchEntity` (404)

**`update_assume_role_policy`**
- Parameters: `role_name` (required), `policy_document` (required, valid JSON)
- Behavior: Replaces the trust policy on a role.
- Errors: `NoSuchEntity` (404), `MalformedPolicyDocument` (400), `LimitExceeded` (409)

**`delete_role`**
- Parameters: `role_name` (required)
- Behavior: Deletes the role. Fails if the role still has inline policies, managed policies attached, or a permissions boundary set.
- Returns: `{deleted: true, role_name: ...}`
- Errors: `NoSuchEntity` (404), `DeleteConflict` (409)

**`list_roles`**
- Parameters: `path_prefix` (optional, "/"), `max_items`, `marker`
- Returns: `{roles: [Role...], is_truncated, marker}`

### Managed Policy Management

**`create_policy`**
- Parameters: `policy_name` (required, 1-128 chars), `policy_document` (required, valid JSON policy), `path` (default "/"), `description` (optional, 0-1000 chars, immutable), `tags` (optional)
- Behavior: Creates a managed policy with default version `v1`. Policy document must be valid IAM JSON (max 6144 effective chars after whitespace removal). Validates JSON syntax and IAM policy grammar.
- Returns: ManagedPolicy object
- Errors: `EntityAlreadyExists` (409), `MalformedPolicyDocument` (400), `LimitExceeded` (409), `InvalidInput` (400)

**`get_policy`**
- Parameters: `policy_arn` (required)
- Returns: ManagedPolicy object (without the document — use get_policy_version for that)
- Errors: `NoSuchEntity` (404)

**`list_policies`**
- Parameters: `scope` ("All" or "Local", default "All"), `only_attached` (bool, default false), `path_prefix` (optional), `max_items`, `marker`
- Returns: `{policies: [ManagedPolicy...], is_truncated, marker}`

**`delete_policy`**
- Parameters: `policy_arn` (required)
- Behavior: Deletes the managed policy. Fails if attachment_count > 0 or permissions_boundary_usage_count > 0. Also fails if there are more than 1 version (only policies with a single version can be deleted).
- Returns: `{deleted: true, policy_arn: ...}`
- Errors: `NoSuchEntity` (404), `DeleteConflict` (409)

**`create_policy_version`**
- Parameters: `policy_arn` (required), `policy_document` (required, valid JSON), `set_as_default` (bool, default false)
- Behavior: Creates a new version of a managed policy. Max 5 versions per policy. If 5 exist, must delete one first (via delete_policy_version). If set_as_default=true, the new version becomes the active version.
- Returns: PolicyVersion object
- Errors: `NoSuchEntity` (404), `LimitExceeded` (409 if 5 versions exist), `MalformedPolicyDocument` (400)

**`get_policy_version`**
- Parameters: `policy_arn` (required), `version_id` (required)
- Returns: PolicyVersion object (with full document)
- Errors: `NoSuchEntity` (404)

**`list_policy_versions`**
- Parameters: `policy_arn` (required), `max_items`, `marker`
- Returns: `{versions: [PolicyVersion...], is_truncated, marker}`
- Errors: `NoSuchEntity` (404)

**`delete_policy_version`**
- Parameters: `policy_arn` (required), `version_id` (required)
- Behavior: Deletes a non-default version. The default version cannot be deleted (use set_default_policy_version first).
- Errors: `NoSuchEntity` (404), `DeleteConflict` (409 if it's the default version)

**`set_default_policy_version`**
- Parameters: `policy_arn` (required), `version_id` (required)
- Behavior: Sets an existing version as the default (active) version.
- Returns: `{policy_arn: ..., default_version_id: ...}`
- Errors: `NoSuchEntity` (404)

### Policy Attachment

**`attach_user_policy`** / **`attach_group_policy`** / **`attach_role_policy`**
- Parameters: `user_name`|`group_name`|`role_name` (required), `policy_arn` (required)
- Behavior: Attaches a managed policy to the entity. Validates policy is attachable, entity exists, and quota not exceeded (10 per user/group, 10 per role default).
- Errors: `NoSuchEntity` (404), `LimitExceeded` (409), `EntityAlreadyExists` (409 if already attached)

**`detach_user_policy`** / **`detach_group_policy`** / **`detach_role_policy`**
- Parameters: `user_name`|`group_name`|`role_name` (required), `policy_arn` (required)
- Behavior: Detaches a managed policy from the entity.
- Errors: `NoSuchEntity` (404)

**`list_attached_user_policies`** / **`list_attached_group_policies`** / **`list_attached_role_policies`**
- Parameters: `user_name`|`group_name`|`role_name` (required), `max_items`, `marker`
- Returns: `{attached_policies: [{policy_arn, policy_name}...], is_truncated, marker}`
- Errors: `NoSuchEntity` (404)

### Inline Policy Management

**`put_user_policy`** / **`put_group_policy`** / **`put_role_policy`**
- Parameters: `user_name`|`group_name`|`role_name` (required), `policy_name` (required, 1-128 chars), `policy_document` (required, valid JSON)
- Behavior: Creates or updates an inline policy on the entity. Size limits: 2,048 chars (user inline), 5,120 (group inline), 10,240 (role inline) — whitespace not counted.
- Errors: `NoSuchEntity` (404), `MalformedPolicyDocument` (400), `LimitExceeded` (409)

**`get_user_policy`** / **`get_group_policy`** / **`get_role_policy`**
- Parameters: `user_name`|`group_name`|`role_name` (required), `policy_name` (required)
- Returns: InlinePolicy object
- Errors: `NoSuchEntity` (404)

**`delete_user_policy`** / **`delete_group_policy`** / **`delete_role_policy`**
- Parameters: `user_name`|`group_name`|`role_name` (required), `policy_name` (required)
- Errors: `NoSuchEntity` (404)

**`list_user_policies`** / **`list_group_policies`** / **`list_role_policies`**
- Parameters: `user_name`|`group_name`|`role_name` (required), `max_items`, `marker`
- Returns: `{policy_names: [string...], is_truncated, marker}`
- Errors: `NoSuchEntity` (404)

### Access Key Management

**`create_access_key`**
- Parameters: `user_name` (required)
- Behavior: Creates a new access key for the user. Returns the AccessKey with both access_key_id and secret_access_key (shown only once). Max 2 keys per user.
- Returns: AccessKey object (includes secret_access_key)
- Errors: `NoSuchEntity` (404), `LimitExceeded` (409 if 2 keys exist)

**`update_access_key`**
- Parameters: `user_name` (required), `access_key_id` (required), `status` (required, "Active" or "Inactive")
- Behavior: Activates or deactivates an access key.
- Errors: `NoSuchEntity` (404)

**`delete_access_key`**
- Parameters: `user_name` (required), `access_key_id` (required)
- Errors: `NoSuchEntity` (404)

**`list_access_keys`**
- Parameters: `user_name` (required), `max_items`, `marker`
- Returns: `{access_keys: [AccessKey...], is_truncated, marker}` (secret keys not included)
- Errors: `NoSuchEntity` (404)

### Permissions Boundary Management

**`put_user_permissions_boundary`** / **`put_role_permissions_boundary`**
- Parameters: `user_name`|`role_name` (required), `permissions_boundary` (required, ARN of a managed policy)
- Behavior: Sets the permissions boundary on the entity. The policy ARN must reference an existing managed policy.
- Errors: `NoSuchEntity` (404 — entity or policy), `MalformedPolicyDocument` (400), `LimitExceeded` (409)

**`delete_user_permissions_boundary`** / **`delete_role_permissions_boundary`**
- Parameters: `user_name`|`role_name` (required)
- Behavior: Removes the permissions boundary from the entity.

### Policy Simulation (The Core Complex Tool)

**`simulate_principal_policy`**
- Parameters:
  - `policy_source_arn` (required) — ARN of the user, group, or role to simulate
  - `action_names` (required, list of strings, 1-100 items) — API actions to test, format `service:Action`
  - `resource_arns` (optional, list of strings) — Resources to test against. If omitted, defaults to `*`
  - `resource_policy` (optional, JSON string) — A resource-based policy to include in the simulation
  - `permissions_boundary_policy_input_list` (optional, list of JSON strings) — Permissions boundary policies to include
  - `policy_input_list` (optional, list of JSON strings) — Additional identity-based policies to include
  - `caller_arn` (optional) — Simulated caller ARN (for cross-account scenarios)
  - `context_entries` (optional, list of `{context_key_name, context_key_values, context_key_type}`) — Condition context values
  - `resource_owner` (optional) — Account ID owning the resource (for cross-account)
  - `max_items` (optional, 1-1000, default 100)
  - `marker` (optional)
- Behavior: **The central complex tool.** Evaluates all applicable policies (identity-based from the entity, group policies if a user, resource-based, permissions boundaries, session policies, and SCPs) against each action+resource pair. Follows the full policy evaluation logic:
  1. If any policy explicitly denies → `explicitDeny`
  2. Otherwise, if any policy (identity-based or resource-based) explicitly allows → `allowed`
  3. Otherwise → `implicitDeny`
  
  Cross-account evaluation: both accounts' policies must allow the action.
  
  The tool does NOT perform the actual API operation — it only checks authorization.

- Returns: `{evaluation_results: [SimulationResult...], is_truncated, marker}`
- Errors: `NoSuchEntity` (404), `InvalidInput` (400), `PolicyEvaluation` (500 if policy evaluation fails)

**`simulate_custom_policy`**
- Parameters:
  - `policy_input_list` (required, list of JSON policy strings) — Policies to evaluate
  - `action_names` (required)
  - `resource_arns` (optional)
  - `resource_policy` (optional)
  - `caller_arn` (optional)
  - `context_entries` (optional)
  - `resource_owner` (optional)
- Behavior: Same as `simulate_principal_policy` but uses only the explicitly provided policies, not policies attached to an entity. No entity lookup needed.
- Returns: Same as simulate_principal_policy

### Tag Management

**`tag_user`** / **`tag_role`** / **`tag_policy`**
- Parameters: entity identifier (required), `tags` (required, list of `{key, value}`, max 50)
- Behavior: Adds or overwrites tags on the resource.
- Errors: `NoSuchEntity` (404), `LimitExceeded` (409 if tag count would exceed 50)

**`untag_user`** / **`untag_role`** / **`untag_policy`**
- Parameters: entity identifier (required), `tag_keys` (required, list of strings)
- Behavior: Removes specified tags.
- Errors: `NoSuchEntity` (404)

**`list_user_tags`** / **`list_role_tags`** / **`list_policy_tags`**
- Parameters: entity identifier (required), `max_items`, `marker`
- Returns: `{tags: [{key, value}...], is_truncated, marker}`

### Utility

**`get_account_summary`**
- Parameters: none
- Behavior: Returns current usage counts vs. quotas for all IAM resource types.
- Returns: `{users_count, groups_count, roles_count, policies_count, ...}` plus quota limits

**`get_context_keys_for_principal_policy`**
- Parameters: `policy_source_arn` (required), `policy_input_list` (optional)
- Behavior: Returns the list of context keys referenced by the policies that apply to the principal.
- Returns: `{context_key_names: [string...]}`

## 7. Complexity Design

### Resource Lifecycles & State Machines

**User lifecycle:**
```
[Create] → exists (can be modified) → [Delete] → deleted (is_deleted=true)
```
Pre-delete dependencies: access keys (must delete all 2), group memberships (must remove from all groups), inline policies (must delete all), managed policies (must detach all).

**ManagedPolicy lifecycle:**
```
[Create: v1 created as default]
    → [CreatePolicyVersion: adds v2, v3, v4, v5]
    → [SetDefaultPolicyVersion: switches active version]
    → [DeletePolicyVersion: removes non-default]
    → [Delete: only if 1 version exists AND no attachments AND no boundary usage]
```

**AccessKey lifecycle:**
```
[Create] → Active → [Update to Inactive] → Inactive → [Update to Active] → Active → [Delete] → removed
```

**Role lifecycle:**
```
[Create with trust policy] → [UpdateAssumeRolePolicy] → [Delete after detaching all policies & removing boundary]
```

### Rules

**R1 — Explicit Deny Overrides All (The Trump Card Rule)**
> When simulating a policy, if any policy in the chain (identity-based, resource-based, permissions boundary, SCP, session policy) contains a `Deny` statement matching the action and resource, the result is `explicitDeny` regardless of any `Allow` statements elsewhere. This models the real AWS IAM behavior where a single deny anywhere in the evaluation chain blocks access.

**R2 — Permissions Boundary as Ceiling**
> When an entity has a permissions boundary set, an action is only `allowed` if BOTH (a) the identity-based policy explicitly allows it AND (b) the permissions boundary explicitly allows it. If either does not allow it, the action is denied. This creates an intersection effect: the permissions boundary can never grant access on its own, only restrict it.

**R3 — SCP as Organization Guardrail**
> If SCPs are configured for the simulated account, an action must be explicitly allowed by the SCP in addition to all other policies. An SCP deny overrides identity-based allows. This models the multi-account AWS Organizations scenario.

**R4 — Trust Policy Rules**
> A role's `assume_role_policy_document` must contain a `Principal` element. If an entity attempts to assume a role but is not listed (or is denied) in the trust policy, the simulation returns `explicitDeny`. Role trust policies are the only resource-based policy in IAM itself.

**R5 — Case-Insensitive Uniqueness**
> User, group, role, and policy names are case-insensitive for uniqueness. You cannot create both `Admin` and `admin`. This matches AWS IAM behavior and can confuse agents who assume case matters.

**R6 — Inline Policy Size Limits by Parent Type**
> User inline policies are capped at 2,048 characters (excluding whitespace). Role inline policies at 10,240. Group inline policies at 5,120. Managed policies at 6,144. An agent who copies a managed policy as an inline policy on a user may hit the size limit.

**R7 — Immutable Policy Description**
> Once set during `create_policy`, the `description` field cannot be changed. This is a real AWS IAM constraint — many agents would expect to be able to update it.

### Dependencies

**D1 — Clean Deletion Chain**
> To delete a User, the agent must first: delete all AccessKeys (max 2), remove the user from all Groups, detach all managed policies, delete all inline policies, and remove the permissions boundary (if any). Each dependency is checked and raises `DeleteConflict` if unmet.

**D2 — Policy Version Limit**
> Before creating a new policy version (v6), the agent must delete an existing non-default version. Max 5 versions per managed policy. The default version (v1–v5) cannot be deleted without first setting a different default.

**D3 — Key Creation Limit**
> A user can have at most 2 access keys. To create a new key, the agent must either delete or deactivate an existing one.

**D4 — Attachment Quota Chain**
> A managed policy can be attached to at most 10 users, 10 groups, and 10 roles (separate counts per entity type, but the policy's `attachment_count` reflects the total). If the policy is at its attachment limit, further `attach_*_policy` calls fail with `LimitExceeded`.

**D5 — Permissions Boundary Reference**
> A managed policy used as a permissions boundary cannot be deleted until all entities stop using it as their boundary. The `permissions_boundary_usage_count` field tracks this.

**D6 — Group Membership Limits**
> A user can belong to at most 10 groups. A group can contain any number of users, but adding a user who already has 10 memberships fails with `LimitExceeded`.

**D7 — Role Trust Policy Dependency**
> A role cannot be deleted while it has any managed policies attached, inline policies, or a permissions boundary. All must be removed first.

**D8 — Resource-Based Policy Entity Conflict**
> When simulating cross-account access, a resource-based policy can specify either the user ARN or the role ARN as the Principal — but not both. If a resource-based policy specifies the role ARN and the simulation uses the user ARN as caller, the resource-based policy won't match.

### Constraints

**C1 — Naming Pattern Strictness**
> Names must match `[\w+=,.@-]+` with no spaces. User/role names max 64 chars, group names max 128, policy names max 128. The agent must respect these patterns or get `InvalidInput`.

**C2 — Policy Document Schema Validation**
> Every policy document submitted to `create_policy`, `create_policy_version`, `put_*_policy`, etc., must be valid IAM JSON with:
> - A `Version` element (`2012-10-17`)
> - One or more `Statement` entries
> - Each statement with `Effect` (`Allow`|`Deny`)
> - `Action`/`NotAction` (the action list)
> - `Resource`/`NotResource` (the resource ARN or `*`)
> - `Principal`/`NotPrincipal` only for resource-based/trust policies
> - `Condition` (optional, with valid operator and key-value pairs)
> Malformed policies raise `MalformedPolicyDocument`.

**C3 — Character Efficiency Counts Differently**
> For size limit checks, whitespace is NOT counted. So a policy with heavy indentation might appear too large to the agent but actually be within limits — or vice versa. The effective character count is: total chars minus whitespace chars.

**C4 — Path Format Enforcement**
> Paths must either be exactly `/` or a string beginning and ending with `/` containing only allowed characters: alphanumeric plus `.,+@=_-`. No spaces, no wildcards.

**C5 — ARN Length Limits**
> ARN fields have minimum 20 and maximum 2,048 characters. The ARN format is `arn:aws:iam::<12-digit-account-id>:<type>/<path><name>`. Account ID is fixed per environment instance.

**C6 — Context Key Matching for Conditions**
> When a simulation includes `context_entries`, each condition in the evaluated policies requires exact matching of the context key name. Case-sensitive. If a policy references `aws:MultiFactorAuthPresent` but the context entry provides `aws:multifactorauthpresent`, it won't match — treated as missing context value.

**C7 — Simulation Input Limits**
> Max 100 actions per simulation call. Max 1000 results per page. Max 10 managed policy ARNs in session policy. Max 50 context entries.

## 8. Reference Data

### 8.1 Pre-configured AWS Managed Policies

| Policy Name | ARN | Description |
|-------------|-----|-------------|
| AdministratorAccess | arn:aws:iam::aws:policy/AdministratorAccess | Full access to all services |
| PowerUserAccess | arn:aws:iam::aws:policy/PowerUserAccess | Full access except IAM and org management |
| ReadOnlyAccess | arn:aws:iam::aws:policy/ReadOnlyAccess | Read-only access to all services |
| AmazonS3FullAccess | arn:aws:iam::aws:policy/AmazonS3FullAccess | Full S3 access |
| AmazonS3ReadOnlyAccess | arn:aws:iam::aws:policy/AmazonS3ReadOnlyAccess | Read-only S3 access |
| AmazonEC2FullAccess | arn:aws:iam::aws:policy/AmazonEC2FullAccess | Full EC2 access |
| AmazonEC2ReadOnlyAccess | arn:aws:iam::aws:policy/AmazonEC2ReadOnlyAccess | Read-only EC2 access |
| IAMFullAccess | arn:aws:iam::aws:policy/IAMFullAccess | Full IAM access |
| IAMReadOnlyAccess | arn:aws:iam::aws:policy/IAMReadOnlyAccess | Read-only IAM access |
| AmazonDynamoDBFullAccess | arn:aws:iam::aws:policy/AmazonDynamoDBFullAccess | Full DynamoDB access |
| CloudWatchFullAccess | arn:aws:iam::aws:policy/CloudWatchFullAccess | Full CloudWatch access |
| AWSLambdaFullAccess | arn:aws:iam::aws:policy/AWSLambdaFullAccess | Full Lambda access |
| Billing | arn:aws:iam::aws:policy/job-function/Billing | Billing access |
| DatabaseAdministrator | arn:aws:iam::aws:policy/job-function/DatabaseAdministrator | Database admin access |
| NetworkAdministrator | arn:aws:iam::aws:policy/job-function/NetworkAdministrator | Network admin access |
| SecurityAudit | arn:aws:iam::aws:policy/SecurityAudit | Security audit read access |
| AWSSupportAccess | arn:aws:iam::aws:policy/AWSSupportAccess | AWS Support access |

### 8.2 Supported Services & Actions for Simulation

| Service Prefix | Example Actions |
|---------------|-----------------|
| `iam` | `CreateUser`, `GetUser`, `ListUsers`, `CreatePolicy`, `AttachRolePolicy`, `CreateRole`, `PassRole` |
| `s3` | `GetObject`, `PutObject`, `DeleteObject`, `ListBucket`, `CreateBucket`, `GetBucketPolicy` |
| `ec2` | `RunInstances`, `DescribeInstances`, `StopInstances`, `TerminateInstances`, `CreateSecurityGroup` |
| `dynamodb` | `GetItem`, `PutItem`, `DeleteItem`, `Query`, `Scan`, `CreateTable` |
| `lambda` | `InvokeFunction`, `CreateFunction`, `UpdateFunctionCode` |
| `cloudwatch` | `PutMetricData`, `GetMetricData`, `ListMetrics` |
| `logs` | `CreateLogGroup`, `CreateLogStream`, `PutLogEvents` |
| `sqs` | `SendMessage`, `ReceiveMessage`, `DeleteMessage`, `CreateQueue` |
| `sns` | `Publish`, `Subscribe`, `CreateTopic` |
| `kms` | `Encrypt`, `Decrypt`, `GenerateDataKey`, `CreateKey` |
| `sts` | `AssumeRole`, `GetCallerIdentity` |

### 8.3 Sample Policy Document Templates

**Full Access Policy:**
```json
{
  "Version": "2012-10-17",
  "Statement": {
    "Effect": "Allow",
    "Action": "*",
    "Resource": "*"
  }
}
```

**Read-Only S3 Policy:**
```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:ListBucket"],
      "Resource": ["arn:aws:s3:::example-bucket", "arn:aws:s3:::example-bucket/*"]
    }
  ]
}
```

**IAM Role Trust Policy (for EC2 service):**
```json
{
  "Version": "2012-10-17",
  "Statement": {
    "Effect": "Allow",
    "Principal": { "Service": "ec2.amazonaws.com" },
    "Action": "sts:AssumeRole"
  }
}
```

**Deny Policy with Condition (MFA required):**
```json
{
  "Version": "2012-10-17",
  "Statement": {
    "Effect": "Deny",
    "Action": "s3:*",
    "Resource": "arn:aws:s3:::secret-bucket/*",
    "Condition": {
      "BoolIfExists": { "aws:MultiFactorAuthPresent": "false" }
    }
  }
}
```

**Permissions Boundary (limits to S3, CloudWatch, EC2 only):**
```json
{
  "Version": "2012-10-17",
  "Statement": {
    "Effect": "Allow",
    "Action": ["s3:*", "cloudwatch:*", "ec2:*"],
    "Resource": "*"
  }
}
```

### 8.4 Context Keys for Condition Testing

| Context Key | Type | Description |
|-------------|------|-------------|
| `aws:CurrentTime` | Date | Current time in UTC |
| `aws:EpochTime` | Numeric | Current time as Unix epoch |
| `aws:MultiFactorAuthPresent` | Bool | Whether MFA was used |
| `aws:SourceIp` | IP Address | Source IP of the request |
| `aws:UserAgent` | String | User agent of the requester |
| `aws:PrincipalArn` | ARN | ARN of the principal |
| `aws:PrincipalAccount` | String | Account ID of the principal |
| `aws:PrincipalTag/<key>` | String | Tag on the principal |
| `aws:RequestTag/<key>` | String | Tag on the request |
| `aws:ResourceTag/<key>` | String | Tag on the resource |
| `iam:PassedToService` | String | Service a role is passed to |

## 9. Sources

| URL | Contribution |
|-----|-------------|
| https://docs.aws.amazon.com/IAM/latest/APIReference/Welcome.html | IAM API overview, signing requests, programmatic access |
| https://docs.aws.amazon.com/IAM/latest/UserGuide/access_policies.html | Policy types (identity-based, resource-based, SCPs, RCPs, permissions boundaries, session policies), JSON policy structure, examples |
| https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_evaluation-logic.html | Policy evaluation logic: how identity-based, resource-based, permissions boundaries, and SCPs interact |
| https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_evaluation-logic_policy-eval-denyallow.html | Explicit deny vs implicit deny, evaluation step order, cross-account logic |
| https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_iam-quotas.html | All IAM quotas: entity limits, character limits, name requirements, size constraints |
| https://docs.aws.amazon.com/IAM/latest/APIReference/API_Operations.html | Full list of IAM API actions (150+ operations) |
| https://docs.aws.amazon.com/IAM/latest/APIReference/API_CreatePolicy.html | CreatePolicy parameters, errors, response structure |
| https://docs.aws.amazon.com/IAM/latest/APIReference/API_CreateRole.html | CreateRole parameters, trust policy, permissions boundary |
| https://docs.aws.amazon.com/IAM/latest/APIReference/API_SimulatePrincipalPolicy.html | Full simulation API spec: parameters, response, evaluation result schema, cross-account examples |
| https://docs.aws.amazon.com/IAM/latest/APIReference/API_User.html | User entity fields (ARN, UserId, UserName, PasswordLastUsed, PermissionsBoundary, Tags) |
| https://docs.aws.amazon.com/IAM/latest/APIReference/API_AccessKey.html | AccessKey fields (AccessKeyId, SecretAccessKey, Status, UserName) |
| https://docs.aws.amazon.com/IAM/latest/APIReference/API_Role.html | Role entity fields (ARN, RoleId, RoleName, AssumeRolePolicyDocument, MaxSessionDuration, PermissionsBoundary) |
| https://docs.aws.amazon.com/IAM/latest/APIReference/API_Policy.html | Policy entity fields (ARN, PolicyId, PolicyName, DefaultVersionId, AttachmentCount, PermissionsBoundaryUsageCount) |
| https://docs.aws.amazon.com/IAM/latest/APIReference/API_Group.html | Group entity fields (ARN, GroupId, GroupName, Path) |
| https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_elements.html | JSON policy element reference (Version, Statement, Effect, Principal, Action, Resource, Condition) |
| https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_grammar.html | Formal grammar of IAM JSON policy language |
| https://docs.aws.amazon.com/IAM/latest/UserGuide/access_policies_boundaries.html | Permissions boundaries: how they interact with identity-based policies, intersection logic |
| https://docs.rs/aws-sdk-iam/latest/aws_sdk_iam/types/enum.PolicyEvaluationDecisionType.html | Policy evaluation decision types: Allowed, ExplicitDeny, ImplicitDeny |
| https://dev.to/laith_rch/learn-aws-iam-by-solving-12-policy-puzzles-in-the-browser-11bj | Learn AWS IAM puzzle benchmark (12 levels) — validation that these scenarios make strong evaluation tasks |
| https://aws.permissions.cloud/api/iam | API methods defined by IAM, relationship mapping |
| https://repost.aws/knowledge-center/iam-policy-service-control-policy | SCP vs IAM policy interaction explanation |