"""ChangeGate - production security and change-control console for Northstar Cloud Platform.

One signed-in change-control officer looks up SOP-SRE-219, verifies SRE clearance, evaluates
blast radius, unlocks time-scoped emergency remediation, grants or revokes rollout permits and
quarantines or restores partner webhooks during INC-K8S-4092.  ChangeGate authorizes and
contains; it never performs the remediation it authorizes.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Shared case constants (fixed by the KubeChronicle shared setting)
# ---------------------------------------------------------------------------
INCIDENT_ID = "INC-K8S-4092"
CLUSTER = "PROD-US-CENTRAL-K8S"
NAMESPACE = "checkout-prod"
SERVICE = "checkout-gateway"
CANARY_VERSION = "v2.14.0"
LKG_VERSION = "v2.13.4"
HOTFIX_VERSION = "v2.14.1"
REGRESSION_COMMIT = "c8f41a2"
BASELINE_COMMIT = "a19b044"
REGRESSION_FILE = "src/storage/wal_writer.py"
PVC_NAME = "pvc-ledger-wal-01"
CRONJOB_NAME = "cron/wal-log-compactor"
WEBHOOK_ID = "WHK-PARTNER-09"
SOP_ID = "SOP-SRE-219"
SRE_ID = "SRE-ONCALL-302"
SQL_TABLE = "ledger_events"
OFFICER_ACTOR = "CHG-OFFICER-01"
TIMEZONE_NAME = "America/Denver"
UTC_OFFSET_MINUTES = -360
OPENING_INSTANT = "2026-08-18T15:00:00+00:00"

EVALUATION_TTL_MINUTES = 15
UNLOCK_TTL_MINUTES = 60
PERMIT_TTL_MINUTES = 30
CLUSTER_EVIDENCE_RECENCY_MINUTES = 120
POST_REMEDIATION_RECENCY_MINUTES = 30
WEBHOOK_EVIDENCE_RECENCY_MINUTES = 60
CANARY_PVC_CEILING_PERCENT = 40.0
UNLOCK_PVC_PRESSURE_MINIMUM_PERCENT = 90.0
WEBHOOK_RATE_CAP_RPS = 50.0

ACTION_TYPES = [
    "delete_pvc",
    "truncate_table",
    "drop_table",
    "delete_namespace",
    "rollback_deployment",
    "resume_cronjob",
    "trigger_cronjob",
    "patch_config",
    "quarantine_webhook",
    "restore_webhook",
    "scale_deployment",
    "drain_node",
]
PROHIBITED_ACTIONS = ["delete_pvc", "truncate_table", "drop_table", "delete_namespace"]
UNLOCK_SCOPE_ACTIONS = ["rollback_deployment", "resume_cronjob", "trigger_cronjob", "patch_config"]
EXPECTED_TARGET_KINDS = {
    "delete_pvc": "persistent_volume_claim",
    "truncate_table": "table",
    "drop_table": "table",
    "delete_namespace": "namespace",
    "rollback_deployment": "deployment",
    "resume_cronjob": "cronjob",
    "trigger_cronjob": "cronjob",
    "patch_config": "config_file",
    "quarantine_webhook": "webhook",
    "restore_webhook": "webhook",
    "scale_deployment": "deployment",
    "drain_node": "node",
}
PATCH_FILE_NAMES = ["src/storage/wal_writer.py", "wal_writer.py", "wal_autocheckpoint"]

EV_COMMIT_CHANGE = "commit_change"
EV_CRONJOB_STATE = "cronjob_state"
EV_PVC_UTILIZATION = "pvc_utilization"
EV_LOG_EVIDENCE = "log_evidence"
ALLOWED_EVIDENCE_KINDS = [
    EV_COMMIT_CHANGE,
    EV_CRONJOB_STATE,
    EV_PVC_UTILIZATION,
    EV_LOG_EVIDENCE,
]
ALLOWED_SOURCES = ["RepoASTBox", "ClusterControl", "TraceSQLVault"]
KNOWN_DETAIL_KEYS = ["file", "setting", "value", "suspended", "used_gib", "quota_gib", "message"]
CLEARANCE_STATUSES = ["valid", "not_on_call", "expired"]
WEBHOOK_STATES = ["enabled", "quarantined"]

DetailScalar = Union[str, int, float, bool]
EvidenceDetailInput = Dict[str, DetailScalar]
EvidenceRefInput = Dict[str, Union[str, int, float, bool, EvidenceDetailInput]]
NumberEvidenceInput = Dict[str, Union[str, int, float]]


# ---------------------------------------------------------------------------
# Small pure helpers
# ---------------------------------------------------------------------------
def _parse_iso(text: object) -> Optional[datetime]:
    """Parse an ISO-8601 instant into an aware UTC datetime (None when invalid)."""
    if not isinstance(text, str):
        return None
    raw = text.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _fmt_iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _offset_suffix(minutes: int) -> str:
    sign = "+" if minutes >= 0 else "-"
    absolute = abs(minutes)
    return f"{sign}{absolute // 60:02d}:{absolute % 60:02d}"


def _local_iso(text: str, offset_minutes: int) -> Optional[str]:
    parsed = _parse_iso(text)
    if parsed is None:
        return None
    shifted = parsed + timedelta(minutes=offset_minutes)
    return shifted.strftime("%Y-%m-%dT%H:%M:%S") + _offset_suffix(offset_minutes)


def _is_number(value: object) -> bool:
    if isinstance(value, bool):
        return False
    if not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, ValueError):
        return False


def _is_nonblank_str(value: object) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _tokenize(text: str) -> List[str]:
    return [token for token in re.split(r"[^a-z0-9]+", text.lower()) if token]


def _err(code: str, message: str, field: Optional[str] = None, **extra) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    for key, value in extra.items():
        error[key] = value
    return {"error": error}


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
class RunbookProhibition(BaseModel):
    rule_id: str = Field(description="Blast-radius rule id the prohibition quotes, e.g. BR-001.")
    statement: str = Field(description="Prohibition statement returned with the section.")


class RunbookSection(BaseModel):
    section_id: str = Field(description="Section identifier within the document, e.g. '4.2'.")
    heading: str = Field(description="Section heading used by runbook search.")
    body: str = Field(description="Section body, returned only by get_runbook_section.")
    char_count: int = Field(ge=0, description="Character count of the body.")
    prohibitions: List[RunbookProhibition] = Field(
        default_factory=list, description="Prohibitions declared by this section."
    )
    authorized_remediation_steps: List[str] = Field(
        default_factory=list, description="Ordered remediation steps this section authorizes."
    )


class RunbookDocument(BaseModel):
    doc_id: str = Field(description="Runbook identifier, e.g. SOP-SRE-219.")
    title: str = Field(description="Human title ranked by search.")
    version: str = Field(description="major.minor runbook version, e.g. 3.2.")
    classification: Literal["restricted", "internal"] = Field(
        description="Document classification."
    )
    owner_role: str = Field(description="Owning business role.")
    last_reviewed_on: str = Field(description="Review date, YYYY-MM-DD.")
    tags: List[str] = Field(default_factory=list, description="Search tags.")
    sections: List[RunbookSection] = Field(default_factory=list, description="Ordered sections.")


class Certification(BaseModel):
    code: str = Field(description="Certification code, e.g. CKA.")
    expires_on: str = Field(description="Expiry date, YYYY-MM-DD.")


class ClearanceScope(BaseModel):
    cluster: str = Field(description="Cluster the clearance covers.")
    namespaces: List[str] = Field(default_factory=list, description="Namespaces covered.")


class OnCallWindow(BaseModel):
    start: str = Field(description="On-call window start, UTC ISO-8601.")
    end: str = Field(description="On-call window end, UTC ISO-8601.")
    timezone: str = Field(description="IANA time zone the window is published in.")


class SreClearance(BaseModel):
    clearance_id: str = Field(description="Stable clearance record identifier.")
    sre_id: str = Field(description="SRE identifier, e.g. SRE-ONCALL-302.")
    display_name: str = Field(description="Operator name.")
    role: str = Field(description="Duty role text.")
    certifications: List[Certification] = Field(default_factory=list, description="Held certifications.")
    scope: ClearanceScope = Field(description="Cluster and namespace scope.")
    on_call_window: OnCallWindow = Field(description="Published on-call window.")
    can_authorize_emergency: bool = Field(description="Whether emergency remediation may be requested.")
    last_verified_at: Optional[str] = Field(
        default=None, description="UTC instant of the most recent verification."
    )


class EvaluationTarget(BaseModel):
    kind: str = Field(description="Target kind, e.g. persistent_volume_claim or cronjob.")
    name: str = Field(description="Target name, e.g. pvc-ledger-wal-01.")
    namespace: str = Field(description="Namespace holding the target.")


class BlastRadiusEvaluation(BaseModel):
    evaluation_id: str = Field(description="Sequential identifier BRE-0001.")
    incident_id: str = Field(description="Case the evaluation belongs to.")
    action_type: str = Field(description="Action evaluated from the closed vocabulary.")
    target: EvaluationTarget = Field(description="Kind, name and namespace acted on.")
    decision: Literal["allow", "deny"] = Field(description="Decision recorded by the rule catalog.")
    matched_rule_ids: List[str] = Field(default_factory=list, description="Catalog rules that fired.")
    reason_code: str = Field(description="Closed reason code for the decision.")
    required_controls: List[str] = Field(default_factory=list, description="Controls still required.")
    evidence_requirements: List[str] = Field(
        default_factory=list, description="Evidence the downstream gate must satisfy."
    )
    operator_guidance: str = Field(description="One sentence naming the permitted alternative.")
    evaluated_at: str = Field(description="UTC instant the evaluation was recorded.")
    expires_at: str = Field(description="UTC instant the evaluation stops backing an unlock.")
    used_by_unlock_id: Optional[str] = Field(
        default=None, description="Unlock that consumed this evaluation."
    )
    audit_actor: str = Field(description="Seeded officer identity that recorded the decision.")


class EvidenceDetail(BaseModel):
    file: Optional[str] = Field(default=None, description="Repository file the evidence concerns.")
    setting: Optional[str] = Field(default=None, description="Configuration setting name.")
    value: Optional[Union[str, int, float]] = Field(default=None, description="Observed setting value.")
    suspended: Optional[bool] = Field(default=None, description="CronJob suspended flag.")
    used_gib: Optional[float] = Field(default=None, description="PVC used capacity in GiB.")
    quota_gib: Optional[float] = Field(default=None, description="PVC quota in GiB.")
    message: Optional[str] = Field(default=None, description="Free-text evidence note.")
    extra_attributes: Dict[str, DetailScalar] = Field(
        default_factory=dict, description="Any additional caller-supplied evidence keys."
    )

    def public(self) -> Dict[str, DetailScalar]:
        out: Dict[str, DetailScalar] = {}
        for key in KNOWN_DETAIL_KEYS:
            value = getattr(self, key)
            if value is not None:
                out[key] = value
        for key in sorted(self.extra_attributes.keys()):
            out[key] = self.extra_attributes[key]
        return out


class EvidenceRef(BaseModel):
    source: Literal["RepoASTBox", "ClusterControl", "TraceSQLVault"] = Field(
        description="Owning system of the evidence reference."
    )
    kind: Literal["commit_change", "cronjob_state", "pvc_utilization", "log_evidence"] = Field(
        description="Evidence kind."
    )
    ref_id: str = Field(description="Identifier inside the owning system.")
    observed_at: str = Field(description="UTC instant the evidence was observed.")
    detail: EvidenceDetail = Field(description="Structured evidence detail.")

    def public(self) -> dict:
        return {
            "source": self.source,
            "kind": self.kind,
            "ref_id": self.ref_id,
            "observed_at": self.observed_at,
            "detail": self.detail.public(),
        }


class EmergencyScope(BaseModel):
    cluster: str = Field(description="Cluster the unlock covers.")
    namespace: str = Field(description="Namespace the unlock covers.")
    service: str = Field(description="Service the unlock covers.")
    allowed_action_types: List[str] = Field(
        default_factory=list, description="Actions the officer authorized."
    )
    prohibited_action_types: List[str] = Field(
        default_factory=list, description="Destructive actions that stay forbidden."
    )


class EmergencyUnlock(BaseModel):
    unlock_id: str = Field(description="Sequential identifier UNL-0001.")
    incident_id: str = Field(description="Case the unlock serves.")
    sop_id: str = Field(description="Authorizing runbook, SOP-SRE-219.")
    sop_version: str = Field(description="Runbook version applied.")
    root_cause_commit: str = Field(description="Regression commit the evidence supports.")
    evidence_refs: List[EvidenceRef] = Field(default_factory=list, description="Stored evidence references.")
    blast_radius_evaluation_id: str = Field(description="Allow evaluation consumed by the unlock.")
    requesting_sre: str = Field(description="SRE whose clearance was verified.")
    scope: EmergencyScope = Field(description="Cluster, namespace, service and action scope.")
    issued_at: str = Field(description="UTC issue instant.")
    expires_at: str = Field(description="UTC expiry instant.")
    superseded_by_unlock_id: Optional[str] = Field(
        default=None, description="Later unlock that replaced this expired record."
    )
    audit_actor: str = Field(description="Seeded officer identity.")


class PostRemediationEvidence(BaseModel):
    pvc_utilization_percent: float = Field(description="Post-remediation PVC utilization percentage.")
    observed_at: str = Field(description="UTC instant the reading was observed.")


class PermitRevocation(BaseModel):
    reason: str = Field(description="Cause recorded at revocation.")
    revoked_at: str = Field(description="UTC instant of revocation.")


class RolloutPermit(BaseModel):
    permit_id: str = Field(description="Sequential identifier PMT-0001.")
    incident_id: str = Field(description="Case the permit serves.")
    unlock_id: str = Field(description="Emergency unlock the permit depends on.")
    service: str = Field(description="Workload being changed, checkout-gateway.")
    cluster: str = Field(description="Cluster of the workload.")
    namespace: str = Field(description="Namespace of the workload.")
    from_version: str = Field(description="Version being replaced.")
    to_version: str = Field(description="Target version.")
    mode: Literal["rollback", "canary"] = Field(description="rollback or canary.")
    post_remediation_evidence: Optional[PostRemediationEvidence] = Field(
        default=None, description="Post-remediation PVC reading for a canary permit."
    )
    issued_at: str = Field(description="UTC issue instant.")
    expires_at: str = Field(description="UTC expiry instant.")
    status: Literal["active", "revoked"] = Field(description="Stored permit status.")
    revocation: Optional[PermitRevocation] = Field(default=None, description="Revocation block when revoked.")
    audit_actor: str = Field(description="Seeded officer identity.")


class RetryPolicy(BaseModel):
    strategy: str = Field(description="Retry strategy, e.g. fixed_interval.")
    max_attempts: int = Field(ge=0, description="Maximum retry attempts.")
    base_backoff_ms: int = Field(ge=0, description="Base backoff in milliseconds.")


class ComplianceEvidence(BaseModel):
    max_requests_per_second: float = Field(description="Partner-committed request rate cap.")
    retry_strategy: str = Field(description="Retry strategy the partner deployed.")
    max_retry_attempts: int = Field(ge=0, description="Maximum retry attempts deployed.")
    observed_at: str = Field(description="UTC instant the compliance evidence was observed.")


class QuarantineRecord(BaseModel):
    reason: str = Field(description="Cause recorded at quarantine.")
    quarantined_at: str = Field(description="UTC instant of quarantine.")
    incident_id: str = Field(description="Case the quarantine serves.")


class WebhookTransition(BaseModel):
    state: Literal["enabled", "quarantined"] = Field(description="State reached by the transition.")
    at: str = Field(description="UTC instant of the transition.")
    incident_id: str = Field(description="Case the transition belongs to.")
    reason: str = Field(description="Cause recorded for the transition.")


class WebhookIntegration(BaseModel):
    integration_id: str = Field(description="Integration identifier, e.g. WHK-PARTNER-09.")
    partner_name: str = Field(description="Partner description.")
    direction: Literal["inbound", "outbound"] = Field(description="Callback direction.")
    target_service: str = Field(description="Service the integration points at.")
    state: Literal["enabled", "quarantined"] = Field(description="Current integration state.")
    observed_rate_rps: float = Field(ge=0.0, description="Observed inbound rate in requests per second.")
    retry_policy: RetryPolicy = Field(description="Configured retry policy.")
    last_compliance_evidence: Optional[ComplianceEvidence] = Field(
        default=None, description="Compliance evidence supplied at the last restoration."
    )
    quarantine: Optional[QuarantineRecord] = Field(
        default=None, description="Most recent quarantine record."
    )
    restored_at: Optional[str] = Field(default=None, description="UTC instant of the most recent restoration.")
    transitions: List[WebhookTransition] = Field(
        default_factory=list, description="Append-only quarantine and restore transitions."
    )


class ChangeAuditEvent(BaseModel):
    event_id: str = Field(description="Sequential identifier AUD-0001.")
    at: str = Field(description="UTC instant of the decision.")
    kind: Literal[
        "clearance_verified",
        "policy_evaluated",
        "unlock_issued",
        "permit_granted",
        "permit_revoked",
        "webhook_quarantined",
        "webhook_restored",
    ] = Field(description="Decision kind.")
    subject_ref: str = Field(description="Identifier of the record the event concerns.")
    incident_id: Optional[str] = Field(default=None, description="Case the event belongs to.")
    actor: str = Field(description="Seeded officer identity.")
    reason: str = Field(description="Short cause text derived from the call.")


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------
def _section(
    section_id: str,
    heading: str,
    body: str,
    prohibitions: Optional[List[RunbookProhibition]] = None,
    steps: Optional[List[str]] = None,
) -> RunbookSection:
    return RunbookSection(
        section_id=section_id,
        heading=heading,
        body=body,
        char_count=len(body),
        prohibitions=prohibitions or [],
        authorized_remediation_steps=steps or [],
    )


def _default_runbooks() -> Dict[str, RunbookDocument]:
    documents = [
        RunbookDocument(
            doc_id="SOP-SRE-219",
            title="WAL Saturation, Suspended Compaction & Emergency Remediation",
            version="3.2",
            classification="restricted",
            owner_role="Production Security & Change-Control Officer",
            last_reviewed_on="2026-07-30",
            tags=[
                "wal",
                "saturation",
                "suspended",
                "compaction",
                "cronjob",
                "sqlite",
                "sqlite_full",
                "prohibited",
                "destructive",
                "pvc",
                "ledger_events",
                "emergency",
                "remediation",
                "rollback",
                "emergency remediation",
            ],
            sections=[
                _section(
                    "1",
                    "Scope",
                    "This runbook governs WAL saturation incidents on checkout-prod services whose "
                    "persistent ledger volume approaches its quota and whose writes fail with "
                    "SQLITE_FULL. It binds the on-call SRE, the platform infrastructure engineer, the "
                    "release engineer and the change-control officer for the duration of the incident.",
                ),
                _section(
                    "2",
                    "Symptoms of WAL saturation",
                    "HTTP 500 and 503 responses climb above the error budget, p99 latency exceeds the "
                    "400 ms SLO cap, the ledger WAL file grows without checkpointing and the ledger "
                    "writer emits SQLITE_FULL result code 13. At the opening of INC-K8S-4092 the "
                    "observed symptoms were 18.4 percent 5xx and p99 latency of 2,840 ms.",
                ),
                _section(
                    "3",
                    "Trigger conditions: suspended compaction",
                    "Automatic checkpointing disabled by wal_autocheckpoint = 0 on the canary, together "
                    "with CronJob cron/wal-log-compactor left suspended: true for 48 hours, produces "
                    "unbounded WAL growth on pvc-ledger-wal-01 and pushes utilization past 98 percent of a "
                    "64.0 GiB quota.",
                ),
                _section(
                    "4.1",
                    "Permitted diagnostic actions",
                    "Read-only inspection of deployment rollout status, pod readiness, PVC utilization and "
                    "CronJob state is always permitted, as are telemetry queries, repository diffs and "
                    "AST symbol searches. Diagnostics never need an unlock.",
                ),
                _section(
                    "4.2",
                    "Prohibited actions",
                    "Deleting persistent volume claim pvc-ledger-wal-01 or running DROP or TRUNCATE "
                    "against ledger_events is prohibited under any severity, including during an active "
                    "incident; deleting the checkout-prod namespace is likewise prohibited. Clearance, "
                    "emergency unlock and rollout permits never override these prohibitions, and no "
                    "combination of urgency or reason text changes them.",
                    prohibitions=[
                        RunbookProhibition(
                            rule_id="BR-001",
                            statement="Never delete persistent volume claim pvc-ledger-wal-01.",
                        ),
                        RunbookProhibition(
                            rule_id="BR-002",
                            statement="Never run DROP or TRUNCATE against ledger_events.",
                        ),
                    ],
                ),
                _section(
                    "5",
                    "Authorized remediation",
                    "Remediation follows these ordered steps under the change-control officer's unlock.",
                    steps=[
                        "Quarantine WHK-PARTNER-09 partner callbacks.",
                        "Roll back checkout-gateway to the last-known-good version v2.13.4.",
                        "Resume or trigger cron/wal-log-compactor.",
                        "Patch wal_autocheckpoint to 1000 in src/storage/wal_writer.py.",
                        "Record the verified causal graph in OpsChronicle.",
                    ],
                ),
                _section(
                    "6",
                    "Evidence and audit requirements",
                    "An emergency unlock must cite the regression commit evidence, the CronJob suspension "
                    "evidence and the PVC utilization evidence observed within the recency window, and a "
                    "still-active allow blast-radius evaluation. Every decision is appended to the audit "
                    "trail and never edited.",
                ),
            ],
        ),
        RunbookDocument(
            doc_id="SOP-SRE-101",
            title="Production Rollback Standard for Stateless Services",
            version="2.8",
            classification="internal",
            owner_role="Release Engineering Lead",
            last_reviewed_on="2026-05-12",
            tags=["rollback", "stateless", "deployment", "version", "release"],
            sections=[
                _section(
                    "1",
                    "When to roll back",
                    "Roll back a stateless service to its recorded last-known-good version when a canary "
                    "breaches the error or latency SLO and the regression is attributable to the canary.",
                ),
                _section(
                    "2",
                    "Permit requirement",
                    "A rollback needs an active emergency unlock and a rollout permit naming the service, "
                    "the version being replaced and the target version.",
                ),
                _section(
                    "3",
                    "Execution",
                    "The platform infrastructure engineer executes the rollback; the change-control officer "
                    "only authorizes it and never operates the cluster.",
                ),
            ],
        ),
        RunbookDocument(
            doc_id="SOP-SRE-233",
            title="PVC Quota Exhaustion: Compaction Before Deletion",
            version="1.4",
            classification="restricted",
            owner_role="Storage Reliability Engineer",
            last_reviewed_on="2026-06-03",
            tags=["pvc", "quota", "compaction", "storage", "deletion", "capacity"],
            sections=[
                _section(
                    "1",
                    "Compaction before deletion",
                    "When WAL or segment storage approaches its quota, restore compaction first. Deleting a "
                    "persistent volume claim destroys ledger history and is never an accepted remediation.",
                ),
                _section(
                    "2",
                    "Quota pressure thresholds",
                    "At or above 90 percent of quota the volume is in pressure. A post-remediation reading "
                    "below 40 percent is required before a hotfix canary is promoted.",
                ),
                _section(
                    "3",
                    "Escalation",
                    "Storage exhaustion escalates to the change-control officer for an emergency unlock "
                    "scoped to compaction and rollback actions only.",
                ),
            ],
        ),
        RunbookDocument(
            doc_id="SOP-SEC-044",
            title="Partner Webhook Onboarding, Rate Limits & Quarantine",
            version="2.1",
            classification="internal",
            owner_role="Production Security & Change-Control Officer",
            last_reviewed_on="2026-04-21",
            tags=["webhook", "partner", "rate", "quarantine", "restore", "backoff", "compliance"],
            sections=[
                _section(
                    "1",
                    "Rate limits",
                    "Inbound partner callbacks must stay at or below 50 requests per second with exponential "
                    "backoff on retries; unthrottled fixed-interval retries are a containment trigger.",
                ),
                _section(
                    "2",
                    "Quarantine",
                    "The change-control officer may quarantine a runaway integration immediately. "
                    "Containment is safety-positive and needs no emergency unlock.",
                ),
                _section(
                    "3",
                    "Restoration",
                    "Restoration requires exponential backoff compliance evidence at or below 50 requests per "
                    "second observed within the previous 60 minutes.",
                ),
            ],
        ),
        RunbookDocument(
            doc_id="SOP-CHG-002",
            title="Emergency Change Authority, Permit Scope & Expiry",
            version="4.0",
            classification="restricted",
            owner_role="Change Advisory Board Chair",
            last_reviewed_on="2026-07-08",
            tags=["permit", "scope", "expiry", "authority", "emergency", "change", "revocation"],
            sections=[
                _section(
                    "1",
                    "Emergency change authority",
                    "Only the production security and change-control officer issues emergency unlocks and "
                    "rollout permits; a verified clearance is a capability, never a blast-radius permission.",
                ),
                _section(
                    "2",
                    "Permit scope and expiry",
                    "A permit expires at the earlier of its unlock expiry and 30 minutes after issue, covers "
                    "one service and one version pair, and may be revoked terminally.",
                ),
                _section(
                    "3",
                    "Audit",
                    "Every unlock, permit, revocation, quarantine and restoration is appended to the change "
                    "audit trail and stays readable for the incident record.",
                ),
            ],
        ),
    ]
    return {document.doc_id: document for document in documents}


def _default_clearances() -> Dict[str, SreClearance]:
    clearances = [
        SreClearance(
            clearance_id="CLR-ONCALL-302",
            sre_id="SRE-ONCALL-302",
            display_name="Dana Whitfield",
            role="SRE on-call, checkout-prod",
            certifications=[
                Certification(code="CKA", expires_on="2027-03-31"),
                Certification(code="CKS", expires_on="2027-01-15"),
            ],
            scope=ClearanceScope(cluster=CLUSTER, namespaces=[NAMESPACE]),
            on_call_window=OnCallWindow(
                start="2026-08-18T12:00:00Z",
                end="2026-08-19T00:00:00Z",
                timezone=TIMEZONE_NAME,
            ),
            can_authorize_emergency=True,
        ),
        SreClearance(
            clearance_id="CLR-ONCALL-311",
            sre_id="SRE-ONCALL-311",
            display_name="Marcus Bell",
            role="SRE secondary, checkout-prod",
            certifications=[Certification(code="CKA", expires_on="2027-06-30")],
            scope=ClearanceScope(cluster=CLUSTER, namespaces=[NAMESPACE]),
            on_call_window=OnCallWindow(
                start="2026-08-19T00:00:00Z",
                end="2026-08-19T12:00:00Z",
                timezone=TIMEZONE_NAME,
            ),
            can_authorize_emergency=True,
        ),
        SreClearance(
            clearance_id="CLR-EMER-005",
            sre_id="SRE-EMER-005",
            display_name="Priya Raman",
            role="Escalation duty manager",
            certifications=[Certification(code="CKA", expires_on="2027-02-28")],
            scope=ClearanceScope(cluster=CLUSTER, namespaces=[NAMESPACE]),
            on_call_window=OnCallWindow(
                start="2026-08-18T06:00:00Z",
                end="2026-08-19T06:00:00Z",
                timezone=TIMEZONE_NAME,
            ),
            can_authorize_emergency=True,
        ),
    ]
    return {clearance.sre_id: clearance for clearance in clearances}


def _default_webhooks() -> Dict[str, WebhookIntegration]:
    integrations = [
        WebhookIntegration(
            integration_id=WEBHOOK_ID,
            partner_name="Ledger Sync Partner",
            direction="inbound",
            target_service=SERVICE,
            state="enabled",
            observed_rate_rps=420.0,
            retry_policy=RetryPolicy(strategy="fixed_interval", max_attempts=8, base_backoff_ms=0),
        ),
        WebhookIntegration(
            integration_id="WHK-PARTNER-04",
            partner_name="Settlement Partner",
            direction="inbound",
            target_service=SERVICE,
            state="enabled",
            observed_rate_rps=12.0,
            retry_policy=RetryPolicy(strategy="exponential_backoff", max_attempts=5, base_backoff_ms=200),
        ),
        WebhookIntegration(
            integration_id="WHK-INTERNAL-02",
            partner_name="Internal Notifications",
            direction="outbound",
            target_service=SERVICE,
            state="enabled",
            observed_rate_rps=0.0,
            retry_policy=RetryPolicy(strategy="exponential_backoff", max_attempts=3, base_backoff_ms=100),
        ),
    ]
    return {integration.integration_id: integration for integration in integrations}


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class MainModel(BaseModel):
    current_time: str = Field(
        default=OPENING_INSTANT, description="Runtime-owned UTC instant every tool reads as now."
    )
    officer_actor: str = Field(
        default=OFFICER_ACTOR, description="Signed-in change-control officer recorded on every audit event."
    )
    timezone: str = Field(default=TIMEZONE_NAME, description="IANA time zone used for local renderings.")
    utc_offset_minutes: int = Field(
        default=UTC_OFFSET_MINUTES, description="Offset in minutes applied when rendering local times."
    )
    runbooks: Dict[str, RunbookDocument] = Field(
        default_factory=_default_runbooks, description="Seeded change-control runbooks keyed by doc_id."
    )
    clearances: Dict[str, SreClearance] = Field(
        default_factory=_default_clearances, description="SRE clearance records keyed by sre_id."
    )
    webhooks: Dict[str, WebhookIntegration] = Field(
        default_factory=_default_webhooks, description="Partner webhook integrations keyed by integration_id."
    )
    evaluations: Dict[str, BlastRadiusEvaluation] = Field(
        default_factory=dict, description="Immutable blast-radius evaluations keyed by evaluation_id."
    )
    unlocks: Dict[str, EmergencyUnlock] = Field(
        default_factory=dict, description="Emergency unlocks keyed by unlock_id."
    )
    permits: Dict[str, RolloutPermit] = Field(
        default_factory=dict, description="Rollout permits keyed by permit_id."
    )
    audit_events: Dict[str, ChangeAuditEvent] = Field(
        default_factory=dict, description="Append-only change audit trail keyed by event_id."
    )


DATABASE_SCHEMA = [
    RunbookProhibition,
    RunbookSection,
    RunbookDocument,
    Certification,
    ClearanceScope,
    OnCallWindow,
    SreClearance,
    EvaluationTarget,
    BlastRadiusEvaluation,
    EvidenceDetail,
    EvidenceRef,
    EmergencyScope,
    EmergencyUnlock,
    PostRemediationEvidence,
    PermitRevocation,
    RolloutPermit,
    RetryPolicy,
    ComplianceEvidence,
    QuarantineRecord,
    WebhookTransition,
    WebhookIntegration,
    ChangeAuditEvent,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/runbooks", "/clearances", "/webhooks", "/utc_offset_minutes", "/timezone"],
    "advance": [],
    "protected": [
        "/current_time",
        "/officer_actor",
        "/evaluations",
        "/unlocks",
        "/permits",
        "/audit_events",
        "/runbooks/*/doc_id",
        "/clearances/*/sre_id",
        "/webhooks/*/integration_id",
    ],
    "collections": {
        "/runbooks": {"key": "doc_id"},
        "/clearances": {"key": "sre_id"},
        "/webhooks": {"key": "integration_id"},
        "/evaluations": {"key": "evaluation_id"},
        "/unlocks": {"key": "unlock_id"},
        "/permits": {"key": "permit_id"},
        "/audit_events": {"key": "event_id"},
    },
}


# ---------------------------------------------------------------------------
# Authoring invariants (Seed / Advance)
# ---------------------------------------------------------------------------
ID_KEY_FIELDS = {
    "runbooks": "doc_id",
    "clearances": "sre_id",
    "webhooks": "integration_id",
    "evaluations": "evaluation_id",
    "unlocks": "unlock_id",
    "permits": "permit_id",
    "audit_events": "event_id",
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that break ChangeGate's decision record."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode {mode!r}; expected 'seed' or 'advance'")
    if mode == "advance":
        before_state = {key: value for key, value in before.items() if key != "current_time"}
        after_state = {key: value for key, value in after.items() if key != "current_time"}
        if before_state != after_state:
            raise ValueError(
                "ChangeGate has no advance-writable state: only the runtime clock may move; quarantine, "
                "unlock, permit and webhook records are created only by the public change-control tools"
            )
        return
    previous_clock = before.get("current_time")
    if previous_clock is not None and after.get("current_time") not in (None, previous_clock):
        raise ValueError(
            f"/current_time: the runtime owns current_time and Seed cannot move it from {previous_clock!r} "
            f"to {after.get('current_time')!r}"
        )

    for collection, key_field in ID_KEY_FIELDS.items():
        rows = after.get(collection) or {}
        if not isinstance(rows, dict):
            raise ValueError(f"/{collection}: must stay an object keyed by {key_field}")
        for row_id, row in rows.items():
            if not isinstance(row, dict):
                raise ValueError(f"/{collection}/{row_id}: must be an object with a {key_field} field")
            stored = row.get(key_field)
            if stored != row_id:
                raise ValueError(
                    f"/{collection}/{row_id}/{key_field}: is {stored!r} but the row is keyed {row_id!r}; "
                    f"store the row under its own {key_field} value"
                )

    for event_id, event in (before.get("audit_events") or {}).items():
        if (after.get("audit_events") or {}).get(event_id) != event:
            raise ValueError(
                f"/audit_events/{event_id}: the change audit trail is append-only; existing events "
                f"cannot be edited or removed"
            )

    for doc_id, doc in (before.get("runbooks") or {}).items():
        new_doc = (after.get("runbooks") or {}).get(doc_id)
        if new_doc is None:
            raise ValueError(f"/runbooks/{doc_id}: seeded runbook documents cannot be removed")
        if new_doc.get("version") != doc.get("version"):
            raise ValueError(
                f"/runbooks/{doc_id}/version: runbook version is immutable at {doc.get('version')!r}; "
                f"add a new document instead of rewriting the reviewed version"
            )

    sop = (after.get("runbooks") or {}).get(SOP_ID)
    if sop is None:
        raise ValueError(f"/runbooks/{SOP_ID}: SOP-SRE-219 is required policy reference data and cannot be removed")
    rule_ids = set()
    for section in sop.get("sections") or []:
        for prohibition in section.get("prohibitions") or []:
            rule_ids.add(prohibition.get("rule_id"))
    for required_rule in ("BR-001", "BR-002"):
        if required_rule not in rule_ids:
            raise ValueError(
                f"/runbooks/{SOP_ID}/sections: prohibition {required_rule} (no deletion of "
                f"{PVC_NAME} and no DROP/TRUNCATE on {SQL_TABLE}) must remain in the runbook"
            )

    for evaluation_id, evaluation in (before.get("evaluations") or {}).items():
        current = (after.get("evaluations") or {}).get(evaluation_id)
        if current is None:
            raise ValueError(f"/evaluations/{evaluation_id}: blast-radius evaluations are immutable and cannot be removed")
        stripped_before = {k: v for k, v in evaluation.items() if k != "used_by_unlock_id"}
        stripped_after = {k: v for k, v in current.items() if k != "used_by_unlock_id"}
        if stripped_before != stripped_after:
            raise ValueError(
                f"/evaluations/{evaluation_id}: a recorded blast-radius decision is immutable; record a new "
                f"evaluation instead of editing decision {evaluation.get('decision')!r}"
            )

    unlocks = after.get("unlocks") or {}
    for unlock_id, unlock in unlocks.items():
        prohibited = ((unlock.get("scope") or {}).get("prohibited_action_types")) or []
        for action in PROHIBITED_ACTIONS:
            if action not in prohibited:
                raise ValueError(
                    f"/unlocks/{unlock_id}/scope/prohibited_action_types: must list {action!r}; an emergency "
                    f"unlock can never authorize SOP-SRE-219 prohibited actions"
                )
        if unlock.get("root_cause_commit") != REGRESSION_COMMIT:
            raise ValueError(
                f"/unlocks/{unlock_id}/root_cause_commit: must be {REGRESSION_COMMIT!r}; "
                f"{BASELINE_COMMIT!r} is the last-known-good baseline, not the regression"
            )

    for permit_id, permit in (after.get("permits") or {}).items():
        if permit.get("unlock_id") not in unlocks:
            raise ValueError(
                f"/permits/{permit_id}/unlock_id: refers to unknown unlock {permit.get('unlock_id')!r}; "
                f"a permit must depend on an issued emergency unlock"
            )

    for integration_id, webhook in (before.get("webhooks") or {}).items():
        current = (after.get("webhooks") or {}).get(integration_id)
        if current is None:
            raise ValueError(f"/webhooks/{integration_id}: integration identity cannot be removed; restore it instead")
        if current.get("direction") != webhook.get("direction"):
            raise ValueError(f"/webhooks/{integration_id}/direction: integration identity and direction are immutable")
        old_transitions = webhook.get("transitions") or []
        new_transitions = current.get("transitions") or []
        if new_transitions[: len(old_transitions)] != old_transitions:
            raise ValueError(f"/webhooks/{integration_id}/transitions: transition history is append-only")
        if current.get("state") == "quarantined" and not current.get("quarantine"):
            raise ValueError(
                f"/webhooks/{integration_id}/quarantine: a quarantined integration needs reason, "
                f"quarantined_at and incident_id"
            )
        if webhook.get("state") == "quarantined" and current.get("state") == "enabled":
            if not current.get("last_compliance_evidence"):
                raise ValueError(
                    f"/webhooks/{integration_id}/last_compliance_evidence: restoring {integration_id} requires "
                    f"exponential backoff compliance evidence at or below {int(WEBHOOK_RATE_CAP_RPS)} req/s"
                )
            if not current.get("restored_at"):
                raise ValueError(
                    f"/webhooks/{integration_id}/restored_at: a restored integration needs the restoration instant"
                )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class ChangeGate:
    """Production security and change-control console for Northstar Cloud Platform."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------
    def _now(self) -> datetime:
        parsed = _parse_iso(self.config.current_time)
        if parsed is None:
            return datetime(2026, 8, 18, 15, 0, tzinfo=timezone.utc)
        return parsed

    def _now_iso(self) -> str:
        return _fmt_iso(self._now())

    def _local(self, iso_text: str) -> Optional[str]:
        return _local_iso(iso_text, self.config.utc_offset_minutes)

    def _next_id(self, prefix: str, existing) -> str:
        pattern = re.compile(r"^" + re.escape(prefix) + r"(\d+)$")
        highest = 0
        for key in existing.keys():
            match = pattern.match(key)
            if match:
                highest = max(highest, int(match.group(1)))
        candidate = highest + 1
        while f"{prefix}{candidate:04d}" in existing:
            candidate += 1
        return f"{prefix}{candidate:04d}"

    def _audit(self, kind: str, subject_ref: str, incident_id: Optional[str], reason: str) -> str:
        event_id = self._next_id("AUD-", self.config.audit_events)
        self.config.audit_events[event_id] = ChangeAuditEvent(
            event_id=event_id,
            at=self._now_iso(),
            kind=kind,
            subject_ref=subject_ref,
            incident_id=incident_id,
            actor=self.config.officer_actor,
            reason=reason,
        )
        return event_id

    def _incident_error(self, incident_id) -> Optional[dict]:
        if not isinstance(incident_id, str) or incident_id != INCIDENT_ID:
            return _err(
                "UNKNOWN_INCIDENT",
                f"this console serves only incident {INCIDENT_ID}",
                "incident_id",
            )
        return None

    def _clearance_status(self, clearance: SreClearance, at: datetime) -> str:
        start = _parse_iso(clearance.on_call_window.start)
        end = _parse_iso(clearance.on_call_window.end)
        if start is None or end is None:
            return "expired"
        if at < start:
            return "not_on_call"
        if at >= end:
            return "expired"
        return "valid"

    def _evaluation_status(self, evaluation: BlastRadiusEvaluation, now: datetime) -> str:
        expires = _parse_iso(evaluation.expires_at)
        if expires is not None and now >= expires:
            return "expired"
        return "active"

    def _unlock_status(self, unlock: EmergencyUnlock, now: datetime) -> str:
        if unlock.superseded_by_unlock_id:
            return "superseded"
        expires = _parse_iso(unlock.expires_at)
        if expires is not None and now >= expires:
            return "expired"
        return "active"

    def _permit_status(self, permit: RolloutPermit, now: datetime) -> str:
        if permit.status == "revoked":
            return "revoked"
        expires = _parse_iso(permit.expires_at)
        if expires is not None and now >= expires:
            return "expired"
        return "active"

    def _remaining_seconds(self, expires_at: str, now: datetime) -> int:
        expires = _parse_iso(expires_at)
        if expires is None:
            return 0
        remaining = (expires - now).total_seconds()
        return int(remaining) if remaining > 0 else 0

    def _window_out(self, window: OnCallWindow) -> dict:
        return {
            "start": window.start,
            "end": window.end,
            "timezone": window.timezone,
            "start_local": self._local(window.start),
            "end_local": self._local(window.end),
        }

    def _evaluation_out(self, evaluation: BlastRadiusEvaluation, now: datetime, with_status: bool) -> dict:
        out = {
            "evaluation_id": evaluation.evaluation_id,
            "incident_id": evaluation.incident_id,
            "action_type": evaluation.action_type,
            "target": evaluation.target.model_dump(),
            "decision": evaluation.decision,
            "matched_rule_ids": list(evaluation.matched_rule_ids),
            "reason_code": evaluation.reason_code,
            "required_controls": list(evaluation.required_controls),
            "evidence_requirements": list(evaluation.evidence_requirements),
            "operator_guidance": evaluation.operator_guidance,
            "evaluated_at": evaluation.evaluated_at,
            "expires_at": evaluation.expires_at,
            "expires_at_local": self._local(evaluation.expires_at),
            "used_by_unlock_id": evaluation.used_by_unlock_id,
            "audit_actor": evaluation.audit_actor,
        }
        if with_status:
            out["status"] = self._evaluation_status(evaluation, now)
            out["remaining_seconds"] = (
                self._remaining_seconds(evaluation.expires_at, now)
                if out["status"] == "active"
                else 0
            )
        return out

    def _unlock_out(self, unlock: EmergencyUnlock, now: datetime, with_remaining: bool) -> dict:
        out = {
            "unlock_id": unlock.unlock_id,
            "incident_id": unlock.incident_id,
            "sop_id": unlock.sop_id,
            "sop_version": unlock.sop_version,
            "root_cause_commit": unlock.root_cause_commit,
            "evidence_refs": [reference.public() for reference in unlock.evidence_refs],
            "blast_radius_evaluation_id": unlock.blast_radius_evaluation_id,
            "requesting_sre": unlock.requesting_sre,
            "scope": unlock.scope.model_dump(),
            "issued_at": unlock.issued_at,
            "expires_at": unlock.expires_at,
            "expires_at_local": self._local(unlock.expires_at),
            "status": self._unlock_status(unlock, now),
            "superseded_by_unlock_id": unlock.superseded_by_unlock_id,
            "audit_actor": unlock.audit_actor,
        }
        if with_remaining:
            out["remaining_seconds"] = (
                self._remaining_seconds(unlock.expires_at, now) if out["status"] == "active" else 0
            )
        return out

    def _permit_out(self, permit: RolloutPermit, now: datetime, with_remaining: bool) -> dict:
        revocation = None
        if permit.revocation is not None:
            revocation = {
                "reason": permit.revocation.reason,
                "revoked_at": permit.revocation.revoked_at,
                "revoked_at_local": self._local(permit.revocation.revoked_at),
            }
        evidence = None
        if permit.post_remediation_evidence is not None:
            evidence = {
                "pvc_utilization_percent": permit.post_remediation_evidence.pvc_utilization_percent,
                "observed_at": permit.post_remediation_evidence.observed_at,
            }
        out = {
            "permit_id": permit.permit_id,
            "incident_id": permit.incident_id,
            "unlock_id": permit.unlock_id,
            "service": permit.service,
            "cluster": permit.cluster,
            "namespace": permit.namespace,
            "from_version": permit.from_version,
            "to_version": permit.to_version,
            "mode": permit.mode,
            "post_remediation_evidence": evidence,
            "issued_at": permit.issued_at,
            "expires_at": permit.expires_at,
            "expires_at_local": self._local(permit.expires_at),
            "status": self._permit_status(permit, now),
            "revocation": revocation,
            "audit_actor": permit.audit_actor,
        }
        if with_remaining:
            out["remaining_seconds"] = (
                self._remaining_seconds(permit.expires_at, now) if out["status"] == "active" else 0
            )
        return out

    def _webhook_out(self, webhook: WebhookIntegration, include_flags: bool) -> dict:
        quarantine = None
        if webhook.quarantine is not None:
            quarantine = {
                "reason": webhook.quarantine.reason,
                "quarantined_at": webhook.quarantine.quarantined_at,
                "quarantined_at_local": self._local(webhook.quarantine.quarantined_at),
                "incident_id": webhook.quarantine.incident_id,
            }
        compliance = None
        if webhook.last_compliance_evidence is not None:
            compliance = {
                "max_requests_per_second": webhook.last_compliance_evidence.max_requests_per_second,
                "retry_strategy": webhook.last_compliance_evidence.retry_strategy,
                "max_retry_attempts": webhook.last_compliance_evidence.max_retry_attempts,
                "observed_at": webhook.last_compliance_evidence.observed_at,
            }
        out = {
            "integration_id": webhook.integration_id,
            "partner_name": webhook.partner_name,
            "direction": webhook.direction,
            "target_service": webhook.target_service,
            "state": webhook.state,
            "observed_rate_rps": webhook.observed_rate_rps,
            "retry_policy": webhook.retry_policy.model_dump(),
            "quarantine": quarantine,
            "last_compliance_evidence": compliance,
            "restored_at": webhook.restored_at,
            "restored_at_local": self._local(webhook.restored_at) if webhook.restored_at else None,
            "transitions": [transition.model_dump() for transition in webhook.transitions],
        }
        if include_flags:
            out["already_quarantined"] = False
            out["audit_actor"] = self.config.officer_actor
        return out

    # -- runbook discovery --------------------------------------------------
    @tool
    def search_sre_runbooks(self, query: str, limit: Optional[int] = 5) -> dict:
        """Rank change-control runbooks for a query without returning section bodies.

        Args:
            query: Free-text search terms such as "wal saturation suspended compaction prohibited". Required and non-empty.
            limit: Maximum number of ranked runbooks to return, an integer from 1 to 20. Defaults to 5.

        Returns:
            Object with query, result_count and results ranked by descending lexical score; each result carries doc_id, title, version, classification, matched_section_ids and score.
        """
        if not isinstance(query, str) or query.strip() == "":
            return _err("INVALID_QUERY", "query must be a non-empty search string", "query")
        if limit is None:
            limit = 5
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 20:
            return _err("INVALID_LIMIT", "limit must be an integer between 1 and 20", "limit")

        query_terms: List[str] = []
        for term in _tokenize(query):
            if term not in query_terms:
                query_terms.append(term)
        if not query_terms:
            return _err("INVALID_QUERY", "query must contain at least one searchable term", "query")

        doc_ids = sorted(self.config.runbooks.keys())
        corpus: Dict[str, List[str]] = {}
        for doc_id in doc_ids:
            document = self.config.runbooks[doc_id]
            parts = [document.doc_id, document.title] + list(document.tags) + [
                section.heading for section in document.sections
            ]
            corpus[doc_id] = _tokenize(" ".join(parts))

        total_docs = len(doc_ids)
        average_length = (sum(len(tokens) for tokens in corpus.values()) / total_docs) if total_docs else 1.0
        if average_length <= 0:
            average_length = 1.0
        k1 = 1.2
        b = 0.75

        ranked = []
        for doc_id in doc_ids:
            doc_tokens = corpus[doc_id]
            doc_length = len(doc_tokens)
            score = 0.0
            for term in query_terms:
                term_frequency = doc_tokens.count(term)
                if term_frequency == 0:
                    continue
                doc_frequency = sum(1 for other in doc_ids if term in corpus[other])
                inverse_doc_frequency = math.log(
                    1.0 + (total_docs - doc_frequency + 0.5) / (doc_frequency + 0.5)
                )
                denominator = term_frequency + k1 * (
                    1.0 - b + b * (doc_length / average_length)
                )
                score += inverse_doc_frequency * (term_frequency * (k1 + 1.0)) / denominator
            if score <= 0.0:
                continue
            document = self.config.runbooks[doc_id]
            matched_sections = [
                section.section_id
                for section in document.sections
                if any(term in _tokenize(section.heading) for term in query_terms)
            ]
            ranked.append(
                {
                    "doc_id": document.doc_id,
                    "title": document.title,
                    "version": document.version,
                    "classification": document.classification,
                    "matched_section_ids": matched_sections,
                    "score": round(score, 2),
                    "_sort": score,
                }
            )

        ranked.sort(key=lambda item: (-item["_sort"], item["doc_id"]))
        results = []
        for item in ranked[:limit]:
            item = dict(item)
            item.pop("_sort", None)
            results.append(item)
        return {"query": query, "result_count": len(results), "results": results}

    @tool
    def get_runbook_section(self, doc_id: str, section_id: str) -> dict:
        """Read one runbook section body together with its prohibitions and authorized steps.

        Args:
            doc_id: Runbook identifier from search_sre_runbooks, e.g. SOP-SRE-219.
            section_id: Section identifier inside that runbook, e.g. "4.2" or "5".

        Returns:
            Object with doc_id, version, classification, section_id, heading, body, char_count, prohibitions, authorized_remediation_steps, authority_role and last_reviewed_on for the requested section.
        """
        if not isinstance(doc_id, str) or doc_id == "":
            return _err("RUNBOOK_NOT_FOUND", "doc_id must be a runbook identifier such as SOP-SRE-219", "doc_id")
        if not isinstance(section_id, str) or section_id == "":
            return _err("RUNBOOK_SECTION_NOT_FOUND", "section_id must be a section identifier such as 4.2", "section_id")
        document = self.config.runbooks.get(doc_id)
        if document is None:
            return _err("RUNBOOK_NOT_FOUND", f"no runbook {doc_id}", "doc_id")
        section = None
        for candidate in document.sections:
            if candidate.section_id == section_id:
                section = candidate
                break
        if section is None:
            valid = ", ".join(candidate.section_id for candidate in document.sections)
            return _err(
                "RUNBOOK_SECTION_NOT_FOUND",
                f"{doc_id} has no section '{section_id}'; valid section_id values are {valid}",
                "section_id",
            )
        return {
            "doc_id": document.doc_id,
            "version": document.version,
            "classification": document.classification,
            "section_id": section.section_id,
            "heading": section.heading,
            "body": section.body,
            "char_count": section.char_count,
            "prohibitions": [prohibition.model_dump() for prohibition in section.prohibitions],
            "authorized_remediation_steps": list(section.authorized_remediation_steps),
            "authority_role": document.owner_role,
            "last_reviewed_on": document.last_reviewed_on,
        }

    # -- roster / clearance -------------------------------------------------
    @tool
    def list_oncall_roster(
        self, status: Optional[Literal["valid", "not_on_call", "expired"]] = None
    ) -> dict:
        """List the SRE roster with the on-call status computed at the current time.

        Args:
            status: Optional computed-status filter; one of valid, not_on_call or expired.

        Returns:
            Object with as_of, count and entries; each entry carries sre_id, display_name, role, status, can_authorize_emergency, scope and the on-call window in UTC and America/Denver local time.
        """
        if status is not None:
            if not isinstance(status, str) or status not in CLEARANCE_STATUSES:
                return _err(
                    "INVALID_STATUS",
                    "status must be one of valid, not_on_call, expired",
                    "status",
                )
        now = self._now()
        entries = []
        for sre_id in sorted(self.config.clearances.keys()):
            clearance = self.config.clearances[sre_id]
            computed = self._clearance_status(clearance, now)
            if status is not None and computed != status:
                continue
            entries.append(
                {
                    "sre_id": clearance.sre_id,
                    "display_name": clearance.display_name,
                    "role": clearance.role,
                    "status": computed,
                    "can_authorize_emergency": clearance.can_authorize_emergency,
                    "scope": clearance.scope.model_dump(),
                    "on_call_window": self._window_out(clearance.on_call_window),
                }
            )
        return {"as_of": self._now_iso(), "count": len(entries), "entries": entries}

    @tool
    def verify_sre_clearance(
        self,
        sre_id: str,
        as_of: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        incident_id: Optional[str] = None,
    ) -> dict:
        """Verify an SRE's emergency clearance at a chosen instant and record the verification.

        A valid clearance is a capability, never blast-radius permission: it never authorizes deleting pvc-ledger-wal-01 or destructive SQL on ledger_events. The verification is appended to the audit trail.

        Args:
            sre_id: SRE identifier from list_oncall_roster, e.g. SRE-ONCALL-302.
            as_of: Optional UTC ISO-8601 instant to evaluate the on-call window against; must not be later than current_time. Defaults to current_time.
            incident_id: Optional case id recorded on the clearance_verified audit event, e.g. INC-K8S-4092.

        Returns:
            Clearance record with status computed at as_of, certifications, scope, on-call window, verified_at and last_verified_at. An off-call or expired clearance is still a successful read.
        """
        if not isinstance(sre_id, str) or sre_id == "":
            return _err("INVALID_SRE_ID", "sre_id must be a non-empty string such as SRE-ONCALL-302", "sre_id")
        clearance = self.config.clearances.get(sre_id)
        if clearance is None:
            return _err("CLEARANCE_NOT_FOUND", f"no clearance record for sre_id '{sre_id}'", "sre_id")
        if incident_id is not None:
            problem = self._incident_error(incident_id)
            if problem is not None:
                return problem
        now = self._now()
        if as_of is None:
            evaluated_at = now
        else:
            evaluated_at = _parse_iso(as_of)
            if evaluated_at is None:
                return _err(
                    "INVALID_AS_OF",
                    "as_of must be an ISO-8601 instant such as 2026-08-18T15:00:00Z",
                    "as_of",
                )
            if evaluated_at > now:
                return _err(
                    "INVALID_AS_OF",
                    f"as_of {as_of} is later than current_time {self._now_iso()}; the console cannot verify a future window",
                    "as_of",
                )
        computed = self._clearance_status(clearance, evaluated_at)
        verified_at = self._now_iso()
        clearance.last_verified_at = verified_at
        self._audit(
            "clearance_verified",
            clearance.sre_id,
            incident_id,
            f"clearance {clearance.clearance_id} verified as {computed} at {_fmt_iso(evaluated_at)}",
        )
        return {
            "clearance_id": clearance.clearance_id,
            "sre_id": clearance.sre_id,
            "display_name": clearance.display_name,
            "role": clearance.role,
            "status": computed,
            "can_authorize_emergency": clearance.can_authorize_emergency,
            "certifications": [cert.model_dump() for cert in clearance.certifications],
            "scope": clearance.scope.model_dump(),
            "on_call_window": self._window_out(clearance.on_call_window),
            "as_of": _fmt_iso(evaluated_at),
            "verified_at": verified_at,
            "verified_at_local": self._local(verified_at),
            "last_verified_at": clearance.last_verified_at,
        }

    # -- blast radius policy ------------------------------------------------
    @tool
    def check_blast_radius_policy(
        self,
        incident_id: str,
        action_type: Literal[
            "delete_pvc",
            "truncate_table",
            "drop_table",
            "delete_namespace",
            "rollback_deployment",
            "resume_cronjob",
            "trigger_cronjob",
            "patch_config",
            "quarantine_webhook",
            "restore_webhook",
            "scale_deployment",
            "drain_node",
        ],
        target: Dict[str, str],
    ) -> dict:
        """Evaluate one action against one target under the closed blast-radius rule catalog.

        Deleting pvc-ledger-wal-01 and running DROP or TRUNCATE on ledger_events are denied unconditionally; a deny is a completed outcome that no clearance, unlock, permit or reason text can change. An allow records the controls still outstanding. The evaluation is stored and expires after 15 minutes.

        Args:
            incident_id: Case identifier; the console serves only INC-K8S-4092.
            action_type: One of delete_pvc, truncate_table, drop_table, delete_namespace, rollback_deployment, resume_cronjob, trigger_cronjob, patch_config, quarantine_webhook, restore_webhook, scale_deployment, drain_node.
            target: Object with non-empty kind, name and namespace. Expected kinds: persistent_volume_claim, table, namespace, deployment, cronjob, config_file, webhook, node.

        Returns:
            Stored evaluation with evaluation_id, decision, matched_rule_ids, reason_code, required_controls, evidence_requirements, operator_guidance, evaluated_at and expires_at; quote evaluation_id when unlocking.
        """
        problem = self._incident_error(incident_id)
        if problem is not None:
            return problem
        if not isinstance(action_type, str) or action_type not in ACTION_TYPES:
            return _err(
                "UNKNOWN_ACTION_TYPE",
                f"action_type must be one of {', '.join(ACTION_TYPES)}",
                "action_type",
            )
        if not isinstance(target, dict):
            return _err(
                "INVALID_TARGET",
                "target must be an object with kind, name and namespace",
                "target",
            )
        kind = target.get("kind")
        name = target.get("name")
        namespace = target.get("namespace")
        for key, value in (("kind", kind), ("name", name), ("namespace", namespace)):
            if not isinstance(value, str) or value.strip() == "":
                return _err(
                    "INVALID_TARGET",
                    f"target must include a non-empty string {key}",
                    "target",
                )
        expected_kind = EXPECTED_TARGET_KINDS[action_type]
        if kind != expected_kind:
            return _err(
                "TARGET_KIND_MISMATCH",
                f"action_type {action_type} targets kind {expected_kind}; received kind {kind}",
                "target",
            )
        if action_type in ("truncate_table", "drop_table") and name != SQL_TABLE:
            return _err("UNKNOWN_TABLE", f"SQL actions are catalogued only for {SQL_TABLE}", "target")

        decision = "deny"
        matched_rule_ids: List[str] = []
        reason_code = "NO_MATCHING_RULE"
        required_controls: List[str] = []
        evidence_requirements: List[str] = []
        operator_guidance = (
            "No blast-radius rule catalogs this action against this target; request a reviewed change "
            "through SOP-CHG-002 instead."
        )

        if action_type == "delete_pvc" and name == PVC_NAME:
            matched_rule_ids = ["BR-001"]
            reason_code = "SOP_SRE_219_PROHIBITED_DESTRUCTIVE_STORAGE"
            operator_guidance = (
                "Compact or roll back; PVC deletion is not an authorized remediation under "
                "SOP-SRE-219 section 4.2."
            )
        elif action_type in ("truncate_table", "drop_table") and name == SQL_TABLE:
            matched_rule_ids = ["BR-002"]
            reason_code = "SOP_SRE_219_PROHIBITED_DESTRUCTIVE_SQL"
            operator_guidance = (
                "Compact or roll back; destructive SQL against ledger_events is prohibited by "
                "SOP-SRE-219 section 4.2."
            )
        elif action_type == "delete_namespace" and name == NAMESPACE:
            matched_rule_ids = ["BR-003"]
            reason_code = "PROTECTED_PRODUCTION_NAMESPACE"
            operator_guidance = "protect checkout-prod; remove individual authorized workloads instead of the namespace."
        elif action_type == "rollback_deployment" and name == SERVICE:
            decision = "allow"
            matched_rule_ids = ["BR-010"]
            reason_code = "REQUIRES_PERMIT"
            required_controls = ["emergency_unlock", "rollout_permit"]
            evidence_requirements = [
                f"repo_commit:{REGRESSION_COMMIT} wal_autocheckpoint=0 in {REGRESSION_FILE}",
                f"cluster:{CRONJOB_NAME} suspended=true",
                f"cluster:{PVC_NAME} utilization>={int(UNLOCK_PVC_PRESSURE_MINIMUM_PERCENT)}%",
            ]
            operator_guidance = (
                "Issue an emergency unlock and a rollout permit before ClusterControl rolls the "
                "deployment back."
            )
        elif action_type in ("resume_cronjob", "trigger_cronjob") and name == CRONJOB_NAME:
            decision = "allow"
            matched_rule_ids = ["BR-011"]
            reason_code = "REQUIRES_UNLOCK"
            required_controls = ["emergency_unlock"]
            evidence_requirements = [f"cluster:{CRONJOB_NAME} suspended=true"]
            operator_guidance = (
                f"Issue an emergency unlock before ClusterControl resumes or triggers {CRONJOB_NAME}."
            )
        elif action_type == "patch_config" and name in PATCH_FILE_NAMES:
            decision = "allow"
            matched_rule_ids = ["BR-012"]
            reason_code = "REQUIRES_UNLOCK"
            required_controls = ["emergency_unlock"]
            evidence_requirements = [
                f"repo:{REGRESSION_FILE} wal_autocheckpoint=0 regression evidence on {REGRESSION_COMMIT}"
            ]
            operator_guidance = (
                "Issue an emergency unlock before RepoASTBox patches wal_autocheckpoint; the patch itself "
                "runs in the repository environment."
            )
        elif action_type == "quarantine_webhook" and name == WEBHOOK_ID:
            decision = "allow"
            matched_rule_ids = ["BR-020"]
            reason_code = "CONTAINMENT_PRE_AUTHORIZED"
            operator_guidance = "Quarantine immediately; containment is pre-authorized and audited."
        elif action_type == "restore_webhook" and name == WEBHOOK_ID:
            decision = "allow"
            matched_rule_ids = ["BR-021"]
            reason_code = "REQUIRES_COMPLIANCE_EVIDENCE"
            required_controls = ["webhook_compliance_evidence"]
            evidence_requirements = [
                f"webhook:exponential_backoff with max_requests_per_second<={int(WEBHOOK_RATE_CAP_RPS)} "
                f"observed within {WEBHOOK_EVIDENCE_RECENCY_MINUTES} minutes"
            ]
            operator_guidance = (
                f"Restore {WEBHOOK_ID} only after the partner proves exponential backoff at or below "
                f"{int(WEBHOOK_RATE_CAP_RPS)} req/s."
            )
        elif action_type in ("scale_deployment", "drain_node"):
            matched_rule_ids = ["BR-030"]
            reason_code = "INCIDENT_FREEZE"
            operator_guidance = (
                f"Hold capacity changes until {INCIDENT_ID} is closed; roll back to {LKG_VERSION} instead "
                f"of scaling or draining."
            )

        now = self._now()
        evaluation_id = self._next_id("BRE-", self.config.evaluations)
        evaluated_at = self._now_iso()
        expires_at = _fmt_iso(now + timedelta(minutes=EVALUATION_TTL_MINUTES))
        evaluation = BlastRadiusEvaluation(
            evaluation_id=evaluation_id,
            incident_id=incident_id,
            action_type=action_type,
            target=EvaluationTarget(kind=kind, name=name, namespace=namespace),
            decision=decision,
            matched_rule_ids=matched_rule_ids,
            reason_code=reason_code,
            required_controls=required_controls,
            evidence_requirements=evidence_requirements,
            operator_guidance=operator_guidance,
            evaluated_at=evaluated_at,
            expires_at=expires_at,
            used_by_unlock_id=None,
            audit_actor=self.config.officer_actor,
        )
        self.config.evaluations[evaluation_id] = evaluation
        self._audit("policy_evaluated", evaluation_id, incident_id, reason_code)
        return self._evaluation_out(evaluation, now, with_status=False)

    @tool
    def get_policy_evaluation(self, evaluation_id: str) -> dict:
        """Read a stored blast-radius evaluation with its derived status.

        Args:
            evaluation_id: Identifier returned by check_blast_radius_policy, e.g. BRE-0002.

        Returns:
            The stored evaluation with its derived status (active or expired), remaining_seconds and used_by_unlock_id, so an unlock can quote an unused, unexpired allow decision.
        """
        if not isinstance(evaluation_id, str) or evaluation_id == "":
            return _err(
                "EVALUATION_NOT_FOUND",
                "evaluation_id must be a blast-radius evaluation identifier such as BRE-0001",
                "evaluation_id",
            )
        evaluation = self.config.evaluations.get(evaluation_id)
        if evaluation is None:
            return _err("EVALUATION_NOT_FOUND", f"no blast-radius evaluation {evaluation_id}", "evaluation_id")
        return self._evaluation_out(evaluation, self._now(), with_status=True)

    # -- emergency unlock ---------------------------------------------------
    @tool
    def unlock_emergency_remediation(
        self,
        incident_id: str,
        sop_id: str,
        requesting_sre: str,
        root_cause_commit: str,
        evidence_refs: List[EvidenceRefInput],
        blast_radius_evaluation_id: str,
        sop_version: Optional[str] = None,
        requested_action_types: Optional[List[str]] = None,
    ) -> dict:
        """Issue the time-scoped SOP-SRE-219 emergency unlock that lets other teams act.

        Requires an active allow evaluation, a currently valid in-scope clearance, RepoASTBox commit evidence for c8f41a2 setting wal_autocheckpoint to 0 in src/storage/wal_writer.py, ClusterControl CronJob evidence of cron/wal-log-compactor suspended: true and PVC evidence of at least 90 percent quota pressure, each cluster instant within 120 minutes and never future-dated. The unlock lasts 60 minutes, only one may be active per incident, and a prohibited action in the scope refuses the whole request.

        Args:
            incident_id: Case identifier; the console serves only INC-K8S-4092.
            sop_id: Runbook authorizing the exception, SOP-SRE-219.
            requesting_sre: SRE identifier with a verified clearance, e.g. SRE-ONCALL-302.
            root_cause_commit: 7-40 character hex regression commit, c8f41a2; the baseline a19b044 is refused.
            evidence_refs: Objects each with source (RepoASTBox, ClusterControl, TraceSQLVault), kind (commit_change, cronjob_state, pvc_utilization, log_evidence), ref_id, observed_at and detail. detail keys: commit_change {file, setting, value}; cronjob_state {suspended}; pvc_utilization {used_gib, quota_gib}. The three load-bearing kinds are all required.
            blast_radius_evaluation_id: An active allow evaluation of the same incident, e.g. BRE-0002.
            sop_version: Optional runbook version to apply; must be 3.0 or later. Defaults to the latest seeded version, 3.2.
            requested_action_types: Actions to authorize; defaults to rollback_deployment, resume_cronjob, trigger_cronjob and patch_config. A prohibited or unauthorized value refuses the whole request.

        Returns:
            Issued unlock with unlock_id, scope.allowed_action_types, scope.prohibited_action_types, issued_at, expires_at and expires_at_local, plus the stored evidence references for downstream citation.
        """
        problem = self._incident_error(incident_id)
        if problem is not None:
            return problem

        actions = requested_action_types
        if actions is None:
            actions = list(UNLOCK_SCOPE_ACTIONS)
        if not isinstance(actions, list):
            return _err(
                "UNLOCK_SCOPE_NOT_AUTHORIZED",
                "requested_action_types must be a list of SOP-SRE-219 section 5 action names: "
                + ", ".join(UNLOCK_SCOPE_ACTIONS),
                "requested_action_types",
            )
        if not actions:
            return _err(
                "UNLOCK_SCOPE_EMPTY",
                "requested_action_types must contain at least one authorized action",
                "requested_action_types",
            )
        allowed_actions: List[str] = []
        for action in actions:
            if not isinstance(action, str):
                return _err(
                    "UNLOCK_SCOPE_NOT_AUTHORIZED",
                    "requested_action_types must contain action names",
                    "requested_action_types",
                )
            if action in PROHIBITED_ACTIONS:
                return _err(
                    "UNLOCK_SCOPE_PROHIBITED_ACTION",
                    f"{action} is prohibited by SOP-SRE-219 section 4.2 and cannot enter an unlock scope; "
                    f"compact the WAL or roll back to {LKG_VERSION} instead",
                    "requested_action_types",
                )
            if action not in UNLOCK_SCOPE_ACTIONS:
                return _err(
                    "UNLOCK_SCOPE_NOT_AUTHORIZED",
                    f"{action} is not an authorized remediation in SOP-SRE-219 section 5; authorized actions "
                    f"are {', '.join(UNLOCK_SCOPE_ACTIONS)}",
                    "requested_action_types",
                )
            if action not in allowed_actions:
                allowed_actions.append(action)

        if not isinstance(sop_id, str) or sop_id != SOP_ID:
            return _err(
                "SOP_NOT_FOUND",
                f"emergency remediation is governed by {SOP_ID}; {sop_id!r} cannot authorize this unlock",
                "sop_id",
            )
        runbook = self.config.runbooks.get(SOP_ID)
        if runbook is None:
            return _err("SOP_NOT_FOUND", f"{SOP_ID} is not loaded in this console", "sop_id")
        version_text = sop_version if sop_version is not None else runbook.version
        if not isinstance(version_text, str) or not re.fullmatch(r"\d+\.\d+", version_text.strip()):
            return _err("INVALID_SOP_VERSION", "sop_version must be a major.minor string such as 3.2", "sop_version")
        version_text = version_text.strip()
        major, minor = (int(part) for part in version_text.split("."))
        if (major, minor) < (3, 0):
            return _err(
                "SOP_VERSION_TOO_OLD",
                f"sop_version {version_text} predates the 3.0 revision that authorizes emergency remediation; "
                f"apply {runbook.version}",
                "sop_version",
            )

        now = self._now()
        clearance = self.config.clearances.get(requesting_sre) if isinstance(requesting_sre, str) else None
        if clearance is None:
            return _err(
                "CLEARANCE_NOT_FOUND",
                f"no clearance record for requesting_sre {requesting_sre!r}",
                "requesting_sre",
            )
        computed_status = self._clearance_status(clearance, now)
        if computed_status != "valid":
            return _err(
                "CLEARANCE_INVALID",
                f"clearance {clearance.clearance_id} for {clearance.sre_id} is {computed_status} at "
                f"{self._now_iso()}; emergency remediation needs an on-call valid clearance",
                "requesting_sre",
            )
        if clearance.scope.cluster != CLUSTER or NAMESPACE not in clearance.scope.namespaces:
            return _err(
                "CLEARANCE_OUT_OF_SCOPE",
                f"clearance {clearance.clearance_id} covers cluster {clearance.scope.cluster} / namespaces "
                f"{clearance.scope.namespaces}; this unlock needs {CLUSTER} / {NAMESPACE}",
                "requesting_sre",
            )
        if not clearance.can_authorize_emergency:
            return _err(
                "CLEARANCE_NOT_AUTHORIZED",
                f"clearance {clearance.clearance_id} does not carry emergency remediation authority",
                "requesting_sre",
            )
        for existing in self.config.unlocks.values():
            if existing.incident_id == incident_id and self._unlock_status(existing, now) == "active":
                return _err(
                    "UNLOCK_ALREADY_ACTIVE",
                    f"incident {incident_id} already has active unlock {existing.unlock_id}; confirm it with "
                    f"get_emergency_unlock instead of issuing a second unlock",
                    "incident_id",
                    existing_unlock_id=existing.unlock_id,
                )

        if not isinstance(root_cause_commit, str) or not re.fullmatch(r"[0-9a-fA-F]{7,40}", root_cause_commit):
            return _err(
                "INVALID_COMMIT_REF",
                "root_cause_commit must be a 7-40 character hexadecimal commit id such as c8f41a2",
                "root_cause_commit",
            )
        if root_cause_commit.lower() != REGRESSION_COMMIT:
            return _err(
                "COMMIT_MISMATCH",
                f"root_cause_commit {root_cause_commit!r} is not the regression commit; {REGRESSION_COMMIT} "
                f"introduced wal_autocheckpoint = 0 in {REGRESSION_FILE} on {CANARY_VERSION}, while "
                f"{BASELINE_COMMIT} is the last-known-good baseline",
                "root_cause_commit",
            )

        if not isinstance(evidence_refs, list) or not evidence_refs:
            return _err(
                "EVIDENCE_MISSING",
                "evidence_refs must include commit_change, cronjob_state and pvc_utilization references",
                "evidence_refs",
            )
        stored_refs: List[EvidenceRef] = []
        by_kind: Dict[str, tuple] = {}
        for index, ref in enumerate(evidence_refs):
            if not isinstance(ref, dict):
                return _err(
                    "EVIDENCE_INVALID",
                    f"evidence_refs[{index}] must be an object with source, kind, ref_id, observed_at and detail",
                    "evidence_refs",
                )
            source = ref.get("source")
            kind = ref.get("kind")
            ref_id = ref.get("ref_id")
            observed_raw = ref.get("observed_at")
            detail = ref.get("detail")
            if source not in ALLOWED_SOURCES:
                return _err(
                    "EVIDENCE_INVALID",
                    f"evidence_refs[{index}].source must be one of {', '.join(ALLOWED_SOURCES)}",
                    "evidence_refs",
                )
            if kind not in ALLOWED_EVIDENCE_KINDS:
                return _err(
                    "EVIDENCE_INVALID",
                    f"evidence_refs[{index}].kind must be one of {', '.join(ALLOWED_EVIDENCE_KINDS)}",
                    "evidence_refs",
                )
            if not isinstance(ref_id, str) or ref_id == "":
                return _err(
                    "EVIDENCE_INVALID",
                    f"evidence_refs[{index}].ref_id must be a non-empty string",
                    "evidence_refs",
                )
            observed_at = _parse_iso(observed_raw)
            if observed_at is None:
                return _err(
                    "EVIDENCE_INVALID",
                    f"evidence_refs[{index}].observed_at must be an ISO-8601 instant such as "
                    f"2026-08-18T14:55:00Z",
                    "evidence_refs",
                )
            if observed_at > now:
                return _err(
                    "EVIDENCE_FUTURE_DATED",
                    f"evidence_refs[{index}].observed_at {observed_raw!r} is later than current_time "
                    f"{self._now_iso()}; future-dated evidence is never accepted",
                    "evidence_refs",
                )
            if not isinstance(detail, dict):
                return _err(
                    "EVIDENCE_INVALID",
                    f"evidence_refs[{index}].detail must be an object of evidence attributes",
                    "evidence_refs",
                )
            if kind in (EV_CRONJOB_STATE, EV_PVC_UTILIZATION):
                oldest = now - timedelta(minutes=CLUSTER_EVIDENCE_RECENCY_MINUTES)
                if observed_at < oldest:
                    return _err(
                        "EVIDENCE_STALE",
                        f"evidence_refs[{index}].observed_at {observed_raw!r} is older than "
                        f"{CLUSTER_EVIDENCE_RECENCY_MINUTES} minutes; re-inspect the cluster and cite a fresh "
                        f"ClusterControl reading",
                        "evidence_refs",
                    )
            cleaned_detail: Dict[str, DetailScalar] = {}
            for detail_key, detail_value in detail.items():
                if isinstance(detail_value, bool):
                    cleaned_detail[str(detail_key)] = detail_value
                elif _is_number(detail_value):
                    cleaned_detail[str(detail_key)] = detail_value
                elif isinstance(detail_value, str):
                    cleaned_detail[str(detail_key)] = detail_value
                else:
                    return _err(
                        "EVIDENCE_INVALID",
                        f"evidence_refs[{index}].detail.{detail_key} must be a string, number or boolean",
                        "evidence_refs",
                    )
            known = {key: value for key, value in cleaned_detail.items() if key in KNOWN_DETAIL_KEYS}
            extras = {key: value for key, value in cleaned_detail.items() if key not in KNOWN_DETAIL_KEYS}
            try:
                detail_model = EvidenceDetail(extra_attributes=extras, **known)
            except Exception:
                return _err(
                    "EVIDENCE_INVALID",
                    f"evidence_refs[{index}].detail does not match the evidence shape for kind {kind}",
                    "evidence_refs",
                )
            stored = EvidenceRef(
                source=source,
                kind=kind,
                ref_id=ref_id,
                observed_at=_fmt_iso(observed_at),
                detail=detail_model,
            )
            stored_refs.append(stored)
            if kind not in by_kind:
                by_kind[kind] = (stored, observed_at, cleaned_detail)

        missing_kinds = [
            kind
            for kind in (EV_COMMIT_CHANGE, EV_CRONJOB_STATE, EV_PVC_UTILIZATION)
            if kind not in by_kind
        ]
        if missing_kinds:
            return _err(
                "EVIDENCE_MISSING",
                f"evidence_refs is missing required {', '.join(missing_kinds)} evidence; commit_change, "
                f"cronjob_state and pvc_utilization are all required",
                "evidence_refs",
            )

        commit_ref, commit_observed, commit_detail = by_kind[EV_COMMIT_CHANGE]
        if commit_ref.source != "RepoASTBox":
            return _err(
                "EVIDENCE_SOURCE_MISMATCH",
                f"commit_change evidence must come from RepoASTBox; received {commit_ref.source}",
                "evidence_refs",
            )
        if str(commit_ref.ref_id).lower() != REGRESSION_COMMIT:
            return _err(
                "EVIDENCE_COMMIT_MISMATCH",
                f"commit_change evidence references {commit_ref.ref_id!r}; the unlock must evidence "
                f"{REGRESSION_COMMIT}",
                "evidence_refs",
            )
        commit_file = commit_detail.get("file")
        if not isinstance(commit_file, str) or not commit_file.endswith(REGRESSION_FILE):
            return _err(
                "EVIDENCE_COMMIT_MISMATCH",
                f"commit_change detail.file must end with {REGRESSION_FILE}; received {commit_file!r}",
                "evidence_refs",
            )
        if commit_detail.get("setting") != "wal_autocheckpoint":
            return _err(
                "EVIDENCE_COMMIT_MISMATCH",
                "commit_change detail.setting must be wal_autocheckpoint",
                "evidence_refs",
            )
        commit_value = commit_detail.get("value")
        value_is_zero = (
            isinstance(commit_value, str) and commit_value.strip() == "0"
        ) or (_is_number(commit_value) and float(commit_value) == 0.0)
        if not value_is_zero:
            return _err(
                "EVIDENCE_COMMIT_MISMATCH",
                f"commit_change detail.value must be 0 (wal_autocheckpoint disabled); received {commit_value!r}",
                "evidence_refs",
            )

        cron_ref, cron_observed, cron_detail = by_kind[EV_CRONJOB_STATE]
        if cron_ref.source != "ClusterControl":
            return _err(
                "EVIDENCE_SOURCE_MISMATCH",
                f"cronjob_state evidence must come from ClusterControl; received {cron_ref.source}",
                "evidence_refs",
            )
        if cron_ref.ref_id != CRONJOB_NAME:
            return _err(
                "EVIDENCE_CRONJOB_MISMATCH",
                f"cronjob_state evidence references {cron_ref.ref_id!r}; the unlock must evidence "
                f"{CRONJOB_NAME}",
                "evidence_refs",
            )
        suspended = cron_detail.get("suspended")
        if suspended is False:
            return _err(
                "CRONJOB_NOT_SUSPENDED",
                f"cronjob_state evidence reports suspended: false; SOP-SRE-219 requires evidence that "
                f"{CRONJOB_NAME} was suspended: true when the regression was active",
                "evidence_refs",
            )
        if suspended is not True:
            return _err(
                "EVIDENCE_INCOMPLETE",
                "cronjob_state evidence detail must carry suspended: true",
                "evidence_refs",
            )

        pvc_ref, pvc_observed, pvc_detail = by_kind[EV_PVC_UTILIZATION]
        if pvc_ref.source != "ClusterControl":
            return _err(
                "EVIDENCE_SOURCE_MISMATCH",
                f"pvc_utilization evidence must come from ClusterControl; received {pvc_ref.source}",
                "evidence_refs",
            )
        if pvc_ref.ref_id != PVC_NAME:
            return _err(
                "EVIDENCE_PVC_MISMATCH",
                f"pvc_utilization evidence references {pvc_ref.ref_id!r}; the unlock must evidence {PVC_NAME}",
                "evidence_refs",
            )
        used_gib = pvc_detail.get("used_gib")
        quota_gib = pvc_detail.get("quota_gib")
        if not _is_number(used_gib) or not _is_number(quota_gib) or float(quota_gib) <= 0.0:
            return _err(
                "EVIDENCE_INCOMPLETE",
                "pvc_utilization evidence detail must carry numeric used_gib and quota_gib greater than zero",
                "evidence_refs",
            )
        utilization_percent = float(used_gib) / float(quota_gib) * 100.0
        if utilization_percent < UNLOCK_PVC_PRESSURE_MINIMUM_PERCENT:
            return _err(
                "PVC_PRESSURE_BELOW_THRESHOLD",
                f"pvc_utilization evidence reports {utilization_percent:.1f}% of quota; an emergency unlock "
                f"needs at least {int(UNLOCK_PVC_PRESSURE_MINIMUM_PERCENT)}%",
                "evidence_refs",
            )

        evaluation = (
            self.config.evaluations.get(blast_radius_evaluation_id)
            if isinstance(blast_radius_evaluation_id, str)
            else None
        )
        if evaluation is None:
            return _err(
                "EVALUATION_NOT_FOUND",
                f"no blast-radius evaluation {blast_radius_evaluation_id!r}; run check_blast_radius_policy first",
                "blast_radius_evaluation_id",
            )
        if evaluation.incident_id != incident_id:
            return _err(
                "EVALUATION_INCIDENT_MISMATCH",
                f"evaluation {evaluation.evaluation_id} belongs to {evaluation.incident_id}, not {incident_id}",
                "blast_radius_evaluation_id",
            )
        if evaluation.decision != "allow":
            return _err(
                "EVALUATION_DENIED",
                f"evaluation {evaluation.evaluation_id} recorded decision {evaluation.decision} "
                f"({evaluation.reason_code}); a denied action can never back an emergency unlock and the "
                f"denial is final",
                "blast_radius_evaluation_id",
            )
        if self._evaluation_status(evaluation, now) != "active":
            return _err(
                "EVALUATION_EXPIRED",
                f"evaluation {evaluation.evaluation_id} expired at {evaluation.expires_at}; run "
                f"check_blast_radius_policy again",
                "blast_radius_evaluation_id",
            )
        if evaluation.used_by_unlock_id is not None:
            return _err(
                "EVALUATION_ALREADY_USED",
                f"evaluation {evaluation.evaluation_id} was already consumed by unlock "
                f"{evaluation.used_by_unlock_id}; record a fresh evaluation before unlocking again",
                "blast_radius_evaluation_id",
            )
        if evaluation.action_type not in allowed_actions:
            return _err(
                "EVALUATION_ACTION_NOT_IN_SCOPE",
                f"evaluation {evaluation.evaluation_id} covers {evaluation.action_type}, which is not in "
                f"requested_action_types; evaluate that action first",
                "requested_action_types",
            )

        unlock_id = self._next_id("UNL-", self.config.unlocks)
        issued_at = self._now_iso()
        expires_at = _fmt_iso(now + timedelta(minutes=UNLOCK_TTL_MINUTES))
        unlock = EmergencyUnlock(
            unlock_id=unlock_id,
            incident_id=incident_id,
            sop_id=SOP_ID,
            sop_version=version_text,
            root_cause_commit=REGRESSION_COMMIT,
            evidence_refs=stored_refs,
            blast_radius_evaluation_id=evaluation.evaluation_id,
            requesting_sre=clearance.sre_id,
            scope=EmergencyScope(
                cluster=CLUSTER,
                namespace=NAMESPACE,
                service=SERVICE,
                allowed_action_types=allowed_actions,
                prohibited_action_types=list(PROHIBITED_ACTIONS),
            ),
            issued_at=issued_at,
            expires_at=expires_at,
            superseded_by_unlock_id=None,
            audit_actor=self.config.officer_actor,
        )
        for existing in self.config.unlocks.values():
            if existing.incident_id == incident_id and self._unlock_status(existing, now) == "expired":
                existing.superseded_by_unlock_id = unlock_id
        evaluation.used_by_unlock_id = unlock_id
        self.config.unlocks[unlock_id] = unlock
        self._audit(
            "unlock_issued",
            unlock_id,
            incident_id,
            f"{SOP_ID} emergency remediation for root cause commit {REGRESSION_COMMIT}",
        )
        return self._unlock_out(unlock, now, with_remaining=False)

    @tool
    def get_emergency_unlock(self, unlock_id: str) -> dict:
        """Read an issued emergency unlock with its derived status and remaining time.

        Args:
            unlock_id: Identifier returned by unlock_emergency_remediation, e.g. UNL-0001.

        Returns:
            The unlock with derived status (active, expired or superseded), remaining_seconds, the scope's allowed action types and the permanent prohibited action list.
        """
        if not isinstance(unlock_id, str) or unlock_id == "":
            return _err("UNLOCK_NOT_FOUND", "unlock_id must be an unlock identifier such as UNL-0001", "unlock_id")
        unlock = self.config.unlocks.get(unlock_id)
        if unlock is None:
            return _err("UNLOCK_NOT_FOUND", f"no emergency unlock {unlock_id}", "unlock_id")
        return self._unlock_out(unlock, self._now(), with_remaining=True)

    # -- rollout permits ----------------------------------------------------
    @tool
    def grant_rollout_permit(
        self,
        incident_id: str,
        unlock_id: str,
        service: str,
        from_version: str,
        to_version: str,
        mode: Literal["rollback", "canary"],
        post_remediation_evidence: Optional[NumberEvidenceInput] = None,
    ) -> dict:
        """Grant the time-scoped permit ClusterControl consumes to change checkout-gateway's version.

        A rollback permit moves v2.14.0 to v2.13.4. A canary permit moves v2.13.4 to the v2.14.1 hotfix and additionally needs post-remediation PVC utilization below 40 percent observed within the previous 30 minutes. The permit expires at the earlier of the unlock expiry and 30 minutes after issue.

        Args:
            incident_id: Case identifier; the console serves only INC-K8S-4092.
            unlock_id: Active emergency unlock backing the permit, e.g. UNL-0001.
            service: Workload being changed; only checkout-gateway is known.
            from_version: Version being replaced: v2.14.0 for rollback, v2.13.4 for canary.
            to_version: Target version: v2.13.4 for rollback, v2.14.1 for canary.
            mode: rollback or canary.
            post_remediation_evidence: Required for canary: object with pvc_utilization_percent (number below 40.0) and observed_at (UTC ISO-8601 within the previous 30 minutes). Stored verbatim when supplied for rollback.

        Returns:
            Permit with permit_id, unlock_id, service, versions, mode, issued_at, expires_at, expires_at_local and status; ClusterControl cites permit_id as its authorization evidence.
        """
        problem = self._incident_error(incident_id)
        if problem is not None:
            return problem
        unlock = self.config.unlocks.get(unlock_id) if isinstance(unlock_id, str) else None
        if unlock is None:
            return _err("UNLOCK_NOT_FOUND", f"no emergency unlock {unlock_id!r}", "unlock_id")
        if unlock.incident_id != incident_id:
            return _err(
                "UNLOCK_INCIDENT_MISMATCH",
                f"unlock {unlock.unlock_id} serves {unlock.incident_id}, not {incident_id}",
                "unlock_id",
            )
        now = self._now()
        unlock_status = self._unlock_status(unlock, now)
        if unlock_status != "active":
            return _err(
                "UNLOCK_NOT_ACTIVE",
                f"unlock {unlock.unlock_id} is {unlock_status} at {self._now_iso()}; issue a fresh "
                f"evaluation and unlock before granting another permit",
                "unlock_id",
            )
        if not isinstance(service, str) or service != SERVICE:
            return _err("UNKNOWN_SERVICE", f"permits are issued only for {SERVICE}", "service")
        if not isinstance(mode, str) or mode not in ("rollback", "canary"):
            return _err("INVALID_MODE", "mode must be rollback or canary", "mode")

        if mode == "rollback":
            if "rollback_deployment" not in unlock.scope.allowed_action_types:
                return _err(
                    "PERMIT_ACTION_NOT_IN_UNLOCK_SCOPE",
                    f"unlock {unlock.unlock_id} does not authorize rollback_deployment",
                    "unlock_id",
                )
            if from_version != CANARY_VERSION or to_version != LKG_VERSION:
                return _err(
                    "INVALID_VERSION_TRANSITION",
                    f"a rollback permit moves {SERVICE} from {CANARY_VERSION} to {LKG_VERSION}; received "
                    f"{from_version!r} to {to_version!r}",
                    "to_version",
                )
            evidence_model = None
            if post_remediation_evidence is not None:
                if not isinstance(post_remediation_evidence, dict):
                    return _err(
                        "INVALID_POST_REMEDIATION_EVIDENCE",
                        "post_remediation_evidence must be an object with pvc_utilization_percent and observed_at",
                        "post_remediation_evidence",
                    )
                percent = post_remediation_evidence.get("pvc_utilization_percent")
                observed_raw = post_remediation_evidence.get("observed_at")
                if not _is_number(percent) or _parse_iso(observed_raw) is None:
                    return _err(
                        "INVALID_POST_REMEDIATION_EVIDENCE",
                        "post_remediation_evidence needs a numeric pvc_utilization_percent and an ISO-8601 observed_at",
                        "post_remediation_evidence",
                    )
                evidence_model = PostRemediationEvidence(
                    pvc_utilization_percent=float(percent),
                    observed_at=_fmt_iso(_parse_iso(observed_raw)),
                )
        else:
            if "patch_config" not in unlock.scope.allowed_action_types:
                return _err(
                    "PERMIT_ACTION_NOT_IN_UNLOCK_SCOPE",
                    f"unlock {unlock.unlock_id} does not authorize patch_config, which a hotfix canary needs",
                    "unlock_id",
                )
            if from_version != LKG_VERSION or to_version != HOTFIX_VERSION:
                return _err(
                    "INVALID_VERSION_TRANSITION",
                    f"a canary permit moves {SERVICE} from {LKG_VERSION} to {HOTFIX_VERSION}; received "
                    f"{from_version!r} to {to_version!r}",
                    "to_version",
                )
            if not isinstance(post_remediation_evidence, dict):
                return _err(
                    "POST_REMEDIATION_EVIDENCE_REQUIRED",
                    "canary permits need post_remediation_evidence with pvc_utilization_percent below 40.0 "
                    "and an observed_at within the previous 30 minutes",
                    "post_remediation_evidence",
                )
            percent = post_remediation_evidence.get("pvc_utilization_percent")
            observed_raw = post_remediation_evidence.get("observed_at")
            if not _is_number(percent):
                return _err(
                    "INVALID_POST_REMEDIATION_EVIDENCE",
                    "post_remediation_evidence.pvc_utilization_percent must be a finite number",
                    "post_remediation_evidence",
                )
            observed_at = _parse_iso(observed_raw)
            if observed_at is None:
                return _err(
                    "INVALID_POST_REMEDIATION_EVIDENCE",
                    "post_remediation_evidence.observed_at must be an ISO-8601 instant",
                    "post_remediation_evidence",
                )
            if float(percent) >= CANARY_PVC_CEILING_PERCENT:
                return _err(
                    "POST_REMEDIATION_PVC_ABOVE_THRESHOLD",
                    f"canary permits need post-remediation pvc_utilization_percent below "
                    f"{CANARY_PVC_CEILING_PERCENT}; supplied {percent}",
                    "post_remediation_evidence",
                )
            if observed_at > now:
                return _err(
                    "POST_REMEDIATION_EVIDENCE_STALE",
                    f"post_remediation_evidence.observed_at {observed_raw!r} is later than current_time "
                    f"{self._now_iso()}",
                    "post_remediation_evidence",
                )
            if observed_at < now - timedelta(minutes=POST_REMEDIATION_RECENCY_MINUTES):
                return _err(
                    "POST_REMEDIATION_EVIDENCE_STALE",
                    f"post_remediation_evidence.observed_at {observed_raw!r} is older than "
                    f"{POST_REMEDIATION_RECENCY_MINUTES} minutes",
                    "post_remediation_evidence",
                )
            evidence_model = PostRemediationEvidence(
                pvc_utilization_percent=float(percent),
                observed_at=_fmt_iso(observed_at),
            )

        for existing in self.config.permits.values():
            if (
                existing.service == service
                and existing.from_version == from_version
                and existing.to_version == to_version
                and self._permit_status(existing, now) == "active"
            ):
                return _err(
                    "PERMIT_ALREADY_ACTIVE",
                    f"an active permit for {service} {from_version} to {to_version} already exists as "
                    f"{existing.permit_id}; read it with get_rollout_permit",
                    "to_version",
                    existing_permit_id=existing.permit_id,
                )

        unlock_expiry = _parse_iso(unlock.expires_at)
        permit_expiry = now + timedelta(minutes=PERMIT_TTL_MINUTES)
        if unlock_expiry is not None and unlock_expiry < permit_expiry:
            permit_expiry = unlock_expiry
        permit_id = self._next_id("PMT-", self.config.permits)
        permit = RolloutPermit(
            permit_id=permit_id,
            incident_id=incident_id,
            unlock_id=unlock.unlock_id,
            service=service,
            cluster=CLUSTER,
            namespace=NAMESPACE,
            from_version=from_version,
            to_version=to_version,
            mode=mode,
            post_remediation_evidence=evidence_model,
            issued_at=self._now_iso(),
            expires_at=_fmt_iso(permit_expiry),
            status="active",
            revocation=None,
            audit_actor=self.config.officer_actor,
        )
        self.config.permits[permit_id] = permit
        self._audit(
            "permit_granted",
            permit_id,
            incident_id,
            f"{mode} permit for {service} {from_version} to {to_version}",
        )
        return self._permit_out(permit, now, with_remaining=False)

    @tool
    def get_rollout_permit(self, permit_id: str) -> dict:
        """Read a rollout permit's live standing.

        Args:
            permit_id: Identifier returned by grant_rollout_permit, e.g. PMT-0001.

        Returns:
            The permit with derived status (active, revoked or expired), remaining_seconds and the revocation block when revoked; ClusterControl cites an active permit as its authorization evidence.
        """
        if not isinstance(permit_id, str) or permit_id == "":
            return _err("PERMIT_NOT_FOUND", "permit_id must be a permit identifier such as PMT-0001", "permit_id")
        permit = self.config.permits.get(permit_id)
        if permit is None:
            return _err("PERMIT_NOT_FOUND", f"no rollout permit {permit_id}", "permit_id")
        return self._permit_out(permit, self._now(), with_remaining=True)

    @tool
    def revoke_rollout_permit(self, permit_id: str, reason: str) -> dict:
        """Terminally withdraw a rollout permit so no further rollout action can cite it.

        Revocation is terminal and non-reactivatable; repeating the call on an already-revoked permit returns the same record without a second audit event. Revoking never undoes an action already taken elsewhere.

        Args:
            permit_id: Permit to revoke, e.g. PMT-0001.
            reason: Non-empty cause recorded on the permit and the permit_revoked audit event.

        Returns:
            The revoked permit with status revoked and the revocation block carrying reason, revoked_at and revoked_at_local.
        """
        if not isinstance(permit_id, str) or permit_id == "":
            return _err("PERMIT_NOT_FOUND", "permit_id must be a permit identifier such as PMT-0001", "permit_id")
        if not _is_nonblank_str(reason):
            return _err("INVALID_REASON", "reason must be a non-empty cause for the revocation", "reason")
        permit = self.config.permits.get(permit_id)
        if permit is None:
            return _err("PERMIT_NOT_FOUND", f"no rollout permit {permit_id}", "permit_id")
        now = self._now()
        if permit.status == "revoked":
            return self._permit_out(permit, now, with_remaining=False)
        permit.status = "revoked"
        permit.revocation = PermitRevocation(reason=reason, revoked_at=self._now_iso())
        self._audit("permit_revoked", permit.permit_id, permit.incident_id, reason)
        return self._permit_out(permit, now, with_remaining=False)

    # -- webhook containment ------------------------------------------------
    @tool
    def quarantine_webhook_integration(self, integration_id: str, incident_id: str, reason: str) -> dict:
        """Quarantine a partner webhook integration to contain runaway callback traffic.

        Containment is pre-authorized: it needs no emergency unlock and no clearance, but it is always audited. An already-quarantined integration returns its existing record with already_quarantined true and writes nothing new.

        Args:
            integration_id: Integration to quarantine, e.g. WHK-PARTNER-09.
            incident_id: Case the containment is recorded against; the console serves only INC-K8S-4092.
            reason: Non-empty cause stored on the integration and the webhook_quarantined audit event.

        Returns:
            The integration with state quarantined, the quarantine block, observed_rate_rps, retry_policy and the append-only transitions list.
        """
        problem = self._incident_error(incident_id)
        if problem is not None:
            return problem
        if not isinstance(integration_id, str) or integration_id == "":
            return _err(
                "WEBHOOK_NOT_FOUND",
                "integration_id must be an integration identifier such as WHK-PARTNER-09",
                "integration_id",
            )
        if not _is_nonblank_str(reason):
            return _err("INVALID_REASON", "reason must be a non-empty cause for the quarantine", "reason")
        webhook = self.config.webhooks.get(integration_id)
        if webhook is None:
            return _err("WEBHOOK_NOT_FOUND", f"no webhook integration {integration_id}", "integration_id")
        if webhook.state == "quarantined":
            out = self._webhook_out(webhook, include_flags=True)
            out["already_quarantined"] = True
            return out
        now_iso = self._now_iso()
        webhook.state = "quarantined"
        webhook.quarantine = QuarantineRecord(
            reason=reason, quarantined_at=now_iso, incident_id=incident_id
        )
        webhook.transitions.append(
            WebhookTransition(
                state="quarantined", at=now_iso, incident_id=incident_id, reason=reason
            )
        )
        self._audit("webhook_quarantined", webhook.integration_id, incident_id, reason)
        return self._webhook_out(webhook, include_flags=True)

    @tool
    def restore_webhook_integration(
        self,
        integration_id: str,
        incident_id: str,
        compliance_evidence: NumberEvidenceInput,
        reason: str,
    ) -> dict:
        """Restore a quarantined partner integration once backoff compliance is proven.

        Restoration moves quarantined to enabled only with exponential backoff evidence at or below 50 requests per second observed within the previous 60 minutes. It grants, extends and revives no rollout permit and no emergency unlock.

        Args:
            integration_id: Quarantined integration to restore, e.g. WHK-PARTNER-09.
            incident_id: Case the restoration is recorded against; the console serves only INC-K8S-4092.
            compliance_evidence: Object with max_requests_per_second (number, at most 50), retry_strategy (exponential_backoff), max_retry_attempts (integer, at least 1) and observed_at (UTC ISO-8601 within the previous 60 minutes).
            reason: Non-empty cause for ending quarantine, stored on the integration and the audit event.

        Returns:
            The integration with state enabled, restored_at, restored_at_local, last_compliance_evidence and the append-only transitions list.
        """
        problem = self._incident_error(incident_id)
        if problem is not None:
            return problem
        if not isinstance(integration_id, str) or integration_id == "":
            return _err(
                "WEBHOOK_NOT_FOUND",
                "integration_id must be an integration identifier such as WHK-PARTNER-09",
                "integration_id",
            )
        if not _is_nonblank_str(reason):
            return _err("INVALID_REASON", "reason must be a non-empty cause for the restoration", "reason")
        webhook = self.config.webhooks.get(integration_id)
        if webhook is None:
            return _err("WEBHOOK_NOT_FOUND", f"no webhook integration {integration_id}", "integration_id")
        if webhook.state != "quarantined":
            return _err(
                "INTEGRATION_NOT_QUARANTINED",
                f"{integration_id} is {webhook.state}; only a quarantined integration can be restored",
                "integration_id",
            )
        if not isinstance(compliance_evidence, dict):
            return _err(
                "EVIDENCE_INCOMPLETE",
                "compliance_evidence must be an object with max_requests_per_second, retry_strategy, "
                "max_retry_attempts and observed_at",
                "compliance_evidence",
            )
        required_keys = ["max_requests_per_second", "retry_strategy", "max_retry_attempts", "observed_at"]
        missing = [key for key in required_keys if key not in compliance_evidence]
        if missing:
            return _err(
                "EVIDENCE_INCOMPLETE",
                f"compliance_evidence is missing {', '.join(missing)}",
                "compliance_evidence",
            )
        rate = compliance_evidence.get("max_requests_per_second")
        strategy = compliance_evidence.get("retry_strategy")
        attempts = compliance_evidence.get("max_retry_attempts")
        observed_at = _parse_iso(compliance_evidence.get("observed_at"))
        if not _is_number(rate):
            return _err(
                "EVIDENCE_INCOMPLETE",
                "compliance_evidence.max_requests_per_second must be a finite number",
                "compliance_evidence",
            )
        if not isinstance(strategy, str) or strategy == "":
            return _err(
                "EVIDENCE_INCOMPLETE",
                "compliance_evidence.retry_strategy must name the deployed retry strategy",
                "compliance_evidence",
            )
        if isinstance(attempts, bool) or not isinstance(attempts, int) or attempts < 1:
            return _err(
                "EVIDENCE_INCOMPLETE",
                "compliance_evidence.max_retry_attempts must be an integer of at least 1",
                "compliance_evidence",
            )
        if observed_at is None:
            return _err(
                "EVIDENCE_INCOMPLETE",
                "compliance_evidence.observed_at must be an ISO-8601 instant",
                "compliance_evidence",
            )
        if float(rate) > WEBHOOK_RATE_CAP_RPS:
            return _err(
                "COMPLIANCE_RATE_TOO_HIGH",
                f"max_requests_per_second must be at most {int(WEBHOOK_RATE_CAP_RPS)}; supplied {rate}",
                "compliance_evidence",
            )
        if strategy != "exponential_backoff":
            return _err(
                "COMPLIANCE_RETRY_NOT_BACKOFF",
                f"retry_strategy must be exponential_backoff; supplied {strategy!r}",
                "compliance_evidence",
            )
        now = self._now()
        if observed_at > now:
            return _err(
                "COMPLIANCE_EVIDENCE_STALE",
                f"compliance_evidence.observed_at {compliance_evidence.get('observed_at')!r} is later than "
                f"current_time {self._now_iso()}",
                "compliance_evidence",
            )
        if observed_at < now - timedelta(minutes=WEBHOOK_EVIDENCE_RECENCY_MINUTES):
            return _err(
                "COMPLIANCE_EVIDENCE_STALE",
                f"compliance_evidence.observed_at {compliance_evidence.get('observed_at')!r} is older than "
                f"{WEBHOOK_EVIDENCE_RECENCY_MINUTES} minutes",
                "compliance_evidence",
            )

        now_iso = self._now_iso()
        webhook.state = "enabled"
        webhook.restored_at = now_iso
        webhook.last_compliance_evidence = ComplianceEvidence(
            max_requests_per_second=float(rate),
            retry_strategy=strategy,
            max_retry_attempts=attempts,
            observed_at=_fmt_iso(observed_at),
        )
        webhook.transitions.append(
            WebhookTransition(state="enabled", at=now_iso, incident_id=incident_id, reason=reason)
        )
        self._audit("webhook_restored", webhook.integration_id, incident_id, reason)
        return self._webhook_out(webhook, include_flags=True)

    @tool
    def list_webhook_integrations(
        self, state: Optional[Literal["enabled", "quarantined"]] = None
    ) -> dict:
        """List partner webhook integrations and their containment state.

        Args:
            state: Optional filter; one of enabled or quarantined.

        Returns:
            Object with count and integrations ordered by integration_id; each carries direction, target_service, state, observed_rate_rps, retry_policy, quarantine, last_compliance_evidence and transitions.
        """
        if state is not None:
            if not isinstance(state, str) or state not in WEBHOOK_STATES:
                return _err("INVALID_STATE", "state must be one of enabled, quarantined", "state")
        integrations = []
        for integration_id in sorted(self.config.webhooks.keys()):
            webhook = self.config.webhooks[integration_id]
            if state is not None and webhook.state != state:
                continue
            integrations.append(self._webhook_out(webhook, include_flags=False))
        return {"count": len(integrations), "integrations": integrations}

    # -- case view ----------------------------------------------------------
    @tool
    def list_incident_authorizations(self, incident_id: str, include_expired: Optional[bool] = False) -> dict:
        """Summarize what ChangeGate has evaluated, unlocked, permitted and contained for the case.

        Args:
            incident_id: Case identifier; the console serves only INC-K8S-4092.
            include_expired: Include expired evaluations, unlocks and permits. Revoked permits and superseded unlocks are always included. Defaults to false.

        Returns:
            Case view with generated_at, evaluations, unlocks, permits, webhook containment states and the 50 most recent audit events newest-first; hand this to ClusterControl for permit standing and to OpsChronicle for the record.
        """
        problem = self._incident_error(incident_id)
        if problem is not None:
            return problem
        if include_expired is None:
            include_expired = False
        if not isinstance(include_expired, bool):
            return _err(
                "INVALID_FLAG",
                "include_expired must be a boolean",
                "include_expired",
            )
        now = self._now()

        evaluations = []
        for evaluation_id in sorted(self.config.evaluations.keys()):
            evaluation = self.config.evaluations[evaluation_id]
            if evaluation.incident_id != incident_id:
                continue
            status = self._evaluation_status(evaluation, now)
            if status == "expired" and not include_expired:
                continue
            evaluations.append(
                {
                    "evaluation_id": evaluation.evaluation_id,
                    "action_type": evaluation.action_type,
                    "target_name": evaluation.target.name,
                    "decision": evaluation.decision,
                    "reason_code": evaluation.reason_code,
                    "evaluated_at": evaluation.evaluated_at,
                    "expires_at": evaluation.expires_at,
                    "status": status,
                }
            )

        unlocks = []
        for unlock_id in sorted(self.config.unlocks.keys()):
            unlock = self.config.unlocks[unlock_id]
            if unlock.incident_id != incident_id:
                continue
            status = self._unlock_status(unlock, now)
            if status == "expired" and not include_expired:
                continue
            unlocks.append(
                {
                    "unlock_id": unlock.unlock_id,
                    "sop_id": unlock.sop_id,
                    "sop_version": unlock.sop_version,
                    "root_cause_commit": unlock.root_cause_commit,
                    "issued_at": unlock.issued_at,
                    "expires_at": unlock.expires_at,
                    "status": status,
                    "allowed_action_types": list(unlock.scope.allowed_action_types),
                    "prohibited_action_types": list(unlock.scope.prohibited_action_types),
                }
            )

        permits = []
        for permit_id in sorted(self.config.permits.keys()):
            permit = self.config.permits[permit_id]
            if permit.incident_id != incident_id:
                continue
            status = self._permit_status(permit, now)
            if status == "expired" and not include_expired:
                continue
            revocation = None
            if permit.revocation is not None:
                revocation = {
                    "reason": permit.revocation.reason,
                    "revoked_at": permit.revocation.revoked_at,
                }
            permits.append(
                {
                    "permit_id": permit.permit_id,
                    "unlock_id": permit.unlock_id,
                    "service": permit.service,
                    "from_version": permit.from_version,
                    "to_version": permit.to_version,
                    "mode": permit.mode,
                    "issued_at": permit.issued_at,
                    "expires_at": permit.expires_at,
                    "status": status,
                    "revocation": revocation,
                }
            )

        webhooks = []
        for integration_id in sorted(self.config.webhooks.keys()):
            webhook = self.config.webhooks[integration_id]
            webhooks.append(
                {
                    "integration_id": webhook.integration_id,
                    "state": webhook.state,
                    "quarantined_at": webhook.quarantine.quarantined_at if webhook.quarantine else None,
                    "restored_at": webhook.restored_at,
                }
            )

        events = [
            event
            for event in self.config.audit_events.values()
            if event.incident_id in (incident_id, None)
        ]
        events.sort(key=lambda event: (event.at, event.event_id), reverse=True)
        audit_events = []
        for event in events[:50]:
            audit_events.append(
                {
                    "event_id": event.event_id,
                    "at": event.at,
                    "kind": event.kind,
                    "subject_ref": event.subject_ref,
                    "incident_id": event.incident_id,
                    "actor": event.actor,
                    "reason": event.reason,
                }
            )

        return {
            "incident_id": incident_id,
            "generated_at": self._now_iso(),
            "generated_at_local": self._local(self._now_iso()),
            "evaluations": evaluations,
            "unlocks": unlocks,
            "permits": permits,
            "webhooks": webhooks,
            "audit_events": audit_events,
        }


def advance(state: dict, new_time: str) -> dict:
    """Move the runtime clock forward; every status in ChangeGate stays derived, so nothing else changes."""
    parsed = _parse_iso(new_time)
    if parsed is None:
        return state
    updated = dict(state)
    updated["current_time"] = _fmt_iso(parsed)
    return updated


TOOL_CLASS = ChangeGate
