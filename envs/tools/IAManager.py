"""
IAManager — Simulated AWS Identity and Access Management (IAM) environment.

Manages Users, Groups, Roles, Policies, Access Keys, and provides a policy
evaluation engine that models explicit-deny-overrides-all, permissions boundaries,
SCP intersection, and condition matching.
"""

import copy
import json
import re
import string
from typing import Dict, List, Optional, Union, Any

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ACCOUNT_ID = "123456789012"
AWS_POLICIES = {
    "arn:aws:iam::aws:policy/AdministratorAccess": {
        "policy_name": "AdministratorAccess",
        "policy_document": json.dumps({
            "Version": "2012-10-17",
            "Statement": {
                "Effect": "Allow",
                "Action": "*",
                "Resource": "*"
            }
        })
    },
    "arn:aws:iam::aws:policy/PowerUserAccess": {
        "policy_name": "PowerUserAccess",
        "policy_document": json.dumps({
            "Version": "2012-10-17",
            "Statement": {
                "Effect": "Allow",
                "NotAction": ["iam:*", "organizations:*"],
                "Resource": "*"
            }
        })
    },
    "arn:aws:iam::aws:policy/ReadOnlyAccess": {
        "policy_name": "ReadOnlyAccess",
        "policy_document": json.dumps({
            "Version": "2012-10-17",
            "Statement": {
                "Effect": "Allow",
                "Action": ["*:Get*", "*:List*", "*:Describe*", "*:View*", "*:BatchGet*"],
                "Resource": "*"
            }
        })
    },
    "arn:aws:iam::aws:policy/AmazonS3FullAccess": {
        "policy_name": "AmazonS3FullAccess",
        "policy_document": json.dumps({
            "Version": "2012-10-17",
            "Statement": {
                "Effect": "Allow",
                "Action": "s3:*",
                "Resource": "*"
            }
        })
    },
    "arn:aws:iam::aws:policy/AmazonS3ReadOnlyAccess": {
        "policy_name": "AmazonS3ReadOnlyAccess",
        "policy_document": json.dumps({
            "Version": "2012-10-17",
            "Statement": {
                "Effect": "Allow",
                "Action": ["s3:GetObject", "s3:ListBucket", "s3:GetBucketLocation"],
                "Resource": "*"
            }
        })
    },
    "arn:aws:iam::aws:policy/AmazonEC2FullAccess": {
        "policy_name": "AmazonEC2FullAccess",
        "policy_document": json.dumps({
            "Version": "2012-10-17",
            "Statement": {
                "Effect": "Allow",
                "Action": "ec2:*",
                "Resource": "*"
            }
        })
    },
    "arn:aws:iam::aws:policy/AmazonEC2ReadOnlyAccess": {
        "policy_name": "AmazonEC2ReadOnlyAccess",
        "policy_document": json.dumps({
            "Version": "2012-10-17",
            "Statement": {
                "Effect": "Allow",
                "Action": ["ec2:Describe*", "ec2:Get*", "ec2:List*"],
                "Resource": "*"
            }
        })
    },
    "arn:aws:iam::aws:policy/IAMFullAccess": {
        "policy_name": "IAMFullAccess",
        "policy_document": json.dumps({
            "Version": "2012-10-17",
            "Statement": {
                "Effect": "Allow",
                "Action": "iam:*",
                "Resource": "*"
            }
        })
    },
    "arn:aws:iam::aws:policy/IAMReadOnlyAccess": {
        "policy_name": "IAMReadOnlyAccess",
        "policy_document": json.dumps({
            "Version": "2012-10-17",
            "Statement": {
                "Effect": "Allow",
                "Action": ["iam:Get*", "iam:List*"],
                "Resource": "*"
            }
        })
    },
    "arn:aws:iam::aws:policy/AmazonDynamoDBFullAccess": {
        "policy_name": "AmazonDynamoDBFullAccess",
        "policy_document": json.dumps({
            "Version": "2012-10-17",
            "Statement": {
                "Effect": "Allow",
                "Action": "dynamodb:*",
                "Resource": "*"
            }
        })
    },
    "arn:aws:iam::aws:policy/CloudWatchFullAccess": {
        "policy_name": "CloudWatchFullAccess",
        "policy_document": json.dumps({
            "Version": "2012-10-17",
            "Statement": {
                "Effect": "Allow",
                "Action": "cloudwatch:*",
                "Resource": "*"
            }
        })
    },
    "arn:aws:iam::aws:policy/AWSLambdaFullAccess": {
        "policy_name": "AWSLambdaFullAccess",
        "policy_document": json.dumps({
            "Version": "2012-10-17",
            "Statement": {
                "Effect": "Allow",
                "Action": "lambda:*",
                "Resource": "*"
            }
        })
    },
    "arn:aws:iam::aws:policy/job-function/Billing": {
        "policy_name": "Billing",
        "policy_document": json.dumps({
            "Version": "2012-10-17",
            "Statement": {
                "Effect": "Allow",
                "Action": ["aws-portal:*", "awsbillingconsole:*", "budgets:*", "cur:*", "pricing:*", "consolidatedbilling:*", "freetier:*", "tax:*", "invoicing:*", "payments:*"],
                "Resource": "*"
            }
        })
    },
    "arn:aws:iam::aws:policy/job-function/DatabaseAdministrator": {
        "policy_name": "DatabaseAdministrator",
        "policy_document": json.dumps({
            "Version": "2012-10-17",
            "Statement": {
                "Effect": "Allow",
                "Action": ["rds:*", "dynamodb:*", "elasticache:*", "redshift:*", "neptune-db:*", "docdb-elastic:*"],
                "Resource": "*"
            }
        })
    },
    "arn:aws:iam::aws:policy/job-function/NetworkAdministrator": {
        "policy_name": "NetworkAdministrator",
        "policy_document": json.dumps({
            "Version": "2012-10-17",
            "Statement": {
                "Effect": "Allow",
                "Action": ["ec2:*", "vpc:*", "directconnect:*", "route53:*", "cloudfront:*", "elasticloadbalancing:*"],
                "Resource": "*"
            }
        })
    },
    "arn:aws:iam::aws:policy/SecurityAudit": {
        "policy_name": "SecurityAudit",
        "policy_document": json.dumps({
            "Version": "2012-10-17",
            "Statement": {
                "Effect": "Allow",
                "Action": ["*:Get*", "*:List*", "*:Describe*", "iam:GenerateCredentialReport", "iam:GenerateServiceLastAccessedDetails"],
                "Resource": "*"
            }
        })
    },
    "arn:aws:iam::aws:policy/AWSSupportAccess": {
        "policy_name": "AWSSupportAccess",
        "policy_document": json.dumps({
            "Version": "2012-10-17",
            "Statement": {
                "Effect": "Allow",
                "Action": ["support:*", "cases:*", "trustedadvisor:*"],
                "Resource": "*"
            }
        })
    },
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_id(prefix: str, counter: int) -> str:
    """Deterministic ID generator using a counter."""
    return prefix + str(counter).rjust(16, "0")

def _make_arn(account: str, resource_type: str, path: str, name: str) -> str:
    """Build an IAM ARN."""
    path_clean = path if path.endswith("/") else path + "/"
    path_part = path_clean.lstrip("/")
    return f"arn:aws:iam::{account}:{resource_type}/{path_part}{name}"

def _effective_len(s: str) -> int:
    """Return the length of a string excluding whitespace chars."""
    return len(s) - sum(1 for c in s if c.isspace())

def _normalize_name(name: str) -> str:
    """Lowercase for case-insensitive comparisons."""
    return name.lower()

def _validate_name(name: str, max_len: int, field: str = "name") -> Optional[str]:
    """Validate an IAM resource name. Returns an error message or None."""
    if not name or len(name) > max_len:
        return f"InvalidInput: {field} must be 1-{max_len} characters"
    if not re.match(r'^[\w+=,.@-]+$', name):
        return f"InvalidInput: {field} must match [\\w+=,.@-]+"
    return None

def _validate_path(path: str) -> Optional[str]:
    """Validate an IAM path. Returns an error message or None."""
    if not path:
        return "InvalidInput: path cannot be empty"
    if len(path) > 512:
        return "InvalidInput: path must be at most 512 characters"
    if path == "/":
        return None
    if not path.startswith("/") or not path.endswith("/"):
        return "InvalidInput: path must start and end with '/'"
    if not re.match(r'^/([A-Za-z0-9.,+@=_-]+/)*$', path):
        return "InvalidInput: invalid path format"
    return None

def _validate_tags(tags: list) -> Optional[str]:
    """Validate tags list. Returns error or None."""
    if len(tags) > 50:
        return "LimitExceeded: tags cannot exceed 50"
    for t in tags:
        if not isinstance(t, dict):
            return "InvalidInput: each tag must be a dict with 'key' and 'value'"
        key = t.get("key", "")
        val = t.get("value", "")
        if not isinstance(key, str) or not (1 <= len(key) <= 128):
            return "InvalidInput: tag key must be 1-128 chars"
        if not isinstance(val, str) or len(val) > 256:
            return "InvalidInput: tag value must be 0-256 chars"
    return None

def _validate_policy_document(doc: str) -> Optional[str]:
    """Validate a JSON IAM policy document. Returns error or None."""
    try:
        parsed = json.loads(doc)
    except json.JSONDecodeError:
        return "MalformedPolicyDocument: invalid JSON"
    if not isinstance(parsed, dict):
        return "MalformedPolicyDocument: must be a JSON object"
    if parsed.get("Version") not in ("2012-10-17",):
        return "MalformedPolicyDocument: Version must be '2012-10-17'"
    statements = parsed.get("Statement")
    if statements is None:
        return "MalformedPolicyDocument: must contain Statement"
    stmts = statements if isinstance(statements, list) else [statements]
    for i, stmt in enumerate(stmts):
        if not isinstance(stmt, dict):
            return f"MalformedPolicyDocument: Statement[{i}] must be an object"
        if stmt.get("Effect") not in ("Allow", "Deny"):
            return f"MalformedPolicyDocument: Statement[{i}] must have Effect of 'Allow' or 'Deny'"
        if "Action" not in stmt and "NotAction" not in stmt:
            return f"MalformedPolicyDocument: Statement[{i}] must have Action or NotAction"
        if "Resource" not in stmt and "NotResource" not in stmt:
            return f"MalformedPolicyDocument: Statement[{i}] must have Resource or NotResource"
    return None

def _validate_has_principal(doc: str) -> Optional[str]:
    """Validate a trust policy has Principal element."""
    try:
        parsed = json.loads(doc)
    except json.JSONDecodeError:
        return "MalformedPolicyDocument: invalid JSON"
    statements = parsed.get("Statement")
    stmts = statements if isinstance(statements, list) else [statements]
    for i, stmt in enumerate(stmts):
        if "Principal" not in stmt and "NotPrincipal" not in stmt:
            return f"MalformedPolicyDocument: Statement[{i}] must have Principal or NotPrincipal for trust policy"
    return None


def _match_action(pattern: str, action: str) -> bool:
    """Check if an action matches a pattern (supports wildcard *)."""
    if pattern == "*":
        return True
    if "*" not in pattern:
        return action == pattern
    # Simple glob: service:Action* or service:*
    parts = pattern.split("*", 1)
    if action.startswith(parts[0]) and (len(parts) == 1 or action.endswith(parts[1]) or parts[1] == ""):
        return True
    # More general: split on *
    idx = 0
    for i, part in enumerate(pattern.split("*")):
        if part == "":
            continue
        if i == 0:
            if not action.startswith(part):
                return False
            idx = len(part)
        elif i == len(pattern.split("*")) - 1:
            if not action.endswith(part):
                return False
        else:
            found = action.find(part, idx)
            if found == -1:
                return False
            idx = found + len(part)
    return True


def _match_resource(pattern: str, resource: str) -> bool:
    """Check if a resource matches a pattern (supports wildcard *)."""
    return _match_action(pattern, resource)


def _evaluate_statement(stmt: dict, action: str, resource: str,
                        context_entries: Optional[Dict[str, List[str]]] = None) -> Optional[bool]:
    """
    Evaluate a single policy statement against an action/resource pair.
    Returns True if explicitly allowed, False if explicitly denied, None if no match.
    """
    effect = stmt.get("Effect")
    actions = stmt.get("Action", [])
    not_actions = stmt.get("NotAction", [])
    resources = stmt.get("Resource", [])
    not_resources = stmt.get("NotResource", [])

    # Normalize
    if isinstance(actions, str):
        actions = [actions]
    if isinstance(not_actions, str):
        not_actions = [not_actions] if not_actions else []
    if isinstance(resources, str):
        resources = [resources]
    if isinstance(not_resources, str):
        not_resources = [not_resources] if not_resources else []

    # Action matching
    action_matched = False
    if actions:
        for a in actions:
            if _match_action(a, action):
                action_matched = True
                break
    if not_actions:
        action_matched = True
        for na in not_actions:
            if _match_action(na, action):
                action_matched = False
                break

    if not action_matched:
        return None

    # Resource matching
    resource_matched = False
    if resources:
        for r in resources:
            if _match_resource(r, resource):
                resource_matched = True
                break
    if not_resources:
        resource_matched = True
        for nr in not_resources:
            if _match_resource(nr, resource):
                resource_matched = False
                break

    if not resource_matched:
        return None

    # Condition matching
    condition = stmt.get("Condition")
    if condition:
        if not _evaluate_conditions(condition, context_entries or {}):
            return None  # Condition not satisfied, statement doesn't apply

    if effect == "Allow":
        return True
    elif effect == "Deny":
        return False
    return None


def _evaluate_conditions(condition: dict, context_entries: Dict[str, List[str]]) -> bool:
    """
    Evaluate condition block. Returns True if conditions are satisfied.
    Context entries are matched case-sensitively.
    """
    for condition_operator, condition_block in condition.items():
        # condition_operator like "StringEquals", "BoolIfExists", etc.
        for key, value in condition_block.items():
            # value can be string or list
            if isinstance(value, str):
                values = [value]
            else:
                values = list(value)

            # Check if context has this key (case-sensitive)
            if key not in context_entries:
                return False  # Missing context value means condition not met

            context_values = context_entries[key]

            # Handle BoolIfExists specially
            if condition_operator.startswith("Bool") or condition_operator.startswith("BoolIfExists"):
                expected = values[0].lower() if isinstance(values[0], str) else str(values[0]).lower()
                actual = context_values[0].lower() if context_values else "false"
                if expected != actual:
                    return False
            elif condition_operator == "StringEquals":
                if not any(cv in values for cv in context_values):
                    return False
            elif condition_operator == "StringNotEquals":
                if any(cv in values for cv in context_values):
                    return False
            elif condition_operator == "StringLike":
                matched = False
                for cv in context_values:
                    for v in values:
                        if _match_action(v, cv):
                            matched = True
                            break
                if not matched:
                    return False
            elif condition_operator == "ArnEquals":
                if not any(cv in values for cv in context_values):
                    return False
            elif condition_operator == "ArnLike":
                matched = False
                for cv in context_values:
                    for v in values:
                        if _match_resource(v, cv):
                            matched = True
                            break
                if not matched:
                    return False
            elif condition_operator == "IpAddress":
                # Simplified IP check
                pass
            elif condition_operator == "NotIpAddress":
                pass
            else:
                # For unknown operators, we consider condition not satisfied (safe default)
                return False
    return True


def _get_context_keys_from_policy(policy_doc: str) -> List[str]:
    """Extract context key names from a policy document."""
    keys = []
    try:
        parsed = json.loads(policy_doc)
    except (json.JSONDecodeError, TypeError):
        return []
    statements = parsed.get("Statement", [])
    if isinstance(statements, dict):
        statements = [statements]
    for stmt in statements:
        condition = stmt.get("Condition", {})
        for operator, block in condition.items():
            for key in block.keys():
                if key not in keys:
                    keys.append(key)
    return keys


# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------

class Tag(BaseModel):
    """A key-value tag."""
    key: str = Field(..., description="Tag key, 1-128 chars")
    value: str = Field(..., description="Tag value, 0-256 chars")


class BoundaryRef(BaseModel):
    """Reference to a permissions boundary policy."""
    policy_arn: str = Field(..., description="ARN of the policy")
    policy_name: str = Field(..., description="Name of the policy")


class User(BaseModel):
    """Represents a person or application identity."""
    user_id: str = Field(..., description="Stable unique identifier, prefix AIDA + 16+ alphanumeric")
    user_name: str = Field(..., description="Friendly name, 1-64 chars")
    path: str = Field(default="/", description="Hierarchical path")
    arn: str = Field(..., description="Amazon Resource Name")
    create_date: str = Field(..., description="ISO 8601 creation timestamp")
    password_last_used: Optional[str] = Field(default=None, description="Last console sign-in")
    permissions_boundary: Optional[BoundaryRef] = Field(default=None, description="Permissions boundary reference")
    tags: List[Tag] = Field(default=[], description="Key-value metadata, max 50")
    is_deleted: bool = Field(default=False, description="Soft-delete flag")


class Group(BaseModel):
    """A collection of users with attached policies."""
    group_id: str = Field(..., description="Stable unique identifier, prefix AGPA + 16+ alphanumeric")
    group_name: str = Field(..., description="Friendly name, 1-128 chars")
    path: str = Field(default="/", description="Hierarchical path")
    arn: str = Field(..., description="Amazon Resource Name")
    create_date: str = Field(..., description="ISO 8601 creation timestamp")
    tags: List[Tag] = Field(default=[], description="Key-value metadata, max 50")


class Role(BaseModel):
    """An identity with permissions that can be assumed by trusted entities."""
    role_id: str = Field(..., description="Stable unique identifier, prefix AROA + 16+ alphanumeric")
    role_name: str = Field(..., description="Friendly name, 1-64 chars")
    path: str = Field(default="/", description="Hierarchical path")
    arn: str = Field(..., description="Amazon Resource Name")
    create_date: str = Field(..., description="ISO 8601 creation timestamp")
    assume_role_policy_document: str = Field(..., description="Trust policy JSON")
    description: str = Field(default="", description="Human-readable description, 0-1000 chars")
    max_session_duration: int = Field(default=3600, ge=3600, le=43200, description="Max session length in seconds")
    permissions_boundary: Optional[BoundaryRef] = Field(default=None, description="Permissions boundary reference")
    tags: List[Tag] = Field(default=[], description="Key-value metadata, max 50")


class PolicyVersion(BaseModel):
    """A versioned snapshot of a managed policy document."""
    version_id: str = Field(..., description="Version identifier, v1-v5")
    document: str = Field(..., description="Full JSON policy document")
    is_default_version: bool = Field(default=False, description="Whether this is the active default version")
    create_date: str = Field(..., description="ISO 8601 timestamp of version creation")


class ManagedPolicy(BaseModel):
    """A standalone, reusable policy document."""
    policy_id: str = Field(..., description="Stable unique identifier, prefix ANPA + 16+ alphanumeric")
    policy_name: str = Field(..., description="Friendly name, 1-128 chars")
    path: str = Field(default="/", description="Hierarchical path")
    arn: str = Field(..., description="Amazon Resource Name")
    description: str = Field(default="", description="Immutable description, 0-1000 chars")
    policy_document: str = Field(..., description="JSON policy document for the default version")
    default_version_id: str = Field(default="v1", description="Default version identifier")
    attachment_count: int = Field(default=0, ge=0, description="Number of entities this policy is attached to")
    permissions_boundary_usage_count: int = Field(default=0, ge=0, description="Number of entities using this as boundary")
    is_attachable: bool = Field(default=True, description="Whether policy can be attached")
    create_date: str = Field(..., description="ISO 8601 creation timestamp")
    update_date: str = Field(..., description="ISO 8601 last modification timestamp")
    tags: List[Tag] = Field(default=[], description="Key-value metadata, max 50")
    versions: List[PolicyVersion] = Field(default=[], description="Version history (max 5)")


class AccessKey(BaseModel):
    """Long-term credentials for programmatic API access."""
    access_key_id: str = Field(..., description="Auto-generated identifier, prefix AKIA")
    secret_access_key: str = Field(..., description="Secret key, returned only on creation")
    user_name: str = Field(..., description="User this key belongs to")
    status: str = Field(default="Active", pattern=r"^(Active|Inactive)$", description="Active or Inactive")
    create_date: str = Field(..., description="ISO 8601 creation timestamp")


class InlinePolicy(BaseModel):
    """A policy embedded directly in a single user, group, or role."""
    policy_name: str = Field(..., description="Name of the inline policy, 1-128 chars")
    parent_type: str = Field(..., pattern=r"^(user|group|role)$", description="Type of parent entity")
    parent_name: str = Field(..., description="Name of the parent entity")
    policy_document: str = Field(..., description="JSON policy document")


class MatchedStatement(BaseModel):
    """A matched policy statement in simulation results."""
    source_policy_id: str = Field(default="", description="ID of the source policy")
    source_policy_type: str = Field(default="", description="Type of source policy")
    start_position: int = Field(default=0, description="Start position in document")
    end_position: int = Field(default=0, description="End position in document")


class PermissionsBoundaryDecision(BaseModel):
    """Permissions boundary effect in simulation."""
    allowed_by_permissions_boundary: bool = Field(default=False, description="Whether the boundary allows the action")


class OrganizationsDecision(BaseModel):
    """SCP effect in simulation."""
    allowed_by_organizations: bool = Field(default=True, description="Whether SCPs allow the action")


class SimulationResult(BaseModel):
    """The outcome of a policy simulation for a single action+resource pair."""
    eval_action_name: str = Field(..., description="API operation tested")
    eval_resource_name: str = Field(..., description="ARN of the resource")
    eval_decision: str = Field(..., pattern=r"^(allowed|explicitDeny|implicitDeny)$",
                                description="Final authorization decision")
    eval_decision_details: dict = Field(default={}, description="Per-policy-type decision breakdown")
    matched_statements: List[dict] = Field(default=[], description="Which policy statements matched")
    missing_context_values: List[str] = Field(default=[], description="Condition keys required but not supplied")
    permissions_boundary_decision: dict = Field(default={}, description="Effect of permissions boundary")
    organizations_decision: dict = Field(default={}, description="Effect of SCPs")
    resource_specific_results: List[dict] = Field(default=[], description="Per-resource breakdown")


class ContextEntry(BaseModel):
    """A context entry for simulation condition evaluation."""
    context_key_name: str = Field(..., description="The context key name")
    context_key_values: List[str] = Field(..., description="Values for the context key")
    context_key_type: str = Field(default="string", description="Type of context key")


class IAMConfig(BaseModel):
    """Top-level configuration holding all state."""
    # Configuration
    account_id: str = Field(default=ACCOUNT_ID, description="AWS account ID for this environment")
    current_time: str = Field(default="2024-06-15T12:00:00Z", description="Current time as ISO 8601 string")
    counter: int = Field(default=0, description="Monotonically increasing counter for deterministic ID generation")

    # Entities
    users: Dict[str, User] = Field(default={}, description="Users keyed by normalized user_name")
    groups: Dict[str, Group] = Field(default={}, description="Groups keyed by normalized group_name")
    roles: Dict[str, Role] = Field(default={}, description="Roles keyed by normalized role_name")
    policies: Dict[str, ManagedPolicy] = Field(default={}, description="Managed policies keyed by policy ARN")
    access_keys: Dict[str, List[AccessKey]] = Field(default={}, description="Access keys keyed by normalized user_name")
    inline_policies: List[InlinePolicy] = Field(default=[], description="All inline policies")

    # Group memberships: normalized user_name -> List[normalized group_name]
    group_memberships: Dict[str, List[str]] = Field(default={}, description="User membership in groups")
    # Group members reverse: normalized group_name -> List[normalized user_name]
    group_members: Dict[str, List[str]] = Field(default={}, description="Users in each group")

    # Attached managed policies: entity key -> List[policy_arn]
    user_attached_policies: Dict[str, List[str]] = Field(default={}, description="Policies attached to users")
    group_attached_policies: Dict[str, List[str]] = Field(default={}, description="Policies attached to groups")
    role_attached_policies: Dict[str, List[str]] = Field(default={}, description="Policies attached to roles")

    # AWS managed policies (read-only)
    aws_policies: Dict[str, ManagedPolicy] = Field(default={}, description="Pre-configured AWS managed policies")


DATABASE_SCHEMA = [
    Tag, BoundaryRef, User, Group, Role, ManagedPolicy, PolicyVersion,
    AccessKey, InlinePolicy, MatchedStatement, PermissionsBoundaryDecision,
    OrganizationsDecision, SimulationResult, ContextEntry, IAMConfig
]


# ===================================================================
# IAManager Environment
# ===================================================================

class IAManager:
    """Simulated AWS Identity and Access Management environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = IAMConfig(**config)
        # Initialize AWS managed policies if not already present
        if not self.config.aws_policies:
            self._init_aws_policies()

    def _init_aws_policies(self) -> None:
        """Populate the aws_policies dict with read-only AWS managed policies."""
        aws_polices_map = {}
        p_counter = 0
        for arn, data in AWS_POLICIES.items():
            p_counter += 1
            pol = ManagedPolicy(
                policy_id=_make_id("ANPA", p_counter + 1000000),
                policy_name=data["policy_name"],
                path="/",
                arn=arn,
                description=f"AWS managed policy: {data['policy_name']}",
                policy_document=data["policy_document"],
                default_version_id="v1",
                create_date="2024-01-01T00:00:00Z",
                update_date="2024-01-01T00:00:00Z",
                versions=[PolicyVersion(
                    version_id="v1",
                    document=data["policy_document"],
                    is_default_version=True,
                    create_date="2024-01-01T00:00:00Z"
                )]
            )
            aws_polices_map[arn] = pol
        self.config.aws_policies = aws_polices_map

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _next_counter(self) -> int:
        self.config.counter += 1
        return self.config.counter

    def _now(self) -> str:
        return self.config.current_time

    def _get_user(self, user_name: str) -> User:
        key = _normalize_name(user_name)
        user = self.config.users.get(key)
        if not user or user.is_deleted:
            raise LookupError(f"NoSuchEntity: user {user_name} not found")
        return user

    def _get_group(self, group_name: str) -> Group:
        key = _normalize_name(group_name)
        group = self.config.groups.get(key)
        if not group:
            raise LookupError(f"NoSuchEntity: group {group_name} not found")
        return group

    def _get_role(self, role_name: str) -> Role:
        key = _normalize_name(role_name)
        role = self.config.roles.get(key)
        if not role:
            raise LookupError(f"NoSuchEntity: role {role_name} not found")
        return role

    def _get_policy_by_arn(self, policy_arn: str) -> ManagedPolicy:
        if policy_arn in self.config.aws_policies:
            return self.config.aws_policies[policy_arn]
        policy = self.config.policies.get(policy_arn)
        if not policy:
            raise LookupError(f"NoSuchEntity: policy {policy_arn} not found")
        return policy

    def _get_policy_by_name(self, policy_name: str) -> Optional[ManagedPolicy]:
        """Find a customer-managed policy by name (case-insensitive)."""
        norm = _normalize_name(policy_name)
        for arn, pol in self.config.policies.items():
            if _normalize_name(pol.policy_name) == norm:
                return pol
        return None

    def _resolve_entity_from_arn(self, arn: str) -> tuple:
        """Resolve a policy_source_arn to (type, normalized_name, entity).
        Returns (entity_type, norm_name, entity_object).
        entity_type is 'user', 'group', 'role', or None.
        Raises LookupError if not found.
        """
        # ARN format: arn:aws:iam::<account>:<type>/<path><name>
        for entity_type in ("user", "group", "role"):
            pattern = rf"^arn:aws:iam::{self.config.account_id}:{entity_type}/.+$"
            if re.match(pattern, arn):
                # Extract name (last path segment)
                name = arn.split("/")[-1]
                norm = _normalize_name(name)
                if entity_type == "user":
                    user = self.config.users.get(norm)
                    if user and not user.is_deleted:
                        return ("user", norm, user)
                elif entity_type == "group":
                    group = self.config.groups.get(norm)
                    if group:
                        return ("group", norm, group)
                elif entity_type == "role":
                    role = self.config.roles.get(norm)
                    if role:
                        return ("role", norm, role)
        raise LookupError(f"NoSuchEntity: {arn} not found")

    def _get_identity_policies_for_user(self, user_name: str) -> List[dict]:
        """Get all identity-based policies for a user (direct + group)."""
        norm = _normalize_name(user_name)
        policies = []

        # Direct inline policies
        for ip in self.config.inline_policies:
            if ip.parent_type == "user" and _normalize_name(ip.parent_name) == norm:
                try:
                    policies.append(json.loads(ip.policy_document))
                except json.JSONDecodeError:
                    pass

        # Direct attached managed policies
        for arn in self.config.user_attached_policies.get(norm, []):
            try:
                pol = self._get_policy_by_arn(arn)
                policies.append(json.loads(pol.policy_document))
            except (LookupError, json.JSONDecodeError):
                pass

        # Group policies
        for gname in self.config.group_memberships.get(norm, []):
            # Group inline policies
            for ip in self.config.inline_policies:
                if ip.parent_type == "group" and _normalize_name(ip.parent_name) == gname:
                    try:
                        policies.append(json.loads(ip.policy_document))
                    except json.JSONDecodeError:
                        pass
            # Group attached managed policies
            for arn in self.config.group_attached_policies.get(gname, []):
                try:
                    pol = self._get_policy_by_arn(arn)
                    policies.append(json.loads(pol.policy_document))
                except (LookupError, json.JSONDecodeError):
                    pass

        return policies

    def _get_identity_policies_for_role(self, role_name: str) -> List[dict]:
        """Get all identity-based policies for a role."""
        norm = _normalize_name(role_name)
        policies = []

        # Inline policies
        for ip in self.config.inline_policies:
            if ip.parent_type == "role" and _normalize_name(ip.parent_name) == norm:
                try:
                    policies.append(json.loads(ip.policy_document))
                except json.JSONDecodeError:
                    pass

        # Attached managed policies
        for arn in self.config.role_attached_policies.get(norm, []):
            try:
                pol = self._get_policy_by_arn(arn)
                policies.append(json.loads(pol.policy_document))
            except (LookupError, json.JSONDecodeError):
                pass

        return policies

    def _get_identity_policies_for_group(self, group_name: str) -> List[dict]:
        """Get all identity-based policies for a group."""
        norm = _normalize_name(group_name)
        policies = []

        # Inline policies
        for ip in self.config.inline_policies:
            if ip.parent_type == "group" and _normalize_name(ip.parent_name) == norm:
                try:
                    policies.append(json.loads(ip.policy_document))
                except json.JSONDecodeError:
                    pass

        # Attached managed policies
        for arn in self.config.group_attached_policies.get(norm, []):
            try:
                pol = self._get_policy_by_arn(arn)
                policies.append(json.loads(pol.policy_document))
            except (LookupError, json.JSONDecodeError):
                pass

        return policies

    def _get_permissions_boundary_policy(self, entity_type: str, norm_name: str) -> Optional[dict]:
        """Get the permissions boundary policy document for an entity, if set."""
        if entity_type == "user":
            user = self.config.users.get(norm_name)
            if user and user.permissions_boundary:
                try:
                    pol = self._get_policy_by_arn(user.permissions_boundary.policy_arn)
                    return json.loads(pol.policy_document)
                except (LookupError, json.JSONDecodeError):
                    pass
        elif entity_type == "role":
            role = self.config.roles.get(norm_name)
            if role and role.permissions_boundary:
                try:
                    pol = self._get_policy_by_arn(role.permissions_boundary.policy_arn)
                    return json.loads(pol.policy_document)
                except (LookupError, json.JSONDecodeError):
                    pass
        return None

    def _build_context_map(self, context_entries: Optional[List[dict]]) -> Dict[str, List[str]]:
        """Convert context entries list to a dict for evaluation."""
        result = {}
        if not context_entries:
            return result
        for entry in context_entries:
            key = entry.get("context_key_name", "")
            values = entry.get("context_key_values", [])
            result[key] = values
        return result

    def _evaluate_action(self, action: str, resource: str,
                         identity_policies: List[dict],
                         resource_policy: Optional[dict] = None,
                         permissions_boundary_policy: Optional[dict] = None,
                         session_policies: Optional[List[dict]] = None,
                         scp_policies: Optional[List[dict]] = None,
                         context_map: Optional[Dict[str, List[str]]] = None) -> SimulationResult:
        """
        Core evaluation logic for a single action+resource pair.
        Returns a SimulationResult.
        """
        ctx = context_map or {}
        missing_ctx = set()

        # Collect all context keys referenced
        for pol in identity_policies:
            for k in _get_context_keys_from_policy(json.dumps(pol)):
                if k not in ctx:
                    missing_ctx.add(k)

        # Step 1: Check any explicit Deny across ALL policies
        # (This implements R1 — The Trump Card Rule)
        all_policies_to_check = list(identity_policies)
        if resource_policy:
            all_policies_to_check.append(resource_policy)
        if permissions_boundary_policy:
            all_policies_to_check.append(permissions_boundary_policy)
        if session_policies:
            all_policies_to_check.extend(session_policies)
        if scp_policies:
            all_policies_to_check.extend(scp_policies)

        explicit_deny = False
        identity_allow = False
        resource_allow = False
        boundary_allow = True  # Default is allowed (no boundary means no restriction)
        scp_allow = True       # Default is allowed (no SCP means no restriction)
        session_allow = True   # If no session policies, no restriction

        matched_statements = []
        decision_details = {}

        for pol_idx, pol in enumerate(all_policies_to_check):
            stmts = pol.get("Statement", [])
            if isinstance(stmts, dict):
                stmts = [stmts]
            for stmt_idx, stmt in enumerate(stmts):
                result = _evaluate_statement(stmt, action, resource, ctx)
                if result is False:  # Explicit Deny
                    explicit_deny = True
                    matched_statements.append({
                        "source_policy_id": f"policy_{pol_idx}",
                        "source_policy_type": "identity-based",
                        "start_position": 0,
                        "end_position": 0
                    })
                elif result is True:  # Explicit Allow
                    matched_statements.append({
                        "source_policy_id": f"policy_{pol_idx}",
                        "source_policy_type": "identity-based",
                        "start_position": 0,
                        "end_position": 0
                    })

        # Determine which types of policies allow/deny
        # Identity allow
        for pol in identity_policies:
            stmts = pol.get("Statement", [])
            if isinstance(stmts, dict):
                stmts = [stmts]
            for stmt in stmts:
                r = _evaluate_statement(stmt, action, resource, ctx)
                if r is True:
                    identity_allow = True
                if r is False:
                    explicit_deny = True

        # Resource-based allow
        if resource_policy:
            stmts = resource_policy.get("Statement", [])
            if isinstance(stmts, dict):
                stmts = [stmts]
            for stmt in stmts:
                r = _evaluate_statement(stmt, action, resource, ctx)
                if r is True:
                    resource_allow = True
                if r is False:
                    explicit_deny = True

        # Permissions boundary allow (R2 — Permissions Boundary as Ceiling)
        if permissions_boundary_policy:
            boundary_allow = False
            stmts = permissions_boundary_policy.get("Statement", [])
            if isinstance(stmts, dict):
                stmts = [stmts]
            for stmt in stmts:
                r = _evaluate_statement(stmt, action, resource, ctx)
                if r is True:
                    boundary_allow = True
                if r is False:
                    explicit_deny = True

        # SCP allow (R3 — SCP as Organization Guardrail)
        if scp_policies:
            for scp in scp_policies:
                stmts = scp.get("Statement", [])
                if isinstance(stmts, dict):
                    stmts = [stmts]
                scp_allowed_here = False
                for stmt in stmts:
                    r = _evaluate_statement(stmt, action, resource, ctx)
                    if r is True:
                        scp_allowed_here = True
                    if r is False:
                        explicit_deny = True
                        scp_allowed_here = False
                if not scp_allowed_here:
                    scp_allow = False

        # Session policies (intersection)
        if session_policies:
            session_allow = False
            for sp in session_policies:
                stmts = sp.get("Statement", [])
                if isinstance(stmts, dict):
                    stmts = [stmts]
                for stmt in stmts:
                    r = _evaluate_statement(stmt, action, resource, ctx)
                    if r is True:
                        session_allow = True
                    if r is False:
                        explicit_deny = True
                        session_allow = False

        # Step 2: Determine decision
        # R1: Explicit deny overrides all
        if explicit_deny:
            decision = "explicitDeny"
        else:
            # Check if identity allows (or resource allows for resource-based)
            # For identity-based: need identity allow + boundary allow + scp allow + session allow
            # Resource-based can allow directly (but boundary/SCP/session still apply)
            if identity_allow and boundary_allow and scp_allow and session_allow:
                decision = "allowed"
            elif resource_allow and boundary_allow and scp_allow and session_allow:
                decision = "allowed"
            else:
                decision = "implicitDeny"

        # Build decision details
        if decision == "explicitDeny":
            decision_details["explicitDeny"] = "found"
        else:
            decision_details["identityBased"] = "allowed" if identity_allow else "implicitDeny"
            decision_details["resourceBased"] = "allowed" if resource_allow else "implicitDeny"

        pb_decision = PermissionsBoundaryDecision(
            allowed_by_permissions_boundary=boundary_allow
        )
        org_decision = OrganizationsDecision(
            allowed_by_organizations=scp_allow
        )

        return SimulationResult(
            eval_action_name=action,
            eval_resource_name=resource,
            eval_decision=decision,
            eval_decision_details=decision_details,
            matched_statements=matched_statements,
            missing_context_values=sorted(list(missing_ctx)),
            permissions_boundary_decision=pb_decision.model_dump(),
            organizations_decision=org_decision.model_dump(),
            resource_specific_results=[]
        )

    def _paginate(self, items: list, max_items: int, marker: Optional[str]) -> dict:
        """Apply pagination to a list of items."""
        if marker is not None:
            try:
                start = int(marker)
            except (ValueError, TypeError):
                start = 0
        else:
            start = 0
        end = start + max_items
        page = items[start:end]
        is_truncated = end < len(items)
        next_marker = str(end) if is_truncated else None
        return {"items": page, "is_truncated": is_truncated, "marker": next_marker}

    # ==================================================================
    # User Management
    # ==================================================================

    @tool
    def create_user(self, user_name: str, path: str = "/", tags: Optional[list] = None,
                    permissions_boundary: Optional[str] = None) -> dict:
        """Creates a new IAM User.

        Args:
            user_name: Friendly name, 1-64 chars, pattern [\\w+=,.@-]+.
            path: Hierarchical path, must start and end with '/', default '/'.
            tags: List of {'key','value'} pairs, max 50.
            permissions_boundary: ARN of an existing ManagedPolicy to use as permissions boundary.

        Returns:
            The created User object as a dictionary.

        Raises:
            EntityAlreadyExists (409): if user_name already exists (case-insensitive).
            InvalidInput (400): if name format or path is invalid.
            NoSuchEntity (404): if permissions_boundary policy not found.
            LimitExceeded (409): if quota exceeded.
        """
        # Validate name
        name_err = _validate_name(user_name, 64, "user_name")
        if name_err:
            return {"error": name_err, "code": 400}

        # Case-insensitive uniqueness
        norm = _normalize_name(user_name)
        existing = self.config.users.get(norm)
        if existing and not existing.is_deleted:
            return {"error": f"EntityAlreadyExists: user {user_name} already exists", "code": 409}

        # Validate path
        path_err = _validate_path(path)
        if path_err:
            return {"error": path_err, "code": 400}

        # Validate tags
        tags_list = tags or []
        tag_err = _validate_tags(tags_list)
        if tag_err:
            return {"error": tag_err, "code": 400}

        # Check permissions_boundary
        boundary_ref = None
        if permissions_boundary:
            try:
                bp = self._get_policy_by_arn(permissions_boundary)
                boundary_ref = BoundaryRef(policy_arn=permissions_boundary, policy_name=bp.policy_name)
            except LookupError:
                return {"error": f"NoSuchEntity: policy {permissions_boundary} not found", "code": 404}

        # Build user
        c = self._next_counter()
        uid = _make_id("AIDA", c)
        arn = _make_arn(self.config.account_id, "user", path, user_name)
        now = self._now()

        tag_models = [Tag(key=t["key"], value=t["value"]) for t in tags_list]

        user = User(
            user_id=uid,
            user_name=user_name,
            path=path,
            arn=arn,
            create_date=now,
            tags=tag_models,
            permissions_boundary=boundary_ref
        )

        self.config.users[norm] = user
        self.config.group_memberships[norm] = self.config.group_memberships.get(norm, [])
        self.config.user_attached_policies[norm] = self.config.user_attached_policies.get(norm, [])

        # Increment permissions_boundary_usage_count
        if boundary_ref:
            try:
                bp = self._get_policy_by_arn(permissions_boundary)
                bp.permissions_boundary_usage_count += 1
            except LookupError:
                pass

        return user.model_dump()

    @tool
    def get_user(self, user_name: str) -> dict:
        """Retrieves a User by user_name.

        Args:
            user_name: Name of the user to retrieve.

        Returns:
            The User object as a dictionary.
        """
        try:
            user = self._get_user(user_name)
            return user.model_dump()
        except LookupError as e:
            return {"error": str(e), "code": 404}

    @tool
    def update_user(self, user_name: str, new_user_name: Optional[str] = None,
                    new_path: Optional[str] = None) -> dict:
        """Updates mutable fields of a User.

        Args:
            user_name: Current name of the user.
            new_user_name: New name, 1-64 chars.
            new_path: New path.

        Returns:
            Updated User object.
        """
        try:
            user = self._get_user(user_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        norm = _normalize_name(user_name)

        if new_user_name is not None:
            name_err = _validate_name(new_user_name, 64, "user_name")
            if name_err:
                return {"error": name_err, "code": 400}
            new_norm = _normalize_name(new_user_name)
            if new_norm != norm:
                existing = self.config.users.get(new_norm)
                if existing and not existing.is_deleted:
                    return {"error": f"EntityAlreadyExists: user {new_user_name} already exists", "code": 409}
                # Update key
                user.user_name = new_user_name
                user.arn = _make_arn(self.config.account_id, "user", user.path, new_user_name)
                del self.config.users[norm]
                self.config.users[new_norm] = user
                # Update group memberships key
                self.config.group_memberships[new_norm] = self.config.group_memberships.pop(norm, [])
                # Update access keys key
                if norm in self.config.access_keys:
                    self.config.access_keys[new_norm] = self.config.access_keys.pop(norm)
                # Update attached policies key
                if norm in self.config.user_attached_policies:
                    self.config.user_attached_policies[new_norm] = self.config.user_attached_policies.pop(norm)
                # Update inline policies
                for ip in self.config.inline_policies:
                    if ip.parent_type == "user" and _normalize_name(ip.parent_name) == norm:
                        ip.parent_name = new_user_name
                # Update group memberships (user names in groups)
                for gname in self.config.group_memberships.get(new_norm, []):
                    if gname in self.config.group_members:
                        members = self.config.group_members[gname]
                        for i, m in enumerate(members):
                            if m == norm:
                                members[i] = new_norm
                norm = new_norm

        if new_path is not None:
            path_err = _validate_path(new_path)
            if path_err:
                return {"error": path_err, "code": 400}
            user.path = new_path
            user.arn = _make_arn(self.config.account_id, "user", new_path, user.user_name)

        return user.model_dump()

    @tool
    def delete_user(self, user_name: str) -> dict:
        """Deletes a User.

        Precondition: user has no access keys, inline policies, group memberships,
        attached managed policies, or permissions boundary.

        Args:
            user_name: Name of the user to delete.

        Returns:
            Confirmation dict.
        """
        try:
            user = self._get_user(user_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        norm = _normalize_name(user_name)

        # Check dependencies (G6-G10)
        if self.config.access_keys.get(norm, []):
            return {"error": "DeleteConflict: user has active access keys", "code": 409}

        # Check inline policies
        for ip in self.config.inline_policies:
            if ip.parent_type == "user" and _normalize_name(ip.parent_name) == norm:
                return {"error": "DeleteConflict: user has inline policies", "code": 409}

        # Check group memberships
        if self.config.group_memberships.get(norm, []):
            return {"error": "DeleteConflict: user belongs to groups", "code": 409}

        # Check attached managed policies
        if self.config.user_attached_policies.get(norm, []):
            return {"error": "DeleteConflict: user has attached managed policies", "code": 409}

        # Check permissions boundary
        if user.permissions_boundary:
            # Decrement boundary usage
            try:
                bp = self._get_policy_by_arn(user.permissions_boundary.policy_arn)
                bp.permissions_boundary_usage_count = max(0, bp.permissions_boundary_usage_count - 1)
            except LookupError:
                pass
            return {"error": "DeleteConflict: user has a permissions boundary", "code": 409}

        user.is_deleted = True
        # Remove group memberships
        for gname in self.config.group_memberships.get(norm, []):
            if gname in self.config.group_members:
                self.config.group_members[gname] = [m for m in self.config.group_members[gname] if m != norm]
        self.config.group_memberships[norm] = []

        return {"deleted": True, "user_name": user_name}

    @tool
    def list_users(self, path_prefix: str = "/", max_items: int = 100,
                   marker: Optional[str] = None) -> dict:
        """Lists Users with optional path_prefix filter.

        Args:
            path_prefix: Filter users whose path starts with this prefix.
            max_items: Max items per page, 1-1000.
            marker: Pagination marker from previous response.

        Returns:
            Dict with 'users' list, 'is_truncated', and 'marker'.
        """
        users = [u for u in self.config.users.values()
                 if not u.is_deleted and u.path.startswith(path_prefix)]
        users_sorted = sorted(users, key=lambda u: u.user_name.lower())
        result = self._paginate(users_sorted, max_items, marker)
        return {
            "users": [u.model_dump() for u in result["items"]],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"]
        }

    # ==================================================================
    # Group Management
    # ==================================================================

    @tool
    def create_group(self, group_name: str, path: str = "/",
                     tags: Optional[list] = None) -> dict:
        """Creates a new IAM Group.

        Args:
            group_name: Friendly name, 1-128 chars.
            path: Hierarchical path, default '/'.
            tags: List of {'key','value'} pairs, max 50.

        Returns:
            The created Group object.
        """
        name_err = _validate_name(group_name, 128, "group_name")
        if name_err:
            return {"error": name_err, "code": 400}

        norm = _normalize_name(group_name)
        if norm in self.config.groups:
            return {"error": f"EntityAlreadyExists: group {group_name} already exists", "code": 409}

        path_err = _validate_path(path)
        if path_err:
            return {"error": path_err, "code": 400}

        tags_list = tags or []
        tag_err = _validate_tags(tags_list)
        if tag_err:
            return {"error": tag_err, "code": 400}

        # Check quota
        if len(self.config.groups) >= 300:
            return {"error": "LimitExceeded: group quota (300) exceeded", "code": 409}

        c = self._next_counter()
        gid = _make_id("AGPA", c)
        arn = _make_arn(self.config.account_id, "group", path, group_name)
        now = self._now()

        tag_models = [Tag(key=t["key"], value=t["value"]) for t in tags_list]

        group = Group(
            group_id=gid,
            group_name=group_name,
            path=path,
            arn=arn,
            create_date=now,
            tags=tag_models
        )

        self.config.groups[norm] = group
        self.config.group_members[norm] = []
        self.config.group_attached_policies[norm] = []

        return group.model_dump()

    @tool
    def get_group(self, group_name: str) -> dict:
        """Retrieves a Group by group_name, including member users.

        Args:
            group_name: Name of the group.

        Returns:
            Dict with Group object and member users list.
        """
        try:
            group = self._get_group(group_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        norm = _normalize_name(group_name)
        members = []
        for mname in self.config.group_members.get(norm, []):
            user = self.config.users.get(mname)
            if user and not user.is_deleted:
                members.append(user.model_dump())

        return {
            "group": group.model_dump(),
            "users": members
        }

    @tool
    def update_group(self, group_name: str, new_group_name: Optional[str] = None,
                     new_path: Optional[str] = None) -> dict:
        """Updates mutable fields of a Group.

        Args:
            group_name: Current name of the group.
            new_group_name: New name, 1-128 chars.
            new_path: New path.

        Returns:
            Updated Group object.
        """
        try:
            group = self._get_group(group_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        norm = _normalize_name(group_name)

        if new_group_name is not None:
            name_err = _validate_name(new_group_name, 128, "group_name")
            if name_err:
                return {"error": name_err, "code": 400}
            new_norm = _normalize_name(new_group_name)
            if new_norm != norm:
                if new_norm in self.config.groups:
                    return {"error": f"EntityAlreadyExists: group {new_group_name} already exists", "code": 409}
                group.group_name = new_group_name
                group.arn = _make_arn(self.config.account_id, "group", group.path, new_group_name)
                del self.config.groups[norm]
                self.config.groups[new_norm] = group
                # Update members key
                self.config.group_members[new_norm] = self.config.group_members.pop(norm, [])
                self.config.group_attached_policies[new_norm] = self.config.group_attached_policies.pop(norm, [])
                # Update user group memberships
                for uname, groups in self.config.group_memberships.items():
                    if norm in groups:
                        groups[groups.index(norm)] = new_norm
                # Update inline policies
                for ip in self.config.inline_policies:
                    if ip.parent_type == "group" and _normalize_name(ip.parent_name) == norm:
                        ip.parent_name = new_group_name
                norm = new_norm

        if new_path is not None:
            path_err = _validate_path(new_path)
            if path_err:
                return {"error": path_err, "code": 400}
            group.path = new_path
            group.arn = _make_arn(self.config.account_id, "group", new_path, group.group_name)

        return group.model_dump()

    @tool
    def delete_group(self, group_name: str) -> dict:
        """Deletes a Group.

        Precondition: group has no members and no inline policies.

        Args:
            group_name: Name of the group to delete.

        Returns:
            Confirmation dict.
        """
        try:
            group = self._get_group(group_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        norm = _normalize_name(group_name)

        # Check members
        if self.config.group_members.get(norm, []):
            return {"error": "DeleteConflict: group has members", "code": 409}

        # Check inline policies
        for ip in self.config.inline_policies:
            if ip.parent_type == "group" and _normalize_name(ip.parent_name) == norm:
                return {"error": "DeleteConflict: group has inline policies", "code": 409}

        # Detach managed policies
        for arn in list(self.config.group_attached_policies.get(norm, [])):
            try:
                pol = self._get_policy_by_arn(arn)
                pol.attachment_count = max(0, pol.attachment_count - 1)
            except LookupError:
                pass
        del self.config.groups[norm]
        if norm in self.config.group_members:
            del self.config.group_members[norm]
        if norm in self.config.group_attached_policies:
            del self.config.group_attached_policies[norm]

        return {"deleted": True, "group_name": group_name}

    @tool
    def list_groups(self, path_prefix: str = "/", max_items: int = 100,
                    marker: Optional[str] = None) -> dict:
        """Lists Groups with optional path_prefix filter.

        Args:
            path_prefix: Filter groups whose path starts with this prefix.
            max_items: Max items per page.
            marker: Pagination marker.

        Returns:
            Dict with groups list, is_truncated, marker.
        """
        groups = [g for g in self.config.groups.values() if g.path.startswith(path_prefix)]
        groups_sorted = sorted(groups, key=lambda g: g.group_name.lower())
        result = self._paginate(groups_sorted, max_items, marker)
        return {
            "groups": [g.model_dump() for g in result["items"]],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"]
        }

    @tool
    def add_user_to_group(self, user_name: str, group_name: str) -> dict:
        """Adds an existing User to an existing Group.

        Args:
            user_name: Name of the user.
            group_name: Name of the group.

        Returns:
            Success dict.
        """
        try:
            user = self._get_user(user_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        try:
            group = self._get_group(group_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        unorm = _normalize_name(user_name)
        gnorm = _normalize_name(group_name)

        # Check if already member (G25)
        if gnorm in self.config.group_memberships.get(unorm, []):
            return {"error": f"EntityAlreadyExists: user {user_name} is already in group {group_name}", "code": 409}

        # Check user's group count (G16)
        if len(self.config.group_memberships.get(unorm, [])) >= 10:
            return {"error": "LimitExceeded: user already belongs to 10 groups", "code": 409}

        # Add membership
        if unorm not in self.config.group_memberships:
            self.config.group_memberships[unorm] = []
        self.config.group_memberships[unorm].append(gnorm)

        if gnorm not in self.config.group_members:
            self.config.group_members[gnorm] = []
        self.config.group_members[gnorm].append(unorm)

        return {"success": True, "user_name": user_name, "group_name": group_name}

    @tool
    def remove_user_from_group(self, user_name: str, group_name: str) -> dict:
        """Removes a User from a Group.

        Args:
            user_name: Name of the user.
            group_name: Name of the group.

        Returns:
            Success dict.
        """
        try:
            user = self._get_user(user_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        try:
            group = self._get_group(group_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        unorm = _normalize_name(user_name)
        gnorm = _normalize_name(group_name)

        if gnorm not in self.config.group_memberships.get(unorm, []):
            return {"error": f"NoSuchEntity: user {user_name} is not a member of group {group_name}", "code": 404}

        self.config.group_memberships[unorm].remove(gnorm)
        if gnorm in self.config.group_members:
            self.config.group_members[gnorm] = [m for m in self.config.group_members[gnorm] if m != unorm]

        return {"success": True, "user_name": user_name, "group_name": group_name}

    @tool
    def list_groups_for_user(self, user_name: str, max_items: int = 100,
                             marker: Optional[str] = None) -> dict:
        """Lists Groups that a User belongs to.

        Args:
            user_name: Name of the user.
            max_items: Max items per page.
            marker: Pagination marker.

        Returns:
            Dict with groups list.
        """
        try:
            user = self._get_user(user_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        unorm = _normalize_name(user_name)
        group_list = []
        for gname in self.config.group_memberships.get(unorm, []):
            group = self.config.groups.get(gname)
            if group:
                group_list.append(group)

        group_list_sorted = sorted(group_list, key=lambda g: g.group_name.lower())
        result = self._paginate(group_list_sorted, max_items, marker)
        return {
            "groups": [g.model_dump() for g in result["items"]],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"]
        }

    # ==================================================================
    # Role Management
    # ==================================================================

    @tool
    def create_role(self, role_name: str, assume_role_policy_document: str,
                    path: str = "/", description: str = "",
                    max_session_duration: int = 3600,
                    permissions_boundary: Optional[str] = None,
                    tags: Optional[list] = None) -> dict:
        """Creates a new IAM Role.

        Args:
            role_name: Friendly name, 1-64 chars.
            assume_role_policy_document: JSON trust policy with Principal element.
            path: Hierarchical path, default '/'.
            description: Description, 0-1000 chars.
            max_session_duration: Session length, 3600-43200 sec.
            permissions_boundary: ARN of a ManagedPolicy for boundary.
            tags: List of {'key','value'} pairs.

        Returns:
            The created Role object.
        """
        name_err = _validate_name(role_name, 64, "role_name")
        if name_err:
            return {"error": name_err, "code": 400}

        norm = _normalize_name(role_name)
        if norm in self.config.roles:
            return {"error": f"EntityAlreadyExists: role {role_name} already exists", "code": 409}

        path_err = _validate_path(path)
        if path_err:
            return {"error": path_err, "code": 400}

        if len(description) > 1000:
            return {"error": "InvalidInput: description must be 0-1000 chars", "code": 400}

        if max_session_duration < 3600 or max_session_duration > 43200:
            return {"error": "InvalidInput: max_session_duration must be 3600-43200", "code": 400}

        tags_list = tags or []
        tag_err = _validate_tags(tags_list)
        if tag_err:
            return {"error": tag_err, "code": 400}

        # Validate trust policy document
        doc_err = _validate_policy_document(assume_role_policy_document)
        if doc_err:
            return {"error": doc_err, "code": 400}

        # Check Principal element (G20)
        princ_err = _validate_has_principal(assume_role_policy_document)
        if princ_err:
            return {"error": princ_err, "code": 400}

        # Check quota
        if len(self.config.roles) >= 1000:
            return {"error": "LimitExceeded: role quota (1000) exceeded", "code": 409}

        # Check permissions_boundary
        boundary_ref = None
        if permissions_boundary:
            try:
                bp = self._get_policy_by_arn(permissions_boundary)
                boundary_ref = BoundaryRef(policy_arn=permissions_boundary, policy_name=bp.policy_name)
            except LookupError:
                return {"error": f"NoSuchEntity: policy {permissions_boundary} not found", "code": 404}

        c = self._next_counter()
        rid = _make_id("AROA", c)
        arn = _make_arn(self.config.account_id, "role", path, role_name)
        now = self._now()

        tag_models = [Tag(key=t["key"], value=t["value"]) for t in tags_list]

        role = Role(
            role_id=rid,
            role_name=role_name,
            path=path,
            arn=arn,
            create_date=now,
            assume_role_policy_document=assume_role_policy_document,
            description=description,
            max_session_duration=max_session_duration,
            permissions_boundary=boundary_ref,
            tags=tag_models
        )

        self.config.roles[norm] = role
        self.config.role_attached_policies[norm] = []

        if boundary_ref:
            try:
                bp = self._get_policy_by_arn(permissions_boundary)
                bp.permissions_boundary_usage_count += 1
            except LookupError:
                pass

        return role.model_dump()

    @tool
    def get_role(self, role_name: str) -> dict:
        """Retrieves a Role by role_name.

        Args:
            role_name: Name of the role.

        Returns:
            The Role object.
        """
        try:
            role = self._get_role(role_name)
            return role.model_dump()
        except LookupError as e:
            return {"error": str(e), "code": 404}

    @tool
    def update_role(self, role_name: str, description: Optional[str] = None,
                    max_session_duration: Optional[int] = None) -> dict:
        """Updates mutable fields of a Role.

        Args:
            role_name: Name of the role.
            description: New description, 0-1000 chars.
            max_session_duration: New session duration, 3600-43200.

        Returns:
            Updated Role object.
        """
        try:
            role = self._get_role(role_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        if description is not None:
            if len(description) > 1000:
                return {"error": "InvalidInput: description must be 0-1000 chars", "code": 400}
            role.description = description

        if max_session_duration is not None:
            if max_session_duration < 3600 or max_session_duration > 43200:
                return {"error": "InvalidInput: max_session_duration must be 3600-43200", "code": 400}
            role.max_session_duration = max_session_duration

        return role.model_dump()

    @tool
    def update_assume_role_policy(self, role_name: str, policy_document: str) -> dict:
        """Replaces the trust policy of a Role.

        Args:
            role_name: Name of the role.
            policy_document: New trust policy JSON.

        Returns:
            Success dict.
        """
        try:
            role = self._get_role(role_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        doc_err = _validate_policy_document(policy_document)
        if doc_err:
            return {"error": doc_err, "code": 400}

        princ_err = _validate_has_principal(policy_document)
        if princ_err:
            return {"error": princ_err, "code": 400}

        if len(policy_document) > 131072:
            return {"error": "LimitExceeded: policy document too large", "code": 409}

        role.assume_role_policy_document = policy_document
        return {"success": True, "role_name": role_name}

    @tool
    def delete_role(self, role_name: str) -> dict:
        """Deletes a Role.

        Precondition: role has no inline policies, attached managed policies,
        or permissions boundary.

        Args:
            role_name: Name of the role to delete.

        Returns:
            Confirmation dict.
        """
        try:
            role = self._get_role(role_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        norm = _normalize_name(role_name)

        # Check inline policies
        for ip in self.config.inline_policies:
            if ip.parent_type == "role" and _normalize_name(ip.parent_name) == norm:
                return {"error": "DeleteConflict: role has inline policies", "code": 409}

        # Check attached managed policies
        if self.config.role_attached_policies.get(norm, []):
            return {"error": "DeleteConflict: role has attached managed policies", "code": 409}

        # Check permissions boundary
        if role.permissions_boundary:
            try:
                bp = self._get_policy_by_arn(role.permissions_boundary.policy_arn)
                bp.permissions_boundary_usage_count = max(0, bp.permissions_boundary_usage_count - 1)
            except LookupError:
                pass
            return {"error": "DeleteConflict: role has a permissions boundary", "code": 409}

        del self.config.roles[norm]
        if norm in self.config.role_attached_policies:
            del self.config.role_attached_policies[norm]

        return {"deleted": True, "role_name": role_name}

    @tool
    def list_roles(self, path_prefix: str = "/", max_items: int = 100,
                   marker: Optional[str] = None) -> dict:
        """Lists Roles with optional path_prefix filter.

        Args:
            path_prefix: Filter roles whose path starts with this prefix.
            max_items: Max items per page.
            marker: Pagination marker.

        Returns:
            Dict with roles list, is_truncated, marker.
        """
        roles = [r for r in self.config.roles.values() if r.path.startswith(path_prefix)]
        roles_sorted = sorted(roles, key=lambda r: r.role_name.lower())
        result = self._paginate(roles_sorted, max_items, marker)
        return {
            "roles": [r.model_dump() for r in result["items"]],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"]
        }

    # ==================================================================
    # Managed Policy Management
    # ==================================================================

    @tool
    def create_policy(self, policy_name: str, policy_document: str,
                      path: str = "/", description: str = "",
                      tags: Optional[list] = None) -> dict:
        """Creates a new ManagedPolicy.

        Args:
            policy_name: Friendly name, 1-128 chars.
            policy_document: JSON policy document.
            path: Hierarchical path, default '/'.
            description: Immutable description, 0-1000 chars.
            tags: List of {'key','value'} pairs, max 50.

        Returns:
            The created ManagedPolicy object.
        """
        name_err = _validate_name(policy_name, 128, "policy_name")
        if name_err:
            return {"error": name_err, "code": 400}

        # Check case-insensitive uniqueness
        existing = self._get_policy_by_name(policy_name)
        if existing:
            return {"error": f"EntityAlreadyExists: policy {policy_name} already exists", "code": 409}

        path_err = _validate_path(path)
        if path_err:
            return {"error": path_err, "code": 400}

        if len(description) > 1000:
            return {"error": "InvalidInput: description must be 0-1000 chars", "code": 400}

        tags_list = tags or []
        tag_err = _validate_tags(tags_list)
        if tag_err:
            return {"error": tag_err, "code": 400}

        # Validate policy document
        doc_err = _validate_policy_document(policy_document)
        if doc_err:
            return {"error": doc_err, "code": 400}

        # Check effective length (G18)
        if _effective_len(policy_document) > 6144:
            return {"error": "MalformedPolicyDocument: effective size exceeds 6144 characters", "code": 400}

        # Check quota
        if len(self.config.policies) >= 1500:
            return {"error": "LimitExceeded: policy quota (1500) exceeded", "code": 409}

        c = self._next_counter()
        pid = _make_id("ANPA", c)
        arn = _make_arn(self.config.account_id, "policy", path, policy_name)
        now = self._now()

        tag_models = [Tag(key=t["key"], value=t["value"]) for t in tags_list]

        policy = ManagedPolicy(
            policy_id=pid,
            policy_name=policy_name,
            path=path,
            arn=arn,
            description=description,
            policy_document=policy_document,
            default_version_id="v1",
            create_date=now,
            update_date=now,
            tags=tag_models,
            versions=[PolicyVersion(
                version_id="v1",
                document=policy_document,
                is_default_version=True,
                create_date=now
            )]
        )

        self.config.policies[arn] = policy
        return policy.model_dump()

    @tool
    def get_policy(self, policy_arn: str) -> dict:
        """Retrieves a ManagedPolicy by policy_arn (without document).

        Args:
            policy_arn: ARN of the policy.

        Returns:
            ManagedPolicy object.
        """
        try:
            pol = self._get_policy_by_arn(policy_arn)
            d = pol.model_dump()
            d.pop("versions", None)
            return d
        except LookupError as e:
            return {"error": str(e), "code": 404}

    @tool
    def list_policies(self, scope: str = "All", only_attached: bool = False,
                      path_prefix: str = "/", max_items: int = 100,
                      marker: Optional[str] = None) -> dict:
        """Lists ManagedPolicies.

        Args:
            scope: 'All' (includes AWS managed) or 'Local' (customer only).
            only_attached: If true, only return attached policies.
            path_prefix: Filter by path prefix.
            max_items: Max items per page.
            marker: Pagination marker.

        Returns:
            Dict with policies list, is_truncated, marker.
        """
        policies = []

        if scope in ("All",):
            for arn, pol in self.config.aws_policies.items():
                if pol.path.startswith(path_prefix):
                    if not only_attached or pol.attachment_count > 0:
                        d = pol.model_dump()
                        d.pop("versions", None)
                        policies.append(d)

        for arn, pol in self.config.policies.items():
            if pol.path.startswith(path_prefix):
                if not only_attached or pol.attachment_count > 0:
                    d = pol.model_dump()
                    d.pop("versions", None)
                    policies.append(d)

        policies_sorted = sorted(policies, key=lambda p: (p["arn"],))
        result = self._paginate(policies_sorted, max_items, marker)
        return {
            "policies": result["items"],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"]
        }

    @tool
    def delete_policy(self, policy_arn: str) -> dict:
        """Deletes a ManagedPolicy.

        Precondition: attachment_count == 0, permissions_boundary_usage_count == 0,
        and only one version.

        Args:
            policy_arn: ARN of the policy to delete.

        Returns:
            Confirmation dict.
        """
        try:
            pol = self._get_policy_by_arn(policy_arn)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        # G13: Check attachments
        if pol.attachment_count > 0:
            return {"error": "DeleteConflict: policy has attachments", "code": 409}

        # G14: Check boundary usage
        if pol.permissions_boundary_usage_count > 0:
            return {"error": "DeleteConflict: policy is used as permissions boundary", "code": 409}

        # G15: Check version count
        if len(pol.versions) > 1:
            return {"error": "DeleteConflict: policy has more than one version", "code": 409}

        # Check if AWS managed
        if policy_arn in self.config.aws_policies:
            return {"error": "DeleteConflict: cannot delete AWS managed policy", "code": 409}

        del self.config.policies[policy_arn]
        return {"deleted": True, "policy_arn": policy_arn}

    @tool
    def create_policy_version(self, policy_arn: str, policy_document: str,
                              set_as_default: bool = False) -> dict:
        """Creates a new version of a ManagedPolicy.

        Args:
            policy_arn: ARN of the policy.
            policy_document: JSON policy document for the new version.
            set_as_default: Whether to make this the default version.

        Returns:
            The created PolicyVersion object.
        """
        try:
            pol = self._get_policy_by_arn(policy_arn)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        # Check if AWS managed
        if policy_arn in self.config.aws_policies:
            return {"error": "DeleteConflict: cannot modify AWS managed policy", "code": 409}

        # Validate document
        doc_err = _validate_policy_document(policy_document)
        if doc_err:
            return {"error": doc_err, "code": 400}

        if _effective_len(policy_document) > 6144:
            return {"error": "MalformedPolicyDocument: effective size exceeds 6144 characters", "code": 400}

        # G11: Check version limit
        if len(pol.versions) >= 5:
            return {"error": "LimitExceeded: policy already has 5 versions", "code": 409}

        # Generate version ID
        existing_ids = [v.version_id for v in pol.versions]
        vnum = 1
        while f"v{vnum}" in existing_ids:
            vnum += 1
        version_id = f"v{vnum}"

        now = self._now()
        version = PolicyVersion(
            version_id=version_id,
            document=policy_document,
            is_default_version=set_as_default,
            create_date=now
        )

        pol.versions.append(version)

        if set_as_default:
            # Unset old default
            for v in pol.versions:
                v.is_default_version = False
            version.is_default_version = True
            pol.default_version_id = version_id
            pol.policy_document = policy_document

        pol.update_date = now
        return version.model_dump()

    @tool
    def get_policy_version(self, policy_arn: str, version_id: str) -> dict:
        """Retrieves a specific PolicyVersion.

        Args:
            policy_arn: ARN of the policy.
            version_id: Version identifier (e.g., 'v1').

        Returns:
            The PolicyVersion object.
        """
        try:
            pol = self._get_policy_by_arn(policy_arn)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        for v in pol.versions:
            if v.version_id == version_id:
                return v.model_dump()

        return {"error": f"NoSuchEntity: version {version_id} not found for policy {policy_arn}", "code": 404}

    @tool
    def list_policy_versions(self, policy_arn: str, max_items: int = 100,
                             marker: Optional[str] = None) -> dict:
        """Lists all versions of a ManagedPolicy.

        Args:
            policy_arn: ARN of the policy.
            max_items: Max items per page.
            marker: Pagination marker.

        Returns:
            Dict with versions list, is_truncated, marker.
        """
        try:
            pol = self._get_policy_by_arn(policy_arn)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        versions_sorted = sorted(pol.versions, key=lambda v: v.version_id)
        result = self._paginate(versions_sorted, max_items, marker)
        return {
            "versions": [v.model_dump() for v in result["items"]],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"]
        }

    @tool
    def delete_policy_version(self, policy_arn: str, version_id: str) -> dict:
        """Deletes a non-default version of a ManagedPolicy.

        Args:
            policy_arn: ARN of the policy.
            version_id: Version to delete.

        Returns:
            Confirmation dict.
        """
        try:
            pol = self._get_policy_by_arn(policy_arn)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        if policy_arn in self.config.aws_policies:
            return {"error": "DeleteConflict: cannot modify AWS managed policy", "code": 409}

        found = None
        for v in pol.versions:
            if v.version_id == version_id:
                found = v
                break

        if not found:
            return {"error": f"NoSuchEntity: version {version_id} not found", "code": 404}

        # G12/G27: Can't delete default version
        if found.is_default_version:
            return {"error": "DeleteConflict: cannot delete the default version", "code": 409}

        pol.versions.remove(found)
        pol.update_date = self._now()
        return {"deleted": True, "policy_arn": policy_arn, "version_id": version_id}

    @tool
    def set_default_policy_version(self, policy_arn: str, version_id: str) -> dict:
        """Sets an existing version as the default version of a ManagedPolicy.

        Args:
            policy_arn: ARN of the policy.
            version_id: Version to set as default.

        Returns:
            Confirmation dict.
        """
        try:
            pol = self._get_policy_by_arn(policy_arn)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        if policy_arn in self.config.aws_policies:
            return {"error": "DeleteConflict: cannot modify AWS managed policy", "code": 409}

        found = None
        for v in pol.versions:
            if v.version_id == version_id:
                found = v
                break

        if not found:
            # G28
            return {"error": f"NoSuchEntity: version {version_id} not found", "code": 404}

        for v in pol.versions:
            v.is_default_version = False
        found.is_default_version = True
        pol.default_version_id = version_id
        pol.policy_document = found.document
        pol.update_date = self._now()

        return {"policy_arn": policy_arn, "default_version_id": version_id}

    # ==================================================================
    # Policy Attachment
    # ==================================================================

    @tool
    def attach_user_policy(self, user_name: str, policy_arn: str) -> dict:
        """Attaches a managed policy to a User.

        Args:
            user_name: Name of the user.
            policy_arn: ARN of the policy.

        Returns:
            Success dict.
        """
        try:
            user = self._get_user(user_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        try:
            pol = self._get_policy_by_arn(policy_arn)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        if not pol.is_attachable:
            return {"error": "InvalidInput: policy is not attachable", "code": 400}

        unorm = _normalize_name(user_name)

        # G2: Check quota (max 10 per user default)
        attached = self.config.user_attached_policies.get(unorm, [])
        if policy_arn in attached:
            return {"error": "EntityAlreadyExists: policy already attached", "code": 409}

        if len(attached) >= 10:
            return {"error": "LimitExceeded: user already has 10 attached policies", "code": 409}

        self.config.user_attached_policies.setdefault(unorm, []).append(policy_arn)
        pol.attachment_count += 1
        return {"success": True, "user_name": user_name, "policy_arn": policy_arn}

    @tool
    def detach_user_policy(self, user_name: str, policy_arn: str) -> dict:
        """Detaches a managed policy from a User.

        Args:
            user_name: Name of the user.
            policy_arn: ARN of the policy.

        Returns:
            Success dict.
        """
        try:
            user = self._get_user(user_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        unorm = _normalize_name(user_name)
        attached = self.config.user_attached_policies.get(unorm, [])

        # G26: Check if attached
        if policy_arn not in attached:
            return {"error": f"NoSuchEntity: policy {policy_arn} not attached to user {user_name}", "code": 404}

        attached.remove(policy_arn)
        try:
            pol = self._get_policy_by_arn(policy_arn)
            pol.attachment_count = max(0, pol.attachment_count - 1)
        except LookupError:
            pass

        return {"success": True, "user_name": user_name, "policy_arn": policy_arn}

    @tool
    def list_attached_user_policies(self, user_name: str, max_items: int = 100,
                                    marker: Optional[str] = None) -> dict:
        """Lists managed policies attached to a User.

        Args:
            user_name: Name of the user.
            max_items: Max items per page.
            marker: Pagination marker.

        Returns:
            Dict with attached_policies list.
        """
        try:
            user = self._get_user(user_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        unorm = _normalize_name(user_name)
        policies = []
        for arn in self.config.user_attached_policies.get(unorm, []):
            try:
                pol = self._get_policy_by_arn(arn)
                policies.append({"policy_arn": arn, "policy_name": pol.policy_name})
            except LookupError:
                pass

        result = self._paginate(policies, max_items, marker)
        return {
            "attached_policies": result["items"],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"]
        }

    @tool
    def attach_group_policy(self, group_name: str, policy_arn: str) -> dict:
        """Attaches a managed policy to a Group.

        Args:
            group_name: Name of the group.
            policy_arn: ARN of the policy.

        Returns:
            Success dict.
        """
        try:
            group = self._get_group(group_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        try:
            pol = self._get_policy_by_arn(policy_arn)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        if not pol.is_attachable:
            return {"error": "InvalidInput: policy is not attachable", "code": 400}

        gnorm = _normalize_name(group_name)
        attached = self.config.group_attached_policies.get(gnorm, [])

        if policy_arn in attached:
            return {"error": "EntityAlreadyExists: policy already attached", "code": 409}

        if len(attached) >= 10:
            return {"error": "LimitExceeded: group already has 10 attached policies", "code": 409}

        self.config.group_attached_policies.setdefault(gnorm, []).append(policy_arn)
        pol.attachment_count += 1
        return {"success": True, "group_name": group_name, "policy_arn": policy_arn}

    @tool
    def detach_group_policy(self, group_name: str, policy_arn: str) -> dict:
        """Detaches a managed policy from a Group.

        Args:
            group_name: Name of the group.
            policy_arn: ARN of the policy.

        Returns:
            Success dict.
        """
        try:
            group = self._get_group(group_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        gnorm = _normalize_name(group_name)
        attached = self.config.group_attached_policies.get(gnorm, [])

        if policy_arn not in attached:
            return {"error": f"NoSuchEntity: policy {policy_arn} not attached to group {group_name}", "code": 404}

        attached.remove(policy_arn)
        try:
            pol = self._get_policy_by_arn(policy_arn)
            pol.attachment_count = max(0, pol.attachment_count - 1)
        except LookupError:
            pass

        return {"success": True, "group_name": group_name, "policy_arn": policy_arn}

    @tool
    def list_attached_group_policies(self, group_name: str, max_items: int = 100,
                                     marker: Optional[str] = None) -> dict:
        """Lists managed policies attached to a Group.

        Args:
            group_name: Name of the group.
            max_items: Max items per page.
            marker: Pagination marker.

        Returns:
            Dict with attached_policies list.
        """
        try:
            group = self._get_group(group_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        gnorm = _normalize_name(group_name)
        policies = []
        for arn in self.config.group_attached_policies.get(gnorm, []):
            try:
                pol = self._get_policy_by_arn(arn)
                policies.append({"policy_arn": arn, "policy_name": pol.policy_name})
            except LookupError:
                pass

        result = self._paginate(policies, max_items, marker)
        return {
            "attached_policies": result["items"],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"]
        }

    @tool
    def attach_role_policy(self, role_name: str, policy_arn: str) -> dict:
        """Attaches a managed policy to a Role.

        Args:
            role_name: Name of the role.
            policy_arn: ARN of the policy.

        Returns:
            Success dict.
        """
        try:
            role = self._get_role(role_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        try:
            pol = self._get_policy_by_arn(policy_arn)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        if not pol.is_attachable:
            return {"error": "InvalidInput: policy is not attachable", "code": 400}

        rnorm = _normalize_name(role_name)
        attached = self.config.role_attached_policies.get(rnorm, [])

        if policy_arn in attached:
            return {"error": "EntityAlreadyExists: policy already attached", "code": 409}

        if len(attached) >= 10:
            return {"error": "LimitExceeded: role already has 10 attached policies", "code": 409}

        self.config.role_attached_policies.setdefault(rnorm, []).append(policy_arn)
        pol.attachment_count += 1
        return {"success": True, "role_name": role_name, "policy_arn": policy_arn}

    @tool
    def detach_role_policy(self, role_name: str, policy_arn: str) -> dict:
        """Detaches a managed policy from a Role.

        Args:
            role_name: Name of the role.
            policy_arn: ARN of the policy.

        Returns:
            Success dict.
        """
        try:
            role = self._get_role(role_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        rnorm = _normalize_name(role_name)
        attached = self.config.role_attached_policies.get(rnorm, [])

        if policy_arn not in attached:
            return {"error": f"NoSuchEntity: policy {policy_arn} not attached to role {role_name}", "code": 404}

        attached.remove(policy_arn)
        try:
            pol = self._get_policy_by_arn(policy_arn)
            pol.attachment_count = max(0, pol.attachment_count - 1)
        except LookupError:
            pass

        return {"success": True, "role_name": role_name, "policy_arn": policy_arn}

    @tool
    def list_attached_role_policies(self, role_name: str, max_items: int = 100,
                                    marker: Optional[str] = None) -> dict:
        """Lists managed policies attached to a Role.

        Args:
            role_name: Name of the role.
            max_items: Max items per page.
            marker: Pagination marker.

        Returns:
            Dict with attached_policies list.
        """
        try:
            role = self._get_role(role_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        rnorm = _normalize_name(role_name)
        policies = []
        for arn in self.config.role_attached_policies.get(rnorm, []):
            try:
                pol = self._get_policy_by_arn(arn)
                policies.append({"policy_arn": arn, "policy_name": pol.policy_name})
            except LookupError:
                pass

        result = self._paginate(policies, max_items, marker)
        return {
            "attached_policies": result["items"],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"]
        }

    # ==================================================================
    # Inline Policy Management
    # ==================================================================

    @tool
    def put_user_policy(self, user_name: str, policy_name: str, policy_document: str) -> dict:
        """Adds or updates an inline policy on a User.

        Args:
            user_name: Name of the user.
            policy_name: Name of the inline policy, 1-128 chars.
            policy_document: JSON policy document.

        Returns:
            Success dict.
        """
        try:
            user = self._get_user(user_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        name_err = _validate_name(policy_name, 128, "policy_name")
        if name_err:
            return {"error": name_err, "code": 400}

        doc_err = _validate_policy_document(policy_document)
        if doc_err:
            return {"error": doc_err, "code": 400}

        # G19: Check effective length
        if _effective_len(policy_document) > 2048:
            return {"error": "LimitExceeded: effective size exceeds 2048 characters for user inline policy", "code": 409}

        unorm = _normalize_name(user_name)

        # Remove existing if present
        self.config.inline_policies = [
            ip for ip in self.config.inline_policies
            if not (ip.parent_type == "user" and _normalize_name(ip.parent_name) == unorm
                    and ip.policy_name == policy_name)
        ]

        ip = InlinePolicy(
            policy_name=policy_name,
            parent_type="user",
            parent_name=user_name,
            policy_document=policy_document
        )
        self.config.inline_policies.append(ip)
        return {"success": True, "user_name": user_name, "policy_name": policy_name}

    @tool
    def get_user_policy(self, user_name: str, policy_name: str) -> dict:
        """Retrieves an inline policy from a User.

        Args:
            user_name: Name of the user.
            policy_name: Name of the inline policy.

        Returns:
            InlinePolicy object.
        """
        try:
            user = self._get_user(user_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        unorm = _normalize_name(user_name)
        for ip in self.config.inline_policies:
            if ip.parent_type == "user" and _normalize_name(ip.parent_name) == unorm and ip.policy_name == policy_name:
                return ip.model_dump()

        return {"error": f"NoSuchEntity: policy {policy_name} not found for user {user_name}", "code": 404}

    @tool
    def delete_user_policy(self, user_name: str, policy_name: str) -> dict:
        """Deletes an inline policy from a User.

        Args:
            user_name: Name of the user.
            policy_name: Name of the inline policy.

        Returns:
            Success dict.
        """
        try:
            user = self._get_user(user_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        unorm = _normalize_name(user_name)
        before = len([ip for ip in self.config.inline_policies
                      if ip.parent_type == "user" and _normalize_name(ip.parent_name) == unorm
                      and ip.policy_name == policy_name])
        self.config.inline_policies = [
            ip for ip in self.config.inline_policies
            if not (ip.parent_type == "user" and _normalize_name(ip.parent_name) == unorm
                    and ip.policy_name == policy_name)
        ]

        if before == 0:
            return {"error": f"NoSuchEntity: policy {policy_name} not found for user {user_name}", "code": 404}

        return {"success": True, "user_name": user_name, "policy_name": policy_name}

    @tool
    def list_user_policies(self, user_name: str, max_items: int = 100,
                           marker: Optional[str] = None) -> dict:
        """Lists names of inline policies on a User.

        Args:
            user_name: Name of the user.
            max_items: Max items per page.
            marker: Pagination marker.

        Returns:
            Dict with policy_names list.
        """
        try:
            user = self._get_user(user_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        unorm = _normalize_name(user_name)
        names = sorted([
            ip.policy_name for ip in self.config.inline_policies
            if ip.parent_type == "user" and _normalize_name(ip.parent_name) == unorm
        ])

        result = self._paginate(names, max_items, marker)
        return {
            "policy_names": result["items"],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"]
        }

    @tool
    def put_group_policy(self, group_name: str, policy_name: str, policy_document: str) -> dict:
        """Adds or updates an inline policy on a Group.

        Args:
            group_name: Name of the group.
            policy_name: Name of the inline policy, 1-128 chars.
            policy_document: JSON policy document.

        Returns:
            Success dict.
        """
        try:
            group = self._get_group(group_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        name_err = _validate_name(policy_name, 128, "policy_name")
        if name_err:
            return {"error": name_err, "code": 400}

        doc_err = _validate_policy_document(policy_document)
        if doc_err:
            return {"error": doc_err, "code": 400}

        if _effective_len(policy_document) > 5120:
            return {"error": "LimitExceeded: effective size exceeds 5120 characters for group inline policy", "code": 409}

        gnorm = _normalize_name(group_name)

        self.config.inline_policies = [
            ip for ip in self.config.inline_policies
            if not (ip.parent_type == "group" and _normalize_name(ip.parent_name) == gnorm
                    and ip.policy_name == policy_name)
        ]

        ip = InlinePolicy(
            policy_name=policy_name,
            parent_type="group",
            parent_name=group_name,
            policy_document=policy_document
        )
        self.config.inline_policies.append(ip)
        return {"success": True, "group_name": group_name, "policy_name": policy_name}

    @tool
    def get_group_policy(self, group_name: str, policy_name: str) -> dict:
        """Retrieves an inline policy from a Group.

        Args:
            group_name: Name of the group.
            policy_name: Name of the inline policy.

        Returns:
            InlinePolicy object.
        """
        try:
            group = self._get_group(group_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        gnorm = _normalize_name(group_name)
        for ip in self.config.inline_policies:
            if ip.parent_type == "group" and _normalize_name(ip.parent_name) == gnorm and ip.policy_name == policy_name:
                return ip.model_dump()

        return {"error": f"NoSuchEntity: policy {policy_name} not found for group {group_name}", "code": 404}

    @tool
    def delete_group_policy(self, group_name: str, policy_name: str) -> dict:
        """Deletes an inline policy from a Group.

        Args:
            group_name: Name of the group.
            policy_name: Name of the inline policy.

        Returns:
            Success dict.
        """
        try:
            group = self._get_group(group_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        gnorm = _normalize_name(group_name)
        before = len([ip for ip in self.config.inline_policies
                      if ip.parent_type == "group" and _normalize_name(ip.parent_name) == gnorm
                      and ip.policy_name == policy_name])
        self.config.inline_policies = [
            ip for ip in self.config.inline_policies
            if not (ip.parent_type == "group" and _normalize_name(ip.parent_name) == gnorm
                    and ip.policy_name == policy_name)
        ]

        if before == 0:
            return {"error": f"NoSuchEntity: policy {policy_name} not found for group {group_name}", "code": 404}

        return {"success": True, "group_name": group_name, "policy_name": policy_name}

    @tool
    def list_group_policies(self, group_name: str, max_items: int = 100,
                            marker: Optional[str] = None) -> dict:
        """Lists names of inline policies on a Group.

        Args:
            group_name: Name of the group.
            max_items: Max items per page.
            marker: Pagination marker.

        Returns:
            Dict with policy_names list.
        """
        try:
            group = self._get_group(group_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        gnorm = _normalize_name(group_name)
        names = sorted([
            ip.policy_name for ip in self.config.inline_policies
            if ip.parent_type == "group" and _normalize_name(ip.parent_name) == gnorm
        ])

        result = self._paginate(names, max_items, marker)
        return {
            "policy_names": result["items"],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"]
        }

    @tool
    def put_role_policy(self, role_name: str, policy_name: str, policy_document: str) -> dict:
        """Adds or updates an inline policy on a Role.

        Args:
            role_name: Name of the role.
            policy_name: Name of the inline policy, 1-128 chars.
            policy_document: JSON policy document.

        Returns:
            Success dict.
        """
        try:
            role = self._get_role(role_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        name_err = _validate_name(policy_name, 128, "policy_name")
        if name_err:
            return {"error": name_err, "code": 400}

        doc_err = _validate_policy_document(policy_document)
        if doc_err:
            return {"error": doc_err, "code": 400}

        if _effective_len(policy_document) > 10240:
            return {"error": "LimitExceeded: effective size exceeds 10240 characters for role inline policy", "code": 409}

        rnorm = _normalize_name(role_name)

        self.config.inline_policies = [
            ip for ip in self.config.inline_policies
            if not (ip.parent_type == "role" and _normalize_name(ip.parent_name) == rnorm
                    and ip.policy_name == policy_name)
        ]

        ip = InlinePolicy(
            policy_name=policy_name,
            parent_type="role",
            parent_name=role_name,
            policy_document=policy_document
        )
        self.config.inline_policies.append(ip)
        return {"success": True, "role_name": role_name, "policy_name": policy_name}

    @tool
    def get_role_policy(self, role_name: str, policy_name: str) -> dict:
        """Retrieves an inline policy from a Role.

        Args:
            role_name: Name of the role.
            policy_name: Name of the inline policy.

        Returns:
            InlinePolicy object.
        """
        try:
            role = self._get_role(role_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        rnorm = _normalize_name(role_name)
        for ip in self.config.inline_policies:
            if ip.parent_type == "role" and _normalize_name(ip.parent_name) == rnorm and ip.policy_name == policy_name:
                return ip.model_dump()

        return {"error": f"NoSuchEntity: policy {policy_name} not found for role {role_name}", "code": 404}

    @tool
    def delete_role_policy(self, role_name: str, policy_name: str) -> dict:
        """Deletes an inline policy from a Role.

        Args:
            role_name: Name of the role.
            policy_name: Name of the inline policy.

        Returns:
            Success dict.
        """
        try:
            role = self._get_role(role_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        rnorm = _normalize_name(role_name)
        before = len([ip for ip in self.config.inline_policies
                      if ip.parent_type == "role" and _normalize_name(ip.parent_name) == rnorm
                      and ip.policy_name == policy_name])
        self.config.inline_policies = [
            ip for ip in self.config.inline_policies
            if not (ip.parent_type == "role" and _normalize_name(ip.parent_name) == rnorm
                    and ip.policy_name == policy_name)
        ]

        if before == 0:
            return {"error": f"NoSuchEntity: policy {policy_name} not found for role {role_name}", "code": 404}

        return {"success": True, "role_name": role_name, "policy_name": policy_name}

    @tool
    def list_role_policies(self, role_name: str, max_items: int = 100,
                           marker: Optional[str] = None) -> dict:
        """Lists names of inline policies on a Role.

        Args:
            role_name: Name of the role.
            max_items: Max items per page.
            marker: Pagination marker.

        Returns:
            Dict with policy_names list.
        """
        try:
            role = self._get_role(role_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        rnorm = _normalize_name(role_name)
        names = sorted([
            ip.policy_name for ip in self.config.inline_policies
            if ip.parent_type == "role" and _normalize_name(ip.parent_name) == rnorm
        ])

        result = self._paginate(names, max_items, marker)
        return {
            "policy_names": result["items"],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"]
        }

    # ==================================================================
    # Access Key Management
    # ==================================================================

    @tool
    def create_access_key(self, user_name: str) -> dict:
        """Creates a new access key for a User.

        Args:
            user_name: Name of the user.

        Returns:
            AccessKey object (includes secret_access_key).
        """
        try:
            user = self._get_user(user_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        unorm = _normalize_name(user_name)
        keys = self.config.access_keys.get(unorm, [])

        # G24: Max 2 keys
        if len(keys) >= 2:
            return {"error": "LimitExceeded: user already has 2 access keys", "code": 409}

        c = self._next_counter()
        key_id = _make_id("AKIA", c)
        secret = _make_id("wJalrXUt", c)[:40] + "SecretKey"
        now = self._now()

        akey = AccessKey(
            access_key_id=key_id,
            secret_access_key=secret,
            user_name=user_name,
            status="Active",
            create_date=now
        )

        self.config.access_keys.setdefault(unorm, []).append(akey)
        return akey.model_dump()

    @tool
    def update_access_key(self, user_name: str, access_key_id: str, status: str) -> dict:
        """Updates the status of an access key.

        Args:
            user_name: Name of the user.
            access_key_id: ID of the access key.
            status: 'Active' or 'Inactive'.

        Returns:
            Success dict.
        """
        try:
            user = self._get_user(user_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        if status not in ("Active", "Inactive"):
            return {"error": "InvalidInput: status must be 'Active' or 'Inactive'", "code": 400}

        unorm = _normalize_name(user_name)
        keys = self.config.access_keys.get(unorm, [])
        for key in keys:
            if key.access_key_id == access_key_id:
                key.status = status
                return {"success": True, "user_name": user_name, "access_key_id": access_key_id, "status": status}

        return {"error": f"NoSuchEntity: access key {access_key_id} not found", "code": 404}

    @tool
    def delete_access_key(self, user_name: str, access_key_id: str) -> dict:
        """Deletes an access key from a User.

        Args:
            user_name: Name of the user.
            access_key_id: ID of the access key.

        Returns:
            Success dict.
        """
        try:
            user = self._get_user(user_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        unorm = _normalize_name(user_name)
        keys = self.config.access_keys.get(unorm, [])
        found = False
        for key in list(keys):
            if key.access_key_id == access_key_id:
                keys.remove(key)
                found = True
                break

        if not found:
            return {"error": f"NoSuchEntity: access key {access_key_id} not found", "code": 404}

        return {"success": True, "user_name": user_name, "access_key_id": access_key_id}

    @tool
    def list_access_keys(self, user_name: str, max_items: int = 100,
                         marker: Optional[str] = None) -> dict:
        """Lists access keys for a User.

        Args:
            user_name: Name of the user.
            max_items: Max items per page.
            marker: Pagination marker.

        Returns:
            Dict with access_keys list.
        """
        try:
            user = self._get_user(user_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        unorm = _normalize_name(user_name)
        keys = self.config.access_keys.get(unorm, [])
        # Return without secret
        key_list = []
        for k in keys:
            d = k.model_dump()
            d.pop("secret_access_key", None)
            key_list.append(d)

        result = self._paginate(key_list, max_items, marker)
        return {
            "access_keys": result["items"],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"]
        }

    # ==================================================================
    # Permissions Boundary Management
    # ==================================================================

    @tool
    def put_user_permissions_boundary(self, user_name: str, permissions_boundary: str) -> dict:
        """Sets the permissions boundary on a User.

        Args:
            user_name: Name of the user.
            permissions_boundary: ARN of a ManagedPolicy.

        Returns:
            Success dict.
        """
        try:
            user = self._get_user(user_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        try:
            pol = self._get_policy_by_arn(permissions_boundary)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        unorm = _normalize_name(user_name)

        # Remove old boundary first
        if user.permissions_boundary:
            try:
                old_pol = self._get_policy_by_arn(user.permissions_boundary.policy_arn)
                old_pol.permissions_boundary_usage_count = max(0, old_pol.permissions_boundary_usage_count - 1)
            except LookupError:
                pass

        user.permissions_boundary = BoundaryRef(
            policy_arn=permissions_boundary,
            policy_name=pol.policy_name
        )
        pol.permissions_boundary_usage_count += 1

        return {"success": True, "user_name": user_name, "permissions_boundary": permissions_boundary}

    @tool
    def delete_user_permissions_boundary(self, user_name: str) -> dict:
        """Removes the permissions boundary from a User.

        Args:
            user_name: Name of the user.

        Returns:
            Success dict.
        """
        try:
            user = self._get_user(user_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        if not user.permissions_boundary:
            return {"error": "NoSuchEntity: user has no permissions boundary", "code": 404}

        try:
            pol = self._get_policy_by_arn(user.permissions_boundary.policy_arn)
            pol.permissions_boundary_usage_count = max(0, pol.permissions_boundary_usage_count - 1)
        except LookupError:
            pass

        user.permissions_boundary = None
        return {"success": True, "user_name": user_name}

    @tool
    def put_role_permissions_boundary(self, role_name: str, permissions_boundary: str) -> dict:
        """Sets the permissions boundary on a Role.

        Args:
            role_name: Name of the role.
            permissions_boundary: ARN of a ManagedPolicy.

        Returns:
            Success dict.
        """
        try:
            role = self._get_role(role_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        try:
            pol = self._get_policy_by_arn(permissions_boundary)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        rnorm = _normalize_name(role_name)

        if role.permissions_boundary:
            try:
                old_pol = self._get_policy_by_arn(role.permissions_boundary.policy_arn)
                old_pol.permissions_boundary_usage_count = max(0, old_pol.permissions_boundary_usage_count - 1)
            except LookupError:
                pass

        role.permissions_boundary = BoundaryRef(
            policy_arn=permissions_boundary,
            policy_name=pol.policy_name
        )
        pol.permissions_boundary_usage_count += 1

        return {"success": True, "role_name": role_name, "permissions_boundary": permissions_boundary}

    @tool
    def delete_role_permissions_boundary(self, role_name: str) -> dict:
        """Removes the permissions boundary from a Role.

        Args:
            role_name: Name of the role.

        Returns:
            Success dict.
        """
        try:
            role = self._get_role(role_name)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        if not role.permissions_boundary:
            return {"error": "NoSuchEntity: role has no permissions boundary", "code": 404}

        try:
            pol = self._get_policy_by_arn(role.permissions_boundary.policy_arn)
            pol.permissions_boundary_usage_count = max(0, pol.permissions_boundary_usage_count - 1)
        except LookupError:
            pass

        role.permissions_boundary = None
        return {"success": True, "role_name": role_name}

    # ==================================================================
    # Policy Simulation (Core)
    # ==================================================================

    @tool
    def simulate_principal_policy(
        self,
        policy_source_arn: str,
        action_names: List[str],
        resource_arns: Optional[List[str]] = None,
        resource_policy: Optional[str] = None,
        permissions_boundary_policy_input_list: Optional[List[str]] = None,
        policy_input_list: Optional[List[str]] = None,
        caller_arn: Optional[str] = None,
        context_entries: Optional[List[dict]] = None,
        resource_owner: Optional[str] = None,
        max_items: int = 100,
        marker: Optional[str] = None
    ) -> dict:
        """Evaluates whether specified actions are allowed for a principal.

        This is the core policy evaluation engine.

        Args:
            policy_source_arn: ARN of the user, group, or role to simulate.
            action_names: List of actions (e.g., ['s3:GetObject']), 1-100.
            resource_arns: ARNs of resources to test. Defaults to ['*'].
            resource_policy: JSON string of a resource-based policy.
            permissions_boundary_policy_input_list: List of JSON policy strings (SCPs/boundaries).
            policy_input_list: List of JSON policy strings (session policies).
            caller_arn: ARN of the caller (for cross-account).
            context_entries: List of {context_key_name, context_key_values, context_key_type}.
            resource_owner: Account ID owning the resource.
            max_items: Max results per page.
            marker: Pagination marker.

        Returns:
            Dict with evaluation_results list.
        """
        # G3: Resolve entity
        try:
            entity_type, norm_name, entity = self._resolve_entity_from_arn(policy_source_arn)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        if not action_names or len(action_names) > 100:
            return {"error": "InvalidInput: action_names must be 1-100 items", "code": 400}

        resources = resource_arns or ["*"]
        if not resources:
            resources = ["*"]

        # Parse resource policy if provided
        parsed_resource_policy = None
        if resource_policy:
            try:
                parsed_resource_policy = json.loads(resource_policy)
            except json.JSONDecodeError:
                return {"error": "InvalidInput: resource_policy is not valid JSON", "code": 400}

        # Parse session policies
        session_policies = []
        if policy_input_list:
            for doc in policy_input_list:
                try:
                    session_policies.append(json.loads(doc))
                except json.JSONDecodeError:
                    return {"error": "InvalidInput: policy_input_list contains invalid JSON", "code": 400}

        # Parse SCPs / additional boundaries
        scp_policies = []
        if permissions_boundary_policy_input_list:
            for doc in permissions_boundary_policy_input_list:
                try:
                    scp_policies.append(json.loads(doc))
                except json.JSONDecodeError:
                    return {"error": "InvalidInput: permissions_boundary_policy_input_list contains invalid JSON", "code": 400}

        # Get identity-based policies
        identity_policies = []
        if entity_type == "user":
            identity_policies = self._get_identity_policies_for_user(entity.user_name)
        elif entity_type == "group":
            identity_policies = self._get_identity_policies_for_group(entity.group_name)
        elif entity_type == "role":
            identity_policies = self._get_identity_policies_for_role(entity.role_name)

        # Get permissions boundary (R2)
        permissions_boundary_policy = self._get_permissions_boundary_policy(entity_type, norm_name)

        # Build context map
        context_map = self._build_context_map(context_entries)

        # Evaluate each action+resource pair
        results = []
        for action in action_names:
            for resource in resources:
                result = self._evaluate_action(
                    action=action,
                    resource=resource,
                    identity_policies=identity_policies,
                    resource_policy=parsed_resource_policy,
                    permissions_boundary_policy=permissions_boundary_policy,
                    session_policies=session_policies,
                    scp_policies=scp_policies,
                    context_map=context_map
                )
                results.append(result)

        # Pagination
        paginated = self._paginate(results, max_items, marker)
        return {
            "evaluation_results": [r.model_dump() for r in paginated["items"]],
            "is_truncated": paginated["is_truncated"],
            "marker": paginated["marker"]
        }

    @tool
    def simulate_custom_policy(
        self,
        policy_input_list: List[str],
        action_names: List[str],
        resource_arns: Optional[List[str]] = None,
        resource_policy: Optional[str] = None,
        caller_arn: Optional[str] = None,
        context_entries: Optional[List[dict]] = None,
        resource_owner: Optional[str] = None
    ) -> dict:
        """Evaluates actions against explicitly provided policies.

        G29: Only evaluates provided policies, no stored entity lookup.

        Args:
            policy_input_list: List of JSON policy strings to evaluate.
            action_names: List of actions, 1-100.
            resource_arns: Resource ARNs, default ['*'].
            resource_policy: Optional resource-based policy JSON.
            caller_arn: Optional caller ARN for cross-account.
            context_entries: Optional condition context entries.
            resource_owner: Optional resource owner account ID.

        Returns:
            Dict with evaluation_results list.
        """
        if not policy_input_list:
            return {"error": "InvalidInput: policy_input_list must not be empty", "code": 400}

        if not action_names or len(action_names) > 100:
            return {"error": "InvalidInput: action_names must be 1-100 items", "code": 400}

        resources = resource_arns or ["*"]
        if not resources:
            resources = ["*"]

        # Parse identity policies
        identity_policies = []
        for doc in policy_input_list:
            try:
                identity_policies.append(json.loads(doc))
            except json.JSONDecodeError:
                return {"error": "InvalidInput: policy_input_list contains invalid JSON", "code": 400}

        # Parse resource policy
        parsed_resource_policy = None
        if resource_policy:
            try:
                parsed_resource_policy = json.loads(resource_policy)
            except json.JSONDecodeError:
                return {"error": "InvalidInput: resource_policy is not valid JSON", "code": 400}

        context_map = self._build_context_map(context_entries)

        results = []
        for action in action_names:
            for resource in resources:
                result = self._evaluate_action(
                    action=action,
                    resource=resource,
                    identity_policies=identity_policies,
                    resource_policy=parsed_resource_policy,
                    context_map=context_map
                )
                results.append(result)

        return {
            "evaluation_results": [r.model_dump() for r in results],
            "is_truncated": False,
            "marker": None
        }

    # ==================================================================
    # Tag Management
    # ==================================================================

    def _tag_entity(self, entity_type: str, entity_key: str, tags: List[dict]) -> Optional[str]:
        """Internal: add tags to an entity. Returns error or None."""
        tag_err = _validate_tags(tags)
        if tag_err:
            return tag_err

        entity = None
        if entity_type == "user":
            norm = _normalize_name(entity_key)
            entity = self.config.users.get(norm)
        elif entity_type == "role":
            norm = _normalize_name(entity_key)
            entity = self.config.roles.get(norm)
        elif entity_type == "policy":
            entity = self.config.policies.get(entity_key)

        if not entity:
            return f"NoSuchEntity: {entity_type} {entity_key} not found"

        existing_tags = {t.key: t for t in entity.tags}
        for t in tags:
            existing_tags[t["key"]] = Tag(key=t["key"], value=t["value"])

        if len(existing_tags) > 50:
            return "LimitExceeded: tags cannot exceed 50"

        entity.tags = list(existing_tags.values())
        return None

    def _untag_entity(self, entity_type: str, entity_key: str, tag_keys: List[str]) -> Optional[str]:
        """Internal: remove tags from an entity. Returns error or None."""
        entity = None
        if entity_type == "user":
            norm = _normalize_name(entity_key)
            entity = self.config.users.get(norm)
        elif entity_type == "role":
            norm = _normalize_name(entity_key)
            entity = self.config.roles.get(norm)
        elif entity_type == "policy":
            entity = self.config.policies.get(entity_key)

        if not entity:
            return f"NoSuchEntity: {entity_type} {entity_key} not found"

        entity.tags = [t for t in entity.tags if t.key not in tag_keys]
        return None

    def _list_tags(self, entity_type: str, entity_key: str, max_items: int, marker: Optional[str]) -> dict:
        """Internal: list tags on an entity."""
        entity = None
        if entity_type == "user":
            norm = _normalize_name(entity_key)
            entity = self.config.users.get(norm)
        elif entity_type == "role":
            norm = _normalize_name(entity_key)
            entity = self.config.roles.get(norm)
        elif entity_type == "policy":
            entity = self.config.policies.get(entity_key)

        if not entity:
            return {"error": f"NoSuchEntity: {entity_type} {entity_key} not found", "code": 404}

        result = self._paginate(entity.tags, max_items, marker)
        return {
            "tags": [{"key": t.key, "value": t.value} for t in result["items"]],
            "is_truncated": result["is_truncated"],
            "marker": result["marker"]
        }

    @tool
    def tag_user(self, user_name: str, tags: List[dict]) -> dict:
        """Adds or overwrites tags on a User.

        Args:
            user_name: Name of the user.
            tags: List of {'key','value'} pairs.

        Returns:
            Success dict.
        """
        err = self._tag_entity("user", user_name, tags)
        if err:
            code = 409 if "LimitExceeded" in err else 404
            return {"error": err, "code": code}
        return {"success": True, "user_name": user_name}

    @tool
    def untag_user(self, user_name: str, tag_keys: List[str]) -> dict:
        """Removes specified tags from a User.

        Args:
            user_name: Name of the user.
            tag_keys: List of tag keys to remove.

        Returns:
            Success dict.
        """
        err = self._untag_entity("user", user_name, tag_keys)
        if err:
            return {"error": err, "code": 404}
        return {"success": True, "user_name": user_name}

    @tool
    def list_user_tags(self, user_name: str, max_items: int = 100,
                       marker: Optional[str] = None) -> dict:
        """Lists tags on a User.

        Args:
            user_name: Name of the user.
            max_items: Max items per page.
            marker: Pagination marker.

        Returns:
            Dict with tags list.
        """
        return self._list_tags("user", user_name, max_items, marker)

    @tool
    def tag_role(self, role_name: str, tags: List[dict]) -> dict:
        """Adds or overwrites tags on a Role.

        Args:
            role_name: Name of the role.
            tags: List of {'key','value'} pairs.

        Returns:
            Success dict.
        """
        err = self._tag_entity("role", role_name, tags)
        if err:
            code = 409 if "LimitExceeded" in err else 404
            return {"error": err, "code": code}
        return {"success": True, "role_name": role_name}

    @tool
    def untag_role(self, role_name: str, tag_keys: List[str]) -> dict:
        """Removes specified tags from a Role.

        Args:
            role_name: Name of the role.
            tag_keys: List of tag keys to remove.

        Returns:
            Success dict.
        """
        err = self._untag_entity("role", role_name, tag_keys)
        if err:
            return {"error": err, "code": 404}
        return {"success": True, "role_name": role_name}

    @tool
    def list_role_tags(self, role_name: str, max_items: int = 100,
                       marker: Optional[str] = None) -> dict:
        """Lists tags on a Role.

        Args:
            role_name: Name of the role.
            max_items: Max items per page.
            marker: Pagination marker.

        Returns:
            Dict with tags list.
        """
        return self._list_tags("role", role_name, max_items, marker)

    @tool
    def tag_policy(self, policy_arn: str, tags: List[dict]) -> dict:
        """Adds or overwrites tags on a ManagedPolicy.

        Args:
            policy_arn: ARN of the policy.
            tags: List of {'key','value'} pairs.

        Returns:
            Success dict.
        """
        err = self._tag_entity("policy", policy_arn, tags)
        if err:
            code = 409 if "LimitExceeded" in err else 404
            return {"error": err, "code": code}
        return {"success": True, "policy_arn": policy_arn}

    @tool
    def untag_policy(self, policy_arn: str, tag_keys: List[str]) -> dict:
        """Removes specified tags from a ManagedPolicy.

        Args:
            policy_arn: ARN of the policy.
            tag_keys: List of tag keys to remove.

        Returns:
            Success dict.
        """
        err = self._untag_entity("policy", policy_arn, tag_keys)
        if err:
            return {"error": err, "code": 404}
        return {"success": True, "policy_arn": policy_arn}

    @tool
    def list_policy_tags(self, policy_arn: str, max_items: int = 100,
                         marker: Optional[str] = None) -> dict:
        """Lists tags on a ManagedPolicy.

        Args:
            policy_arn: ARN of the policy.
            max_items: Max items per page.
            marker: Pagination marker.

        Returns:
            Dict with tags list.
        """
        return self._list_tags("policy", policy_arn, max_items, marker)

    # ==================================================================
    # Utility
    # ==================================================================

    @tool
    def get_account_summary(self) -> dict:
        """Returns current usage counts vs. quotas for IAM resource types.

        Returns:
            Dict with usage counts and quota limits.
        """
        # Count active users
        active_users = sum(1 for u in self.config.users.values() if not u.is_deleted)
        # Count groups
        group_count = len(self.config.groups)
        # Count roles
        role_count = len(self.config.roles)
        # Count customer policies
        policy_count = len(self.config.policies)
        # Count all attached policy instances
        attached_count = (
            sum(len(v) for v in self.config.user_attached_policies.values()) +
            sum(len(v) for v in self.config.group_attached_policies.values()) +
            sum(len(v) for v in self.config.role_attached_policies.values())
        )
        # Count access keys
        key_count = sum(len(v) for v in self.config.access_keys.values())
        # Count inline policies
        inline_count = len(self.config.inline_policies)
        # Count group memberships
        membership_count = sum(len(v) for v in self.config.group_memberships.values())

        return {
            "users_count": active_users,
            "users_quota": 5000,
            "groups_count": group_count,
            "groups_quota": 300,
            "roles_count": role_count,
            "roles_quota": 1000,
            "policies_count": policy_count,
            "policies_quota": 1500,
            "attached_policies_count": attached_count,
            "access_keys_count": key_count,
            "inline_policies_count": inline_count,
            "group_memberships_count": membership_count,
            "max_policies_per_user": 10,
            "max_policies_per_group": 10,
            "max_policies_per_role": 10,
            "max_access_keys_per_user": 2,
            "max_groups_per_user": 10,
            "max_policy_versions": 5
        }

    @tool
    def get_context_keys_for_principal_policy(
        self,
        policy_source_arn: str,
        policy_input_list: Optional[List[str]] = None
    ) -> dict:
        """Returns context keys referenced by policies that apply to a principal.

        Args:
            policy_source_arn: ARN of the user, group, or role.
            policy_input_list: Additional session policies to include.

        Returns:
            Dict with context_key_names list.
        """
        try:
            entity_type, norm_name, entity = self._resolve_entity_from_arn(policy_source_arn)
        except LookupError as e:
            return {"error": str(e), "code": 404}

        # Get identity policies
        identity_policies = []
        if entity_type == "user":
            identity_policies = self._get_identity_policies_for_user(entity.user_name)
        elif entity_type == "group":
            identity_policies = self._get_identity_policies_for_group(entity.group_name)
        elif entity_type == "role":
            identity_policies = self._get_identity_policies_for_role(entity.role_name)

        # Get permissions boundary
        boundary = self._get_permissions_boundary_policy(entity_type, norm_name)
        if boundary:
            identity_policies.append(boundary)

        # Add session policies
        if policy_input_list:
            for doc in policy_input_list:
                try:
                    identity_policies.append(json.loads(doc))
                except json.JSONDecodeError:
                    pass

        context_keys = set()
        for pol in identity_policies:
            for k in _get_context_keys_from_policy(json.dumps(pol)):
                context_keys.add(k)

        return {"context_key_names": sorted(list(context_keys))}


TOOL_CLASS = IAManager
