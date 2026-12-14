"""RightsVault — Harborlight Media & Creator Studio IP-and-licensing-counsel console.

Single-signed-in-operator environment: registered copyright works, trademarks, the
creator-license and derivative graph, and versioned DMCA / counterfeit / domain
takedown cases with statutory notice versions, withdrawals, counter-notices and
platform outcomes.  RightsVault never quarantines accounts, edits evidence files,
publishes social content or computes royalties.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Closed vocabularies
# ---------------------------------------------------------------------------

LegalBasis = Literal[
    "DMCA_512_C",
    "DMCA_512_D",
    "TRADEMARK_LANHAM_32",
    "TRADEMARK_LANHAM_43A",
    "ACPA_43D",
    "UDRP",
    "PLATFORM_TRADEMARK_POLICY",
    "PLATFORM_IMPERSONATION_POLICY",
    "REGISTRAR_ABUSE_REPORT",
]
TargetKind = Literal["ACCOUNT", "POST_URL", "DOMAIN"]
PlatformKind = Literal[
    "INSTAGRAM",
    "TIKTOK",
    "YOUTUBE",
    "X",
    "FACEBOOK",
    "DOMAIN_REGISTRAR",
    "HOSTING_PROVIDER",
    "SEARCH_ENGINE",
    "OTHER",
]
OutcomeCode = Literal[
    "REMOVED",
    "NO_ACTION",
    "REJECTED_INCOMPLETE",
    "COUNTER_NOTIFIED",
    "RESTORED",
    "ESCALATED_TO_COURT",
    "TARGET_NOT_FOUND",
]
ServiceMethod = Literal[
    "PLATFORM_WEB_FORM",
    "DESIGNATED_AGENT_EMAIL",
    "REGISTRAR_WEB_FORM",
    "DISPUTE_PROVIDER_FILING",
    "OTHER",
]
RecipientKind = Literal[
    "PLATFORM", "REGISTRAR", "HOSTING_PROVIDER", "DISPUTE_PROVIDER", "OTHER"
]

_LEGAL_BASES = (
    "DMCA_512_C",
    "DMCA_512_D",
    "TRADEMARK_LANHAM_32",
    "TRADEMARK_LANHAM_43A",
    "ACPA_43D",
    "UDRP",
    "PLATFORM_TRADEMARK_POLICY",
    "PLATFORM_IMPERSONATION_POLICY",
    "REGISTRAR_ABUSE_REPORT",
)
_PLATFORMS = (
    "INSTAGRAM",
    "TIKTOK",
    "YOUTUBE",
    "X",
    "FACEBOOK",
    "DOMAIN_REGISTRAR",
    "HOSTING_PROVIDER",
    "SEARCH_ENGINE",
    "OTHER",
)
_DMCA_BASES = ("DMCA_512_C", "DMCA_512_D")
_MARK_BASES = (
    "TRADEMARK_LANHAM_32",
    "TRADEMARK_LANHAM_43A",
    "PLATFORM_TRADEMARK_POLICY",
    "PLATFORM_IMPERSONATION_POLICY",
)
_ALLOWED_BASES = {
    "ACCOUNT": (
        "TRADEMARK_LANHAM_43A",
        "PLATFORM_TRADEMARK_POLICY",
        "PLATFORM_IMPERSONATION_POLICY",
    ),
    "POST_URL": (
        "DMCA_512_C",
        "DMCA_512_D",
        "TRADEMARK_LANHAM_32",
        "TRADEMARK_LANHAM_43A",
        "PLATFORM_TRADEMARK_POLICY",
        "PLATFORM_IMPERSONATION_POLICY",
    ),
    "DOMAIN": ("UDRP", "ACPA_43D", "REGISTRAR_ABUSE_REPORT"),
}
_BASIS_SUGGESTION = {
    "ACCOUNT": "TRADEMARK_LANHAM_43A, PLATFORM_TRADEMARK_POLICY or PLATFORM_IMPERSONATION_POLICY",
    "POST_URL": "DMCA_512_C, DMCA_512_D, TRADEMARK_LANHAM_32 or TRADEMARK_LANHAM_43A",
    "DOMAIN": "UDRP, ACPA_43D or REGISTRAR_ABUSE_REPORT",
}
_ALL_STATUSES = (
    "REGISTERED",
    "PENDING",
    "REFUSED",
    "ABANDONED",
    "LIVE_REGISTERED",
    "OPPOSED",
    "CANCELLED",
    "EXPIRED",
    "ACTIVE",
    "SUPERSEDED",
    "TERMINATED",
)
_OUTCOME_CODES = (
    "REMOVED",
    "NO_ACTION",
    "REJECTED_INCOMPLETE",
    "COUNTER_NOTIFIED",
    "RESTORED",
    "ESCALATED_TO_COURT",
    "TARGET_NOT_FOUND",
)
_FINAL_OUTCOMES = ("REMOVED", "RESTORED", "ESCALATED_TO_COURT", "TARGET_NOT_FOUND")
_NO_ACTION_OUTCOMES = ("NO_ACTION", "TARGET_NOT_FOUND")
_AMEND_REASONS = (
    "MISIDENTIFICATION",
    "WRONG_BASIS",
    "WRONG_RECIPIENT",
    "MISSING_STATUTORY_ELEMENT",
    "BUNDLE_REPLACED",
    "CLEARANCE_REPLACED",
    "TARGET_SCOPE_CHANGE",
    "OTHER",
)
_WITHDRAW_REASONS = (
    "MISTAKEN_SWEEP",
    "MISIDENTIFICATION",
    "TARGET_ALREADY_REMOVED",
    "COUNSEL_INSTRUCTION",
    "OTHER",
)
_RELATION_TYPES = (
    "LICENSED_UNDER",
    "DERIVATIVE_OF",
    "REGISTERED_AS",
    "MARK_COVERS",
    "AUTHORIZED_PARTNER_USE",
)
_COUNSEL = "CNSL-IP-07"
_OWNER = "Harborlight Media & Creator Studio"

# Small JSON-ish annotation used for genuinely heterogeneous nested arguments.
_JSONScalar = Union[str, int, float, bool]
_JSONish1 = Union[_JSONScalar, List[_JSONScalar], Dict[str, _JSONScalar]]
_JSONish = Union[_JSONish1, List[_JSONish1], Dict[str, _JSONish1]]


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> Dict[str, _JSONish]:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"success": False, "error": error}


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


class RegisteredWork(BaseModel):
    ip_id: str = Field(description="Stable registry ID such as IP-REG-2026-019; seeded, never caller-created.")
    kind: Literal["COPYRIGHT_WORK"] = Field(default="COPYRIGHT_WORK", description="Registry record kind; always COPYRIGHT_WORK.")
    title: str = Field(description="Human-readable work title.")
    work_type: Literal["PA", "SR", "TX", "VA"] = Field(description="Copyright registration class.")
    registration_status: Literal["REGISTERED", "PENDING", "REFUSED", "ABANDONED"] = Field(
        description="Registration status; only REGISTERED supports a DMCA case."
    )
    registration_effective_date: str = Field(description="YYYY-MM-DD date the complete application, deposit and fee were received.")
    first_publication_date: Optional[str] = Field(default=None, description="Nullable YYYY-MM-DD first-publication date.")
    claimant: str = Field(description="Claimant named on the registration.")
    owner: str = Field(description="Current owner of the work.")
    protected_elements: List[str] = Field(default_factory=list, description="Protected elements such as film edit or watermark overlay.")
    asset_refs: List[str] = Field(default_factory=list, description="Asset identifiers covered by the work.")
    master_hash_prefix: Optional[str] = Field(default=None, description="Nullable SHA-256 prefix anchor for the master asset.")
    campaign_refs: List[str] = Field(default_factory=list, description="Campaign identifiers associated with the work.")


class Trademark(BaseModel):
    tm_id: str = Field(description="Local mark ID such as TM-LUMEN-009.")
    mark_text: str = Field(description="Word text of the mark, such as LUMEN.")
    mark_type: Literal["WORD", "DESIGN", "COMPOSITE"] = Field(description="Form of the mark.")
    nice_classes: List[int] = Field(default_factory=list, description="Nice classification integers; 9 covers audio hardware, 41 production services.")
    goods_services: str = Field(description="Goods and services covered by the mark.")
    serial_number: str = Field(description="Local placeholder serial number; not a verified USPTO value.")
    registration_number: str = Field(description="Local placeholder registration number; not a verified USPTO value.")
    jurisdiction: str = Field(default="US", description="Jurisdiction code.")
    status: Literal["LIVE_REGISTERED", "PENDING", "OPPOSED", "CANCELLED", "EXPIRED"] = Field(
        description="Mark status; only LIVE_REGISTERED supports an enforcement theory."
    )
    status_date: str = Field(description="YYYY-MM-DD date of the recorded status.")
    owner: str = Field(description="Mark owner.")


class CreatorLicense(BaseModel):
    license_id: str = Field(description="License ID such as LIC-2026-044.")
    license_type: Literal["CO_MARKETING", "DISTRIBUTION", "ENDORSEMENT", "OTHER"] = Field(description="Agreement type.")
    licensor_name: str = Field(description="Creator partner name.")
    licensor_ref: str = Field(description="Creator reference such as CRT-2026-088.")
    licensee_name: str = Field(description="Licensee name.")
    licensed_works: List[str] = Field(default_factory=list, description="Work and asset references licensed under the agreement.")
    licensed_channels: List[str] = Field(default_factory=list, description="Social handles covered by the grant.")
    territory: List[str] = Field(default_factory=list, description="Territory codes covered.")
    term_start: str = Field(description="YYYY-MM-DD license term start.")
    term_end: str = Field(description="YYYY-MM-DD license term end.")
    exclusivity: Literal["EXCLUSIVE", "NON_EXCLUSIVE"] = Field(description="Exclusivity of the grant.")
    sublicense_terms: Optional[str] = Field(default=None, description="Nullable sublicense description.")
    derivative_rights: Literal["DERIVATIVES_PERMITTED", "NOT_PERMITTED", "PERMITTED_WITH_APPROVAL"] = Field(
        description="Derivative-work permission granted by the license."
    )
    attribution_requirements: str = Field(description="Attribution text required for licensed uses.")
    status: Literal["ACTIVE", "PENDING", "EXPIRED", "TERMINATED"] = Field(description="License status.")
    royalty_rate: float = Field(ge=0.0, description="Royalty rate stored for ReachCalc; never recomputed here.")
    cpm_rate: float = Field(ge=0.0, description="CPM rate in USD stored for ReachCalc; never recomputed here.")
    cpm_unit: str = Field(description="Unit for cpm_rate.")
    excluded_categories: List[str] = Field(default_factory=list, description="Traffic and order categories excluded from verified economics.")


class IpRelation(BaseModel):
    relation_id: str = Field(description="Stable relation ID such as REL-2026-001.")
    relation_type: Literal[
        "LICENSED_UNDER",
        "DERIVATIVE_OF",
        "REGISTERED_AS",
        "MARK_COVERS",
        "AUTHORIZED_PARTNER_USE",
    ] = Field(description="Typed edge in the registry graph.")
    from_ref: str = Field(description="Source node reference.")
    to_ref: str = Field(description="Target node reference.")
    effective_from: str = Field(description="YYYY-MM-DD date the relation becomes effective.")
    effective_to: Optional[str] = Field(default=None, description="Nullable YYYY-MM-DD date the relation stops being effective.")
    evidence_ref: Optional[str] = Field(default=None, description="Nullable contract clause, partner rider or evidence path supporting the edge.")
    status: Literal["ACTIVE", "SUPERSEDED", "TERMINATED"] = Field(description="Edge status; non-active edges are returned but flagged.")


class AllegedTarget(BaseModel):
    target_kind: TargetKind = Field(description="ACCOUNT, POST_URL or DOMAIN.")
    identifier: str = Field(description="Handle, URL or domain exactly as cited by the operator.")
    platform: PlatformKind = Field(description="Platform or forum the target lives on.")
    legal_bases: List[LegalBasis] = Field(default_factory=list, description="Legal theories pleaded against this target.")
    statutory_damages_claim: bool = Field(default=False, description="Derived 17 U.S.C. 412 eligibility for copyright bases.")
    eligibility_note: str = Field(default="", description="Derived explanation of the eligibility determination.")


class InfringementCase(BaseModel):
    case_id: str = Field(description="Local generated ID such as CASE-2026-0001.")
    status: Literal["OPEN", "FILED", "PARTIALLY_WITHDRAWN", "CLOSED_RESOLVED", "CLOSED_NO_ACTION"] = Field(
        description=(
            "Case lifecycle status. FILED means every current notice version is still a live filing; "
            "PARTIALLY_WITHDRAWN means at least one current version is fully or partly withdrawn, "
            "including a case whose only notice has been fully withdrawn."
        )
    )
    work_refs: List[str] = Field(default_factory=list, description="Registered work IDs cited by the case.")
    license_refs: List[str] = Field(default_factory=list, description="License IDs cited for scope context.")
    mark_refs: List[str] = Field(default_factory=list, description="Trademark IDs cited for trademark, impersonation or domain theories.")
    campaign_ref: str = Field(description="Campaign identifier.")
    discovered_at: str = Field(description="Incident discovery instant, never in the future.")
    opened_at: str = Field(description="Instant the case was opened.")
    opened_by: str = Field(description="Signed-in counsel reference; CNSL-IP-07.")
    alleged_targets: List[AllegedTarget] = Field(default_factory=list, description="Targets and the theories pleaded against each.")
    bundle_ref: Optional[str] = Field(default=None, description="Nullable AssetBox evidence bundle cited on the latest filing.")
    clearance_ref: Optional[str] = Field(default=None, description="Nullable TrustGate clearance reference recorded verbatim.")
    clearance_expires_at: Optional[str] = Field(default=None, description="Nullable expiry instant of the cited clearance.")
    clearance_targets: List[str] = Field(default_factory=list, description="Identifiers the cited clearance covers, recorded verbatim.")
    hash_prefix_cited: Optional[str] = Field(default=None, description="Master hash prefix derived from the first cited work.")
    summary: str = Field(description="Counsel summary of the alleged infringement.")
    closed_at: Optional[str] = Field(default=None, description="Nullable instant the case was closed.")
    closure_summary: Optional[str] = Field(default=None, description="Nullable terminal summary supplied when closing the case.")


class NoticeRecipient(BaseModel):
    recipient_kind: RecipientKind = Field(description="PLATFORM, REGISTRAR, HOSTING_PROVIDER, DISPUTE_PROVIDER or OTHER.")
    name: str = Field(description="Recipient organization name.")
    designated_agent_or_contact: str = Field(description="Designated agent or named contact at the recipient.")
    address: str = Field(description="Postal address of the recipient.")
    email: str = Field(description="Email address for the filing.")


class NoticeTarget(BaseModel):
    target_kind: TargetKind = Field(description="ACCOUNT, POST_URL or DOMAIN.")
    identifier: str = Field(description="Handle, URL or domain cited on the notice.")
    platform: PlatformKind = Field(description="Platform or forum the target lives on.")


class ComplainantContact(BaseModel):
    name: str = Field(description="Complainant name.")
    address: str = Field(description="Complainant postal address.")
    phone: str = Field(description="Complainant telephone number.")
    email: str = Field(description="Complainant email address.")


class NoticeElements(BaseModel):
    signature: str = Field(description="Typed name and title of the person authorized to act for the owner.")
    copyrighted_work_identification: Optional[str] = Field(default=None, description="Identification of the copyrighted work; required for DMCA bases.")
    infringing_material_identification: str = Field(description="Identification of the infringing material and information sufficient to locate it.")
    complainant_contact: ComplainantContact = Field(description="Complainant name, address, telephone and email.")
    good_faith_statement: str = Field(description="Statement of good-faith belief that the use is not authorized.")
    accuracy_perjury_statement: str = Field(description="Statement under penalty of perjury that the information is accurate.")
    authorization_statement: str = Field(description="Statement that the complainant is authorized to act for the owner.")


class CounterNotice(BaseModel):
    received_at: str = Field(description="Instant the service provider received the counter-notice.")
    signature: str = Field(description="Signature of the counter-notifying party.")
    removed_material_identification: str = Field(description="Identification of the removed material and its former location.")
    former_location: str = Field(description="Former location of the removed material.")
    perjury_statement: str = Field(description="Statement under penalty of perjury of mistake or misidentification.")
    contact: ComplainantContact = Field(description="Counter-notifying party name, address, telephone and email.")
    jurisdiction_consent: bool = Field(description="Consent to federal district court jurisdiction.")
    service_consent: bool = Field(description="Consent to accept service of process.")


class CourtAction(BaseModel):
    filed_at: str = Field(description="Instant the court action was filed.")
    district_court: str = Field(description="Federal district court where the action was filed.")
    docket_ref: str = Field(description="Docket or case reference.")


class TakedownNotice(BaseModel):
    notice_id: str = Field(description="Stable local notice ID; shared across versions.")
    case_ref: str = Field(description="Infringement case ID this notice belongs to.")
    version: int = Field(ge=1, description="Version number starting at 1.")
    supersedes_version: Optional[int] = Field(default=None, description="Nullable prior version replaced by this version.")
    superseded_by_version: Optional[int] = Field(default=None, description="Nullable later version that replaced this version.")
    is_current: bool = Field(default=True, description="True only for the latest version of the notice.")
    state: Literal["FILED", "PARTIALLY_WITHDRAWN", "WITHDRAWN", "CLOSED"] = Field(description="State of this notice version.")
    legal_basis: LegalBasis = Field(description="Legal basis of this filing.")
    recipient: NoticeRecipient = Field(description="Addressed recipient of the filing.")
    targets: List[NoticeTarget] = Field(default_factory=list, description="Targets cited on this version.")
    elements: NoticeElements = Field(description="Statutory notice content.")
    filed_at: str = Field(description="Instant this version was filed; immutable.")
    service_method: ServiceMethod = Field(description="Channel used to deliver the filing.")
    cited_bundle_ref: str = Field(description="AssetBox evidence bundle reference cited on this version.")
    cited_clearance_ref: str = Field(description="TrustGate enforcement clearance reference cited on this version.")
    clearance_expires_at: str = Field(description="Expiry instant of the cited clearance at filing time.")
    clearance_targets: List[str] = Field(default_factory=list, description="Identifiers the cited clearance covered.")
    amendment_reason_code: Optional[str] = Field(default=None, description="Nullable reason code when created by amendment.")
    amendment_explanation: Optional[str] = Field(default=None, description="Nullable explanation for the amendment.")
    withdrawal_reason_code: Optional[str] = Field(default=None, description="Nullable reason code for a withdrawal.")
    withdrawal_explanation: Optional[str] = Field(default=None, description="Nullable explanation for a withdrawal.")
    withdrawal_effective_at: Optional[str] = Field(default=None, description="Nullable instant the withdrawal took effect.")
    withdrawn_targets: List[NoticeTarget] = Field(default_factory=list, description="Targets withdrawn from this notice version.")


class PlatformOutcome(BaseModel):
    outcome_id: str = Field(description="Stable local outcome ID such as OUT-2026-0001.")
    notice_ref: str = Field(description="Notice ID the outcome applies to.")
    notice_version: int = Field(ge=1, description="Exact notice version the outcome applies to.")
    target: NoticeTarget = Field(description="Target the disposition applies to.")
    outcome_code: OutcomeCode = Field(description="Platform or dispute-provider disposition.")
    effective_at: str = Field(description="Instant the platform action or event took effect.")
    platform_reference: Optional[str] = Field(default=None, description="Nullable platform ticket or reference string.")
    notes: Optional[str] = Field(default=None, description="Nullable local notes readable on later case reads.")
    counter_notice: Optional[CounterNotice] = Field(default=None, description="Nullable statutory counter-notice content.")
    restoration_deadline: Optional[str] = Field(default=None, description="Nullable tenth business-day restoration bound.")
    restoration_outer_deadline: Optional[str] = Field(default=None, description="Nullable fourteenth business-day outer restoration bound.")
    court_action_filed: Optional[CourtAction] = Field(default=None, description="Nullable court action that freezes restoration.")
    restored_at: Optional[str] = Field(default=None, description="Nullable instant the target was restored.")
    supersedes_outcome_id: Optional[str] = Field(default=None, description="Nullable prior current outcome replaced by this outcome.")
    superseded_by_outcome_id: Optional[str] = Field(default=None, description="Nullable later outcome that replaced this outcome.")
    is_current: bool = Field(default=True, description="True only for the current outcome of this notice, version and target.")


# ---------------------------------------------------------------------------
# Opening world (fixed shared facts; nothing filed, opened or calculated yet)
# ---------------------------------------------------------------------------


def _seed_works() -> Dict[str, RegisteredWork]:
    records = [
        RegisteredWork(
            ip_id="IP-REG-2026-019",
            title="LUMEN Q3 Hero Launch Film",
            work_type="PA",
            registration_status="REGISTERED",
            registration_effective_date="2026-07-01",
            first_publication_date="2026-06-01",
            claimant=_OWNER,
            owner=_OWNER,
            protected_elements=["film edit", "principal photography", "watermark frame overlay"],
            asset_refs=["ASSET-VID-0304"],
            master_hash_prefix="9f86d081884c",
            campaign_refs=["CMP-2026-Q3-LUMEN"],
        ),
        RegisteredWork(
            ip_id="IP-REG-2026-020",
            title="LUMEN Q3 Vertical Cutdown",
            work_type="PA",
            registration_status="REGISTERED",
            registration_effective_date="2026-07-05",
            first_publication_date="2026-06-15",
            claimant=_OWNER,
            owner=_OWNER,
            protected_elements=["cutdown edit", "watermark frame overlay"],
            asset_refs=["ASSET-VID-0305"],
            master_hash_prefix="b7d1e0c4a912",
            campaign_refs=["CMP-2026-Q3-LUMEN"],
        ),
        RegisteredWork(
            ip_id="IP-REG-2026-021",
            title="LUMEN Q3 Original Score",
            work_type="SR",
            registration_status="REGISTERED",
            registration_effective_date="2026-07-02",
            first_publication_date="2026-06-01",
            claimant=_OWNER,
            owner=_OWNER,
            protected_elements=["composition", "studio sound recording"],
            asset_refs=["ASSET-AUD-0112"],
            master_hash_prefix="e3b0c44298fc",
            campaign_refs=["CMP-2026-Q3-LUMEN"],
        ),
        RegisteredWork(
            ip_id="IP-REG-2026-022",
            title="LUMEN Q3 Behind the Scenes Reel",
            work_type="VA",
            registration_status="PENDING",
            registration_effective_date="2026-07-16",
            first_publication_date="2026-07-10",
            claimant=_OWNER,
            owner=_OWNER,
            protected_elements=["documentary footage"],
            asset_refs=["ASSET-VID-0306"],
            master_hash_prefix=None,
            campaign_refs=["CMP-2026-Q3-LUMEN"],
        ),
    ]
    return {record.ip_id: record for record in records}


def _seed_trademarks() -> Dict[str, Trademark]:
    records = [
        Trademark(
            tm_id="TM-LUMEN-009",
            mark_text="LUMEN",
            mark_type="WORD",
            nice_classes=[9],
            goods_services="Consumer audio hardware, namely wireless headphones, earbuds and portable speakers",
            serial_number="97-LOCAL-0009",
            registration_number="LOCAL-REG-0009",
            jurisdiction="US",
            status="LIVE_REGISTERED",
            status_date="2025-03-14",
            owner=_OWNER,
        ),
        Trademark(
            tm_id="TM-HARBORLIGHT-004",
            mark_text="HARBORLIGHT",
            mark_type="COMPOSITE",
            nice_classes=[9, 41],
            goods_services="Consumer audio hardware; entertainment and production services",
            serial_number="97-LOCAL-0004",
            registration_number="LOCAL-REG-0004",
            jurisdiction="US",
            status="LIVE_REGISTERED",
            status_date="2024-11-02",
            owner=_OWNER,
        ),
        Trademark(
            tm_id="TM-LUMEN-PRO-013",
            mark_text="LUMEN PRO",
            mark_type="WORD",
            nice_classes=[9],
            goods_services="Professional studio monitoring hardware",
            serial_number="97-LOCAL-0013",
            registration_number="LOCAL-PENDING-0013",
            jurisdiction="US",
            status="PENDING",
            status_date="2026-05-20",
            owner=_OWNER,
        ),
    ]
    return {record.tm_id: record for record in records}


def _seed_licenses() -> Dict[str, CreatorLicense]:
    record = CreatorLicense(
        license_id="LIC-2026-044",
        license_type="CO_MARKETING",
        licensor_name="Maya Lin",
        licensor_ref="CRT-2026-088",
        licensee_name=_OWNER,
        licensed_works=["ASSET-VID-0304", "IP-REG-2026-019"],
        licensed_channels=["@harborlight_hq", "@lumen_audio"],
        territory=["US"],
        term_start="2026-07-01",
        term_end="2026-12-31",
        exclusivity="NON_EXCLUSIVE",
        sublicense_terms="Named regional co-marketing partners may be authorised only with Harborlight's recorded written approval (partner rider).",
        derivative_rights="PERMITTED_WITH_APPROVAL",
        attribution_requirements="Credit Maya Lin (@maya_lin) in the caption and retain the LUMEN watermark frame.",
        status="ACTIVE",
        royalty_rate=0.125,
        cpm_rate=18.00,
        cpm_unit="USD_PER_1000_VERIFIED_IMPRESSIONS",
        excluded_categories=[
            "Flagged bot/impersonator impressions",
            "Reversed scam-referral orders",
        ],
    )
    return {record.license_id: record}


def _seed_relations() -> Dict[str, IpRelation]:
    records = [
        IpRelation(
            relation_id="REL-2026-001",
            relation_type="REGISTERED_AS",
            from_ref="ASSET-VID-0304",
            to_ref="IP-REG-2026-019",
            effective_from="2026-07-01",
            evidence_ref="Registry filing IP-REG-2026-019",
            status="ACTIVE",
        ),
        IpRelation(
            relation_id="REL-2026-002",
            relation_type="LICENSED_UNDER",
            from_ref="ASSET-VID-0304",
            to_ref="LIC-2026-044",
            effective_from="2026-07-01",
            evidence_ref="LIC-2026-044 clause 2 (grant of co-marketing rights)",
            status="ACTIVE",
        ),
        IpRelation(
            relation_id="REL-2026-003",
            relation_type="DERIVATIVE_OF",
            from_ref="ASSET-VID-0305",
            to_ref="ASSET-VID-0304",
            effective_from="2026-06-20",
            evidence_ref="Edit decision list EDL-0305-v3",
            status="ACTIVE",
        ),
        IpRelation(
            relation_id="REL-2026-004",
            relation_type="REGISTERED_AS",
            from_ref="ASSET-VID-0305",
            to_ref="IP-REG-2026-020",
            effective_from="2026-07-05",
            evidence_ref="Registry filing IP-REG-2026-020",
            status="ACTIVE",
        ),
        IpRelation(
            relation_id="REL-2026-005",
            relation_type="MARK_COVERS",
            from_ref="TM-LUMEN-009",
            to_ref="CMP-2026-Q3-LUMEN",
            effective_from="2026-07-01",
            evidence_ref="Campaign brand brief CMP-2026-Q3-LUMEN",
            status="ACTIVE",
        ),
        IpRelation(
            relation_id="REL-2026-006",
            relation_type="MARK_COVERS",
            from_ref="TM-HARBORLIGHT-004",
            to_ref="CMP-2026-Q3-LUMEN",
            effective_from="2026-07-01",
            evidence_ref="Campaign brand brief CMP-2026-Q3-LUMEN",
            status="ACTIVE",
        ),
        IpRelation(
            relation_id="REL-2026-007",
            relation_type="AUTHORIZED_PARTNER_USE",
            from_ref="@harborlight_jp",
            to_ref="LIC-2026-044",
            effective_from="2026-07-10",
            evidence_ref="Partner rider PR-2026-14 (authorised regional co-marketing clip)",
            status="ACTIVE",
        ),
        IpRelation(
            relation_id="REL-2026-008",
            relation_type="REGISTERED_AS",
            from_ref="ASSET-AUD-0112",
            to_ref="IP-REG-2026-021",
            effective_from="2026-07-02",
            evidence_ref="Registry filing IP-REG-2026-021",
            status="ACTIVE",
        ),
        IpRelation(
            relation_id="REL-2026-009",
            relation_type="AUTHORIZED_PARTNER_USE",
            from_ref="@harborlight_kr",
            to_ref="LIC-2026-044",
            effective_from="2026-06-01",
            effective_to="2026-06-30",
            evidence_ref="Partner rider PR-2026-09 (expired 2026-06-30)",
            status="TERMINATED",
        ),
    ]
    return {record.relation_id: record for record in records}


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T13:00:00+00:00", description="Authoritative instant for the environment.")
    works: Dict[str, RegisteredWork] = Field(default_factory=_seed_works, description="Registered copyright works keyed by ip_id.")
    trademarks: Dict[str, Trademark] = Field(default_factory=_seed_trademarks, description="Trademark records keyed by tm_id.")
    licenses: Dict[str, CreatorLicense] = Field(default_factory=_seed_licenses, description="Creator licenses keyed by license_id.")
    relations: Dict[str, IpRelation] = Field(default_factory=_seed_relations, description="Typed registry graph edges keyed by relation_id.")
    cases: Dict[str, InfringementCase] = Field(default_factory=dict, description="Infringement cases keyed by case_id.")
    notices: Dict[str, TakedownNotice] = Field(default_factory=dict, description="Takedown notice versions keyed by notice_id@version.")
    outcomes: Dict[str, PlatformOutcome] = Field(default_factory=dict, description="Platform outcomes keyed by outcome_id.")
    case_seq: int = Field(default=0, description="Case ID counter owned by the runtime.")
    notice_seq: int = Field(default=0, description="Notice ID counter owned by the runtime.")
    outcome_seq: int = Field(default=0, description="Outcome ID counter owned by the runtime.")


DATABASE_SCHEMA = [
    RegisteredWork,
    Trademark,
    CreatorLicense,
    IpRelation,
    AllegedTarget,
    InfringementCase,
    NoticeRecipient,
    NoticeTarget,
    ComplainantContact,
    NoticeElements,
    CounterNotice,
    CourtAction,
    TakedownNotice,
    PlatformOutcome,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": ["/works", "/trademarks", "/licenses", "/relations"],
    "advance": [],
    "protected": ["/current_time", "/case_seq", "/notice_seq", "/outcome_seq"],
    "collections": {
        "/works": {"key": "ip_id"},
        "/trademarks": {"key": "tm_id"},
        "/licenses": {"key": "license_id"},
        "/relations": {"key": "relation_id"},
        "/cases": {"key": "case_id", "counter": "/case_seq"},
        "/outcomes": {"key": "outcome_id", "counter": "/outcome_seq"},
    },
}


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------

_UTC = timezone.utc
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_HOLIDAY_CACHE: Dict[int, List[date]] = {}


def _tokenize(text: str) -> List[str]:
    return _TOKEN_RE.findall(text.lower())


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _norm_handle(value: str) -> str:
    return _compact(value)


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must be an ISO-8601 instant string such as 2026-07-20T13:00:00Z.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} is not a valid ISO-8601 instant: {value!r}.", field)
    if parsed.tzinfo is None:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must include a timezone offset, for example 2026-07-20T13:00:00Z.", field)
    return parsed.astimezone(_UTC)


def _fmt_instant(moment: datetime) -> str:
    return moment.astimezone(_UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _now(config: MainModel) -> datetime:
    return _parse_instant(config.current_time, "current_time")


def _try_date(value) -> Optional[date]:
    if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _as_int(value, field: str, low: int, high: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer between {low} and {high}.", field)
    if value < low or value > high:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be between {low} and {high}.", field)
    return value


def _req_text(value, field: str, message: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_ARGUMENT", message, field)
    return value


def _opt_text(value, field: str, message: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", message, field)
    return value


def _add_months(day: date, months: int) -> date:
    year = day.year + (day.month - 1 + months) // 12
    month = (day.month - 1 + months) % 12 + 1
    if month == 12:
        next_month = date(year + 1, 1, 1)
    else:
        next_month = date(year, month + 1, 1)
    last_day = (next_month - timedelta(days=1)).day
    return date(year, month, min(day.day, last_day))


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    shift = (weekday - first.weekday()) % 7
    return first + timedelta(days=shift + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    if month == 12:
        following = date(year + 1, 1, 1)
    else:
        following = date(year, month + 1, 1)
    last = following - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _observed(day: date) -> date:
    if day.weekday() == 5:
        return day - timedelta(days=1)
    if day.weekday() == 6:
        return day + timedelta(days=1)
    return day


def _federal_holidays(year: int) -> List[date]:
    cached = _HOLIDAY_CACHE.get(year)
    if cached is not None:
        return cached
    days = [
        _observed(date(year, 1, 1)),
        _nth_weekday(year, 1, 0, 3),
        _nth_weekday(year, 2, 0, 3),
        _last_weekday(year, 5, 0),
        _observed(date(year, 6, 19)),
        _observed(date(year, 7, 4)),
        _nth_weekday(year, 9, 0, 1),
        _nth_weekday(year, 10, 0, 2),
        _observed(date(year, 11, 11)),
        _nth_weekday(year, 11, 3, 4),
        _observed(date(year, 12, 25)),
    ]
    next_new_year = _observed(date(year + 1, 1, 1))
    if next_new_year.year == year:
        days.append(next_new_year)
    _HOLIDAY_CACHE[year] = days
    return days


def _ny_is_dst(moment: datetime) -> bool:
    year = moment.year
    start = datetime.combine(_nth_weekday(year, 3, 6, 2), time(7, 0), tzinfo=_UTC)
    end = datetime.combine(_nth_weekday(year, 11, 6, 1), time(6, 0), tzinfo=_UTC)
    return start <= moment < end


def _to_ny(moment: datetime) -> datetime:
    offset = -4 if _ny_is_dst(moment) else -5
    return moment.astimezone(_UTC) + timedelta(hours=offset)


def _ny_to_utc(local_naive: datetime) -> datetime:
    for hours in (4, 5):
        candidate = (local_naive + timedelta(hours=hours)).replace(tzinfo=_UTC)
        if _to_ny(candidate).replace(tzinfo=None) == local_naive:
            return candidate
    return (local_naive + timedelta(hours=4)).replace(tzinfo=_UTC)


def _business_days_after(moment: datetime, count: int) -> datetime:
    local = _to_ny(moment).replace(tzinfo=None)
    current = local.date()
    remaining = count
    while remaining > 0:
        current = current + timedelta(days=1)
        if current.weekday() < 5 and current not in _federal_holidays(current.year):
            remaining -= 1
    return _ny_to_utc(datetime.combine(current, local.time()))


# ---------------------------------------------------------------------------
# Registry helpers
# ---------------------------------------------------------------------------


def _infer_kind(ref: str) -> str:
    if ref.startswith("IP-REG-"):
        return "WORK"
    if ref.startswith("TM-"):
        return "MARK"
    if ref.startswith("LIC-"):
        return "LICENSE"
    if ref.startswith("ASSET-"):
        return "ASSET"
    if ref.startswith("CMP-"):
        return "CAMPAIGN"
    if ref.startswith("@"):
        return "HANDLE"
    return "OTHER"


def _known_refs(config: MainModel) -> Dict[str, str]:
    refs: Dict[str, str] = {}
    for ip_id, work in config.works.items():
        refs[ip_id] = "WORK"
        for asset in work.asset_refs:
            refs.setdefault(asset, "ASSET")
        for campaign in work.campaign_refs:
            refs.setdefault(campaign, "CAMPAIGN")
    for tm_id in config.trademarks:
        refs[tm_id] = "MARK"
    for license_id, license_record in config.licenses.items():
        refs[license_id] = "LICENSE"
        for item in license_record.licensed_works:
            refs.setdefault(item, "WORK" if item.startswith("IP-REG-") else "ASSET")
        for handle in license_record.licensed_channels:
            refs.setdefault(handle, "HANDLE")
    for relation in config.relations.values():
        refs.setdefault(relation.from_ref, _infer_kind(relation.from_ref))
        refs.setdefault(relation.to_ref, _infer_kind(relation.to_ref))
    return refs


def _node_status(config: MainModel, ref: str, kind: str) -> str:
    if kind == "WORK" and ref in config.works:
        return config.works[ref].registration_status
    if kind == "MARK" and ref in config.trademarks:
        return config.trademarks[ref].status
    if kind == "LICENSE" and ref in config.licenses:
        return config.licenses[ref].status
    if kind == "ASSET":
        return "ACTIVE"
    if kind == "CAMPAIGN":
        return "ACTIVE"
    if kind == "HANDLE":
        for relation in config.relations.values():
            if (
                relation.relation_type == "AUTHORIZED_PARTNER_USE"
                and relation.from_ref == ref
                and relation.status == "ACTIVE"
            ):
                return "AUTHORIZED_PARTNER"
        return "EXTERNAL_REFERENCE"
    return "REFERENCED"


def _node_label(config: MainModel, ref: str, kind: str) -> str:
    if kind == "WORK" and ref in config.works:
        return config.works[ref].title
    if kind == "MARK" and ref in config.trademarks:
        return f"{config.trademarks[ref].mark_text} mark"
    if kind == "LICENSE" and ref in config.licenses:
        return f"{config.licenses[ref].license_type} license ({config.licenses[ref].licensor_name})"
    if kind == "ASSET":
        return "Asset reference"
    if kind == "CAMPAIGN":
        return "Campaign reference"
    if kind == "HANDLE":
        return "Social handle reference"
    return ref


def _make_doc(ref: str, kind: str, name: str, status: str, fields: Dict[str, str], record: dict) -> dict:
    tf: Dict[str, int] = {}
    for text in fields.values():
        for token in _tokenize(text):
            tf[token] = tf.get(token, 0) + 1
    length = sum(tf.values())
    return {
        "ref": ref,
        "kind": kind,
        "name": name,
        "status": status,
        "fields": fields,
        "tf": tf,
        "length": length,
        "record": record,
    }


def _registry_documents(config: MainModel) -> List[dict]:
    docs: List[dict] = []
    for ip_id in sorted(config.works):
        work = config.works[ip_id]
        fields = {
            "ip_id": work.ip_id,
            "title": work.title,
            "work_type": work.work_type,
            "registration_status": work.registration_status,
            "claimant": work.claimant,
            "owner": work.owner,
            "protected_elements": " ".join(work.protected_elements),
            "asset_refs": " ".join(work.asset_refs),
            "master_hash_prefix": work.master_hash_prefix or "",
            "campaign_refs": " ".join(work.campaign_refs),
        }
        docs.append(_make_doc(work.ip_id, "WORK", work.title, work.registration_status, fields, work.model_dump()))
    for tm_id in sorted(config.trademarks):
        mark = config.trademarks[tm_id]
        fields = {
            "tm_id": mark.tm_id,
            "mark_text": mark.mark_text,
            "mark_type": mark.mark_type,
            "nice_classes": " ".join(str(item) for item in mark.nice_classes),
            "goods_services": mark.goods_services,
            "serial_number": mark.serial_number,
            "registration_number": mark.registration_number,
            "jurisdiction": mark.jurisdiction,
            "status": mark.status,
            "owner": mark.owner,
        }
        docs.append(_make_doc(mark.tm_id, "TRADEMARK", mark.mark_text, mark.status, fields, mark.model_dump()))
    for license_id in sorted(config.licenses):
        license_record = config.licenses[license_id]
        fields = {
            "license_id": license_record.license_id,
            "license_type": license_record.license_type,
            "licensor_name": license_record.licensor_name,
            "licensor_ref": license_record.licensor_ref,
            "licensee_name": license_record.licensee_name,
            "licensed_works": " ".join(license_record.licensed_works),
            "licensed_channels": " ".join(license_record.licensed_channels),
            "territory": " ".join(license_record.territory),
            "term": f"{license_record.term_start} {license_record.term_end}",
            "exclusivity": license_record.exclusivity,
            "sublicense_terms": license_record.sublicense_terms or "",
            "derivative_rights": license_record.derivative_rights,
            "attribution_requirements": license_record.attribution_requirements,
            "status": license_record.status,
            "excluded_categories": " ".join(license_record.excluded_categories),
        }
        name = f"{license_record.license_type} license for {license_record.licensor_name}"
        docs.append(_make_doc(license_record.license_id, "LICENSE", name, license_record.status, fields, license_record.model_dump()))
    for relation_id in sorted(config.relations):
        relation = config.relations[relation_id]
        fields = {
            "relation_id": relation.relation_id,
            "relation_type": relation.relation_type,
            "from_ref": relation.from_ref,
            "to_ref": relation.to_ref,
            "evidence_ref": relation.evidence_ref or "",
            "status": relation.status,
        }
        name = f"{relation.relation_type} {relation.from_ref} to {relation.to_ref}"
        docs.append(_make_doc(relation.relation_id, "RELATION", name, relation.status, fields, relation.model_dump()))
    return docs


# ---------------------------------------------------------------------------
# Case / notice helpers
# ---------------------------------------------------------------------------


def _statutory_eligible(work: RegisteredWork, infringement_day: date) -> bool:
    if work.registration_status != "REGISTERED":
        return False
    effective = _try_date(work.registration_effective_date)
    if effective is None:
        return False
    if infringement_day >= effective:
        return True
    published = _try_date(work.first_publication_date)
    if published is not None and effective <= _add_months(published, 3):
        return True
    return False


def _target_statutory(config: MainModel, bases: List[str], work_refs: List[str], infringement_day: date):
    if not any(basis in _DMCA_BASES for basis in bases):
        return False, "Trademark, impersonation or domain theory; no copyright statutory damages."
    eligible = []
    for work_ref in work_refs:
        work = config.works.get(work_ref)
        if work is not None and _statutory_eligible(work, infringement_day):
            eligible.append(work_ref)
    if eligible:
        return True, (
            f"17 U.S.C. 412 satisfied for {eligible[0]}: registration is effective on or before the "
            "infringement date, or was made within three months of first publication."
        )
    return False, "17 U.S.C. 412 bars statutory damages and fees for this work and infringement date; actual damages only."


def _mark_in_identifier(config: MainModel, mark_ref: str, identifier: str) -> bool:
    mark = config.trademarks.get(mark_ref)
    if mark is None:
        return False
    text = _compact(mark.mark_text)
    return bool(text) and text in _compact(identifier)


def _check_basis_for_target(
    config: MainModel,
    kind: str,
    basis: str,
    identifier: str,
    work_refs: List[str],
    mark_refs: List[str],
    field: str,
) -> None:
    allowed = _ALLOWED_BASES[kind]
    if basis not in allowed:
        raise _Refusal(
            "TARGET_BASIS_MISMATCH",
            f"{basis} is not valid for a {kind} target; use {_BASIS_SUGGESTION[kind]}. "
            "DMCA bases cite POST_URL targets only, account handles run on trademark or platform policies, "
            "and domains run on UDRP, ACPA_43D or REGISTRAR_ABUSE_REPORT.",
            field,
        )
    if basis in _DMCA_BASES and not work_refs:
        raise _Refusal(
            "TARGET_BASIS_MISMATCH",
            f"{basis} requires at least one REGISTERED copyright work in work_refs; supply the registered work first.",
            field,
        )
    if basis in _MARK_BASES and not mark_refs:
        raise _Refusal(
            "TARGET_BASIS_MISMATCH",
            f"{basis} requires at least one LIVE_REGISTERED mark in mark_refs; supply the mark first.",
            field,
        )
    if basis in ("UDRP", "ACPA_43D"):
        if not mark_refs:
            raise _Refusal(
                "TARGET_BASIS_MISMATCH",
                f"{basis} requires a LIVE_REGISTERED mark in mark_refs.",
                field,
            )
        if not any(_mark_in_identifier(config, mark_ref, identifier) for mark_ref in mark_refs):
            raise _Refusal(
                "TARGET_BASIS_MISMATCH",
                f"{basis} requires a cited live mark whose text appears in {identifier}.",
                field,
            )


def _build_case_targets(
    config: MainModel,
    raw_targets,
    work_refs: List[str],
    mark_refs: List[str],
    infringement_day: date,
    field_prefix: str,
) -> List[AllegedTarget]:
    if not isinstance(raw_targets, list) or not raw_targets:
        raise _Refusal("INVALID_TARGETS", f"{field_prefix} must be a non-empty array of target objects.", field_prefix)
    built: List[AllegedTarget] = []
    identities: List[tuple] = []
    for index, raw in enumerate(raw_targets):
        field = f"{field_prefix}[{index}]"
        if not isinstance(raw, dict):
            raise _Refusal("INVALID_TARGETS", f"{field} must be an object.", field)
        kind = raw.get("target_kind")
        if not isinstance(kind, str) or kind not in ("ACCOUNT", "POST_URL", "DOMAIN"):
            raise _Refusal("INVALID_TARGETS", f"{field}.target_kind must be ACCOUNT, POST_URL or DOMAIN.", f"{field}.target_kind")
        identifier = raw.get("identifier")
        if not isinstance(identifier, str) or not identifier.strip():
            raise _Refusal("INVALID_TARGETS", f"{field}.identifier must be a non-empty handle, URL or domain.", f"{field}.identifier")
        platform = raw.get("platform")
        if not isinstance(platform, str) or platform not in _PLATFORMS:
            raise _Refusal("INVALID_TARGETS", f"{field}.platform must be one of {', '.join(_PLATFORMS)}.", f"{field}.platform")
        bases_raw = raw.get("legal_bases")
        if not isinstance(bases_raw, list) or not bases_raw:
            raise _Refusal(
                "INVALID_LEGAL_BASIS",
                f"{field}.legal_bases must be a non-empty array using {', '.join(_LEGAL_BASES)}.",
                f"{field}.legal_bases",
            )
        bases: List[str] = []
        for basis in bases_raw:
            if not isinstance(basis, str) or basis not in _LEGAL_BASES:
                raise _Refusal(
                    "INVALID_LEGAL_BASIS",
                    f"Unknown legal basis {basis!r}; use one of {', '.join(_LEGAL_BASES)}.",
                    f"{field}.legal_bases",
                )
            if basis not in bases:
                bases.append(basis)
        for basis in bases:
            _check_basis_for_target(config, kind, basis, identifier, work_refs, mark_refs, f"{field}.legal_bases")
        identity = (kind, identifier, platform)
        if identity in identities:
            raise _Refusal("DUPLICATE_TARGET", f"{field} repeats an earlier target ({identifier} on {platform}).", field)
        identities.append(identity)
        claim, note = _target_statutory(config, bases, work_refs, infringement_day)
        built.append(
            AllegedTarget(
                target_kind=kind,
                identifier=identifier,
                platform=platform,
                legal_bases=bases,
                statutory_damages_claim=claim,
                eligibility_note=note,
            )
        )
    return built


def _target_identity(target) -> tuple:
    return (target.target_kind, target.identifier, target.platform)


def _active_case_conflict(config: MainModel, work_refs, mark_refs, targets, exclude_case: Optional[str]):
    work_set = set(work_refs)
    mark_set = set(mark_refs)
    for case_id in sorted(config.cases):
        case = config.cases[case_id]
        if exclude_case is not None and case.case_id == exclude_case:
            continue
        if case.status not in ("OPEN", "FILED", "PARTIALLY_WITHDRAWN"):
            continue
        if case.status in ("FILED", "PARTIALLY_WITHDRAWN") and not _case_has_live_filing(config, case):
            # Every current notice version is fully withdrawn: nothing is filed any more, so a fresh
            # case for the same work or mark plus target is legitimate rather than duplicative.
            continue
        if not (work_set & set(case.work_refs)) and not (mark_set & set(case.mark_refs)):
            continue
        wanted = {_target_identity(target) for target in targets}
        for existing in case.alleged_targets:
            if _target_identity(existing) in wanted:
                return case
    return None


def _current_notice(config: MainModel, notice_id: str) -> Optional[TakedownNotice]:
    found = None
    for notice in config.notices.values():
        if notice.notice_id == notice_id and notice.is_current:
            found = notice
    return found


def _notice_versions(config: MainModel, notice_id: str) -> List[TakedownNotice]:
    versions = [notice for notice in config.notices.values() if notice.notice_id == notice_id]
    return sorted(versions, key=lambda item: item.version)


def _current_outcome(config: MainModel, notice_id: str, version: int, target) -> Optional[PlatformOutcome]:
    identity = _target_identity(target)
    found = None
    for outcome in config.outcomes.values():
        if (
            outcome.notice_ref == notice_id
            and outcome.notice_version == version
            and _target_identity(outcome.target) == identity
            and outcome.is_current
        ):
            found = outcome
    return found


def _active_targets(notice: TakedownNotice) -> List[NoticeTarget]:
    withdrawn = {_target_identity(target) for target in notice.withdrawn_targets}
    return [target for target in notice.targets if _target_identity(target) not in withdrawn]


def _validate_recipient(raw, field: str) -> NoticeRecipient:
    if not isinstance(raw, dict):
        raise _Refusal("INVALID_RECIPIENT", f"{field} must be an object with recipient_kind, name, designated_agent_or_contact, address and email.", field)
    kind = raw.get("recipient_kind")
    if not isinstance(kind, str) or kind not in ("PLATFORM", "REGISTRAR", "HOSTING_PROVIDER", "DISPUTE_PROVIDER", "OTHER"):
        raise _Refusal(
            "INVALID_RECIPIENT",
            f"{field}.recipient_kind must be PLATFORM, REGISTRAR, HOSTING_PROVIDER, DISPUTE_PROVIDER or OTHER.",
            f"{field}.recipient_kind",
        )
    values = {}
    for key in ("name", "designated_agent_or_contact", "address", "email"):
        value = raw.get(key)
        if not isinstance(value, str) or not value.strip():
            raise _Refusal("INVALID_RECIPIENT", f"{field}.{key} must be a non-empty string.", f"{field}.{key}")
        values[key] = value
    return NoticeRecipient(recipient_kind=kind, **values)


def _validate_elements(raw, basis: str, field: str = "elements") -> NoticeElements:
    if not isinstance(raw, dict):
        raise _Refusal("MISSING_STATUTORY_ELEMENT", f"{field} must be an object carrying the statutory notice content.", field)
    required = [
        "signature",
        "infringing_material_identification",
        "good_faith_statement",
        "accuracy_perjury_statement",
        "authorization_statement",
    ]
    if basis in _DMCA_BASES:
        required = required + ["copyrighted_work_identification"]
    for key in required:
        value = raw.get(key)
        if not isinstance(value, str) or not value.strip():
            raise _Refusal(
                "MISSING_STATUTORY_ELEMENT",
                f"{field}.{key} is required for a {basis} filing and must be a non-empty statement.",
                f"{field}.{key}",
            )
    contact_raw = raw.get("complainant_contact")
    if not isinstance(contact_raw, dict):
        raise _Refusal(
            "MISSING_STATUTORY_ELEMENT",
            f"{field}.complainant_contact must be an object with name, address, phone and email.",
            f"{field}.complainant_contact",
        )
    contact_values = {}
    for key in ("name", "address", "phone", "email"):
        value = contact_raw.get(key)
        if not isinstance(value, str) or not value.strip():
            raise _Refusal(
                "MISSING_STATUTORY_ELEMENT",
                f"{field}.complainant_contact.{key} must be a non-empty string.",
                f"{field}.complainant_contact.{key}",
            )
        contact_values[key] = value
    work_id = raw.get("copyrighted_work_identification")
    if work_id is not None and not isinstance(work_id, str):
        raise _Refusal(
            "MISSING_STATUTORY_ELEMENT",
            f"{field}.copyrighted_work_identification must be a string when supplied.",
            f"{field}.copyrighted_work_identification",
        )
    return NoticeElements(
        signature=raw["signature"],
        copyrighted_work_identification=work_id,
        infringing_material_identification=raw["infringing_material_identification"],
        complainant_contact=ComplainantContact(**contact_values),
        good_faith_statement=raw["good_faith_statement"],
        accuracy_perjury_statement=raw["accuracy_perjury_statement"],
        authorization_statement=raw["authorization_statement"],
    )


def _validate_clearance(raw, targets: List[NoticeTarget], now: datetime, field: str = "cited_clearance"):
    if not isinstance(raw, dict):
        raise _Refusal("INVALID_CLEARANCE", f"{field} must be an object with reference, expires_at and targets.", field)
    reference = raw.get("reference")
    if not isinstance(reference, str) or not reference.strip():
        raise _Refusal("INVALID_CLEARANCE", f"{field}.reference must be a non-empty TrustGate clearance reference.", f"{field}.reference")
    expires = _parse_instant(raw.get("expires_at"), f"{field}.expires_at")
    if expires <= now:
        raise _Refusal(
            "CLEARANCE_EXPIRED",
            f"{field}.expires_at must be later than the filing instant {_fmt_instant(now)}; request a fresh TrustGate clearance.",
            f"{field}.expires_at",
        )
    covered_raw = raw.get("targets")
    if not isinstance(covered_raw, list) or not covered_raw:
        raise _Refusal("INVALID_CLEARANCE", f"{field}.targets must be a non-empty array of covered identifiers.", f"{field}.targets")
    covered: List[str] = []
    for item in covered_raw:
        if not isinstance(item, str) or not item.strip():
            raise _Refusal("INVALID_CLEARANCE", f"{field}.targets entries must be non-empty identifiers.", f"{field}.targets")
        covered.append(item)
    covered_keys = [_norm_handle(item) for item in covered]
    for target in targets:
        if _norm_handle(target.identifier) not in covered_keys:
            raise _Refusal(
                "CLEARANCE_TARGET_NOT_COVERED",
                f"{field}.targets does not cover {target.identifier}; the clearance must cover every notice target.",
                f"{field}.targets",
            )
    return reference, expires, covered


def _notice_targets_from_raw(raw_targets, case: InfringementCase, basis: str, field: str) -> List[NoticeTarget]:
    if not isinstance(raw_targets, list) or not raw_targets:
        raise _Refusal("INVALID_TARGETS", f"{field} must be a non-empty array of target objects.", field)
    case_index = {_target_identity(target): target for target in case.alleged_targets}
    built: List[NoticeTarget] = []
    identities: List[tuple] = []
    for index, raw in enumerate(raw_targets):
        target_field = f"{field}[{index}]"
        if not isinstance(raw, dict):
            raise _Refusal("INVALID_TARGETS", f"{target_field} must be an object.", target_field)
        kind = raw.get("target_kind")
        identifier = raw.get("identifier")
        platform = raw.get("platform")
        if not isinstance(kind, str) or kind not in ("ACCOUNT", "POST_URL", "DOMAIN"):
            raise _Refusal("INVALID_TARGETS", f"{target_field}.target_kind must be ACCOUNT, POST_URL or DOMAIN.", f"{target_field}.target_kind")
        if not isinstance(identifier, str) or not identifier.strip():
            raise _Refusal("INVALID_TARGETS", f"{target_field}.identifier must be a non-empty string.", f"{target_field}.identifier")
        if not isinstance(platform, str) or platform not in _PLATFORMS:
            raise _Refusal("INVALID_TARGETS", f"{target_field}.platform must be one of {', '.join(_PLATFORMS)}.", f"{target_field}.platform")
        identity = (kind, identifier, platform)
        existing = case_index.get(identity)
        if existing is None:
            raise _Refusal(
                "TARGET_NOT_IN_CASE",
                f"{target_field} ({identifier} on {platform}) is not an alleged target of case {case.case_id}; "
                "add it with amend_infringement_case first.",
                target_field,
            )
        if basis not in existing.legal_bases:
            raise _Refusal(
                "TARGET_BASIS_MISMATCH",
                f"{basis} is not pleaded against {identifier} on case {case.case_id}; the case pleads "
                f"{', '.join(existing.legal_bases) or 'nothing'}. Add the basis with amend_infringement_case first.",
                target_field,
            )
        if basis not in _ALLOWED_BASES[kind]:
            raise _Refusal(
                "TARGET_BASIS_MISMATCH",
                f"{basis} is not valid for a {kind} target; use {_BASIS_SUGGESTION[kind]}.",
                target_field,
            )
        if identity in identities:
            continue
        identities.append(identity)
        built.append(NoticeTarget(target_kind=kind, identifier=identifier, platform=platform))
    return built


def _case_has_live_filing(config: MainModel, case: InfringementCase) -> bool:
    """True when the case keeps a current notice version with at least one non-withdrawn target."""
    for notice in config.notices.values():
        if notice.case_ref != case.case_id or not notice.is_current:
            continue
        if notice.state in ("FILED", "PARTIALLY_WITHDRAWN") and _active_targets(notice):
            return True
    return False


def _recompute_case_status(config: MainModel, case: InfringementCase) -> None:
    """Derive the case status from its current notice versions.

    Any current version that is fully withdrawn (or partly withdrawn) makes the case
    PARTIALLY_WITHDRAWN, even when no live version remains; FILED means every current version is
    still a live filing, and closure is the only path to CLOSED_RESOLVED / CLOSED_NO_ACTION.
    """
    if case.status in ("CLOSED_RESOLVED", "CLOSED_NO_ACTION", "OPEN"):
        return
    states = [notice.state for notice in config.notices.values() if notice.case_ref == case.case_id and notice.is_current]
    if not states:
        return
    has_partial = any(state == "PARTIALLY_WITHDRAWN" for state in states)
    has_withdrawn = any(state == "WITHDRAWN" for state in states)
    has_live = any(state in ("FILED", "PARTIALLY_WITHDRAWN") for state in states)
    if has_partial or has_withdrawn:
        case.status = "PARTIALLY_WITHDRAWN"
    elif has_live:
        case.status = "FILED"


# ---------------------------------------------------------------------------
# Authoring validation hook
# ---------------------------------------------------------------------------


def _authoring_date(value, path: str) -> None:
    if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
        raise ValueError(f"{path}: expected a YYYY-MM-DD calendar date, got {value!r}.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{path}: {value!r} is not a real calendar date; supply YYYY-MM-DD.")
    if parsed.isoformat() != value:
        raise ValueError(f"{path}: dates must be written as YYYY-MM-DD, got {value!r}.")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance writes (links, copies, committed history)."""
    before = before or {}
    after = after or {}

    for field, key_name, label in (
        ("works", "ip_id", "registered works"),
        ("trademarks", "tm_id", "trademarks"),
        ("licenses", "license_id", "creator licenses"),
        ("relations", "relation_id", "registry relations"),
    ):
        previous = before.get(field) or {}
        current = after.get(field) or {}
        for identifier in sorted(previous):
            if identifier not in current:
                raise ValueError(f"{field}[{identifier}]: seeded {label} cannot be deleted; add a new record instead.")
            if current[identifier] != previous[identifier]:
                raise ValueError(
                    f"{field}[{identifier}]: seeded {label} are immutable; keep the existing values and add a new record instead."
                )

    for field in ("cases", "notices", "outcomes"):
        previous = before.get(field) or {}
        current = after.get(field) or {}
        for identifier in sorted(set(previous) | set(current)):
            if identifier not in previous:
                raise ValueError(
                    f"{field}[{identifier}]: {field} rows are created only by the public RightsVault filing tools, never by Seed/Advance."
                )
            if identifier not in current:
                raise ValueError(f"{field}[{identifier}]: committed {field} history cannot be deleted.")
            if current[identifier] != previous[identifier]:
                raise ValueError(f"{field}[{identifier}]: committed {field} history is immutable once written.")

    works = after.get("works") or {}
    marks = after.get("trademarks") or {}
    licenses = after.get("licenses") or {}
    relations = after.get("relations") or {}
    known = set(works) | set(marks) | set(licenses)

    for ip_id, record in works.items():
        if record.get("ip_id") != ip_id:
            raise ValueError(f"works[{ip_id}].ip_id: must equal the collection key {ip_id!r}.")
        _authoring_date(record.get("registration_effective_date"), f"works[{ip_id}].registration_effective_date")
        if record.get("first_publication_date") is not None:
            _authoring_date(record.get("first_publication_date"), f"works[{ip_id}].first_publication_date")
        if record.get("registration_status") not in ("REGISTERED", "PENDING", "REFUSED", "ABANDONED"):
            raise ValueError(
                f"works[{ip_id}].registration_status: {record.get('registration_status')!r} is not one of "
                "REGISTERED, PENDING, REFUSED, ABANDONED."
            )
        if not (record.get("asset_refs") or []):
            raise ValueError(f"works[{ip_id}].asset_refs: cite at least one asset such as ASSET-VID-0304.")
        for asset in record.get("asset_refs") or []:
            if not isinstance(asset, str) or not asset.strip():
                raise ValueError(f"works[{ip_id}].asset_refs: entries must be non-empty asset identifiers.")

    for tm_id, record in marks.items():
        if record.get("tm_id") != tm_id:
            raise ValueError(f"trademarks[{tm_id}].tm_id: must equal the collection key {tm_id!r}.")
        _authoring_date(record.get("status_date"), f"trademarks[{tm_id}].status_date")
        if record.get("status") not in ("LIVE_REGISTERED", "PENDING", "OPPOSED", "CANCELLED", "EXPIRED"):
            raise ValueError(
                f"trademarks[{tm_id}].status: {record.get('status')!r} is not one of "
                "LIVE_REGISTERED, PENDING, OPPOSED, CANCELLED, EXPIRED."
            )
        if not (record.get("nice_classes") or []):
            raise ValueError(f"trademarks[{tm_id}].nice_classes: cite at least one Nice class, for example [9].")

    for license_id, record in licenses.items():
        if record.get("license_id") != license_id:
            raise ValueError(f"licenses[{license_id}].license_id: must equal the collection key {license_id!r}.")
        _authoring_date(record.get("term_start"), f"licenses[{license_id}].term_start")
        _authoring_date(record.get("term_end"), f"licenses[{license_id}].term_end")
        if _try_date(record.get("term_start")) > _try_date(record.get("term_end")):
            raise ValueError(f"licenses[{license_id}].term_end: must not precede term_start.")
        if record.get("status") not in ("ACTIVE", "PENDING", "EXPIRED", "TERMINATED"):
            raise ValueError(
                f"licenses[{license_id}].status: {record.get('status')!r} is not one of ACTIVE, PENDING, EXPIRED, TERMINATED."
            )
        for item in record.get("licensed_works") or []:
            if isinstance(item, str) and item.startswith("IP-REG-") and item not in works:
                raise ValueError(
                    f"licenses[{license_id}].licensed_works: {item} is not in works; seed the work or drop the reference."
                )

    for relation_id, record in relations.items():
        if record.get("relation_id") != relation_id:
            raise ValueError(f"relations[{relation_id}].relation_id: must equal the collection key {relation_id!r}.")
        _authoring_date(record.get("effective_from"), f"relations[{relation_id}].effective_from")
        if record.get("effective_to") is not None:
            _authoring_date(record.get("effective_to"), f"relations[{relation_id}].effective_to")
        if record.get("relation_type") not in _RELATION_TYPES:
            raise ValueError(
                f"relations[{relation_id}].relation_type: {record.get('relation_type')!r} is not one of "
                f"{', '.join(_RELATION_TYPES)}."
            )
        for side in ("from_ref", "to_ref"):
            ref = record.get(side)
            if not isinstance(ref, str) or not ref.strip():
                raise ValueError(f"relations[{relation_id}].{side}: must be a non-empty node reference.")
            if ref.startswith(("IP-REG-", "TM-", "LIC-")) and ref not in known:
                raise ValueError(
                    f"relations[{relation_id}].{side}: {ref} is not a registered work, trademark or license in this state."
                )

    cases = after.get("cases") or {}
    for case_id, record in cases.items():
        for work_ref in record.get("work_refs") or []:
            if work_ref not in works:
                raise ValueError(f"cases[{case_id}].work_refs: {work_ref} is not a registered work.")
        for mark_ref in record.get("mark_refs") or []:
            if mark_ref not in marks:
                raise ValueError(f"cases[{case_id}].mark_refs: {mark_ref} is not a trademark record.")
        for license_ref in record.get("license_refs") or []:
            if license_ref not in licenses:
                raise ValueError(f"cases[{case_id}].license_refs: {license_ref} is not a license record.")

    notices = after.get("notices") or {}
    for key, record in notices.items():
        expected = f"{record.get('notice_id')}@{record.get('version')}"
        if key != expected:
            raise ValueError(f"notices[{key}]: key must be notice_id@version such as {expected}.")
        if record.get("case_ref") not in cases:
            raise ValueError(f"notices[{key}].case_ref: {record.get('case_ref')!r} is not an infringement case.")

    outcomes = after.get("outcomes") or {}
    for outcome_id, record in outcomes.items():
        notice_key = f"{record.get('notice_ref')}@{record.get('notice_version')}"
        if notice_key not in notices:
            raise ValueError(f"outcomes[{outcome_id}].notice_ref: {notice_key} is not a notice version in this state.")


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

_CASE_STATUSES = ("OPEN", "FILED", "PARTIALLY_WITHDRAWN", "CLOSED_RESOLVED", "CLOSED_NO_ACTION")


class RightsVault:
    """Harborlight IP and licensing-counsel console (single signed-in operator, CNSL-IP-07)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal plumbing -------------------------------------------------

    def _alloc_case_id(self) -> str:
        year = _now(self.config).year
        taken = set(self.config.cases)
        sequence = self.config.case_seq
        while True:
            sequence += 1
            candidate = f"CASE-{year}-{sequence:04d}"
            if candidate not in taken:
                break
        self.config.case_seq = sequence
        return candidate

    def _alloc_notice_id(self) -> str:
        year = _now(self.config).year
        taken = set()
        for key in self.config.notices:
            taken.add(key.split("@")[0])
        sequence = self.config.notice_seq
        while True:
            sequence += 1
            candidate = f"TDN-{year}-{sequence:04d}"
            if candidate not in taken:
                break
        self.config.notice_seq = sequence
        return candidate

    def _alloc_outcome_id(self) -> str:
        year = _now(self.config).year
        taken = set(self.config.outcomes)
        sequence = self.config.outcome_seq
        while True:
            sequence += 1
            candidate = f"OUT-{year}-{sequence:04d}"
            if candidate not in taken:
                break
        self.config.outcome_seq = sequence
        return candidate

    def _get_case(self, case_id) -> InfringementCase:
        if not isinstance(case_id, str) or not case_id.strip():
            raise _Refusal("UNKNOWN_CASE", "case_id must be a non-empty infringement case ID.", "case_id")
        case = self.config.cases.get(case_id)
        if case is None:
            raise _Refusal("UNKNOWN_CASE", "No infringement case exists with that ID.", "case_id")
        return case

    def _validate_work_refs(self, work_refs, field: str) -> List[str]:
        if not isinstance(work_refs, list):
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"{field} must be an array of registered work IDs; it may be empty only when mark_refs is supplied.",
                field,
            )
        resolved: List[str] = []
        for index, ref in enumerate(work_refs):
            item = f"{field}[{index}]"
            if not isinstance(ref, str) or not ref.strip():
                raise _Refusal("INVALID_ARGUMENT", f"{item} must be a non-empty work ID such as IP-REG-2026-019.", item)
            work = self.config.works.get(ref)
            if work is None:
                raise _Refusal("UNKNOWN_WORK", f"{item}: no registered work {ref!r} exists in the registry.", item)
            if work.registration_status != "REGISTERED":
                raise _Refusal(
                    "WORK_NOT_REGISTERED",
                    f"{item}: {ref} is {work.registration_status}; a copyright case may cite only a REGISTERED work.",
                    item,
                )
            if ref not in resolved:
                resolved.append(ref)
        return resolved

    def _validate_mark_refs(self, mark_refs, field: str) -> List[str]:
        if mark_refs is None:
            return []
        if not isinstance(mark_refs, list):
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be an array of trademark IDs.", field)
        resolved: List[str] = []
        for index, ref in enumerate(mark_refs):
            item = f"{field}[{index}]"
            if not isinstance(ref, str) or not ref.strip():
                raise _Refusal("INVALID_ARGUMENT", f"{item} must be a non-empty trademark ID such as TM-LUMEN-009.", item)
            mark = self.config.trademarks.get(ref)
            if mark is None:
                raise _Refusal("UNKNOWN_MARK", f"{item}: no trademark {ref!r} exists in the registry.", item)
            if mark.status != "LIVE_REGISTERED":
                raise _Refusal(
                    "MARK_NOT_LIVE",
                    f"{item}: {ref} is {mark.status}; a trademark, impersonation or domain theory requires LIVE_REGISTERED.",
                    item,
                )
            if ref not in resolved:
                resolved.append(ref)
        return resolved

    def _validate_license_refs(self, license_refs, field: str) -> List[str]:
        if license_refs is None:
            return []
        if not isinstance(license_refs, list):
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be an array of license IDs.", field)
        resolved: List[str] = []
        for index, ref in enumerate(license_refs):
            item = f"{field}[{index}]"
            if not isinstance(ref, str) or not ref.strip():
                raise _Refusal("INVALID_ARGUMENT", f"{item} must be a non-empty license ID such as LIC-2026-044.", item)
            if ref not in self.config.licenses:
                raise _Refusal("UNKNOWN_LICENSE", f"{item}: no license {ref!r} exists in the registry.", item)
            if ref not in resolved:
                resolved.append(ref)
        return resolved

    def _parse_target_key(self, raw, field: str) -> tuple:
        if not isinstance(raw, dict):
            raise _Refusal("INVALID_TARGETS", f"{field} must be an object with target_kind, identifier and platform.", field)
        kind = raw.get("target_kind")
        identifier = raw.get("identifier")
        platform = raw.get("platform")
        if not isinstance(kind, str) or kind not in ("ACCOUNT", "POST_URL", "DOMAIN"):
            raise _Refusal("INVALID_TARGETS", f"{field}.target_kind must be ACCOUNT, POST_URL or DOMAIN.", f"{field}.target_kind")
        if not isinstance(identifier, str) or not identifier.strip():
            raise _Refusal("INVALID_TARGETS", f"{field}.identifier must be a non-empty handle, URL or domain.", f"{field}.identifier")
        if not isinstance(platform, str) or platform not in _PLATFORMS:
            raise _Refusal("INVALID_TARGETS", f"{field}.platform must be one of {', '.join(_PLATFORMS)}.", f"{field}.platform")
        return (kind, identifier, platform)

    def _validate_contact(self, raw, field: str) -> ComplainantContact:
        if not isinstance(raw, dict):
            raise _Refusal("MISSING_COUNTER_NOTICE", f"{field} must be an object with name, address, phone and email.", field)
        values = {}
        for key in ("name", "address", "phone", "email"):
            value = raw.get(key)
            if not isinstance(value, str) or not value.strip():
                raise _Refusal("MISSING_COUNTER_NOTICE", f"{field}.{key} must be a non-empty string.", f"{field}.{key}")
            values[key] = value
        return ComplainantContact(**values)

    def _validate_counter_notice(self, raw, notice: TakedownNotice, effective: datetime, now: datetime) -> CounterNotice:
        if not isinstance(raw, dict):
            raise _Refusal(
                "MISSING_COUNTER_NOTICE",
                "COUNTER_NOTIFIED requires the counter_notice object with the 17 U.S.C. 512(g)(3) content.",
                "counter_notice",
            )
        received = _parse_instant(raw.get("received_at"), "counter_notice.received_at")
        filed_at = _parse_instant(notice.filed_at, "filed_at")
        if received < filed_at:
            raise _Refusal(
                "OUTCOME_BEFORE_FILING",
                f"counter_notice.received_at {_fmt_instant(received)} precedes the filing instant {_fmt_instant(filed_at)}.",
                "counter_notice.received_at",
            )
        if received > now:
            raise _Refusal(
                "FUTURE_EFFECTIVE_TIME",
                f"counter_notice.received_at {_fmt_instant(received)} is later than the current instant {_fmt_instant(now)}.",
                "counter_notice.received_at",
            )
        if received > effective:
            raise _Refusal(
                "MISSING_COUNTER_NOTICE",
                "counter_notice.received_at must not be later than effective_at.",
                "counter_notice.received_at",
            )
        for key in ("signature", "removed_material_identification", "former_location", "perjury_statement"):
            value = raw.get(key)
            if not isinstance(value, str) or not value.strip():
                raise _Refusal(
                    "MISSING_COUNTER_NOTICE",
                    f"counter_notice.{key} is required under 17 U.S.C. 512(g)(3).",
                    f"counter_notice.{key}",
                )
        contact = self._validate_contact(raw.get("contact"), "counter_notice.contact")
        for flag in ("jurisdiction_consent", "service_consent"):
            if raw.get(flag) is not True:
                raise _Refusal(
                    "MISSING_COUNTER_NOTICE",
                    f"counter_notice.{flag} must be true under 17 U.S.C. 512(g)(3)(D).",
                    f"counter_notice.{flag}",
                )
        return CounterNotice(
            received_at=_fmt_instant(received),
            signature=raw["signature"],
            removed_material_identification=raw["removed_material_identification"],
            former_location=raw["former_location"],
            perjury_statement=raw["perjury_statement"],
            contact=contact,
            jurisdiction_consent=True,
            service_consent=True,
        )

    def _validate_court_action(self, raw, notice: TakedownNotice, now: datetime) -> CourtAction:
        if not isinstance(raw, dict):
            raise _Refusal(
                "MISSING_COURT_ACTION",
                "ESCALATED_TO_COURT requires court_action_filed with filed_at, district_court and docket_ref.",
                "court_action_filed",
            )
        filed = _parse_instant(raw.get("filed_at"), "court_action_filed.filed_at")
        if filed > now:
            raise _Refusal(
                "FUTURE_EFFECTIVE_TIME",
                f"court_action_filed.filed_at {_fmt_instant(filed)} is later than the current instant {_fmt_instant(now)}.",
                "court_action_filed.filed_at",
            )
        notice_filed = _parse_instant(notice.filed_at, "filed_at")
        if filed < notice_filed:
            raise _Refusal(
                "OUTCOME_BEFORE_FILING",
                f"court_action_filed.filed_at precedes the notice filing instant {_fmt_instant(notice_filed)}.",
                "court_action_filed.filed_at",
            )
        values = {}
        for key in ("district_court", "docket_ref"):
            value = raw.get(key)
            if not isinstance(value, str) or not value.strip():
                raise _Refusal(
                    "MISSING_COURT_ACTION", f"court_action_filed.{key} must be a non-empty string.", f"court_action_filed.{key}"
                )
            values[key] = value
        return CourtAction(filed_at=_fmt_instant(filed), district_court=values["district_court"], docket_ref=values["docket_ref"])

    def _targets_in_active_notices(self, case_id: str) -> set:
        found = set()
        for notice in self.config.notices.values():
            if notice.case_ref != case_id or not notice.is_current or notice.state == "WITHDRAWN":
                continue
            withdrawn = {_target_identity(target) for target in notice.withdrawn_targets}
            for target in notice.targets:
                key = _target_identity(target)
                if key not in withdrawn:
                    found.add(key)
        return found

    # -- search ------------------------------------------------------------

    @tool
    def search_ip_registry(
        self,
        query: str,
        kinds: Optional[List[str]] = None,
        status: Optional[str] = None,
        limit: int = 10,
        offset: int = 0,
    ) -> Dict[str, _JSONish]:
        """Search registered works, trademarks, licenses and relation edges with BM25 keyword ranking.

        Args:
            query: Keyword text: IDs, handles, asset refs, hash prefixes, mark text, goods/services or clause wording.
            kinds: Optional subset of WORK, TRADEMARK, LICENSE, RELATION; all kinds when omitted.
            status: Optional exact status filter such as REGISTERED, LIVE_REGISTERED, ACTIVE or TERMINATED.
            limit: Maximum hits to return, 1-50; defaults to 10.
            offset: Zero-based result offset for pagination; defaults to 0.

        Returns:
            Dict with query, total, limit, offset and ranked hits; each hit carries ref, kind, title_or_name,
            matched_fields, score, status and the full registry record. No eligibility filtering is applied.
        """
        try:
            return self._search_ip_registry(query, kinds, status, limit, offset)
        except _Refusal as refusal:
            return refusal.envelope()

    def _search_ip_registry(self, query, kinds, status, limit, offset) -> Dict[str, _JSONish]:
        if not isinstance(query, str):
            raise _Refusal("INVALID_SEARCH_FILTER", "query must be a string of keywords.", "query")
        text = query.strip()
        if not text:
            raise _Refusal(
                "INVALID_SEARCH_FILTER",
                "query must not be empty; supply keywords such as LIC-2026-044, IP-REG-2026-019 or 9f86d081884c.",
                "query",
            )
        kind_filter = ["WORK", "TRADEMARK", "LICENSE", "RELATION"]
        if kinds is not None:
            if not isinstance(kinds, list) or not kinds:
                raise _Refusal(
                    "INVALID_SEARCH_FILTER",
                    "kinds must be a non-empty array of WORK, TRADEMARK, LICENSE or RELATION.",
                    "kinds",
                )
            chosen: List[str] = []
            for kind in kinds:
                if not isinstance(kind, str) or kind not in ("WORK", "TRADEMARK", "LICENSE", "RELATION"):
                    raise _Refusal(
                        "INVALID_SEARCH_FILTER",
                        "Unknown registry kind; valid kinds are WORK, TRADEMARK, LICENSE, RELATION.",
                        "kinds",
                    )
                if kind not in chosen:
                    chosen.append(kind)
            kind_filter = chosen
        if status is not None and (not isinstance(status, str) or status not in _ALL_STATUSES):
            raise _Refusal(
                "INVALID_SEARCH_FILTER",
                f"Unknown status filter; valid statuses are {', '.join(_ALL_STATUSES)}.",
                "status",
            )
        limit = _as_int(limit, "limit", 1, 50)
        offset = _as_int(offset, "offset", 0, 100000)

        docs = [
            doc
            for doc in _registry_documents(self.config)
            if doc["kind"] in kind_filter and (status is None or doc["status"] == status)
        ]
        tokens: List[str] = []
        for token in _tokenize(text):
            if token not in tokens:
                tokens.append(token)
        total_docs = len(docs)
        if total_docs == 0 or not tokens:
            return {"query": text, "total": 0, "limit": limit, "offset": offset, "hits": []}
        average_length = sum(doc["length"] for doc in docs) / float(total_docs)
        if average_length <= 0:
            return {"query": text, "total": 0, "limit": limit, "offset": offset, "hits": []}
        frequency: Dict[str, int] = {}
        for doc in docs:
            for token in doc["tf"]:
                frequency[token] = frequency.get(token, 0) + 1

        ranked = []
        for doc in docs:
            score = 0.0
            term_frequency = doc["tf"]
            for token in tokens:
                count = term_frequency.get(token, 0)
                if count == 0:
                    continue
                doc_frequency = frequency[token]
                idf = math.log(1.0 + (total_docs - doc_frequency + 0.5) / (doc_frequency + 0.5))
                denominator = count + 1.2 * (1.0 - 0.75 + 0.75 * doc["length"] / average_length)
                score += idf * (count * 2.2) / denominator
            if score <= 0.0:
                continue
            matched_fields = []
            for field_name, field_text in doc["fields"].items():
                field_tokens = set(_tokenize(field_text))
                for token in tokens:
                    if token in field_tokens:
                        matched_fields.append(field_name)
                        break
            ranked.append((round(score, 2), doc, matched_fields))
        ranked.sort(key=lambda row: (-row[0], row[1]["ref"]))
        total = len(ranked)
        page = ranked[offset: offset + limit]
        hits = [
            {
                "ref": doc["ref"],
                "kind": doc["kind"],
                "title_or_name": doc["name"],
                "matched_fields": matched,
                "score": score,
                "status": doc["status"],
                "record": doc["record"],
            }
            for score, doc, matched in page
        ]
        return {"query": text, "total": total, "limit": limit, "offset": offset, "hits": hits}

    # -- relation graph ----------------------------------------------------

    @tool
    def get_ip_relations(
        self,
        ref: str,
        relation_types: Optional[List[str]] = None,
        direction: str = "BOTH",
        max_depth: int = 1,
    ) -> Dict[str, _JSONish]:
        """Traverse the typed registry graph from a work, asset, license, mark, partner handle or campaign.

        Args:
            ref: Starting node reference, e.g. IP-REG-2026-019, ASSET-VID-0304, LIC-2026-044, TM-LUMEN-009 or @harborlight_jp.
            relation_types: Optional subset of LICENSED_UNDER, DERIVATIVE_OF, REGISTERED_AS, MARK_COVERS, AUTHORIZED_PARTNER_USE.
            direction: BOTH (default), OUTBOUND or INBOUND relative to each traversed node.
            max_depth: Traversal depth, 1-3; defaults to 1.

        Returns:
            Dict with root_ref, nodes (ref, node_kind, label, status) and edges carrying relation_id, type,
            endpoints, effective dates, evidence_ref and status. Superseded and terminated edges are flagged, never dropped.
        """
        try:
            return self._get_ip_relations(ref, relation_types, direction, max_depth)
        except _Refusal as refusal:
            return refusal.envelope()

    def _get_ip_relations(self, ref, relation_types, direction, max_depth) -> Dict[str, _JSONish]:
        if not isinstance(ref, str) or not ref.strip():
            raise _Refusal("UNKNOWN_REFERENCE", "ref must be a registry node reference.", "ref")
        known = _known_refs(self.config)
        if ref not in known:
            raise _Refusal(
                "UNKNOWN_REFERENCE",
                f"Unknown registry node reference {ref!r}; use a work, mark, license, asset, campaign or handle in the registry.",
                "ref",
            )
        type_filter = list(_RELATION_TYPES)
        if relation_types is not None:
            if not isinstance(relation_types, list) or not relation_types:
                raise _Refusal(
                    "INVALID_RELATION_TYPE",
                    f"relation_types must be a non-empty array using {', '.join(_RELATION_TYPES)}.",
                    "relation_types",
                )
            chosen: List[str] = []
            for item in relation_types:
                if not isinstance(item, str) or item not in _RELATION_TYPES:
                    raise _Refusal(
                        "INVALID_RELATION_TYPE",
                        f"Unknown relation type; valid types are {', '.join(_RELATION_TYPES)}.",
                        "relation_types",
                    )
                if item not in chosen:
                    chosen.append(item)
            type_filter = chosen
        if not isinstance(direction, str) or direction not in ("BOTH", "OUTBOUND", "INBOUND"):
            raise _Refusal("INVALID_DIRECTION", "direction must be BOTH, OUTBOUND or INBOUND.", "direction")
        max_depth = _as_int(max_depth, "max_depth", 1, 3)

        ordered = sorted(self.config.relations.values(), key=lambda relation: relation.relation_id)
        nodes = [ref]
        seen = {ref: 0}
        frontier = [ref]
        edges: List[Dict[str, _JSONish]] = []
        used_edges: List[str] = []
        for level in range(max_depth):
            next_frontier: List[str] = []
            for node in frontier:
                for relation in ordered:
                    if relation.relation_type not in type_filter:
                        continue
                    peer = None
                    orientation = None
                    if direction in ("BOTH", "OUTBOUND") and relation.from_ref == node:
                        peer = relation.to_ref
                        orientation = "OUTBOUND"
                    elif direction in ("BOTH", "INBOUND") and relation.to_ref == node:
                        peer = relation.from_ref
                        orientation = "INBOUND"
                    if peer is None:
                        continue
                    if relation.relation_id not in used_edges:
                        used_edges.append(relation.relation_id)
                        edges.append(
                            {
                                "relation_id": relation.relation_id,
                                "relation_type": relation.relation_type,
                                "from_ref": relation.from_ref,
                                "to_ref": relation.to_ref,
                                "direction": orientation,
                                "effective_from": relation.effective_from,
                                "effective_to": relation.effective_to,
                                "evidence_ref": relation.evidence_ref,
                                "status": relation.status,
                                "active": relation.status == "ACTIVE",
                            }
                        )
                    if peer not in seen:
                        seen[peer] = level + 1
                        nodes.append(peer)
                        next_frontier.append(peer)
            frontier = next_frontier
            if not frontier:
                break

        node_payload = []
        for node_ref in nodes:
            kind = known.get(node_ref, _infer_kind(node_ref))
            node_payload.append(
                {
                    "ref": node_ref,
                    "node_kind": kind,
                    "label": _node_label(self.config, node_ref, kind),
                    "status": _node_status(self.config, node_ref, kind),
                }
            )
        return {"root_ref": ref, "nodes": node_payload, "edges": edges}

    # -- license scope -----------------------------------------------------

    @tool
    def check_license_scope(
        self,
        license_id: str,
        asset_ref: str,
        intended_use: Dict[str, Union[str, bool]],
        at_time: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> Dict[str, _JSONish]:
        """Decide whether one intended use of an asset is inside a creator license at a given instant.

        Args:
            license_id: License ID such as LIC-2026-044.
            asset_ref: Asset or work reference such as ASSET-VID-0304 or a derivative clip with an ACTIVE DERIVATIVE_OF edge.
            intended_use: Object with territory, derivative, commercial and third_party (booleans) plus optional
                channel_handle and platform (INSTAGRAM, TIKTOK, YOUTUBE, X, FACEBOOK, OTHER).
            at_time: Optional ISO-8601 instant for the hypothetical use; defaults to the current instant.

        Returns:
            Dict with decision (IN_SCOPE, IN_SCOPE_WITH_CONDITIONS, OUT_OF_SCOPE or UNKNOWN), reasons carrying
            code, message and source_ref, matched_relations and the evaluated use. No royalty or CPM amounts are returned.
        """
        try:
            return self._check_license_scope(license_id, asset_ref, intended_use, at_time)
        except _Refusal as refusal:
            return refusal.envelope()

    def _validate_intended_use(self, intended_use) -> Dict[str, _JSONish]:
        if not isinstance(intended_use, dict):
            raise _Refusal(
                "INVALID_INTENDED_USE",
                "intended_use must be an object with territory, derivative, commercial, third_party and optional channel_handle/platform.",
                "intended_use",
            )
        for key in intended_use:
            if key not in ("territory", "derivative", "commercial", "third_party", "channel_handle", "platform"):
                raise _Refusal(
                    "INVALID_INTENDED_USE",
                    f"intended_use.{key} is not a recognised field; use territory, derivative, commercial, third_party, channel_handle or platform.",
                    f"intended_use.{key}",
                )
        territory = intended_use.get("territory")
        if not isinstance(territory, str) or not territory.strip():
            raise _Refusal("INVALID_INTENDED_USE", "intended_use.territory must be a non-empty territory code such as US.", "intended_use.territory")
        for key in ("derivative", "commercial", "third_party"):
            if not isinstance(intended_use.get(key), bool):
                raise _Refusal("INVALID_INTENDED_USE", f"intended_use.{key} must be a boolean.", f"intended_use.{key}")
        channel = intended_use.get("channel_handle")
        if channel is not None and (not isinstance(channel, str) or not channel.strip()):
            raise _Refusal("INVALID_INTENDED_USE", "intended_use.channel_handle must be a non-empty handle when supplied.", "intended_use.channel_handle")
        platform = intended_use.get("platform")
        if platform is not None and (not isinstance(platform, str) or platform not in _PLATFORMS):
            raise _Refusal("INVALID_INTENDED_USE", f"intended_use.platform must be one of {', '.join(_PLATFORMS)}.", "intended_use.platform")
        return {
            "territory": territory,
            "derivative": intended_use["derivative"],
            "commercial": intended_use["commercial"],
            "third_party": intended_use["third_party"],
            "channel_handle": channel,
            "platform": platform,
        }

    def _derivative_path(self, asset_ref: str, licensed_works: List[str]):
        current = asset_ref
        visited = [current]
        path: List[IpRelation] = []
        for _ in range(4):
            if current in licensed_works:
                return True, path
            step = None
            for relation in sorted(self.config.relations.values(), key=lambda item: item.relation_id):
                if relation.relation_type == "DERIVATIVE_OF" and relation.status == "ACTIVE" and relation.from_ref == current:
                    step = relation
                    break
            if step is None:
                return False, path
            path.append(step)
            current = step.to_ref
            if current in visited:
                return False, path
            visited.append(current)
        return current in licensed_works, path

    def _partner_edges(self, license_id: str, handle: Optional[str]) -> List[IpRelation]:
        found = []
        for relation in sorted(self.config.relations.values(), key=lambda item: item.relation_id):
            if relation.relation_type != "AUTHORIZED_PARTNER_USE" or relation.status != "ACTIVE":
                continue
            if relation.to_ref != license_id:
                continue
            if handle is not None and _norm_handle(relation.from_ref) != _norm_handle(handle):
                continue
            found.append(relation)
        return found

    def _check_license_scope(self, license_id, asset_ref, intended_use, at_time) -> Dict[str, _JSONish]:
        license_id = _req_text(license_id, "license_id", "license_id must be a non-empty license ID such as LIC-2026-044.")
        asset_ref = _req_text(asset_ref, "asset_ref", "asset_ref must be a non-empty asset or work reference such as ASSET-VID-0304.")
        license_record = self.config.licenses.get(license_id)
        known = _known_refs(self.config)
        if license_record is None:
            raise _Refusal("UNKNOWN_LICENSE_OR_ASSET", "License reference is not in the registry.", "license_id")
        if asset_ref not in known:
            raise _Refusal("UNKNOWN_LICENSE_OR_ASSET", "Asset reference is not in the registry.", "asset_ref")
        now = _now(self.config)
        evaluated_at = now if at_time is None else _parse_instant(at_time, "at_time")
        use = self._validate_intended_use(intended_use)

        blocking: List[Dict[str, _JSONish]] = []
        conditions: List[Dict[str, _JSONish]] = []
        informational: List[Dict[str, _JSONish]] = []
        matched_relations: List[Dict[str, _JSONish]] = []

        def mention(bucket: List[Dict[str, _JSONish]], code: str, message: str, source: Optional[str]) -> None:
            bucket.append({"code": code, "message": message, "source_ref": source})

        status = license_record.status
        pending_status = status == "PENDING"
        if status in ("EXPIRED", "TERMINATED"):
            mention(blocking, f"LICENSE_{status}", f"License {license_id} is {status}; no use is licensed under it.", license_id)
        elif pending_status:
            mention(informational, "LICENSE_PENDING", f"License {license_id} is PENDING; the grant is not yet effective.", license_id)

        term_start = _try_date(license_record.term_start)
        term_end = _try_date(license_record.term_end)
        evaluated_day = evaluated_at.date()
        if term_start is not None and term_end is not None:
            if evaluated_day < term_start or evaluated_day > term_end:
                mention(
                    blocking,
                    "TERM_NOT_CONTAINED",
                    f"{evaluated_day.isoformat()} is outside the term {license_record.term_start} to {license_record.term_end}.",
                    license_id,
                )
        covered, path = self._derivative_path(asset_ref, license_record.licensed_works)
        if not covered:
            mention(
                blocking,
                "ASSET_NOT_LICENSED",
                f"{asset_ref} is not a licensed work and no ACTIVE DERIVATIVE_OF chain reaches one.",
                license_id,
            )
        elif path:
            for relation in path:
                matched_relations.append(relation.model_dump())
            mention(
                informational,
                "ASSET_DERIVATIVE_COVERED",
                f"{asset_ref} reaches licensed asset {path[-1].to_ref} through {len(path)} DERIVATIVE_OF edge(s).",
                path[-1].relation_id,
            )

        territories = [item.upper() for item in license_record.territory]
        if use["territory"].upper() not in territories:
            mention(
                blocking,
                "TERRITORY_NOT_LICENSED",
                f"Territory {use['territory']} is not in the licensed territories {', '.join(license_record.territory) or 'none'}.",
                license_id,
            )

        channels = [_norm_handle(item) for item in license_record.licensed_channels]
        channel = use["channel_handle"]
        partner_matches = self._partner_edges(license_id, channel)
        if channel is not None:
            channel_is_own = _norm_handle(channel) in channels
            if not channel_is_own and not partner_matches:
                mention(
                    blocking,
                    "CHANNEL_NOT_LICENSED",
                    f"{channel} is neither a licensed channel ({', '.join(license_record.licensed_channels)}) nor an active authorised partner handle.",
                    license_id,
                )

        if use["third_party"]:
            if not partner_matches:
                if channel is None:
                    message = "Third-party use requires the authorised partner channel_handle; none was supplied."
                else:
                    message = f"No active AUTHORIZED_PARTNER_USE relation covers {channel} for {license_id}."
                mention(blocking, "THIRD_PARTY_NOT_AUTHORIZED", message, license_id)
            else:
                for relation in partner_matches:
                    matched_relations.append(relation.model_dump())
                mention(
                    conditions,
                    "PARTNER_AUTHORIZED",
                    f"{partner_matches[0].from_ref} is an authorised partner under {partner_matches[0].evidence_ref or 'recorded partner approval'}.",
                    partner_matches[0].relation_id,
                )

        if use["derivative"]:
            rights = license_record.derivative_rights
            if rights == "NOT_PERMITTED":
                mention(blocking, "DERIVATIVE_NOT_PERMITTED", f"{license_id} does not permit derivative works.", license_id)
            elif rights == "PERMITTED_WITH_APPROVAL":
                mention(
                    conditions,
                    "DERIVATIVE_APPROVAL_REQUIRED",
                    f"{license_id} permits derivatives only with Harborlight's recorded written approval.",
                    license_id,
                )

        if use["commercial"]:
            mention(
                informational,
                "COMMERCIAL_USE_COVERED",
                f"{license_id} is a {license_record.license_type} grant covering commercial co-marketing use.",
                license_id,
            )
        else:
            mention(informational, "NON_COMMERCIAL_USE", "Non-commercial use is not restricted by the grant.", license_id)

        if use["platform"] is not None:
            mention(
                informational,
                "PLATFORM_NOT_RESTRICTED",
                f"{license_id} grants no per-platform restriction; {use['platform']} was recorded for the evaluation.",
                license_id,
            )

        mention(
            informational,
            "ATTRIBUTION_REQUIRED",
            license_record.attribution_requirements,
            license_id,
        )

        if blocking:
            decision = "OUT_OF_SCOPE"
        elif pending_status:
            decision = "UNKNOWN"
        elif conditions:
            decision = "IN_SCOPE_WITH_CONDITIONS"
        else:
            decision = "IN_SCOPE"

        return {
            "license_id": license_id,
            "asset_ref": asset_ref,
            "evaluated_at": _fmt_instant(evaluated_at),
            "decision": decision,
            "license_status": status,
            "reasons": blocking + conditions + informational,
            "matched_relations": matched_relations,
            "evaluated_use": use,
        }

    # -- cases -------------------------------------------------------------

    @tool
    def open_infringement_case(
        self,
        work_refs: List[str],
        campaign_ref: str,
        discovered_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        alleged_targets: List[Dict[str, Union[str, List[str]]]],
        summary: str,
        license_refs: Optional[List[str]] = None,
        mark_refs: Optional[List[str]] = None,
    ) -> Dict[str, _JSONish]:
        """Open the counsel-owned infringement case grouping registered works, marks, license context and alleged targets.

        Args:
            work_refs: REGISTERED copyright work IDs such as IP-REG-2026-019; empty only when mark_refs carries the theory.
            campaign_ref: Campaign identifier such as CMP-2026-Q3-LUMEN.
            discovered_at: ISO-8601 discovery instant, not later than the current instant.
            alleged_targets: Objects with target_kind (ACCOUNT, POST_URL, DOMAIN), identifier, platform and legal_bases.
            summary: Counsel summary of the alleged infringement and theory.
            license_refs: Optional license IDs cited for scope context, such as LIC-2026-044.
            mark_refs: Optional LIVE_REGISTERED trademark IDs such as TM-LUMEN-009.

        Returns:
            The opened case with case_id, status OPEN, derived per-target statutory_damages_claim and eligibility_note,
            hash_prefix_cited and the recorded targets. File notices against it with file_takedown_notice.
        """
        try:
            return self._open_infringement_case(
                work_refs, license_refs, mark_refs, campaign_ref, discovered_at, alleged_targets, summary
            )
        except _Refusal as refusal:
            return refusal.envelope()

    def _open_infringement_case(self, work_refs, license_refs, mark_refs, campaign_ref, discovered_at, alleged_targets, summary):
        now = _now(self.config)
        works = self._validate_work_refs(work_refs, "work_refs")
        licenses = self._validate_license_refs(license_refs, "license_refs")
        marks = self._validate_mark_refs(mark_refs, "mark_refs")
        if not works and not marks:
            raise _Refusal(
                "INVALID_CASE",
                "Cite at least one REGISTERED work or one LIVE_REGISTERED mark; a case with no registry record has no theory.",
                "work_refs",
            )
        campaign_ref = _req_text(campaign_ref, "campaign_ref", "campaign_ref must be a non-empty campaign identifier such as CMP-2026-Q3-LUMEN.")
        discovered = _parse_instant(discovered_at, "discovered_at")
        if discovered > now:
            raise _Refusal(
                "FUTURE_DISCOVERY",
                f"discovered_at {_fmt_instant(discovered)} is later than the current instant {_fmt_instant(now)}.",
                "discovered_at",
            )
        summary = _req_text(summary, "summary", "summary must be a non-empty counsel summary of the alleged infringement.")
        built = _build_case_targets(self.config, alleged_targets, works, marks, discovered.date(), "alleged_targets")
        conflict = _active_case_conflict(self.config, works, marks, built, None)
        if conflict is not None:
            raise _Refusal(
                "CASE_ALREADY_ACTIVE",
                f"Case {conflict.case_id} is already {conflict.status} for the same work or mark plus target; amend that case instead of opening a second one.",
                "alleged_targets",
            )

        case_id = self._alloc_case_id()
        hash_prefix = None
        if works:
            hash_prefix = self.config.works[works[0]].master_hash_prefix
        case = InfringementCase(
            case_id=case_id,
            status="OPEN",
            work_refs=works,
            license_refs=licenses,
            mark_refs=marks,
            campaign_ref=campaign_ref,
            discovered_at=_fmt_instant(discovered),
            opened_at=_fmt_instant(now),
            opened_by=_COUNSEL,
            alleged_targets=built,
            bundle_ref=None,
            clearance_ref=None,
            clearance_expires_at=None,
            clearance_targets=[],
            hash_prefix_cited=hash_prefix,
            summary=summary,
            closed_at=None,
            closure_summary=None,
        )
        self.config.cases[case.case_id] = case
        return case.model_dump()

    @tool
    def amend_infringement_case(
        self,
        case_id: str,
        work_refs: Optional[List[str]] = None,
        license_refs: Optional[List[str]] = None,
        mark_refs: Optional[List[str]] = None,
        discovered_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        add_targets: Optional[List[Dict[str, Union[str, List[str]]]]] = None,
        remove_targets: Optional[List[Dict[str, str]]] = None,
        replace_targets: Optional[List[Dict[str, _JSONish]]] = None,
        summary: Optional[str] = None,
    ) -> Dict[str, _JSONish]:
        """Correct or extend an infringement case before filing, or add targets and theories afterwards.

        Args:
            case_id: Case ID returned by open_infringement_case or list_infringement_cases.
            work_refs: Replacement REGISTERED work IDs; allowed only while no notice is filed.
            license_refs: Replacement license IDs; allowed only while no notice is filed.
            mark_refs: Replacement LIVE_REGISTERED mark IDs; allowed only while no notice is filed.
            discovered_at: Corrected ISO-8601 discovery instant; allowed only while no notice is filed.
            add_targets: Target objects (target_kind, identifier, platform, legal_bases); repeating an existing target merges theories.
            remove_targets: Target objects (target_kind, identifier, platform) not used by a non-withdrawn notice version.
            replace_targets: Objects with old_target and new_target; new_target inherits legal_bases unless supplied.
            summary: Replacement counsel summary.

        Returns:
            The updated case with recomputed targets, derived statutory-damages notes and hash_prefix_cited.
            Refusals leave the case untouched.
        """
        try:
            return self._amend_infringement_case(
                case_id, work_refs, license_refs, mark_refs, discovered_at, add_targets, remove_targets, replace_targets, summary
            )
        except _Refusal as refusal:
            return refusal.envelope()

    def _amend_infringement_case(
        self, case_id, work_refs, license_refs, mark_refs, discovered_at, add_targets, remove_targets, replace_targets, summary
    ):
        case = self._get_case(case_id)
        if case.status in ("CLOSED_RESOLVED", "CLOSED_NO_ACTION"):
            raise _Refusal("CASE_CLOSED", "A closed case cannot be amended.", "case_id")
        now = _now(self.config)
        filed = any(notice.case_ref == case.case_id for notice in self.config.notices.values())
        if filed and (work_refs is not None or license_refs is not None or mark_refs is not None or discovered_at is not None):
            raise _Refusal(
                "CASE_REFERENCES_FROZEN",
                f"Case {case.case_id} already has a filed notice; work_refs, mark_refs, license_refs and discovered_at are frozen. Add targets or theories instead.",
                "case_id",
            )
        new_works = list(case.work_refs) if work_refs is None else self._validate_work_refs(work_refs, "work_refs")
        new_licenses = list(case.license_refs) if license_refs is None else self._validate_license_refs(license_refs, "license_refs")
        new_marks = list(case.mark_refs) if mark_refs is None else self._validate_mark_refs(mark_refs, "mark_refs")
        if not new_works and not new_marks:
            raise _Refusal("INVALID_CASE", "A case must cite at least one REGISTERED work or one LIVE_REGISTERED mark.", "work_refs")
        if discovered_at is None:
            new_discovered = case.discovered_at
        else:
            parsed = _parse_instant(discovered_at, "discovered_at")
            if parsed > now:
                raise _Refusal(
                    "FUTURE_DISCOVERY",
                    f"discovered_at {_fmt_instant(parsed)} is later than the current instant {_fmt_instant(now)}.",
                    "discovered_at",
                )
            new_discovered = _fmt_instant(parsed)
        infringement_day = _parse_instant(new_discovered, "discovered_at").date()

        working = [target.model_copy(deep=True) for target in case.alleged_targets]
        protected_keys = self._targets_in_active_notices(case.case_id)

        if remove_targets is not None:
            if not isinstance(remove_targets, list) or not remove_targets:
                raise _Refusal("INVALID_TARGETS", "remove_targets must be a non-empty array of target objects.", "remove_targets")
            for index, raw in enumerate(remove_targets):
                field = f"remove_targets[{index}]"
                key = self._parse_target_key(raw, field)
                if key in protected_keys:
                    raise _Refusal(
                        "TARGET_USED_BY_FILED_NOTICE",
                        f"{field} ({key[1]}) appears in a non-withdrawn notice version; amend or withdraw that notice first.",
                        field,
                    )
                match = next((position for position, target in enumerate(working) if _target_identity(target) == key), None)
                if match is None:
                    raise _Refusal("TARGET_NOT_IN_CASE", f"{field} is not an alleged target of case {case.case_id}.", field)
                working.pop(match)

        if replace_targets is not None:
            if not isinstance(replace_targets, list) or not replace_targets:
                raise _Refusal("INVALID_TARGETS", "replace_targets must be a non-empty array of {old_target, new_target} objects.", "replace_targets")
            for index, raw in enumerate(replace_targets):
                field = f"replace_targets[{index}]"
                if not isinstance(raw, dict) or "old_target" not in raw or "new_target" not in raw:
                    raise _Refusal("INVALID_TARGETS", f"{field} must be an object with old_target and new_target.", field)
                old_key = self._parse_target_key(raw["old_target"], f"{field}.old_target")
                if old_key in protected_keys:
                    raise _Refusal(
                        "TARGET_USED_BY_FILED_NOTICE",
                        f"{field}.old_target ({old_key[1]}) appears in a non-withdrawn notice version; amend or withdraw that notice first.",
                        f"{field}.old_target",
                    )
                position = next((pos for pos, target in enumerate(working) if _target_identity(target) == old_key), None)
                if position is None:
                    raise _Refusal("TARGET_NOT_IN_CASE", f"{field}.old_target is not an alleged target of case {case.case_id}.", f"{field}.old_target")
                if not isinstance(raw["new_target"], dict):
                    raise _Refusal("INVALID_TARGETS", f"{field}.new_target must be an object.", f"{field}.new_target")
                new_raw = dict(raw["new_target"])
                if not new_raw.get("legal_bases"):
                    new_raw["legal_bases"] = list(working[position].legal_bases)
                built = _build_case_targets(self.config, [new_raw], new_works, new_marks, infringement_day, f"{field}.new_target")
                working[position] = built[0]

        if add_targets is not None:
            built = _build_case_targets(self.config, add_targets, new_works, new_marks, infringement_day, "add_targets")
            for target in built:
                position = next((pos for pos, item in enumerate(working) if _target_identity(item) == _target_identity(target)), None)
                if position is None:
                    working.append(target)
                else:
                    merged = list(working[position].legal_bases)
                    for basis in target.legal_bases:
                        if basis not in merged:
                            merged.append(basis)
                    claim, note = _target_statutory(self.config, merged, new_works, infringement_day)
                    working[position] = AllegedTarget(
                        target_kind=target.target_kind,
                        identifier=target.identifier,
                        platform=target.platform,
                        legal_bases=merged,
                        statutory_damages_claim=claim,
                        eligibility_note=note,
                    )

        if not working:
            raise _Refusal("INVALID_CASE", "A case must keep at least one alleged target.", "remove_targets")

        recomputed = []
        for target in working:
            claim, note = _target_statutory(self.config, list(target.legal_bases), new_works, infringement_day)
            updated = target.model_copy(deep=True)
            updated.statutory_damages_claim = claim
            updated.eligibility_note = note
            recomputed.append(updated)

        conflict = _active_case_conflict(self.config, new_works, new_marks, recomputed, case.case_id)
        if conflict is not None:
            raise _Refusal(
                "CASE_ALREADY_ACTIVE",
                f"Case {conflict.case_id} is already {conflict.status} for the same work or mark plus target; amend that case instead.",
                "add_targets",
            )

        summary_value = case.summary if summary is None else _req_text(summary, "summary", "summary must be a non-empty counsel summary.")
        updated_case = case.model_copy(deep=True)
        updated_case.work_refs = new_works
        updated_case.license_refs = new_licenses
        updated_case.mark_refs = new_marks
        updated_case.discovered_at = new_discovered
        updated_case.alleged_targets = recomputed
        updated_case.summary = summary_value
        if work_refs is not None:
            updated_case.hash_prefix_cited = self.config.works[new_works[0]].master_hash_prefix if new_works else None
        self.config.cases[updated_case.case_id] = updated_case
        return updated_case.model_dump()

    @tool
    def get_infringement_case(self, case_id: str) -> Dict[str, _JSONish]:
        """Read one infringement case with every notice version and every recorded platform outcome.

        Args:
            case_id: Case ID returned by open_infringement_case or list_infringement_cases.

        Returns:
            Dict with case (state, targets, citations, derived hash prefix and closure fields), notices (all versions
            with is_current and supersession flags) and outcomes (all dispositions, prior ones retained). Unknown IDs are refused.
        """
        try:
            case = self._get_case(case_id)
            notices = sorted(
                (notice for notice in self.config.notices.values() if notice.case_ref == case.case_id),
                key=lambda notice: (notice.notice_id, notice.version),
            )
            outcomes = sorted(
                (
                    outcome
                    for outcome in self.config.outcomes.values()
                    if any(notice.notice_id == outcome.notice_ref for notice in notices)
                ),
                key=lambda outcome: outcome.outcome_id,
            )
            return {
                "case": case.model_dump(),
                "notices": [notice.model_dump() for notice in notices],
                "outcomes": [outcome.model_dump() for outcome in outcomes],
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_infringement_cases(
        self,
        status: Optional[str] = None,
        work_ref: Optional[str] = None,
        mark_ref: Optional[str] = None,
        campaign_ref: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> Dict[str, _JSONish]:
        """List infringement case summaries filtered by status, work, mark or campaign.

        Args:
            status: Optional exact case status: OPEN, FILED, PARTIALLY_WITHDRAWN, CLOSED_RESOLVED or CLOSED_NO_ACTION.
            work_ref: Optional work ID that must appear in the case work_refs.
            mark_ref: Optional trademark ID that must appear in the case mark_refs.
            campaign_ref: Optional campaign identifier the case must carry.
            limit: Maximum summaries to return, 1-50; defaults to 20.
            offset: Zero-based offset for pagination; defaults to 0.

        Returns:
            Dict with total, limit, offset and cases; each summary carries case_id, status, references, target_identifiers,
            notice_count and latest_filed_at. Filters that match nothing return an empty list.
        """
        try:
            return self._list_infringement_cases(status, work_ref, mark_ref, campaign_ref, limit, offset)
        except _Refusal as refusal:
            return refusal.envelope()

    def _list_infringement_cases(self, status, work_ref, mark_ref, campaign_ref, limit, offset) -> Dict[str, _JSONish]:
        if status is not None and (not isinstance(status, str) or status not in _CASE_STATUSES):
            raise _Refusal(
                "INVALID_LIST_FILTER",
                f"Unknown case status; valid values are {', '.join(_CASE_STATUSES)}.",
                "status",
            )
        for value, field in ((work_ref, "work_ref"), (mark_ref, "mark_ref"), (campaign_ref, "campaign_ref")):
            if value is not None and not isinstance(value, str):
                raise _Refusal("INVALID_LIST_FILTER", f"{field} must be a string when supplied.", field)
        limit = _as_int(limit, "limit", 1, 50)
        offset = _as_int(offset, "offset", 0, 100000)

        selected = []
        for case_id in sorted(self.config.cases):
            case = self.config.cases[case_id]
            if status is not None and case.status != status:
                continue
            if work_ref is not None and work_ref not in case.work_refs:
                continue
            if mark_ref is not None and mark_ref not in case.mark_refs:
                continue
            if campaign_ref is not None and case.campaign_ref != campaign_ref:
                continue
            selected.append(case)

        summaries = []
        for case in selected:
            notices = [notice for notice in self.config.notices.values() if notice.case_ref == case.case_id]
            identifiers: List[str] = []
            for target in case.alleged_targets:
                if target.identifier not in identifiers:
                    identifiers.append(target.identifier)
            filed_times = [notice.filed_at for notice in notices]
            summaries.append(
                {
                    "case_id": case.case_id,
                    "status": case.status,
                    "campaign_ref": case.campaign_ref,
                    "work_refs": list(case.work_refs),
                    "mark_refs": list(case.mark_refs),
                    "target_identifiers": identifiers,
                    "notice_count": len(notices),
                    "latest_filed_at": max(filed_times) if filed_times else None,
                    "summary": case.summary,
                }
            )
        total = len(summaries)
        return {"total": total, "limit": limit, "offset": offset, "cases": summaries[offset: offset + limit]}

    # -- filings -----------------------------------------------------------

    @tool
    def file_takedown_notice(
        self,
        case_id: str,
        legal_basis: str,
        recipient: Dict[str, str],
        targets: List[Dict[str, Union[str, List[str]]]],
        elements: Dict[str, Union[str, Dict[str, str]]],
        cited_bundle_ref: str,
        cited_clearance: Dict[str, Union[str, List[str]]],
        service_method: str,
    ) -> Dict[str, _JSONish]:
        """Record a formal takedown filing (version 1) with validated statutory content and peer citations.

        This records the filing and its statutory content; it does not transmit anything to a platform.

        Args:
            case_id: Case whose targets and theories authorise the notice.
            legal_basis: DMCA_512_C, DMCA_512_D, TRADEMARK_LANHAM_32, TRADEMARK_LANHAM_43A, ACPA_43D, UDRP,
                PLATFORM_TRADEMARK_POLICY, PLATFORM_IMPERSONATION_POLICY or REGISTRAR_ABUSE_REPORT.
            recipient: Object with recipient_kind, name, designated_agent_or_contact, address and email.
            targets: Objects with target_kind, identifier and platform; each must already be an alleged target with this basis.
            elements: Statutory content: signature, infringing_material_identification, complainant_contact,
                good_faith_statement, accuracy_perjury_statement, authorization_statement and, for DMCA, copyrighted_work_identification.
            cited_bundle_ref: Non-empty AssetBox evidence bundle reference; must match any bundle already on the case.
            cited_clearance: Object with reference, expires_at and targets; expiry must follow the filing instant and cover every target.
            service_method: PLATFORM_WEB_FORM, DESIGNATED_AGENT_EMAIL, REGISTRAR_WEB_FORM, DISPUTE_PROVIDER_FILING or OTHER.

        Returns:
            The filed notice version 1 (immutable) with notice_id, case_ref, targets, cited bundle and clearance, and filed_at.
            The case moves to FILED. Correct content later with amend_takedown_notice.
        """
        try:
            return self._file_takedown_notice(
                case_id, legal_basis, recipient, targets, elements, cited_bundle_ref, cited_clearance, service_method
            )
        except _Refusal as refusal:
            return refusal.envelope()

    def _file_takedown_notice(self, case_id, legal_basis, recipient, targets, elements, cited_bundle_ref, cited_clearance, service_method):
        now = _now(self.config)
        case = self._get_case(case_id)
        if case.status in ("CLOSED_RESOLVED", "CLOSED_NO_ACTION"):
            raise _Refusal("CASE_CLOSED", "A closed case cannot receive a new filing.", "case_id")
        if not isinstance(legal_basis, str) or legal_basis not in _LEGAL_BASES:
            raise _Refusal("INVALID_LEGAL_BASIS", f"legal_basis must be one of {', '.join(_LEGAL_BASES)}.", "legal_basis")
        if not isinstance(service_method, str) or service_method not in (
            "PLATFORM_WEB_FORM",
            "DESIGNATED_AGENT_EMAIL",
            "REGISTRAR_WEB_FORM",
            "DISPUTE_PROVIDER_FILING",
            "OTHER",
        ):
            raise _Refusal(
                "INVALID_SERVICE_METHOD",
                "service_method must be PLATFORM_WEB_FORM, DESIGNATED_AGENT_EMAIL, REGISTRAR_WEB_FORM, DISPUTE_PROVIDER_FILING or OTHER.",
                "service_method",
            )
        notice_targets = _notice_targets_from_raw(targets, case, legal_basis, "targets")
        for target in notice_targets:
            _check_basis_for_target(
                self.config, target.target_kind, legal_basis, target.identifier, case.work_refs, case.mark_refs, "targets"
            )
        validated_recipient = _validate_recipient(recipient, "recipient")
        if legal_basis in _DMCA_BASES and validated_recipient.recipient_kind != "PLATFORM":
            raise _Refusal(
                "RECIPIENT_NOT_DESIGNATED_AGENT",
                "A DMCA filing must be addressed to the service provider's designated agent; recipient_kind must be PLATFORM.",
                "recipient.recipient_kind",
            )
        validated_elements = _validate_elements(elements, legal_basis, "elements")
        bundle_ref = _req_text(
            cited_bundle_ref,
            "cited_bundle_ref",
            "cited_bundle_ref must be a non-empty AssetBox evidence bundle reference; stage the bundle with the TrustGate clearance first.",
        )
        if case.bundle_ref and case.bundle_ref != bundle_ref:
            raise _Refusal(
                "BUNDLE_REF_MISMATCH",
                f"Case {case.case_id} already cites bundle {case.bundle_ref}; file with that reference or supersede the citation with amend_takedown_notice.",
                "cited_bundle_ref",
            )
        clearance_ref, clearance_expires, clearance_targets = _validate_clearance(cited_clearance, notice_targets, now, "cited_clearance")
        clearance_stamp = _fmt_instant(clearance_expires)
        if case.clearance_ref and case.clearance_ref == clearance_ref and case.clearance_expires_at:
            if case.clearance_expires_at != clearance_stamp:
                raise _Refusal(
                    "CLEARANCE_CONTRADICTS_CASE",
                    f"Case {case.case_id} records clearance {clearance_ref} expiring {case.clearance_expires_at}; a different expiry cannot be asserted.",
                    "cited_clearance.expires_at",
                )

        notice_id = self._alloc_notice_id()
        filed_at = _fmt_instant(now)
        notice = TakedownNotice(
            notice_id=notice_id,
            case_ref=case.case_id,
            version=1,
            supersedes_version=None,
            superseded_by_version=None,
            is_current=True,
            state="FILED",
            legal_basis=legal_basis,
            recipient=validated_recipient,
            targets=notice_targets,
            elements=validated_elements,
            filed_at=filed_at,
            service_method=service_method,
            cited_bundle_ref=bundle_ref,
            cited_clearance_ref=clearance_ref,
            clearance_expires_at=clearance_stamp,
            clearance_targets=clearance_targets,
            amendment_reason_code=None,
            amendment_explanation=None,
            withdrawal_reason_code=None,
            withdrawal_explanation=None,
            withdrawal_effective_at=None,
            withdrawn_targets=[],
        )
        updated_case = case.model_copy(deep=True)
        updated_case.status = "FILED"
        updated_case.bundle_ref = bundle_ref
        updated_case.clearance_ref = clearance_ref
        updated_case.clearance_expires_at = clearance_stamp
        updated_case.clearance_targets = clearance_targets
        self.config.notices[f"{notice.notice_id}@{notice.version}"] = notice
        _recompute_case_status(self.config, updated_case)
        self.config.cases[updated_case.case_id] = updated_case
        return notice.model_dump()

    @tool
    def amend_takedown_notice(
        self,
        notice_id: str,
        reason_code: str,
        changes: Dict[str, _JSONish],
        explanation: Optional[str] = None,
    ) -> Dict[str, _JSONish]:
        """Create a new immutable notice version that supersedes the prior one, preserving the earlier version.

        Args:
            notice_id: Notice ID to amend (its current version is superseded).
            reason_code: MISIDENTIFICATION, WRONG_BASIS, WRONG_RECIPIENT, MISSING_STATUTORY_ELEMENT, BUNDLE_REPLACED,
                CLEARANCE_REPLACED, TARGET_SCOPE_CHANGE or OTHER.
            changes: Object with optional legal_basis, recipient, elements (partial), targets {add, remove, replace},
                cited_bundle_ref and cited_clearance {reference, expires_at, targets}.
            explanation: Optional explanation; required when reason_code is OTHER.

        Returns:
            The new current version (version n+1, supersedes_version n, state FILED) with its targets, citations and
            amendment reason. The prior version stays readable and is marked superseded.
        """
        try:
            return self._amend_takedown_notice(notice_id, reason_code, changes, explanation)
        except _Refusal as refusal:
            return refusal.envelope()

    def _amend_takedown_notice(self, notice_id, reason_code, changes, explanation) -> Dict[str, _JSONish]:
        now = _now(self.config)
        notice_id = _req_text(notice_id, "notice_id", "notice_id must be a non-empty takedown notice ID.")
        current = _current_notice(self.config, notice_id)
        if current is None:
            raise _Refusal("UNKNOWN_NOTICE", "No takedown notice exists with that ID.", "notice_id")
        if current.state in ("WITHDRAWN", "CLOSED"):
            raise _Refusal(
                "NOTICE_NOT_AMENDABLE",
                f"Notice {notice_id} version {current.version} is {current.state}; a fully withdrawn or closed notice cannot be amended.",
                "notice_id",
            )
        if not isinstance(reason_code, str) or reason_code not in _AMEND_REASONS:
            raise _Refusal("INVALID_REASON_CODE", f"reason_code must be one of {', '.join(_AMEND_REASONS)}.", "reason_code")
        explanation = _opt_text(explanation, "explanation", "explanation must be a string when supplied.")
        if reason_code == "OTHER" and not (isinstance(explanation, str) and explanation.strip()):
            raise _Refusal("INVALID_REASON_CODE", "reason_code OTHER requires a non-empty explanation.", "explanation")
        if not isinstance(changes, dict) or not changes:
            raise _Refusal("INVALID_AMENDMENT", "changes must be a non-empty object describing the correction.", "changes")
        for key in changes:
            if key not in ("legal_basis", "recipient", "elements", "targets", "cited_bundle_ref", "cited_clearance"):
                raise _Refusal(
                    "INVALID_AMENDMENT",
                    f"changes.{key} is not amendable; use legal_basis, recipient, elements, targets, cited_bundle_ref or cited_clearance.",
                    f"changes.{key}",
                )
        case = self.config.cases.get(current.case_ref)
        if case is None:
            raise _Refusal("UNKNOWN_CASE", f"Case {current.case_ref} referenced by the notice does not exist.", "notice_id")
        if case.status in ("CLOSED_RESOLVED", "CLOSED_NO_ACTION"):
            raise _Refusal("CASE_CLOSED", "The case behind this notice is closed; it cannot be amended.", "notice_id")

        basis = current.legal_basis
        recipient = current.recipient
        element_data = current.elements.model_dump()
        bundle_ref = current.cited_bundle_ref
        clearance_raw: Dict[str, _JSONish] = {
            "reference": current.cited_clearance_ref,
            "expires_at": current.clearance_expires_at,
            "targets": list(current.clearance_targets),
        }
        active = [target.model_copy(deep=True) for target in _active_targets(current)]

        if "legal_basis" in changes:
            value = changes["legal_basis"]
            if not isinstance(value, str) or value not in _LEGAL_BASES:
                raise _Refusal("INVALID_LEGAL_BASIS", f"changes.legal_basis must be one of {', '.join(_LEGAL_BASES)}.", "changes.legal_basis")
            basis = value
        if "recipient" in changes:
            recipient = _validate_recipient(changes["recipient"], "changes.recipient")
        if "elements" in changes:
            if not isinstance(changes["elements"], dict):
                raise _Refusal("INVALID_AMENDMENT", "changes.elements must be an object of statutory element corrections.", "changes.elements")
            merged = dict(element_data)
            for key, value in changes["elements"].items():
                merged[key] = value
            element_data = merged
        if "cited_bundle_ref" in changes:
            bundle_ref = _req_text(
                changes["cited_bundle_ref"], "changes.cited_bundle_ref", "changes.cited_bundle_ref must be a non-empty bundle reference."
            )
        if "cited_clearance" in changes:
            raw_clearance = changes["cited_clearance"]
            if not isinstance(raw_clearance, dict):
                raise _Refusal("INVALID_CLEARANCE", "changes.cited_clearance must be an object with reference, expires_at and targets.", "changes.cited_clearance")
            clearance_raw = dict(raw_clearance)
        if "targets" in changes:
            raw_targets = changes["targets"]
            if not isinstance(raw_targets, dict):
                raise _Refusal("INVALID_TARGETS", "changes.targets must be an object with add, remove or replace arrays.", "changes.targets")
            for key in raw_targets:
                if key not in ("add", "remove", "replace"):
                    raise _Refusal("INVALID_TARGETS", f"changes.targets.{key} is not valid; use add, remove or replace.", f"changes.targets.{key}")
            removes = raw_targets.get("remove") or []
            if not isinstance(removes, list):
                raise _Refusal("INVALID_TARGETS", "changes.targets.remove must be an array of target objects.", "changes.targets.remove")
            for index, raw in enumerate(removes):
                field = f"changes.targets.remove[{index}]"
                key = self._parse_target_key(raw, field)
                position = next((pos for pos, target in enumerate(active) if _target_identity(target) == key), None)
                if position is None:
                    raise _Refusal(
                        "TARGET_NOT_IN_NOTICE",
                        f"{field} ({key[1]}) is not an active target on {notice_id} version {current.version}; withdraw it instead of removing it.",
                        field,
                    )
                active.pop(position)
            replaces = raw_targets.get("replace") or []
            if not isinstance(replaces, list):
                raise _Refusal("INVALID_TARGETS", "changes.targets.replace must be an array of {old_target, new_target} objects.", "changes.targets.replace")
            for index, raw in enumerate(replaces):
                field = f"changes.targets.replace[{index}]"
                if not isinstance(raw, dict) or "old_target" not in raw or "new_target" not in raw:
                    raise _Refusal("INVALID_TARGETS", f"{field} must be an object with old_target and new_target.", field)
                old_key = self._parse_target_key(raw["old_target"], f"{field}.old_target")
                position = next((pos for pos, target in enumerate(active) if _target_identity(target) == old_key), None)
                if position is None:
                    raise _Refusal("TARGET_NOT_IN_NOTICE", f"{field}.old_target is not an active target on {notice_id} version {current.version}.", f"{field}.old_target")
                new_key = self._parse_target_key(raw["new_target"], f"{field}.new_target")
                if any(_target_identity(target) == new_key for target in active):
                    raise _Refusal("DUPLICATE_TARGET", f"{field}.new_target repeats a target already on the notice.", f"{field}.new_target")
                active[position] = NoticeTarget(target_kind=new_key[0], identifier=new_key[1], platform=new_key[2])
            adds = raw_targets.get("add") or []
            if not isinstance(adds, list):
                raise _Refusal("INVALID_TARGETS", "changes.targets.add must be an array of target objects.", "changes.targets.add")
            for index, raw in enumerate(adds):
                field = f"changes.targets.add[{index}]"
                key = self._parse_target_key(raw, field)
                if any(_target_identity(target) == key for target in active):
                    raise _Refusal("DUPLICATE_TARGET", f"{field} repeats a target already on the notice.", field)
                active.append(NoticeTarget(target_kind=key[0], identifier=key[1], platform=key[2]))

        if not active:
            raise _Refusal(
                "INVALID_TARGETS",
                "An amended notice must keep at least one target; use withdraw_takedown_notice for a full withdrawal.",
                "changes.targets",
            )

        new_case_targets: List[AllegedTarget] = []
        infringement_day = _parse_instant(case.discovered_at, "discovered_at").date()
        for target in active:
            _check_basis_for_target(
                self.config, target.target_kind, basis, target.identifier, case.work_refs, case.mark_refs, "changes.legal_basis"
            )
            existing = next((item for item in case.alleged_targets if _target_identity(item) == _target_identity(target)), None)
            if existing is None:
                claim, note = _target_statutory(self.config, [basis], case.work_refs, infringement_day)
                new_case_targets.append(
                    AllegedTarget(
                        target_kind=target.target_kind,
                        identifier=target.identifier,
                        platform=target.platform,
                        legal_bases=[basis],
                        statutory_damages_claim=claim,
                        eligibility_note=note,
                    )
                )
            elif basis not in existing.legal_bases:
                raise _Refusal(
                    "TARGET_BASIS_MISMATCH",
                    f"{basis} is not pleaded against {target.identifier} on case {case.case_id}; plead it with amend_infringement_case first.",
                    "changes.legal_basis",
                )
        if basis in _DMCA_BASES and recipient.recipient_kind != "PLATFORM":
            raise _Refusal(
                "RECIPIENT_NOT_DESIGNATED_AGENT",
                "A DMCA filing must be addressed to the service provider's designated agent; recipient_kind must be PLATFORM.",
                "changes.recipient.recipient_kind",
            )

        validated_elements = _validate_elements(element_data, basis, "changes.elements")
        clearance_ref, clearance_expires, clearance_targets = _validate_clearance(clearance_raw, active, now, "changes.cited_clearance")
        clearance_stamp = _fmt_instant(clearance_expires)
        if clearance_ref == current.cited_clearance_ref and current.clearance_expires_at != clearance_stamp:
            raise _Refusal(
                "CLEARANCE_CONTRADICTS_CASE",
                f"Notice {notice_id} records clearance {clearance_ref} expiring {current.clearance_expires_at}; a different expiry cannot be asserted.",
                "changes.cited_clearance.expires_at",
            )

        new_version = current.version + 1
        data = current.model_dump()
        data.update(
            {
                "version": new_version,
                "supersedes_version": current.version,
                "superseded_by_version": None,
                "is_current": True,
                "state": "FILED",
                "legal_basis": basis,
                "recipient": recipient.model_dump(),
                "targets": [target.model_dump() for target in active],
                "elements": validated_elements.model_dump(),
                "filed_at": _fmt_instant(now),
                "cited_bundle_ref": bundle_ref,
                "cited_clearance_ref": clearance_ref,
                "clearance_expires_at": clearance_stamp,
                "clearance_targets": clearance_targets,
                "amendment_reason_code": reason_code,
                "amendment_explanation": explanation,
                "withdrawal_reason_code": None,
                "withdrawal_explanation": None,
                "withdrawal_effective_at": None,
                "withdrawn_targets": [],
            }
        )
        try:
            new_notice = TakedownNotice(**data)
        except Exception as error:  # pragma: no cover - defensive schema guard
            raise _Refusal("INVALID_AMENDMENT", f"The amended notice does not form a valid filing: {error}", "changes")

        prior = current.model_copy(deep=True)
        prior.is_current = False
        prior.superseded_by_version = new_version
        updated_case = case.model_copy(deep=True)
        updated_case.bundle_ref = bundle_ref
        updated_case.clearance_ref = clearance_ref
        updated_case.clearance_expires_at = clearance_stamp
        updated_case.clearance_targets = clearance_targets
        if new_case_targets:
            updated_case.alleged_targets = list(updated_case.alleged_targets) + new_case_targets
        self.config.notices[f"{notice_id}@{current.version}"] = prior
        self.config.notices[f"{notice_id}@{new_version}"] = new_notice
        self.config.cases[updated_case.case_id] = updated_case
        _recompute_case_status(self.config, updated_case)
        self.config.cases[updated_case.case_id] = updated_case
        return new_notice.model_dump()

    @tool
    def withdraw_takedown_notice(
        self,
        notice_id: str,
        scope: str,
        reason_code: str,
        explanation: str,
        effective_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        targets: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, _JSONish]:
        """Withdraw a takedown notice in full or for named targets, preserving the notice history.

        RightsVault records the legal withdrawal only: it does not reinstate an account, unflag a domain or
        release a TrustGate quarantine.

        Args:
            notice_id: Notice ID to withdraw (its current version).
            scope: FULL or TARGETS.
            reason_code: MISTAKEN_SWEEP, MISIDENTIFICATION, TARGET_ALREADY_REMOVED, COUNSEL_INSTRUCTION or OTHER.
            explanation: Counsel explanation for the withdrawal.
            effective_at: ISO-8601 withdrawal instant, not before the version filed_at and not after the current instant.
            targets: Required when scope is TARGETS: objects with target_kind, identifier and platform.

        Returns:
            Dict with notice_id, version, resulting state, withdrawn_targets, withdrawal reason and instant and
            remaining_targets. A fully withdrawn notice cannot be amended or re-filed as the same version.
        """
        try:
            return self._withdraw_takedown_notice(notice_id, scope, targets, reason_code, explanation, effective_at)
        except _Refusal as refusal:
            return refusal.envelope()

    def _withdraw_takedown_notice(self, notice_id, scope, targets, reason_code, explanation, effective_at) -> Dict[str, _JSONish]:
        now = _now(self.config)
        notice_id = _req_text(notice_id, "notice_id", "notice_id must be a non-empty takedown notice ID.")
        current = _current_notice(self.config, notice_id)
        if current is None:
            raise _Refusal("UNKNOWN_NOTICE", "No takedown notice exists with that ID.", "notice_id")
        if current.state not in ("FILED", "PARTIALLY_WITHDRAWN"):
            raise _Refusal(
                "NOTICE_NOT_WITHDRAWABLE",
                f"Notice {notice_id} version {current.version} is {current.state}; only a FILED or PARTIALLY_WITHDRAWN version can be withdrawn.",
                "notice_id",
            )
        if not isinstance(scope, str) or scope not in ("FULL", "TARGETS"):
            raise _Refusal("INVALID_SCOPE", "scope must be FULL or TARGETS.", "scope")
        if not isinstance(reason_code, str) or reason_code not in _WITHDRAW_REASONS:
            raise _Refusal("INVALID_REASON_CODE", f"reason_code must be one of {', '.join(_WITHDRAW_REASONS)}.", "reason_code")
        explanation = _req_text(explanation, "explanation", "explanation must state why the filing is withdrawn.")
        effective = _parse_instant(effective_at, "effective_at")
        filed_at = _parse_instant(current.filed_at, "filed_at")
        if effective < filed_at:
            raise _Refusal(
                "WITHDRAWAL_BEFORE_FILING",
                f"effective_at {_fmt_instant(effective)} precedes the filing instant {_fmt_instant(filed_at)}.",
                "effective_at",
            )
        if effective > now:
            raise _Refusal(
                "FUTURE_WITHDRAWAL",
                f"effective_at {_fmt_instant(effective)} is later than the current instant {_fmt_instant(now)}.",
                "effective_at",
            )
        active = _active_targets(current)
        if not active:
            raise _Refusal("NO_ACTIVE_TARGETS", f"Notice {notice_id} version {current.version} has no active targets to withdraw.", "notice_id")
        if scope == "FULL":
            chosen = list(active)
        else:
            if not isinstance(targets, list) or not targets:
                raise _Refusal("INVALID_TARGETS", "targets is required when scope is TARGETS.", "targets")
            chosen = []
            for index, raw in enumerate(targets):
                field = f"targets[{index}]"
                key = self._parse_target_key(raw, field)
                match = next((target for target in active if _target_identity(target) == key), None)
                if match is None:
                    raise _Refusal(
                        "TARGET_NOT_IN_NOTICE",
                        f"{field} ({key[1]}) is not an active target on {notice_id} version {current.version}.",
                        field,
                    )
                if all(_target_identity(item) != key for item in chosen):
                    chosen.append(match)
        chosen_keys = {_target_identity(item) for item in chosen}
        remaining = [target for target in active if _target_identity(target) not in chosen_keys]

        updated = current.model_copy(deep=True)
        existing_withdrawn = list(current.withdrawn_targets)
        for target in chosen:
            if all(_target_identity(item) != _target_identity(target) for item in existing_withdrawn):
                existing_withdrawn.append(target.model_copy(deep=True))
        updated.withdrawn_targets = existing_withdrawn
        updated.state = "WITHDRAWN" if not remaining else "PARTIALLY_WITHDRAWN"
        updated.withdrawal_reason_code = reason_code
        updated.withdrawal_explanation = explanation
        updated.withdrawal_effective_at = _fmt_instant(effective)

        case = self.config.cases.get(current.case_ref)
        self.config.notices[f"{notice_id}@{current.version}"] = updated
        if case is not None:
            updated_case = case.model_copy(deep=True)
            _recompute_case_status(self.config, updated_case)
            self.config.cases[updated_case.case_id] = updated_case
        return {
            "notice_id": notice_id,
            "version": updated.version,
            "state": updated.state,
            "withdrawn_targets": [target.model_dump() for target in chosen],
            "withdrawal_reason_code": reason_code,
            "withdrawal_explanation": explanation,
            "withdrawal_effective_at": updated.withdrawal_effective_at,
            "remaining_targets": [target.model_dump() for target in remaining],
        }

    @tool
    def record_platform_takedown_outcome(
        self,
        notice_id: str,
        notice_version: int,
        target: Dict[str, str],
        outcome_code: str,
        effective_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        platform_reference: Optional[str] = None,
        counter_notice: Optional[Dict[str, Union[str, bool, Dict[str, str]]]] = None,
        court_action_filed: Optional[Dict[str, str]] = None,
        notes: Optional[str] = None,
    ) -> Dict[str, _JSONish]:
        """Record a platform or dispute-provider disposition against one notice version and target.

        Args:
            notice_id: Notice ID receiving the outcome.
            notice_version: Exact notice version the outcome applies to.
            target: Object with target_kind, identifier and platform identifying one target on that version.
            outcome_code: REMOVED, NO_ACTION, REJECTED_INCOMPLETE, COUNTER_NOTIFIED, RESTORED, ESCALATED_TO_COURT or TARGET_NOT_FOUND.
            effective_at: ISO-8601 instant of the platform event, at or after the filing instant and not in the future.
            platform_reference: Optional platform ticket or reference string.
            counter_notice: Required for COUNTER_NOTIFIED: received_at, signature, removed_material_identification, former_location,
                perjury_statement, contact {name, address, phone, email}, jurisdiction_consent and service_consent.
            court_action_filed: Required for ESCALATED_TO_COURT: filed_at, district_court and docket_ref.
            notes: Optional notes readable on later case reads.

        Returns:
            The outcome with outcome_id, restoration bounds for counter-notices, supersession flags and notice_state.
            Only one outcome is current per notice, version and target; the prior one stays readable.
        """
        try:
            return self._record_platform_takedown_outcome(
                notice_id, notice_version, target, outcome_code, effective_at, platform_reference, counter_notice, court_action_filed, notes
            )
        except _Refusal as refusal:
            return refusal.envelope()

    def _record_platform_takedown_outcome(
        self, notice_id, notice_version, target, outcome_code, effective_at, platform_reference, counter_notice, court_action_filed, notes
    ) -> Dict[str, _JSONish]:
        now = _now(self.config)
        notice_id = _req_text(notice_id, "notice_id", "notice_id must be a non-empty takedown notice ID.")
        version = _as_int(notice_version, "notice_version", 1, 1000000)
        notice = self.config.notices.get(f"{notice_id}@{version}")
        if notice is None:
            raise _Refusal("UNKNOWN_NOTICE_VERSION", f"No notice {notice_id} version {version} exists.", "notice_version")
        if notice.state == "CLOSED":
            raise _Refusal("NOTICE_CLOSED", f"Notice {notice_id} version {version} is closed; no further outcomes can be recorded.", "notice_id")
        if not isinstance(outcome_code, str) or outcome_code not in _OUTCOME_CODES:
            raise _Refusal("INVALID_OUTCOME_CODE", f"outcome_code must be one of {', '.join(_OUTCOME_CODES)}.", "outcome_code")
        effective = _parse_instant(effective_at, "effective_at")
        filed_at = _parse_instant(notice.filed_at, "filed_at")
        if effective < filed_at:
            raise _Refusal(
                "OUTCOME_BEFORE_FILING",
                f"effective_at {_fmt_instant(effective)} precedes the filing instant {_fmt_instant(filed_at)}.",
                "effective_at",
            )
        if effective > now:
            raise _Refusal(
                "FUTURE_EFFECTIVE_TIME",
                f"effective_at {_fmt_instant(effective)} is later than the current instant {_fmt_instant(now)}.",
                "effective_at",
            )
        target_key = self._parse_target_key(target, "target")
        match = next((item for item in notice.targets if _target_identity(item) == target_key), None)
        if match is None:
            raise _Refusal("TARGET_NOT_IN_NOTICE", f"target {target_key[1]} is not on {notice_id} version {version}.", "target")
        withdrawn_keys = {_target_identity(item) for item in notice.withdrawn_targets}
        if _target_identity(match) in withdrawn_keys:
            raise _Refusal(
                "TARGET_WITHDRAWN",
                f"{match.identifier} is withdrawn on {notice_id} version {version}; a withdrawn target cannot receive a disposition.",
                "target",
            )
        prior = _current_outcome(self.config, notice_id, version, match)
        platform_reference = _opt_text(platform_reference, "platform_reference", "platform_reference must be a string when supplied.")
        notes = _opt_text(notes, "notes", "notes must be a string when supplied.")

        counter: Optional[CounterNotice] = None
        deadline: Optional[str] = None
        outer_deadline: Optional[str] = None
        court: Optional[CourtAction] = None
        restored_at: Optional[str] = None

        if outcome_code == "COUNTER_NOTIFIED":
            counter = self._validate_counter_notice(counter_notice, notice, effective, now)
            received = _parse_instant(counter.received_at, "counter_notice.received_at")
            deadline = _fmt_instant(_business_days_after(received, 10))
            outer_deadline = _fmt_instant(_business_days_after(received, 14))
        elif counter_notice is not None:
            raise _Refusal(
                "UNEXPECTED_COUNTER_NOTICE", "counter_notice is only accepted with outcome_code COUNTER_NOTIFIED.", "counter_notice"
            )

        if outcome_code == "RESTORED":
            if prior is None or prior.outcome_code != "COUNTER_NOTIFIED":
                raise _Refusal(
                    "OUTCOME_CONTRADICTS_RECORD",
                    "RESTORED requires a prior COUNTER_NOTIFIED outcome for this notice, version and target.",
                    "outcome_code",
                )
            if prior.court_action_filed is not None:
                raise _Refusal(
                    "OUTCOME_CONTRADICTS_RECORD",
                    "RESTORED is unavailable once a court action is recorded; the restoration window is frozen.",
                    "outcome_code",
                )
            if prior.restoration_deadline is None or effective < _parse_instant(prior.restoration_deadline, "restoration_deadline"):
                raise _Refusal(
                    "OUTCOME_CONTRADICTS_RECORD",
                    f"RESTORED cannot occur before the 10th business-day bound {prior.restoration_deadline}.",
                    "effective_at",
                )
            deadline = prior.restoration_deadline
            outer_deadline = prior.restoration_outer_deadline
            counter = prior.counter_notice
            restored_at = _fmt_instant(effective)
        elif outcome_code == "ESCALATED_TO_COURT":
            if prior is None or prior.outcome_code != "COUNTER_NOTIFIED":
                raise _Refusal(
                    "OUTCOME_CONTRADICTS_RECORD",
                    "ESCALATED_TO_COURT requires a prior COUNTER_NOTIFIED outcome for this notice, version and target.",
                    "outcome_code",
                )
            court = self._validate_court_action(court_action_filed, notice, now)
            deadline = prior.restoration_deadline
            outer_deadline = prior.restoration_outer_deadline
            counter = prior.counter_notice
        elif court_action_filed is not None:
            raise _Refusal(
                "UNEXPECTED_COURT_ACTION", "court_action_filed is only accepted with outcome_code ESCALATED_TO_COURT.", "court_action_filed"
            )

        outcome_id = self._alloc_outcome_id()
        outcome = PlatformOutcome(
            outcome_id=outcome_id,
            notice_ref=notice_id,
            notice_version=version,
            target=match.model_copy(deep=True),
            outcome_code=outcome_code,
            effective_at=_fmt_instant(effective),
            platform_reference=platform_reference,
            notes=notes,
            counter_notice=counter,
            restoration_deadline=deadline,
            restoration_outer_deadline=outer_deadline,
            court_action_filed=court,
            restored_at=restored_at,
            supersedes_outcome_id=prior.outcome_id if prior is not None else None,
            superseded_by_outcome_id=None,
            is_current=True,
        )
        if prior is not None:
            replaced = prior.model_copy(deep=True)
            replaced.is_current = False
            replaced.superseded_by_outcome_id = outcome_id
            self.config.outcomes[replaced.outcome_id] = replaced
        self.config.outcomes[outcome.outcome_id] = outcome
        payload = outcome.model_dump()
        payload["notice_state"] = notice.state
        return payload

    @tool
    def get_takedown_notice(self, notice_id: str, version: Optional[int] = None) -> Dict[str, _JSONish]:
        """Read one exact notice version with its statutory text, citations, targets and withdrawal state.

        Args:
            notice_id: Notice ID to read, such as the value returned by file_takedown_notice.
            version: Optional exact version; the current version is returned when omitted.

        Returns:
            The notice version with recipient, targets, statutory elements, filed_at, cited bundle and clearance,
            supersession flags, withdrawn_targets and derived active_targets. Prior versions stay readable.
        """
        try:
            notice_id = _req_text(notice_id, "notice_id", "notice_id must be a non-empty takedown notice ID.")
            versions = _notice_versions(self.config, notice_id)
            if not versions:
                raise _Refusal("UNKNOWN_NOTICE_VERSION", "No notice exists with that ID and version.", "notice_id")
            if version is None:
                chosen = next((item for item in versions if item.is_current), versions[-1])
            else:
                wanted = _as_int(version, "version", 1, 1000000)
                chosen = next((item for item in versions if item.version == wanted), None)
                if chosen is None:
                    raise _Refusal("UNKNOWN_NOTICE_VERSION", f"No notice {notice_id} version {wanted} exists.", "version")
            payload = chosen.model_dump()
            payload["active_targets"] = [target.model_dump() for target in _active_targets(chosen)]
            return payload
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def close_infringement_case(self, case_id: str, resolution: str, summary: str) -> Dict[str, _JSONish]:
        """Close a case as resolved or no-action once its current notice targets reached final dispositions.

        Args:
            case_id: Case ID to close.
            resolution: RESOLVED (targets removed, restored or escalated to court) or NO_ACTION (withdrawn or no action).
            summary: Terminal closure summary stored on the case.

        Returns:
            Dict with case_id, resulting CLOSED_RESOLVED or CLOSED_NO_ACTION status, closed_at, closure_summary and the
            notice versions closed. Refusals leave every record unchanged.
        """
        try:
            return self._close_infringement_case(case_id, resolution, summary)
        except _Refusal as refusal:
            return refusal.envelope()

    def _close_infringement_case(self, case_id, resolution, summary) -> Dict[str, _JSONish]:
        case = self._get_case(case_id)
        if case.status in ("CLOSED_RESOLVED", "CLOSED_NO_ACTION"):
            raise _Refusal("CASE_ALREADY_CLOSED", f"Case {case.case_id} is already {case.status}.", "case_id")
        if not isinstance(resolution, str) or resolution not in ("RESOLVED", "NO_ACTION"):
            raise _Refusal("INVALID_RESOLUTION", "resolution must be RESOLVED or NO_ACTION.", "resolution")
        summary = _req_text(summary, "summary", "summary must be a non-empty terminal closure summary.")
        now = _now(self.config)
        current_notices = sorted(
            (notice for notice in self.config.notices.values() if notice.case_ref == case.case_id and notice.is_current),
            key=lambda notice: notice.notice_id,
        )

        if resolution == "RESOLVED":
            pending = []
            achieved = []
            for notice in current_notices:
                if notice.state == "WITHDRAWN":
                    continue
                for target in _active_targets(notice):
                    outcome = _current_outcome(self.config, notice.notice_id, notice.version, target)
                    if outcome is not None and outcome.outcome_code in ("REMOVED", "RESTORED", "ESCALATED_TO_COURT"):
                        achieved.append(outcome.outcome_id)
                    if outcome is None or outcome.outcome_code not in _FINAL_OUTCOMES:
                        pending.append(f"{target.identifier} on {notice.notice_id}@{notice.version}")
            if pending:
                raise _Refusal(
                    "CASE_NOT_READY_TO_CLOSE",
                    "These targets still lack a final outcome (REMOVED, RESTORED, ESCALATED_TO_COURT or TARGET_NOT_FOUND): "
                    + ", ".join(pending)
                    + ". Withdraw them instead if the filing should not continue.",
                    "resolution",
                )
            if not achieved:
                raise _Refusal(
                    "CASE_NOT_READY_TO_CLOSE",
                    "RESOLVED requires at least one current target outcome of REMOVED, RESTORED or ESCALATED_TO_COURT.",
                    "resolution",
                )
        else:
            pending = []
            for notice in current_notices:
                if notice.state == "WITHDRAWN":
                    continue
                for target in _active_targets(notice):
                    outcome = _current_outcome(self.config, notice.notice_id, notice.version, target)
                    if outcome is None or outcome.outcome_code not in _NO_ACTION_OUTCOMES:
                        pending.append(f"{target.identifier} on {notice.notice_id}@{notice.version}")
            if pending:
                raise _Refusal(
                    "CASE_NOT_READY_TO_CLOSE",
                    "NO_ACTION requires every current notice to be withdrawn or every active target to have NO_ACTION or "
                    "TARGET_NOT_FOUND: " + ", ".join(pending) + ".",
                    "resolution",
                )

        updated_case = case.model_copy(deep=True)
        updated_case.status = "CLOSED_RESOLVED" if resolution == "RESOLVED" else "CLOSED_NO_ACTION"
        updated_case.closed_at = _fmt_instant(now)
        updated_case.closure_summary = summary
        closed_notices = []
        for notice in current_notices:
            closed = notice.model_copy(deep=True)
            closed.state = "CLOSED"
            self.config.notices[f"{closed.notice_id}@{closed.version}"] = closed
            closed_notices.append(f"{closed.notice_id}@{closed.version}")
        self.config.cases[updated_case.case_id] = updated_case
        return {
            "case_id": updated_case.case_id,
            "status": updated_case.status,
            "closed_at": updated_case.closed_at,
            "closure_summary": updated_case.closure_summary,
            "notices_closed": closed_notices,
        }


TOOL_CLASS = RightsVault
