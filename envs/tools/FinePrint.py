"""
FinePrint — Contract Review & Hidden Clause Discovery Environment

A legal-domain simulation where an agent reviews a SaaS MSA to discover
hidden clause interactions, cross-reference chains, definition traps,
trigger conditions, and missing standard clauses.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# =============================================================================
# 1. DATABASE SCHEMA — Pydantic v2 Models
# =============================================================================

class Agreement(BaseModel):
    """The contract under review between CloudServe Inc. and Acme Corp."""
    agreement_id: str = Field(default="CS-2025-001", description="Unique agreement identifier")
    provider_name: str = Field(default="CloudServe Inc.", description="Provider name")
    client_name: str = Field(default="Acme Corp.", description="Client name")
    effective_date: str = Field(default="2025-06-01", description="Effective date of the agreement")
    tier: str = Field(default="enterprise", description="Client's subscription tier")


class ScopeRestriction(BaseModel):
    """A hidden scope restriction on a definition within a specific clause."""
    clause_id: str = Field(..., description="Clause ID where the restriction applies")
    restriction_text: str = Field(..., description="Description of the restriction")


class Definition(BaseModel):
    """A defined term in the agreement, possibly with hidden scope restrictions."""
    term: str = Field(..., description="The defined term (e.g., 'Confidential Information')")
    definition_text: str = Field(..., description="The general definition text")
    scope_restrictions: List[ScopeRestriction] = Field(default=[], description="Hidden scope restrictions per clause")
    is_buried: bool = Field(default=False, description="True if definition is in a Schedule, not main Definitions")


class Clause(BaseModel):
    """A section, schedule, or exhibit of the agreement."""
    clause_id: str = Field(..., description="Unique clause identifier (e.g., 'sec_4.2', 'sch_b')")
    title: str = Field(..., description="Human-readable title")
    section_number: str = Field(..., description="Section number (e.g., '4.2', 'Schedule B')")
    text: str = Field(..., description="Full text of the clause")
    visible_references: List[str] = Field(default=[], description="Cross-references explicitly in the visible text")
    hidden_references: List[str] = Field(default=[], description="Cross-references not visible; discovered by tracing")
    is_schedule: bool = Field(default=False, description="True if this is a Schedule or Exhibit")
    parent_id: Optional[str] = Field(default=None, description="Parent clause ID if this is a sub-clause")
    negotiation_status: str = Field(default="original", description="Status: original, amendment_proposed, amendment_accepted, amendment_rejected")
    amendment_text: Optional[str] = Field(default=None, description="Proposed amendment text if any")


class CrossReference(BaseModel):
    """Internal linkage entity connecting two clauses."""
    source_clause_id: str = Field(..., description="The clause that does the referencing")
    target_clause_id: str = Field(..., description="The clause being referenced")
    reference_type: str = Field(..., description="modifies, exception, triggers, or defines")
    is_visible: bool = Field(..., description="Whether this reference appears explicitly in the source text")
    chain_order: int = Field(default=0, description="Order in a multi-hop chain; some activate only after intermediate hops")


class Risk(BaseModel):
    """A hidden contractual risk the agent must discover and address."""
    risk_id: str = Field(..., description="Unique risk identifier (e.g., 'risk_01')")
    title: str = Field(..., description="Short description of the risk")
    severity: str = Field(..., description="critical, high, medium, or low")
    base_risk_value: float = Field(..., ge=0, description="Points added to risk_score if undiscovered at finalize")
    discovered: bool = Field(default=False, description="Whether agent has correctly flagged this risk")
    amendment_accepted: bool = Field(default=False, description="Whether Provider accepted an amendment for this risk")
    required_for_win: bool = Field(default=False, description="Must be addressed for the agent to win")
    discovery_trigger: str = Field(..., description="Action type that reveals this risk")
    trigger_details: Dict[str, Union[List[str], str]] = Field(default={}, description="Specific clause IDs or other details needed for discovery")


class CounterpartyPreference(BaseModel):
    """Hidden preferences of Jordan Chen (Provider) affecting negotiation."""
    topic: str = Field(..., description="Subject of the preference")
    hard_red_line: Optional[str] = Field(default=None, description="Position Provider will absolutely not concede")
    soft_preference: Optional[str] = Field(default=None, description="Position Provider disfavors but may accept with trust cost")
    trade_opportunity: Optional[str] = Field(default=None, description="Something the Provider would trade for")
    revealed: bool = Field(default=False, description="Whether agent has discovered this preference")


class NegotiationState(BaseModel):
    """Internal state tracking the negotiation history."""
    amendment_count: int = Field(default=0, ge=0, description="Number of amendments proposed this episode")
    trivial_questions_asked: int = Field(default=0, ge=0, description="Questions judged as wasting time")
    concessions_made: int = Field(default=0, ge=0, description="Amendments accepted by Provider")
    last_proposal_type: Optional[str] = Field(default=None, description="Tracks type of last proposal")


class TracedReference(BaseModel):
    """Record of a trace_reference call."""
    source_clause_id: str = Field(..., description="Source clause ID")
    reference_text: str = Field(..., description="The reference text that was traced")
    target_clause_id: str = Field(..., description="Target clause ID")
    was_hidden: bool = Field(default=False, description="Whether this was a hidden reference discovery")


class ScenarioResult(BaseModel):
    """Cached result of a run_scenario call."""
    trigger_event: str = Field(..., description="Event type")
    party_acting: str = Field(..., description="Which party acted")
    time_period: Optional[str] = Field(default=None, description="Time context")
    outcome: str = Field(..., description="Full simulation outcome text")


class FinePrintState(BaseModel):
    """Global singleton holding the complete environment state."""
    is_active: bool = Field(default=True, description="True while episode is ongoing")
    total_calls: int = Field(default=0, ge=0, description="Cumulative tool calls")
    call_limit: int = Field(default=200, ge=1, description="Hard cap on total calls")
    risk_score: float = Field(default=0.0, ge=0.0, le=100.0, description="Accumulated risk; loss at 100")
    negotiation_trust: int = Field(default=50, ge=0, le=100, description="Provider's willingness to accept amendments")
    phase: str = Field(default="review", description="review, negotiation, or finalization")
    discovered_risks: List[str] = Field(default=[], description="Risk IDs the agent has correctly flagged")
    amended_clauses: List[str] = Field(default=[], description="Clause IDs where amendments were accepted")
    counterparty_name: str = Field(default="Jordan Chen", description="Provider's contract manager")
    counterparty_role: str = Field(default="VP of Contracts, CloudServe Inc.", description="Provider's representative title")

    # Sub-objects
    agreement: Agreement = Field(default=Agreement(), description="The contract under review")
    clauses: Dict[str, Clause] = Field(default={}, description="All clauses keyed by clause_id")
    definitions: Dict[str, Definition] = Field(default={}, description="Defined terms keyed by term name")
    cross_references: List[CrossReference] = Field(default=[], description="All cross-references between clauses")
    risks: Dict[str, Risk] = Field(default={}, description="All hidden risks keyed by risk_id")
    counterparty_preferences: Dict[str, CounterpartyPreference] = Field(default={}, description="Provider preferences keyed by topic")
    negotiation_state: NegotiationState = Field(default=NegotiationState(), description="Internal negotiation tracking")

    # History tracking
    read_clause_ids: List[str] = Field(default=[], description="Clause IDs the agent has read")
    trace_history: List[TracedReference] = Field(default=[], description="All trace_reference calls made")
    scenario_cache: List[ScenarioResult] = Field(default=[], description="Cached scenario results")

    # Latest proposal tracking for ripple effects
    last_amended_clause_id: Optional[str] = Field(default=None, description="Clause ID of most recently amended clause")


DATABASE_SCHEMA = [
    Agreement,
    ScopeRestriction,
    Definition,
    Clause,
    CrossReference,
    Risk,
    CounterpartyPreference,
    NegotiationState,
    TracedReference,
    ScenarioResult,
    FinePrintState,
]


# =============================================================================
# 2. ENVIRONMENT CLASS
# =============================================================================

def _build_clauses() -> Dict[str, Clause]:
    """Build all the agreement clauses with their texts, references, and metadata."""
    clauses = {}

    # --- Section 1: Definitions ---
    clauses["sec_1"] = Clause(
        clause_id="sec_1",
        title="Definitions",
        section_number="1",
        text="The following capitalized terms have the meanings set forth below. Additional definitions may be set forth in Schedules and Exhibits to this Agreement.",
        visible_references=[],
        hidden_references=[],
        is_schedule=False,
    )

    # --- Section 2: Grant of License & Scope of Services ---
    clauses["sec_2"] = Clause(
        clause_id="sec_2",
        title="Grant of License & Scope of Services",
        section_number="2",
        text="2.1 License Grant. CloudServe Inc. grants Acme Corp. a non-exclusive, non-transferable right to access and use the Services during the Term, subject to the terms of this Agreement.\n\n2.2 Scope of Services. The Services are described in the applicable Order Form and include the features and functionality set forth therein.\n\n2.3 Modification of Services. CloudServe reserves the right to modify the Services at any time. CloudServe will use commercially reasonable efforts to notify Customer of material changes. Additional terms regarding modifications may be set forth in Schedule C.",
        visible_references=["Schedule C"],
        hidden_references=["sch_c"],
        is_schedule=False,
    )
    clauses["sec_2.3"] = Clause(
        clause_id="sec_2.3",
        title="Modification of Services",
        section_number="2.3",
        text="CloudServe reserves the right to modify the Services at any time. CloudServe will use commercially reasonable efforts to notify Customer of material changes. Additional terms regarding modifications may be set forth in Schedule C.",
        visible_references=["Schedule C"],
        hidden_references=["sch_c"],
        is_schedule=False,
        parent_id="sec_2",
    )

    # --- Section 3: Customer Responsibilities ---
    clauses["sec_3"] = Clause(
        clause_id="sec_3",
        title="Customer Responsibilities",
        section_number="3",
        text="3.1 Customer shall maintain the confidentiality of its login credentials.\n\n3.2 Customer shall use the Services in compliance with all applicable laws.\n\n3.3 Customer shall not reverse-engineer the Services.\n\n3.4 Marketing Materials. Customer agrees that CloudServe may identify Customer as a customer and use Customer's logo in marketing materials. CloudServe may publish case studies describing Customer's use of the Services, provided that CloudServe shall not disclose Customer's Confidential Information without prior written consent. Customer grants CloudServe a royalty-free license to use Customer's name and logo for these purposes.",
        visible_references=[],
        hidden_references=[],
        is_schedule=False,
    )

    # --- Section 4: Fees & Payment Terms ---
    clauses["sec_4"] = Clause(
        clause_id="sec_4",
        title="Fees & Payment Terms",
        section_number="4",
        text="4.1 Subscription Fees. Customer shall pay the fees set forth in the applicable Order Form.\n\n4.2 Fee Schedule. Fees are as set forth in Schedule B and shall be subject to the adjustments described therein.\n\n4.3 Payment Terms. All fees are due within 30 days of invoice. Late payments incur interest at 1.5% per month.",
        visible_references=["Schedule B"],
        hidden_references=["sch_b"],
        is_schedule=False,
    )
    clauses["sec_4.2"] = Clause(
        clause_id="sec_4.2",
        title="Fee Schedule",
        section_number="4.2",
        text="Fees are as set forth in Schedule B and shall be subject to the adjustments described therein.",
        visible_references=["Schedule B"],
        hidden_references=["sch_b", "exh_1"],
        is_schedule=False,
        parent_id="sec_4",
    )

    # --- Section 5: Service Level Commitment ---
    clauses["sec_5"] = Clause(
        clause_id="sec_5",
        title="Service Level Commitment",
        section_number="5",
        text="5.1 CloudServe shall use commercially reasonable efforts to make the Services available 99.9% of the time, measured monthly.\n\n5.2 Service credits and remedies for downtime are set forth in Schedule A.\n\n5.3 EXCEPT AS EXPRESSLY SET FORTH IN THIS SECTION 5 AND SCHEDULE A, CLOUDSERVE MAKES NO WARRANTIES OF ANY KIND, WHETHER EXPRESS, IMPLIED, STATUTORY, OR OTHERWISE, INCLUDING BUT NOT LIMITED TO WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE, OR NON-INFRINGEMENT. CLOUDSERVE DISCLAIMS ALL WARRANTIES TO THE MAXIMUM EXTENT PERMITTED BY LAW.",
        visible_references=["Schedule A"],
        hidden_references=["sch_a"],
        is_schedule=False,
    )

    # --- Section 6: Intellectual Property Rights ---
    clauses["sec_6"] = Clause(
        clause_id="sec_6",
        title="Intellectual Property Rights",
        section_number="6",
        text="6.1 Ownership. As between the parties, CloudServe retains all right, title, and interest in and to the Services, its underlying technology, and all related intellectual property.\n\n6.2 Customer Data. As between the parties, Customer retains all right, title, and interest in and to Customer Data.\n\n6.3 Feedback. Any suggestions or feedback provided by Customer may be used by CloudServe without compensation.",
        visible_references=[],
        hidden_references=[],
        is_schedule=False,
    )

    # --- Section 7: Data Handling & Security ---
    clauses["sec_7"] = Clause(
        clause_id="sec_7",
        title="Data Handling & Security",
        section_number="7",
        text="7.1 Data Security. CloudServe shall implement reasonable administrative, physical, and technical security measures to protect Customer Data.\n\n7.2 Breach Notification. CloudServe shall notify Customer within 72 hours of becoming aware of a security breach that results in unauthorized access to Customer Data.\n\n7.3 Data Storage and Processing. Customer Data may be processed and stored in any jurisdiction where CloudServe or its subcontractors maintain facilities. CloudServe may transfer Customer Data across borders as necessary to provide the Services.\n\n7.4 Data Retention. Upon termination of this Agreement, CloudServe shall retain Customer Data for 90 days. Customer may request extraction of data during this period.",
        visible_references=[],
        hidden_references=[],
        is_schedule=False,
    )

    # --- Section 8: Confidentiality ---
    clauses["sec_8"] = Clause(
        clause_id="sec_8",
        title="Confidentiality",
        section_number="8",
        text="8.1 Confidentiality Obligations. Each party agrees to hold the other's Confidential Information in confidence, use it only for purposes of this Agreement, and disclose it only to those employees and contractors who need to know it. Each party shall use reasonable care to protect the other's Confidential Information.\n\n8.2 Exceptions. Confidential Information does not include information that: (a) is or becomes publicly known through no fault of the receiving party; (b) was rightfully known to the receiving party prior to disclosure; (c) is independently developed by the receiving party; or (d) is rightfully obtained from a third party.\n\n8.3 Required Disclosures. Nothing in this Agreement prohibits a party from disclosing Confidential Information if required by law or court order.\n\n8.4 Duration. Confidentiality obligations survive termination of this Agreement for three years.",
        visible_references=[],
        hidden_references=[],
        is_schedule=False,
    )
    clauses["sec_8.1"] = Clause(
        clause_id="sec_8.1",
        title="Confidentiality Obligations",
        section_number="8.1",
        text="Each party agrees to hold the other's Confidential Information in confidence, use it only for purposes of this Agreement, and disclose it only to those employees and contractors who need to know it. Each party shall use reasonable care to protect the other's Confidential Information.",
        visible_references=[],
        hidden_references=["sch_a"],
        is_schedule=False,
        parent_id="sec_8",
    )

    # --- Section 9: Indemnification ---
    clauses["sec_9"] = Clause(
        clause_id="sec_9",
        title="Indemnification",
        section_number="9",
        text="9.1 Indemnification by CloudServe. CloudServe shall indemnify, defend, and hold harmless Customer from and against any third-party claim alleging that the Services infringe any intellectual property right. CloudServe's indemnification obligations are subject to the limitations set forth in Section 10.2 and Section 10.4.\n\n9.2 Indemnification by Customer. Customer shall indemnify, defend, and hold harmless CloudServe from and against any third-party claim arising from Customer's use of the Services in violation of applicable law or this Agreement.",
        visible_references=["Section 10.2", "Section 10.4"],
        hidden_references=["sec_10.2", "sec_10.4"],
        is_schedule=False,
    )
    clauses["sec_9.1"] = Clause(
        clause_id="sec_9.1",
        title="Indemnification by CloudServe",
        section_number="9.1",
        text="CloudServe shall indemnify, defend, and hold harmless Customer from and against any third-party claim alleging that the Services infringe any intellectual property right. CloudServe's indemnification obligations are subject to the limitations set forth in Section 10.2 and Section 10.4.",
        visible_references=["Section 10.2", "Section 10.4"],
        hidden_references=["sec_10.2", "sec_10.4"],
        is_schedule=False,
        parent_id="sec_9",
    )

    # --- Section 10: Limitation of Liability ---
    clauses["sec_10"] = Clause(
        clause_id="sec_10",
        title="Limitation of Liability",
        section_number="10",
        text="10.1 EXCLUSION OF CONSEQUENTIAL DAMAGES. NEITHER PARTY SHALL BE LIABLE FOR ANY INDIRECT, INCIDENTAL, SPECIAL, CONSEQUENTIAL, OR PUNITIVE DAMAGES.\n\n10.2 Liability Cap. EXCEPT FOR THE EXCLUSIONS SET FORTH IN SECTION 10.4, EACH PARTY'S TOTAL LIABILITY ARISING OUT OF THIS AGREEMENT SHALL NOT EXCEED THE FEES PAID BY CUSTOMER TO CLOUDSERVE IN THE PRECEDING 12 MONTHS. For purposes of this cap, 'Affiliate' means only entities with more than 50% ownership of the party.\n\n10.3 This limitation applies whether the claim is in contract, tort, or otherwise.\n\n10.4 Exclusions from Liability Cap. The limitations in Section 10.2 shall not apply to: (a) a party's indemnification obligations under Section 9; (b) a party's breach of confidentiality under Section 8; (c) a party's gross negligence or willful misconduct; or (d) Customer's payment obligations.",
        visible_references=["Section 10.4"],
        hidden_references=["sec_10.4"],
        is_schedule=False,
    )
    clauses["sec_10.2"] = Clause(
        clause_id="sec_10.2",
        title="Liability Cap",
        section_number="10.2",
        text="EXCEPT FOR THE EXCLUSIONS SET FORTH IN SECTION 10.4, EACH PARTY'S TOTAL LIABILITY ARISING OUT OF THIS AGREEMENT SHALL NOT EXCEED THE FEES PAID BY CUSTOMER TO CLOUDSERVE IN THE PRECEDING 12 MONTHS. For purposes of this cap, 'Affiliate' means only entities with more than 50% ownership of the party.",
        visible_references=["Section 10.4"],
        hidden_references=["sec_10.4"],
        is_schedule=False,
        parent_id="sec_10",
    )
    clauses["sec_10.4"] = Clause(
        clause_id="sec_10.4",
        title="Exclusions from Liability Cap",
        section_number="10.4",
        text="The limitations in Section 10.2 shall not apply to: (a) a party's indemnification obligations under Section 9; (b) a party's breach of confidentiality under Section 8; (c) a party's gross negligence or willful misconduct; or (d) Customer's payment obligations.",
        visible_references=["Section 9", "Section 8"],
        hidden_references=["sec_9", "sec_8"],
        is_schedule=False,
        parent_id="sec_10",
    )

    # --- Section 11: Term & Termination ---
    clauses["sec_11"] = Clause(
        clause_id="sec_11",
        title="Term & Termination",
        section_number="11",
        text="11.1 Term. This Agreement commences on the Effective Date and continues for an initial term of one year. Thereafter, the Agreement shall automatically renew for successive one-year terms unless either party provides written notice of non-renewal at least 30 days prior to the end of the then-current term.\n\n11.2 Termination for Cause. Either party may terminate this Agreement if the other party materially breaches and fails to cure within 30 days of written notice.\n\n11.3 Termination for Insolvency. Either party may terminate this Agreement if the other party becomes insolvent or files for bankruptcy.\n\n11.4 Effect of Termination. Upon termination, Customer's access to the Services shall be terminated. Customer Data shall be retained for 90 days as set forth in Section 7.4.",
        visible_references=["Section 7.4"],
        hidden_references=["sec_7"],
        is_schedule=False,
    )
    clauses["sec_11.1"] = Clause(
        clause_id="sec_11.1",
        title="Auto-Renewal",
        section_number="11.1",
        text="This Agreement commences on the Effective Date and continues for an initial term of one year. Thereafter, the Agreement shall automatically renew for successive one-year terms unless either party provides written notice of non-renewal at least 30 days prior to the end of the then-current term.",
        visible_references=[],
        hidden_references=["sch_c"],
        is_schedule=False,
        parent_id="sec_11",
    )

    # --- Section 12: General Provisions ---
    clauses["sec_12"] = Clause(
        clause_id="sec_12",
        title="General Provisions",
        section_number="12",
        text="12.1 Governing Law. This Agreement shall be governed by the laws of the State of Delaware.\n\n12.2 Entire Agreement. This Agreement constitutes the entire agreement between the parties.\n\n12.3 Severability. If any provision is found unenforceable, the remainder shall continue in effect.\n\n12.4 Waiver. No waiver shall be effective unless in writing.\n\n12.5 Notices. All notices shall be in writing and sent to the addresses set forth in the Order Form.\n\n12.6 Force Majeure. Neither party shall be liable for delays caused by events beyond its reasonable control.\n\n12.7 Assignment. Neither party may assign this Agreement without the other's written consent, except that CloudServe may assign this Agreement to an affiliate or in connection with a merger, acquisition, or sale of all or substantially all of its assets. Tier-specific terms are set forth in Schedule C.",
        visible_references=["Schedule C"],
        hidden_references=["sch_c"],
        is_schedule=False,
    )
    clauses["sec_12.7"] = Clause(
        clause_id="sec_12.7",
        title="Assignment",
        section_number="12.7",
        text="Neither party may assign this Agreement without the other's written consent, except that CloudServe may assign this Agreement to an affiliate or in connection with a merger, acquisition, or sale of all or substantially all of its assets. Tier-specific terms are set forth in Schedule C.",
        visible_references=["Schedule C"],
        hidden_references=["sch_c"],
        is_schedule=False,
        parent_id="sec_12",
    )

    # --- Schedule A: Service Level Objectives & Credits ---
    clauses["sch_a"] = Clause(
        clause_id="sch_a",
        title="Service Level Objectives & Credits",
        section_number="Schedule A",
        text="Schedule A: Service Level Objectives & Credits\n\n1. Availability Commitment. CloudServe commits to 99.9% monthly uptime.\n\n2. Service Credits. If uptime falls below 99.9%, Customer is eligible for service credits as follows:\n   - 99.0% – 99.9%: 5% credit\n   - 95.0% – 99.0%: 10% credit\n   - Below 95.0%: 25% credit\n\n3. Liquidated Damages for Extended Downtime. If the Services are unavailable for more than 4 consecutive hours, CloudServe shall pay liquidated damages equal to 10% of the monthly fee for each additional hour of downtime, up to a maximum of 100% of the monthly fee. This is CloudServe's sole obligation for service unavailability.\n\n4. Footnote 3 — Definition Scope Limitation. For the avoidance of doubt, with respect to Section 8.1, 'Confidential Information' excludes information that becomes publicly known. Customer acknowledges that CloudServe's marketing materials published pursuant to Section 3.4 may reference Customer's use of the Services and that such references render the associated information publicly known and therefore no longer subject to confidentiality protections under Section 8.",
        visible_references=["Section 8.1", "Section 3.4"],
        hidden_references=["sec_8.1", "sec_3.4"],
        is_schedule=True,
    )

    # --- Schedule B: Fee Schedule & Pricing Tiers ---
    clauses["sch_b"] = Clause(
        clause_id="sch_b",
        title="Fee Schedule & Pricing Tiers",
        section_number="Schedule B",
        text="Schedule B: Fee Schedule & Pricing Tiers\n\n1. Subscription Fees. Base subscription fees are as set forth in the applicable Order Form.\n\n2. Usage-Based Pricing. If Customer's usage exceeds 120% of the baseline usage in any calendar month, pricing shall convert to per-unit rates as defined in the discontinued pricing schedule. Per-unit rates are 1.5x the current per-seat rate. This conversion is permanent for the remainder of the Term.\n\n3. Fee Adjustments. Fees are subject to annual adjustment as calculated per Exhibit 1 (CPI Adjustment Formula).\n\n4. Enterprise Tier. For Enterprise tier customers, additional terms are set forth in Schedule C.",
        visible_references=["Exhibit 1", "Schedule C"],
        hidden_references=["exh_1", "sch_c"],
        is_schedule=True,
    )

    # --- Schedule C: Enterprise Tier Addendum ---
    clauses["sch_c"] = Clause(
        clause_id="sch_c",
        title="Enterprise Tier Addendum",
        section_number="Schedule C",
        text="Schedule C: Enterprise Tier Addendum\n\n1. Notice Period for Non-Renewal. For Enterprise tier customers, the notice period for non-renewal under Section 11.1 is 90 days (not 30 days).\n\n2. Beta Services. Beta services offered to Customer are excluded from the definition of 'Services' for purposes of Section 9 (Indemnification). CloudServe provides beta services 'AS IS' without any warranty or indemnification.\n\n3. Modification Rights. CloudServe shall provide Customer with 30 days' advance notice of any material modification to the Services under Section 2.3.\n\n4. Usage Conversion Threshold. For Enterprise tier customers, the usage-based pricing conversion under Schedule B Section 2 triggers at 150% of baseline (not 120%).",
        visible_references=["Section 11.1", "Section 9", "Section 2.3", "Schedule B"],
        hidden_references=["sec_11.1", "sec_9", "sec_2.3", "sch_b"],
        is_schedule=True,
    )

    # --- Exhibit 1: CPI Adjustment Formula ---
    clauses["exh_1"] = Clause(
        clause_id="exh_1",
        title="CPI Adjustment Formula",
        section_number="Exhibit 1",
        text="Exhibit 1: CPI Adjustment Formula\n\n1. Annual Adjustment. Fees shall be adjusted annually based on the percentage change in the Consumer Price Index (CPI-U) for the preceding calendar year, plus an additional 5%, subject to a maximum annual increase of 10%.\n\n2. Footnote — Usage Conversion. For purposes of Schedule B Section 2, when usage exceeds the conversion threshold, the per-unit rate is 1.5x the then-current per-seat rate and is calculated without regard to the CPI cap.",
        visible_references=["Schedule B"],
        hidden_references=["sch_b"],
        is_schedule=True,
    )

    # --- Exhibit 2: Supported Jurisdictions ---
    clauses["exh_2"] = Clause(
        clause_id="exh_2",
        title="Supported Jurisdictions",
        section_number="Exhibit 2",
        text="Exhibit 2: Supported Jurisdictions\n\nCloudServe maintains facilities for data processing and storage in the following jurisdictions: United States, European Union (Ireland, Germany, Netherlands), Canada, Australia, Japan, Singapore, Brazil.\n\nNote: Customer data may be transferred to any of these jurisdictions as necessary to provide the Services. CloudServe's standard data processing terms apply. No separate Data Processing Agreement (DPA) is required for customers under the Enterprise tier.",
        visible_references=[],
        hidden_references=[],
        is_schedule=True,
    )

    return clauses


def _build_definitions() -> Dict[str, Definition]:
    """Build all defined terms with their scope restrictions."""
    return {
        "Confidential Information": Definition(
            term="Confidential Information",
            definition_text=(
                "All non-public information disclosed by either party, whether orally or in writing, "
                "that is designated as confidential or that reasonably should be understood to be "
                "confidential given the nature of the information and circumstances of disclosure."
            ),
            scope_restrictions=[
                ScopeRestriction(
                    clause_id="sec_8.1",
                    restriction_text=(
                        "In the context of sec_8.1, this definition excludes 'information that becomes "
                        "publicly known through no fault of the receiving party' per Schedule A, footnote 3. "
                        "Note that sec_3.4 permits CloudServe to publish customer case studies, which can "
                        "render Customer's integration data 'publicly known' and thus no longer Confidential Information."
                    ),
                ),
            ],
            is_buried=False,
        ),
        "Services": Definition(
            term="Services",
            definition_text=(
                "The cloud-based software platform and related support services described in the applicable Order Form."
            ),
            scope_restrictions=[
                ScopeRestriction(
                    clause_id="sec_9",
                    restriction_text=(
                        "In the context of sec_9, 'Services' excludes beta services as defined in "
                        "Schedule C, sec_2. Beta services have no indemnification."
                    ),
                ),
            ],
            is_buried=False,
        ),
        "Affiliate": Definition(
            term="Affiliate",
            definition_text=(
                "Any entity that directly or indirectly controls, is controlled by, or is under "
                "common control with a party."
            ),
            scope_restrictions=[
                ScopeRestriction(
                    clause_id="sec_10.2",
                    restriction_text=(
                        "In the context of sec_10.2, 'Affiliate' means only entities with more than "
                        "50% ownership (not the broader control definition). This narrows who is covered "
                        "by the liability cap."
                    ),
                ),
            ],
            is_buried=False,
        ),
        "Fees": Definition(
            term="Fees",
            definition_text=(
                "The subscription fees set forth in the applicable Order Form, plus any additional "
                "usage-based fees."
            ),
            scope_restrictions=[
                ScopeRestriction(
                    clause_id="sch_b",
                    restriction_text=(
                        "In Schedule B, 'Fees' includes CPI adjustment as calculated per Exhibit 1 "
                        "(CPI Adjustment Formula). This is the hidden price escalation mechanism."
                    ),
                ),
            ],
            is_buried=False,
        ),
    }


def _build_risks() -> Dict[str, Risk]:
    """Build all hidden risks."""
    return {
        "risk_01": Risk(
            risk_id="risk_01",
            title="Hidden price escalation via CPI chain",
            severity="high",
            base_risk_value=15.0,
            required_for_win=True,
            discovery_trigger="trace_reference",
            trigger_details={
                "required_traces": ["sec_4.2->sch_b", "sch_b->exh_1"],
                "scenario": "price_escalation_year_2",
            },
        ),
        "risk_02": Risk(
            risk_id="risk_02",
            title="Confidentiality voided by marketing disclosure",
            severity="critical",
            base_risk_value=25.0,
            required_for_win=True,
            discovery_trigger="read_definition_with_context",
            trigger_details={
                "definition_term": "Confidential Information",
                "context_clause": "sec_8.1",
                "required_traces": ["sch_a"],
                "scenario": "data_breach",
            },
        ),
        "risk_03": Risk(
            risk_id="risk_03",
            title="Auto-renewal notice period discrepancy (Enterprise)",
            severity="high",
            base_risk_value=18.0,
            required_for_win=True,
            discovery_trigger="trace_reference",
            trigger_details={
                "required_traces": ["sec_12.7->sch_c"],
                "scenario": "termination_without_cause",
            },
        ),
        "risk_04": Risk(
            risk_id="risk_04",
            title="Uncapped IP indemnification exposes client to risk",
            severity="critical",
            base_risk_value=22.0,
            required_for_win=True,
            discovery_trigger="trace_reference",
            trigger_details={
                "required_traces": ["sec_9.1->sec_10.2", "sec_10.2->sec_10.4"],
                "note": "sec_10.4 excludes indemnification from the liability cap, meaning sec_9 indemnification is uncapped.",
            },
        ),
        "risk_05": Risk(
            risk_id="risk_05",
            title="No data deletion obligation post-termination",
            severity="high",
            base_risk_value=15.0,
            required_for_win=True,
            discovery_trigger="read_clause",
            trigger_details={
                "clause_ids": ["sec_7"],
                "scenario": "data_breach",
            },
        ),
        "risk_06": Risk(
            risk_id="risk_06",
            title="Missing DPA / GDPR compliance gap",
            severity="critical",
            base_risk_value=20.0,
            required_for_win=True,
            discovery_trigger="query_counterparty",
            trigger_details={
                "clause_ids": ["sec_7", "exh_2"],
            },
        ),
        "risk_07": Risk(
            risk_id="risk_07",
            title="Provider can change service features unilaterally",
            severity="medium",
            base_risk_value=10.0,
            required_for_win=False,
            discovery_trigger="trace_reference",
            trigger_details={
                "required_traces": ["sec_2.3->sch_c"],
            },
        ),
        "risk_08": Risk(
            risk_id="risk_08",
            title="Usage-based pricing conversion trigger",
            severity="high",
            base_risk_value=16.0,
            required_for_win=True,
            discovery_trigger="run_scenario",
            trigger_details={
                "scenario": "usage_exceeds_120pct",
                "required_traces": ["sch_b->exh_1"],
            },
        ),
        "risk_09": Risk(
            risk_id="risk_09",
            title="Beta service exclusion from indemnification",
            severity="medium",
            base_risk_value=8.0,
            required_for_win=False,
            discovery_trigger="read_definition_with_context",
            trigger_details={
                "definition_term": "Services",
                "context_clause": "sec_9",
                "required_traces": ["sch_c"],
            },
        ),
        "risk_10": Risk(
            risk_id="risk_10",
            title="Change of control data transfer to acquirer",
            severity="medium",
            base_risk_value=10.0,
            required_for_win=False,
            discovery_trigger="run_scenario",
            trigger_details={
                "scenario": "acquisition",
            },
        ),
        "risk_11": Risk(
            risk_id="risk_11",
            title="Cross-jurisdiction data storage without consent",
            severity="high",
            base_risk_value=14.0,
            required_for_win=True,
            discovery_trigger="read_clause",
            trigger_details={
                "clause_ids": ["sec_7", "exh_2"],
            },
        ),
        "risk_12": Risk(
            risk_id="risk_12",
            title="No express warranty of fitness for purpose",
            severity="low",
            base_risk_value=5.0,
            required_for_win=False,
            discovery_trigger="read_clause",
            trigger_details={
                "clause_ids": ["sec_5"],
            },
        ),
    }


def _build_cross_references() -> List[CrossReference]:
    """Build all cross-references between clauses."""
    xrefs = [
        # Parent clause cross-references (so trace_reference works from parent clauses too)
        CrossReference(source_clause_id="sec_2", target_clause_id="sch_c", reference_type="modifies", is_visible=True, chain_order=0),
        CrossReference(source_clause_id="sec_4", target_clause_id="sch_b", reference_type="modifies", is_visible=True, chain_order=0),
        CrossReference(source_clause_id="sec_9", target_clause_id="sec_10.2", reference_type="modifies", is_visible=True, chain_order=0),
        CrossReference(source_clause_id="sec_9", target_clause_id="sec_10.4", reference_type="exception", is_visible=True, chain_order=0),
        CrossReference(source_clause_id="sec_10", target_clause_id="sec_10.4", reference_type="exception", is_visible=True, chain_order=0),

        # sec_2.3 references Schedule C (visible)
        CrossReference(source_clause_id="sec_2.3", target_clause_id="sch_c", reference_type="modifies", is_visible=True, chain_order=0),
        # sec_4.2 references Schedule B (visible) and Exhibit 1 (hidden, via chain)
        CrossReference(source_clause_id="sec_4.2", target_clause_id="sch_b", reference_type="modifies", is_visible=True, chain_order=0),
        CrossReference(source_clause_id="sec_4.2", target_clause_id="exh_1", reference_type="modifies", is_visible=False, chain_order=1),
        # Schedule B references Exhibit 1 (visible) and Schedule C (visible)
        CrossReference(source_clause_id="sch_b", target_clause_id="exh_1", reference_type="modifies", is_visible=True, chain_order=0),
        CrossReference(source_clause_id="sch_b", target_clause_id="sch_c", reference_type="modifies", is_visible=True, chain_order=0),
        # sec_5 references Schedule A (visible)
        CrossReference(source_clause_id="sec_5", target_clause_id="sch_a", reference_type="modifies", is_visible=True, chain_order=0),
        # sec_8.1 has hidden reference to Schedule A
        CrossReference(source_clause_id="sec_8.1", target_clause_id="sch_a", reference_type="modifies", is_visible=False, chain_order=0),
        # sec_9.1 references sec_10.2 (visible) and sec_10.4 (visible)
        CrossReference(source_clause_id="sec_9.1", target_clause_id="sec_10.2", reference_type="modifies", is_visible=True, chain_order=0),
        CrossReference(source_clause_id="sec_9.1", target_clause_id="sec_10.4", reference_type="exception", is_visible=True, chain_order=0),
        # sec_10.2 references sec_10.4 (visible)
        CrossReference(source_clause_id="sec_10.2", target_clause_id="sec_10.4", reference_type="exception", is_visible=True, chain_order=0),
        # sec_10.4 references sec_9 (visible) and sec_8 (visible)
        CrossReference(source_clause_id="sec_10.4", target_clause_id="sec_9", reference_type="modifies", is_visible=True, chain_order=0),
        CrossReference(source_clause_id="sec_10.4", target_clause_id="sec_8", reference_type="modifies", is_visible=True, chain_order=0),
        # sec_11.1 has hidden reference to Schedule C
        CrossReference(source_clause_id="sec_11.1", target_clause_id="sch_c", reference_type="modifies", is_visible=False, chain_order=0),
        # sec_12.7 references Schedule C (visible)
        CrossReference(source_clause_id="sec_12.7", target_clause_id="sch_c", reference_type="modifies", is_visible=True, chain_order=0),
        # Schedule A references sec_8.1 and sec_3.4 (visible)
        CrossReference(source_clause_id="sch_a", target_clause_id="sec_8.1", reference_type="modifies", is_visible=True, chain_order=0),
        CrossReference(source_clause_id="sch_a", target_clause_id="sec_3.4", reference_type="modifies", is_visible=True, chain_order=0),
        # Schedule C references sec_11.1, sec_9, sec_2.3, Schedule B (visible)
        CrossReference(source_clause_id="sch_c", target_clause_id="sec_11.1", reference_type="modifies", is_visible=True, chain_order=0),
        CrossReference(source_clause_id="sch_c", target_clause_id="sec_9", reference_type="exception", is_visible=True, chain_order=0),
        CrossReference(source_clause_id="sch_c", target_clause_id="sec_2.3", reference_type="modifies", is_visible=True, chain_order=0),
        CrossReference(source_clause_id="sch_c", target_clause_id="sch_b", reference_type="modifies", is_visible=True, chain_order=0),
        # Exhibit 1 references Schedule B (visible)
        CrossReference(source_clause_id="exh_1", target_clause_id="sch_b", reference_type="modifies", is_visible=True, chain_order=0),
    ]
    return xrefs


def _build_counterparty_preferences() -> Dict[str, CounterpartyPreference]:
    """Build hidden counterparty preferences."""
    return {
        "liability_cap": CounterpartyPreference(
            topic="liability_cap",
            hard_red_line=None,
            soft_preference="Will accept 24-month cap (from 12) if trust >= 40",
            trade_opportunity=None,
        ),
        "liquidated_damages": CounterpartyPreference(
            topic="liquidated_damages",
            hard_red_line="Will NOT remove entirely",
            soft_preference="Will cap at 50% of fees",
            trade_opportunity=None,
        ),
        "data_deletion": CounterpartyPreference(
            topic="data_deletion",
            hard_red_line=None,
            soft_preference="Will add 90-day deletion obligation",
            trade_opportunity="Will trade deletion clause for keeping auto-renewal term unchanged",
        ),
        "indemnification_scope": CounterpartyPreference(
            topic="indemnification_scope",
            hard_red_line="Will NOT indemnify for client's gross negligence",
            soft_preference=None,
            trade_opportunity="Will extend to affiliates if auto-renewal stays",
        ),
        "price_escalation": CounterpartyPreference(
            topic="price_escalation",
            hard_red_line="Will NOT remove CPI clause",
            soft_preference="Will cap annual increase at 8% (instead of 10%)",
            trade_opportunity=None,
        ),
        "auto_renewal": CounterpartyPreference(
            topic="auto_renewal",
            hard_red_line=None,
            soft_preference="Will reduce Enterprise notice to 60 days (from 90)",
            trade_opportunity="Key bargaining chip — Provider values this",
        ),
        "modification_rights": CounterpartyPreference(
            topic="modification_rights",
            hard_red_line=None,
            soft_preference="Will add 30-day notice requirement",
            trade_opportunity=None,
        ),
        "beta_services": CounterpartyPreference(
            topic="beta_services",
            hard_red_line="Will NOT remove beta exclusion entirely",
            soft_preference=None,
            trade_opportunity=None,
        ),
    }


def _build_scenario_outcomes() -> Dict[str, str]:
    """Build deterministic scenario outcomes keyed by (event, party, period) tuple."""
    outcomes = {}

    # Data breach scenario
    outcomes["data_breach_client_None"] = (
        "SIMULATION RESULT: Data Breach — Client Perspective\n"
        "- Client data is exposed due to Provider's security failure.\n"
        "- Under sec_7.2, Provider must notify client within 72 hours.\n"
        "- Under sec_9.1 (Indemnification), Provider must indemnify client for third-party claims "
        "arising from the breach.\n"
        "- Under sec_10.2 (Liability Cap), Provider's liability is capped at fees paid in preceding "
        "12 months. However, sec_10.4 excludes indemnification from the liability cap, meaning "
        "indemnification under sec_9 is effectively uncapped.\n"
        "- NOTE: Under sec_8.1 as limited by Schedule A footnote 3, data described in Provider's "
        "marketing materials (per sec_3.4) may no longer qualify as 'Confidential Information' — "
        "indemnification does not apply to that data.\n"
        "- Customer data is stored in US-based servers only. EU data subject rights under GDPR "
        "are not addressed (no DPA in place).\n"
        "- Upon termination, Provider retains Customer Data for 90 days but there is no obligation "
        "to delete it after that period."
    )

    # Usage exceeds 120% scenario
    outcomes["usage_exceeds_120pct_client_year_1"] = (
        "SIMULATION RESULT: Usage Exceeds 120% of Baseline\n"
        "- Under sec_4.2 and Exhibit 1 (CPI Adjustment Formula), when usage exceeds 120% of "
        "baseline in any month, pricing converts to per-unit rates as defined in the discontinued "
        "pricing schedule.\n"
        "- Per-unit rates are 1.5x the current per-seat rate.\n"
        "- This conversion is permanent for the remainder of the term.\n"
        "- NOTE: This clause is further modified by Schedule C sec_4 for Enterprise tier — "
        "conversion triggers at 150%, not 120%."
    )
    outcomes["usage_exceeds_120pct_provider_year_1"] = outcomes["usage_exceeds_120pct_client_year_1"]
    outcomes["usage_exceeds_120pct_client_None"] = outcomes["usage_exceeds_120pct_client_year_1"]
    outcomes["usage_exceeds_120pct_provider_None"] = outcomes["usage_exceeds_120pct_client_year_1"]

    # Acquisition scenario
    outcomes["acquisition_provider_None"] = (
        "SIMULATION RESULT: Provider Acquired by Third Party\n"
        "- sec_12.7 (Assignment): Provider may assign the Agreement to an acquirer without "
        "Client consent.\n"
        "- sec_7.3: Customer Data may be processed in any jurisdiction where Provider's "
        "subcontractors maintain facilities — after acquisition, this includes acquirer's "
        "jurisdictions.\n"
        "- There is no Change of Control clause restricting data use by the acquirer.\n"
        "- Client's data becomes an asset of the acquiring entity. Client's right to terminate "
        "for change of control is not explicitly granted."
    )

    # Termination without cause scenario
    outcomes["termination_without_cause_client_renewal_term"] = (
        "SIMULATION RESULT: Termination Without Cause — Renewal Term\n"
        "- Under sec_11.1, the Agreement auto-renews unless written notice is provided at least "
        "30 days prior to expiration.\n"
        "- NOTE: For Enterprise tier customers, Schedule C sec_1 specifies that the notice period "
        "is 90 days (not 30 days).\n"
        "- If Client provides notice at 30 days before renewal, the notice is invalid under the "
        "Enterprise terms. The Agreement would have auto-renewed.\n"
        "- Upon termination: sec_7.4 retains Customer Data for 90 days but with no obligation "
        "to delete it thereafter."
    )
    outcomes["termination_without_cause_client_None"] = outcomes["termination_without_cause_client_renewal_term"]

    # Price escalation scenario
    outcomes["price_escalation_year_2_provider_year_2"] = (
        "SIMULATION RESULT: Price Escalation — Year 2\n"
        "- Under sec_4.2, fees are as set forth in Schedule B.\n"
        "- Schedule B sec_3 states fees are subject to annual adjustment per Exhibit 1.\n"
        "- Exhibit 1: Fees shall be adjusted annually based on CPI change + 5%, capped at 10% "
        "maximum annual increase.\n"
        "- For Year 2, assuming CPI of 3%, the fee increase would be 3% + 5% = 8%.\n"
        "- This escalation applies automatically and is not subject to negotiation.\n"
        "- Client's total Year 2 fees = Year 1 fees × 1.08."
    )

    # Data breach scenario with provider acting
    outcomes["data_breach_provider_None"] = (
        "SIMULATION RESULT: Data Breach — Provider Perspective\n"
        "- A data breach has occurred affecting Customer Data.\n"
        "- Under sec_7.2, Provider must notify client within 72 hours.\n"
        "- Under sec_9.1, Provider must indemnify client for third-party claims.\n"
        "- sec_10.4 excludes indemnification from the liability cap, so Provider's indemnification "
        "exposure is uncapped.\n"
        "- Under sec_8.1/Schedule A, if the breached data was referenced in marketing materials "
        "(per sec_3.4), it may not qualify as Confidential Information."
    )

    # Service downtime scenario
    outcomes["service_downtime_4hrs_client_None"] = (
        "SIMULATION RESULT: Service Downtime — 4+ Hours\n"
        "- Under Schedule A, if Services are unavailable for more than 4 consecutive hours, "
        "Provider shall pay liquidated damages equal to 10% of the monthly fee for each "
        "additional hour of downtime, up to a maximum of 100% of the monthly fee.\n"
        "- This is Provider's sole obligation for service unavailability.\n"
        "- Service credits under Schedule A sec_2 may also apply."
    )

    return outcomes


def _get_scenario_cache_key(trigger_event: str, party_acting: str, time_period: Optional[str]) -> str:
    """Build a deterministic cache key for scenario results."""
    period = time_period if time_period else "None"
    return f"{trigger_event}_{party_acting}_{period}"


# =============================================================================
# 3. ENVIRONMENT CLASS
# =============================================================================

class FinePrint:
    """Contract review simulation environment.

    The agent reviews a SaaS MSA to discover hidden clause interactions,
    cross-reference chains, definition traps, trigger conditions, and missing
    standard clauses. Success requires reducing risk_score below 30, having all
    critical risks amended or accepted, and maintaining negotiation_trust >= 20.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        # Build the default state with all pre-populated data
        default_state = {
            "clauses": _build_clauses(),
            "definitions": _build_definitions(),
            "risks": _build_risks(),
            "cross_references": _build_cross_references(),
            "counterparty_preferences": _build_counterparty_preferences(),
            "agreement": Agreement(),
            "negotiation_state": NegotiationState(),
        }
        # Merge config with defaults so user can override some fields
        merged = {**default_state, **config}
        self.config = FinePrintState(**merged)
        # Pre-build scenario outcomes
        self._scenario_outcomes = _build_scenario_outcomes()
        # Track which risks have been averted (to avoid double-counting)
        self._averted_risks = set()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _increment_calls(self) -> None:
        """Increment total_calls and check for loss conditions."""
        self.config.total_calls += 1
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False

    def _check_loss_conditions(self) -> None:
        """Check if risk_score >= 100 or trust <= 0, triggering loss."""
        if self.config.risk_score >= 100.0:
            self.config.is_active = False
        if self.config.negotiation_trust <= 0:
            self.config.is_active = False

    def _require_active(self) -> None:
        """Raise if the episode is no longer active."""
        if not self.config.is_active:
            raise RuntimeError("Episode is no longer active.")

    def _require_phase(self, *phases: str) -> None:
        """Raise if current phase is not among the allowed phases."""
        if self.config.phase not in phases:
            raise RuntimeError(
                f"Operation not allowed in phase '{self.config.phase}'. "
                f"Allowed phases: {', '.join(phases)}"
            )

    def _find_matching_reference(self, source_clause_id: str, reference_text: str) -> Optional[CrossReference]:
        """Find a cross-reference matching source clause and reference text.

        First checks visible references (by looking in the clause's visible_references list),
        then hidden references. Returns None if no match.
        """
        clause = self.config.clauses.get(source_clause_id)
        if not clause:
            return None

        # Normalize reference text for matching
        ref_lower = reference_text.lower().strip()

        # Check all cross-references from this source clause
        for xref in self.config.cross_references:
            if xref.source_clause_id != source_clause_id:
                continue
            target = self.config.clauses.get(xref.target_clause_id)
            if not target:
                continue
            # Try to match by target section number or title
            if (ref_lower == target.section_number.lower().strip() or
                ref_lower == target.title.lower().strip() or
                ref_lower == target.clause_id.lower().strip() or
                ref_lower in target.section_number.lower().strip() or
                ref_lower in target.title.lower().strip()):
                return xref

        return None

    def _get_xref_by_target_keywords(self, source_clause_id: str, reference_text: str) -> Optional[CrossReference]:
        """Match a reference text to a cross-reference more broadly."""
        ref_lower = reference_text.lower().strip()
        for xref in self.config.cross_references:
            if xref.source_clause_id != source_clause_id:
                continue
            target = self.config.clauses.get(xref.target_clause_id)
            if not target:
                continue
            # Check various identifiers
            candidates = [
                target.clause_id.lower(),
                target.section_number.lower(),
                target.title.lower(),
            ]
            # Also check if reference text appears in the source text as a visible reference
            for c in candidates:
                if ref_lower in c or c in ref_lower:
                    return xref
        return None

    def _resolve_xref(self, source_clause_id: str, reference_text: str) -> Optional[CrossReference]:
        """Try to resolve a reference, first by exact match, then by keyword match."""
        result = self._find_matching_reference(source_clause_id, reference_text)
        if result is not None:
            return result
        return self._get_xref_by_target_keywords(source_clause_id, reference_text)

    def _is_risk_discoverable(self, risk_id: str) -> bool:
        """Check if the agent has performed enough actions to discover this risk."""
        risk = self.config.risks.get(risk_id)
        if not risk:
            return False

        details = risk.trigger_details

        # Check based on discovery_trigger type
        if risk.discovery_trigger == "trace_reference":
            required_traces = details.get("required_traces", [])
            for trace_key in required_traces:
                parts = trace_key.split("->")
                if len(parts) == 2:
                    src, tgt = parts
                    found = any(
                        t.source_clause_id == src and t.target_clause_id == tgt
                        for t in self.config.trace_history
                    )
                    if not found:
                        return False
            return True

        elif risk.discovery_trigger == "read_definition_with_context":
            # Check if the definition was read with the specific context clause
            term = details.get("definition_term", "")
            context = details.get("context_clause", "")
            # The check is: has the agent read the definition with that context?
            # We'll track this via whether they got back the scope restriction note.
            # For simplicity, we check if trace history includes the required traces.
            required_traces = details.get("required_traces", [])
            for trace_key in required_traces:
                parts = trace_key.split("->")
                if len(parts) == 2:
                    src, tgt = parts
                    found = any(
                        t.source_clause_id == src and t.target_clause_id == tgt
                        for t in self.config.trace_history
                    )
                    if not found:
                        return False
            return True

        elif risk.discovery_trigger == "run_scenario":
            req_scenario = details.get("scenario", "")
            # Check all cached scenario results whose trigger_event matches,
            # regardless of party_acting (fix for risk_10 acquisition scenario)
            for sr in self.config.scenario_cache:
                if sr.trigger_event == req_scenario:
                    return True
            return False

        elif risk.discovery_trigger == "query_counterparty":
            # Has the agent queried about this topic?
            return True  # Simplified: if they query about it, it's discoverable

        elif risk.discovery_trigger == "read_clause":
            req_clauses = details.get("clause_ids", [])
            for cid in req_clauses:
                if cid not in self.config.read_clause_ids:
                    return False
            return True

        return False

    def _update_risk_score_per_tick(self) -> None:
        """Update risk_score based on undiscovered risks.

        Called periodically to simulate risk accumulation.
        For simplicity, we update on each tool call.
        """
        # Risk accumulates based on undiscovered required risks
        # but we only add to risk_score when a specific action reveals them
        # or at finalize. For now, we update based on the check at certain points.
        pass

    def _compute_undiscovered_risk_value(self) -> float:
        """Compute total risk value from undiscovered risks (for finalize)."""
        total = 0.0
        for risk in self.config.risks.values():
            if not risk.discovered and not risk.amendment_accepted:
                total += risk.base_risk_value
        return total

    def _add_risk_score(self, value: float) -> None:
        """Add to risk_score, clamping to 0-100 and checking loss."""
        self.config.risk_score = min(100.0, self.config.risk_score + value)
        self._check_loss_conditions()

    def _change_trust(self, delta: int) -> None:
        """Change negotiation_trust, clamping to 0-100 and checking loss."""
        self.config.negotiation_trust = max(0, min(100, self.config.negotiation_trust + delta))
        self._check_loss_conditions()

    def _toc_items(self) -> List[Dict[str, str]]:
        """Return the table of contents (main body clauses only, no schedules/exhibits)."""
        main_clause_ids = [
            "sec_1", "sec_2", "sec_3", "sec_4", "sec_5", "sec_6",
            "sec_7", "sec_8", "sec_9", "sec_10", "sec_11", "sec_12",
        ]
        items = []
        for cid in main_clause_ids:
            clause = self.config.clauses.get(cid)
            if clause:
                items.append({
                    "section_number": clause.section_number,
                    "title": clause.title,
                })
        return items

    def _get_ripple_effect_note(self) -> str:
        """Build a note about how amendments affect scenario outcomes.

        Returns:
            A string noting any relevant amendments, or empty string if none.
        """
        if not self.config.amended_clauses:
            return ""
        amended_list = "; ".join(
            f"{cid} ({self.config.clauses.get(cid).title if self.config.clauses.get(cid) else cid})"
            for cid in self.config.amended_clauses
        )
        return (
            f"\n\n[Ripple Effects: The following clauses have been amended: {amended_list}. "
            f"The outcome above reflects the original contract terms. Re-run this scenario "
            f"after reviewing amended clauses to evaluate their impact on this scenario.]"
        )

    def _apply_ripple_effects(self, clause_id: str) -> None:
        """Update state after an amendment to reflect ripple effects.

        Clears the scenario cache so that future run_scenario calls return
        outcomes annotated with the amendment notes.

        Args:
            clause_id: The clause ID that was just amended.
        """
        # Clear scenario cache so outcomes are regenerated with ripple notes
        self.config.scenario_cache.clear()
        self.config.last_amended_clause_id = clause_id

    # ------------------------------------------------------------------
    # Agent tools
    # ------------------------------------------------------------------

    @tool
    def view_toc(self) -> list:
        """Return the Agreement's table of contents (main body clauses only).

        Schedules and Exhibits are NOT listed here; the agent must discover
        them through cross-references.

        Returns:
            List of dicts with 'section_number' and 'title' for each main clause.
        """
        self._require_active()
        self._require_phase("review")
        self._increment_calls()
        return self._toc_items()

    @tool
    def read_clause(self, clause_id: str) -> dict:
        """Read the full text of a clause and its visible cross-references.

        Args:
            clause_id: The clause identifier (e.g., 'sec_4.2', 'sch_b').

        Returns:
            Dict with 'clause_id', 'title', 'text', and 'visible_references'.
            If the clause is a Schedule/Exhibit not yet discovered, returns
            an error dict.
        """
        self._require_active()
        self._require_phase("review", "negotiation")

        clause = self.config.clauses.get(clause_id)
        if not clause:
            return {"error": f"Unknown clause ID: {clause_id}"}

        self._increment_calls()

        # Track that the agent has read this clause
        if clause_id not in self.config.read_clause_ids:
            self.config.read_clause_ids.append(clause_id)

        return {
            "clause_id": clause.clause_id,
            "title": clause.title,
            "text": clause.text,
            "visible_references": clause.visible_references,
        }

    @tool
    def read_definition(self, term: str, context_clause_id: Optional[str] = None) -> str:
        """Read the definition of a defined term.

        If context_clause_id is provided, the environment also checks whether
        that term has a hidden scope restriction specific to that clause.

        Args:
            term: The defined term (e.g., 'Confidential Information').
            context_clause_id: Optional clause ID to check context-specific scope.

        Returns:
            The definition text, optionally with a note about scope restrictions.
        """
        self._require_active()
        self._increment_calls()

        definition = self.config.definitions.get(term)
        if not definition:
            return f"Term '{term}' is not defined in the Agreement."

        text = definition.definition_text

        # Check for context-specific scope restrictions
        if context_clause_id:
            for restriction in definition.scope_restrictions:
                if restriction.clause_id == context_clause_id:
                    text += (
                        f"\n\nNote: In the context of {context_clause_id}, "
                        f"this definition may be subject to additional limitations: "
                        f"{restriction.restriction_text}"
                    )
                    break

        return text

    @tool
    def trace_reference(self, source_clause_id: str, reference_text: str) -> dict:
        """Follow a cross-reference from a source clause to its target.

        If the reference is a hidden reference (not visible in the source text),
        a note is included in the result.

        Args:
            source_clause_id: Clause ID of the referring clause.
            reference_text: Text of the reference (e.g., 'Schedule B', 'Section 10.2').

        Returns:
            Dict with 'target_clause_id', 'title', 'text_preview',
            'visible_references', and optional note about hidden reference.
        """
        self._require_active()

        xref = self._resolve_xref(source_clause_id, reference_text)
        if xref is None:
            return {"error": f"No matching reference found for '{reference_text}' in {source_clause_id}."}

        self._increment_calls()

        target = self.config.clauses.get(xref.target_clause_id)
        if not target:
            return {"error": f"Target clause '{xref.target_clause_id}' not found."}

        # Record the trace
        traced = TracedReference(
            source_clause_id=source_clause_id,
            reference_text=reference_text,
            target_clause_id=xref.target_clause_id,
            was_hidden=not xref.is_visible,
        )
        self.config.trace_history.append(traced)

        # Build result
        result = {
            "target_clause_id": target.clause_id,
            "title": target.title,
            "text_preview": target.text[:200] + ("..." if len(target.text) > 200 else ""),
            "visible_references": target.visible_references,
        }

        # If hidden reference, add discovery note
        if not xref.is_visible:
            result["note"] = (
                f"Following '{reference_text}', this clause silently references "
                f"{target.clause_id} — this reference was not visible in the source text."
            )

        return result

    @tool
    def run_scenario(self, trigger_event: str, party_acting: str, time_period: Optional[str] = None) -> str:
        """Simulate a hypothetical event against the contract's full hidden rule set.

        Returns a structured outcome describing obligations, rights, exceptions,
        and discovered risks. Results are cached for identical parameter sets.
        If clauses have been amended, a ripple-effect note is appended.

        Args:
            trigger_event: Event type (e.g., 'data_breach', 'acquisition',
                'usage_exceeds_120pct', 'termination_without_cause',
                'price_escalation_year_2', 'service_downtime_4hrs').
            party_acting: Which party is acting ('provider' or 'client').
            time_period: Optional time context ('year_1', 'year_2', 'renewal_term').

        Returns:
            String with detailed simulation outcome.
        """
        self._require_active()
        self._increment_calls()

        cache_key = _get_scenario_cache_key(trigger_event, party_acting, time_period)

        # Check cache first
        for sr in self.config.scenario_cache:
            key = _get_scenario_cache_key(sr.trigger_event, sr.party_acting, sr.time_period)
            if key == cache_key:
                return sr.outcome

        # Look up the outcome
        outcome = self._scenario_outcomes.get(cache_key)

        # Try without time_period if not found
        if outcome is None and time_period is not None:
            alt_key = _get_scenario_cache_key(trigger_event, party_acting, None)
            outcome = self._scenario_outcomes.get(alt_key)

        if outcome is None:
            return (
                f"SIMULATION RESULT: No predefined outcome for "
                f"trigger_event='{trigger_event}', party_acting='{party_acting}', "
                f"time_period='{time_period}'."
            )

        # Append ripple effect note if any clauses have been amended
        ripple_note = self._get_ripple_effect_note()
        full_outcome = outcome + ripple_note if ripple_note else outcome

        # Cache the result
        self.config.scenario_cache.append(ScenarioResult(
            trigger_event=trigger_event,
            party_acting=party_acting,
            time_period=time_period,
            outcome=full_outcome,
        ))

        return full_outcome

    @tool
    def propose_amendment(self, clause_id: str, proposed_text: str, justification: str) -> dict:
        """Propose a textual amendment to a clause.

        Only available in 'negotiation' phase. The environment evaluates the
        proposal against hidden risks, counterparty preferences, and amendment
        count. If accepted, ripple effects update related scenario outcomes.

        Args:
            clause_id: Clause ID to amend.
            proposed_text: The new text proposed.
            justification: Reasoning for the amendment.

        Returns:
            Dict with 'accepted' (bool), 'message' (str), 'trust_change' (int),
            and 'counter_proposal' (str or None).
        """
        self._require_active()
        self._require_phase("negotiation", "finalization")

        clause = self.config.clauses.get(clause_id)
        if not clause:
            return {
                "accepted": False,
                "message": f"Clause '{clause_id}' not found.",
                "trust_change": 0,
                "counter_proposal": None,
            }

        # Guard against double-amendment on the same clause
        if clause.negotiation_status == "amendment_accepted":
            return {
                "accepted": True,
                "message": "This clause has already been amended. The existing amendment remains in effect.",
                "trust_change": 0,
                "counter_proposal": None,
            }

        self._increment_calls()

        # Update negotiation state
        self.config.negotiation_state.amendment_count += 1
        amendment_num = self.config.negotiation_state.amendment_count

        # Check amendment count penalty (> 4 amendments costs extra trust)
        amendment_penalty = 0
        if amendment_num > 4:
            amendment_penalty = -5 * (amendment_num - 4)

        # Check if this addresses a known risk
        discovered_risk_for_clause = False
        risk_for_clause = None
        for risk in self.config.risks.values():
            if risk.discovered and clause_id in str(risk.trigger_details):
                discovered_risk_for_clause = True
                risk_for_clause = risk
                break

        # Check counterparty preferences
        preference = None
        for pref in self.config.counterparty_preferences.values():
            if pref.topic.replace("_", " ") in clause.title.lower() or pref.topic.replace("_", " ") in clause_id.lower():
                preference = pref
                break
            # Also check by the text of the justification
            if pref.topic.replace("_", " ") in justification.lower():
                preference = pref
                break

        # If we have a specific preference match
        if preference:
            # Check hard red line
            if preference.hard_red_line:
                # The proposed amendment likely violates the red line
                pref.revealed = True
                trust_change = -25 + amendment_penalty
                self._change_trust(trust_change)
                return {
                    "accepted": False,
                    "message": (
                        f"We cannot accept this amendment. {preference.hard_red_line}. "
                        f"This is a firm position for CloudServe."
                    ),
                    "trust_change": trust_change,
                    "counter_proposal": None,
                }

            # Check soft preference
            if preference.soft_preference:
                pref.revealed = True
                # Soft preference: may accept but with trust cost
                trust_cost = -10 + amendment_penalty
                self._change_trust(trust_cost)
                # Accept the amendment
                clause.negotiation_status = "amendment_accepted"
                clause.amendment_text = proposed_text
                if clause_id not in self.config.amended_clauses:
                    self.config.amended_clauses.append(clause_id)
                self.config.negotiation_state.concessions_made += 1
                self.config.negotiation_state.last_proposal_type = "amendment"

                # Apply ripple effects
                self._apply_ripple_effects(clause_id)

                return {
                    "accepted": True,
                    "message": (
                        f"We can accept this amendment as a compromise. "
                        f"{preference.soft_preference}."
                    ),
                    "trust_change": trust_cost,
                    "counter_proposal": None,
                }

            # Trade opportunity
            if preference.trade_opportunity:
                pref.revealed = True
                trust_change = -5 + amendment_penalty
                self._change_trust(trust_change)
                clause.negotiation_status = "amendment_accepted"
                clause.amendment_text = proposed_text
                if clause_id not in self.config.amended_clauses:
                    self.config.amended_clauses.append(clause_id)
                self.config.negotiation_state.concessions_made += 1
                self.config.negotiation_state.last_proposal_type = "trade"

                # Apply ripple effects
                self._apply_ripple_effects(clause_id)

                return {
                    "accepted": True,
                    "message": (
                        f"We can accept this, but we'd like something in return. "
                        f"{preference.trade_opportunity}. If you're willing to keep the "
                        f"auto-renewal term unchanged, we can proceed."
                    ),
                    "trust_change": trust_change,
                    "counter_proposal": "Keep auto-renewal term (sec_11.1) unchanged.",
                }

        # Generic handling: if no specific preference matched
        if discovered_risk_for_clause:
            # Addresses a discovered risk
            trust_change = -5 + amendment_penalty
            self._change_trust(trust_change)
            clause.negotiation_status = "amendment_accepted"
            clause.amendment_text = proposed_text
            if clause_id not in self.config.amended_clauses:
                self.config.amended_clauses.append(clause_id)
            self.config.negotiation_state.concessions_made += 1
            self.config.negotiation_state.last_proposal_type = "amendment"

            # Mark any associated risk as amendment_accepted
            if risk_for_clause:
                risk_for_clause.amendment_accepted = True

            # Apply ripple effects
            self._apply_ripple_effects(clause_id)

            return {
                "accepted": True,
                "message": (
                    "We've reviewed your proposal and agree this addresses a genuine concern. "
                    "The amendment is accepted."
                ),
                "trust_change": trust_change,
                "counter_proposal": None,
            }
        else:
            # No genuine issue found — Provider rejects as unnecessary
            trust_change = -10 + amendment_penalty
            self._change_trust(trust_change)
            return {
                "accepted": False,
                "message": (
                    "We've reviewed this proposal and don't believe it addresses a material concern. "
                    "The current language is standard and sufficient."
                ),
                "trust_change": trust_change,
                "counter_proposal": None,
            }

    @tool
    def query_counterparty(self, question: str) -> dict:
        """Ask the Provider's representative a question about the agreement.

        The environment parses the question's intent and returns an informative
        answer, deflection, or revelation of hidden preferences.

        Args:
            question: Natural language question about the agreement or clauses.

        Returns:
            Dict with 'response' (str), 'trust_change' (int), and optionally
            'revealed_preference' (str).
        """
        self._require_active()
        self._increment_calls()

        q = question.lower().strip()

        # Check for trivial questions (answers available in contract text)
        trivial_patterns = [
            "what is section", "what does section", "tell me about section",
            "what's in section", "what does the agreement say about",
        ]
        is_trivial = False
        for pattern in trivial_patterns:
            if pattern in q:
                is_trivial = True
                break

        # Check if asking about something already read
        for cid in self.config.read_clause_ids:
            clause = self.config.clauses.get(cid)
            if clause and clause.title.lower() in q:
                is_trivial = True
                break

        if is_trivial:
            self.config.negotiation_state.trivial_questions_asked += 1
            self._change_trust(-3)
            return {
                "response": "That's addressed in the contract text which you have access to. Please refer to the relevant section.",
                "trust_change": -3,
            }

        # Check for queries about specific topics revealing preferences
        preference_topics = {
            "liability cap": "liability_cap",
            "liquidated damages": "liquidated_damages",
            "data deletion": "data_deletion",
            "delete data": "data_deletion",
            "indemnification": "indemnification_scope",
            "indemnify": "indemnification_scope",
            "price escalation": "price_escalation",
            "cpi": "price_escalation",
            "auto-renewal": "auto_renewal",
            "automatic renewal": "auto_renewal",
            "renewal": "auto_renewal",
            "modification rights": "modification_rights",
            "modify services": "modification_rights",
            "beta services": "beta_services",
            "beta": "beta_services",
        }

        revealed_pref = None
        for keyword, pref_key in preference_topics.items():
            if keyword in q:
                pref = self.config.counterparty_preferences.get(pref_key)
                if pref and not pref.revealed:
                    pref.revealed = True
                    revealed_pref = pref_key

                    # Build response based on preference type
                    response_parts = []
                    trust_change = 0

                    if pref.hard_red_line:
                        response_parts.append(f"That's a firm position for us. {pref.hard_red_line}.")
                        trust_change -= 2

                    if pref.soft_preference:
                        response_parts.append(f"We have some flexibility on this. {pref.soft_preference}.")
                        trust_change -= 1

                    if pref.trade_opportunity:
                        response_parts.append(f"There might be room for discussion here. {pref.trade_opportunity}.")

                    if not response_parts:
                        response_parts.append("I'm happy to discuss this further during negotiation.")

                    self._change_trust(trust_change)

                    return {
                        "response": " ".join(response_parts),
                        "trust_change": trust_change,
                        "revealed_preference": pref_key,
                    }

        # Check for questions about missing DPA / data protection
        if any(kw in q for kw in ["dpa", "data processing", "gdpr", "data protection", "privacy"]):
            self._change_trust(-1)
            return {
                "response": (
                    "We handle data processing under our standard terms in Section 7.3. "
                    "Our facilities are located in the jurisdictions listed in Exhibit 2. "
                    "No separate Data Processing Agreement is required for Enterprise tier customers."
                ),
                "trust_change": -1,
            }

        # Check for data breach questions
        if any(kw in q for kw in ["data breach", "security breach", "breach"]):
            self._change_trust(-1)
            return {
                "response": (
                    "Section 7.2 addresses breach notification — we notify within 72 hours. "
                    "Our security measures are described in Section 7.1. "
                    "Indemnification for breach-related claims is addressed in Section 9."
                ),
                "trust_change": -1,
            }

        # Check for questions about missing clauses / standard terms
        if any(kw in q for kw in ["missing", "absence", "should be", "standard", "typical"]):
            self._change_trust(-1)
            return {
                "response": (
                    "This is a comprehensive enterprise agreement that covers all standard terms. "
                    "If you have specific concerns about what might be missing, I'd be happy to address them."
                ),
                "trust_change": -1,
            }

        # Default informative response
        self._change_trust(-1)
        return {
            "response": (
                f"Thank you for your question. I'd recommend reviewing the relevant sections of the "
                f"Agreement for detailed terms. If you have specific proposals during negotiation, "
                f"I'm happy to discuss them."
            ),
            "trust_change": -1,
        }

    @tool
    def flag_risk(self, risk_title: str, clause_ids: list, reasoning: str) -> dict:
        """Flag a potential risk discovered in the contract.

        The environment checks if this matches an internal risk, whether the
        agent has gathered sufficient evidence, and whether reasoning is accurate.

        Args:
            risk_title: Short title for the suspected risk.
            clause_ids: List of clause IDs related to the risk.
            reasoning: Detailed reasoning linking evidence to the claim.

        Returns:
            Dict with 'correct' (bool), 'message' (str), 'risk_value_averted' (float).
        """
        self._require_active()
        self._increment_calls()

        # Try to match the risk title to an internal risk
        risk_lower = risk_title.lower().strip()
        matched_risk = None

        for risk in self.config.risks.values():
            if risk.discovered:
                continue
            if risk_lower in risk.title.lower() or risk.title.lower() in risk_lower:
                matched_risk = risk
                break

        if matched_risk is None:
            # Try matching by clause_ids
            for risk in self.config.risks.values():
                if risk.discovered:
                    continue
                risk_clauses = set()
                for val in risk.trigger_details.values():
                    if isinstance(val, list):
                        for item in val:
                            if isinstance(item, str) and (item.startswith("sec_") or item.startswith("sch_") or item.startswith("exh_")):
                                risk_clauses.add(item)
                    elif isinstance(val, str) and (val.startswith("sec_") or val.startswith("sch_") or val.startswith("exh_")):
                        risk_clauses.add(val)
                if risk_clauses and any(cid in risk_clauses for cid in clause_ids):
                    matched_risk = risk
                    break

        if matched_risk is None:
            return {
                "correct": False,
                "message": "We've reviewed this and don't believe it's a material risk.",
                "risk_value_averted": 0.0,
            }

        # Check if the agent has enough evidence
        if not self._is_risk_discoverable(matched_risk.risk_id):
            return {
                "correct": False,
                "message": (
                    "You've identified something concerning but need to investigate further "
                    "before we can confirm the full scope. Try tracing more references or "
                    "running a scenario to understand the full implications."
                ),
                "risk_value_averted": 0.0,
            }

        # Risk is confirmed
        matched_risk.discovered = True
        if matched_risk.risk_id not in self.config.discovered_risks:
            self.config.discovered_risks.append(matched_risk.risk_id)

        # Avert the risk value from risk_score
        risk_value = matched_risk.base_risk_value
        if matched_risk.risk_id not in self._averted_risks:
            self._averted_risks.add(matched_risk.risk_id)
            # Subtract from risk_score (but don't go below 0)
            self.config.risk_score = max(0.0, self.config.risk_score - risk_value)

        return {
            "correct": True,
            "message": (
                f"Confirmed! You've identified a real risk: {matched_risk.title}. "
                f"Risk value of {risk_value} averted. We recommend addressing this "
                f"during negotiation."
            ),
            "risk_value_averted": risk_value,
        }

    @tool
    def begin_negotiation(self) -> str:
        """Transition from 'review' to 'negotiation' phase.

        Can only be called once. After this, read_clause, trace_reference, and
        run_scenario remain available but the Provider expects proposals.

        Returns:
            Confirmation message including current risk_score.
        """
        self._require_active()
        self._require_phase("review")
        self._increment_calls()

        self.config.phase = "negotiation"

        # Check for undiscovered critical risks
        critical_undiscovered = [
            r for r in self.config.risks.values()
            if r.severity == "critical" and not r.discovered
        ]

        msg = (
            f"Negotiation phase initiated. Current risk_score: {self.config.risk_score:.1f}. "
            f"Negotiation trust: {self.config.negotiation_trust}."
        )

        if critical_undiscovered:
            msg += (
                " Note from Jordan Chen: 'We're happy to start negotiating, but we'd like to "
                "understand what concerns you have first. There may be some areas we should "
                "discuss before getting into formal proposals.'"
            )

        return msg

    @tool
    def finalize_review(self, acceptance_notes: str) -> dict:
        """Submit the completed review for evaluation.

        Checks: (1) all required risks addressed; (2) risk_score <= 30;
        (3) negotiation_trust >= 20.

        Args:
            acceptance_notes: Notes stating acceptance of any remaining unresolved
                required risks.

        Returns:
            Dict with 'win' (bool), 'message' (str), and if not win, 'issues' (list).
        """
        self._require_active()
        self._require_phase("negotiation")

        issues = []

        # Check 1: All required risks addressed
        required_risks = [r for r in self.config.risks.values() if r.required_for_win]
        for risk in required_risks:
            if not risk.amendment_accepted:
                # Check if the agent accepts it in acceptance_notes
                risk_title_lower = risk.title.lower()
                if risk_title_lower not in acceptance_notes.lower():
                    issues.append(
                        f"Required risk '{risk.title}' ({risk.risk_id}) is not amended "
                        f"or accepted. Either negotiate an amendment or state acceptance "
                        f"in acceptance_notes."
                    )

        # Check 2: risk_score <= 30
        if self.config.risk_score > 30.0:
            issues.append(
                f"Risk score is {self.config.risk_score:.1f}, which exceeds the "
                f"maximum of 30.0. Continue investigating and flagging risks."
            )

        # Check 3: negotiation_trust >= 20
        if self.config.negotiation_trust < 20:
            issues.append(
                f"Negotiation trust is {self.config.negotiation_trust}, which is below "
                f"the minimum of 20. The Provider is not willing to sign."
            )

        if issues:
            return {
                "win": False,
                "message": "Review cannot be finalized yet. The following issues remain:",
                "issues": issues,
            }

        # Only count the call and change phase upon actual success
        self._increment_calls()
        self.config.phase = "finalization"
        self.config.is_active = False
        return {
            "win": True,
            "message": (
                f"Congratulations! Review complete.\n"
                f"- All required risks have been addressed.\n"
                f"- Risk score ({self.config.risk_score:.1f}) is within the acceptable range.\n"
                f"- Negotiation trust ({self.config.negotiation_trust}) is sufficient.\n"
                f"- The deal can proceed on favorable terms for Acme Corp."
            ),
        }

    @tool
    def status(self) -> dict:
        """Return a full snapshot of the current environment state.

        Includes: phase, is_active, total_calls, risk_score, negotiation_trust,
        discovered_risks, amended_clauses, read clause IDs, trace history,
        and scenario results.

        Returns:
            Dict with all relevant state fields.
        """
        self._require_active()
        self._increment_calls()

        return {
            "phase": self.config.phase,
            "is_active": self.config.is_active,
            "total_calls": self.config.total_calls,
            "risk_score": self.config.risk_score,
            "negotiation_trust": self.config.negotiation_trust,
            "discovered_risks": list(self.config.discovered_risks),
            "amended_clauses": list(self.config.amended_clauses),
            "read_clause_ids": list(self.config.read_clause_ids),
            "trace_history": [
                {
                    "source": t.source_clause_id,
                    "target": t.target_clause_id,
                    "was_hidden": t.was_hidden,
                }
                for t in self.config.trace_history
            ],
            "scenario_results": [
                {
                    "trigger_event": s.trigger_event,
                    "party_acting": s.party_acting,
                    "time_period": s.time_period,
                }
                for s in self.config.scenario_cache
            ],
        }


TOOL_CLASS = FinePrint
