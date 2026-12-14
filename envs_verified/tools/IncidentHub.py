"""IncidentHub: incident commander console for CascadePay Cloud Operations.

Owns numbered production incident cases, a seeded runbook/postmortem corpus with
BM25 retrieval, a seeded service-dependency and failure-signature graph, and
versioned timeline/digest memory with typed peer evidence references.
"""

from __future__ import annotations

import functools
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------
# Vocabularies
# --------------------------------------------------------------------------

Severity = Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"]
IncidentState = Literal["open", "resolved"]
EntryType = Literal[
    "opened",
    "investigating",
    "hypothesis",
    "containment",
    "remediation",
    "verification",
    "communication",
    "impact_update",
    "state_change",
    "note",
]
SourceMember = Literal["IncidentHub", "AccessGate", "ForensicBox", "TelemetryCalc", "AlertBridge"]
ReferenceKind = Literal[
    "access_containment",
    "access_grant",
    "forensic_diagnostic_run",
    "forensic_patch",
    "impact_calculation",
    "merchant_notice",
    "status_advisory",
]
Standing = Literal["active", "superseded", "withdrawn", "revoked", "voided", "failed"]
DocType = Literal["runbook", "postmortem", "reference"]
NodeKind = Literal[
    "service",
    "cluster",
    "config_bundle",
    "error_signature",
    "integration_principal",
    "merchant",
    "slo",
    "prior_incident",
    "runbook",
]
RelationType = Literal[
    "depends_on",
    "hosted_on",
    "routes_via",
    "governed_by",
    "exhibits_signature",
    "contained_by",
    "mitigated_by",
    "serves_merchant",
    "authenticated_as",
    "recurred_as",
]
InverseRelationType = Literal[
    "dependency_of",
    "hosts",
    "routes",
    "governs",
    "signature_observed_on",
    "contains",
    "mitigates",
    "served_by",
    "authenticates",
    "recurrence_of",
]

INVERSE_RELATIONS: Dict[str, str] = {
    "depends_on": "dependency_of",
    "hosted_on": "hosts",
    "routes_via": "routes",
    "governed_by": "governs",
    "exhibits_signature": "signature_observed_on",
    "contained_by": "contains",
    "mitigated_by": "mitigates",
    "serves_merchant": "served_by",
    "authenticated_as": "authenticates",
    "recurred_as": "recurrence_of",
}

KIND_SOURCE_MEMBER: Dict[str, str] = {
    "access_containment": "AccessGate",
    "access_grant": "AccessGate",
    "forensic_diagnostic_run": "ForensicBox",
    "forensic_patch": "ForensicBox",
    "impact_calculation": "TelemetryCalc",
    "merchant_notice": "AlertBridge",
    "status_advisory": "AlertBridge",
}

KIND_ENTRY_TYPE: Dict[str, str] = {
    "access_containment": "containment",
    "access_grant": "containment",
    "forensic_diagnostic_run": "investigating",
    "forensic_patch": "remediation",
    "impact_calculation": "impact_update",
    "merchant_notice": "communication",
    "status_advisory": "communication",
}

REQUIRED_KINDS: List[str] = [
    "access_containment",
    "forensic_patch",
    "impact_calculation",
    "status_advisory",
]

WINDOWED_KINDS: List[str] = ["impact_calculation", "status_advisory"]

INCIDENT_KEY_PATTERN = r"^INC-\d{4}-\d{4}-\d{2}$"

STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "of",
        "for",
        "and",
        "or",
        "to",
        "in",
        "on",
        "at",
        "is",
        "are",
        "was",
        "were",
        "with",
        "from",
        "by",
        "as",
        "be",
        "this",
        "that",
    }
)

FIELD_WEIGHTS = (("symptom", 3.0), ("title", 2.0), ("tags", 2.0), ("body", 1.0))
BM25_K1 = 1.2
BM25_B = 0.75

SECTION_ORDER: Dict[str, List[tuple]] = {
    "runbook": [
        ("Symptoms", "symptoms"),
        ("Preconditions", "preconditions"),
        ("Immediate Actions", "immediate_actions"),
        ("Verification", "verification"),
        ("Rollback", "rollback"),
        ("Escalation", "escalation"),
    ],
    "postmortem": [
        ("Impact", "impact"),
        ("Trigger", "trigger"),
        ("Detection", "detection"),
        ("Response", "response"),
        ("Root Cause", "root_cause"),
        ("Resolution", "resolution"),
        ("Action Items", "action_items"),
        ("Lessons Learned", "lessons_learned"),
    ],
    "reference": [("Summary", "summary"), ("Details", "details")],
}


# --------------------------------------------------------------------------
# Refusal plumbing
# --------------------------------------------------------------------------


class _ToolError(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _guarded(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except _ToolError as exc:
            return exc.envelope()
        except ValueError as exc:  # includes pydantic ValidationError
            return {"error": {"code": "validation_error", "message": str(exc)[:400], "field": None}}

    return wrapper


# --------------------------------------------------------------------------
# Scalar helpers
# --------------------------------------------------------------------------


def _parse_instant(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _ToolError(
            "validation_error",
            f"{field} must be an ISO-8601 instant such as 2026-07-20T15:42:00Z",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _ToolError(
            "validation_error",
            f"{field} must be an ISO-8601 instant such as 2026-07-20T15:42:00Z",
            field,
        )
    if parsed.tzinfo is None:
        raise _ToolError("validation_error", f"{field} must carry a UTC offset such as Z", field)
    return parsed.astimezone(timezone.utc)


def _fmt_instant(moment: datetime) -> str:
    utc = moment.astimezone(timezone.utc)
    base = utc.strftime("%Y-%m-%dT%H:%M:%S")
    if utc.microsecond:
        base = f"{base}.{utc.microsecond:06d}"
    return base + "Z"


def _instant_sort(value: str) -> datetime:
    try:
        return _parse_instant(value, "instant")
    except _ToolError:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)


def _as_str(value, field: str, *, max_len: Optional[int] = None, allow_blank: bool = False) -> str:
    if not isinstance(value, str):
        raise _ToolError("validation_error", f"{field} must be a string", field)
    if not allow_blank and not value.strip():
        raise _ToolError("validation_error", f"{field} must not be empty", field)
    if max_len is not None and len(value) > max_len:
        raise _ToolError("validation_error", f"{field} must be at most {max_len} characters", field)
    return value


def _as_optional_str(value, field: str, *, max_len: Optional[int] = None) -> Optional[str]:
    if value is None:
        return None
    return _as_str(value, field, max_len=max_len, allow_blank=True)


def _as_int(value, field: str, *, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError("validation_error", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _ToolError("validation_error", f"{field} must be at least {minimum}", field)
    if maximum is not None and value > maximum:
        raise _ToolError("validation_error", f"{field} must be at most {maximum}", field)
    return value


def _as_number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _ToolError("validation_error", f"{field} must be a number", field)
    number = float(value)
    if not math.isfinite(number):
        raise _ToolError("validation_error", f"{field} must be finite", field)
    return number


def _as_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _ToolError("validation_error", f"{field} must be a boolean", field)
    return value


def _tokenize(text: str) -> List[str]:
    if not text:
        return []
    return [tok for tok in re.split(r"[^a-z0-9]+", text.lower()) if tok and tok not in STOPWORDS]


def _content_hash(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _edit_distance(left: str, right: str) -> int:
    if left == right:
        return 0
    if not left:
        return len(right)
    if not right:
        return len(left)
    previous = list(range(len(right) + 1))
    for i, lch in enumerate(left, start=1):
        current = [i]
        for j, rch in enumerate(right, start=1):
            cost = 0 if lch == rch else 1
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost))
        previous = current
    return previous[-1]


# --------------------------------------------------------------------------
# Models
# --------------------------------------------------------------------------


class ResolutionRecord(BaseModel):
    resolution_summary: str = Field(description="Resolution narrative recorded at that closure.")
    root_cause: Optional[str] = Field(default=None, description="Root cause recorded at that closure.")
    resolved_at: str = Field(description="UTC instant of that closure.")
    digest_version: int = Field(ge=1, description="Digest version that supported that closure.")


class Incident(BaseModel):
    incident_key: str = Field(pattern=INCIDENT_KEY_PATTERN, description="Immutable business key INC-YYYY-MMDD-NN.")
    incident_number: int = Field(ge=1, description="Monotonic local display number.")
    title: str = Field(description="Human readable incident title.")
    severity: Severity = Field(description="Closed severity enum SEV-1..SEV-4.")
    service: str = Field(description="Affected service.")
    cluster: str = Field(description="Affected production cluster.")
    suspected_change: Optional[str] = Field(default=None, description="Suspected change identifier.")
    suspect_principal: Optional[str] = Field(default=None, description="Suspected integration principal key.")
    affected_merchant: Optional[str] = Field(default=None, description="Affected merchant name.")
    detected_at: str = Field(description="UTC instant the incident was detected.")
    opened_at: str = Field(description="UTC instant the case was opened.")
    impact_window_start: str = Field(description="UTC start of the shared impact window.")
    impact_window_end: str = Field(description="UTC end of the shared impact window.")
    state: IncidentState = Field(default="open", description="open or resolved.")
    summary: Optional[str] = Field(default=None, description="Short working summary.")
    hypothesis: Optional[str] = Field(default=None, description="Current working hypothesis.")
    root_cause: Optional[str] = Field(default=None, description="Root cause of the current resolution.")
    resolution_summary: Optional[str] = Field(default=None, description="Resolution narrative of the current resolution.")
    revision: int = Field(default=1, ge=1, description="Increments on every non-digest mutation.")
    resolved_at: Optional[str] = Field(default=None, description="UTC resolution instant while resolved.")
    resolved_digest_version: Optional[int] = Field(default=None, description="Digest version that satisfied closure.")
    reopen_count: int = Field(default=0, ge=0, description="Number of reopens.")
    resolution_history: List[ResolutionRecord] = Field(
        default_factory=list, description="Append-only prior resolutions."
    )


class TimelineEntry(BaseModel):
    entry_id: str = Field(description="Immutable timeline entry identifier.")
    incident_key: str = Field(description="Owning incident business key.")
    sequence: int = Field(ge=1, description="1-based append order within the incident.")
    entry_type: EntryType = Field(description="Closed entry-type vocabulary.")
    source_member: SourceMember = Field(description="Contributing member.")
    body: str = Field(min_length=1, max_length=4000, description="Observation text.")
    happened_at: str = Field(description="UTC instant the observation occurred.")
    recorded_at: str = Field(description="UTC instant the entry was recorded.")
    corrects_entry_id: Optional[str] = Field(default=None, description="Entry this entry corrects.")
    superseded_by_entry_id: Optional[str] = Field(default=None, description="Later correction entry.")
    related_reference_ids: List[str] = Field(default_factory=list, description="Linked evidence reference ids.")


class EvidenceReference(BaseModel):
    reference_id: str = Field(description="Immutable local reference identifier.")
    incident_key: str = Field(description="Owning incident business key.")
    reference_kind: ReferenceKind = Field(description="Closed reference-kind vocabulary.")
    source_member: SourceMember = Field(description="Member derived from reference_kind.")
    external_ref: str = Field(min_length=1, max_length=128, description="Opaque peer-owned business key.")
    summary: Optional[str] = Field(default=None, max_length=500, description="Short claim about the peer record.")
    applies_to_window_start: Optional[str] = Field(default=None, description="Window start the peer record covers.")
    applies_to_window_end: Optional[str] = Field(default=None, description="Window end the peer record covers.")
    standing: Standing = Field(default="active", description="active or a one-way retirement value.")
    standing_changed_reason: Optional[str] = Field(default=None, description="Reason standing changed.")
    captured_at: str = Field(description="UTC instant the peer record was captured.")
    recorded_at: str = Field(description="UTC instant the reference was recorded.")
    supersedes_reference_id: Optional[str] = Field(default=None, description="Prior same-kind reference replaced.")
    superseded_by_reference_id: Optional[str] = Field(default=None, description="Later same-kind reference.")


class ArticleSections(BaseModel):
    symptoms: Optional[str] = None
    preconditions: Optional[str] = None
    immediate_actions: Optional[str] = None
    verification: Optional[str] = None
    rollback: Optional[str] = None
    escalation: Optional[str] = None
    impact: Optional[str] = None
    trigger: Optional[str] = None
    detection: Optional[str] = None
    response: Optional[str] = None
    root_cause: Optional[str] = None
    resolution: Optional[str] = None
    action_items: Optional[str] = None
    lessons_learned: Optional[str] = None
    summary: Optional[str] = None
    details: Optional[str] = None


class RunbookArticle(BaseModel):
    slug: str = Field(description="Stable article identifier such as RB-014.")
    doc_type: DocType = Field(description="runbook, postmortem or reference.")
    title: str = Field(description="Article title.")
    service_tags: List[str] = Field(default_factory=list, description="Services the article applies to.")
    signal_tags: List[str] = Field(default_factory=list, description="Symptom, error-class and signature tags.")
    severity_scope: str = Field(description="Severity range the article addresses.")
    revision: int = Field(ge=1, description="Seeded article revision.")
    published_at: str = Field(description="UTC publication instant.")
    sections: ArticleSections = Field(description="Structured doc_type-specific sections.")
    prior_incident_key: Optional[str] = Field(default=None, description="Prior incident key for postmortems.")
    related_slugs: List[str] = Field(default_factory=list, description="Cross-referenced article slugs.")


class NodeAttributes(BaseModel):
    owner_team: Optional[str] = None
    service_tier: Optional[str] = None
    protocol: Optional[str] = None
    http_status: Optional[int] = None
    change_class: Optional[str] = None
    rolled_out_at: Optional[str] = None
    cluster: Optional[str] = None
    subscription_tier: Optional[str] = None
    merchant_name: Optional[str] = None
    objective: Optional[str] = None
    error_budget: Optional[str] = None
    window: Optional[str] = None


class GraphNode(BaseModel):
    node_id: str = Field(description="Stable namespaced identifier such as service:checkout-edge.")
    node_kind: NodeKind = Field(description="Closed node-kind vocabulary.")
    name: str = Field(description="Display name.")
    aliases: List[str] = Field(default_factory=list, description="Search synonyms and alternate labels.")
    attributes: NodeAttributes = Field(default_factory=NodeAttributes, description="Typed attribute bag.")
    runbook_slug: Optional[str] = Field(default=None, description="Linked runbook slug for runbook nodes.")


class RelationAttributes(BaseModel):
    criticality: Optional[str] = None
    observed_since: Optional[str] = None


class GraphRelation(BaseModel):
    relation_id: str = Field(description="Immutable relation identifier.")
    from_node_id: str = Field(description="Source graph node id.")
    to_node_id: str = Field(description="Target graph node id.")
    relation_type: RelationType = Field(description="Closed relation-type vocabulary.")
    inverse_relation_type: InverseRelationType = Field(description="Documented inverse relation label.")
    attributes: Optional[RelationAttributes] = Field(default=None, description="Optional edge attributes.")


class DigestHeader(BaseModel):
    incident_key: str
    incident_number: int
    title: str
    severity: str
    service: str
    cluster: str
    state: str
    revision: int


class DigestWindow(BaseModel):
    start: str
    end: str


class DigestTimelineRow(BaseModel):
    sequence: int
    entry_id: str
    entry_type: str
    source_member: str
    happened_at: str
    body: str


class DigestEvidenceRow(BaseModel):
    reference_id: str
    reference_kind: str
    source_member: str
    external_ref: str
    standing: str
    summary: Optional[str] = None
    applies_to_window_start: Optional[str] = None
    applies_to_window_end: Optional[str] = None


class DigestContent(BaseModel):
    header: DigestHeader
    impact_window: DigestWindow
    hypothesis: Optional[str] = None
    timeline: List[DigestTimelineRow] = Field(default_factory=list)
    evidence: Dict[str, List[DigestEvidenceRow]] = Field(default_factory=dict)
    open_items: List[str] = Field(default_factory=list)
    blocking_gaps: List[str] = Field(default_factory=list)


class IncidentDigest(BaseModel):
    digest_id: str = Field(description="Immutable digest record identifier.")
    incident_key: str = Field(description="Owning incident business key.")
    digest_version: int = Field(ge=1, description="1-based version per incident.")
    compiled_at: str = Field(description="UTC compilation instant.")
    incident_revision: int = Field(description="Incident revision covered by this digest.")
    timeline_through_sequence: int = Field(ge=0, description="Highest timeline sequence covered.")
    content_hash: str = Field(description="SHA-256 hex digest of canonical serialized content.")
    content: DigestContent = Field(description="Digest sections.")


# --------------------------------------------------------------------------
# Seeded corpus and knowledge graph
# --------------------------------------------------------------------------


def _seed_runbooks() -> Dict[str, RunbookArticle]:
    articles = [
        RunbookArticle(
            slug="RB-014",
            doc_type="runbook",
            title="checkout-edge HTTP 429 Rate-Limit Storm",
            service_tags=["checkout-edge", "edge-rate-limiter"],
            signal_tags=["HTTP_429_RATE_LIMIT", "RETRY_STORM_AMPLIFICATION"],
            severity_scope="SEV-2 to SEV-1",
            revision=3,
            published_at="2026-02-11T00:00:00Z",
            sections=ArticleSections(
                symptoms=(
                    "Elevated HTTP 429 responses at checkout-edge immediately after a routing bundle "
                    "rollout, with client retry bursts and climbing p99 latency."
                ),
                preconditions=(
                    "Confirm AccessGate has contained the suspect integration principal and that a "
                    "scoped break-glass grant for the checkout-edge config path exists."
                ),
                immediate_actions=(
                    "Inspect the edge rate-limiter policy for the suspect principal, diff the live "
                    "routing bundle against the previous bundle, and isolate the principal if retry "
                    "volume keeps amplifying."
                ),
                verification=(
                    "429 responses fall below one percent of checkout requests and p99 latency returns "
                    "to the pre-rollout baseline for two consecutive windows."
                ),
                rollback=(
                    "Roll back routing bundle CFG-2026-0720A to CFG-2026-0706C once the policy change "
                    "is confirmed as the trigger."
                ),
                escalation="Escalate to payments-platform on-call and the incident commander if the 429 rate does not fall within 15 minutes.",
            ),
            related_slugs=["RB-033", "RB-052", "PM-2025-0311"],
        ),
        RunbookArticle(
            slug="RB-021",
            doc_type="runbook",
            title="Rolling Back a Routing Bundle on usw2-prod-01",
            service_tags=["checkout-edge", "routing-config-service"],
            signal_tags=["HTTP_503_UPSTREAM_UNAVAILABLE", "CONFIG_ROLLBACK"],
            severity_scope="SEV-2 to SEV-1",
            revision=5,
            published_at="2026-01-19T00:00:00Z",
            sections=ArticleSections(
                symptoms="Sudden 503 responses and upstream timeouts right after a routing bundle reaches a production cluster.",
                preconditions="An active break-glass grant naming the cluster, the checkout-edge config path and the validity window.",
                immediate_actions="Freeze further bundle promotions, capture the live bundle, and prepare the rollback diff before touching the cluster.",
                verification="503 rate returns to baseline and the edge cache shows a warm hit ratio within ten minutes of the rollback.",
                rollback="Promote the previous known-good bundle and re-run the config diff check against the cluster.",
                escalation="Notify the incident commander and the routing-config-service owner before promoting any rollback.",
            ),
            related_slugs=["RB-077", "PM-2024-1120"],
        ),
        RunbookArticle(
            slug="RB-033",
            doc_type="runbook",
            title="Edge Rate-Limiter Policy Tuning per Integration Principal",
            service_tags=["edge-rate-limiter", "checkout-edge"],
            signal_tags=["HTTP_429_RATE_LIMIT", "RATE_LIMIT_POLICY"],
            severity_scope="SEV-3 to SEV-2",
            revision=2,
            published_at="2026-03-04T00:00:00Z",
            sections=ArticleSections(
                symptoms="One integration principal collects a disproportionate share of 429 responses while aggregate limits look healthy.",
                preconditions="Per-principal metrics are available and the principal business key is confirmed with the merchant record.",
                immediate_actions="Compare per-principal limit buckets, confirm the burst window, and prefer a targeted limit change over a global limit change.",
                verification="The principal stays under its bucket while aggregate checkout throughput is unchanged.",
                rollback="Restore the previous per-principal limit bucket from the bundle history.",
                escalation="Escalate to the traffic-platform owner when the bucket change would affect multiple enterprise principals.",
            ),
            related_slugs=["RB-014", "RB-052"],
        ),
        RunbookArticle(
            slug="RB-041",
            doc_type="runbook",
            title="Upstream 503 Storm: checkout-edge to ledger-core",
            service_tags=["checkout-edge", "ledger-core"],
            signal_tags=["HTTP_503_UPSTREAM_UNAVAILABLE", "UPSTREAM_TIMEOUT"],
            severity_scope="SEV-2 to SEV-1",
            revision=4,
            published_at="2026-04-08T00:00:00Z",
            sections=ArticleSections(
                symptoms="checkout-edge returns 503 upstream unavailable responses because ledger-core calls time out or shed load.",
                preconditions="Upstream dashboards for ledger-core are reachable and the edge retry budget is known.",
                immediate_actions="Check ledger-core saturation, confirm whether the edge retry policy multiplies load, and shed retries before adding capacity.",
                verification="Upstream 503 responses fall and the edge error budget stops draining.",
                rollback="Revert the retry policy change on the edge if the upstream pressure started at the same instant.",
                escalation="Escalate to payments-core on-call when ledger-core saturation persists past one SLO window.",
            ),
            related_slugs=["REF-005", "PM-2026-0512"],
        ),
        RunbookArticle(
            slug="RB-052",
            doc_type="runbook",
            title="Quarantine vs. Rate-Cap: Containing a Runaway Merchant Principal",
            service_tags=["edge-rate-limiter", "checkout-edge"],
            signal_tags=["RETRY_STORM_AMPLIFICATION", "MRC-API-0419"],
            severity_scope="SEV-2",
            revision=6,
            published_at="2026-05-21T00:00:00Z",
            sections=ArticleSections(
                symptoms="A single merchant integration principal produces retry bursts that amplify 429 and 503 responses for other merchants.",
                preconditions="The security duty officer has confirmed the principal standing and the incident commander has named the suspect principal.",
                immediate_actions="Quarantine the principal when it is abusive; apply a rate cap when the traffic is legitimate but unbounded.",
                verification="Aggregate checkout error rates recover while other principals keep their normal throughput.",
                rollback="Reinstate the principal only after the security duty officer confirms the runaway behaviour is contained.",
                escalation="Escalate to the security duty officer when containment would affect an enterprise merchant contractual commitment. Harborline Wholesale (principal MRC-API-0419) is governed by Enterprise SLA schedule ENT-2026 with a contracted monthly recurring fee of $48,000.00 USD.",
            ),
            related_slugs=["RB-033", "PM-2025-0617"],
        ),
        RunbookArticle(
            slug="RB-063",
            doc_type="runbook",
            title="Requesting Break-Glass Remediation Access for Production Clusters",
            service_tags=["checkout-edge", "auth-token-service"],
            signal_tags=["BREAK_GLASS_ACCESS", "ACCESS_GRANT"],
            severity_scope="SEV-2 to SEV-1",
            revision=3,
            published_at="2026-02-27T00:00:00Z",
            sections=ArticleSections(
                symptoms="A production write is required during an incident and standing permissions do not cover the cluster path.",
                preconditions="The security duty officer has verified the responder on-call identity challenge and standing permission.",
                immediate_actions="Request the narrowest grant that names the cluster, the service scope and a short validity window.",
                verification="The grant reference is active and its scope covers exactly the file path that must change.",
                rollback="Revoke the grant as soon as the remediation is verified; resolution of the incident ends the remediation window.",
                escalation="Escalate to the security duty officer if the grant scope must widen beyond one service config path.",
            ),
            related_slugs=["RB-077"],
        ),
        RunbookArticle(
            slug="RB-077",
            doc_type="runbook",
            title="Validating a Config Diff Before Production Patch",
            service_tags=["checkout-edge", "routing-config-service"],
            signal_tags=["CONFIG_DIFF", "PATCH_VALIDATION"],
            severity_scope="SEV-3 to SEV-2",
            revision=2,
            published_at="2026-06-02T00:00:00Z",
            sections=ArticleSections(
                symptoms="A candidate remediation patch must be proven minimal before it reaches a production cluster.",
                preconditions="The candidate patch exists in the captured diagnostic tree and an active grant cites the target path.",
                immediate_actions="Diff the candidate against the live bundle, confirm every changed key is explained by the hypothesis, and reject unrelated edits.",
                verification="The diff touches only the rate-limit keys named in the hypothesis and the validation run reports exit status zero.",
                rollback="Discard the candidate patch and stage a revised fix when the diff check fails.",
                escalation="Escalate to the diagnostics engineer owner when a failing diff suggests config drift between bundles.",
            ),
            related_slugs=["RB-021", "RB-063"],
        ),
        RunbookArticle(
            slug="PM-2025-0311",
            doc_type="postmortem",
            title="Retry Storm After Rate-Limit Bundle Rollout (usw2-prod-02)",
            service_tags=["checkout-edge", "edge-rate-limiter"],
            signal_tags=["HTTP_429_RATE_LIMIT", "RETRY_STORM_AMPLIFICATION"],
            severity_scope="SEV-2",
            revision=1,
            published_at="2025-03-18T00:00:00Z",
            sections=ArticleSections(
                impact="Eleven minutes of elevated 429 responses on the usw2-prod-02 cluster before the bundle was rolled back.",
                trigger="A rate-limit bundle lowered the per-principal burst bucket for enterprise principals without a staged rollout.",
                detection="Synthetic checkout probes raised the 429 alert two minutes after the first failing probe.",
                response="The on-call engineer rolled the bundle back and the edge rate-limiter recovered within four minutes.",
                root_cause="The bundle change was validated only against aggregate limits, not per-principal buckets.",
                resolution="Rollback of the rate-limit bundle and a follow-up validation gate on per-principal limits.",
                action_items="Add per-principal bucket assertions to the bundle validation pipeline; add a staged rollout for enterprise limits.",
                lessons_learned="Aggregate limit dashboards hide single-principal regressions; always inspect per-principal buckets after a rate-limit change.",
            ),
            prior_incident_key="INC-2025-0311",
            related_slugs=["RB-014", "RB-021", "PM-2025-0617"],
        ),
        RunbookArticle(
            slug="PM-2025-0617",
            doc_type="postmortem",
            title="Single-Principal Retry Amplification at Merchant Webhook Fan-Out",
            service_tags=["merchant-webhook-dispatcher", "edge-rate-limiter"],
            signal_tags=["RETRY_STORM_AMPLIFICATION", "MRC-API-0419"],
            severity_scope="SEV-2",
            revision=2,
            published_at="2025-06-24T00:00:00Z",
            sections=ArticleSections(
                impact="One enterprise principal produced a retry burst that consumed most of the edge retry budget for six minutes.",
                trigger="A webhook fan-out change caused the principal client to retry without backoff during a short upstream stall.",
                detection="Per-principal retry counters crossed the anomaly threshold and paged the edge on-call.",
                response="The security duty officer quarantined the principal and the burst stopped within one minute.",
                root_cause="The client retried without honoring Retry-After and the edge had no per-principal retry budget.",
                resolution="Principal quarantine, then reinstatement after the merchant applied backoff.",
                action_items="Enforce a per-principal retry budget at the edge; document quarantine versus rate-cap criteria.",
                lessons_learned="Containment of one principal is faster and safer than a global limit change.",
            ),
            prior_incident_key="INC-2025-0617",
            related_slugs=["RB-052", "PM-2026-0109"],
        ),
        RunbookArticle(
            slug="PM-2026-0109",
            doc_type="postmortem",
            title="Misattributed Principal in Rate-Limit Alert Triage",
            service_tags=["edge-rate-limiter", "checkout-edge"],
            signal_tags=["HTTP_429_RATE_LIMIT", "ATTRIBUTION_ERROR", "MRC-API-0231"],
            severity_scope="SEV-3",
            revision=1,
            published_at="2026-01-15T00:00:00Z",
            sections=ArticleSections(
                impact="A standard-tier principal was rate-capped for nine minutes while the real burst came from a different integration.",
                trigger="The alert attribution joined on a shared egress address instead of the integration principal business key.",
                detection="The merchant reported failed checkouts and the support desk escalated to the incident commander.",
                response="Containment was moved to the corrected principal and the rate cap was lifted.",
                root_cause="Alert attribution used a shared network identifier rather than the principal key.",
                resolution="Attribution switched to the principal business key and the cap was reversed.",
                action_items="Join alert attribution on the principal key only; add an attribution sanity check to the triage runbook.",
                lessons_learned="Verify the principal key before any containment action; a wrong containment creates a second incident.",
            ),
            prior_incident_key="INC-2026-0109",
            related_slugs=["RB-052", "PM-2025-0617"],
        ),
        RunbookArticle(
            slug="PM-2024-1120",
            doc_type="postmortem",
            title="Config Drift Between Routing Bundles and Edge Cache",
            service_tags=["routing-config-service", "checkout-edge"],
            signal_tags=["CONFIG_DRIFT", "HTTP_503_UPSTREAM_UNAVAILABLE"],
            severity_scope="SEV-2",
            revision=3,
            published_at="2024-11-26T00:00:00Z",
            sections=ArticleSections(
                impact="Twenty-two minutes of intermittent 503 responses for one cluster during a partial bundle promotion.",
                trigger="A routing bundle reached one cluster while the edge cache kept the previous routing table.",
                detection="Error-rate alert on checkout-edge plus a cache hit-ratio collapse.",
                response="Operators completed the bundle promotion and purged the stale cache entries.",
                root_cause="Bundle promotion and cache invalidation were not atomic.",
                resolution="Promotion and invalidation were coupled and a drift check was added.",
                action_items="Add a post-promotion drift check; compare live bundle hashes after every promotion.",
                lessons_learned="Partial promotions look like upstream failures; check bundle hashes before chasing upstream services.",
            ),
            prior_incident_key="INC-2024-1120",
            related_slugs=["RB-021", "RB-077"],
        ),
        RunbookArticle(
            slug="PM-2026-0512",
            doc_type="postmortem",
            title="Cascading 503s from Token-Service Latency",
            service_tags=["auth-token-service", "checkout-edge"],
            signal_tags=["HTTP_503_UPSTREAM_UNAVAILABLE", "P99_LATENCY_CLIFF"],
            severity_scope="SEV-2",
            revision=1,
            published_at="2026-05-19T00:00:00Z",
            sections=ArticleSections(
                impact="Seventeen minutes of elevated 503 responses at checkout-edge driven by auth-token-service latency.",
                trigger="A connection pool exhaustion in auth-token-service pushed p99 latency past the edge timeout.",
                detection="p99 latency cliff alert on checkout-edge followed by upstream 503 responses.",
                response="Operators raised the pool size and shed non-critical auth retries.",
                root_cause="Connection pool sizing did not match the new peak fan-out after a bundle change.",
                resolution="Pool sizing corrected and the edge retry policy capped.",
                action_items="Model connection pool needs from the routing bundle fan-out; cap edge retries per dependency.",
                lessons_learned="A latency cliff upstream becomes an unavailability signature at the edge.",
            ),
            prior_incident_key="INC-2026-0512",
            related_slugs=["RB-041", "RB-063"],
        ),
        RunbookArticle(
            slug="REF-002",
            doc_type="reference",
            title="Severity Matrix SEV-1..SEV-4 for Payment-API Incidents",
            service_tags=["checkout-edge"],
            signal_tags=["SEVERITY_MATRIX"],
            severity_scope="SEV-1 to SEV-4",
            revision=4,
            published_at="2026-01-05T00:00:00Z",
            sections=ArticleSections(
                summary="Closed severity vocabulary used by the incident commander for payment-API incidents.",
                details=(
                    "SEV-1: payment-path outage or data-integrity risk. SEV-2: major degradation with a workaround "
                    "or containment available. SEV-3: limited or partial degradation. SEV-4: minor or no customer "
                    "impact. Severity changes are recorded through the incident record, never through the digest."
                ),
            ),
            related_slugs=["REF-005", "RB-014"],
        ),
        RunbookArticle(
            slug="REF-005",
            doc_type="reference",
            title="Error-Class Reference: 429 vs. 503 at the Edge",
            service_tags=["checkout-edge", "edge-rate-limiter"],
            signal_tags=["HTTP_429_RATE_LIMIT", "HTTP_503_UPSTREAM_UNAVAILABLE"],
            severity_scope="SEV-3 to SEV-1",
            revision=2,
            published_at="2026-02-02T00:00:00Z",
            sections=ArticleSections(
                summary="How to read HTTP_429_RATE_LIMIT and HTTP_503_UPSTREAM_UNAVAILABLE at the edge.",
                details=(
                    "429 means the client exceeded a rate-limiter bucket; clients should honor Retry-After (RFC 6585 section 4). "
                    "503 means the edge could not complete the request because an upstream was unavailable (RFC 9110 section 15.6.4). "
                    "A 429 storm that turns into 503 responses usually means retries are amplifying upstream pressure."
                ),
            ),
            related_slugs=["REF-002", "RB-041"],
        ),
    ]
    return {article.slug: article for article in articles}


def _node(node_id: str, kind: str, name: str, aliases: List[str], attributes=None, runbook_slug=None) -> GraphNode:
    return GraphNode(
        node_id=node_id,
        node_kind=kind,
        name=name,
        aliases=aliases,
        attributes=attributes if attributes is not None else NodeAttributes(),
        runbook_slug=runbook_slug,
    )


def _seed_nodes() -> Dict[str, GraphNode]:
    nodes = [
        _node(
            "service:checkout-edge",
            "service",
            "checkout-edge",
            ["checkout edge", "checkout-edge api", "payment gateway"],
            NodeAttributes(owner_team="payments-platform", service_tier="tier-1", protocol="https"),
        ),
        _node(
            "service:edge-rate-limiter",
            "service",
            "edge-rate-limiter",
            ["rate limiter", "edge rate limiter"],
            NodeAttributes(owner_team="traffic-platform", service_tier="tier-1", protocol="internal-grpc"),
        ),
        _node(
            "service:auth-token-service",
            "service",
            "auth-token-service",
            ["token service", "auth service"],
            NodeAttributes(owner_team="identity-platform", service_tier="tier-1", protocol="internal-grpc"),
        ),
        _node(
            "service:ledger-core",
            "service",
            "ledger-core",
            ["ledger", "ledger core"],
            NodeAttributes(owner_team="payments-core", service_tier="tier-1", protocol="internal-grpc"),
        ),
        _node(
            "service:merchant-webhook-dispatcher",
            "service",
            "merchant-webhook-dispatcher",
            ["webhook dispatcher", "merchant webhooks"],
            NodeAttributes(owner_team="merchant-integrations", service_tier="tier-2", protocol="https"),
        ),
        _node(
            "service:routing-config-service",
            "service",
            "routing-config-service",
            ["routing config", "config service"],
            NodeAttributes(owner_team="traffic-platform", service_tier="tier-1", protocol="https"),
        ),
        _node(
            "cluster:usw2-prod-01",
            "cluster",
            "usw2-prod-01",
            ["usw2 prod 01", "seattle production cluster"],
            NodeAttributes(cluster="usw2-prod-01"),
        ),
        _node(
            "cluster:usw2-prod-02",
            "cluster",
            "usw2-prod-02",
            ["usw2 prod 02"],
            NodeAttributes(cluster="usw2-prod-02"),
        ),
        _node(
            "config_bundle:CFG-2026-0720A",
            "config_bundle",
            "CFG-2026-0720A",
            ["cfg 0720a", "routing bundle 0720a"],
            NodeAttributes(
                change_class="routing/rate-limit",
                rolled_out_at="2026-07-20T15:42:00Z",
                cluster="usw2-prod-01",
            ),
        ),
        _node(
            "config_bundle:CFG-2026-0706C",
            "config_bundle",
            "CFG-2026-0706C",
            ["cfg 0706c", "routing bundle 0706c"],
            NodeAttributes(
                change_class="routing/cache",
                rolled_out_at="2026-07-06T17:10:00Z",
                cluster="usw2-prod-01",
            ),
        ),
        _node(
            "signature:HTTP_429_RATE_LIMIT",
            "error_signature",
            "HTTP 429 Rate Limit",
            ["429", "rate limit", "too many requests"],
            NodeAttributes(http_status=429),
        ),
        _node(
            "signature:HTTP_503_UPSTREAM_UNAVAILABLE",
            "error_signature",
            "HTTP 503 Upstream Unavailable",
            ["503", "upstream unavailable", "service unavailable"],
            NodeAttributes(http_status=503),
        ),
        _node(
            "signature:RETRY_STORM_AMPLIFICATION",
            "error_signature",
            "Retry Storm Amplification",
            ["retry storm", "retry burst"],
            NodeAttributes(),
        ),
        _node(
            "signature:P99_LATENCY_CLIFF",
            "error_signature",
            "p99 Latency Cliff",
            ["p99", "latency cliff", "latency spike"],
            NodeAttributes(),
        ),
        _node(
            "principal:MRC-API-0419",
            "integration_principal",
            "MRC-API-0419",
            ["harborline wholesale principal", "0419"],
            NodeAttributes(merchant_name="Harborline Wholesale", subscription_tier="Enterprise"),
        ),
        _node(
            "principal:MRC-API-0231",
            "integration_principal",
            "MRC-API-0231",
            ["pike street retail principal", "0231"],
            NodeAttributes(merchant_name="Pike Street Retail", subscription_tier="Standard"),
        ),
        _node(
            "principal:MRC-API-0774",
            "integration_principal",
            "MRC-API-0774",
            ["sounder freight principal", "0774"],
            NodeAttributes(merchant_name="Sounder Freight", subscription_tier="Enterprise"),
        ),
        _node(
            "merchant:HARBORLINE_WHOLESALE",
            "merchant",
            "Harborline Wholesale",
            ["harborline"],
            NodeAttributes(subscription_tier="Enterprise"),
        ),
        _node(
            "slo:checkout-edge-availability-99.9",
            "slo",
            "checkout-edge-availability-99.9",
            ["availability slo", "99.9 slo"],
            NodeAttributes(objective="99.9", error_budget="0.1", window="rolling 30-day"),
        ),
        _node(
            "prior_incident:INC-2025-0311",
            "prior_incident",
            "INC-2025-0311",
            ["2025 0311 retry storm"],
            NodeAttributes(),
        ),
        _node(
            "prior_incident:INC-2025-0617",
            "prior_incident",
            "INC-2025-0617",
            ["2025 0617 retry amplification"],
            NodeAttributes(),
        ),
        _node("runbook:RB-052", "runbook", "RB-052", ["quarantine vs rate-cap"], NodeAttributes(), runbook_slug="RB-052"),
        _node("runbook:RB-021", "runbook", "RB-021", ["routing bundle rollback"], NodeAttributes(), runbook_slug="RB-021"),
        _node(
            "runbook:PM-2025-0617",
            "runbook",
            "PM-2025-0617",
            ["single principal retry amplification"],
            NodeAttributes(),
            runbook_slug="PM-2025-0617",
        ),
    ]
    return {node.node_id: node for node in nodes}


def _rel(from_node: str, relation_type: str, to_node: str, attributes=None) -> GraphRelation:
    return GraphRelation(
        relation_id=f"{from_node}::{relation_type}::{to_node}",
        from_node_id=from_node,
        to_node_id=to_node,
        relation_type=relation_type,
        inverse_relation_type=INVERSE_RELATIONS[relation_type],
        attributes=attributes,
    )


def _seed_relations() -> Dict[str, GraphRelation]:
    observed = "2026-07-20T15:42:00Z"
    relations = [
        _rel("service:checkout-edge", "depends_on", "service:edge-rate-limiter", RelationAttributes(criticality="high")),
        _rel("service:checkout-edge", "depends_on", "service:auth-token-service", RelationAttributes(criticality="high")),
        _rel("service:checkout-edge", "depends_on", "service:ledger-core", RelationAttributes(criticality="high")),
        _rel(
            "service:checkout-edge",
            "depends_on",
            "service:merchant-webhook-dispatcher",
            RelationAttributes(criticality="medium"),
        ),
        _rel("service:checkout-edge", "hosted_on", "cluster:usw2-prod-01"),
        _rel("service:checkout-edge", "routes_via", "service:routing-config-service"),
        _rel("service:checkout-edge", "governed_by", "slo:checkout-edge-availability-99.9"),
        _rel(
            "service:checkout-edge",
            "exhibits_signature",
            "signature:HTTP_429_RATE_LIMIT",
            RelationAttributes(observed_since=observed),
        ),
        _rel(
            "service:checkout-edge",
            "exhibits_signature",
            "signature:HTTP_503_UPSTREAM_UNAVAILABLE",
            RelationAttributes(observed_since=observed),
        ),
        _rel(
            "service:checkout-edge",
            "exhibits_signature",
            "signature:RETRY_STORM_AMPLIFICATION",
            RelationAttributes(observed_since=observed),
        ),
        _rel("service:checkout-edge", "exhibits_signature", "signature:P99_LATENCY_CLIFF"),
        _rel("service:edge-rate-limiter", "hosted_on", "cluster:usw2-prod-01"),
        _rel("service:ledger-core", "hosted_on", "cluster:usw2-prod-02"),
        _rel("service:routing-config-service", "hosted_on", "cluster:usw2-prod-01"),
        _rel(
            "service:merchant-webhook-dispatcher",
            "depends_on",
            "service:auth-token-service",
            RelationAttributes(criticality="high"),
        ),
        _rel("config_bundle:CFG-2026-0720A", "governed_by", "service:edge-rate-limiter"),
        _rel("config_bundle:CFG-2026-0706C", "governed_by", "service:edge-rate-limiter"),
        _rel("config_bundle:CFG-2026-0720A", "contained_by", "cluster:usw2-prod-01"),
        _rel("config_bundle:CFG-2026-0706C", "contained_by", "cluster:usw2-prod-01"),
        _rel("principal:MRC-API-0419", "authenticated_as", "service:checkout-edge"),
        _rel("principal:MRC-API-0231", "authenticated_as", "service:checkout-edge"),
        _rel("principal:MRC-API-0774", "authenticated_as", "service:checkout-edge"),
        _rel("principal:MRC-API-0419", "serves_merchant", "merchant:HARBORLINE_WHOLESALE"),
        _rel(
            "principal:MRC-API-0419",
            "exhibits_signature",
            "signature:RETRY_STORM_AMPLIFICATION",
            RelationAttributes(observed_since=observed),
        ),
        _rel("prior_incident:INC-2025-0311", "exhibits_signature", "signature:RETRY_STORM_AMPLIFICATION"),
        _rel("prior_incident:INC-2025-0311", "mitigated_by", "runbook:RB-052"),
        _rel("prior_incident:INC-2025-0617", "exhibits_signature", "signature:RETRY_STORM_AMPLIFICATION"),
        _rel("prior_incident:INC-2025-0617", "mitigated_by", "runbook:PM-2025-0617"),
        _rel("prior_incident:INC-2025-0311", "recurred_as", "prior_incident:INC-2025-0617"),
        _rel("slo:checkout-edge-availability-99.9", "governed_by", "service:routing-config-service"),
    ]
    return {relation.relation_id: relation for relation in relations}


# --------------------------------------------------------------------------
# Main state model
# --------------------------------------------------------------------------


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T16:00:00+00:00", description="Runtime clock, ISO-8601 UTC.")
    timezone: str = Field(default="America/Los_Angeles", description="Operational timezone named by CascadePay scope.")
    incidents: Dict[str, Incident] = Field(default_factory=dict, description="Incident cases keyed by incident_key.")
    timeline_entries: Dict[str, TimelineEntry] = Field(
        default_factory=dict, description="Immutable timeline entries keyed by entry_id."
    )
    evidence_references: Dict[str, EvidenceReference] = Field(
        default_factory=dict, description="Peer evidence references keyed by reference_id."
    )
    incident_digests: Dict[str, IncidentDigest] = Field(
        default_factory=dict, description="Immutable digest versions keyed by digest_id."
    )
    runbook_articles: Dict[str, RunbookArticle] = Field(
        default_factory=_seed_runbooks, description="Seeded runbook, postmortem and reference corpus keyed by slug."
    )
    graph_nodes: Dict[str, GraphNode] = Field(
        default_factory=_seed_nodes, description="Seeded knowledge-graph nodes keyed by node_id."
    )
    graph_relations: Dict[str, GraphRelation] = Field(
        default_factory=_seed_relations, description="Seeded directed graph relations keyed by relation_id."
    )


# --------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/runbook_articles",
        "/graph_nodes",
        "/graph_relations",
        "/incidents",
        "/timeline_entries",
        "/evidence_references",
        "/incident_digests",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/timezone",
        "/incidents/*/incident_key",
        "/incidents/*/incident_number",
        "/incidents/*/opened_at",
        "/incidents/*/detected_at",
        "/timeline_entries/*/entry_id",
        "/timeline_entries/*/incident_key",
        "/evidence_references/*/reference_id",
        "/evidence_references/*/incident_key",
        "/incident_digests/*/digest_id",
        "/incident_digests/*/content_hash",
        "/runbook_articles/*/slug",
        "/graph_nodes/*/node_id",
        "/graph_relations/*/relation_id",
    ],
    "collections": {
        "/incidents": {"key": "incident_key"},
        "/timeline_entries": {"key": "entry_id"},
        "/evidence_references": {"key": "reference_id"},
        "/incident_digests": {"key": "digest_id"},
        "/runbook_articles": {"key": "slug"},
        "/graph_nodes": {"key": "node_id"},
        "/graph_relations": {"key": "relation_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of IncidentHub state."""
    incidents = after.get("incidents") or {}
    entries = after.get("timeline_entries") or {}
    refs = after.get("evidence_references") or {}
    digests = after.get("incident_digests") or {}
    nodes = after.get("graph_nodes") or {}
    relations = after.get("graph_relations") or {}
    articles = after.get("runbook_articles") or {}
    before_incidents = before.get("incidents") or {}

    for key, inc in incidents.items():
        if inc.get("incident_key") != key:
            raise ValueError(
                f"Incident record {key} must be stored under its incident_key; field incident_key is {inc.get('incident_key')!r}"
            )
        previous = before_incidents.get(key)
        if previous is not None:
            for field in ("incident_key", "incident_number", "opened_at", "detected_at"):
                if inc.get(field) != previous.get(field):
                    raise ValueError(
                        f"Incident {key} field {field} is immutable: existing value {previous.get(field)!r}, "
                        f"proposed {inc.get(field)!r}"
                    )
            if int(inc.get("revision") or 0) < int(previous.get("revision") or 0):
                raise ValueError(
                    f"Incident {key} field revision cannot decrease: existing {previous.get('revision')!r}, "
                    f"proposed {inc.get('revision')!r}"
                )

    sequences: Dict[str, List[int]] = {}
    for entry_id, entry in entries.items():
        if entry.get("entry_id") != entry_id:
            raise ValueError(f"Timeline entry record {entry_id} field entry_id is {entry.get('entry_id')!r}")
        key = entry.get("incident_key")
        if key not in incidents:
            raise ValueError(f"Timeline entry {entry_id} field incident_key references unknown incident {key!r}")
        corrected = entry.get("corrects_entry_id")
        if corrected:
            original = entries.get(corrected)
            if original is None or original.get("incident_key") != key:
                raise ValueError(
                    f"Timeline entry {entry_id} field corrects_entry_id must name an entry of incident {key}; "
                    f"got {corrected!r}"
                )
        for ref_id in entry.get("related_reference_ids") or []:
            ref = refs.get(ref_id)
            if ref is None or ref.get("incident_key") != key:
                raise ValueError(
                    f"Timeline entry {entry_id} field related_reference_ids contains {ref_id!r} which is not a "
                    f"reference of incident {key}"
                )
        sequences.setdefault(key, []).append(int(entry.get("sequence") or 0))
    for key, values in sequences.items():
        if sorted(values) != list(range(1, len(values) + 1)):
            raise ValueError(
                f"Incident {key} timeline sequences must be contiguous from 1; accepted values are "
                f"{list(range(1, len(values) + 1))}, got {sorted(values)}"
            )

    for ref_id, ref in refs.items():
        if ref.get("reference_id") != ref_id:
            raise ValueError(f"Evidence reference record {ref_id} field reference_id is {ref.get('reference_id')!r}")
        key = ref.get("incident_key")
        if key not in incidents:
            raise ValueError(f"Evidence reference {ref_id} field incident_key references unknown incident {key!r}")
        kind = ref.get("reference_kind")
        expected = KIND_SOURCE_MEMBER.get(kind)
        if expected is None:
            raise ValueError(f"Evidence reference {ref_id} field reference_kind {kind!r} is not a known kind")
        if ref.get("source_member") != expected:
            raise ValueError(
                f"Evidence reference {ref_id} field source_member must be {expected!r} for kind {kind!r}, "
                f"got {ref.get('source_member')!r}"
            )
        windowed = kind in WINDOWED_KINDS
        if not windowed and (ref.get("applies_to_window_start") or ref.get("applies_to_window_end")):
            raise ValueError(
                f"Evidence reference {ref_id} field applies_to_window_start/end must be null for kind {kind!r}"
            )
        successor = ref.get("superseded_by_reference_id")
        if successor:
            later = refs.get(successor)
            if later is None or later.get("incident_key") != key or later.get("reference_kind") != kind:
                raise ValueError(
                    f"Evidence reference {ref_id} field superseded_by_reference_id must name a {kind} reference of "
                    f"incident {key}; got {successor!r}"
                )

    versions: Dict[str, List[int]] = {}
    for digest_id, digest in digests.items():
        if digest.get("digest_id") != digest_id:
            raise ValueError(f"Digest record {digest_id} field digest_id is {digest.get('digest_id')!r}")
        key = digest.get("incident_key")
        if key not in incidents:
            raise ValueError(f"Digest {digest_id} field incident_key references unknown incident {key!r}")
        content = digest.get("content") or {}
        if digest.get("content_hash") != _content_hash(content):
            raise ValueError(
                f"Digest {digest_id} field content_hash does not match its canonical content; recompile rather than "
                f"editing a stored digest"
            )
        if int(digest.get("incident_revision") or 0) > int((incidents[key] or {}).get("revision") or 0):
            raise ValueError(
                f"Digest {digest_id} field incident_revision cannot exceed the incident revision "
                f"{(incidents[key] or {}).get('revision')!r}"
            )
        versions.setdefault(key, []).append(int(digest.get("digest_version") or 0))
    for key, values in versions.items():
        if sorted(values) != list(range(1, len(values) + 1)):
            raise ValueError(
                f"Incident {key} digest versions must be contiguous from 1; accepted values are "
                f"{list(range(1, len(values) + 1))}, got {sorted(values)}"
            )

    for relation_id, relation in relations.items():
        if relation.get("relation_id") != relation_id:
            raise ValueError(f"Graph relation record {relation_id} field relation_id is {relation.get('relation_id')!r}")
        for endpoint in ("from_node_id", "to_node_id"):
            node_id = relation.get(endpoint)
            if node_id not in nodes:
                raise ValueError(
                    f"Graph relation {relation_id} field {endpoint} references unknown node {node_id!r}; "
                    f"add the node first"
                )
        expected_inverse = INVERSE_RELATIONS.get(relation.get("relation_type"))
        if expected_inverse != relation.get("inverse_relation_type"):
            raise ValueError(
                f"Graph relation {relation_id} field inverse_relation_type must be {expected_inverse!r} for "
                f"relation_type {relation.get('relation_type')!r}, got {relation.get('inverse_relation_type')!r}"
            )

    for slug, article in articles.items():
        if article.get("slug") != slug:
            raise ValueError(f"Runbook article record {slug} field slug is {article.get('slug')!r}")
        for other in article.get("related_slugs") or []:
            if other not in articles:
                raise ValueError(
                    f"Runbook article {slug} field related_slugs references unknown slug {other!r}; "
                    f"accepted slugs are {sorted(articles)}"
                )
        if article.get("doc_type") == "postmortem" and not article.get("prior_incident_key"):
            raise ValueError(
                f"Runbook article {slug} field prior_incident_key must be kept for a postmortem"
            )


# --------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------


class IncidentHub:
    """Incident commander console for CascadePay production incident operations."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _now_text(self) -> str:
        return _fmt_instant(self._now())

    def _commit(self, candidate: MainModel) -> None:
        self.config = MainModel.model_validate(candidate.model_dump())

    def _lookup_incident(self, incident_key) -> Incident:
        key = _as_str(incident_key, "incident_key")
        incident = self.config.incidents.get(key)
        if incident is None:
            raise _ToolError(
                "not_found",
                f"Unknown incident_key {key!r}; call list_incidents to discover valid keys",
                "incident_key",
            )
        return incident

    def _entries_for(self, incident_key: str) -> List[TimelineEntry]:
        rows = [e for e in self.config.timeline_entries.values() if e.incident_key == incident_key]
        rows.sort(key=lambda e: (_instant_sort(e.happened_at), e.sequence))
        return rows

    def _references_for(self, incident_key: str) -> List[EvidenceReference]:
        rows = [r for r in self.config.evidence_references.values() if r.incident_key == incident_key]
        rows.sort(key=lambda r: (_instant_sort(r.recorded_at), r.reference_id))
        return rows

    def _digests_for(self, incident_key: str) -> List[IncidentDigest]:
        rows = [d for d in self.config.incident_digests.values() if d.incident_key == incident_key]
        rows.sort(key=lambda d: d.digest_version)
        return rows

    @staticmethod
    def _latest_sequence(state: MainModel, incident_key: str) -> int:
        values = [e.sequence for e in state.timeline_entries.values() if e.incident_key == incident_key]
        return max(values) if values else 0

    def _closure_gaps(self, incident: Incident) -> List[str]:
        gaps: List[str] = []
        digests = self._digests_for(incident.incident_key)
        latest = digests[-1] if digests else None
        sequence = self._latest_sequence(self.config, incident.incident_key)
        if (
            latest is None
            or latest.incident_revision != incident.revision
            or latest.timeline_through_sequence != sequence
        ):
            gaps.append("STALE_DIGEST")
        refs = self._references_for(incident.incident_key)
        for kind in REQUIRED_KINDS:
            if not any(r.reference_kind == kind and r.standing == "active" for r in refs):
                gaps.append(f"MISSING_ACTIVE_REFERENCE: {kind}")
        for ref in refs:
            if ref.reference_kind in REQUIRED_KINDS and ref.standing != "active":
                successor = self.config.evidence_references.get(ref.superseded_by_reference_id or "")
                if not (
                    successor is not None
                    and successor.standing == "active"
                    and successor.reference_kind == ref.reference_kind
                    and successor.incident_key == incident.incident_key
                ):
                    gaps.append(f"RETIRED_REFERENCE_WITHOUT_SUCCESSOR: {ref.reference_id}")
        for ref in refs:
            if ref.standing != "active" or ref.reference_kind not in WINDOWED_KINDS:
                continue
            if ref.applies_to_window_start is None and ref.applies_to_window_end is None:
                continue
            if (
                ref.applies_to_window_start != incident.impact_window_start
                or ref.applies_to_window_end != incident.impact_window_end
            ):
                gaps.append(f"WINDOW_MISMATCH: {ref.reference_id}")
        return gaps

    def _open_items(self, incident: Incident) -> List[str]:
        items: List[str] = []
        refs = self._references_for(incident.incident_key)
        for kind in REQUIRED_KINDS:
            if not any(r.reference_kind == kind and r.standing == "active" for r in refs):
                items.append(f"Awaiting an active {kind} reference")
        if incident.affected_merchant and not any(
            r.reference_kind == "merchant_notice" and r.standing == "active" for r in refs
        ):
            items.append(f"No active merchant_notice recorded for {incident.affected_merchant}")
        for ref in refs:
            if ref.reference_kind == "access_grant" and ref.standing == "active":
                items.append(f"Break-glass grant {ref.external_ref} is active and must be revoked after resolution")
        items.append("Incident is resolved" if incident.state == "resolved" else "Incident remains open")
        return items

    def _digest_is_stale(self, digest: IncidentDigest) -> bool:
        incident = self.config.incidents.get(digest.incident_key)
        if incident is None:
            return True
        latest_sequence = self._latest_sequence(self.config, digest.incident_key)
        return (
            digest.incident_revision != incident.revision
            or digest.timeline_through_sequence != latest_sequence
        )

    def _merchant_notice_warnings(self, incident: Incident) -> List[dict]:
        if not incident.affected_merchant:
            return []
        refs = self._references_for(incident.incident_key)
        if any(r.reference_kind == "merchant_notice" and r.standing == "active" for r in refs):
            return []
        return [
            {
                "code": "MISSING_MERCHANT_NOTICE",
                "message": f"No active merchant_notice reference is recorded for {incident.affected_merchant}.",
            }
        ]

    # ------------------------------------------------------------------
    # Serializers
    # ------------------------------------------------------------------

    @staticmethod
    def _incident_out(incident: Incident) -> dict:
        return {
            "incident_key": incident.incident_key,
            "incident_number": incident.incident_number,
            "title": incident.title,
            "severity": incident.severity,
            "service": incident.service,
            "cluster": incident.cluster,
            "suspected_change": incident.suspected_change,
            "suspect_principal": incident.suspect_principal,
            "affected_merchant": incident.affected_merchant,
            "detected_at": incident.detected_at,
            "opened_at": incident.opened_at,
            "impact_window_start": incident.impact_window_start,
            "impact_window_end": incident.impact_window_end,
            "state": incident.state,
            "summary": incident.summary,
            "hypothesis": incident.hypothesis,
            "root_cause": incident.root_cause,
            "resolution_summary": incident.resolution_summary,
            "revision": incident.revision,
            "resolved_at": incident.resolved_at,
            "resolved_digest_version": incident.resolved_digest_version,
            "reopen_count": incident.reopen_count,
            "resolution_history": [record.model_dump() for record in incident.resolution_history],
        }

    @staticmethod
    def _entry_out(entry: TimelineEntry) -> dict:
        return {
            "entry_id": entry.entry_id,
            "incident_key": entry.incident_key,
            "sequence": entry.sequence,
            "entry_type": entry.entry_type,
            "source_member": entry.source_member,
            "body": entry.body,
            "happened_at": entry.happened_at,
            "recorded_at": entry.recorded_at,
            "corrects_entry_id": entry.corrects_entry_id,
            "superseded_by_entry_id": entry.superseded_by_entry_id,
            "related_reference_ids": list(entry.related_reference_ids),
        }

    @staticmethod
    def _reference_out(reference: EvidenceReference) -> dict:
        return {
            "reference_id": reference.reference_id,
            "incident_key": reference.incident_key,
            "reference_kind": reference.reference_kind,
            "source_member": reference.source_member,
            "external_ref": reference.external_ref,
            "summary": reference.summary,
            "applies_to_window_start": reference.applies_to_window_start,
            "applies_to_window_end": reference.applies_to_window_end,
            "standing": reference.standing,
            "standing_changed_reason": reference.standing_changed_reason,
            "captured_at": reference.captured_at,
            "recorded_at": reference.recorded_at,
            "supersedes_reference_id": reference.supersedes_reference_id,
            "superseded_by_reference_id": reference.superseded_by_reference_id,
        }

    def _digest_out(self, digest: IncidentDigest) -> dict:
        return {
            "incident_key": digest.incident_key,
            "digest_id": digest.digest_id,
            "digest_version": digest.digest_version,
            "compiled_at": digest.compiled_at,
            "incident_revision": digest.incident_revision,
            "timeline_through_sequence": digest.timeline_through_sequence,
            "content_hash": digest.content_hash,
            "content": digest.content.model_dump(),
            "is_stale": self._digest_is_stale(digest),
        }

    @staticmethod
    def _next_entry_id(state: MainModel, incident_key: str, sequence: int) -> str:
        entry_id = f"tle-{incident_key}-{sequence:03d}"
        suffix = 1
        while entry_id in state.timeline_entries:
            entry_id = f"tle-{incident_key}-{sequence:03d}-{suffix:02d}"
            suffix += 1
        return entry_id

    @staticmethod
    def _next_reference_id(state: MainModel, incident_key: str) -> str:
        count = sum(1 for r in state.evidence_references.values() if r.incident_key == incident_key)
        index = count + 1
        reference_id = f"ref-{incident_key}-{index:03d}"
        while reference_id in state.evidence_references:
            index += 1
            reference_id = f"ref-{incident_key}-{index:03d}"
        return reference_id

    # ------------------------------------------------------------------
    # Incident lifecycle
    # ------------------------------------------------------------------

    @tool
    @_guarded
    def open_incident(
        self,
        title: str,
        service: str,
        cluster: str,
        severity: Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"],
        detected_at: str,
        impact_window_start: str,
        impact_window_end: str,
        incident_key: Optional[str] = None,
        suspected_change: Optional[str] = None,
        suspect_principal: Optional[str] = None,
        affected_merchant: Optional[str] = None,
        summary: Optional[str] = None,
        hypothesis: Optional[str] = None,
    ) -> dict:
        """Open a numbered production incident case and record its first timeline entry.

        Creates the case in state open at revision 1 with opened_at equal to the console clock,
        assigns the next local display number, and appends timeline sequence 1 of type opened.
        The case is the business key every other member cites; this tool grants no access and
        touches no peer record.

        Args:
            title: Human readable title; must not be empty.
            service: Affected service, for example checkout-edge.
            cluster: Affected production cluster, for example usw2-prod-01.
            severity: One of SEV-1, SEV-2, SEV-3, SEV-4.
            detected_at: UTC ISO-8601 detection instant at or before impact_window_start.
            impact_window_start: UTC ISO-8601 start of the shared impact window.
            impact_window_end: UTC ISO-8601 end of the shared impact window, after the start and not after the console clock.
            incident_key: Optional business key matching INC-YYYY-MMDD-NN; omitted means auto-allocate from the local date.
            suspected_change: Optional suspected change identifier such as CFG-2026-0720A.
            suspect_principal: Optional suspected integration principal such as MRC-API-0419.
            affected_merchant: Optional affected merchant name.
            summary: Optional short working summary.
            hypothesis: Optional initial working hypothesis.

        Returns:
            The created incident object plus a warnings list (SERVICE_NOT_IN_GRAPH or CLUSTER_NOT_IN_GRAPH
            when the knowledge graph has no such node). Use incident.incident_key for every later call.
        """
        title_value = _as_str(title, "title", max_len=300)
        service_value = _as_str(service, "service", max_len=120)
        cluster_value = _as_str(cluster, "cluster", max_len=120)
        if severity not in ("SEV-1", "SEV-2", "SEV-3", "SEV-4"):
            raise _ToolError("validation_error", "severity must be one of SEV-1, SEV-2, SEV-3, SEV-4", "severity")
        detected = _parse_instant(detected_at, "detected_at")
        window_start = _parse_instant(impact_window_start, "impact_window_start")
        window_end = _parse_instant(impact_window_end, "impact_window_end")
        now = self._now()
        if detected > window_start:
            raise _ToolError(
                "validation_error",
                "detected_at must be at or before impact_window_start",
                "detected_at",
            )
        if window_end <= window_start:
            raise _ToolError(
                "validation_error",
                "impact_window_end must be after impact_window_start",
                "impact_window_end",
            )
        if window_end > now:
            raise _ToolError(
                "validation_error",
                "impact_window_end must not be after the console clock (current_time)",
                "impact_window_end",
            )
        change_value = _as_optional_str(suspected_change, "suspected_change", max_len=120)
        principal_value = _as_optional_str(suspect_principal, "suspect_principal", max_len=120)
        merchant_value = _as_optional_str(affected_merchant, "affected_merchant", max_len=200)
        summary_value = _as_optional_str(summary, "summary", max_len=1000)
        hypothesis_value = _as_optional_str(hypothesis, "hypothesis", max_len=2000)

        if incident_key is None:
            local_now = now.astimezone(ZoneInfo(self.config.timezone))
            date_part = local_now.strftime("%Y-%m%d")
            sequence = 1
            candidate_key = f"INC-{date_part}-{sequence:02d}"
            while candidate_key in self.config.incidents:
                sequence += 1
                if sequence > 99:
                    raise _ToolError(
                        "conflict",
                        f"No free incident_key suffix remains for local date {date_part}",
                        "incident_key",
                    )
                candidate_key = f"INC-{date_part}-{sequence:02d}"
        else:
            candidate_key = _as_str(incident_key, "incident_key")
            if not re.match(INCIDENT_KEY_PATTERN, candidate_key):
                raise _ToolError(
                    "validation_error",
                    "incident_key must match INC-YYYY-MMDD-NN, for example INC-2026-0720-01",
                    "incident_key",
                )
            if candidate_key in self.config.incidents:
                raise _ToolError(
                    "conflict",
                    f"incident_key {candidate_key} already exists; read it with get_incident",
                    "incident_key",
                )

        numbers = [inc.incident_number for inc in self.config.incidents.values()]
        next_number = (max(numbers) + 1) if numbers else 1
        now_text = self._now_text()

        candidate = self.config.model_copy(deep=True)
        incident = Incident(
            incident_key=candidate_key,
            incident_number=next_number,
            title=title_value,
            severity=severity,
            service=service_value,
            cluster=cluster_value,
            suspected_change=change_value,
            suspect_principal=principal_value,
            affected_merchant=merchant_value,
            detected_at=_fmt_instant(detected),
            opened_at=now_text,
            impact_window_start=_fmt_instant(window_start),
            impact_window_end=_fmt_instant(window_end),
            state="open",
            summary=summary_value,
            hypothesis=hypothesis_value,
            revision=1,
        )
        candidate.incidents[candidate_key] = incident
        entry = TimelineEntry(
            entry_id=self._next_entry_id(candidate, candidate_key, 1),
            incident_key=candidate_key,
            sequence=1,
            entry_type="opened",
            source_member="IncidentHub",
            body=f"Incident opened for {service_value} on {cluster_value}",
            happened_at=now_text,
            recorded_at=now_text,
        )
        candidate.timeline_entries[entry.entry_id] = entry
        warnings: List[dict] = []
        if not any(
            node.node_kind == "service" and (node.name == service_value or node.node_id == f"service:{service_value}")
            for node in candidate.graph_nodes.values()
        ):
            warnings.append(
                {
                    "code": "SERVICE_NOT_IN_GRAPH",
                    "message": f"Service {service_value} is not a node of the service-dependency graph.",
                }
            )
        if not any(
            node.node_kind == "cluster" and (node.name == cluster_value or node.node_id == f"cluster:{cluster_value}")
            for node in candidate.graph_nodes.values()
        ):
            warnings.append(
                {
                    "code": "CLUSTER_NOT_IN_GRAPH",
                    "message": f"Cluster {cluster_value} is not a node of the service-dependency graph.",
                }
            )
        self._commit(candidate)
        return {"incident": self._incident_out(self.config.incidents[candidate_key]), "warnings": warnings}

    @tool
    @_guarded
    def get_incident(self, incident_key: str) -> dict:
        """Read one incident case with its evidence grouped by kind, latest digest and closure gaps.

        Read-only: nothing about the case, its references or its digests changes.

        Args:
            incident_key: Business key returned by open_incident or list_incidents.

        Returns:
            incident (all case fields including revision and resolution_history), references_by_kind grouped by
            reference_kind, latest_digest (version, compiled_at, incident_revision, is_stale; null before the first
            compile), timeline_count, blocking_gaps, and warnings for a missing merchant notice.
        """
        incident = self._lookup_incident(incident_key)
        grouped: Dict[str, List[dict]] = {}
        for reference in self._references_for(incident.incident_key):
            grouped.setdefault(reference.reference_kind, []).append(self._reference_out(reference))
        digests = self._digests_for(incident.incident_key)
        latest_digest = None
        if digests:
            latest = digests[-1]
            latest_digest = {
                "digest_version": latest.digest_version,
                "digest_id": latest.digest_id,
                "compiled_at": latest.compiled_at,
                "incident_revision": latest.incident_revision,
                "timeline_through_sequence": latest.timeline_through_sequence,
                "is_stale": self._digest_is_stale(latest),
            }
        return {
            "incident": self._incident_out(incident),
            "references_by_kind": grouped,
            "latest_digest": latest_digest,
            "timeline_count": len(self._entries_for(incident.incident_key)),
            "blocking_gaps": self._closure_gaps(incident),
            "warnings": self._merchant_notice_warnings(incident),
        }

    @tool
    @_guarded
    def list_incidents(
        self,
        state: Optional[Literal["open", "resolved"]] = None,
        service: Optional[str] = None,
        severity: Optional[Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"]] = None,
        opened_after: Optional[str] = None,
        opened_before: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List incident cases with filters so an operator can discover keys without knowing them.

        Read-only; returns the current case table ordered by incident_number ascending.

        Args:
            state: Optional exact state filter, open or resolved.
            service: Optional exact service filter.
            severity: Optional exact severity filter SEV-1..SEV-4.
            opened_after: Optional inclusive opened_at lower bound as a UTC ISO-8601 instant.
            opened_before: Optional inclusive opened_at upper bound as a UTC ISO-8601 instant.
            limit: Page size between 1 and 100; default 20.
            offset: Number of matching rows to skip; default 0.

        Returns:
            incidents (summary rows with key, number, title, severity, service, cluster, state, opened_at,
            impact window, revision, resolved_at), total before pagination, limit and offset. Empty at opening.
        """
        if state is not None and state not in ("open", "resolved"):
            raise _ToolError("validation_error", "state must be open or resolved", "state")
        if severity is not None and severity not in ("SEV-1", "SEV-2", "SEV-3", "SEV-4"):
            raise _ToolError("validation_error", "severity must be one of SEV-1, SEV-2, SEV-3, SEV-4", "severity")
        service_value = _as_optional_str(service, "service", max_len=120)
        lower = _parse_instant(opened_after, "opened_after") if opened_after is not None else None
        upper = _parse_instant(opened_before, "opened_before") if opened_before is not None else None
        page_size = _as_int(limit, "limit", minimum=1, maximum=100)
        skip = _as_int(offset, "offset", minimum=0)

        rows = sorted(self.config.incidents.values(), key=lambda inc: inc.incident_number)
        filtered: List[dict] = []
        for incident in rows:
            if state is not None and incident.state != state:
                continue
            if service_value is not None and incident.service != service_value:
                continue
            if severity is not None and incident.severity != severity:
                continue
            opened = _instant_sort(incident.opened_at)
            if lower is not None and opened < lower:
                continue
            if upper is not None and opened > upper:
                continue
            filtered.append(
                {
                    "incident_key": incident.incident_key,
                    "incident_number": incident.incident_number,
                    "title": incident.title,
                    "severity": incident.severity,
                    "service": incident.service,
                    "cluster": incident.cluster,
                    "state": incident.state,
                    "opened_at": incident.opened_at,
                    "impact_window_start": incident.impact_window_start,
                    "impact_window_end": incident.impact_window_end,
                    "revision": incident.revision,
                    "resolved_at": incident.resolved_at,
                }
            )
        return {
            "incidents": filtered[skip : skip + page_size],
            "total": len(filtered),
            "limit": page_size,
            "offset": skip,
        }

    @tool
    @_guarded
    def update_incident(
        self,
        incident_key: str,
        severity: Optional[Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"]] = None,
        title: Optional[str] = None,
        summary: Optional[str] = None,
        hypothesis: Optional[str] = None,
        suspected_change: Optional[str] = None,
        suspect_principal: Optional[str] = None,
        affected_merchant: Optional[str] = None,
        impact_window_start: Optional[str] = None,
        impact_window_end: Optional[str] = None,
        change_reason: Optional[str] = None,
    ) -> dict:
        """Correct the mutable case fields of an open incident, including its shared impact window.

        Only an open case can be updated; a resolved case must be reopened first. Omitted fields are left
        unchanged. Changing either impact window bound requires change_reason and appends an automatic
        impact_update timeline entry naming the old and new window. Every accepted call bumps revision.

        Args:
            incident_key: Business key of the open incident.
            severity: Optional replacement severity SEV-1..SEV-4.
            title: Optional replacement non-empty title.
            summary: Optional replacement working summary.
            hypothesis: Optional replacement working hypothesis.
            suspected_change: Optional replacement suspected change identifier.
            suspect_principal: Optional replacement suspect integration principal key.
            affected_merchant: Optional replacement affected merchant name.
            impact_window_start: Optional replacement UTC window start; requires change_reason.
            impact_window_end: Optional replacement UTC window end; requires change_reason, after the start and not after the console clock.
            change_reason: Required explanation when either window bound changes; supplying it without a window change is refused.

        Returns:
            incident (key, revision, impact window, state) plus timeline_entry (only for a window change).
            Recompile the digest afterwards before resolving.
        """
        incident = self._lookup_incident(incident_key)
        if incident.state != "open":
            raise _ToolError(
                "invalid_state",
                "Resolved incidents must be reopened before update",
                "incident_key",
            )
        updates: Dict[str, object] = {}
        if severity is not None:
            if severity not in ("SEV-1", "SEV-2", "SEV-3", "SEV-4"):
                raise _ToolError("validation_error", "severity must be one of SEV-1, SEV-2, SEV-3, SEV-4", "severity")
            updates["severity"] = severity
        if title is not None:
            updates["title"] = _as_str(title, "title", max_len=300)
        if summary is not None:
            updates["summary"] = _as_str(summary, "summary", max_len=1000, allow_blank=True)
        if hypothesis is not None:
            updates["hypothesis"] = _as_str(hypothesis, "hypothesis", max_len=2000, allow_blank=True)
        if suspected_change is not None:
            updates["suspected_change"] = _as_str(suspected_change, "suspected_change", max_len=120, allow_blank=True)
        if suspect_principal is not None:
            updates["suspect_principal"] = _as_str(
                suspect_principal, "suspect_principal", max_len=120, allow_blank=True
            )
        if affected_merchant is not None:
            updates["affected_merchant"] = _as_str(
                affected_merchant, "affected_merchant", max_len=200, allow_blank=True
            )
        window_changed = impact_window_start is not None or impact_window_end is not None
        if not updates and not window_changed:
            raise _ToolError("validation_error", "At least one mutable field must be supplied", None)
        reason_value: Optional[str] = None
        if window_changed:
            if change_reason is None or not str(change_reason).strip():
                raise _ToolError(
                    "validation_error",
                    "change_reason is required when either impact window bound changes",
                    "change_reason",
                )
            reason_value = _as_str(change_reason, "change_reason", max_len=500)
        elif change_reason is not None:
            raise _ToolError(
                "validation_error",
                "change_reason was supplied without an impact window change and would be unused",
                "change_reason",
            )

        new_start_text = incident.impact_window_start
        new_end_text = incident.impact_window_end
        if impact_window_start is not None:
            new_start_text = _fmt_instant(_parse_instant(impact_window_start, "impact_window_start"))
        if impact_window_end is not None:
            new_end_text = _fmt_instant(_parse_instant(impact_window_end, "impact_window_end"))
        if window_changed:
            start_dt = _instant_sort(new_start_text)
            end_dt = _instant_sort(new_end_text)
            detected = _instant_sort(incident.detected_at)
            now = self._now()
            if detected > start_dt:
                raise _ToolError(
                    "validation_error",
                    f"impact_window_start must be at or after detected_at {incident.detected_at}",
                    "impact_window_start",
                )
            if end_dt <= start_dt:
                raise _ToolError(
                    "validation_error",
                    "impact_window_end must be after impact_window_start",
                    "impact_window_end",
                )
            if end_dt > now:
                raise _ToolError(
                    "validation_error",
                    "impact_window_end must not be after the console clock (current_time)",
                    "impact_window_end",
                )

        candidate = self.config.model_copy(deep=True)
        target = candidate.incidents[incident.incident_key]
        for field, value in updates.items():
            setattr(target, field, value)
        timeline_entry: Optional[dict] = None
        if window_changed:
            old_start, old_end = incident.impact_window_start, incident.impact_window_end
            target.impact_window_start = new_start_text
            target.impact_window_end = new_end_text
            now_text = self._now_text()
            sequence = self._latest_sequence(candidate, incident.incident_key) + 1
            entry = TimelineEntry(
                entry_id=self._next_entry_id(candidate, incident.incident_key, sequence),
                incident_key=incident.incident_key,
                sequence=sequence,
                entry_type="impact_update",
                source_member="IncidentHub",
                body=(
                    f"Impact window changed from {old_start}/{old_end} to {new_start_text}/{new_end_text}; "
                    f"reason: {reason_value}"
                ),
                happened_at=now_text,
                recorded_at=now_text,
            )
            candidate.timeline_entries[entry.entry_id] = entry
            timeline_entry = self._entry_out(entry)
        target.revision = incident.revision + 1
        self._commit(candidate)
        updated = self.config.incidents[incident.incident_key]
        return {
            "incident": {
                "incident_key": updated.incident_key,
                "revision": updated.revision,
                "title": updated.title,
                "severity": updated.severity,
                "state": updated.state,
                "summary": updated.summary,
                "hypothesis": updated.hypothesis,
                "suspected_change": updated.suspected_change,
                "suspect_principal": updated.suspect_principal,
                "affected_merchant": updated.affected_merchant,
                "impact_window_start": updated.impact_window_start,
                "impact_window_end": updated.impact_window_end,
            },
            "timeline_entry": timeline_entry,
        }

    @tool
    @_guarded
    def append_timeline_entry(
        self,
        incident_key: str,
        entry_type: Literal[
            "opened",
            "investigating",
            "hypothesis",
            "containment",
            "remediation",
            "verification",
            "communication",
            "impact_update",
            "state_change",
            "note",
        ],
        body: str,
        happened_at: Optional[str] = None,
        source_member: Literal["IncidentHub", "AccessGate", "ForensicBox", "TelemetryCalc", "AlertBridge"] = "IncidentHub",
        related_reference_ids: Optional[List[str]] = None,
        corrects_entry_id: Optional[str] = None,
    ) -> dict:
        """Append an immutable typed observation, hypothesis, decision or correction to an open incident.

        Entries are never edited: a correction is a new entry whose corrects_entry_id names the original,
        which stays readable and is marked superseded_by_entry_id. Appending bumps revision and therefore
        makes earlier digests stale.

        Args:
            incident_key: Business key of the open incident.
            entry_type: One of opened, investigating, hypothesis, containment, remediation, verification,
                communication, impact_update, state_change, note.
            body: Observation text, 1 to 4000 characters.
            happened_at: Optional UTC occurrence instant, backdatable to detected_at but never after the console clock; defaults to now.
            source_member: Contributing member, IncidentHub by default.
            related_reference_ids: Optional existing evidence reference ids of the same incident to link.
            corrects_entry_id: Optional earlier same-incident entry this entry corrects.

        Returns:
            timeline_entry (entry_id, sequence, correction links, related_reference_ids) and incident_revision.
        """
        incident = self._lookup_incident(incident_key)
        if incident.state != "open":
            raise _ToolError(
                "invalid_state",
                "Resolved incidents must be reopened before new timeline entries",
                "incident_key",
            )
        if entry_type not in (
            "opened",
            "investigating",
            "hypothesis",
            "containment",
            "remediation",
            "verification",
            "communication",
            "impact_update",
            "state_change",
            "note",
        ):
            raise _ToolError("validation_error", "entry_type is not a known entry type", "entry_type")
        if source_member not in ("IncidentHub", "AccessGate", "ForensicBox", "TelemetryCalc", "AlertBridge"):
            raise _ToolError("validation_error", "source_member is not a known member", "source_member")
        body_value = _as_str(body, "body", max_len=4000)
        now = self._now()
        now_text = self._now_text()
        if happened_at is None:
            happened_text = now_text
        else:
            happened = _parse_instant(happened_at, "happened_at")
            if happened > now:
                raise _ToolError(
                    "validation_error",
                    "happened_at cannot be after the console clock (current_time)",
                    "happened_at",
                )
            if happened < _instant_sort(incident.detected_at):
                raise _ToolError(
                    "validation_error",
                    f"happened_at cannot be before detected_at {incident.detected_at}",
                    "happened_at",
                )
            happened_text = _fmt_instant(happened)

        linked: List[str] = []
        if related_reference_ids is not None:
            if not isinstance(related_reference_ids, list):
                raise _ToolError("validation_error", "related_reference_ids must be a list of strings", "related_reference_ids")
            for ref_id in related_reference_ids:
                value = _as_str(ref_id, "related_reference_ids")
                reference = self.config.evidence_references.get(value)
                if reference is None or reference.incident_key != incident.incident_key:
                    raise _ToolError(
                        "not_found",
                        f"related_reference_ids contains {value!r}, which is not a reference of {incident.incident_key}",
                        "related_reference_ids",
                    )
                if value not in linked:
                    linked.append(value)

        corrected: Optional[TimelineEntry] = None
        if corrects_entry_id is not None:
            correct_key = _as_str(corrects_entry_id, "corrects_entry_id")
            corrected = self.config.timeline_entries.get(correct_key)
            if corrected is None or corrected.incident_key != incident.incident_key:
                raise _ToolError(
                    "not_found",
                    f"corrects_entry_id {correct_key!r} is not a timeline entry of {incident.incident_key}",
                    "corrects_entry_id",
                )
            if corrected.superseded_by_entry_id is not None:
                raise _ToolError(
                    "conflict",
                    f"corrects_entry_id {correct_key!r} has already been corrected by "
                    f"{corrected.superseded_by_entry_id!r}",
                    "corrects_entry_id",
                )

        candidate = self.config.model_copy(deep=True)
        sequence = self._latest_sequence(candidate, incident.incident_key) + 1
        entry = TimelineEntry(
            entry_id=self._next_entry_id(candidate, incident.incident_key, sequence),
            incident_key=incident.incident_key,
            sequence=sequence,
            entry_type=entry_type,
            source_member=source_member,
            body=body_value,
            happened_at=happened_text,
            recorded_at=now_text,
            corrects_entry_id=corrected.entry_id if corrected is not None else None,
            related_reference_ids=linked,
        )
        candidate.timeline_entries[entry.entry_id] = entry
        if corrected is not None:
            candidate.timeline_entries[corrected.entry_id].superseded_by_entry_id = entry.entry_id
        target = candidate.incidents[incident.incident_key]
        target.revision = incident.revision + 1
        self._commit(candidate)
        return {
            "timeline_entry": self._entry_out(self.config.timeline_entries[entry.entry_id]),
            "incident_revision": self.config.incidents[incident.incident_key].revision,
        }

    @tool
    @_guarded
    def list_timeline_entries(
        self,
        incident_key: str,
        since_sequence: Optional[int] = None,
        entry_type: Optional[
            Literal[
                "opened",
                "investigating",
                "hypothesis",
                "containment",
                "remediation",
                "verification",
                "communication",
                "impact_update",
                "state_change",
                "note",
            ]
        ] = None,
        order: Literal["asc", "desc"] = "asc",
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read the append-only incident timeline in occurrence order.

        Read-only. Entries sort by happened_at then sequence; corrections stay visible next to the entry
        they correct.

        Args:
            incident_key: Business key of the incident.
            since_sequence: Optional exclusive lower sequence bound.
            entry_type: Optional exact entry-type filter.
            order: asc (default) or desc by occurrence instant.
            limit: Page size between 1 and 200; default 50.
            offset: Number of matching entries to skip; default 0.

        Returns:
            entries (each with entry_id, sequence, entry_type, source_member, body, happened_at, correction
            links and related_reference_ids), total before pagination, limit and offset.
        """
        incident = self._lookup_incident(incident_key)
        if order not in ("asc", "desc"):
            raise _ToolError("validation_error", "order must be asc or desc", "order")
        threshold = _as_int(since_sequence, "since_sequence", minimum=1) if since_sequence is not None else None
        page_size = _as_int(limit, "limit", minimum=1, maximum=200)
        skip = _as_int(offset, "offset", minimum=0)
        rows = self._entries_for(incident.incident_key)
        filtered = [
            entry
            for entry in rows
            if (threshold is None or entry.sequence > threshold)
            and (entry_type is None or entry.entry_type == entry_type)
        ]
        if order == "desc":
            filtered = list(reversed(filtered))
        return {
            "entries": [self._entry_out(entry) for entry in filtered[skip : skip + page_size]],
            "total": len(filtered),
            "limit": page_size,
            "offset": skip,
        }

    # ------------------------------------------------------------------
    # Evidence references
    # ------------------------------------------------------------------

    @tool
    @_guarded
    def record_mitigation_reference(
        self,
        incident_key: str,
        reference_kind: Literal[
            "access_containment",
            "access_grant",
            "forensic_diagnostic_run",
            "forensic_patch",
            "impact_calculation",
            "merchant_notice",
            "status_advisory",
        ],
        external_ref: str,
        summary: Optional[str] = None,
        applies_to_window_start: Optional[str] = None,
        applies_to_window_end: Optional[str] = None,
        captured_at: Optional[str] = None,
        supersedes_reference_id: Optional[str] = None,
    ) -> dict:
        """Link an opaque peer-owned record to an open incident as typed evidence.

        The kind fixes the source member; the external reference is never parsed, so peer internals are not
        restated. impact_calculation and status_advisory must carry the window the peer record covers; any
        other kind must omit it. A new reference is active and bumps revision; an automatic typed timeline
        entry cites it.

        Args:
            incident_key: Business key of the open incident.
            reference_kind: One of access_containment, access_grant, forensic_diagnostic_run, forensic_patch,
                impact_calculation, merchant_notice, status_advisory.
            external_ref: Opaque peer-owned business key, 1 to 128 characters, no whitespace.
            summary: Optional short claim about the peer record, at most 500 characters.
            applies_to_window_start: Required for impact_calculation and status_advisory; UTC window start.
            applies_to_window_end: Required for impact_calculation and status_advisory; UTC window end, after the start and not after the console clock.
            captured_at: Optional UTC capture instant; defaults to now and cannot be in the future.
            supersedes_reference_id: Optional same-kind prior reference of this incident that has no successor yet.

        Returns:
            reference (local id, kind, source_member, external_ref, standing, supersession links), the automatic
            timeline_entry, and incident_revision.
        """
        incident = self._lookup_incident(incident_key)
        if incident.state != "open":
            raise _ToolError(
                "invalid_state",
                "Resolved incidents must be reopened before recording new evidence",
                "incident_key",
            )
        if reference_kind not in KIND_SOURCE_MEMBER:
            raise _ToolError("validation_error", "reference_kind is not a known kind", "reference_kind")
        external_value = _as_str(external_ref, "external_ref", max_len=128)
        if re.search(r"\s", external_value):
            raise _ToolError(
                "validation_error",
                "external_ref must not contain whitespace",
                "external_ref",
            )
        if len(external_value.strip()) == 0:
            raise _ToolError("validation_error", "external_ref must not be empty", "external_ref")
        summary_value = _as_optional_str(summary, "summary", max_len=500)
        now = self._now()
        now_text = self._now_text()
        if captured_at is None:
            captured_text = now_text
        else:
            captured = _parse_instant(captured_at, "captured_at")
            if captured > now:
                raise _ToolError(
                    "validation_error",
                    "captured_at cannot be after the console clock (current_time)",
                    "captured_at",
                )
            captured_text = _fmt_instant(captured)

        windowed = reference_kind in WINDOWED_KINDS
        window_start_text: Optional[str] = None
        window_end_text: Optional[str] = None
        if windowed:
            if applies_to_window_start is None or applies_to_window_end is None:
                raise _ToolError(
                    "validation_error",
                    f"applies_to_window_start and applies_to_window_end are required for {reference_kind}",
                    "applies_to_window_start",
                )
            start_dt = _parse_instant(applies_to_window_start, "applies_to_window_start")
            end_dt = _parse_instant(applies_to_window_end, "applies_to_window_end")
            if end_dt <= start_dt:
                raise _ToolError(
                    "validation_error",
                    "applies_to_window_end must be after applies_to_window_start",
                    "applies_to_window_end",
                )
            if end_dt > now:
                raise _ToolError(
                    "validation_error",
                    "applies_to_window_end must not be after the console clock (current_time)",
                    "applies_to_window_end",
                )
            window_start_text = _fmt_instant(start_dt)
            window_end_text = _fmt_instant(end_dt)
        elif applies_to_window_start is not None or applies_to_window_end is not None:
            raise _ToolError(
                "validation_error",
                f"applies_to_window_start and applies_to_window_end must be null for {reference_kind}",
                "applies_to_window_start",
            )

        previous: Optional[EvidenceReference] = None
        if supersedes_reference_id is not None:
            prior_key = _as_str(supersedes_reference_id, "supersedes_reference_id")
            previous = self.config.evidence_references.get(prior_key)
            if previous is None or previous.incident_key != incident.incident_key:
                raise _ToolError(
                    "not_found",
                    f"supersedes_reference_id {prior_key!r} is not a reference of {incident.incident_key}",
                    "supersedes_reference_id",
                )
            if previous.reference_kind != reference_kind:
                raise _ToolError(
                    "conflict",
                    f"supersedes_reference_id must be the same kind {reference_kind}; "
                    f"{prior_key!r} is {previous.reference_kind}",
                    "supersedes_reference_id",
                )
            if previous.superseded_by_reference_id is not None:
                raise _ToolError(
                    "conflict",
                    f"supersedes_reference_id {prior_key!r} already has a successor "
                    f"{previous.superseded_by_reference_id!r}",
                    "supersedes_reference_id",
                )

        for existing in self._references_for(incident.incident_key):
            if (
                existing.reference_kind == reference_kind
                and existing.external_ref == external_value
                and existing.standing == "active"
            ):
                raise _ToolError(
                    "conflict",
                    f"an active {reference_kind} reference with external_ref {external_value!r} already exists "
                    f"({existing.reference_id})",
                    "external_ref",
                )

        candidate = self.config.model_copy(deep=True)
        reference_id = self._next_reference_id(candidate, incident.incident_key)
        reference = EvidenceReference(
            reference_id=reference_id,
            incident_key=incident.incident_key,
            reference_kind=reference_kind,
            source_member=KIND_SOURCE_MEMBER[reference_kind],
            external_ref=external_value,
            summary=summary_value,
            applies_to_window_start=window_start_text,
            applies_to_window_end=window_end_text,
            standing="active",
            captured_at=captured_text,
            recorded_at=now_text,
            supersedes_reference_id=previous.reference_id if previous is not None else None,
        )
        candidate.evidence_references[reference_id] = reference
        if previous is not None:
            prior = candidate.evidence_references[previous.reference_id]
            prior.standing = "superseded"
            prior.standing_changed_reason = f"Superseded by {reference_id} ({external_value})"
            prior.superseded_by_reference_id = reference_id
        sequence = self._latest_sequence(candidate, incident.incident_key) + 1
        entry = TimelineEntry(
            entry_id=self._next_entry_id(candidate, incident.incident_key, sequence),
            incident_key=incident.incident_key,
            sequence=sequence,
            entry_type=KIND_ENTRY_TYPE[reference_kind],
            source_member=KIND_SOURCE_MEMBER[reference_kind],
            body=f"Recorded {reference_kind} reference {external_value}",
            happened_at=now_text,
            recorded_at=now_text,
            related_reference_ids=[reference_id],
        )
        candidate.timeline_entries[entry.entry_id] = entry
        candidate.incidents[incident.incident_key].revision = incident.revision + 1
        self._commit(candidate)
        return {
            "reference": self._reference_out(self.config.evidence_references[reference_id]),
            "timeline_entry": self._entry_out(self.config.timeline_entries[entry.entry_id]),
            "incident_revision": self.config.incidents[incident.incident_key].revision,
        }

    @tool
    @_guarded
    def update_reference_standing(
        self,
        incident_key: str,
        reference_id: str,
        standing: Literal["superseded", "withdrawn", "revoked", "voided", "failed"],
        reason: str,
    ) -> dict:
        """Retire an active peer evidence reference that no longer stands.

        Standing moves one way only: a retired reference is never reactivated, it can only be replaced by a new
        same-kind reference recorded with supersedes_reference_id. Retiring a required kind leaves a closure gap.
        The reference stays readable and revision bumps by one.

        Args:
            incident_key: Business key of the open incident.
            reference_id: Local reference id returned by record_mitigation_reference.
            standing: One of superseded, withdrawn, revoked, voided, failed; active is refused.
            reason: Why the reference no longer stands; stored as standing_changed_reason.

        Returns:
            reference (id, kind, standing, standing_changed_reason, supersession links) and incident_revision.
            Recompile the digest before resolving.
        """
        incident = self._lookup_incident(incident_key)
        if incident.state != "open":
            raise _ToolError(
                "invalid_state",
                "Resolved incidents must be reopened before changing reference standing",
                "incident_key",
            )
        if standing not in ("superseded", "withdrawn", "revoked", "voided", "failed"):
            raise _ToolError(
                "validation_error",
                "standing must be superseded, withdrawn, revoked, voided or failed; an active reference cannot be re-activated",
                "standing",
            )
        reason_value = _as_str(reason, "reason", max_len=500)
        key = _as_str(reference_id, "reference_id")
        reference = self.config.evidence_references.get(key)
        if reference is None or reference.incident_key != incident.incident_key:
            raise _ToolError(
                "not_found",
                f"reference_id {key!r} is not a reference of {incident.incident_key}",
                "reference_id",
            )
        if reference.standing != "active":
            raise _ToolError(
                "invalid_state",
                f"Only an active reference can be retired; {key!r} is already {reference.standing}",
                "reference_id",
            )
        candidate = self.config.model_copy(deep=True)
        target = candidate.evidence_references[key]
        target.standing = standing
        target.standing_changed_reason = reason_value
        candidate.incidents[incident.incident_key].revision = incident.revision + 1
        self._commit(candidate)
        return {
            "reference": self._reference_out(self.config.evidence_references[key]),
            "incident_revision": self.config.incidents[incident.incident_key].revision,
        }

    # ------------------------------------------------------------------
    # Digests
    # ------------------------------------------------------------------

    @tool
    @_guarded
    def compile_incident_digest(self, incident_key: str) -> dict:
        """Compile a new immutable context digest version for an incident, in either state.

        Compilation snapshots the current incident revision, the whole timeline and every evidence reference
        with its standing; it never changes the incident revision and never edits an earlier digest. Compile
        after the last evidence change so resolve_incident sees a fresh digest.

        Args:
            incident_key: Business key of the incident to snapshot.

        Returns:
            The new digest: digest_version, compiled_at, incident_revision, timeline_through_sequence,
            content_hash (SHA-256 of canonical content), content sections and is_stale (false at creation).
        """
        incident = self._lookup_incident(incident_key)
        entries = self._entries_for(incident.incident_key)
        references = self._references_for(incident.incident_key)
        evidence: Dict[str, List[DigestEvidenceRow]] = {}
        for reference in references:
            evidence.setdefault(reference.reference_kind, []).append(
                DigestEvidenceRow(
                    reference_id=reference.reference_id,
                    reference_kind=reference.reference_kind,
                    source_member=reference.source_member,
                    external_ref=reference.external_ref,
                    standing=reference.standing,
                    summary=reference.summary,
                    applies_to_window_start=reference.applies_to_window_start,
                    applies_to_window_end=reference.applies_to_window_end,
                )
            )
        content = DigestContent(
            header=DigestHeader(
                incident_key=incident.incident_key,
                incident_number=incident.incident_number,
                title=incident.title,
                severity=incident.severity,
                service=incident.service,
                cluster=incident.cluster,
                state=incident.state,
                revision=incident.revision,
            ),
            impact_window=DigestWindow(start=incident.impact_window_start, end=incident.impact_window_end),
            hypothesis=incident.hypothesis,
            timeline=[
                DigestTimelineRow(
                    sequence=entry.sequence,
                    entry_id=entry.entry_id,
                    entry_type=entry.entry_type,
                    source_member=entry.source_member,
                    happened_at=entry.happened_at,
                    body=entry.body,
                )
                for entry in entries
            ],
            evidence=evidence,
            open_items=self._open_items(incident),
            blocking_gaps=self._closure_gaps(incident),
        )
        digests = self._digests_for(incident.incident_key)
        version = (digests[-1].digest_version + 1) if digests else 1
        payload = content.model_dump()
        digest = IncidentDigest(
            digest_id=f"dig-{incident.incident_key}-v{version:03d}",
            incident_key=incident.incident_key,
            digest_version=version,
            compiled_at=self._now_text(),
            incident_revision=incident.revision,
            timeline_through_sequence=max((entry.sequence for entry in entries), default=0),
            content_hash=_content_hash(payload),
            content=content,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.incident_digests[digest.digest_id] = digest
        self._commit(candidate)
        return self._digest_out(self.config.incident_digests[digest.digest_id])

    @tool
    @_guarded
    def get_incident_digest(self, incident_key: str, digest_version: Optional[int] = None) -> dict:
        """Read one immutable digest version, or the latest, with its freshness computed now.

        Read-only: freshness is computed into the response and never persisted.

        Args:
            incident_key: Business key of the incident.
            digest_version: Optional exact digest version; omitted means the latest compiled version.

        Returns:
            The digest (digest_version, compiled_at, incident_revision, timeline_through_sequence, content_hash,
            content sections) plus is_stale, which is true when the digest no longer covers the current
            incident revision and timeline sequence.
        """
        incident = self._lookup_incident(incident_key)
        digests = self._digests_for(incident.incident_key)
        if not digests:
            raise _ToolError(
                "not_found",
                f"No digest has been compiled for {incident.incident_key}; call compile_incident_digest",
                "digest_version",
            )
        if digest_version is None:
            digest = digests[-1]
        else:
            version = _as_int(digest_version, "digest_version", minimum=1)
            matches = [row for row in digests if row.digest_version == version]
            if not matches:
                raise _ToolError(
                    "not_found",
                    f"Unknown digest_version {version} for incident {incident.incident_key}; "
                    f"known versions are {[row.digest_version for row in digests]}",
                    "digest_version",
                )
            digest = matches[0]
        return self._digest_out(digest)

    # ------------------------------------------------------------------
    # Resolution
    # ------------------------------------------------------------------

    @tool
    @_guarded
    def resolve_incident(
        self,
        incident_key: str,
        resolution_summary: str,
        root_cause: Optional[str] = None,
    ) -> dict:
        """Resolve an open incident only when a fresh digest and standing peer evidence support closure.

        Closure requires a digest compiled at the current revision and timeline sequence, an active reference for
        access_containment, forensic_patch, impact_calculation and status_advisory, no retired required-kind
        reference without an active same-kind successor, and window-bearing active references that match the
        current impact window. On success the case becomes resolved, the resolution is appended to
        resolution_history and a state_change entry is appended.

        Args:
            incident_key: Business key of the open incident.
            resolution_summary: Resolution narrative, 20 to 4000 characters.
            root_cause: Optional root cause narrative stored with this resolution.

        Returns:
            incident (state, revision, resolved_at, resolved_digest_version, resolution_summary, root_cause,
            reopen_count, resolution_history) plus warnings (MISSING_MERCHANT_NOTICE when the affected merchant
            has no active merchant notice, which does not block closure).
        """
        incident = self._lookup_incident(incident_key)
        if incident.state != "open":
            raise _ToolError("invalid_state", "Only an open incident can be resolved", "incident_key")
        summary_value = _as_str(resolution_summary, "resolution_summary", max_len=4000)
        if len(summary_value.strip()) < 20:
            raise _ToolError(
                "validation_error",
                "resolution_summary must be at least 20 characters",
                "resolution_summary",
            )
        root_value = _as_optional_str(root_cause, "root_cause", max_len=4000)
        gaps = self._closure_gaps(incident)
        if gaps:
            raise _ToolError(
                "closure_blocked",
                "Closure blocked by: " + "; ".join(gaps),
                "incident_key",
            )
        digests = self._digests_for(incident.incident_key)
        digest_version = digests[-1].digest_version
        now_text = self._now_text()
        candidate = self.config.model_copy(deep=True)
        sequence = self._latest_sequence(candidate, incident.incident_key) + 1
        entry = TimelineEntry(
            entry_id=self._next_entry_id(candidate, incident.incident_key, sequence),
            incident_key=incident.incident_key,
            sequence=sequence,
            entry_type="state_change",
            source_member="IncidentHub",
            body=f"Incident resolved: {summary_value}",
            happened_at=now_text,
            recorded_at=now_text,
        )
        candidate.timeline_entries[entry.entry_id] = entry
        target = candidate.incidents[incident.incident_key]
        target.state = "resolved"
        target.resolved_at = now_text
        target.resolved_digest_version = digest_version
        target.resolution_summary = summary_value
        target.root_cause = root_value
        target.revision = incident.revision + 1
        target.resolution_history.append(
            ResolutionRecord(
                resolution_summary=summary_value,
                root_cause=root_value,
                resolved_at=now_text,
                digest_version=digest_version,
            )
        )
        warnings = self._merchant_notice_warnings(incident)
        self._commit(candidate)
        return {"incident": self._incident_out(self.config.incidents[incident.incident_key]), "warnings": warnings}

    @tool
    @_guarded
    def reopen_incident(self, incident_key: str, reason: str) -> dict:
        """Reopen a resolved incident when late telemetry or failed validation changes the basis.

        Prior timeline entries, references and digest versions are preserved, the prior resolution stays readable
        in resolution_history, and the reopened case must compile a new fresh digest and satisfy every closure
        condition again before it can be resolved.

        Args:
            incident_key: Business key of the resolved incident.
            reason: Reopen reason, 20 to 4000 characters; quoted in the appended state_change entry.

        Returns:
            incident (state open, revision, cleared resolution fields, incremented reopen_count,
            resolution_history) and the appended timeline_entry.
        """
        incident = self._lookup_incident(incident_key)
        if incident.state != "resolved":
            raise _ToolError("invalid_state", "Only a resolved incident can be reopened", "incident_key")
        reason_value = _as_str(reason, "reason", max_len=4000)
        if len(reason_value.strip()) < 20:
            raise _ToolError("validation_error", "reason must be at least 20 characters", "reason")
        now_text = self._now_text()
        candidate = self.config.model_copy(deep=True)
        sequence = self._latest_sequence(candidate, incident.incident_key) + 1
        entry = TimelineEntry(
            entry_id=self._next_entry_id(candidate, incident.incident_key, sequence),
            incident_key=incident.incident_key,
            sequence=sequence,
            entry_type="state_change",
            source_member="IncidentHub",
            body=f"Incident reopened: {reason_value}",
            happened_at=now_text,
            recorded_at=now_text,
        )
        candidate.timeline_entries[entry.entry_id] = entry
        target = candidate.incidents[incident.incident_key]
        target.state = "open"
        target.resolved_at = None
        target.resolved_digest_version = None
        target.resolution_summary = None
        target.root_cause = None
        target.reopen_count = incident.reopen_count + 1
        target.revision = incident.revision + 1
        self._commit(candidate)
        updated = self.config.incidents[incident.incident_key]
        return {
            "incident": {
                "incident_key": updated.incident_key,
                "state": updated.state,
                "revision": updated.revision,
                "resolved_at": updated.resolved_at,
                "resolved_digest_version": updated.resolved_digest_version,
                "resolution_summary": updated.resolution_summary,
                "root_cause": updated.root_cause,
                "reopen_count": updated.reopen_count,
                "resolution_history": [record.model_dump() for record in updated.resolution_history],
            },
            "timeline_entry": self._entry_out(self.config.timeline_entries[entry.entry_id]),
        }

    # ------------------------------------------------------------------
    # Runbook retrieval
    # ------------------------------------------------------------------

    @staticmethod
    def _article_field_tokens(article: RunbookArticle) -> Dict[str, List[str]]:
        body_parts = [f"{label}: {text}" for label, text in _section_items(article)]
        symptom_text = " ".join(article.signal_tags) + " " + (article.sections.symptoms or "")
        return {
            "symptom": _tokenize(symptom_text),
            "title": _tokenize(article.title),
            "tags": _tokenize(" ".join(article.service_tags + article.signal_tags)),
            "body": _tokenize(" ".join(body_parts)),
        }

    @tool
    @_guarded
    def search_runbooks(
        self,
        query: str,
        doc_type: Optional[Literal["runbook", "postmortem", "reference"]] = None,
        service: Optional[str] = None,
        tag: Optional[str] = None,
        limit: int = 5,
        min_score: float = 0.0,
        include_excerpt: bool = True,
    ) -> dict:
        """Search the seeded runbook, postmortem and reference corpus with genuine BM25 relevance.

        Scoring uses BM25 (k1=1.2, b=0.75) over the whole 14-article corpus with field boosts for symptom and
        error-code tokens, title and tags. Tokens are lowercased and split on non-alphanumeric characters with a
        small stopword list and no stemming, so error codes such as 429, 503 and 0419 match exactly.

        Args:
            query: Search text; must contain at least one non-stopword token.
            doc_type: Optional exact document type filter.
            service: Optional exact service_tags filter.
            tag: Optional exact signal_tags filter.
            limit: Maximum results between 1 and 20; default 5.
            min_score: Minimum BM25 score, default 0.0.
            include_excerpt: Whether to include an excerpt snippet; default true.

        Returns:
            results (slug, title, doc_type, score, matched_terms, excerpt) sorted by score descending then slug
            ascending, total_matches across all qualifying articles, and analyzed_terms.
        """
        if doc_type is not None and doc_type not in ("runbook", "postmortem", "reference"):
            raise _ToolError("validation_error", "doc_type must be runbook, postmortem or reference", "doc_type")
        service_value = _as_optional_str(service, "service", max_len=120)
        tag_value = _as_optional_str(tag, "tag", max_len=120)
        page_size = _as_int(limit, "limit", minimum=1, maximum=20)
        floor = _as_number(min_score, "min_score")
        want_excerpt = _as_bool(include_excerpt, "include_excerpt")
        query_text = _as_str(query, "query", max_len=500)
        query_terms: List[str] = []
        for token in _tokenize(query_text):
            if token not in query_terms:
                query_terms.append(token)
        if not query_terms:
            raise _ToolError(
                "validation_error",
                "query contains no searchable terms after stopword removal",
                "query",
            )

        articles = self.config.runbook_articles
        profiles: Dict[str, tuple] = {}
        for slug in sorted(articles):
            tokens = self._article_field_tokens(articles[slug])
            weighted: Dict[str, float] = {}
            length = 0.0
            for field_name, weight in FIELD_WEIGHTS:
                field_tokens = tokens[field_name]
                length += weight * len(field_tokens)
                for token in field_tokens:
                    weighted[token] = weighted.get(token, 0.0) + weight
            profiles[slug] = (weighted, length)
        corpus_size = len(profiles)
        average_length = (sum(length for _, length in profiles.values()) / corpus_size) if corpus_size else 0.0
        document_frequency: Dict[str, int] = {}
        for weighted, _ in profiles.values():
            for token in weighted:
                document_frequency[token] = document_frequency.get(token, 0) + 1
        idf: Dict[str, float] = {}
        for term in query_terms:
            freq = document_frequency.get(term, 0)
            idf[term] = math.log(1 + (corpus_size - freq + 0.5) / (freq + 0.5))

        scored: List[dict] = []
        for slug in sorted(articles):
            article = articles[slug]
            if doc_type is not None and article.doc_type != doc_type:
                continue
            if service_value is not None and service_value not in article.service_tags:
                continue
            if tag_value is not None and tag_value not in article.signal_tags:
                continue
            weighted, length = profiles[slug]
            score = 0.0
            matched: List[str] = []
            if average_length > 0:
                for term in query_terms:
                    frequency = weighted.get(term, 0.0)
                    if frequency <= 0:
                        continue
                    denominator = frequency + BM25_K1 * (1 - BM25_B + BM25_B * length / average_length)
                    score += idf[term] * frequency * (BM25_K1 + 1) / denominator
                    matched.append(term)
            if score <= 0 or score < floor:
                continue
            scored.append(
                {
                    "slug": article.slug,
                    "title": article.title,
                    "doc_type": article.doc_type,
                    "score": round(score, 6),
                    "matched_terms": matched,
                    "excerpt": _excerpt(article, matched) if want_excerpt else None,
                }
            )
        scored.sort(key=lambda row: (-row["score"], row["slug"]))
        return {
            "results": scored[:page_size],
            "total_matches": len(scored),
            "analyzed_terms": query_terms,
        }

    @tool
    @_guarded
    def get_runbook(self, slug: str) -> dict:
        """Read one seeded runbook, postmortem or reference article in full.

        Read-only. Use it after search_runbooks to read the structured sections of the article that matched.

        Args:
            slug: Article slug such as RB-014, PM-2025-0311 or REF-002.

        Returns:
            The article: slug, doc_type, title, service_tags, signal_tags, severity_scope, revision,
            published_at, structured sections keyed by doc_type-specific section names, prior_incident_key
            and related_slugs.
        """
        key = _as_str(slug, "slug", max_len=40)
        article = self.config.runbook_articles.get(key)
        if article is None:
            nearby = sorted(
                (
                    (_edit_distance(key.upper(), candidate.upper()), candidate)
                    for candidate in self.config.runbook_articles
                    if _edit_distance(key.upper(), candidate.upper()) <= 2
                )
            )[:3]
            suggestion = ""
            if nearby:
                suggestion = "; nearby slugs: " + ", ".join(candidate for _, candidate in nearby)
            raise _ToolError("not_found", f"Unknown slug {key!r}{suggestion}", "slug")
        return {
            "slug": article.slug,
            "doc_type": article.doc_type,
            "title": article.title,
            "service_tags": list(article.service_tags),
            "signal_tags": list(article.signal_tags),
            "severity_scope": article.severity_scope,
            "revision": article.revision,
            "published_at": article.published_at,
            "sections": _sections_out(article),
            "prior_incident_key": article.prior_incident_key,
            "related_slugs": list(article.related_slugs),
        }

    # ------------------------------------------------------------------
    # Knowledge graph retrieval
    # ------------------------------------------------------------------

    @tool
    @_guarded
    def search_graph_nodes(
        self,
        query: str,
        node_kind: Optional[
            Literal[
                "service",
                "cluster",
                "config_bundle",
                "error_signature",
                "integration_principal",
                "merchant",
                "slo",
                "prior_incident",
                "runbook",
            ]
        ] = None,
        limit: int = 10,
    ) -> dict:
        """Find service, cluster, config-bundle, signature, principal, SLO and prior-incident graph nodes.

        Scoring is deterministic: an exact case-insensitive match of the query against the node id, its
        namespace-free id, its name or an alias scores 3.0; a prefix match scores 2.0; a query substring of at
        least three characters scores 0.25; each distinct query token found in those labels adds 0.5 up to 1.5.

        Args:
            query: Node search text; must not be empty.
            node_kind: Optional exact node-kind filter.
            limit: Maximum results between 1 and 50; default 10.

        Returns:
            results (node_id, node_kind, name, aliases, attributes, runbook_slug, score, match_reason) sorted by
            score descending then node_id ascending, plus total_matches before the limit.
        """
        query_text = _as_str(query, "query", max_len=200)
        if node_kind is not None and node_kind not in (
            "service",
            "cluster",
            "config_bundle",
            "error_signature",
            "integration_principal",
            "merchant",
            "slo",
            "prior_incident",
            "runbook",
        ):
            raise _ToolError("validation_error", "node_kind is not a known node kind", "node_kind")
        page_size = _as_int(limit, "limit", minimum=1, maximum=50)
        lowered = query_text.strip().lower()
        tokens: List[str] = []
        for token in _tokenize(query_text):
            if token not in tokens:
                tokens.append(token)

        scored: List[dict] = []
        for node_id in sorted(self.config.graph_nodes):
            node = self.config.graph_nodes[node_id]
            if node_kind is not None and node.node_kind != node_kind:
                continue
            labels = [node.node_id, node.node_id.split(":", 1)[-1], node.name] + list(node.aliases)
            lowered_labels = [label.lower() for label in labels]
            score = 0.0
            reasons: List[str] = []
            if any(label == lowered for label in lowered_labels):
                score += 3.0
                reasons.append("exact match")
            elif any(label.startswith(lowered) for label in lowered_labels):
                score += 2.0
                reasons.append("prefix match")
            elif len(lowered) >= 3 and any(lowered in label for label in lowered_labels):
                score += 0.25
                reasons.append("substring match")
            overlap = [token for token in tokens if any(token in label for label in lowered_labels)]
            if overlap:
                score += min(0.5 * len(overlap), 1.5)
                reasons.append("token match: " + ", ".join(overlap))
            if score <= 0:
                continue
            scored.append(
                {
                    "node_id": node.node_id,
                    "node_kind": node.node_kind,
                    "name": node.name,
                    "aliases": list(node.aliases),
                    "attributes": node.attributes.model_dump(),
                    "runbook_slug": node.runbook_slug,
                    "score": round(score, 6),
                    "match_reason": "; ".join(reasons),
                }
            )
        scored.sort(key=lambda row: (-row["score"], row["node_id"]))
        return {"results": scored[:page_size], "total_matches": len(scored)}

    @tool
    @_guarded
    def get_node_relations(
        self,
        node_id: str,
        direction: Literal["outbound", "inbound", "both"] = "outbound",
        relation_types: Optional[List[str]] = None,
        depth: int = 1,
    ) -> dict:
        """Traverse directed dependency and failure-signature relations from one graph node.

        Traversal is breadth-first and bounded to two hops, so an operator must take explicit hops.
        Read-only: the graph is seeded reference knowledge and never mutates.

        Args:
            node_id: Graph node id returned by search_graph_nodes.
            direction: outbound (default) follows edges from the node, inbound follows edges into it, both collects either.
            relation_types: Optional exact relation_type filters such as depends_on or exhibits_signature.
            depth: Traversal depth 1 (default) or 2.

        Returns:
            node_id, direction, depth and edges (each with depth, relation_type, inverse_relation_type, relative
            direction, from and to endpoint objects and attributes) sorted by depth, from_node_id, relation_type
            and to_node_id.
        """
        key = _as_str(node_id, "node_id")
        if key not in self.config.graph_nodes:
            raise _ToolError(
                "not_found",
                f"Unknown node_id {key!r}; call search_graph_nodes to resolve the node",
                "node_id",
            )
        if direction not in ("outbound", "inbound", "both"):
            raise _ToolError("validation_error", "direction must be outbound, inbound or both", "direction")
        hops = _as_int(depth, "depth", minimum=1, maximum=2)
        requested: Optional[List[str]] = None
        if relation_types is not None:
            if not isinstance(relation_types, list):
                raise _ToolError("validation_error", "relation_types must be a list of strings", "relation_types")
            requested = []
            for value in relation_types:
                relation_type = _as_str(value, "relation_types")
                if relation_type not in INVERSE_RELATIONS:
                    raise _ToolError(
                        "validation_error",
                        f"relation_types contains unknown relation_type {relation_type!r}",
                        "relation_types",
                    )
                requested.append(relation_type)

        relations = sorted(
            self.config.graph_relations.values(),
            key=lambda rel: (rel.from_node_id, rel.relation_type, rel.to_node_id),
        )
        seen: Dict[str, dict] = {}
        frontier = [key]
        visited = {key}
        for level in range(1, hops + 1):
            next_frontier: List[str] = []
            for current in frontier:
                for relation in relations:
                    if requested is not None and relation.relation_type not in requested:
                        continue
                    relative: Optional[str] = None
                    neighbour: Optional[str] = None
                    if direction in ("outbound", "both") and relation.from_node_id == current:
                        relative = "outbound"
                        neighbour = relation.to_node_id
                    elif direction in ("inbound", "both") and relation.to_node_id == current:
                        relative = "inbound"
                        neighbour = relation.from_node_id
                    if relative is None or neighbour is None:
                        continue
                    if relation.relation_id not in seen:
                        from_node = self.config.graph_nodes[relation.from_node_id]
                        to_node = self.config.graph_nodes[relation.to_node_id]
                        seen[relation.relation_id] = {
                            "depth": level,
                            "relation_id": relation.relation_id,
                            "relation_type": relation.relation_type,
                            "inverse_relation_type": relation.inverse_relation_type,
                            "direction": relative,
                            "from": {
                                "node_id": from_node.node_id,
                                "node_kind": from_node.node_kind,
                                "name": from_node.name,
                            },
                            "to": {
                                "node_id": to_node.node_id,
                                "node_kind": to_node.node_kind,
                                "name": to_node.name,
                            },
                            "attributes": relation.attributes.model_dump() if relation.attributes else None,
                        }
                    if neighbour not in visited:
                        visited.add(neighbour)
                        next_frontier.append(neighbour)
            frontier = next_frontier
            if not frontier:
                break

        edges = sorted(
            seen.values(),
            key=lambda row: (row["depth"], row["from"]["node_id"], row["relation_type"], row["to"]["node_id"]),
        )
        return {"node_id": key, "direction": direction, "depth": hops, "edges": edges}


# --------------------------------------------------------------------------
# Section helpers
# --------------------------------------------------------------------------


def _section_items(article: RunbookArticle) -> List[tuple]:
    items: List[tuple] = []
    for label, attribute in SECTION_ORDER.get(article.doc_type, []):
        value = getattr(article.sections, attribute, None)
        if value:
            items.append((label, value))
    return items


def _sections_out(article: RunbookArticle) -> dict:
    return {label: text for label, text in _section_items(article)}


def _article_body_text(article: RunbookArticle) -> str:
    return " ".join(f"{label}: {text}" for label, text in _section_items(article))


def _excerpt(article: RunbookArticle, matched_terms: List[str]) -> Optional[str]:
    text = _article_body_text(article)
    if not text:
        return None
    lowered = text.lower()
    position = -1
    for term in matched_terms:
        index = lowered.find(term)
        if index >= 0 and (position < 0 or index < position):
            position = index
    if position < 0:
        snippet = text[:240]
    else:
        start = max(0, position - 40)
        snippet = text[start : start + 240]
    snippet = snippet.strip()
    return snippet if snippet else None


DATABASE_SCHEMA = [
    ResolutionRecord,
    Incident,
    TimelineEntry,
    EvidenceReference,
    ArticleSections,
    RunbookArticle,
    NodeAttributes,
    GraphNode,
    RelationAttributes,
    GraphRelation,
    DigestHeader,
    DigestWindow,
    DigestTimelineRow,
    DigestEvidenceRow,
    DigestContent,
    IncidentDigest,
    MainModel,
]

TOOL_CLASS = IncidentHub
