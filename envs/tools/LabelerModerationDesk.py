"""LabelerModerationDesk - the operations desk of an atproto labeler service.

Inbound user reports are routed into queues, assigned and escalated, resolved by
closing or by emitting moderation actions against the reported subject, and every
transition is written to a per-report audit trail.  Resolved label actions are
published as signed com.atproto.label objects queryable through the label stream.
"""

from __future__ import annotations

import base64
import copy
import fnmatch
import hashlib
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data (verbatim tokens from the atproto / ozone lexicons)
# ---------------------------------------------------------------------------

R_SPAM = "tools.ozone.report.defs#reasonMisleadingSpam"
R_BOT = "tools.ozone.report.defs#reasonMisleadingBot"
R_IMPERSONATION = "tools.ozone.report.defs#reasonMisleadingImpersonation"
R_SCAM = "tools.ozone.report.defs#reasonMisleadingScam"
R_MISLEADING_OTHER = "tools.ozone.report.defs#reasonMisleadingOther"
R_TROLL = "tools.ozone.report.defs#reasonHarassmentTroll"
R_HARASS_TARGETED = "tools.ozone.report.defs#reasonHarassmentTargeted"
R_HARASS_HATE = "tools.ozone.report.defs#reasonHarassmentHateSpeech"
R_HARASS_DOXX = "tools.ozone.report.defs#reasonHarassmentDoxxing"
R_CSAM = "tools.ozone.report.defs#reasonChildSafetyCSAM"
R_CS_GROOM = "tools.ozone.report.defs#reasonChildSafetyGroom"
R_CS_PRIVACY = "tools.ozone.report.defs#reasonChildSafetyPrivacy"
R_CS_OTHER = "tools.ozone.report.defs#reasonChildSafetyOther"
R_VIOLENCE_THREATS = "tools.ozone.report.defs#reasonViolenceThreats"
R_VIOLENCE_EXTREMIST = "tools.ozone.report.defs#reasonViolenceExtremistContent"
R_SEXUAL_UNLABELED = "tools.ozone.report.defs#reasonSexualUnlabeled"
R_SEXUAL_NCII = "tools.ozone.report.defs#reasonSexualNCII"
R_SELF_HARM = "tools.ozone.report.defs#reasonSelfHarmContent"
R_RULE_SITE_SECURITY = "tools.ozone.report.defs#reasonRuleSiteSecurity"
R_RULE_PROHIBITED_SALES = "tools.ozone.report.defs#reasonRuleProhibitedSales"
R_RULE_BAN_EVASION = "tools.ozone.report.defs#reasonRuleBanEvasion"
R_APPEAL = "tools.ozone.report.defs#reasonAppeal"
R_OTHER = "tools.ozone.report.defs#reasonOther"

REASON_TYPES: List[str] = [
    R_SPAM, R_BOT, R_IMPERSONATION, R_SCAM,
    "tools.ozone.report.defs#reasonMisleadingElections", R_MISLEADING_OTHER,
    R_TROLL, R_HARASS_TARGETED, R_HARASS_HATE, R_HARASS_DOXX,
    "tools.ozone.report.defs#reasonHarassmentOther",
    R_CSAM, R_CS_GROOM, R_CS_PRIVACY,
    "tools.ozone.report.defs#reasonChildSafetyHarassment", R_CS_OTHER,
    R_VIOLENCE_THREATS, "tools.ozone.report.defs#reasonViolenceGraphicContent",
    R_VIOLENCE_EXTREMIST, "tools.ozone.report.defs#reasonViolenceAnimal",
    "tools.ozone.report.defs#reasonViolenceTrafficking",
    R_SEXUAL_UNLABELED, R_SEXUAL_NCII, "tools.ozone.report.defs#reasonSexualDeepfake",
    R_SELF_HARM, "tools.ozone.report.defs#reasonSelfHarmED",
    "tools.ozone.report.defs#reasonSelfHarmStunts", "tools.ozone.report.defs#reasonSelfHarmSubstances",
    R_RULE_SITE_SECURITY, R_RULE_PROHIBITED_SALES, R_RULE_BAN_EVASION,
    "tools.ozone.report.defs#reasonRuleOther", R_APPEAL, R_OTHER,
    "com.atproto.moderation.defs#reasonSpam",
    "com.atproto.moderation.defs#reasonViolation",
    "com.atproto.moderation.defs#reasonMisleading",
    "com.atproto.moderation.defs#reasonSexual",
    "com.atproto.moderation.defs#reasonRude",
    "com.atproto.moderation.defs#reasonOther",
]

# Reasons that may only ever be sent to the moderation authority: never publicly labeled.
AUTHORITY_ONLY_REASONS: List[str] = [R_CSAM, R_CS_GROOM, R_CS_OTHER, R_VIOLENCE_EXTREMIST]

REPORT_STATUSES: List[str] = ["open", "queued", "assigned", "escalated", "closed"]
OPEN_STATUSES: List[str] = ["open", "queued", "assigned"]

REVIEW_OPEN = "tools.ozone.moderation.defs#reviewOpen"
REVIEW_ESCALATED = "tools.ozone.moderation.defs#reviewEscalated"
REVIEW_CLOSED = "tools.ozone.moderation.defs#reviewClosed"
REVIEW_NONE = "tools.ozone.moderation.defs#reviewNone"
REVIEW_STATES: List[str] = [REVIEW_OPEN, REVIEW_ESCALATED, REVIEW_CLOSED, REVIEW_NONE]

ROLE_ADMIN = "tools.ozone.team.defs#roleAdmin"
ROLE_MODERATOR = "tools.ozone.team.defs#roleModerator"
ROLE_TRIAGE = "tools.ozone.team.defs#roleTriage"
ROLE_VERIFIER = "tools.ozone.team.defs#roleVerifier"
ROLES: List[str] = [ROLE_ADMIN, ROLE_MODERATOR, ROLE_TRIAGE, ROLE_VERIFIER]
WORKFLOW_ROLES: List[str] = [ROLE_ADMIN, ROLE_MODERATOR, ROLE_TRIAGE]
LABEL_ROLES: List[str] = [ROLE_ADMIN, ROLE_MODERATOR]

ACT_QUEUE = "tools.ozone.report.defs#queueActivity"
ACT_ASSIGNMENT = "tools.ozone.report.defs#assignmentActivity"
ACT_ESCALATION = "tools.ozone.report.defs#escalationActivity"
ACT_CLOSE = "tools.ozone.report.defs#closeActivity"
ACT_REOPEN = "tools.ozone.report.defs#reopenActivity"
ACT_NOTE = "tools.ozone.report.defs#noteActivity"

MEV_LABEL = "tools.ozone.moderation.defs#modEventLabel"
MEV_TAKEDOWN = "tools.ozone.moderation.defs#modEventTakedown"
MEV_REVERSE_TAKEDOWN = "tools.ozone.moderation.defs#modEventReverseTakedown"
MEV_RESOLVE_APPEAL = "tools.ozone.moderation.defs#modEventResolveAppeal"
MEV_COMMENT = "tools.ozone.moderation.defs#modEventComment"
MEV_REPORT = "tools.ozone.moderation.defs#modEventReport"
MEV_ESCALATE = "tools.ozone.moderation.defs#modEventEscalate"
MEV_MUTE = "tools.ozone.moderation.defs#modEventMute"
MEV_UNMUTE = "tools.ozone.moderation.defs#modEventUnmute"
MEV_MUTE_REPORTER = "tools.ozone.moderation.defs#modEventMuteReporter"
MEV_UNMUTE_REPORTER = "tools.ozone.moderation.defs#modEventUnmuteReporter"
MEV_TAG = "tools.ozone.moderation.defs#modEventTag"
MEV_PRIORITY = "tools.ozone.moderation.defs#modEventPriorityScore"

SEVERITY_LEVELS: List[str] = ["sev-0", "sev-1", "sev-2", "sev-3", "sev-4"]
TARGET_SERVICES: List[str] = ["appview", "pds"]
QUEUE_SUBJECT_TYPES: List[str] = ["account", "record", "message", "conversation"]

REDACTION_LABEL_VALUES: List[str] = ["!hide", "!takedown"]

_LABEL_VALUE_SPECS = [
    ("!hide", "alert", "content", "hide", False, "Hide", "Content that should be hidden entirely."),
    ("!warn", "alert", "none", "warn", False, "Warning", "Content that should sit behind a warning."),
    ("!no-unauthenticated", "alert", "content", "hide", False, "Login required",
     "Content only shown to authenticated users."),
    ("porn", "alert", "media", "hide", True, "Pornography", "Explicit adult content."),
    ("sexual", "alert", "media", "hide", True, "Sexual", "Sexually suggestive content."),
    ("nudity", "alert", "media", "hide", True, "Nudity", "Non-sexual nudity."),
    ("graphic-media", "alert", "media", "warn", False, "Graphic media", "Violent or graphic media."),
    ("bot", "inform", "none", "warn", False, "Bot", "Automated account."),
    ("spam", "alert", "none", "hide", False, "Spam",
     "Frequent unwanted promotion, replies, or mentions."),
    ("impersonation", "alert", "none", "warn", False, "Impersonation",
     "Account pretending to be somebody else."),
    ("scam", "alert", "none", "warn", False, "Scam", "Fraudulent solicitation."),
    ("doxxing", "alert", "none", "hide", False, "Doxxing",
     "Publication of private identifying information."),
    ("ai-generated", "inform", "none", "ignore", False, "AI generated", "Synthetic or AI generated media."),
    ("misleading", "inform", "none", "warn", False, "Misleading", "Content likely to mislead."),
    ("unlabeled-media", "alert", "media", "warn", False, "Unlabeled media",
     "Media missing a required adult label."),
    ("prohibited-sales", "alert", "none", "warn", False, "Prohibited sales",
     "Promoting or selling prohibited items or services."),
]
LABEL_VALUES: List[str] = [spec[0] for spec in _LABEL_VALUE_SPECS]

SUBJECT_COLLECTIONS: List[str] = [
    "app.bsky.feed.post",
    "app.bsky.actor.profile",
    "app.bsky.feed.repost",
    "app.bsky.graph.list",
    "app.bsky.graph.listitem",
    "app.bsky.feed.threadgate",
    "app.bsky.feed.postgate",
    "app.bsky.labeler.service",
    "chat.bsky.convo.defs#messageRef",
]

POLICY_KEYS: List[str] = [
    "spam", "bot-activity", "impersonation", "scam", "harassment", "targeted-harassment",
    "hate-speech", "doxxing", "child-safety", "violence", "graphic-violence", "extremism",
    "self-harm", "unlabeled-sexual-content", "ncii", "prohibited-sales", "site-security",
    "ban-evasion",
]

# ---------------------------------------------------------------------------
# Fixed identities and time helpers (the desk's clock lives in state only)
# ---------------------------------------------------------------------------

_SEED_NOW = "2026-06-01T14:30:00.000Z"
_SVC_DID = "did:plc:lblrmodsvc7k3xvq2pcn4dzt"
_ADMIN_DID = "did:plc:adminlead2qv7fd3x9kzm"
_MOD_DID = "did:plc:modgita7xk2pqr5n4m8v"
_TRIAGE_DID = "did:plc:modkaitox9wq3r7f2nbv"
_VERIFIER_DID = "did:plc:verav9m3kz4p2q8n7t6x"
_MEMBER_HANDLES = {
    _ADMIN_DID: "lead.quietroom.example",
    _MOD_DID: "gita.quietroom.example",
    _TRIAGE_DID: "kaito.quietroom.example",
    _VERIFIER_DID: "vera.quietroom.example",
}
_PERMANENT_UNTIL = "9999-12-31T23:59:59.999Z"


def _iso(dt: datetime) -> str:
    """Render a datetime as an ISO-8601 UTC string with millisecond precision."""
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse_ts(ts: str) -> datetime:
    """Parse an ISO-8601 timestamp produced by this module."""
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _hours_before(hours: float) -> str:
    """A seed timestamp that many hours before the desk's simulated now."""
    return _iso(_parse_ts(_SEED_NOW) - timedelta(hours=hours))


def _hours_after(ts: str, hours: float) -> str:
    """`ts` plus that many hours."""
    return _iso(_parse_ts(ts) + timedelta(hours=hours))


def _minutes_after(ts: str, minutes: float) -> str:
    """`ts` plus that many minutes."""
    return _iso(_parse_ts(ts) + timedelta(minutes=minutes))


def _handle_for_did(did: str) -> str:
    """Deterministic handle projection for a did."""
    if did == _SVC_DID:
        return "labels.quietroom.example"
    if did in _MEMBER_HANDLES:
        return _MEMBER_HANDLES[did]
    return f"{did.split(':')[-1]}.bsky.social"


def _handle_for_subject(ref: dict) -> str:
    """Deterministic handle projection for a subject reference."""
    if ref.get("type") == "account":
        return _handle_for_did(str(ref.get("subject")))
    parts = str(ref.get("subject", "")).split("/")
    repo = parts[2] if len(parts) > 2 else ""
    return _handle_for_did(repo) if repo else ""


def _signature(src: str, uri: str, val: str, cts: str, neg: bool) -> str:
    """Deterministic stand-in for the DRISL/CBOR label signature."""
    raw = f"{src}|{uri}|{val}|{cts}|{int(neg)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _collection_of(uri: str) -> str:
    """The collection part of an at:// record URI."""
    parts = uri.split("/")
    return parts[3] if len(parts) > 3 else ""


def _repo_of(uri: str) -> str:
    """The repo did part of an at:// record URI."""
    parts = uri.split("/")
    return parts[2] if len(parts) > 2 else ""


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2 models)
# ---------------------------------------------------------------------------


class LabelValueLocale(BaseModel):
    """One localized string bundle for a label value definition."""

    lang: str = Field(..., description="BCP-47 language code, e.g. 'en'")
    name: str = Field(..., description="Localized short display name")
    description: str = Field(..., description="Localized longer description")


class LabelValueDefinition(BaseModel):
    """A label value declared by this labeler service."""

    identifier: str = Field(..., description="The label value token being defined")
    severity: str = Field(default="inform", description="inform, alert or none")
    blurs: str = Field(default="none", description="content, media or none")
    default_setting: str = Field(default="warn", description="ignore, warn or hide")
    adult_only: bool = Field(default=False, description="Requires adult content to be enabled")
    locales: List[LabelValueLocale] = Field(
        default_factory=list, description="Localized names and descriptions"
    )


class LabelerPolicies(BaseModel):
    """The complete set of label values this labeler may publish."""

    label_values: List[str] = Field(
        default_factory=list, description="Label values this labeler may issue"
    )
    label_value_definitions: List[LabelValueDefinition] = Field(
        default_factory=list, description="Labeler-scoped definitions for those values"
    )


class LabelerService(BaseModel):
    """The desk's own identity and declared moderation scope."""

    did: str = Field(..., description="Labeler service did; the src of every published label")
    handle: str = Field(default="", description="Public handle of the labeler account")
    display_name: str = Field(default="", description="Public display name of the labeler")
    record_cid: str = Field(default="", description="CID of the labeler service declaration record")
    service_endpoint: str = Field(default="", description="Base URL of the labeler HTTP service")
    policies: LabelerPolicies = Field(
        default_factory=LabelerPolicies, description="Declared label values and policy scope"
    )
    reason_types: List[str] = Field(
        default_factory=list, description="Report reason NSIDs in scope; empty means all allowed"
    )
    subject_types: List[str] = Field(
        default_factory=list, description="Subject types accepted in reports"
    )
    subject_collections: List[str] = Field(
        default_factory=list, description="Record collections accepted in reports"
    )
    created_at: str = Field(default="", description="Declaration record timestamp")


class Moderator(BaseModel):
    """A desk team member and their permission tier."""

    did: str = Field(..., description="Member identity (did:plc:...)")
    role: str = Field(default=ROLE_TRIAGE, description="roleAdmin, roleModerator, roleTriage or roleVerifier")
    disabled: bool = Field(default=False, description="Disabled members may perform no action")
    created_at: str = Field(default="", description="Membership creation timestamp")
    updated_at: str = Field(default="", description="Last membership change timestamp")
    last_updated_by: Optional[str] = Field(default=None, description="Who last changed this member")


class QueueStats(BaseModel):
    """Aggregate counters for one routing queue."""

    pending_count: int = Field(default=0, ge=0, description="Unresolved reports routed to the queue")
    actioned_count: int = Field(default=0, ge=0, description="Closed reports of the queue")
    escalated_count: int = Field(default=0, ge=0, description="Escalated reports of the queue")
    inbound_count: int = Field(default=0, ge=0, description="Reports received in the last 24 hours")
    action_rate: Optional[int] = Field(
        default=None, description="Percent of inbound reports actioned; absent when inbound_count is 0"
    )
    avg_handling_time_sec: int = Field(default=0, ge=0, description="Mean seconds to close a report")
    last_updated: str = Field(default="", description="When these counters were last refreshed")


class Queue(BaseModel):
    """Deterministic routing scope and ownership container."""

    id: int = Field(..., ge=1, description="Queue ID, primary key")
    name: str = Field(..., description="Display name of the queue")
    subject_types: List[str] = Field(
        default_factory=list, description="Subject types accepted: account, record, message, conversation"
    )
    collection: Optional[str] = Field(default=None, description="Record collection filter NSID")
    report_types: List[str] = Field(
        default_factory=list, description="Report reason NSIDs accepted; maximum 25"
    )
    description: Optional[str] = Field(default=None, description="Human description of the scope")
    recommended_policies: List[str] = Field(
        default_factory=list, description="Policy keys recommended when actioning"
    )
    created_by: str = Field(default="", description="DID of the creating moderator")
    created_at: str = Field(default="", description="Creation timestamp")
    updated_at: str = Field(default="", description="Last configuration change")
    enabled: bool = Field(default=True, description="Disabled queues receive no new reports")
    deleted_at: Optional[str] = Field(default=None, description="Soft delete marker")
    stats: QueueStats = Field(default_factory=QueueStats, description="Live backlog counters")


class QueueAssignment(BaseModel):
    """Ownership record linking a moderator to a queue."""

    id: int = Field(..., ge=1, description="Assignment row ID")
    did: str = Field(..., description="Assigned moderator DID")
    queue_id: int = Field(..., ge=1, description="Queue that is owned")
    start_at: str = Field(..., description="Assignment start timestamp")
    end_at: Optional[str] = Field(default=None, description="Assignment end; None while active")


class ReportAssignment(BaseModel):
    """Ownership record linking a moderator to one report."""

    id: int = Field(..., ge=1, description="Assignment row ID")
    did: str = Field(..., description="Assigned moderator DID")
    report_id: int = Field(..., ge=1, description="The assigned report")
    assigned_at: str = Field(..., description="When the assignment started")
    end_at: Optional[str] = Field(default=None, description="When the assignment ended; None while active")


class SubjectRef(BaseModel):
    """What a report is about: an account did or a record at:// URI plus CID."""

    type: str = Field(default="account", description="account, record or chat")
    subject: str = Field(..., description="did: for an account subject, at:// URI for a record")
    cid: Optional[str] = Field(default=None, description="Record version CID for record subjects")


class RecordsStats(BaseModel):
    """Aggregate record-level counters for one subject."""

    total_reports: int = Field(default=0, ge=0, description="Reports ever filed on the subject")
    reported_count: int = Field(default=0, ge=0, description="Reports still awaiting review")
    escalated_count: int = Field(default=0, ge=0, description="Escalated reports on the subject")
    appealed_count: int = Field(default=0, ge=0, description="Appeal reports on the subject")
    subject_count: int = Field(default=1, ge=0, description="Subjects covered by this row")
    pending_count: int = Field(default=0, ge=0, description="1 while in reviewOpen or reviewEscalated")
    processed_count: int = Field(default=0, ge=0, description="1 while in reviewNone or reviewClosed")
    takendown_count: int = Field(default=0, ge=0, description="1 while taken down")


class AccountStats(BaseModel):
    """Aggregate account-level counters for one subject."""

    report_count: int = Field(default=0, ge=0, description="Reports filed against the subject")
    appeal_count: int = Field(default=0, ge=0, description="Appeals filed by the subject")
    suspend_count: int = Field(default=0, ge=0, description="Suspensions applied to the subject")
    escalate_count: int = Field(default=0, ge=0, description="Escalations on the subject")
    takedown_count: int = Field(default=0, ge=0, description="Takedowns applied to the subject")


class AccountStrike(BaseModel):
    """Strike bookkeeping for one subject."""

    active_strike_count: int = Field(default=0, ge=0, description="Strikes that still count")
    total_strike_count: int = Field(default=0, ge=0, description="Strikes ever applied")
    first_strike_at: Optional[str] = Field(default=None, description="When the first strike was applied")
    last_strike_at: Optional[str] = Field(default=None, description="When the last strike was applied")


class SubjectStatus(BaseModel):
    """Aggregate per-subject moderation state machine."""

    id: int = Field(..., ge=1, description="Status row ID")
    subject: SubjectRef = Field(..., description="repoRef or strongRef identifying the subject")
    subject_repo_handle: str = Field(default="", description="Handle of the authoring repo")
    created_at: str = Field(default="", description="First moderation event on the subject")
    updated_at: str = Field(default="", description="Last status update")
    review_state: str = Field(default=REVIEW_NONE, description="reviewOpen, reviewEscalated, reviewClosed or reviewNone")
    comment: Optional[str] = Field(default=None, description="Sticky comment on the subject")
    priority_score: int = Field(default=0, ge=0, le=100, description="Triage priority, 0-100, higher is more urgent")
    mute_until: Optional[str] = Field(default=None, description="Subject mute expiry")
    mute_reporting_until: Optional[str] = Field(default=None, description="Reporter-mute expiry")
    last_reviewed_by: Optional[str] = Field(default=None, description="Last moderator to action the subject")
    last_reviewed_at: Optional[str] = Field(default=None, description="Timestamp of the last moderator action")
    last_reported_at: Optional[str] = Field(default=None, description="Timestamp of the last inbound report")
    last_appealed_at: Optional[str] = Field(default=None, description="When the subject appealed")
    takendown: bool = Field(default=False, description="Currently taken down")
    appealed: bool = Field(default=False, description="True while an action is under appeal")
    suspend_until: Optional[str] = Field(default=None, description="Takedown auto-expiry")
    strike_expires_at: Optional[str] = Field(default=None, description="Bound of the current strike window")
    tags: List[str] = Field(default_factory=list, description="Team-visible internal tags")
    records_stats: RecordsStats = Field(default_factory=RecordsStats, description="Report counters")
    account_stats: AccountStats = Field(default_factory=AccountStats, description="Account counters")
    account_strike: AccountStrike = Field(default_factory=AccountStrike, description="Strike counters")


class ModEventPayload(BaseModel):
    """Typed payload of one moderation event (a flattened modEvent* union)."""

    type: str = Field(..., description="$type of the modEvent union member")
    comment: Optional[str] = Field(default=None, description="Free text recorded on the event")
    create_label_vals: List[str] = Field(default_factory=list, description="Label values to publish")
    negate_label_vals: List[str] = Field(default_factory=list, description="Label values to retract")
    duration_in_hours: Optional[int] = Field(default=None, description="Lifetime of the effect")
    acknowledge_account_subjects: Optional[bool] = Field(
        default=None, description="Also resolve reports on content authored by the account"
    )
    policies: List[str] = Field(default_factory=list, description="Policy keys that drove the decision")
    severity_level: Optional[str] = Field(default=None, description="sev-0 through sev-4")
    target_services: List[str] = Field(default_factory=list, description="appview and/or pds")
    strike_count: Optional[int] = Field(default=None, description="Strikes added or subtracted")
    strike_expires_at: Optional[str] = Field(default=None, description="When added strikes expire")
    sticky: Optional[bool] = Field(default=None, description="Keep a comment on the subject status")
    score: Optional[int] = Field(default=None, description="Priority score 0-100")
    tags_add: List[str] = Field(default_factory=list, description="Tags to add")
    tags_remove: List[str] = Field(default_factory=list, description="Tags to remove")
    report_type: Optional[str] = Field(default=None, description="Report reason for intake events")
    is_reporter_muted: Optional[bool] = Field(default=None, description="Reporter was muted at intake")


class ModerationEvent(BaseModel):
    """One append-only subject action ledger row."""

    id: int = Field(..., ge=1, description="Monotonic event ID referenced by report.action_event_ids")
    event: ModEventPayload = Field(..., description="Typed action payload")
    subject: SubjectRef = Field(..., description="repoRef or strongRef the event acts on")
    subject_blob_cids: List[str] = Field(default_factory=list, description="Blobs attached to the event")
    created_by: str = Field(..., description="Acting moderator, or the labeler service DID when automated")
    created_at: str = Field(..., description="Event timestamp")
    creator_handle: str = Field(default="", description="Hydrated handle of the creator")
    subject_handle: str = Field(default="", description="Hydrated handle of the subject")
    external_id: Optional[str] = Field(default=None, description="Dedupe key supplied by the emitter")


class ReportActivityKind(BaseModel):
    """The activity union member recorded on one audit row."""

    type: str = Field(..., description="queueActivity, assignmentActivity, escalationActivity, closeActivity, reopenActivity or noteActivity")
    previous_status: Optional[str] = Field(
        default=None, description="Report status before the transition, copied from the report row"
    )


class ActivityMeta(BaseModel):
    """Loose metadata attached to an audit row."""

    queue_id: Optional[int] = Field(default=None, description="Queue the report was routed to")
    assignment_id: Optional[int] = Field(default=None, description="Assignment created or ended")


class ReportActivity(BaseModel):
    """One entry in a report's audit trail."""

    id: int = Field(..., ge=1, description="Activity ID")
    report_id: int = Field(..., ge=1, description="Owning report")
    activity: ReportActivityKind = Field(..., description="The transition that happened")
    internal_note: Optional[str] = Field(default=None, description="Moderator-only note")
    public_note: Optional[str] = Field(default=None, description="Note potentially visible to the reporter")
    meta: ActivityMeta = Field(default_factory=ActivityMeta, description="Loose metadata")
    is_automated: bool = Field(default=False, description="True when an automated process wrote this row")
    created_by: str = Field(..., description="Actor DID, or the labeler service DID when automated")
    created_at: str = Field(..., description="Activity timestamp")


class Report(BaseModel):
    """One inbound user report with its own triage lifecycle."""

    id: int = Field(..., ge=1, description="Report ID, primary key")
    event_id: int = Field(..., ge=1, description="ID of the moderation event that created the report")
    status: str = Field(default="open", description="open, queued, assigned, escalated or closed")
    subject: SubjectRef = Field(..., description="The reported subject with its details")
    report_type: str = Field(..., description="Report reason NSID")
    reported_by: str = Field(default="", description="DID of the reporting user")
    reporter: SubjectRef = Field(..., description="Subject view of the reporter account")
    comment: Optional[str] = Field(default=None, description="Reporter free-text comment")
    created_at: str = Field(..., description="When the report was created")
    updated_at: Optional[str] = Field(default=None, description="Last update")
    queued_at: Optional[str] = Field(default=None, description="When the report was routed to its queue")
    action_event_ids: List[int] = Field(
        default_factory=list, description="Event IDs actioned against this report, sorted descending"
    )
    action_note: Optional[str] = Field(default=None, description="Note sent to the reporter on resolution")
    active_assignment_id: Optional[int] = Field(default=None, description="Active report assignment row")
    queue_id: Optional[int] = Field(default=None, description="Queue the report is routed to")
    is_muted: bool = Field(default=False, description="Reporter or subject was muted at intake")
    is_automated: bool = Field(default=False, description="Emitted by automated tooling")


class Label(BaseModel):
    """One signed entry in the desk's public label stream."""

    id: int = Field(..., ge=1, description="Label stream row ID")
    ver: int = Field(default=1, ge=1, description="Label schema version; currently always 1")
    src: str = Field(..., description="Authority that generated the label; this labeler's DID")
    uri: str = Field(..., description="at:// URI for a record, did: for an account")
    cid: Optional[str] = Field(default=None, description="Pins the label to a record version")
    val: str = Field(..., description="Label value token")
    neg: bool = Field(default=False, description="True retracts an earlier label for the same triple")
    cts: str = Field(..., description="Creation timestamp used to decide which label is current")
    exp: Optional[str] = Field(default=None, description="Expiry; expired labels are not hydrated")
    sig: str = Field(default="", description="Signature from the #atproto_label key")


class DeskState(BaseModel):
    """Complete state of the labeling-service moderation desk."""

    model_config = ConfigDict(validate_default=True)

    current_time: str = Field(default=_SEED_NOW, description="Desk's simulated now as an ISO-8601 string")
    acting_did: str = Field(default=_ADMIN_DID, description="DID of the member performing tool calls")
    labeler_service: LabelerService = Field(
        default_factory=lambda: _seed_slice("labeler_service"),
        description="The single labeler service declaration",
    )
    moderators: Dict[str, Moderator] = Field(
        default_factory=lambda: _seed_slice("moderators"),
        description="Team members keyed by DID",
    )
    queues: Dict[int, Queue] = Field(
        default_factory=lambda: _seed_slice("queues"),
        description="Routing queues keyed by queue ID",
    )
    queue_assignments: Dict[int, QueueAssignment] = Field(
        default_factory=lambda: _seed_slice("queue_assignments"),
        description="Queue ownership rows keyed by assignment ID",
    )
    reports: Dict[int, Report] = Field(
        default_factory=lambda: _seed_slice("reports"),
        description="Inbound reports keyed by report ID",
    )
    report_assignments: Dict[int, ReportAssignment] = Field(
        default_factory=lambda: _seed_slice("report_assignments"),
        description="Report ownership rows keyed by assignment ID",
    )
    report_activities: Dict[int, ReportActivity] = Field(
        default_factory=lambda: _seed_slice("report_activities"),
        description="Per-report audit trail keyed by activity ID",
    )
    moderation_events: Dict[int, ModerationEvent] = Field(
        default_factory=lambda: _seed_slice("moderation_events"),
        description="Append-only subject action ledger keyed by event ID",
    )
    subject_statuses: Dict[str, SubjectStatus] = Field(
        default_factory=lambda: _seed_slice("subject_statuses"),
        description="Aggregate subject status keyed by subject identifier",
    )
    labels: Dict[str, Label] = Field(
        default_factory=lambda: _seed_slice("labels"),
        description="Public label stream rows keyed by label row ID",
    )
    queue_seq: int = Field(default_factory=lambda: _seed_slice("queue_seq"), ge=1, description="Next queue ID to allocate")
    report_seq: int = Field(default_factory=lambda: _seed_slice("report_seq"), ge=1, description="Next report ID to allocate")
    activity_seq: int = Field(default_factory=lambda: _seed_slice("activity_seq"), ge=1, description="Next report activity ID to allocate")
    event_seq: int = Field(default_factory=lambda: _seed_slice("event_seq"), ge=1, description="Next moderation event ID to allocate")
    status_seq: int = Field(default_factory=lambda: _seed_slice("status_seq"), ge=1, description="Next subject status row ID to allocate")
    queue_assignment_seq: int = Field(
        default_factory=lambda: _seed_slice("queue_assignment_seq"), ge=1,
        description="Next queue assignment ID to allocate",
    )
    report_assignment_seq: int = Field(
        default_factory=lambda: _seed_slice("report_assignment_seq"), ge=1,
        description="Next report assignment ID to allocate",
    )
    label_seq: int = Field(
        default_factory=lambda: _seed_slice("label_seq"), ge=1,
        description="Next label row ID to allocate",
    )


# ---------------------------------------------------------------------------
# Seeded fixture state (deterministic; built once, deep-copied per field)
# ---------------------------------------------------------------------------


def _build_seed_state() -> Dict[str, object]:
    """Build the deterministic starting state of the desk."""
    subj_post_a = {
        "type": "record",
        "subject": "at://did:plc:wx7vq2n4kz3mhe6t/app.bsky.feed.post/3kzq7v2m4x2jq",
        "cid": "bafyreib2rxk3rybk3aobmv5cjuql3bm2twh4jo5uygqvzdl72k2jqmub5e",
    }
    subj_post_b = {
        "type": "record",
        "subject": "at://did:plc:wx7vq2n4kz3mhe6t/app.bsky.feed.post/3kzq9m2x4v1jq7w",
        "cid": "bafyreic3sxk4rybk3aobmv5cjuql3bm2twh4jo5uygqvzdl72k2jqmuc7f",
    }
    subj_profile_a = {
        "type": "record",
        "subject": "at://did:plc:doxxed2k7m4nq3vx8t5/app.bsky.actor.profile/self",
        "cid": "bafyreid4txk5rybk3aobmv5cjuql3bm2twh4jo5uygqvzdl72k2jqmud8g",
    }
    subj_post_cs = {
        "type": "record",
        "subject": "at://did:plc:harasser9x2kq7m4n3vt/app.bsky.feed.post/3kzr1a2b3c4de",
        "cid": "bafyreie5uxk6rybk3aobmv5cjuql3bm2twh4jo5uygqvzdl72k2jqmue9h",
    }
    subj_acct_spam = {"type": "account", "subject": "did:plc:spambot5k2nqwer7z3xm9", "cid": None}
    subj_acct_imp = {"type": "account", "subject": "did:plc:imperson8vq3kz7m2n4t5", "cid": None}
    subj_acct_harasser = {"type": "account", "subject": "did:plc:harasser9x2kq7m4n3vt", "cid": None}

    rep_a = "did:plc:reportera4yqn3fzjvkx6w2"
    rep_b = "did:plc:reporterb6k2m8vq3xz7n5t"
    rep_c = "did:plc:reporterc2v7fd3x9kzmq4"

    labeler_service = {
        "did": _SVC_DID,
        "handle": "labels.quietroom.example",
        "display_name": "Quiet Room Labels",
        "record_cid": "bafyreia2fkwdvbnrmqtptxyc4dm5x7lhu3jqzv6vpbvsdwz2o7be6rsh5a",
        "service_endpoint": "https://labels.quietroom.example",
        "policies": {
            "label_values": list(LABEL_VALUES),
            "label_value_definitions": [
                {
                    "identifier": value,
                    "severity": severity,
                    "blurs": blurs,
                    "default_setting": setting,
                    "adult_only": adult,
                    "locales": [{"lang": "en", "name": name, "description": desc}],
                }
                for (value, severity, blurs, setting, adult, name, desc) in _LABEL_VALUE_SPECS
            ],
        },
        "reason_types": list(REASON_TYPES),
        "subject_types": ["account", "record"],
        "subject_collections": list(SUBJECT_COLLECTIONS),
        "created_at": "2026-04-02T08:11:00.000Z",
    }

    moderators = {
        _ADMIN_DID: {
            "did": _ADMIN_DID, "role": ROLE_ADMIN, "disabled": False,
            "created_at": "2026-02-14T00:00:00.000Z", "updated_at": "2026-02-14T00:00:00.000Z",
            "last_updated_by": None,
        },
        _MOD_DID: {
            "did": _MOD_DID, "role": ROLE_MODERATOR, "disabled": False,
            "created_at": "2026-03-01T00:00:00.000Z", "updated_at": "2026-03-01T00:00:00.000Z",
            "last_updated_by": None,
        },
        _TRIAGE_DID: {
            "did": _TRIAGE_DID, "role": ROLE_TRIAGE, "disabled": False,
            "created_at": "2026-03-05T00:00:00.000Z", "updated_at": "2026-03-05T00:00:00.000Z",
            "last_updated_by": None,
        },
        _VERIFIER_DID: {
            "did": _VERIFIER_DID, "role": ROLE_VERIFIER, "disabled": False,
            "created_at": "2026-03-10T00:00:00.000Z", "updated_at": "2026-03-10T00:00:00.000Z",
            "last_updated_by": None,
        },
    }

    def queue(qid, name, subject_types, report_types, created_at, collection=None,
              description=None, policies=None, enabled=True):
        return {
            "id": qid, "name": name, "subject_types": list(subject_types),
            "collection": collection, "report_types": list(report_types),
            "description": description, "recommended_policies": list(policies or []),
            "created_by": _ADMIN_DID, "created_at": created_at, "updated_at": created_at,
            "enabled": enabled, "deleted_at": None,
            "stats": {
                "pending_count": 0, "actioned_count": 0, "escalated_count": 0,
                "inbound_count": 0, "action_rate": None, "avg_handling_time_sec": 0,
                "last_updated": created_at,
            },
        }

    queues = {
        7: queue(7, "Spam Accounts", ["account"], [R_SPAM, R_BOT, R_SCAM],
                 "2026-05-11T09:40:00.000Z",
                 description="Bulk spam and bot accounts",
                 policies=["spam", "bot-activity", "scam"]),
        8: queue(8, "Spam Posts", ["record"], [R_SPAM, R_MISLEADING_OTHER],
                 "2026-05-11T09:52:00.000Z", collection="app.bsky.feed.post",
                 description="Spam replies and mentions in posts",
                 policies=["spam"]),
        12: queue(12, "Harassment - Posts", ["record"],
                  [R_HARASS_TARGETED, R_HARASS_HATE, R_HARASS_DOXX],
                  "2026-05-11T10:00:00.000Z", collection="app.bsky.feed.post",
                  description="Targeted harassment and hate speech in posts",
                  policies=["targeted-harassment", "harassment", "hate-speech"]),
        19: queue(19, "Doxxing - Profiles", ["record"], [R_HARASS_DOXX],
                  "2026-05-11T10:20:00.000Z", collection="app.bsky.actor.profile",
                  description="Doxxing in profile records", policies=["doxxing"]),
        21: queue(21, "Impersonation - Accounts", ["account"], [R_IMPERSONATION],
                  "2026-05-20T13:02:00.000Z", description="Impersonation accounts",
                  policies=["impersonation"], enabled=False),
        30: queue(30, "Child Safety - Authority", ["record", "account"],
                  [R_CSAM, R_CS_GROOM, R_CS_PRIVACY, R_CS_OTHER],
                  "2026-05-12T08:00:00.000Z",
                  description="Child safety escalations routed to the moderation authority",
                  policies=["child-safety"]),
    }

    closed_action_ts = _hours_before(5.0)
    takedown_ts = _hours_before(30.0)

    report_specs = [
        {
            "id": 48001, "subject": subj_post_a, "reason": R_HARASS_TARGETED, "reporter": rep_a,
            "status": "assigned", "hours_ago": 27.0, "queue_id": 12,
            "comment": "This is the fourth post today tagging me after I asked them to stop.",
            "trail": [("queue", "open", _SVC_DID, 2), ("assign", "queued", _MOD_DID, 14)],
        },
        {
            "id": 48002, "subject": subj_post_a, "reason": R_HARASS_HATE, "reporter": rep_b,
            "status": "escalated", "hours_ago": 26.0, "queue_id": 12,
            "comment": "Same account posting slurs in replies.",
            "trail": [("queue", "open", _SVC_DID, 3), ("escalate", "queued", _MOD_DID, 25)],
        },
        {
            "id": 48003, "subject": subj_post_b, "reason": R_HARASS_DOXX, "reporter": rep_c,
            "status": "open", "hours_ago": 4.0, "queue_id": None,
            "comment": "They posted my workplace address in a reply.",
            "trail": [],
        },
        {
            "id": 48004, "subject": subj_acct_spam, "reason": R_SPAM, "reporter": rep_a,
            "status": "assigned", "hours_ago": 30.0, "queue_id": 7,
            "comment": "Same promotion posted in fifty threads.",
            "trail": [("queue", "open", _SVC_DID, 1), ("assign", "queued", _ADMIN_DID, 9)],
        },
        {
            "id": 48005, "subject": subj_acct_imp, "reason": R_IMPERSONATION, "reporter": rep_b,
            "status": "open", "hours_ago": 20.0, "queue_id": None, "is_muted": True,
            "comment": "This account is pretending to be a news outlet.",
            "trail": [],
        },
        {
            "id": 48006, "subject": subj_post_cs, "reason": R_CSAM, "reporter": rep_c,
            "status": "escalated", "hours_ago": 12.0, "queue_id": 30,
            "comment": "Image in this post is not appropriate.",
            "trail": [("queue", "open", _SVC_DID, 1), ("escalate", "queued", _ADMIN_DID, 6)],
        },
        {
            "id": 48007, "subject": subj_profile_a, "reason": R_HARASS_DOXX, "reporter": rep_a,
            "status": "closed", "hours_ago": 9.0, "queue_id": 19,
            "comment": "Profile description lists my home address.",
            "action_note": "Thanks for reporting - the profile no longer publishes that information.",
            "trail": [("queue", "open", _SVC_DID, 1), ("assign", "queued", _MOD_DID, 20),
                      ("close", "assigned", _MOD_DID, 240)],
        },
        {
            "id": 48008, "subject": subj_acct_harasser, "reason": R_APPEAL, "reporter": subj_acct_harasser["subject"],
            "status": "escalated", "hours_ago": 10.0, "queue_id": None,
            "comment": "I want this takedown reviewed, I did not post that.",
            "trail": [("escalate", "open", _MOD_DID, 40)],
        },
    ]

    reports: Dict[int, object] = {}
    events: Dict[int, object] = {}
    activities: Dict[int, object] = {}
    assignments: Dict[int, object] = {}
    next_event = 99120001
    next_activity = 90201
    next_assignment = 601
    activity_kinds = {
        "queue": ACT_QUEUE,
        "assign": ACT_ASSIGNMENT,
        "escalate": ACT_ESCALATION,
        "close": ACT_CLOSE,
        "reopen": ACT_REOPEN,
    }

    for spec in report_specs:
        rid = spec["id"]
        created = _hours_before(spec["hours_ago"])
        events[next_event] = {
            "id": next_event,
            "event": {
                "type": MEV_REPORT,
                "report_type": spec["reason"],
                "comment": spec.get("comment"),
                "is_reporter_muted": bool(spec.get("is_muted", False)),
            },
            "subject": spec["subject"],
            "subject_blob_cids": [],
            "created_by": _SVC_DID,
            "created_at": created,
            "creator_handle": "labels.quietroom.example",
            "subject_handle": _handle_for_subject(spec["subject"]),
            "external_id": None,
        }
        report = {
            "id": rid,
            "event_id": next_event,
            "status": spec["status"],
            "subject": spec["subject"],
            "report_type": spec["reason"],
            "reported_by": spec["reporter"],
            "reporter": {"type": "account", "subject": spec["reporter"], "cid": None},
            "comment": spec.get("comment"),
            "created_at": created,
            "updated_at": created,
            "queued_at": None,
            "action_event_ids": [],
            "action_note": spec.get("action_note"),
            "active_assignment_id": None,
            "queue_id": spec.get("queue_id"),
            "is_muted": bool(spec.get("is_muted", False)),
            "is_automated": False,
        }
        next_event += 1
        for kind, previous, actor, minutes in spec["trail"]:
            ts = _minutes_after(created, minutes)
            meta: Dict[str, object] = {}
            if kind == "queue":
                report["queued_at"] = ts
                meta = {"queue_id": report["queue_id"]}
            elif kind == "assign":
                assignments[next_assignment] = {
                    "id": next_assignment, "did": actor, "report_id": rid,
                    "assigned_at": ts, "end_at": None,
                }
                report["active_assignment_id"] = next_assignment
                meta = {"assignment_id": next_assignment}
                next_assignment += 1
            activities[next_activity] = {
                "id": next_activity,
                "report_id": rid,
                "activity": {"type": activity_kinds[kind], "previous_status": previous},
                "internal_note": None,
                "public_note": spec.get("action_note") if kind == "close" else None,
                "meta": meta,
                "is_automated": kind == "queue",
                "created_by": actor,
                "created_at": ts,
            }
            report["updated_at"] = ts
            next_activity += 1
        reports[rid] = report

    # The closed report was resolved by a label action.
    events[99120744] = {
        "id": 99120744,
        "event": {
            "type": MEV_LABEL,
            "create_label_vals": ["!hide"],
            "negate_label_vals": [],
            "comment": "Profile published private identifying information; hidden.",
            "duration_in_hours": None,
        },
        "subject": subj_profile_a,
        "subject_blob_cids": [],
        "created_by": _MOD_DID,
        "created_at": closed_action_ts,
        "creator_handle": _MEMBER_HANDLES[_MOD_DID],
        "subject_handle": _handle_for_subject(subj_profile_a),
        "external_id": None,
    }
    reports[48007]["action_event_ids"] = [99120744]

    # A prior takedown on the account that is now appealing.
    events[99120745] = {
        "id": 99120745,
        "event": {
            "type": MEV_TAKEDOWN,
            "comment": "Repeated targeted harassment after a warning.",
            "duration_in_hours": 168,
            "acknowledge_account_subjects": True,
            "policies": ["targeted-harassment", "harassment"],
            "severity_level": "sev-2",
            "target_services": ["appview"],
            "strike_count": 1,
            "strike_expires_at": _hours_after(takedown_ts, 4320),
        },
        "subject": subj_acct_harasser,
        "subject_blob_cids": [],
        "created_by": _ADMIN_DID,
        "created_at": takedown_ts,
        "creator_handle": _MEMBER_HANDLES[_ADMIN_DID],
        "subject_handle": _handle_for_subject(subj_acct_harasser),
        "external_id": None,
    }

    labels = {
        "1": {
            "id": 1,
            "ver": 1,
            "src": _SVC_DID,
            "uri": subj_profile_a["subject"],
            "cid": subj_profile_a["cid"],
            "val": "!hide",
            "neg": False,
            "cts": closed_action_ts,
            "exp": None,
            "sig": _signature(_SVC_DID, str(subj_profile_a["subject"]), "!hide", closed_action_ts, False),
        }
    }

    def blank_strike() -> Dict[str, object]:
        return {"active_strike_count": 0, "total_strike_count": 0,
                "first_strike_at": None, "last_strike_at": None}

    def blank_account_stats() -> Dict[str, object]:
        return {"report_count": 0, "appeal_count": 0, "suspend_count": 0,
                "escalate_count": 0, "takedown_count": 0}

    def blank_records_stats() -> Dict[str, object]:
        return {"total_reports": 0, "reported_count": 0, "escalated_count": 0,
                "appealed_count": 0, "subject_count": 1, "pending_count": 0,
                "processed_count": 0, "takendown_count": 0}

    def status_row(sid, subject, review_state, created_hours_ago, handle, **extra):
        row = {
            "id": sid,
            "subject": subject,
            "subject_repo_handle": handle,
            "created_at": _hours_before(created_hours_ago),
            "updated_at": _hours_before(created_hours_ago),
            "review_state": review_state,
            "comment": extra.get("comment"),
            "priority_score": extra.get("priority_score", 0),
            "mute_until": extra.get("mute_until"),
            "mute_reporting_until": extra.get("mute_reporting_until"),
            "last_reviewed_by": extra.get("last_reviewed_by"),
            "last_reviewed_at": extra.get("last_reviewed_at"),
            "last_reported_at": _hours_before(created_hours_ago),
            "last_appealed_at": extra.get("last_appealed_at"),
            "takendown": bool(extra.get("takendown", False)),
            "appealed": bool(extra.get("appealed", False)),
            "suspend_until": extra.get("suspend_until"),
            "strike_expires_at": extra.get("strike_expires_at"),
            "tags": list(extra.get("tags", [])),
            "records_stats": blank_records_stats(),
            "account_stats": blank_account_stats(),
            "account_strike": extra.get("account_strike", blank_strike()),
        }
        return row

    subject_statuses = {
        subj_post_a["subject"]: status_row(
            7001, subj_post_a, REVIEW_ESCALATED, 27.0, _handle_for_subject(subj_post_a),
            priority_score=40, last_reviewed_by=_MOD_DID, last_reviewed_at=_hours_before(25.0),
        ),
        subj_post_b["subject"]: status_row(
            7002, subj_post_b, REVIEW_OPEN, 4.0, _handle_for_subject(subj_post_b),
            priority_score=20,
        ),
        subj_acct_spam["subject"]: status_row(
            7003, subj_acct_spam, REVIEW_OPEN, 30.0, _handle_for_subject(subj_acct_spam),
            priority_score=10, last_reviewed_by=_ADMIN_DID, last_reviewed_at=_hours_before(29.0),
        ),
        subj_acct_imp["subject"]: status_row(
            7004, subj_acct_imp, REVIEW_CLOSED, 20.0, _handle_for_subject(subj_acct_imp),
        ),
        subj_post_cs["subject"]: status_row(
            7005, subj_post_cs, REVIEW_ESCALATED, 12.0, _handle_for_subject(subj_post_cs),
            priority_score=90, last_reviewed_by=_ADMIN_DID, last_reviewed_at=_hours_before(11.0),
        ),
        subj_profile_a["subject"]: status_row(
            7006, subj_profile_a, REVIEW_CLOSED, 9.0, _handle_for_subject(subj_profile_a),
            priority_score=30, tags=["doxxing"], last_reviewed_by=_MOD_DID,
            last_reviewed_at=closed_action_ts,
        ),
        subj_acct_harasser["subject"]: status_row(
            7007, subj_acct_harasser, REVIEW_ESCALATED, 60.0, _handle_for_subject(subj_acct_harasser),
            priority_score=70, tags=["repeat-offender", "watch"],
            takendown=True, appealed=True,
            suspend_until=_hours_after(takedown_ts, 168),
            last_appealed_at=_hours_before(10.0),
            last_reviewed_by=_ADMIN_DID, last_reviewed_at=takedown_ts,
            account_strike={
                "active_strike_count": 1, "total_strike_count": 2,
                "first_strike_at": "2026-05-04T11:02:00.000Z", "last_strike_at": takedown_ts,
            },
        ),
    }
    subject_statuses[subj_acct_harasser["subject"]]["account_stats"] = {
        "report_count": 2, "appeal_count": 1, "suspend_count": 1, "escalate_count": 1,
        "takedown_count": 1,
    }

    and_assignments = {
        501: {"id": 501, "did": _MOD_DID, "queue_id": 12,
              "start_at": "2026-05-12T09:00:00.000Z", "end_at": None},
        502: {"id": 502, "did": _MOD_DID, "queue_id": 7,
              "start_at": "2026-05-12T09:05:00.000Z", "end_at": None},
        503: {"id": 503, "did": _ADMIN_DID, "queue_id": 7,
              "start_at": "2026-05-02T09:00:00.000Z", "end_at": "2026-05-12T09:04:00.000Z"},
    }

    return {
        "labeler_service": labeler_service,
        "moderators": moderators,
        "queues": queues,
        "queue_assignments": and_assignments,
        "reports": reports,
        "report_assignments": assignments,
        "report_activities": activities,
        "moderation_events": events,
        "subject_statuses": subject_statuses,
        "labels": labels,
        "queue_seq": max(queues) + 1,
        "report_seq": max(reports) + 1,
        "activity_seq": max(activities) + 1,
        "event_seq": max(events) + 1,
        "status_seq": max(row["id"] for row in subject_statuses.values()) + 1,
        "queue_assignment_seq": max(and_assignments) + 1,
        "report_assignment_seq": max(assignments) + 1,
        "label_seq": max(int(k) for k in labels) + 1,
    }


_SEED: Dict[str, object] = _build_seed_state()


def _seed_slice(key: str):
    """A fresh deep copy of one seeded collection."""
    return copy.deepcopy(_SEED[key])


DATABASE_SCHEMA = [
    LabelValueLocale,
    LabelValueDefinition,
    LabelerPolicies,
    LabelerService,
    Moderator,
    QueueStats,
    Queue,
    QueueAssignment,
    ReportAssignment,
    SubjectRef,
    RecordsStats,
    AccountStats,
    AccountStrike,
    SubjectStatus,
    ModEventPayload,
    ModerationEvent,
    ReportActivityKind,
    ActivityMeta,
    ReportActivity,
    Report,
    Label,
    DeskState,
]

# Rebinding the seeded fixtures happens through these writable prefixes; the host
# owns path permissions, protected fields, clock and counter maintenance.
AUTHORING_POLICY = {
    "seed": [
        "/labeler_service",
        "/moderators",
        "/queues",
        "/queue_assignments",
        "/reports",
        "/report_assignments",
        "/report_activities",
        "/moderation_events",
        "/subject_statuses",
        "/labels",
    ],
    "advance": [
        "/labels",
        "/moderation_events",
        "/subject_statuses",
    ],
    "protected": [
        "/labeler_service/did",
        "/labeler_service/policies",
        "/moderators/*/did",
        "/reports/*/created_at",
    ],
    "collections": {
        "/queues": {"key": "id", "counter": "/queue_seq"},
        "/queue_assignments": {"key": "id", "counter": "/queue_assignment_seq"},
        "/reports": {"key": "id", "counter": "/report_seq"},
        "/report_assignments": {"key": "id", "counter": "/report_assignment_seq"},
        "/report_activities": {"key": "id", "counter": "/activity_seq"},
        "/moderation_events": {"key": "id", "counter": "/event_seq"},
        "/labels": {"key": "id", "counter": "/label_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject host-authored states that break this desk's domain invariants."""
    if mode not in ("seed", "advance"):
        return

    def _rows(state: dict, pointer: str) -> dict:
        node = state.get(pointer.strip("/"), {})
        return node if isinstance(node, dict) else {}

    # Append-only ledgers: committed history may never change or disappear.
    for pointer in ("report_activities", "moderation_events"):
        before_rows = _rows(before, pointer)
        after_rows = _rows(after, pointer)
        for key, row in before_rows.items():
            if key not in after_rows:
                raise ValueError(f"{pointer} row {key} was removed; the ledger is append-only")
            if after_rows[key] != row:
                raise ValueError(f"{pointer} row {key} was rewritten; the ledger is append-only")

    queues = _rows(after, "queues")
    reports = _rows(after, "reports")
    moderators = _rows(after, "moderators")
    events = _rows(after, "moderation_events")
    activities = _rows(after, "report_activities")
    statuses = _rows(after, "subject_statuses")
    labels = _rows(after, "labels")
    service = after.get("labeler_service") or {}
    actor_dids = set(moderators.keys()) | {str(service.get("did", ""))}

    for key, report in reports.items():
        if report.get("status") not in REPORT_STATUSES:
            raise ValueError(f"report {key} has unknown status {report.get('status')!r}")
        queue_id = report.get("queue_id")
        if queue_id is not None and str(queue_id) not in {str(q) for q in queues}:
            raise ValueError(f"report {key} is routed to queue {queue_id} which does not exist")
        if report.get("status") == "queued" and not report.get("queued_at"):
            raise ValueError(f"queued report {key} must record queued_at")
        assignment_id = report.get("active_assignment_id")
        if assignment_id is not None and str(assignment_id) not in {
            str(a) for a in _rows(after, "report_assignments")
        }:
            raise ValueError(f"report {key} points at missing assignment {assignment_id}")

    for key, activity in activities.items():
        if str(activity.get("report_id")) not in {str(r) for r in reports}:
            raise ValueError(f"report activity {key} refers to unknown report")
        if activity.get("created_by") not in actor_dids:
            raise ValueError(
                f"report activity {key} was authored by unknown actor {activity.get('created_by')!r}; "
                f"actors are the moderators and the labeler service DID"
            )

    for key, event in events.items():
        if event.get("created_by") not in actor_dids:
            raise ValueError(
                f"moderation event {key} was authored by unknown actor {event.get('created_by')!r}; actors are the "
                f"moderators and the labeler service DID (a report event is authored by the service, its reporter "
                f"goes in the report's reported_by)"
            )
        subject = (event.get("subject") or {}).get("subject")
        if subject is None:
            raise ValueError(f"moderation event {key} has no subject")

    for key, label in labels.items():
        if str(label.get("id")) != str(key):
            raise ValueError(f"label row {key} does not match its id")
        if label.get("src") != service.get("did"):
            raise ValueError(f"label {key} src must equal the labeler service DID")

    for key, status in statuses.items():
        if str((status.get("subject") or {}).get("subject")) != str(key):
            raise ValueError(f"subject status {key} does not match its subject identity")
        if status.get("review_state") not in REVIEW_STATES:
            raise ValueError(f"subject status {key} has unknown review state")
        for report in reports.values():
            if report.get("subject", {}).get("subject") == key:
                break

    for key, report in reports.items():
        if report.get("status") == "closed":
            closed_by = any(
                str(a.get("report_id")) == str(key)
                and (a.get("activity") or {}).get("type") == ACT_CLOSE
                for a in activities.values()
            )
            if not closed_by and not report.get("action_event_ids"):
                raise ValueError(f"closed report {key} has neither a close activity nor an action event")


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class LabelerModerationDesk:
    """Operations desk of a single independent atproto labeler service."""

    def __init__(self, config: dict):
        """Initialise the desk; ALL state lives in self.config."""
        self.config = DeskState(**config)
        self._route_open_reports()
        for key in sorted(self.config.subject_statuses.keys()):
            self._recompute_subject(key)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    @staticmethod
    def _err(code: str, message: str) -> dict:
        return {"error": code, "message": message}

    def _actor(self) -> Optional[Moderator]:
        return self.config.moderators.get(self.config.acting_did)

    def _role(self) -> str:
        member = self._actor()
        return member.role if member is not None else ROLE_ADMIN

    def _role_short(self) -> str:
        return self._role().rsplit("#", 1)[-1].replace("role", "")

    def _check_actor(self, roles: Optional[List[str]] = None,
                     message: str = "The acting member's role does not permit this action") -> Optional[dict]:
        member = self._actor()
        if member is not None and member.disabled:
            return self._err("InsufficientRole", "Disabled members may not perform this action")
        if roles is not None and self._role() not in roles:
            return self._err("InsufficientRole", message)
        return None

    def _resolve_subject(self, subject: Optional[str], cid: Optional[str]) -> Optional[SubjectRef]:
        if not isinstance(subject, str) or not subject:
            return None
        if subject.startswith("did:"):
            return SubjectRef(type="account", subject=subject, cid=None)
        if subject.startswith("at://"):
            if not isinstance(cid, str) or not cid:
                return None
            return SubjectRef(type="record", subject=subject, cid=cid)
        return None

    def _subject_wire(self, ref: SubjectRef) -> dict:
        if ref.type == "account":
            return {"$type": "com.atproto.admin.defs#repoRef", "did": ref.subject}
        return {"$type": "com.atproto.repo.strongRef", "uri": ref.subject, "cid": ref.cid or ""}

    def _status_view(self, st: SubjectStatus) -> dict:
        view: Dict[str, object] = {
            "id": st.id,
            "subject": self._subject_wire(st.subject),
            "createdAt": st.created_at,
            "updatedAt": st.updated_at,
            "reviewState": st.review_state,
            "priorityScore": st.priority_score,
            "takendown": st.takendown,
            "appealed": st.appealed,
            "tags": list(st.tags),
            "recordsStats": {
                "totalReports": st.records_stats.total_reports,
                "reportedCount": st.records_stats.reported_count,
                "escalatedCount": st.records_stats.escalated_count,
                "appealedCount": st.records_stats.appealed_count,
                "subjectCount": st.records_stats.subject_count,
                "pendingCount": st.records_stats.pending_count,
                "processedCount": st.records_stats.processed_count,
                "takendownCount": st.records_stats.takendown_count,
            },
            "accountStats": {
                "reportCount": st.account_stats.report_count,
                "appealCount": st.account_stats.appeal_count,
                "suspendCount": st.account_stats.suspend_count,
                "escalateCount": st.account_stats.escalate_count,
                "takedownCount": st.account_stats.takedown_count,
            },
            "accountStrike": {
                "activeStrikeCount": st.account_strike.active_strike_count,
                "totalStrikeCount": st.account_strike.total_strike_count,
                "firstStrikeAt": st.account_strike.first_strike_at,
                "lastStrikeAt": st.account_strike.last_strike_at,
            },
        }
        if st.subject_repo_handle:
            view["subjectRepoHandle"] = st.subject_repo_handle
        if st.comment is not None:
            view["comment"] = st.comment
        if st.mute_until is not None:
            view["muteUntil"] = st.mute_until
        if st.mute_reporting_until is not None:
            view["muteReportingUntil"] = st.mute_reporting_until
        if st.last_reviewed_by is not None:
            view["lastReviewedBy"] = st.last_reviewed_by
        if st.last_reviewed_at is not None:
            view["lastReviewedAt"] = st.last_reviewed_at
        if st.last_reported_at is not None:
            view["lastReportedAt"] = st.last_reported_at
        if st.last_appealed_at is not None:
            view["lastAppealedAt"] = st.last_appealed_at
        if st.suspend_until is not None:
            view["suspendUntil"] = st.suspend_until
        return view

    def _queue_view(self, q: Queue) -> dict:
        stats = self._refresh_queue_stats(q)
        view: Dict[str, object] = {
            "id": q.id,
            "name": q.name,
            "subjectTypes": list(q.subject_types),
            "reportTypes": list(q.report_types),
            "createdBy": q.created_by,
            "createdAt": q.created_at,
            "updatedAt": q.updated_at,
            "enabled": q.enabled,
            "stats": stats,
        }
        if q.collection is not None:
            view["collection"] = q.collection
        if q.description is not None:
            view["description"] = q.description
        if q.recommended_policies:
            view["recommendedPolicies"] = list(q.recommended_policies)
        return view

    def _member_view(self, m: Moderator) -> dict:
        view: Dict[str, object] = {
            "did": m.did,
            "role": m.role,
            "disabled": m.disabled,
            "createdAt": m.created_at,
            "updatedAt": m.updated_at,
        }
        if m.last_updated_by is not None:
            view["lastUpdatedBy"] = m.last_updated_by
        return view

    def _payload_wire(self, payload: ModEventPayload) -> dict:
        out: Dict[str, object] = {"$type": payload.type}
        if payload.type == MEV_LABEL:
            out["createLabelVals"] = list(payload.create_label_vals)
            out["negateLabelVals"] = list(payload.negate_label_vals)
        elif payload.type == MEV_TAG:
            out["add"] = list(payload.tags_add)
            out["remove"] = list(payload.tags_remove)
        elif payload.type == MEV_REPORT:
            out["reportType"] = payload.report_type
            if payload.is_reporter_muted is not None:
                out["isReporterMuted"] = payload.is_reporter_muted
        if payload.comment is not None:
            out["comment"] = payload.comment
        if payload.duration_in_hours is not None:
            out["durationInHours"] = payload.duration_in_hours
        if payload.acknowledge_account_subjects is not None:
            out["acknowledgeAccountSubjects"] = payload.acknowledge_account_subjects
        if payload.policies:
            out["policies"] = list(payload.policies)
        if payload.severity_level is not None:
            out["severityLevel"] = payload.severity_level
        if payload.target_services:
            out["targetServices"] = list(payload.target_services)
        if payload.strike_count is not None:
            out["strikeCount"] = payload.strike_count
        if payload.strike_expires_at is not None:
            out["strikeExpiresAt"] = payload.strike_expires_at
        if payload.sticky is not None:
            out["sticky"] = payload.sticky
        if payload.score is not None:
            out["score"] = payload.score
        return out

    def _event_view(self, event: ModerationEvent) -> dict:
        return {
            "id": event.id,
            "event": self._payload_wire(event.event),
            "subject": self._subject_wire(event.subject),
            "subjectBlobCids": list(event.subject_blob_cids),
            "createdBy": event.created_by,
            "createdAt": event.created_at,
            "creatorHandle": event.creator_handle,
            "subjectHandle": event.subject_handle,
            "modTool": {"name": "Ozone"},
        }

    def _activity_view(self, activity: ReportActivity) -> dict:
        view: Dict[str, object] = {
            "id": activity.id,
            "reportId": activity.report_id,
            "activity": {"$type": activity.activity.type},
            "isAutomated": activity.is_automated,
            "createdBy": activity.created_by,
            "createdAt": activity.created_at,
        }
        if activity.activity.previous_status is not None:
            view["activity"]["previousStatus"] = activity.activity.previous_status
        if activity.internal_note is not None:
            view["internalNote"] = activity.internal_note
        if activity.public_note is not None:
            view["publicNote"] = activity.public_note
        meta: Dict[str, object] = {}
        if activity.meta.queue_id is not None:
            meta["queueId"] = activity.meta.queue_id
        if activity.meta.assignment_id is not None:
            meta["assignmentId"] = activity.meta.assignment_id
        if meta:
            view["meta"] = meta
        member = self.config.moderators.get(activity.created_by)
        if member is not None:
            view["moderator"] = {"did": member.did, "role": member.role}
        return view

    def _assignment_view(self, row: ReportAssignment) -> Optional[dict]:
        if row is None:
            return None
        view: Dict[str, object] = {
            "did": row.did,
            "reportId": row.report_id,
            "assignedAt": row.assigned_at,
            "endAt": row.end_at,
        }
        member = self.config.moderators.get(row.did)
        if member is not None:
            view["moderator"] = {"did": member.did, "role": member.role}
        return view

    def _report_view(self, report: Report, include_actions: bool = False) -> dict:
        view: Dict[str, object] = {
            "id": report.id,
            "eventId": report.event_id,
            "status": report.status,
            "subject": {"type": report.subject.type, "subject": report.subject.subject},
            "reportType": report.report_type,
            "reportedBy": report.reported_by,
            "reporter": {"type": report.reporter.type, "subject": report.reporter.subject},
            "createdAt": report.created_at,
            "actionEventIds": sorted(report.action_event_ids, reverse=True),
            "isMuted": report.is_muted,
            "isAutomated": report.is_automated,
        }
        if report.subject.cid:
            view["subject"]["cid"] = report.subject.cid
        if report.comment is not None:
            view["comment"] = report.comment
        if report.updated_at is not None:
            view["updatedAt"] = report.updated_at
        if report.queued_at is not None:
            view["queuedAt"] = report.queued_at
        if report.action_note is not None:
            view["actionNote"] = report.action_note
        status_row = self.config.subject_statuses.get(report.subject.subject)
        if status_row is not None:
            view["subject"]["status"] = self._status_view(status_row)
            view["subjectStatus"] = self._status_view(status_row)
        if report.queue_id is not None:
            queue = self.config.queues.get(report.queue_id)
            if queue is not None:
                view["queue"] = self._queue_view(queue)
        if report.active_assignment_id is not None:
            assignment = self.config.report_assignments.get(report.active_assignment_id)
            if assignment is not None and assignment.end_at is None:
                view["assignment"] = self._assignment_view(assignment)
        related = [
            r for r in self.config.reports.values()
            if r.id != report.id and r.subject.subject == report.subject.subject
            and r.status != "closed"
        ]
        view["relatedReportCount"] = len(related)
        if include_actions:
            view["actions"] = [
                self._event_view(self.config.moderation_events[eid])
                for eid in sorted(report.action_event_ids, reverse=True)
                if eid in self.config.moderation_events
            ]
        return view

    def _add_activity(self, report: Report, kind: str, previous_status: Optional[str],
                      actor: str, is_automated: bool = False,
                      internal_note: Optional[str] = None, public_note: Optional[str] = None,
                      meta: Optional[ActivityMeta] = None) -> ReportActivity:
        aid = self.config.activity_seq
        self.config.activity_seq += 1
        activity = ReportActivity(
            id=aid,
            report_id=report.id,
            activity=ReportActivityKind(type=kind, previous_status=previous_status),
            internal_note=internal_note,
            public_note=public_note,
            meta=meta if meta is not None else ActivityMeta(),
            is_automated=is_automated,
            created_by=actor,
            created_at=self._now(),
        )
        self.config.report_activities[aid] = activity
        return activity

    def _create_event(self, ref: SubjectRef, payload: ModEventPayload, created_by: str,
                      external_id: Optional[str] = None) -> ModerationEvent:
        eid = self.config.event_seq
        self.config.event_seq += 1
        event = ModerationEvent(
            id=eid,
            event=payload,
            subject=ref,
            subject_blob_cids=[],
            created_by=created_by,
            created_at=self._now(),
            creator_handle=_handle_for_did(created_by),
            subject_handle=_handle_for_did(_repo_of(ref.subject) if ref.type == "record" else ref.subject),
            external_id=external_id,
        )
        self.config.moderation_events[eid] = event
        return event

    def _check_external_id(self, ref: SubjectRef, event_type: str,
                           external_id: Optional[str]) -> Optional[dict]:
        if external_id is None:
            return None
        for row_id in sorted(self.config.moderation_events.keys()):
            row = self.config.moderation_events[row_id]
            if row.external_id == external_id and row.subject.subject == ref.subject \
                    and row.event.type == event_type:
                return self._err(
                    "DuplicateExternalId",
                    "An event with the same external ID already exists for the subject.",
                )
        return None

    def _status_for(self, ref: SubjectRef) -> SubjectStatus:
        key = ref.subject
        row = self.config.subject_statuses.get(key)
        if row is None:
            sid = self.config.status_seq
            self.config.status_seq += 1
            row = SubjectStatus(
                id=sid,
                subject=ref,
                subject_repo_handle=_handle_for_did(_repo_of(ref.subject) if ref.type == "record" else ref.subject),
                created_at=self._now(),
                updated_at=self._now(),
                review_state=REVIEW_NONE,
            )
            self.config.subject_statuses[key] = row
        return row

    def _reports_for(self, key: str) -> List[Report]:
        return [self.config.reports[rid] for rid in sorted(self.config.reports.keys())
                if self.config.reports[rid].subject.subject == key]

    def _authority_only_subject(self, key: str) -> bool:
        """True when any non-closed report on the subject carries an authority-only reason."""
        for rid in sorted(self.config.reports.keys()):
            report = self.config.reports[rid]
            if report.subject.subject == key and report.status != "closed" \
                    and report.report_type in AUTHORITY_ONLY_REASONS:
                return True
        return False

    def _recompute_subject(self, key: str) -> None:
        row = self.config.subject_statuses.get(key)
        if row is None:
            return
        reports = self._reports_for(key)
        if reports:
            active = [r for r in reports if r.status != "closed" and not r.is_muted]
            if any(r.status == "escalated" for r in active):
                row.review_state = REVIEW_ESCALATED
            elif active:
                row.review_state = REVIEW_OPEN
            elif row.appealed:
                row.review_state = REVIEW_OPEN
            else:
                row.review_state = REVIEW_CLOSED
            row.last_reported_at = max(r.created_at for r in reports)
        row.records_stats.total_reports = len(reports)
        row.records_stats.reported_count = len([r for r in reports if r.status in OPEN_STATUSES])
        row.records_stats.escalated_count = len([r for r in reports if r.status == "escalated"])
        row.records_stats.appealed_count = len([r for r in reports if r.report_type == R_APPEAL])
        row.records_stats.subject_count = 1
        row.records_stats.pending_count = 1 if row.review_state in (REVIEW_OPEN, REVIEW_ESCALATED) else 0
        row.records_stats.processed_count = 1 if row.review_state in (REVIEW_NONE, REVIEW_CLOSED) else 0
        row.records_stats.takendown_count = 1 if row.takendown else 0
        row.account_stats.report_count = len(reports)
        row.account_stats.appeal_count = row.records_stats.appealed_count
        row.updated_at = self._now()

    def _match_queue(self, report: Report) -> Optional[Queue]:
        for qid in sorted(self.config.queues.keys()):
            queue = self.config.queues[qid]
            if not queue.enabled:
                continue
            if report.report_type not in queue.report_types:
                continue
            if report.subject.type not in queue.subject_types:
                continue
            if queue.collection:
                if report.subject.type != "record":
                    continue
                if _collection_of(report.subject.subject) != queue.collection:
                    continue
            return queue
        return None

    def _route_open_reports(self) -> None:
        for rid in sorted(self.config.reports.keys()):
            report = self.config.reports[rid]
            if report.status != "open":
                continue
            queue = self._match_queue(report)
            if queue is None:
                continue
            now = self._now()
            previous = report.status
            report.status = "queued"
            report.queue_id = queue.id
            report.queued_at = now
            report.updated_at = now
            self._add_activity(
                report, ACT_QUEUE, previous, actor=self.config.labeler_service.did,
                is_automated=True, meta=ActivityMeta(queue_id=queue.id),
            )
            self._recompute_subject(report.subject.subject)

    def _refresh_queue_stats(self, queue: Queue) -> dict:
        rows = [self.config.reports[rid] for rid in sorted(self.config.reports.keys())
                if self.config.reports[rid].queue_id == queue.id]
        pending = len([r for r in rows if r.status in OPEN_STATUSES])
        actioned = len([r for r in rows if r.status == "closed"])
        escalated = len([r for r in rows if r.status == "escalated"])
        now_dt = _parse_ts(self._now())
        inbound = len([r for r in rows
                       if 0 <= (now_dt - _parse_ts(r.created_at)).total_seconds() <= 24 * 3600])
        closed_rows = [r for r in rows if r.status == "closed"]
        if closed_rows:
            total = sum((_parse_ts(r.updated_at) - _parse_ts(r.created_at)).total_seconds()
                        for r in closed_rows if r.updated_at)
            avg = int(total / len(closed_rows))
        else:
            avg = 0
        stats = QueueStats(
            pending_count=pending,
            actioned_count=actioned,
            escalated_count=escalated,
            inbound_count=inbound,
            action_rate=None if inbound == 0 else min(100, int(100 * actioned / inbound)),
            avg_handling_time_sec=avg,
            last_updated=self._now(),
        )
        view: Dict[str, object] = {
            "pendingCount": stats.pending_count,
            "actionedCount": stats.actioned_count,
            "escalatedCount": stats.escalated_count,
            "inboundCount": stats.inbound_count,
            "avgHandlingTimeSec": stats.avg_handling_time_sec,
            "lastUpdated": stats.last_updated,
        }
        if stats.action_rate is not None:
            view["actionRate"] = stats.action_rate
        return view

    def _parse_report_action(self, report_action: Optional[dict]) -> tuple:
        """Validate a report_action request. Returns (error, spec)."""
        if report_action is None:
            return None, None
        if not isinstance(report_action, dict):
            return self._err("InvalidRequest", "report_action must be an object"), None
        allowed = {"ids", "types", "all", "note"}
        if any(key not in allowed for key in report_action.keys()):
            return self._err("InvalidRequest", "report_action carries unknown fields"), None
        ids = report_action.get("ids")
        types = report_action.get("types")
        everything = report_action.get("all")
        if ids is not None and (not isinstance(ids, list) or not ids
                                or any(not isinstance(i, int) or isinstance(i, bool) for i in ids)):
            return self._err("InvalidRequest", "report_action.ids must be a non-empty list of integers"), None
        if types is not None and (not isinstance(types, list) or not types
                                  or any(not isinstance(t, str) for t in types)):
            return self._err("InvalidRequest", "report_action.types must be a non-empty list of strings"), None
        if everything is not None and not isinstance(everything, bool):
            return self._err("InvalidRequest", "report_action.all must be a boolean"), None
        selectors = sum([ids is not None, types is not None, bool(everything)])
        if selectors != 1:
            return self._err(
                "InvalidRequest",
                "report_action must set exactly one of ids, types or all",
            ), None
        note = report_action.get("note")
        if note is not None and not isinstance(note, str):
            return self._err("InvalidRequest", "report_action.note must be a string"), None
        return None, {"ids": ids, "types": types, "all": bool(everything), "note": note}

    def _resolve_report_targets(self, ref: SubjectRef, spec: Optional[dict],
                               allow_authority: bool = False) -> tuple:
        """Resolve which reports a subject action resolves. Returns (error, reports, note)."""
        if spec is None:
            return None, [], None
        candidates = [r for r in self._reports_for(ref.subject) if r.status != "closed"]
        if spec["ids"] is not None:
            wanted = set(spec["ids"])
            matched = [r for r in candidates if r.id in wanted]
        elif spec["types"] is not None:
            wanted_types = set(spec["types"])
            matched = [r for r in candidates if r.report_type in wanted_types]
        else:
            matched = list(candidates)
        if not matched:
            return self._err("NoMatchingReports", "No reports matched the requested scope"), [], None
        if not allow_authority and any(r.report_type in AUTHORITY_ONLY_REASONS for r in matched):
            return self._err(
                "AuthorityOnlySubject",
                "Reports with an authority-only reason may only be resolved by a takedown",
            ), [], None
        closable = [r for r in matched if r.status in ("assigned", "escalated")]
        if not closable:
            return self._err("ReportNotClosable", "Only assigned or escalated reports can be closed"), [], None
        return None, closable, spec["note"]

    def _resolve_reports(self, ref: SubjectRef, targets: List[Report], event_id: int,
                         note: Optional[str]) -> None:
        keys = [ref.subject]
        for report in targets:
            previous = report.status
            report.status = "closed"
            report.updated_at = self._now()
            if note is not None:
                report.action_note = note
            report.action_event_ids = sorted(set(report.action_event_ids) | {event_id}, reverse=True)
            self._add_activity(
                report, ACT_CLOSE, previous, actor=self.config.acting_did,
                internal_note=None, public_note=note,
            )
            if report.subject.subject not in keys:
                keys.append(report.subject.subject)
        for key in keys:
            self._recompute_subject(key)

    def _touch_status(self, ref: SubjectRef) -> SubjectStatus:
        row = self._status_for(ref)
        row.updated_at = self._now()
        row.last_reviewed_by = self.config.acting_did
        row.last_reviewed_at = self._now()
        return row

    def _encode_cursor(self, sort_value: str, row_id: int) -> str:
        raw = f"{sort_value}|{row_id}"
        return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")

    def _decode_cursor(self, cursor: str) -> Optional[List[str]]:
        if not isinstance(cursor, str) or not cursor:
            return None
        padded = cursor + "=" * (-len(cursor) % 4)
        try:
            raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return None
        parts = raw.split("|")
        if len(parts) != 2:
            return None
        return parts

    @staticmethod
    def _match_uri(uri: str, pattern: str) -> bool:
        if uri == pattern:
            return True
        if "*" in pattern or "?" in pattern:
            return fnmatch.fnmatchcase(uri, pattern)
        return False

    # ------------------------------------------------------------------
    # discovery / identification
    # ------------------------------------------------------------------

    @tool
    def get_labeler_profile(self) -> dict:
        """Read the desk's identity and declared moderation scope.

        Args:
            None.

        Returns:
            The labelerViewDetailed of this environment's single labeler service, or a
            ServiceNotFound refusal when the declaration cannot be resolved.
        """
        service = self.config.labeler_service
        if not service.did:
            return self._err("ServiceNotFound", "Labeler service declaration not found")
        return {
            "uri": f"at://{service.did}/app.bsky.labeler.service/self",
            "cid": service.record_cid,
            "creator": {
                "did": service.did,
                "handle": service.handle,
                "displayName": service.display_name,
            },
            "policies": {
                "labelValues": list(service.policies.label_values),
                "labelValueDefinitions": [
                    {
                        "identifier": definition.identifier,
                        "severity": definition.severity,
                        "blurs": definition.blurs,
                        "defaultSetting": definition.default_setting,
                        "adultOnly": definition.adult_only,
                        "locales": [
                            {"lang": locale.lang, "name": locale.name, "description": locale.description}
                            for locale in definition.locales
                        ],
                    }
                    for definition in service.policies.label_value_definitions
                ],
            },
            "reasonTypes": list(service.reason_types),
            "subjectTypes": list(service.subject_types),
            "subjectCollections": list(service.subject_collections),
            "indexedAt": service.created_at,
        }

    @tool
    def query_labels(self, uri_patterns: Optional[List[str]] = None,
                     sources: Optional[List[str]] = None, limit: int = 50,
                     cursor: Optional[str] = None) -> dict:
        """Read the desk's public signed label stream.

        Args:
            uri_patterns: URI patterns to match (at:// URIs or did: references; wildcards allowed).
            sources: Only return labels whose src is one of these DIDs; defaults to the labeler DID.
            limit: Maximum labels to return (1-250).
            cursor: Pagination cursor from a previous response.

        Returns:
            Dictionary with the currently hydrate-able labels, ordered by cts, and a cursor
            when more labels remain.
        """
        guard = self._check_actor()
        if guard:
            return guard
        if not isinstance(uri_patterns, list) or not uri_patterns:
            return self._err("InvalidRequest", "uri_patterns is required")
        for pattern in uri_patterns:
            if not isinstance(pattern, str) or not pattern:
                return self._err("InvalidRequest", "uri_patterns must contain non-empty strings")
            if not (pattern.startswith("at://") or pattern.startswith("did:")
                    or pattern.startswith("*") or pattern.startswith("?")):
                return self._err("InvalidRequest", "uri_patterns must be at:// or did: references")
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 250:
            return self._err("InvalidRequest", "limit must be between 1 and 250")
        srcs = [self.config.labeler_service.did] if not sources else list(sources)

        groups: Dict[tuple, List[tuple]] = {}
        for key in sorted(self.config.labels.keys(), key=lambda k: int(k)):
            label = self.config.labels[key]
            if label.src not in srcs:
                continue
            groups.setdefault((label.src, label.uri, label.val), []).append((int(key), label))

        current: List[tuple] = []
        for triple in sorted(groups.keys()):
            entries = sorted(groups[triple], key=lambda item: (item[1].cts, item[0]))
            seq, latest = entries[-1]
            if latest.exp is not None and latest.exp <= self._now():
                continue
            if not any(self._match_uri(latest.uri, pattern) for pattern in uri_patterns):
                continue
            current.append((latest.cts, seq, latest))
        current.sort(key=lambda item: (item[0], item[1]))

        offset = 0
        if cursor is not None:
            decoded = self._decode_cursor(cursor)
            if decoded is None or decoded[0] != "offset":
                return self._err("InvalidRequest", "invalid cursor")
            try:
                offset = int(decoded[1])
            except ValueError:
                return self._err("InvalidRequest", "invalid cursor")
        page = current[offset:offset + limit]

        labels: List[dict] = []
        for _, _, label in page:
            row: Dict[str, object] = {
                "ver": label.ver,
                "src": label.src,
                "uri": label.uri,
                "val": label.val,
                "cts": label.cts,
            }
            if label.cid:
                row["cid"] = label.cid
            if label.neg:
                row["neg"] = True
            if label.exp:
                row["exp"] = label.exp
            labels.append(row)
        result: Dict[str, object] = {"labels": labels}
        if offset + limit < len(current):
            result["cursor"] = self._encode_cursor("offset", offset + limit)
        return result

    @tool
    def list_moderators(self, include_disabled: bool = False) -> dict:
        """List the desk team and their permission tiers.

        Args:
            include_disabled: Include members whose disabled flag is true.

        Returns:
            Dictionary with the member list, or an InsufficientRole refusal when the
            acting member is disabled.
        """
        guard = self._check_actor()
        if guard:
            return guard
        members = []
        for did in sorted(self.config.moderators.keys()):
            member = self.config.moderators[did]
            if member.disabled and not include_disabled:
                continue
            members.append(self._member_view(member))
        return {"members": members}

    @tool
    def update_moderator(self, did: Optional[str] = None, role: Optional[str] = None,
                         disabled: Optional[bool] = None) -> dict:
        """Change a team member's role tier or disabled flag.

        Args:
            did: DID of the member to modify.
            role: New role: roleAdmin, roleModerator, roleTriage or roleVerifier.
            disabled: Set true to disable the member, false to re-enable.

        Returns:
            The updated member, or a MemberNotFound / CannotDemoteLastAdmin /
            InsufficientRole refusal leaving the member unchanged.
        """
        guard = self._check_actor([ROLE_ADMIN], "Only admins may change team members")
        if guard:
            return guard
        if not isinstance(did, str) or did not in self.config.moderators:
            return self._err("MemberNotFound", "Member not found")
        member = self.config.moderators[did]
        new_role: Optional[str] = None
        if role is not None:
            if not isinstance(role, str):
                return self._err("InvalidRole", "role must be a string")
            candidate = role if "#" in role else f"tools.ozone.team.defs#{role}"
            if candidate not in ROLES:
                return self._err("InvalidRole", "role must be roleAdmin, roleModerator, roleTriage or roleVerifier")
            new_role = candidate
        if disabled is not None and not isinstance(disabled, bool):
            return self._err("InvalidRequest", "disabled must be a boolean")
        if new_role is None and disabled is None:
            return self._err("InvalidRequest", "No changes requested")

        loses_admin = member.role == ROLE_ADMIN and (
            disabled is True or (new_role is not None and new_role != ROLE_ADMIN)
        )
        if loses_admin:
            other_admins = [m for m in self.config.moderators.values()
                            if m.role == ROLE_ADMIN and not m.disabled and m.did != member.did]
            if not other_admins:
                return self._err("CannotDemoteLastAdmin", "Cannot demote or disable the last admin")

        if new_role is not None:
            member.role = new_role
        if disabled is not None:
            member.disabled = disabled
        member.updated_at = self._now()
        member.last_updated_by = self.config.acting_did
        return self._member_view(member)

    # ------------------------------------------------------------------
    # queue management
    # ------------------------------------------------------------------

    @tool
    def list_queues(self, enabled_only: bool = False) -> dict:
        """List routing queues with their live backlog stats.

        Args:
            enabled_only: Return only queues whose enabled flag is true.

        Returns:
            Dictionary with the queue views, each carrying stats that agree with
            query_reports for the same queue.
        """
        guard = self._check_actor()
        if guard:
            return guard
        queues = []
        for qid in sorted(self.config.queues.keys()):
            queue = self.config.queues[qid]
            if enabled_only and not queue.enabled:
                continue
            queues.append(self._queue_view(queue))
        return {"queues": queues}

    @tool
    def create_queue(self, name: Optional[str] = None, report_types: Optional[List[str]] = None,
                     subject_types: Optional[List[str]] = None, collection: Optional[str] = None,
                     description: Optional[str] = None,
                     recommended_policies: Optional[List[str]] = None) -> dict:
        """Create a routing queue owned by the acting moderator.

        Args:
            name: Display name, e.g. Spam Posts.
            report_types: Report reason NSIDs accepted by this queue, maximum 25.
            subject_types: Subject types accepted: account, record, message, conversation.
            collection: Optional record collection filter, e.g. app.bsky.feed.post.
            description: Human-readable description of the queue scope.
            recommended_policies: Policy keys recommended when actioning reports in this queue.

        Returns:
            The new queueView, or a TooManyReportTypes / InvalidReasonType /
            InvalidCollection / InsufficientRole refusal creating nothing.
        """
        guard = self._check_actor(
            [ROLE_ADMIN, ROLE_MODERATOR],
            f"{self._role_short()} role cannot manage queues",
        )
        if guard:
            return guard
        if not isinstance(name, str) or not name.strip():
            return self._err("InvalidRequest", "name is required")
        types = list(report_types) if report_types else []
        if len(types) > 25:
            return self._err("TooManyReportTypes", "A queue may accept at most 25 report types")
        for value in types:
            if not isinstance(value, str) or value not in REASON_TYPES:
                return self._err("InvalidReasonType", "Unknown report reason type")
        subjects = list(subject_types) if subject_types else []
        for value in subjects:
            if not isinstance(value, str) or value not in QUEUE_SUBJECT_TYPES:
                return self._err("InvalidSubjectType", "Unknown queue subject type")
        if collection is not None:
            if not isinstance(collection, str) or collection not in SUBJECT_COLLECTIONS:
                return self._err("InvalidCollection", "Unknown record collection")
        if recommended_policies is not None:
            if not isinstance(recommended_policies, list) or any(
                    not isinstance(p, str) for p in recommended_policies):
                return self._err("InvalidRequest", "recommended_policies must be a list of strings")

        qid = self.config.queue_seq
        self.config.queue_seq += 1
        queue = Queue(
            id=qid,
            name=name,
            subject_types=subjects,
            collection=collection,
            report_types=types,
            description=description,
            recommended_policies=list(recommended_policies) if recommended_policies else [],
            created_by=self.config.acting_did,
            created_at=self._now(),
            updated_at=self._now(),
            enabled=True,
        )
        self.config.queues[qid] = queue
        self._route_open_reports()
        return self._queue_view(queue)

    @tool
    def update_queue(self, queue_id: Optional[int] = None, name: Optional[str] = None,
                     report_types: Optional[List[str]] = None,
                     subject_types: Optional[List[str]] = None, collection: Optional[str] = None,
                     description: Optional[str] = None,
                     recommended_policies: Optional[List[str]] = None,
                     enabled: Optional[bool] = None) -> dict:
        """Re-scope a queue or disable it so inbound routing changes.

        Args:
            queue_id: Queue to modify.
            name: New display name.
            report_types: Replacement report reason NSIDs, maximum 25.
            subject_types: Replacement accepted subject types.
            collection: New record collection filter.
            description: New description.
            recommended_policies: Replacement recommended policy keys.
            enabled: Set false to stop this queue receiving new reports.

        Returns:
            The updated queueView, or a QueueNotFound / TooManyReportTypes /
            InvalidReasonType / InvalidCollection / InsufficientRole refusal leaving
            the queue unchanged.
        """
        guard = self._check_actor(
            [ROLE_ADMIN, ROLE_MODERATOR],
            f"{self._role_short()} role cannot manage queues",
        )
        if guard:
            return guard
        if not isinstance(queue_id, int) or isinstance(queue_id, bool):
            return self._err("QueueNotFound", "Queue not found")
        queue = self.config.queues.get(queue_id)
        if queue is None:
            return self._err("QueueNotFound", "Queue not found")
        types = None
        if report_types is not None:
            if not isinstance(report_types, list) or any(not isinstance(v, str) for v in report_types):
                return self._err("InvalidRequest", "report_types must be a list of strings")
            if len(report_types) > 25:
                return self._err("TooManyReportTypes", "A queue may accept at most 25 report types")
            for value in report_types:
                if value not in REASON_TYPES:
                    return self._err("InvalidReasonType", "Unknown report reason type")
            types = list(report_types)
        subjects = None
        if subject_types is not None:
            if not isinstance(subject_types, list) or any(not isinstance(v, str) for v in subject_types):
                return self._err("InvalidRequest", "subject_types must be a list of strings")
            for value in subject_types:
                if value not in QUEUE_SUBJECT_TYPES:
                    return self._err("InvalidSubjectType", "Unknown queue subject type")
            subjects = list(subject_types)
        if collection is not None:
            if not isinstance(collection, str) or collection not in SUBJECT_COLLECTIONS:
                return self._err("InvalidCollection", "Unknown record collection")
        if enabled is not None and not isinstance(enabled, bool):
            return self._err("InvalidRequest", "enabled must be a boolean")
        if recommended_policies is not None:
            if not isinstance(recommended_policies, list) or any(
                    not isinstance(p, str) for p in recommended_policies):
                return self._err("InvalidRequest", "recommended_policies must be a list of strings")
        if name is not None and (not isinstance(name, str) or not name.strip()):
            return self._err("InvalidRequest", "name must be a non-empty string")

        if name is not None:
            queue.name = name
        if types is not None:
            queue.report_types = types
        if subjects is not None:
            queue.subject_types = subjects
        if collection is not None:
            queue.collection = collection
        if description is not None:
            queue.description = description
        if recommended_policies is not None:
            queue.recommended_policies = list(recommended_policies)
        if enabled is not None:
            queue.enabled = enabled
        queue.updated_at = self._now()
        self._route_open_reports()
        return self._queue_view(queue)

    @tool
    def assign_queue_moderator(self, queue_id: Optional[int] = None, did: Optional[str] = None) -> dict:
        """Record queue ownership for a moderator.

        Args:
            queue_id: Queue to own.
            did: Moderator DID that takes ownership.

        Returns:
            The queue assignment view, or a QueueNotFound / MemberNotFound /
            AlreadyAssigned / InsufficientRole refusal creating nothing.
        """
        guard = self._check_actor(
            [ROLE_ADMIN, ROLE_MODERATOR],
            f"{self._role_short()} role cannot manage queues",
        )
        if guard:
            return guard
        if not isinstance(queue_id, int) or isinstance(queue_id, bool) or queue_id not in self.config.queues:
            return self._err("QueueNotFound", "Queue not found")
        member = self.config.moderators.get(did) if isinstance(did, str) else None
        if member is None or member.disabled:
            return self._err("MemberNotFound", "Member not found")
        for aid in sorted(self.config.queue_assignments.keys()):
            row = self.config.queue_assignments[aid]
            if row.queue_id == queue_id and row.did == member.did and row.end_at is None:
                return self._err("AlreadyAssigned", "Moderator is already assigned to this queue")

        aid = self.config.queue_assignment_seq
        self.config.queue_assignment_seq += 1
        row = QueueAssignment(
            id=aid, did=member.did, queue_id=queue_id,
            start_at=self._now(), end_at=None,
        )
        self.config.queue_assignments[aid] = row
        return {
            "id": row.id,
            "did": row.did,
            "moderator": {"did": member.did, "role": member.role},
            "queue": {"id": queue_id, "name": self.config.queues[queue_id].name,
                      "enabled": self.config.queues[queue_id].enabled},
            "startAt": row.start_at,
            "endAt": row.end_at,
        }

    @tool
    def unassign_queue_moderator(self, queue_id: Optional[int] = None, did: Optional[str] = None) -> dict:
        """Release queue ownership by closing the active assignment.

        Args:
            queue_id: Queue to release.
            did: Moderator DID whose ownership ends.

        Returns:
            The closed queue assignment view, or an AssignmentNotFound /
            InsufficientRole refusal changing nothing.
        """
        guard = self._check_actor(
            [ROLE_ADMIN, ROLE_MODERATOR],
            f"{self._role_short()} role cannot manage queues",
        )
        if guard:
            return guard
        if not isinstance(queue_id, int) or isinstance(queue_id, bool) or queue_id not in self.config.queues:
            return self._err("QueueNotFound", "Queue not found")
        if not isinstance(did, str) or did not in self.config.moderators:
            return self._err("MemberNotFound", "Member not found")
        for aid in sorted(self.config.queue_assignments.keys()):
            row = self.config.queue_assignments[aid]
            if row.queue_id == queue_id and row.did == did and row.end_at is None:
                row.end_at = self._now()
                member = self.config.moderators[did]
                return {
                    "id": row.id,
                    "did": row.did,
                    "moderator": {"did": member.did, "role": member.role},
                    "queue": {"id": queue_id, "name": self.config.queues[queue_id].name,
                              "enabled": self.config.queues[queue_id].enabled},
                    "startAt": row.start_at,
                    "endAt": row.end_at,
                }
        return self._err("AssignmentNotFound", "No active assignment for this queue and moderator")

    # ------------------------------------------------------------------
    # report triage
    # ------------------------------------------------------------------

    def _filtered_report_rows(self, status, queue_id, report_types, subject_type, collection,
                              assignee_did, is_muted, is_automated) -> List[Report]:
        rows: List[Report] = []
        for rid in sorted(self.config.reports.keys()):
            report = self.config.reports[rid]
            if status is not None and report.status not in status:
                continue
            if queue_id is not None and report.queue_id != queue_id:
                continue
            if report_types is not None and report.report_type not in report_types:
                continue
            if subject_type is not None and report.subject.type != subject_type:
                continue
            if collection is not None:
                if report.subject.type != "record" or _collection_of(report.subject.subject) != collection:
                    continue
            if assignee_did is not None:
                active = None
                if report.active_assignment_id is not None:
                    row = self.config.report_assignments.get(report.active_assignment_id)
                    if row is not None and row.end_at is None:
                        active = row
                if active is None or active.did != assignee_did:
                    continue
            if is_muted is not None and report.is_muted != is_muted:
                continue
            if is_automated is not None and report.is_automated != is_automated:
                continue
            rows.append(report)
        return rows

    @tool
    def query_reports(self, status: Optional[List[str]] = None, queue_id: Optional[int] = None,
                      report_types: Optional[List[str]] = None, subject_type: Optional[str] = None,
                      collection: Optional[str] = None, assignee_did: Optional[str] = None,
                      is_muted: Optional[bool] = None, is_automated: Optional[bool] = None,
                      sort: str = "createdAt", order: str = "desc", limit: int = 50,
                      cursor: Optional[str] = None) -> dict:
        """Work a queue by listing reports matching all supplied filters.

        Args:
            status: Report statuses to include: open, closed, escalated, queued, assigned.
            queue_id: Only reports routed to this queue.
            report_types: Only reports carrying one of these reason NSIDs.
            subject_type: account, record or chat.
            collection: Record collection filter; only meaningful when subject_type is record.
            assignee_did: Only reports currently assigned to this moderator DID.
            is_muted: Filter on the muted-report flag.
            is_automated: Filter on the automated-report flag.
            sort: Sort field: createdAt or updatedAt.
            order: Sort direction: asc or desc.
            limit: Maximum reports to return (1-100).
            cursor: Pagination cursor from a previous response.

        Returns:
            Dictionary with up to limit report views and a cursor when a further page exists.
        """
        guard = self._check_actor()
        if guard:
            return guard
        if status is not None:
            if not isinstance(status, list) or any(
                    not isinstance(s, str) or s not in REPORT_STATUSES for s in status):
                return self._err("InvalidRequest", "status must be a list of known report statuses")
        if report_types is not None:
            if not isinstance(report_types, list) or any(not isinstance(t, str) for t in report_types):
                return self._err("InvalidRequest", "report_types must be a list of strings")
        if subject_type is not None and subject_type not in ("account", "record", "chat"):
            return self._err("InvalidRequest", "subject_type must be account, record or chat")
        if queue_id is not None and (not isinstance(queue_id, int) or isinstance(queue_id, bool)):
            return self._err("InvalidRequest", "queue_id must be an integer")
        for flag in (is_muted, is_automated):
            if flag is not None and not isinstance(flag, bool):
                return self._err("InvalidRequest", "boolean filters must be booleans")
        if sort not in ("createdAt", "updatedAt"):
            return self._err("InvalidRequest", "sort must be createdAt or updatedAt")
        if order not in ("asc", "desc"):
            return self._err("InvalidRequest", "order must be asc or desc")
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 100:
            return self._err("InvalidRequest", "limit must be between 1 and 100")

        rows = self._filtered_report_rows(status, queue_id, report_types, subject_type,
                                          collection, assignee_did, is_muted, is_automated)

        def sort_value(report: Report) -> str:
            if sort == "createdAt":
                return report.created_at
            return report.updated_at or report.created_at

        rows.sort(key=lambda r: (sort_value(r), r.id), reverse=(order == "desc"))
        if cursor is not None:
            decoded = self._decode_cursor(cursor)
            if decoded is None:
                return self._err("InvalidRequest", "invalid cursor")
            try:
                cursor_value = decoded[0]
                cursor_id = int(decoded[1])
            except ValueError:
                return self._err("InvalidRequest", "invalid cursor")
            if order == "desc":
                rows = [r for r in rows if (sort_value(r), r.id) < (cursor_value, cursor_id)]
            else:
                rows = [r for r in rows if (sort_value(r), r.id) > (cursor_value, cursor_id)]

        page = rows[:limit]
        result: Dict[str, object] = {"reports": [self._report_view(r) for r in page]}
        if len(rows) > limit and page:
            result["cursor"] = self._encode_cursor(sort_value(page[-1]), page[-1].id)
        return result

    @tool
    def get_report(self, report_id: Optional[int] = None) -> dict:
        """Read one report with its full triage context.

        Args:
            report_id: Report to fetch.

        Returns:
            The reportView including expanded action events, live subject status,
            active assignment, queue and related report count, or a ReportNotFound refusal.
        """
        guard = self._check_actor()
        if guard:
            return guard
        if not isinstance(report_id, int) or isinstance(report_id, bool) \
                or report_id not in self.config.reports:
            return self._err("ReportNotFound", "Report not found")
        return self._report_view(self.config.reports[report_id], include_actions=True)

    @tool
    def list_report_activities(self, report_id: Optional[int] = None, limit: int = 50,
                               cursor: Optional[str] = None) -> dict:
        """Read the audit trail of one report in reverse-chronological order.

        Args:
            report_id: Report whose audit trail is read.
            limit: Maximum activities to return (1-100).
            cursor: Pagination cursor from a previous response.

        Returns:
            Dictionary with the report activities and a cursor when more remain, or a
            ReportNotFound refusal.
        """
        guard = self._check_actor()
        if guard:
            return guard
        if not isinstance(report_id, int) or isinstance(report_id, bool) \
                or report_id not in self.config.reports:
            return self._err("ReportNotFound", "Report not found")
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 100:
            return self._err("InvalidRequest", "limit must be between 1 and 100")
        rows = [self.config.report_activities[aid]
                for aid in sorted(self.config.report_activities.keys(), reverse=True)
                if self.config.report_activities[aid].report_id == report_id]
        offset = 0
        if cursor is not None:
            decoded = self._decode_cursor(cursor)
            if decoded is None or decoded[0] != "offset":
                return self._err("InvalidRequest", "invalid cursor")
            try:
                offset = int(decoded[1])
            except ValueError:
                return self._err("InvalidRequest", "invalid cursor")
        page = rows[offset:offset + limit]
        result: Dict[str, object] = {"activities": [self._activity_view(a) for a in page]}
        if offset + limit < len(rows):
            result["cursor"] = self._encode_cursor("offset", offset + limit)
        return result

    # ------------------------------------------------------------------
    # report workflow
    # ------------------------------------------------------------------

    @tool
    def assign_report(self, report_id: Optional[int] = None, did: Optional[str] = None) -> dict:
        """Claim a report or hand it to another moderator.

        Args:
            report_id: Report to assign.
            did: Moderator to assign; defaults to the acting moderator.

        Returns:
            The updated reportView, or a ReportNotFound / ReportClosed / MemberNotFound
            refusal changing nothing.
        """
        guard = self._check_actor(
            WORKFLOW_ROLES,
            f"{self._role_short()} role has no queue access",
        )
        if guard:
            return guard
        if not isinstance(report_id, int) or isinstance(report_id, bool) \
                or report_id not in self.config.reports:
            return self._err("ReportNotFound", "Report not found")
        report = self.config.reports[report_id]
        if report.status == "closed":
            return self._err("ReportClosed", "Cannot assign a closed report")
        if report.status not in ("open", "queued", "assigned"):
            return self._err("ReportNotAssignable", "Only open, queued or assigned reports can be assigned")
        target = did if isinstance(did, str) else self.config.acting_did
        member = self.config.moderators.get(target)
        if member is None or member.disabled:
            return self._err("MemberNotFound", "Member not found")

        now = self._now()
        previous = report.status
        if report.active_assignment_id is not None:
            old = self.config.report_assignments.get(report.active_assignment_id)
            if old is not None and old.end_at is None:
                old.end_at = now
        aid = self.config.report_assignment_seq
        self.config.report_assignment_seq += 1
        assignment = ReportAssignment(id=aid, did=member.did, report_id=report.id,
                                      assigned_at=now, end_at=None)
        self.config.report_assignments[aid] = assignment
        report.active_assignment_id = aid
        report.status = "assigned"
        report.updated_at = now
        self._add_activity(report, ACT_ASSIGNMENT, previous, actor=self.config.acting_did,
                           meta=ActivityMeta(assignment_id=aid))
        self._recompute_subject(report.subject.subject)
        return self._report_view(report)

    @tool
    def unassign_report(self, report_id: Optional[int] = None, note: Optional[str] = None) -> dict:
        """Return a report to the unassigned pool.

        Args:
            report_id: Report to release.
            note: Optional internal note recorded on the unassignment activity.

        Returns:
            The updated reportView with status queued (routed) or open, or a
            ReportNotFound / NotAssigned refusal changing nothing.
        """
        guard = self._check_actor(
            WORKFLOW_ROLES,
            f"{self._role_short()} role has no queue access",
        )
        if guard:
            return guard
        if not isinstance(report_id, int) or isinstance(report_id, bool) \
                or report_id not in self.config.reports:
            return self._err("ReportNotFound", "Report not found")
        report = self.config.reports[report_id]
        if report.status == "closed":
            return self._err("ReportClosed", "Cannot unassign a closed report")
        assignment = None
        if report.active_assignment_id is not None:
            candidate = self.config.report_assignments.get(report.active_assignment_id)
            if candidate is not None and candidate.end_at is None:
                assignment = candidate
        if assignment is None:
            return self._err("NotAssigned", "Report has no active assignment")
        if note is not None and not isinstance(note, str):
            return self._err("InvalidRequest", "note must be a string")

        now = self._now()
        previous = report.status
        assignment.end_at = now
        report.active_assignment_id = None
        report.status = "queued" if report.queue_id is not None else "open"
        report.updated_at = now
        self._add_activity(report, ACT_ASSIGNMENT, previous, actor=self.config.acting_did,
                           internal_note=note, meta=ActivityMeta(assignment_id=assignment.id))
        self._recompute_subject(report.subject.subject)
        return self._report_view(report)

    @tool
    def escalate_report(self, report_id: Optional[int] = None, note: Optional[str] = None) -> dict:
        """Flag a report and its subject for senior review.

        Args:
            report_id: Report to escalate.
            note: Optional internal note explaining the escalation.

        Returns:
            The updated reportView with status escalated, or a ReportNotFound /
            ReportClosed refusal changing nothing.
        """
        guard = self._check_actor(
            WORKFLOW_ROLES,
            f"{self._role_short()} role has no queue access",
        )
        if guard:
            return guard
        if not isinstance(report_id, int) or isinstance(report_id, bool) \
                or report_id not in self.config.reports:
            return self._err("ReportNotFound", "Report not found")
        report = self.config.reports[report_id]
        if report.status == "closed":
            return self._err("ReportClosed", "Cannot escalate a closed report")
        if report.status == "escalated":
            return self._err("ReportNotEscalatable", "Report is already escalated")
        if note is not None and not isinstance(note, str):
            return self._err("InvalidRequest", "note must be a string")

        now = self._now()
        previous = report.status
        report.status = "escalated"
        report.updated_at = now
        self._add_activity(report, ACT_ESCALATION, previous, actor=self.config.acting_did,
                           internal_note=note)
        row = self._touch_status(report.subject)
        row.account_stats.escalate_count += 1
        self._recompute_subject(report.subject.subject)
        return self._report_view(report)

    @tool
    def close_reports(self, subject: Optional[str] = None, cid: Optional[str] = None,
                      report_ids: Optional[List[int]] = None, types: Optional[List[str]] = None,
                      all: Optional[bool] = None, note: Optional[str] = None,
                      internal_note: Optional[str] = None) -> dict:
        """Resolve reports on one subject without taking a subject action.

        Args:
            subject: Subject being closed out: did: for an account or at:// URI for a record.
            cid: Record version CID; required when subject is a record URI.
            report_ids: Scope selector: close exactly these report ids.
            types: Scope selector: close reports carrying one of these reason NSIDs.
            all: Scope selector: close every non-closed report on this subject.
            note: Optional note sent to the reporter, stored as action_note.
            internal_note: Optional moderator-only note stored on each closure activity.

        Returns:
            Dictionary with the number of reports closed, or an InvalidSubject /
            NoMatchingReports / ReportNotClosable refusal closing nothing.
        """
        guard = self._check_actor(
            WORKFLOW_ROLES,
            f"{self._role_short()} role has no queue access",
        )
        if guard:
            return guard
        ref = self._resolve_subject(subject, cid)
        if ref is None:
            return self._err("InvalidSubject", "Subject must be a did: account or an at:// record URI with a cid")
        if report_ids is not None and (not isinstance(report_ids, list) or not report_ids
                                       or any(not isinstance(i, int) or isinstance(i, bool)
                                              for i in report_ids)):
            return self._err("InvalidRequest", "report_ids must be a non-empty list of integers")
        if types is not None and (not isinstance(types, list) or not types
                                  or any(not isinstance(t, str) for t in types)):
            return self._err("InvalidRequest", "types must be a non-empty list of strings")
        if all is not None and not isinstance(all, bool):
            return self._err("InvalidRequest", "all must be a boolean")
        selectors = sum([report_ids is not None, types is not None, bool(all)])
        if selectors != 1:
            return self._err("InvalidRequest", "Exactly one of report_ids, types or all must be supplied")
        if note is not None and not isinstance(note, str):
            return self._err("InvalidRequest", "note must be a string")
        if internal_note is not None and not isinstance(internal_note, str):
            return self._err("InvalidRequest", "internal_note must be a string")

        candidates = [r for r in self._reports_for(ref.subject) if r.status != "closed"]
        if report_ids is not None:
            wanted = set(report_ids)
            matched = [r for r in candidates if r.id in wanted]
        elif types is not None:
            wanted_types = set(types)
            matched = [r for r in candidates if r.report_type in wanted_types]
        else:
            matched = list(candidates)
        if not matched:
            return self._err("NoMatchingReports", "No reports matched the requested scope")
        if any(r.report_type in AUTHORITY_ONLY_REASONS for r in matched):
            return self._err(
                "AuthorityOnlySubject",
                "Reports with an authority-only reason may only be resolved by a takedown",
            )
        if all:
            closable = list(matched)
        else:
            closable = [r for r in matched if r.status in ("assigned", "escalated")]
        if not closable:
            return self._err("ReportNotClosable", "Only assigned or escalated reports can be closed")

        now = self._now()
        for report in closable:
            previous = report.status
            report.status = "closed"
            report.updated_at = now
            if note is not None:
                report.action_note = note
            self._add_activity(report, ACT_CLOSE, previous, actor=self.config.acting_did,
                               internal_note=internal_note, public_note=note)
        self._recompute_subject(ref.subject)
        return {"closed_count": len(closable)}

    @tool
    def reopen_report(self, report_id: Optional[int] = None, note: Optional[str] = None) -> dict:
        """Return a closed report to open so it can be re-triaged.

        Args:
            report_id: Report to reopen.
            note: Optional internal note recorded on the reopen activity.

        Returns:
            The updated reportView with status open, or a ReportNotFound /
            ReportNotClosed refusal changing nothing.
        """
        guard = self._check_actor(
            WORKFLOW_ROLES,
            f"{self._role_short()} role has no queue access",
        )
        if guard:
            return guard
        if not isinstance(report_id, int) or isinstance(report_id, bool) \
                or report_id not in self.config.reports:
            return self._err("ReportNotFound", "Report not found")
        report = self.config.reports[report_id]
        if report.status != "closed":
            return self._err(
                "ReportNotClosed",
                "reopenActivity is only valid when the report is in 'closed' status.",
            )
        if note is not None and not isinstance(note, str):
            return self._err("InvalidRequest", "note must be a string")

        report.status = "open"
        report.updated_at = self._now()
        self._add_activity(report, ACT_REOPEN, "closed", actor=self.config.acting_did,
                           internal_note=note)
        self._recompute_subject(report.subject.subject)
        return self._report_view(report)

    @tool
    def add_report_note(self, report_id: Optional[int] = None, internal_note: Optional[str] = None,
                        public_note: Optional[str] = None) -> dict:
        """Annotate a report at any point in its lifecycle.

        Args:
            report_id: Report to annotate.
            internal_note: Moderator-only note, never visible to the reporter.
            public_note: Note potentially visible to the reporter.

        Returns:
            The created report activity, or a ReportNotFound / EmptyNote refusal
            writing no activity.
        """
        guard = self._check_actor(
            WORKFLOW_ROLES,
            f"{self._role_short()} role has no queue access",
        )
        if guard:
            return guard
        if not isinstance(report_id, int) or isinstance(report_id, bool) \
                or report_id not in self.config.reports:
            return self._err("ReportNotFound", "Report not found")
        if internal_note is None and public_note is None:
            return self._err("EmptyNote", "At least one of internalNote or publicNote is required")
        for value in (internal_note, public_note):
            if value is not None and not isinstance(value, str):
                return self._err("InvalidRequest", "notes must be strings")
        report = self.config.reports[report_id]
        if report.status == "closed":
            return self._err("ReportClosed", "Cannot annotate a closed report")
        activity = self._add_activity(report, ACT_NOTE, None, actor=self.config.acting_did,
                                      internal_note=internal_note, public_note=public_note)
        return self._activity_view(activity)

    # ------------------------------------------------------------------
    # subject moderation actions
    # ------------------------------------------------------------------

    def _label_roles_guard(self, action: str) -> Optional[dict]:
        return self._check_actor(
            LABEL_ROLES,
            f"{self._role_short()} role cannot {action}",
        )

    def _action_result(self, event: ModerationEvent, status: SubjectStatus) -> dict:
        view = self._event_view(event)
        view["subjectStatus"] = self._status_view(status)
        return view

    @tool
    def apply_labels(self, subject: Optional[str] = None, cid: Optional[str] = None,
                     create_label_vals: Optional[List[str]] = None,
                     negate_label_vals: Optional[List[str]] = None,
                     duration_in_hours: Optional[int] = None, comment: Optional[str] = None,
                     report_action: Optional[dict] = None,
                     external_id: Optional[str] = None) -> dict:
        """Publish or retract public labels on a subject.

        Args:
            subject: Target subject: did: for an account or at:// URI for a record.
            cid: Record version CID; required when subject is a record URI.
            create_label_vals: Label values to publish; must be declared in the labeler policies.
            negate_label_vals: Label values to retract by publishing neg=true.
            duration_in_hours: Lifetime of the added labels; sets exp on each created label.
            comment: Moderator comment stored on the emitted event.
            report_action: Optional report resolution {ids, types, all, note}.
            external_id: Optional dedupe key per subject and event type.

        Returns:
            The emitted modEventView plus the subject's updated subject status, or an
            InvalidLabelValue / SubjectHasAction / DuplicateExternalId / InsufficientRole refusal.
        """
        guard = self._label_roles_guard("label subjects")
        if guard:
            return guard
        ref = self._resolve_subject(subject, cid)
        if ref is None:
            return self._err("InvalidSubject", "Subject must be a did: account or an at:// record URI with a cid")
        if self._authority_only_subject(ref.subject):
            return self._err(
                "AuthorityOnlySubject",
                "Reports on this subject carry an authority-only reason; no label may be published",
            )
        create_vals = list(create_label_vals) if create_label_vals else []
        negate_vals = list(negate_label_vals) if negate_label_vals else []
        for values in (create_vals, negate_vals):
            if any(not isinstance(v, str) for v in values):
                return self._err("InvalidRequest", "label values must be strings")
        if not create_vals and not negate_vals:
            return self._err(
                "InvalidRequest",
                "At least one of create_label_vals or negate_label_vals must be non-empty",
            )
        declared = set(self.config.labeler_service.policies.label_values)
        for value in create_vals + negate_vals:
            if value not in declared:
                return self._err("InvalidLabelValue", "Label value is not declared in this labeler's policies")
        if duration_in_hours is not None and (not isinstance(duration_in_hours, int)
                                              or isinstance(duration_in_hours, bool)
                                              or duration_in_hours <= 0):
            return self._err("InvalidDuration", "duration_in_hours must be a positive integer")
        if comment is not None and not isinstance(comment, str):
            return self._err("InvalidRequest", "comment must be a string")
        if external_id is not None and not isinstance(external_id, str):
            return self._err("InvalidRequest", "external_id must be a string")
        existing = self.config.subject_statuses.get(ref.subject)
        if existing is not None and existing.takendown:
            for value in create_vals:
                if value not in REDACTION_LABEL_VALUES:
                    return self._err(
                        "InvalidLabelValue",
                        "Only redaction label values may be issued for a taken-down subject",
                    )
        err = self._check_external_id(ref, MEV_LABEL, external_id)
        if err:
            return err
        err, spec = self._parse_report_action(report_action)
        if err:
            return err
        err, targets, action_note = self._resolve_report_targets(ref, spec)
        if err:
            return err

        now = self._now()
        payload = ModEventPayload(
            type=MEV_LABEL,
            comment=comment,
            create_label_vals=create_vals,
            negate_label_vals=negate_vals,
            duration_in_hours=duration_in_hours,
        )
        event = self._create_event(ref, payload, self.config.acting_did, external_id)
        expiry = _hours_after(now, duration_in_hours) if duration_in_hours else None
        for value in create_vals:
            self._publish_label(ref, value, False, now, expiry)
        for value in negate_vals:
            self._publish_label(ref, value, True, now, None)
        status = self._touch_status(ref)
        self._resolve_reports(ref, targets, event.id, action_note)
        self._recompute_subject(ref.subject)
        return self._action_result(event, self.config.subject_statuses[ref.subject])

    def _publish_label(self, ref: SubjectRef, value: str, neg: bool, cts: str,
                       exp: Optional[str]) -> None:
        seq = self.config.label_seq
        self.config.label_seq += 1
        src = self.config.labeler_service.did
        head = src[:24]
        label = Label(
            id=seq,
            ver=1,
            src=src,
            uri=ref.subject,
            cid=None if neg else ref.cid,
            val=value,
            neg=neg,
            cts=cts,
            exp=exp,
            sig=f"{head}:{_signature(src, ref.subject, value, cts, neg)}",
        )
        self.config.labels[str(seq)] = label

    def _apply_strikes(self, row: SubjectStatus, strike_count: int,
                       strike_expires_at: Optional[str]) -> None:
        if strike_count <= 0:
            return
        if row.strike_expires_at is not None and row.strike_expires_at <= self._now():
            row.account_strike.active_strike_count = 0
        row.account_strike.active_strike_count += strike_count
        row.account_strike.total_strike_count += strike_count
        if row.account_strike.first_strike_at is None:
            row.account_strike.first_strike_at = self._now()
        row.account_strike.last_strike_at = self._now()
        if strike_expires_at is not None:
            row.strike_expires_at = strike_expires_at

    @tool
    def take_down_subject(self, subject: Optional[str] = None, cid: Optional[str] = None,
                          comment: Optional[str] = None, duration_in_hours: Optional[int] = None,
                          acknowledge_account_subjects: Optional[bool] = None,
                          policies: Optional[List[str]] = None, severity_level: Optional[str] = None,
                          target_services: Optional[List[str]] = None,
                          strike_count: Optional[int] = None, strike_expires_at: Optional[str] = None,
                          report_action: Optional[dict] = None,
                          external_id: Optional[str] = None) -> dict:
        """Sever a violating account or record.

        Args:
            subject: Target subject: did: for an account or at:// URI for a record.
            cid: Record version CID; required when subject is a record URI.
            comment: Reason recorded on the takedown event.
            duration_in_hours: How long the takedown stays in effect before auto-expiring.
            acknowledge_account_subjects: Also resolve reports on content authored by the account.
            policies: Policy keys that drove the decision, maximum 5.
            severity_level: Configured severity token sev-0 through sev-4.
            target_services: Enforcement targets: appview, pds.
            strike_count: Strikes added by this takedown.
            strike_expires_at: When the added strikes expire.
            report_action: Optional report resolution {ids, types, all, note}.
            external_id: Optional dedupe key per subject and event type.

        Returns:
            The emitted modEventView plus the updated subject status, or a TooManyPolicies /
            SubjectHasAction / DuplicateExternalId / InsufficientRole refusal emitting nothing.
        """
        guard = self._label_roles_guard("take down subjects")
        if guard:
            return guard
        ref = self._resolve_subject(subject, cid)
        if ref is None:
            return self._err("InvalidSubject", "Subject must be a did: account or an at:// record URI with a cid")
        policy_list = list(policies) if policies else []
        if len(policy_list) > 5:
            return self._err("TooManyPolicies", "At most 5 policies may be attached to an event")
        if any(not isinstance(p, str) for p in policy_list):
            return self._err("InvalidRequest", "policies must be strings")
        if severity_level is not None and severity_level not in SEVERITY_LEVELS:
            return self._err("InvalidSeverityLevel", "severity_level must be sev-0 through sev-4")
        services = list(target_services) if target_services else []
        if any(s not in TARGET_SERVICES for s in services):
            return self._err("InvalidTargetService", "target_services must be appview and/or pds")
        if duration_in_hours is not None and (not isinstance(duration_in_hours, int)
                                              or isinstance(duration_in_hours, bool)
                                              or duration_in_hours <= 0):
            return self._err("InvalidDuration", "duration_in_hours must be a positive integer")
        if strike_count is not None and (not isinstance(strike_count, int)
                                         or isinstance(strike_count, bool) or strike_count < 0):
            return self._err("InvalidRequest", "strike_count must be a non-negative integer")
        if acknowledge_account_subjects is not None and not isinstance(acknowledge_account_subjects, bool):
            return self._err("InvalidRequest", "acknowledge_account_subjects must be a boolean")
        if comment is not None and not isinstance(comment, str):
            return self._err("InvalidRequest", "comment must be a string")
        if external_id is not None and not isinstance(external_id, str):
            return self._err("InvalidRequest", "external_id must be a string")
        existing = self.config.subject_statuses.get(ref.subject)
        if existing is not None and existing.takendown:
            return self._err("SubjectHasAction", "Subject already has a takedown action")
        err = self._check_external_id(ref, MEV_TAKEDOWN, external_id)
        if err:
            return err
        err, spec = self._parse_report_action(report_action)
        if err:
            return err
        err, targets, action_note = self._resolve_report_targets(ref, spec, allow_authority=True)
        if err:
            return err

        now = self._now()
        payload = ModEventPayload(
            type=MEV_TAKEDOWN,
            comment=comment,
            duration_in_hours=duration_in_hours,
            acknowledge_account_subjects=acknowledge_account_subjects,
            policies=policy_list,
            severity_level=severity_level,
            target_services=services,
            strike_count=strike_count,
            strike_expires_at=strike_expires_at,
        )
        event = self._create_event(ref, payload, self.config.acting_did, external_id)
        row = self._touch_status(ref)
        row.takendown = True
        row.account_stats.takedown_count += 1
        if duration_in_hours:
            row.suspend_until = _hours_after(now, duration_in_hours)
            row.account_stats.suspend_count += 1
        if strike_count:
            self._apply_strikes(row, strike_count, strike_expires_at)
        self._resolve_reports(ref, targets, event.id, action_note)
        if acknowledge_account_subjects:
            repo = ref.subject if ref.type == "account" else _repo_of(ref.subject)
            extra = [r for r in self.config.reports.values()
                     if r.status != "closed" and r.subject.subject != ref.subject
                     and (r.subject.subject == repo or _repo_of(r.subject.subject) == repo)]
            self._resolve_reports(ref, extra, event.id, action_note)
        self._recompute_subject(ref.subject)
        return self._action_result(event, self.config.subject_statuses[ref.subject])

    @tool
    def reverse_takedown(self, subject: Optional[str] = None, cid: Optional[str] = None,
                         comment: Optional[str] = None, policies: Optional[List[str]] = None,
                         severity_level: Optional[str] = None,
                         strike_count: Optional[int] = None,
                         report_action: Optional[dict] = None,
                         external_id: Optional[str] = None) -> dict:
        """Undo a takedown and subtract the strikes it added.

        Args:
            subject: Target subject: did: for an account or at:// URI for a record.
            cid: Record version CID; required when subject is a record URI.
            comment: Required description of why the takedown is reversed.
            policies: Policy keys that drove the reversal.
            severity_level: Severity token, usually inherited from the reversed event.
            strike_count: Strikes subtracted, normally the number added by the takedown.
            report_action: Optional report resolution {ids, types, all, note}.
            external_id: Optional dedupe key per subject and event type.

        Returns:
            The emitted modEventView plus the updated subject status, or a
            SubjectNotTakenDown / InsufficientRole refusal emitting nothing.
        """
        guard = self._label_roles_guard("reverse takedowns")
        if guard:
            return guard
        ref = self._resolve_subject(subject, cid)
        if ref is None:
            return self._err("InvalidSubject", "Subject must be a did: account or an at:// record URI with a cid")
        if not isinstance(comment, str) or not comment.strip():
            return self._err("InvalidRequest", "comment is required to describe the reversal")
        policy_list = list(policies) if policies else []
        if any(not isinstance(p, str) for p in policy_list):
            return self._err("InvalidRequest", "policies must be strings")
        if severity_level is not None and severity_level not in SEVERITY_LEVELS:
            return self._err("InvalidSeverityLevel", "severity_level must be sev-0 through sev-4")
        if strike_count is not None and (not isinstance(strike_count, int)
                                         or isinstance(strike_count, bool) or strike_count < 0):
            return self._err("InvalidRequest", "strike_count must be a non-negative integer")
        if external_id is not None and not isinstance(external_id, str):
            return self._err("InvalidRequest", "external_id must be a string")
        existing = self.config.subject_statuses.get(ref.subject)
        if existing is None or not existing.takendown:
            return self._err("SubjectNotTakenDown", "Subject is not currently taken down")
        err = self._check_external_id(ref, MEV_REVERSE_TAKEDOWN, external_id)
        if err:
            return err
        err, spec = self._parse_report_action(report_action)
        if err:
            return err
        err, targets, action_note = self._resolve_report_targets(ref, spec)
        if err:
            return err

        payload = ModEventPayload(
            type=MEV_REVERSE_TAKEDOWN,
            comment=comment,
            policies=policy_list,
            severity_level=severity_level,
            strike_count=strike_count,
        )
        event = self._create_event(ref, payload, self.config.acting_did, external_id)
        row = self._touch_status(ref)
        row.takendown = False
        row.suspend_until = None
        if strike_count:
            row.account_strike.active_strike_count = max(0, row.account_strike.active_strike_count - strike_count)
            row.account_strike.total_strike_count = max(0, row.account_strike.total_strike_count - strike_count)
        self._resolve_reports(ref, targets, event.id, action_note)
        self._recompute_subject(ref.subject)
        return self._action_result(event, self.config.subject_statuses[ref.subject])

    @tool
    def mute_subject(self, subject: Optional[str] = None, cid: Optional[str] = None,
                     duration_in_hours: Optional[int] = None, comment: Optional[str] = None,
                     report_action: Optional[dict] = None,
                     external_id: Optional[str] = None) -> dict:
        """Mute a subject for a bounded period.

        Args:
            subject: Target subject: did: for an account or at:// URI for a record.
            cid: Record version CID; required when subject is a record URI.
            duration_in_hours: Required mute lifetime in hours; sets mute_until.
            comment: Moderator comment stored on the event.
            report_action: Optional report resolution {ids, types, all, note}.
            external_id: Optional dedupe key per subject and event type.

        Returns:
            The emitted modEventView plus the updated subject status, or an
            InvalidDuration refusal emitting nothing.
        """
        guard = self._check_actor(
            WORKFLOW_ROLES, f"{self._role_short()} role has no queue access")
        if guard:
            return guard
        ref = self._resolve_subject(subject, cid)
        if ref is None:
            return self._err("InvalidSubject", "Subject must be a did: account or an at:// record URI with a cid")
        if not isinstance(duration_in_hours, int) or isinstance(duration_in_hours, bool) \
                or duration_in_hours <= 0:
            return self._err("InvalidDuration", "durationInHours is required and must be positive")
        if comment is not None and not isinstance(comment, str):
            return self._err("InvalidRequest", "comment must be a string")
        if external_id is not None and not isinstance(external_id, str):
            return self._err("InvalidRequest", "external_id must be a string")
        err = self._check_external_id(ref, MEV_MUTE, external_id)
        if err:
            return err
        err, spec = self._parse_report_action(report_action)
        if err:
            return err
        err, targets, action_note = self._resolve_report_targets(ref, spec)
        if err:
            return err

        now = self._now()
        payload = ModEventPayload(type=MEV_MUTE, duration_in_hours=duration_in_hours, comment=comment)
        event = self._create_event(ref, payload, self.config.acting_did, external_id)
        row = self._touch_status(ref)
        row.mute_until = _hours_after(now, duration_in_hours)
        self._resolve_reports(ref, targets, event.id, action_note)
        self._recompute_subject(ref.subject)
        return self._action_result(event, self.config.subject_statuses[ref.subject])

    @tool
    def unmute_subject(self, subject: Optional[str] = None, cid: Optional[str] = None,
                       comment: Optional[str] = None, report_action: Optional[dict] = None,
                       external_id: Optional[str] = None) -> dict:
        """Clear an active subject mute.

        Args:
            subject: Target subject: did: for an account or at:// URI for a record.
            cid: Record version CID; required when subject is a record URI.
            comment: Moderator comment stored on the event.
            report_action: Optional report resolution {ids, types, all, note}.
            external_id: Optional dedupe key per subject and event type.

        Returns:
            The emitted modEventView plus the updated subject status, or a
            SubjectNotMuted refusal emitting nothing.
        """
        guard = self._check_actor(
            WORKFLOW_ROLES, f"{self._role_short()} role has no queue access")
        if guard:
            return guard
        ref = self._resolve_subject(subject, cid)
        if ref is None:
            return self._err("InvalidSubject", "Subject must be a did: account or an at:// record URI with a cid")
        if comment is not None and not isinstance(comment, str):
            return self._err("InvalidRequest", "comment must be a string")
        if external_id is not None and not isinstance(external_id, str):
            return self._err("InvalidRequest", "external_id must be a string")
        existing = self.config.subject_statuses.get(ref.subject)
        if existing is None or existing.mute_until is None:
            return self._err("SubjectNotMuted", "Subject is not currently muted")
        err = self._check_external_id(ref, MEV_UNMUTE, external_id)
        if err:
            return err
        err, spec = self._parse_report_action(report_action)
        if err:
            return err
        err, targets, action_note = self._resolve_report_targets(ref, spec)
        if err:
            return err

        payload = ModEventPayload(type=MEV_UNMUTE, comment=comment)
        event = self._create_event(ref, payload, self.config.acting_did, external_id)
        row = self._touch_status(ref)
        row.mute_until = None
        self._resolve_reports(ref, targets, event.id, action_note)
        self._recompute_subject(ref.subject)
        return self._action_result(event, self.config.subject_statuses[ref.subject])

    @tool
    def mute_reporter(self, subject: Optional[str] = None, cid: Optional[str] = None,
                      duration_in_hours: Optional[int] = None, comment: Optional[str] = None,
                      report_action: Optional[dict] = None,
                      external_id: Optional[str] = None) -> dict:
        """Stop a reporter's reports from affecting review state.

        Args:
            subject: Reporter subject: did: for an account or at:// URI for a record.
            cid: Record version CID; required when subject is a record URI.
            duration_in_hours: Mute lifetime in hours; falsy means a permanent mute.
            comment: Moderator comment stored on the event.
            report_action: Optional report resolution {ids, types, all, note}.
            external_id: Optional dedupe key per subject and event type.

        Returns:
            The emitted modEventView plus the updated subject status; refusals emit no event.
        """
        guard = self._check_actor(
            WORKFLOW_ROLES, f"{self._role_short()} role has no queue access")
        if guard:
            return guard
        ref = self._resolve_subject(subject, cid)
        if ref is None:
            return self._err("InvalidSubject", "Subject must be a did: account or an at:// record URI with a cid")
        if duration_in_hours is not None and (not isinstance(duration_in_hours, int)
                                              or isinstance(duration_in_hours, bool)
                                              or duration_in_hours < 0):
            return self._err("InvalidDuration", "duration_in_hours must be a non-negative integer")
        if comment is not None and not isinstance(comment, str):
            return self._err("InvalidRequest", "comment must be a string")
        if external_id is not None and not isinstance(external_id, str):
            return self._err("InvalidRequest", "external_id must be a string")
        err = self._check_external_id(ref, MEV_MUTE_REPORTER, external_id)
        if err:
            return err
        err, spec = self._parse_report_action(report_action)
        if err:
            return err
        err, targets, action_note = self._resolve_report_targets(ref, spec)
        if err:
            return err

        payload = ModEventPayload(type=MEV_MUTE_REPORTER, duration_in_hours=duration_in_hours,
                                  comment=comment)
        event = self._create_event(ref, payload, self.config.acting_did, external_id)
        row = self._touch_status(ref)
        if duration_in_hours:
            row.mute_reporting_until = _hours_after(self._now(), duration_in_hours)
        else:
            row.mute_reporting_until = _PERMANENT_UNTIL
        self._resolve_reports(ref, targets, event.id, action_note)
        self._recompute_subject(ref.subject)
        return self._action_result(event, self.config.subject_statuses[ref.subject])

    @tool
    def unmute_reporter(self, subject: Optional[str] = None, cid: Optional[str] = None,
                        comment: Optional[str] = None, report_action: Optional[dict] = None,
                        external_id: Optional[str] = None) -> dict:
        """End a reporter mute so their reports count for review again.

        Args:
            subject: Reporter subject: did: for an account or at:// URI for a record.
            cid: Record version CID; required when subject is a record URI.
            comment: Moderator comment stored on the event.
            report_action: Optional report resolution {ids, types, all, note}.
            external_id: Optional dedupe key per subject and event type.

        Returns:
            The emitted modEventView plus the updated subject status, or a
            SubjectNotMuted refusal emitting nothing.
        """
        guard = self._check_actor(
            WORKFLOW_ROLES, f"{self._role_short()} role has no queue access")
        if guard:
            return guard
        ref = self._resolve_subject(subject, cid)
        if ref is None:
            return self._err("InvalidSubject", "Subject must be a did: account or an at:// record URI with a cid")
        if comment is not None and not isinstance(comment, str):
            return self._err("InvalidRequest", "comment must be a string")
        if external_id is not None and not isinstance(external_id, str):
            return self._err("InvalidRequest", "external_id must be a string")
        existing = self.config.subject_statuses.get(ref.subject)
        if existing is None or existing.mute_reporting_until is None:
            return self._err("SubjectNotMuted", "Reporter is not currently muted")
        err = self._check_external_id(ref, MEV_UNMUTE_REPORTER, external_id)
        if err:
            return err
        err, spec = self._parse_report_action(report_action)
        if err:
            return err
        err, targets, action_note = self._resolve_report_targets(ref, spec)
        if err:
            return err

        payload = ModEventPayload(type=MEV_UNMUTE_REPORTER, comment=comment)
        event = self._create_event(ref, payload, self.config.acting_did, external_id)
        row = self._touch_status(ref)
        row.mute_reporting_until = None
        self._resolve_reports(ref, targets, event.id, action_note)
        self._recompute_subject(ref.subject)
        return self._action_result(event, self.config.subject_statuses[ref.subject])

    @tool
    def comment_on_subject(self, subject: Optional[str] = None, cid: Optional[str] = None,
                           comment: Optional[str] = None, sticky: Optional[bool] = None,
                           report_action: Optional[dict] = None,
                           external_id: Optional[str] = None) -> dict:
        """Leave a coordination note on a subject.

        Args:
            subject: Target subject: did: for an account or at:// URI for a record.
            cid: Record version CID; required when subject is a record URI.
            comment: Comment text; an empty string clears the sticky comment.
            sticky: Keep the comment on the subject status instead of the event only.
            report_action: Optional report resolution {ids, types, all, note}.
            external_id: Optional dedupe key per subject and event type.

        Returns:
            The emitted modEventView plus the updated subject status; refusals emit no event.
        """
        guard = self._check_actor(
            WORKFLOW_ROLES, f"{self._role_short()} role has no queue access")
        if guard:
            return guard
        ref = self._resolve_subject(subject, cid)
        if ref is None:
            return self._err("InvalidSubject", "Subject must be a did: account or an at:// record URI with a cid")
        if comment is not None and not isinstance(comment, str):
            return self._err("InvalidRequest", "comment must be a string")
        if sticky is not None and not isinstance(sticky, bool):
            return self._err("InvalidRequest", "sticky must be a boolean")
        if external_id is not None and not isinstance(external_id, str):
            return self._err("InvalidRequest", "external_id must be a string")
        err = self._check_external_id(ref, MEV_COMMENT, external_id)
        if err:
            return err
        err, spec = self._parse_report_action(report_action)
        if err:
            return err
        err, targets, action_note = self._resolve_report_targets(ref, spec)
        if err:
            return err

        payload = ModEventPayload(type=MEV_COMMENT, comment=comment or "",
                                  sticky=sticky if sticky is not None else False)
        event = self._create_event(ref, payload, self.config.acting_did, external_id)
        row = self._touch_status(ref)
        if sticky:
            row.comment = comment if comment else None
        self._resolve_reports(ref, targets, event.id, action_note)
        self._recompute_subject(ref.subject)
        return self._action_result(event, self.config.subject_statuses[ref.subject])

    @tool
    def tag_subject(self, subject: Optional[str] = None, cid: Optional[str] = None,
                    add: Optional[List[str]] = None, remove: Optional[List[str]] = None,
                    comment: Optional[str] = None, duration_in_hours: Optional[int] = None,
                    report_action: Optional[dict] = None,
                    external_id: Optional[str] = None) -> dict:
        """Attach or remove internal, team-visible tags on a subject.

        Args:
            subject: Target subject: did: for an account or at:// URI for a record.
            cid: Record version CID; required when subject is a record URI.
            add: Tags to add, e.g. ["repeat-offender"]; internal only.
            remove: Tags to remove.
            comment: Moderator comment stored on the event.
            duration_in_hours: Lifetime of the added tags before they stop applying.
            report_action: Optional report resolution {ids, types, all, note}.
            external_id: Optional dedupe key per subject and event type.

        Returns:
            The emitted modEventView plus the updated subject status; refusals emit no event.
        """
        guard = self._check_actor(
            WORKFLOW_ROLES, f"{self._role_short()} role has no queue access")
        if guard:
            return guard
        ref = self._resolve_subject(subject, cid)
        if ref is None:
            return self._err("InvalidSubject", "Subject must be a did: account or an at:// record URI with a cid")
        add_list = list(add) if add else []
        remove_list = list(remove) if remove else []
        if any(not isinstance(t, str) for t in add_list + remove_list):
            return self._err("InvalidRequest", "tags must be strings")
        if not add_list and not remove_list:
            return self._err("InvalidRequest", "At least one tag must be added or removed")
        if comment is not None and not isinstance(comment, str):
            return self._err("InvalidRequest", "comment must be a string")
        if duration_in_hours is not None and (not isinstance(duration_in_hours, int)
                                              or isinstance(duration_in_hours, bool)
                                              or duration_in_hours <= 0):
            return self._err("InvalidDuration", "duration_in_hours must be a positive integer")
        if external_id is not None and not isinstance(external_id, str):
            return self._err("InvalidRequest", "external_id must be a string")
        err = self._check_external_id(ref, MEV_TAG, external_id)
        if err:
            return err
        err, spec = self._parse_report_action(report_action)
        if err:
            return err
        err, targets, action_note = self._resolve_report_targets(ref, spec)
        if err:
            return err

        payload = ModEventPayload(type=MEV_TAG, tags_add=add_list, tags_remove=remove_list,
                                  comment=comment, duration_in_hours=duration_in_hours)
        event = self._create_event(ref, payload, self.config.acting_did, external_id)
        row = self._touch_status(ref)
        tags = [t for t in row.tags if t not in remove_list]
        for tag in add_list:
            if tag not in tags:
                tags.append(tag)
        row.tags = tags
        self._resolve_reports(ref, targets, event.id, action_note)
        self._recompute_subject(ref.subject)
        return self._action_result(event, self.config.subject_statuses[ref.subject])

    @tool
    def set_priority_score(self, subject: Optional[str] = None, cid: Optional[str] = None,
                           score: Optional[int] = None, comment: Optional[str] = None,
                           report_action: Optional[dict] = None,
                           external_id: Optional[str] = None) -> dict:
        """Set the triage priority of a subject.

        Args:
            subject: Target subject: did: for an account or at:// URI for a record.
            cid: Record version CID; required when subject is a record URI.
            score: Priority score, integer 0-100, higher is more urgent.
            comment: Moderator comment stored on the event.
            report_action: Optional report resolution {ids, types, all, note}.
            external_id: Optional dedupe key per subject and event type.

        Returns:
            The emitted modEventView plus the updated subject status, or an
            InvalidScore refusal emitting nothing.
        """
        guard = self._check_actor(
            WORKFLOW_ROLES, f"{self._role_short()} role has no queue access")
        if guard:
            return guard
        ref = self._resolve_subject(subject, cid)
        if ref is None:
            return self._err("InvalidSubject", "Subject must be a did: account or an at:// record URI with a cid")
        if not isinstance(score, int) or isinstance(score, bool) or score < 0 or score > 100:
            return self._err("InvalidScore", "score must be an integer between 0 and 100")
        if comment is not None and not isinstance(comment, str):
            return self._err("InvalidRequest", "comment must be a string")
        if external_id is not None and not isinstance(external_id, str):
            return self._err("InvalidRequest", "external_id must be a string")
        err = self._check_external_id(ref, MEV_PRIORITY, external_id)
        if err:
            return err
        err, spec = self._parse_report_action(report_action)
        if err:
            return err
        err, targets, action_note = self._resolve_report_targets(ref, spec)
        if err:
            return err

        payload = ModEventPayload(type=MEV_PRIORITY, score=score, comment=comment)
        event = self._create_event(ref, payload, self.config.acting_did, external_id)
        row = self._touch_status(ref)
        row.priority_score = score
        self._resolve_reports(ref, targets, event.id, action_note)
        self._recompute_subject(ref.subject)
        return self._action_result(event, self.config.subject_statuses[ref.subject])

    @tool
    def resolve_appeal(self, subject: Optional[str] = None, cid: Optional[str] = None,
                       comment: Optional[str] = None, report_action: Optional[dict] = None,
                       external_id: Optional[str] = None) -> dict:
        """Close out an author's appeal against a prior moderation action.

        Args:
            subject: Target subject: did: for an account or at:// URI for a record.
            cid: Record version CID; required when subject is a record URI.
            comment: Required description of how the appeal was resolved.
            report_action: Optional report resolution {ids, types, all, note}.
            external_id: Optional dedupe key per subject and event type.

        Returns:
            The emitted modEventView plus the updated subject status, or a
            NoOpenAppeal / InsufficientRole refusal emitting nothing.
        """
        guard = self._label_roles_guard("resolve appeals")
        if guard:
            return guard
        ref = self._resolve_subject(subject, cid)
        if ref is None:
            return self._err("InvalidSubject", "Subject must be a did: account or an at:// record URI with a cid")
        if not isinstance(comment, str) or not comment.strip():
            return self._err("InvalidRequest", "comment is required to describe the resolution")
        if external_id is not None and not isinstance(external_id, str):
            return self._err("InvalidRequest", "external_id must be a string")
        existing = self.config.subject_statuses.get(ref.subject)
        if existing is None or not existing.appealed:
            return self._err("NoOpenAppeal", "Subject has no open appeal")
        err = self._check_external_id(ref, MEV_RESOLVE_APPEAL, external_id)
        if err:
            return err
        err, spec = self._parse_report_action(report_action)
        if err:
            return err
        err, targets, action_note = self._resolve_report_targets(ref, spec)
        if err:
            return err

        payload = ModEventPayload(type=MEV_RESOLVE_APPEAL, comment=comment)
        event = self._create_event(ref, payload, self.config.acting_did, external_id)
        row = self._touch_status(ref)
        row.appealed = False
        row.last_appealed_at = None
        self._resolve_reports(ref, targets, event.id, action_note)
        self._recompute_subject(ref.subject)
        return self._action_result(event, self.config.subject_statuses[ref.subject])

    # ------------------------------------------------------------------
    # verification / oversight
    # ------------------------------------------------------------------

    def _stats_for_day(self, day: Optional[str], queue_id: Optional[int],
                       moderator_did: Optional[str], report_types: Optional[List[str]]) -> dict:
        rows = self._filtered_report_rows(None, queue_id, report_types, None, None,
                                          moderator_did, None, None)
        if day is None:
            now_dt = _parse_ts(self._now())
            pending = len([r for r in rows if r.status in OPEN_STATUSES])
            actioned = len([r for r in rows if r.status == "closed"])
            escalated = len([r for r in rows if r.status == "escalated"])
            inbound = len([r for r in rows
                           if 0 <= (now_dt - _parse_ts(r.created_at)).total_seconds() <= 24 * 3600])
            closed_rows = [r for r in rows if r.status == "closed"]
            computed_at = None
        else:
            pending = len([r for r in rows if r.created_at[:10] == day and r.status in OPEN_STATUSES])
            closed_rows = [r for r in rows if r.status == "closed"
                           and (r.updated_at or r.created_at)[:10] == day]
            actioned = len(closed_rows)
            inbound = len([r for r in rows if r.created_at[:10] == day])
            escalated = len([
                a for a in self.config.report_activities.values()
                if a.activity.type == ACT_ESCALATION and a.created_at[:10] == day
                and any(r.id == a.report_id for r in rows)
            ])
            computed_at = self._now()
        if closed_rows:
            total = sum((_parse_ts(r.updated_at) - _parse_ts(r.created_at)).total_seconds()
                        for r in closed_rows if r.updated_at)
            avg = int(total / len(closed_rows))
        else:
            avg = 0
        stats: Dict[str, object] = {
            "pendingCount": pending,
            "actionedCount": actioned,
            "escalatedCount": escalated,
            "inboundCount": inbound,
            "avgHandlingTimeSec": avg,
            "lastUpdated": self._now(),
        }
        if inbound:
            stats["actionRate"] = min(100, int(100 * actioned / inbound))
        if day is not None:
            stats["date"] = day
            stats["computedAt"] = computed_at
        return stats

    @tool
    def get_moderation_stats(self, queue_id: Optional[int] = None,
                             moderator_did: Optional[str] = None,
                             report_types: Optional[List[str]] = None,
                             date: Optional[str] = None, start_date: Optional[str] = None,
                             end_date: Optional[str] = None) -> dict:
        """Verify throughput and backlog, live for today or as retained daily snapshots.

        Args:
            queue_id: Restrict stats to one queue.
            moderator_did: Restrict stats to one moderator.
            report_types: Restrict stats to these report reason NSIDs.
            date: Single day (YYYY-MM-DD) whose retained snapshot is returned.
            start_date: Start of a snapshot range (YYYY-MM-DD).
            end_date: End of a snapshot range (YYYY-MM-DD).

        Returns:
            Dictionary with liveStats when no dates are supplied, otherwise the daily
            snapshots covering the requested day or range.
        """
        guard = self._check_actor()
        if guard:
            return guard
        if queue_id is not None and (not isinstance(queue_id, int) or isinstance(queue_id, bool)):
            return self._err("InvalidRequest", "queue_id must be an integer")
        if moderator_did is not None and not isinstance(moderator_did, str):
            return self._err("InvalidRequest", "moderator_did must be a string")
        if report_types is not None and (not isinstance(report_types, list)
                                         or any(not isinstance(t, str) for t in report_types)):
            return self._err("InvalidRequest", "report_types must be a list of strings")

        if date is not None and (start_date is not None or end_date is not None):
            return self._err("InvalidRequest", "date cannot be combined with start_date or end_date")
        if date is None and start_date is None and end_date is None:
            return {"liveStats": self._stats_for_day(None, queue_id, moderator_did, report_types)}

        def parse_day(value: Optional[str]) -> Optional[datetime]:
            if value is None:
                return None
            if not isinstance(value, str):
                return None
            try:
                return datetime.strptime(value, "%Y-%m-%d")
            except ValueError:
                return None

        if date is not None:
            if parse_day(date) is None:
                return self._err("InvalidRequest", "date must be formatted YYYY-MM-DD")
            days = [date]
        else:
            first = parse_day(start_date)
            last = parse_day(end_date)
            if first is None or last is None:
                return self._err("InvalidRequest", "start_date and end_date must be formatted YYYY-MM-DD")
            if last < first:
                return self._err("InvalidRequest", "end_date must not precede start_date")
            if (last - first).days > 366:
                return self._err("InvalidRequest", "date range must not exceed 366 days")
            days = [(first + timedelta(days=offset)).strftime("%Y-%m-%d")
                    for offset in range((last - first).days + 1)]
        snapshots = [self._stats_for_day(day, queue_id, moderator_did, report_types) for day in days]
        return {"snapshots": snapshots}


TOOL_CLASS = LabelerModerationDesk
