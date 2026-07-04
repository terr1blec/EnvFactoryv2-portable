import json
import re
import copy
import uuid
from typing import Dict, List, Optional, Any, Tuple
from datetime import datetime, timezone

from pydantic import BaseModel, Field, field_validator, model_validator
from typing_extensions import Self

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now() -> str:
    """Return ISO-8601 UTC timestamp."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _generate_id(prefix: str) -> str:
    """Generate a unique resource ID with the given prefix."""
    return prefix + uuid.uuid4().hex[:20].upper()


def _make_arn(partition: str, service: str, region: str, account_id: str,
              resource_type: str, resource_name: str) -> str:
    """Build a standard AWS ARN."""
    return f"arn:{partition}:{service}:{region}:{account_id}:{resource_type}/{resource_name}"


def _effective_chars(text: str) -> int:
    """Count non-whitespace characters (effective character count)."""
    return len(re.sub(r'\s+', '', text))


def _validate_iam_path(path: str) -> str:
    """Validate and return an IAM path."""
    if path == "/":
        return path
    if not path.startswith("/") or not path.endswith("/"):
        raise ValueError("Path must start and end with '/'")
    # Must contain only alphanumeric, . @ + - _ =
    middle = path[1:-1]
    if not re.match(r'^[\w.@+-_=]*$', middle):
        raise ValueError("Path contains invalid characters")
    return path


def _validate_name(name: str, max_len: int, label: str):
    """Validate an IAM name."""
    if not name or len(name) > max_len:
        raise ValueError(f"{label} must be 1-{max_len} characters")
    if not re.match(r'^[\w+=,.@-]+$', name):
        raise ValueError(f"{label} must match [\\w+=,.@-]+")


def _validate_json_policy(doc: str) -> dict:
    """Parse and basic-validate an IAM policy JSON document."""
    try:
        parsed = json.loads(doc)
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON policy document: {e}")
    if not isinstance(parsed, dict):
        raise ValueError("Policy document must be a JSON object")
    if parsed.get("Version") not in ("2012-10-17",):
        # Some policies may not have version, but IAM requires it
        # We'll be lenient for inline policies but strict for managed
        pass
    statements = parsed.get("Statement")
    if not statements:
        raise ValueError("Policy document must contain at least one Statement")
    if not isinstance(statements, list):
        statements = [statements]
    for stmt in statements:
        if not isinstance(stmt, dict):
            raise ValueError("Each Statement must be a JSON object")
        if stmt.get("Effect") not in ("Allow", "Deny"):
            raise ValueError(f"Each Statement must have Effect 'Allow' or 'Deny', got: {stmt.get('Effect')}")
        # Must have Action/NotAction and Resource/NotResource
        has_action = "Action" in stmt or "NotAction" in stmt
        has_resource = "Resource" in stmt or "NotResource" in stmt
        if not has_action:
            raise ValueError("Each Statement must have an Action or NotAction")
        if not has_resource:
            raise ValueError("Each Statement must have a Resource or NotResource")
    return parsed


def _find_policy_by_arn(policies: Dict[str, 'ManagedPolicyData'], arn: str) -> Optional['ManagedPolicyData']:
    """Find a managed policy by ARN."""
    # Check both full ARN and as a key
    if arn in policies:
        return policies[arn]
    for p in policies.values():
        if p.arn == arn:
            return p
    return None


def _find_policy_by_name(policies: Dict[str, 'ManagedPolicyData'], name: str) -> Optional['ManagedPolicyData']:
    """Find a managed policy by name (case-insensitive)."""
    name_lower = name.lower()
    for p in policies.values():
        if p.policy_name.lower() == name_lower:
            return p
    return None


def _find_user(users: Dict[str, 'UserData'], name: str) -> Optional['UserData']:
    """Find a user by name (case-insensitive)."""
    name_lower = name.lower()
    for u in users.values():
        if u.user_name.lower() == name_lower and not u.is_deleted:
            return u
    return None


def _find_group(groups: Dict[str, 'GroupData'], name: str) -> Optional['GroupData']:
    """Find a group by name (case-insensitive)."""
    name_lower = name.lower()
    for g in groups.values():
        if g.group_name.lower() == name_lower:
            return g
    return None


def _find_role(roles: Dict[str, 'RoleData'], name: str) -> Optional['RoleData']:
    """Find a role by name (case-insensitive)."""
    name_lower = name.lower()
    for r in roles.values():
        if r.role_name.lower() == name_lower:
            return r
    return None


def _build_entity_arn(account_id: str, entity_type: str, entity_name: str, path: str) -> str:
    """Build an IAM entity ARN."""
    if path == "/":
        path_part = "/"
    else:
        path_part = path
    return f"arn:aws:iam::{account_id}:{entity_type}{path_part}{entity_name}"


def _paginate(items: list, marker: Optional[str], max_items: int) -> dict:
    """Apply pagination to a list of items."""
    if marker is not None:
        try:
            start_idx = int(marker)
        except (ValueError, TypeError):
            start_idx = 0
    else:
        start_idx = 0

    end_idx = start_idx + max_items
    page = items[start_idx:end_idx]
    is_truncated = end_idx < len(items)
    next_marker = str(end_idx) if is_truncated else None

    return {
        "items": page,
        "is_truncated": is_truncated,
        "marker": next_marker,
    }


def _match_path_prefix(path: str, path_prefix: str) -> bool:
    """Check if path starts with the given prefix."""
    if not path_prefix:
        return True
    return path.startswith(path_prefix)


def _strip_whitespace(s: str) -> str:
    """Remove all whitespace from a string."""
    return re.sub(r'\s+', '', s)


# ---------------------------------------------------------------------------
# Pydantic models for internal data storage
# ---------------------------------------------------------------------------

class Tag(BaseModel):
    """A key-value tag."""
    key: str = Field(..., description="Tag key")
    value: str = Field(..., description="Tag value")


class UserData(BaseModel):
    """Internal IAM User representation."""
    user_id: str = Field(..., description="Auto-generated unique identifier (prefix AIDA)")
    user_name: str = Field(..., description="Friendly name (1-64 chars, case-insensitive unique)")
    path: str = Field(default="/", description="Namespace path; must start and end with '/'")
    arn: str = Field(..., description="Amazon Resource Name")
    create_date: str = Field(..., description="ISO 8601 creation timestamp")
    password_last_used: Optional[str] = Field(default=None, description="ISO 8601 last console sign-in, or null")
    permissions_boundary: Optional[dict] = Field(default=None, description="Managed policy used as a permissions ceiling; null if none")
    tags: List[Tag] = Field(default=[], description="Up to 50 key-value metadata pairs")
    is_deleted: bool = Field(default=False, description="Soft-delete flag (read-only)")

    def to_api_dict(self) -> dict:
        """Return API-facing dict (matches AWS IAM response)."""
        d = {
            "user_id": self.user_id,
            "user_name": self.user_name,
            "path": self.path,
            "arn": self.arn,
            "create_date": self.create_date,
            "password_last_used": self.password_last_used,
            "permissions_boundary": self.permissions_boundary,
            "tags": [{"key": t.key, "value": t.value} for t in self.tags],
            "is_deleted": self.is_deleted,
        }
        return d


class GroupData(BaseModel):
    """Internal IAM Group representation."""
    group_id: str = Field(..., description="Auto-generated unique identifier (prefix AGPA)")
    group_name: str = Field(..., description="Friendly name (1-128 chars, case-insensitive unique)")
    path: str = Field(default="/", description="Namespace path; must start and end with '/'")
    arn: str = Field(..., description="Amazon Resource Name")
    create_date: str = Field(..., description="ISO 8601 creation timestamp")
    tags: List[Tag] = Field(default=[], description="Up to 50 key-value metadata pairs")

    def to_api_dict(self) -> dict:
        return {
            "group_id": self.group_id,
            "group_name": self.group_name,
            "path": self.path,
            "arn": self.arn,
            "create_date": self.create_date,
            "tags": [{"key": t.key, "value": t.value} for t in self.tags],
        }


class RoleData(BaseModel):
    """Internal IAM Role representation."""
    role_id: str = Field(..., description="Auto-generated unique identifier (prefix AROA)")
    role_name: str = Field(..., description="Friendly name (1-64 chars, case-insensitive unique)")
    path: str = Field(default="/", description="Namespace path; must start and end with '/'")
    arn: str = Field(..., description="Amazon Resource Name")
    create_date: str = Field(..., description="ISO 8601 creation timestamp")
    assume_role_policy_document: str = Field(..., description="JSON trust policy defining who can assume the role")
    description: str = Field(default="", description="Human-readable description (max 1000 chars)")
    max_session_duration: int = Field(default=3600, ge=3600, le=43200, description="Max session length in seconds (3600-43200)")
    permissions_boundary: Optional[dict] = Field(default=None, description="Managed policy used as a permissions ceiling; null if none")
    tags: List[Tag] = Field(default=[], description="Up to 50 key-value metadata pairs")

    def to_api_dict(self) -> dict:
        return {
            "role_id": self.role_id,
            "role_name": self.role_name,
            "path": self.path,
            "arn": self.arn,
            "create_date": self.create_date,
            "assume_role_policy_document": self.assume_role_policy_document,
            "description": self.description,
            "max_session_duration": self.max_session_duration,
            "permissions_boundary": self.permissions_boundary,
            "tags": [{"key": t.key, "value": t.value} for t in self.tags],
        }


class ManagedPolicyData(BaseModel):
    """Internal Managed Policy representation."""
    policy_id: str = Field(..., description="Auto-generated unique identifier (prefix ANPA)")
    policy_name: str = Field(..., description="Friendly name (1-128 chars, case-insensitive unique)")
    path: str = Field(default="/", description="Namespace path; must start and end with '/'")
    arn: str = Field(..., description="Amazon Resource Name")
    description: str = Field(default="", description="Human-readable summary; immutable after creation")
    policy_document: str = Field(..., description="JSON policy document of the default version")
    default_version_id: str = Field(default="v1", description="Active policy version identifier")
    attachment_count: int = Field(default=0, ge=0, description="Number of entities this policy is directly attached to (read-only)")
    permissions_boundary_usage_count: int = Field(default=0, ge=0, description="Number of entities that use this policy as their permissions boundary (read-only)")
    is_attachable: bool = Field(default=True, description="Whether the policy can be attached to entities (read-only)")
    create_date: str = Field(..., description="ISO 8601 creation timestamp")
    update_date: str = Field(..., description="ISO 8601 last modification timestamp")
    tags: List[Tag] = Field(default=[], description="Up to 50 key-value metadata pairs")

    def to_api_dict(self, include_document: bool = False) -> dict:
        d = {
            "policy_id": self.policy_id,
            "policy_name": self.policy_name,
            "path": self.path,
            "arn": self.arn,
            "description": self.description,
            "default_version_id": self.default_version_id,
            "attachment_count": self.attachment_count,
            "permissions_boundary_usage_count": self.permissions_boundary_usage_count,
            "is_attachable": self.is_attachable,
            "create_date": self.create_date,
            "update_date": self.update_date,
            "tags": [{"key": t.key, "value": t.value} for t in self.tags],
        }
        if include_document:
            d["policy_document"] = self.policy_document
        return d


class PolicyVersionData(BaseModel):
    """A version of a managed policy."""
    policy_id: str = Field(..., description="Parent managed policy identifier")
    version_id: str = Field(..., description="Version identifier (v1 through v5)")
    document: str = Field(..., description="JSON policy document (max 6144 effective chars)")
    is_default_version: bool = Field(default=False, description="Whether this version is currently active")
    create_date: str = Field(..., description="ISO 8601 creation timestamp")


class AccessKeyData(BaseModel):
    """An IAM access key."""
    access_key_id: str = Field(..., description="Unique key identifier (prefix AKIA)")
    secret_access_key: str = Field(..., description="Secret key material (returned only on creation)")
    user_name: str = Field(..., description="Owning user name")
    status: str = Field(default="Active", description="'Active' or 'Inactive'")
    create_date: str = Field(..., description="ISO 8601 creation timestamp")

    def to_api_dict(self, include_secret: bool = False) -> dict:
        d = {
            "access_key_id": self.access_key_id,
            "user_name": self.user_name,
            "status": self.status,
            "create_date": self.create_date,
        }
        if include_secret:
            d["secret_access_key"] = self.secret_access_key
        return d


class InlinePolicyData(BaseModel):
    """An inline policy attached to a user, group, or role."""
    policy_name: str = Field(..., description="Unique name within the parent entity")
    parent_type: str = Field(..., description="'user', 'group', or 'role'")
    parent_name: str = Field(..., description="User name, group name, or role name owning this policy")
    policy_document: str = Field(..., description="JSON policy document; size limit depends on parent type")


class SimulationResult(BaseModel):
    """Result of a single action–resource pair simulation."""
    eval_action_name: str = Field(..., description="Action under test")
    eval_resource_name: str = Field(..., description="Resource ARN under test")
    eval_decision: str = Field(..., description="'allowed', 'explicitDeny', or 'implicitDeny'")
    eval_decision_details: dict = Field(default={}, description="Per-policy-type breakdown of the decision")
    matched_statements: list = Field(default=[], description="Policy statements that contributed to the decision")
    missing_context_values: list = Field(default=[], description="Condition keys required but not provided")
    permissions_boundary_decision: dict = Field(default={}, description="Whether the permissions boundary allows the action")
    organizations_decision: dict = Field(default={}, description="Whether the SCP allows the action")
    resource_specific_results: list = Field(default=[], description="Per-resource detailed results")


# ---------------------------------------------------------------------------
# Internal storage structures

class UserGroups(BaseModel):
    """Tracks which groups a user belongs to."""
    user_name: str = Field(..., description="User name")
    group_names: List[str] = Field(default=[], description="List of group names the user belongs to")


class GroupMembers(BaseModel):
    """Tracks which users belong to a group."""
    group_name: str = Field(..., description="Group name")
    user_names: List[str] = Field(default=[], description="List of user names in the group")


class EntityAttachedPolicies(BaseModel):
    """Tracks managed policies attached to an entity."""
    entity_type: str = Field(..., description="'user', 'group', or 'role'")
    entity_name: str = Field(..., description="Entity name")
    policy_arns: List[str] = Field(default=[], description="List of attached policy ARNs")


class AccountSummary(BaseModel):
    """Account-level summary and quotas."""
    users: int = Field(default=0, description="Current number of users")
    users_quota: int = Field(default=5000, description="Maximum number of users")
    groups: int = Field(default=0, description="Current number of groups")
    groups_quota: int = Field(default=300, description="Maximum number of groups")
    roles: int = Field(default=0, description="Current number of roles")
    roles_quota: int = Field(default=1000, description="Maximum number of roles")
    policies: int = Field(default=0, description="Current number of managed policies")
    policies_quota: int = Field(default=1500, description="Maximum number of managed policies")
    policies_size_quota: int = Field(default=6144, description="Maximum effective characters per managed policy")
    access_keys: int = Field(default=0, description="Current number of access keys")
    access_keys_quota: int = Field(default=2, description="Maximum access keys per user")
    groups_per_user_quota: int = Field(default=10, description="Maximum groups a user can belong to")
    policy_size_quota_per_user: int = Field(default=2048, description="Effective char limit for user inline policy")
    policy_size_quota_per_group: int = Field(default=5120, description="Effective char limit for group inline policy")
    policy_size_quota_per_role: int = Field(default=10240, description="Effective char limit for role inline policy")
    attached_policies_per_user_quota: int = Field(default=10, description="Max managed policies attached to a user")
    attached_policies_per_group_quota: int = Field(default=10, description="Max managed policies attached to a group")
    attached_policies_per_role_quota: int = Field(default=10, description="Max managed policies attached to a role")


# ---------------------------------------------------------------------------
# Main scenario model

class IAMScenario(BaseModel):
    """Top-level scenario model holding the full IAM state."""
    current_time: str = Field(default_factory=_now, description="Current time as an ISO-8601 string")
    account_id: str = Field(default="123456789012", description="AWS account ID")
    partition: str = Field(default="aws", description="ARN partition")
    region: str = Field(default="us-east-1", description="Default AWS region")

    # Core entities
    users: Dict[str, UserData] = Field(default={}, description="Users keyed by user_id")
    groups: Dict[str, GroupData] = Field(default={}, description="Groups keyed by group_id")
    roles: Dict[str, RoleData] = Field(default={}, description="Roles keyed by role_id")
    policies: Dict[str, ManagedPolicyData] = Field(default={}, description="Managed policies keyed by policy ARN")

    # Policy versions
    policy_versions: Dict[str, List[PolicyVersionData]] = Field(default={}, description="Policy versions keyed by policy ARN")

    # Access keys
    access_keys: Dict[str, AccessKeyData] = Field(default={}, description="Access keys keyed by access_key_id")

    # Inline policies - stored by (parent_type, parent_name) -> {policy_name: InlinePolicyData}
    inline_policies: Dict[str, Dict[str, InlinePolicyData]] = Field(default={}, description="Inline policies")

    # Group membership tracking
    user_groups: Dict[str, UserGroups] = Field(default={}, description="User -> groups mapping (keyed by user_name)")
    group_members: Dict[str, GroupMembers] = Field(default={}, description="Group -> users mapping (keyed by group_name)")

    # Entity-policy attachments
    user_policies: Dict[str, EntityAttachedPolicies] = Field(default={}, description="Managed policies attached to users (keyed by user_name)")
    group_policies: Dict[str, EntityAttachedPolicies] = Field(default={}, description="Managed policies attached to groups (keyed by group_name)")
    role_policies: Dict[str, EntityAttachedPolicies] = Field(default={}, description="Managed policies attached to roles (keyed by role_name)")

    # Permissions boundaries on entities
    user_boundaries: Dict[str, str] = Field(default={}, description="User name -> policy ARN of permissions boundary")
    role_boundaries: Dict[str, str] = Field(default={}, description="Role name -> policy ARN of permissions boundary")

    # Service Control Policies (SCPs) for Organizations simulation
    scps: List[str] = Field(default=[], description="Service Control Policies (JSON strings)")

    # Soft-deleted users (kept for reference but not returned in list_users)
    deleted_users: Dict[str, UserData] = Field(default={}, description="Soft-deleted users")

    def model_post_init(self, __context):
        """Ensure default policies are loaded."""
        super().model_post_init(__context)


DATABASE_SCHEMA = [
    Tag,
    UserData,
    GroupData,
    RoleData,
    ManagedPolicyData,
    PolicyVersionData,
    AccessKeyData,
    InlinePolicyData,
    SimulationResult,
    UserGroups,
    GroupMembers,
    EntityAttachedPolicies,
    AccountSummary,
    IAMScenario,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class IAManager:
    """Simulated AWS Identity and Access Management (IAM) environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = IAMScenario(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _resolve_arn_to_entity(self, arn: str) -> Optional[Tuple[str, str]]:
        """Resolve an ARN to (entity_type, entity_name). Returns None if not found."""
        # Parse the ARN: arn:partition:service:region:account:resource-type/resource-name
        parts = arn.split(":", 5)
        if len(parts) < 6:
            return None
        resource_part = parts[5]  # e.g., "user/Bob" or "group/Developers" or "role/Admin"
        if "/" not in resource_part:
            return None
        resource_type, resource_name = resource_part.split("/", 1)

        # Handle path-containing ARNs - the resource_name might have path parts
        # Actually the standard ARN format is: arn:aws:iam::account:entity-type/path/entity-name
        # But for simplicity, we store it as the resource part being the full path + name
        # Let's try to find it in our entities

        entity_type_map = {
            "user": "user",
            "group": "group",
            "role": "role",
        }

        if resource_type not in entity_type_map:
            return None

        # Extract just the name (last part after last /)
        entity_name = resource_name.split("/")[-1]

        return (resource_type, entity_name)

    def _get_entity_by_arn(self, arn: str) -> Optional[Any]:
        """Get entity data object by ARN."""
        resolved = self._resolve_arn_to_entity(arn)
        if not resolved:
            return None
        entity_type, entity_name = resolved

        if entity_type == "user":
            user = _find_user(self.config.users, entity_name)
            if user and not user.is_deleted:
                return ("user", user)
            return None
        elif entity_type == "group":
            group = _find_group(self.config.groups, entity_name)
            if group:
                return ("group", group)
            return None
        elif entity_type == "role":
            role = _find_role(self.config.roles, entity_name)
            if role:
                return ("role", role)
            return None
        return None

    def _get_inline_policy_key(self, parent_type: str, parent_name: str) -> str:
        """Get the storage key for inline policies of a given parent."""
        return f"{parent_type}:{parent_name}"

    def _get_inline_policies(self, parent_type: str, parent_name: str) -> Dict[str, InlinePolicyData]:
        """Get all inline policies for a parent entity."""
        key = self._get_inline_policy_key(parent_type, parent_name)
        return self.config.inline_policies.get(key, {})

    def _set_inline_policy(self, parent_type: str, parent_name: str, policy: InlinePolicyData):
        """Set an inline policy for a parent entity."""
        key = self._get_inline_policy_key(parent_type, parent_name)
        if key not in self.config.inline_policies:
            self.config.inline_policies[key] = {}
        self.config.inline_policies[key][policy.policy_name] = policy

    def _delete_inline_policy(self, parent_type: str, parent_name: str, policy_name: str) -> bool:
        """Delete an inline policy. Returns True if deleted."""
        key = self._get_inline_policy_key(parent_type, parent_name)
        policies = self.config.inline_policies.get(key, {})
        if policy_name in policies:
            del policies[policy_name]
            return True
        return False

    def _get_user_policy_arns(self, user_name: str) -> List[str]:
        """Get list of managed policy ARNs attached to a user."""
        entry = self.config.user_policies.get(user_name)
        if entry:
            return list(entry.policy_arns)
        return []

    def _get_group_policy_arns(self, group_name: str) -> List[str]:
        """Get list of managed policy ARNs attached to a group."""
        entry = self.config.group_policies.get(group_name)
        if entry:
            return list(entry.policy_arns)
        return []

    def _get_role_policy_arns(self, role_name: str) -> List[str]:
        """Get list of managed policy ARNs attached to a role."""
        entry = self.config.role_policies.get(role_name)
        if entry:
            return list(entry.policy_arns)
        return []

    def _attach_policy_to_entity(self, entity_type: str, entity_name: str, policy_arn: str, quota: int) -> None:
        """Attach a managed policy to an entity, respecting the quota."""
        # Check the policy exists
        policy = _find_policy_by_arn(self.config.policies, policy_arn)
        if not policy:
            raise ValueError(f"Policy {policy_arn} not found")
        if not policy.is_attachable:
            raise ValueError(f"Policy {policy_arn} is not attachable")

        store_map = {
            "user": self.config.user_policies,
            "group": self.config.group_policies,
            "role": self.config.role_policies,
        }

        if entity_type not in store_map:
            raise ValueError(f"Invalid entity type: {entity_type}")

        store = store_map[entity_type]
        entry = store.get(entity_name)
        if not entry:
            entry = EntityAttachedPolicies(
                entity_type=entity_type,
                entity_name=entity_name,
                policy_arns=[]
            )
            store[entity_name] = entry

        if policy_arn in entry.policy_arns:
            raise ValueError(f"Policy {policy_arn} is already attached to {entity_type} {entity_name}")

        if len(entry.policy_arns) >= quota:
            raise ValueError(f"Entity {entity_name} has reached the maximum of {quota} attached managed policies")

        entry.policy_arns.append(policy_arn)
        policy.attachment_count += 1

    def _detach_policy_from_entity(self, entity_type: str, entity_name: str, policy_arn: str) -> None:
        """Detach a managed policy from an entity."""
        store_map = {
            "user": self.config.user_policies,
            "group": self.config.group_policies,
            "role": self.config.role_policies,
        }

        if entity_type not in store_map:
            raise ValueError(f"Invalid entity type: {entity_type}")

        store = store_map[entity_type]
        entry = store.get(entity_name)
        if not entry or policy_arn not in entry.policy_arns:
            raise ValueError(f"Policy {policy_arn} is not attached to {entity_type} {entity_name}")

        entry.policy_arns.remove(policy_arn)
        policy = _find_policy_by_arn(self.config.policies, policy_arn)
        if policy:
            policy.attachment_count = max(0, policy.attachment_count - 1)

    def _evaluate_policy_statements(self, policy_doc: str, action: str, resource: str,
                                     context_entries: List[dict]) -> Tuple[Optional[str], List[dict], List[str]]:
        """
        Evaluate a single policy document against an action and resource.

        Returns: (decision, matched_statements, missing_context_values)
        decision: 'Allow', 'Deny', or None (no match)
        """
        try:
            parsed = json.loads(policy_doc)
        except (json.JSONDecodeError, TypeError):
            return None, [], []

        statements = parsed.get("Statement", [])
        if not isinstance(statements, list):
            statements = [statements]

        # Build context map for condition evaluation
        context_map = {}
        for entry in context_entries:
            key = entry.get("ContextKeyName", entry.get("context_key_name", ""))
            values = entry.get("ContextKeyValues", entry.get("context_key_values", []))
            context_map[key] = values

        decision = None
        matched_statements = []
        missing_context_values = []

        for stmt in statements:
            if not isinstance(stmt, dict):
                continue

            effect = stmt.get("Effect")
            if effect not in ("Allow", "Deny"):
                continue

            # Check action match
            action_match = self._match_action(stmt, action)
            if not action_match:
                continue

            # Check resource match
            resource_match = self._match_resource(stmt, resource)
            if not resource_match:
                continue

            # Check conditions
            condition = stmt.get("Condition")
            conditions_met, missing = self._evaluate_condition(condition, context_map)
            if not conditions_met:
                missing_context_values.extend(missing)
                continue

            # This statement matches
            matched_statements.append(stmt)
            if effect == "Deny":
                return "Deny", matched_statements, missing_context_values
            elif effect == "Allow" and decision is None:
                decision = "Allow"

        return decision, matched_statements, missing_context_values

    def _match_action(self, stmt: dict, action: str) -> bool:
        """Check if a statement's Action/NotAction matches the given action."""
        # Get actions
        actions = stmt.get("Action", [])
        not_actions = stmt.get("NotAction", [])

        if not isinstance(actions, list):
            actions = [actions]
        if not isinstance(not_actions, list):
            not_actions = [not_actions]

        # If Action is specified, check if action matches any
        if actions:
            for a in actions:
                if self._wildcard_match(a, action):
                    return True
            return False

        # If NotAction is specified, check if action does NOT match any
        if not_actions:
            for na in not_actions:
                if self._wildcard_match(na, action):
                    return False
            return True

        return False

    def _match_resource(self, stmt: dict, resource: str) -> bool:
        """Check if a statement's Resource/NotResource matches the given resource."""
        resources = stmt.get("Resource", [])
        not_resources = stmt.get("NotResource", [])

        if not isinstance(resources, list):
            resources = [resources]
        if not isinstance(not_resources, list):
            not_resources = [not_resources]

        if resources:
            for r in resources:
                if r == "*":
                    return True
                if self._wildcard_match(r, resource):
                    return True
            return False

        if not_resources:
            for nr in not_resources:
                if nr == "*":
                    return False
                if self._wildcard_match(nr, resource):
                    return False
            return True

        return False

    def _wildcard_match(self, pattern: str, value: str) -> bool:
        """Simple wildcard matching (supports * and ?)."""
        # Convert pattern to regex
        regex_parts = []
        i = 0
        while i < len(pattern):
            c = pattern[i]
            if c == '*':
                regex_parts.append('.*')
            elif c == '?':
                regex_parts.append('.')
            elif c in '.^$+{}[]\\|()':
                regex_parts.append('\\' + c)
            else:
                regex_parts.append(c)
            i += 1

        regex = '^' + ''.join(regex_parts) + '$'
        return bool(re.match(regex, value))

    def _evaluate_condition(self, condition: Optional[dict], context_map: dict) -> Tuple[bool, List[str]]:
        """
        Evaluate condition block against context entries.
        Returns (is_met, missing_keys).
        """
        if not condition:
            return True, []

        missing = []

        # Handle common condition operators
        for condition_key, condition_value in condition.items():
            # condition_key could be like "StringEquals", "StringLike", etc.
            if not isinstance(condition_value, dict):
                continue

            for context_key, expected_values in condition_value.items():
                # context_key like "aws:MultiFactorAuthPresent"
                if not isinstance(expected_values, list):
                    expected_values = [expected_values]

                if context_key not in context_map:
                    missing.append(context_key)
                    continue

                actual_values = context_map[context_key]
                if not isinstance(actual_values, list):
                    actual_values = [actual_values]

                # Simple check - if the operator starts with "StringEquals" or "Bool"
                if condition_key.startswith("StringEquals") or condition_key == "Bool":
                    if set(actual_values) != set(expected_values):
                        return False, missing
                elif condition_key.startswith("StringNotEquals"):
                    if set(actual_values) == set(expected_values):
                        return False, missing
                elif condition_key.startswith("StringLike"):
                    match_found = False
                    for ev in expected_values:
                        for av in actual_values:
                            if self._wildcard_match(ev, av):
                                match_found = True
                                break
                        if match_found:
                            break
                    if not match_found:
                        return False, missing
                elif condition_key == "IpAddress":
                    # Simplified - just check if we have the value
                    pass
                elif condition_key == "NotIpAddress":
                    pass
                else:
                    # Unknown condition - skip
                    pass

        return True, missing

    def _collect_identity_policies(self, entity_type: str, entity_name: str) -> List[Tuple[str, str, str]]:
        """
        Collect all identity-based policies applicable to an entity.
        Returns list of (source, policy_name, policy_document) tuples.
        """
        policies = []

        if entity_type == "user":
            user = _find_user(self.config.users, entity_name)
            if not user:
                return policies

            # User inline policies
            inline = self._get_inline_policies("user", entity_name)
            for pname, pdata in inline.items():
                policies.append(("user_inline", pname, pdata.policy_document))

            # User attached managed policies
            for pa in self._get_user_policy_arns(entity_name):
                mp = _find_policy_by_arn(self.config.policies, pa)
                if mp:
                    policies.append(("user_managed", mp.policy_name, mp.policy_document))

            # Group policies
            u_groups = self.config.user_groups.get(entity_name)
            if u_groups:
                for gname in u_groups.group_names:
                    # Group inline policies
                    g_inline = self._get_inline_policies("group", gname)
                    for pname, pdata in g_inline.items():
                        policies.append(("group_inline:" + gname, pname, pdata.policy_document))

                    # Group attached managed policies
                    for pa in self._get_group_policy_arns(gname):
                        mp = _find_policy_by_arn(self.config.policies, pa)
                        if mp:
                            policies.append(("group_managed:" + gname, mp.policy_name, mp.policy_document))

        elif entity_type == "group":
            # Group inline policies
            inline = self._get_inline_policies("group", entity_name)
            for pname, pdata in inline.items():
                policies.append(("group_inline", pname, pdata.policy_document))

            # Group attached managed policies
            for pa in self._get_group_policy_arns(entity_name):
                mp = _find_policy_by_arn(self.config.policies, pa)
                if mp:
                    policies.append(("group_managed", mp.policy_name, mp.policy_document))

        elif entity_type == "role":
            # Role inline policies
            inline = self._get_inline_policies("role", entity_name)
            for pname, pdata in inline.items():
                policies.append(("role_inline", pname, pdata.policy_document))

            # Role attached managed policies
            for pa in self._get_role_policy_arns(entity_name):
                mp = _find_policy_by_arn(self.config.policies, pa)
                if mp:
                    policies.append(("role_managed", mp.policy_name, mp.policy_document))

        return policies

    def _get_permissions_boundary(self, entity_type: str, entity_name: str) -> Optional[ManagedPolicyData]:
        """Get the permissions boundary policy for an entity."""
        if entity_type == "user":
            pb_arn = self.config.user_boundaries.get(entity_name)
        elif entity_type == "role":
            pb_arn = self.config.role_boundaries.get(entity_name)
        else:
            return None

        if pb_arn:
            return _find_policy_by_arn(self.config.policies, pb_arn)
        return None

    def _simulate_single(self, action: str, resource: str, policies: List[Tuple[str, str, str]],
                          boundary_policy: Optional[ManagedPolicyData],
                          scps: List[str],
                          resource_policy_doc: Optional[str],
                          context_entries: List[dict],
                          caller_arn: Optional[str] = None) -> SimulationResult:
        """
        Simulate a single action/resource pair against a set of policies.
        Follows IAM evaluation logic:
        1. If any policy has an explicit Deny -> explicitDeny
        2. If an identity-based policy has an Allow AND boundary allows (if present) AND SCP allows -> allowed
        3. Otherwise -> implicitDeny
        """
        decision_details = {}
        all_matched = []
        all_missing = []

        # Step 1: Check for explicit Deny in all policies
        deny_found = False
        deny_source = None

        # Check identity policies
        for source, pname, pdoc in policies:
            d, matched, missing = self._evaluate_policy_statements(pdoc, action, resource, context_entries)
            all_missing.extend(missing)
            if d == "Deny":
                deny_found = True
                deny_source = source
                all_matched.extend(matched)
                decision_details[source] = "deny"
                break
            elif d == "Allow":
                all_matched.extend(matched)
                decision_details[source] = "allow"
            else:
                decision_details[source] = "no_match"

        # Check resource-based policy
        if resource_policy_doc:
            rp_source = "resource_policy"
            d, rp_matched, rp_missing = self._evaluate_policy_statements(
                resource_policy_doc, action, resource, context_entries
            )
            all_missing.extend(rp_missing)
            if d == "Deny":
                deny_found = True
                deny_source = rp_source
                all_matched.extend(rp_matched)
                decision_details[rp_source] = "deny"
            elif d == "Allow":
                all_matched.extend(rp_matched)
                decision_details[rp_source] = "allow"
            else:
                decision_details[rp_source] = "no_match"

        # Check SCPs
        scp_decision = {"matched": False, "decision": "implicitDeny"}
        if scps:
            scp_allowed = False
            scp_denied = False
            for scp_doc in scps:
                d, scp_matched, scp_missing = self._evaluate_policy_statements(
                    scp_doc, action, resource, context_entries
                )
                all_missing.extend(scp_missing)
                if d == "Deny":
                    scp_denied = True
                    all_matched.extend(scp_matched)
                    decision_details["scp"] = "deny"
                    break
                elif d == "Allow":
                    scp_allowed = True
                    all_matched.extend(scp_matched)

            if scp_denied:
                scp_decision = {"matched": True, "decision": "explicitDeny"}
            elif scp_allowed:
                scp_decision = {"matched": True, "decision": "allow"}
            else:
                scp_decision = {"matched": False, "decision": "implicitDeny"}
        else:
            scp_decision = {"matched": False, "decision": "implicitDeny"}

        # Check permissions boundary
        boundary_decision = {"matched": False, "decision": "implicitDeny"}
        if boundary_policy:
            d, b_matched, b_missing = self._evaluate_policy_statements(
                boundary_policy.policy_document, action, resource, context_entries
            )
            all_missing.extend(b_missing)
            if d == "Deny":
                boundary_decision = {"matched": True, "decision": "explicitDeny"}
                deny_found = True
                deny_source = "permissions_boundary"
                all_matched.extend(b_matched)
                decision_details["permissions_boundary"] = "deny"
            elif d == "Allow":
                boundary_decision = {"matched": True, "decision": "allow"}
                all_matched.extend(b_matched)
                decision_details["permissions_boundary"] = "allow"
            else:
                boundary_decision = {"matched": False, "decision": "implicitDeny"}
                decision_details["permissions_boundary"] = "no_match"
        else:
            # No boundary means no restrictions from boundary
            boundary_decision = {"matched": False, "decision": "allow"}
            decision_details["permissions_boundary"] = "not_applicable"

        # Cross-account check
        if caller_arn is not None:
            # In cross-account scenarios, both sides must allow
            decision_details["cross_account"] = "needs_both_sides"

        # Determine final decision
        # 1. Explicit Deny wins
        if deny_found:
            final_decision = "explicitDeny"
        else:
            # 2. Check SCP - if SCP doesn't allow, implicitDeny
            if scp_decision["decision"] != "allow" and scp_decision["decision"] != "implicitDeny":
                final_decision = "explicitDeny"
            elif scp_decision["decision"] == "implicitDeny" and scps:
                # SCPs exist but none matched - this means no explicit allow, so implicitDeny
                # Actually in real IAM, if SCPs exist but none match, it's implicitDeny
                final_decision = "implicitDeny"
            else:
                # 3. Check if any identity-based policy allows
                identity_allowed = any(
                    v == "allow" for k, v in decision_details.items()
                    if k not in ("permissions_boundary", "scp", "resource_policy", "cross_account")
                )
                resource_allowed = decision_details.get("resource_policy") == "allow"

                if not identity_allowed and not resource_allowed:
                    final_decision = "implicitDeny"
                elif boundary_decision["decision"] != "allow":
                    # Boundary didn't allow
                    final_decision = "implicitDeny"
                else:
                    final_decision = "allowed"

        # Check for cross-account: if caller_arn is set, resource policy must also allow
        if caller_arn is not None and final_decision == "allowed":
            if decision_details.get("resource_policy") != "allow":
                final_decision = "implicitDeny"

        # Deduplicate missing context values
        unique_missing = list(set(all_missing))

        return SimulationResult(
            eval_action_name=action,
            eval_resource_name=resource,
            eval_decision=final_decision,
            eval_decision_details=decision_details,
            matched_statements=all_matched,
            missing_context_values=unique_missing,
            permissions_boundary_decision=boundary_decision,
            organizations_decision=scp_decision,
            resource_specific_results=[],
        )

    # ------------------------------------------------------------------
    # User tools
    # ------------------------------------------------------------------

    @tool
    def create_user(self, user_name: str, path: str = "/", permissions_boundary: Optional[str] = None,
                    tags: Optional[list] = None) -> dict:
        """Create a new IAM user.

        Args:
            user_name: Friendly name (1-64 chars, matching [\\w+=,.@-]+).
            path: Path in IAM namespace (must start/end with '/').
            permissions_boundary: ARN of a managed policy to serve as permissions ceiling.
            tags: Up to 50 key-value pairs.

        Returns:
            The created User object.
        """
        if tags is None:
            tags = []

        _validate_name(user_name, 64, "User name")
        path = _validate_iam_path(path)

        # Check case-insensitive uniqueness
        existing = _find_user(self.config.users, user_name)
        if existing:
            raise ValueError(f"EntityAlreadyExists: User {user_name} already exists")

        # Check quota
        active_users = [u for u in self.config.users.values() if not u.is_deleted]
        if len(active_users) >= 5000:
            raise ValueError("LimitExceeded: Cannot exceed 5000 users")

        # Validate permissions boundary
        boundary_info = None
        if permissions_boundary:
            policy = _find_policy_by_arn(self.config.policies, permissions_boundary)
            if not policy:
                raise ValueError(f"NoSuchEntity: Policy {permissions_boundary} not found")
            if not policy.is_attachable:
                raise ValueError(f"InvalidInput: Policy {permissions_boundary} is not attachable")
            boundary_info = {
                "arn": policy.arn,
                "policy_name": policy.policy_name,
                "policy_id": policy.policy_id,
            }
            policy.permissions_boundary_usage_count += 1

        # Validate tags
        tag_objects = self._validate_tags(tags, 50)

        user_id = _generate_id("AIDA")
        arn = _build_entity_arn(self.config.account_id, "user", user_name, path)
        now = _now()

        user = UserData(
            user_id=user_id,
            user_name=user_name,
            path=path,
            arn=arn,
            create_date=now,
            tags=tag_objects,
            permissions_boundary=boundary_info,
        )

        self.config.users[user_id] = user

        if permissions_boundary:
            self.config.user_boundaries[user_name] = permissions_boundary

        return user.to_api_dict()

    @tool
    def get_user(self, user_name: str) -> dict:
        """Return the User object for the given user_name.

        Args:
            user_name: Name of the user to retrieve.

        Returns:
            The User object.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")
        return user.to_api_dict()

    @tool
    def update_user(self, user_name: str, new_user_name: Optional[str] = None,
                    new_path: Optional[str] = None) -> dict:
        """Update mutable fields of a user.

        Args:
            user_name: Current user name.
            new_user_name: New user name (1-64 chars, case-insensitive unique).
            new_path: New path (must start/end with '/').

        Returns:
            The updated User object.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")

        if new_user_name is not None:
            _validate_name(new_user_name, 64, "New user name")
            # Check uniqueness (excluding current user)
            existing = _find_user(self.config.users, new_user_name)
            if existing and existing.user_id != user.user_id:
                raise ValueError(f"EntityAlreadyExists: User {new_user_name} already exists")

            old_name = user.user_name
            user.user_name = new_user_name
            user.arn = _build_entity_arn(self.config.account_id, "user", new_user_name, user.path)

            # Update related references
            # Access keys
            for ak in self.config.access_keys.values():
                if ak.user_name.lower() == old_name.lower():
                    ak.user_name = new_user_name

            # Inline policies
            old_key = self._get_inline_policy_key("user", old_name)
            new_key = self._get_inline_policy_key("user", new_user_name)
            if old_key in self.config.inline_policies:
                self.config.inline_policies[new_key] = self.config.inline_policies.pop(old_key)
                for p in self.config.inline_policies[new_key].values():
                    p.parent_name = new_user_name

            # User groups
            if old_name in self.config.user_groups:
                ug = self.config.user_groups.pop(old_name)
                ug.user_name = new_user_name
                self.config.user_groups[new_user_name] = ug
                # Update group members
                for gname in ug.group_names:
                    gm = self.config.group_members.get(gname)
                    if gm and old_name in gm.user_names:
                        gm.user_names.remove(old_name)
                        gm.user_names.append(new_user_name)

            # User policies
            if old_name in self.config.user_policies:
                ep = self.config.user_policies.pop(old_name)
                ep.entity_name = new_user_name
                self.config.user_policies[new_user_name] = ep

            # User boundary
            if old_name in self.config.user_boundaries:
                self.config.user_boundaries[new_user_name] = self.config.user_boundaries.pop(old_name)

        if new_path is not None:
            new_path = _validate_iam_path(new_path)
            user.path = new_path
            user.arn = _build_entity_arn(self.config.account_id, "user", user.user_name, new_path)

        return user.to_api_dict()

    @tool
    def delete_user(self, user_name: str) -> dict:
        """Delete a user.

        Args:
            user_name: Name of the user to delete.

        Returns:
            A confirmatory dict {deleted: true, user_name: ...}.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")

        # Check for conflicts
        # Access keys
        user_keys = [ak for ak in self.config.access_keys.values()
                     if ak.user_name.lower() == user_name.lower()]
        if user_keys:
            raise ValueError(f"DeleteConflict: User {user_name} still has {len(user_keys)} access key(s)")

        # Group memberships
        ug = self.config.user_groups.get(user.user_name)
        if ug and ug.group_names:
            raise ValueError(f"DeleteConflict: User {user_name} still belongs to {len(ug.group_names)} group(s)")

        # Attached managed policies
        attached = self._get_user_policy_arns(user.user_name)
        if attached:
            raise ValueError(f"DeleteConflict: User {user_name} still has {len(attached)} attached managed polic(ies)")

        # Inline policies
        inline = self._get_inline_policies("user", user.user_name)
        if inline:
            raise ValueError(f"DeleteConflict: User {user_name} still has {len(inline)} inline polic(ies)")

        # Permissions boundary
        if user.permissions_boundary is not None:
            raise ValueError(f"DeleteConflict: User {user_name} still has a permissions boundary")

        # Soft delete
        user.is_deleted = True
        self.config.deleted_users[user.user_id] = user

        return {"deleted": True, "user_name": user_name}

    @tool
    def list_users(self, path_prefix: str = "/", max_items: int = 100,
                   marker: Optional[str] = None) -> dict:
        """List all users, with optional path prefix filtering and pagination.

        Args:
            path_prefix: Only return users whose path starts with this.
            max_items: Maximum results per page (1-1000).
            marker: Pagination marker from a previous call.

        Returns:
            Dict with users list, is_truncated, and marker.
        """
        max_items = max(1, min(1000, max_items))

        active_users = [u for u in self.config.users.values()
                        if not u.is_deleted and _match_path_prefix(u.path, path_prefix)]

        sorted_users = sorted(active_users, key=lambda u: u.create_date)

        result = _paginate(sorted_users, marker, max_items)

        return {
            "users": [u.to_api_dict() for u in result["items"]],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"],
        }

    # ------------------------------------------------------------------
    # Group tools
    # ------------------------------------------------------------------

    @tool
    def create_group(self, group_name: str, path: str = "/", tags: Optional[list] = None) -> dict:
        """Create a new group.

        Args:
            group_name: Friendly name (1-128 chars, matching [\\w+=,.@-]+).
            path: Path in IAM namespace.
            tags: Up to 50 key-value pairs.

        Returns:
            The created Group object.
        """
        if tags is None:
            tags = []

        _validate_name(group_name, 128, "Group name")
        path = _validate_iam_path(path)

        existing = _find_group(self.config.groups, group_name)
        if existing:
            raise ValueError(f"EntityAlreadyExists: Group {group_name} already exists")

        if len(self.config.groups) >= 300:
            raise ValueError("LimitExceeded: Cannot exceed 300 groups")

        tag_objects = self._validate_tags(tags, 50)

        group_id = _generate_id("AGPA")
        arn = _build_entity_arn(self.config.account_id, "group", group_name, path)
        now = _now()

        group = GroupData(
            group_id=group_id,
            group_name=group_name,
            path=path,
            arn=arn,
            create_date=now,
            tags=tag_objects,
        )

        self.config.groups[group_id] = group

        return group.to_api_dict()

    @tool
    def get_group(self, group_name: str) -> dict:
        """Return the Group object along with the list of member user names.

        Args:
            group_name: Name of the group to retrieve.

        Returns:
            Dict with group info and member user names.
        """
        group = _find_group(self.config.groups, group_name)
        if not group:
            raise ValueError(f"NoSuchEntity: Group {group_name} not found")

        gm = self.config.group_members.get(group.group_name)
        member_names = list(gm.user_names) if gm else []

        return {
            "group": group.to_api_dict(),
            "users": member_names,
        }

    @tool
    def update_group(self, group_name: str, new_group_name: Optional[str] = None,
                     new_path: Optional[str] = None) -> dict:
        """Update mutable fields of a group.

        Args:
            group_name: Current group name.
            new_group_name: New group name (1-128 chars, case-insensitive unique).
            new_path: New path (must start/end with '/').

        Returns:
            The updated Group object.
        """
        group = _find_group(self.config.groups, group_name)
        if not group:
            raise ValueError(f"NoSuchEntity: Group {group_name} not found")

        if new_group_name is not None:
            _validate_name(new_group_name, 128, "New group name")
            existing = _find_group(self.config.groups, new_group_name)
            if existing and existing.group_id != group.group_id:
                raise ValueError(f"EntityAlreadyExists: Group {new_group_name} already exists")

            old_name = group.group_name
            group.group_name = new_group_name
            group.arn = _build_entity_arn(self.config.account_id, "group", new_group_name, group.path)

            # Update related references
            old_key = self._get_inline_policy_key("group", old_name)
            new_key = self._get_inline_policy_key("group", new_group_name)
            if old_key in self.config.inline_policies:
                self.config.inline_policies[new_key] = self.config.inline_policies.pop(old_key)
                for p in self.config.inline_policies[new_key].values():
                    p.parent_name = new_group_name

            # Group members
            if old_name in self.config.group_members:
                gm = self.config.group_members.pop(old_name)
                gm.group_name = new_group_name
                self.config.group_members[new_group_name] = gm
                # Update user_groups references
                for uname in gm.user_names:
                    ug = self.config.user_groups.get(uname)
                    if ug and old_name in ug.group_names:
                        ug.group_names.remove(old_name)
                        ug.group_names.append(new_group_name)

            # Group policies
            if old_name in self.config.group_policies:
                ep = self.config.group_policies.pop(old_name)
                ep.entity_name = new_group_name
                self.config.group_policies[new_group_name] = ep

        if new_path is not None:
            new_path = _validate_iam_path(new_path)
            group.path = new_path
            group.arn = _build_entity_arn(self.config.account_id, "group", group.group_name, new_path)

        return group.to_api_dict()

    @tool
    def delete_group(self, group_name: str) -> dict:
        """Delete a group.

        Args:
            group_name: Name of the group to delete.

        Returns:
            A confirmatory dict {deleted: true, group_name: ...}.
        """
        group = _find_group(self.config.groups, group_name)
        if not group:
            raise ValueError(f"NoSuchEntity: Group {group_name} not found")

        # Check for conflicts
        gm = self.config.group_members.get(group.group_name)
        if gm and gm.user_names:
            raise ValueError(f"DeleteConflict: Group {group_name} still has {len(gm.user_names)} member(s)")

        # Inline policies
        inline = self._get_inline_policies("group", group.group_name)
        if inline:
            raise ValueError(f"DeleteConflict: Group {group_name} still has {len(inline)} inline polic(ies)")

        # Remove from storage
        del self.config.groups[group.group_id]
        if group.group_name in self.config.group_members:
            del self.config.group_members[group.group_name]
        key = self._get_inline_policy_key("group", group.group_name)
        if key in self.config.inline_policies:
            del self.config.inline_policies[key]
        if group.group_name in self.config.group_policies:
            del self.config.group_policies[group.group_name]

        return {"deleted": True, "group_name": group_name}

    @tool
    def list_groups(self, path_prefix: str = "/", max_items: int = 100,
                    marker: Optional[str] = None) -> dict:
        """List all groups, with optional path prefix filtering and pagination.

        Args:
            path_prefix: Only return groups whose path starts with this.
            max_items: Maximum results per page (1-1000).
            marker: Pagination marker.

        Returns:
            Dict with groups list, is_truncated, and marker.
        """
        max_items = max(1, min(1000, max_items))

        filtered = [g for g in self.config.groups.values()
                    if _match_path_prefix(g.path, path_prefix)]
        sorted_groups = sorted(filtered, key=lambda g: g.create_date)

        result = _paginate(sorted_groups, marker, max_items)

        return {
            "groups": [g.to_api_dict() for g in result["items"]],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"],
        }

    # ------------------------------------------------------------------
    # Group membership tools
    # ------------------------------------------------------------------

    @tool
    def add_user_to_group(self, user_name: str, group_name: str) -> dict:
        """Add a user to a group.

        Args:
            user_name: User to add.
            group_name: Target group.

        Returns:
            A confirmatory dict.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")

        group = _find_group(self.config.groups, group_name)
        if not group:
            raise ValueError(f"NoSuchEntity: Group {group_name} not found")

        # Check if already a member
        ug = self.config.user_groups.get(user.user_name)
        if ug and group.group_name in ug.group_names:
            raise ValueError(f"EntityAlreadyExists: User {user_name} is already in group {group_name}")

        # Check quota (max 10 groups per user)
        if ug and len(ug.group_names) >= 10:
            raise ValueError(f"LimitExceeded: User {user_name} is already in {len(ug.group_names)} group(s)")

        # Update user_groups
        if not ug:
            ug = UserGroups(user_name=user.user_name, group_names=[])
            self.config.user_groups[user.user_name] = ug
        ug.group_names.append(group.group_name)

        # Update group_members
        gm = self.config.group_members.get(group.group_name)
        if not gm:
            gm = GroupMembers(group_name=group.group_name, user_names=[])
            self.config.group_members[group.group_name] = gm
        gm.user_names.append(user.user_name)

        return {"user_name": user_name, "group_name": group_name, "status": "added"}

    @tool
    def remove_user_from_group(self, user_name: str, group_name: str) -> dict:
        """Remove a user from a group.

        Args:
            user_name: User to remove.
            group_name: Group to remove from.

        Returns:
            A confirmatory dict.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")

        group = _find_group(self.config.groups, group_name)
        if not group:
            raise ValueError(f"NoSuchEntity: Group {group_name} not found")

        ug = self.config.user_groups.get(user.user_name)
        if not ug or group.group_name not in ug.group_names:
            raise ValueError(f"NoSuchEntity: User {user_name} is not a member of group {group_name}")

        ug.group_names.remove(group.group_name)

        gm = self.config.group_members.get(group.group_name)
        if gm and user.user_name in gm.user_names:
            gm.user_names.remove(user.user_name)

        return {"user_name": user_name, "group_name": group_name, "status": "removed"}

    @tool
    def list_groups_for_user(self, user_name: str, max_items: int = 100,
                             marker: Optional[str] = None) -> dict:
        """Return all groups the given user belongs to, with pagination.

        Args:
            user_name: User to query.
            max_items: Maximum results per page.
            marker: Pagination marker.

        Returns:
            Dict with groups list, is_truncated, and marker.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")

        max_items = max(1, min(1000, max_items))

        ug = self.config.user_groups.get(user.user_name)
        group_names = list(ug.group_names) if ug else []

        # Get group objects for each name
        groups = []
        for gid, g in self.config.groups.items():
            if g.group_name in group_names:
                groups.append(g)

        result = _paginate(groups, marker, max_items)

        return {
            "groups": [g.to_api_dict() for g in result["items"]],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"],
        }

    # ------------------------------------------------------------------
    # Role tools
    # ------------------------------------------------------------------

    @tool
    def create_role(self, role_name: str, assume_role_policy_document: str, path: str = "/",
                    description: str = "", max_session_duration: int = 3600,
                    permissions_boundary: Optional[str] = None,
                    tags: Optional[list] = None) -> dict:
        """Create a new role.

        Args:
            role_name: Friendly name (1-64 chars).
            assume_role_policy_document: JSON trust policy.
            path: Path in IAM namespace.
            description: Human-readable description (up to 1000 chars).
            max_session_duration: Max session seconds (3600-43200).
            permissions_boundary: ARN of permissions boundary policy.
            tags: Up to 50 key-value pairs.

        Returns:
            The created Role object.
        """
        if tags is None:
            tags = []

        _validate_name(role_name, 64, "Role name")
        path = _validate_iam_path(path)

        if len(description) > 1000:
            raise ValueError("Description must be at most 1000 characters")

        if max_session_duration < 3600 or max_session_duration > 43200:
            raise ValueError("max_session_duration must be between 3600 and 43200")

        existing = _find_role(self.config.roles, role_name)
        if existing:
            raise ValueError(f"EntityAlreadyExists: Role {role_name} already exists")

        if len(self.config.roles) >= 1000:
            raise ValueError("LimitExceeded: Cannot exceed 1000 roles")

        # Validate trust policy
        try:
            trust_json = json.loads(assume_role_policy_document)
        except json.JSONDecodeError:
            raise ValueError("assume_role_policy_document must be valid JSON")

        if not isinstance(trust_json, dict) or "Statement" not in trust_json:
            raise ValueError("assume_role_policy_document must contain a Statement")

        statements = trust_json.get("Statement", [])
        if not isinstance(statements, list):
            statements = [statements]

        has_principal = False
        for stmt in statements:
            if isinstance(stmt, dict) and "Principal" in stmt:
                has_principal = True
                break
        if not has_principal:
            raise ValueError("assume_role_policy_document must contain a Principal element")

        tag_objects = self._validate_tags(tags, 50)

        # Validate permissions boundary
        boundary_info = None
        if permissions_boundary:
            policy = _find_policy_by_arn(self.config.policies, permissions_boundary)
            if not policy:
                raise ValueError(f"NoSuchEntity: Policy {permissions_boundary} not found")
            if not policy.is_attachable:
                raise ValueError(f"InvalidInput: Policy {permissions_boundary} is not attachable")
            boundary_info = {
                "arn": policy.arn,
                "policy_name": policy.policy_name,
                "policy_id": policy.policy_id,
            }
            policy.permissions_boundary_usage_count += 1

        role_id = _generate_id("AROA")
        arn = _build_entity_arn(self.config.account_id, "role", role_name, path)
        now = _now()

        role = RoleData(
            role_id=role_id,
            role_name=role_name,
            path=path,
            arn=arn,
            create_date=now,
            assume_role_policy_document=assume_role_policy_document,
            description=description,
            max_session_duration=max_session_duration,
            permissions_boundary=boundary_info,
            tags=tag_objects,
        )

        self.config.roles[role_id] = role

        if permissions_boundary:
            self.config.role_boundaries[role_name] = permissions_boundary

        return role.to_api_dict()

    @tool
    def get_role(self, role_name: str) -> dict:
        """Return the Role object for the given role_name.

        Args:
            role_name: Name of the role.

        Returns:
            The Role object.
        """
        role = _find_role(self.config.roles, role_name)
        if not role:
            raise ValueError(f"NoSuchEntity: Role {role_name} not found")
        return role.to_api_dict()

    @tool
    def update_role(self, role_name: str, description: Optional[str] = None,
                    max_session_duration: Optional[int] = None) -> dict:
        """Update description or max_session_duration of a role.

        Args:
            role_name: Role to update.
            description: New description (max 1000 chars).
            max_session_duration: New max session duration (3600-43200).

        Returns:
            The updated Role object.
        """
        role = _find_role(self.config.roles, role_name)
        if not role:
            raise ValueError(f"NoSuchEntity: Role {role_name} not found")

        if description is not None:
            if len(description) > 1000:
                raise ValueError("Description must be at most 1000 characters")
            role.description = description

        if max_session_duration is not None:
            if max_session_duration < 3600 or max_session_duration > 43200:
                raise ValueError("max_session_duration must be between 3600 and 43200")
            role.max_session_duration = max_session_duration

        return role.to_api_dict()

    @tool
    def update_assume_role_policy(self, role_name: str, policy_document: str) -> dict:
        """Replace the trust policy of an existing role.

        Args:
            role_name: Target role.
            policy_document: New JSON trust policy.

        Returns:
            A confirmatory dict.
        """
        role = _find_role(self.config.roles, role_name)
        if not role:
            raise ValueError(f"NoSuchEntity: Role {role_name} not found")

        try:
            trust_json = json.loads(policy_document)
        except json.JSONDecodeError:
            raise ValueError("policy_document must be valid JSON")

        if not isinstance(trust_json, dict) or "Statement" not in trust_json:
            raise ValueError("policy_document must contain a Statement")

        statements = trust_json.get("Statement", [])
        if not isinstance(statements, list):
            statements = [statements]

        has_principal = False
        for stmt in statements:
            if isinstance(stmt, dict) and "Principal" in stmt:
                has_principal = True
                break
        if not has_principal:
            raise ValueError("policy_document must contain a Principal element")

        role.assume_role_policy_document = policy_document
        return {"role_name": role_name, "status": "updated"}

    @tool
    def delete_role(self, role_name: str) -> dict:
        """Delete a role.

        Args:
            role_name: Role to delete.

        Returns:
            A confirmatory dict {deleted: true, role_name: ...}.
        """
        role = _find_role(self.config.roles, role_name)
        if not role:
            raise ValueError(f"NoSuchEntity: Role {role_name} not found")

        # Check for conflicts
        attached = self._get_role_policy_arns(role.role_name)
        if attached:
            raise ValueError(f"DeleteConflict: Role {role_name} still has {len(attached)} attached managed polic(ies)")

        inline = self._get_inline_policies("role", role.role_name)
        if inline:
            raise ValueError(f"DeleteConflict: Role {role_name} still has {len(inline)} inline polic(ies)")

        if role.permissions_boundary is not None:
            raise ValueError(f"DeleteConflict: Role {role_name} still has a permissions boundary")

        del self.config.roles[role.role_id]
        key = self._get_inline_policy_key("role", role.role_name)
        if key in self.config.inline_policies:
            del self.config.inline_policies[key]
        if role.role_name in self.config.role_policies:
            del self.config.role_policies[role.role_name]
        if role.role_name in self.config.role_boundaries:
            del self.config.role_boundaries[role.role_name]

        return {"deleted": True, "role_name": role_name}

    @tool
    def list_roles(self, path_prefix: str = "/", max_items: int = 100,
                   marker: Optional[str] = None) -> dict:
        """List all roles with optional path prefix and pagination.

        Args:
            path_prefix: Filter by path prefix.
            max_items: Max results per page (1-1000).
            marker: Pagination marker.

        Returns:
            Dict with roles list, is_truncated, and marker.
        """
        max_items = max(1, min(1000, max_items))

        filtered = [r for r in self.config.roles.values()
                    if _match_path_prefix(r.path, path_prefix)]
        sorted_roles = sorted(filtered, key=lambda r: r.create_date)

        result = _paginate(sorted_roles, marker, max_items)

        return {
            "roles": [r.to_api_dict() for r in result["items"]],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"],
        }

    # ------------------------------------------------------------------
    # Managed Policy tools
    # ------------------------------------------------------------------

    @tool
    def create_policy(self, policy_name: str, policy_document: str, path: str = "/",
                      description: str = "", tags: Optional[list] = None) -> dict:
        """Create a new managed policy with default version v1.

        Args:
            policy_name: Friendly name (1-128 chars).
            policy_document: JSON policy document (max 6144 effective chars).
            path: Path in IAM namespace.
            description: Immutable human-readable description (max 1000 chars).
            tags: Up to 50 key-value pairs.

        Returns:
            The ManagedPolicy object.
        """
        if tags is None:
            tags = []

        _validate_name(policy_name, 128, "Policy name")
        path = _validate_iam_path(path)

        if len(description) > 1000:
            raise ValueError("Description must be at most 1000 characters")

        # Check case-insensitive uniqueness
        existing = _find_policy_by_name(self.config.policies, policy_name)
        if existing:
            raise ValueError(f"EntityAlreadyExists: Policy {policy_name} already exists")

        if len(self.config.policies) >= 1500:
            raise ValueError("LimitExceeded: Cannot exceed 1500 managed policies")

        # Validate document
        parsed = _validate_json_policy(policy_document)

        # Check effective character count
        if _effective_chars(policy_document) > 6144:
            raise ValueError(f"Policy document exceeds 6144 effective characters (got {_effective_chars(policy_document)})")

        tag_objects = self._validate_tags(tags, 50)

        policy_id = _generate_id("ANPA")
        arn = _build_entity_arn(self.config.account_id, "policy", policy_name, path)
        now = _now()

        policy = ManagedPolicyData(
            policy_id=policy_id,
            policy_name=policy_name,
            path=path,
            arn=arn,
            description=description,
            policy_document=policy_document,
            default_version_id="v1",
            create_date=now,
            update_date=now,
            tags=tag_objects,
        )

        self.config.policies[arn] = policy

        # Create version v1
        version = PolicyVersionData(
            policy_id=policy_id,
            version_id="v1",
            document=policy_document,
            is_default_version=True,
            create_date=now,
        )
        self.config.policy_versions[arn] = [version]

        return policy.to_api_dict()

    @tool
    def get_policy(self, policy_arn: str) -> dict:
        """Return the ManagedPolicy object (excluding the full document text) for the given ARN.

        Args:
            policy_arn: ARN of the managed policy.

        Returns:
            The ManagedPolicy object.
        """
        policy = _find_policy_by_arn(self.config.policies, policy_arn)
        if not policy:
            raise ValueError(f"NoSuchEntity: Policy {policy_arn} not found")
        return policy.to_api_dict()

    @tool
    def list_policies(self, scope: str = "All", only_attached: bool = False,
                      path_prefix: Optional[str] = None, max_items: int = 100,
                      marker: Optional[str] = None) -> dict:
        """List managed policies.

        Args:
            scope: 'All' or 'Local'.
            only_attached: Return only attached policies.
            path_prefix: Filter by path prefix.
            max_items: Max results per page.
            marker: Pagination marker.

        Returns:
            Dict with policies list, is_truncated, and marker.
        """
        max_items = max(1, min(1000, max_items))

        filtered = []
        for p in self.config.policies.values():
            if only_attached and p.attachment_count == 0:
                continue
            if path_prefix and not _match_path_prefix(p.path, path_prefix):
                continue
            filtered.append(p)

        sorted_policies = sorted(filtered, key=lambda p: p.create_date)
        result = _paginate(sorted_policies, marker, max_items)

        return {
            "policies": [p.to_api_dict() for p in result["items"]],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"],
        }

    @tool
    def delete_policy(self, policy_arn: str) -> dict:
        """Delete a managed policy.

        Args:
            policy_arn: ARN of policy to delete.

        Returns:
            A confirmatory dict {deleted: true, policy_arn: ...}.
        """
        policy = _find_policy_by_arn(self.config.policies, policy_arn)
        if not policy:
            raise ValueError(f"NoSuchEntity: Policy {policy_arn} not found")

        if policy.attachment_count > 0:
            raise ValueError(f"DeleteConflict: Policy {policy_arn} is attached to {policy.attachment_count} entit(ies)")

        if policy.permissions_boundary_usage_count > 0:
            raise ValueError(f"DeleteConflict: Policy {policy_arn} is used as permissions boundary by {policy.permissions_boundary_usage_count} entit(ies)")

        # Check version count - only allowed if 1 version (or less)
        versions = self.config.policy_versions.get(policy_arn, [])
        if len(versions) > 1:
            raise ValueError(f"DeleteConflict: Policy {policy_arn} has {len(versions)} versions (only the default allowed)")

        del self.config.policies[policy_arn]
        if policy_arn in self.config.policy_versions:
            del self.config.policy_versions[policy_arn]

        return {"deleted": True, "policy_arn": policy_arn}

    @tool
    def create_policy_version(self, policy_arn: str, policy_document: str,
                              set_as_default: bool = False) -> dict:
        """Create a new version of an existing managed policy.

        Args:
            policy_arn: ARN of the managed policy.
            policy_document: JSON policy document for the new version.
            set_as_default: Make this version the default.

        Returns:
            The PolicyVersion object.
        """
        policy = _find_policy_by_arn(self.config.policies, policy_arn)
        if not policy:
            raise ValueError(f"NoSuchEntity: Policy {policy_arn} not found")

        # Validate document
        _validate_json_policy(policy_document)

        if _effective_chars(policy_document) > 6144:
            raise ValueError(f"Policy document exceeds 6144 effective characters")

        versions = self.config.policy_versions.get(policy_arn, [])
        if len(versions) >= 5:
            raise ValueError(f"LimitExceeded: Policy {policy_arn} already has 5 versions. Delete a non-default version first.")

        # Determine next version ID
        existing_ids = [v.version_id for v in versions]
        next_num = 1
        for v in versions:
            try:
                num = int(v.version_id[1:])
                next_num = max(next_num, num + 1)
            except (ValueError, IndexError):
                pass
        version_id = f"v{next_num}"

        now = _now()

        new_version = PolicyVersionData(
            policy_id=policy.policy_id,
            version_id=version_id,
            document=policy_document,
            is_default_version=set_as_default,
            create_date=now,
        )

        if set_as_default:
            # Unset all other versions
            for v in versions:
                v.is_default_version = False
            policy.policy_document = policy_document
            policy.default_version_id = version_id

        versions.append(new_version)
        self.config.policy_versions[policy_arn] = versions
        policy.update_date = now

        return {
            "policy_id": policy.policy_id,
            "version_id": version_id,
            "document": policy_document,
            "is_default_version": set_as_default,
            "create_date": now,
        }

    @tool
    def get_policy_version(self, policy_arn: str, version_id: str) -> dict:
        """Return a specific PolicyVersion (including the full document).

        Args:
            policy_arn: ARN of the managed policy.
            version_id: Version identifier (e.g. 'v2').

        Returns:
            The PolicyVersion object.
        """
        policy = _find_policy_by_arn(self.config.policies, policy_arn)
        if not policy:
            raise ValueError(f"NoSuchEntity: Policy {policy_arn} not found")

        versions = self.config.policy_versions.get(policy_arn, [])
        for v in versions:
            if v.version_id == version_id:
                return {
                    "policy_id": v.policy_id,
                    "version_id": v.version_id,
                    "document": v.document,
                    "is_default_version": v.is_default_version,
                    "create_date": v.create_date,
                }

        raise ValueError(f"NoSuchEntity: Version {version_id} not found for policy {policy_arn}")

    @tool
    def list_policy_versions(self, policy_arn: str, max_items: int = 100,
                             marker: Optional[str] = None) -> dict:
        """Return all versions of a managed policy, with pagination.

        Args:
            policy_arn: ARN of the managed policy.
            max_items: Max results per page.
            marker: Pagination marker.

        Returns:
            Dict with versions list, is_truncated, and marker.
        """
        policy = _find_policy_by_arn(self.config.policies, policy_arn)
        if not policy:
            raise ValueError(f"NoSuchEntity: Policy {policy_arn} not found")

        max_items = max(1, min(1000, max_items))

        versions = self.config.policy_versions.get(policy_arn, [])
        result = _paginate(versions, marker, max_items)

        return {
            "versions": [
                {
                    "policy_id": v.policy_id,
                    "version_id": v.version_id,
                    "is_default_version": v.is_default_version,
                    "create_date": v.create_date,
                }
                for v in result["items"]
            ],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"],
        }

    @tool
    def delete_policy_version(self, policy_arn: str, version_id: str) -> dict:
        """Delete a non-default policy version.

        Args:
            policy_arn: ARN of the managed policy.
            version_id: Version to delete (must not be default).

        Returns:
            A confirmatory dict.
        """
        policy = _find_policy_by_arn(self.config.policies, policy_arn)
        if not policy:
            raise ValueError(f"NoSuchEntity: Policy {policy_arn} not found")

        versions = self.config.policy_versions.get(policy_arn, [])
        target = None
        for v in versions:
            if v.version_id == version_id:
                target = v
                break

        if not target:
            raise ValueError(f"NoSuchEntity: Version {version_id} not found for policy {policy_arn}")

        if target.is_default_version:
            raise ValueError(f"DeleteConflict: Cannot delete the default version {version_id}. Use set_default_policy_version first.")

        versions.remove(target)
        self.config.policy_versions[policy_arn] = versions

        return {"deleted": True, "policy_arn": policy_arn, "version_id": version_id}

    @tool
    def set_default_policy_version(self, policy_arn: str, version_id: str) -> dict:
        """Promote an existing version to be the default (active) version of a managed policy.

        Args:
            policy_arn: ARN of the managed policy.
            version_id: Version to promote.

        Returns:
            A confirmatory dict.
        """
        policy = _find_policy_by_arn(self.config.policies, policy_arn)
        if not policy:
            raise ValueError(f"NoSuchEntity: Policy {policy_arn} not found")

        versions = self.config.policy_versions.get(policy_arn, [])
        target = None
        for v in versions:
            if v.version_id == version_id:
                target = v
                break

        if not target:
            raise ValueError(f"NoSuchEntity: Version {version_id} not found for policy {policy_arn}")

        # Unset all versions
        for v in versions:
            v.is_default_version = False

        target.is_default_version = True
        policy.policy_document = target.document
        policy.default_version_id = version_id
        policy.update_date = _now()

        return {"policy_arn": policy_arn, "version_id": version_id, "status": "default_set"}

    # ------------------------------------------------------------------
    # Policy attachment tools
    # ------------------------------------------------------------------

    @tool
    def attach_user_policy(self, user_name: str, policy_arn: str) -> dict:
        """Attach a managed policy to a user.

        Args:
            user_name: Target user.
            policy_arn: ARN of the managed policy.

        Returns:
            A confirmatory dict.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")

        self._attach_policy_to_entity("user", user.user_name, policy_arn, 10)
        return {"user_name": user_name, "policy_arn": policy_arn, "status": "attached"}

    @tool
    def detach_user_policy(self, user_name: str, policy_arn: str) -> dict:
        """Detach a managed policy from a user.

        Args:
            user_name: Target user.
            policy_arn: ARN of the managed policy.

        Returns:
            A confirmatory dict.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")

        self._detach_policy_from_entity("user", user.user_name, policy_arn)
        return {"user_name": user_name, "policy_arn": policy_arn, "status": "detached"}

    @tool
    def attach_group_policy(self, group_name: str, policy_arn: str) -> dict:
        """Attach a managed policy to a group.

        Args:
            group_name: Target group.
            policy_arn: ARN of the managed policy.

        Returns:
            A confirmatory dict.
        """
        group = _find_group(self.config.groups, group_name)
        if not group:
            raise ValueError(f"NoSuchEntity: Group {group_name} not found")

        self._attach_policy_to_entity("group", group.group_name, policy_arn, 10)
        return {"group_name": group_name, "policy_arn": policy_arn, "status": "attached"}

    @tool
    def detach_group_policy(self, group_name: str, policy_arn: str) -> dict:
        """Detach a managed policy from a group.

        Args:
            group_name: Target group.
            policy_arn: ARN of the managed policy.

        Returns:
            A confirmatory dict.
        """
        group = _find_group(self.config.groups, group_name)
        if not group:
            raise ValueError(f"NoSuchEntity: Group {group_name} not found")

        self._detach_policy_from_entity("group", group.group_name, policy_arn)
        return {"group_name": group_name, "policy_arn": policy_arn, "status": "detached"}

    @tool
    def attach_role_policy(self, role_name: str, policy_arn: str) -> dict:
        """Attach a managed policy to a role.

        Args:
            role_name: Target role.
            policy_arn: ARN of the managed policy.

        Returns:
            A confirmatory dict.
        """
        role = _find_role(self.config.roles, role_name)
        if not role:
            raise ValueError(f"NoSuchEntity: Role {role_name} not found")

        self._attach_policy_to_entity("role", role.role_name, policy_arn, 10)
        return {"role_name": role_name, "policy_arn": policy_arn, "status": "attached"}

    @tool
    def detach_role_policy(self, role_name: str, policy_arn: str) -> dict:
        """Detach a managed policy from a role.

        Args:
            role_name: Target role.
            policy_arn: ARN of the managed policy.

        Returns:
            A confirmatory dict.
        """
        role = _find_role(self.config.roles, role_name)
        if not role:
            raise ValueError(f"NoSuchEntity: Role {role_name} not found")

        self._detach_policy_from_entity("role", role.role_name, policy_arn)
        return {"role_name": role_name, "policy_arn": policy_arn, "status": "detached"}

    # ------------------------------------------------------------------
    # Inline policy tools
    # ------------------------------------------------------------------

    def _validate_and_put_inline_policy(self, parent_type: str, parent_name: str,
                                         policy_name: str, policy_document: str,
                                         size_limit: int) -> dict:
        """Internal helper for put_user/group/role_policy."""
        _validate_name(policy_name, 128, "Policy name")

        # Validate document
        _validate_json_policy(policy_document)

        if _effective_chars(policy_document) > size_limit:
            raise ValueError(
                f"Policy document exceeds {size_limit} effective characters "
                f"(got {_effective_chars(policy_document)})"
            )

        # Get parent entity
        if parent_type == "user":
            parent = _find_user(self.config.users, parent_name)
        elif parent_type == "group":
            parent = _find_group(self.config.groups, parent_name)
        elif parent_type == "role":
            parent = _find_role(self.config.roles, parent_name)
        else:
            raise ValueError(f"Invalid parent_type: {parent_type}")

        if not parent:
            raise ValueError(f"NoSuchEntity: {parent_type} {parent_name} not found")

        inline_policy = InlinePolicyData(
            policy_name=policy_name,
            parent_type=parent_type,
            parent_name=parent.user_name if parent_type == "user" else parent.group_name if parent_type == "group" else parent.role_name,
            policy_document=policy_document,
        )

        self._set_inline_policy(parent_type,
                                parent.user_name if parent_type == "user"
                                else parent.group_name if parent_type == "group"
                                else parent.role_name,
                                inline_policy)

        return {
            "policy_name": policy_name,
            "parent_type": parent_type,
            "parent_name": inline_policy.parent_name,
            "policy_document": policy_document,
        }

    @tool
    def put_user_policy(self, user_name: str, policy_name: str, policy_document: str) -> dict:
        """Create or update an inline policy on a user.

        Args:
            user_name: Target user.
            policy_name: Name for this inline policy (unique per user).
            policy_document: JSON policy document.

        Returns:
            The InlinePolicy object.
        """
        return self._validate_and_put_inline_policy("user", user_name, policy_name, policy_document, 2048)

    @tool
    def get_user_policy(self, user_name: str, policy_name: str) -> dict:
        """Return an InlinePolicy belonging to a user.

        Args:
            user_name: Target user.
            policy_name: Name of the inline policy.

        Returns:
            The InlinePolicy object.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")

        policies = self._get_inline_policies("user", user.user_name)
        if policy_name not in policies:
            raise ValueError(f"NoSuchEntity: Inline policy {policy_name} not found for user {user_name}")

        p = policies[policy_name]
        return {
            "policy_name": p.policy_name,
            "parent_type": p.parent_type,
            "parent_name": p.parent_name,
            "policy_document": p.policy_document,
        }

    @tool
    def delete_user_policy(self, user_name: str, policy_name: str) -> dict:
        """Delete an inline policy from a user.

        Args:
            user_name: Target user.
            policy_name: Name of the inline policy.

        Returns:
            A confirmatory dict.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")

        if not self._delete_inline_policy("user", user.user_name, policy_name):
            raise ValueError(f"NoSuchEntity: Inline policy {policy_name} not found for user {user_name}")

        return {"user_name": user_name, "policy_name": policy_name, "status": "deleted"}

    @tool
    def put_group_policy(self, group_name: str, policy_name: str, policy_document: str) -> dict:
        """Create or update an inline policy on a group.

        Args:
            group_name: Target group.
            policy_name: Name for this inline policy (unique per group).
            policy_document: JSON policy document.

        Returns:
            The InlinePolicy object.
        """
        return self._validate_and_put_inline_policy("group", group_name, policy_name, policy_document, 5120)

    @tool
    def get_group_policy(self, group_name: str, policy_name: str) -> dict:
        """Return an InlinePolicy belonging to a group.

        Args:
            group_name: Target group.
            policy_name: Name of the inline policy.

        Returns:
            The InlinePolicy object.
        """
        group = _find_group(self.config.groups, group_name)
        if not group:
            raise ValueError(f"NoSuchEntity: Group {group_name} not found")

        policies = self._get_inline_policies("group", group.group_name)
        if policy_name not in policies:
            raise ValueError(f"NoSuchEntity: Inline policy {policy_name} not found for group {group_name}")

        p = policies[policy_name]
        return {
            "policy_name": p.policy_name,
            "parent_type": p.parent_type,
            "parent_name": p.parent_name,
            "policy_document": p.policy_document,
        }

    @tool
    def delete_group_policy(self, group_name: str, policy_name: str) -> dict:
        """Delete an inline policy from a group.

        Args:
            group_name: Target group.
            policy_name: Name of the inline policy.

        Returns:
            A confirmatory dict.
        """
        group = _find_group(self.config.groups, group_name)
        if not group:
            raise ValueError(f"NoSuchEntity: Group {group_name} not found")

        if not self._delete_inline_policy("group", group.group_name, policy_name):
            raise ValueError(f"NoSuchEntity: Inline policy {policy_name} not found for group {group_name}")

        return {"group_name": group_name, "policy_name": policy_name, "status": "deleted"}

    @tool
    def put_role_policy(self, role_name: str, policy_name: str, policy_document: str) -> dict:
        """Create or update an inline policy on a role.

        Args:
            role_name: Target role.
            policy_name: Name for this inline policy (unique per role).
            policy_document: JSON policy document.

        Returns:
            The InlinePolicy object.
        """
        return self._validate_and_put_inline_policy("role", role_name, policy_name, policy_document, 10240)

    @tool
    def get_role_policy(self, role_name: str, policy_name: str) -> dict:
        """Return an InlinePolicy belonging to a role.

        Args:
            role_name: Target role.
            policy_name: Name of the inline policy.

        Returns:
            The InlinePolicy object.
        """
        role = _find_role(self.config.roles, role_name)
        if not role:
            raise ValueError(f"NoSuchEntity: Role {role_name} not found")

        policies = self._get_inline_policies("role", role.role_name)
        if policy_name not in policies:
            raise ValueError(f"NoSuchEntity: Inline policy {policy_name} not found for role {role_name}")

        p = policies[policy_name]
        return {
            "policy_name": p.policy_name,
            "parent_type": p.parent_type,
            "parent_name": p.parent_name,
            "policy_document": p.policy_document,
        }

    @tool
    def delete_role_policy(self, role_name: str, policy_name: str) -> dict:
        """Delete an inline policy from a role.

        Args:
            role_name: Target role.
            policy_name: Name of the inline policy.

        Returns:
            A confirmatory dict.
        """
        role = _find_role(self.config.roles, role_name)
        if not role:
            raise ValueError(f"NoSuchEntity: Role {role_name} not found")

        if not self._delete_inline_policy("role", role.role_name, policy_name):
            raise ValueError(f"NoSuchEntity: Inline policy {policy_name} not found for role {role_name}")

        return {"role_name": role_name, "policy_name": policy_name, "status": "deleted"}

    # ------------------------------------------------------------------
    # Access Key tools
    # ------------------------------------------------------------------

    @tool
    def create_access_key(self, user_name: str) -> dict:
        """Create a new access key for a user.

        Args:
            user_name: Owning user.

        Returns:
            The AccessKey object including the secret_access_key.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")

        # Count existing active keys for this user
        user_keys = [ak for ak in self.config.access_keys.values()
                     if ak.user_name.lower() == user_name.lower()]
        if len(user_keys) >= 2:
            raise ValueError(f"LimitExceeded: User {user_name} already has {len(user_keys)} access key(s) (max 2)")

        access_key_id = _generate_id("AKIA")
        secret_access_key = uuid.uuid4().hex + uuid.uuid4().hex  # Simulated secret
        now = _now()

        ak = AccessKeyData(
            access_key_id=access_key_id,
            secret_access_key=secret_access_key,
            user_name=user.user_name,
            status="Active",
            create_date=now,
        )

        self.config.access_keys[access_key_id] = ak

        return ak.to_api_dict(include_secret=True)

    @tool
    def update_access_key(self, user_name: str, access_key_id: str, status: str) -> dict:
        """Set the status of an access key to 'Active' or 'Inactive'.

        Args:
            user_name: Owning user.
            access_key_id: Key to update.
            status: 'Active' or 'Inactive'.

        Returns:
            A confirmatory dict.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")

        if status not in ("Active", "Inactive"):
            raise ValueError("Status must be 'Active' or 'Inactive'")

        ak = self.config.access_keys.get(access_key_id)
        if not ak or ak.user_name.lower() != user_name.lower():
            raise ValueError(f"NoSuchEntity: Access key {access_key_id} not found for user {user_name}")

        ak.status = status
        return {"access_key_id": access_key_id, "status": status}

    @tool
    def delete_access_key(self, user_name: str, access_key_id: str) -> dict:
        """Delete an access key permanently.

        Args:
            user_name: Owning user.
            access_key_id: Key to delete.

        Returns:
            A confirmatory dict.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")

        ak = self.config.access_keys.get(access_key_id)
        if not ak or ak.user_name.lower() != user_name.lower():
            raise ValueError(f"NoSuchEntity: Access key {access_key_id} not found for user {user_name}")

        del self.config.access_keys[access_key_id]
        return {"access_key_id": access_key_id, "status": "deleted"}

    @tool
    def list_access_keys(self, user_name: str, max_items: int = 100,
                         marker: Optional[str] = None) -> dict:
        """List all access keys belonging to a user (secret keys excluded).

        Args:
            user_name: Owning user.
            max_items: Max results per page.
            marker: Pagination marker.

        Returns:
            Dict with access keys list, is_truncated, and marker.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")

        max_items = max(1, min(1000, max_items))

        user_keys = [ak for ak in self.config.access_keys.values()
                     if ak.user_name.lower() == user_name.lower()]
        sorted_keys = sorted(user_keys, key=lambda ak: ak.create_date)

        result = _paginate(sorted_keys, marker, max_items)

        return {
            "access_keys": [ak.to_api_dict(include_secret=False) for ak in result["items"]],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"],
        }

    # ------------------------------------------------------------------
    # Permissions Boundary tools
    # ------------------------------------------------------------------

    @tool
    def put_user_permissions_boundary(self, user_name: str, permissions_boundary: str) -> dict:
        """Attach a permissions boundary to a user.

        Args:
            user_name: Target user.
            permissions_boundary: ARN of the managed policy to use as boundary.

        Returns:
            A confirmatory dict.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")

        policy = _find_policy_by_arn(self.config.policies, permissions_boundary)
        if not policy:
            raise ValueError(f"NoSuchEntity: Policy {permissions_boundary} not found")
        if not policy.is_attachable:
            raise ValueError(f"InvalidInput: Policy {permissions_boundary} is not attachable")

        # Remove old boundary reference count
        if user.permissions_boundary:
            old_policy = _find_policy_by_arn(self.config.policies, user.permissions_boundary.get("arn"))
            if old_policy:
                old_policy.permissions_boundary_usage_count = max(0, old_policy.permissions_boundary_usage_count - 1)

        boundary_info = {
            "arn": policy.arn,
            "policy_name": policy.policy_name,
            "policy_id": policy.policy_id,
        }
        user.permissions_boundary = boundary_info
        self.config.user_boundaries[user.user_name] = permissions_boundary
        policy.permissions_boundary_usage_count += 1

        return {"user_name": user_name, "permissions_boundary": permissions_boundary}

    @tool
    def delete_user_permissions_boundary(self, user_name: str) -> dict:
        """Remove the permissions boundary from a user.

        Args:
            user_name: Target user.

        Returns:
            A confirmatory dict.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")

        if not user.permissions_boundary:
            raise ValueError(f"NoSuchEntity: User {user_name} does not have a permissions boundary")

        old_policy_arn = user.permissions_boundary.get("arn")
        old_policy = _find_policy_by_arn(self.config.policies, old_policy_arn)
        if old_policy:
            old_policy.permissions_boundary_usage_count = max(0, old_policy.permissions_boundary_usage_count - 1)

        user.permissions_boundary = None
        if user.user_name in self.config.user_boundaries:
            del self.config.user_boundaries[user.user_name]

        return {"user_name": user_name, "status": "boundary_removed"}

    @tool
    def put_role_permissions_boundary(self, role_name: str, permissions_boundary: str) -> dict:
        """Attach a permissions boundary to a role.

        Args:
            role_name: Target role.
            permissions_boundary: ARN of the managed policy to use as boundary.

        Returns:
            A confirmatory dict.
        """
        role = _find_role(self.config.roles, role_name)
        if not role:
            raise ValueError(f"NoSuchEntity: Role {role_name} not found")

        policy = _find_policy_by_arn(self.config.policies, permissions_boundary)
        if not policy:
            raise ValueError(f"NoSuchEntity: Policy {permissions_boundary} not found")
        if not policy.is_attachable:
            raise ValueError(f"InvalidInput: Policy {permissions_boundary} is not attachable")

        if role.permissions_boundary:
            old_policy = _find_policy_by_arn(self.config.policies, role.permissions_boundary.get("arn"))
            if old_policy:
                old_policy.permissions_boundary_usage_count = max(0, old_policy.permissions_boundary_usage_count - 1)

        boundary_info = {
            "arn": policy.arn,
            "policy_name": policy.policy_name,
            "policy_id": policy.policy_id,
        }
        role.permissions_boundary = boundary_info
        self.config.role_boundaries[role.role_name] = permissions_boundary
        policy.permissions_boundary_usage_count += 1

        return {"role_name": role_name, "permissions_boundary": permissions_boundary}

    @tool
    def delete_role_permissions_boundary(self, role_name: str) -> dict:
        """Remove the permissions boundary from a role.

        Args:
            role_name: Target role.

        Returns:
            A confirmatory dict.
        """
        role = _find_role(self.config.roles, role_name)
        if not role:
            raise ValueError(f"NoSuchEntity: Role {role_name} not found")

        if not role.permissions_boundary:
            raise ValueError(f"NoSuchEntity: Role {role_name} does not have a permissions boundary")

        old_policy_arn = role.permissions_boundary.get("arn")
        old_policy = _find_policy_by_arn(self.config.policies, old_policy_arn)
        if old_policy:
            old_policy.permissions_boundary_usage_count = max(0, old_policy.permissions_boundary_usage_count - 1)

        role.permissions_boundary = None
        if role.role_name in self.config.role_boundaries:
            del self.config.role_boundaries[role.role_name]

        return {"role_name": role_name, "status": "boundary_removed"}

    # ------------------------------------------------------------------
    # Simulation tools
    # ------------------------------------------------------------------

    @tool
    def simulate_principal_policy(self, policy_source_arn: str, action_names: list,
                                  resource_arns: Optional[list] = None,
                                  resource_policy: Optional[str] = None,
                                  permissions_boundary_policy_input_list: Optional[list] = None,
                                  policy_input_list: Optional[list] = None,
                                  caller_arn: Optional[str] = None,
                                  context_entries: Optional[list] = None,
                                  resource_owner: Optional[str] = None,
                                  max_items: int = 100,
                                  marker: Optional[str] = None) -> dict:
        """Evaluate all policies bound to the entity against a set of actions and optional resources.

        Args:
            policy_source_arn: ARN of the user, group, or role to simulate.
            action_names: List of actions (max 100).
            resource_arns: Resources to test against; defaults to ['*'].
            resource_policy: A resource-based policy to include.
            permissions_boundary_policy_input_list: Extra permissions boundary policies.
            policy_input_list: Extra identity-based policies.
            caller_arn: Simulated caller ARN for cross-account scenarios.
            context_entries: Condition context values (max 50).
            resource_owner: Account ID owning the resource.
            max_items: Max results per page (1-1000).
            marker: Pagination marker.

        Returns:
            List of SimulationResult objects.
        """
        max_items = max(1, min(1000, max_items))

        if resource_arns is None:
            resource_arns = ["*"]

        if context_entries is None:
            context_entries = []

        if policy_input_list is None:
            policy_input_list = []

        if permissions_boundary_policy_input_list is None:
            permissions_boundary_policy_input_list = []

        if len(action_names) > 100:
            raise ValueError("A single simulation call may test at most 100 actions")

        # Resolve the entity
        entity_info = self._get_entity_by_arn(policy_source_arn)
        if not entity_info:
            raise ValueError(f"NoSuchEntity: Principal {policy_source_arn} not found")

        entity_type, entity = entity_info

        # Collect identity-based policies
        identity_policies = self._collect_identity_policies(entity_type,
                                                            entity.user_name if entity_type == "user"
                                                            else entity.group_name if entity_type == "group"
                                                            else entity.role_name)

        # Add extra policy input list
        for i, extra_doc in enumerate(policy_input_list):
            identity_policies.append((f"extra_policy_{i}", f"extra{i}", extra_doc))

        # Get permissions boundary
        boundary_policy = self._get_permissions_boundary(entity_type,
                                                          entity.user_name if entity_type == "user"
                                                          else entity.role_name if entity_type == "role"
                                                          else None)

        # Also include extra boundary policies
        # (For simulation, we treat extra boundary policies as additional boundaries that must also allow)

        # Get SCPs
        scps = list(self.config.scps)

        # Generate all action-resource pairs
        results = []
        for action in action_names:
            for resource in resource_arns:
                result = self._simulate_single(
                    action, resource, identity_policies,
                    boundary_policy, scps,
                    resource_policy, context_entries, caller_arn
                )
                results.append(result)

        # Paginate results
        paginated = _paginate(results, marker, max_items)

        return {
            "results": [r.model_dump() for r in paginated["items"]],
            "is_truncated": paginated["is_truncated"],
            "marker": paginated["marker"],
        }

    @tool
    def simulate_custom_policy(self, policy_input_list: list, action_names: list,
                               resource_arns: Optional[list] = None,
                               resource_policy: Optional[str] = None,
                               caller_arn: Optional[str] = None,
                               context_entries: Optional[list] = None,
                               resource_owner: Optional[str] = None) -> dict:
        """Same evaluation logic as simulate_principal_policy but uses only the provided list of policies.

        Args:
            policy_input_list: List of JSON policy strings to evaluate.
            action_names: Actions to test.
            resource_arns: Resources to test against.
            resource_policy: Resource-based policy to include.
            caller_arn: Simulated caller ARN.
            context_entries: Condition context values.
            resource_owner: Resource owner account ID.

        Returns:
            List of SimulationResult objects.
        """
        if resource_arns is None:
            resource_arns = ["*"]

        if context_entries is None:
            context_entries = []

        if len(action_names) > 100:
            raise ValueError("A single simulation call may test at most 100 actions")

        # Build identity policies from input list
        identity_policies = []
        for i, doc in enumerate(policy_input_list):
            identity_policies.append((f"custom_policy_{i}", f"custom{i}", doc))

        results = []
        for action in action_names:
            for resource in resource_arns:
                result = self._simulate_single(
                    action, resource, identity_policies,
                    None, [],  # No boundary, no SCPs by default for custom
                    resource_policy, context_entries, caller_arn
                )
                results.append(result)

        return {
            "results": [r.model_dump() for r in results],
        }

    # ------------------------------------------------------------------
    # Tag management tools
    # ------------------------------------------------------------------

    def _validate_tags(self, tags: list, max_count: int) -> List[Tag]:
        """Validate and convert tag list to Tag objects."""
        if not isinstance(tags, list):
            raise ValueError("Tags must be a list")

        tag_objects = []
        for t in tags:
            if isinstance(t, dict):
                key = t.get("key", t.get("Key", ""))
                value = t.get("value", t.get("Value", ""))
            elif isinstance(t, Tag):
                key = t.key
                value = t.value
            else:
                raise ValueError("Each tag must be a dict with 'key' and 'value'")
            tag_objects.append(Tag(key=key, value=value))

        if len(tag_objects) > max_count:
            raise ValueError(f"Cannot have more than {max_count} tags")

        # Check for duplicate keys
        keys = [t.key for t in tag_objects]
        if len(keys) != len(set(keys)):
            raise ValueError("Duplicate tag keys are not allowed")

        return tag_objects

    @tool
    def tag_user(self, user_name: str, tags: list) -> dict:
        """Add or overwrite tags on a user.

        Args:
            user_name: Target user.
            tags: List of key-value pairs (max 50 total).

        Returns:
            A confirmatory dict.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")

        new_tags = self._validate_tags(tags, 50)

        # Merge with existing tags
        existing = {t.key: t for t in user.tags}
        for nt in new_tags:
            existing[nt.key] = nt

        if len(existing) > 50:
            raise ValueError("User cannot have more than 50 tags")

        user.tags = list(existing.values())
        return {"user_name": user_name, "tags": [{"key": t.key, "value": t.value} for t in new_tags]}

    @tool
    def untag_user(self, user_name: str, tag_keys: list) -> dict:
        """Remove tags by their keys from a user.

        Args:
            user_name: Target user.
            tag_keys: List of tag keys to remove.

        Returns:
            A confirmatory dict.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")

        user.tags = [t for t in user.tags if t.key not in tag_keys]
        return {"user_name": user_name, "tag_keys": tag_keys, "status": "removed"}

    @tool
    def list_user_tags(self, user_name: str, max_items: int = 100,
                       marker: Optional[str] = None) -> dict:
        """Return all tags on a user, with pagination.

        Args:
            user_name: Target user.
            max_items: Max results per page.
            marker: Pagination marker.

        Returns:
            Dict with tags list, is_truncated, and marker.
        """
        user = _find_user(self.config.users, user_name)
        if not user:
            raise ValueError(f"NoSuchEntity: User {user_name} not found")

        max_items = max(1, min(1000, max_items))
        result = _paginate(user.tags, marker, max_items)

        return {
            "tags": [{"key": t.key, "value": t.value} for t in result["items"]],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"],
        }

    @tool
    def tag_role(self, role_name: str, tags: list) -> dict:
        """Add or overwrite tags on a role (max 50).

        Args:
            role_name: Target role.
            tags: List of key-value pairs.

        Returns:
            A confirmatory dict.
        """
        role = _find_role(self.config.roles, role_name)
        if not role:
            raise ValueError(f"NoSuchEntity: Role {role_name} not found")

        new_tags = self._validate_tags(tags, 50)
        existing = {t.key: t for t in role.tags}
        for nt in new_tags:
            existing[nt.key] = nt
        if len(existing) > 50:
            raise ValueError("Role cannot have more than 50 tags")
        role.tags = list(existing.values())
        return {"role_name": role_name, "tags": [{"key": t.key, "value": t.value} for t in new_tags]}

    @tool
    def untag_role(self, role_name: str, tag_keys: list) -> dict:
        """Remove tags from a role by their keys.

        Args:
            role_name: Target role.
            tag_keys: Tag keys to remove.

        Returns:
            A confirmatory dict.
        """
        role = _find_role(self.config.roles, role_name)
        if not role:
            raise ValueError(f"NoSuchEntity: Role {role_name} not found")
        role.tags = [t for t in role.tags if t.key not in tag_keys]
        return {"role_name": role_name, "tag_keys": tag_keys, "status": "removed"}

    @tool
    def list_role_tags(self, role_name: str, max_items: int = 100,
                       marker: Optional[str] = None) -> dict:
        """Return all tags on a role.

        Args:
            role_name: Target role.
            max_items: Max results per page.
            marker: Pagination marker.

        Returns:
            Dict with tags list, is_truncated, and marker.
        """
        role = _find_role(self.config.roles, role_name)
        if not role:
            raise ValueError(f"NoSuchEntity: Role {role_name} not found")
        max_items = max(1, min(1000, max_items))
        result = _paginate(role.tags, marker, max_items)
        return {
            "tags": [{"key": t.key, "value": t.value} for t in result["items"]],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"],
        }

    @tool
    def tag_policy(self, policy_arn: str, tags: list) -> dict:
        """Add or overwrite tags on a managed policy (max 50).

        Args:
            policy_arn: Target managed policy ARN.
            tags: List of key-value pairs.

        Returns:
            A confirmatory dict.
        """
        policy = _find_policy_by_arn(self.config.policies, policy_arn)
        if not policy:
            raise ValueError(f"NoSuchEntity: Policy {policy_arn} not found")

        new_tags = self._validate_tags(tags, 50)
        existing = {t.key: t for t in policy.tags}
        for nt in new_tags:
            existing[nt.key] = nt
        if len(existing) > 50:
            raise ValueError("Policy cannot have more than 50 tags")
        policy.tags = list(existing.values())
        return {"policy_arn": policy_arn, "tags": [{"key": t.key, "value": t.value} for t in new_tags]}

    @tool
    def untag_policy(self, policy_arn: str, tag_keys: list) -> dict:
        """Remove tags from a managed policy.

        Args:
            policy_arn: Target policy ARN.
            tag_keys: Tag keys to remove.

        Returns:
            A confirmatory dict.
        """
        policy = _find_policy_by_arn(self.config.policies, policy_arn)
        if not policy:
            raise ValueError(f"NoSuchEntity: Policy {policy_arn} not found")
        policy.tags = [t for t in policy.tags if t.key not in tag_keys]
        return {"policy_arn": policy_arn, "tag_keys": tag_keys, "status": "removed"}

    @tool
    def list_policy_tags(self, policy_arn: str, max_items: int = 100,
                         marker: Optional[str] = None) -> dict:
        """Return all tags on a managed policy.

        Args:
            policy_arn: Target policy ARN.
            max_items: Max results per page.
            marker: Pagination marker.

        Returns:
            Dict with tags list, is_truncated, and marker.
        """
        policy = _find_policy_by_arn(self.config.policies, policy_arn)
        if not policy:
            raise ValueError(f"NoSuchEntity: Policy {policy_arn} not found")
        max_items = max(1, min(1000, max_items))
        result = _paginate(policy.tags, marker, max_items)
        return {
            "tags": [{"key": t.key, "value": t.value} for t in result["items"]],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"],
        }

    # ------------------------------------------------------------------
    # Account Summary
    # ------------------------------------------------------------------

    @tool
    def get_account_summary(self) -> dict:
        """Return current usage counts and quota limits.

        Args:
            None

        Returns:
            Dict with summary fields.
        """
        active_users = [u for u in self.config.users.values() if not u.is_deleted]
        total_access_keys = len(self.config.access_keys)
        total_policies = len(self.config.policies)

        return {
            "users": len(active_users),
            "users_quota": 5000,
            "groups": len(self.config.groups),
            "groups_quota": 300,
            "roles": len(self.config.roles),
            "roles_quota": 1000,
            "policies": total_policies,
            "policies_quota": 1500,
            "policies_size_quota": 6144,
            "access_keys": total_access_keys,
            "access_keys_quota_per_user": 2,
            "groups_per_user_quota": 10,
            "policy_size_quota_per_user": 2048,
            "policy_size_quota_per_group": 5120,
            "policy_size_quota_per_role": 10240,
            "attached_policies_per_user_quota": 10,
            "attached_policies_per_group_quota": 10,
            "attached_policies_per_role_quota": 10,
            "versions_per_policy_quota": 5,
        }

    # ------------------------------------------------------------------
    # Context keys
    # ------------------------------------------------------------------

    @tool
    def get_context_keys_for_principal_policy(self, policy_source_arn: str,
                                               policy_input_list: Optional[list] = None) -> dict:
        """List all context keys referenced in the policies applied to a given principal.

        Args:
            policy_source_arn: ARN of the principal.
            policy_input_list: Optional additional policies to scan.

        Returns:
            Dict with context keys.
        """
        if policy_input_list is None:
            policy_input_list = []

        entity_info = self._get_entity_by_arn(policy_source_arn)
        if not entity_info:
            raise ValueError(f"NoSuchEntity: Principal {policy_source_arn} not found")

        entity_type, entity = entity_info

        # Collect all policies
        all_policies = self._collect_identity_policies(
            entity_type,
            entity.user_name if entity_type == "user"
            else entity.group_name if entity_type == "group"
            else entity.role_name
        )

        for i, doc in enumerate(policy_input_list):
            all_policies.append((f"extra_{i}", f"extra{i}", doc))

        # Scan for context keys in condition blocks
        context_keys = set()
        for source, pname, pdoc in all_policies:
            try:
                parsed = json.loads(pdoc)
            except (json.JSONDecodeError, TypeError):
                continue

            statements = parsed.get("Statement", [])
            if not isinstance(statements, list):
                statements = [statements]

            for stmt in statements:
                if not isinstance(stmt, dict):
                    continue
                condition = stmt.get("Condition")
                if not isinstance(condition, dict):
                    continue
                for condition_key, condition_value in condition.items():
                    if isinstance(condition_value, dict):
                        for context_key in condition_value.keys():
                            if context_key.startswith("aws:") or "." in context_key:
                                context_keys.add(context_key)

        return {
            "context_key_names": sorted(list(context_keys)),
        }


TOOL_CLASS = IAManager
