"""TrustGate — Harborlight brand-security containment and enforcement-clearance console."""

from __future__ import annotations

import base64
import math
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


CAMPAIGN_REF = "CMP-2026-Q3-LUMEN"
OPENING_INSTANT = "2026-07-20T13:00:00+00:00"
INCIDENT_INSTANT = "2026-07-20T12:30:00+00:00"
YEAR_TAG = "2026"

HEX_RE = re.compile(r"^[0-9a-f]{12,64}$")
LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
TOKEN_RE = re.compile(r"[a-z0-9]+")
HANDLE_CLEAN_RE = re.compile(r"[^a-z0-9_]+")

PLATFORMS = ("instagram", "tiktok", "x", "youtube", "facebook")
DOMAIN_CATEGORIES = ("phishing", "malware", "unwanted_software", "counterfeit_store")
PURPOSES = ("evidence_bundling", "takedown_filing", "crisis_publishing")
EVIDENCE_SOURCES = ("assetbox", "pulsestudio", "reachcalc", "trustgate_manual")
RELEASE_REASONS = ("mistaken_sweep", "authorized_partner", "insufficient_evidence", "incident_closed", "other")
REVOKE_REASONS = (
    "mistaken_sweep",
    "scope_narrowed",
    "incident_closed",
    "subject_released",
    "authority_lapsed",
    "other",
)
VERIFY_ACTIONS = (
    "quarantine_account",
    "flag_domain",
    "reinstate_account",
    "release_domain",
    "evidence_bundling",
    "takedown_filing",
)
ACTION_ROLE = {
    "quarantine_account": "brand_security_reviewer",
    "flag_domain": "brand_security_reviewer",
    "reinstate_account": "brand_security_reviewer",
    "release_domain": "brand_security_reviewer",
    "evidence_bundling": "brand_security_reviewer",
    "takedown_filing": "ip_counsel",
}
KIND_ORDER = {"account": 0, "domain": 1, "clearance": 2, "verification": 3, "evidence": 4}

ROSTER_SUBJECTS: Dict[str, Dict[str, Union[str, List[str]]]] = {
    "REV-SEC-112": {
        "subject_role": "brand_security_reviewer",
        "entitled_actions": [
            "quarantine_account",
            "flag_domain",
            "reinstate_account",
            "release_domain",
            "evidence_bundling",
        ],
        "roster_valid_until": "2026-12-31",
    },
    "CNSL-IP-07": {
        "subject_role": "ip_counsel",
        "entitled_actions": ["takedown_filing"],
        "roster_valid_until": "2026-12-31",
    },
    "REV-SEC-088": {
        "subject_role": "brand_security_reviewer",
        "entitled_actions": [
            "quarantine_account",
            "flag_domain",
            "reinstate_account",
            "release_domain",
            "evidence_bundling",
        ],
        "roster_valid_until": "2026-06-30",
    },
}

CONFUSABLES = {
    "0": "o",
    "1": "l",
    "3": "e",
    "4": "a",
    "5": "s",
    "7": "t",
    "8": "b",
    "$": "s",
    "!": "i",
}


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    payload = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("instant must carry a timezone offset")
    return parsed.astimezone(timezone.utc)


def _format_instant(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _handle_exact(handle: str) -> str:
    """Lowercased, @-stripped, trimmed handle with no confusable folding; the exact-identity key."""
    text = unicodedata.normalize("NFKC", handle).strip()
    text = text.lstrip("@").strip()
    return text.lower()


def _handle_confusable(handle: str) -> str:
    """Lowercased, @-stripped, confusable-folded handle; used only to detect lookalike resemblance."""
    exact = _handle_exact(handle)
    folded = "".join(CONFUSABLES.get(ch, ch) for ch in exact)
    return HANDLE_CLEAN_RE.sub("", folded)


def _canonical_domain(raw: str) -> str:
    text = unicodedata.normalize("NFKC", raw).strip()
    if "://" in text:
        text = text.split("://", 1)[1]
    for sep in ("/", "?", "#"):
        index = text.find(sep)
        if index != -1:
            text = text[:index]
    if "@" in text:
        text = text.rsplit("@", 1)[1]
    if text.count(":") == 1:
        host, port = text.split(":", 1)
        if port.isdigit():
            text = host
    text = text.strip().rstrip(".").lower()
    if not text:
        raise ValueError("empty host")
    labels = text.split(".")
    if len(labels) < 2:
        raise ValueError("host needs at least two labels")
    out: List[str] = []
    for label in labels:
        if not label:
            raise ValueError("empty label")
        if any(ord(ch) > 127 for ch in label):
            try:
                label = label.encode("idna").decode("ascii")
            except UnicodeError as exc:  # pragma: no cover - defensive
                raise ValueError("invalid internationalized label") from exc
        if not LABEL_RE.match(label):
            raise ValueError(f"invalid label {label}")
        out.append(label)
    host = ".".join(out)
    if len(host) > 253:
        raise ValueError("host too long")
    return host


def _tokenize(text: str) -> List[str]:
    return TOKEN_RE.findall(text.lower())


def _flatten(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return " ".join(_flatten(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return " ".join(_flatten(item) for item in value)
    if value is None:
        return ""
    return str(value)


def _clearance_status(clearance: "EnforcementClearance", now_text: str) -> str:
    if clearance.revoked_at:
        return "revoked"
    if _parse_instant(now_text) >= _parse_instant(clearance.expires_at):
        return "expired"
    return "active"


class AssetRef(BaseModel):
    asset_id: str = Field(description="Shared asset identifier, e.g. ASSET-VID-0304.")
    sha256_prefix: str = Field(
        pattern=r"^[0-9a-f]{12,64}$",
        description="12-64 lowercase hex characters of the asset SHA-256 digest.",
    )


class ImpersonatorAccount(BaseModel):
    account_ref: str = Field(description="Shared opaque account identifier, e.g. IMP-ACC-901.")
    handle_display: str = Field(description="Public handle including @, e.g. @lumen_audio_drop.")
    handle_exact: str = Field(
        description="Lowercased, @-stripped, trimmed handle with no confusable folding; the exact-identity key."
    )
    handle_confusable: str = Field(
        description="Lowercased, @-stripped, confusable-folded handle; used only to detect lookalike resemblance."
    )
    lookalike_of: Optional[str] = Field(
        default=None,
        description="Display handle of the verified brand handle this handle resembles; informational only.",
    )
    platform: Literal["instagram", "tiktok", "x", "youtube", "facebook"] = Field(
        description="Local platform label."
    )
    impersonated_handle: str = Field(description="Verified brand handle being mimicked.")
    campaign_ref: str = Field(description="Campaign reference.")
    asset_refs: List[AssetRef] = Field(default_factory=list, description="Copied assets cited.")
    status: Literal["observed", "quarantined", "reinstated"] = Field(
        default="observed", description="Containment lifecycle state."
    )
    first_observed_at: str = Field(description="ISO 8601 instant first observed.")
    quarantined_at: Optional[str] = Field(default=None, description="ISO 8601 quarantine instant.")
    quarantined_by_authority_ref: Optional[str] = Field(
        default=None, description="Verification ref that authorized quarantine."
    )
    reinstated_at: Optional[str] = Field(default=None, description="ISO 8601 reinstatement instant.")
    reinstatement_reason_code: Optional[
        Literal["mistaken_sweep", "authorized_partner", "insufficient_evidence", "incident_closed", "other"]
    ] = Field(default=None, description="Reason code recorded on reinstatement.")
    reinstate_rationale: Optional[str] = Field(default=None, description="Operator rationale on reinstatement.")
    reinstate_authority_ref: Optional[str] = Field(
        default=None, description="Verification ref that authorized reinstatement."
    )
    evidence_refs: List[str] = Field(default_factory=list, description="EvidenceCitation citation_id values.")
    platform_report_reference: Optional[str] = Field(
        default=None, description="Opaque platform referral reference; not a platform removal."
    )


class MaliciousDomain(BaseModel):
    domain_canonical: str = Field(description="Lowercase IDNA A-label host, canonical form.")
    category: Literal["phishing", "malware", "unwanted_software", "counterfeit_store"] = Field(
        description="Threat category."
    )
    status: Literal["observed", "flagged", "released"] = Field(
        default="observed", description="Domain containment lifecycle state."
    )
    campaign_ref: str = Field(description="Campaign reference.")
    associated_account_refs: List[str] = Field(
        default_factory=list, description="ImpersonatorAccount refs associated with the domain."
    )
    first_seen_at: str = Field(description="ISO 8601 instant first seen.")
    flagged_at: Optional[str] = Field(default=None, description="ISO 8601 flag instant.")
    flagged_by_authority_ref: Optional[str] = Field(
        default=None, description="Verification ref that authorized the flag."
    )
    released_at: Optional[str] = Field(default=None, description="ISO 8601 release instant.")
    release_reason_code: Optional[
        Literal["mistaken_sweep", "authorized_partner", "insufficient_evidence", "incident_closed", "other"]
    ] = Field(default=None, description="Reason code recorded on release.")
    release_rationale: Optional[str] = Field(default=None, description="Operator rationale on release.")
    release_authority_ref: Optional[str] = Field(
        default=None, description="Verification ref that authorized the release."
    )
    evidence_refs: List[str] = Field(default_factory=list, description="EvidenceCitation citation_id values.")


class ClearanceVerification(BaseModel):
    verification_ref: str = Field(description="Local identifier, e.g. CV-2026-0001.")
    subject_ref: str = Field(description="Roster subject, e.g. REV-SEC-112 or CNSL-IP-07.")
    subject_role: Optional[Literal["brand_security_reviewer", "ip_counsel"]] = Field(
        default=None, description="Roster role; null when no roster match exists."
    )
    requested_actions: List[str] = Field(description="Actions the officer asked to rely on.")
    result: Literal["verified", "no_match", "expired", "out_of_scope", "role_mismatch"] = Field(
        description="Roster check outcome."
    )
    entitlements: List[str] = Field(default_factory=list, description="Actions the subject is entitled to.")
    roster_valid_until: Optional[str] = Field(default=None, description="Roster expiry date, e.g. 2026-12-31.")
    verified_at: str = Field(description="ISO 8601 instant the check was recorded.")
    verification_valid_until: Optional[str] = Field(
        default=None, description="ISO 8601 instant 24 hours after verified_at; null on failure."
    )
    campaign_ref: str = Field(description="Campaign scope supplied by the operator.")


class BrandPermission(BaseModel):
    handle: str = Field(description="Verified brand handle including @, e.g. @lumen_audio.")
    handle_exact: str = Field(
        description="Lowercased, @-stripped, trimmed handle with no confusable folding; the only key that authorizes."
    )
    handle_confusable: str = Field(
        description="Lowercased, @-stripped, confusable-folded handle; compared only to detect lookalike submissions."
    )
    platform: Literal["instagram", "tiktok", "x", "youtube", "facebook"] = Field(
        description="Local platform label."
    )
    platform_verification_reference: str = Field(description="Opaque platform verification reference.")
    permitted_actions: List[Literal["publish_as_brand", "authorize_enforcement"]] = Field(
        description="Actions this verified handle may authorize."
    )
    campaign_scope: List[str] = Field(description="Campaign references where the handle may act.")
    status: Literal["active", "suspended"] = Field(description="Reference record status.")


class SubjectScope(BaseModel):
    account_refs: List[str] = Field(default_factory=list, description="Quarantined account refs in scope.")
    domains: List[str] = Field(default_factory=list, description="Flagged canonical domains in scope.")
    asset_refs: List[AssetRef] = Field(default_factory=list, description="Assets covered by the clearance.")
    handles: List[str] = Field(default_factory=list, description="Verified brand handles covered.")


class ExtensionEntry(BaseModel):
    extended_at: str = Field(description="ISO 8601 instant of the extension.")
    previous_expires_at: str = Field(description="Expiry before the extension.")
    new_expires_at: str = Field(description="Expiry after the extension.")
    reason: str = Field(description="Operator reason preserved in history.")
    authority_refs: List[str] = Field(
        default_factory=list, description="Fresh verification refs supplied with the extension."
    )


class NarrowingEntry(BaseModel):
    narrowed_at: str = Field(description="ISO 8601 instant of the narrowing.")
    previous_version: int = Field(description="Version before narrowing.")
    new_version: int = Field(description="Version after narrowing.")
    previous_purposes: List[str] = Field(description="Purposes before narrowing.")
    previous_subject_scope: SubjectScope = Field(description="Scope before narrowing.")
    new_purposes: List[str] = Field(description="Purposes after narrowing.")
    new_subject_scope: SubjectScope = Field(description="Scope after narrowing.")
    reason: str = Field(description="Operator reason preserved in history.")


class EnforcementClearance(BaseModel):
    clearance_ref: str = Field(description="Local citable identifier, e.g. CLR-2026-0001.")
    campaign_ref: str = Field(description="Campaign reference.")
    purposes: List[Literal["evidence_bundling", "takedown_filing", "crisis_publishing"]] = Field(
        description="Authorized purposes."
    )
    subject_scope: SubjectScope = Field(description="Accounts, domains, assets, and handles covered.")
    authority_refs: List[str] = Field(default_factory=list, description="Backing verification refs.")
    evidence_refs: List[str] = Field(default_factory=list, description="EvidenceCitation citation_id values.")
    granted_at: str = Field(description="ISO 8601 instant of grant.")
    expires_at: str = Field(description="ISO 8601 instant of expiry.")
    version: int = Field(default=1, description="Clearance version; narrowing increments it.")
    extension_history: List[ExtensionEntry] = Field(default_factory=list)
    narrowing_history: List[NarrowingEntry] = Field(default_factory=list)
    revoked_at: Optional[str] = Field(default=None, description="ISO 8601 revocation instant.")
    revoke_reason_code: Optional[
        Literal[
            "mistaken_sweep",
            "scope_narrowed",
            "incident_closed",
            "subject_released",
            "authority_lapsed",
            "other",
        ]
    ] = Field(default=None, description="Reason code recorded on revocation.")
    revoke_rationale: Optional[str] = Field(default=None, description="Operator rationale on revocation.")
    superseded_by_ref: Optional[str] = Field(
        default=None, description="Later clearance_ref that replaced this record."
    )
    conditions: Optional[str] = Field(default=None, description="Downstream conditions to respect.")


class EvidenceCitation(BaseModel):
    citation_id: str = Field(description="Local identifier, e.g. EVC-2026-0001.")
    campaign_ref: str = Field(description="Campaign reference.")
    source_system: Literal["assetbox", "pulsestudio", "reachcalc", "trustgate_manual"] = Field(
        description="Member system that produced the evidence."
    )
    reference: str = Field(description="Bundle ref, workspace path, capture id, mention id, or statement id.")
    sha256_prefix: Optional[str] = Field(default=None, description="Optional 12-64 hex SHA-256 prefix.")
    captured_at: Optional[str] = Field(default=None, description="Optional ISO 8601 capture instant.")
    asset_refs: List[AssetRef] = Field(default_factory=list, description="Assets cited by the evidence.")
    cited_at: str = Field(description="ISO 8601 instant the citation was registered.")


class EnforcementAction(BaseModel):
    action_id: str = Field(description="Local identifier, e.g. ACT-2026-0001.")
    action_kind: Literal[
        "verify_clearance",
        "cite_evidence",
        "quarantine_account",
        "flag_domain",
        "reinstate_account",
        "release_domain",
        "grant_clearance",
        "extend_clearance",
        "narrow_clearance",
        "revoke_clearance",
    ] = Field(description="Audit action kind.")
    campaign_ref: str = Field(description="Campaign reference.")
    subject_ref: str = Field(description="Record the action targeted.")
    subject_type: Literal["account", "domain", "clearance", "verification", "evidence"] = Field(
        description="Kind of record the action targeted."
    )
    occurred_at: str = Field(description="ISO 8601 instant of the action.")
    authority_ref: Optional[str] = Field(default=None, description="Verification ref relied upon.")
    evidence_refs: List[str] = Field(default_factory=list, description="Evidence citation ids relied upon.")
    resulting_status: Optional[str] = Field(default=None, description="Status after the action.")
    related_ref: Optional[str] = Field(default=None, description="Related record reference, when any.")


def _default_brand_permissions() -> Dict[str, BrandPermission]:
    rows = [
        BrandPermission(
            handle="@harborlight_hq",
            handle_exact="harborlight_hq",
            handle_confusable="harborlight_hq",
            platform="instagram",
            platform_verification_reference="BVP-2026-0041",
            permitted_actions=["publish_as_brand", "authorize_enforcement"],
            campaign_scope=[CAMPAIGN_REF],
            status="active",
        ),
        BrandPermission(
            handle="@lumen_audio",
            handle_exact="lumen_audio",
            handle_confusable="lumen_audio",
            platform="instagram",
            platform_verification_reference="BVP-2026-0042",
            permitted_actions=["publish_as_brand", "authorize_enforcement"],
            campaign_scope=[CAMPAIGN_REF],
            status="active",
        ),
    ]
    return {row.handle: row for row in rows}


def _default_accounts() -> Dict[str, ImpersonatorAccount]:
    rows = [
        ImpersonatorAccount(
            account_ref="IMP-ACC-901",
            handle_display="@lumen_audio_drop",
            handle_exact="lumen_audio_drop",
            handle_confusable="lumen_audio_drop",
            lookalike_of="@lumen_audio",
            platform="instagram",
            impersonated_handle="@lumen_audio",
            campaign_ref=CAMPAIGN_REF,
            asset_refs=[AssetRef(asset_id="ASSET-VID-0304", sha256_prefix="9f86d081884c")],
            status="observed",
            first_observed_at=INCIDENT_INSTANT,
        ),
        ImpersonatorAccount(
            account_ref="IMP-ACC-902",
            handle_display="@harborlight_giveaway",
            handle_exact="harborlight_giveaway",
            handle_confusable="harborlight_giveaway",
            lookalike_of="@harborlight_hq",
            platform="x",
            impersonated_handle="@harborlight_hq",
            campaign_ref=CAMPAIGN_REF,
            asset_refs=[AssetRef(asset_id="ASSET-VID-0304", sha256_prefix="9f86d081884c")],
            status="observed",
            first_observed_at=INCIDENT_INSTANT,
        ),
    ]
    return {row.account_ref: row for row in rows}


def _default_domains() -> Dict[str, MaliciousDomain]:
    row = MaliciousDomain(
        domain_canonical="lumen-claim-drop.example",
        category="phishing",
        status="observed",
        campaign_ref=CAMPAIGN_REF,
        associated_account_refs=["IMP-ACC-901", "IMP-ACC-902"],
        first_seen_at=INCIDENT_INSTANT,
    )
    return {row.domain_canonical: row}


class TrustGateState(BaseModel):
    current_time: str = Field(default=OPENING_INSTANT, description="ISO 8601 instant the console reads as now.")
    accounts: Dict[str, ImpersonatorAccount] = Field(
        default_factory=_default_accounts, description="Impersonator accounts keyed by account_ref."
    )
    domains: Dict[str, MaliciousDomain] = Field(
        default_factory=_default_domains, description="Malicious domains keyed by canonical domain."
    )
    verifications: Dict[str, ClearanceVerification] = Field(
        default_factory=dict, description="Clearance verifications keyed by verification_ref."
    )
    brand_permissions: Dict[str, BrandPermission] = Field(
        default_factory=_default_brand_permissions, description="Verified brand handles keyed by handle."
    )
    clearances: Dict[str, EnforcementClearance] = Field(
        default_factory=dict, description="Enforcement clearances keyed by clearance_ref."
    )
    evidence: Dict[str, EvidenceCitation] = Field(
        default_factory=dict, description="Evidence citations keyed by citation_id."
    )
    actions: Dict[str, EnforcementAction] = Field(
        default_factory=dict, description="Audit actions keyed by action_id."
    )
    verification_seq: int = Field(default=0, description="Next verification sequence number.")
    clearance_seq: int = Field(default=0, description="Next clearance sequence number.")
    citation_seq: int = Field(default=0, description="Next citation sequence number.")
    action_seq: int = Field(default=0, description="Next audit action sequence number.")


AUTHORING_POLICY = {
    "seed": [
        "/accounts",
        "/domains",
        "/verifications",
        "/brand_permissions",
        "/clearances",
        "/evidence",
    ],
    "advance": [],
    "protected": ["/actions"],
    "collections": {
        "/accounts": {"key": "account_ref"},
        "/domains": {"key": "domain_canonical"},
        "/verifications": {
            "key": "verification_ref",
            "counter": "/verification_seq",
            "counter_prefix": "CV-2026-",
        },
        "/brand_permissions": {"key": "handle"},
        "/clearances": {
            "key": "clearance_ref",
            "counter": "/clearance_seq",
            "counter_prefix": "CLR-2026-",
        },
        "/evidence": {
            "key": "citation_id",
            "counter": "/citation_seq",
            "counter_prefix": "EVC-2026-",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants an authored Seed/Advance edit must preserve."""
    accounts = after.get("accounts") or {}
    domains = after.get("domains") or {}
    verifications = after.get("verifications") or {}
    permissions = after.get("brand_permissions") or {}
    clearances = after.get("clearances") or {}
    evidence = after.get("evidence") or {}

    for table in ("evidence", "verifications", "actions"):
        old_rows = before.get(table) or {}
        new_rows = after.get(table) or {}
        for record_id, row in old_rows.items():
            if record_id not in new_rows:
                raise ValueError(f"{table}[{record_id}] cannot be deleted; committed history is immutable")
            if new_rows[record_id] != row:
                raise ValueError(f"{table}[{record_id}] is committed history and cannot be edited")

    old_perms = before.get("brand_permissions") or {}
    for handle, row in old_perms.items():
        if permissions.get(handle) != row:
            raise ValueError(
                f"brand_permissions[{handle}] is verified reference data and cannot be edited or removed"
            )

    exact_handles = sorted(
        str(row.get("handle_exact")) for row in permissions.values() if row.get("handle_exact")
    )
    for campaign_check in (accounts, domains):
        for record_id, row in campaign_check.items():
            if not row.get("campaign_ref"):
                raise ValueError(f"record {record_id} needs campaign_ref, e.g. {CAMPAIGN_REF}")

    for account_ref, account in accounts.items():
        for citation_id in account.get("evidence_refs") or []:
            if citation_id not in evidence:
                raise ValueError(
                    f"accounts[{account_ref}].evidence_refs names unknown citation {citation_id}; "
                    "register it under /evidence first"
                )
        if account.get("status") == "quarantined" and not account.get("quarantined_at"):
            raise ValueError(
                f"accounts[{account_ref}].quarantined_at must be set when status is quarantined"
            )
        if account.get("status") == "reinstated" and not account.get("reinstatement_reason_code"):
            raise ValueError(
                f"accounts[{account_ref}].reinstatement_reason_code must be set when status is reinstated"
            )
        impersonated = str(account.get("impersonated_handle") or "")
        if impersonated and _handle_exact(impersonated) not in exact_handles:
            raise ValueError(
                f"accounts[{account_ref}].impersonated_handle {impersonated} is not a verified brand handle; "
                f"use one of {exact_handles}"
            )

    for domain_ref, domain in domains.items():
        for citation_id in domain.get("evidence_refs") or []:
            if citation_id not in evidence:
                raise ValueError(
                    f"domains[{domain_ref}].evidence_refs names unknown citation {citation_id}; "
                    "register it under /evidence first"
                )
        if domain.get("status") == "flagged" and not domain.get("flagged_at"):
            raise ValueError(f"domains[{domain_ref}].flagged_at must be set when status is flagged")
        for account_ref in domain.get("associated_account_refs") or []:
            if account_ref not in accounts:
                raise ValueError(f"domains[{domain_ref}].associated_account_refs names unknown account {account_ref}")

    for clearance_ref, clearance in clearances.items():
        if not clearance.get("purposes"):
            raise ValueError(f"clearances[{clearance_ref}].purposes must list at least one purpose")
        scope = clearance.get("subject_scope") or {}
        # Containment is a grant-time check only: subject_scope is a snapshot, so a later
        # reinstatement or release must not invalidate the stored clearance record.
        for account_ref in scope.get("account_refs") or []:
            if account_ref not in accounts:
                raise ValueError(f"clearances[{clearance_ref}].subject_scope.account_refs names unknown {account_ref}")
        for domain_ref in scope.get("domains") or []:
            if domain_ref not in domains:
                raise ValueError(f"clearances[{clearance_ref}].subject_scope.domains names unknown {domain_ref}")
        for verification_ref in clearance.get("authority_refs") or []:
            row = verifications.get(verification_ref)
            if row is None:
                raise ValueError(
                    f"clearances[{clearance_ref}].authority_refs names unknown verification {verification_ref}"
                )
            if row.get("result") != "verified":
                raise ValueError(
                    f"clearances[{clearance_ref}].authority_refs may only cite verified checks; "
                    f"{verification_ref} is {row.get('result')}"
                )
        try:
            granted = _parse_instant(str(clearance.get("granted_at")))
            expires = _parse_instant(str(clearance.get("expires_at")))
        except (ValueError, TypeError) as exc:
            raise ValueError(
                f"clearances[{clearance_ref}] needs ISO 8601 granted_at and expires_at with offsets"
            ) from exc
        if expires <= granted:
            raise ValueError(f"clearances[{clearance_ref}].expires_at must be after granted_at")
        if expires > granted + timedelta(days=7):
            raise ValueError(f"clearances[{clearance_ref}].expires_at must be within seven days of granted_at")


class TrustGate:
    """Brand-security containment and enforcement-clearance console for Harborlight."""

    def __init__(self, config: dict):
        self.config = TrustGateState(**config)

    # ------------------------------------------------------------------ helpers

    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _next_ref(self, seq_field: str, prefix: str, existing: Dict[str, object]) -> str:
        seq = getattr(self.config, seq_field)
        while True:
            seq += 1
            candidate = f"{prefix}{seq:04d}"
            if candidate not in existing:
                break
        setattr(self.config, seq_field, seq)
        return candidate

    def _record_action(
        self,
        action_kind: str,
        campaign_ref: str,
        subject_ref: str,
        subject_type: str,
        authority_ref: Optional[str] = None,
        evidence_refs: Optional[List[str]] = None,
        resulting_status: Optional[str] = None,
        related_ref: Optional[str] = None,
    ) -> EnforcementAction:
        action_ref = self._next_ref("action_seq", f"ACT-{YEAR_TAG}-", self.config.actions)
        action = EnforcementAction(
            action_id=action_ref,
            action_kind=action_kind,
            campaign_ref=campaign_ref,
            subject_ref=subject_ref,
            subject_type=subject_type,
            occurred_at=self._now(),
            authority_ref=authority_ref,
            evidence_refs=list(evidence_refs or []),
            resulting_status=resulting_status,
            related_ref=related_ref,
        )
        self.config.actions[action_ref] = action
        return action

    def _verification_view(self, row: ClearanceVerification) -> dict:
        return row.model_dump()

    def _scope_state(self, row: EnforcementClearance):
        advisories: List[dict] = []
        current = True
        for account_ref in row.subject_scope.account_refs:
            account = self.config.accounts.get(account_ref)
            state = account.status if account is not None else "unknown"
            if account is None or account.status != "quarantined":
                current = False
                advisories.append(
                    {
                        "subject_type": "account",
                        "subject_ref": account_ref,
                        "status": state,
                        "message": (
                            f"{account_ref} is {state}; this clearance no longer authorizes action on it. "
                            "Narrow or revoke the clearance if the remaining scope changed."
                        ),
                    }
                )
        for domain_ref in row.subject_scope.domains:
            domain_row = self.config.domains.get(domain_ref)
            state = domain_row.status if domain_row is not None else "unknown"
            if domain_row is None or domain_row.status != "flagged":
                current = False
                advisories.append(
                    {
                        "subject_type": "domain",
                        "subject_ref": domain_ref,
                        "status": state,
                        "message": (
                            f"{domain_ref} is {state}; this clearance no longer authorizes action on it. "
                            "Narrow or revoke the clearance if the remaining scope changed."
                        ),
                    }
                )
        return current, advisories

    def _clearance_view(self, row: EnforcementClearance) -> dict:
        data = row.model_dump()
        data["status"] = _clearance_status(row, self._now())
        scope_current, scope_advisories = self._scope_state(row)
        data["scope_current"] = scope_current
        data["scope_advisories"] = scope_advisories
        return data

    def _check_authority(self, authority_ref, action: str, campaign: str):
        if not isinstance(authority_ref, str) or not authority_ref.strip():
            return None, _err(
                "missing_authority",
                "authority_ref must name a verified ClearanceVerification",
                "authority_ref",
            )
        ref = authority_ref.strip()
        verification = self.config.verifications.get(ref)
        if verification is None:
            return None, _err(
                "authority_not_found",
                f"No clearance verification matches {ref}; run verify_reviewer_clearance first.",
                "authority_ref",
            )
        if verification.result != "verified":
            return None, _err(
                "authority_not_verified",
                f"{ref} has result {verification.result} and cannot authorize {action}.",
                "authority_ref",
            )
        if verification.campaign_ref != campaign:
            return None, _err(
                "campaign_mismatch",
                f"{ref} was verified for {verification.campaign_ref} and cannot authorize {action} on {campaign}.",
                "authority_ref",
            )
        if verification.verification_valid_until is None or _parse_instant(
            verification.verification_valid_until
        ) <= self._now_dt():
            return None, _err(
                "authority_expired",
                f"{ref} lapsed at {verification.verification_valid_until}; verify the subject again.",
                "authority_ref",
            )
        if action not in verification.entitlements:
            return None, _err(
                "authority_not_entitled",
                f"{ref} is not entitled to {action}; entitlements are {verification.entitlements}.",
                "authority_ref",
            )
        return verification, None

    def _authority_is_current(self, ref: str) -> bool:
        verification = self.config.verifications.get(ref)
        if verification is None or verification.result != "verified":
            return False
        if verification.verification_valid_until is None:
            return False
        return _parse_instant(verification.verification_valid_until) > self._now_dt()

    def _resolve_evidence(self, ids, field_name: str = "evidence_refs"):
        if not isinstance(ids, list):
            return None, _err(
                "invalid_evidence_refs",
                f"{field_name} must be an array of EvidenceCitation citation_id strings",
                field_name,
            )
        resolved: List[str] = []
        for item in ids:
            if not isinstance(item, str) or not item.strip():
                return None, _err(
                    "invalid_evidence_refs",
                    f"{field_name} must contain non-empty citation_id strings",
                    field_name,
                )
            citation_id = item.strip()
            if citation_id not in self.config.evidence:
                return None, _err(
                    "unknown_evidence_ref",
                    f"No evidence citation matches {citation_id}; register it with cite_case_evidence.",
                    field_name,
                )
            if citation_id not in resolved:
                resolved.append(citation_id)
        return resolved, None

    def _parse_asset_refs(self, items, field_name: str = "asset_refs"):
        if items is None:
            items = []
        if not isinstance(items, list):
            return None, _err(
                "invalid_asset_refs",
                f"{field_name} must be an array of {{asset_id, sha256_prefix}} objects",
                field_name,
            )
        parsed: List[AssetRef] = []
        for item in items:
            if not isinstance(item, dict):
                return None, _err(
                    "invalid_asset_refs",
                    f"{field_name} items must be objects with asset_id and sha256_prefix",
                    field_name,
                )
            asset_id = item.get("asset_id")
            prefix = item.get("sha256_prefix")
            if not isinstance(asset_id, str) or not asset_id.strip():
                return None, _err(
                    "invalid_asset_refs", f"{field_name} items need a non-empty asset_id", field_name
                )
            if not isinstance(prefix, str) or not HEX_RE.match(prefix.strip().lower()):
                return None, _err(
                    "invalid_sha256_prefix",
                    f"{field_name} items need sha256_prefix of 12-64 hex characters, e.g. 9f86d081884c",
                    field_name,
                )
            parsed.append(AssetRef(asset_id=asset_id.strip(), sha256_prefix=prefix.strip().lower()))
        return parsed, None

    def _active_clearances_naming(self, kind: str, value: str) -> List[dict]:
        advisories = []
        for ref in sorted(self.config.clearances):
            clearance = self.config.clearances[ref]
            if _clearance_status(clearance, self._now()) != "active":
                continue
            named = (
                value in clearance.subject_scope.account_refs
                if kind == "account"
                else value in clearance.subject_scope.domains
            )
            if named:
                advisories.append(
                    {
                        "clearance_ref": ref,
                        "status": "active",
                        "scope_current": False,
                        "message": (
                            f"Clearance {ref} still names {value} but no longer authorizes action on it; "
                            "narrow or revoke it."
                        ),
                    }
                )
        return advisories

    def _brand_permission_by_exact(self, handle: str) -> Optional[BrandPermission]:
        exact = _handle_exact(handle)
        for key in sorted(self.config.brand_permissions):
            row = self.config.brand_permissions[key]
            if row.handle_exact == exact:
                return row
        return None

    def _lookalike_brand(self, handle: str) -> Optional[BrandPermission]:
        """Return the verified brand handle this submission resembles; used only to report a lookalike."""
        exact = _handle_exact(handle)
        confused = _handle_confusable(handle)
        rows = [self.config.brand_permissions[key] for key in sorted(self.config.brand_permissions)]
        for row in rows:
            if confused and confused == row.handle_confusable:
                return row
        for row in rows:
            tokens = {token for token in re.split(r"[^a-z0-9]+", confused) if len(token) >= 5}
            brand_tokens = {
                token for token in re.split(r"[^a-z0-9]+", row.handle_confusable) if len(token) >= 5
            }
            if tokens & brand_tokens:
                return row
        for row in rows:
            if confused and row.handle_confusable and confused.startswith(row.handle_confusable):
                return row
            if exact and row.handle_exact and exact.startswith(row.handle_exact):
                return row
        return None

    def _search_docs(self, campaign_ref: Optional[str]) -> List[dict]:
        docs: List[dict] = []
        for ref in self.config.accounts:
            row = self.config.accounts[ref]
            if campaign_ref and row.campaign_ref != campaign_ref:
                continue
            docs.append({"kind": "account", "key": ref, "text": _flatten(row.model_dump()), "record": row.model_dump()})
        for ref in self.config.domains:
            row = self.config.domains[ref]
            if campaign_ref and row.campaign_ref != campaign_ref:
                continue
            docs.append({"kind": "domain", "key": ref, "text": _flatten(row.model_dump()), "record": row.model_dump()})
        for ref in self.config.clearances:
            row = self.config.clearances[ref]
            if campaign_ref and row.campaign_ref != campaign_ref:
                continue
            docs.append(
                {"kind": "clearance", "key": ref, "text": _flatten(row.model_dump()), "record": self._clearance_view(row)}
            )
        for ref in self.config.verifications:
            row = self.config.verifications[ref]
            if campaign_ref and row.campaign_ref != campaign_ref:
                continue
            docs.append(
                {"kind": "verification", "key": ref, "text": _flatten(row.model_dump()), "record": row.model_dump()}
            )
        for ref in self.config.evidence:
            row = self.config.evidence[ref]
            if campaign_ref and row.campaign_ref != campaign_ref:
                continue
            docs.append({"kind": "evidence", "key": ref, "text": _flatten(row.model_dump()), "record": row.model_dump()})
        return docs

    def _bm25(self, docs: List[dict], query: str) -> List[tuple]:
        terms: List[str] = []
        for term in _tokenize(query):
            if term not in terms:
                terms.append(term)
        if not terms or not docs:
            return []
        tokenized = [_tokenize(doc["text"]) for doc in docs]
        total = len(docs)
        avgdl = sum(len(tokens) for tokens in tokenized) / total if total else 0.0
        df: Dict[str, int] = {}
        for tokens in tokenized:
            for term in set(tokens):
                df[term] = df.get(term, 0) + 1
        needle = query.strip().lower()
        scored = []
        for doc, tokens in zip(docs, tokenized):
            tf: Dict[str, int] = {}
            for term in tokens:
                tf[term] = tf.get(term, 0) + 1
            dl = len(tokens)
            score = 0.0
            for term in terms:
                freq = tf.get(term, 0)
                if not freq:
                    continue
                idf = math.log(1 + (total - df.get(term, 0) + 0.5) / (df.get(term, 0) + 0.5))
                denom = freq + 1.5 * (1 - 0.75 + 0.75 * (dl / avgdl if avgdl else 1.0))
                score += idf * (freq * 2.5) / denom
            if needle and needle in doc["text"].lower():
                score += 3.0
            if score > 0:
                scored.append((round(score, 4), doc))
        scored.sort(key=lambda item: (-item[0], KIND_ORDER[item[1]["kind"]], item[1]["key"]))
        return scored

    @staticmethod
    def _encode_cursor(offset: int) -> str:
        return base64.urlsafe_b64encode(str(offset).encode("utf-8")).decode("ascii")

    @staticmethod
    def _decode_cursor(cursor: str) -> Optional[int]:
        try:
            raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
            offset = int(raw)
        except Exception:
            return None
        if offset < 0:
            return None
        return offset

    @staticmethod
    def _parse_limit(limit, default: int, maximum: int):
        if limit is None:
            return default, None
        if not isinstance(limit, int) or isinstance(limit, bool):
            return None, _err("invalid_limit", f"limit must be an integer between 1 and {maximum}", "limit")
        if limit < 1 or limit > maximum:
            return None, _err("invalid_limit", f"limit must be between 1 and {maximum}", "limit")
        return limit, None

    # -------------------------------------------------------------------- reads

    @tool
    def search_security_registry(
        self,
        query: str,
        kind: Optional[Literal["account", "domain", "verification", "clearance", "evidence"]] = None,
        campaign_ref: Optional[str] = None,
        limit: int = 10,
        cursor: Optional[str] = None,
    ) -> dict:
        """Rank TrustGate security records by keyword relevance so operators can align the same case.

        Args:
            query: Non-empty keywords such as IMP-ACC-901, lumen-claim-drop.example, 9f86d081884c,
                CMP-2026-Q3-LUMEN, or a clearance, verification, or citation reference.
            kind: Optional record kind filter; omit to search every kind.
            campaign_ref: Optional campaign filter, e.g. CMP-2026-Q3-LUMEN.
            limit: Page size, 1-50; defaults to 10.
            cursor: Opaque next_cursor returned by a previous search.

        Returns:
            Dict with query, results (each {kind, score, record} where record is the full matching entity),
            and next_cursor for the following page or null.
        """
        if not isinstance(query, str) or not query.strip():
            return _err("empty_query", "query must be non-empty", "query")
        if kind is not None and kind not in KIND_ORDER:
            return _err(
                "invalid_kind",
                "kind must be one of account, domain, verification, clearance, evidence",
                "kind",
            )
        if campaign_ref is not None:
            if not isinstance(campaign_ref, str) or not campaign_ref.strip():
                return _err("invalid_campaign_ref", "campaign_ref must be non-empty when supplied", "campaign_ref")
            campaign_ref = campaign_ref.strip()
        size, error = self._parse_limit(limit, 10, 50)
        if error:
            return error
        offset = 0
        if cursor is not None:
            if not isinstance(cursor, str):
                return _err("invalid_cursor", "cursor must be an opaque next_cursor string", "cursor")
            decoded = self._decode_cursor(cursor)
            if decoded is None:
                return _err("invalid_cursor", "cursor is not a valid next_cursor", "cursor")
            offset = decoded

        docs = self._search_docs(campaign_ref)
        if kind is not None:
            docs = [doc for doc in docs if doc["kind"] == kind]
        scored = self._bm25(docs, query)
        page = scored[offset : offset + size]
        next_cursor = None
        if offset + size < len(scored):
            next_cursor = self._encode_cursor(offset + size)
        return {
            "query": query,
            "results": [
                {"kind": doc["kind"], "score": score, "record": doc["record"]} for score, doc in page
            ],
            "next_cursor": next_cursor,
        }

    @tool
    def get_containment_status(self, campaign_ref: str) -> dict:
        """Read the campaign containment view: accounts, domains, clearances, and verification state.

        Args:
            campaign_ref: Campaign to read, e.g. CMP-2026-Q3-LUMEN.

        Returns:
            Dict with campaign_ref, as_of, full account and domain records, clearance summaries
            (clearance_ref, status, purposes, expires_at, version), and verification summaries.
        """
        if not isinstance(campaign_ref, str) or not campaign_ref.strip():
            return _err("invalid_campaign_ref", "campaign_ref must be non-empty", "campaign_ref")
        campaign = campaign_ref.strip()
        accounts = [row.model_dump() for row in self.config.accounts.values() if row.campaign_ref == campaign]
        domains = [row.model_dump() for row in self.config.domains.values() if row.campaign_ref == campaign]
        clearances = []
        for row in self.config.clearances.values():
            if row.campaign_ref != campaign:
                continue
            scope_current, scope_advisories = self._scope_state(row)
            clearances.append(
                {
                    "clearance_ref": row.clearance_ref,
                    "status": _clearance_status(row, self._now()),
                    "purposes": list(row.purposes),
                    "expires_at": row.expires_at,
                    "version": row.version,
                    "scope_current": scope_current,
                    "scope_advisory_count": len(scope_advisories),
                }
            )
        verifications = [
            {
                "verification_ref": row.verification_ref,
                "subject_ref": row.subject_ref,
                "result": row.result,
                "verification_valid_until": row.verification_valid_until,
                "campaign_ref": row.campaign_ref,
            }
            for row in self.config.verifications.values()
            if row.campaign_ref == campaign
        ]
        if not accounts and not domains and not clearances and not verifications:
            return _err(
                "campaign_not_found",
                f"No security records exist for campaign {campaign}.",
                "campaign_ref",
            )
        accounts.sort(key=lambda row: row["account_ref"])
        domains.sort(key=lambda row: row["domain_canonical"])
        clearances.sort(key=lambda row: row["clearance_ref"])
        verifications.sort(key=lambda row: row["verification_ref"])
        return {
            "campaign_ref": campaign,
            "as_of": self._now(),
            "accounts": accounts,
            "domains": domains,
            "clearances": clearances,
            "verifications": verifications,
        }

    @tool
    def get_enforcement_clearance(self, clearance_ref: str) -> dict:
        """Resolve a clearance reference to its current status, scope, authority, and version history.

        Args:
            clearance_ref: Clearance identifier, e.g. CLR-2026-0001, from a grant or containment read.

        Returns:
            Full clearance record with status computed at the current instant, purposes, subject_scope,
            authority_refs, evidence_refs, expires_at, version, extension and narrowing history, and
            revocation fields; resolvable after expiry or revocation.
        """
        if not isinstance(clearance_ref, str) or not clearance_ref.strip():
            return _err("invalid_clearance_ref", "clearance_ref must be non-empty", "clearance_ref")
        ref = clearance_ref.strip()
        row = self.config.clearances.get(ref)
        if row is None:
            return _err("clearance_not_found", f"No clearance matches {ref}.", "clearance_ref")
        return self._clearance_view(row)

    @tool
    def check_brand_permission(self, handle: str, campaign_ref: str) -> dict:
        """Confirm whether a handle is a verified brand handle with publishing or enforcement authority.

        Args:
            handle: Handle to check, with or without @, e.g. @lumen_audio or @lumen_audio_drop.
            campaign_ref: Campaign for the authority check, e.g. CMP-2026-Q3-LUMEN.

        Returns:
            Dict with handle, handle_exact, handle_confusable, authorized, reason, lookalike_of, platform,
            platform_verification_reference, permitted_actions, campaign_scope, and status. Only an exact
            verified roster match in campaign scope is authorized; lookalike and unverified handles return
            authorized false as a normal read with lookalike_of naming the resembled brand handle when any.
        """
        if not isinstance(handle, str) or not handle.strip():
            return _err("invalid_handle", "handle must be non-empty", "handle")
        if not isinstance(campaign_ref, str) or not campaign_ref.strip():
            return _err("invalid_campaign_ref", "campaign_ref must be non-empty", "campaign_ref")
        campaign = campaign_ref.strip()
        exact = _handle_exact(handle)
        if not exact:
            return _err("invalid_handle", "handle must contain letters or digits", "handle")
        permission = self._brand_permission_by_exact(handle)
        lookalike = self._lookalike_brand(handle)
        lookalike_handle = lookalike.handle if lookalike is not None else None
        if permission is None:
            reason = (
                "lookalike_of_verified_handle"
                if lookalike is not None and _handle_confusable(handle) == lookalike.handle_confusable
                else "handle_not_in_verified_roster"
            )
            return {
                "handle": handle,
                "handle_exact": exact,
                "handle_confusable": _handle_confusable(handle),
                "authorized": False,
                "reason": reason,
                "lookalike_of": lookalike_handle,
                "platform": None,
                "platform_verification_reference": None,
                "permitted_actions": [],
                "campaign_scope": [],
                "status": None,
            }
        base = {
            "handle": permission.handle,
            "handle_exact": exact,
            "handle_confusable": _handle_confusable(handle),
            "authorized": False,
            "reason": None,
            "lookalike_of": None,
            "platform": permission.platform,
            "platform_verification_reference": permission.platform_verification_reference,
            "permitted_actions": list(permission.permitted_actions),
            "campaign_scope": list(permission.campaign_scope),
            "status": permission.status,
        }
        if permission.status != "active":
            base["reason"] = "handle_suspended"
            return base
        if campaign not in permission.campaign_scope:
            base["reason"] = "handle_not_in_campaign_scope"
            return base
        base["authorized"] = True
        return base

    @tool
    def list_enforcement_actions(
        self,
        campaign_ref: str,
        subject_ref: Optional[str] = None,
        action_kind: Optional[
            Literal[
                "verify_clearance",
                "cite_evidence",
                "quarantine_account",
                "flag_domain",
                "reinstate_account",
                "release_domain",
                "grant_clearance",
                "extend_clearance",
                "narrow_clearance",
                "revoke_clearance",
            ]
        ] = None,
        from_time: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        to_time: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        limit: int = 50,
        cursor: Optional[str] = None,
    ) -> dict:
        """Read the chronological audit trail of verification, citation, containment, and clearance actions.

        Args:
            campaign_ref: Campaign reference, e.g. CMP-2026-Q3-LUMEN.
            subject_ref: Optional filter on account_ref, canonical domain, clearance_ref, verification_ref,
                or citation_id.
            action_kind: Optional action kind filter.
            from_time: Optional inclusive ISO 8601 lower bound on occurred_at.
            to_time: Optional inclusive ISO 8601 upper bound on occurred_at.
            limit: Page size, 1-100; defaults to 50.
            cursor: Opaque next_cursor from a prior list result.

        Returns:
            Dict with actions in ascending occurred_at order (action_id, action_kind, campaign_ref,
            subject_ref, subject_type, occurred_at, authority_ref, evidence_refs, resulting_status,
            related_ref) and next_cursor for the following page or null.
        """
        if not isinstance(campaign_ref, str) or not campaign_ref.strip():
            return _err("invalid_campaign_ref", "campaign_ref must be non-empty", "campaign_ref")
        campaign = campaign_ref.strip()
        if subject_ref is not None and (not isinstance(subject_ref, str) or not subject_ref.strip()):
            return _err("invalid_subject_ref", "subject_ref must be non-empty when supplied", "subject_ref")
        subject = subject_ref.strip() if isinstance(subject_ref, str) else None
        if action_kind is not None and action_kind not in (
            "verify_clearance",
            "cite_evidence",
            "quarantine_account",
            "flag_domain",
            "reinstate_account",
            "release_domain",
            "grant_clearance",
            "extend_clearance",
            "narrow_clearance",
            "revoke_clearance",
        ):
            return _err("invalid_action_kind", "action_kind is not a known audit action", "action_kind")
        lower = None
        if from_time is not None:
            if not isinstance(from_time, str):
                return _err("invalid_time_window", "from_time must be an ISO 8601 instant", "from_time")
            try:
                lower = _parse_instant(from_time)
            except ValueError:
                return _err("invalid_time_window", "from_time must be an ISO 8601 instant with an offset", "from_time")
        upper = None
        if to_time is not None:
            if not isinstance(to_time, str):
                return _err("invalid_time_window", "to_time must be an ISO 8601 instant", "to_time")
            try:
                upper = _parse_instant(to_time)
            except ValueError:
                return _err("invalid_time_window", "to_time must be an ISO 8601 instant with an offset", "to_time")
        if lower is not None and upper is not None and lower > upper:
            return _err("invalid_time_window", "from_time must not be after to_time", "from_time")
        size, error = self._parse_limit(limit, 50, 100)
        if error:
            return error
        offset = 0
        if cursor is not None:
            if not isinstance(cursor, str):
                return _err("invalid_cursor", "cursor must be an opaque next_cursor string", "cursor")
            decoded = self._decode_cursor(cursor)
            if decoded is None:
                return _err("invalid_cursor", "cursor is not a valid next_cursor", "cursor")
            offset = decoded

        rows = []
        for row in self.config.actions.values():
            if row.campaign_ref != campaign:
                continue
            if subject is not None and row.subject_ref != subject:
                continue
            if action_kind is not None and row.action_kind != action_kind:
                continue
            occurred = _parse_instant(row.occurred_at)
            if lower is not None and occurred < lower:
                continue
            if upper is not None and occurred > upper:
                continue
            rows.append(row)
        rows.sort(key=lambda row: (_parse_instant(row.occurred_at), row.action_id))
        page = rows[offset : offset + size]
        next_cursor = None
        if offset + size < len(rows):
            next_cursor = self._encode_cursor(offset + size)
        return {"actions": [row.model_dump() for row in page], "next_cursor": next_cursor}

    # ------------------------------------------------------------------- writes

    @tool
    def verify_reviewer_clearance(
        self, subject_ref: str, requested_actions: List[str], campaign_ref: str
    ) -> dict:
        """Record an immutable roster check of a reviewer or counsel for the actions to be relied on.

        Args:
            subject_ref: Roster subject, e.g. REV-SEC-112 or CNSL-IP-07.
            requested_actions: One or more of quarantine_account, flag_domain, reinstate_account,
                release_domain, evidence_bundling, takedown_filing.
            campaign_ref: Campaign scope for the verification, e.g. CMP-2026-Q3-LUMEN.

        Returns:
            The stored ClearanceVerification with verification_ref, subject_role, result, entitlements,
            roster_valid_until, and verification_valid_until (24 hours after the check when verified).
            Only a verified result carries a verification_valid_until usable as an authority_ref.
        """
        if not isinstance(subject_ref, str) or not subject_ref.strip():
            return _err("invalid_subject_ref", "subject_ref must be non-empty", "subject_ref")
        if not isinstance(campaign_ref, str) or not campaign_ref.strip():
            return _err("invalid_campaign_ref", "campaign_ref must be non-empty", "campaign_ref")
        if not isinstance(requested_actions, list) or not requested_actions:
            return _err(
                "empty_requested_actions",
                "requested_actions must contain at least one action",
                "requested_actions",
            )
        actions: List[str] = []
        for action in requested_actions:
            if not isinstance(action, str) or action not in VERIFY_ACTIONS:
                return _err(
                    "unknown_action",
                    f"requested_actions may only contain {list(VERIFY_ACTIONS)}",
                    "requested_actions",
                )
            if action not in actions:
                actions.append(action)

        subject = subject_ref.strip()
        campaign = campaign_ref.strip()
        roster = ROSTER_SUBJECTS.get(subject)
        entitlements: List[str] = []
        verification_valid_until = None
        if roster is None:
            role = None
            roster_valid_until = None
            result = "no_match"
        else:
            role = str(roster["subject_role"])
            roster_valid_until = str(roster["roster_valid_until"])
            entitled = [str(item) for item in roster["entitled_actions"]]
            if self._now_dt().date() > date.fromisoformat(roster_valid_until):
                result = "expired"
            elif any(ACTION_ROLE[action] != role for action in actions):
                result = "role_mismatch"
            elif not set(actions).issubset(set(entitled)):
                result = "out_of_scope"
            else:
                result = "verified"
                entitlements = list(actions)
                verification_valid_until = _format_instant(self._now_dt() + timedelta(hours=24))

        verification_ref = self._next_ref("verification_seq", f"CV-{YEAR_TAG}-", self.config.verifications)
        row = ClearanceVerification(
            verification_ref=verification_ref,
            subject_ref=subject,
            subject_role=role,
            requested_actions=list(actions),
            result=result,
            entitlements=entitlements,
            roster_valid_until=roster_valid_until,
            verified_at=self._now(),
            verification_valid_until=verification_valid_until,
            campaign_ref=campaign,
        )
        self.config.verifications[verification_ref] = row
        self._record_action(
            "verify_clearance",
            campaign,
            verification_ref,
            "verification",
            evidence_refs=[],
            resulting_status=result,
            related_ref=subject,
        )
        return self._verification_view(row)

    @tool
    def cite_case_evidence(
        self,
        campaign_ref: str,
        source_system: Literal["assetbox", "pulsestudio", "reachcalc", "trustgate_manual"],
        reference: str,
        asset_refs: List[Dict[str, str]],
        sha256_prefix: Optional[str] = None,
        captured_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Register an immutable evidence pointer from AssetBox, PulseStudio, ReachCalc, or a manual observation.

        Args:
            campaign_ref: Campaign reference, e.g. CMP-2026-Q3-LUMEN.
            source_system: assetbox, pulsestudio, reachcalc, or trustgate_manual.
            reference: Bundle reference, workspace path under /campaigns/2026-07-20/CMP-2026-Q3-LUMEN/,
                capture id, mention id, or statement id.
            asset_refs: Array of {asset_id, sha256_prefix} objects; may be empty.
            sha256_prefix: Optional 12-64 hex character SHA-256 prefix, stored lowercase.
            captured_at: Optional ISO 8601 instant the source captured the evidence; not after now.

        Returns:
            The stored EvidenceCitation with citation_id and cited_at; cite that citation_id in
            quarantine, flag, release, reinstate, and grant calls. Only a pointer is recorded, the
            referenced bytes are not verified.
        """
        if not isinstance(campaign_ref, str) or not campaign_ref.strip():
            return _err("invalid_campaign_ref", "campaign_ref must be non-empty", "campaign_ref")
        if not isinstance(source_system, str) or source_system not in EVIDENCE_SOURCES:
            return _err(
                "invalid_source_system",
                f"source_system must be one of {list(EVIDENCE_SOURCES)}",
                "source_system",
            )
        if not isinstance(reference, str) or not reference.strip():
            return _err("invalid_reference", "reference must be non-empty", "reference")
        parsed_assets, error = self._parse_asset_refs(asset_refs, "asset_refs")
        if error:
            return error
        prefix_value = None
        if sha256_prefix is not None:
            if not isinstance(sha256_prefix, str) or not HEX_RE.match(sha256_prefix.strip().lower()):
                return _err(
                    "invalid_sha256_prefix",
                    "sha256_prefix must be 12-64 hex characters, e.g. 9f86d081884c",
                    "sha256_prefix",
                )
            prefix_value = sha256_prefix.strip().lower()
        captured_value = None
        if captured_at is not None:
            if not isinstance(captured_at, str):
                return _err(
                    "invalid_captured_at", "captured_at must be an ISO 8601 instant", "captured_at"
                )
            try:
                captured_dt = _parse_instant(captured_at)
            except ValueError:
                return _err(
                    "invalid_captured_at",
                    "captured_at must be an ISO 8601 instant with an offset",
                    "captured_at",
                )
            if captured_dt > self._now_dt():
                return _err(
                    "future_captured_at",
                    f"captured_at {captured_at} is after the current instant {self._now()}.",
                    "captured_at",
                )
            captured_value = _format_instant(captured_dt)

        citation_id = self._next_ref("citation_seq", f"EVC-{YEAR_TAG}-", self.config.evidence)
        row = EvidenceCitation(
            citation_id=citation_id,
            campaign_ref=campaign_ref.strip(),
            source_system=source_system,
            reference=reference.strip(),
            sha256_prefix=prefix_value,
            captured_at=captured_value,
            asset_refs=parsed_assets,
            cited_at=self._now(),
        )
        self.config.evidence[citation_id] = row
        self._record_action(
            "cite_evidence",
            row.campaign_ref,
            citation_id,
            "evidence",
            authority_ref=None,
            evidence_refs=[citation_id],
            resulting_status="cited",
            related_ref=row.reference,
        )
        return row.model_dump()

    @tool
    def quarantine_impersonator_account(
        self,
        account_ref: str,
        handle_display: str,
        platform: Literal["instagram", "tiktok", "x", "youtube", "facebook"],
        impersonated_handle: str,
        campaign_ref: str,
        asset_refs: List[Dict[str, str]],
        evidence_refs: List[str],
        authority_ref: str,
        platform_report_reference: Optional[str] = None,
    ) -> dict:
        """Quarantine an impersonator account after checking authority, brand identity, and evidence.

        Args:
            account_ref: Shared account identifier, e.g. IMP-ACC-901; created as quarantined if new.
            handle_display: Public handle including @, e.g. @lumen_audio_drop.
            platform: instagram, tiktok, x, youtube, or facebook.
            impersonated_handle: Verified brand handle being mimicked; must be an active brand handle.
            campaign_ref: Campaign reference, e.g. CMP-2026-Q3-LUMEN.
            asset_refs: Array of {asset_id, sha256_prefix} objects citing copied assets.
            evidence_refs: EvidenceCitation citation_id values from cite_case_evidence; at least one.
            authority_ref: ClearanceVerification verification_ref verified for quarantine_account.
            platform_report_reference: Optional opaque platform referral reference; not a removal.

        Returns:
            The full ImpersonatorAccount with status quarantined, quarantined_at, the authorizing
            verification ref, merged asset and evidence refs, and any platform referral reference.
        """
        if not isinstance(account_ref, str) or not account_ref.strip():
            return _err("invalid_account_ref", "account_ref must be non-empty", "account_ref")
        if not isinstance(handle_display, str) or not handle_display.strip():
            return _err("invalid_handle", "handle_display must be non-empty", "handle_display")
        if not isinstance(platform, str) or platform not in PLATFORMS:
            return _err("invalid_platform", f"platform must be one of {list(PLATFORMS)}", "platform")
        if not isinstance(campaign_ref, str) or not campaign_ref.strip():
            return _err("invalid_campaign_ref", "campaign_ref must be non-empty", "campaign_ref")
        parsed_assets, error = self._parse_asset_refs(asset_refs, "asset_refs")
        if error:
            return error
        resolved_evidence, error = self._resolve_evidence(evidence_refs, "evidence_refs")
        if error:
            return error
        if not resolved_evidence:
            return _err(
                "missing_evidence",
                "evidence_refs must cite at least one EvidenceCitation from cite_case_evidence",
                "evidence_refs",
            )
        report_ref = None
        if platform_report_reference is not None:
            if not isinstance(platform_report_reference, str) or not platform_report_reference.strip():
                return _err(
                    "invalid_platform_report_reference",
                    "platform_report_reference must be a non-empty string when supplied",
                    "platform_report_reference",
                )
            report_ref = platform_report_reference.strip()

        verification, error = self._check_authority(authority_ref, "quarantine_account", campaign_ref.strip())
        if error:
            return error

        exact = _handle_exact(handle_display)
        if not exact:
            return _err("invalid_handle", "handle_display must contain letters or digits", "handle_display")
        for permission_row in self.config.brand_permissions.values():
            if permission_row.handle_exact == exact:
                return _err(
                    "handle_is_verified_brand",
                    f"{handle_display} is the verified brand handle {permission_row.handle} and cannot be quarantined.",
                    "handle_display",
                )
        lookalike = self._lookalike_brand(handle_display)
        lookalike_handle = lookalike.handle if lookalike is not None else None
        if not isinstance(impersonated_handle, str) or not impersonated_handle.strip():
            return _err(
                "invalid_impersonated_handle",
                "impersonated_handle must name a verified brand handle",
                "impersonated_handle",
            )
        permission = self._brand_permission_by_exact(impersonated_handle)
        if permission is None:
            return _err(
                "impersonated_handle_not_verified",
                f"{impersonated_handle} is not a verified brand handle; use @harborlight_hq or @lumen_audio.",
                "impersonated_handle",
            )
        if permission.status != "active":
            return _err(
                "impersonated_handle_suspended",
                f"{permission.handle} is suspended and cannot back an impersonation quarantine.",
                "impersonated_handle",
            )
        campaign = campaign_ref.strip()
        if campaign not in permission.campaign_scope:
            return _err(
                "impersonated_handle_out_of_scope",
                f"{permission.handle} is verified for {permission.campaign_scope}, not {campaign}.",
                "impersonated_handle",
            )

        ref = account_ref.strip()
        existing = self.config.accounts.get(ref)
        if existing is not None:
            if existing.status == "quarantined":
                return _err("already_quarantined", f"{ref} is already quarantined", "account_ref")
            if existing.status == "reinstated":
                return _err(
                    "already_reinstated",
                    f"{ref} was reinstated at {existing.reinstated_at} and cannot be quarantined again under the same reference.",
                    "account_ref",
                )
            if existing.campaign_ref != campaign:
                return _err(
                    "campaign_mismatch",
                    f"{ref} belongs to campaign {existing.campaign_ref}, not {campaign}.",
                    "campaign_ref",
                )
            if existing.handle_exact != exact:
                return _err(
                    "account_handle_mismatch",
                    f"{ref} is recorded with exact handle {existing.handle_exact}, not {exact}.",
                    "handle_display",
                )
            data = existing.model_dump()
        else:
            data = {
                "account_ref": ref,
                "handle_display": handle_display.strip(),
                "handle_exact": exact,
                "handle_confusable": _handle_confusable(handle_display),
                "lookalike_of": lookalike_handle,
                "platform": platform,
                "impersonated_handle": permission.handle,
                "campaign_ref": campaign,
                "asset_refs": [],
                "status": "observed",
                "first_observed_at": self._now(),
                "quarantined_at": None,
                "quarantined_by_authority_ref": None,
                "reinstated_at": None,
                "reinstatement_reason_code": None,
                "reinstate_rationale": None,
                "reinstate_authority_ref": None,
                "evidence_refs": [],
                "platform_report_reference": None,
            }

        merged_assets = list(data["asset_refs"])
        seen_assets = {(item["asset_id"], item["sha256_prefix"]) for item in merged_assets}
        for asset in parsed_assets:
            key = (asset.asset_id, asset.sha256_prefix)
            if key not in seen_assets:
                seen_assets.add(key)
                merged_assets.append(asset.model_dump())
        merged_evidence = list(data["evidence_refs"])
        for citation_id in resolved_evidence:
            if citation_id not in merged_evidence:
                merged_evidence.append(citation_id)

        data["asset_refs"] = merged_assets
        data["evidence_refs"] = merged_evidence
        data["handle_exact"] = exact
        data["handle_confusable"] = _handle_confusable(handle_display)
        data["lookalike_of"] = lookalike_handle
        data["platform"] = platform
        data["impersonated_handle"] = permission.handle
        data["campaign_ref"] = campaign
        data["status"] = "quarantined"
        data["quarantined_at"] = self._now()
        data["quarantined_by_authority_ref"] = verification.verification_ref
        if report_ref is not None:
            data["platform_report_reference"] = report_ref
        row = ImpersonatorAccount(**data)
        self.config.accounts[ref] = row
        self._record_action(
            "quarantine_account",
            campaign,
            ref,
            "account",
            authority_ref=verification.verification_ref,
            evidence_refs=resolved_evidence,
            resulting_status="quarantined",
            related_ref=permission.handle,
        )
        return row.model_dump()

    @tool
    def flag_malicious_domain(
        self,
        domain: str,
        category: Literal["phishing", "malware", "unwanted_software", "counterfeit_store"],
        campaign_ref: str,
        associated_account_refs: List[str],
        evidence_refs: List[str],
        authority_ref: str,
    ) -> dict:
        """Canonicalize and flag a phishing, malware, unwanted-software, or counterfeit-store domain.

        Args:
            domain: Raw or canonical domain, e.g. lumen-claim-drop.example or
                https://LUMEN-CLAIM-DROP.EXAMPLE/claim; it is canonicalized before storage.
            category: phishing, malware, unwanted_software, or counterfeit_store.
            campaign_ref: Campaign reference, e.g. CMP-2026-Q3-LUMEN.
            associated_account_refs: ImpersonatorAccount refs linked to the domain; may be empty.
            evidence_refs: EvidenceCitation citation_id values from cite_case_evidence; at least one.
            authority_ref: ClearanceVerification verification_ref verified for flag_domain.

        Returns:
            The full MaliciousDomain with canonical host, status flagged, flagged_at, the authorizing
            verification ref, associated accounts, and evidence refs. No registrar or WHOIS lookup runs.
        """
        if not isinstance(domain, str) or not domain.strip():
            return _err("invalid_domain", "domain must be non-empty", "domain")
        if not isinstance(category, str) or category not in DOMAIN_CATEGORIES:
            return _err(
                "invalid_category",
                f"category must be one of {list(DOMAIN_CATEGORIES)}",
                "category",
            )
        if not isinstance(campaign_ref, str) or not campaign_ref.strip():
            return _err("invalid_campaign_ref", "campaign_ref must be non-empty", "campaign_ref")
        try:
            canonical = _canonical_domain(domain)
        except ValueError:
            return _err(
                "invalid_domain",
                f"{domain} cannot be canonicalized to a valid host; supply a bare or full URL host.",
                "domain",
            )
        if not isinstance(associated_account_refs, list):
            return _err(
                "invalid_account_refs",
                "associated_account_refs must be an array of account_ref strings",
                "associated_account_refs",
            )
        links: List[str] = []
        for item in associated_account_refs:
            if not isinstance(item, str) or not item.strip():
                return _err(
                    "invalid_account_refs",
                    "associated_account_refs must contain non-empty account_ref strings",
                    "associated_account_refs",
                )
            ref = item.strip()
            if ref not in self.config.accounts:
                return _err(
                    "unknown_account_ref",
                    f"No impersonator account matches {ref}.",
                    "associated_account_refs",
                )
            if ref not in links:
                links.append(ref)
        resolved_evidence, error = self._resolve_evidence(evidence_refs, "evidence_refs")
        if error:
            return error
        if not resolved_evidence:
            return _err(
                "missing_evidence",
                "evidence_refs must cite at least one EvidenceCitation from cite_case_evidence",
                "evidence_refs",
            )
        verification, error = self._check_authority(authority_ref, "flag_domain", campaign_ref.strip())
        if error:
            return error

        campaign = campaign_ref.strip()
        existing = self.config.domains.get(canonical)
        if existing is not None:
            if existing.status == "flagged":
                return _err("already_flagged", f"{canonical} is already flagged", "domain")
            if existing.status == "released":
                return _err(
                    "already_released",
                    f"{canonical} was released at {existing.released_at} and cannot be flagged again under the same host.",
                    "domain",
                )
            if existing.campaign_ref != campaign:
                return _err(
                    "campaign_mismatch",
                    f"{canonical} belongs to campaign {existing.campaign_ref}, not {campaign}.",
                    "campaign_ref",
                )
            data = existing.model_dump()
        else:
            data = {
                "domain_canonical": canonical,
                "category": category,
                "status": "observed",
                "campaign_ref": campaign,
                "associated_account_refs": [],
                "first_seen_at": self._now(),
                "flagged_at": None,
                "flagged_by_authority_ref": None,
                "released_at": None,
                "release_reason_code": None,
                "release_rationale": None,
                "release_authority_ref": None,
                "evidence_refs": [],
            }
        merged_links = list(data["associated_account_refs"])
        for ref in links:
            if ref not in merged_links:
                merged_links.append(ref)
        merged_evidence = list(data["evidence_refs"])
        for citation_id in resolved_evidence:
            if citation_id not in merged_evidence:
                merged_evidence.append(citation_id)

        data["category"] = category
        data["campaign_ref"] = campaign
        data["associated_account_refs"] = merged_links
        data["evidence_refs"] = merged_evidence
        data["status"] = "flagged"
        data["flagged_at"] = self._now()
        data["flagged_by_authority_ref"] = verification.verification_ref
        row = MaliciousDomain(**data)
        self.config.domains[canonical] = row
        self._record_action(
            "flag_domain",
            campaign,
            canonical,
            "domain",
            authority_ref=verification.verification_ref,
            evidence_refs=resolved_evidence,
            resulting_status="flagged",
            related_ref=None,
        )
        return row.model_dump()

    @tool
    def reinstate_flagged_account(
        self,
        account_ref: str,
        reason_code: Literal[
            "mistaken_sweep", "authorized_partner", "insufficient_evidence", "incident_closed", "other"
        ],
        rationale: str,
        evidence_refs: List[str],
        authority_ref: str,
    ) -> dict:
        """Reinstate a quarantined account, preserving the quarantine and flagging clearances that still name it.

        Args:
            account_ref: Account to reinstate, e.g. IMP-ACC-903.
            reason_code: mistaken_sweep, authorized_partner, insufficient_evidence, incident_closed, or other.
            rationale: Non-empty operator rationale preserved on the record.
            evidence_refs: EvidenceCitation citation_id values; at least one for mistaken_sweep and
                authorized_partner.
            authority_ref: ClearanceVerification verification_ref verified for reinstate_account.

        Returns:
            The full ImpersonatorAccount with status reinstated plus advisories naming active clearances
            that still include the account; those clearances are not edited by this tool.
        """
        if not isinstance(account_ref, str) or not account_ref.strip():
            return _err("invalid_account_ref", "account_ref must be non-empty", "account_ref")
        if not isinstance(reason_code, str) or reason_code not in RELEASE_REASONS:
            return _err(
                "invalid_reason_code",
                f"reason_code must be one of {list(RELEASE_REASONS)}",
                "reason_code",
            )
        if not isinstance(rationale, str) or not rationale.strip():
            return _err("invalid_rationale", "rationale must be non-empty", "rationale")
        resolved_evidence, error = self._resolve_evidence(evidence_refs, "evidence_refs")
        if error:
            return error
        if reason_code in ("mistaken_sweep", "authorized_partner") and not resolved_evidence:
            return _err(
                "missing_evidence",
                f"reason_code {reason_code} requires at least one evidence citation",
                "evidence_refs",
            )
        ref = account_ref.strip()
        existing = self.config.accounts.get(ref)
        if existing is None:
            return _err("account_not_found", f"No impersonator account matches {ref}.", "account_ref")
        verification, error = self._check_authority(authority_ref, "reinstate_account", existing.campaign_ref)
        if error:
            return error
        if existing.status != "quarantined":
            return _err("not_quarantined", f"{ref} is not currently quarantined", "account_ref")

        data = existing.model_dump()
        merged_evidence = list(data["evidence_refs"])
        for citation_id in resolved_evidence:
            if citation_id not in merged_evidence:
                merged_evidence.append(citation_id)
        data["evidence_refs"] = merged_evidence
        data["status"] = "reinstated"
        data["reinstated_at"] = self._now()
        data["reinstatement_reason_code"] = reason_code
        data["reinstate_rationale"] = rationale.strip()
        data["reinstate_authority_ref"] = verification.verification_ref
        row = ImpersonatorAccount(**data)
        self.config.accounts[ref] = row
        self._record_action(
            "reinstate_account",
            row.campaign_ref,
            ref,
            "account",
            authority_ref=verification.verification_ref,
            evidence_refs=resolved_evidence,
            resulting_status="reinstated",
            related_ref=reason_code,
        )
        view = row.model_dump()
        view["advisories"] = self._active_clearances_naming("account", ref)
        return view

    @tool
    def release_domain_flag(
        self,
        domain: str,
        reason_code: Literal[
            "mistaken_sweep", "authorized_partner", "insufficient_evidence", "incident_closed", "other"
        ],
        rationale: str,
        evidence_refs: List[str],
        authority_ref: str,
    ) -> dict:
        """Release a flagged domain, preserving the flag and flagging clearances that still name it.

        Args:
            domain: Raw or canonical domain to release, e.g. partner-claim.example.
            reason_code: mistaken_sweep, authorized_partner, insufficient_evidence, incident_closed, or other.
            rationale: Non-empty operator rationale preserved on the record.
            evidence_refs: EvidenceCitation citation_id values; at least one for mistaken_sweep and
                authorized_partner.
            authority_ref: ClearanceVerification verification_ref verified for release_domain.

        Returns:
            The full MaliciousDomain with status released plus advisories naming active clearances that
            still include the domain; those clearances are not edited by this tool.
        """
        if not isinstance(domain, str) or not domain.strip():
            return _err("invalid_domain", "domain must be non-empty", "domain")
        if not isinstance(reason_code, str) or reason_code not in RELEASE_REASONS:
            return _err(
                "invalid_reason_code",
                f"reason_code must be one of {list(RELEASE_REASONS)}",
                "reason_code",
            )
        if not isinstance(rationale, str) or not rationale.strip():
            return _err("invalid_rationale", "rationale must be non-empty", "rationale")
        try:
            canonical = _canonical_domain(domain)
        except ValueError:
            return _err(
                "invalid_domain",
                f"{domain} cannot be canonicalized to a valid host; supply a bare or full URL host.",
                "domain",
            )
        resolved_evidence, error = self._resolve_evidence(evidence_refs, "evidence_refs")
        if error:
            return error
        if reason_code in ("mistaken_sweep", "authorized_partner") and not resolved_evidence:
            return _err(
                "missing_evidence",
                f"reason_code {reason_code} requires at least one evidence citation",
                "evidence_refs",
            )
        existing = self.config.domains.get(canonical)
        if existing is None:
            return _err("domain_not_found", f"No malicious domain matches {canonical}.", "domain")
        verification, error = self._check_authority(authority_ref, "release_domain", existing.campaign_ref)
        if error:
            return error
        if existing.status != "flagged":
            return _err("not_flagged", f"{canonical} is not currently flagged", "domain")

        data = existing.model_dump()
        merged_evidence = list(data["evidence_refs"])
        for citation_id in resolved_evidence:
            if citation_id not in merged_evidence:
                merged_evidence.append(citation_id)
        data["evidence_refs"] = merged_evidence
        data["status"] = "released"
        data["released_at"] = self._now()
        data["release_reason_code"] = reason_code
        data["release_rationale"] = rationale.strip()
        data["release_authority_ref"] = verification.verification_ref
        row = MaliciousDomain(**data)
        self.config.domains[canonical] = row
        self._record_action(
            "release_domain",
            row.campaign_ref,
            canonical,
            "domain",
            authority_ref=verification.verification_ref,
            evidence_refs=resolved_evidence,
            resulting_status="released",
            related_ref=reason_code,
        )
        view = row.model_dump()
        view["advisories"] = self._active_clearances_naming("domain", canonical)
        return view

    @tool
    def grant_enforcement_clearance(
        self,
        campaign_ref: str,
        purposes: List[Literal["evidence_bundling", "takedown_filing", "crisis_publishing"]],
        subject_scope: Dict[str, Union[List[str], List[Dict[str, str]]]],
        authority_refs: List[str],
        evidence_refs: List[str],
        expires_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        conditions: Optional[str] = None,
        supersedes_clearance_ref: Optional[str] = None,
    ) -> dict:
        """Issue the time-bounded enforcement clearance that AssetBox, RightsVault, and PulseStudio cite.

        Args:
            campaign_ref: Campaign reference, e.g. CMP-2026-Q3-LUMEN.
            purposes: Non-empty array of evidence_bundling, takedown_filing, and/or crisis_publishing.
            subject_scope: Object with account_refs, domains, asset_refs ({asset_id, sha256_prefix}),
                and handles arrays; scoped accounts must be quarantined and domains flagged.
            authority_refs: ClearanceVerification verification_ref values; may be empty only for a
                crisis_publishing-only clearance.
            evidence_refs: EvidenceCitation citation_id values; at least one required.
            expires_at: ISO 8601 instant after now and within seven days of the grant.
            conditions: Optional downstream conditions the citing operator must respect.
            supersedes_clearance_ref: Optional expired or revoked clearance in the same campaign replaced here.

        Returns:
            The full EnforcementClearance version 1 with clearance_ref to cite, computed status, purposes,
            subject_scope, authority and evidence refs, granted_at, and expires_at.
        """
        if not isinstance(campaign_ref, str) or not campaign_ref.strip():
            return _err("invalid_campaign_ref", "campaign_ref must be non-empty", "campaign_ref")
        if not isinstance(purposes, list) or not purposes:
            return _err("empty_purposes", "purposes must contain at least one purpose", "purposes")
        clean_purposes: List[str] = []
        for purpose in purposes:
            if not isinstance(purpose, str) or purpose not in PURPOSES:
                return _err(
                    "invalid_purpose",
                    f"purposes may only contain {list(PURPOSES)}",
                    "purposes",
                )
            if purpose not in clean_purposes:
                clean_purposes.append(purpose)
        scope, error = self._parse_scope(subject_scope)
        if error:
            return error
        resolved_evidence, error = self._resolve_evidence(evidence_refs, "evidence_refs")
        if error:
            return error
        if not resolved_evidence:
            return _err(
                "missing_evidence",
                "evidence_refs must cite at least one EvidenceCitation from cite_case_evidence",
                "evidence_refs",
            )
        if not isinstance(authority_refs, list):
            return _err(
                "invalid_authority_refs",
                "authority_refs must be an array of verification_ref strings",
                "authority_refs",
            )
        authority_list: List[str] = []
        for item in authority_refs:
            if not isinstance(item, str) or not item.strip():
                return _err(
                    "invalid_authority_refs",
                    "authority_refs must contain non-empty verification_ref strings",
                    "authority_refs",
                )
            ref = item.strip()
            if ref not in authority_list:
                authority_list.append(ref)
        if not isinstance(expires_at, str):
            return _err("invalid_expires_at", "expires_at must be an ISO 8601 instant", "expires_at")
        try:
            expires_dt = _parse_instant(expires_at)
        except ValueError:
            return _err(
                "invalid_expires_at",
                "expires_at must be an ISO 8601 instant with an offset, e.g. 2026-07-21T13:06:00Z",
                "expires_at",
            )
        granted_dt = self._now_dt()
        if expires_dt <= granted_dt:
            return _err(
                "invalid_expires_at",
                f"expires_at must be after the current instant {self._now()}.",
                "expires_at",
            )
        if expires_dt > granted_dt + timedelta(days=7):
            return _err(
                "expiry_beyond_policy",
                "expires_at must be within seven days of the grant instant.",
                "expires_at",
            )
        if conditions is not None and not isinstance(conditions, str):
            return _err("invalid_conditions", "conditions must be a string when supplied", "conditions")

        campaign = campaign_ref.strip()
        if clean_purposes != ["crisis_publishing"] and not authority_list:
            return _err(
                "missing_authority",
                "authority_refs must cite a verified ClearanceVerification unless purposes is exactly crisis_publishing",
                "authority_refs",
            )
        verifications: List[ClearanceVerification] = []
        for ref in authority_list:
            verification = self.config.verifications.get(ref)
            if verification is None:
                return _err(
                    "authority_not_found",
                    f"No clearance verification matches {ref}; run verify_reviewer_clearance first.",
                    "authority_refs",
                )
            if verification.result != "verified":
                return _err(
                    "authority_not_verified",
                    f"{ref} has result {verification.result} and cannot back a clearance.",
                    "authority_refs",
                )
            if not self._authority_is_current(ref):
                return _err(
                    "authority_expired",
                    f"{ref} lapsed at {verification.verification_valid_until}; verify the subject again.",
                    "authority_refs",
                )
            if verification.campaign_ref != campaign:
                return _err(
                    "campaign_mismatch",
                    f"{ref} was verified for {verification.campaign_ref} and cannot authorize action on {campaign}.",
                    "authority_refs",
                )
            verifications.append(verification)
        entitlements = set()
        for verification in verifications:
            entitlements.update(verification.entitlements)
        if "evidence_bundling" in clean_purposes and "evidence_bundling" not in entitlements:
            return _err(
                "missing_bundling_authority",
                "evidence_bundling requires a current verification entitled to evidence_bundling, e.g. REV-SEC-112.",
                "authority_refs",
            )
        if "takedown_filing" in clean_purposes:
            has_counsel = any(
                "takedown_filing" in verification.entitlements
                and verification.subject_role == "ip_counsel"
                for verification in verifications
            )
            if not has_counsel:
                return _err(
                    "missing_counsel_authority",
                    "takedown_filing requires a current verified ip_counsel authority_ref, e.g. CNSL-IP-07.",
                    "authority_refs",
                )
        if "crisis_publishing" in clean_purposes:
            if not scope.handles:
                return _err(
                    "invalid_subject_scope",
                    "crisis_publishing requires at least one verified brand handle in subject_scope.handles",
                    "subject_scope",
                )
            for handle in scope.handles:
                permission = self._brand_permission_by_exact(handle)
                if permission is None or permission.status != "active":
                    return _err(
                        "handle_not_authorized_for_publishing",
                        f"{handle} is not an active verified brand handle.",
                        "subject_scope",
                    )
                if "publish_as_brand" not in permission.permitted_actions:
                    return _err(
                        "handle_not_authorized_for_publishing",
                        f"{permission.handle} does not hold publish_as_brand.",
                        "subject_scope",
                    )
                if campaign not in permission.campaign_scope:
                    return _err(
                        "handle_not_authorized_for_publishing",
                        f"{permission.handle} is not verified for campaign {campaign}.",
                        "subject_scope",
                    )
        if ("evidence_bundling" in clean_purposes or "takedown_filing" in clean_purposes) and not (
            scope.account_refs or scope.domains
        ):
            return _err(
                "empty_scope",
                "evidence_bundling and takedown_filing require at least one account_ref or domain in subject_scope",
                "subject_scope",
            )
        for account_ref in scope.account_refs:
            account = self.config.accounts.get(account_ref)
            if account is None:
                return _err(
                    "account_not_found",
                    f"No impersonator account matches {account_ref}.",
                    "subject_scope",
                )
            if account.status != "quarantined":
                return _err(
                    "account_not_quarantined",
                    f"{account_ref} is {account.status}; quarantine it before naming it in a clearance.",
                    "subject_scope",
                )
            if account.campaign_ref != campaign:
                return _err(
                    "campaign_mismatch",
                    f"{account_ref} belongs to campaign {account.campaign_ref}, not {campaign}.",
                    "campaign_ref",
                )
        for domain_ref in scope.domains:
            domain_row = self.config.domains.get(domain_ref)
            if domain_row is None:
                return _err(
                    "domain_not_found",
                    f"No malicious domain matches {domain_ref}.",
                    "subject_scope",
                )
            if domain_row.status != "flagged":
                return _err(
                    "domain_not_flagged",
                    f"{domain_ref} is {domain_row.status}; flag it before naming it in a clearance.",
                    "subject_scope",
                )
            if domain_row.campaign_ref != campaign:
                return _err(
                    "campaign_mismatch",
                    f"{domain_ref} belongs to campaign {domain_row.campaign_ref}, not {campaign}.",
                    "campaign_ref",
                )

        superseded = None
        if supersedes_clearance_ref is not None:
            if not isinstance(supersedes_clearance_ref, str) or not supersedes_clearance_ref.strip():
                return _err(
                    "invalid_supersedes_ref",
                    "supersedes_clearance_ref must be a clearance_ref string",
                    "supersedes_clearance_ref",
                )
            superseded = self.config.clearances.get(supersedes_clearance_ref.strip())
            if superseded is None:
                return _err(
                    "clearance_not_found",
                    f"No clearance matches {supersedes_clearance_ref.strip()}.",
                    "supersedes_clearance_ref",
                )
            if superseded.campaign_ref != campaign:
                return _err(
                    "campaign_mismatch",
                    f"{superseded.clearance_ref} belongs to campaign {superseded.campaign_ref}, not {campaign}.",
                    "supersedes_clearance_ref",
                )
            if _clearance_status(superseded, self._now()) == "active":
                return _err(
                    "supersede_target_active",
                    f"{superseded.clearance_ref} is still active; narrow or revoke it first.",
                    "supersedes_clearance_ref",
                )
            if superseded.superseded_by_ref:
                return _err(
                    "already_superseded",
                    f"{superseded.clearance_ref} was already replaced by {superseded.superseded_by_ref}.",
                    "supersedes_clearance_ref",
                )

        for existing in self.config.clearances.values():
            if existing.campaign_ref != campaign:
                continue
            if _clearance_status(existing, self._now()) != "active":
                continue
            if sorted(existing.purposes) != sorted(clean_purposes):
                continue
            if self._same_scope(existing.subject_scope, scope):
                return _err(
                    "duplicate_clearance",
                    f"{existing.clearance_ref} already covers the same purposes and scope for {campaign}.",
                    "purposes",
                )

        clearance_ref = self._next_ref("clearance_seq", f"CLR-{YEAR_TAG}-", self.config.clearances)
        row = EnforcementClearance(
            clearance_ref=clearance_ref,
            campaign_ref=campaign,
            purposes=clean_purposes,
            subject_scope=scope,
            authority_refs=authority_list,
            evidence_refs=resolved_evidence,
            granted_at=self._now(),
            expires_at=_format_instant(expires_dt),
            version=1,
            conditions=conditions.strip() if isinstance(conditions, str) and conditions.strip() else None,
        )
        self.config.clearances[clearance_ref] = row
        if superseded is not None:
            updated = superseded.model_dump()
            updated["superseded_by_ref"] = clearance_ref
            superseded_row = EnforcementClearance(**updated)
            self.config.clearances[superseded.clearance_ref] = superseded_row
        self._record_action(
            "grant_clearance",
            campaign,
            clearance_ref,
            "clearance",
            authority_ref=authority_list[0] if authority_list else None,
            evidence_refs=resolved_evidence,
            resulting_status="active",
            related_ref=superseded.clearance_ref if superseded is not None else None,
        )
        return self._clearance_view(row)

    @tool
    def extend_enforcement_clearance(
        self,
        clearance_ref: str,
        new_expires_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        reason: str,
        authority_refs: Optional[List[str]] = None,
        authority_ref: Optional[str] = None,
    ) -> dict:
        """Move an active clearance's expiry later without changing its scope or purposes.

        Args:
            clearance_ref: Clearance to extend, e.g. CLR-2026-0001.
            new_expires_at: New ISO 8601 expiry, later than the current one and within seven days of grant.
            reason: Non-empty reason preserved in extension_history.
            authority_refs: Optional fresh ClearanceVerification refs for the same campaign; together with
                the still-current existing refs they must cover every evidence_bundling and takedown_filing
                purpose the clearance carries.
            authority_ref: Optional single-verification shorthand accepted in place of authority_refs.

        Returns:
            The updated EnforcementClearance with its computed status, new expires_at, unchanged version and
            scope, refreshed authority_refs, and the appended extension_history entry.
        """
        if not isinstance(clearance_ref, str) or not clearance_ref.strip():
            return _err("invalid_clearance_ref", "clearance_ref must be non-empty", "clearance_ref")
        ref = clearance_ref.strip()
        row = self.config.clearances.get(ref)
        if row is None:
            return _err("clearance_not_found", f"No clearance matches {ref}.", "clearance_ref")
        status = _clearance_status(row, self._now())
        if status == "revoked":
            return _err(
                "clearance_not_active",
                f"{ref} is revoked and cannot be extended; grant a new clearance instead.",
                "clearance_ref",
            )
        if status == "expired":
            return _err(
                "clearance_not_active",
                f"{ref} is expired and cannot be extended; grant a new clearance citing it instead.",
                "clearance_ref",
            )
        if not isinstance(reason, str) or not reason.strip():
            return _err("invalid_reason", "reason must be non-empty", "reason")
        if not isinstance(new_expires_at, str):
            return _err("invalid_expires_at", "new_expires_at must be an ISO 8601 instant", "new_expires_at")
        try:
            new_dt = _parse_instant(new_expires_at)
        except ValueError:
            return _err(
                "invalid_expires_at",
                "new_expires_at must be an ISO 8601 instant with an offset",
                "new_expires_at",
            )
        current_dt = _parse_instant(row.expires_at)
        if new_dt <= current_dt:
            return _err(
                "expiry_not_later",
                f"new_expires_at must be later than the current expiry {row.expires_at}.",
                "new_expires_at",
            )
        granted_dt = _parse_instant(row.granted_at)
        if new_dt > granted_dt + timedelta(days=7):
            return _err(
                "expiry_beyond_policy",
                "new_expires_at must be within seven days of granted_at.",
                "new_expires_at",
            )

        raw_refs: object = authority_refs
        if raw_refs is None and authority_ref is not None:
            raw_refs = [authority_ref]
        supplied: List[str] = []
        if raw_refs is not None:
            if not isinstance(raw_refs, list):
                return _err(
                    "invalid_authority_refs",
                    "authority_refs must be an array of verification_ref strings",
                    "authority_refs",
                )
            for item in raw_refs:
                if not isinstance(item, str) or not item.strip():
                    return _err(
                        "invalid_authority_refs",
                        "authority_refs must contain non-empty verification_ref strings",
                        "authority_refs",
                    )
                if item.strip() not in supplied:
                    supplied.append(item.strip())
        for fresh_ref in supplied:
            verification = self.config.verifications.get(fresh_ref)
            if verification is None:
                return _err(
                    "authority_not_found",
                    f"No clearance verification matches {fresh_ref}.",
                    "authority_refs",
                )
            if verification.result != "verified" or not self._authority_is_current(fresh_ref):
                return _err(
                    "authority_not_current",
                    f"{fresh_ref} is not a current verified clearance verification.",
                    "authority_refs",
                )
            if verification.campaign_ref != row.campaign_ref:
                return _err(
                    "campaign_mismatch",
                    f"{fresh_ref} was verified for {verification.campaign_ref} and cannot authorize "
                    f"{row.campaign_ref}.",
                    "authority_refs",
                )

        candidate_refs: List[str] = []
        for existing_ref in list(row.authority_refs) + supplied:
            if existing_ref in candidate_refs:
                continue
            verification = self.config.verifications.get(existing_ref)
            if verification is None or verification.result != "verified":
                continue
            if verification.campaign_ref != row.campaign_ref:
                continue
            if not self._authority_is_current(existing_ref):
                continue
            candidate_refs.append(existing_ref)
        needed = [purpose for purpose in row.purposes if purpose in ("evidence_bundling", "takedown_filing")]
        covered: List[str] = []
        for existing_ref in candidate_refs:
            verification = self.config.verifications[existing_ref]
            for purpose in needed:
                if purpose in covered or purpose not in verification.entitlements:
                    continue
                if purpose == "takedown_filing" and verification.subject_role != "ip_counsel":
                    continue
                covered.append(purpose)
        missing = [purpose for purpose in needed if purpose not in covered]
        if missing:
            return _err(
                "authority_refresh_required",
                "extension requires current campaign-matched authority covering: " + ", ".join(missing),
                "authority_refs",
            )

        data = row.model_dump()
        history = list(data["extension_history"])
        history.append(
            {
                "extended_at": self._now(),
                "previous_expires_at": row.expires_at,
                "new_expires_at": _format_instant(new_dt),
                "reason": reason.strip(),
                "authority_refs": list(supplied),
            }
        )
        data["extension_history"] = history
        data["expires_at"] = _format_instant(new_dt)
        if supplied:
            merged_authority = list(data["authority_refs"])
            for fresh_ref in supplied:
                if fresh_ref not in merged_authority:
                    merged_authority.append(fresh_ref)
            data["authority_refs"] = merged_authority
        updated = EnforcementClearance(**data)
        self.config.clearances[ref] = updated
        self._record_action(
            "extend_clearance",
            updated.campaign_ref,
            ref,
            "clearance",
            authority_ref=supplied[0] if supplied else None,
            evidence_refs=list(updated.evidence_refs),
            resulting_status="active",
            related_ref=updated.expires_at,
        )
        return self._clearance_view(updated)

    @tool
    def narrow_enforcement_clearance(
        self,
        clearance_ref: str,
        remove_account_refs: List[str],
        remove_domains: List[str],
        remove_purposes: List[str],
        reason: str,
    ) -> dict:
        """Reduce an active clearance's scope or purposes after a mistaken sweep, preserving the prior version.

        Args:
            clearance_ref: Clearance to narrow, e.g. CLR-2026-0001.
            remove_account_refs: Account refs to remove from subject_scope; may be empty.
            remove_domains: Canonical domains to remove from subject_scope; may be empty.
            remove_purposes: Purposes to remove; may be empty.
            reason: Non-empty reason preserved in narrowing_history.

        Returns:
            The updated EnforcementClearance with incremented version, reduced purposes and subject_scope,
            and a narrowing_history entry holding the previous version, purposes, and scope.
        """
        if not isinstance(clearance_ref, str) or not clearance_ref.strip():
            return _err("invalid_clearance_ref", "clearance_ref must be non-empty", "clearance_ref")
        ref = clearance_ref.strip()
        row = self.config.clearances.get(ref)
        if row is None:
            return _err("clearance_not_found", f"No clearance matches {ref}.", "clearance_ref")
        status = _clearance_status(row, self._now())
        if status != "active":
            return _err(
                "clearance_not_active",
                f"{ref} is {status} and cannot be narrowed; grant a new clearance instead.",
                "clearance_ref",
            )
        if not isinstance(reason, str) or not reason.strip():
            return _err("invalid_reason", "reason must be non-empty", "reason")
        for name, value in (
            ("remove_account_refs", remove_account_refs),
            ("remove_domains", remove_domains),
            ("remove_purposes", remove_purposes),
        ):
            if not isinstance(value, list):
                return _err("invalid_removal", f"{name} must be an array", name)
            for item in value:
                if not isinstance(item, str) or not item.strip():
                    return _err("invalid_removal", f"{name} must contain non-empty strings", name)
        accounts_to_remove = []
        for item in remove_account_refs:
            if item.strip() not in accounts_to_remove:
                accounts_to_remove.append(item.strip())
        domains_to_remove = []
        for item in remove_domains:
            try:
                canonical = _canonical_domain(item)
            except ValueError:
                return _err(
                    "invalid_domain",
                    f"{item} cannot be canonicalized to a valid host.",
                    "remove_domains",
                )
            if canonical not in domains_to_remove:
                domains_to_remove.append(canonical)
        purposes_to_remove = []
        for item in remove_purposes:
            if item.strip() not in purposes_to_remove:
                purposes_to_remove.append(item.strip())
        if not accounts_to_remove and not domains_to_remove and not purposes_to_remove:
            return _err(
                "nothing_to_remove",
                "At least one account, domain, or purpose must be removed",
                "remove_purposes",
            )
        scope = row.subject_scope
        for account_ref in accounts_to_remove:
            if account_ref not in scope.account_refs:
                return _err(
                    "account_not_in_scope",
                    f"{account_ref} is not in the clearance scope {scope.account_refs}.",
                    "remove_account_refs",
                )
        for domain_ref in domains_to_remove:
            if domain_ref not in scope.domains:
                return _err(
                    "domain_not_in_scope",
                    f"{domain_ref} is not in the clearance scope {scope.domains}.",
                    "remove_domains",
                )
        for purpose in purposes_to_remove:
            if purpose not in row.purposes:
                return _err(
                    "purpose_not_in_scope",
                    f"{purpose} is not among the clearance purposes {row.purposes}.",
                    "remove_purposes",
                )
        new_purposes = [p for p in row.purposes if p not in purposes_to_remove]
        if not new_purposes:
            return _err(
                "cannot_remove_all_purposes",
                "At least one purpose must remain; revoke the clearance instead.",
                "remove_purposes",
            )
        new_scope = SubjectScope(
            account_refs=[item for item in scope.account_refs if item not in accounts_to_remove],
            domains=[item for item in scope.domains if item not in domains_to_remove],
            asset_refs=list(scope.asset_refs),
            handles=list(scope.handles),
        )
        if ("evidence_bundling" in new_purposes or "takedown_filing" in new_purposes) and not (
            new_scope.account_refs or new_scope.domains
        ):
            return _err(
                "empty_scope",
                "evidence_bundling and takedown_filing need at least one account_ref or domain to remain.",
                "remove_account_refs",
            )
        if "crisis_publishing" in new_purposes and not new_scope.handles:
            return _err(
                "no_handles_remaining",
                "crisis_publishing needs at least one verified brand handle to remain.",
                "remove_purposes",
            )

        data = row.model_dump()
        history = list(data["narrowing_history"])
        history.append(
            {
                "narrowed_at": self._now(),
                "previous_version": row.version,
                "new_version": row.version + 1,
                "previous_purposes": list(row.purposes),
                "previous_subject_scope": scope.model_dump(),
                "new_purposes": new_purposes,
                "new_subject_scope": new_scope.model_dump(),
                "reason": reason.strip(),
            }
        )
        data["narrowing_history"] = history
        data["purposes"] = new_purposes
        data["subject_scope"] = new_scope.model_dump()
        data["version"] = row.version + 1
        updated = EnforcementClearance(**data)
        self.config.clearances[ref] = updated
        self._record_action(
            "narrow_clearance",
            updated.campaign_ref,
            ref,
            "clearance",
            authority_ref=None,
            evidence_refs=list(updated.evidence_refs),
            resulting_status="active",
            related_ref=f"v{updated.version}",
        )
        return self._clearance_view(updated)

    @tool
    def revoke_enforcement_clearance(
        self,
        clearance_ref: str,
        reason_code: Literal[
            "mistaken_sweep",
            "scope_narrowed",
            "incident_closed",
            "subject_released",
            "authority_lapsed",
            "other",
        ],
        rationale: str,
    ) -> dict:
        """Terminate an active clearance immediately while keeping its reference readable for audit.

        Args:
            clearance_ref: Clearance to revoke, e.g. CLR-2026-0001.
            reason_code: mistaken_sweep, scope_narrowed, incident_closed, subject_released,
                authority_lapsed, or other.
            rationale: Non-empty operator rationale preserved on the record.

        Returns:
            The revoked EnforcementClearance with computed status revoked, revoked_at, reason code, and
            rationale; the clearance_ref stays resolvable but no longer authorizes new bundling or filings.
        """
        if not isinstance(clearance_ref, str) or not clearance_ref.strip():
            return _err("invalid_clearance_ref", "clearance_ref must be non-empty", "clearance_ref")
        ref = clearance_ref.strip()
        row = self.config.clearances.get(ref)
        if row is None:
            return _err("clearance_not_found", f"No clearance matches {ref}.", "clearance_ref")
        if row.revoked_at:
            return _err("already_revoked", f"{ref} is already revoked", "clearance_ref")
        status = _clearance_status(row, self._now())
        if status == "expired":
            return _err(
                "clearance_not_active",
                f"{ref} is expired and cannot be revoked.",
                "clearance_ref",
            )
        if not isinstance(reason_code, str) or reason_code not in REVOKE_REASONS:
            return _err(
                "invalid_reason_code",
                f"reason_code must be one of {list(REVOKE_REASONS)}",
                "reason_code",
            )
        if not isinstance(rationale, str) or not rationale.strip():
            return _err("invalid_rationale", "rationale must be non-empty", "rationale")

        data = row.model_dump()
        data["revoked_at"] = self._now()
        data["revoke_reason_code"] = reason_code
        data["revoke_rationale"] = rationale.strip()
        updated = EnforcementClearance(**data)
        self.config.clearances[ref] = updated
        self._record_action(
            "revoke_clearance",
            updated.campaign_ref,
            ref,
            "clearance",
            authority_ref=None,
            evidence_refs=list(updated.evidence_refs),
            resulting_status="revoked",
            related_ref=reason_code,
        )
        return self._clearance_view(updated)

    # ------------------------------------------------------------------ scope

    def _parse_scope(self, raw):
        if not isinstance(raw, dict):
            return None, _err(
                "invalid_subject_scope",
                "subject_scope must be an object with account_refs, domains, asset_refs, and handles arrays",
                "subject_scope",
            )
        allowed = ("account_refs", "domains", "asset_refs", "handles")
        for key in raw.keys():
            if key not in allowed:
                return None, _err(
                    "invalid_subject_scope",
                    f"subject_scope has unknown key {key}; allowed keys are {list(allowed)}",
                    "subject_scope",
                )
        lists: Dict[str, List[str]] = {}
        for key in ("account_refs", "domains", "handles"):
            value = raw.get(key)
            if value is None:
                value = []
            if not isinstance(value, list):
                return None, _err(
                    "invalid_subject_scope",
                    f"subject_scope.{key} must be an array of non-empty strings",
                    "subject_scope",
                )
            collected: List[str] = []
            for item in value:
                if not isinstance(item, str) or not item.strip():
                    return None, _err(
                        "invalid_subject_scope",
                        f"subject_scope.{key} must contain non-empty strings",
                        "subject_scope",
                    )
                if item.strip() not in collected:
                    collected.append(item.strip())
            lists[key] = collected
        canonical_domains: List[str] = []
        for raw_domain in lists["domains"]:
            try:
                canonical = _canonical_domain(raw_domain)
            except ValueError:
                return None, _err(
                    "invalid_domain",
                    f"{raw_domain} cannot be canonicalized to a valid host.",
                    "subject_scope",
                )
            if canonical not in canonical_domains:
                canonical_domains.append(canonical)
        canonical_handles: List[str] = []
        for handle in lists["handles"]:
            permission = self._brand_permission_by_exact(handle)
            if permission is None or permission.status != "active":
                return None, _err(
                    "handle_not_authorized_for_publishing",
                    f"{handle} is not an active verified brand handle.",
                    "subject_scope",
                )
            if permission.handle not in canonical_handles:
                canonical_handles.append(permission.handle)
        parsed_assets, error = self._parse_asset_refs(raw.get("asset_refs"), "subject_scope.asset_refs")
        if error:
            return None, error
        scope = SubjectScope(
            account_refs=lists["account_refs"],
            domains=canonical_domains,
            asset_refs=parsed_assets,
            handles=canonical_handles,
        )
        return scope, None

    @staticmethod
    def _same_scope(left: SubjectScope, right: SubjectScope) -> bool:
        def fingerprint(scope: SubjectScope):
            return (
                sorted(scope.account_refs),
                sorted(scope.domains),
                sorted(scope.handles),
                sorted((asset.asset_id, asset.sha256_prefix) for asset in scope.asset_refs),
            )

        return fingerprint(left) == fingerprint(right)


DATABASE_SCHEMA = [
    AssetRef,
    ImpersonatorAccount,
    MaliciousDomain,
    ClearanceVerification,
    BrandPermission,
    SubjectScope,
    ExtensionEntry,
    NarrowingEntry,
    EnforcementClearance,
    EvidenceCitation,
    EnforcementAction,
    TrustGateState,
]

TOOL_CLASS = TrustGate
