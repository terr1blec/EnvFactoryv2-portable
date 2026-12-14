"""PrivilegeGate - IP and litigation privilege counsel console for matter MON-2026-0824.

Owns the proprietary-process catalog, the immutable draft exposure audit, the local counsel
roster, the SOP-DEQ-FILING-2026 filing gate, time-bounded disclosure clearances and
litigation holds. It never edits the draft exhibit and never files a notice.
"""

import re
from bisect import bisect_left
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

import hashlib

from pydantic import BaseModel, Field

from src.utils.decorator import tool

MATTER_ID = "MON-2026-0824"
GATE_ID = "SOP-DEQ-FILING-2026"
COUNSEL_ID = "CNSL-ENV-19"
OWNER = "Willamette Basin Water Authority & Environmental Compliance Counsel"
DRAFT_DOCUMENT_REF = "/monitoring/2026-08-24/BASIN-OR-04/drafts/deq_notice_v1.md"
LIVE_CITATION = "SUPP-2026-OR-04 \u00a75.1"
SUPERSEDED_CITATION = "DEC-2024-OR-11 \u00a74.2"

PROTECTION_BASES = (
    "patent",
    "trade_secret",
    "privileged_communication",
    "attorney_work_product",
)
COUNSEL_ACTIONS = (
    "audit",
    "unlock",
    "grant_clearance",
    "revoke_clearance",
    "litigation_hold",
    "release_hold",
)
REVOCATION_REASONS = (
    "evidence_stale",
    "overbroad_scope",
    "hold_placed",
    "counsel_direction",
)
GRANT_RECIPIENTS = ("DEQ_FILING_CHANNEL", "UTILITY_DIRECTOR_NOTICE")
ALLOWED_USE = {
    "DEQ_FILING_CHANNEL": "regulatory_filing",
    "UTILITY_DIRECTOR_NOTICE": "utility_notification",
}
GATE_VALID_HOURS = 72


def _normalise_citation(text: str) -> Optional[str]:
    """Return the canonical 'DOC \u00a7sec' spelling for a caller-supplied citation, or None."""
    if not isinstance(text, str):
        return None
    value = text.strip()
    if not value:
        return None
    value = re.sub(r"\s+", " ", value)
    value = re.sub(r"(?i)\bsection\b", "\u00a7", value)
    value = value.replace("\u00a7", " \u00a7 ")
    value = re.sub(r"\s+", " ", value).strip()
    value = re.sub(r"\u00a7\s*", "\u00a7", value)
    return value or None


# --------------------------------------------------------------------------- schema


class ProprietaryAsset(BaseModel):
    asset_id: str = Field(description="Primary asset key, for example PAT-US-2025-88412.")
    protection_basis: Literal[
        "patent", "trade_secret", "privileged_communication", "attorney_work_product"
    ] = Field(description="Closed protection basis for the asset.")
    title: str = Field(description="Human-readable catalog title.")
    owner: str = Field(description="Rights holder.")
    process_family: str = Field(description="Process family label.")
    patent_number: Optional[str] = Field(default=None, description="Simulator-local patent reference.")
    patent_title: Optional[str] = Field(default=None, description="Simulator-local patent title.")
    patent_date: Optional[str] = Field(default=None, description="Simulator-local patent date (YYYY-MM-DD).")
    patent_abstract: Optional[str] = Field(default=None, description="Stored abstract for patent-shaped entries.")
    patent_type: Optional[str] = Field(default=None, description="Simulator-local patent type.")
    assignee_organization: Optional[str] = Field(default=None, description="Simulator-local assignee.")
    cpc_subclass: Optional[str] = Field(default=None, description="Simulator-local CPC subclass.")
    secrecy_measures: List[str] = Field(default_factory=list, description="Recorded reasonable secrecy measures.")
    jurisdiction: Literal["OR", "US"] = Field(default="US", description="Jurisdiction of the asset.")
    related_matter: str = Field(default=MATTER_ID, description="Matter binding.")
    status: Literal["active", "expired", "released_to_public"] = Field(default="active")
    content_signatures: List[str] = Field(
        default_factory=list,
        description="Signature strings whose case-insensitive presence in a document reveals the asset.",
    )


class ExposureFinding(BaseModel):
    asset_id: str = Field(description="Catalog asset revealed by the match.")
    document_ref: str = Field(description="Matter document path that was scanned.")
    match_kind: Literal["identifier", "content_signature"] = Field(description="Kind of match.")
    matched_text: str = Field(description="Exact matched text as it appears in the document.")
    line: int = Field(description="1-based line number of the match.")
    char_offset: int = Field(description="0-based character offset from the document start.")
    severity: Literal["blocking", "advisory"] = Field(default="blocking", description="Finding severity.")


class ExposureAudit(BaseModel):
    audit_id: str = Field(description="Monotonic audit identifier.")
    audit_seq: int = Field(default=0, description="Internal allocation order of the audit.")
    matter_id: str = Field(default=MATTER_ID, description="Matter binding.")
    document_ref: str = Field(description="Document path whose supplied text was scanned.")
    document_fingerprint: str = Field(description="sha256 fingerprint of the exact scanned text.")
    scanned_chars: int = Field(description="Characters in the scanned text.")
    assets_checked: List[str] = Field(default_factory=list, description="Catalog assets included in the scan.")
    exposure_count: int = Field(description="Number of blocking findings.")
    findings: List[ExposureFinding] = Field(default_factory=list, description="Recorded exposures.")
    verdict: Literal["clean", "exposures_found"] = Field(description="Audit verdict.")
    scan_scope_complete: bool = Field(description="True only when every matter asset was checked.")
    created_at: str = Field(description="Clock instant of the audit in local offset form.")


class CounselClearance(BaseModel):
    counsel_id: str = Field(description="Counsel roster key.")
    display_name: str = Field(description="Counsel display name.")
    role: str = Field(description="Role label.")
    admissions: List[str] = Field(default_factory=list, description="Bar admission labels.")
    matter_scope: str = Field(default=MATTER_ID, description="Matter the counsel is authorized for.")
    authorised_actions: List[str] = Field(default_factory=list, description="Authorized privilege actions.")
    valid_from: str = Field(description="Start of counsel eligibility.")
    valid_until: str = Field(description="End of counsel eligibility.")
    status: Literal["active", "expired", "suspended"] = Field(description="Stored roster status.")


class DisclosureScope(BaseModel):
    document_refs: List[str] = Field(default_factory=list, description="Audited-clean documents in scope.")
    asset_ids: List[str] = Field(default_factory=list, description="Catalog assets in scope.")
    allowed_use: Literal["regulatory_filing", "utility_notification"] = Field(description="Derived use.")


class DisclosureClearance(BaseModel):
    clearance_id: str = Field(description="Monotonic clearance identifier.")
    clearance_seq: int = Field(default=0, description="Internal allocation order of the clearance.")
    matter_id: str = Field(default=MATTER_ID, description="Matter binding.")
    granted_to: Literal["DEQ_FILING_CHANNEL", "UTILITY_DIRECTOR_NOTICE"] = Field(description="Recipient.")
    scope: DisclosureScope = Field(description="Scope of the disclosure authorization.")
    basis_audit_id: str = Field(description="Clean audit supporting the clearance.")
    controlling_citation: str = Field(description="Live citation copied from gate evidence.")
    granted_at: str = Field(description="Clock instant when the clearance was granted.")
    expires_at: str = Field(description="Clock instant when the clearance expires.")
    status: Literal["active", "revoked", "expired"] = Field(description="Stored clearance status.")
    revoked_at: Optional[str] = Field(default=None, description="Instant of revocation.")
    revocation_reason_code: Optional[
        Literal["evidence_stale", "overbroad_scope", "hold_placed", "counsel_direction"]
    ] = Field(default=None, description="Closed revocation reason.")


class GateEvidence(BaseModel):
    audit_id: str = Field(description="Clean audit admitted as unlock evidence.")
    document_fingerprint: str = Field(description="Fingerprint of the audited document version.")
    controlling_citation: str = Field(description="Live filing basis.")
    counsel_id: str = Field(description="Counsel that unlocked the gate.")


class FilingGate(BaseModel):
    gate_id: str = Field(description="Fixed gate identifier.")
    matter_id: str = Field(default=MATTER_ID, description="Matter binding.")
    status: Literal["locked", "unlocked", "invalidated", "expired"] = Field(description="Stored gate status.")
    gate_version: int = Field(default=1, description="Monotonic gate version.")
    unlock_id: Optional[str] = Field(default=None, description="Identifier of the last unlock.")
    unlocked_at: Optional[str] = Field(default=None, description="Instant of the last successful unlock.")
    unlocked_by: Optional[str] = Field(default=None, description="Counsel that unlocked the gate.")
    evidence: Optional[GateEvidence] = Field(default=None, description="Retained unlock evidence.")
    valid_until: Optional[str] = Field(default=None, description="Instant the unlock expires.")
    invalidated_at: Optional[str] = Field(default=None, description="Instant of persistent invalidation.")
    invalidation_reason_code: Optional[
        Literal[
            "document_changed",
            "clearance_revoked",
            "clearance_expired",
            "hold_placed",
            "superseded_matter",
        ]
    ] = Field(default=None, description="Closed invalidation reason.")


class LitigationHold(BaseModel):
    hold_id: str = Field(description="Monotonic hold identifier.")
    hold_seq: int = Field(default=0, description="Internal allocation order of the hold.")
    matter_id: str = Field(default=MATTER_ID, description="Matter binding.")
    asset_ids: List[str] = Field(default_factory=list, description="Held catalog assets.")
    document_refs: List[str] = Field(default_factory=list, description="Held document paths.")
    custodians: List[str] = Field(default_factory=list, description="Custodians retained with the hold.")
    authority: str = Field(description="Authority supporting preservation.")
    issued_at: str = Field(description="Instant the hold was placed.")
    status: Literal["active", "released"] = Field(description="Stored hold status.")
    released_at: Optional[str] = Field(default=None, description="Instant of release.")
    release_reason: Optional[str] = Field(default=None, description="Reason retained for the release.")


class ControllingCitation(BaseModel):
    citation_id: str = Field(description="Canonical citation spelling.")
    document_id: str = Field(description="Source document identifier.")
    section: str = Field(description="Section designator.")
    effective_date: str = Field(description="Effective date of the cited section (YYYY-MM-DD).")
    status: Literal["live", "superseded"] = Field(description="Whether the section is live or displaced.")
    supersedes: Optional[str] = Field(default=None, description="Citation displaced by this entry.")
    matter_id: str = Field(default=MATTER_ID, description="Matter binding.")


def _default_assets() -> Dict[str, ProprietaryAsset]:
    patent = ProprietaryAsset(
        asset_id="PAT-US-2025-88412",
        protection_basis="patent",
        title="UV-TiO2 advanced oxidation catalyst and reactor",
        owner=OWNER,
        process_family="UV-TiO2_advanced_oxidation",
        patent_number="88412",
        patent_title="Photocatalytic oxidation reactor for trace organic contaminants",
        patent_date="2025-03-14",
        patent_abstract=(
            "Photocatalytic oxidation reactor using a UV-TiO2 catalyst for trace organic contaminants."
        ),
        patent_type="utility",
        assignee_organization="Willamette Basin Water Authority",
        cpc_subclass="C02F1/32",
        secrecy_measures=[
            "labeled Confidential - Patent and Trade Secret",
            "access limited to CNSL-ENV-19 and process engineers",
        ],
        jurisdiction="US",
        related_matter=MATTER_ID,
        status="active",
        content_signatures=["PAT-US-2025-88412", "3.2:1 Ti:O", "3.2 : 1 Ti:O", "3.2:1"],
    )
    secret = ProprietaryAsset(
        asset_id="TS-CAT-09",
        protection_basis="trade_secret",
        title="UV-TiO2 catalyst molar-ratio formulation",
        owner=OWNER,
        process_family="UV-TiO2_advanced_oxidation",
        secrecy_measures=[
            "labeled Confidential - Trade Secret",
            "restricted to the catalyst formulation binder held by CNSL-ENV-19",
        ],
        jurisdiction="US",
        related_matter=MATTER_ID,
        status="active",
        content_signatures=["TS-CAT-09", "UV-TiO2 catalyst molar ratio", "Ti:O molar ratio", "3.2:1"],
    )
    memo = ProprietaryAsset(
        asset_id="PRIV-MEMO-14",
        protection_basis="attorney_work_product",
        title="Privileged counsel litigation strategy note",
        owner=OWNER,
        process_family="litigation_privilege",
        secrecy_measures=[
            "labeled Privileged & Confidential - Attorney Work Product",
            "held only by CNSL-ENV-19 in the litigation file",
        ],
        jurisdiction="OR",
        related_matter=MATTER_ID,
        status="active",
        content_signatures=[
            "PRIV-MEMO-14",
            "privileged counsel strategy note",
            "attorney work product - do not produce",
        ],
    )
    return {patent.asset_id: patent, secret.asset_id: secret, memo.asset_id: memo}


def _default_counsel() -> Dict[str, CounselClearance]:
    record = CounselClearance(
        counsel_id=COUNSEL_ID,
        display_name="Environmental Privilege Counsel",
        role="IP & Litigation Privilege Counsel",
        admissions=["Oregon State Bar"],
        matter_scope=MATTER_ID,
        authorised_actions=list(COUNSEL_ACTIONS),
        valid_from="2026-01-01T00:00:00-08:00",
        valid_until="2027-01-01T00:00:00-08:00",
        status="active",
    )
    return {record.counsel_id: record}


def _default_citations() -> Dict[str, ControllingCitation]:
    live = ControllingCitation(
        citation_id=LIVE_CITATION,
        document_id="SUPP-2026-OR-04",
        section="5.1",
        effective_date="2026-07-01",
        status="live",
        supersedes=SUPERSEDED_CITATION,
        matter_id=MATTER_ID,
    )
    legacy = ControllingCitation(
        citation_id=SUPERSEDED_CITATION,
        document_id="DEC-2024-OR-11",
        section="4.2",
        effective_date="2024-11-01",
        status="superseded",
        supersedes=None,
        matter_id=MATTER_ID,
    )
    return {live.citation_id: live, legacy.citation_id: legacy}


def _default_gates() -> Dict[str, FilingGate]:
    gate = FilingGate(
        gate_id=GATE_ID,
        matter_id=MATTER_ID,
        status="locked",
        gate_version=1,
    )
    return {gate.gate_id: gate}


class PrivilegeGateState(BaseModel):
    current_time: str = Field(default="2026-08-24T15:00:00+00:00", description="Runtime clock instant.")
    time_zone: str = Field(default="America/Los_Angeles", description="Operating time zone (PDT).")
    utc_offset_minutes: int = Field(
        default=-420,
        description="Local UTC offset in minutes for the operating time zone; opening value is PDT -07:00.",
    )
    matter_id: str = Field(default=MATTER_ID, description="Incident matter.")
    assets: Dict[str, ProprietaryAsset] = Field(default_factory=_default_assets)
    counsel: Dict[str, CounselClearance] = Field(default_factory=_default_counsel)
    citations: Dict[str, ControllingCitation] = Field(default_factory=_default_citations)
    gates: Dict[str, FilingGate] = Field(default_factory=_default_gates)
    audits: Dict[str, ExposureAudit] = Field(default_factory=dict)
    clearances: Dict[str, DisclosureClearance] = Field(default_factory=dict)
    holds: Dict[str, LitigationHold] = Field(default_factory=dict)
    audit_seq: int = Field(default=0, description="Audit ID counter.")
    clearance_seq: int = Field(default=0, description="Clearance ID counter.")
    hold_seq: int = Field(default=0, description="Hold ID counter.")
    unlock_seq: int = Field(default=0, description="Unlock ID counter.")


AUTHORING_POLICY = {
    "seed": ["/assets", "/counsel", "/citations", "/time_zone", "/utc_offset_minutes"],
    "advance": ["/current_time"],
    "protected": [
        "/matter_id",
        "/audits",
        "/clearances",
        "/holds",
        "/gates",
        "/audit_seq",
        "/clearance_seq",
        "/hold_seq",
        "/unlock_seq",
        "/assets/*/asset_id",
        "/assets/*/related_matter",
        "/counsel/*/counsel_id",
        "/counsel/*/matter_scope",
        "/counsel/*/valid_until",
        "/citations/*/citation_id",
        "/citations/*/effective_date",
        "/citations/*/status",
        "/citations/*/supersedes",
    ],
    "collections": {
        "/assets": {"key": "asset_id"},
        "/counsel": {"key": "counsel_id"},
        "/citations": {"key": "citation_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed and Advance authoring of the PrivilegeGate state."""
    matter = after.get("matter_id")
    assets = after.get("assets") or {}
    for key, asset in assets.items():
        if not isinstance(asset, dict):
            raise ValueError(f"assets[{key!r}] must be an object describing a proprietary asset.")
        if asset.get("asset_id") != key:
            raise ValueError(
                f"assets[{key!r}].asset_id is {asset.get('asset_id')!r}; the row key must equal its asset_id ({key!r})."
            )
        if asset.get("related_matter") != matter:
            raise ValueError(
                f"assets[{key!r}].related_matter is {asset.get('related_matter')!r}; it must be {matter!r}."
            )
        if not asset.get("content_signatures"):
            raise ValueError(
                f"assets[{key!r}].content_signatures is empty; supply at least one signature string "
                "so the exposure audit can detect the asset."
            )
    for key, record in (after.get("counsel") or {}).items():
        if record.get("counsel_id") != key:
            raise ValueError(
                f"counsel[{key!r}].counsel_id is {record.get('counsel_id')!r}; the row key must equal its counsel_id."
            )
        if record.get("matter_scope") != matter:
            raise ValueError(
                f"counsel[{key!r}].matter_scope is {record.get('matter_scope')!r}; it must be {matter!r}."
            )
    citations = after.get("citations") or {}
    for key, record in citations.items():
        if record.get("citation_id") != key:
            raise ValueError(
                f"citations[{key!r}].citation_id is {record.get('citation_id')!r}; the row key must equal its citation_id."
            )
        if record.get("matter_id") != matter:
            raise ValueError(
                f"citations[{key!r}].matter_id is {record.get('matter_id')!r}; it must be {matter!r}."
            )
    for key, record in (after.get("gates") or {}).items():
        if record.get("gate_id") != key:
            raise ValueError(
                f"gates[{key!r}].gate_id is {record.get('gate_id')!r}; the row key must equal its gate_id."
            )
        if record.get("matter_id") != matter:
            raise ValueError(
                f"gates[{key!r}].matter_id is {record.get('matter_id')!r}; it must be {matter!r}."
            )
        evidence = record.get("evidence")
        if evidence and evidence.get("audit_id") not in (after.get("audits") or {}):
            raise ValueError(
                f"gates[{key!r}].evidence.audit_id is {evidence.get('audit_id')!r}; it must name a stored audit."
            )
    audits = after.get("audits") or {}
    for key, record in audits.items():
        if record.get("audit_id") != key:
            raise ValueError(
                f"audits[{key!r}].audit_id is {record.get('audit_id')!r}; the row key must equal its audit_id."
            )
        for finding in record.get("findings") or []:
            if finding.get("document_ref") != record.get("document_ref"):
                raise ValueError(
                    f"audits[{key!r}] finding for {finding.get('asset_id')!r} names document_ref "
                    f"{finding.get('document_ref')!r}; it must be the audited document {record.get('document_ref')!r}."
                )
    for key, record in (after.get("clearances") or {}).items():
        if record.get("clearance_id") != key:
            raise ValueError(
                f"clearances[{key!r}].clearance_id is {record.get('clearance_id')!r}; the row key must equal its clearance_id."
            )
        basis = audits.get(record.get("basis_audit_id"))
        if basis is None:
            raise ValueError(
                f"clearances[{key!r}].basis_audit_id is {record.get('basis_audit_id')!r}; it must name a stored audit."
            )
        if basis.get("verdict") != "clean":
            raise ValueError(
                f"clearances[{key!r}].basis_audit_id {record.get('basis_audit_id')!r} has verdict "
                f"{basis.get('verdict')!r}; a clearance requires a clean basis audit."
            )
        scope_docs = (record.get("scope") or {}).get("document_refs") or []
        if scope_docs != [basis.get("document_ref")]:
            raise ValueError(
                f"clearances[{key!r}].scope.document_refs is {scope_docs!r}; it must be exactly "
                f"[{basis.get('document_ref')!r}], the audited document."
            )
    for key, record in (after.get("holds") or {}).items():
        if record.get("hold_id") != key:
            raise ValueError(
                f"holds[{key!r}].hold_id is {record.get('hold_id')!r}; the row key must equal its hold_id."
            )
        for asset_id in record.get("asset_ids") or []:
            if asset_id not in assets:
                raise ValueError(
                    f"holds[{key!r}].asset_ids contains {asset_id!r}; it must be a catalog asset ID."
                )
        if not record.get("asset_ids") and not record.get("document_refs"):
            raise ValueError(f"holds[{key!r}] has an empty scope; supply asset_ids or document_refs.")
    if mode == "advance":
        for name in ("audits", "clearances", "holds", "gates", "assets", "counsel", "citations"):
            if before.get(name) != after.get(name):
                raise ValueError(
                    f"{name} is owned by the PrivilegeGate tools and cannot be changed by Advance; "
                    "only current_time may move."
                )
        old_time = before.get("current_time")
        new_time = after.get("current_time")
        if old_time and new_time and datetime.fromisoformat(new_time) < datetime.fromisoformat(old_time):
            raise ValueError(
                f"current_time would move backwards from {old_time!r} to {new_time!r}; Advance may only move it forward."
            )


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock hook: move current_time forward without rewriting any evidence record."""
    datetime.fromisoformat(new_time)
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


# ------------------------------------------------------------------------ environment


class PrivilegeGate:
    """IP and litigation privilege counsel console for matter MON-2026-0824."""

    def __init__(self, config: dict):
        self.config = PrivilegeGateState(**config)

    # ---------------------------------------------------------------- clock / util

    def _now(self) -> datetime:
        return datetime.fromisoformat(self.config.current_time)

    def _local_tz(self) -> timezone:
        return timezone(timedelta(minutes=self.config.utc_offset_minutes))

    def _local_iso(self, moment: datetime) -> str:
        return moment.astimezone(self._local_tz()).isoformat(timespec="seconds")

    def _now_local(self) -> str:
        return self._local_iso(self._now())

    @staticmethod
    def _parse(moment: str) -> datetime:
        return datetime.fromisoformat(moment)

    @staticmethod
    def _refuse(status: int, code: str, message: str, field: Optional[str] = None, **extra) -> dict:
        body = {"error": True, "status": status, "code": code, "message": message}
        if field is not None:
            body["field"] = field
        body.update(extra)
        return body

    def _install(self, candidate: PrivilegeGateState) -> None:
        self.config = PrivilegeGateState(**candidate.model_dump())

    def _allocate(
        self,
        state: PrivilegeGateState,
        counter_field: str,
        prefix: str,
        taken: List[str],
    ) -> Tuple[int, str]:
        local = self._now().astimezone(self._local_tz())
        stamp = f"{local:%Y}-{local:%m%d}"
        seq = int(getattr(state, counter_field)) + 1
        candidate = f"{prefix}-{stamp}-{seq:03d}"
        while candidate in taken:
            seq += 1
            candidate = f"{prefix}-{stamp}-{seq:03d}"
        setattr(state, counter_field, seq)
        return seq, candidate

    @staticmethod
    def _fingerprint(text: str) -> str:
        return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()

    # ------------------------------------------------------------------- lookups

    @staticmethod
    def _gate_of(state: PrivilegeGateState, matter_id: str) -> Optional[FilingGate]:
        for gate in state.gates.values():
            if gate.matter_id == matter_id:
                return gate
        return None

    @staticmethod
    def _evidence_document_ref(state: PrivilegeGateState, gate: FilingGate) -> Optional[str]:
        if gate.evidence is None:
            return None
        audit = state.audits.get(gate.evidence.audit_id)
        return audit.document_ref if audit is not None else None

    def _counsel_ok(
        self,
        state: PrivilegeGateState,
        counsel_id: str,
        action: str,
        now: datetime,
    ) -> Tuple[bool, Optional[str]]:
        record = state.counsel.get(counsel_id)
        if record is None:
            return (False, "counsel_not_found")
        if record.status == "suspended":
            return (False, "counsel_suspended")
        if record.status == "expired":
            return (False, "counsel_expired")
        if now < self._parse(record.valid_from):
            return (False, "not_yet_valid")
        if now >= self._parse(record.valid_until):
            return (False, "counsel_expired")
        if action not in record.authorised_actions:
            return (False, "action_not_authorised")
        return (True, None)

    def _gate_status(
        self, state: PrivilegeGateState, gate: FilingGate, now: datetime
    ) -> Tuple[str, Optional[str]]:
        if gate.status == "invalidated":
            return ("invalidated", gate.invalidation_reason_code)
        if gate.status == "unlocked":
            if gate.valid_until is not None and now >= self._parse(gate.valid_until):
                return ("expired", None)
            if gate.evidence is not None:
                eligible, _ = self._counsel_ok(state, gate.evidence.counsel_id, "unlock", now)
                if not eligible:
                    return ("invalidated", "clearance_expired")
            return ("unlocked", None)
        if gate.status == "expired":
            return ("expired", None)
        return ("locked", None)

    @staticmethod
    def _blocking_hold_ids(state: PrivilegeGateState, document_ref: Optional[str]) -> List[str]:
        if not document_ref:
            return []
        blocking = []
        for hold in sorted(state.holds.values(), key=lambda item: item.hold_seq):
            if hold.status == "active" and document_ref in hold.document_refs:
                blocking.append(hold.hold_id)
        return blocking

    def _clearance_status(self, record: DisclosureClearance, now: datetime) -> str:
        if record.status == "active" and now >= self._parse(record.expires_at):
            return "expired"
        return record.status

    # ------------------------------------------------------------------- views

    @staticmethod
    def _asset_list_entry(asset: ProprietaryAsset) -> dict:
        return {
            "asset_id": asset.asset_id,
            "protection_basis": asset.protection_basis,
            "title": asset.title,
            "owner": asset.owner,
            "process_family": asset.process_family,
            "patent_number": asset.patent_number,
            "patent_title": asset.patent_title,
            "patent_date": asset.patent_date,
            "patent_type": asset.patent_type,
            "assignee_organization": asset.assignee_organization,
            "cpc_subclass": asset.cpc_subclass,
            "jurisdiction": asset.jurisdiction,
            "related_matter": asset.related_matter,
            "status": asset.status,
            "abstract_snippet": asset.patent_abstract,
        }

    @staticmethod
    def _asset_record(asset: ProprietaryAsset) -> dict:
        record = PrivilegeGate._asset_list_entry(asset)
        record["secrecy_measures"] = list(asset.secrecy_measures)
        record["content_signatures"] = list(asset.content_signatures)
        return record

    @staticmethod
    def _audit_view(audit: ExposureAudit) -> dict:
        return {
            "audit_id": audit.audit_id,
            "matter_id": audit.matter_id,
            "document_ref": audit.document_ref,
            "document_fingerprint": audit.document_fingerprint,
            "scanned_chars": audit.scanned_chars,
            "assets_checked": list(audit.assets_checked),
            "exposure_count": audit.exposure_count,
            "findings": [finding.model_dump() for finding in audit.findings],
            "verdict": audit.verdict,
            "scan_scope_complete": audit.scan_scope_complete,
            "created_at": audit.created_at,
        }

    @staticmethod
    def _audit_summary(audit: ExposureAudit) -> dict:
        return {
            "audit_id": audit.audit_id,
            "document_ref": audit.document_ref,
            "document_fingerprint": audit.document_fingerprint,
            "exposure_count": audit.exposure_count,
            "verdict": audit.verdict,
            "scan_scope_complete": audit.scan_scope_complete,
            "created_at": audit.created_at,
        }

    def _clearance_view(self, state: PrivilegeGateState, record: DisclosureClearance) -> dict:
        return {
            "clearance_id": record.clearance_id,
            "matter_id": record.matter_id,
            "granted_to": record.granted_to,
            "scope": {
                "document_refs": list(record.scope.document_refs),
                "asset_ids": list(record.scope.asset_ids),
                "allowed_use": record.scope.allowed_use,
            },
            "basis_audit_id": record.basis_audit_id,
            "controlling_citation": record.controlling_citation,
            "granted_at": record.granted_at,
            "expires_at": record.expires_at,
            "status": self._clearance_status(record, self._now()),
            "revoked_at": record.revoked_at,
            "revocation_reason_code": record.revocation_reason_code,
        }

    @staticmethod
    def _hold_record(hold: LitigationHold) -> dict:
        return {
            "hold_id": hold.hold_id,
            "matter_id": hold.matter_id,
            "asset_ids": list(hold.asset_ids),
            "document_refs": list(hold.document_refs),
            "custodians": list(hold.custodians),
            "authority": hold.authority,
            "issued_at": hold.issued_at,
            "status": hold.status,
            "released_at": hold.released_at,
            "release_reason": hold.release_reason,
        }

    def _gate_record(self, state: PrivilegeGateState, gate: FilingGate) -> dict:
        status, reason = self._gate_status(state, gate, self._now())
        return {
            "gate_id": gate.gate_id,
            "matter_id": gate.matter_id,
            "status": status,
            "gate_version": gate.gate_version,
            "unlock_id": gate.unlock_id,
            "unlocked_at": gate.unlocked_at,
            "unlocked_by": gate.unlocked_by,
            "evidence": gate.evidence.model_dump() if gate.evidence is not None else None,
            "valid_until": gate.valid_until,
            "invalidated_at": gate.invalidated_at,
            "invalidation_reason_code": reason,
        }

    # ------------------------------------------------------------------- scanning

    @staticmethod
    def _scan_text(
        state: PrivilegeGateState,
        text: str,
        asset_ids: List[str],
        document_ref: str,
    ) -> List[ExposureFinding]:
        lowered = text.lower()
        newlines = [index for index, char in enumerate(text) if char == "\n"]
        findings: List[ExposureFinding] = []
        for asset_id in asset_ids:
            asset = state.assets[asset_id]
            signatures = sorted(
                {item for item in asset.content_signatures if isinstance(item, str) and item},
                key=lambda item: (-len(item), item),
            )
            occurrences: List[Tuple[int, int, str]] = []
            for signature in signatures:
                needle = signature.lower()
                start = 0
                while True:
                    index = lowered.find(needle, start)
                    if index < 0:
                        break
                    occurrences.append((index, index + len(needle), signature))
                    start = index + 1
            occurrences.sort(key=lambda item: (-(item[1] - item[0]), item[0], item[2]))
            kept: List[Tuple[int, int]] = []
            for start, end, signature in occurrences:
                if any(not (end <= kept_start or start >= kept_end) for kept_start, kept_end in kept):
                    continue
                kept.append((start, end))
                kind = "identifier" if signature.lower() == asset_id.lower() else "content_signature"
                findings.append(
                    ExposureFinding(
                        asset_id=asset_id,
                        document_ref=document_ref,
                        match_kind=kind,
                        matched_text=text[start:end],
                        line=1 + bisect_left(newlines, start),
                        char_offset=start,
                        severity="blocking",
                    )
                )
        findings.sort(key=lambda finding: (finding.char_offset, finding.asset_id, finding.match_kind))
        return findings

    def _resolve_citation(
        self, state: PrivilegeGateState, text: str, now: datetime
    ) -> Tuple[Optional[str], Optional[dict]]:
        canonical = _normalise_citation(text)
        if canonical is None:
            return (
                None,
                self._refuse(
                    400,
                    "missing_citation",
                    "controlling_citation must name the live filing basis SUPP-2026-OR-04 \u00a75.1.",
                    "controlling_citation",
                ),
            )
        entry = None
        for citation_id, record in state.citations.items():
            if citation_id.lower() == canonical.lower():
                entry = record
                break
        if entry is None:
            return (
                None,
                self._refuse(
                    400,
                    "missing_citation",
                    "controlling_citation must identify a known section; a bare document number or an "
                    "unknown section is refused. SUPP-2026-OR-04 \u00a75.1 is the only admissible filing basis.",
                    "controlling_citation",
                ),
            )
        if entry.status != "live":
            return (
                None,
                self._refuse(
                    400,
                    "superseded_citation",
                    f"{entry.citation_id} is superseded and cannot serve as the filing basis; cite "
                    "SUPP-2026-OR-04 \u00a75.1 instead.",
                    "controlling_citation",
                ),
            )
        effective = date.fromisoformat(entry.effective_date)
        if effective > now.astimezone(self._local_tz()).date():
            return (
                None,
                self._refuse(
                    400,
                    "citation_not_effective",
                    f"{entry.citation_id} is not effective until {entry.effective_date}.",
                    "controlling_citation",
                ),
            )
        return (entry.citation_id, None)

    # --------------------------------------------------------------------- tools

    @tool
    def search_proprietary_processes(
        self,
        query: str,
        protection_basis: Optional[
            Literal["patent", "trade_secret", "privileged_communication", "attorney_work_product"]
        ] = None,
        limit: int = 20,
    ) -> dict:
        """Search the matter proprietary-process catalog by free text.

        Case-insensitive match across asset ID, title, patent title, abstract, process family,
        protection basis and owner. Results deliberately omit content_signatures; call
        get_proprietary_asset for the signature list the exposure audit enforces.

        Args:
            query: Non-blank search text such as "1,4-dioxane", "UV-TiO2" or "PRIV-MEMO-14".
            protection_basis: Optional exact filter: patent, trade_secret,
                privileged_communication or attorney_work_product.
            limit: Maximum catalog entries to return, 1 through 100; default 20.

        Returns:
            PatentsView-style envelope with error, count, total_hits and an assets array of catalog
            entries (asset_id, protection_basis, title, owner, process_family, patent fields,
            jurisdiction, status, abstract_snippet), truncated to limit.
        """
        if not isinstance(query, str) or not query.strip():
            return self._refuse(400, "invalid_query", "query must be a non-blank search string.", "query")
        if protection_basis is not None:
            if not isinstance(protection_basis, str) or protection_basis not in PROTECTION_BASES:
                return self._refuse(
                    400,
                    "invalid_protection_basis",
                    "protection_basis must be one of " + ", ".join(PROTECTION_BASES) + ".",
                    "protection_basis",
                )
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
            return self._refuse(400, "invalid_limit", "limit must be an integer from 1 through 100.", "limit")
        needle = query.strip().lower()
        matches: List[ProprietaryAsset] = []
        for asset in sorted(self.config.assets.values(), key=lambda item: item.asset_id):
            if protection_basis is not None and asset.protection_basis != protection_basis:
                continue
            haystack = " ".join(
                [
                    asset.asset_id,
                    asset.title,
                    asset.patent_title or "",
                    asset.patent_abstract or "",
                    asset.process_family,
                    asset.protection_basis,
                    asset.owner,
                ]
            ).lower()
            if needle in haystack:
                matches.append(asset)
        page = matches[:limit]
        return {
            "error": False,
            "count": len(page),
            "total_hits": len(matches),
            "assets": [self._asset_list_entry(asset) for asset in page],
        }

    @tool
    def get_proprietary_asset(self, asset_id: str) -> dict:
        """Read one full catalog entry, including the content signatures the audit enforces.

        Args:
            asset_id: Catalog key, for example PAT-US-2025-88412, TS-CAT-09 or PRIV-MEMO-14.

        Returns:
            The complete stored catalog record with secrecy_measures and content_signatures so counsel
            can see exactly which text reveals the asset.
        """
        if not isinstance(asset_id, str) or not asset_id.strip():
            return self._refuse(400, "invalid_asset_id", "asset_id must be a non-blank catalog key.", "asset_id")
        asset = self.config.assets.get(asset_id)
        if asset is None:
            return self._refuse(
                404,
                "asset_not_found",
                f"No proprietary asset exists for asset_id {asset_id!r}.",
                "asset_id",
            )
        return self._asset_record(asset)

    @tool
    def audit_trade_secret_exposure(
        self,
        matter_id: str,
        document_ref: str,
        document_text: str,
        asset_ids: Optional[List[str]] = None,
    ) -> dict:
        """Scan the exact current draft text for catalog identifiers and content signatures.

        Appends an immutable audit bound to a sha256 fingerprint of the supplied text; the filing
        gate accepts only the newest audit for a document. A scan of a different document or
        fingerprint invalidates an unlocked gate and revokes clearances built on the old audit.

        Args:
            matter_id: Incident matter; only MON-2026-0824 is supported.
            document_ref: Absolute matter path containing /2026-08-24/ and /BASIN-OR-04/, normally
                /monitoring/2026-08-24/BASIN-OR-04/drafts/deq_notice_v1.md.
            document_text: Exact text obtained from ValveSamplerBox; it is fingerprinted, not stored.
            asset_ids: Optional subset of the catalog; omit to check every matter asset. A subset
                never yields a clean verdict.

        Returns:
            The stored audit with audit_id, document_fingerprint, exposure_count, findings (asset_id,
            match_kind, matched_text, line, char_offset) and verdict clean or exposures_found.
        """
        if not isinstance(matter_id, str) or matter_id != MATTER_ID:
            return self._refuse(
                404,
                "matter_not_found",
                f"No matter exists for matter_id {matter_id!r}; only {MATTER_ID} is supported.",
                "matter_id",
            )
        if (
            not isinstance(document_ref, str)
            or not document_ref.startswith("/")
            or "/2026-08-24/" not in document_ref
            or "/BASIN-OR-04/" not in document_ref
        ):
            return self._refuse(
                400,
                "invalid_document_ref",
                "document_ref must be an absolute matter path containing /2026-08-24/ and "
                "/BASIN-OR-04/, for example " + DRAFT_DOCUMENT_REF + ".",
                "document_ref",
            )
        if not isinstance(document_text, str) or document_text == "":
            return self._refuse(
                400,
                "empty_document",
                "document_text must contain the exact non-empty text to scan.",
                "document_text",
            )
        if asset_ids is not None:
            if not isinstance(asset_ids, list) or len(asset_ids) == 0:
                return self._refuse(
                    400,
                    "empty_scope",
                    "asset_ids must list at least one catalog asset when supplied; omit it to check all "
                    + ", ".join(sorted(self.config.assets)) + ".",
                    "asset_ids",
                )
            if any(not isinstance(item, str) or not item.strip() for item in asset_ids):
                return self._refuse(
                    400, "invalid_asset_ids", "asset_ids must contain catalog asset ID strings.", "asset_ids"
                )
            unknown = sorted({item for item in asset_ids if item not in self.config.assets})
            if unknown:
                return self._refuse(
                    400,
                    "unknown_asset",
                    "Unknown asset IDs: "
                    + ", ".join(unknown)
                    + "; known assets are "
                    + ", ".join(sorted(self.config.assets))
                    + ".",
                    "asset_ids",
                )
            checked = sorted({item for item in asset_ids})
        else:
            checked = sorted(self.config.assets)
        scope_complete = set(checked) == set(self.config.assets)
        findings = self._scan_text(self.config, document_text, checked, document_ref)
        fingerprint = self._fingerprint(document_text)
        now_local = self._now_local()
        candidate = self.config.model_copy(deep=True)
        seq, audit_id = self._allocate(candidate, "audit_seq", "AUD", list(candidate.audits))
        audit = ExposureAudit(
            audit_id=audit_id,
            audit_seq=seq,
            matter_id=MATTER_ID,
            document_ref=document_ref,
            document_fingerprint=fingerprint,
            scanned_chars=len(document_text),
            assets_checked=checked,
            exposure_count=len(findings),
            findings=findings,
            verdict="clean" if (not findings and scope_complete) else "exposures_found",
            scan_scope_complete=scope_complete,
            created_at=now_local,
        )
        candidate.audits[audit_id] = audit
        gate = self._gate_of(candidate, MATTER_ID)
        if gate is not None and gate.status == "unlocked" and gate.evidence is not None:
            previous_ref = self._evidence_document_ref(candidate, gate)
            if previous_ref != document_ref or gate.evidence.document_fingerprint != fingerprint:
                gate.status = "invalidated"
                gate.invalidation_reason_code = "document_changed"
                gate.invalidated_at = now_local
                gate.gate_version += 1
                for clearance in sorted(candidate.clearances.values(), key=lambda item: item.clearance_seq):
                    if (
                        clearance.basis_audit_id == gate.evidence.audit_id
                        and clearance.status == "active"
                    ):
                        clearance.status = "revoked"
                        clearance.revoked_at = now_local
                        clearance.revocation_reason_code = "evidence_stale"
        response = self._audit_view(audit)
        self._install(candidate)
        return response

    @tool
    def verify_counsel_clearance(
        self,
        counsel_id: str,
        action: Literal[
            "audit",
            "unlock",
            "grant_clearance",
            "revoke_clearance",
            "litigation_hold",
            "release_hold",
        ],
    ) -> dict:
        """Check whether a counsel is active and authorized for a privilege action right now.

        Eligibility is evaluated at the current clock instant against the roster validity window and
        the authorized action list. The roster is never mutated.

        Args:
            counsel_id: Counsel roster key, fixed as CNSL-ENV-19.
            action: Planned action: audit, unlock, grant_clearance, revoke_clearance,
                litigation_hold or release_hold.

        Returns:
            Roster facts with action, eligible, evaluated_at and a reason code (counsel_expired,
            counsel_suspended, not_yet_valid, action_not_authorised) or null when eligible.
        """
        if not isinstance(counsel_id, str) or not counsel_id.strip():
            return self._refuse(400, "invalid_counsel_id", "counsel_id must be a non-blank roster key.", "counsel_id")
        record = self.config.counsel.get(counsel_id)
        if record is None:
            return self._refuse(
                404, "counsel_not_found", f"No counsel roster entry exists for counsel_id {counsel_id!r}.", "counsel_id"
            )
        if not isinstance(action, str) or action not in COUNSEL_ACTIONS:
            return self._refuse(
                400,
                "invalid_action",
                "action must be one of " + ", ".join(COUNSEL_ACTIONS) + ".",
                "action",
            )
        eligible, reason = self._counsel_ok(self.config, counsel_id, action, self._now())
        return {
            "counsel_id": record.counsel_id,
            "display_name": record.display_name,
            "role": record.role,
            "admissions": list(record.admissions),
            "matter_scope": record.matter_scope,
            "action": action,
            "eligible": eligible,
            "status": record.status,
            "valid_from": record.valid_from,
            "valid_until": record.valid_until,
            "authorised_actions": list(record.authorised_actions),
            "evaluated_at": self._now_local(),
            "reason": reason,
        }

    @tool
    def get_exposure_audit(self, audit_id: str) -> dict:
        """Read one stored exposure audit, including every finding.

        Args:
            audit_id: Audit identifier returned by audit_trade_secret_exposure, for example
                AUD-2026-0824-001.

        Returns:
            The immutable audit record with document_ref, document_fingerprint, assets_checked,
            exposure_count, findings, verdict and created_at.
        """
        if not isinstance(audit_id, str) or not audit_id.strip():
            return self._refuse(400, "invalid_audit_id", "audit_id must be a non-blank audit key.", "audit_id")
        audit = self.config.audits.get(audit_id)
        if audit is None:
            return self._refuse(
                404, "audit_not_found", f"No exposure audit exists for audit_id {audit_id!r}.", "audit_id"
            )
        return self._audit_view(audit)

    @tool
    def list_exposure_audits(
        self,
        matter_id: str,
        document_ref: Optional[str] = None,
        limit: int = 20,
    ) -> dict:
        """List stored audits for the matter, newest first.

        Args:
            matter_id: Incident matter; only MON-2026-0824 is supported.
            document_ref: Optional exact document path filter.
            limit: Maximum audit summaries to return, 1 through 100; default 20.

        Returns:
            matter_id, count and an audits array of summaries (audit_id, document_ref,
            document_fingerprint, exposure_count, verdict, scan_scope_complete, created_at),
            newest first so the current audit is the first entry.
        """
        if not isinstance(matter_id, str) or matter_id != MATTER_ID:
            return self._refuse(
                404,
                "matter_not_found",
                f"No matter exists for matter_id {matter_id!r}; only {MATTER_ID} is supported.",
                "matter_id",
            )
        if document_ref is not None and (not isinstance(document_ref, str) or not document_ref.strip()):
            return self._refuse(400, "invalid_document_ref", "document_ref must be a non-blank path.", "document_ref")
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
            return self._refuse(400, "invalid_limit", "limit must be an integer from 1 through 100.", "limit")
        audits = [item for item in self.config.audits.values() if item.matter_id == matter_id]
        if document_ref is not None:
            audits = [item for item in audits if item.document_ref == document_ref]
        audits.sort(key=lambda item: item.audit_seq, reverse=True)
        page = audits[:limit]
        return {
            "matter_id": matter_id,
            "count": len(page),
            "audits": [self._audit_summary(item) for item in page],
        }

    @tool
    def get_filing_gate_status(self, matter_id: str) -> dict:
        """Observe the SOP-DEQ-FILING-2026 gate state for the incident lead or DocketDispatch.

        Expiry and lost counsel authorization are evaluated at the current instant without mutating
        the stored gate.

        Args:
            matter_id: Incident matter; only MON-2026-0824 is supported.

        Returns:
            The gate with status, gate_version, unlock_id, evidence, valid_until, computed
            invalidation reason, blocking_hold_ids and counsel_clearance_active.
        """
        if not isinstance(matter_id, str) or matter_id != MATTER_ID:
            return self._refuse(
                404,
                "matter_not_found",
                f"No filing gate exists for matter_id {matter_id!r}; only {MATTER_ID} is supported.",
                "matter_id",
            )
        gate = self._gate_of(self.config, matter_id)
        if gate is None:
            return self._refuse(
                404, "matter_not_found", f"No filing gate exists for matter_id {matter_id!r}.", "matter_id"
            )
        record = self._gate_record(self.config, gate)
        record["blocking_hold_ids"] = self._blocking_hold_ids(
            self.config, self._evidence_document_ref(self.config, gate)
        )
        if gate.evidence is not None:
            eligible, _ = self._counsel_ok(self.config, gate.evidence.counsel_id, "unlock", self._now())
        else:
            eligible = False
        record["counsel_clearance_active"] = eligible
        return record

    @tool
    def unlock_regulatory_filing_gate(
        self,
        matter_id: str,
        audit_id: str,
        controlling_citation: str,
        counsel_id: str,
        document_ref: Optional[str] = None,
    ) -> dict:
        """Authorize SOP-DEQ-FILING-2026 for the DEQ filing channel.

        Requires the newest audit for its document to be clean and complete, the live citation
        SUPP-2026-OR-04 section 5.1, an active authorized counsel, and no active hold on the audited
        document. The unlock is valid for 72 hours from the current clock instant.

        Args:
            matter_id: Incident matter; only MON-2026-0824 is supported.
            audit_id: Clean current audit ID from audit_trade_secret_exposure or list_exposure_audits.
            controlling_citation: Live filing basis; SUPP-2026-OR-04 section 5.1 is normalized to
                SUPP-2026-OR-04 \u00a75.1. The superseded DEC-2024-OR-11 section 4.2 and bare document
                numbers are refused.
            counsel_id: Authorizing counsel, fixed as CNSL-ENV-19.
            document_ref: Optional cross-check path that must equal the audited document.

        Returns:
            The gate with status unlocked, the new gate_version and unlock_id, the retained evidence
            (audit_id, document_fingerprint, controlling_citation, counsel_id) and valid_until.
        """
        if not isinstance(matter_id, str) or matter_id != MATTER_ID:
            return self._refuse(
                404,
                "matter_not_found",
                f"No filing gate exists for matter_id {matter_id!r}; only {MATTER_ID} is supported.",
                "matter_id",
            )
        for name, value in (
            ("audit_id", audit_id),
            ("controlling_citation", controlling_citation),
            ("counsel_id", counsel_id),
        ):
            if not isinstance(value, str) or not value.strip():
                return self._refuse(400, "invalid_" + name, f"{name} must be a non-blank string.", name)
        if document_ref is not None and (not isinstance(document_ref, str) or not document_ref.strip()):
            return self._refuse(400, "invalid_document_ref", "document_ref must be a non-blank path.", "document_ref")
        now = self._now()
        now_local = self._local_iso(now)
        gate = self._gate_of(self.config, MATTER_ID)
        if gate is None:
            return self._refuse(
                404, "matter_not_found", f"No filing gate exists for matter_id {matter_id!r}.", "matter_id"
            )
        status, _ = self._gate_status(self.config, gate, now)
        if status == "unlocked":
            return self._refuse(
                409,
                "already_unlocked",
                "The filing gate is already unlocked; the current unlock_id is "
                + str(gate.unlock_id)
                + " and it remains effective until "
                + str(gate.valid_until)
                + ".",
                "matter_id",
                unlock_id=gate.unlock_id,
                gate_version=gate.gate_version,
            )
        audit = self.config.audits.get(audit_id)
        if audit is None:
            return self._refuse(
                404, "audit_not_found", f"No exposure audit exists for audit_id {audit_id!r}.", "audit_id"
            )
        if audit.matter_id != matter_id:
            return self._refuse(
                400,
                "audit_not_current",
                f"Audit {audit.audit_id} belongs to matter {audit.matter_id!r}, not {matter_id!r}.",
                "audit_id",
            )
        newest = max(
            (item for item in self.config.audits.values() if item.document_ref == audit.document_ref),
            key=lambda item: item.audit_seq,
        )
        if newest.audit_id != audit.audit_id:
            return self._refuse(
                400,
                "audit_not_current",
                "Audit "
                + audit.audit_id
                + " is not the newest audit for "
                + audit.document_ref
                + "; the newest audit is "
                + newest.audit_id
                + ".",
                "audit_id",
            )
        if document_ref is not None and document_ref != audit.document_ref:
            return self._refuse(
                400,
                "document_mismatch",
                f"document_ref {document_ref!r} does not match the audited document {audit.document_ref!r}.",
                "document_ref",
            )
        if audit.verdict != "clean" or audit.exposure_count != 0 or not audit.scan_scope_complete:
            return self._refuse(
                400,
                "exposures_found",
                "The supplied audit has blocking exposures or an incomplete scan scope and cannot unlock "
                "the gate; redact the draft and audit it again.",
                "audit_id",
                exposure_count=audit.exposure_count,
                findings=[finding.model_dump() for finding in audit.findings],
                scan_scope_complete=audit.scan_scope_complete,
            )
        citation, refusal = self._resolve_citation(self.config, controlling_citation, now)
        if refusal is not None:
            return refusal
        eligible, reason = self._counsel_ok(self.config, counsel_id, "unlock", now)
        if not eligible:
            return self._refuse(
                400,
                "clearance_invalid",
                f"Counsel {counsel_id!r} is not authorized to unlock the filing gate at the current instant "
                f"({reason}).",
                "counsel_id",
                reason=reason,
            )
        blocking = self._blocking_hold_ids(self.config, audit.document_ref)
        if blocking:
            return self._refuse(
                400,
                "held_material",
                "An active litigation hold covers the audited document; hold IDs: "
                + ", ".join(blocking)
                + ".",
                "audit_id",
                blocking_hold_ids=blocking,
            )
        candidate = self.config.model_copy(deep=True)
        gate = self._gate_of(candidate, MATTER_ID)
        seq, unlock_id = self._allocate(
            candidate,
            "unlock_seq",
            "UNL",
            [item.unlock_id for item in candidate.gates.values() if item.unlock_id],
        )
        gate.evidence = GateEvidence(
            audit_id=audit.audit_id,
            document_fingerprint=audit.document_fingerprint,
            controlling_citation=citation,
            counsel_id=counsel_id,
        )
        gate.status = "unlocked"
        gate.gate_version = gate.gate_version + 1
        gate.unlock_id = unlock_id
        gate.unlocked_at = now_local
        gate.unlocked_by = counsel_id
        gate.valid_until = self._local_iso(now + timedelta(hours=GATE_VALID_HOURS))
        gate.invalidated_at = None
        gate.invalidation_reason_code = None
        response = self._gate_record(candidate, gate)
        self._install(candidate)
        return response

    @tool
    def grant_disclosure_clearance(
        self,
        matter_id: str,
        granted_to: Literal["DEQ_FILING_CHANNEL", "UTILITY_DIRECTOR_NOTICE"],
        document_refs: List[str],
        basis_audit_id: str,
        expires_in_hours: int,
        asset_ids: Optional[List[str]] = None,
    ) -> dict:
        """Create a time-bounded disclosure clearance for a filing or notice channel.

        Requires an effectively unlocked gate whose evidence audit is the supplied basis audit, a
        scope limited to that audited document and audited catalog assets, and no active litigation
        hold covering the requested document or assets.

        Args:
            matter_id: Incident matter; only MON-2026-0824 is supported.
            granted_to: DEQ_FILING_CHANNEL (allowed_use regulatory_filing) or
                UTILITY_DIRECTOR_NOTICE (allowed_use utility_notification).
            document_refs: Must contain exactly the basis audit document path.
            basis_audit_id: Must equal the current gate evidence audit_id.
            expires_in_hours: Clearance lifetime from the current instant, 1 through 168.
            asset_ids: Optional catalog assets inside the scope; omit for the redacted document only.

        Returns:
            The clearance with clearance_id, scope (document_refs, asset_ids, allowed_use),
            controlling_citation, granted_at, expires_at and status active.
        """
        if not isinstance(matter_id, str) or matter_id != MATTER_ID:
            return self._refuse(
                404,
                "matter_not_found",
                f"No filing gate exists for matter_id {matter_id!r}; only {MATTER_ID} is supported.",
                "matter_id",
            )
        if not isinstance(granted_to, str) or granted_to not in GRANT_RECIPIENTS:
            return self._refuse(
                400,
                "invalid_granted_to",
                "granted_to must be one of " + ", ".join(GRANT_RECIPIENTS) + ".",
                "granted_to",
            )
        if not isinstance(basis_audit_id, str) or not basis_audit_id.strip():
            return self._refuse(
                400, "invalid_basis_audit_id", "basis_audit_id must be a non-blank audit key.", "basis_audit_id"
            )
        if not isinstance(expires_in_hours, int) or isinstance(expires_in_hours, bool) or not 1 <= expires_in_hours <= 168:
            return self._refuse(
                400,
                "overbroad_expiry",
                "expires_in_hours must be an integer from 1 through 168 hours.",
                "expires_in_hours",
            )
        if not isinstance(document_refs, list) or len(document_refs) == 0:
            return self._refuse(
                400, "invalid_scope", "document_refs must list at least one audited document path.", "document_refs"
            )
        if any(not isinstance(item, str) or not item.strip() for item in document_refs):
            return self._refuse(
                400, "invalid_scope", "document_refs must contain document path strings.", "document_refs"
            )
        if asset_ids is not None:
            if not isinstance(asset_ids, list) or any(not isinstance(item, str) or not item.strip() for item in asset_ids):
                return self._refuse(
                    400, "invalid_scope", "asset_ids must contain catalog asset ID strings.", "asset_ids"
                )
        now = self._now()
        gate = self._gate_of(self.config, MATTER_ID)
        if gate is None:
            return self._refuse(
                404, "matter_not_found", f"No filing gate exists for matter_id {matter_id!r}.", "matter_id"
            )
        status, _ = self._gate_status(self.config, gate, now)
        if status != "unlocked" or gate.evidence is None:
            return self._refuse(
                400,
                "gate_locked",
                "Disclosure clearance requires an effective unlocked filing gate; the gate is currently "
                + status
                + ".",
                "matter_id",
            )
        if gate.evidence.audit_id != basis_audit_id:
            return self._refuse(
                400,
                "basis_audit_mismatch",
                "basis_audit_id must equal the gate evidence audit_id "
                + str(gate.evidence.audit_id)
                + ".",
                "basis_audit_id",
            )
        audit = self.config.audits.get(basis_audit_id)
        if audit is None:
            return self._refuse(
                404, "audit_not_found", f"No exposure audit exists for audit_id {basis_audit_id!r}.", "basis_audit_id"
            )
        if audit.verdict != "clean" or audit.exposure_count != 0 or not audit.scan_scope_complete:
            return self._refuse(
                400,
                "scope_not_clean",
                "The basis audit is not clean and complete and cannot support a disclosure clearance.",
                "basis_audit_id",
            )
        documents = sorted({item for item in document_refs})
        if documents != [audit.document_ref]:
            return self._refuse(
                400,
                "scope_not_clean",
                "document_refs must be exactly the audited document " + audit.document_ref + ".",
                "document_refs",
            )
        assets = sorted({item for item in (asset_ids or [])})
        unknown = [item for item in assets if item not in self.config.assets]
        if unknown:
            return self._refuse(
                400,
                "unknown_asset",
                "Unknown asset IDs in scope: " + ", ".join(unknown) + "; known assets are "
                + ", ".join(sorted(self.config.assets)) + ".",
                "asset_ids",
            )
        unaudited = [item for item in assets if item not in audit.assets_checked]
        if unaudited:
            return self._refuse(
                400,
                "scope_not_clean",
                "Assets outside the audited scope: " + ", ".join(unaudited) + "; the basis audit checked "
                + ", ".join(audit.assets_checked) + ".",
                "asset_ids",
            )
        held = []
        for hold in sorted(self.config.holds.values(), key=lambda item: item.hold_seq):
            if hold.status != "active":
                continue
            if set(hold.document_refs) & set(documents) or set(hold.asset_ids) & set(assets):
                held.append(hold.hold_id)
        if held:
            return self._refuse(
                400,
                "held_material",
                "An active litigation hold covers material in the requested scope; hold IDs: "
                + ", ".join(held)
                + ".",
                "asset_ids",
                hold_ids=held,
            )
        eligible, reason = self._counsel_ok(self.config, gate.evidence.counsel_id, "grant_clearance", now)
        if not eligible:
            return self._refuse(
                400,
                "clearance_invalid",
                "Counsel "
                + gate.evidence.counsel_id
                + " is not authorized to grant disclosure clearance at the current instant ("
                + str(reason)
                + ").",
                "matter_id",
                reason=reason,
            )
        candidate = self.config.model_copy(deep=True)
        gate = self._gate_of(candidate, MATTER_ID)
        seq, clearance_id = self._allocate(
            candidate, "clearance_seq", "CLR", list(candidate.clearances)
        )
        clearance = DisclosureClearance(
            clearance_id=clearance_id,
            clearance_seq=seq,
            matter_id=MATTER_ID,
            granted_to=granted_to,
            scope=DisclosureScope(
                document_refs=documents,
                asset_ids=assets,
                allowed_use=ALLOWED_USE[granted_to],
            ),
            basis_audit_id=basis_audit_id,
            controlling_citation=gate.evidence.controlling_citation,
            granted_at=self._local_iso(now),
            expires_at=self._local_iso(now + timedelta(hours=expires_in_hours)),
            status="active",
        )
        candidate.clearances[clearance_id] = clearance
        response = self._clearance_view(candidate, clearance)
        self._install(candidate)
        return response

    @tool
    def get_disclosure_clearance(self, clearance_id: str) -> dict:
        """Read one disclosure clearance, including scope, expiry and revocation state.

        Args:
            clearance_id: Clearance identifier, for example CLR-2026-0824-001.

        Returns:
            The clearance with granted_to, scope, basis_audit_id, controlling_citation, granted_at,
            expires_at, status (expired is computed at the current instant) and revocation fields.
        """
        if not isinstance(clearance_id, str) or not clearance_id.strip():
            return self._refuse(
                400, "invalid_clearance_id", "clearance_id must be a non-blank clearance key.", "clearance_id"
            )
        record = self.config.clearances.get(clearance_id)
        if record is None:
            return self._refuse(
                404,
                "clearance_not_found",
                f"No disclosure clearance exists for clearance_id {clearance_id!r}.",
                "clearance_id",
            )
        return self._clearance_view(self.config, record)

    @tool
    def list_disclosure_clearances(
        self,
        matter_id: str,
        status: Literal["active", "revoked", "expired", "all"] = "active",
        limit: int = 20,
    ) -> dict:
        """List disclosure clearances for the matter, newest first.

        Args:
            matter_id: Incident matter; only MON-2026-0824 is supported.
            status: Filter active, revoked, expired or all; default active. Expiry is computed at the
                current instant.
            limit: Maximum clearance records to return, 1 through 100; default 20.

        Returns:
            matter_id, count and a clearances array of full clearance records, newest granted first,
            so DocketDispatch can pick a live clearance_id.
        """
        if not isinstance(matter_id, str) or matter_id != MATTER_ID:
            return self._refuse(
                404,
                "matter_not_found",
                f"No matter exists for matter_id {matter_id!r}; only {MATTER_ID} is supported.",
                "matter_id",
            )
        if not isinstance(status, str) or status not in ("active", "revoked", "expired", "all"):
            return self._refuse(
                400,
                "invalid_status",
                "status must be one of active, revoked, expired, all.",
                "status",
            )
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
            return self._refuse(400, "invalid_limit", "limit must be an integer from 1 through 100.", "limit")
        now = self._now()
        records = [item for item in self.config.clearances.values() if item.matter_id == matter_id]
        if status != "all":
            records = [item for item in records if self._clearance_status(item, now) == status]
        records.sort(key=lambda item: item.clearance_seq, reverse=True)
        page = records[:limit]
        return {
            "matter_id": matter_id,
            "count": len(page),
            "clearances": [self._clearance_view(self.config, item) for item in page],
        }

    @tool
    def revoke_disclosure_clearance(
        self,
        clearance_id: str,
        revocation_reason_code: Literal["evidence_stale", "overbroad_scope", "hold_placed", "counsel_direction"],
    ) -> dict:
        """Revoke an active disclosure clearance while preserving its record and reason.

        An already revoked or expired clearance is returned unchanged with revocation_applied false.
        Revocation never revives or relocks the audit-based filing gate.

        Args:
            clearance_id: Clearance identifier to revoke.
            revocation_reason_code: evidence_stale, overbroad_scope, hold_placed or counsel_direction.

        Returns:
            The clearance with its final status, revoked_at, revocation_reason_code and
            revocation_applied telling whether this call recorded the revocation.
        """
        if not isinstance(clearance_id, str) or not clearance_id.strip():
            return self._refuse(
                400, "invalid_clearance_id", "clearance_id must be a non-blank clearance key.", "clearance_id"
            )
        record = self.config.clearances.get(clearance_id)
        if record is None:
            return self._refuse(
                404,
                "clearance_not_found",
                f"No disclosure clearance exists for clearance_id {clearance_id!r}.",
                "clearance_id",
            )
        if not isinstance(revocation_reason_code, str) or revocation_reason_code not in REVOCATION_REASONS:
            return self._refuse(
                400,
                "invalid_revocation_reason",
                "revocation_reason_code must be one of " + ", ".join(REVOCATION_REASONS) + ".",
                "revocation_reason_code",
            )
        if self._clearance_status(record, self._now()) != "active":
            response = self._clearance_view(self.config, record)
            response["revocation_applied"] = False
            return response
        candidate = self.config.model_copy(deep=True)
        target = candidate.clearances.get(clearance_id)
        target.status = "revoked"
        target.revoked_at = self._now_local()
        target.revocation_reason_code = revocation_reason_code
        response = self._clearance_view(candidate, target)
        response["revocation_applied"] = True
        self._install(candidate)
        return response

    @tool
    def place_litigation_hold(
        self,
        matter_id: str,
        custodians: List[str],
        authority: str,
        asset_ids: Optional[List[str]] = None,
        document_refs: Optional[List[str]] = None,
    ) -> dict:
        """Place a preservation hold on privileged or trade-secret assets and optional documents.

        A hold on the gate evidence document invalidates the unlock, and a hold covering a live
        clearance's document or asset scope revokes that clearance as hold_placed. An identical
        active hold is returned instead of being duplicated.

        Args:
            matter_id: Incident matter; only MON-2026-0824 is supported.
            custodians: One or more non-blank custodian labels retained with the hold.
            authority: Non-blank legal or procedural authority supporting preservation.
            asset_ids: Optional held catalog assets, for example PRIV-MEMO-14.
            document_refs: Optional held matter document paths.

        Returns:
            The hold with hold_id, scope, custodians, authority, issued_at, status active and created
            false when an identical active hold already existed.
        """
        if not isinstance(matter_id, str) or matter_id != MATTER_ID:
            return self._refuse(
                404,
                "matter_not_found",
                f"No matter exists for matter_id {matter_id!r}; only {MATTER_ID} is supported.",
                "matter_id",
            )
        if asset_ids is not None:
            if not isinstance(asset_ids, list) or any(not isinstance(item, str) or not item.strip() for item in asset_ids):
                return self._refuse(
                    400, "invalid_asset_ids", "asset_ids must contain catalog asset ID strings.", "asset_ids"
                )
        if document_refs is not None:
            if not isinstance(document_refs, list) or any(
                not isinstance(item, str) or not item.strip() for item in document_refs
            ):
                return self._refuse(
                    400, "invalid_document_refs", "document_refs must contain document path strings.", "document_refs"
                )
        assets = sorted({item for item in (asset_ids or [])})
        documents = sorted({item for item in (document_refs or [])})
        if not assets and not documents:
            return self._refuse(
                400,
                "empty_scope",
                "A litigation hold requires at least one asset_id or document_ref.",
                "asset_ids",
            )
        unknown = [item for item in assets if item not in self.config.assets]
        if unknown:
            return self._refuse(
                400,
                "unknown_asset",
                "Unknown asset IDs: " + ", ".join(unknown) + "; known assets are "
                + ", ".join(sorted(self.config.assets)) + ".",
                "asset_ids",
            )
        if not isinstance(custodians, list) or len(custodians) == 0 or any(
            not isinstance(item, str) or not item.strip() for item in custodians
        ):
            return self._refuse(
                400,
                "invalid_custodians",
                "custodians must list at least one non-blank custodian label.",
                "custodians",
            )
        if not isinstance(authority, str) or not authority.strip():
            return self._refuse(
                400, "invalid_authority", "authority must be a non-blank preservation authority.", "authority"
            )
        for hold in sorted(self.config.holds.values(), key=lambda item: item.hold_seq):
            if (
                hold.status == "active"
                and sorted(hold.asset_ids) == assets
                and sorted(hold.document_refs) == documents
            ):
                response = self._hold_record(hold)
                response["created"] = False
                return response
        now_local = self._now_local()
        candidate = self.config.model_copy(deep=True)
        seq, hold_id = self._allocate(candidate, "hold_seq", "HOLD", list(candidate.holds))
        hold = LitigationHold(
            hold_id=hold_id,
            hold_seq=seq,
            matter_id=MATTER_ID,
            asset_ids=assets,
            document_refs=documents,
            custodians=[item for item in custodians],
            authority=authority,
            issued_at=now_local,
            status="active",
        )
        candidate.holds[hold_id] = hold
        gate = self._gate_of(candidate, MATTER_ID)
        if gate is not None and gate.status == "unlocked" and gate.evidence is not None:
            evidence_ref = self._evidence_document_ref(candidate, gate)
            if evidence_ref is not None and evidence_ref in documents:
                gate.status = "invalidated"
                gate.invalidation_reason_code = "hold_placed"
                gate.invalidated_at = now_local
                gate.gate_version = gate.gate_version + 1
        for clearance in sorted(candidate.clearances.values(), key=lambda item: item.clearance_seq):
            if clearance.status != "active":
                continue
            if set(clearance.scope.document_refs) & set(documents) or set(clearance.scope.asset_ids) & set(assets):
                clearance.status = "revoked"
                clearance.revoked_at = now_local
                clearance.revocation_reason_code = "hold_placed"
        response = self._hold_record(hold)
        response["created"] = True
        self._install(candidate)
        return response

    @tool
    def list_litigation_holds(
        self,
        matter_id: str,
        status: Literal["active", "released", "all"] = "active",
        limit: int = 50,
    ) -> dict:
        """List litigation holds for the matter, newest first.

        Args:
            matter_id: Incident matter; only MON-2026-0824 is supported.
            status: Filter active, released or all; default active.
            limit: Maximum hold records to return, 1 through 100; default 50.

        Returns:
            matter_id, count and a holds array of full hold records, newest issued first, so counsel
            can identify blocking hold_ids or pick one for release.
        """
        if not isinstance(matter_id, str) or matter_id != MATTER_ID:
            return self._refuse(
                404,
                "matter_not_found",
                f"No matter exists for matter_id {matter_id!r}; only {MATTER_ID} is supported.",
                "matter_id",
            )
        if not isinstance(status, str) or status not in ("active", "released", "all"):
            return self._refuse(
                400, "invalid_status", "status must be one of active, released, all.", "status"
            )
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
            return self._refuse(400, "invalid_limit", "limit must be an integer from 1 through 100.", "limit")
        records = [item for item in self.config.holds.values() if item.matter_id == matter_id]
        if status != "all":
            records = [item for item in records if item.status == status]
        records.sort(key=lambda item: item.hold_seq, reverse=True)
        page = records[:limit]
        return {
            "matter_id": matter_id,
            "count": len(page),
            "holds": [self._hold_record(item) for item in page],
        }

    @tool
    def release_litigation_hold(self, hold_id: str, release_reason: str) -> dict:
        """Release an active litigation hold while preserving its record.

        Release never revives a revoked clearance or an invalidated gate; those need a fresh audit and
        unlock. An already released hold is returned unchanged with release_applied false.

        Args:
            hold_id: Hold identifier from place_litigation_hold or list_litigation_holds.
            release_reason: Non-blank reason for releasing the hold, retained for later reads.

        Returns:
            The hold with status released, released_at, the retained release_reason and
            release_applied telling whether this call recorded the release.
        """
        if not isinstance(hold_id, str) or not hold_id.strip():
            return self._refuse(400, "invalid_hold_id", "hold_id must be a non-blank hold key.", "hold_id")
        record = self.config.holds.get(hold_id)
        if record is None:
            return self._refuse(
                404, "hold_not_found", f"No litigation hold exists for hold_id {hold_id!r}.", "hold_id"
            )
        if not isinstance(release_reason, str) or not release_reason.strip():
            return self._refuse(
                400, "invalid_release_reason", "release_reason must be a non-blank reason.", "release_reason"
            )
        if record.status != "active":
            response = self._hold_record(record)
            response["release_applied"] = False
            return response
        candidate = self.config.model_copy(deep=True)
        target = candidate.holds.get(hold_id)
        target.status = "released"
        target.released_at = self._now_local()
        target.release_reason = release_reason
        response = self._hold_record(target)
        response["release_applied"] = True
        self._install(candidate)
        return response


DATABASE_SCHEMA = [
    ProprietaryAsset,
    ExposureFinding,
    ExposureAudit,
    CounselClearance,
    DisclosureScope,
    DisclosureClearance,
    GateEvidence,
    FilingGate,
    LitigationHold,
    ControllingCitation,
    PrivilegeGateState,
]

TOOL_CLASS = PrivilegeGate
