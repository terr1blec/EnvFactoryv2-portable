"""AccessGate: CascadePay security duty officer authorization and clearance console."""

import functools
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Closed catalogues and local policy
# ---------------------------------------------------------------------------

CLUSTER_REFS = ("usw2-prod-01", "usw1-prod-01", "usw2-stg-01")
SERVICE_REFS = ("checkout-edge", "auth-service", "ledger-service")
SCOPE_CODES = (
    "LOG_READ",
    "CONFIG_WRITE",
    "SERVICE_RESTART",
    "TRAFFIC_SHIFT",
    "PRINCIPAL_CONTAINMENT",
)
GRANTABLE_SCOPE_CODES = (
    "LOG_READ",
    "CONFIG_WRITE",
    "SERVICE_RESTART",
    "TRAFFIC_SHIFT",
)
TEAM_NAMES = ("Diagnostics", "SRE", "Platform")
CHALLENGE_METHODS = ("ONCALL_CALLBACK", "PUSH_APPROVAL", "TOTP")
MERCHANT_TIERS = ("Enterprise", "Growth", "Standard")
STANDINGS = ("ACTIVE", "RATE_CAPPED", "QUARANTINED")
CONTAINMENT_ACTIONS = ("QUARANTINE", "RATE_CAP")

VERIFICATION_TTL_SECONDS = 900
MAX_INITIAL_GRANT_SECONDS = 3600
MIN_GRANT_SECONDS = 900
INCIDENT_GRANT_CAP_SECONDS = 14400
CHALLENGE_SEPARATOR = ":"

INCIDENT_REF_PATTERN = re.compile(r"^INC-(\d{4})-(\d{2})(\d{2})-(\d{2})$")

TeamName = Literal["Diagnostics", "SRE", "Platform"]
DutyStatus = Literal["ACTIVE", "SUSPENDED"]
ChallengeMethod = Literal["ONCALL_CALLBACK", "PUSH_APPROVAL", "TOTP"]
VerificationResult = Literal["VERIFIED", "FAILED"]
ScopeCode = Literal[
    "LOG_READ", "CONFIG_WRITE", "SERVICE_RESTART", "TRAFFIC_SHIFT", "PRINCIPAL_CONTAINMENT"
]
PermissionEffect = Literal["ALLOW", "DENY"]
GrantState = Literal["ACTIVE", "REVOKED"]
ContainmentKind = Literal["QUARANTINE", "RATE_CAP"]
ContainmentStatus = Literal["ACTIVE", "REINSTATED"]
PrincipalStanding = Literal["ACTIVE", "RATE_CAPPED", "QUARANTINED"]
MerchantTier = Literal["Enterprise", "Growth", "Standard"]
ClusterRef = Literal["usw2-prod-01", "usw1-prod-01", "usw2-stg-01"]


# ---------------------------------------------------------------------------
# Refusal plumbing
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled refusal carrying the shared error envelope payload."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _guard(method):
    """Turn a raised _Refusal into the shared error envelope."""

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except _Refusal as exc:
            error = {"code": exc.code, "message": exc.message}
            if exc.field is not None:
                error["field"] = exc.field
            return {"success": False, "error": error}

    return wrapper


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------


def _parse_instant(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"instant {value!r} is not a string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError(f"instant {value!r} has no UTC offset")
    return parsed.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _effective_verification(record: "ClearanceVerification", now: datetime) -> str:
    if record.result != "VERIFIED":
        return record.result
    if record.expires_at is None:
        return "EXPIRED"
    return "EXPIRED" if now >= _parse_instant(record.expires_at) else "VERIFIED"


def _effective_grant_state(record: "RemediationGrant", now: datetime) -> str:
    if record.state == "REVOKED":
        return "REVOKED"
    if now >= _parse_instant(record.expires_at):
        return "EXPIRED"
    return "ACTIVE"


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------


class Responder(BaseModel):
    responder_ref: str = Field(description="Business key in RSP-#### form, such as RSP-0031.")
    display_name: str = Field(description="Engineer name shown in the roster.")
    team: TeamName = Field(description="Diagnostics, SRE, or Platform.")
    duty_status: DutyStatus = Field(description="ACTIVE or SUSPENDED; only ACTIVE responders may be challenged.")
    on_call_schedule: str = Field(description="Schedule name covering the current shift.")
    on_call_starts_at: str = Field(description="UTC instant when the on-call shift begins.")
    on_call_ends_at: str = Field(description="UTC instant when the on-call shift ends; the end is exclusive.")
    covered_clusters: List[ClusterRef] = Field(description="Cluster references covered during the shift.")
    challenge_methods: List[ChallengeMethod] = Field(description="Registered challenge methods.")
    challenge_channel_descriptor: str = Field(description="Registered device or callback descriptor.")
    challenge_prompt: str = Field(description="Readback instruction for the responder challenge.")


class ClearanceVerification(BaseModel):
    verification_ref: str = Field(description="Local identifier in VER-YYYY-MMDD-#### form.")
    responder_ref: str = Field(description="Responder whose on-call identity was challenged.")
    incident_ref: str = Field(description="Opaque incident business key recorded verbatim.")
    cluster_ref: ClusterRef = Field(description="Cluster challenged for this incident.")
    challenge_method: ChallengeMethod = Field(description="ONCALL_CALLBACK, PUSH_APPROVAL, or TOTP.")
    challenge_issued_at: str = Field(description="UTC instant when the attempt was recorded.")
    attempt_count: int = Field(description="Challenge responses submitted in this verification.")
    result: VerificationResult = Field(description="Stored outcome: VERIFIED or FAILED.")
    verified_at: Optional[str] = Field(default=None, description="UTC success instant, or null for a failed attempt.")
    expires_at: Optional[str] = Field(default=None, description="UTC instant a VERIFIED attempt stops supporting grants, or null.")
    failure_reason: Optional[str] = Field(default=None, description="Recorded reason for a failed attempt, otherwise null.")


class StandingPermission(BaseModel):
    permission_ref: str = Field(description="Local reference such as SP-0031-CONFIG-WRITE.")
    responder_ref: str = Field(description="Responder this row applies to.")
    cluster_ref: ClusterRef = Field(description="Cluster this row applies to.")
    service_ref: str = Field(description="Service this row applies to, or * for any service.")
    path_prefixes: List[str] = Field(description="Absolute path prefixes covered by the row.")
    scope_codes: List[ScopeCode] = Field(description="Remediation scope codes covered by the row.")
    effect: PermissionEffect = Field(description="ALLOW or DENY; a DENY row overrides an ALLOW row.")
    max_grant_duration_seconds: int = Field(description="Maximum grant duration this permission can support.")
    requires_clearance: bool = Field(description="True when the scope requires a clearance verification.")


class GrantExtension(BaseModel):
    extended_at: str = Field(description="UTC instant of the extension.")
    additional_seconds: int = Field(description="Seconds added by this extension.")
    reason: str = Field(description="Stated reason retained for the grant history.")
    verification_ref: str = Field(description="Effective verification supporting this extension.")
    expires_at: str = Field(description="New UTC expiry after this extension.")


class RemediationGrant(BaseModel):
    grant_ref: str = Field(description="Local identifier in GRT-YYYY-MMDD-#### form; the only reference ForensicBox may cite.")
    responder_ref: str = Field(description="Responder receiving the grant.")
    verification_ref: str = Field(description="VERIFIED clearance supporting the grant.")
    incident_ref: str = Field(description="Opaque incident business key recorded verbatim.")
    cluster_ref: ClusterRef = Field(description="Exactly one cluster covered by the grant.")
    service_ref: str = Field(description="Exactly one service covered by the grant.")
    path_scopes: List[str] = Field(description="Absolute path prefixes the grant authorizes.")
    scope_codes: List[ScopeCode] = Field(description="Remediation scope codes the grant authorizes.")
    granted_duration_seconds: int = Field(description="Initial requested duration in seconds.")
    granted_at: str = Field(description="UTC instant the grant became active.")
    expires_at: str = Field(description="UTC instant the grant stops being active unless extended.")
    extension_count: int = Field(description="Number of successful extensions.")
    total_granted_seconds: int = Field(description="Initial duration plus all extension seconds.")
    state: GrantState = Field(description="Stored state: ACTIVE or REVOKED.")
    revoked_at: Optional[str] = Field(default=None, description="UTC revocation instant, otherwise null.")
    revocation_reason: Optional[str] = Field(default=None, description="Recorded revocation reason, otherwise null.")
    basis: str = Field(description="Required justification naming the incident and suspected change.")
    extensions: List[GrantExtension] = Field(default_factory=list, description="Ordered extension history.")


class ContainmentAction(BaseModel):
    containment_ref: str = Field(description="Local identifier in CON-YYYY-MMDD-#### form.")
    principal_ref: str = Field(description="Contained merchant API principal.")
    incident_ref: str = Field(description="Opaque incident business key recorded verbatim.")
    action: ContainmentKind = Field(description="QUARANTINE or RATE_CAP.")
    rate_cap_per_minute: Optional[int] = Field(default=None, description="Positive per-minute cap for RATE_CAP and null for QUARANTINE.")
    effective_at: str = Field(description="UTC instant the containment takes effect.")
    reason: str = Field(description="Required stated basis for the containment.")
    applied_at: str = Field(description="UTC instant the officer recorded the action.")
    status: ContainmentStatus = Field(description="ACTIVE or REINSTATED.")
    reinstated_at: Optional[str] = Field(default=None, description="UTC reinstatement instant, otherwise null.")
    reinstatement_reason: Optional[str] = Field(default=None, description="Recorded revised attribution or evidence, otherwise null.")


class ApiPrincipal(BaseModel):
    principal_ref: str = Field(description="Merchant API principal key such as MRC-API-0419.")
    merchant_name: str = Field(description="Contracting merchant name, such as Harborline Wholesale.")
    tier: MerchantTier = Field(description="Enterprise, Growth, or Standard.")
    standing: PrincipalStanding = Field(description="ACTIVE, RATE_CAPPED, or QUARANTINED.")
    active_containment_ref: Optional[str] = Field(default=None, description="Active containment reference, or null when ACTIVE.")
    observed_requests_per_minute: int = Field(description="Context-only observed request rate; not authoritative.")


# ---------------------------------------------------------------------------
# Opening reference data
# ---------------------------------------------------------------------------


def _seed_responders() -> Dict[str, Responder]:
    rows = [
        Responder(
            responder_ref="RSP-0031",
            display_name="Priya Raman",
            team="Diagnostics",
            duty_status="ACTIVE",
            on_call_schedule="checkout-edge primary",
            on_call_starts_at="2026-07-20T15:00:00Z",
            on_call_ends_at="2026-07-21T03:00:00Z",
            covered_clusters=["usw2-prod-01"],
            challenge_methods=["PUSH_APPROVAL", "ONCALL_CALLBACK", "TOTP"],
            challenge_channel_descriptor="push to device ending 4417",
            challenge_prompt="Read back responder_ref and cluster_ref separated by a colon.",
        ),
        Responder(
            responder_ref="RSP-0044",
            display_name="Daniel Okafor",
            team="SRE",
            duty_status="ACTIVE",
            on_call_schedule="checkout-edge secondary",
            on_call_starts_at="2026-07-20T15:00:00Z",
            on_call_ends_at="2026-07-21T03:00:00Z",
            covered_clusters=["usw2-prod-01", "usw1-prod-01"],
            challenge_methods=["PUSH_APPROVAL", "TOTP"],
            challenge_channel_descriptor="push to device ending 9082",
            challenge_prompt="Read back responder_ref and cluster_ref separated by a colon.",
        ),
        Responder(
            responder_ref="RSP-0052",
            display_name="Marta Lindqvist",
            team="Platform",
            duty_status="SUSPENDED",
            on_call_schedule="platform escalation",
            on_call_starts_at="2026-07-20T15:00:00Z",
            on_call_ends_at="2026-07-21T03:00:00Z",
            covered_clusters=["usw2-prod-01", "usw2-stg-01"],
            challenge_methods=["TOTP"],
            challenge_channel_descriptor="TOTP to authenticator ending 3310",
            challenge_prompt="Read back responder_ref and cluster_ref separated by a colon.",
        ),
        Responder(
            responder_ref="RSP-0063",
            display_name="Kenji Watanabe",
            team="Diagnostics",
            duty_status="ACTIVE",
            on_call_schedule="usw1 diagnostics primary",
            on_call_starts_at="2026-07-20T15:00:00Z",
            on_call_ends_at="2026-07-21T03:00:00Z",
            covered_clusters=["usw1-prod-01"],
            challenge_methods=["ONCALL_CALLBACK", "PUSH_APPROVAL"],
            challenge_channel_descriptor="callback to number ending 2265",
            challenge_prompt="Read back responder_ref and cluster_ref separated by a colon.",
        ),
    ]
    return {row.responder_ref: row for row in rows}


def _seed_permissions() -> Dict[str, StandingPermission]:
    rows = [
        StandingPermission(
            permission_ref="SP-0031-CONFIG-WRITE",
            responder_ref="RSP-0031",
            cluster_ref="usw2-prod-01",
            service_ref="checkout-edge",
            path_prefixes=["/incidents/2026-07-20/usw2-prod-01/config/"],
            scope_codes=["CONFIG_WRITE"],
            effect="ALLOW",
            max_grant_duration_seconds=14400,
            requires_clearance=True,
        ),
        StandingPermission(
            permission_ref="SP-0031-LOG-READ",
            responder_ref="RSP-0031",
            cluster_ref="usw2-prod-01",
            service_ref="checkout-edge",
            path_prefixes=["/incidents/2026-07-20/usw2-prod-01/"],
            scope_codes=["LOG_READ"],
            effect="ALLOW",
            max_grant_duration_seconds=14400,
            requires_clearance=True,
        ),
        StandingPermission(
            permission_ref="SP-0031-CONFIG-WRITE-DENY",
            responder_ref="RSP-0031",
            cluster_ref="usw2-prod-01",
            service_ref="checkout-edge",
            path_prefixes=["/incidents/2026-07-20/usw2-prod-01/config/private/"],
            scope_codes=["CONFIG_WRITE"],
            effect="DENY",
            max_grant_duration_seconds=0,
            requires_clearance=True,
        ),
        StandingPermission(
            permission_ref="SP-0044-LOG-READ",
            responder_ref="RSP-0044",
            cluster_ref="usw2-prod-01",
            service_ref="*",
            path_prefixes=["/incidents/2026-07-20/usw2-prod-01/"],
            scope_codes=["LOG_READ"],
            effect="ALLOW",
            max_grant_duration_seconds=3600,
            requires_clearance=True,
        ),
    ]
    return {row.permission_ref: row for row in rows}


def _seed_principals() -> Dict[str, ApiPrincipal]:
    rows = [
        ApiPrincipal(
            principal_ref="MRC-API-0419",
            merchant_name="Harborline Wholesale",
            tier="Enterprise",
            standing="ACTIVE",
            active_containment_ref=None,
            observed_requests_per_minute=1840,
        ),
        ApiPrincipal(
            principal_ref="MRC-API-0287",
            merchant_name="Northwind Freight",
            tier="Enterprise",
            standing="ACTIVE",
            active_containment_ref=None,
            observed_requests_per_minute=412,
        ),
        ApiPrincipal(
            principal_ref="MRC-API-0330",
            merchant_name="Cascade Grocers",
            tier="Growth",
            standing="ACTIVE",
            active_containment_ref=None,
            observed_requests_per_minute=95,
        ),
    ]
    return {row.principal_ref: row for row in rows}


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T16:00:00+00:00", description="Current UTC instant owned by the runtime.")
    responders: Dict[str, Responder] = Field(default_factory=_seed_responders, description="Seeded responder roster keyed by responder_ref.")
    permissions: Dict[str, StandingPermission] = Field(default_factory=_seed_permissions, description="Standing permission reference rows keyed by permission_ref.")
    principals: Dict[str, ApiPrincipal] = Field(default_factory=_seed_principals, description="Merchant API principals keyed by principal_ref.")
    verifications: Dict[str, ClearanceVerification] = Field(default_factory=dict, description="Clearance verifications keyed by verification_ref.")
    grants: Dict[str, RemediationGrant] = Field(default_factory=dict, description="Break-glass remediation grants keyed by grant_ref.")
    containments: Dict[str, ContainmentAction] = Field(default_factory=dict, description="Containment actions keyed by containment_ref.")
    verification_seq: int = Field(default=0, description="Allocated verification sequence.")
    grant_seq: int = Field(default=0, description="Allocated grant sequence.")
    containment_seq: int = Field(default=0, description="Allocated containment sequence.")


# ---------------------------------------------------------------------------
# Response serializers
# ---------------------------------------------------------------------------


def _is_on_call(responder: Responder, now: datetime, cluster_ref: Optional[str]) -> bool:
    if responder.duty_status != "ACTIVE":
        return False
    start = _parse_instant(responder.on_call_starts_at)
    end = _parse_instant(responder.on_call_ends_at)
    if not start <= now < end:
        return False
    if cluster_ref is None:
        return bool(responder.covered_clusters)
    return cluster_ref in responder.covered_clusters


def _responder_view(responder: Responder, now: datetime, cluster_ref: Optional[str]) -> dict:
    return {
        "responder_ref": responder.responder_ref,
        "display_name": responder.display_name,
        "team": responder.team,
        "duty_status": responder.duty_status,
        "on_call": {
            "schedule": responder.on_call_schedule,
            "starts_at": responder.on_call_starts_at,
            "ends_at": responder.on_call_ends_at,
            "clusters": list(responder.covered_clusters),
        },
        "on_call_now": _is_on_call(responder, now, cluster_ref),
        "challenge_methods": list(responder.challenge_methods),
        "challenge_channel_descriptor": responder.challenge_channel_descriptor,
        "challenge_prompt": responder.challenge_prompt,
    }


def _verification_view(record: ClearanceVerification, now: datetime) -> dict:
    return {
        "verification_ref": record.verification_ref,
        "responder_ref": record.responder_ref,
        "incident_ref": record.incident_ref,
        "cluster_ref": record.cluster_ref,
        "challenge_method": record.challenge_method,
        "challenge_issued_at": record.challenge_issued_at,
        "attempt_count": record.attempt_count,
        "result": record.result,
        "effective_result": _effective_verification(record, now),
        "verified_at": record.verified_at,
        "expires_at": record.expires_at,
        "failure_reason": record.failure_reason,
    }


def _permission_view(record: StandingPermission) -> dict:
    return {
        "permission_ref": record.permission_ref,
        "responder_ref": record.responder_ref,
        "cluster_ref": record.cluster_ref,
        "service_ref": record.service_ref,
        "path_prefixes": list(record.path_prefixes),
        "scope_codes": list(record.scope_codes),
        "effect": record.effect,
        "max_grant_duration_seconds": record.max_grant_duration_seconds,
        "requires_clearance": record.requires_clearance,
    }


def _grant_view(record: RemediationGrant, now: datetime) -> dict:
    effective = _effective_grant_state(record, now)
    remaining = 0
    if effective == "ACTIVE":
        remaining = max(0, int((_parse_instant(record.expires_at) - now).total_seconds()))
    return {
        "grant_ref": record.grant_ref,
        "responder_ref": record.responder_ref,
        "verification_ref": record.verification_ref,
        "incident_ref": record.incident_ref,
        "cluster_ref": record.cluster_ref,
        "service_ref": record.service_ref,
        "path_scopes": list(record.path_scopes),
        "scope_codes": list(record.scope_codes),
        "granted_duration_seconds": record.granted_duration_seconds,
        "granted_at": record.granted_at,
        "expires_at": record.expires_at,
        "extension_count": record.extension_count,
        "total_granted_seconds": record.total_granted_seconds,
        "state": record.state,
        "effective_state": effective,
        "revoked_at": record.revoked_at,
        "revocation_reason": record.revocation_reason,
        "basis": record.basis,
        "remaining_seconds": remaining,
        "extensions": [
            {
                "extended_at": ext.extended_at,
                "additional_seconds": ext.additional_seconds,
                "reason": ext.reason,
                "verification_ref": ext.verification_ref,
                "expires_at": ext.expires_at,
            }
            for ext in record.extensions
        ],
    }


def _containment_view(record: ContainmentAction) -> dict:
    return {
        "containment_ref": record.containment_ref,
        "principal_ref": record.principal_ref,
        "incident_ref": record.incident_ref,
        "action": record.action,
        "rate_cap_per_minute": record.rate_cap_per_minute,
        "effective_at": record.effective_at,
        "reason": record.reason,
        "applied_at": record.applied_at,
        "status": record.status,
        "reinstated_at": record.reinstated_at,
        "reinstatement_reason": record.reinstatement_reason,
    }


def _principal_view(record: ApiPrincipal) -> dict:
    return {
        "principal_ref": record.principal_ref,
        "merchant_name": record.merchant_name,
        "tier": record.tier,
        "standing": record.standing,
        "active_containment_ref": record.active_containment_ref,
        "observed_requests_per_minute": record.observed_requests_per_minute,
    }


# ---------------------------------------------------------------------------
# Input helpers
# ---------------------------------------------------------------------------


def _check_pagination(limit, offset) -> None:
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise _Refusal("invalid_pagination", "limit must be an integer between 1 and 100.", "limit")
    if limit < 1 or limit > 100:
        raise _Refusal("invalid_pagination", "limit must be between 1 and 100.", "limit")
    if isinstance(offset, bool) or not isinstance(offset, int):
        raise _Refusal("invalid_pagination", "offset must be an integer greater than or equal to 0.", "offset")
    if offset < 0:
        raise _Refusal("invalid_pagination", "offset must be greater than or equal to 0.", "offset")


def _as_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string.", field)
    return value


def _as_non_blank(value, field: str, code: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string.", field)
    if not value.strip():
        raise _Refusal(code, f"{field} must be a non-empty string.", field)
    return value


def _as_incident_ref(value) -> str:
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_incident_ref",
            "incident_ref must be a string business key such as INC-2026-0720-01.",
            "incident_ref",
        )
    match = INCIDENT_REF_PATTERN.match(value)
    if match is None:
        raise _Refusal(
            "invalid_incident_ref",
            "incident_ref must match INC-YYYY-MMDD-NN, for example INC-2026-0720-01.",
            "incident_ref",
        )
    month = int(match.group(2))
    day = int(match.group(3))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        raise _Refusal(
            "invalid_incident_ref",
            f"incident_ref {value!r} does not carry a valid month and day.",
            "incident_ref",
        )
    return value


def _as_cluster_ref(value) -> str:
    if not isinstance(value, str) or value not in CLUSTER_REFS:
        raise _Refusal(
            "unknown_cluster",
            f"cluster_ref must be one of {', '.join(CLUSTER_REFS)}.",
            "cluster_ref",
        )
    return value


def _as_service_ref(value) -> str:
    if not isinstance(value, str) or value not in SERVICE_REFS:
        raise _Refusal(
            "unknown_service",
            f"service_ref must be one of {', '.join(SERVICE_REFS)}.",
            "service_ref",
        )
    return value


def _as_challenge_method(value) -> str:
    if not isinstance(value, str) or value not in CHALLENGE_METHODS:
        raise _Refusal(
            "unknown_challenge_method",
            f"challenge_method must be one of {', '.join(CHALLENGE_METHODS)}.",
            "challenge_method",
        )
    return value


def _as_string_list(value, field: str, empty_code: str, item_code: str) -> List[str]:
    if not isinstance(value, list) or not value:
        raise _Refusal(empty_code, f"{field} must be a non-empty list of strings.", field)
    items: List[str] = []
    for item in value:
        if not isinstance(item, str):
            raise _Refusal(item_code, f"Every entry of {field} must be a string.", field)
        items.append(item)
    return items


def _prefix_covers(prefix: str, path: str) -> bool:
    trimmed = prefix.rstrip("/")
    if not trimmed:
        return False
    if path == prefix or path == trimmed:
        return True
    return path.startswith(trimmed + "/")


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/responders", "/permissions", "/principals"],
    "advance": [],
    "protected": [
        "/verifications",
        "/grants",
        "/containments",
        "/responders/*/responder_ref",
        "/permissions/*/permission_ref",
        "/principals/*/principal_ref",
    ],
    "collections": {
        "/verifications": {
            "key": "verification_ref",
            "counter": "/verification_seq",
            "counter_pattern": "^VER-[0-9]{4}-[0-9]{4}-([0-9]+)$",
        },
        "/grants": {
            "key": "grant_ref",
            "counter": "/grant_seq",
            "counter_pattern": "^GRT-[0-9]{4}-[0-9]{4}-([0-9]+)$",
        },
        "/containments": {
            "key": "containment_ref",
            "counter": "/containment_seq",
            "counter_pattern": "^CON-[0-9]{4}-[0-9]{4}-([0-9]+)$",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed and Advance edits of the AccessGate state."""

    responders = after.get("responders") or {}
    permissions = after.get("permissions") or {}
    principals = after.get("principals") or {}
    containments = after.get("containments") or {}

    if mode == "seed":
        for pointer in ("verifications", "grants", "containments"):
            if before.get(pointer) != after.get(pointer):
                raise ValueError(
                    f"Seed cannot edit /{pointer}: those records are created only by AccessGate tools."
                )

    for key, row in responders.items():
        if row.get("responder_ref") != key:
            raise ValueError(
                f"/responders/{key} declares responder_ref {row.get('responder_ref')!r}; the key must equal the field."
            )
        bad_clusters = [c for c in row.get("covered_clusters") or [] if c not in CLUSTER_REFS]
        if bad_clusters:
            raise ValueError(
                f"Responder {key} covers clusters {bad_clusters} that are not in the catalogue {list(CLUSTER_REFS)}."
            )
        bad_methods = [m for m in row.get("challenge_methods") or [] if m not in CHALLENGE_METHODS]
        if bad_methods:
            raise ValueError(
                f"Responder {key} registers challenge methods {bad_methods}; allowed methods are {list(CHALLENGE_METHODS)}."
            )

    for key, row in permissions.items():
        if row.get("permission_ref") != key:
            raise ValueError(
                f"/permissions/{key} declares permission_ref {row.get('permission_ref')!r}; the key must equal the field."
            )
        if row.get("responder_ref") not in responders:
            raise ValueError(
                f"StandingPermission {key} cites responder {row.get('responder_ref')!r}, which is not in /responders; add that responder row or use an existing responder_ref."
            )
        if row.get("cluster_ref") not in CLUSTER_REFS:
            raise ValueError(
                f"StandingPermission {key} names cluster {row.get('cluster_ref')!r}; allowed clusters are {list(CLUSTER_REFS)}."
            )
        service = row.get("service_ref")
        if service != "*" and service not in SERVICE_REFS:
            raise ValueError(
                f"StandingPermission {key} names service {service!r}; allowed values are {list(SERVICE_REFS)} or '*'."
            )
        if row.get("effect") not in ("ALLOW", "DENY"):
            raise ValueError(f"StandingPermission {key} effect must be ALLOW or DENY, got {row.get('effect')!r}.")
        bad_scopes = [s for s in row.get("scope_codes") or [] if s not in SCOPE_CODES]
        if bad_scopes:
            raise ValueError(
                f"StandingPermission {key} uses scope codes {bad_scopes}; allowed codes are {list(SCOPE_CODES)}."
            )
        bad_paths = [p for p in row.get("path_prefixes") or [] if not isinstance(p, str) or not p.startswith("/")]
        if bad_paths:
            raise ValueError(
                f"StandingPermission {key} has non-absolute path prefixes {bad_paths}; every prefix must start with '/'."
            )

    for key, row in containments.items():
        if row.get("containment_ref") != key:
            raise ValueError(
                f"/containments/{key} declares containment_ref {row.get('containment_ref')!r}; the key must equal the field."
            )
        if row.get("principal_ref") not in principals:
            raise ValueError(
                f"ContainmentAction {key} cites principal {row.get('principal_ref')!r}, which is not in /principals."
            )
        action = row.get("action")
        cap = row.get("rate_cap_per_minute")
        if action == "RATE_CAP" and (isinstance(cap, bool) or not isinstance(cap, int) or cap <= 0):
            raise ValueError(
                f"ContainmentAction {key} is RATE_CAP and needs a positive integer rate_cap_per_minute, got {cap!r}."
            )
        if action == "QUARANTINE" and cap is not None:
            raise ValueError(
                f"ContainmentAction {key} is QUARANTINE and must not carry rate_cap_per_minute, got {cap!r}."
            )

    for key, row in principals.items():
        if row.get("principal_ref") != key:
            raise ValueError(
                f"/principals/{key} declares principal_ref {row.get('principal_ref')!r}; the key must equal the field."
            )
        standing = row.get("standing")
        active_ref = row.get("active_containment_ref")
        if standing == "ACTIVE":
            if active_ref is not None:
                raise ValueError(
                    f"ApiPrincipal {key} is ACTIVE but still cites active_containment_ref {active_ref!r}; clear it or use the matching containment standing."
                )
            continue
        if standing not in STANDINGS:
            raise ValueError(f"ApiPrincipal {key} standing must be ACTIVE, RATE_CAPPED or QUARANTINED, got {standing!r}.")
        action = containments.get(active_ref) if isinstance(active_ref, str) else None
        if action is None or action.get("principal_ref") != key or action.get("status") != "ACTIVE":
            raise ValueError(
                f"ApiPrincipal {key} standing {standing} needs active_containment_ref naming an ACTIVE containment of this principal, got {active_ref!r}."
            )
        expected = "QUARANTINED" if action.get("action") == "QUARANTINE" else "RATE_CAPPED"
        if standing != expected:
            raise ValueError(
                f"ApiPrincipal {key} standing {standing} contradicts containment {active_ref} action {action.get('action')!r}; use {expected}."
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class AccessGate:
    """CascadePay security duty officer authorization and clearance console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _allocate(self, seq_name: str, prefix: str, taken: Dict[str, object]):
        now = self._now()
        sequence = getattr(self.config, seq_name)
        while True:
            sequence += 1
            candidate = f"{prefix}-{now.strftime('%Y-%m%d')}-{sequence:04d}"
            if candidate not in taken:
                return candidate, sequence

    def _evaluate(
        self,
        responder_ref: str,
        cluster_ref: str,
        service_ref: str,
        path_prefixes: List[str],
        scope_codes: List[str],
    ) -> List[dict]:
        results: List[dict] = []
        for scope in scope_codes:
            for path in path_prefixes:
                deny_rows: List[StandingPermission] = []
                allow_rows: List[StandingPermission] = []
                for ref in sorted(self.config.permissions):
                    row = self.config.permissions[ref]
                    if row.responder_ref != responder_ref:
                        continue
                    if row.cluster_ref != cluster_ref:
                        continue
                    if row.service_ref not in (service_ref, "*"):
                        continue
                    if scope not in row.scope_codes:
                        continue
                    if not any(_prefix_covers(prefix, path) for prefix in row.path_prefixes):
                        continue
                    if row.effect == "DENY":
                        deny_rows.append(row)
                    else:
                        allow_rows.append(row)
                if deny_rows:
                    decision = "explicitDeny"
                    matched = deny_rows
                elif allow_rows:
                    decision = "allowed"
                    matched = allow_rows
                else:
                    decision = "implicitDeny"
                    matched = []
                results.append(
                    {
                        "EvalActionName": f"{service_ref}:{scope}",
                        "EvalResourceName": path,
                        "EvalDecision": decision,
                        "MatchedStatements": [{"SourcePolicyId": row.permission_ref} for row in matched],
                        "MissingContextValues": [],
                        "max_grant_duration_seconds": (
                            min(row.max_grant_duration_seconds for row in matched) if matched else None
                        ),
                    }
                )
        return results

    def _path_inside_any_allow_prefix(
        self, responder_ref: str, cluster_ref: str, service_ref: str, path: str
    ) -> bool:
        for ref in sorted(self.config.permissions):
            row = self.config.permissions[ref]
            if row.effect != "ALLOW":
                continue
            if row.responder_ref != responder_ref:
                continue
            if row.cluster_ref != cluster_ref:
                continue
            if row.service_ref not in (service_ref, "*"):
                continue
            if any(_prefix_covers(prefix, path) for prefix in row.path_prefixes):
                return True
        return False

    def _committed_incident_seconds(self, incident_ref: str) -> int:
        now = self._now()
        total = 0
        for ref in sorted(self.config.grants):
            grant = self.config.grants[ref]
            if grant.incident_ref != incident_ref:
                continue
            effective = _effective_grant_state(grant, now)
            if effective == "REVOKED":
                if grant.revoked_at is None:
                    continue
                elapsed = int(
                    (_parse_instant(grant.revoked_at) - _parse_instant(grant.granted_at)).total_seconds()
                )
                total += max(0, elapsed)
            else:
                total += grant.total_granted_seconds
        return total

    def _require_effective_verification(
        self,
        verification_ref: str,
        responder_ref: str,
        incident_ref: str,
        cluster_ref: str,
    ) -> ClearanceVerification:
        now = self._now()
        record = self.config.verifications.get(verification_ref)
        if record is None:
            raise _Refusal(
                "verification_not_found",
                f"No clearance verification {verification_ref!r} exists; call verify_responder_clearance first.",
                "verification_ref",
            )
        if (
            record.responder_ref != responder_ref
            or record.incident_ref != incident_ref
            or record.cluster_ref != cluster_ref
        ):
            raise _Refusal(
                "verification_scope_mismatch",
                (
                    f"Verification {verification_ref} covers responder {record.responder_ref}, incident "
                    f"{record.incident_ref}, cluster {record.cluster_ref}; the request names responder "
                    f"{responder_ref}, incident {incident_ref}, cluster {cluster_ref}."
                ),
                "verification_ref",
            )
        effective = _effective_verification(record, now)
        if effective == "FAILED":
            raise _Refusal(
                "verification_not_verified",
                f"Verification {verification_ref} recorded result FAILED ({record.failure_reason}); a fresh challenge is required.",
                "verification_ref",
            )
        if effective == "EXPIRED":
            raise _Refusal(
                "verification_expired",
                f"Verification {verification_ref} expired at {record.expires_at}; a fresh challenge is required.",
                "verification_ref",
            )
        return record

    def _active_containment_for(self, principal_ref: str) -> Optional[ContainmentAction]:
        for ref in sorted(self.config.containments):
            row = self.config.containments[ref]
            if row.principal_ref == principal_ref and row.status == "ACTIVE":
                return row
        return None

    # -- discovery reads ----------------------------------------------------

    @tool
    @_guard
    def list_responders(
        self,
        team: Optional[Literal["Diagnostics", "SRE", "Platform"]] = None,
        cluster_ref: Optional[Literal["usw2-prod-01", "usw1-prod-01", "usw2-stg-01"]] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List the CascadePay responder roster with shift coverage and on-call status.

        Read-only discovery step before verify_responder_clearance; it never verifies anyone and
        never changes duty status.

        Args:
            team: Optional exact team filter: Diagnostics, SRE, or Platform.
            cluster_ref: Optional cluster filter; on_call_now is computed against this cluster.
            limit: Page size from 1 to 100; defaults to 25.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            A page of roster rows carrying responder_ref, shift coverage, registered challenge methods and computed on_call_now, plus total, limit, offset and more.
        """
        _check_pagination(limit, offset)
        if team is not None and team not in TEAM_NAMES:
            raise _Refusal("invalid_team", f"team must be one of {', '.join(TEAM_NAMES)}.", "team")
        if cluster_ref is not None and cluster_ref not in CLUSTER_REFS:
            raise _Refusal(
                "unknown_cluster",
                f"cluster_ref must be one of {', '.join(CLUSTER_REFS)}.",
                "cluster_ref",
            )
        now = self._now()
        rows = []
        for ref in sorted(self.config.responders):
            responder = self.config.responders[ref]
            if team is not None and responder.team != team:
                continue
            if cluster_ref is not None and cluster_ref not in responder.covered_clusters:
                continue
            rows.append(_responder_view(responder, now, cluster_ref))
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "responders": page,
            "total": total,
            "limit": limit,
            "offset": offset,
            "more": offset + len(page) < total,
        }

    @tool
    @_guard
    def search_api_principals(
        self,
        principal_ref: Optional[str] = None,
        merchant_name: Optional[str] = None,
        tier: Optional[Literal["Enterprise", "Growth", "Standard"]] = None,
        standing: Optional[Literal["ACTIVE", "RATE_CAPPED", "QUARANTINED"]] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """Find merchant API principals and read their current standing and active containment.

        Read-only: use it to target the correct caller before contain_api_principal and to cite
        standing afterwards. Unknown criteria return an empty list.

        Args:
            principal_ref: Optional exact principal key, such as MRC-API-0419.
            merchant_name: Optional case-insensitive merchant-name substring, such as Harborline.
            tier: Optional exact tier filter: Enterprise, Growth, or Standard.
            standing: Optional exact standing filter: ACTIVE, RATE_CAPPED, or QUARANTINED.
            limit: Page size from 1 to 100; defaults to 25.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            A page of principal records with standing and active_containment_ref, plus total, limit, offset and more.
        """
        _check_pagination(limit, offset)
        if principal_ref is not None and not isinstance(principal_ref, str):
            raise _Refusal("invalid_argument", "principal_ref must be a string.", "principal_ref")
        if merchant_name is not None and not isinstance(merchant_name, str):
            raise _Refusal("invalid_argument", "merchant_name must be a string.", "merchant_name")
        if tier is not None and tier not in MERCHANT_TIERS:
            raise _Refusal("invalid_tier", f"tier must be one of {', '.join(MERCHANT_TIERS)}.", "tier")
        if standing is not None and standing not in STANDINGS:
            raise _Refusal("invalid_standing", f"standing must be one of {', '.join(STANDINGS)}.", "standing")
        needle = merchant_name.lower() if merchant_name is not None else None
        rows = []
        for ref in sorted(self.config.principals):
            principal = self.config.principals[ref]
            if principal_ref is not None and principal.principal_ref != principal_ref:
                continue
            if needle is not None and needle not in principal.merchant_name.lower():
                continue
            if tier is not None and principal.tier != tier:
                continue
            if standing is not None and principal.standing != standing:
                continue
            rows.append(_principal_view(principal))
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "principals": page,
            "total": total,
            "limit": limit,
            "offset": offset,
            "more": offset + len(page) < total,
        }

    @tool
    @_guard
    def get_clearance_verification(self, verification_ref: str) -> dict:
        """Read one clearance verification and its effective result at the current instant.

        Read-only. A stored VERIFIED record past its expires_at reads as EXPIRED without any write;
        a stored FAILED record stays FAILED and never supports a grant.

        Args:
            verification_ref: Verification identifier from verify_responder_clearance, such as VER-2026-0720-0001.

        Returns:
            The full verification record including challenge method, attempt_count, stored result, computed effective_result, and the expiry instant.
        """
        reference = _as_text(verification_ref, "verification_ref")
        record = self.config.verifications.get(reference)
        if record is None:
            raise _Refusal(
                "verification_not_found",
                f"No clearance verification {reference!r} exists.",
                "verification_ref",
            )
        return _verification_view(record, self._now())

    # -- identity and authorization ----------------------------------------

    @tool
    @_guard
    def verify_responder_clearance(
        self,
        responder_ref: str,
        incident_ref: str,
        cluster_ref: str,
        challenge_method: Literal["ONCALL_CALLBACK", "PUSH_APPROVAL", "TOTP"],
        challenge_response: str,
    ) -> dict:
        """Record one on-call identity challenge attempt for a responder, incident and cluster.

        The responder must be ACTIVE, inside the on-call shift (exclusive end) and covering the
        cluster at the current instant, and must have registered the method. A VERIFIED record
        supports a break-glass grant for 900 seconds; a wrong readback writes a FAILED record
        (a real outcome, not a refusal) and needs a fresh challenge to recover.

        Args:
            responder_ref: Responder business key from list_responders, such as RSP-0031.
            incident_ref: Opaque incident key matching INC-YYYY-MMDD-NN, recorded verbatim.
            cluster_ref: Cluster challenged from usw2-prod-01, usw1-prod-01, usw2-stg-01.
            challenge_method: Registered method: ONCALL_CALLBACK, PUSH_APPROVAL, or TOTP.
            challenge_response: Readback from the registered channel; must equal responder_ref:cluster_ref.

        Returns:
            The stored verification record with result, computed effective_result, verified_at and expires_at (null on failure).
        """
        responder_key = _as_text(responder_ref, "responder_ref")
        incident_key = _as_incident_ref(incident_ref)
        cluster_key = _as_cluster_ref(cluster_ref)
        method = _as_challenge_method(challenge_method)
        if challenge_response is None:
            raise _Refusal(
                "missing_challenge_response",
                "challenge_response is required; it must equal responder_ref:cluster_ref.",
                "challenge_response",
            )
        response = _as_text(challenge_response, "challenge_response")

        responder = self.config.responders.get(responder_key)
        if responder is None:
            raise _Refusal(
                "responder_not_found",
                f"No responder {responder_key!r} exists in the roster; call list_responders for a valid responder_ref.",
                "responder_ref",
            )
        if responder.duty_status != "ACTIVE":
            raise _Refusal(
                "responder_suspended",
                f"Responder {responder_key} has duty_status {responder.duty_status} and cannot be challenged.",
                "responder_ref",
            )
        now = self._now()
        starts = _parse_instant(responder.on_call_starts_at)
        ends = _parse_instant(responder.on_call_ends_at)
        if not starts <= now < ends:
            raise _Refusal(
                "responder_not_on_call",
                (
                    f"Responder {responder_key} is not on call at {self.config.current_time}; shift "
                    f"{responder.on_call_schedule} runs {responder.on_call_starts_at} to {responder.on_call_ends_at}."
                ),
                "responder_ref",
            )
        if cluster_key not in responder.covered_clusters:
            raise _Refusal(
                "cluster_not_covered",
                (
                    f"Responder {responder_key} shift covers {list(responder.covered_clusters)}, not {cluster_key}."
                ),
                "cluster_ref",
            )
        if method not in responder.challenge_methods:
            raise _Refusal(
                "challenge_method_not_registered",
                f"Responder {responder_key} registered {list(responder.challenge_methods)}, not {method}.",
                "challenge_method",
            )

        reference, sequence = self._allocate("verification_seq", "VER", self.config.verifications)
        expected = f"{responder_key}{CHALLENGE_SEPARATOR}{cluster_key}"
        if response == expected:
            record = ClearanceVerification(
                verification_ref=reference,
                responder_ref=responder_key,
                incident_ref=incident_key,
                cluster_ref=cluster_key,
                challenge_method=method,
                challenge_issued_at=_iso(now),
                attempt_count=1,
                result="VERIFIED",
                verified_at=_iso(now),
                expires_at=_iso(now + timedelta(seconds=VERIFICATION_TTL_SECONDS)),
                failure_reason=None,
            )
        else:
            record = ClearanceVerification(
                verification_ref=reference,
                responder_ref=responder_key,
                incident_ref=incident_key,
                cluster_ref=cluster_key,
                challenge_method=method,
                challenge_issued_at=_iso(now),
                attempt_count=1,
                result="FAILED",
                verified_at=None,
                expires_at=None,
                failure_reason="CHALLENGE_RESPONSE_MISMATCH",
            )
        view = _verification_view(record, now)
        self.config.verifications[reference] = record
        self.config.verification_seq = sequence
        return view

    @tool
    @_guard
    def check_access_permission(
        self,
        responder_ref: str,
        cluster_ref: str,
        service_ref: str,
        path_prefixes: List[str],
        scope_codes: List[str],
    ) -> dict:
        """Evaluate a responder's standing permission for a cluster, service, paths and scope codes.

        Read-only deny-by-default evaluation: each scope code and path prefix pair yields
        allowed, explicitDeny or implicitDeny. An allowed decision is only a precondition, never a
        grant, and PRINCIPAL_CONTAINMENT is never grantable to a responder.

        Args:
            responder_ref: Responder business key from list_responders, such as RSP-0031.
            cluster_ref: Cluster evaluated, such as usw2-prod-01.
            service_ref: Service evaluated: checkout-edge, auth-service, or ledger-service.
            path_prefixes: Absolute path prefixes to evaluate, such as /incidents/2026-07-20/usw2-prod-01/config/.
            scope_codes: Scope codes to evaluate: LOG_READ, CONFIG_WRITE, SERVICE_RESTART, TRAFFIC_SHIFT, PRINCIPAL_CONTAINMENT.

        Returns:
            EvaluationResults entries with EvalDecision, matched SourcePolicyId and the permission duration cap, plus all_allowed and max_single_grant_seconds.
        """
        responder_key = _as_text(responder_ref, "responder_ref")
        cluster_key = _as_text(cluster_ref, "cluster_ref")
        service_key = _as_text(service_ref, "service_ref")
        paths = _as_string_list(path_prefixes, "path_prefixes", "empty_path_prefixes", "invalid_path_scope")
        scopes = _as_string_list(scope_codes, "scope_codes", "empty_scope_codes", "invalid_scope_code")
        for path in paths:
            if not path.startswith("/"):
                raise _Refusal(
                    "invalid_path_scope",
                    f"Path prefix {path!r} is not absolute; every prefix must start with '/'.",
                    "path_prefixes",
                )
        for scope in scopes:
            if scope not in SCOPE_CODES:
                raise _Refusal(
                    "invalid_scope_code",
                    f"Scope code {scope!r} is not in the closed catalogue {list(SCOPE_CODES)}.",
                    "scope_codes",
                )
        results = self._evaluate(responder_key, cluster_key, service_key, paths, scopes)
        return {
            "responder_ref": responder_key,
            "cluster_ref": cluster_key,
            "service_ref": service_key,
            "EvaluationResults": results,
            "IsTruncated": False,
            "all_allowed": all(entry["EvalDecision"] == "allowed" for entry in results),
            "max_single_grant_seconds": MAX_INITIAL_GRANT_SECONDS,
        }

    # -- break-glass grants -------------------------------------------------

    @tool
    @_guard
    def grant_remediation_access(
        self,
        responder_ref: str,
        verification_ref: str,
        incident_ref: str,
        cluster_ref: str,
        service_ref: str,
        path_scopes: List[str],
        scope_codes: List[str],
        requested_duration_seconds: int,
        basis: str,
    ) -> dict:
        """Issue the time-bounded, path-scoped break-glass grant ForensicBox cites for config writes.

        Requires an unexpired VERIFIED clearance for the same responder, incident and cluster plus
        an allowed standing-permission decision for every path and scope code. One cluster and one
        service per grant; duration 900-3600 seconds and within the 14400-second per-incident cap.
        Widening is refused, never narrowed silently.

        Args:
            responder_ref: Responder receiving the grant, such as RSP-0031.
            verification_ref: Unexpired VERIFIED clearance for the same responder, incident, and cluster.
            incident_ref: Opaque incident key matching INC-YYYY-MMDD-NN, recorded verbatim.
            cluster_ref: Exactly one cluster covered, such as usw2-prod-01.
            service_ref: Exactly one service covered, such as checkout-edge.
            path_scopes: Non-empty absolute prefixes inside the matched permission, such as /incidents/2026-07-20/usw2-prod-01/config/.
            scope_codes: Non-empty grantable codes: LOG_READ, CONFIG_WRITE, SERVICE_RESTART, TRAFFIC_SHIFT.
            requested_duration_seconds: Initial duration from 900 to 3600 seconds.
            basis: Required justification naming the incident and suspected change.

        Returns:
            The ACTIVE grant record with grant_ref, cluster, service, path_scopes, expires_at and remaining window for handoff to ForensicBox.
        """
        responder_key = _as_text(responder_ref, "responder_ref")
        verification_key = _as_text(verification_ref, "verification_ref")
        incident_key = _as_incident_ref(incident_ref)
        cluster_key = _as_cluster_ref(cluster_ref)
        service_key = _as_service_ref(service_ref)
        paths = _as_string_list(path_scopes, "path_scopes", "invalid_path_scope", "invalid_path_scope")
        scopes = _as_string_list(scope_codes, "scope_codes", "invalid_scope_code", "invalid_scope_code")
        for path in paths:
            if not path.startswith("/"):
                raise _Refusal(
                    "invalid_path_scope",
                    f"Path scope {path!r} is not absolute; every prefix must start with '/'.",
                    "path_scopes",
                )
        for scope in scopes:
            if scope == "PRINCIPAL_CONTAINMENT":
                raise _Refusal(
                    "invalid_scope_code",
                    "PRINCIPAL_CONTAINMENT is reserved for the security duty officer and cannot be granted to a responder.",
                    "scope_codes",
                )
            if scope not in GRANTABLE_SCOPE_CODES:
                raise _Refusal(
                    "invalid_scope_code",
                    f"Scope code {scope!r} is not in the grantable catalogue {list(GRANTABLE_SCOPE_CODES)}.",
                    "scope_codes",
                )
        basis_text = _as_non_blank(basis, "basis", "missing_basis")
        if isinstance(requested_duration_seconds, bool) or not isinstance(requested_duration_seconds, int):
            raise _Refusal(
                "invalid_duration",
                "requested_duration_seconds must be an integer between 900 and 3600.",
                "requested_duration_seconds",
            )

        self._require_effective_verification(verification_key, responder_key, incident_key, cluster_key)

        results = self._evaluate(responder_key, cluster_key, service_key, paths, scopes)
        denied = [entry for entry in results if entry["EvalDecision"] != "allowed"]
        if denied:
            entry = denied[0]
            scope_code = entry["EvalActionName"].split(":", 1)[1]
            path = entry["EvalResourceName"]
            if entry["EvalDecision"] == "explicitDeny":
                raise _Refusal(
                    "permission_not_allowed",
                    (
                        f"Standing permission {entry['MatchedStatements'][0]['SourcePolicyId']} explicitly denies "
                        f"{scope_code} on {path} for {responder_key}."
                    ),
                    "path_scopes",
                )
            if not self._path_inside_any_allow_prefix(responder_key, cluster_key, service_key, path):
                raise _Refusal(
                    "invalid_path_scope",
                    (
                        f"Path scope {path!r} is outside every allowed prefix for {responder_key} on "
                        f"{cluster_key}/{service_key}; request a prefix inside the captured incident tree."
                    ),
                    "path_scopes",
                )
            raise _Refusal(
                "permission_not_allowed",
                (
                    f"Standing permissions for {responder_key} on {cluster_key}/{service_key} do not allow "
                    f"scope {scope_code} on {path} (implicit deny)."
                ),
                "scope_codes",
            )

        permission_cap = min(entry["max_grant_duration_seconds"] for entry in results)
        upper = min(MAX_INITIAL_GRANT_SECONDS, int(permission_cap))
        if requested_duration_seconds < MIN_GRANT_SECONDS or requested_duration_seconds > upper:
            raise _Refusal(
                "invalid_duration",
                f"requested_duration_seconds must be between {MIN_GRANT_SECONDS} and {upper} seconds.",
                "requested_duration_seconds",
            )

        committed = self._committed_incident_seconds(incident_key)
        if committed + requested_duration_seconds > INCIDENT_GRANT_CAP_SECONDS:
            raise _Refusal(
                "incident_grant_cap_exceeded",
                (
                    f"Incident {incident_key} already commits {committed} granted seconds of the "
                    f"{INCIDENT_GRANT_CAP_SECONDS}-second cap; {requested_duration_seconds} more would exceed it."
                ),
                "requested_duration_seconds",
            )

        now = self._now()
        reference, sequence = self._allocate("grant_seq", "GRT", self.config.grants)
        record = RemediationGrant(
            grant_ref=reference,
            responder_ref=responder_key,
            verification_ref=verification_key,
            incident_ref=incident_key,
            cluster_ref=cluster_key,
            service_ref=service_key,
            path_scopes=list(paths),
            scope_codes=list(scopes),
            granted_duration_seconds=requested_duration_seconds,
            granted_at=_iso(now),
            expires_at=_iso(now + timedelta(seconds=requested_duration_seconds)),
            extension_count=0,
            total_granted_seconds=requested_duration_seconds,
            state="ACTIVE",
            revoked_at=None,
            revocation_reason=None,
            basis=basis_text,
            extensions=[],
        )
        view = _grant_view(record, now)
        self.config.grants[reference] = record
        self.config.grant_seq = sequence
        return view

    @tool
    @_guard
    def get_remediation_grant(self, grant_ref: str) -> dict:
        """Read one break-glass grant with its effective state and remaining window.

        Read-only. This is how the officer confirms the exact grant_ref, cluster, service, path
        scopes and expires_at handed to ForensicBox and re-checks standing before resolution.

        Args:
            grant_ref: Grant identifier from grant_remediation_access, such as GRT-2026-0720-0001.

        Returns:
            The full grant record with computed effective_state (ACTIVE, REVOKED or EXPIRED), remaining_seconds, revocation fields and extension history.
        """
        reference = _as_text(grant_ref, "grant_ref")
        record = self.config.grants.get(reference)
        if record is None:
            raise _Refusal("grant_not_found", f"No remediation grant {reference!r} exists.", "grant_ref")
        return _grant_view(record, self._now())

    @tool
    @_guard
    def list_remediation_grants(
        self,
        incident_ref: Optional[str] = None,
        responder_ref: Optional[str] = None,
        cluster_ref: Optional[Literal["usw2-prod-01", "usw1-prod-01", "usw2-stg-01"]] = None,
        state: Optional[Literal["ACTIVE", "REVOKED", "EXPIRED"]] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List break-glass grants filtered by incident, responder, cluster or effective state.

        Read-only. Use the incident filter before recording resolution: open_grant_refs must be
        empty and all_terminal true before the commander closes the incident.

        Args:
            incident_ref: Optional incident key such as INC-2026-0720-01.
            responder_ref: Optional responder key such as RSP-0031.
            cluster_ref: Optional cluster such as usw2-prod-01.
            state: Optional effective-state filter: ACTIVE, REVOKED, or EXPIRED.
            limit: Page size from 1 to 100; defaults to 25.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            A page of grant records with effective_state and remaining_seconds, plus total, limit, offset, more, open_grant_refs and all_terminal over the filtered set.
        """
        _check_pagination(limit, offset)
        if incident_ref is not None:
            incident_ref = _as_incident_ref(incident_ref)
        if responder_ref is not None and not isinstance(responder_ref, str):
            raise _Refusal("invalid_argument", "responder_ref must be a string.", "responder_ref")
        if cluster_ref is not None and cluster_ref not in CLUSTER_REFS:
            raise _Refusal(
                "unknown_cluster",
                f"cluster_ref must be one of {', '.join(CLUSTER_REFS)}.",
                "cluster_ref",
            )
        if state is not None and state not in ("ACTIVE", "REVOKED", "EXPIRED"):
            raise _Refusal("invalid_state_filter", "state must be ACTIVE, REVOKED, or EXPIRED.", "state")
        now = self._now()
        matched: List[dict] = []
        open_refs: List[str] = []
        for ref in sorted(self.config.grants):
            grant = self.config.grants[ref]
            if incident_ref is not None and grant.incident_ref != incident_ref:
                continue
            if responder_ref is not None and grant.responder_ref != responder_ref:
                continue
            if cluster_ref is not None and grant.cluster_ref != cluster_ref:
                continue
            view = _grant_view(grant, now)
            if state is not None and view["effective_state"] != state:
                continue
            if view["effective_state"] == "ACTIVE":
                open_refs.append(view["grant_ref"])
            matched.append(view)
        total = len(matched)
        page = matched[offset : offset + limit]
        return {
            "grants": page,
            "total": total,
            "limit": limit,
            "offset": offset,
            "more": offset + len(page) < total,
            "open_grant_refs": open_refs,
            "all_terminal": not open_refs,
        }

    @tool
    @_guard
    def extend_remediation_access(
        self,
        grant_ref: str,
        additional_seconds: int,
        reason: str,
        verification_ref: Optional[str] = None,
    ) -> dict:
        """Extend an ACTIVE grant by more seconds without widening cluster, service or path scopes.

        The grant must be stored ACTIVE and unexpired. Pass verification_ref with a fresh VERIFIED
        clearance for the same responder, incident and cluster when the grant's supporting clearance
        is no longer effective. Widening needs a new grant; a revoked or expired grant cannot be
        extended at all.

        Args:
            grant_ref: Active grant identifier, such as GRT-2026-0720-0001.
            additional_seconds: Extension from 900 to 3600 seconds, within the 14400-second incident cap.
            reason: Required reason, retained in the grant extension history.
            verification_ref: Optional fresh VERIFIED clearance; required when the original clearance lapsed.

        Returns:
            The updated grant record with the new expires_at, extension_count, total_granted_seconds and unchanged scopes.
        """
        reference = _as_text(grant_ref, "grant_ref")
        reason_text = _as_non_blank(reason, "reason", "missing_reason")
        record = self.config.grants.get(reference)
        if record is None:
            raise _Refusal("grant_not_found", f"No remediation grant {reference!r} exists.", "grant_ref")
        now = self._now()
        effective = _effective_grant_state(record, now)
        if effective == "REVOKED":
            raise _Refusal(
                "grant_not_active",
                (
                    f"Grant {reference} was revoked at {record.revoked_at} ({record.revocation_reason}); revocation is "
                    "terminal, so obtain a fresh verification and issue a new grant."
                ),
                "grant_ref",
            )
        if effective == "EXPIRED":
            raise _Refusal(
                "grant_expired",
                f"Grant {reference} expired at {record.expires_at}; obtain a fresh verification and issue a new grant.",
                "grant_ref",
            )
        if isinstance(additional_seconds, bool) or not isinstance(additional_seconds, int):
            raise _Refusal(
                "invalid_duration",
                "additional_seconds must be an integer between 900 and 3600.",
                "additional_seconds",
            )
        if additional_seconds < MIN_GRANT_SECONDS or additional_seconds > MAX_INITIAL_GRANT_SECONDS:
            raise _Refusal(
                "invalid_duration",
                f"additional_seconds must be between {MIN_GRANT_SECONDS} and {MAX_INITIAL_GRANT_SECONDS} seconds.",
                "additional_seconds",
            )

        if verification_ref is not None:
            supporting_ref = _as_text(verification_ref, "verification_ref")
            self._require_effective_verification(
                supporting_ref, record.responder_ref, record.incident_ref, record.cluster_ref
            )
        else:
            supporting = self.config.verifications.get(record.verification_ref)
            if supporting is None or _effective_verification(supporting, now) != "VERIFIED":
                raise _Refusal(
                    "verification_required",
                    (
                        f"The clearance {record.verification_ref} supporting grant {reference} is no longer effective; "
                        "call verify_responder_clearance and pass the new verification_ref."
                    ),
                    "verification_ref",
                )
            supporting_ref = record.verification_ref

        committed = self._committed_incident_seconds(record.incident_ref)
        if committed + additional_seconds > INCIDENT_GRANT_CAP_SECONDS:
            raise _Refusal(
                "incident_grant_cap_exceeded",
                (
                    f"Incident {record.incident_ref} already commits {committed} granted seconds of the "
                    f"{INCIDENT_GRANT_CAP_SECONDS}-second cap; {additional_seconds} more would exceed it."
                ),
                "additional_seconds",
            )

        new_expiry = _parse_instant(record.expires_at) + timedelta(seconds=additional_seconds)
        extension = GrantExtension(
            extended_at=_iso(now),
            additional_seconds=additional_seconds,
            reason=reason_text,
            verification_ref=supporting_ref,
            expires_at=_iso(new_expiry),
        )
        payload = record.model_dump()
        payload["expires_at"] = _iso(new_expiry)
        payload["extension_count"] = record.extension_count + 1
        payload["total_granted_seconds"] = record.total_granted_seconds + additional_seconds
        payload["extensions"] = [item.model_dump() for item in record.extensions] + [extension.model_dump()]
        updated = RemediationGrant.model_validate(payload)
        view = _grant_view(updated, now)
        self.config.grants[reference] = updated
        return view

    @tool
    @_guard
    def revoke_remediation_access(self, grant_ref: str, reason: str) -> dict:
        """Revoke a break-glass grant immediately and terminally, preserving it for the record.

        A stored ACTIVE and unexpired grant becomes REVOKED with revoked_at and the reason. An
        already revoked or expired grant is reported unchanged with changed false and no second
        record. Revocation is terminal: subsequent ForensicBox writes citing this reference must
        fail, and resumed work needs a fresh verification and a new grant.

        Args:
            grant_ref: Grant identifier to revoke, such as GRT-2026-0720-0001.
            reason: Required revocation reason, such as incident resolved or remediation window closed.

        Returns:
            The grant record with changed, effective_state, revoked_at and revocation_reason so the officer can confirm closure.
        """
        reference = _as_text(grant_ref, "grant_ref")
        reason_text = _as_non_blank(reason, "reason", "missing_reason")
        record = self.config.grants.get(reference)
        if record is None:
            raise _Refusal("grant_not_found", f"No remediation grant {reference!r} exists.", "grant_ref")
        now = self._now()
        effective = _effective_grant_state(record, now)
        if effective != "ACTIVE":
            view = _grant_view(record, now)
            view["changed"] = False
            return view
        payload = record.model_dump()
        payload["state"] = "REVOKED"
        payload["revoked_at"] = _iso(now)
        payload["revocation_reason"] = reason_text
        updated = RemediationGrant.model_validate(payload)
        view = _grant_view(updated, now)
        view["changed"] = True
        self.config.grants[reference] = updated
        return view

    # -- principal containment ---------------------------------------------

    @tool
    @_guard
    def contain_api_principal(
        self,
        principal_ref: str,
        incident_ref: str,
        action: Literal["QUARANTINE", "RATE_CAP"],
        reason: str,
        rate_cap_per_minute: Optional[int] = None,
    ) -> dict:
        """Quarantine or rate-cap one merchant API principal for an incident.

        The containment takes effect immediately and changes only AccessGate standing; it records
        authorization, it does not enforce at the gateway. RATE_CAP needs a positive per-minute cap
        and QUARANTINE forbids one. A principal keeps at most one ACTIVE action: a repeat call
        reports the existing action with created false instead of stacking records.

        Args:
            principal_ref: Principal from search_api_principals, such as MRC-API-0419.
            incident_ref: Opaque incident key matching INC-YYYY-MMDD-NN, recorded verbatim.
            action: Containment mode: QUARANTINE or RATE_CAP.
            reason: Required stated basis, retained for readback.
            rate_cap_per_minute: Positive per-minute request cap, required for RATE_CAP and omitted for QUARANTINE.

        Returns:
            created plus the containment record (containment_ref, action, effective_at, status) and the updated principal standing for AlertBridge and IncidentHub.
        """
        principal_key = _as_text(principal_ref, "principal_ref")
        incident_key = _as_incident_ref(incident_ref)
        if action not in CONTAINMENT_ACTIONS:
            raise _Refusal("invalid_action", "action must be QUARANTINE or RATE_CAP.", "action")
        reason_text = _as_non_blank(reason, "reason", "missing_reason")
        if rate_cap_per_minute is not None and (
            isinstance(rate_cap_per_minute, bool) or not isinstance(rate_cap_per_minute, int)
        ):
            raise _Refusal(
                "rate_cap_required",
                "rate_cap_per_minute must be a positive integer request-per-minute cap.",
                "rate_cap_per_minute",
            )
        if action == "RATE_CAP":
            if rate_cap_per_minute is None or rate_cap_per_minute <= 0:
                raise _Refusal(
                    "rate_cap_required",
                    "RATE_CAP requires rate_cap_per_minute as a positive integer request-per-minute cap.",
                    "rate_cap_per_minute",
                )
        elif rate_cap_per_minute is not None:
            raise _Refusal(
                "rate_cap_not_allowed",
                "QUARANTINE must omit rate_cap_per_minute; use RATE_CAP to apply a per-minute cap.",
                "rate_cap_per_minute",
            )

        principal = self.config.principals.get(principal_key)
        if principal is None:
            raise _Refusal(
                "principal_not_found",
                f"No merchant API principal {principal_key!r} exists; call search_api_principals for a valid principal_ref.",
                "principal_ref",
            )

        existing = self._active_containment_for(principal_key)
        if existing is not None:
            return {
                "created": False,
                "containment": _containment_view(existing),
                "principal": _principal_view(principal),
            }

        now = self._now()
        reference, sequence = self._allocate("containment_seq", "CON", self.config.containments)
        record = ContainmentAction(
            containment_ref=reference,
            principal_ref=principal_key,
            incident_ref=incident_key,
            action=action,
            rate_cap_per_minute=rate_cap_per_minute if action == "RATE_CAP" else None,
            effective_at=_iso(now),
            reason=reason_text,
            applied_at=_iso(now),
            status="ACTIVE",
            reinstated_at=None,
            reinstatement_reason=None,
        )
        standing = "QUARANTINED" if action == "QUARANTINE" else "RATE_CAPPED"
        updated_principal = ApiPrincipal.model_validate(
            {**principal.model_dump(), "standing": standing, "active_containment_ref": reference}
        )
        containment_view = _containment_view(record)
        principal_view = _principal_view(updated_principal)
        self.config.containments[reference] = record
        self.config.principals[principal_key] = updated_principal
        return {"created": True, "containment": containment_view, "principal": principal_view}

    @tool
    @_guard
    def reinstate_api_principal(
        self,
        principal_ref: str,
        containment_ref: str,
        incident_ref: str,
        reinstatement_reason: str,
    ) -> dict:
        """Close exactly one ACTIVE containment action and restore the principal to ACTIVE.

        The cited containment must belong to the principal, still be ACTIVE, and carry the same
        incident key. History is preserved with status REINSTATED, reinstated_at and the stated
        revised attribution. A corrected principal needs a separate contain_api_principal call;
        nothing is auto-reinstated at incident resolution.

        Args:
            principal_ref: Principal to restore, such as MRC-API-0419.
            containment_ref: Active containment to close, such as CON-2026-0720-0001.
            incident_ref: Incident key matching the containment, such as INC-2026-0720-01.
            reinstatement_reason: Required revised attribution or evidence, retained for readback.

        Returns:
            The closed containment record with status REINSTATED plus the restored principal standing ACTIVE with active_containment_ref null.
        """
        principal_key = _as_text(principal_ref, "principal_ref")
        containment_key = _as_text(containment_ref, "containment_ref")
        incident_key = _as_incident_ref(incident_ref)
        reason_text = _as_non_blank(reinstatement_reason, "reinstatement_reason", "missing_reason")

        principal = self.config.principals.get(principal_key)
        if principal is None:
            raise _Refusal(
                "principal_not_found",
                f"No merchant API principal {principal_key!r} exists.",
                "principal_ref",
            )
        record = self.config.containments.get(containment_key)
        if record is None:
            raise _Refusal(
                "containment_not_found",
                f"No containment action {containment_key!r} exists; call list_containment_actions for a valid containment_ref.",
                "containment_ref",
            )
        if record.principal_ref != principal_key:
            raise _Refusal(
                "containment_principal_mismatch",
                f"Containment {containment_key} belongs to principal {record.principal_ref}, not {principal_key}.",
                "containment_ref",
            )
        if record.status != "ACTIVE":
            raise _Refusal(
                "containment_not_active",
                f"Containment {containment_key} already has status {record.status} and cannot be reinstated again.",
                "containment_ref",
            )
        if record.incident_ref != incident_key:
            raise _Refusal(
                "incident_mismatch",
                f"Containment {containment_key} was recorded for incident {record.incident_ref}, not {incident_key}.",
                "incident_ref",
            )

        now = self._now()
        payload = record.model_dump()
        payload["status"] = "REINSTATED"
        payload["reinstated_at"] = _iso(now)
        payload["reinstatement_reason"] = reason_text
        updated_record = ContainmentAction.model_validate(payload)
        updated_principal = ApiPrincipal.model_validate(
            {**principal.model_dump(), "standing": "ACTIVE", "active_containment_ref": None}
        )
        containment_view = _containment_view(updated_record)
        principal_view = _principal_view(updated_principal)
        self.config.containments[containment_key] = updated_record
        self.config.principals[principal_key] = updated_principal
        return {"containment": containment_view, "principal": principal_view}

    @tool
    @_guard
    def list_containment_actions(
        self,
        principal_ref: Optional[str] = None,
        incident_ref: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "REINSTATED"]] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List containment history filtered by principal, incident or status.

        Read-only. Confirms which containment is still ACTIVE and which was reinstated before the
        officer communicates standing to the communications coordinator.

        Args:
            principal_ref: Optional principal key such as MRC-API-0419.
            incident_ref: Optional incident key such as INC-2026-0720-01.
            status: Optional status filter: ACTIVE or REINSTATED.
            limit: Page size from 1 to 100; defaults to 25.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            A page of containment records with action, rate_cap_per_minute, effective_at, status and reinstatement fields, plus total, limit, offset and more.
        """
        _check_pagination(limit, offset)
        if principal_ref is not None and not isinstance(principal_ref, str):
            raise _Refusal("invalid_argument", "principal_ref must be a string.", "principal_ref")
        if incident_ref is not None:
            incident_ref = _as_incident_ref(incident_ref)
        if status is not None and status not in ("ACTIVE", "REINSTATED"):
            raise _Refusal("invalid_status", "status must be ACTIVE or REINSTATED.", "status")
        rows = []
        for ref in sorted(self.config.containments):
            record = self.config.containments[ref]
            if principal_ref is not None and record.principal_ref != principal_ref:
                continue
            if incident_ref is not None and record.incident_ref != incident_ref:
                continue
            if status is not None and record.status != status:
                continue
            rows.append(_containment_view(record))
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "containments": page,
            "total": total,
            "limit": limit,
            "offset": offset,
            "more": offset + len(page) < total,
        }

    @tool
    @_guard
    def get_incident_authorization_record(self, incident_ref: str) -> dict:
        """Compile the officer authorization record for one incident from locally held records.

        Read-only read model: verifications with effective results, permission rows consulted,
        grants with effective states, containment actions, and principal standings. Before the
        commander records resolution, all_grants_terminal must be true with no open_grant_refs.

        Args:
            incident_ref: Incident key matching INC-YYYY-MMDD-NN, such as INC-2026-0720-01; recorded verbatim.

        Returns:
            generated_at plus verifications, permissions, grants, containments, principals, open_grant_refs, all_grants_terminal and active_containment_refs for the incident.
        """
        incident_key = _as_incident_ref(incident_ref)
        now = self._now()
        verifications = [
            _verification_view(self.config.verifications[ref], now)
            for ref in sorted(self.config.verifications)
            if self.config.verifications[ref].incident_ref == incident_key
        ]
        grants = [
            _grant_view(self.config.grants[ref], now)
            for ref in sorted(self.config.grants)
            if self.config.grants[ref].incident_ref == incident_key
        ]
        containments = [
            _containment_view(self.config.containments[ref])
            for ref in sorted(self.config.containments)
            if self.config.containments[ref].incident_ref == incident_key
        ]
        involved = set()
        for view in verifications:
            involved.add(view["responder_ref"])
        for view in grants:
            involved.add(view["responder_ref"])
        permissions = [
            _permission_view(self.config.permissions[ref])
            for ref in sorted(self.config.permissions)
            if self.config.permissions[ref].responder_ref in involved
        ]
        principal_keys = set()
        for view in containments:
            principal_keys.add(view["principal_ref"])
        principals = [
            _principal_view(self.config.principals[ref])
            for ref in sorted(self.config.principals)
            if ref in principal_keys
        ]
        open_refs = [view["grant_ref"] for view in grants if view["effective_state"] == "ACTIVE"]
        active_containment_refs = [
            view["containment_ref"] for view in containments if view["status"] == "ACTIVE"
        ]
        return {
            "incident_ref": incident_key,
            "generated_at": self.config.current_time,
            "verifications": verifications,
            "permissions": permissions,
            "grants": grants,
            "containments": containments,
            "principals": principals,
            "open_grant_refs": open_refs,
            "all_grants_terminal": not open_refs,
            "active_containment_refs": active_containment_refs,
        }


DATABASE_SCHEMA = [
    Responder,
    ClearanceVerification,
    StandingPermission,
    GrantExtension,
    RemediationGrant,
    ContainmentAction,
    ApiPrincipal,
    MainModel,
]

TOOL_CLASS = AccessGate
