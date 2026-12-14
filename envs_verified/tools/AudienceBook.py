"""AudienceBook — Camino Media's audience register.

Owns audiences, member contacts with hashed email identifiers, per-channel
consent decisions, opt-outs and suppressions, per-channel contactability reads,
and the numbered immutable audience snapshot versions a campaign plan pins.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Closed catalogues
# ---------------------------------------------------------------------------

CHANNEL_CODES: List[str] = ["PAID_SEARCH", "PAID_SOCIAL", "LOCAL_RADIO"]
CONSENT_STATUSES: List[str] = ["GRANTED", "WITHDRAWN"]
CONSENT_BASIS_CODES: List[str] = [
    "FORM_SUBMISSION",
    "PURCHASE_AUTHORIZATION",
    "VERBAL_STATEMENT",
    "IMPORTED_LIST",
    "CLIENT_INSTRUCTION",
]
SUPPRESSION_SCOPES: List[str] = [
    "PAID_SEARCH",
    "PAID_SOCIAL",
    "LOCAL_RADIO",
    "ALL_CHANNELS",
]
SUPPRESSION_REASON_CODES: List[str] = [
    "CUSTOMER_COMPLAINT",
    "HARD_BOUNCE",
    "WRONG_RECIPIENT",
    "LEGAL_HOLD",
    "DECEASED",
    "CLIENT_INSTRUCTION",
]
MEMBERSHIP_STATUSES: List[str] = ["ACTIVE", "WITHDRAWN", "VOIDED"]
AUDIENCE_STATUSES: List[str] = ["ACTIVE", "ARCHIVED"]
SNAPSHOT_STATUSES: List[str] = ["ISSUED", "SUPERSEDED", "WITHDRAWN"]
EXCLUSION_BUCKET_CODES: List[str] = [
    "WITHDRAWN_MEMBERSHIP",
    "MISSING_IDENTIFIER",
    "SUPPRESSED",
    "CONSENT_WITHDRAWN",
    "NO_CONSENT",
]
INVALID_ENTRY_REASON_CODES: List[str] = [
    "MALFORMED_EMAIL",
    "DUPLICATE_ACTIVE_EMAIL",
    "DUPLICATE_IN_REQUEST",
]
EVENT_TYPES: List[str] = [
    "AUDIENCE_CREATED",
    "AUDIENCE_UPDATED",
    "MEMBERS_ADDED",
    "MEMBERSHIP_WITHDRAWN",
    "MEMBERSHIP_VOIDED",
    "CONSENT_RECORDED",
    "CONSENT_VOIDED",
    "SUPPRESSION_RECORDED",
    "SUPPRESSION_LIFTED",
    "SNAPSHOT_ISSUED",
    "SNAPSHOT_WITHDRAWN",
]

OPENING_INSTANT = "2026-07-20T15:00:00Z"
TIME_ZONE = "America/Denver"
UTC_OFFSET = "-06:00"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_instant(value: str) -> Optional[datetime]:
    """Parse an ISO-8601 instant; returns None when it is not parseable."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    """Serialize an aware datetime as a UTC instant with a Z suffix."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_email(raw: str) -> str:
    return raw.strip().lower()


def _email_sha256(normalized: str) -> str:
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _email_usable(normalized: str) -> bool:
    """A usable identifier is a single @-address with text on both sides."""
    if not normalized:
        return False
    if normalized.count("@") != 1:
        return False
    local, _, domain = normalized.partition("@")
    return bool(local) and bool(domain)


def _next_reference(existing: List[str], prefix: str, width: int) -> str:
    """Deterministically allocate the next free reference with this prefix."""
    highest = 0
    for reference in existing:
        if not reference.startswith(prefix):
            continue
        suffix = reference[len(prefix):]
        if suffix.isdigit():
            highest = max(highest, int(suffix))
    candidate = highest + 1
    taken = set(existing)
    while True:
        minted = f"{prefix}{candidate:0{width}d}"
        if minted not in taken:
            return minted
        candidate += 1


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class Audience(BaseModel):
    audience_reference: str = Field(description="Minted identifier, form AUD-0001.")
    name: str = Field(description="Display name of the audience.")
    client_organization: str = Field(description="Client the audience belongs to.")
    description: Optional[str] = Field(default=None, description="Free-text purpose.")
    status: Literal["ACTIVE", "ARCHIVED"] = Field(default="ACTIVE", description="Audience status.")
    created_at: str = Field(description="UTC instant the audience was registered.")
    updated_at: str = Field(description="UTC instant of the last accepted update.")


class Contact(BaseModel):
    contact_reference: str = Field(description="Stable person key, form CON-000031.")
    normalized_email: str = Field(description="Email trimmed and lower-cased.")
    email_sha256: str = Field(description="SHA-256 hex of normalized_email.")
    display_name: Optional[str] = Field(default=None, description="Name from the first membership.")
    phone: Optional[str] = Field(default=None, description="Phone from the first membership.")
    first_seen_at: str = Field(description="UTC instant the contact was first minted.")


class AudienceMember(BaseModel):
    membership_reference: str = Field(description="Minted identifier, form MEM-000124.")
    audience_reference: str = Field(description="Audience this row belongs to.")
    contact_reference: str = Field(description="Person this row enrols.")
    email: str = Field(description="Email exactly as supplied on the add call.")
    status: Literal["ACTIVE", "WITHDRAWN", "VOIDED"] = Field(default="ACTIVE", description="Membership status.")
    added_at: str = Field(description="UTC instant the row became ACTIVE.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant of withdrawal.")
    voided_at: Optional[str] = Field(default=None, description="UTC instant of voiding.")
    status_reason: Optional[str] = Field(default=None, description="Reason for withdraw or void.")


class ConsentDecision(BaseModel):
    consent_reference: str = Field(description="Minted identifier, form CSN-000042.")
    contact_reference: str = Field(description="Person the decision belongs to.")
    channel_code: Literal["PAID_SEARCH", "PAID_SOCIAL", "LOCAL_RADIO"] = Field(description="Channel covered.")
    status: Literal["GRANTED", "WITHDRAWN"] = Field(description="Decision status.")
    basis_code: Literal[
        "FORM_SUBMISSION",
        "PURCHASE_AUTHORIZATION",
        "VERBAL_STATEMENT",
        "IMPORTED_LIST",
        "CLIENT_INSTRUCTION",
    ] = Field(description="Basis the decision rests on.")
    evidence_reference: Optional[str] = Field(default=None, description="Provenance; mandatory for GRANTED.")
    effective_at: str = Field(description="UTC instant the decision takes effect.")
    recorded_at: str = Field(description="UTC instant the manager keyed the decision.")
    note: Optional[str] = Field(default=None, description="Optional operator note.")
    voided_at: Optional[str] = Field(default=None, description="UTC instant the decision was voided.")
    void_reason: Optional[str] = Field(default=None, description="Reason given when voiding.")
    sequence: int = Field(default=0, description="Insertion order tiebreak.")


class Suppression(BaseModel):
    suppression_reference: str = Field(description="Minted identifier, form SUP-000007.")
    contact_reference: str = Field(description="Person suppressed.")
    scope: Literal["PAID_SEARCH", "PAID_SOCIAL", "LOCAL_RADIO", "ALL_CHANNELS"] = Field(description="Blocked scope.")
    reason_code: Literal[
        "CUSTOMER_COMPLAINT",
        "HARD_BOUNCE",
        "WRONG_RECIPIENT",
        "LEGAL_HOLD",
        "DECEASED",
        "CLIENT_INSTRUCTION",
    ] = Field(description="Closed suppression reason code.")
    evidence_reference: str = Field(description="Provenance for the suppression.")
    effective_at: str = Field(description="UTC instant the block applies from.")
    recorded_at: str = Field(description="UTC instant the manager keyed the suppression.")
    status: Literal["ACTIVE", "LIFTED"] = Field(default="ACTIVE", description="Suppression status.")
    lifted_at: Optional[str] = Field(default=None, description="UTC instant the suppression was lifted.")
    lift_reason: Optional[str] = Field(default=None, description="Reason given when lifting.")
    lift_evidence_reference: Optional[str] = Field(default=None, description="Evidence for the lift.")


class AudienceSnapshot(BaseModel):
    snapshot_reference: str = Field(description="Series identifier, form SNP-000002.")
    version_number: int = Field(description="Increases by one per series and is never reused.")
    campaign_code: str = Field(description="Campaign code the issue is scoped to.")
    audience_reference: str = Field(description="Audience the issue was computed from.")
    as_of_instant: str = Field(description="UTC instant the counts were fixed against.")
    issued_at: str = Field(description="UTC instant the version was minted.")
    status: Literal["ISSUED", "SUPERSEDED", "WITHDRAWN"] = Field(default="ISSUED", description="Snapshot status.")
    member_count: int = Field(default=0, ge=0, description="ACTIVE memberships at as_of_instant.")
    channel_contactable_counts: Dict[str, int] = Field(
        default_factory=lambda: {code: 0 for code in CHANNEL_CODES},
        description="Contactable count for every channel code.",
    )
    contactable_on_any_channel_count: int = Field(default=0, ge=0, description="Members contactable on any channel.")
    exclusion_counts: Dict[str, int] = Field(
        default_factory=lambda: {code: 0 for code in EXCLUSION_BUCKET_CODES},
        description="Exclusion bucket counts.",
    )
    content_checksum: str = Field(default="", description="SHA-256 over the ordered included contacts.")
    included_contact_references: List[str] = Field(default_factory=list, description="Ordered included contacts.")
    supersedes_version_number: Optional[int] = Field(default=None, description="Version this issue replaced.")
    superseded_by_version_number: Optional[int] = Field(default=None, description="Version that superseded this one.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant of withdrawal.")
    withdrawal_reason: Optional[str] = Field(default=None, description="Reason the version was withdrawn.")


class AudienceEvent(BaseModel):
    event_reference: str = Field(description="Minted identifier, form EVT-000101.")
    event_type: str = Field(description="Consequential register write type.")
    occurred_at: str = Field(description="UTC instant the write happened.")
    audience_reference: Optional[str] = Field(default=None, description="Audience in scope.")
    contact_reference: Optional[str] = Field(default=None, description="Contact in scope.")
    subject_reference: Optional[str] = Field(default=None, description="Record the event created or changed.")
    summary: str = Field(description="One-line description of the change.")


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_INSTANT, description="Environment clock, UTC ISO-8601.")
    audiences: Dict[str, Audience] = Field(default_factory=dict, description="Audiences by reference.")
    contacts: Dict[str, Contact] = Field(default_factory=dict, description="Contacts by reference.")
    memberships: Dict[str, AudienceMember] = Field(default_factory=dict, description="Memberships by reference.")
    consent_decisions: Dict[str, ConsentDecision] = Field(default_factory=dict, description="Consent ledger by reference.")
    suppressions: Dict[str, Suppression] = Field(default_factory=dict, description="Suppressions by reference.")
    snapshots: Dict[str, AudienceSnapshot] = Field(default_factory=dict, description="Snapshot versions keyed by series and version.")
    audience_events: Dict[str, AudienceEvent] = Field(default_factory=dict, description="Audit trail by reference.")
    consent_sequence: int = Field(default=0, description="Insertion-order counter for consent decisions.")


DATABASE_SCHEMA = [
    Audience,
    Contact,
    AudienceMember,
    ConsentDecision,
    Suppression,
    AudienceSnapshot,
    AudienceEvent,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/audiences",
        "/contacts",
        "/memberships",
        "/consent_decisions",
        "/suppressions",
        "/snapshots",
        "/audience_events",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/consent_sequence",
        "/snapshots/*/content_checksum",
        "/snapshots/*/included_contact_references",
    ],
    "collections": {
        "/audiences": {"key": "audience_reference"},
        "/contacts": {"key": "contact_reference"},
        "/memberships": {"key": "membership_reference"},
        "/consent_decisions": {"key": "consent_reference"},
        "/suppressions": {"key": "suppression_reference"},
        "/audience_events": {"key": "event_reference"},
    },
}


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------

def _opening_state() -> dict:
    audience_ref = "AUD-0001"
    audience = {
        "audience_reference": audience_ref,
        "name": "Trail Days 2026 — Santa Fe outdoor enthusiasts",
        "client_organization": "Rio Grande Outfitters",
        "description": "Store customers and event sign-ups opted in to Trail Days messaging.",
        "status": "ACTIVE",
        "created_at": "2026-07-10T16:00:00Z",
        "updated_at": "2026-07-10T16:00:00Z",
    }

    # (contact_ref, email as supplied, display name, phone, first_seen)
    people = [
        ("CON-000004", "dana.whitfield@example.com", "Dana Whitfield", None, "2026-07-13T17:05:00Z"),
        ("CON-000011", "t.romero@example.com", "Tomas Romero", "+1-505-555-0142", "2026-07-13T17:05:00Z"),
        ("CON-000012", "a.castillo@example.com", "Alma Castillo", None, "2026-07-13T17:05:00Z"),
        ("CON-000017", "j.ortiz@example.con", "Javier Ortiz", None, "2026-07-13T17:05:00Z"),
        ("CON-000021", "marisol.quintana@example.com", "Marisol Quintana", None, "2026-07-13T17:05:00Z"),
        ("CON-000025", "k.nakai@example.com", "Keiko Nakai", None, "2026-07-13T17:05:00Z"),
    ]

    contacts: Dict[str, dict] = {}
    memberships: Dict[str, dict] = {}
    for index, (contact_ref, email, name, phone, first_seen) in enumerate(people, start=1):
        normalized = _normalize_email(email)
        contacts[contact_ref] = {
            "contact_reference": contact_ref,
            "normalized_email": normalized,
            "email_sha256": _email_sha256(normalized),
            "display_name": name,
            "phone": phone,
            "first_seen_at": first_seen,
        }
        membership_ref = f"MEM-{117 + index:06d}"
        memberships[membership_ref] = {
            "membership_reference": membership_ref,
            "audience_reference": audience_ref,
            "contact_reference": contact_ref,
            "email": email,
            "status": "ACTIVE",
            "added_at": first_seen,
            "withdrawn_at": None,
            "voided_at": None,
            "status_reason": None,
        }

    consent: Dict[str, dict] = {}
    sequence = 0

    def add_consent(ref, contact_ref, channel, status, basis, evidence, effective, recorded, note=None):
        nonlocal sequence
        sequence += 1
        consent[ref] = {
            "consent_reference": ref,
            "contact_reference": contact_ref,
            "channel_code": channel,
            "status": status,
            "basis_code": basis,
            "evidence_reference": evidence,
            "effective_at": effective,
            "recorded_at": recorded,
            "note": note,
            "voided_at": None,
            "void_reason": None,
            "sequence": sequence,
        }

    import_time = "2026-07-13T17:05:00Z"
    # Dana Whitfield — consented on all three channels.
    add_consent("CSN-000019", "CON-000004", "PAID_SEARCH", "GRANTED", "IMPORTED_LIST", "RG-IMPORT-2026-07-13", import_time, import_time)
    add_consent("CSN-000021", "CON-000004", "PAID_SOCIAL", "GRANTED", "IMPORTED_LIST", "RG-IMPORT-2026-07-13", import_time, import_time)
    add_consent("CSN-000023", "CON-000004", "LOCAL_RADIO", "GRANTED", "IMPORTED_LIST", "RG-IMPORT-2026-07-13", import_time, import_time)
    # Tomas Romero — search, social and radio.
    add_consent("CSN-000024", "CON-000011", "PAID_SEARCH", "GRANTED", "IMPORTED_LIST", "RG-IMPORT-2026-07-13", import_time, import_time)
    add_consent("CSN-000025", "CON-000011", "PAID_SOCIAL", "GRANTED", "IMPORTED_LIST", "RG-IMPORT-2026-07-13", import_time, import_time)
    add_consent("CSN-000031", "CON-000011", "LOCAL_RADIO", "GRANTED", "IMPORTED_LIST", "RG-IMPORT-2026-07-13", import_time, import_time)
    # Alma Castillo — search, radio and social.
    add_consent("CSN-000026", "CON-000012", "PAID_SEARCH", "GRANTED", "IMPORTED_LIST", "RG-IMPORT-2026-07-13", import_time, import_time)
    add_consent("CSN-000027", "CON-000012", "LOCAL_RADIO", "GRANTED", "FORM_SUBMISSION", "TRAIL-FORM-2026-07-11-004", "2026-07-11T18:20:00Z", import_time)
    add_consent("CSN-000032", "CON-000012", "PAID_SOCIAL", "GRANTED", "IMPORTED_LIST", "RG-IMPORT-2026-07-13", import_time, import_time)
    # Javier Ortiz — search and social (the row itself is mis-keyed, corrected later by the manager).
    add_consent("CSN-000028", "CON-000017", "PAID_SEARCH", "GRANTED", "IMPORTED_LIST", "RG-IMPORT-2026-07-13", import_time, import_time)
    add_consent("CSN-000033", "CON-000017", "PAID_SOCIAL", "GRANTED", "IMPORTED_LIST", "RG-IMPORT-2026-07-13", import_time, import_time)
    # These seeded facts give PAID_SEARCH 5, PAID_SOCIAL 5, LOCAL_RADIO 3 and NO_CONSENT 1
    # at 2026-07-15T16:20:00Z, so the opening version 1 snapshot counts below are derivable
    # from this ledger by a point-in-time read at its own as_of_instant.
    # Marisol Quintana — search and social.
    add_consent("CSN-000029", "CON-000021", "PAID_SEARCH", "GRANTED", "IMPORTED_LIST", "RG-IMPORT-2026-07-13", import_time, import_time)
    add_consent("CSN-000030", "CON-000021", "PAID_SOCIAL", "GRANTED", "IMPORTED_LIST", "RG-IMPORT-2026-07-13", import_time, import_time)
    # Dana Whitfield opted out of PAID_SOCIAL on 17 July (after the 15 July v1 snapshot was issued).
    add_consent("CSN-000034", "CON-000004", "PAID_SOCIAL", "WITHDRAWN", "FORM_SUBMISSION", "OPTOUT-2026-07-17-001", "2026-07-17T18:10:00Z", "2026-07-17T18:10:00Z", "Opted out of PAID_SOCIAL on 17 July 2026.")
    # Keiko Nakai — no consent on record at all (NO_CONSENT bucket).

    snapshots = {
        "SNP-000001:1": {
            "snapshot_reference": "SNP-000001",
            "version_number": 1,
            "campaign_code": "RGO-TRAIL26",
            "audience_reference": audience_ref,
            "as_of_instant": "2026-07-15T16:20:00Z",
            "issued_at": "2026-07-15T16:20:00Z",
            "status": "ISSUED",
            "member_count": 6,
            "channel_contactable_counts": {"PAID_SEARCH": 5, "PAID_SOCIAL": 5, "LOCAL_RADIO": 3},
            "contactable_on_any_channel_count": 5,
            "exclusion_counts": {
                "WITHDRAWN_MEMBERSHIP": 0,
                "MISSING_IDENTIFIER": 0,
                "SUPPRESSED": 0,
                "CONSENT_WITHDRAWN": 0,
                "NO_CONSENT": 1,
            },
            "content_checksum": _checksum_for([
                "CON-000004", "CON-000011", "CON-000012", "CON-000017", "CON-000021", "CON-000025",
            ]),
            "included_contact_references": [
                "CON-000004", "CON-000011", "CON-000012", "CON-000017", "CON-000021", "CON-000025",
            ],
            "supersedes_version_number": None,
            "superseded_by_version_number": None,
            "withdrawn_at": None,
            "withdrawal_reason": None,
        }
    }

    events = {
        "EVT-000101": {
            "event_reference": "EVT-000101",
            "event_type": "SNAPSHOT_ISSUED",
            "occurred_at": "2026-07-15T16:20:00Z",
            "audience_reference": audience_ref,
            "contact_reference": None,
            "subject_reference": "SNP-000001",
            "summary": "Issued version 1 for RGO-TRAIL26 at 2026-07-15T16:20:00Z.",
        }
    }

    return {
        "current_time": OPENING_INSTANT,
        "audiences": {audience_ref: audience},
        "contacts": contacts,
        "memberships": memberships,
        "consent_decisions": consent,
        "suppressions": {},
        "snapshots": snapshots,
        "audience_events": events,
        "consent_sequence": sequence,
    }


def _checksum_for(included: List[str]) -> str:
    payload = "\n".join(included)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Authoring validation
# ---------------------------------------------------------------------------

def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring on top of host path checks."""
    audiences = after.get("audiences", {})
    contacts = after.get("contacts", {})
    memberships = after.get("memberships", {})
    consent = after.get("consent_decisions", {})
    suppressions = after.get("suppressions", {})
    snapshots = after.get("snapshots", {})

    for ref, row in audiences.items():
        if row.get("audience_reference") != ref:
            raise ValueError(
                f"Audience {ref}: audience_reference {row.get('audience_reference')!r} must equal its key {ref!r}."
            )
        if row.get("status") not in AUDIENCE_STATUSES:
            raise ValueError(
                f"Audience {ref}: status {row.get('status')!r} must be one of {AUDIENCE_STATUSES}."
            )

    for ref, row in contacts.items():
        if row.get("contact_reference") != ref:
            raise ValueError(
                f"Contact {ref}: contact_reference {row.get('contact_reference')!r} must equal its key {ref!r}."
            )
        normalized = row.get("normalized_email") or ""
        if row.get("email_sha256") != _email_sha256(normalized):
            raise ValueError(
                f"Contact {ref}: email_sha256 must be the SHA-256 of normalized_email {normalized!r}."
            )

    for ref, row in memberships.items():
        if row.get("membership_reference") != ref:
            raise ValueError(
                f"Membership {ref}: membership_reference {row.get('membership_reference')!r} must equal its key {ref!r}."
            )
        if row.get("audience_reference") not in audiences:
            raise ValueError(
                f"Membership {ref}: audience_reference {row.get('audience_reference')!r} does not exist; "
                f"accepted values are existing audience references such as {sorted(audiences)[:1]}."
            )
        if row.get("contact_reference") not in contacts:
            raise ValueError(
                f"Membership {ref}: contact_reference {row.get('contact_reference')!r} does not exist; "
                "add the contact row first."
            )
        if row.get("status") not in MEMBERSHIP_STATUSES:
            raise ValueError(
                f"Membership {ref}: status {row.get('status')!r} must be one of {MEMBERSHIP_STATUSES}."
            )

    active_emails = set()
    for ref, row in memberships.items():
        if row.get("status") != "ACTIVE":
            continue
        contact = contacts.get(row.get("contact_reference"), {})
        key = (row.get("audience_reference"), contact.get("normalized_email"))
        if key in active_emails:
            raise ValueError(
                f"Membership {ref}: audience {key[0]!r} already has an ACTIVE membership for "
                f"{key[1]!r}; void the old row or withdraw it before adding another."
            )
        active_emails.add(key)

    for ref, row in consent.items():
        if row.get("consent_reference") != ref:
            raise ValueError(
                f"Consent decision {ref}: consent_reference {row.get('consent_reference')!r} must equal its key {ref!r}."
            )
        if row.get("contact_reference") not in contacts:
            raise ValueError(
                f"Consent decision {ref}: contact_reference {row.get('contact_reference')!r} does not exist."
            )
        if row.get("channel_code") not in CHANNEL_CODES:
            raise ValueError(
                f"Consent decision {ref}: channel_code {row.get('channel_code')!r} must be one of {CHANNEL_CODES}."
            )
        if row.get("status") not in CONSENT_STATUSES:
            raise ValueError(
                f"Consent decision {ref}: status {row.get('status')!r} must be one of {CONSENT_STATUSES}."
            )
        if row.get("basis_code") not in CONSENT_BASIS_CODES:
            raise ValueError(
                f"Consent decision {ref}: basis_code {row.get('basis_code')!r} must be one of {CONSENT_BASIS_CODES}."
            )
        if row.get("status") == "GRANTED" and not (row.get("evidence_reference") or "").strip():
            raise ValueError(
                f"Consent decision {ref}: a GRANTED decision requires a non-empty evidence_reference."
            )

    for ref, row in suppressions.items():
        if row.get("suppression_reference") != ref:
            raise ValueError(
                f"Suppression {ref}: suppression_reference {row.get('suppression_reference')!r} must equal its key {ref!r}."
            )
        if row.get("contact_reference") not in contacts:
            raise ValueError(
                f"Suppression {ref}: contact_reference {row.get('contact_reference')!r} does not exist."
            )
        if row.get("scope") not in SUPPRESSION_SCOPES:
            raise ValueError(
                f"Suppression {ref}: scope {row.get('scope')!r} must be one of {SUPPRESSION_SCOPES}."
            )
        if row.get("reason_code") not in SUPPRESSION_REASON_CODES:
            raise ValueError(
                f"Suppression {ref}: reason_code {row.get('reason_code')!r} must be one of {SUPPRESSION_REASON_CODES}."
            )
        if not (row.get("evidence_reference") or "").strip():
            raise ValueError(
                f"Suppression {ref}: evidence_reference is mandatory."
            )
        if row.get("status") not in ("ACTIVE", "LIFTED"):
            raise ValueError(
                f"Suppression {ref}: status {row.get('status')!r} must be ACTIVE or LIFTED."
            )
        if row.get("reason_code") in ("LEGAL_HOLD", "DECEASED") and row.get("status") == "LIFTED":
            if not (row.get("lift_evidence_reference") or "").strip():
                raise ValueError(
                    f"Suppression {ref}: a LIFTED {row['reason_code']} suppression requires lift_evidence_reference."
                )

    for key, row in snapshots.items():
        ref = row.get("snapshot_reference")
        version = row.get("version_number")
        if key != f"{ref}:{version}":
            raise ValueError(
                f"Snapshot row {key!r}: key must be 'snapshot_reference:version_number', got {ref!r}:{version!r}."
            )
        if row.get("audience_reference") not in audiences:
            raise ValueError(
                f"Snapshot {key}: audience_reference {row.get('audience_reference')!r} does not exist."
            )
        if row.get("status") not in SNAPSHOT_STATUSES:
            raise ValueError(
                f"Snapshot {key}: status {row.get('status')!r} must be one of {SNAPSHOT_STATUSES}."
            )
        counts = row.get("channel_contactable_counts") or {}
        for code in CHANNEL_CODES:
            if code not in counts:
                raise ValueError(
                    f"Snapshot {key}: channel_contactable_counts must include every channel code {CHANNEL_CODES}."
                )
        buckets = row.get("exclusion_counts") or {}
        for code in EXCLUSION_BUCKET_CODES:
            if code not in buckets:
                raise ValueError(
                    f"Snapshot {key}: exclusion_counts must include every bucket {EXCLUSION_BUCKET_CODES}."
                )
        included_refs = row.get("included_contact_references") or []
        if len(included_refs) != row.get("member_count"):
            raise ValueError(
                f"Snapshot {key}: included_contact_references lists {len(included_refs)} contact(s) "
                f"but member_count is {row.get('member_count')}; list exactly the counted memberships."
            )
        partition = (row.get("contactable_on_any_channel_count") or 0) + sum(buckets.values())
        if partition != row.get("member_count"):
            raise ValueError(
                f"Snapshot {key}: contactable_on_any_channel_count plus exclusion_counts totals "
                f"{partition} but member_count is {row.get('member_count')}; every counted membership "
                "lands in exactly one exclusion bucket or is contactable on at least one channel."
            )

    for ref, row in after.get("audience_events", {}).items():
        if row.get("event_reference") != ref:
            raise ValueError(
                f"Audience event {ref}: event_reference {row.get('event_reference')!r} must equal its key {ref!r}."
            )
        if row.get("event_type") not in EVENT_TYPES:
            raise ValueError(
                f"Audience event {ref}: event_type {row.get('event_type')!r} must be one of {EVENT_TYPES}."
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class AudienceBook:
    def __init__(self, config: dict):
        seed = _opening_state()
        for key, value in (config or {}).items():
            seed[key] = value
        self.config = MainModel(**seed)

    # -- internal helpers --------------------------------------------------

    def _refuse(self, code: str, message: str, field: Optional[str] = None) -> dict:
        return {"error": {"code": code, "message": message, "field": field}}

    def _now(self) -> str:
        return self.config.current_time

    def _record_event(
        self,
        event_type: str,
        summary: str,
        audience_reference: Optional[str] = None,
        contact_reference: Optional[str] = None,
        subject_reference: Optional[str] = None,
    ) -> str:
        reference = _next_reference(list(self.config.audience_events), "EVT-", 6)
        self.config.audience_events[reference] = AudienceEvent(
            event_reference=reference,
            event_type=event_type,
            occurred_at=self._now(),
            audience_reference=audience_reference,
            contact_reference=contact_reference,
            subject_reference=subject_reference,
            summary=summary,
        )
        return reference

    def _resolve_as_of(self, as_of_instant: Optional[str]):
        """Return (instant_iso, error). Defaults to the clock; rejects future instants."""
        if as_of_instant is None:
            return self.config.current_time, None
        parsed = _parse_instant(as_of_instant)
        if parsed is None:
            return None, self._refuse(
                "INVALID_INSTANT",
                "as_of_instant must be an ISO-8601 UTC instant such as 2026-07-20T15:00:00Z.",
                "as_of_instant",
            )
        now = _parse_instant(self.config.current_time)
        if now is not None and parsed > now:
            return None, self._refuse(
                "FUTURE_INSTANT",
                "as_of_instant may not be later than the current instant.",
                "as_of_instant",
            )
        return _iso(parsed), None

    def _governing_consent(self, contact_reference: str, channel_code: str, at_instant: str) -> Optional[ConsentDecision]:
        cutoff = _parse_instant(at_instant)
        if cutoff is None:
            return None
        best: Optional[ConsentDecision] = None
        best_key = None
        for decision in self.config.consent_decisions.values():
            if decision.contact_reference != contact_reference:
                continue
            if decision.channel_code != channel_code:
                continue
            if decision.voided_at is not None:
                continue
            effective = _parse_instant(decision.effective_at)
            if effective is None or effective > cutoff:
                continue
            recorded = _parse_instant(decision.recorded_at) or effective
            key = (effective, recorded, decision.sequence)
            if best_key is None or key > best_key:
                best_key = key
                best = decision
        return best

    def _blocking_suppression(self, contact_reference: str, channel_code: str, at_instant: str) -> Optional[Suppression]:
        cutoff = _parse_instant(at_instant)
        if cutoff is None:
            return None
        chosen: Optional[Suppression] = None
        chosen_effective = None
        for row in self.config.suppressions.values():
            if row.contact_reference != contact_reference:
                continue
            if row.scope not in (channel_code, "ALL_CHANNELS"):
                continue
            effective = _parse_instant(row.effective_at)
            if effective is None or effective > cutoff:
                continue
            lifted = _parse_instant(row.lifted_at) if row.lifted_at else None
            if row.status == "LIFTED" and lifted is not None and lifted <= cutoff:
                continue
            if chosen_effective is None or effective > chosen_effective:
                chosen = row
                chosen_effective = effective
        return chosen

    def _membership_at(self, audience_reference: str, contact_reference: str, at_instant: str) -> Optional[AudienceMember]:
        """Membership row in force for a contact in an audience at an instant."""
        cutoff = _parse_instant(at_instant)
        if cutoff is None:
            return None
        best = None
        best_added = None
        for row in self.config.memberships.values():
            if row.audience_reference != audience_reference:
                continue
            if row.contact_reference != contact_reference:
                continue
            added = _parse_instant(row.added_at)
            if added is None or added > cutoff:
                continue
            if best_added is None or added > best_added:
                best = row
                best_added = added
        return best

    def _channel_verdict(self, contact_reference: str, channel_code: str, at_instant: str) -> dict:
        decision = self._governing_consent(contact_reference, channel_code, at_instant)
        suppression = self._blocking_suppression(contact_reference, channel_code, at_instant)
        contact = self.config.contacts.get(contact_reference)
        usable = contact is not None and _email_usable(contact.normalized_email)
        reason: Optional[str] = None
        if not usable:
            reason = "MISSING_IDENTIFIER"
        elif suppression is not None:
            reason = "SUPPRESSED"
        elif decision is None:
            reason = "NO_CONSENT"
        elif decision.status == "WITHDRAWN":
            reason = "CONSENT_WITHDRAWN"
        return {
            "contactable": reason is None,
            "reason_code": reason,
            "governing_consent_reference": decision.consent_reference if decision else None,
            "governing_consent_status": decision.status if decision else None,
            "blocking_suppression_reference": suppression.suppression_reference if suppression else None,
        }

    def _member_state(self, row: AudienceMember, at_instant: str) -> dict:
        cutoff = _parse_instant(at_instant)
        active = False
        if cutoff is not None:
            added = _parse_instant(row.added_at)
            withdrawn = _parse_instant(row.withdrawn_at) if row.withdrawn_at else None
            voided = _parse_instant(row.voided_at) if row.voided_at else None
            active = added is not None and added <= cutoff
            if withdrawn is not None and withdrawn <= cutoff:
                active = False
            if voided is not None and voided <= cutoff:
                active = False
        contact = self.config.contacts.get(row.contact_reference)
        usable = contact is not None and _email_usable(contact.normalized_email)
        channels = {
            code: self._channel_verdict(row.contact_reference, code, at_instant) for code in CHANNEL_CODES
        }
        contactable_channels = [code for code in CHANNEL_CODES if active and channels[code]["contactable"]]
        suppressed_channels = [
            code for code in CHANNEL_CODES if channels[code]["reason_code"] == "SUPPRESSED"
        ]
        if not active:
            bucket = "WITHDRAWN_MEMBERSHIP"
        elif not usable:
            bucket = "MISSING_IDENTIFIER"
        else:
            reason_codes = {channels[code]["reason_code"] for code in CHANNEL_CODES}
            if contactable_channels:
                bucket = None
            elif "SUPPRESSED" in reason_codes:
                bucket = "SUPPRESSED"
            elif "CONSENT_WITHDRAWN" in reason_codes:
                bucket = "CONSENT_WITHDRAWN"
            elif "NO_CONSENT" in reason_codes:
                bucket = "NO_CONSENT"
            elif "MISSING_IDENTIFIER" in reason_codes:
                bucket = "MISSING_IDENTIFIER"
            else:
                bucket = "NO_CONSENT"
        return {
            "active": active,
            "usable": usable,
            "channels": channels,
            "contactable_channels": contactable_channels,
            "suppressed_channels": suppressed_channels,
            "bucket": bucket,
        }

    def _audience_summary(self, audience_reference: str, at_instant: str) -> dict:
        rows = [
            row for row in self.config.memberships.values()
            if row.audience_reference == audience_reference
        ]
        rows.sort(key=lambda row: row.membership_reference)
        member_count = 0
        counts = {code: 0 for code in CHANNEL_CODES}
        buckets = {code: 0 for code in EXCLUSION_BUCKET_CODES}
        any_channel = 0
        included: List[str] = []
        for row in rows:
            state = self._member_state(row, at_instant)
            if not state["active"]:
                # Withdrawn/voided rows belong to no bucket: the partition covers the
                # memberships ACTIVE at the instant only, so contactable_on_any_channel
                # plus the exclusion buckets always reconciles to member_count.
                continue
            member_count += 1
            included.append(row.contact_reference)
            for code in CHANNEL_CODES:
                if state["channels"][code]["contactable"]:
                    counts[code] += 1
            if state["contactable_channels"]:
                any_channel += 1
            elif state["bucket"] is not None:
                buckets[state["bucket"]] += 1
        included_sorted = sorted(included)
        return {
            "member_count": member_count,
            "channel_contactable_counts": counts,
            "contactable_on_any_channel_count": any_channel,
            "exclusion_counts": buckets,
            "included_contact_references": included_sorted,
            "content_checksum": _checksum_for(included_sorted),
        }

    def _audience_payload(self, audience: Audience) -> dict:
        return {
            "audience_reference": audience.audience_reference,
            "name": audience.name,
            "client_organization": audience.client_organization,
            "description": audience.description,
            "status": audience.status,
            "created_at": audience.created_at,
            "updated_at": audience.updated_at,
        }

    def _membership_payload(self, row: AudienceMember) -> dict:
        return {
            "membership_reference": row.membership_reference,
            "audience_reference": row.audience_reference,
            "contact_reference": row.contact_reference,
            "email": row.email,
            "status": row.status,
            "added_at": row.added_at,
            "withdrawn_at": row.withdrawn_at,
            "voided_at": row.voided_at,
            "status_reason": row.status_reason,
        }

    def _consent_payload(self, row: ConsentDecision, is_governing: Optional[bool] = None) -> dict:
        payload = {
            "consent_reference": row.consent_reference,
            "contact_reference": row.contact_reference,
            "channel_code": row.channel_code,
            "status": row.status,
            "basis_code": row.basis_code,
            "evidence_reference": row.evidence_reference,
            "effective_at": row.effective_at,
            "recorded_at": row.recorded_at,
            "note": row.note,
            "voided_at": row.voided_at,
            "void_reason": row.void_reason,
        }
        if is_governing is not None:
            payload["is_governing"] = is_governing
        return payload

    def _suppression_payload(self, row: Suppression) -> dict:
        return {
            "suppression_reference": row.suppression_reference,
            "contact_reference": row.contact_reference,
            "scope": row.scope,
            "reason_code": row.reason_code,
            "evidence_reference": row.evidence_reference,
            "effective_at": row.effective_at,
            "recorded_at": row.recorded_at,
            "status": row.status,
            "lifted_at": row.lifted_at,
            "lift_reason": row.lift_reason,
            "lift_evidence_reference": row.lift_evidence_reference,
        }

    def _snapshot_payload(self, row: AudienceSnapshot, include_contacts: bool = False) -> dict:
        payload = {
            "snapshot_reference": row.snapshot_reference,
            "version_number": row.version_number,
            "campaign_code": row.campaign_code,
            "audience_reference": row.audience_reference,
            "as_of_instant": row.as_of_instant,
            "issued_at": row.issued_at,
            "status": row.status,
            "member_count": row.member_count,
            "channel_contactable_counts": {code: row.channel_contactable_counts.get(code, 0) for code in CHANNEL_CODES},
            "contactable_on_any_channel_count": row.contactable_on_any_channel_count,
            "exclusion_counts": {code: row.exclusion_counts.get(code, 0) for code in EXCLUSION_BUCKET_CODES},
            "content_checksum": row.content_checksum,
            "supersedes_version_number": row.supersedes_version_number,
            "superseded_by_version_number": row.superseded_by_version_number,
            "withdrawn_at": row.withdrawn_at,
            "withdrawal_reason": row.withdrawal_reason,
        }
        if include_contacts:
            payload["included_contact_references"] = list(row.included_contact_references)
        return payload

    def _page(self, limit: int, offset: int):
        if isinstance(limit, bool) or not isinstance(limit, int):
            return None, None, self._refuse("INVALID_LIMIT", "limit must be an integer between 1 and 200.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int):
            return None, None, self._refuse("INVALID_OFFSET", "offset must be an integer of 0 or more.", "offset")
        if limit < 1 or limit > 200:
            return None, None, self._refuse("INVALID_LIMIT", "limit must be between 1 and 200.", "limit")
        if offset < 0:
            return None, None, self._refuse("INVALID_OFFSET", "offset must be 0 or more.", "offset")
        return limit, offset, None

    def _event_payload(self, row: AudienceEvent) -> dict:
        return {
            "event_reference": row.event_reference,
            "event_type": row.event_type,
            "occurred_at": row.occurred_at,
            "audience_reference": row.audience_reference,
            "contact_reference": row.contact_reference,
            "subject_reference": row.subject_reference,
            "summary": row.summary,
        }


    # -- reference read ----------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Returns every closed catalogue value plus the current clock reading.

        Read this before keying a membership, consent, suppression or snapshot call so
        the channel codes, basis codes, scopes, reason codes and statuses you supply are
        accepted. Pure read; no state change.

        Returns
            Object with current_instant, time_zone, utc_offset and the closed catalogues
            channel_codes, consent_statuses, consent_basis_codes, suppression_scopes,
            suppression_reason_codes, membership_statuses, audience_statuses,
            snapshot_statuses, exclusion_bucket_codes and invalid_entry_reason_codes.
        """
        return {
            "current_instant": self.config.current_time,
            "time_zone": TIME_ZONE,
            "utc_offset": UTC_OFFSET,
            "channel_codes": list(CHANNEL_CODES),
            "consent_statuses": list(CONSENT_STATUSES),
            "consent_basis_codes": list(CONSENT_BASIS_CODES),
            "suppression_scopes": list(SUPPRESSION_SCOPES),
            "suppression_reason_codes": list(SUPPRESSION_REASON_CODES),
            "membership_statuses": list(MEMBERSHIP_STATUSES),
            "audience_statuses": list(AUDIENCE_STATUSES),
            "snapshot_statuses": list(SNAPSHOT_STATUSES),
            "exclusion_bucket_codes": list(EXCLUSION_BUCKET_CODES),
            "invalid_entry_reason_codes": list(INVALID_ENTRY_REASON_CODES),
        }

    # -- audiences ---------------------------------------------------------

    @tool
    def list_audiences(
        self,
        status: Optional[str] = None,
        client_organization: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Lists audiences with each campaign series' latest snapshot version.

        Pure read. Cite an existing (snapshot_reference, version_number) pair before
        issuing a new version. Unknown filter values return an empty page.

        Args:
            status: Optional audience status filter, ACTIVE or ARCHIVED.
            client_organization: Optional exact client filter, e.g. Rio Grande Outfitters.
            limit: Page size 1-200; defaults to 50.
            offset: Rows to skip; defaults to 0.

        Returns:
            Object with items (audience fields, active_member_count and latest_snapshots
            per campaign series) plus total, limit and offset for paging.
        """
        page_limit, page_offset, error = self._page(limit, offset)
        if error:
            return error
        rows = sorted(self.config.audiences.values(), key=lambda row: row.audience_reference)
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if client_organization is not None:
            rows = [row for row in rows if row.client_organization == client_organization]
        now = self.config.current_time
        items = []
        for audience in rows:
            active_member_count = 0
            for membership in self.config.memberships.values():
                if membership.audience_reference != audience.audience_reference:
                    continue
                if self._member_state(membership, now)["active"]:
                    active_member_count += 1
            latest: Dict[str, AudienceSnapshot] = {}
            for snapshot in self.config.snapshots.values():
                if snapshot.audience_reference != audience.audience_reference:
                    continue
                current = latest.get(snapshot.campaign_code)
                if current is None or snapshot.version_number > current.version_number:
                    latest[snapshot.campaign_code] = snapshot
            latest_snapshots = [
                {
                    "campaign_code": code,
                    "snapshot_reference": row.snapshot_reference,
                    "version_number": row.version_number,
                    "status": row.status,
                    "issued_at": row.issued_at,
                }
                for code, row in sorted(latest.items())
            ]
            payload = self._audience_payload(audience)
            payload["active_member_count"] = active_member_count
            payload["latest_snapshots"] = latest_snapshots
            items.append(payload)
        total = len(items)
        return {
            "items": items[page_offset: page_offset + page_limit],
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
        }

    @tool
    def create_audience(
        self,
        name: str,
        client_organization: str,
        description: Optional[str] = None,
    ) -> dict:
        """Registers a new client audience and mints its audience_reference.

        The name must be unique among ACTIVE audiences of the same client; a collision is
        refused with nothing written. The new audience opens as ACTIVE so membership and
        snapshot issues can follow.

        Args:
            name: Display name of the audience.
            client_organization: Client the audience is maintained for.
            description: Optional free-text purpose; stored as null when omitted.

        Returns:
            The created audience object with audience_reference, status, created_at and
            updated_at; or an error envelope naming the offending field.
        """
        if not isinstance(name, str) or not name.strip():
            return self._refuse("INVALID_NAME", "name must be a non-empty string.", "name")
        if not isinstance(client_organization, str) or not client_organization.strip():
            return self._refuse(
                "INVALID_CLIENT_ORGANIZATION",
                "client_organization must be a non-empty string.",
                "client_organization",
            )
        if description is not None and not isinstance(description, str):
            return self._refuse("INVALID_DESCRIPTION", "description must be a string or null.", "description")
        for existing in self.config.audiences.values():
            if existing.status != "ACTIVE":
                continue
            if existing.client_organization != client_organization:
                continue
            if existing.name == name:
                return self._refuse(
                    "AUDIENCE_NAME_TAKEN",
                    "An ACTIVE audience with this name already exists for the client.",
                    "name",
                )
        reference = _next_reference(list(self.config.audiences), "AUD-", 4)
        now = self._now()
        audience = Audience(
            audience_reference=reference,
            name=name,
            client_organization=client_organization,
            description=description,
            status="ACTIVE",
            created_at=now,
            updated_at=now,
        )
        self.config.audiences[reference] = audience
        self._record_event(
            "AUDIENCE_CREATED",
            f"Registered audience {name} for {client_organization}.",
            audience_reference=reference,
            subject_reference=reference,
        )
        return self._audience_payload(audience)

    @tool
    def update_audience(
        self,
        audience_reference: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Corrects an audience's name or description, or archives and reactivates it.

        Only the supplied fields change. ARCHIVED blocks add_audience_members and
        issue_audience_snapshot for this audience while existing memberships, consent
        records and issued snapshots stay readable; ACTIVE reopens it. A name collision
        with another ACTIVE audience of the same client is refused.

        Args:
            audience_reference: Audience to change, from list_audiences.
            name: Replacement display name; omit to keep the current name.
            description: Replacement description; empty string clears it; omit to keep it.
            status: Replacement status, ACTIVE or ARCHIVED; omit to keep it.

        Returns:
            The updated audience object with its new updated_at; or an error envelope.
        """
        audience = self.config.audiences.get(audience_reference)
        if audience is None:
            return self._refuse("AUDIENCE_NOT_FOUND", "No audience with this reference.", "audience_reference")
        if name is None and description is None and status is None:
            return self._refuse("NO_CHANGES", "Supply at least one of name, description or status.", None)
        if name is not None:
            if not isinstance(name, str) or not name.strip():
                return self._refuse("INVALID_NAME", "name must be a non-empty string.", "name")
            for existing in self.config.audiences.values():
                if existing.audience_reference == audience_reference:
                    continue
                if existing.status != "ACTIVE":
                    continue
                if existing.client_organization != audience.client_organization:
                    continue
                if existing.name == name:
                    return self._refuse(
                        "AUDIENCE_NAME_TAKEN",
                        "An ACTIVE audience with this name already exists for the client.",
                        "name",
                    )
        if description is not None and not isinstance(description, str):
            return self._refuse("INVALID_DESCRIPTION", "description must be a string.", "description")
        if status is not None and status not in AUDIENCE_STATUSES:
            return self._refuse(
                "INVALID_STATUS",
                "status must be ACTIVE or ARCHIVED.",
                "status",
            )
        candidate = audience.model_copy()
        if name is not None:
            candidate.name = name
        if description is not None:
            candidate.description = None if description == "" else description
        if status is not None:
            candidate.status = status
        candidate.updated_at = self._now()
        self.config.audiences[audience_reference] = candidate
        changes = []
        if name is not None:
            changes.append(f"name={candidate.name}")
        if description is not None:
            changes.append("description updated")
        if status is not None:
            changes.append(f"status={candidate.status}")
        self._record_event(
            "AUDIENCE_UPDATED",
            "Updated audience: " + ", ".join(changes) + ".",
            audience_reference=audience_reference,
            subject_reference=audience_reference,
        )
        return self._audience_payload(candidate)
    # -- memberships -------------------------------------------------------

    @tool
    def add_audience_members(self, audience_reference: str, members: List[dict]) -> dict:
        """Enrols contacts into an audience, minting or reusing each person record.

        The audience must exist and be ACTIVE or the whole call is refused with nothing
        written. The call itself always succeeds as a batch and reports per-row outcomes:
        a malformed address, an email that already holds an ACTIVE membership in this
        audience, and an email repeated earlier in the same call are each refused for that
        row only. Accepted rows reuse an existing person or mint a new contact key, so
        consent and suppressions follow the person across audiences.

        Args:
            audience_reference: Target audience from list_audiences; must be ACTIVE.
            members: 1-500 objects, each with email (required, string) plus optional
                display_name and phone strings.

        Returns:
            Object with num_received, num_accepted, num_refused, accepted rows (membership
            and contact references, normalised email, hash) and invalid_entry_samples
            naming the row index and refusal reason code.
        """
        audience = self.config.audiences.get(audience_reference)
        if audience is None:
            return self._refuse("AUDIENCE_NOT_FOUND", "No audience with this reference.", "audience_reference")
        if audience.status != "ACTIVE":
            return self._refuse(
                "AUDIENCE_ARCHIVED",
                "No membership may be added to an ARCHIVED audience.",
                "audience_reference",
            )
        if not isinstance(members, list):
            return self._refuse("INVALID_MEMBERS", "members must be an array of member objects.", "members")
        if len(members) < 1 or len(members) > 500:
            return self._refuse("INVALID_MEMBERS", "members must hold between 1 and 500 rows.", "members")
        for index, row in enumerate(members):
            if not isinstance(row, dict):
                return self._refuse(
                    "INVALID_MEMBER_ROW",
                    f"members[{index}] must be an object with an email field.",
                    "members",
                )
            if not isinstance(row.get("email"), str):
                return self._refuse(
                    "INVALID_MEMBER_ROW",
                    f"members[{index}].email must be a string.",
                    "members",
                )
            if row.get("display_name") is not None and not isinstance(row.get("display_name"), str):
                return self._refuse(
                    "INVALID_MEMBER_ROW",
                    f"members[{index}].display_name must be a string or null.",
                    "members",
                )
            if row.get("phone") is not None and not isinstance(row.get("phone"), str):
                return self._refuse(
                    "INVALID_MEMBER_ROW",
                    f"members[{index}].phone must be a string or null.",
                    "members",
                )

        now = self._now()
        active_emails = set()
        for row in self.config.memberships.values():
            if row.audience_reference != audience_reference or row.status != "ACTIVE":
                continue
            contact = self.config.contacts.get(row.contact_reference)
            if contact is not None:
                active_emails.add(contact.normalized_email)

        contact_refs = list(self.config.contacts)
        membership_refs = list(self.config.memberships)
        accepted: List[dict] = []
        refused: List[dict] = []
        seen_in_request = set()

        for index, row in enumerate(members):
            supplied = row.get("email", "")
            normalized = _normalize_email(supplied)
            reason_code = None
            message = ""
            if not _email_usable(normalized):
                reason_code = "MALFORMED_EMAIL"
                message = "The trimmed, lower-cased email is not a single @-address."
            elif normalized in seen_in_request:
                reason_code = "DUPLICATE_IN_REQUEST"
                message = "This normalised email repeats an earlier accepted row of the same call."
            elif normalized in active_emails:
                reason_code = "DUPLICATE_ACTIVE_EMAIL"
                message = "An ACTIVE membership with this normalised email already exists in the audience."
            if reason_code is not None:
                refused.append({
                    "index": index,
                    "email": supplied,
                    "reason_code": reason_code,
                    "message": message,
                })
                continue

            existing = None
            for contact in self.config.contacts.values():
                if contact.normalized_email == normalized:
                    existing = contact
                    break
            if existing is None:
                contact_ref = _next_reference(contact_refs, "CON-", 6)
                contact_refs.append(contact_ref)
                contact = Contact(
                    contact_reference=contact_ref,
                    normalized_email=normalized,
                    email_sha256=_email_sha256(normalized),
                    display_name=row.get("display_name"),
                    phone=row.get("phone"),
                    first_seen_at=now,
                )
                self.config.contacts[contact_ref] = contact
            else:
                contact = existing
                contact_ref = existing.contact_reference

            membership_ref = _next_reference(membership_refs, "MEM-", 6)
            membership_refs.append(membership_ref)
            membership = AudienceMember(
                membership_reference=membership_ref,
                audience_reference=audience_reference,
                contact_reference=contact_ref,
                email=supplied,
                status="ACTIVE",
                added_at=now,
                withdrawn_at=None,
                voided_at=None,
                status_reason=None,
            )
            self.config.memberships[membership_ref] = membership
            active_emails.add(normalized)
            seen_in_request.add(normalized)
            accepted.append({
                "membership_reference": membership_ref,
                "contact_reference": contact_ref,
                "email": supplied,
                "normalized_email": contact.normalized_email,
                "email_sha256": contact.email_sha256,
                "display_name": contact.display_name,
                "status": "ACTIVE",
                "added_at": now,
            })

        if accepted:
            self._record_event(
                "MEMBERS_ADDED",
                f"Added {len(accepted)} membership row(s) to audience {audience_reference}; "
                f"{len(refused)} row(s) refused.",
                audience_reference=audience_reference,
                subject_reference=accepted[0]["membership_reference"],
            )
        return {
            "audience_reference": audience_reference,
            "num_received": len(members),
            "num_accepted": len(accepted),
            "num_refused": len(refused),
            "accepted": accepted,
            "invalid_entry_samples": refused,
        }

    @tool
    def list_audience_members(
        self,
        audience_reference: str,
        status: Optional[str] = None,
        channel_code: Optional[str] = None,
        contactable: Optional[bool] = None,
        as_of_instant: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Lists an audience's memberships with per-channel contactability at an instant.

        Pure read. Rows are ordered by membership_reference; status defaults to ACTIVE, so
        pass WITHDRAWN or VOIDED for historical rows. Use channel_code with contactable to
        keep only rows that are, or are not, targetable on that channel at as_of_instant.

        Args:
            audience_reference: Audience to list memberships for.
            status: Membership status filter, ACTIVE, WITHDRAWN or VOIDED; defaults to ACTIVE.
            channel_code: Optional PAID_SEARCH, PAID_SOCIAL or LOCAL_RADIO to test.
            contactable: Used with channel_code: true keeps contactable rows, false the rest.
            as_of_instant: UTC ISO-8601 instant for the computation; defaults to now and
                may not be in the future.
            limit: Page size 1-200; defaults to 50.
            offset: Rows to skip; defaults to 0.

        Returns:
            Object with items (membership fields, display_name, contactable_channels and
            suppressed_channels) plus as_of_instant, total, limit and offset for paging.
        """
        audience = self.config.audiences.get(audience_reference)
        if audience is None:
            return self._refuse("AUDIENCE_NOT_FOUND", "No audience with this reference.", "audience_reference")
        if status is not None and status not in MEMBERSHIP_STATUSES:
            return self._refuse(
                "INVALID_STATUS_FILTER",
                "status must be ACTIVE, WITHDRAWN or VOIDED.",
                "status",
            )
        if channel_code is not None and channel_code not in CHANNEL_CODES:
            return self._refuse(
                "UNKNOWN_CHANNEL_CODE",
                "channel_code must be PAID_SEARCH, PAID_SOCIAL or LOCAL_RADIO.",
                "channel_code",
            )
        if contactable is not None and not isinstance(contactable, bool):
            return self._refuse("INVALID_CONTACTABLE", "contactable must be true or false.", "contactable")
        page_limit, page_offset, error = self._page(limit, offset)
        if error:
            return error
        at_instant, error = self._resolve_as_of(as_of_instant)
        if error:
            return error

        wanted_status = status if status is not None else "ACTIVE"
        rows = [
            row for row in self.config.memberships.values()
            if row.audience_reference == audience_reference and row.status == wanted_status
        ]
        rows.sort(key=lambda row: row.membership_reference)
        items = []
        for row in rows:
            state = self._member_state(row, at_instant)
            if channel_code is not None and contactable is not None:
                verdict = state["channels"][channel_code]["contactable"]
                if verdict is not contactable:
                    continue
            contact = self.config.contacts.get(row.contact_reference)
            payload = {
                "membership_reference": row.membership_reference,
                "audience_reference": row.audience_reference,
                "contact_reference": row.contact_reference,
                "email": row.email,
                "normalized_email": contact.normalized_email if contact else None,
                "display_name": contact.display_name if contact else None,
                "status": row.status,
                "added_at": row.added_at,
                "withdrawn_at": row.withdrawn_at,
                "voided_at": row.voided_at,
                "status_reason": row.status_reason,
                "contactable_channels": list(state["contactable_channels"]),
                "suppressed_channels": list(state["suppressed_channels"]),
            }
            items.append(payload)
        total = len(items)
        return {
            "items": items[page_offset: page_offset + page_limit],
            "as_of_instant": at_instant,
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
        }
    @tool
    def get_membership(self, membership_reference: str, as_of_instant: Optional[str] = None) -> dict:
        """Reads one membership with the person's consent ledger, suppressions and contactability.

        Pure read. Use it to settle a wrong row or a consent question before correcting it:
        every consent decision ever recorded for the person is returned with its voided
        fields, and each channel names the governing consent and any blocking suppression.

        Args:
            membership_reference: Membership to read, from list_audience_members.
            as_of_instant: UTC ISO-8601 instant for governing consent and contactability;
                defaults to the current instant.

        Returns:
            Object with membership, contact (normalised email, hash, name, phone), ordered
            consent_decisions, suppressions, as_of_instant and a contactability block per
            channel code.
        """
        row = self.config.memberships.get(membership_reference)
        if row is None:
            return self._refuse("MEMBERSHIP_NOT_FOUND", "No membership with this reference.", "membership_reference")
        at_instant, error = self._resolve_as_of(as_of_instant)
        if error:
            return error
        contact = self.config.contacts.get(row.contact_reference)
        if contact is None:
            return self._refuse("CONTACT_NOT_FOUND", "No contact with this reference.", "contact_reference")

        decisions = [
            decision for decision in self.config.consent_decisions.values()
            if decision.contact_reference == row.contact_reference
        ]
        decisions.sort(
            key=lambda decision: (
                decision.channel_code,
                decision.effective_at,
                decision.recorded_at,
                decision.sequence,
            )
        )
        governing_refs = {}
        for code in CHANNEL_CODES:
            governing = self._governing_consent(row.contact_reference, code, at_instant)
            governing_refs[code] = governing.consent_reference if governing else None

        suppression_rows = [
            item for item in self.config.suppressions.values()
            if item.contact_reference == row.contact_reference
        ]
        suppression_rows.sort(key=lambda item: (item.effective_at, item.suppression_reference))

        state = self._member_state(row, at_instant)
        contactability = {}
        for code in CHANNEL_CODES:
            verdict = dict(state["channels"][code])
            if not state["active"]:
                verdict["contactable"] = False
                verdict["reason_code"] = "WITHDRAWN_MEMBERSHIP"
            contactability[code] = verdict

        return {
            "membership": self._membership_payload(row),
            "contact": {
                "contact_reference": contact.contact_reference,
                "normalized_email": contact.normalized_email,
                "email_sha256": contact.email_sha256,
                "display_name": contact.display_name,
                "phone": contact.phone,
                "first_seen_at": contact.first_seen_at,
            },
            "consent_decisions": [
                self._consent_payload(
                    decision,
                    is_governing=(
                        decision.voided_at is None
                        and governing_refs.get(decision.channel_code) == decision.consent_reference
                    ),
                )
                for decision in decisions
            ],
            "suppressions": [self._suppression_payload(item) for item in suppression_rows],
            "as_of_instant": at_instant,
            "contactability": contactability,
        }

    @tool
    def withdraw_membership(self, membership_reference: str, reason: str) -> dict:
        """Ends one audience membership when the contact asks to leave that list.

        Only an ACTIVE row may be withdrawn. The row keeps its history and stops counting
        in snapshots issued at or after the withdrawal while earlier snapshots still show
        it. The person's per-channel consent is untouched, so it still governs every other
        audience they belong to.

        Args:
            membership_reference: Membership to withdraw, from list_audience_members.
            reason: Why the membership ended, stored as status_reason.

        Returns:
            The withdrawn membership row with withdrawn_at and status_reason; or an error
            envelope when the row is missing or not ACTIVE.
        """
        row = self.config.memberships.get(membership_reference)
        if row is None:
            return self._refuse("MEMBERSHIP_NOT_FOUND", "No membership with this reference.", "membership_reference")
        if not isinstance(reason, str) or not reason.strip():
            return self._refuse("REASON_REQUIRED", "reason must be a non-empty string.", "reason")
        if row.status != "ACTIVE":
            return self._refuse(
                "MEMBERSHIP_NOT_ACTIVE",
                "Only an ACTIVE membership can be withdrawn.",
                "membership_reference",
            )
        candidate = row.model_copy()
        candidate.status = "WITHDRAWN"
        candidate.withdrawn_at = self._now()
        candidate.status_reason = reason
        self.config.memberships[membership_reference] = candidate
        self._record_event(
            "MEMBERSHIP_WITHDRAWN",
            f"Withdrew membership {membership_reference}: {reason}",
            audience_reference=candidate.audience_reference,
            contact_reference=candidate.contact_reference,
            subject_reference=membership_reference,
        )
        return self._membership_payload(candidate)

    @tool
    def void_membership(self, membership_reference: str, reason: str) -> dict:
        """Retires a membership row that was keyed wrongly so it stops counting.

        Use when the email or the person was wrong. The row is never deleted and stays
        readable, including inside earlier snapshots. Voiding frees the normalised email so
        the corrected address can be enrolled as a separate new row by
        add_audience_members; this tool never renames the row.

        Args:
            membership_reference: Row to retire, from list_audience_members.
            reason: Why the row is wrong, stored as status_reason.

        Returns:
            The voided membership row with voided_at and status_reason; or an error
            envelope when the row is missing or already VOIDED.
        """
        row = self.config.memberships.get(membership_reference)
        if row is None:
            return self._refuse("MEMBERSHIP_NOT_FOUND", "No membership with this reference.", "membership_reference")
        if not isinstance(reason, str) or not reason.strip():
            return self._refuse("REASON_REQUIRED", "reason must be a non-empty string.", "reason")
        if row.status == "VOIDED":
            return self._refuse(
                "MEMBERSHIP_ALREADY_VOIDED",
                "This membership is already VOIDED.",
                "membership_reference",
            )
        candidate = row.model_copy()
        candidate.status = "VOIDED"
        candidate.voided_at = self._now()
        candidate.status_reason = reason
        self.config.memberships[membership_reference] = candidate
        self._record_event(
            "MEMBERSHIP_VOIDED",
            f"Voided membership {membership_reference}: {reason}",
            audience_reference=candidate.audience_reference,
            contact_reference=candidate.contact_reference,
            subject_reference=membership_reference,
        )
        return self._membership_payload(candidate)
    # -- consent -----------------------------------------------------------

    @tool
    def record_consent_decision(
        self,
        contact_reference: str,
        channel_code: str,
        status: str,
        basis_code: str,
        effective_at: str,
        evidence_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Appends a per-contact per-channel GRANTED or WITHDRAWN decision with provenance.

        Consent belongs to the person, so the decision governs that channel in every
        audience the contact belongs to. effective_at may predate today for a late-keyed
        opt-out and may not be in the future; recorded_at is the environment clock. The
        earlier decision stays readable, and already-issued snapshots keep their own counts.

        Args:
            contact_reference: Person the decision belongs to, from get_membership.
            channel_code: PAID_SEARCH, PAID_SOCIAL or LOCAL_RADIO.
            status: GRANTED to permit contact on the channel, WITHDRAWN to end it.
            basis_code: FORM_SUBMISSION, PURCHASE_AUTHORIZATION, VERBAL_STATEMENT,
                IMPORTED_LIST or CLIENT_INSTRUCTION.
            effective_at: UTC ISO-8601 instant the decision takes effect; not in the future.
            evidence_reference: Provenance the decision rests on; mandatory for GRANTED.
            note: Optional operator note; stored as null when omitted.

        Returns:
            The appended decision with consent_reference, effective_at, recorded_at and its
            void fields; or an error envelope when a catalogue value or the evidence fails.
        """
        if not isinstance(contact_reference, str) or contact_reference not in self.config.contacts:
            return self._refuse("CONTACT_NOT_FOUND", "No contact with this reference.", "contact_reference")
        if not isinstance(channel_code, str) or channel_code not in CHANNEL_CODES:
            return self._refuse(
                "UNKNOWN_CHANNEL_CODE",
                "channel_code must be PAID_SEARCH, PAID_SOCIAL or LOCAL_RADIO.",
                "channel_code",
            )
        if not isinstance(status, str) or status not in CONSENT_STATUSES:
            return self._refuse("UNKNOWN_CONSENT_STATUS", "status must be GRANTED or WITHDRAWN.", "status")
        if not isinstance(basis_code, str) or basis_code not in CONSENT_BASIS_CODES:
            return self._refuse(
                "UNKNOWN_BASIS_CODE",
                "basis_code is not in the consent basis catalogue.",
                "basis_code",
            )
        effective, error = self._resolve_as_of(effective_at)
        if error:
            error["error"]["field"] = "effective_at"
            return error
        if status == "GRANTED" and (not isinstance(evidence_reference, str) or not evidence_reference.strip()):
            return self._refuse(
                "EVIDENCE_REQUIRED",
                "A GRANTED decision requires a non-empty evidence_reference.",
                "evidence_reference",
            )
        if evidence_reference is not None and not isinstance(evidence_reference, str):
            return self._refuse(
                "INVALID_EVIDENCE_REFERENCE",
                "evidence_reference must be a string or null.",
                "evidence_reference",
            )
        if note is not None and not isinstance(note, str):
            return self._refuse("INVALID_NOTE", "note must be a string or null.", "note")

        reference = _next_reference(list(self.config.consent_decisions), "CSN-", 6)
        sequence = self.config.consent_sequence + 1
        decision = ConsentDecision(
            consent_reference=reference,
            contact_reference=contact_reference,
            channel_code=channel_code,
            status=status,
            basis_code=basis_code,
            evidence_reference=evidence_reference,
            effective_at=effective,
            recorded_at=self._now(),
            note=note,
            voided_at=None,
            void_reason=None,
            sequence=sequence,
        )
        self.config.consent_sequence = sequence
        self.config.consent_decisions[reference] = decision
        self._record_event(
            "CONSENT_RECORDED",
            f"Recorded {status} consent on {channel_code} effective {effective}.",
            contact_reference=contact_reference,
            subject_reference=reference,
        )
        return self._consent_payload(decision)

    @tool
    def void_consent_decision(self, consent_reference: str, reason: str) -> dict:
        """Retires a consent decision keyed against the wrong contact, channel or statement.

        The decision stops governing immediately and the previous non-voided decision again
        governs its channel from that decision's own effective_at. The row stays readable.
        Voiding never restores a withdrawal by itself; key a corrected permission as a fresh
        decision instead.

        Args:
            consent_reference: Decision to void, from list_consent_decisions or get_membership.
            reason: Why the decision is wrong, stored as void_reason.

        Returns:
            The voided decision with voided_at and void_reason; or an error envelope when it
            is missing or already voided.
        """
        row = self.config.consent_decisions.get(consent_reference)
        if row is None:
            return self._refuse("CONSENT_NOT_FOUND", "No consent decision with this reference.", "consent_reference")
        if not isinstance(reason, str) or not reason.strip():
            return self._refuse("REASON_REQUIRED", "reason must be a non-empty string.", "reason")
        if row.voided_at is not None:
            return self._refuse(
                "CONSENT_ALREADY_VOIDED",
                "This consent decision is already voided.",
                "consent_reference",
            )
        candidate = row.model_copy()
        candidate.voided_at = self._now()
        candidate.void_reason = reason
        self.config.consent_decisions[consent_reference] = candidate
        self._record_event(
            "CONSENT_VOIDED",
            f"Voided {candidate.status} consent on {candidate.channel_code}: {reason}",
            contact_reference=candidate.contact_reference,
            subject_reference=consent_reference,
        )
        return self._consent_payload(candidate)

    # -- suppressions ------------------------------------------------------

    @tool
    def record_suppression(
        self,
        contact_reference: str,
        scope: str,
        reason_code: str,
        evidence_reference: str,
        effective_at: str,
    ) -> dict:
        """Blocks a contact on one channel or all channels, overriding any consent.

        A suppression is not a consent withdrawal: the consent ledger is untouched, and the
        block applies in every audience from effective_at, which may predate today and may
        not be in the future.

        Args:
            contact_reference: Person to suppress, from get_membership.
            scope: PAID_SEARCH, PAID_SOCIAL, LOCAL_RADIO or ALL_CHANNELS.
            reason_code: CUSTOMER_COMPLAINT, HARD_BOUNCE, WRONG_RECIPIENT, LEGAL_HOLD,
                DECEASED or CLIENT_INSTRUCTION.
            evidence_reference: Provenance for the suppression; mandatory.
            effective_at: UTC ISO-8601 instant the block applies from; not in the future.

        Returns:
            The ACTIVE suppression with suppression_reference, scope, reason and lift fields;
            or an error envelope naming the offending field.
        """
        if not isinstance(contact_reference, str) or contact_reference not in self.config.contacts:
            return self._refuse("CONTACT_NOT_FOUND", "No contact with this reference.", "contact_reference")
        if not isinstance(scope, str) or scope not in SUPPRESSION_SCOPES:
            return self._refuse(
                "UNKNOWN_SCOPE",
                "scope must be a channel code or ALL_CHANNELS.",
                "scope",
            )
        if not isinstance(reason_code, str) or reason_code not in SUPPRESSION_REASON_CODES:
            return self._refuse(
                "UNKNOWN_REASON_CODE",
                "reason_code is not in the suppression reason catalogue.",
                "reason_code",
            )
        if not isinstance(evidence_reference, str) or not evidence_reference.strip():
            return self._refuse(
                "EVIDENCE_REQUIRED",
                "A suppression requires a non-empty evidence_reference.",
                "evidence_reference",
            )
        effective, error = self._resolve_as_of(effective_at)
        if error:
            error["error"]["field"] = "effective_at"
            return error

        reference = _next_reference(list(self.config.suppressions), "SUP-", 6)
        row = Suppression(
            suppression_reference=reference,
            contact_reference=contact_reference,
            scope=scope,
            reason_code=reason_code,
            evidence_reference=evidence_reference,
            effective_at=effective,
            recorded_at=self._now(),
            status="ACTIVE",
            lifted_at=None,
            lift_reason=None,
            lift_evidence_reference=None,
        )
        self.config.suppressions[reference] = row
        self._record_event(
            "SUPPRESSION_RECORDED",
            f"Recorded {reason_code} suppression on {scope} effective {effective}.",
            contact_reference=contact_reference,
            subject_reference=reference,
        )
        return self._suppression_payload(row)

    @tool
    def lift_suppression(
        self,
        suppression_reference: str,
        lift_reason: str,
        lift_evidence_reference: Optional[str] = None,
    ) -> dict:
        """Ends an ACTIVE suppression once its reason is resolved, without restoring consent.

        The block stops applying from the lift for forward reads and already-issued
        snapshots keep their own content. A contact lifted out of suppression with no
        GRANTED decision still reads NO_CONSENT.

        Args:
            suppression_reference: Suppression to lift, from get_membership or
                record_suppression.
            lift_reason: Why the block no longer applies, stored as lift_reason.
            lift_evidence_reference: Evidence for the lift; mandatory when the suppression
                reason is LEGAL_HOLD or DECEASED.

        Returns:
            The LIFTED suppression with lifted_at and lift fields; or an error envelope when
            it is missing, already lifted, or the mandatory lift evidence is absent.
        """
        row = self.config.suppressions.get(suppression_reference)
        if row is None:
            return self._refuse(
                "SUPPRESSION_NOT_FOUND",
                "No suppression with this reference.",
                "suppression_reference",
            )
        if not isinstance(lift_reason, str) or not lift_reason.strip():
            return self._refuse("REASON_REQUIRED", "lift_reason must be a non-empty string.", "lift_reason")
        if row.status != "ACTIVE":
            return self._refuse(
                "SUPPRESSION_ALREADY_LIFTED",
                "This suppression is already LIFTED.",
                "suppression_reference",
            )
        if row.reason_code in ("LEGAL_HOLD", "DECEASED"):
            if not isinstance(lift_evidence_reference, str) or not lift_evidence_reference.strip():
                return self._refuse(
                    "LIFT_EVIDENCE_REQUIRED",
                    "A LEGAL_HOLD or DECEASED suppression requires lift_evidence_reference.",
                    "lift_evidence_reference",
                )
        elif lift_evidence_reference is not None and not isinstance(lift_evidence_reference, str):
            return self._refuse(
                "INVALID_EVIDENCE_REFERENCE",
                "lift_evidence_reference must be a string or null.",
                "lift_evidence_reference",
            )
        candidate = row.model_copy()
        candidate.status = "LIFTED"
        candidate.lifted_at = self._now()
        candidate.lift_reason = lift_reason
        candidate.lift_evidence_reference = lift_evidence_reference
        self.config.suppressions[suppression_reference] = candidate
        self._record_event(
            "SUPPRESSION_LIFTED",
            f"Lifted suppression {suppression_reference}: {lift_reason}",
            contact_reference=candidate.contact_reference,
            subject_reference=suppression_reference,
        )
        return self._suppression_payload(candidate)
    # -- contactability ----------------------------------------------------

    @tool
    def get_contactability(
        self,
        audience_reference: str,
        contact_reference: str,
        as_of_instant: Optional[str] = None,
    ) -> dict:
        """Answers whether one contact may be targeted on each channel at a stated instant.

        Pure read. Preconditions: the audience exists and the contact exists. Evaluation
        uses the same rule as every other contactability read and as a snapshot issue, so
        the verdicts always agree.

        Args:
            audience_reference: Audience the membership is tested in.
            contact_reference: Contact to evaluate.
            as_of_instant: UTC ISO-8601 instant to evaluate at; defaults to now and may not
                be in the future.

        Returns:
            Object with audience_reference, contact_reference, as_of_instant,
            membership_status and a channels block per channel code giving contactable,
            reason_code, governing consent and blocking suppression references.
        """
        audience = self.config.audiences.get(audience_reference)
        if audience is None:
            return self._refuse("AUDIENCE_NOT_FOUND", "No audience with this reference.", "audience_reference")
        if not isinstance(contact_reference, str) or contact_reference not in self.config.contacts:
            return self._refuse("CONTACT_NOT_FOUND", "No contact with this reference.", "contact_reference")
        at_instant, error = self._resolve_as_of(as_of_instant)
        if error:
            return error
        row = self._membership_at(audience_reference, contact_reference, at_instant)
        if row is None:
            return self._refuse(
                "MEMBERSHIP_NOT_FOUND",
                "This contact has no membership in the audience at that instant.",
                "contact_reference",
            )
        state = self._member_state(row, at_instant)
        channels = {}
        for code in CHANNEL_CODES:
            verdict = dict(state["channels"][code])
            if not state["active"]:
                verdict["contactable"] = False
                verdict["reason_code"] = "WITHDRAWN_MEMBERSHIP"
            channels[code] = verdict
        return {
            "audience_reference": audience_reference,
            "contact_reference": contact_reference,
            "as_of_instant": at_instant,
            "membership_status": row.status,
            "channels": channels,
        }

    @tool
    def get_audience_contactability(
        self,
        audience_reference: str,
        as_of_instant: Optional[str] = None,
    ) -> dict:
        """Summarises how many members are contactable on each channel at an instant.

        Pure read and the exact preview of a snapshot issue: applying it at the instant
        passed to issue_audience_snapshot yields the same numbers. Each non-contactable
        membership is counted once in the first matching exclusion bucket, in the order
        WITHDRAWN_MEMBERSHIP, MISSING_IDENTIFIER, SUPPRESSED, CONSENT_WITHDRAWN, NO_CONSENT.

        Args:
            audience_reference: Audience to summarise, from list_audiences.
            as_of_instant: UTC ISO-8601 instant to evaluate at; defaults to now and may not
                be in the future.

        Returns:
            Object with audience_reference, as_of_instant, member_count, a
            channel_contactable_counts entry for every channel code (zeros included),
            contactable_on_any_channel_count and exclusion_counts.
        """
        audience = self.config.audiences.get(audience_reference)
        if audience is None:
            return self._refuse("AUDIENCE_NOT_FOUND", "No audience with this reference.", "audience_reference")
        at_instant, error = self._resolve_as_of(as_of_instant)
        if error:
            return error
        summary = self._audience_summary(audience_reference, at_instant)
        return {
            "audience_reference": audience_reference,
            "as_of_instant": at_instant,
            "member_count": summary["member_count"],
            "channel_contactable_counts": summary["channel_contactable_counts"],
            "contactable_on_any_channel_count": summary["contactable_on_any_channel_count"],
            "exclusion_counts": summary["exclusion_counts"],
        }

    # -- snapshots ---------------------------------------------------------

    @tool
    def issue_audience_snapshot(
        self,
        audience_reference: str,
        campaign_code: str,
        as_of_instant: Optional[str] = None,
    ) -> dict:
        """Issues the next numbered, immutable snapshot version for an audience and campaign.

        The audience must be ACTIVE. Counts are computed once from the facts effective at
        as_of_instant and stored; the previous ISSUED version of the same series becomes
        SUPERSEDED but keeps its own stored counts, so a plan that pinned it still reads
        exactly what it pinned. A refusal writes nothing and leaves the series unchanged.

        Args:
            audience_reference: Audience to snapshot; must be ACTIVE.
            campaign_code: Campaign code the issue is scoped to, e.g. RGO-TRAIL26; stored as
                supplied and not validated against any campaign registry.
            as_of_instant: UTC ISO-8601 instant the counts are fixed against; defaults to the
                current instant and may not be in the future.

        Returns:
            The new version with snapshot_reference, version_number, status, member_count,
            channel_contactable_counts, exclusion_counts, content_checksum and the
            supersedes/superseded-by version numbers.
        """
        audience = self.config.audiences.get(audience_reference)
        if audience is None:
            return self._refuse("AUDIENCE_NOT_FOUND", "No audience with this reference.", "audience_reference")
        if audience.status != "ACTIVE":
            return self._refuse(
                "AUDIENCE_ARCHIVED",
                "No snapshot may be issued for an ARCHIVED audience.",
                "audience_reference",
            )
        if not isinstance(campaign_code, str) or not campaign_code.strip():
            return self._refuse("INVALID_CAMPAIGN_CODE", "campaign_code must be a non-empty string.", "campaign_code")
        at_instant, error = self._resolve_as_of(as_of_instant)
        if error:
            return error

        series_ref = None
        series_versions = []
        for snapshot in self.config.snapshots.values():
            if snapshot.audience_reference != audience_reference:
                continue
            if snapshot.campaign_code != campaign_code:
                continue
            series_versions.append(snapshot)
            if series_ref is None or snapshot.snapshot_reference < series_ref:
                series_ref = snapshot.snapshot_reference
        if series_ref is None:
            existing_series = {row.snapshot_reference for row in self.config.snapshots.values()}
            series_ref = _next_reference(sorted(existing_series), "SNP-", 6)
        next_version = max((row.version_number for row in series_versions), default=0) + 1
        previous_issued = [row for row in series_versions if row.status == "ISSUED"]
        previous_issued.sort(key=lambda row: row.version_number)
        previous = previous_issued[-1] if previous_issued else None

        summary = self._audience_summary(audience_reference, at_instant)
        now = self._now()
        snapshot = AudienceSnapshot(
            snapshot_reference=series_ref,
            version_number=next_version,
            campaign_code=campaign_code,
            audience_reference=audience_reference,
            as_of_instant=at_instant,
            issued_at=now,
            status="ISSUED",
            member_count=summary["member_count"],
            channel_contactable_counts=summary["channel_contactable_counts"],
            contactable_on_any_channel_count=summary["contactable_on_any_channel_count"],
            exclusion_counts=summary["exclusion_counts"],
            content_checksum=summary["content_checksum"],
            included_contact_references=summary["included_contact_references"],
            supersedes_version_number=previous.version_number if previous else None,
            superseded_by_version_number=None,
            withdrawn_at=None,
            withdrawal_reason=None,
        )
        if previous is not None:
            updated = previous.model_copy()
            updated.status = "SUPERSEDED"
            updated.superseded_by_version_number = next_version
            self.config.snapshots[f"{updated.snapshot_reference}:{updated.version_number}"] = updated
        self.config.snapshots[f"{series_ref}:{next_version}"] = snapshot
        self._record_event(
            "SNAPSHOT_ISSUED",
            f"Issued version {next_version} for {campaign_code} at {at_instant} "
            f"({snapshot.member_count} members).",
            audience_reference=audience_reference,
            subject_reference=series_ref,
        )
        return self._snapshot_payload(snapshot)

    @tool
    def get_audience_snapshot(self, snapshot_reference: str, version_number: Optional[int] = None) -> dict:
        """Reads one numbered snapshot version in full, including its included contacts.

        Pure read. Superseded and withdrawn versions are returned unchanged, so a plan's
        pinned version stays readable after a newer issue. Omitting version_number reads the
        series' latest version.

        Args:
            snapshot_reference: Snapshot series, from list_audiences latest_snapshots or
                issue_audience_snapshot.
            version_number: Version to read; omit for the latest version of the series.

        Returns:
            The full version with its counts, content_checksum,
            included_contact_references, supersedes/superseded-by versions and withdrawal
            fields; or an error envelope when the version does not exist.
        """
        series = [row for row in self.config.snapshots.values() if row.snapshot_reference == snapshot_reference]
        if not series:
            return self._refuse(
                "SNAPSHOT_NOT_FOUND",
                "No snapshot series with this reference.",
                "snapshot_reference",
            )
        if version_number is None:
            series.sort(key=lambda row: row.version_number)
            row = series[-1]
        else:
            if isinstance(version_number, bool) or not isinstance(version_number, int):
                return self._refuse(
                    "INVALID_VERSION_NUMBER",
                    "version_number must be an integer.",
                    "version_number",
                )
            matches = [row for row in series if row.version_number == version_number]
            if not matches:
                return self._refuse(
                    "SNAPSHOT_VERSION_NOT_FOUND",
                    "No such version in this snapshot series.",
                    "version_number",
                )
            row = matches[0]
        return self._snapshot_payload(row, include_contacts=True)

    @tool
    def list_audience_snapshots(
        self,
        audience_reference: Optional[str] = None,
        campaign_code: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Lists snapshot versions by audience, campaign code and status.

        Pure read, ordered by campaign_code then version_number, so superseded and withdrawn
        versions remain visible beside the current issue. Each row carries the header fields
        and counts but not included_contact_references, which get_audience_snapshot returns.

        Args:
            audience_reference: Optional exact audience filter.
            campaign_code: Optional exact campaign code filter, e.g. RGO-TRAIL26.
            status: Optional status filter, ISSUED, SUPERSEDED or WITHDRAWN.
            limit: Page size 1-200; defaults to 50.
            offset: Rows to skip; defaults to 0.

        Returns:
            Object with items (snapshot header, counts and withdrawal fields) plus total,
            limit and offset for paging; or an error envelope for an unknown status filter.
        """
        if status is not None and status not in SNAPSHOT_STATUSES:
            return self._refuse(
                "INVALID_STATUS_FILTER",
                "status must be ISSUED, SUPERSEDED or WITHDRAWN.",
                "status",
            )
        page_limit, page_offset, error = self._page(limit, offset)
        if error:
            return error
        rows = list(self.config.snapshots.values())
        if audience_reference is not None:
            rows = [row for row in rows if row.audience_reference == audience_reference]
        if campaign_code is not None:
            rows = [row for row in rows if row.campaign_code == campaign_code]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        rows.sort(key=lambda row: (row.campaign_code, row.version_number, row.snapshot_reference))
        total = len(rows)
        return {
            "items": [self._snapshot_payload(row) for row in rows[page_offset: page_offset + page_limit]],
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
        }

    @tool
    def withdraw_audience_snapshot(self, snapshot_reference: str, version_number: int, reason: str) -> dict:
        """Marks a snapshot version wrong while keeping it readable and issuing no replacement.

        Use when the issue itself was wrong: wrong audience, wrong campaign code, or a fact
        already effective at its as_of_instant that was keyed late and omitted. The counts,
        included contacts and checksum are untouched, and no replacement version is minted
        here; the corrected content appears only in the next separately issued version. A
        plan pinning this version now cites a stale pin.

        Args:
            snapshot_reference: Snapshot series containing the version to withdraw.
            version_number: Version to withdraw.
            reason: Why the issue was wrong, stored as withdrawal_reason.

        Returns:
            The withdrawn version with status WITHDRAWN, withdrawn_at, withdrawal_reason and
            its unchanged counts; or an error envelope when it is missing or already
            withdrawn.
        """
        if isinstance(version_number, bool) or not isinstance(version_number, int):
            return self._refuse("INVALID_VERSION_NUMBER", "version_number must be an integer.", "version_number")
        key = f"{snapshot_reference}:{version_number}"
        row = self.config.snapshots.get(key)
        if row is None:
            return self._refuse(
                "SNAPSHOT_VERSION_NOT_FOUND",
                "No such version in this snapshot series.",
                "version_number",
            )
        if not isinstance(reason, str) or not reason.strip():
            return self._refuse("REASON_REQUIRED", "reason must be a non-empty string.", "reason")
        if row.status == "WITHDRAWN":
            return self._refuse(
                "SNAPSHOT_ALREADY_WITHDRAWN",
                "This snapshot version is already WITHDRAWN.",
                "version_number",
            )
        candidate = row.model_copy()
        candidate.status = "WITHDRAWN"
        candidate.withdrawn_at = self._now()
        candidate.withdrawal_reason = reason
        self.config.snapshots[key] = candidate
        self._record_event(
            "SNAPSHOT_WITHDRAWN",
            f"Withdrew version {version_number} of {candidate.snapshot_reference}: {reason}",
            audience_reference=candidate.audience_reference,
            subject_reference=candidate.snapshot_reference,
        )
        return self._snapshot_payload(candidate)
    # -- ledgers -----------------------------------------------------------

    @tool
    def list_consent_decisions(
        self,
        contact_reference: Optional[str] = None,
        audience_reference: Optional[str] = None,
        channel_code: Optional[str] = None,
        as_of_instant: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Reads the append-only consent ledger, including superseded and voided rows.

        Pure read, ordered by contact_reference, channel_code, effective_at then
        recorded_at. Voided rows keep their void fields so the withdrawal history stays
        readable, and each row is flagged governing or not at as_of_instant.

        Args:
            contact_reference: Optional exact contact filter.
            audience_reference: Optional audience filter: only contacts holding a
                membership in that audience are returned.
            channel_code: Optional channel filter, PAID_SEARCH, PAID_SOCIAL or LOCAL_RADIO.
            as_of_instant: UTC ISO-8601 instant used to flag the governing decision;
                defaults to the current instant.
            limit: Page size 1-200; defaults to 50.
            offset: Rows to skip; defaults to 0.

        Returns:
            Object with items (decision fields plus is_governing) and as_of_instant, total,
            limit and offset for paging; or an error envelope for an unknown channel.
        """
        if channel_code is not None and channel_code not in CHANNEL_CODES:
            return self._refuse(
                "UNKNOWN_CHANNEL_CODE",
                "channel_code must be PAID_SEARCH, PAID_SOCIAL or LOCAL_RADIO.",
                "channel_code",
            )
        if audience_reference is not None and audience_reference not in self.config.audiences:
            return self._refuse("AUDIENCE_NOT_FOUND", "No audience with this reference.", "audience_reference")
        page_limit, page_offset, error = self._page(limit, offset)
        if error:
            return error
        at_instant, error = self._resolve_as_of(as_of_instant)
        if error:
            return error

        allowed_contacts = None
        if audience_reference is not None:
            allowed_contacts = {
                row.contact_reference
                for row in self.config.memberships.values()
                if row.audience_reference == audience_reference
            }
        rows = list(self.config.consent_decisions.values())
        if contact_reference is not None:
            rows = [row for row in rows if row.contact_reference == contact_reference]
        if allowed_contacts is not None:
            rows = [row for row in rows if row.contact_reference in allowed_contacts]
        if channel_code is not None:
            rows = [row for row in rows if row.channel_code == channel_code]
        rows.sort(
            key=lambda row: (row.contact_reference, row.channel_code, row.effective_at, row.recorded_at, row.sequence)
        )
        items = []
        for row in rows:
            decision = self._governing_consent(row.contact_reference, row.channel_code, at_instant)
            is_governing = decision is not None and decision.consent_reference == row.consent_reference
            items.append(self._consent_payload(row, is_governing=is_governing))
        total = len(items)
        return {
            "items": items[page_offset: page_offset + page_limit],
            "as_of_instant": at_instant,
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
        }

    @tool
    def list_audience_events(
        self,
        audience_reference: Optional[str] = None,
        contact_reference: Optional[str] = None,
        event_type: Optional[str] = None,
        occurred_from: Optional[str] = None,
        occurred_to: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Reads the append-only trail of register writes for audit.

        Pure read, ordered by occurred_at then insertion order. Filters are exact and an
        omitted filter is not applied; an unknown event_type returns an empty page, while a
        reversed instant range is refused.

        Args:
            audience_reference: Optional exact audience filter.
            contact_reference: Optional exact contact filter.
            event_type: Optional event type, e.g. MEMBERS_ADDED, CONSENT_RECORDED,
                SUPPRESSION_RECORDED or SNAPSHOT_ISSUED.
            occurred_from: Optional inclusive lower bound on occurred_at, UTC ISO-8601.
            occurred_to: Optional inclusive upper bound on occurred_at, UTC ISO-8601.
            limit: Page size 1-200; defaults to 50.
            offset: Rows to skip; defaults to 0.

        Returns:
            Object with items (event_reference, event_type, occurred_at, audience and contact
            references, subject_reference and summary) plus total, limit and offset.
        """
        page_limit, page_offset, error = self._page(limit, offset)
        if error:
            return error
        lower = None
        upper = None
        if occurred_from is not None:
            lower = _parse_instant(occurred_from)
            if lower is None:
                return self._refuse(
                    "INVALID_INSTANT",
                    "occurred_from must be an ISO-8601 UTC instant.",
                    "occurred_from",
                )
        if occurred_to is not None:
            upper = _parse_instant(occurred_to)
            if upper is None:
                return self._refuse(
                    "INVALID_INSTANT",
                    "occurred_to must be an ISO-8601 UTC instant.",
                    "occurred_to",
                )
        if lower is not None and upper is not None and upper < lower:
            return self._refuse(
                "INVALID_TIME_RANGE",
                "occurred_to must not precede occurred_from.",
                "occurred_to",
            )
        rows = list(self.config.audience_events.values())
        if audience_reference is not None:
            rows = [row for row in rows if row.audience_reference == audience_reference]
        if contact_reference is not None:
            rows = [row for row in rows if row.contact_reference == contact_reference]
        if event_type is not None:
            rows = [row for row in rows if row.event_type == event_type]
        if lower is not None or upper is not None:
            kept = []
            for row in rows:
                moment = _parse_instant(row.occurred_at)
                if moment is None:
                    continue
                if lower is not None and moment < lower:
                    continue
                if upper is not None and moment > upper:
                    continue
                kept.append(row)
            rows = kept
        rows.sort(key=lambda row: (row.occurred_at, row.event_reference))
        total = len(rows)
        return {
            "items": [self._event_payload(row) for row in rows[page_offset: page_offset + page_limit]],
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
        }


TOOL_CLASS = AudienceBook
