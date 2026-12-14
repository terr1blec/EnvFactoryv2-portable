"""FairPlayGate - ArenaOps competitive-integrity and anti-cheat decision console.

Deterministic SOP-gated restoration, compensation approval and revocation, item-claim
denial, collusion detection, exploit quarantine and account reinstatement for the
Aetherfall SEASON-07 live-ops center. One signed-in integrity officer, GM-OPS-205.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

OPENING_TIME = "2026-08-15T17:00:00+00:00"
SIGNED_IN_OFFICER = "GM-OPS-205"
HEX12 = re.compile(r"^[0-9a-f]{12}$")

TIER_RANK = {"GM_L1": 1, "GM_L2": 2, "GM_L3": 3, "GM_L4_MINT": 4}
ACTION_TIER = {
    "REVIEW_CASE": "GM_L2",
    "QUARANTINE_ACCOUNT": "GM_L3",
    "REINSTATE_ACCOUNT": "GM_L3",
    "APPROVE_COMPENSATION": "GM_L3",
    "REVOKE_COMPENSATION": "GM_L3",
    "GRANT_ITEM": "GM_L4_MINT",
}
CONTAINMENT_SOP = {
    "WIN_TRADING": "SOP-INTEGRITY-118",
    "CURRENCY_EXPLOIT": "SOP-ECON-207",
    "COLLUSION_CLUSTER": "SOP-INTEGRITY-118",
}
DENIAL_REASONS = (
    "LOOT_ROLL_SHOWS_DIFFERENT_ITEM",
    "DROP_RATE_PROOF_MISSING",
    "NO_LOOT_ROLL_RECORD",
    "CLAIM_OUT_OF_WINDOW",
)
REVOCATION_REASONS = (
    "SUPERSEDED_BY_REVISED_SCOPE",
    "EVIDENCE_INVALIDATED",
    "APPLIED_IN_ERROR",
    "APPEAL_UPHELD",
)
RELEASE_REASONS = ("COMPROMISED_BYSTANDER", "FALSE_POSITIVE", "APPEAL_UPHELD")


class _GateError(Exception):
    """Controlled refusal carrying the member's error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None, **extra: object) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.extra = extra

    def to_dict(self) -> dict:
        error: Dict[str, object] = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        for key in sorted(self.extra):
            error[key] = self.extra[key]
        return {"error": error}


# --------------------------------------------------------------------------------------
# Schema
# --------------------------------------------------------------------------------------


class ClaimValues(BaseModel):
    """Typed values a player claimed for one dispute claim."""

    rating_loss: Optional[int] = Field(default=None, description="Signed rating change claimed, e.g. -18.")
    post_match_mmr: Optional[int] = Field(default=None, description="MMR after the match, e.g. 2402.")
    pre_match_mmr: Optional[int] = Field(default=None, description="MMR before the match, e.g. 2420.")
    item_definition_id: Optional[str] = Field(default=None, description="Claimed item definition, e.g. ITEM-SOLAR-GLAIVE.")
    boss_ref: Optional[str] = Field(default=None, description="Boss that allegedly dropped the item, e.g. BOSS-SOLARIS-09.")
    drop_rate_pct: Optional[str] = Field(default=None, description="Claimed drop rate as decimal text, e.g. 0.8.")
    shard_value: Optional[int] = Field(default=None, description="Claimed shard value of the item.")


class DenialEvidence(BaseModel):
    """Authoritative replay evidence recorded with an item-claim denial."""

    replay_ref: str = Field(description="Cited authoritative replay, e.g. RPL-55201.")
    sha256_prefix: str = Field(description="12-character lowercase hex tick-chain prefix.")
    loot_seed: str = Field(description="Loot seed of the cited replay.")
    item_actually_rolled: str = Field(description="Item definition the authoritative roll produced.")


class Claim(BaseModel):
    """One claim inside an integrity case."""

    claim_id: str = Field(description="Claim key, e.g. CLM-8812-ITEM.")
    claim_type: Literal["RATING_LOSS_FROM_DISCONNECT", "ITEM_DROP_CLAIM"] = Field(description="Closed claim type.")
    claim_status: Literal["OPEN", "GRANTED", "DENIED"] = Field(default="OPEN", description="Closed claim status.")
    claimed_values: ClaimValues = Field(description="Typed values the player claimed.")
    decided_at: Optional[str] = Field(default=None, description="ISO-8601 UTC instant the claim was decided.")
    decision_ref: Optional[str] = Field(default=None, description="Approval or denial reference that decided the claim.")
    decision_reason_code: Optional[
        Literal[
            "LOOT_ROLL_SHOWS_DIFFERENT_ITEM",
            "DROP_RATE_PROOF_MISSING",
            "NO_LOOT_ROLL_RECORD",
            "CLAIM_OUT_OF_WINDOW",
        ]
    ] = Field(default=None, description="Closed denial reason, null for a granted claim.")
    decision_evidence: Optional[DenialEvidence] = Field(default=None, description="Replay evidence carried by a denial.")


class EvidenceReferral(BaseModel):
    """Operator-carried reference from a sibling console; there is no automatic integration."""

    referral_id: str = Field(description="Referral key, e.g. REF-2026-8812-01.")
    source_console: Literal["MatchSQLBench", "ClientDiagSync", "BalanceSim"] = Field(description="Console the reference came from.")
    record_ref: str = Field(description="Record referenced at the source console.")
    evidence_kind: str = Field(description="Kind of evidence, e.g. COMBAT_REPLAY_VERIFICATION.")
    values: Dict[str, str] = Field(default_factory=dict, description="Wire values retained exactly as supplied.")
    asserted_at: str = Field(description="ISO-8601 instant the referral was recorded.")


class IntegrityCase(BaseModel):
    """Anchor record for one escalated integrity matter."""

    case_ref: str = Field(description="Natural key, e.g. DSP-2026-8812 or BUG-ECON-71.")
    case_type: Literal["DISPUTE", "ECONOMY_ALERT"] = Field(description="Closed case type.")
    status: Literal["OPEN", "UNDER_REVIEW", "DECIDED"] = Field(description="Case status derived from its records.")
    season: str = Field(description="Season scope, SEASON-07.")
    region: str = Field(description="Region authority used for SOP matching, NA.")
    bracket: Optional[str] = Field(default=None, description="Tournament bracket when tournament-relevant.")
    subject_player_ids: List[str] = Field(description="Players the case concerns.")
    counterparty_player_id: Optional[str] = Field(default=None, description="Opposing player for a dispute.")
    match_ref: Optional[str] = Field(default=None, description="Match key for a dispute, e.g. MCH-2026-55201.")
    bug_ref: Optional[str] = Field(default=None, description="Exploit bug key for an economy alert, e.g. BUG-ECON-71.")
    reported_excess_gold: Optional[int] = Field(default=None, description="Excess Gold reported by peer telemetry.")
    incident_start_local: str = Field(description="Incident window start in local offset form.")
    incident_end_local: str = Field(description="Incident window end in local offset form; the alert review window for an economy case.")
    incident_date: str = Field(description="Service date used for SOP effective-date checks, YYYY-MM-DD.")
    claims: List[Claim] = Field(default_factory=list, description="Claims raised on the case.")
    evidence_referrals: List[EvidenceReferral] = Field(default_factory=list, description="Append-only operator-carried evidence references.")
    opened_at: str = Field(description="ISO-8601 instant the case was opened.")
    opened_by: str = Field(description="Officer who opened the case.")


class SopEntitlementParams(BaseModel):
    """Typed clause parameters used by validation and band lookups."""

    server_edge_loss_pct_min: Optional[str] = Field(default=None, description="Minimum verified edge-loss percentage as decimal text.")
    sustained_minutes_min: Optional[int] = Field(default=None, description="Minimum sustained minutes inside the incident window.")
    crystals_by_band: Dict[str, int] = Field(default_factory=dict, description="AetherCrystals entitlement per edge-loss band.")
    mmr_forgiveness_cap: Optional[int] = Field(default=None, description="Maximum MMR forgiveness in points.")
    min_cluster_members: Optional[int] = Field(default=None, description="Minimum accounts in a collusion cluster.")
    min_link_strength: Optional[str] = Field(default=None, description="Minimum retained link strength as decimal text.")
    review_within_hours: Optional[int] = Field(default=None, description="Review deadline in hours.")
    forbidden_without_loot_roll_proof: Optional[bool] = Field(default=None, description="True when an item grant requires loot-roll proof.")


class SOPClause(BaseModel):
    """One citable clause of the integrity policy corpus."""

    clause_key: str = Field(description="Storage key, equal to 'sop_code::clause_id'.")
    sop_code: str = Field(description="Policy document code, e.g. SOP-LIVEOPS-304.")
    clause_id: str = Field(description="Clause identifier within the document, e.g. 3.2-C1.")
    title: str = Field(description="Human-readable clause title.")
    document_version: str = Field(description="Version of the parent policy document.")
    effective_from: str = Field(description="First service date the clause is in force, YYYY-MM-DD.")
    effective_to: Optional[str] = Field(default=None, description="First service date after which the clause is out of force.")
    applies_to_season: str = Field(description="Season scope, SEASON-07.")
    applies_to_region: str = Field(description="Region scope, NA.")
    text: str = Field(description="Clause body used for keyword search and operator citation.")
    keywords: List[str] = Field(default_factory=list, description="Search keywords.")
    entitlement_params: SopEntitlementParams = Field(default_factory=SopEntitlementParams, description="Typed clause parameters.")
    required_clearance: Literal["GM_L1", "GM_L2", "GM_L3", "GM_L4_MINT"] = Field(description="Clearance tier needed to act on the clause.")


class OfficerClearance(BaseModel):
    """Staff directory entry; a record, never a credential."""

    officer_id: str = Field(description="Staff identifier, e.g. GM-OPS-205.")
    display_name: str = Field(description="Display name and role label.")
    role: str = Field(description="Business role.")
    clearance_tier: Literal["GM_L1", "GM_L2", "GM_L3", "GM_L4_MINT"] = Field(description="Closed clearance tier.")
    item_mint_dual_approver: bool = Field(description="Whether the officer may serve as the distinct item-mint approver.")
    region_authority: str = Field(description="Region the officer may act in.")
    shift_start_local: str = Field(description="Local shift start, HH:MM.")
    shift_end_local: str = Field(description="Local shift end, HH:MM.")
    active: bool = Field(description="Whether the staff record is active.")


class PairLinkRow(BaseModel):
    """Aggregated per-season head-to-head counters used by collusion detection."""

    link_id: str = Field(description="Storage key, e.g. LNK-PLY-6601-PLY-6602.")
    season: str = Field(description="Season the counters belong to.")
    player_a: str = Field(description="First player of the unordered pair.")
    player_b: str = Field(description="Second player of the unordered pair.")
    head_to_head_matches: int = Field(ge=0, description="Matches played between the pair.")
    a_wins: int = Field(ge=0, description="Wins recorded for player_a.")
    b_wins: int = Field(ge=0, description="Wins recorded for player_b.")


class PairLink(BaseModel):
    """A retained link inside a detected collusion cluster."""

    player_a: str = Field(description="First player of the unordered pair.")
    player_b: str = Field(description="Second player of the unordered pair.")
    head_to_head_matches: int = Field(ge=0, description="Matches played between the pair.")
    a_wins: int = Field(ge=0, description="Wins recorded for player_a.")
    b_wins: int = Field(ge=0, description="Wins recorded for player_b.")
    link_strength: str = Field(description="max(a_wins, b_wins) / head_to_head_matches quantized to 4 decimals.")


class CollusionCluster(BaseModel):
    """Deterministic win-trade or collusion graph result owned by a case."""

    cluster_ref: str = Field(description="Cluster key, e.g. CLU-BUG-ECON-71-01.")
    case_ref: str = Field(description="Case the cluster belongs to.")
    bug_ref: Optional[str] = Field(default=None, description="Exploit bug reference carried from the case.")
    member_player_ids: List[str] = Field(description="Sorted, de-duplicated member accounts.")
    pair_links: List[PairLink] = Field(default_factory=list, description="Retained links at or above the threshold.")
    min_link_strength_threshold: str = Field(description="Decimal-string threshold used for detection.")
    meets_sop_minimum: bool = Field(description="True when at least three members and every retained link meets the threshold.")
    reported_excess_gold: Optional[int] = Field(default=None, description="Excess Gold recorded on the case.")
    detected_at: str = Field(description="ISO-8601 instant the cluster was persisted.")
    detected_by: str = Field(description="Officer who ran detection.")
    algorithm_version: str = Field(description="Deterministic detection algorithm version.")


class NetworkFinding(BaseModel):
    """Client-versus-edge finding carried from the network console."""

    edge_loss_pct: str = Field(description="Verified server-edge packet loss as decimal text.")
    window_start_local: str = Field(description="Finding window start in local offset form.")
    window_end_local: str = Field(description="Finding window end in local offset form.")
    client_jitter_ms: str = Field(description="Client ISP hop jitter in milliseconds as decimal text.")
    heartbeat_ref: str = Field(description="Anti-cheat heartbeat reference.")
    heartbeat_status: Literal["valid", "invalid"] = Field(description="Closed heartbeat status.")


class ProtocolCheck(BaseModel):
    """One recorded evidence check of a restoration protocol."""

    check_code: str = Field(description="Check code, e.g. REPLAY_HASH.")
    passed: bool = Field(description="Whether the check passed.")
    observed: str = Field(description="Observed value recorded for audit.")
    cited_ref: str = Field(description="Record the observation came from.")


class RestorationProtocol(BaseModel):
    """Evidence-scoped, single-use and time-bounded SOP unlock."""

    protocol_id: str = Field(description="Protocol key, e.g. RPT-DSP-2026-8812-01.")
    case_ref: str = Field(description="Case the protocol belongs to.")
    state: Literal["LOCKED", "UNLOCKED", "CONSUMED", "EXPIRED"] = Field(description="Stored protocol state.")
    checks: List[ProtocolCheck] = Field(default_factory=list, description="Recorded evidence checks.")
    sop_code: str = Field(description="Cited SOP authorizing restoration.")
    clause_id: Optional[str] = Field(default=None, description="Cited clause of the SOP.")
    replay_ref: str = Field(description="Cited authoritative replay.")
    sha256_prefix: str = Field(description="Cited 12-character lowercase hex tick-chain prefix.")
    loot_seed: str = Field(description="Cited loot seed.")
    network_finding: NetworkFinding = Field(description="Cited client-versus-edge finding.")
    unlocked_at: Optional[str] = Field(default=None, description="ISO-8601 instant the protocol was unlocked.")
    expires_at: Optional[str] = Field(default=None, description="unlocked_at plus 30 minutes.")
    consumed_by_approval_id: Optional[str] = Field(default=None, description="Approval that consumed the protocol.")


class CompensationEntitlements(BaseModel):
    """Decided entitlement amounts of a compensation approval."""

    mmr_delta: int = Field(description="Signed MMR forgiveness in points.")
    mmr_before: int = Field(description="MMR after the disputed match.")
    mmr_after: int = Field(description="MMR after applying the forgiveness.")
    crystals: int = Field(description="AetherCrystals downtime compensation.")
    item_grants: List[str] = Field(default_factory=list, description="Approved item definitions; empty unless loot-roll proof and dual control exist.")


class Citation(BaseModel):
    """SOP citation carried by a decision."""

    sop_code: str = Field(description="Cited policy document code.")
    clause_id: str = Field(description="Cited clause identifier.")
    record_ref: str = Field(description="Source record supporting the citation.")


class CompensationApproval(BaseModel):
    """Append-only decision record for a player entitlement."""

    approval_id: str = Field(description="Approval key, e.g. APR-2026-8812-01.")
    case_ref: str = Field(description="Case the approval belongs to.")
    player_id: str = Field(description="Player receiving the entitlement.")
    version: int = Field(ge=1, description="Monotonic version per case and player.")
    entitlements: CompensationEntitlements = Field(description="Decided entitlement amounts.")
    citations: List[Citation] = Field(default_factory=list, description="SOP citations supporting the decision.")
    package_version_cited: str = Field(description="BalanceSim package version cited by the operator.")
    protocol_id: str = Field(description="Restoration protocol consumed by this approval.")
    approved_by: str = Field(description="Officer who granted the approval.")
    approved_at: str = Field(description="ISO-8601 instant the approval was granted.")
    status: Literal["ACTIVE", "REVOKED"] = Field(description="Closed approval status.")
    revoked_at: Optional[str] = Field(default=None, description="ISO-8601 revocation instant.")
    revoked_reason_code: Optional[
        Literal[
            "SUPERSEDED_BY_REVISED_SCOPE",
            "EVIDENCE_INVALIDATED",
            "APPLIED_IN_ERROR",
            "APPEAL_UPHELD",
        ]
    ] = Field(default=None, description="Closed revocation reason.")
    revoked_by: Optional[str] = Field(default=None, description="Officer who revoked the approval.")
    supersedes_approval_id: Optional[str] = Field(default=None, description="Prior approval this version replaces.")


class AccountSanction(BaseModel):
    """Current containment record of a player account."""

    sanction_id: str = Field(description="Sanction key, e.g. SAN-PLY-6601-01.")
    case_ref: str = Field(description="Case that imposed the containment action.")
    player_id: str = Field(description="Player account concerned.")
    status: Literal["QUARANTINED", "ACTIVE"] = Field(description="Closed account status.")
    reason_code: Literal["WIN_TRADING", "CURRENCY_EXPLOIT", "COLLUSION_CLUSTER"] = Field(description="Closed containment reason.")
    bug_ref: Optional[str] = Field(default=None, description="Exploit bug reference.")
    cluster_ref: Optional[str] = Field(default=None, description="Collusion cluster reference.")
    sop_code: str = Field(description="Containment SOP cited.")
    evidence_refs: List[str] = Field(default_factory=list, description="Operator-supplied evidence references retained for audit.")
    imposed_at: str = Field(description="ISO-8601 instant quarantine was imposed.")
    imposed_by: str = Field(description="Officer who imposed quarantine.")
    review_due_at: str = Field(description="imposed_at plus 72 hours.")
    released_at: Optional[str] = Field(default=None, description="ISO-8601 instant the account was reinstated.")
    released_reason_code: Optional[Literal["COMPROMISED_BYSTANDER", "FALSE_POSITIVE", "APPEAL_UPHELD"]] = Field(default=None, description="Closed release reason.")
    released_audit_ref: Optional[str] = Field(default=None, description="Secondary audit reference supporting reinstatement.")
    prior_status: Literal["QUARANTINED", "ACTIVE"] = Field(description="Status before this sanction was imposed.")


class ReplayAttestation(BaseModel):
    """Authoritative replay identity the gate validates operator citations against."""

    replay_ref: str = Field(description="Replay reference, e.g. RPL-55201.")
    match_ref: str = Field(description="Match the replay covers.")
    sha256_prefix: str = Field(description="12-character lowercase hex tick-chain prefix.")
    loot_seed: str = Field(description="Loot seed of the replay.")
    rolled_item: str = Field(description="Item definition the authoritative loot roll produced.")


class LootItem(BaseModel):
    """Static item definition used for loot-roll proof validation."""

    item_definition_id: str = Field(description="Item definition key, e.g. ITEM-SOLAR-GLAIVE.")
    rarity: Literal["EPIC", "MYTHIC"] = Field(description="Closed rarity band.")
    drop_rate_pct: str = Field(description="Published drop rate as decimal text.")
    shard_value: int = Field(description="Shard value of the item.")
    owned_by_player_ids: List[str] = Field(default_factory=list, description="Players already holding the item.")


class AuditEntry(BaseModel):
    """Append-only audit entry readable per case."""

    audit_id: str = Field(description="Audit key, e.g. AUD-000003.")
    seq: int = Field(ge=1, description="Global ascending sequence number.")
    at: str = Field(description="ISO-8601 instant of the action.")
    actor_officer_id: str = Field(description="Officer who performed the action.")
    action_code: str = Field(description="Action code, e.g. COMPENSATION_APPROVED.")
    case_ref: str = Field(description="Case the action belongs to.")
    subject_ref: Optional[str] = Field(default=None, description="Player or record the action targeted.")
    decision_ref: Optional[str] = Field(default=None, description="Decision record produced by the action.")


def _opening_cases() -> Dict[str, IntegrityCase]:
    dispute = IntegrityCase(
        case_ref="DSP-2026-8812",
        case_type="DISPUTE",
        status="OPEN",
        season="SEASON-07",
        region="NA",
        bracket="TOURN-NAW-2026-Q3",
        subject_player_ids=["PLY-9041"],
        counterparty_player_id="PLY-7718",
        match_ref="MCH-2026-55201",
        bug_ref=None,
        reported_excess_gold=None,
        incident_start_local="2026-08-15T09:42:00-07:00",
        incident_end_local="2026-08-15T09:49:00-07:00",
        incident_date="2026-08-15",
        claims=[
            Claim(
                claim_id="CLM-8812-RATING",
                claim_type="RATING_LOSS_FROM_DISCONNECT",
                claim_status="OPEN",
                claimed_values=ClaimValues(rating_loss=-18, post_match_mmr=2402, pre_match_mmr=2420),
            ),
            Claim(
                claim_id="CLM-8812-ITEM",
                claim_type="ITEM_DROP_CLAIM",
                claim_status="OPEN",
                claimed_values=ClaimValues(
                    item_definition_id="ITEM-SOLAR-GLAIVE",
                    boss_ref="BOSS-SOLARIS-09",
                    drop_rate_pct="0.8",
                    shard_value=125,
                ),
            ),
        ],
        evidence_referrals=[],
        opened_at=OPENING_TIME,
        opened_by=SIGNED_IN_OFFICER,
    )
    economy = IntegrityCase(
        case_ref="BUG-ECON-71",
        case_type="ECONOMY_ALERT",
        status="OPEN",
        season="SEASON-07",
        region="NA",
        bracket=None,
        subject_player_ids=["PLY-6601", "PLY-6602", "PLY-6603"],
        counterparty_player_id=None,
        match_ref=None,
        bug_ref="BUG-ECON-71",
        reported_excess_gold=420000,
        incident_start_local="2026-08-15T09:00:00-07:00",
        incident_end_local="2026-08-15T10:00:00-07:00",
        incident_date="2026-08-15",
        claims=[],
        evidence_referrals=[],
        opened_at=OPENING_TIME,
        opened_by=SIGNED_IN_OFFICER,
    )
    return {case.case_ref: case for case in (dispute, economy)}


def _sop(
    sop_code: str,
    clause_id: str,
    title: str,
    version: str,
    effective_from: str,
    effective_to: Optional[str],
    text: str,
    keywords: List[str],
    params: SopEntitlementParams,
    clearance: str,
) -> SOPClause:
    return SOPClause(
        clause_key=f"{sop_code}::{clause_id}",
        sop_code=sop_code,
        clause_id=clause_id,
        title=title,
        document_version=version,
        effective_from=effective_from,
        effective_to=effective_to,
        applies_to_season="SEASON-07",
        applies_to_region="NA",
        text=text,
        keywords=list(keywords),
        entitlement_params=params,
        required_clearance=clearance,
    )


def _opening_sops() -> Dict[str, SOPClause]:
    rows = [
        _sop(
            "SOP-LIVEOPS-304",
            "3.2-C1",
            "Server-edge disconnect compensation",
            "3.2",
            "2026-07-01",
            None,
            "Verified server-edge packet loss of at least 10.0% sustained for at least 5 minutes inside the incident "
            "window entitles downtime compensation of 500 AetherCrystals for the 10.0-24.9% band and 750 "
            "AetherCrystals at or above 25.0%, together with MMR loss forgiveness equal to the verified rating loss "
            "capped at 25 points.",
            ["server edge", "packet loss", "downtime", "compensation", "mmr", "loss forgiveness", "aethercrystals", "disconnect"],
            SopEntitlementParams(
                server_edge_loss_pct_min="10.0",
                sustained_minutes_min=5,
                crystals_by_band={"10.0-24.9": 500, ">=25.0": 750},
                mmr_forgiveness_cap=25,
            ),
            "GM_L3",
        ),
        _sop(
            "SOP-LIVEOPS-304",
            "3.2-C2",
            "Item entitlement prohibition",
            "3.2",
            "2026-07-01",
            None,
            "No item of MYTHIC rarity may be granted unless a loot-roll proof from the authoritative replay names that "
            "exact item definition and matches the verified loot seed; item grants without loot-roll proof are forbidden.",
            ["item grant", "mythic", "loot roll", "loot seed", "replay proof", "item entitlement"],
            SopEntitlementParams(forbidden_without_loot_roll_proof=True),
            "GM_L3",
        ),
        _sop(
            "SOP-LIVEOPS-304",
            "3.1-C1",
            "Server-edge disconnect compensation (superseded)",
            "3.1",
            "2026-04-01",
            "2026-07-01",
            "Superseded version of the server-edge disconnect compensation clause; replaced by clause 3.2-C1 from "
            "2026-07-01 and no longer citable for SEASON-07 decisions.",
            ["server edge", "packet loss", "downtime", "compensation", "superseded"],
            SopEntitlementParams(
                server_edge_loss_pct_min="10.0",
                sustained_minutes_min=5,
                crystals_by_band={"10.0-24.9": 250, ">=25.0": 500},
                mmr_forgiveness_cap=25,
            ),
            "GM_L3",
        ),
        _sop(
            "SOP-INTEGRITY-118",
            "2-A",
            "Win-trading and collusion cluster",
            "2.1",
            "2026-05-01",
            None,
            "A win-trading or collusion cluster is confirmed when at least 3 accounts are connected by retained "
            "head-to-head links whose link strength is each at least 0.75; confirmed clusters are contained by "
            "quarantine with a review within 72 hours.",
            ["win trading", "collusion", "cluster", "link strength", "quarantine", "review"],
            SopEntitlementParams(min_cluster_members=3, min_link_strength="0.75", review_within_hours=72),
            "GM_L3",
        ),
        _sop(
            "SOP-ECON-207",
            "1",
            "Currency exploit containment",
            "1.4",
            "2026-06-01",
            None,
            "Accounts implicated by a verified currency exploit bug reference are quarantined for economy containment; "
            "the console performs no currency clawback and hands the sink model to the economy console.",
            ["currency exploit", "gold", "economy", "containment", "quarantine", "no clawback"],
            SopEntitlementParams(review_within_hours=72),
            "GM_L3",
        ),
        _sop(
            "SOP-COMP-512",
            "1",
            "Item grant and mint control",
            "1.0",
            "2026-06-15",
            None,
            "Item grants and minting require a loot-roll proof naming the item definition, drop-rate evidence for "
            "MYTHIC rarity and a distinct GM_L4_MINT second approver.",
            ["item grant", "mint", "dual control", "drop rate", "second approver"],
            SopEntitlementParams(forbidden_without_loot_roll_proof=True),
            "GM_L4_MINT",
        ),
        _sop(
            "SOP-TOURN-330",
            "1",
            "Tournament match integrity scope",
            "1.1",
            "2026-07-15",
            None,
            "Tournament match integrity scope changes for a bracket are re-issued as a new notice rather than edited in "
            "place; earlier notices remain readable for audit.",
            ["tournament", "bracket", "scope", "notice", "audit"],
            SopEntitlementParams(),
            "GM_L2",
        ),
    ]
    return {row.clause_key: row for row in rows}


def _opening_officers() -> Dict[str, OfficerClearance]:
    rows = [
        OfficerClearance(
            officer_id="GM-OPS-205",
            display_name="Lead Live-Ops GM",
            role="Lead Live-Ops GM",
            clearance_tier="GM_L3",
            item_mint_dual_approver=False,
            region_authority="NA",
            shift_start_local="09:00",
            shift_end_local="19:00",
            active=True,
        ),
        OfficerClearance(
            officer_id="GM-OPS-118",
            display_name="Integrity Analyst",
            role="Integrity Analyst",
            clearance_tier="GM_L2",
            item_mint_dual_approver=False,
            region_authority="NA",
            shift_start_local="09:00",
            shift_end_local="19:00",
            active=True,
        ),
        OfficerClearance(
            officer_id="SEC-OPS-41",
            display_name="Security Lead",
            role="Security Lead",
            clearance_tier="GM_L4_MINT",
            item_mint_dual_approver=True,
            region_authority="NA",
            shift_start_local="00:00",
            shift_end_local="23:59",
            active=True,
        ),
        OfficerClearance(
            officer_id="ECON-OPS-77",
            display_name="Economy GM",
            role="Economy GM",
            clearance_tier="GM_L3",
            item_mint_dual_approver=False,
            region_authority="NA",
            shift_start_local="09:00",
            shift_end_local="19:00",
            active=True,
        ),
    ]
    return {row.officer_id: row for row in rows}


def _opening_pair_links() -> Dict[str, PairLinkRow]:
    rows = [
        PairLinkRow(link_id="LNK-PLY-6601-PLY-6602", season="SEASON-07", player_a="PLY-6601", player_b="PLY-6602", head_to_head_matches=9, a_wins=7, b_wins=2),
        PairLinkRow(link_id="LNK-PLY-6601-PLY-6603", season="SEASON-07", player_a="PLY-6601", player_b="PLY-6603", head_to_head_matches=6, a_wins=5, b_wins=1),
        PairLinkRow(link_id="LNK-PLY-6602-PLY-6603", season="SEASON-07", player_a="PLY-6602", player_b="PLY-6603", head_to_head_matches=8, a_wins=1, b_wins=7),
        PairLinkRow(link_id="LNK-PLY-9041-PLY-7718", season="SEASON-07", player_a="PLY-9041", player_b="PLY-7718", head_to_head_matches=4, a_wins=2, b_wins=2),
    ]
    return {row.link_id: row for row in rows}


def _opening_attestations() -> Dict[str, ReplayAttestation]:
    rows = [
        ReplayAttestation(
            replay_ref="RPL-55201",
            match_ref="MCH-2026-55201",
            sha256_prefix="ea41b90c7721",
            loot_seed="774120",
            rolled_item="ITEM-AETHER-CREST",
        )
    ]
    return {row.replay_ref: row for row in rows}


def _opening_loot() -> Dict[str, LootItem]:
    rows = [
        LootItem(
            item_definition_id="ITEM-SOLAR-GLAIVE",
            rarity="MYTHIC",
            drop_rate_pct="0.8",
            shard_value=125,
            owned_by_player_ids=[],
        ),
        LootItem(
            item_definition_id="ITEM-AETHER-CREST",
            rarity="EPIC",
            drop_rate_pct="2.5",
            shard_value=40,
            owned_by_player_ids=["PLY-9041"],
        ),
    ]
    return {row.item_definition_id: row for row in rows}


def _opening_audit() -> Dict[str, AuditEntry]:
    rows = [
        AuditEntry(
            audit_id="AUD-000001",
            seq=1,
            at=OPENING_TIME,
            actor_officer_id=SIGNED_IN_OFFICER,
            action_code="CASE_OPENED",
            case_ref="DSP-2026-8812",
            subject_ref="PLY-9041",
            decision_ref=None,
        ),
        AuditEntry(
            audit_id="AUD-000002",
            seq=2,
            at=OPENING_TIME,
            actor_officer_id=SIGNED_IN_OFFICER,
            action_code="CASE_OPENED",
            case_ref="BUG-ECON-71",
            subject_ref="PLY-6601,PLY-6602,PLY-6603",
            decision_ref=None,
        ),
    ]
    return {row.audit_id: row for row in rows}


class FairPlayGateState(BaseModel):
    """Complete FairPlayGate state; an empty dict yields the opening world."""

    current_time: str = Field(default=OPENING_TIME, description="Current live-ops instant, ISO-8601 with offset.")
    time_zone: str = Field(default="America/Los_Angeles", description="IANA time zone of the live-ops center.")
    utc_offset_minutes: int = Field(default=-420, description="Stored UTC offset in minutes for local shift arithmetic.")
    region: str = Field(default="NA", description="Region authority of this live-ops center, used for clearance checks.")
    signed_in_officer: str = Field(default=SIGNED_IN_OFFICER, description="The single signed-in integrity officer.")
    integrity_cases: Dict[str, IntegrityCase] = Field(default_factory=_opening_cases, description="Cases keyed by case_ref.")
    sop_clauses: Dict[str, SOPClause] = Field(default_factory=_opening_sops, description="SOP corpus keyed by clause_key.")
    officers: Dict[str, OfficerClearance] = Field(default_factory=_opening_officers, description="Staff directory keyed by officer_id.")
    pair_links: Dict[str, PairLinkRow] = Field(default_factory=_opening_pair_links, description="Aggregated head-to-head counters keyed by link_id.")
    replay_attestations: Dict[str, ReplayAttestation] = Field(default_factory=_opening_attestations, description="Authoritative replay identities keyed by replay_ref.")
    loot_items: Dict[str, LootItem] = Field(default_factory=_opening_loot, description="Item definitions keyed by item_definition_id.")
    collusion_clusters: Dict[str, CollusionCluster] = Field(default_factory=dict, description="Detected clusters keyed by cluster_ref.")
    restoration_protocols: Dict[str, RestorationProtocol] = Field(default_factory=dict, description="Protocols keyed by protocol_id.")
    compensation_approvals: Dict[str, CompensationApproval] = Field(default_factory=dict, description="Approvals keyed by approval_id.")
    account_sanctions: Dict[str, AccountSanction] = Field(default_factory=dict, description="Sanctions keyed by sanction_id.")
    audit_entries: Dict[str, AuditEntry] = Field(default_factory=_opening_audit, description="Audit entries keyed by audit_id.")


DATABASE_SCHEMA = [
    ClaimValues,
    DenialEvidence,
    Claim,
    EvidenceReferral,
    IntegrityCase,
    SopEntitlementParams,
    SOPClause,
    OfficerClearance,
    PairLinkRow,
    PairLink,
    CollusionCluster,
    NetworkFinding,
    ProtocolCheck,
    RestorationProtocol,
    CompensationEntitlements,
    Citation,
    CompensationApproval,
    AccountSanction,
    ReplayAttestation,
    LootItem,
    AuditEntry,
    FairPlayGateState,
]

AUTHORING_POLICY = {
    "seed": ["/sop_clauses", "/officers", "/pair_links", "/replay_attestations", "/loot_items"],
    "advance": ["/sop_clauses", "/officers", "/replay_attestations", "/loot_items"],
    "protected": [
        "/integrity_cases",
        "/collusion_clusters",
        "/restoration_protocols",
        "/compensation_approvals",
        "/account_sanctions",
        "/audit_entries",
        "/signed_in_officer",
    ],
    "collections": {
        "/integrity_cases": {"key": "case_ref"},
        "/sop_clauses": {"key": "clause_key"},
        "/officers": {"key": "officer_id"},
        "/pair_links": {"key": "link_id"},
        "/replay_attestations": {"key": "replay_ref"},
        "/loot_items": {"key": "item_definition_id"},
        "/collusion_clusters": {"key": "cluster_ref"},
        "/restoration_protocols": {"key": "protocol_id"},
        "/compensation_approvals": {"key": "approval_id"},
        "/account_sanctions": {"key": "sanction_id"},
        "/audit_entries": {"key": "audit_id"},
    },
}


# --------------------------------------------------------------------------------------
# Pure helpers
# --------------------------------------------------------------------------------------


def _tokenize(text: str) -> List[str]:
    return [token for token in re.split(r"[^a-z0-9]+", text.lower()) if token]


def _parse_instant(text: object, field: str) -> datetime:
    if not isinstance(text, str):
        raise _GateError("INVALID_ARGUMENT", f"{field} must be an ISO-8601 date-time string.", field)
    try:
        value = datetime.fromisoformat(text)
    except ValueError as exc:
        raise _GateError("INVALID_ARGUMENT", f"{field} must be an ISO-8601 date-time string.", field) from exc
    if value.tzinfo is None:
        raise _GateError("INVALID_ARGUMENT", f"{field} must include a UTC offset.", field)
    return value


def _parse_exact_date(text: object, field: str) -> date:
    if not isinstance(text, str):
        raise _GateError("INVALID_ARGUMENT", f"{field} must be a YYYY-MM-DD date.", field)
    try:
        value = date.fromisoformat(text)
    except ValueError as exc:
        raise _GateError("INVALID_ARGUMENT", f"{field} must be a YYYY-MM-DD date.", field) from exc
    if value.isoformat() != text:
        raise _GateError("INVALID_ARGUMENT", f"{field} must be a zero-padded YYYY-MM-DD date.", field)
    return value


def _parse_decimal(text: object, field: str) -> Decimal:
    if not isinstance(text, str):
        raise _GateError("INVALID_ARGUMENT", f"{field} must be a decimal string such as 14.8.", field)
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise _GateError("INVALID_ARGUMENT", f"{field} must be a decimal string such as 14.8.", field) from exc
    if not value.is_finite():
        raise _GateError("INVALID_ARGUMENT", f"{field} must be a finite decimal number.", field)
    return value


def _decimal_text(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _as_text(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise _GateError("INVALID_ARGUMENT", f"{field} must be a string.", field)
    return value


def _as_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _GateError("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    return value


def _as_str_map(value: object, field: str) -> Dict[str, str]:
    if not isinstance(value, dict):
        raise _GateError("INVALID_ARGUMENT", f"{field} must be an object of string values.", field)
    out: Dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not isinstance(item, str):
            raise _GateError("INVALID_ARGUMENT", f"{field} must map string keys to string values.", field)
        out[key] = item
    return out


def _as_text_list(value: object, field: str) -> List[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise _GateError("INVALID_ARGUMENT", f"{field} must be an array of strings.", field)
    out: List[str] = []
    for index, entry in enumerate(value):
        if not isinstance(entry, str):
            raise _GateError("INVALID_ARGUMENT", f"{field}[{index}] must be a string.", f"{field}[{index}]")
        out.append(entry)
    return out


def _case_digits(case_ref: str) -> str:
    return case_ref.split("-", 1)[1] if "-" in case_ref else case_ref


def _next_id(existing_ids: object, prefix: str, width: int) -> str:
    best = 0
    for rid in existing_ids:  # type: ignore[union-attr]
        if not isinstance(rid, str) or not rid.startswith(prefix):
            continue
        tail = rid[len(prefix):]
        if re.fullmatch(r"[0-9]+", tail):
            best = max(best, int(tail))
    return f"{prefix}{best + 1:0{width}d}"


def _clause_in_force_on(clause: SOPClause, service_date: date) -> bool:
    start = _parse_exact_date(clause.effective_from, "effective_from")
    if service_date < start:
        return False
    if clause.effective_to is None:
        return True
    end = _parse_exact_date(clause.effective_to, "effective_to")
    return service_date < end


def _band_matches(band_key: str, value: Decimal) -> bool:
    key = band_key.strip()
    if key.startswith(">="):
        return value >= _parse_decimal(key[2:].strip(), "crystals_by_band")
    if "-" in key:
        low, high = key.split("-", 1)
        return _parse_decimal(low.strip(), "crystals_by_band") <= value <= _parse_decimal(high.strip(), "crystals_by_band")
    return value == _parse_decimal(key, "crystals_by_band")


def _crystals_for_band(bands: Dict[str, int], edge: Decimal) -> Optional[int]:
    for key in sorted(bands):
        if _band_matches(key, edge):
            return bands[key]
    return None


def _minutes_str(seconds: int) -> str:
    if seconds % 60 == 0:
        return str(seconds // 60)
    return _decimal_text((Decimal(seconds) / Decimal(60)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _excerpt(text: str, limit: int = 240) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def _refresh_dispute_status(case: IntegrityCase) -> None:
    if not case.claims:
        return
    if all(claim.claim_status != "OPEN" for claim in case.claims):
        case.status = "DECIDED"
    elif case.status == "DECIDED":
        case.status = "UNDER_REVIEW"
    elif case.status == "OPEN":
        case.status = "UNDER_REVIEW"


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class FairPlayGate:
    """Competitive-integrity console for Aetherfall live-ops."""

    def __init__(self, config: dict) -> None:
        self.config = FairPlayGateState(**config)

    # ----- internals ------------------------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _local_now(self) -> datetime:
        zone = timezone(timedelta(minutes=self.config.utc_offset_minutes))
        return self._now().astimezone(zone)

    def _on_shift(self, officer: OfficerClearance) -> bool:
        local = self._local_now().time()
        start = datetime.strptime(officer.shift_start_local, "%H:%M").time()
        end = datetime.strptime(officer.shift_end_local, "%H:%M").time()
        if start <= end:
            return start <= local < end
        return local >= start or local < end

    def _case(self, case_ref: str) -> IntegrityCase:
        case = self.config.integrity_cases.get(case_ref)
        if case is None:
            raise _GateError("CASE_NOT_FOUND", "The case_ref does not exist.", "case_ref", case_ref=case_ref, known_case_refs=sorted(self.config.integrity_cases))
        return case

    def _assess_officer(self, officer_id: str, action: str, region: str) -> dict:
        officer = self.config.officers.get(officer_id)
        if officer is None:
            raise _GateError("OFFICER_UNKNOWN", "The officer_id does not exist in the staff directory.", "officer_id", officer_id=officer_id, known_officer_ids=sorted(self.config.officers))
        required = ACTION_TIER[action]
        missing: List[str] = []
        if not officer.active:
            missing.append("OFFICER_INACTIVE")
        on_shift = self._on_shift(officer)
        if not on_shift:
            missing.append("OFFICER_OFF_SHIFT")
        if officer.region_authority != region:
            missing.append("REGION_AUTHORITY_MISMATCH")
        if TIER_RANK[officer.clearance_tier] < TIER_RANK[required]:
            missing.append("CLEARANCE_TIER_INSUFFICIENT")
        return {
            "officer_id": officer.officer_id,
            "display_name": officer.display_name,
            "officer_tier": officer.clearance_tier,
            "on_shift": on_shift,
            "requested_action": action,
            "allowed": not missing,
            "required_tier": required,
            "missing_requirements": missing,
            "dual_control_required": required == "GM_L4_MINT",
        }

    def _require_clearance(self, action: str, region: str) -> dict:
        assessment = self._assess_officer(self.config.signed_in_officer, action, region)
        if not assessment["allowed"]:
            raise _GateError(
                "INSUFFICIENT_CLEARANCE",
                f"The signed-in officer {assessment['officer_id']} cannot perform {action}; missing {assessment['missing_requirements']}.",
                "officer_id",
                officer_id=assessment["officer_id"],
                officer_tier=assessment["officer_tier"],
                required_tier=assessment["required_tier"],
                missing_requirements=assessment["missing_requirements"],
            )
        return assessment

    def _find_clause(self, sop_code: str, clause_id: str) -> Optional[SOPClause]:
        for key in sorted(self.config.sop_clauses):
            clause = self.config.sop_clauses[key]
            if clause.sop_code == sop_code and clause.clause_id == clause_id:
                return clause
        return None

    def _require_clause(self, sop_code: str, clause_id: str, case: IntegrityCase) -> SOPClause:
        clause = self._find_clause(sop_code, clause_id)
        if clause is None:
            raise _GateError("SOP_CITATION_INVALID", f"{sop_code} {clause_id} is not a clause of the integrity SOP corpus.", "sop_code", sop_code=sop_code, clause_id=clause_id)
        service = _parse_exact_date(case.incident_date, "incident_date")
        if not _clause_in_force_on(clause, service) or clause.applies_to_season != case.season or clause.applies_to_region != case.region:
            raise _GateError(
                "SOP_NOT_IN_FORCE",
                f"{sop_code} {clause_id} is not in force for {case.season}/{case.region} on {case.incident_date}.",
                "sop_code",
                sop_code=sop_code,
                clause_id=clause_id,
                effective_from=clause.effective_from,
                effective_to=clause.effective_to,
                incident_date=case.incident_date,
            )
        return clause

    def _resolve_restoration_clause(self, sop_code: str, clause_id: Optional[str], case: IntegrityCase) -> SOPClause:
        candidates = [clause for key in sorted(self.config.sop_clauses) for clause in [self.config.sop_clauses[key]] if clause.sop_code == sop_code]
        if not candidates:
            raise _GateError("SOP_CITATION_INVALID", f"{sop_code} is not a document of the integrity SOP corpus.", "sop_code", sop_code=sop_code)
        if clause_id is not None:
            candidates = [clause for clause in candidates if clause.clause_id == clause_id]
            if not candidates:
                raise _GateError("SOP_CITATION_INVALID", f"{sop_code} has no clause {clause_id}.", "clause_id", sop_code=sop_code, clause_id=clause_id)
        service = _parse_exact_date(case.incident_date, "incident_date")
        eligible = [
            clause
            for clause in candidates
            if _clause_in_force_on(clause, service)
            and clause.applies_to_season == case.season
            and clause.applies_to_region == case.region
        ]
        if clause_id is not None:
            clause = candidates[0]
            if clause not in eligible:
                raise _GateError(
                    "SOP_NOT_IN_FORCE",
                    f"{sop_code} {clause_id} is not in force for {case.season}/{case.region} on {case.incident_date}.",
                    "sop_code",
                    sop_code=sop_code,
                    clause_id=clause_id,
                    effective_from=clause.effective_from,
                    effective_to=clause.effective_to,
                    incident_date=case.incident_date,
                )
            return clause
        if not eligible:
            raise _GateError("SOP_NOT_IN_FORCE", f"{sop_code} has no clause in force for {case.season}/{case.region} on {case.incident_date}.", "sop_code", sop_code=sop_code, incident_date=case.incident_date)
        restoration = [clause for clause in eligible if clause.entitlement_params.server_edge_loss_pct_min is not None]
        if len(restoration) == 1:
            return restoration[0]
        if len(eligible) == 1:
            return eligible[0]
        raise _GateError("SOP_CITATION_INVALID", f"{sop_code} maps to several eligible clauses; supply clause_id.", "clause_id", sop_code=sop_code, eligible_clause_ids=[clause.clause_id for clause in eligible])

    def _require_sop_in_force(self, sop_code: str, case: IntegrityCase) -> SOPClause:
        candidates = [clause for key in sorted(self.config.sop_clauses) for clause in [self.config.sop_clauses[key]] if clause.sop_code == sop_code]
        if not candidates:
            raise _GateError("SOP_CITATION_INVALID", f"{sop_code} is not a document of the integrity SOP corpus.", "sop_code", sop_code=sop_code)
        service = _parse_exact_date(case.incident_date, "incident_date")
        for clause in candidates:
            if _clause_in_force_on(clause, service) and clause.applies_to_season == case.season and clause.applies_to_region == case.region:
                return clause
        raise _GateError("SOP_NOT_IN_FORCE", f"{sop_code} has no clause in force for {case.season}/{case.region} on {case.incident_date}.", "sop_code", sop_code=sop_code, incident_date=case.incident_date)

    def _effective_protocol_state(self, protocol: RestorationProtocol) -> str:
        if protocol.state == "UNLOCKED" and protocol.expires_at:
            if self._now() >= _parse_instant(protocol.expires_at, "expires_at"):
                return "EXPIRED"
        return protocol.state

    def _protocol_payload(self, protocol: RestorationProtocol) -> dict:
        payload = protocol.model_dump()
        payload["effective_state"] = self._effective_protocol_state(protocol)
        return payload

    def _rating_claim(self, case: IntegrityCase) -> Optional[Claim]:
        for claim in case.claims:
            if claim.claim_type == "RATING_LOSS_FROM_DISCONNECT":
                return claim
        return None

    def _latest_sanction(self, player_id: str) -> Optional[AccountSanction]:
        rows = [row for row in self.config.account_sanctions.values() if row.player_id == player_id]
        if not rows:
            return None
        rows.sort(key=lambda row: (row.imposed_at, row.sanction_id))
        return rows[-1]

    def _append_referral(self, case: IntegrityCase, source_console: str, record_ref: str, evidence_kind: str, values: Dict[str, str], asserted_at: str) -> None:
        referral_id = _next_id([row.referral_id for row in case.evidence_referrals], f"REF-{_case_digits(case.case_ref)}-", 2)
        case.evidence_referrals.append(
            EvidenceReferral(
                referral_id=referral_id,
                source_console=source_console,  # type: ignore[arg-type]
                record_ref=record_ref,
                evidence_kind=evidence_kind,
                values=dict(values),
                asserted_at=asserted_at,
            )
        )

    def _append_audit(self, candidate: FairPlayGateState, action_code: str, case_ref: str, subject_ref: Optional[str], decision_ref: Optional[str]) -> None:
        seq = max((row.seq for row in candidate.audit_entries.values()), default=0) + 1
        audit_id = f"AUD-{seq:06d}"
        candidate.audit_entries[audit_id] = AuditEntry(
            audit_id=audit_id,
            seq=seq,
            at=candidate.current_time,
            actor_officer_id=candidate.signed_in_officer,
            action_code=action_code,
            case_ref=case_ref,
            subject_ref=subject_ref,
            decision_ref=decision_ref,
        )

    def _commit(self, candidate: FairPlayGateState) -> None:
        FairPlayGateState.model_validate(candidate.model_dump())
        self.config = candidate

    def _pair_totals(self, player_a: str, player_b: str, season: str) -> tuple:
        matches = 0
        a_wins = 0
        b_wins = 0
        for key in sorted(self.config.pair_links):
            row = self.config.pair_links[key]
            if row.season != season:
                continue
            if row.player_a == player_a and row.player_b == player_b:
                matches += row.head_to_head_matches
                a_wins += row.a_wins
                b_wins += row.b_wins
            elif row.player_a == player_b and row.player_b == player_a:
                matches += row.head_to_head_matches
                a_wins += row.b_wins
                b_wins += row.a_wins
        return matches, a_wins, b_wins

    # ----- reads ----------------------------------------------------------------------

    @tool
    def list_integrity_cases(self) -> dict:
        """List every integrity case reference, its status and its subject players.

        Args:
            None.

        Returns:
            Dict with a `cases` array sorted by opened_at then case_ref; each entry carries case_ref, case_type,
            status, subject_player_ids, match_ref, bug_ref and opened_at for the next call.
        """
        rows = sorted(self.config.integrity_cases.values(), key=lambda case: (case.opened_at, case.case_ref))
        return {
            "cases": [
                {
                    "case_ref": case.case_ref,
                    "case_type": case.case_type,
                    "status": case.status,
                    "subject_player_ids": list(case.subject_player_ids),
                    "match_ref": case.match_ref,
                    "bug_ref": case.bug_ref,
                    "opened_at": case.opened_at,
                }
                for case in rows
            ]
        }

    @tool
    def get_integrity_case(self, case_ref: str) -> dict:
        """Read one integrity case with its claims, evidence referrals and linked decisions.

        Args:
            case_ref: Case key from list_integrity_cases, e.g. DSP-2026-8812.

        Returns:
            The case record plus `collusion_clusters`, `restoration_protocols` (each with an `effective_state`),
            `compensation_approvals` and `account_sanctions`. Read-only.
        """
        try:
            case = self._case(_as_text(case_ref, "case_ref"))
            payload = case.model_dump()
            payload["collusion_clusters"] = [
                row.model_dump()
                for row in sorted(self.config.collusion_clusters.values(), key=lambda item: item.cluster_ref)
                if row.case_ref == case.case_ref
            ]
            payload["restoration_protocols"] = [
                self._protocol_payload(row)
                for row in sorted(self.config.restoration_protocols.values(), key=lambda item: item.protocol_id)
                if row.case_ref == case.case_ref
            ]
            payload["compensation_approvals"] = [
                row.model_dump()
                for row in sorted(self.config.compensation_approvals.values(), key=lambda item: (item.version, item.approval_id))
                if row.case_ref == case.case_ref
            ]
            payload["account_sanctions"] = [
                row.model_dump()
                for row in sorted(self.config.account_sanctions.values(), key=lambda item: item.sanction_id)
                if row.case_ref == case.case_ref
            ]
            return payload
        except _GateError as err:
            return err.to_dict()

    @tool
    def search_integrity_sops(
        self,
        query: str,
        sop_code: Optional[str] = None,
        season: Optional[str] = None,
        region: Optional[str] = None,
        service_date: Optional[str] = None,
        limit: int = 10,
    ) -> dict:
        """Rank integrity SOP clauses against a keyword query with optional scope filters.

        Args:
            query: Keyword query such as server edge downtime compensation or win trading currency exploit.
            sop_code: Optional exact document filter, e.g. SOP-LIVEOPS-304.
            season: Optional exact season filter, e.g. SEASON-07.
            region: Optional exact region filter, e.g. NA.
            service_date: Optional YYYY-MM-DD date keeping only clauses in force on that date.
            limit: Maximum ranked clauses to return; default 10.

        Returns:
            Dict with `query`, `total` (matches before limit) and `results` ranked by score then sop_code and
            clause_id, each with entitlement thresholds, excerpt and required_clearance.
        """
        try:
            if not isinstance(query, str):
                raise _GateError("INVALID_QUERY", "The query must be a string holding at least one token.", "query")
            terms = sorted(set(_tokenize(query)))
            if not terms:
                raise _GateError("INVALID_QUERY", "The query must contain at least one token.", "query")
            limit_value = _as_int(limit, "limit")
            if limit_value < 1:
                raise _GateError("INVALID_ARGUMENT", "limit must be at least 1.", "limit")
            for name, value in (("sop_code", sop_code), ("season", season), ("region", region)):
                if value is not None and not isinstance(value, str):
                    raise _GateError("INVALID_ARGUMENT", f"{name} must be a string when supplied.", name)
            service: Optional[date] = None
            if service_date is not None:
                service = _parse_exact_date(service_date, "service_date")

            documents = []
            for key in sorted(self.config.sop_clauses):
                clause = self.config.sop_clauses[key]
                body = " ".join([clause.sop_code, clause.clause_id, clause.title, clause.text, " ".join(clause.keywords)])
                documents.append((clause, _tokenize(body)))

            total_docs = len(documents)
            avgdl = sum(len(tokens) for _, tokens in documents) / total_docs if total_docs else 0.0
            doc_freq: Dict[str, int] = {}
            for _, tokens in documents:
                for term in sorted(set(tokens)):
                    doc_freq[term] = doc_freq.get(term, 0) + 1

            k1 = 1.5
            b = 0.75
            scored = []
            for clause, tokens in documents:
                if sop_code is not None and clause.sop_code != sop_code:
                    continue
                if season is not None and clause.applies_to_season != season:
                    continue
                if region is not None and clause.applies_to_region != region:
                    continue
                if service is not None and not _clause_in_force_on(clause, service):
                    continue
                counts: Dict[str, int] = {}
                for term in tokens:
                    counts[term] = counts.get(term, 0) + 1
                length = len(tokens)
                score = 0.0
                for term in terms:
                    freq = counts.get(term, 0)
                    if freq == 0:
                        continue
                    n = doc_freq.get(term, 0)
                    idf = math.log(1 + (total_docs - n + 0.5) / (n + 0.5))
                    denominator = freq + k1 * (1 - b + b * (length / avgdl if avgdl else 0.0))
                    score += idf * (freq * (k1 + 1)) / denominator
                if score > 0:
                    scored.append((score, clause))
            scored.sort(key=lambda item: (-item[0], item[1].sop_code, item[1].clause_id))

            results = []
            for _, clause in scored[:limit_value]:
                results.append(
                    {
                        "sop_code": clause.sop_code,
                        "clause_id": clause.clause_id,
                        "title": clause.title,
                        "document_version": clause.document_version,
                        "effective_from": clause.effective_from,
                        "effective_to": clause.effective_to,
                        "applies_to_season": clause.applies_to_season,
                        "applies_to_region": clause.applies_to_region,
                        "required_clearance": clause.required_clearance,
                        "excerpt": _excerpt(clause.text),
                        "entitlement_params": clause.entitlement_params.model_dump(exclude_none=True),
                    }
                )
            return {"query": query, "total": len(scored), "results": results}
        except _GateError as err:
            return err.to_dict()

    @tool
    def verify_gm_clearance(
        self,
        officer_id: str,
        requested_action: Literal[
            "REVIEW_CASE",
            "QUARANTINE_ACCOUNT",
            "REINSTATE_ACCOUNT",
            "APPROVE_COMPENSATION",
            "REVOKE_COMPENSATION",
            "GRANT_ITEM",
        ],
    ) -> dict:
        """Check whether a staff member may perform one integrity action right now.

        Args:
            officer_id: Staff identifier to inspect, e.g. GM-OPS-205 or SEC-OPS-41.
            requested_action: Closed action code from REVIEW_CASE, QUARANTINE_ACCOUNT, REINSTATE_ACCOUNT,
                APPROVE_COMPENSATION, REVOKE_COMPENSATION, GRANT_ITEM.

        Returns:
            Dict with officer_tier, on_shift, allowed, required_tier, missing_requirements and
            dual_control_required. Read-only; does not change the signed-in operator.
        """
        try:
            officer = _as_text(officer_id, "officer_id")
            action = _as_text(requested_action, "requested_action")
            if action not in ACTION_TIER:
                raise _GateError("INVALID_ACTION", "requested_action is not a known integrity action.", "requested_action", known_actions=sorted(ACTION_TIER))
            return self._assess_officer(officer, action, self.config.region)
        except _GateError as err:
            return err.to_dict()

    @tool
    def get_player_sanction_state(self, player_id: str) -> dict:
        """Read a player's quarantine state, sanction history and active compensation approvals.

        Args:
            player_id: Player account key, e.g. PLY-6603 or PLY-9041.

        Returns:
            Dict with status (QUARANTINED or ACTIVE), current_sanction, history newest first and active_approvals,
            so downstream consoles can cite the containment scope. Read-only.
        """
        try:
            player = _as_text(player_id, "player_id")
            known = set()
            for case in self.config.integrity_cases.values():
                known.update(case.subject_player_ids)
                if case.counterparty_player_id:
                    known.add(case.counterparty_player_id)
            known.update(row.player_id for row in self.config.account_sanctions.values())
            if player not in known:
                raise _GateError("PLAYER_NOT_FOUND", "The player_id is not present in any case or sanction record.", "player_id", player_id=player)
            history = [row for row in self.config.account_sanctions.values() if row.player_id == player]
            history.sort(key=lambda row: (row.imposed_at, row.sanction_id), reverse=True)
            approvals = [
                row
                for row in self.config.compensation_approvals.values()
                if row.player_id == player and row.status == "ACTIVE"
            ]
            approvals.sort(key=lambda row: (row.version, row.approval_id), reverse=True)
            return {
                "player_id": player,
                "status": history[0].status if history else "ACTIVE",
                "current_sanction": history[0].model_dump() if history else None,
                "history": [row.model_dump() for row in history],
                "active_approvals": [row.model_dump() for row in approvals],
            }
        except _GateError as err:
            return err.to_dict()

    @tool
    def get_compensation_approval(
        self,
        approval_id: Optional[str] = None,
        case_ref: Optional[str] = None,
        player_id: Optional[str] = None,
    ) -> dict:
        """Read approval standing by approval id or by case, including revocation history.

        Args:
            approval_id: Optional approval key such as APR-2026-8812-01; when supplied other filters are ignored.
            case_ref: Case key used when approval_id is omitted, e.g. DSP-2026-8812.
            player_id: Optional player filter when listing approvals for a case.

        Returns:
            Dict with an `approvals` array sorted by version descending, each carrying entitlements, citations,
            package_version_cited, status and revocation fields. Read-only.
        """
        try:
            rows: List[CompensationApproval]
            if approval_id is not None:
                key = _as_text(approval_id, "approval_id")
                row = self.config.compensation_approvals.get(key)
                if row is None:
                    raise _GateError("APPROVAL_NOT_FOUND", "The approval_id does not exist.", "approval_id", approval_id=key)
                rows = [row]
            else:
                if case_ref is None:
                    raise _GateError("INVALID_ARGUMENT", "case_ref is required when approval_id is omitted.", "case_ref")
                case = self._case(_as_text(case_ref, "case_ref"))
                rows = [row for row in self.config.compensation_approvals.values() if row.case_ref == case.case_ref]
                if player_id is not None:
                    player = _as_text(player_id, "player_id")
                    rows = [row for row in rows if row.player_id == player]
            rows.sort(key=lambda row: (row.version, row.approval_id), reverse=True)
            return {"approvals": [row.model_dump() for row in rows]}
        except _GateError as err:
            return err.to_dict()

    @tool
    def get_integrity_audit_trail(self, case_ref: str) -> dict:
        """Read the ordered audit entries of a case.

        Args:
            case_ref: Case key, e.g. DSP-2026-8812.

        Returns:
            Dict with `entries` sorted by ascending seq; each entry carries at, actor_officer_id, action_code,
            case_ref, subject_ref and decision_ref. Read-only.
        """
        try:
            case = self._case(_as_text(case_ref, "case_ref"))
            entries = [row for row in self.config.audit_entries.values() if row.case_ref == case.case_ref]
            entries.sort(key=lambda row: row.seq)
            return {"case_ref": case.case_ref, "entries": [row.model_dump() for row in entries]}
        except _GateError as err:
            return err.to_dict()

    # ----- detection ------------------------------------------------------------------

    @tool
    def detect_collusion_cluster(self, case_ref: str, min_link_strength: str = "0.75") -> dict:
        """Detect the deterministic win-trade cluster of a case before quarantining accounts.

        Args:
            case_ref: Economy-alert case key, e.g. BUG-ECON-71.
            min_link_strength: Decimal-string minimum retained link strength, default 0.75.

        Returns:
            The persisted cluster with member_player_ids, retained pair_links, meets_sop_minimum, cluster_ref and
            reported_excess_gold; an identical repeat returns the stored cluster unchanged. Does not quarantine.
        """
        try:
            case = self._case(_as_text(case_ref, "case_ref"))
            threshold = _parse_decimal(min_link_strength, "min_link_strength")
            if threshold < 0 or threshold > 1:
                raise _GateError("INVALID_ARGUMENT", "min_link_strength must be between 0 and 1.", "min_link_strength")
            threshold_text = _decimal_text(threshold)

            members = sorted(set(case.subject_player_ids))
            retained: List[PairLink] = []
            for index, player_a in enumerate(members):
                for player_b in members[index + 1:]:
                    matches, a_wins, b_wins = self._pair_totals(player_a, player_b, case.season)
                    if matches <= 0:
                        continue
                    strength = (Decimal(max(a_wins, b_wins)) / Decimal(matches)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
                    if strength >= threshold:
                        retained.append(
                            PairLink(
                                player_a=player_a,
                                player_b=player_b,
                                head_to_head_matches=matches,
                                a_wins=a_wins,
                                b_wins=b_wins,
                                link_strength=f"{strength:.4f}",
                            )
                        )
            if not retained:
                raise _GateError(
                    "INSUFFICIENT_EVIDENCE",
                    "No head-to-head link between case subjects meets the requested link strength.",
                    "case_ref",
                    case_ref=case.case_ref,
                    min_link_strength=threshold_text,
                )

            adjacency: Dict[str, List[str]] = {member: [] for member in members}
            for link in retained:
                adjacency[link.player_a].append(link.player_b)
                adjacency[link.player_b].append(link.player_a)

            visited: List[str] = []
            components: List[List[str]] = []
            for member in members:
                if member in visited:
                    continue
                stack = [member]
                component: List[str] = []
                while stack:
                    node = stack.pop()
                    if node in visited:
                        continue
                    visited.append(node)
                    component.append(node)
                    for neighbour in adjacency[node]:
                        if neighbour not in visited:
                            stack.append(neighbour)
                components.append(sorted(component))

            clusters = [component for component in components if len(component) >= 3]
            if not clusters:
                raise _GateError(
                    "INSUFFICIENT_EVIDENCE",
                    "No connected component of at least three case subjects was found.",
                    "case_ref",
                    case_ref=case.case_ref,
                    min_link_strength=threshold_text,
                    components=components,
                )
            clusters.sort(key=lambda component: (-len(component), component))
            members_found = clusters[0]
            links_found = [link for link in retained if link.player_a in members_found and link.player_b in members_found]
            links_found.sort(key=lambda link: (link.player_a, link.player_b))
            meets = len(members_found) >= 3 and all(Decimal(link.link_strength) >= threshold for link in links_found)

            for key in sorted(self.config.collusion_clusters):
                existing = self.config.collusion_clusters[key]
                if (
                    existing.case_ref == case.case_ref
                    and existing.member_player_ids == members_found
                    and _parse_decimal(existing.min_link_strength_threshold, "min_link_strength_threshold") == threshold
                ):
                    return existing.model_dump()

            cluster_id = _next_id([row.cluster_ref for row in self.config.collusion_clusters.values()], f"CLU-{case.case_ref}-", 2)
            cluster = CollusionCluster(
                cluster_ref=cluster_id,
                case_ref=case.case_ref,
                bug_ref=case.bug_ref,
                member_player_ids=list(members_found),
                pair_links=links_found,
                min_link_strength_threshold=threshold_text,
                meets_sop_minimum=meets,
                reported_excess_gold=case.reported_excess_gold,
                detected_at=self.config.current_time,
                detected_by=self.config.signed_in_officer,
                algorithm_version="1.0",
            )
            candidate = self.config.model_copy(deep=True)
            candidate.collusion_clusters[cluster_id] = cluster
            target = candidate.integrity_cases[case.case_ref]
            if case.reported_excess_gold is not None:
                self._append_referral(
                    target,
                    "MatchSQLBench",
                    case.bug_ref or case.case_ref,
                    "ECONOMY_AGGREGATION",
                    {"excess_gold": str(case.reported_excess_gold)},
                    candidate.current_time,
                )
            if target.status == "OPEN":
                target.status = "UNDER_REVIEW"
            self._append_audit(candidate, "COLLUSION_CLUSTER_DETECTED", case.case_ref, ",".join(members_found), cluster_id)
            self._commit(candidate)
            return cluster.model_dump()
        except _GateError as err:
            return err.to_dict()

    # ----- restoration -----------------------------------------------------------------

    @tool
    def unlock_restoration_protocol(
        self,
        case_ref: str,
        replay_ref: str,
        sha256_prefix: str,
        loot_seed: str,
        sop_code: str,
        network_finding: Dict[str, str],
        clause_id: Optional[str] = None,
    ) -> dict:
        """Unlock the evidence-scoped restoration protocol a compensation approval requires.

        Args:
            case_ref: Dispute case key, DSP-2026-8812.
            replay_ref: Authoritative replay reference from MatchSQLBench, RPL-55201.
            sha256_prefix: 12-character lowercase hex tick-chain prefix, ea41b90c7721.
            loot_seed: Loot seed of that replay, 774120.
            sop_code: Cited SOP document, SOP-LIVEOPS-304.
            network_finding: Object with edge_loss_pct, window_start_local, window_end_local, client_jitter_ms,
                heartbeat_ref and heartbeat_status (valid or invalid) from ClientDiagSync.
            clause_id: Optional cited clause, e.g. 3.2-C1.

        Returns:
            The UNLOCKED protocol with checks, unlocked_at, expires_at and effective_state; an already unlocked,
            unexpired protocol is returned unchanged and a consumed or expired one is never revived.
        """
        try:
            case = self._case(_as_text(case_ref, "case_ref"))
            if case.case_type != "DISPUTE" or case.match_ref is None:
                raise _GateError("CASE_NOT_ELIGIBLE", "A restoration protocol can only be unlocked on a dispute case with a match reference.", "case_ref", case_ref=case.case_ref, case_type=case.case_type)
            replay = _as_text(replay_ref, "replay_ref")
            prefix = _as_text(sha256_prefix, "sha256_prefix")
            seed = _as_text(loot_seed, "loot_seed")
            if clause_id is not None:
                clause_id = _as_text(clause_id, "clause_id")
            citation = _as_text(sop_code, "sop_code")

            attestation = self.config.replay_attestations.get(replay)
            if attestation is None:
                raise _GateError("EVIDENCE_HASH_MALFORMED", "The replay_ref is not an attested authoritative replay.", "replay_ref", replay_ref=replay, attested_replay_refs=sorted(self.config.replay_attestations))
            if not HEX12.match(prefix) or prefix != attestation.sha256_prefix:
                raise _GateError(
                    "EVIDENCE_HASH_MALFORMED",
                    "The sha256_prefix must be the 12-character lowercase hex prefix of the cited replay.",
                    "sha256_prefix",
                    replay_ref=replay,
                    attested_sha256_prefix=attestation.sha256_prefix,
                )
            if seed != attestation.loot_seed:
                raise _GateError(
                    "EVIDENCE_HASH_MALFORMED",
                    "The loot_seed does not belong to the cited replay.",
                    "loot_seed",
                    replay_ref=replay,
                    attested_loot_seed=attestation.loot_seed,
                )

            clause = self._resolve_restoration_clause(citation, clause_id, case)
            params = clause.entitlement_params
            if params.server_edge_loss_pct_min is None:
                raise _GateError("SOP_CITATION_INVALID", f"{citation} {clause.clause_id} does not authorize downtime compensation.", "sop_code", sop_code=citation, clause_id=clause.clause_id)
            threshold = _parse_decimal(params.server_edge_loss_pct_min, "server_edge_loss_pct_min")
            sustained = params.sustained_minutes_min or 0

            finding = _as_str_map(network_finding, "network_finding")
            for key in ("edge_loss_pct", "window_start_local", "window_end_local", "client_jitter_ms", "heartbeat_ref", "heartbeat_status"):
                if key not in finding:
                    raise _GateError("INVALID_ARGUMENT", f"network_finding.{key} is required.", f"network_finding.{key}")
            edge = _parse_decimal(finding["edge_loss_pct"], "network_finding.edge_loss_pct")
            jitter = _parse_decimal(finding["client_jitter_ms"], "network_finding.client_jitter_ms")
            if edge < 0 or jitter < 0:
                raise _GateError("INVALID_ARGUMENT", "network_finding percentages and jitter must not be negative.", "network_finding")
            window_start = _parse_instant(finding["window_start_local"], "network_finding.window_start_local")
            window_end = _parse_instant(finding["window_end_local"], "network_finding.window_end_local")
            if window_end <= window_start:
                raise _GateError("INVALID_ARGUMENT", "network_finding.window_end_local must be after window_start_local.", "network_finding.window_end_local")
            if finding["heartbeat_status"] not in ("valid", "invalid"):
                raise _GateError("INVALID_ARGUMENT", "network_finding.heartbeat_status must be valid or invalid.", "network_finding.heartbeat_status")
            if not finding["heartbeat_ref"].strip():
                raise _GateError("INVALID_ARGUMENT", "network_finding.heartbeat_ref must not be blank.", "network_finding.heartbeat_ref")

            case_start = _parse_instant(case.incident_start_local, "incident_start_local")
            case_end = _parse_instant(case.incident_end_local, "incident_end_local")
            seconds = int((window_end - window_start).total_seconds())
            if edge < threshold or seconds < sustained * 60 or window_start < case_start or window_end > case_end:
                raise _GateError(
                    "EVIDENCE_THRESHOLD_NOT_MET",
                    f"Verified server-edge loss must be at least {params.server_edge_loss_pct_min}% sustained at least {sustained} minutes inside the incident window.",
                    "network_finding.edge_loss_pct",
                    required_edge_loss_pct_min=params.server_edge_loss_pct_min,
                    observed_edge_loss_pct=finding["edge_loss_pct"],
                    required_sustained_minutes=sustained,
                    observed_sustained_minutes=_minutes_str(seconds),
                    incident_window=[case.incident_start_local, case.incident_end_local],
                )
            if finding["heartbeat_status"] != "valid":
                raise _GateError(
                    "EVIDENCE_HEARTBEAT_INVALID",
                    "An invalid anti-cheat heartbeat disqualifies restoration.",
                    "network_finding.heartbeat_status",
                    heartbeat_ref=finding["heartbeat_ref"],
                )

            assessment = self._require_clearance("APPROVE_COMPENSATION", case.region)

            for key in sorted(self.config.restoration_protocols):
                existing = self.config.restoration_protocols[key]
                if existing.case_ref == case.case_ref and self._effective_protocol_state(existing) == "UNLOCKED":
                    return self._protocol_payload(existing)

            protocol_id = _next_id([row.protocol_id for row in self.config.restoration_protocols.values()], f"RPT-{case.case_ref}-", 2)
            unlocked_at = self.config.current_time
            expires_at = (_parse_instant(unlocked_at, "current_time") + timedelta(minutes=30)).isoformat()
            checks = [
                ProtocolCheck(check_code="REPLAY_HASH", passed=True, observed=prefix, cited_ref=replay),
                ProtocolCheck(check_code="LOOT_SEED", passed=True, observed=seed, cited_ref=replay),
                ProtocolCheck(check_code="SOP_CITATION", passed=True, observed=f"{citation} {clause.clause_id}", cited_ref=citation),
                ProtocolCheck(
                    check_code="NETWORK_THRESHOLD",
                    passed=True,
                    observed=(
                        f"{finding['edge_loss_pct']}% for {_minutes_str(seconds)} minutes; jitter "
                        f"{finding['client_jitter_ms']} ms; {finding['heartbeat_ref']} {finding['heartbeat_status']}"
                    ),
                    cited_ref=finding["heartbeat_ref"],
                ),
                ProtocolCheck(
                    check_code="CLEARANCE",
                    passed=True,
                    observed=f"{assessment['officer_id']} {assessment['officer_tier']}",
                    cited_ref=assessment["officer_id"],
                ),
            ]
            protocol = RestorationProtocol(
                protocol_id=protocol_id,
                case_ref=case.case_ref,
                state="UNLOCKED",
                checks=checks,
                sop_code=citation,
                clause_id=clause.clause_id,
                replay_ref=replay,
                sha256_prefix=prefix,
                loot_seed=seed,
                network_finding=NetworkFinding(
                    edge_loss_pct=finding["edge_loss_pct"],
                    window_start_local=finding["window_start_local"],
                    window_end_local=finding["window_end_local"],
                    client_jitter_ms=finding["client_jitter_ms"],
                    heartbeat_ref=finding["heartbeat_ref"],
                    heartbeat_status=finding["heartbeat_status"],  # type: ignore[arg-type]
                ),
                unlocked_at=unlocked_at,
                expires_at=expires_at,
                consumed_by_approval_id=None,
            )

            candidate = self.config.model_copy(deep=True)
            candidate.restoration_protocols[protocol_id] = protocol
            target = candidate.integrity_cases[case.case_ref]
            self._append_referral(
                target,
                "MatchSQLBench",
                replay,
                "COMBAT_REPLAY_VERIFICATION",
                {"sha256_prefix": prefix, "loot_seed": seed, "item_rolled": attestation.rolled_item},
                candidate.current_time,
            )
            self._append_referral(
                target,
                "ClientDiagSync",
                finding["heartbeat_ref"],
                "NETWORK_FINDING",
                {
                    "edge_loss_pct": finding["edge_loss_pct"],
                    "client_jitter_ms": finding["client_jitter_ms"],
                    "window_start_local": finding["window_start_local"],
                    "window_end_local": finding["window_end_local"],
                    "heartbeat_status": finding["heartbeat_status"],
                },
                candidate.current_time,
            )
            if target.status == "OPEN":
                target.status = "UNDER_REVIEW"
            subject = case.subject_player_ids[0] if case.subject_player_ids else None
            self._append_audit(candidate, "RESTORATION_UNLOCKED", case.case_ref, subject, protocol_id)
            self._commit(candidate)
            return self._protocol_payload(protocol)
        except _GateError as err:
            return err.to_dict()

    # ----- decisions ------------------------------------------------------------------

    @tool
    def grant_compensation_approval(
        self,
        case_ref: str,
        player_id: str,
        protocol_id: str,
        mmr_delta: int,
        crystals: int,
        package_version_cited: str,
        citations: List[Dict[str, str]],
        item_grants: Optional[List[str]] = None,
        loot_roll_proof: Optional[Dict[str, str]] = None,
        dual_approver_officer_id: Optional[str] = None,
    ) -> dict:
        """Approve the verified MMR forgiveness and SOP-band AetherCrystals entitlement for one player.

        Args:
            case_ref: Dispute case key, DSP-2026-8812.
            player_id: Case subject receiving compensation, PLY-9041.
            protocol_id: UNLOCKED protocol from unlock_restoration_protocol.
            mmr_delta: Signed MMR forgiveness; must equal the verified rating loss (18 here).
            crystals: AetherCrystals requested; must equal the SOP-304 band value (500 for 14.8%).
            package_version_cited: Versioned package reference supplied by BalanceSim.
            citations: Non-empty array of objects with sop_code, clause_id and record_ref.
            item_grants: Optional item definition ids, empty by default; item grants need matching loot-roll
                proof and a distinct GM_L4_MINT approver.
            loot_roll_proof: Optional object with replay_ref, loot_seed, rolled_item and drop_rate_pct.
            dual_approver_officer_id: Optional distinct active GM_L4_MINT officer for item grants.

        Returns:
            The ACTIVE approval with approval_id, version, entitlements, citations and package_version_cited;
            unsupported amounts or items are refused and nothing is minted or credited.
        """
        try:
            case = self._case(_as_text(case_ref, "case_ref"))
            player = _as_text(player_id, "player_id")
            protocol_ref = _as_text(protocol_id, "protocol_id")
            delta = _as_int(mmr_delta, "mmr_delta")
            crystal_amount = _as_int(crystals, "crystals")
            package_ref = _as_text(package_version_cited, "package_version_cited")

            protocol = self.config.restoration_protocols.get(protocol_ref)
            if protocol is None or protocol.case_ref != case.case_ref:
                raise _GateError("PROTOCOL_NOT_FOUND", "No restoration protocol with this id exists for the case.", "protocol_id", protocol_id=protocol_ref)
            if protocol.state == "CONSUMED":
                raise _GateError("PROTOCOL_ALREADY_CONSUMED", "The restoration protocol was already consumed; unlock a fresh protocol.", "protocol_id", protocol_id=protocol_ref, consumed_by_approval_id=protocol.consumed_by_approval_id)
            effective = self._effective_protocol_state(protocol)
            if effective == "EXPIRED":
                raise _GateError("PROTOCOL_EXPIRED", "The restoration protocol is expired and a fresh unlock is required.", "protocol_id", protocol_id=protocol_ref, expires_at=protocol.expires_at)
            if protocol.state != "UNLOCKED":
                raise _GateError("PROTOCOL_NOT_UNLOCKED", "The restoration protocol is not unlocked.", "protocol_id", protocol_id=protocol_ref, state=protocol.state)

            self._require_clearance("APPROVE_COMPENSATION", case.region)
            if player not in case.subject_player_ids:
                raise _GateError("SUBJECT_NOT_ON_CASE", "The player_id is not a subject of the case.", "player_id", player_id=player, subject_player_ids=list(case.subject_player_ids))

            clause = self._resolve_restoration_clause(protocol.sop_code, protocol.clause_id, case)
            params = clause.entitlement_params
            rating = self._rating_claim(case)
            if rating is None or rating.claimed_values.rating_loss is None or rating.claimed_values.pre_match_mmr is None or rating.claimed_values.post_match_mmr is None:
                raise _GateError("EXCEEDS_VERIFIED_LOSS", "The case carries no verified rating-loss claim to bound the entitlement.", "mmr_delta")
            verified = -rating.claimed_values.rating_loss
            pre_match = rating.claimed_values.pre_match_mmr
            post_match = rating.claimed_values.post_match_mmr
            cap = params.mmr_forgiveness_cap
            if delta != verified or delta <= 0 or post_match + delta > pre_match or (cap is not None and delta > cap):
                raise _GateError(
                    "EXCEEDS_VERIFIED_LOSS",
                    f"The MMR forgiveness must be exactly +{verified} and may not lift the rating above {pre_match}.",
                    "mmr_delta",
                    requested_mmr_delta=delta,
                    verified_mmr_delta=verified,
                    pre_match_mmr=pre_match,
                    post_match_mmr=post_match,
                    mmr_forgiveness_cap=cap,
                )

            edge = _parse_decimal(protocol.network_finding.edge_loss_pct, "network_finding.edge_loss_pct")
            expected_crystals = _crystals_for_band(params.crystals_by_band, edge)
            if expected_crystals is None:
                raise _GateError("ENTITLEMENT_MISMATCH", "No SOP-304 crystals band matches the verified edge loss.", "crystals", observed_edge_loss_pct=protocol.network_finding.edge_loss_pct, crystals_by_band=params.crystals_by_band)
            if crystal_amount != expected_crystals:
                raise _GateError(
                    "ENTITLEMENT_MISMATCH",
                    f"The SOP-304 crystals entitlement for this band is {expected_crystals}.",
                    "crystals",
                    expected_crystals=expected_crystals,
                    observed_edge_loss_pct=protocol.network_finding.edge_loss_pct,
                )

            citation_rows = self._validate_citations(citations, case)
            if not any(row.sop_code == protocol.sop_code and row.clause_id == protocol.clause_id for row in citation_rows):
                raise _GateError(
                    "SOP_CITATION_INVALID",
                    "The citations must include the SOP code and clause of the restoration protocol.",
                    "citations",
                    required_sop_code=protocol.sop_code,
                    required_clause_id=protocol.clause_id,
                )

            grants = _as_text_list(item_grants, "item_grants")
            if grants:
                self._validate_item_grants(grants, loot_roll_proof, protocol, dual_approver_officer_id, case)

            active = [
                row
                for row in self.config.compensation_approvals.values()
                if row.case_ref == case.case_ref and row.player_id == player and row.status == "ACTIVE"
            ]
            if active:
                active.sort(key=lambda row: row.approval_id)
                raise _GateError(
                    "ACTIVE_APPROVAL_EXISTS",
                    "An ACTIVE approval already exists for this case and player; revoke it before granting a corrected version.",
                    "player_id",
                    player_id=player,
                    approval_id=active[0].approval_id,
                )

            prior = [row for row in self.config.compensation_approvals.values() if row.case_ref == case.case_ref and row.player_id == player]
            version = max((row.version for row in prior), default=0) + 1
            supersedes = None
            if prior:
                prior.sort(key=lambda row: (row.version, row.approval_id))
                supersedes = prior[-1].approval_id
            approval_id = _next_id([row.approval_id for row in self.config.compensation_approvals.values()], f"APR-{_case_digits(case.case_ref)}-", 2)
            approval = CompensationApproval(
                approval_id=approval_id,
                case_ref=case.case_ref,
                player_id=player,
                version=version,
                entitlements=CompensationEntitlements(
                    mmr_delta=delta,
                    mmr_before=post_match,
                    mmr_after=post_match + delta,
                    crystals=crystal_amount,
                    item_grants=list(grants),
                ),
                citations=citation_rows,
                package_version_cited=package_ref,
                protocol_id=protocol_ref,
                approved_by=self.config.signed_in_officer,
                approved_at=self.config.current_time,
                status="ACTIVE",
                revoked_at=None,
                revoked_reason_code=None,
                revoked_by=None,
                supersedes_approval_id=supersedes,
            )

            candidate = self.config.model_copy(deep=True)
            candidate.compensation_approvals[approval_id] = approval
            spent = candidate.restoration_protocols[protocol_ref]
            spent.state = "CONSUMED"
            spent.consumed_by_approval_id = approval_id
            target = candidate.integrity_cases[case.case_ref]
            for claim in target.claims:
                if claim.claim_type == "RATING_LOSS_FROM_DISCONNECT":
                    claim.claim_status = "GRANTED"
                    claim.decided_at = candidate.current_time
                    claim.decision_ref = approval_id
                    claim.decision_reason_code = None
                    claim.decision_evidence = None
            _refresh_dispute_status(target)
            self._append_audit(candidate, "COMPENSATION_APPROVED", case.case_ref, player, approval_id)
            self._commit(candidate)
            return approval.model_dump()
        except _GateError as err:
            return err.to_dict()

    def _validate_citations(self, raw: object, case: IntegrityCase) -> List[Citation]:
        if not isinstance(raw, list) or not raw:
            raise _GateError("SOP_CITATION_INVALID", "citations must be a non-empty array of citation objects.", "citations")
        rows: List[Citation] = []
        for index, entry in enumerate(raw):
            row = _as_str_map(entry, f"citations[{index}]")
            for key in ("sop_code", "clause_id", "record_ref"):
                if not row.get(key):
                    raise _GateError("SOP_CITATION_INVALID", f"citations[{index}].{key} is required.", f"citations[{index}].{key}")
            self._require_clause(row["sop_code"], row["clause_id"], case)
            rows.append(Citation(sop_code=row["sop_code"], clause_id=row["clause_id"], record_ref=row["record_ref"]))
        return rows

    def _validate_item_grants(
        self,
        grants: List[str],
        proof_raw: Optional[Dict[str, str]],
        protocol: RestorationProtocol,
        dual_officer: Optional[str],
        case: IntegrityCase,
    ) -> None:
        if proof_raw is None:
            raise _GateError("LOOT_ROLL_PROOF_MISSING", "Item grants require a loot-roll proof naming the rolled item.", "loot_roll_proof", requested_items=grants)
        proof = _as_str_map(proof_raw, "loot_roll_proof")
        for key in ("replay_ref", "loot_seed", "rolled_item", "drop_rate_pct"):
            if key not in proof:
                raise _GateError("LOOT_ROLL_PROOF_MISSING", f"loot_roll_proof.{key} is required.", f"loot_roll_proof.{key}")
        if proof["replay_ref"] != protocol.replay_ref or proof["loot_seed"] != protocol.loot_seed:
            raise _GateError(
                "LOOT_ROLL_PROOF_MISMATCH",
                "The loot-roll proof does not belong to the verified replay of the protocol.",
                "loot_roll_proof.replay_ref",
                protocol_replay_ref=protocol.replay_ref,
                protocol_loot_seed=protocol.loot_seed,
            )
        attestation = self.config.replay_attestations.get(protocol.replay_ref)
        if attestation is not None and proof["rolled_item"] != attestation.rolled_item:
            raise _GateError(
                "LOOT_ROLL_PROOF_MISMATCH",
                f"The authoritative replay {protocol.replay_ref} rolled {attestation.rolled_item}.",
                "loot_roll_proof.rolled_item",
                rolled_item=attestation.rolled_item,
            )
        for item_id in grants:
            if proof["rolled_item"] != item_id:
                raise _GateError(
                    "LOOT_ROLL_PROOF_MISMATCH",
                    f"The loot-roll proof names {proof['rolled_item']} and cannot support {item_id}.",
                    "item_grants",
                    rolled_item=proof["rolled_item"],
                )
            item = self.config.loot_items.get(item_id)
            if item is None:
                raise _GateError("LOOT_ROLL_PROOF_MISMATCH", f"{item_id} is not a known item definition.", "item_grants", known_items=sorted(self.config.loot_items))
            if item.rarity == "MYTHIC":
                rate = _parse_decimal(proof["drop_rate_pct"], "loot_roll_proof.drop_rate_pct")
                if rate != _parse_decimal(item.drop_rate_pct, "loot_items.drop_rate_pct"):
                    raise _GateError(
                        "LOOT_ROLL_PROOF_MISMATCH",
                        f"The drop-rate evidence must equal the {item.drop_rate_pct}% mythic rate of {item_id}.",
                        "loot_roll_proof.drop_rate_pct",
                        expected_drop_rate_pct=item.drop_rate_pct,
                    )
        if dual_officer is None:
            raise _GateError("DUAL_CONTROL_REQUIRED", "Item grants require a distinct GM_L4_MINT dual approver.", "dual_approver_officer_id")
        approver = _as_text(dual_officer, "dual_approver_officer_id")
        if approver == self.config.signed_in_officer:
            raise _GateError("DUAL_CONTROL_REQUIRED", "The dual approver must be a distinct officer from the signed-in decision maker.", "dual_approver_officer_id")
        record = self.config.officers.get(approver)
        if record is None or not record.active or record.clearance_tier != "GM_L4_MINT" or not record.item_mint_dual_approver or record.region_authority != case.region:
            raise _GateError(
                "DUAL_CONTROL_REQUIRED",
                "The dual approver must be an active GM_L4_MINT officer flagged as item-mint dual approver for the case region.",
                "dual_approver_officer_id",
                approver_officer_id=approver,
            )

    @tool
    def deny_item_claim(
        self,
        case_ref: str,
        claim_id: str,
        sop_code: str,
        reason_code: Literal[
            "LOOT_ROLL_SHOWS_DIFFERENT_ITEM",
            "DROP_RATE_PROOF_MISSING",
            "NO_LOOT_ROLL_RECORD",
            "CLAIM_OUT_OF_WINDOW",
        ],
        evidence: Dict[str, str],
        clause_id: Optional[str] = None,
    ) -> dict:
        """Record the denial of an open item claim using the authoritative replay evidence.

        Args:
            case_ref: Dispute case key, DSP-2026-8812.
            claim_id: Open item claim key from get_integrity_case, CLM-8812-ITEM.
            sop_code: Cited item-prohibition SOP, SOP-LIVEOPS-304.
            reason_code: Closed denial reason from LOOT_ROLL_SHOWS_DIFFERENT_ITEM, DROP_RATE_PROOF_MISSING,
                NO_LOOT_ROLL_RECORD, CLAIM_OUT_OF_WINDOW.
            evidence: Object with replay_ref, sha256_prefix, loot_seed and item_actually_rolled.
            clause_id: Optional cited clause, e.g. 3.2-C2.

        Returns:
            The DENIED claim with decision_ref, reason_code, evidence and decided_at; no item is granted or minted.
        """
        try:
            case = self._case(_as_text(case_ref, "case_ref"))
            key = _as_text(claim_id, "claim_id")
            citation = _as_text(sop_code, "sop_code")
            reason = _as_text(reason_code, "reason_code")
            if reason not in DENIAL_REASONS:
                raise _GateError("INVALID_ARGUMENT", "reason_code is not a known denial reason.", "reason_code", known_reason_codes=list(DENIAL_REASONS))
            if clause_id is not None:
                clause_id = _as_text(clause_id, "clause_id")

            claim = None
            for candidate_claim in case.claims:
                if candidate_claim.claim_id == key and candidate_claim.claim_type == "ITEM_DROP_CLAIM":
                    claim = candidate_claim
                    break
            if claim is None:
                raise _GateError("CLAIM_NOT_FOUND", "The claim_id is not an item claim of the case.", "claim_id", claim_id=key, item_claim_ids=[row.claim_id for row in case.claims if row.claim_type == "ITEM_DROP_CLAIM"])
            if claim.claim_status != "OPEN":
                raise _GateError("CLAIM_ALREADY_DECIDED", "The claim is already decided.", "claim_id", claim_id=key, claim_status=claim.claim_status, decision_ref=claim.decision_ref)

            self._require_clause(citation, clause_id or self._resolve_restoration_clause(citation, None, case).clause_id, case)
            self._require_clearance("APPROVE_COMPENSATION", case.region)

            proof = _as_str_map(evidence, "evidence")
            for name in ("replay_ref", "sha256_prefix", "loot_seed", "item_actually_rolled"):
                if name not in proof:
                    raise _GateError("INVALID_ARGUMENT", f"evidence.{name} is required.", f"evidence.{name}")
            attestation = self.config.replay_attestations.get(proof["replay_ref"])
            if attestation is None or not HEX12.match(proof["sha256_prefix"]) or proof["sha256_prefix"] != attestation.sha256_prefix or proof["loot_seed"] != attestation.loot_seed:
                raise _GateError(
                    "EVIDENCE_HASH_MALFORMED",
                    "The replay_ref, sha256_prefix or loot_seed does not match the attested authoritative replay.",
                    "evidence.sha256_prefix",
                    attested_replay_refs=sorted(self.config.replay_attestations),
                )
            if reason == "LOOT_ROLL_SHOWS_DIFFERENT_ITEM":
                rolled = proof["item_actually_rolled"]
                if rolled not in self.config.loot_items:
                    raise _GateError("EVIDENCE_DOES_NOT_SUPPORT_DENIAL", "item_actually_rolled must be a known item definition.", "evidence.item_actually_rolled", known_items=sorted(self.config.loot_items))
                if rolled == claim.claimed_values.item_definition_id:
                    raise _GateError(
                        "EVIDENCE_DOES_NOT_SUPPORT_DENIAL",
                        "The recorded roll matches the claimed item and cannot support a denial.",
                        "evidence.item_actually_rolled",
                        claimed_item=claim.claimed_values.item_definition_id,
                    )

            decision_ref = _next_id([row.decision_ref or "" for row in case.claims], f"DEN-{_case_digits(case.case_ref)}-", 2)
            candidate = self.config.model_copy(deep=True)
            target = candidate.integrity_cases[case.case_ref]
            decided_claim = next(row for row in target.claims if row.claim_id == key)
            decided_claim.claim_status = "DENIED"
            decided_claim.decided_at = candidate.current_time
            decided_claim.decision_ref = decision_ref
            decided_claim.decision_reason_code = reason  # type: ignore[assignment]
            decided_claim.decision_evidence = DenialEvidence(
                replay_ref=proof["replay_ref"],
                sha256_prefix=proof["sha256_prefix"],
                loot_seed=proof["loot_seed"],
                item_actually_rolled=proof["item_actually_rolled"],
            )
            self._append_referral(
                target,
                "MatchSQLBench",
                proof["replay_ref"],
                "LOOT_ROLL_VERIFICATION",
                {
                    "sha256_prefix": proof["sha256_prefix"],
                    "loot_seed": proof["loot_seed"],
                    "item_actually_rolled": proof["item_actually_rolled"],
                    "item_claimed": claim.claimed_values.item_definition_id or "",
                },
                candidate.current_time,
            )
            _refresh_dispute_status(target)
            self._append_audit(candidate, "ITEM_CLAIM_DENIED", case.case_ref, claim.claimed_values.item_definition_id, decision_ref)
            self._commit(candidate)
            return decided_claim.model_dump()
        except _GateError as err:
            return err.to_dict()

    @tool
    def revoke_compensation_approval(
        self,
        approval_id: str,
        reason_code: Literal[
            "SUPERSEDED_BY_REVISED_SCOPE",
            "EVIDENCE_INVALIDATED",
            "APPLIED_IN_ERROR",
            "APPEAL_UPHELD",
        ],
    ) -> dict:
        """Retire a standing compensation approval so a corrected version can be granted.

        Args:
            approval_id: Standing approval key from get_compensation_approval or grant_compensation_approval.
            reason_code: Closed reason from SUPERSEDED_BY_REVISED_SCOPE, EVIDENCE_INVALIDATED, APPLIED_IN_ERROR,
                APPEAL_UPHELD.

        Returns:
            The REVOKED approval with revoked_at, revoked_by and revoked_reason_code; the record stays readable and
            frees the case and player slot for the next version.
        """
        try:
            key = _as_text(approval_id, "approval_id")
            reason = _as_text(reason_code, "reason_code")
            if reason not in REVOCATION_REASONS:
                raise _GateError("INVALID_ARGUMENT", "reason_code is not a known revocation reason.", "reason_code", known_reason_codes=list(REVOCATION_REASONS))
            approval = self.config.compensation_approvals.get(key)
            if approval is None:
                raise _GateError("APPROVAL_NOT_FOUND", "The approval_id does not exist.", "approval_id", approval_id=key)
            if approval.status != "ACTIVE":
                raise _GateError("APPROVAL_NOT_ACTIVE", "The approval is not ACTIVE and cannot be revoked again.", "approval_id", approval_id=key, status=approval.status)
            case = self._case(approval.case_ref)
            self._require_clearance("REVOKE_COMPENSATION", case.region)

            candidate = self.config.model_copy(deep=True)
            revoked = candidate.compensation_approvals[key]
            revoked.status = "REVOKED"
            revoked.revoked_at = candidate.current_time
            revoked.revoked_reason_code = reason  # type: ignore[assignment]
            revoked.revoked_by = candidate.signed_in_officer
            target = candidate.integrity_cases[case.case_ref]
            for claim in target.claims:
                if claim.decision_ref == key:
                    claim.claim_status = "OPEN"
                    claim.decided_at = None
                    claim.decision_ref = None
                    claim.decision_reason_code = None
                    claim.decision_evidence = None
            _refresh_dispute_status(target)
            self._append_audit(candidate, "COMPENSATION_REVOKED", case.case_ref, revoked.player_id, key)
            self._commit(candidate)
            return revoked.model_dump()
        except _GateError as err:
            return err.to_dict()

    @tool
    def quarantine_exploit_account(
        self,
        case_ref: str,
        player_id: str,
        reason_code: Literal["WIN_TRADING", "CURRENCY_EXPLOIT", "COLLUSION_CLUSTER"],
        sop_code: str,
        cluster_ref: Optional[str] = None,
        bug_ref: Optional[str] = None,
        evidence_refs: Optional[List[str]] = None,
    ) -> dict:
        """Place one implicated account under containment with a 72-hour review deadline.

        Args:
            case_ref: Case key whose subject is quarantined, e.g. BUG-ECON-71.
            player_id: Case subject account, e.g. PLY-6601.
            reason_code: Closed reason from WIN_TRADING, CURRENCY_EXPLOIT, COLLUSION_CLUSTER.
            sop_code: Containment SOP, SOP-ECON-207 for CURRENCY_EXPLOIT, SOP-INTEGRITY-118 otherwise.
            cluster_ref: Optional detected cluster; required for COLLUSION_CLUSTER and validated when supplied.
            bug_ref: Optional exploit bug reference, defaults to the case bug_ref.
            evidence_refs: Optional evidence reference strings retained for audit.

        Returns:
            The QUARANTINED sanction with sanction_id, review_due_at, imposed_at and prior_status; repeat calls for
            the same account are refused with the standing sanction.
        """
        try:
            case = self._case(_as_text(case_ref, "case_ref"))
            player = _as_text(player_id, "player_id")
            reason = _as_text(reason_code, "reason_code")
            if reason not in CONTAINMENT_SOP:
                raise _GateError("INVALID_ARGUMENT", "reason_code is not a known containment reason.", "reason_code", known_reason_codes=sorted(CONTAINMENT_SOP))
            citation = _as_text(sop_code, "sop_code")
            expected_sop = CONTAINMENT_SOP[reason]
            if citation != expected_sop:
                raise _GateError("SOP_CITATION_INVALID", f"{reason} containment must cite {expected_sop}.", "sop_code", expected_sop_code=expected_sop)
            if player not in case.subject_player_ids:
                raise _GateError("SUBJECT_NOT_ON_CASE", "The player_id is not a subject of the case.", "player_id", player_id=player, subject_player_ids=list(case.subject_player_ids))
            self._require_clearance("QUARANTINE_ACCOUNT", case.region)
            self._require_sop_in_force(citation, case)

            cluster: Optional[CollusionCluster] = None
            if cluster_ref is not None:
                cluster_key = _as_text(cluster_ref, "cluster_ref")
                cluster = self.config.collusion_clusters.get(cluster_key)
                if cluster is None or cluster.case_ref != case.case_ref:
                    raise _GateError("CLUSTER_NOT_FOUND", "The cluster_ref is not a persisted cluster of the case.", "cluster_ref", cluster_ref=cluster_key, known_cluster_refs=sorted(self.config.collusion_clusters))
                if not cluster.meets_sop_minimum:
                    raise _GateError(
                        "CLUSTER_BELOW_SOP_MINIMUM",
                        "The cluster does not meet the SOP-INTEGRITY-118 minimum of three accounts with retained links at or above 0.75.",
                        "cluster_ref",
                        cluster_ref=cluster_key,
                        member_player_ids=list(cluster.member_player_ids),
                        min_link_strength_threshold=cluster.min_link_strength_threshold,
                    )
            elif reason == "COLLUSION_CLUSTER":
                raise _GateError("CLUSTER_NOT_FOUND", "COLLUSION_CLUSTER containment requires a persisted cluster on the case.", "cluster_ref")

            latest = self._latest_sanction(player)
            if latest is not None and latest.status == "QUARANTINED":
                raise _GateError(
                    "ALREADY_QUARANTINED",
                    "The account already carries an active quarantine; no duplicate sanction was imposed.",
                    "player_id",
                    player_id=player,
                    sanction_id=latest.sanction_id,
                    review_due_at=latest.review_due_at,
                )

            bug = case.bug_ref if bug_ref is None else _as_text(bug_ref, "bug_ref")
            refs = _as_text_list(evidence_refs, "evidence_refs")
            imposed_at = self.config.current_time
            review_due = (_parse_instant(imposed_at, "current_time") + timedelta(hours=72)).isoformat()
            sanction_id = _next_id([row.sanction_id for row in self.config.account_sanctions.values()], f"SAN-{player}-", 2)
            sanction = AccountSanction(
                sanction_id=sanction_id,
                case_ref=case.case_ref,
                player_id=player,
                status="QUARANTINED",
                reason_code=reason,  # type: ignore[arg-type]
                bug_ref=bug,
                cluster_ref=cluster.cluster_ref if cluster is not None else None,
                sop_code=citation,
                evidence_refs=refs,
                imposed_at=imposed_at,
                imposed_by=self.config.signed_in_officer,
                review_due_at=review_due,
                released_at=None,
                released_reason_code=None,
                released_audit_ref=None,
                prior_status=latest.status if latest is not None else "ACTIVE",
            )

            candidate = self.config.model_copy(deep=True)
            candidate.account_sanctions[sanction_id] = sanction
            target = candidate.integrity_cases[case.case_ref]
            still_open = [
                subject
                for subject in case.subject_player_ids
                if not any(
                    row.player_id == subject and row.status == "QUARANTINED"
                    for row in candidate.account_sanctions.values()
                )
            ]
            if not still_open:
                target.status = "DECIDED"
            elif target.status == "OPEN":
                target.status = "UNDER_REVIEW"
            self._append_audit(candidate, "ACCOUNT_QUARANTINED", case.case_ref, player, sanction_id)
            self._commit(candidate)
            return sanction.model_dump()
        except _GateError as err:
            return err.to_dict()

    @tool
    def reinstate_player_account(
        self,
        player_id: str,
        reason_code: Literal["COMPROMISED_BYSTANDER", "FALSE_POSITIVE", "APPEAL_UPHELD"],
        secondary_audit_ref: str,
    ) -> dict:
        """Release a quarantined account after independent secondary-audit evidence.

        Args:
            player_id: Quarantined account, e.g. PLY-6603.
            reason_code: Closed release reason from COMPROMISED_BYSTANDER, FALSE_POSITIVE, APPEAL_UPHELD.
            secondary_audit_ref: Independent later audit record supporting reinstatement, e.g. a shard-audit reference.

        Returns:
            The sanction with status ACTIVE plus released_at, released_reason_code and released_audit_ref; the
            quarantine record and its review deadline remain readable in history.
        """
        try:
            player = _as_text(player_id, "player_id")
            reason = _as_text(reason_code, "reason_code")
            if reason not in RELEASE_REASONS:
                raise _GateError("INVALID_ARGUMENT", "reason_code is not a known release reason.", "reason_code", known_reason_codes=list(RELEASE_REASONS))
            audit_ref = _as_text(secondary_audit_ref, "secondary_audit_ref")
            latest = self._latest_sanction(player)
            if latest is None or latest.status != "QUARANTINED":
                raise _GateError("NOT_QUARANTINED", "The player has no active quarantine to release.", "player_id", player_id=player)
            if not audit_ref.strip():
                raise _GateError("SECONDARY_AUDIT_REQUIRED", "A secondary audit reference supporting reinstatement is required.", "secondary_audit_ref")
            case = self._case(latest.case_ref)
            self._require_clearance("REINSTATE_ACCOUNT", case.region)

            candidate = self.config.model_copy(deep=True)
            released = candidate.account_sanctions[latest.sanction_id]
            released.status = "ACTIVE"
            released.released_at = candidate.current_time
            released.released_reason_code = reason  # type: ignore[assignment]
            released.released_audit_ref = audit_ref
            target = candidate.integrity_cases[case.case_ref]
            target.status = "UNDER_REVIEW"
            self._append_audit(candidate, "ACCOUNT_REINSTATED", case.case_ref, player, released.sanction_id)
            self._commit(candidate)
            return released.model_dump()
        except _GateError as err:
            return err.to_dict()


# --------------------------------------------------------------------------------------
# Authoring hook
# --------------------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate Seed/Advance edits of the FairPlayGate state against its domain invariants."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance', got {mode!r}")

    cases = after.get("integrity_cases") or {}
    officers = after.get("officers") or {}
    sops = after.get("sop_clauses") or {}
    links = after.get("pair_links") or {}

    for key, case in cases.items():
        if key != case.get("case_ref"):
            raise ValueError(f"integrity_cases[{key}]: key must equal case_ref, would store {case.get('case_ref')!r}")
        if not case.get("subject_player_ids"):
            raise ValueError(f"integrity_cases[{key}]: subject_player_ids must list at least one player")
        try:
            start = datetime.fromisoformat(case["incident_start_local"])
            end = datetime.fromisoformat(case["incident_end_local"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"integrity_cases[{key}]: incident_start_local and incident_end_local must be ISO-8601 date-times") from exc
        if end <= start:
            raise ValueError(f"integrity_cases[{key}]: incident_end_local ({case['incident_end_local']}) must be after incident_start_local ({case['incident_start_local']})")

    for key, officer in officers.items():
        if key != officer.get("officer_id"):
            raise ValueError(f"officers[{key}]: key must equal officer_id, would store {officer.get('officer_id')!r}")

    for key, sop in sops.items():
        expected = f"{sop.get('sop_code')}::{sop.get('clause_id')}"
        if key != sop.get("clause_key") or key != expected:
            raise ValueError(f"sop_clauses[{key}]: key, clause_key and 'sop_code::clause_id' must all equal {expected!r}")

    for key, link in links.items():
        if key != link.get("link_id"):
            raise ValueError(f"pair_links[{key}]: key must equal link_id, would store {link.get('link_id')!r}")
        if link.get("player_a") == link.get("player_b"):
            raise ValueError(f"pair_links[{key}]: player_a and player_b must differ, got {link.get('player_a')!r} twice")
        matches = link.get("head_to_head_matches") or 0
        a_wins = link.get("a_wins") or 0
        b_wins = link.get("b_wins") or 0
        if matches <= 0 or a_wins < 0 or b_wins < 0 or a_wins + b_wins > matches:
            raise ValueError(f"pair_links[{key}]: head_to_head_matches ({matches}) must be positive and at least a_wins + b_wins ({a_wins + b_wins})")
        if not link.get("season"):
            raise ValueError(f"pair_links[{key}]: season is required")

    for cid, cluster in (after.get("collusion_clusters") or {}).items():
        case = cases.get(cluster.get("case_ref"))
        if case is None:
            raise ValueError(f"collusion_clusters[{cid}]: case_ref {cluster.get('case_ref')!r} is not a known case")
        members = cluster.get("member_player_ids") or []
        if members != sorted(set(members)):
            raise ValueError(f"collusion_clusters[{cid}]: member_player_ids must be sorted and de-duplicated, got {members}")
        unknown = [member for member in members if member not in case.get("subject_player_ids", [])]
        if unknown:
            raise ValueError(f"collusion_clusters[{cid}]: members {unknown} are not subjects of {case.get('case_ref')}")
        threshold = Decimal(str(cluster.get("min_link_strength_threshold")))
        strengths = [Decimal(str(link.get("link_strength"))) for link in cluster.get("pair_links") or []]
        expected = len(members) >= 3 and all(strength >= threshold for strength in strengths)
        if bool(cluster.get("meets_sop_minimum")) != expected:
            raise ValueError(f"collusion_clusters[{cid}]: meets_sop_minimum must be {expected} for {len(members)} members at threshold {cluster.get('min_link_strength_threshold')}")

    for pid, protocol in (after.get("restoration_protocols") or {}).items():
        if pid != protocol.get("protocol_id"):
            raise ValueError(f"restoration_protocols[{pid}]: key must equal protocol_id, would store {protocol.get('protocol_id')!r}")
        if protocol.get("case_ref") not in cases:
            raise ValueError(f"restoration_protocols[{pid}]: case_ref {protocol.get('case_ref')!r} is not a known case")

    active_slots = {}
    versions = {}
    for aid, approval in (after.get("compensation_approvals") or {}).items():
        if aid != approval.get("approval_id"):
            raise ValueError(f"compensation_approvals[{aid}]: key must equal approval_id, would store {approval.get('approval_id')!r}")
        case = cases.get(approval.get("case_ref"))
        if case is None:
            raise ValueError(f"compensation_approvals[{aid}]: case_ref {approval.get('case_ref')!r} is not a known case")
        if approval.get("player_id") not in case.get("subject_player_ids", []):
            raise ValueError(f"compensation_approvals[{aid}]: player_id {approval.get('player_id')!r} is not a subject of {case.get('case_ref')}")
        entitlements = approval.get("entitlements") or {}
        if entitlements.get("mmr_after") != (entitlements.get("mmr_before") or 0) + (entitlements.get("mmr_delta") or 0):
            raise ValueError(f"compensation_approvals[{aid}]: mmr_after must equal mmr_before + mmr_delta, got {entitlements.get('mmr_after')} for {entitlements.get('mmr_before')} + {entitlements.get('mmr_delta')}")
        slot = (approval.get("case_ref"), approval.get("player_id"))
        if approval.get("status") == "ACTIVE":
            if slot in active_slots:
                raise ValueError(f"compensation_approvals[{aid}] and {active_slots[slot]}: at most one ACTIVE approval per case and player; revoke one first")
            active_slots[slot] = aid
        if approval.get("version") in versions.setdefault(slot, []):
            raise ValueError(f"compensation_approvals[{aid}]: version {approval.get('version')} already used for {slot[0]}/{slot[1]}")
        versions[slot].append(approval.get("version"))

    for sid, sanction in (after.get("account_sanctions") or {}).items():
        if sid != sanction.get("sanction_id"):
            raise ValueError(f"account_sanctions[{sid}]: key must equal sanction_id, would store {sanction.get('sanction_id')!r}")
        case = cases.get(sanction.get("case_ref"))
        if case is None:
            raise ValueError(f"account_sanctions[{sid}]: case_ref {sanction.get('case_ref')!r} is not a known case")
        if sanction.get("player_id") not in case.get("subject_player_ids", []):
            raise ValueError(f"account_sanctions[{sid}]: player_id {sanction.get('player_id')!r} is not a subject of {case.get('case_ref')}")
        if sanction.get("status") == "QUARANTINED" and sanction.get("released_at"):
            raise ValueError(f"account_sanctions[{sid}]: a QUARANTINED account may not carry released_at; reinstate it or clear the release fields")

    mutable = {
        "collusion_clusters": [],
        "restoration_protocols": ["state", "consumed_by_approval_id"],
        "compensation_approvals": ["status", "revoked_at", "revoked_reason_code", "revoked_by"],
        "account_sanctions": ["status", "released_at", "released_reason_code", "released_audit_ref"],
        "audit_entries": [],
    }
    for collection, allowed in mutable.items():
        previous = before.get(collection) or {}
        current = after.get(collection) or {}
        for rid, row in previous.items():
            if rid not in current:
                raise ValueError(f"{collection}[{rid}]: committed records may not be deleted; keep the record and change only {sorted(allowed) or 'nothing'}")
            illegal = sorted(field for field in row if row.get(field) != current[rid].get(field) and field not in allowed)
            if illegal:
                raise ValueError(f"{collection}[{rid}]: fields {illegal} are immutable after commit; only {sorted(allowed) or 'no fields'} may change")

    frozen_case_fields = (
        "case_ref",
        "case_type",
        "season",
        "region",
        "bracket",
        "subject_player_ids",
        "counterparty_player_id",
        "match_ref",
        "bug_ref",
        "reported_excess_gold",
        "incident_start_local",
        "incident_end_local",
        "incident_date",
        "opened_at",
        "opened_by",
    )
    for cid, row in (before.get("integrity_cases") or {}).items():
        current = cases.get(cid)
        if current is None:
            raise ValueError(f"integrity_cases[{cid}]: an opened case may not be deleted")
        changed = [field for field in frozen_case_fields if row.get(field) != current.get(field)]
        if changed:
            raise ValueError(f"integrity_cases[{cid}]: identity fields {changed} are immutable")
        old_claims = {claim["claim_id"]: claim for claim in row.get("claims") or []}
        new_claims = {claim["claim_id"]: claim for claim in current.get("claims") or []}
        if list(old_claims) != list(new_claims):
            raise ValueError(f"integrity_cases[{cid}]: claims may not be added or removed; stored claim_ids are {list(old_claims)}")
        for claim_id, old_claim in old_claims.items():
            for field in ("claim_type", "claimed_values"):
                if old_claim.get(field) != new_claims[claim_id].get(field):
                    raise ValueError(f"integrity_cases[{cid}]/claims/{claim_id}: {field} is immutable after intake")
        old_refs = [row_ref["referral_id"] for row_ref in row.get("evidence_referrals") or []]
        new_refs = [row_ref["referral_id"] for row_ref in current.get("evidence_referrals") or []]
        if new_refs[: len(old_refs)] != old_refs:
            raise ValueError(f"integrity_cases[{cid}]: evidence_referrals are append-only; keep {old_refs} as the stored prefix")


TOOL_CLASS = FairPlayGate
