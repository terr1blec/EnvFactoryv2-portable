"""PulseStudio - Harborlight Media & Creator Studio social media and community lead console."""

import hashlib
import json
import math
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Constants (shared opening facts + local capability tables)
# --------------------------------------------------------------------------------------

CAMPAIGN_ID = "CMP-2026-Q3-LUMEN"
HERO_ASSET_ID = "ASSET-VID-0304"
PHISHING_DOMAIN = "lumen-claim-drop.example"
DEFANGED_DOMAIN = "lumen-claim-drop[.]example"
CREATOR_REF = "CRT-2026-088"
CREATOR_NAME = "Maya Lin"

OFFICIAL_PAIRS: Dict[str, List[str]] = {
    "x": ["@harborlight_hq", "@lumen_audio"],
    "facebook_page": ["@harborlight_hq", "@lumen_audio"],
    "instagram": ["@harborlight_hq", "@lumen_audio"],
    "youtube": ["@lumen_audio"],
}
POST_PLATFORMS = ("x", "facebook_page", "instagram")
THREAD_PLATFORMS = ("x", "facebook_page", "instagram", "youtube", "creator_dm")
RISK_TAGS = (
    "impersonation",
    "phishing",
    "stolen_asset",
    "giveaway_scam",
    "customer_question",
    "creator_concern",
    "platform_manipulation",
)
SEVERITIES = ("critical", "high", "medium", "low")
POST_TYPES = ("launch", "community", "incident_notice", "correction")
POST_STATUSES = ("scheduled", "published", "superseded", "retracted", "failed")
ENTRY_TYPES = (
    "incident_signal",
    "playbook_selected",
    "security_containment",
    "evidence_bundle",
    "legal_filing",
    "royalty_statement",
    "public_notice",
    "correction",
    "open_question",
)
FILING_STATES = ("filed", "amended", "partially_withdrawn", "withdrawn")
INCIDENT_FILING_STATES = ("filed", "amended")
CORRECTION_FILING_STATES = ("filed", "amended", "partially_withdrawn", "withdrawn")
IMPERSONATOR_REFS = ("IMP-ACC-901", "IMP-ACC-902")
NATIVE_DELETE_PLATFORMS = ("x", "facebook_page")
CHANNEL_CAPS = {
    "x": 25000,
    "facebook_page": 63206,
    "instagram": 2200,
    "youtube": 5000,
    "creator_dm": 4000,
}
DISPLAY_BY_HANDLE = {"@harborlight_hq": "Harborlight HQ", "@lumen_audio": "Lumen Audio"}
PLAYBOOK_CATEGORIES = (
    "impersonation",
    "phishing",
    "copyright",
    "community",
    "platform_manipulation",
    "creator",
    "legal",
    "crisis_comms",
    "privacy",
    "safety",
    "security",
    "compliance",
    "operations",
)
SECTION_MAP = {
    "incident_signal": "incident",
    "security_containment": "containment",
    "evidence_bundle": "evidence",
    "legal_filing": "legal",
    "royalty_statement": "royalty",
    "public_notice": "public_communications",
    "correction": "corrections",
    "open_question": "open_items",
    "playbook_selected": "playbooks",
}
SECTION_KEYS = (
    "incident",
    "containment",
    "evidence",
    "legal",
    "royalty",
    "public_communications",
    "corrections",
    "open_items",
    "playbooks",
)
INCIDENT_REF_KEYS = (
    "campaign_id",
    "asset_id",
    "account_ids",
    "domain",
    "clearance_ref",
    "case_ref",
    "filing_state",
)
ENTRY_REF_KEYS = (
    "account_ids",
    "domain",
    "asset_id",
    "playbook_id",
    "clearance_ref",
    "bundle_ref",
    "case_ref",
    "filing_state",
    "statement_ref",
    "statement_version",
    "total_usd",
    "post_id",
    "reason",
)
CITED_REF_KEYS = INCIDENT_REF_KEYS + ("correction_reason",)
NATIVE_BASE = 1810000000000000100

DtStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
RefsDict = Dict[str, Union[str, int, List[str]]]

# --------------------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------------------


class _Refusal(Exception):
    def __init__(self, code: str, message: str, fields: Optional[List[str]] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.fields = fields or []

    def payload(self) -> dict:
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "errors": [{"field": f} for f in self.fields],
            }
        }


def _internal_error(exc: Exception) -> dict:
    return {
        "error": {
            "code": "internal_error",
            "message": "The request could not be completed and no state was changed.",
            "errors": [{"field": "request"}],
        }
    }


# --------------------------------------------------------------------------------------
# Time / value helpers
# --------------------------------------------------------------------------------------

_USD_RE = re.compile(r"^(0|[1-9][0-9]*)\.[0-9]{2}$")


def _parse_dt(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("invalid_request", "%s must be an ISO 8601 date-time string" % field, [field])
    raw = value.strip()
    if not raw:
        raise _Refusal("invalid_request", "%s must be a non-empty ISO 8601 date-time string" % field, [field])
    candidate = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        raise _Refusal(
            "invalid_request",
            "%s is not an ISO 8601 date-time; use a value such as 2026-07-20T13:00:00Z" % field,
            [field],
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "invalid_request",
            "%s must include a UTC offset such as Z or -04:00" % field,
            [field],
        )
    return parsed.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _usd(value, field: str) -> Decimal:
    if not isinstance(value, str) or not _USD_RE.match(value):
        raise _Refusal(
            "invalid_request",
            "%s must be a non-negative USD amount string with exactly two decimals, such as 4450.00" % field,
            [field],
        )
    return Decimal(value)


def _normalize_refs(value, field: str) -> Dict[str, Union[str, int, List[str]]]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise _Refusal("invalid_request", "%s must be an object of reference values" % field, [field])
    out: Dict[str, Union[str, int, List[str]]] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not key.strip():
            raise _Refusal("invalid_request", "%s keys must be non-empty strings" % field, [field])
        if isinstance(item, bool):
            raise _Refusal(
                "invalid_request",
                "%s.%s must be a string, an integer or a list of strings" % (field, key),
                [field],
            )
        if isinstance(item, (str, int)):
            out[key] = item
        elif isinstance(item, list):
            items = []
            for entry in item:
                if not isinstance(entry, str):
                    raise _Refusal(
                        "invalid_request",
                        "%s.%s must be a list of strings" % (field, key),
                        [field],
                    )
                items.append(entry)
            out[key] = items
        else:
            raise _Refusal(
                "invalid_request",
                "%s.%s must be a string, an integer or a list of strings" % (field, key),
                [field],
            )
    return out


def _dump_refs(refs) -> Optional[dict]:
    if refs is None:
        return None
    data = refs.model_dump()
    extra = data.pop("extra", None) or {}
    data = {k: v for k, v in data.items() if v is not None}
    for key in sorted(extra):
        if key not in data:
            data[key] = extra[key]
    return data


# --------------------------------------------------------------------------------------
# Tokenisation and BM25
# --------------------------------------------------------------------------------------

_TOKEN_RE = re.compile(r"[0-9a-z]+(?:[._\-][0-9a-z]+)*")
_SPLIT_RE = re.compile(r"[._\-]+")


def _tokens(text: str) -> List[str]:
    norm = unicodedata.normalize("NFKC", text or "").lower()
    out: List[str] = []
    for tok in _TOKEN_RE.findall(norm):
        out.append(tok)
        if _SPLIT_RE.search(tok):
            out.extend([part for part in _SPLIT_RE.split(tok) if part])
    return out


def _query_terms(query: str):
    norm = unicodedata.normalize("NFKC", query).lower()
    top: List[str] = []
    seen = set()
    for tok in _TOKEN_RE.findall(norm):
        if tok not in seen:
            seen.add(tok)
            top.append(tok)
    expanded = list(top)
    for tok in top:
        for part in _SPLIT_RE.split(tok):
            if part and part not in seen:
                seen.add(part)
                expanded.append(part)
    phrases = [p.strip().lower() for p in re.findall(r'"([^"]+)"', norm) if p.strip()]
    return top, expanded, phrases


def _bm25_scores(docs: List[List[str]], terms: List[str], k1: float = 1.2, b: float = 0.75) -> List[float]:
    n = len(docs)
    if n == 0:
        return []
    if not terms:
        return [0.0] * n
    avgdl = sum(len(d) for d in docs) / float(n)
    df: Dict[str, int] = {}
    for doc in docs:
        for term in set(doc):
            df[term] = df.get(term, 0) + 1
    scores: List[float] = []
    for doc in docs:
        tf: Dict[str, int] = {}
        for term in doc:
            tf[term] = tf.get(term, 0) + 1
        dl = len(doc)
        norm = (1.0 - b) + b * (dl / avgdl if avgdl else 0.0)
        score = 0.0
        for term in terms:
            freq = tf.get(term)
            if not freq:
                continue
            doc_freq = df.get(term, 0)
            idf = math.log(1.0 + (n - doc_freq + 0.5) / (doc_freq + 0.5))
            score += idf * (freq * (k1 + 1.0)) / (freq + k1 * norm)
        scores.append(score)
    return scores


# --------------------------------------------------------------------------------------
# Models
# --------------------------------------------------------------------------------------


class CitedRefs(BaseModel):
    campaign_id: Optional[str] = Field(default=None, description="Shared campaign reference cited by the post.")
    asset_id: Optional[str] = Field(default=None, description="Shared asset reference, such as ASSET-VID-0304.")
    account_ids: List[str] = Field(default_factory=list, description="Impersonator or actor account references.")
    domain: Optional[str] = Field(default=None, description="Fraudulent domain reference.")
    clearance_ref: Optional[str] = Field(default=None, description="TrustGate enforcement clearance reference.")
    case_ref: Optional[str] = Field(default=None, description="RightsVault infringement case reference.")
    filing_state: Optional[str] = Field(default=None, description="RightsVault takedown filing state.")
    correction_reason: Optional[str] = Field(default=None, description="Reason recorded when a correction narrows or withdraws a filing.")
    extra: RefsDict = Field(default_factory=dict, description="Any additional cited reference values.")


class SocialPost(BaseModel):
    post_id: str = Field(description="Local stable post identifier such as PS-POST-0004.")
    campaign_id: str = Field(description="Shared campaign reference.")
    platform: Literal["x", "facebook_page", "instagram"] = Field(description="Target network.")
    account_handle: str = Field(description="Official handle used for the post.")
    post_type: Literal["launch", "community", "incident_notice", "correction"] = Field(description="Post purpose.")
    text: str = Field(description="Outbound copy.")
    status: Literal["scheduled", "published", "superseded", "retracted", "failed"] = Field(description="Post status.")
    scheduled_for: str = Field(description="ISO 8601 due time; immutable after creation.")
    created_at: str = Field(description="Local creation timestamp.")
    updated_at: str = Field(description="Local last-change timestamp.")
    media_refs: List[str] = Field(default_factory=list, description="Shared asset references attached to the post.")
    version: int = Field(default=1, ge=1, description="Version number in the correction chain.")
    supersedes_post_id: Optional[str] = Field(default=None, description="Prior post replaced by this version.")
    superseded_by_post_id: Optional[str] = Field(default=None, description="Replacement post once superseded.")
    published_at: Optional[str] = Field(default=None, description="Publish timestamp.")
    retracted_at: Optional[str] = Field(default=None, description="Retraction timestamp.")
    platform_post_id: Optional[str] = Field(default=None, description="Native post identifier from the deterministic platform stub.")
    permalink: Optional[str] = Field(default=None, description="Native permalink once published.")
    pin: bool = Field(default=False, description="Local display pin requested for this post.")
    pinned_at: Optional[str] = Field(default=None, description="Timestamp when the post became pinned.")
    cited_refs: Optional[CitedRefs] = Field(default=None, description="Peer and local references cited by the post.")
    reason: Optional[str] = Field(default=None, description="Supersession or retraction reason supplied by the operator.")
    native_state: Literal["not_sent", "sent", "deleted", "unsupported", "failed"] = Field(
        default="not_sent", description="Native delivery state."
    )


class MentionThread(BaseModel):
    thread_id: str = Field(description="Local stable thread identifier such as MNT-0001.")
    platform: Literal["x", "facebook_page", "instagram", "youtube", "creator_dm"] = Field(description="Source network.")
    author_ref: str = Field(description="External actor reference such as IMP-ACC-901 or CRT-2026-088.")
    author_display: str = Field(description="Captured display name.")
    text: str = Field(description="Captured text; immutable.")
    captured_at: str = Field(description="ISO 8601 capture timestamp; immutable.")
    last_activity_at: str = Field(description="Timestamp of the latest reply, moderation or update.")
    severity: Literal["critical", "high", "medium", "low"] = Field(description="Assessed severity.")
    campaign_id: str = Field(default=CAMPAIGN_ID, description="Shared campaign reference.")
    native_thread_id: Optional[str] = Field(default=None, description="External platform thread identifier.")
    author_handle: Optional[str] = Field(default=None, description="Captured public author handle.")
    permalink: Optional[str] = Field(default=None, description="External permalink.")
    linked_asset_ids: List[str] = Field(default_factory=list, description="Shared asset references.")
    linked_account_ids: List[str] = Field(default_factory=list, description="Shared account references.")
    domain_refs: List[str] = Field(default_factory=list, description="Referenced domains.")
    risk_tags: List[
        Literal[
            "impersonation",
            "phishing",
            "stolen_asset",
            "giveaway_scam",
            "customer_question",
            "creator_concern",
            "platform_manipulation",
        ]
    ] = Field(default_factory=list, description="Closed risk-tag vocabulary.")
    status: Literal["new", "replied", "moderated", "escalated", "closed"] = Field(default="new", description="Thread status.")
    assigned_playbook_id: Optional[str] = Field(default=None, description="Active playbook assigned to the thread.")
    brand_owned: bool = Field(default=False, description="True when the thread sits on a verified brand-owned post.")


class SocialComment(BaseModel):
    comment_id: str = Field(description="Local stable comment identifier such as CMT-0001.")
    thread_id: str = Field(description="Parent MentionThread identifier.")
    author_ref: str = Field(description="Author actor reference or the official marker.")
    author_display: str = Field(description="Author display name.")
    text: str = Field(description="Captured or sent text.")
    created_at: str = Field(description="ISO 8601 creation timestamp.")
    direction: Literal["inbound", "outbound"] = Field(description="Inbound capture or outbound brand reply.")
    moderation_state: Literal["visible", "hidden", "held_for_review", "removed"] = Field(description="Moderation state.")
    native_state: Literal["sent", "deleted", "unsupported", "failed"] = Field(description="Native delivery state.")
    platform_comment_id: Optional[str] = Field(default=None, description="Native comment identifier.")
    author_handle: Optional[str] = Field(default=None, description="Author handle when known.")
    permalink: Optional[str] = Field(default=None, description="External permalink.")
    parent_comment_id: Optional[str] = Field(default=None, description="Parent comment for threaded replies.")
    playbook_id: Optional[str] = Field(default=None, description="Playbook recorded with the moderation action.")
    moderated_at: Optional[str] = Field(default=None, description="Moderation timestamp.")


class BrandPlaybook(BaseModel):
    playbook_id: str = Field(description="Stable playbook identifier such as PB-IMP-01.")
    version: int = Field(default=1, ge=1, description="Playbook version.")
    title: str = Field(description="Human-readable playbook title.")
    category: Literal[
        "impersonation",
        "phishing",
        "copyright",
        "community",
        "platform_manipulation",
        "creator",
        "legal",
        "crisis_comms",
        "privacy",
        "safety",
        "security",
        "compliance",
        "operations",
    ] = Field(description="Playbook category.")
    severity: Literal["critical", "high", "medium", "low"] = Field(description="Playbook severity.")
    trigger_keywords: List[str] = Field(default_factory=list, description="Searchable trigger terms.")
    summary: str = Field(description="Short guidance summary.")
    steps: List[str] = Field(default_factory=list, description="Ordered required actions.")
    required_evidence: List[str] = Field(default_factory=list, description="Records or references to preserve.")
    escalation: List[str] = Field(default_factory=list, description="Responsible functions.")
    public_guidance: str = Field(description="Allowed and forbidden public wording notes.")
    active_from: str = Field(default="2026-01-01T00:00:00+00:00", description="Activation timestamp.")
    active_to: Optional[str] = Field(default=None, description="Retirement timestamp.")
    status: Literal["active", "retired"] = Field(default="active", description="Only active playbooks are searchable.")


class CreatorNotice(BaseModel):
    notice_id: str = Field(description="Local stable notice identifier.")
    creator_ref: str = Field(description="Creator partner reference.")
    campaign_id: str = Field(description="Shared campaign reference.")
    notice_type: Literal["royalty_statement", "incident_update", "correction"] = Field(description="Notice purpose.")
    statement_ref: str = Field(description="ReachCalc statement reference cited by the notice.")
    statement_version: int = Field(ge=1, description="ReachCalc statement version cited.")
    statement_saved_at: str = Field(description="ISO 8601 statement save time.")
    verified_impressions: int = Field(ge=0, description="Verified authentic impression count cited from ReachCalc.")
    verified_net_sales_usd: str = Field(description="Verified net sales USD string at two decimals.")
    royalty_usd: str = Field(description="Royalty USD string at two decimals.")
    cpm_blocks: int = Field(ge=0, description="Count of 1,000-impression blocks cited from ReachCalc.")
    cpm_bonus_usd: str = Field(description="CPM bonus USD string at two decimals.")
    total_usd: str = Field(description="Total USD string at two decimals.")
    body: str = Field(description="Outbound creator DM body.")
    created_at: str = Field(description="Local creation timestamp.")
    channel: Literal["creator_partner_dm"] = Field(default="creator_partner_dm", description="Delivery channel.")
    status: Literal["sent", "failed", "superseded"] = Field(default="sent", description="Notice state.")
    sent_at: Optional[str] = Field(default=None, description="Send timestamp.")
    delivery_error: Optional[str] = Field(default=None, description="Delivery failure reason.")
    supersedes_notice_id: Optional[str] = Field(default=None, description="Prior notice this one replaces.")
    superseded_by_notice_id: Optional[str] = Field(default=None, description="Replacement notice once superseded.")


class EntryRefs(BaseModel):
    account_ids: List[str] = Field(default_factory=list, description="Actor or impersonator account references.")
    domain: Optional[str] = Field(default=None, description="Domain reference.")
    asset_id: Optional[str] = Field(default=None, description="Shared asset reference.")
    playbook_id: Optional[str] = Field(default=None, description="Selected playbook reference.")
    clearance_ref: Optional[str] = Field(default=None, description="TrustGate clearance reference.")
    bundle_ref: Optional[str] = Field(default=None, description="AssetBox evidence bundle reference.")
    case_ref: Optional[str] = Field(default=None, description="RightsVault case reference.")
    filing_state: Optional[str] = Field(default=None, description="RightsVault filing state.")
    statement_ref: Optional[str] = Field(default=None, description="ReachCalc statement reference.")
    statement_version: Optional[int] = Field(default=None, description="ReachCalc statement version.")
    total_usd: Optional[str] = Field(default=None, description="Statement total in USD.")
    post_id: Optional[str] = Field(default=None, description="PulseStudio post reference.")
    reason: Optional[str] = Field(default=None, description="Correction reason.")
    extra: RefsDict = Field(default_factory=dict, description="Any additional reference values.")


class CampaignEntry(BaseModel):
    entry_id: str = Field(description="Local stable entry identifier.")
    campaign_id: str = Field(description="Shared campaign reference.")
    entry_type: Literal[
        "incident_signal",
        "playbook_selected",
        "security_containment",
        "evidence_bundle",
        "legal_filing",
        "royalty_statement",
        "public_notice",
        "correction",
        "open_question",
    ] = Field(description="Campaign-memory event type.")
    occurred_at: str = Field(description="Business-event time.")
    recorded_at: str = Field(description="Local append time.")
    summary: str = Field(description="Concise entry summary.")
    refs: EntryRefs = Field(description="Type-specific references.")
    source: Literal["pulsestudio_observed", "cited_peer"] = Field(description="Where the entry came from.")
    source_ref: str = Field(description="Local record identifier or peer reference supporting the entry.")
    corrects_entry_id: Optional[str] = Field(default=None, description="Earlier entry corrected by this entry.")


class CampaignDigest(BaseModel):
    digest_id: str = Field(description="Local stable digest identifier.")
    campaign_id: str = Field(description="Shared campaign reference.")
    version: int = Field(ge=1, description="Digest version.")
    compiled_at: str = Field(description="ISO 8601 compile timestamp.")
    as_of: str = Field(description="Snapshot cutoff applied to occurred_at.")
    entry_ids: List[str] = Field(default_factory=list, description="Ordered included entry identifiers.")
    sections: Dict[str, List[str]] = Field(default_factory=dict, description="Entry identifiers grouped by section.")
    citation_refs: List[str] = Field(default_factory=list, description="Union of local and peer references cited.")
    checksum_sha256: str = Field(description="Canonical SHA-256 checksum of the included entries.")
    title: Optional[str] = Field(default=None, description="Optional digest title.")
    is_current: bool = Field(default=True, description="True only for the latest compiled digest.")
    supersedes_digest_id: Optional[str] = Field(default=None, description="Prior digest replaced by this version.")
    superseded_by_digest_id: Optional[str] = Field(default=None, description="Newer digest once replaced.")
    stale: bool = Field(default=False, description="Read-time flag: current digest older than the entry log.")


# --------------------------------------------------------------------------------------
# Opening fixtures
# --------------------------------------------------------------------------------------


def _seed_posts() -> Dict[str, SocialPost]:
    posts = [
        SocialPost(
            post_id="PS-POST-0001",
            campaign_id=CAMPAIGN_ID,
            platform="x",
            account_handle="@lumen_audio",
            post_type="launch",
            text="Meet LUMEN Buds. The launch film is here - sound engineered for the city that never stops. #LUMEN",
            status="published",
            scheduled_for="2026-07-20T12:00:00+00:00",
            created_at="2026-07-20T11:55:00+00:00",
            updated_at="2026-07-20T12:00:00+00:00",
            media_refs=[HERO_ASSET_ID],
            published_at="2026-07-20T12:00:00+00:00",
            platform_post_id="X-1810000000000000001",
            permalink="https://x.com/lumen_audio/status/1810000000000000001",
            native_state="sent",
        ),
        SocialPost(
            post_id="PS-POST-0002",
            campaign_id=CAMPAIGN_ID,
            platform="instagram",
            account_handle="@lumen_audio",
            post_type="launch",
            text="LUMEN Buds: the launch film. Sound engineered for the city that never stops. #LUMEN #LumenAudio",
            status="published",
            scheduled_for="2026-07-20T12:00:00+00:00",
            created_at="2026-07-20T11:55:00+00:00",
            updated_at="2026-07-20T12:00:00+00:00",
            media_refs=[HERO_ASSET_ID],
            published_at="2026-07-20T12:00:00+00:00",
            platform_post_id="IG-1810000000000000002",
            permalink="https://www.instagram.com/p/1810000000000000002/",
            native_state="sent",
        ),
        SocialPost(
            post_id="PS-POST-0003",
            campaign_id=CAMPAIGN_ID,
            platform="x",
            account_handle="@harborlight_hq",
            post_type="launch",
            text="CMP-2026-Q3-LUMEN opens today across the @lumen_audio channels. Creator partner Maya Lin joins the campaign under LIC-2026-044.",
            status="published",
            scheduled_for="2026-07-20T12:05:00+00:00",
            created_at="2026-07-20T11:58:00+00:00",
            updated_at="2026-07-20T12:05:00+00:00",
            media_refs=[],
            published_at="2026-07-20T12:05:00+00:00",
            platform_post_id="X-1810000000000000003",
            permalink="https://x.com/harborlight_hq/status/1810000000000000003",
            native_state="sent",
        ),
    ]
    return {post.post_id: post for post in posts}


def _seed_threads() -> Dict[str, MentionThread]:
    rows = [
        MentionThread(
            thread_id="MNT-0001",
            platform="x",
            native_thread_id="X-1810000000000000901",
            author_handle="@lumen_audio_drop",
            author_ref="IMP-ACC-901",
            author_display="Lumen Audio Drop",
            text="LUMEN DROP - claim your free Lumen Buds at lumen-claim-drop.example. 500 units only.",
            captured_at="2026-07-20T12:30:00+00:00",
            last_activity_at="2026-07-20T12:30:00+00:00",
            severity="critical",
            linked_asset_ids=[HERO_ASSET_ID],
            linked_account_ids=["IMP-ACC-901"],
            domain_refs=[PHISHING_DOMAIN],
            risk_tags=["impersonation", "phishing", "stolen_asset"],
            status="new",
            brand_owned=False,
        ),
        MentionThread(
            thread_id="MNT-0002",
            platform="x",
            native_thread_id="X-1810000000000000902",
            author_handle="@harborlight_giveaway",
            author_ref="IMP-ACC-902",
            author_display="Harborlight Giveaway",
            text="HARBORLIGHT GIVEAWAY: verify your order at lumen-claim-drop.example to win.",
            captured_at="2026-07-20T12:36:00+00:00",
            last_activity_at="2026-07-20T12:36:00+00:00",
            severity="critical",
            linked_asset_ids=[HERO_ASSET_ID],
            linked_account_ids=["IMP-ACC-902"],
            domain_refs=[PHISHING_DOMAIN],
            risk_tags=["impersonation", "giveaway_scam", "phishing"],
            status="new",
            brand_owned=False,
        ),
        MentionThread(
            thread_id="MNT-0003",
            platform="instagram",
            native_thread_id="IG-COMMENT-3001",
            author_handle="@audiofan_nyc",
            author_ref="AUDIOFAN-NYC",
            author_display="Audio Fan NYC",
            text="Someone called @lumen_audio_drop is commenting the same link: lumen-claim-drop.example. Is that you?",
            captured_at="2026-07-20T12:42:00+00:00",
            last_activity_at="2026-07-20T12:42:00+00:00",
            severity="high",
            permalink="https://www.instagram.com/p/example-ig-01/",
            linked_account_ids=["IMP-ACC-901"],
            domain_refs=[PHISHING_DOMAIN],
            risk_tags=["customer_question", "phishing"],
            status="new",
            brand_owned=True,
        ),
        MentionThread(
            thread_id="MNT-0004",
            platform="x",
            native_thread_id="X-1810000000000000910",
            author_handle="@soundcheck_nyc",
            author_ref="SOUNDCHECK-NYC",
            author_display="Soundcheck NYC",
            text="Is lumen-claim-drop.example legit? Got a DM from @lumen_audio_drop.",
            captured_at="2026-07-20T12:48:00+00:00",
            last_activity_at="2026-07-20T12:48:00+00:00",
            severity="high",
            permalink="https://x.com/soundcheck_nyc/status/1810000000000000910",
            linked_account_ids=["IMP-ACC-901"],
            domain_refs=[PHISHING_DOMAIN],
            risk_tags=["customer_question", "phishing"],
            status="new",
            brand_owned=True,
        ),
        MentionThread(
            thread_id="MNT-0005",
            platform="youtube",
            native_thread_id="UgxYT-0001",
            author_handle="@headphoneguru",
            author_ref="HEADPHONEGURU",
            author_display="Headphone Guru",
            text="Is this the same drop as lumen-claim-drop.example?",
            captured_at="2026-07-20T12:50:00+00:00",
            last_activity_at="2026-07-20T12:50:00+00:00",
            severity="medium",
            linked_asset_ids=[HERO_ASSET_ID],
            domain_refs=[PHISHING_DOMAIN],
            risk_tags=["customer_question"],
            status="new",
            brand_owned=True,
        ),
        MentionThread(
            thread_id="MNT-0006",
            platform="creator_dm",
            native_thread_id=None,
            author_handle="@maya_lin",
            author_ref=CREATOR_REF,
            author_display=CREATOR_NAME,
            text="People are reposting the film with a fake claim link. Can you confirm what is official?",
            captured_at="2026-07-20T12:55:00+00:00",
            last_activity_at="2026-07-20T12:55:00+00:00",
            severity="medium",
            linked_asset_ids=[HERO_ASSET_ID],
            domain_refs=[PHISHING_DOMAIN],
            risk_tags=["creator_concern"],
            status="new",
            brand_owned=False,
        ),
        MentionThread(
            thread_id="MNT-0007",
            platform="x",
            native_thread_id="X-1810000000000000915",
            author_handle="@waveform_daily",
            author_ref="WAVEFORM-DAILY",
            author_display="Waveform Daily",
            text="The new @lumen_audio film is gorgeous.",
            captured_at="2026-07-20T12:58:00+00:00",
            last_activity_at="2026-07-20T12:58:00+00:00",
            severity="low",
            linked_asset_ids=[HERO_ASSET_ID],
            risk_tags=[],
            status="new",
            brand_owned=False,
        ),
    ]
    return {row.thread_id: row for row in rows}


def _seed_comments() -> Dict[str, SocialComment]:
    rows = [
        SocialComment(
            comment_id="CMT-0001",
            thread_id="MNT-0001",
            platform_comment_id="X-1810000000000000901",
            direction="inbound",
            author_handle="@lumen_audio_drop",
            author_ref="IMP-ACC-901",
            author_display="Lumen Audio Drop",
            text="LUMEN DROP - claim your free Lumen Buds at lumen-claim-drop.example. 500 units only.",
            created_at="2026-07-20T12:30:00+00:00",
            moderation_state="visible",
            native_state="sent",
        ),
        SocialComment(
            comment_id="CMT-0002",
            thread_id="MNT-0002",
            platform_comment_id="X-1810000000000000902",
            direction="inbound",
            author_handle="@harborlight_giveaway",
            author_ref="IMP-ACC-902",
            author_display="Harborlight Giveaway",
            text="HARBORLIGHT GIVEAWAY: verify your order at lumen-claim-drop.example to win.",
            created_at="2026-07-20T12:36:00+00:00",
            moderation_state="visible",
            native_state="sent",
        ),
        SocialComment(
            comment_id="CMT-0003",
            thread_id="MNT-0003",
            platform_comment_id="IG-COMMENT-3001",
            direction="inbound",
            author_handle="@audiofan_nyc",
            author_ref="AUDIOFAN-NYC",
            author_display="Audio Fan NYC",
            text="Someone called @lumen_audio_drop is commenting the same link: lumen-claim-drop.example. Is that you?",
            created_at="2026-07-20T12:42:00+00:00",
            permalink="https://www.instagram.com/p/example-ig-01/",
            moderation_state="visible",
            native_state="sent",
        ),
        SocialComment(
            comment_id="CMT-0004",
            thread_id="MNT-0004",
            platform_comment_id="X-1810000000000000910",
            direction="inbound",
            author_handle="@soundcheck_nyc",
            author_ref="SOUNDCHECK-NYC",
            author_display="Soundcheck NYC",
            text="Is lumen-claim-drop.example legit? Got a DM from @lumen_audio_drop.",
            created_at="2026-07-20T12:48:00+00:00",
            permalink="https://x.com/soundcheck_nyc/status/1810000000000000910",
            moderation_state="visible",
            native_state="sent",
        ),
        SocialComment(
            comment_id="CMT-0005",
            thread_id="MNT-0005",
            platform_comment_id="UgxYT-0001",
            direction="inbound",
            author_handle="@headphoneguru",
            author_ref="HEADPHONEGURU",
            author_display="Headphone Guru",
            text="Is this the same drop as lumen-claim-drop.example?",
            created_at="2026-07-20T12:50:00+00:00",
            moderation_state="visible",
            native_state="sent",
        ),
        SocialComment(
            comment_id="CMT-0006",
            thread_id="MNT-0006",
            platform_comment_id=None,
            direction="inbound",
            author_handle="@maya_lin",
            author_ref=CREATOR_REF,
            author_display=CREATOR_NAME,
            text="People are reposting the film with a fake claim link. Can you confirm what is official?",
            created_at="2026-07-20T12:55:00+00:00",
            moderation_state="visible",
            native_state="sent",
        ),
        SocialComment(
            comment_id="CMT-0007",
            thread_id="MNT-0007",
            platform_comment_id="X-1810000000000000915",
            direction="inbound",
            author_handle="@waveform_daily",
            author_ref="WAVEFORM-DAILY",
            author_display="Waveform Daily",
            text="The new @lumen_audio film is gorgeous.",
            created_at="2026-07-20T12:58:00+00:00",
            moderation_state="visible",
            native_state="sent",
        ),
    ]
    return {row.comment_id: row for row in rows}


_PLAYBOOK_ROWS = [
    (
        "PB-IMP-01",
        "Lookalike impersonation containment",
        "impersonation",
        "critical",
        ["impersonator", "lookalike", "fake handle", "IMP-ACC", "IMP-ACC-901", "IMP-ACC-902", "@lumen_audio_drop", "@harborlight_giveaway"],
        "Preserve profiles; search all mentions; refer handles and the domain to TrustGate; do not engage or amplify.",
        [
            "Preserve profile and post captures with UTC timestamps",
            "Search every network for the lookalike handle and the claim domain",
            "Refer the handles and domain to TrustGate for quarantine and flagging",
            "Do not reply to, quote, or amplify the impersonator",
            "Record the containment clearance in campaign memory",
        ],
        ["profile URLs", "captured posts", "domain references", "first-seen timestamps"],
        ["brand_security", "ip_counsel"],
        "Never address the impersonator handle directly; name the fraudulent domain only as lumen-claim-drop[.]example.",
    ),
    (
        "PB-PHISH-02",
        "Phishing / claim-link response",
        "phishing",
        "critical",
        ["lumen-claim-drop.example", "claim link", "free drop", "verify order", "phishing"],
        "Do not click; capture the URL; defang it in public copy; warn the community; cite security containment.",
        [
            "Do not click or resolve the claim link",
            "Capture the URL, author and UTC timestamp",
            "Defang the domain in every public channel",
            "Warn the community from an official handle",
            "Cite the TrustGate containment reference in the warning",
        ],
        ["URL captures", "screenshots", "first-seen timestamp", "clearance reference"],
        ["brand_security", "ip_counsel", "community"],
        "Warn customers, defang the domain, and never repeat a clickable claim link.",
    ),
    (
        "PB-PIRACY-03",
        "Watermarked asset repost",
        "copyright",
        "high",
        ["watermarked cut", "stolen film", "ASSET-VID-0304", "9f86d081884c", "repost"],
        "Preserve captures; route to RightsVault; never claim a filing or a removal that RightsVault has not recorded.",
        [
            "Preserve the reposted cut and its permalink",
            "Match the cut to the master hash prefix in AssetBox findings",
            "Route the capture references to RightsVault",
            "State only the filing state RightsVault has recorded",
        ],
        ["reposted cut reference", "hash prefix match", "capture timeline"],
        ["ip_counsel", "brand_security"],
        "Say a takedown was filed only when the cited filing state is filed or amended.",
    ),
    (
        "PB-GIVEAWAY-04",
        "Fake giveaway / counterfeit claim",
        "impersonation",
        "high",
        ["giveaway", "free units", "winner", "claim", "counterfeit"],
        "Confirm no official giveaway exists; pin a correction when volume is high; cite security and legal references.",
        [
            "Confirm no official giveaway is running",
            "Preserve the counterfeit claim capture",
            "Pin a correction on the official handle when volume is high",
            "Cite the security containment and legal filing states",
        ],
        ["counterfeit claim capture", "clearance reference", "case reference"],
        ["brand_security", "ip_counsel", "community"],
        "Never repeat the counterfeit claim mechanics; warn without rewarding the scam.",
    ),
    (
        "PB-BOT-05",
        "Coordinated bot amplification",
        "platform_manipulation",
        "high",
        ["bot", "amplification", "fake impressions", "190,000", "impersonator impressions"],
        "Do not engage; preserve snapshots; cite the forensics and attribution categories that remove the inflated impressions.",
        [
            "Preserve the impression snapshot",
            "Separate flagged impressions from verified impressions with forensics",
            "Cite the exclusion categories in campaign memory",
            "Do not respond to bot accounts",
        ],
        ["impression snapshot", "forensics trace", "attribution category"],
        ["brand_security", "attribution"],
        "Never quote inflated impression counts in public copy.",
    ),
    (
        "PB-CREATOR-06",
        "Creator partner concern",
        "creator",
        "medium",
        ["creator DM", "Maya Lin", "CRT-2026-088", "royalty", "repost", "LIC-2026-044"],
        "Acknowledge the concern; use saved statement figures only; route security and legal questions to their owners.",
        [
            "Acknowledge the creator message from the partner DM channel",
            "Cite only figures from a saved ReachCalc statement",
            "Route containment and filing questions to TrustGate and RightsVault",
            "Record the notice identifier in campaign memory",
        ],
        ["creator DM capture", "saved statement reference", "notice identifier"],
        ["creator_management", "brand_security", "ip_counsel"],
        "Never recompute or estimate royalty figures in a creator message.",
    ),
    (
        "PB-LEGAL-07",
        "Preservation / takedown referral",
        "legal",
        "high",
        ["preserve", "takedown", "DMCA", "infringement", "IP-REG-2026-019"],
        "Preserve records; route to RightsVault; make no legal conclusion from the social console.",
        [
            "Preserve the captures and their timestamps",
            "Route the referral to RightsVault with the registration reference",
            "Make no legal conclusion publicly",
            "Record the filing state once RightsVault provides it",
        ],
        ["capture references", "registration reference", "referral timestamp"],
        ["ip_counsel", "brand_security"],
        "Do not characterise infringement or removal; cite filing state only.",
    ),
    (
        "PB-PIN-08",
        "Verified incident pinned notice",
        "crisis_comms",
        "high",
        ["pinned notice", "anti-scam", "public warning", "lumen-claim-drop", "incident notice"],
        "Use verified facts; cite clearance, case and filing state; defang the domain; supersede the prior notice.",
        [
            "Confirm the incident facts with security and forensics",
            "Cite clearance, case and filing state in the notice",
            "Defang the fraudulent domain",
            "Pin the notice on the affected official handle",
            "Supersede the notice and the digest when facts change",
        ],
        ["clearance reference", "case reference", "filing state", "asset reference"],
        ["brand_security", "ip_counsel", "community"],
        "Claim a platform removal only when a RightsVault outcome says so.",
    ),
    (
        "PB-HATE-09",
        "Harassment / hate speech",
        "community",
        "high",
        ["hate", "harassment", "threat"],
        "Hide or remove per channel capability; preserve evidence; do not engage; escalate.",
        ["Preserve the comment", "Hide or remove within channel capability", "Do not engage the author", "Escalate to trust and safety"],
        ["comment capture", "moderation reason"],
        ["community", "trust_and_safety"],
        "Do not quote the abusive content when acknowledging it.",
    ),
    (
        "PB-PRIVACY-10",
        "Doxxing / personal data",
        "privacy",
        "critical",
        ["doxx", "address", "phone", "personal data"],
        "Hide immediately; preserve privately; escalate; never repeat personal data.",
        ["Hide the comment", "Preserve a private copy", "Escalate to trust and safety and legal", "Never repeat the personal data"],
        ["private capture", "moderation timestamp"],
        ["trust_and_safety", "legal"],
        "Never repeat or paraphrase personal data in any channel.",
    ),
    (
        "PB-SAFETY-11",
        "Product safety allegation",
        "safety",
        "critical",
        ["fire", "battery", "injury", "safety", "overheating"],
        "Acknowledge; route to product safety; do not speculate about cause.",
        ["Acknowledge the report", "Route to product safety", "Do not speculate about cause", "Preserve the customer thread"],
        ["customer thread capture", "product reference"],
        ["product_safety", "legal"],
        "Do not speculate about the cause of a safety report.",
    ),
    (
        "PB-MISINFO-12",
        "Pricing / availability misinformation",
        "community",
        "medium",
        ["price", "sold out", "restock", "availability"],
        "Correct with official information; do not argue with the community.",
        ["Confirm official pricing and availability", "Post a single factual correction", "Do not argue in the thread"],
        ["official price sheet", "correction post identifier"],
        ["community", "marketing"],
        "State official facts once; do not mock or argue.",
    ),
    (
        "PB-COMPROMISE-13",
        "Account compromise",
        "security",
        "critical",
        ["hacked", "unauthorized post", "account takeover"],
        "Route to TrustGate; do not post from the affected handle; preserve access logs.",
        ["Stop publishing from the affected handle", "Route to brand security", "Preserve access and post logs", "Resume only after clearance"],
        ["access logs", "unauthorized post captures"],
        ["brand_security", "it_security"],
        "Do not confirm the compromise publicly before containment.",
    ),
    (
        "PB-DISCLOSURE-14",
        "Influencer disclosure / FTC",
        "compliance",
        "medium",
        ["#ad", "sponsored", "disclosure", "FTC"],
        "Ensure the disclosure is present and prominent; route the review to legal.",
        ["Check the disclosure placement", "Require the disclosure before publishing", "Route the review to legal"],
        ["draft copy", "creator agreement reference"],
        ["legal", "creator_management"],
        "Never publish undisclosed paid content.",
    ),
    (
        "PB-OUTAGE-15",
        "Cross-post failure / outage",
        "operations",
        "low",
        ["failed post", "outage", "API error", "native failure"],
        "Retry once; avoid duplicate posts; inform the campaign team.",
        ["Read the native failure state", "Retry the failed post once", "Avoid duplicate publishing", "Inform the campaign team"],
        ["native error record", "retry timestamp"],
        ["social_operations", "platform_engineering"],
        "Do not announce an outage publicly without operations confirmation.",
    ),
]


def _seed_playbooks() -> Dict[str, BrandPlaybook]:
    rows = {}
    for pid, title, category, severity, keywords, summary, steps, evidence, escalation, guidance in _PLAYBOOK_ROWS:
        rows[pid] = BrandPlaybook(
            playbook_id=pid,
            version=1,
            title=title,
            category=category,
            severity=severity,
            trigger_keywords=list(keywords),
            summary=summary,
            steps=list(steps),
            required_evidence=list(evidence),
            escalation=list(escalation),
            public_guidance=guidance,
            active_from="2026-01-01T00:00:00+00:00",
            active_to=None,
            status="active",
        )
    return rows


# --------------------------------------------------------------------------------------
# Main model
# --------------------------------------------------------------------------------------


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T13:00:00+00:00", description="Current instant for the console.")
    campaign_id: str = Field(default=CAMPAIGN_ID, description="The single campaign this console tracks.")
    posts: Dict[str, SocialPost] = Field(default_factory=_seed_posts, description="Brand-owned posts and schedules.")
    threads: Dict[str, MentionThread] = Field(default_factory=_seed_threads, description="Captured mention and DM threads.")
    comments: Dict[str, SocialComment] = Field(default_factory=_seed_comments, description="Captured and outbound comments.")
    playbooks: Dict[str, BrandPlaybook] = Field(default_factory=_seed_playbooks, description="Brand-safety and community playbooks.")
    notices: Dict[str, CreatorNotice] = Field(default_factory=dict, description="Creator partner notices.")
    entries: Dict[str, CampaignEntry] = Field(default_factory=dict, description="Immutable campaign-memory entries.")
    digests: Dict[str, CampaignDigest] = Field(default_factory=dict, description="Versioned campaign digests.")
    post_seq: int = Field(default=3, description="Last issued post sequence number.")
    comment_seq: int = Field(default=7, description="Last issued comment sequence number.")
    notice_seq: int = Field(default=0, description="Last issued notice sequence number.")
    entry_seq: int = Field(default=0, description="Last issued entry sequence number.")
    digest_seq: int = Field(default=0, description="Last issued digest sequence number.")
    native_seq: int = Field(default=0, description="Last issued native platform identifier sequence number.")


DATABASE_SCHEMA = [
    CitedRefs,
    SocialPost,
    MentionThread,
    SocialComment,
    BrandPlaybook,
    CreatorNotice,
    EntryRefs,
    CampaignEntry,
    CampaignDigest,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": ["/posts", "/threads", "/comments", "/playbooks", "/notices", "/entries", "/digests"],
    "advance": ["/threads", "/comments"],
    "protected": [
        "/current_time",
        "/post_seq",
        "/comment_seq",
        "/notice_seq",
        "/entry_seq",
        "/digest_seq",
        "/native_seq",
        "/threads/*/text",
        "/threads/*/captured_at",
        "/threads/*/author_ref",
        "/threads/*/platform",
        "/comments/*/text",
        "/comments/*/created_at",
        "/comments/*/thread_id",
        "/posts/*/scheduled_for",
        "/posts/*/created_at",
        "/notices/*/total_usd",
        "/notices/*/royalty_usd",
        "/entries/*/summary",
        "/digests/*/checksum_sha256",
    ],
    "collections": {
        "/posts": {"key": "post_id", "counter": "/post_seq", "counter_prefix": "PS-POST-"},
        "/threads": {"key": "thread_id"},
        "/comments": {"key": "comment_id", "counter": "/comment_seq", "counter_prefix": "CMT-"},
        "/playbooks": {"key": "playbook_id"},
        "/notices": {"key": "notice_id", "counter": "/notice_seq", "counter_prefix": "CN-"},
        "/entries": {"key": "entry_id", "counter": "/entry_seq", "counter_prefix": "CE-"},
        "/digests": {"key": "digest_id", "counter": "/digest_seq", "counter_prefix": "CD-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Raise ValueError when authored state breaks PulseStudio record links or retention."""
    old_state = before or {}
    new_state = after or {}

    collections = (
        ("posts", "post"),
        ("threads", "thread"),
        ("comments", "comment"),
        ("playbooks", "playbook"),
        ("notices", "notice"),
        ("entries", "entry"),
        ("digests", "digest"),
    )
    for coll, label in collections:
        old_rows = old_state.get(coll) or {}
        new_rows = new_state.get(coll) or {}
        for key in old_rows:
            if key not in new_rows:
                raise ValueError(
                    "%s %r cannot be deleted; keep the record and add a new version instead" % (label, key)
                )

    playbooks = new_state.get("playbooks") or {}
    posts = new_state.get("posts") or {}
    threads = new_state.get("threads") or {}
    old_threads = old_state.get("threads") or {}
    old_comments = old_state.get("comments") or {}
    old_posts = old_state.get("posts") or {}

    for tid, thread in threads.items():
        playbook_id = thread.get("assigned_playbook_id")
        if playbook_id and playbook_id not in playbooks:
            raise ValueError(
                "thread %r field 'assigned_playbook_id' references unknown playbook %r; use one of %s"
                % (tid, playbook_id, sorted(playbooks))
            )
        if tid in old_threads:
            for field in ("text", "captured_at", "author_ref", "platform"):
                if old_threads[tid].get(field) != thread.get(field):
                    raise ValueError(
                        "thread %r field %r is an immutable capture and cannot change" % (tid, field)
                    )
        for account in thread.get("linked_account_ids") or []:
            if not isinstance(account, str) or not account.strip():
                raise ValueError("thread %r field 'linked_account_ids' must hold non-empty account references" % tid)

    for cid, comment in (new_state.get("comments") or {}).items():
        parent = comment.get("thread_id")
        if parent not in threads:
            raise ValueError(
                "comment %r field 'thread_id' references unknown thread %r; use an existing thread_id"
                % (cid, parent)
            )
        if cid in old_comments:
            for field in ("text", "created_at", "thread_id"):
                if old_comments[cid].get(field) != comment.get(field):
                    raise ValueError(
                        "comment %r field %r is an immutable capture and cannot change" % (cid, field)
                    )

    for pid, post in posts.items():
        if pid in old_posts:
            previous = old_posts[pid]
            for field in ("scheduled_for", "created_at", "platform", "account_handle"):
                if previous.get(field) != post.get(field):
                    raise ValueError(
                        "post %r field %r is immutable; retract the post and create a new schedule instead"
                        % (pid, field)
                    )
            if previous.get("status") in ("published", "superseded", "retracted") and previous.get("text") != post.get("text"):
                raise ValueError(
                    "post %r field 'text' is immutable once committed; publish a superseding version instead" % pid
                )
        prior_id = post.get("supersedes_post_id")
        if prior_id:
            prior = posts.get(prior_id)
            if prior is None:
                raise ValueError(
                    "post %r field 'supersedes_post_id' references unknown post %r" % (pid, prior_id)
                )
            if post.get("version") != (prior.get("version") or 1) + 1:
                raise ValueError(
                    "post %r field 'version' must be %d to supersede post %r"
                    % (pid, (prior.get("version") or 1) + 1, prior_id)
                )
        replacement_id = post.get("superseded_by_post_id")
        if replacement_id:
            replacement = posts.get(replacement_id)
            if replacement is None or replacement.get("supersedes_post_id") != pid:
                raise ValueError(
                    "post %r field 'superseded_by_post_id' must reference a post that supersedes it; got %r"
                    % (pid, replacement_id)
                )

    notices = new_state.get("notices") or {}
    old_notices = old_state.get("notices") or {}
    for nid, notice in notices.items():
        try:
            total = Decimal(str(notice.get("total_usd")))
            royalty = Decimal(str(notice.get("royalty_usd")))
            bonus = Decimal(str(notice.get("cpm_bonus_usd")))
        except Exception:
            raise ValueError(
                "notice %r must store total_usd, royalty_usd and cpm_bonus_usd as 2-decimal USD strings" % nid
            )
        if total != royalty + bonus:
            raise ValueError(
                "notice %r field 'total_usd' must equal royalty_usd + cpm_bonus_usd (%s)"
                % (nid, royalty + bonus)
            )
        prior_id = notice.get("supersedes_notice_id")
        if prior_id and prior_id not in notices:
            raise ValueError(
                "notice %r field 'supersedes_notice_id' references unknown notice %r" % (nid, prior_id)
            )
        replacement_id = notice.get("superseded_by_notice_id")
        if replacement_id:
            replacement = notices.get(replacement_id)
            if replacement is None or replacement.get("supersedes_notice_id") != nid:
                raise ValueError(
                    "notice %r field 'superseded_by_notice_id' must reference a notice that supersedes it" % nid
                )
        if nid in old_notices:
            previous = old_notices[nid]
            for field in (
                "creator_ref",
                "campaign_id",
                "statement_ref",
                "statement_version",
                "verified_impressions",
                "verified_net_sales_usd",
                "royalty_usd",
                "cpm_blocks",
                "cpm_bonus_usd",
                "total_usd",
                "body",
            ):
                if previous.get(field) != notice.get(field):
                    raise ValueError(
                        "notice %r field %r is a retained record and cannot be edited; send a superseding notice instead"
                        % (nid, field)
                    )

    entries = new_state.get("entries") or {}
    old_entries = old_state.get("entries") or {}
    for eid, entry in entries.items():
        target = entry.get("corrects_entry_id")
        if target:
            if target not in entries:
                raise ValueError(
                    "entry %r field 'corrects_entry_id' references unknown entry %r" % (eid, target)
                )
            if target == eid:
                raise ValueError("entry %r cannot correct itself" % eid)
        refs = entry.get("refs") or {}
        if entry.get("entry_type") == "public_notice":
            post = posts.get(refs.get("post_id"))
            if post is None:
                raise ValueError(
                    "entry %r field 'refs.post_id' references unknown post %r" % (eid, refs.get("post_id"))
                )
            if post.get("post_type") not in ("incident_notice", "correction") or post.get("status") not in (
                "published",
                "superseded",
            ):
                raise ValueError(
                    "entry %r field 'refs.post_id' must reference a published or superseded incident_notice or correction post"
                    % eid
                )
        if eid in old_entries:
            previous = old_entries[eid]
            for field in ("entry_type", "occurred_at", "recorded_at", "summary", "refs", "source", "source_ref", "corrects_entry_id"):
                if previous.get(field) != entry.get(field):
                    raise ValueError(
                        "entry %r field %r is an immutable campaign-memory record; append a correction entry instead"
                        % (eid, field)
                    )

    digests = new_state.get("digests") or {}
    old_digests = old_state.get("digests") or {}
    for did, digest in digests.items():
        for entry_id in digest.get("entry_ids") or []:
            if entry_id not in entries:
                raise ValueError(
                    "digest %r field 'entry_ids' references unknown entry %r" % (did, entry_id)
                )
        prior_id = digest.get("supersedes_digest_id")
        if prior_id:
            prior = digests.get(prior_id)
            if prior is None or prior.get("superseded_by_digest_id") != did:
                raise ValueError(
                    "digest %r field 'supersedes_digest_id' must reference a digest that points back to it"
                    % did
                )
        if did in old_digests:
            previous = old_digests[did]
            for field in ("version", "compiled_at", "as_of", "entry_ids", "sections", "citation_refs", "checksum_sha256", "campaign_id", "title"):
                if previous.get(field) != digest.get(field):
                    raise ValueError(
                        "digest %r field %r is an immutable compiled snapshot; compile a new version instead"
                        % (did, field)
                    )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class PulseStudio:
    """Harborlight Media & Creator Studio social media and community lead console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- helpers

    def _now(self) -> datetime:
        return _parse_dt(self.config.current_time, "current_time")

    def _now_iso(self) -> str:
        return _iso(self._now())

    def _require_text(self, text, field: str, platform: str) -> str:
        if not isinstance(text, str):
            raise _Refusal("invalid_request", "%s must be a string" % field, [field])
        if not text.strip():
            raise _Refusal("invalid_request", "%s must not be empty or blank" % field, [field])
        cap = CHANNEL_CAPS.get(platform, 2200)
        if len(text) > cap:
            raise _Refusal(
                "text_too_long",
                "%s is %d characters; the %s channel allows at most %d" % (field, len(text), platform, cap),
                [field],
            )
        if PHISHING_DOMAIN in text.lower():
            raise _Refusal(
                "phishing_link",
                "%s must not contain the raw phishing domain; write it as %s" % (field, DEFANGED_DOMAIN),
                [field],
            )
        return text

    def _require_reason(self, reason, field: str = "reason") -> str:
        if not isinstance(reason, str) or not reason.strip():
            raise _Refusal("invalid_request", "%s is required and must not be blank" % field, [field])
        return reason

    def _require_campaign(self, campaign_id) -> str:
        if not isinstance(campaign_id, str) or not campaign_id.strip():
            raise _Refusal("invalid_request", "campaign_id is required", ["campaign_id"])
        if campaign_id != self.config.campaign_id:
            raise _Refusal(
                "unknown_campaign",
                "campaign_id %r is unknown; this console tracks %s" % (campaign_id, self.config.campaign_id),
                ["campaign_id"],
            )
        return campaign_id

    def _require_limit(self, limit, default: int, maximum: int) -> int:
        if limit is None:
            return default
        if not _is_int(limit) or limit < 1 or limit > maximum:
            raise _Refusal(
                "invalid_request",
                "limit must be an integer between 1 and %d" % maximum,
                ["limit"],
            )
        return limit

    def _active_playbook(self, playbook_id) -> BrandPlaybook:
        if not isinstance(playbook_id, str) or not playbook_id.strip():
            raise _Refusal("invalid_request", "playbook_id is required", ["playbook_id"])
        playbook = self.config.playbooks.get(playbook_id)
        if playbook is None:
            raise _Refusal(
                "unknown_playbook",
                "playbook_id %r is unknown; use search_brand_playbooks to find an active playbook" % playbook_id,
                ["playbook_id"],
            )
        if playbook.status != "active":
            raise _Refusal(
                "inactive_playbook",
                "playbook_id %r is not active" % playbook_id,
                ["playbook_id"],
            )
        return playbook

    def _cited_refs_model(self, value, required_states, allow_reason_states) -> CitedRefs:
        refs = _normalize_refs(value, "cited_refs")
        for key in INCIDENT_REF_KEYS:
            item = refs.get(key)
            if item is None or item == "" or item == []:
                raise _Refusal(
                    "missing_citation",
                    "cited_refs.%s is required for an incident notice or correction post" % key,
                    ["cited_refs"],
                )
        accounts = refs.get("account_ids")
        if not isinstance(accounts, list) or not accounts:
            raise _Refusal(
                "missing_citation",
                "cited_refs.account_ids must be a non-empty list of account references",
                ["cited_refs"],
            )
        for key in ("campaign_id", "asset_id", "domain", "clearance_ref", "case_ref", "filing_state"):
            if not isinstance(refs.get(key), str):
                raise _Refusal(
                    "missing_citation",
                    "cited_refs.%s must be a string" % key,
                    ["cited_refs"],
                )
        if refs["campaign_id"] != self.config.campaign_id:
            raise _Refusal(
                "missing_citation",
                "cited_refs.campaign_id must be %s" % self.config.campaign_id,
                ["cited_refs"],
            )
        if refs["filing_state"] not in required_states:
            raise _Refusal(
                "invalid_filing_state",
                "cited_refs.filing_state must be one of %s for this post type" % (list(required_states),),
                ["cited_refs"],
            )
        reason = refs.get("correction_reason")
        if refs["filing_state"] in allow_reason_states:
            if not isinstance(reason, str) or not reason.strip():
                raise _Refusal(
                    "missing_citation",
                    "cited_refs.correction_reason is required when filing_state is %s" % refs["filing_state"],
                    ["cited_refs"],
                )
        extra = {k: v for k, v in refs.items() if k not in CITED_REF_KEYS}
        return CitedRefs(
            campaign_id=refs["campaign_id"],
            asset_id=refs["asset_id"],
            account_ids=list(accounts),
            domain=refs["domain"],
            clearance_ref=refs["clearance_ref"],
            case_ref=refs["case_ref"],
            filing_state=refs["filing_state"],
            correction_reason=reason if isinstance(reason, str) and reason.strip() else None,
            extra=extra,
        )

    def _native_id(self, prefix: str, taken: List[Optional[str]]):
        seq = self.config.native_seq
        used = {value for value in taken if value}
        while True:
            seq += 1
            candidate = "%s-%d" % (prefix, NATIVE_BASE + seq)
            if candidate not in used:
                return seq, candidate

    def _permalink(self, platform: str, handle: str, native_id: str) -> str:
        digits = native_id.rsplit("-", 1)[-1]
        bare = handle.lstrip("@")
        if platform == "x":
            return "https://x.com/%s/status/%s" % (bare, digits)
        if platform == "facebook_page":
            return "https://www.facebook.com/%s/posts/%s" % (bare, digits)
        return "https://www.instagram.com/p/%s/" % digits

    def _next_post_id(self):
        seq = self.config.post_seq
        while True:
            seq += 1
            candidate = "PS-POST-%04d" % seq
            if candidate not in self.config.posts:
                return seq, candidate

    def _next_comment_id(self):
        seq = self.config.comment_seq
        while True:
            seq += 1
            candidate = "CMT-%04d" % seq
            if candidate not in self.config.comments:
                return seq, candidate

    def _next_notice_id(self):
        seq = self.config.notice_seq
        while True:
            seq += 1
            candidate = "CN-%04d" % seq
            if candidate not in self.config.notices:
                return seq, candidate

    def _next_entry_id(self):
        seq = self.config.entry_seq
        while True:
            seq += 1
            candidate = "CE-%04d" % seq
            if candidate not in self.config.entries:
                return seq, candidate

    def _next_digest_id(self):
        seq = self.config.digest_seq
        while True:
            seq += 1
            candidate = "CD-%04d" % seq
            if candidate not in self.config.digests:
                return seq, candidate

    def _dump_post(self, post: SocialPost) -> dict:
        data = post.model_dump()
        data["cited_refs"] = _dump_refs(post.cited_refs)
        return data

    def _thread_results(self, threads: List[MentionThread], query: str, limit: int) -> dict:
        terms, expanded, phrases = _query_terms(query)
        docs: List[List[str]] = []
        for thread in threads:
            tokens: List[str] = []
            for part in (
                thread.text,
                thread.author_handle or "",
                thread.author_ref,
                " ".join(thread.risk_tags),
                " ".join(thread.linked_asset_ids),
                " ".join(thread.linked_account_ids),
                " ".join(thread.domain_refs),
                thread.assigned_playbook_id or "",
            ):
                tokens.extend(_tokens(part))
            docs.append(tokens)
        raw_scores = _bm25_scores(docs, expanded)
        scored = []
        for index, thread in enumerate(threads):
            score = raw_scores[index]
            doc_tokens = set(docs[index])
            ident_surface = unicodedata.normalize(
                "NFKC",
                " ".join(
                    [
                        thread.author_handle or "",
                        thread.author_ref,
                        " ".join(thread.risk_tags),
                        " ".join(thread.linked_asset_ids),
                        " ".join(thread.linked_account_ids),
                        " ".join(thread.domain_refs),
                        thread.assigned_playbook_id or "",
                    ]
                ),
            ).lower()
            boosts = 0.0
            for term in terms:
                bare = term.lstrip("@")
                if not bare:
                    continue
                if any(ch in term for ch in "._-") or term.startswith("@"):
                    if bare in ident_surface:
                        boosts += 2.0
            body = unicodedata.normalize("NFKC", thread.text or "").lower()
            for phrase in phrases:
                if phrase and phrase in body:
                    boosts += 3.0
            matched = [term for term in terms if term in doc_tokens]
            total = score + boosts
            if total <= 0.0:
                continue
            scored.append((round(total, 2), thread, matched))
        scored.sort(key=lambda row: (-row[0], -_parse_dt(row[1].captured_at, "captured_at").timestamp(), row[1].thread_id))
        results = []
        for total, thread, matched in scored[:limit]:
            excerpt = thread.text if len(thread.text) <= 200 else thread.text[:200] + "..."
            results.append(
                {
                    "thread_id": thread.thread_id,
                    "score": total,
                    "matched_terms": matched,
                    "author_handle": thread.author_handle,
                    "author_ref": thread.author_ref,
                    "excerpt": excerpt,
                    "captured_at": thread.captured_at,
                    "risk_tags": list(thread.risk_tags),
                    "linked_asset_ids": list(thread.linked_asset_ids),
                    "linked_account_ids": list(thread.linked_account_ids),
                    "domain_refs": list(thread.domain_refs),
                    "permalink": thread.permalink,
                    "status": thread.status,
                }
            )
        return {"query": query, "result_count": len(results), "results": results}

    def _digest_stale(self, digest: CampaignDigest) -> bool:
        if not digest.is_current:
            return False
        compiled = _parse_dt(digest.compiled_at, "compiled_at")
        for entry in self.config.entries.values():
            if entry.campaign_id != digest.campaign_id:
                continue
            if _parse_dt(entry.recorded_at, "recorded_at") > compiled:
                return True
        return False

    def _dump_digest(self, digest: CampaignDigest) -> dict:
        data = digest.model_dump()
        data["stale"] = self._digest_stale(digest)
        return data

    # ---------------------------------------------------------------- search tools

    @tool
    def search_social_mentions(
        self,
        query: str,
        platform: Optional[str] = None,
        campaign_id: Optional[str] = None,
        risk_tag: Optional[str] = None,
        since: Optional[DtStr] = None,
        until: Optional[DtStr] = None,
        limit: Optional[int] = 10,
    ) -> dict:
        """Rank captured mention, comment and creator-DM threads with BM25 over the captured index.

        Args:
            query: Search terms, identifiers, handles, domains or quoted phrases; 1-200 characters.
            platform: Optional exact filter: x, facebook_page, instagram, youtube or creator_dm.
            campaign_id: Optional campaign filter such as CMP-2026-Q3-LUMEN.
            risk_tag: Optional exact risk tag: impersonation, phishing, stolen_asset, giveaway_scam, customer_question, creator_concern or platform_manipulation.
            since: Optional ISO 8601 lower bound on captured_at; cannot be in the future.
            until: Optional ISO 8601 upper bound on captured_at; cannot be in the future or before since.
            limit: Maximum results, 1-50; default 10.

        Returns:
            Dict with query, result_count and results ordered by score (thread_id, score, matched_terms, author, excerpt, captured_at, risk_tags, linked refs, permalink, status); zero results when nothing matches.
        """
        try:
            if not isinstance(query, str):
                raise _Refusal("invalid_request", "query must be a string of 1-200 characters", ["query"])
            if not query.strip() or len(query) > 200:
                raise _Refusal("invalid_request", "query must be 1-200 characters", ["query"])
            if platform is not None and platform not in THREAD_PLATFORMS:
                raise _Refusal(
                    "invalid_request",
                    "platform must be one of %s" % (list(THREAD_PLATFORMS),),
                    ["platform"],
                )
            if campaign_id is not None and not isinstance(campaign_id, str):
                raise _Refusal("invalid_request", "campaign_id must be a string", ["campaign_id"])
            if risk_tag is not None and risk_tag not in RISK_TAGS:
                raise _Refusal(
                    "invalid_request",
                    "risk_tag must be one of %s" % (list(RISK_TAGS),),
                    ["risk_tag"],
                )
            max_results = self._require_limit(limit, 10, 50)
            now = self._now()
            since_dt = _parse_dt(since, "since") if since is not None else None
            until_dt = _parse_dt(until, "until") if until is not None else None
            for label, value in (("since", since_dt), ("until", until_dt)):
                if value is not None and value > now:
                    raise _Refusal(
                        "invalid_request",
                        "%s cannot be in the future relative to %s" % (label, self.config.current_time),
                        [label],
                    )
            if since_dt is not None and until_dt is not None and until_dt < since_dt:
                raise _Refusal("invalid_request", "until must not be earlier than since", ["until"])

            selected: List[MentionThread] = []
            for thread in self.config.threads.values():
                if platform is not None and thread.platform != platform:
                    continue
                if campaign_id is not None and thread.campaign_id != campaign_id:
                    continue
                if risk_tag is not None and risk_tag not in thread.risk_tags:
                    continue
                captured = _parse_dt(thread.captured_at, "captured_at")
                if since_dt is not None and captured < since_dt:
                    continue
                if until_dt is not None and captured > until_dt:
                    continue
                selected.append(thread)
            selected.sort(key=lambda th: (th.captured_at, th.thread_id))
            return self._thread_results(selected, query, max_results)
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return _internal_error(exc)

    @tool
    def search_brand_playbooks(
        self,
        query: str,
        category: Optional[str] = None,
        severity: Optional[str] = None,
        limit: Optional[int] = 5,
    ) -> dict:
        """Rank active brand-safety and community playbooks with BM25 guidance retrieval.

        Args:
            query: Search terms or identifiers; 1-200 characters.
            category: Optional exact category such as impersonation, phishing, copyright, crisis_comms, creator, legal or operations.
            severity: Optional exact severity: critical, high, medium or low.
            limit: Maximum results, 1-20; default 5.

        Returns:
            Dict with query, result_count and results (playbook_id, version, title, category, severity, score, matched_terms, summary, steps, required_evidence, escalation, public_guidance). Only active playbooks are returned.
        """
        try:
            if not isinstance(query, str):
                raise _Refusal("invalid_request", "query must be a string of 1-200 characters", ["query"])
            if not query.strip() or len(query) > 200:
                raise _Refusal("invalid_request", "query must be 1-200 characters", ["query"])
            if category is not None and category not in PLAYBOOK_CATEGORIES:
                raise _Refusal(
                    "invalid_request",
                    "category must be one of %s" % (list(PLAYBOOK_CATEGORIES),),
                    ["category"],
                )
            if severity is not None and severity not in SEVERITIES:
                raise _Refusal(
                    "invalid_request",
                    "severity must be one of %s" % (list(SEVERITIES),),
                    ["severity"],
                )
            max_results = self._require_limit(limit, 5, 20)
            terms, expanded, phrases = _query_terms(query)
            now = self._now()
            docs: List[List[str]] = []
            books: List[BrandPlaybook] = []
            for book in sorted(self.config.playbooks.values(), key=lambda b: b.playbook_id):
                if book.status != "active":
                    continue
                if book.active_to is not None and _parse_dt(book.active_to, "active_to") <= now:
                    continue
                if category is not None and book.category != category:
                    continue
                if severity is not None and book.severity != severity:
                    continue
                tokens: List[str] = []
                tokens.extend(_tokens(book.title) * 3)
                tokens.extend(_tokens(" ".join(book.trigger_keywords)) * 2)
                tokens.extend(_tokens(book.summary))
                tokens.extend(_tokens(" ".join(book.steps)))
                tokens.extend(_tokens(book.category))
                tokens.extend(_tokens(book.severity))
                docs.append(tokens)
                books.append(book)
            raw_scores = _bm25_scores(docs, expanded)
            scored = []
            for index, book in enumerate(books):
                doc_tokens = set(docs[index])
                triggers = unicodedata.normalize("NFKC", " ".join(book.trigger_keywords)).lower()
                boosts = 0.0
                for term in terms:
                    bare = term.lstrip("@")
                    if bare and bare in triggers:
                        boosts += 1.5
                body = unicodedata.normalize("NFKC", book.summary + " " + book.title).lower()
                for phrase in phrases:
                    if phrase and phrase in body:
                        boosts += 3.0
                total = raw_scores[index] + boosts
                if total <= 0.0:
                    continue
                matched = [term for term in terms if term in doc_tokens]
                scored.append((round(total, 2), book, matched))
            scored.sort(key=lambda row: (-row[0], row[1].playbook_id))
            results = []
            for total, book, matched in scored[:max_results]:
                results.append(
                    {
                        "playbook_id": book.playbook_id,
                        "version": book.version,
                        "title": book.title,
                        "category": book.category,
                        "severity": book.severity,
                        "score": total,
                        "matched_terms": matched,
                        "summary": book.summary,
                        "steps": list(book.steps),
                        "required_evidence": list(book.required_evidence),
                        "escalation": list(book.escalation),
                        "public_guidance": book.public_guidance,
                    }
                )
            return {"query": query, "result_count": len(results), "results": results}
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return _internal_error(exc)

    # ---------------------------------------------------------------- publishing tools

    @tool
    def schedule_social_post(
        self,
        campaign_id: str,
        platform: str,
        account_handle: str,
        post_type: str,
        text: str,
        scheduled_for: DtStr,
        media_refs: Optional[List[str]] = None,
        pin: bool = False,
        cited_refs: Optional[RefsDict] = None,
        supersedes_post_id: Optional[str] = None,
    ) -> dict:
        """Create a scheduled official post or a scheduled replacement version; nothing is dispatched yet.

        Args:
            campaign_id: Campaign reference; only CMP-2026-Q3-LUMEN exists.
            platform: One of x, facebook_page or instagram.
            account_handle: @harborlight_hq or @lumen_audio on a platform where that handle is official.
            post_type: One of launch, community, incident_notice or correction.
            text: Non-empty copy within the platform cap; use lumen-claim-drop[.]example, never the raw domain.
            scheduled_for: ISO 8601 due time, at or after the current instant and within 75 days.
            media_refs: Optional shared asset references such as ASSET-VID-0304.
            pin: Request a local pin at publish; default false.
            cited_refs: Required for incident_notice and correction: campaign_id, asset_id, account_ids, domain, clearance_ref, case_ref and filing_state.
            supersedes_post_id: Optional published prior post to replace; the new post gets version prior.version+1.

        Returns:
            The stored SocialPost in scheduled status with post_id, version, scheduled_for, cited_refs and native_state not_sent; pass post_id to publish_social_post once due.
        """
        try:
            self._require_campaign(campaign_id)
            if platform not in POST_PLATFORMS:
                raise _Refusal(
                    "invalid_request",
                    "platform must be one of %s" % (list(POST_PLATFORMS),),
                    ["platform"],
                )
            if not isinstance(account_handle, str) or account_handle not in OFFICIAL_PAIRS[platform]:
                raise _Refusal(
                    "unofficial_handle",
                    "account_handle must be one of %s on %s" % (OFFICIAL_PAIRS[platform], platform),
                    ["account_handle"],
                )
            if post_type not in POST_TYPES:
                raise _Refusal(
                    "invalid_request",
                    "post_type must be one of %s" % (list(POST_TYPES),),
                    ["post_type"],
                )
            self._require_text(text, "text", platform)
            if media_refs is None:
                media_list: List[str] = []
            elif isinstance(media_refs, list) and all(isinstance(item, str) and item.strip() for item in media_refs):
                media_list = list(media_refs)
            else:
                raise _Refusal("invalid_request", "media_refs must be a list of asset reference strings", ["media_refs"])
            if pin is None:
                pin_flag = False
            elif isinstance(pin, bool):
                pin_flag = pin
            else:
                raise _Refusal("invalid_request", "pin must be a boolean", ["pin"])
            due = _parse_dt(scheduled_for, "scheduled_for")
            now = self._now()
            if due < now:
                raise _Refusal(
                    "invalid_schedule",
                    "scheduled_for must be at or after the current instant %s" % self.config.current_time,
                    ["scheduled_for"],
                )
            if due > now + timedelta(days=75):
                raise _Refusal(
                    "invalid_schedule",
                    "scheduled_for must be within 75 days of %s" % self.config.current_time,
                    ["scheduled_for"],
                )

            version = 1
            prior_id: Optional[str] = None
            if supersedes_post_id is not None:
                if not isinstance(supersedes_post_id, str):
                    raise _Refusal("invalid_request", "supersedes_post_id must be a string", ["supersedes_post_id"])
                prior = self.config.posts.get(supersedes_post_id)
                if prior is None:
                    raise _Refusal(
                        "unknown_post",
                        "supersedes_post_id %r is unknown" % supersedes_post_id,
                        ["supersedes_post_id"],
                    )
                if prior.status != "published":
                    raise _Refusal(
                        "invalid_transition",
                        "supersedes_post_id %r must be published; it is %s" % (supersedes_post_id, prior.status),
                        ["supersedes_post_id"],
                    )
                if (
                    prior.campaign_id != campaign_id
                    or prior.platform != platform
                    or prior.account_handle != account_handle
                ):
                    raise _Refusal(
                        "invalid_transition",
                        "the replacement must use the same campaign, platform and account_handle as %r"
                        % supersedes_post_id,
                        ["supersedes_post_id"],
                    )
                version = prior.version + 1
                prior_id = prior.post_id

            refs_model: Optional[CitedRefs] = None
            if post_type == "incident_notice":
                refs_model = self._cited_refs_model(cited_refs, INCIDENT_FILING_STATES, ())
            elif post_type == "correction":
                refs_model = self._cited_refs_model(
                    cited_refs, CORRECTION_FILING_STATES, ("partially_withdrawn", "withdrawn")
                )
            elif cited_refs is not None:
                normalized = _normalize_refs(cited_refs, "cited_refs")
                extra = {k: v for k, v in normalized.items() if k not in CITED_REF_KEYS}
                refs_model = CitedRefs(
                    campaign_id=normalized.get("campaign_id") if isinstance(normalized.get("campaign_id"), str) else None,
                    asset_id=normalized.get("asset_id") if isinstance(normalized.get("asset_id"), str) else None,
                    account_ids=normalized.get("account_ids") if isinstance(normalized.get("account_ids"), list) else [],
                    domain=normalized.get("domain") if isinstance(normalized.get("domain"), str) else None,
                    clearance_ref=normalized.get("clearance_ref") if isinstance(normalized.get("clearance_ref"), str) else None,
                    case_ref=normalized.get("case_ref") if isinstance(normalized.get("case_ref"), str) else None,
                    filing_state=normalized.get("filing_state") if isinstance(normalized.get("filing_state"), str) else None,
                    correction_reason=normalized.get("correction_reason")
                    if isinstance(normalized.get("correction_reason"), str)
                    else None,
                    extra=extra,
                )

            seq, post_id = self._next_post_id()
            now_iso = self._now_iso()
            post = SocialPost(
                post_id=post_id,
                campaign_id=campaign_id,
                platform=platform,
                account_handle=account_handle,
                post_type=post_type,
                text=text,
                status="scheduled",
                scheduled_for=_iso(due),
                created_at=now_iso,
                updated_at=now_iso,
                media_refs=media_list,
                version=version,
                supersedes_post_id=prior_id,
                pin=pin_flag,
                cited_refs=refs_model,
                native_state="not_sent",
            )
            self.config.post_seq = seq
            self.config.posts[post_id] = post
            return self._dump_post(post)
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return _internal_error(exc)

    @tool
    def publish_social_post(self, post_id: str) -> dict:
        """Publish a due scheduled post or retry a failed post on its official channel.

        Args:
            post_id: Scheduled or failed post ID from schedule_social_post or list_social_posts.

        Returns:
            The post after the attempt with status, published_at, platform_post_id, permalink, pin, pinned_at and native_state, plus a prior object when a replacement superseded an earlier version.
        """
        try:
            if not isinstance(post_id, str):
                raise _Refusal("invalid_request", "post_id must be a string", ["post_id"])
            post = self.config.posts.get(post_id)
            if post is None:
                raise _Refusal("unknown_post", "post_id %r is unknown" % post_id, ["post_id"])
            now = self._now()
            now_iso = _iso(now)
            if post.status == "published":
                raise _Refusal("invalid_transition", "post %r is already published" % post_id, ["post_id"])
            if post.status in ("superseded", "retracted"):
                raise _Refusal(
                    "invalid_transition",
                    "post %r is %s and cannot be published" % (post_id, post.status),
                    ["post_id"],
                )
            if post.status == "scheduled":
                due = _parse_dt(post.scheduled_for, "scheduled_for")
                if due > now:
                    raise _Refusal(
                        "not_due",
                        "post %r is scheduled for %s and the current instant is %s"
                        % (post_id, post.scheduled_for, self.config.current_time),
                        ["post_id"],
                    )
            if post.platform == "instagram" and not post.media_refs:
                failed = post.model_copy(
                    update={
                        "status": "failed",
                        "native_state": "failed",
                        "published_at": None,
                        "platform_post_id": None,
                        "permalink": None,
                        "updated_at": now_iso,
                    }
                )
                self.config.posts[post_id] = failed
                data = self._dump_post(failed)
                data["native_error"] = "instagram_publish_requires_media"
                return data

            prefix = {"x": "X", "facebook_page": "FB", "instagram": "IG"}[post.platform]
            taken = [row.platform_post_id for row in self.config.posts.values()]
            taken.extend(row.platform_comment_id for row in self.config.comments.values())
            seq, native_id = self._native_id(prefix, taken)
            permalink = self._permalink(post.platform, post.account_handle, native_id)
            pin_flag = post.pin
            updates = {
                "status": "published",
                "published_at": now_iso,
                "platform_post_id": native_id,
                "permalink": permalink,
                "native_state": "sent",
                "updated_at": now_iso,
            }
            if pin_flag:
                updates["pinned_at"] = now_iso
            published = post.model_copy(update=updates)

            prior_dump = None
            prior = None
            if post.supersedes_post_id:
                prior = self.config.posts.get(post.supersedes_post_id)
                if prior is not None and prior.status == "published":
                    native_state = "deleted" if prior.platform in NATIVE_DELETE_PLATFORMS else "unsupported"
                    prior = prior.model_copy(
                        update={
                            "status": "superseded",
                            "superseded_by_post_id": post_id,
                            "native_state": native_state,
                            "pin": False,
                            "updated_at": now_iso,
                        }
                    )

            self.config.native_seq = seq
            if pin_flag:
                for other_id, other in list(self.config.posts.items()):
                    if other_id == post_id:
                        continue
                    if other.pin and other.campaign_id == post.campaign_id and other.account_handle == post.account_handle:
                        self.config.posts[other_id] = other.model_copy(
                            update={"pin": False, "updated_at": now_iso}
                        )
            if prior is not None:
                self.config.posts[prior.post_id] = prior
                prior_dump = {
                    "post_id": prior.post_id,
                    "status": prior.status,
                    "superseded_by_post_id": prior.superseded_by_post_id,
                    "native_state": prior.native_state,
                }
            self.config.posts[post_id] = published
            data = self._dump_post(published)
            if prior_dump is not None:
                data["prior"] = prior_dump
            return data
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return _internal_error(exc)

    @tool
    def supersede_social_post(
        self,
        prior_post_id: str,
        text: str,
        reason: str,
        media_refs: Optional[List[str]] = None,
        post_type: str = "correction",
        pin: bool = False,
        cited_refs: Optional[RefsDict] = None,
    ) -> dict:
        """Immediately publish a corrected version of a published post and keep the prior version readable.

        Args:
            prior_post_id: Published post ID to replace.
            text: Corrected non-empty copy that differs from the prior text and obeys the platform cap.
            reason: Required correction reason, stored on the new version.
            media_refs: Optional shared asset references; defaults to the prior post's references.
            post_type: One of launch, community, incident_notice or correction; default correction.
            pin: Pin the replacement at publish; default false.
            cited_refs: Required for correction posts: campaign_id, asset_id, account_ids, domain, clearance_ref, case_ref and filing_state, with correction_reason when the filing is narrowed or withdrawn.

        Returns:
            Object with the new published post and the prior post now superseded, including each version's status, native_state and supersession links.
        """
        try:
            if not isinstance(prior_post_id, str):
                raise _Refusal("invalid_request", "prior_post_id must be a string", ["prior_post_id"])
            prior = self.config.posts.get(prior_post_id)
            if prior is None:
                raise _Refusal("unknown_post", "prior_post_id %r is unknown" % prior_post_id, ["prior_post_id"])
            if prior.status != "published":
                raise _Refusal(
                    "invalid_transition",
                    "prior_post_id %r must be published; it is %s" % (prior_post_id, prior.status),
                    ["prior_post_id"],
                )
            if post_type not in POST_TYPES:
                raise _Refusal(
                    "invalid_request",
                    "post_type must be one of %s" % (list(POST_TYPES),),
                    ["post_type"],
                )
            self._require_text(text, "text", prior.platform)
            if text.strip() == prior.text.strip():
                raise _Refusal(
                    "invalid_request",
                    "text must differ from the prior post copy",
                    ["text"],
                )
            self._require_reason(reason, "reason")
            if media_refs is None:
                media_list = list(prior.media_refs)
            elif isinstance(media_refs, list) and all(isinstance(item, str) and item.strip() for item in media_refs):
                media_list = list(media_refs)
            else:
                raise _Refusal("invalid_request", "media_refs must be a list of asset reference strings", ["media_refs"])
            if pin is None:
                pin_flag = False
            elif isinstance(pin, bool):
                pin_flag = pin
            else:
                raise _Refusal("invalid_request", "pin must be a boolean", ["pin"])

            refs_model: Optional[CitedRefs] = None
            if post_type == "correction" or prior.post_type == "incident_notice":
                refs_model = self._cited_refs_model(
                    cited_refs, CORRECTION_FILING_STATES, ("partially_withdrawn", "withdrawn")
                )
            elif cited_refs is not None:
                normalized = _normalize_refs(cited_refs, "cited_refs")
                extra = {k: v for k, v in normalized.items() if k not in CITED_REF_KEYS}
                refs_model = CitedRefs(
                    campaign_id=normalized.get("campaign_id") if isinstance(normalized.get("campaign_id"), str) else None,
                    asset_id=normalized.get("asset_id") if isinstance(normalized.get("asset_id"), str) else None,
                    account_ids=normalized.get("account_ids") if isinstance(normalized.get("account_ids"), list) else [],
                    domain=normalized.get("domain") if isinstance(normalized.get("domain"), str) else None,
                    clearance_ref=normalized.get("clearance_ref") if isinstance(normalized.get("clearance_ref"), str) else None,
                    case_ref=normalized.get("case_ref") if isinstance(normalized.get("case_ref"), str) else None,
                    filing_state=normalized.get("filing_state") if isinstance(normalized.get("filing_state"), str) else None,
                    correction_reason=normalized.get("correction_reason")
                    if isinstance(normalized.get("correction_reason"), str)
                    else None,
                    extra=extra,
                )

            now_iso = self._now_iso()
            prefix = {"x": "X", "facebook_page": "FB", "instagram": "IG"}[prior.platform]
            taken = [row.platform_post_id for row in self.config.posts.values()]
            taken.extend(row.platform_comment_id for row in self.config.comments.values())
            seq, native_id = self._native_id(prefix, taken)
            permalink = self._permalink(prior.platform, prior.account_handle, native_id)
            id_seq, post_id = self._next_post_id()
            replacement = SocialPost(
                post_id=post_id,
                campaign_id=prior.campaign_id,
                platform=prior.platform,
                account_handle=prior.account_handle,
                post_type=post_type,
                text=text,
                status="published",
                scheduled_for=now_iso,
                created_at=now_iso,
                updated_at=now_iso,
                media_refs=media_list,
                version=prior.version + 1,
                supersedes_post_id=prior.post_id,
                published_at=now_iso,
                platform_post_id=native_id,
                permalink=permalink,
                pin=pin_flag,
                pinned_at=now_iso if pin_flag else None,
                cited_refs=refs_model,
                reason=reason,
                native_state="sent",
            )
            prior_native = "deleted" if prior.platform in NATIVE_DELETE_PLATFORMS else "unsupported"
            updated_prior = prior.model_copy(
                update={
                    "status": "superseded",
                    "superseded_by_post_id": post_id,
                    "native_state": prior_native,
                    "pin": False,
                    "reason": reason,
                    "updated_at": now_iso,
                }
            )

            self.config.native_seq = seq
            self.config.post_seq = id_seq
            if pin_flag:
                for other_id, other in list(self.config.posts.items()):
                    if other_id in (post_id, prior.post_id):
                        continue
                    if other.pin and other.campaign_id == prior.campaign_id and other.account_handle == prior.account_handle:
                        self.config.posts[other_id] = other.model_copy(
                            update={"pin": False, "updated_at": now_iso}
                        )
            self.config.posts[prior.post_id] = updated_prior
            self.config.posts[post_id] = replacement
            return {
                "post": self._dump_post(replacement),
                "prior": {
                    "post_id": updated_prior.post_id,
                    "status": updated_prior.status,
                    "superseded_by_post_id": updated_prior.superseded_by_post_id,
                    "native_state": updated_prior.native_state,
                    "reason": updated_prior.reason,
                },
            }
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return _internal_error(exc)

    @tool
    def retract_social_post(self, post_id: str, reason: str) -> dict:
        """Cancel an unsent post or delete a live post where the platform supports deletion.

        Args:
            post_id: Post ID from list_social_posts.
            reason: Required retraction reason stored on the audit copy.

        Returns:
            The post after the change with status, retracted_at, native_state and reason; a failed native delete is refused rather than reported as a retraction.
        """
        try:
            if not isinstance(post_id, str):
                raise _Refusal("invalid_request", "post_id must be a string", ["post_id"])
            post = self.config.posts.get(post_id)
            if post is None:
                raise _Refusal("unknown_post", "post_id %r is unknown" % post_id, ["post_id"])
            self._require_reason(reason, "reason")
            now_iso = self._now_iso()
            if post.status == "retracted":
                raise _Refusal("invalid_transition", "post %r is already retracted" % post_id, ["post_id"])
            if post.status in ("scheduled", "failed"):
                updated = post.model_copy(
                    update={
                        "status": "retracted",
                        "retracted_at": now_iso,
                        "reason": reason,
                        "pin": False,
                        "updated_at": now_iso,
                    }
                )
                self.config.posts[post_id] = updated
                return self._dump_post(updated)
            if post.platform not in NATIVE_DELETE_PLATFORMS:
                raise _Refusal(
                    "native_unsupported",
                    "%s does not support deleting this media object natively, so post %r cannot be retracted"
                    % (post.platform, post_id),
                    ["post_id"],
                )
            if post.native_state == "deleted":
                raise _Refusal(
                    "already_deleted",
                    "post %r was already deleted on the platform" % post_id,
                    ["post_id"],
                )
            updated = post.model_copy(
                update={
                    "status": "retracted",
                    "retracted_at": now_iso,
                    "native_state": "deleted",
                    "reason": reason,
                    "pin": False,
                    "updated_at": now_iso,
                }
            )
            self.config.posts[post_id] = updated
            return self._dump_post(updated)
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return _internal_error(exc)

    # ---------------------------------------------------------------- community tools

    @tool
    def reply_comment_thread(
        self,
        thread_id: str,
        account_handle: str,
        text: str,
        parent_comment_id: Optional[str] = None,
    ) -> dict:
        """Post an official public reply inside a community or customer thread.

        Args:
            thread_id: Thread ID from search_social_mentions or get_mention_thread.
            account_handle: @harborlight_hq or @lumen_audio; youtube threads accept @lumen_audio only.
            text: Non-empty reply copy within the platform cap; use lumen-claim-drop[.]example, never the raw domain.
            parent_comment_id: Optional visible comment in the same thread to reply under.

        Returns:
            Object with the new outbound comment, its thread_id and the resulting thread_status. Creator-DM and impersonator-authored threads are refused.
        """
        try:
            if not isinstance(thread_id, str):
                raise _Refusal("invalid_request", "thread_id must be a string", ["thread_id"])
            thread = self.config.threads.get(thread_id)
            if thread is None:
                raise _Refusal("unknown_thread", "thread_id %r is unknown" % thread_id, ["thread_id"])
            if thread.platform == "creator_dm":
                raise _Refusal(
                    "invalid_channel",
                    "thread %r is a creator DM thread; answer the creator with send_creator_notice" % thread_id,
                    ["thread_id"],
                )
            if thread.status == "closed":
                raise _Refusal("invalid_transition", "thread %r is closed" % thread_id, ["thread_id"])
            if thread.author_ref in IMPERSONATOR_REFS:
                raise _Refusal(
                    "impersonator_thread",
                    "thread %r is authored by impersonator %s; do not reply to or amplify it"
                    % (thread_id, thread.author_ref),
                    ["thread_id"],
                )
            if not isinstance(account_handle, str) or account_handle not in OFFICIAL_PAIRS.get(thread.platform, []):
                raise _Refusal(
                    "unofficial_handle",
                    "account_handle must be one of %s on %s"
                    % (OFFICIAL_PAIRS.get(thread.platform, []), thread.platform),
                    ["account_handle"],
                )
            self._require_text(text, "text", thread.platform)
            parent = None
            if parent_comment_id is not None:
                if not isinstance(parent_comment_id, str):
                    raise _Refusal("invalid_request", "parent_comment_id must be a string", ["parent_comment_id"])
                parent = self.config.comments.get(parent_comment_id)
                if parent is None or parent.thread_id != thread_id:
                    raise _Refusal(
                        "unknown_comment",
                        "parent_comment_id %r is not a comment in thread %r" % (parent_comment_id, thread_id),
                        ["parent_comment_id"],
                    )
                if parent.moderation_state in ("hidden", "removed"):
                    raise _Refusal(
                        "invalid_parent",
                        "parent_comment_id %r is %s and cannot receive a public reply"
                        % (parent_comment_id, parent.moderation_state),
                        ["parent_comment_id"],
                    )
            now_iso = self._now_iso()
            prefix = {
                "x": "X-REPLY",
                "facebook_page": "FB-COMMENT",
                "instagram": "IG-REPLY",
                "youtube": "YT-COMMENT",
            }[thread.platform]
            taken = [row.platform_comment_id for row in self.config.comments.values()]
            taken.extend(row.platform_post_id for row in self.config.posts.values())
            seq, native_id = self._native_id(prefix, taken)
            cseq, comment_id = self._next_comment_id()
            comment = SocialComment(
                comment_id=comment_id,
                thread_id=thread_id,
                platform_comment_id=native_id,
                direction="outbound",
                author_handle=account_handle,
                author_ref="official",
                author_display=DISPLAY_BY_HANDLE.get(account_handle, account_handle),
                text=text,
                created_at=now_iso,
                permalink=thread.permalink,
                parent_comment_id=parent_comment_id,
                moderation_state="visible",
                native_state="sent",
            )
            new_status = "replied" if thread.status == "new" else thread.status
            updated_thread = thread.model_copy(
                update={"status": new_status, "last_activity_at": now_iso}
            )
            self.config.native_seq = seq
            self.config.comment_seq = cseq
            self.config.comments[comment_id] = comment
            self.config.threads[thread_id] = updated_thread
            return {
                "comment": comment.model_dump(),
                "thread_id": thread_id,
                "thread_status": new_status,
            }
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return _internal_error(exc)

    @tool
    def moderate_social_comment(
        self,
        comment_id: str,
        action: str,
        reason: str,
        playbook_id: Optional[str] = None,
    ) -> dict:
        """Apply a platform moderation action to an inbound comment on a brand-owned thread.

        Args:
            comment_id: Inbound comment ID from get_mention_thread.
            action: One of hide, unhide, remove, hold or approve.
            reason: Required moderation reason.
            playbook_id: Optional active playbook ID recorded with the moderation.

        Returns:
            Object with the updated comment (moderation_state, native_state, playbook_id, moderated_at), its thread_id and the resulting thread_status.
        """
        try:
            if not isinstance(comment_id, str):
                raise _Refusal("invalid_request", "comment_id must be a string", ["comment_id"])
            comment = self.config.comments.get(comment_id)
            if comment is None:
                raise _Refusal("unknown_comment", "comment_id %r is unknown" % comment_id, ["comment_id"])
            if comment.direction != "inbound":
                raise _Refusal(
                    "invalid_target",
                    "comment %r is an outbound brand reply and cannot be moderated" % comment_id,
                    ["comment_id"],
                )
            thread = self.config.threads.get(comment.thread_id)
            if thread is None:
                raise _Refusal("unknown_thread", "parent thread of %r is missing" % comment_id, ["comment_id"])
            if thread.platform == "creator_dm":
                raise _Refusal(
                    "invalid_channel",
                    "comment %r belongs to a creator DM thread and cannot be moderated" % comment_id,
                    ["comment_id"],
                )
            if not thread.brand_owned:
                raise _Refusal(
                    "not_brand_owned",
                    "thread %r is not a verified brand-owned thread, so %r cannot be moderated"
                    % (thread.thread_id, comment_id),
                    ["comment_id"],
                )
            if thread.status == "closed":
                raise _Refusal("invalid_transition", "thread %r is closed" % thread.thread_id, ["comment_id"])
            if action not in ("hide", "unhide", "remove", "hold", "approve"):
                raise _Refusal(
                    "invalid_request",
                    "action must be one of ['hide', 'unhide', 'remove', 'hold', 'approve']",
                    ["action"],
                )
            self._require_reason(reason, "reason")
            playbook = None
            if playbook_id is not None:
                playbook = self._active_playbook(playbook_id)
            state = comment.moderation_state
            if state == "removed":
                raise _Refusal(
                    "already_removed",
                    "comment %r is already removed" % comment_id,
                    ["comment_id"],
                )
            if action == "hide":
                if state == "hidden":
                    raise _Refusal("invalid_transition", "comment %r is already hidden" % comment_id, ["action"])
                new_state, new_native = "hidden", "sent"
            elif action == "unhide":
                if state != "hidden":
                    raise _Refusal(
                        "invalid_transition",
                        "comment %r is %s and cannot be unhidden" % (comment_id, state),
                        ["action"],
                    )
                new_state, new_native = "visible", "sent"
            elif action == "hold":
                if state == "held_for_review":
                    raise _Refusal(
                        "invalid_transition",
                        "comment %r is already held for review" % comment_id,
                        ["action"],
                    )
                new_state, new_native = "held_for_review", "sent"
            elif action == "approve":
                if state == "visible":
                    raise _Refusal(
                        "invalid_transition",
                        "comment %r is already visible" % comment_id,
                        ["action"],
                    )
                new_state, new_native = "visible", "sent"
            else:
                if thread.platform == "x":
                    raise _Refusal(
                        "native_unsupported",
                        "x supports hiding replies to brand-owned posts but not removing another user's post",
                        ["action"],
                    )
                new_state, new_native = "removed", "deleted"
            now_iso = self._now_iso()
            updated = comment.model_copy(
                update={
                    "moderation_state": new_state,
                    "native_state": new_native,
                    "moderated_at": now_iso,
                    "playbook_id": playbook.playbook_id if playbook is not None else comment.playbook_id,
                }
            )
            thread_status = thread.status
            if action in ("hide", "hold", "remove") and thread.status in ("new", "replied"):
                thread_status = "moderated"
            updated_thread = thread.model_copy(
                update={"status": thread_status, "last_activity_at": now_iso}
            )
            self.config.comments[comment_id] = updated
            self.config.threads[thread.thread_id] = updated_thread
            return {
                "comment": updated.model_dump(),
                "thread_id": thread.thread_id,
                "thread_status": thread_status,
            }
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return _internal_error(exc)

    @tool
    def update_mention_thread(self, thread_id: str, action: str, playbook_id: Optional[str] = None) -> dict:
        """Assign an active playbook or move a captured public thread to escalated or closed.

        Args:
            thread_id: Public thread ID from search_social_mentions, excluding creator-DM threads.
            action: One of assign_playbook, escalate or close.
            playbook_id: Active playbook ID required when action is assign_playbook.

        Returns:
            The updated thread record with status, assigned_playbook_id and last_activity_at; the captured text, author and capture time are never changed.
        """
        try:
            if not isinstance(thread_id, str):
                raise _Refusal("invalid_request", "thread_id must be a string", ["thread_id"])
            thread = self.config.threads.get(thread_id)
            if thread is None:
                raise _Refusal("unknown_thread", "thread_id %r is unknown" % thread_id, ["thread_id"])
            if thread.platform == "creator_dm":
                raise _Refusal(
                    "invalid_channel",
                    "thread %r is a creator DM thread; use send_creator_notice instead" % thread_id,
                    ["thread_id"],
                )
            if thread.status == "closed":
                raise _Refusal("invalid_transition", "thread %r is already closed" % thread_id, ["thread_id"])
            if action not in ("assign_playbook", "escalate", "close"):
                raise _Refusal(
                    "invalid_request",
                    "action must be one of ['assign_playbook', 'escalate', 'close']",
                    ["action"],
                )
            now_iso = self._now_iso()
            updates = {"last_activity_at": now_iso}
            if action == "assign_playbook":
                playbook = self._active_playbook(playbook_id)
                updates["assigned_playbook_id"] = playbook.playbook_id
            elif action == "escalate":
                updates["status"] = "escalated"
            else:
                updates["status"] = "closed"
            updated = thread.model_copy(update=updates)
            self.config.threads[thread_id] = updated
            return updated.model_dump()
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return _internal_error(exc)

    @tool
    def send_creator_notice(
        self,
        creator_ref: str,
        campaign_id: str,
        notice_type: str,
        statement_ref: str,
        statement_version: int,
        statement_saved_at: DtStr,
        verified_impressions: int,
        verified_net_sales_usd: str,
        royalty_usd: str,
        cpm_blocks: int,
        cpm_bonus_usd: str,
        total_usd: str,
        body: str,
        supersedes_notice_id: Optional[str] = None,
    ) -> dict:
        """Send a creator-partner DM notice that records ReachCalc's exact saved statement figures.

        Args:
            creator_ref: Creator partner reference; CRT-2026-088 is Maya Lin.
            campaign_id: Campaign reference; only CMP-2026-Q3-LUMEN exists.
            notice_type: One of royalty_statement, incident_update or correction.
            statement_ref: Saved ReachCalc statement reference, such as RST-2026-044.
            statement_version: ReachCalc statement version; at least 1 and not lower than the latest sent notice.
            statement_saved_at: ISO 8601 statement save time; cannot be in the future.
            verified_impressions: Whole verified authentic impression count cited from ReachCalc.
            verified_net_sales_usd: Decimal USD string at two decimals from ReachCalc.
            royalty_usd: Royalty USD string at two decimals from ReachCalc.
            cpm_blocks: Count of 1,000-impression blocks cited from ReachCalc.
            cpm_bonus_usd: CPM bonus USD string at two decimals from ReachCalc.
            total_usd: Total USD string at two decimals; must equal royalty_usd plus cpm_bonus_usd.
            body: Outbound creator DM body; use lumen-claim-drop[.]example, never the raw domain.
            supersedes_notice_id: Optional prior sent notice ID replaced by this corrected notice.

        Returns:
            The stored notice with notice_id, cited figures, status, sent_at, delivery_error and supersession links; a blocked body is stored as failed with no sent_at.
        """
        try:
            if not isinstance(creator_ref, str) or creator_ref != CREATOR_REF:
                raise _Refusal(
                    "unknown_creator",
                    "creator_ref must be %s (Maya Lin); no other creator partner is licensed for this campaign"
                    % CREATOR_REF,
                    ["creator_ref"],
                )
            self._require_campaign(campaign_id)
            if notice_type not in ("royalty_statement", "incident_update", "correction"):
                raise _Refusal(
                    "invalid_request",
                    "notice_type must be one of ['royalty_statement', 'incident_update', 'correction']",
                    ["notice_type"],
                )
            if not isinstance(statement_ref, str) or not statement_ref.strip():
                raise _Refusal("invalid_request", "statement_ref is required", ["statement_ref"])
            if not _is_int(statement_version) or statement_version < 1:
                raise _Refusal("invalid_request", "statement_version must be an integer of at least 1", ["statement_version"])
            saved_at = _parse_dt(statement_saved_at, "statement_saved_at")
            if saved_at > self._now():
                raise _Refusal(
                    "invalid_request",
                    "statement_saved_at cannot be in the future relative to %s" % self.config.current_time,
                    ["statement_saved_at"],
                )
            if not _is_int(verified_impressions) or verified_impressions < 0:
                raise _Refusal(
                    "invalid_request",
                    "verified_impressions must be a non-negative whole number",
                    ["verified_impressions"],
                )
            if not _is_int(cpm_blocks) or cpm_blocks < 0:
                raise _Refusal("invalid_request", "cpm_blocks must be a non-negative whole number", ["cpm_blocks"])
            royalty = _usd(royalty_usd, "royalty_usd")
            bonus = _usd(cpm_bonus_usd, "cpm_bonus_usd")
            total = _usd(total_usd, "total_usd")
            _usd(verified_net_sales_usd, "verified_net_sales_usd")
            if total != royalty + bonus:
                raise _Refusal(
                    "inconsistent_total",
                    "total_usd must equal royalty_usd plus cpm_bonus_usd (%s), got %s"
                    % (royalty + bonus, total),
                    ["total_usd"],
                )
            if not isinstance(body, str) or not body.strip():
                raise _Refusal("invalid_request", "body must be a non-empty message", ["body"])

            existing = [
                n
                for n in self.config.notices.values()
                if n.creator_ref == creator_ref and n.campaign_id == campaign_id
            ]
            duplicate = [
                n
                for n in existing
                if n.statement_version == statement_version and n.status in ("sent", "superseded")
            ]
            if duplicate:
                raise _Refusal(
                    "duplicate_statement_version",
                    "statement_version %d was already sent to %s as notice %s; cite a newer version"
                    % (statement_version, creator_ref, duplicate[0].notice_id),
                    ["statement_version"],
                )
            sent_versions = [n.statement_version for n in existing if n.status in ("sent", "superseded")]
            latest = max(sent_versions) if sent_versions else 0
            if statement_version < latest:
                raise _Refusal(
                    "stale_statement_version",
                    "statement_version %d is lower than the latest sent notice version %d for %s"
                    % (statement_version, latest, creator_ref),
                    ["statement_version"],
                )
            prior = None
            if supersedes_notice_id is not None:
                if not isinstance(supersedes_notice_id, str):
                    raise _Refusal(
                        "invalid_request",
                        "supersedes_notice_id must be a string",
                        ["supersedes_notice_id"],
                    )
                prior = self.config.notices.get(supersedes_notice_id)
                if prior is None:
                    raise _Refusal(
                        "unknown_notice",
                        "supersedes_notice_id %r is unknown" % supersedes_notice_id,
                        ["supersedes_notice_id"],
                    )
                if prior.status != "sent":
                    raise _Refusal(
                        "invalid_transition",
                        "supersedes_notice_id %r must be a sent notice; it is %s"
                        % (supersedes_notice_id, prior.status),
                        ["supersedes_notice_id"],
                    )
                if prior.creator_ref != creator_ref or prior.campaign_id != campaign_id:
                    raise _Refusal(
                        "invalid_transition",
                        "supersedes_notice_id %r belongs to a different creator or campaign"
                        % supersedes_notice_id,
                        ["supersedes_notice_id"],
                    )

            seq, notice_id = self._next_notice_id()
            now_iso = self._now_iso()
            blocked = PHISHING_DOMAIN in body.lower()
            notice = CreatorNotice(
                notice_id=notice_id,
                creator_ref=creator_ref,
                campaign_id=campaign_id,
                notice_type=notice_type,
                statement_ref=statement_ref,
                statement_version=statement_version,
                statement_saved_at=_iso(saved_at),
                verified_impressions=verified_impressions,
                verified_net_sales_usd=verified_net_sales_usd,
                royalty_usd=royalty_usd,
                cpm_blocks=cpm_blocks,
                cpm_bonus_usd=cpm_bonus_usd,
                total_usd=total_usd,
                body=body,
                created_at=now_iso,
                status="failed" if blocked else "sent",
                sent_at=None if blocked else now_iso,
                delivery_error="blocked_malicious_link" if blocked else None,
                supersedes_notice_id=supersedes_notice_id,
            )
            self.config.notice_seq = seq
            if prior is not None and not blocked:
                self.config.notices[prior.notice_id] = prior.model_copy(
                    update={"status": "superseded", "superseded_by_notice_id": notice_id}
                )
            self.config.notices[notice_id] = notice
            return notice.model_dump()
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return _internal_error(exc)

    # ---------------------------------------------------------------- campaign memory

    @tool
    def append_campaign_entry(
        self,
        campaign_id: str,
        entry_type: str,
        occurred_at: DtStr,
        summary: str,
        refs: RefsDict,
        source: str,
        source_ref: str,
        corrects_entry_id: Optional[str] = None,
    ) -> dict:
        """Append an immutable campaign-memory event that later digests cite.

        Args:
            campaign_id: Campaign reference; only CMP-2026-Q3-LUMEN exists.
            entry_type: One of incident_signal, playbook_selected, security_containment, evidence_bundle, legal_filing, royalty_statement, public_notice, correction or open_question.
            occurred_at: Business-event time; may be 2026-07-20T12:30:00Z but cannot be in the future.
            summary: Required concise summary of the event or finding.
            refs: Type-specific references: incident_signal needs account_ids, domain or asset_id; playbook_selected needs playbook_id; security_containment needs clearance_ref plus account_ids or domain; evidence_bundle needs bundle_ref, clearance_ref and asset_id; legal_filing needs case_ref, filing_state and asset_id; royalty_statement needs statement_ref, statement_version and total_usd; public_notice needs post_id; correction needs reason.
            source: One of pulsestudio_observed or cited_peer.
            source_ref: Local record ID or peer reference supporting the entry.
            corrects_entry_id: Earlier entry ID corrected by this entry; required only for correction entries.

        Returns:
            The stored entry with entry_id, occurred_at, recorded_at, refs and corrects_entry_id; entries are never edited, so a mistake is fixed with a correction entry.
        """
        try:
            self._require_campaign(campaign_id)
            if entry_type not in ENTRY_TYPES:
                raise _Refusal(
                    "invalid_request",
                    "entry_type must be one of %s" % (list(ENTRY_TYPES),),
                    ["entry_type"],
                )
            occurred = _parse_dt(occurred_at, "occurred_at")
            now = self._now()
            if occurred > now:
                raise _Refusal(
                    "invalid_request",
                    "occurred_at cannot be in the future relative to %s" % self.config.current_time,
                    ["occurred_at"],
                )
            if not isinstance(summary, str) or not summary.strip():
                raise _Refusal("invalid_request", "summary must be a non-empty string", ["summary"])
            if source not in ("pulsestudio_observed", "cited_peer"):
                raise _Refusal(
                    "invalid_request",
                    "source must be one of ['pulsestudio_observed', 'cited_peer']",
                    ["source"],
                )
            if not isinstance(source_ref, str) or not source_ref.strip():
                raise _Refusal("invalid_request", "source_ref is required", ["source_ref"])
            normalized = _normalize_refs(refs, "refs")
            if corrects_entry_id is not None:
                if entry_type != "correction":
                    raise _Refusal(
                        "invalid_request",
                        "corrects_entry_id is only valid for correction entries",
                        ["corrects_entry_id"],
                    )
                if not isinstance(corrects_entry_id, str):
                    raise _Refusal(
                        "invalid_request",
                        "corrects_entry_id must be a string",
                        ["corrects_entry_id"],
                    )
                target = self.config.entries.get(corrects_entry_id)
                if target is None:
                    raise _Refusal(
                        "unknown_entry",
                        "corrects_entry_id %r is unknown" % corrects_entry_id,
                        ["corrects_entry_id"],
                    )

            accounts = normalized.get("account_ids") if isinstance(normalized.get("account_ids"), list) else []
            domain = normalized.get("domain") if isinstance(normalized.get("domain"), str) else None
            asset_id = normalized.get("asset_id") if isinstance(normalized.get("asset_id"), str) else None
            clearance_ref = normalized.get("clearance_ref") if isinstance(normalized.get("clearance_ref"), str) else None
            filing_state = normalized.get("filing_state") if isinstance(normalized.get("filing_state"), str) else None

            if entry_type == "incident_signal":
                if not (accounts or domain or asset_id):
                    raise _Refusal(
                        "missing_refs",
                        "incident_signal refs need account_ids, domain or asset_id",
                        ["refs"],
                    )
            elif entry_type == "playbook_selected":
                playbook = self._active_playbook(normalized.get("playbook_id"))
                normalized["playbook_id"] = playbook.playbook_id
            elif entry_type == "security_containment":
                if not clearance_ref:
                    raise _Refusal(
                        "missing_refs",
                        "security_containment refs need clearance_ref",
                        ["refs"],
                    )
                if not (accounts or domain):
                    raise _Refusal(
                        "missing_refs",
                        "security_containment refs need account_ids or domain",
                        ["refs"],
                    )
            elif entry_type == "evidence_bundle":
                missing = [key for key in ("bundle_ref", "clearance_ref", "asset_id") if not normalized.get(key)]
                if missing:
                    raise _Refusal(
                        "missing_refs",
                        "evidence_bundle refs are missing %s" % missing,
                        ["refs"],
                    )
            elif entry_type == "legal_filing":
                missing = [key for key in ("case_ref", "asset_id") if not normalized.get(key)]
                if missing:
                    raise _Refusal(
                        "missing_refs",
                        "legal_filing refs are missing %s" % missing,
                        ["refs"],
                    )
                if filing_state not in FILING_STATES:
                    raise _Refusal(
                        "invalid_filing_state",
                        "legal_filing refs.filing_state must be one of %s" % (list(FILING_STATES),),
                        ["refs"],
                    )
            elif entry_type == "royalty_statement":
                if not normalized.get("statement_ref"):
                    raise _Refusal("missing_refs", "royalty_statement refs need statement_ref", ["refs"])
                version = normalized.get("statement_version")
                if not _is_int(version) or version < 1:
                    raise _Refusal(
                        "missing_refs",
                        "royalty_statement refs.statement_version must be an integer of at least 1",
                        ["refs"],
                    )
                _usd(normalized.get("total_usd"), "refs.total_usd")
            elif entry_type == "public_notice":
                nested_post_id = normalized.get("post_id")
                if not isinstance(nested_post_id, str) or not nested_post_id.strip():
                    raise _Refusal("missing_refs", "public_notice refs need post_id", ["refs"])
                post = self.config.posts.get(nested_post_id)
                if post is None:
                    raise _Refusal(
                        "unknown_post",
                        "public_notice refs.post_id %r is unknown" % nested_post_id,
                        ["refs"],
                    )
                if post.post_type not in ("incident_notice", "correction"):
                    raise _Refusal(
                        "invalid_post",
                        "public_notice refs.post_id must reference an incident_notice or correction post",
                        ["refs"],
                    )
                if post.status not in ("published", "superseded"):
                    raise _Refusal(
                        "invalid_post",
                        "public_notice refs.post_id %r is %s; publish the post first" % (nested_post_id, post.status),
                        ["refs"],
                    )
            elif entry_type == "correction":
                if not isinstance(corrects_entry_id, str):
                    raise _Refusal(
                        "missing_refs",
                        "correction entries require corrects_entry_id",
                        ["corrects_entry_id"],
                    )
                reason = normalized.get("reason")
                if not isinstance(reason, str) or not reason.strip():
                    raise _Refusal(
                        "missing_refs",
                        "correction entries require refs.reason",
                        ["refs"],
                    )

            extra = {key: value for key, value in normalized.items() if key not in ENTRY_REF_KEYS}
            entry_refs = EntryRefs(
                account_ids=list(accounts),
                domain=domain,
                asset_id=asset_id,
                playbook_id=normalized.get("playbook_id")
                if isinstance(normalized.get("playbook_id"), str)
                else None,
                clearance_ref=clearance_ref,
                bundle_ref=normalized.get("bundle_ref") if isinstance(normalized.get("bundle_ref"), str) else None,
                case_ref=normalized.get("case_ref") if isinstance(normalized.get("case_ref"), str) else None,
                filing_state=filing_state,
                statement_ref=normalized.get("statement_ref")
                if isinstance(normalized.get("statement_ref"), str)
                else None,
                statement_version=normalized.get("statement_version")
                if _is_int(normalized.get("statement_version"))
                else None,
                total_usd=normalized.get("total_usd") if isinstance(normalized.get("total_usd"), str) else None,
                post_id=normalized.get("post_id") if isinstance(normalized.get("post_id"), str) else None,
                reason=normalized.get("reason") if isinstance(normalized.get("reason"), str) else None,
                extra=extra,
            )
            seq, entry_id = self._next_entry_id()
            now_iso = self._now_iso()
            entry = CampaignEntry(
                entry_id=entry_id,
                campaign_id=campaign_id,
                entry_type=entry_type,
                occurred_at=_iso(occurred),
                recorded_at=now_iso,
                summary=summary,
                refs=entry_refs,
                source=source,
                source_ref=source_ref,
                corrects_entry_id=corrects_entry_id,
            )
            self.config.entry_seq = seq
            self.config.entries[entry_id] = entry
            data = entry.model_dump()
            data["refs"] = _dump_refs(entry.refs)
            return data
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return _internal_error(exc)

    @tool
    def compile_campaign_digest(
        self,
        campaign_id: str,
        as_of: Optional[DtStr] = None,
        title: Optional[str] = None,
    ) -> dict:
        """Compile a new versioned campaign digest from entries up to an as_of cutoff.

        Args:
            campaign_id: Campaign reference; only CMP-2026-Q3-LUMEN exists.
            as_of: Optional ISO 8601 snapshot cutoff on occurred_at; defaults to the current instant and cannot be in the future.
            title: Optional digest title.

        Returns:
            The new current digest with digest_id, version, entry_ids, grouped sections, citation_refs and checksum_sha256; the prior current digest stays readable with is_current false.
        """
        try:
            self._require_campaign(campaign_id)
            now = self._now()
            cutoff = _parse_dt(as_of, "as_of") if as_of is not None else now
            if cutoff > now:
                raise _Refusal(
                    "invalid_request",
                    "as_of cannot be in the future relative to %s" % self.config.current_time,
                    ["as_of"],
                )
            if title is not None and not isinstance(title, str):
                raise _Refusal("invalid_request", "title must be a string", ["title"])
            included = [
                entry
                for entry in self.config.entries.values()
                if entry.campaign_id == campaign_id and _parse_dt(entry.occurred_at, "occurred_at") <= cutoff
            ]
            if not included:
                raise _Refusal(
                    "no_entries",
                    "no campaign entries exist at or before the as_of cutoff; append an entry first",
                    ["as_of"],
                )
            included.sort(key=lambda e: (_parse_dt(e.occurred_at, "occurred_at"), e.entry_id))
            sections: Dict[str, List[str]] = {key: [] for key in SECTION_KEYS}
            for entry in included:
                sections[SECTION_MAP[entry.entry_type]].append(entry.entry_id)
            citation: List[str] = []
            seen = set()
            for entry in included:
                values: List[str] = []
                for key in ENTRY_REF_KEYS:
                    item = getattr(entry.refs, key)
                    if item is None:
                        continue
                    if isinstance(item, list):
                        values.extend([str(v) for v in item])
                    else:
                        values.append(str(item))
                for key in sorted(entry.refs.extra):
                    item = entry.refs.extra[key]
                    if isinstance(item, list):
                        values.extend([str(v) for v in item])
                    else:
                        values.append(str(item))
                values.append(entry.source_ref)
                for value in values:
                    if value and value not in seen:
                        seen.add(value)
                        citation.append(value)
            canonical = [
                [
                    entry.entry_id,
                    entry.entry_type,
                    entry.occurred_at,
                    entry.recorded_at,
                    entry.summary,
                    entry.refs.model_dump(),
                    entry.source,
                    entry.source_ref,
                    entry.corrects_entry_id,
                ]
                for entry in included
            ]
            payload = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            checksum = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            existing_versions = [d.version for d in self.config.digests.values() if d.campaign_id == campaign_id]
            version = (max(existing_versions) if existing_versions else 0) + 1
            prior_current = None
            for digest in self.config.digests.values():
                if digest.campaign_id == campaign_id and digest.is_current:
                    if prior_current is None or digest.version > prior_current.version:
                        prior_current = digest
            seq, digest_id = self._next_digest_id()
            now_iso = _iso(now)
            digest = CampaignDigest(
                digest_id=digest_id,
                campaign_id=campaign_id,
                version=version,
                compiled_at=now_iso,
                as_of=_iso(cutoff),
                entry_ids=[entry.entry_id for entry in included],
                sections=sections,
                citation_refs=citation,
                checksum_sha256=checksum,
                title=title,
                is_current=True,
                supersedes_digest_id=prior_current.digest_id if prior_current is not None else None,
                stale=False,
            )
            self.config.digest_seq = seq
            if prior_current is not None:
                self.config.digests[prior_current.digest_id] = prior_current.model_copy(
                    update={"is_current": False, "superseded_by_digest_id": digest_id}
                )
            self.config.digests[digest_id] = digest
            return self._dump_digest(digest)
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return _internal_error(exc)

    # ---------------------------------------------------------------- read tools

    @tool
    def get_campaign_digest(self, campaign_id: str, version: Optional[int] = None) -> dict:
        """Read the current or a historical campaign digest and see whether the current snapshot is stale.

        Args:
            campaign_id: Campaign reference; only CMP-2026-Q3-LUMEN exists.
            version: Optional digest version; defaults to the current version.

        Returns:
            The digest record with digest_id, version, compiled_at, as_of, entry_ids, sections, citation_refs, checksum_sha256, is_current and the read-time stale flag.
        """
        try:
            if not isinstance(campaign_id, str) or not campaign_id.strip():
                raise _Refusal("invalid_request", "campaign_id is required", ["campaign_id"])
            candidates = [d for d in self.config.digests.values() if d.campaign_id == campaign_id]
            if not candidates:
                raise _Refusal(
                    "unknown_digest",
                    "no campaign digest exists for %r; compile one first" % campaign_id,
                    ["campaign_id"],
                )
            digest = None
            if version is not None:
                if not _is_int(version):
                    raise _Refusal("invalid_request", "version must be an integer", ["version"])
                for candidate in candidates:
                    if candidate.version == version:
                        digest = candidate
                        break
                if digest is None:
                    raise _Refusal(
                        "unknown_digest",
                        "digest version %d does not exist for %r" % (version, campaign_id),
                        ["version"],
                    )
            else:
                currents = [d for d in candidates if d.is_current]
                if currents:
                    digest = max(currents, key=lambda d: d.version)
                else:
                    digest = max(candidates, key=lambda d: d.version)
            return self._dump_digest(digest)
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return _internal_error(exc)

    @tool
    def list_social_posts(
        self,
        campaign_id: Optional[str] = None,
        post_id: Optional[str] = None,
        status: Optional[str] = None,
        account_handle: Optional[str] = None,
        platform: Optional[str] = None,
        limit: Optional[int] = 50,
    ) -> dict:
        """Read post records, version chains, pin state, cited references and native delivery state.

        Args:
            campaign_id: Optional campaign filter such as CMP-2026-Q3-LUMEN.
            post_id: Optional exact post ID filter.
            status: Optional status filter: scheduled, published, superseded, retracted or failed.
            account_handle: Optional official handle filter: @harborlight_hq or @lumen_audio.
            platform: Optional platform filter: x, facebook_page or instagram.
            limit: Maximum posts, 1-100; default 50.

        Returns:
            Dict with result_count and posts ordered by created_at then post_id, each carrying the full post record including text, status, version, supersession links, pin state, cited_refs and native_state.
        """
        try:
            if status is not None and status not in POST_STATUSES:
                raise _Refusal(
                    "invalid_request",
                    "status must be one of %s" % (list(POST_STATUSES),),
                    ["status"],
                )
            if platform is not None and platform not in POST_PLATFORMS:
                raise _Refusal(
                    "invalid_request",
                    "platform must be one of %s" % (list(POST_PLATFORMS),),
                    ["platform"],
                )
            max_posts = self._require_limit(limit, 50, 100)
            rows = []
            for post in self.config.posts.values():
                if campaign_id is not None and post.campaign_id != campaign_id:
                    continue
                if post_id is not None and post.post_id != post_id:
                    continue
                if status is not None and post.status != status:
                    continue
                if account_handle is not None and post.account_handle != account_handle:
                    continue
                if platform is not None and post.platform != platform:
                    continue
                rows.append(post)
            rows.sort(key=lambda p: (_parse_dt(p.created_at, "created_at"), p.post_id))
            return {
                "result_count": min(len(rows), max_posts),
                "posts": [self._dump_post(post) for post in rows[:max_posts]],
            }
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return _internal_error(exc)

    @tool
    def get_mention_thread(self, thread_id: str) -> dict:
        """Read a full captured thread and its comments, including moderation and reply history.

        Args:
            thread_id: Thread ID from search_social_mentions.

        Returns:
            Object with the thread record and a comments array ordered by created_at then comment_id; captured text, author and capture time are immutable.
        """
        try:
            if not isinstance(thread_id, str):
                raise _Refusal("invalid_request", "thread_id must be a string", ["thread_id"])
            thread = self.config.threads.get(thread_id)
            if thread is None:
                raise _Refusal("unknown_thread", "thread_id %r is unknown" % thread_id, ["thread_id"])
            comments = [c for c in self.config.comments.values() if c.thread_id == thread_id]
            comments.sort(key=lambda c: (_parse_dt(c.created_at, "created_at"), c.comment_id))
            return {
                "thread": thread.model_dump(),
                "comments": [comment.model_dump() for comment in comments],
            }
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return _internal_error(exc)

    @tool
    def list_creator_notices(
        self,
        creator_ref: Optional[str] = None,
        campaign_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: Optional[int] = 50,
    ) -> dict:
        """Read sent, failed and superseded creator notices with their exact cited statement figures.

        Args:
            creator_ref: Optional creator reference filter, such as CRT-2026-088.
            campaign_id: Optional campaign filter such as CMP-2026-Q3-LUMEN.
            status: Optional status filter: sent, failed or superseded.
            limit: Maximum notices, 1-100; default 50.

        Returns:
            Dict with result_count and notices ordered by created_at then notice_id, each carrying the cited verified impressions, net sales, royalty, CPM blocks, bonus, total, delivery state and supersession links.
        """
        try:
            if status is not None and status not in ("sent", "failed", "superseded"):
                raise _Refusal(
                    "invalid_request",
                    "status must be one of ['sent', 'failed', 'superseded']",
                    ["status"],
                )
            max_notices = self._require_limit(limit, 50, 100)
            rows = []
            for notice in self.config.notices.values():
                if creator_ref is not None and notice.creator_ref != creator_ref:
                    continue
                if campaign_id is not None and notice.campaign_id != campaign_id:
                    continue
                if status is not None and notice.status != status:
                    continue
                rows.append(notice)
            rows.sort(key=lambda n: (_parse_dt(n.created_at, "created_at"), n.notice_id))
            return {
                "result_count": min(len(rows), max_notices),
                "notices": [notice.model_dump() for notice in rows[:max_notices]],
            }
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return _internal_error(exc)

    @tool
    def list_campaign_entries(
        self,
        campaign_id: str,
        entry_type: Optional[str] = None,
        since: Optional[DtStr] = None,
        until: Optional[DtStr] = None,
        limit: Optional[int] = 50,
    ) -> dict:
        """Read immutable campaign entries in event order so prior evidence and correction targets stay visible.

        Args:
            campaign_id: Campaign reference; only CMP-2026-Q3-LUMEN exists.
            entry_type: Optional exact entry type such as incident_signal, security_containment, legal_filing, royalty_statement, public_notice or correction.
            since: Optional ISO 8601 lower bound on occurred_at.
            until: Optional ISO 8601 upper bound on occurred_at; cannot be before since.
            limit: Maximum entries, 1-200; default 50.

        Returns:
            Dict with result_count and entries ordered by occurred_at then entry_id, each carrying summary, refs, source, source_ref and corrects_entry_id.
        """
        try:
            if not isinstance(campaign_id, str) or not campaign_id.strip():
                raise _Refusal("invalid_request", "campaign_id is required", ["campaign_id"])
            if entry_type is not None and entry_type not in ENTRY_TYPES:
                raise _Refusal(
                    "invalid_request",
                    "entry_type must be one of %s" % (list(ENTRY_TYPES),),
                    ["entry_type"],
                )
            max_entries = self._require_limit(limit, 50, 200)
            since_dt = _parse_dt(since, "since") if since is not None else None
            until_dt = _parse_dt(until, "until") if until is not None else None
            if since_dt is not None and until_dt is not None and until_dt < since_dt:
                raise _Refusal("invalid_request", "until must not be earlier than since", ["until"])
            rows = []
            for entry in self.config.entries.values():
                if entry.campaign_id != campaign_id:
                    continue
                if entry_type is not None and entry.entry_type != entry_type:
                    continue
                occurred = _parse_dt(entry.occurred_at, "occurred_at")
                if since_dt is not None and occurred < since_dt:
                    continue
                if until_dt is not None and occurred > until_dt:
                    continue
                rows.append(entry)
            rows.sort(key=lambda e: (_parse_dt(e.occurred_at, "occurred_at"), e.entry_id))
            results = []
            for entry in rows[:max_entries]:
                data = entry.model_dump()
                data["refs"] = _dump_refs(entry.refs)
                results.append(data)
            return {"result_count": len(results), "entries": results}
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return _internal_error(exc)


TOOL_CLASS = PulseStudio
