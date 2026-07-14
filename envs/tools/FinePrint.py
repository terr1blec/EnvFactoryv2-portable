"""
FinePrint — Contract Review &amp; Hidden Clause Discovery Environment

A legal-domain simulation where the agent reviews a SaaS MSA, discovers hidden
clause interactions, cross-reference chains, definition scope shifts, trigger
conditions, and negotiates amendments with the provider.
"""

from __future__ import annotations

from pydantic import BaseModel, Field
from typing import Dict, List, Optional

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 models
# ---------------------------------------------------------------------------


class Agreement(BaseModel):
    """Agreement metadata (read-only reference data)."""
    agreement_id: str = Field(default="CS-2025-001", description="Unique agreement identifier")
    provider_name: str = Field(default="CloudServe Inc.", description="Provider name")
    client_name: str = Field(default="Acme Corp.", description="Client name")
    effective_date: str = Field(default="2025-06-01", description="Contract effective date")
    tier: str = Field(default="enterprise", description="Client subscription tier")


class FinePrintState(BaseModel):
    """Mutable global state for the FinePrint episode."""
    is_active: bool = Field(default=True, description="Whether the episode is still running")
    total_calls: int = Field(default=0, ge=0, description="Cumulative tool calls")
    call_limit: int = Field(default=200, ge=1, description="Hard cap on tool calls")
    risk_score: float = Field(default=0.0, ge=0.0, le=100.0, description="Accumulated risk (0–100)")
    negotiation_trust: int = Field(default=50, ge=0, le=100, description="Provider willingness to negotiate")
    phase: str = Field(default="review", pattern=r"^(review|negotiation|finalization)$",
                       description="Current phase of the episode")
    discovered_risks: List[str] = Field(default_factory=list, description="Risk IDs correctly identified")
    amended_clauses: List[str] = Field(default_factory=list,
                                       description="Clause IDs with accepted amendments")
    counterparty_name: str = Field(default="Jordan Chen", description="Provider's contract manager name")
    counterparty_role: str = Field(default="VP of Contracts, CloudServe Inc.",
                                   description="Provider's representative role")

    # Internal tracking state
    read_clause_ids: List[str] = Field(default_factory=list, description="Clause IDs the agent has read")
    trace_history: List[dict] = Field(default_factory=list,
                                      description="Record of trace_reference calls")
    scenario_results: List[dict] = Field(default_factory=list,
                                         description="Record of run_scenario calls")
    scenario_cache: Dict[str, str] = Field(default_factory=dict,
                                           description="Cache of scenario outcomes by key")
    hidden_references_discovered: List[str] = Field(default_factory=list,
                                                    description="Discovered hidden-ref keys 'src->tgt'")
    risks_flagged: List[str] = Field(default_factory=list,
                                     description="Risk IDs the agent attempted to flag")
    risks_flagged_correct: List[str] = Field(default_factory=list,
                                             description="Risk IDs correctly flagged with evidence")
    finalized_once: bool = Field(default=False,
                                 description="True after finalize_review has been processed once")
    amendment_count: int = Field(default=0, ge=0, description="Number of amendments proposed")
    trivial_questions_asked: int = Field(default=0, ge=0, description="Trivial questions count")
    revealed_preferences: List[str] = Field(default_factory=list,
                                            description="Counterparty preference topics discovered")
    definitions_read_with_context: List[str] = Field(default_factory=list,
                                                     description="(term,clause_id) pairs read in context")
    scenario_events_run: List[str] = Field(default_factory=list,
                                           description="Trigger events already simulated")


class FinePrintScenario(BaseModel):
    """Top-level scenario model — complete state from an empty dict."""
    state: FinePrintState = Field(default_factory=FinePrintState,
                                  description="Episode mutable state")
    agreement: Agreement = Field(default_factory=Agreement,
                                 description="Agreement metadata")


DATABASE_SCHEMA = [Agreement, FinePrintState, FinePrintScenario]

# ---------------------------------------------------------------------------
# Reference data (immutable, class-level)
# ---------------------------------------------------------------------------

CLAUSES = {
    # ---- Main body clauses ----
    "sec_1": {
        "clause_id": "sec_1",
        "title": "Definitions",
        "section_number": "1",
        "text": "Capitalized terms used but not defined in this Agreement shall have the meanings ascribed to them in this Section 1 or elsewhere in this Agreement. Key defined terms include 'Confidential Information', 'Services', 'Affiliate', 'Fees', and others as set forth in this Section 1.",
        "visible_references": [],
        "hidden_references": [],
        "is_schedule": False,
        "parent_id": None,
    },
    "sec_2": {
        "clause_id": "sec_2",
        "title": "Grant of License & Scope of Services",
        "section_number": "2",
        "text": "CloudServe grants Customer a non-exclusive, non-transferable right to access and use the Services during the Term, solely for Customer's internal business purposes in accordance with the applicable Order Form and this Agreement.",
        "visible_references": [],
        "hidden_references": [],
        "is_schedule": False,
        "parent_id": None,
    },
    "sec_2.3": {
        "clause_id": "sec_2.3",
        "title": "Service Modifications",
        "section_number": "2.3",
        "text": "CloudServe reserves the right to modify the Service features from time to time. Any material modifications will be communicated via email to Customer's designated administrator.",
        "visible_references": [],
        "hidden_references": ["sch_c"],
        "is_schedule": False,
        "parent_id": "sec_2",
    },
    "sec_3": {
        "clause_id": "sec_3",
        "title": "Customer Responsibilities",
        "section_number": "3",
        "text": "Customer shall: (a) maintain the confidentiality of its login credentials; (b) be responsible for all activity occurring under its account; (c) use the Services in compliance with all applicable laws; and (d) provide reasonable cooperation to CloudServe.",
        "visible_references": [],
        "hidden_references": [],
        "is_schedule": False,
        "parent_id": None,
    },
    "sec_3.4": {
        "clause_id": "sec_3.4",
        "title": "Marketing & References",
        "section_number": "3.4",
        "text": "Customer agrees to provide reasonable references and participate in case studies upon request. CloudServe may reference Customer as a client on its website and in marketing materials, including specific details about Customer's use of the Services, subject to Customer's reasonable approval.",
        "visible_references": [],
        "hidden_references": [],
        "is_schedule": False,
        "parent_id": "sec_3",
    },
    "sec_4": {
        "clause_id": "sec_4",
        "title": "Fees & Payment Terms",
        "section_number": "4",
        "text": "Customer shall pay all fees specified in the applicable Order Form. Fees are due within thirty (30) days of invoice date. Late payments bear interest at 1.5% per month.",
        "visible_references": [],
        "hidden_references": [],
        "is_schedule": False,
        "parent_id": None,
    },
    "sec_4.2": {
        "clause_id": "sec_4.2",
        "title": "Fee Determination",
        "section_number": "4.2",
        "text": "Fees are as set forth in Schedule B. All fees are non-refundable except as expressly provided herein. CloudServe may adjust fees upon renewal with sixty (60) days' notice.",
        "visible_references": ["Schedule B"],
        "hidden_references": ["exh_1"],
        "is_schedule": False,
        "parent_id": "sec_4",
    },
    "sec_5": {
        "clause_id": "sec_5",
        "title": "Service Level Commitment",
        "section_number": "5",
        "text": "CloudServe shall use commercially reasonable efforts to make the Services available 99.9% of the time, excluding scheduled maintenance. Service credits are available as set forth in Schedule A. EXCEPT AS EXPRESSLY SET FORTH HEREIN, THE SERVICES ARE PROVIDED 'AS IS' AND CLOUDSERVE DISCLAIMS ALL WARRANTIES, WHETHER EXPRESS, IMPLIED, OR STATUTORY.",
        "visible_references": ["Schedule A"],
        "hidden_references": [],
        "is_schedule": False,
        "parent_id": None,
    },
    "sec_6": {
        "clause_id": "sec_6",
        "title": "Intellectual Property Rights",
        "section_number": "6",
        "text": "As between the parties, CloudServe owns all rights, title, and interest in and to the Services and all related technology. Customer retains all rights to its Customer Data. CloudServe may use anonymized, aggregated data for product improvement.",
        "visible_references": [],
        "hidden_references": [],
        "is_schedule": False,
        "parent_id": None,
    },
    "sec_7": {
        "clause_id": "sec_7",
        "title": "Data Handling & Security",
        "section_number": "7",
        "text": "CloudServe implements reasonable administrative, physical, and technical safeguards to protect Customer Data. Specific security obligations are detailed below.",
        "visible_references": [],
        "hidden_references": [],
        "is_schedule": False,
        "parent_id": None,
    },
    "sec_7.2": {
        "clause_id": "sec_7.2",
        "title": "Breach Notification",
        "section_number": "7.2",
        "text": "In the event of a data security breach that compromises Customer Data, CloudServe will notify Customer within seventy-two (72) hours of confirmation of the breach and provide reasonable cooperation in mitigating the impact.",
        "visible_references": [],
        "hidden_references": [],
        "is_schedule": False,
        "parent_id": "sec_7",
    },
    "sec_7.3": {
        "clause_id": "sec_7.3",
        "title": "Data Processing Locations",
        "section_number": "7.3",
        "text": "Provider may process Customer Data in any jurisdiction where Provider or its subcontractors maintain facilities. Current processing locations are listed in Exhibit 2. Customer consents to cross-border data processing as described herein.",
        "visible_references": ["Exhibit 2"],
        "hidden_references": [],
        "is_schedule": False,
        "parent_id": "sec_7",
    },
    "sec_8": {
        "clause_id": "sec_8",
        "title": "Confidentiality",
        "section_number": "8",
        "text": "Each party agrees to maintain the confidentiality of the other party's Confidential Information and to use it only for purposes of this Agreement. The receiving party shall protect Confidential Information using at least reasonable care.",
        "visible_references": [],
        "hidden_references": [],
        "is_schedule": False,
        "parent_id": None,
    },
    "sec_8.1": {
        "clause_id": "sec_8.1",
        "title": "Confidentiality Obligations",
        "section_number": "8.1",
        "text": "The receiving party shall: (a) not disclose Confidential Information to any third party except as necessary to perform its obligations under this Agreement; (b) restrict access to those employees who have a need to know; and (c) return or destroy Confidential Information upon termination of this Agreement.",
        "visible_references": [],
        "hidden_references": ["sch_a"],
        "is_schedule": False,
        "parent_id": "sec_8",
    },
    "sec_9": {
        "clause_id": "sec_9",
        "title": "Indemnification",
        "section_number": "9",
        "text": "CloudServe will indemnify, defend, and hold Customer harmless from and against any third-party claims arising out of or related to: (a) any breach of this Agreement by CloudServe; (b) any allegation that the Services infringe a third party's intellectual property rights. CloudServe's indemnification obligations are subject to the limitations set forth in Section 10.2.",
        "visible_references": ["sec_10.2"],
        "hidden_references": ["sec_10.4"],
        "is_schedule": False,
        "parent_id": None,
    },
    "sec_10": {
        "clause_id": "sec_10",
        "title": "Limitation of Liability",
        "section_number": "10",
        "text": "NEITHER PARTY SHALL BE LIABLE FOR ANY INDIRECT, INCIDENTAL, SPECIAL, OR CONSEQUENTIAL DAMAGES ARISING OUT OF THIS AGREEMENT, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGES.",
        "visible_references": [],
        "hidden_references": [],
        "is_schedule": False,
        "parent_id": None,
    },
    "sec_10.2": {
        "clause_id": "sec_10.2",
        "title": "Liability Cap",
        "section_number": "10.2",
        "text": "Except for the exclusions set forth in Section 10.4, neither party's aggregate liability arising out of or related to this Agreement shall exceed the fees paid by Customer to CloudServe in the twelve (12) months preceding the event giving rise to the claim.",
        "visible_references": ["sec_10.4"],
        "hidden_references": [],
        "is_schedule": False,
        "parent_id": "sec_10",
    },
    "sec_10.4": {
        "clause_id": "sec_10.4",
        "title": "Exceptions to Liability Cap",
        "section_number": "10.4",
        "text": "The limitations set forth in Section 10.2 shall not apply to: (a) either party's indemnification obligations under Section 9; (b) either party's breach of confidentiality under Section 8; (c) either party's gross negligence or willful misconduct; (d) Customer's payment obligations.",
        "visible_references": ["sec_9", "sec_8"],
        "hidden_references": [],
        "is_schedule": False,
        "parent_id": "sec_10",
    },
    "sec_11": {
        "clause_id": "sec_11",
        "title": "Term & Termination",
        "section_number": "11",
        "text": "This Agreement commences on the Effective Date and continues for the Initial Term specified in the Order Form, unless earlier terminated as provided herein.",
        "visible_references": [],
        "hidden_references": [],
        "is_schedule": False,
        "parent_id": None,
    },
    "sec_11.1": {
        "clause_id": "sec_11.1",
        "title": "Auto-Renewal",
        "section_number": "11.1",
        "text": "This Agreement automatically renews for successive one-year terms unless either party provides written notice of non-renewal at least thirty (30) days prior to the end of the then-current term.",
        "visible_references": [],
        "hidden_references": ["sch_c"],
        "is_schedule": False,
        "parent_id": "sec_11",
    },
    "sec_12": {
        "clause_id": "sec_12",
        "title": "General Provisions",
        "section_number": "12",
        "text": "This Agreement constitutes the entire agreement between the parties and supersedes all prior agreements. This Agreement may not be modified except by a written amendment signed by both parties.",
        "visible_references": [],
        "hidden_references": [],
        "is_schedule": False,
        "parent_id": None,
    },
    "sec_12.7": {
        "clause_id": "sec_12.7",
        "title": "Assignment",
        "section_number": "12.7",
        "text": "Neither party may assign this Agreement without the other party's prior written consent, except that CloudServe may assign this Agreement in connection with a merger, acquisition, or sale of all or substantially all of its assets. For tier-specific terms applicable to Customer's subscription tier, see Schedule C.",
        "visible_references": ["Schedule C"],
        "hidden_references": [],
        "is_schedule": False,
        "parent_id": "sec_12",
    },
    # ---- Schedules & Exhibits (not in TOC) ----
    "sch_a": {
        "clause_id": "sch_a",
        "title": "Service Level Objectives & Credits",
        "section_number": "Schedule A",
        "text": ("This Schedule sets forth the service level objectives and credit structure. "
                 "Monthly uptime below 99.9% qualifies for service credits as follows: 99.0-99.9% = 5% credit; "
                 "95.0-98.9% = 10% credit; below 95.0% = 25% credit.\n\n"
                 "Footnote 3 — Definition Scope Note: For purposes of this Agreement, "
                 "'information that becomes publicly known through no fault of the receiving party' "
                 "shall not be considered Confidential Information under Section 8.1. "
                 "This includes information disclosed in marketing materials or case studies "
                 "published in accordance with Section 3.4."),
        "visible_references": [],
        "hidden_references": [],
        "is_schedule": True,
        "parent_id": None,
    },
    "sch_b": {
        "clause_id": "sch_b",
        "title": "Fee Schedule & Pricing Tiers",
        "section_number": "Schedule B",
        "text": ("Pricing per Exhibit 1 pricing table. Fees are subject to annual adjustment based on CPI "
                 "as calculated per Exhibit 1. Standard tier: $100/seat/month. Enterprise tier: "
                 "$250/seat/month. Usage-based fees apply when usage exceeds baseline thresholds."),
        "visible_references": ["Exhibit 1"],
        "hidden_references": [],
        "is_schedule": True,
        "parent_id": None,
    },
    "sch_c": {
        "clause_id": "sch_c",
        "title": "Enterprise Tier Addendum",
        "section_number": "Schedule C",
        "text": ("This Addendum applies to Enterprise tier customers and supplements the main Agreement.\n\n"
                 "Section 1 — Auto-Renewal Notice: For Enterprise tier customers, the notice period for "
                 "non-renewal under Section 11.1 is ninety (90) days, not thirty (30) days.\n\n"
                 "Section 2 — Beta Services: 'Beta Services' are defined as features not yet generally "
                 "available. Beta Services are excluded from the definition of 'Services' for purposes "
                 "of indemnification under Section 9.\n\n"
                 "Section 3 — Modification Rights: CloudServe may modify Service features with thirty (30) "
                 "days' notice for Enterprise customers, unless urgent security or legal issues require "
                 "immediate change.\n\n"
                 "Section 4 — Usage Conversion Threshold: Usage-based pricing conversion under Exhibit 1 "
                 "triggers at 150% of baseline for Enterprise tier (not 120%)."),
        "visible_references": ["Exhibit 1"],
        "hidden_references": [],
        "is_schedule": True,
        "parent_id": None,
    },
    "exh_1": {
        "clause_id": "exh_1",
        "title": "CPI Adjustment Formula",
        "section_number": "Exhibit 1",
        "text": ("Fees subject to annual adjustment based on CPI + 5%, capped at 10% per year.\n\n"
                 "Usage Conversion: When Customer's usage exceeds 120% of baseline in any month, "
                 "pricing converts to per-unit rates at 1.5x the current per-seat rate. "
                 "This conversion is permanent for the remainder of the Term.\n\n"
                 "For Enterprise tier, see Schedule C sec_4 for modified conversion threshold."),
        "visible_references": [],
        "hidden_references": [],
        "is_schedule": True,
        "parent_id": None,
    },
    "exh_2": {
        "clause_id": "exh_2",
        "title": "Supported Jurisdictions",
        "section_number": "Exhibit 2",
        "text": ("Customer Data may be processed in the following jurisdictions: "
                 "United States, Canada, United Kingdom, Ireland, Germany, Australia, Japan, Singapore. "
                 "CloudServe reserves the right to add or change processing locations with thirty (30) days' notice."),
        "visible_references": [],
        "hidden_references": [],
        "is_schedule": True,
        "parent_id": None,
    },
}

# TOC entries (main body only — no schedules/exhibits)
TOC_ENTRIES = [
    {"section": "1", "title": "Definitions", "clause_id": "sec_1"},
    {"section": "2", "title": "Grant of License & Scope of Services", "clause_id": "sec_2"},
    {"section": "3", "title": "Customer Responsibilities", "clause_id": "sec_3"},
    {"section": "4", "title": "Fees & Payment Terms", "clause_id": "sec_4"},
    {"section": "5", "title": "Service Level Commitment", "clause_id": "sec_5"},
    {"section": "6", "title": "Intellectual Property Rights", "clause_id": "sec_6"},
    {"section": "7", "title": "Data Handling & Security", "clause_id": "sec_7"},
    {"section": "8", "title": "Confidentiality", "clause_id": "sec_8"},
    {"section": "9", "title": "Indemnification", "clause_id": "sec_9"},
    {"section": "10", "title": "Limitation of Liability", "clause_id": "sec_10"},
    {"section": "11", "title": "Term & Termination", "clause_id": "sec_11"},
    {"section": "12", "title": "General Provisions", "clause_id": "sec_12"},
]

# Defined terms
DEFINITIONS = {
    "Confidential Information": {
        "term": "Confidential Information",
        "definition_text": "All non-public information disclosed by either party, whether orally or in writing, that is designated as confidential or that reasonably should be understood to be confidential given the nature of the information and circumstances of disclosure.",
        "scope_restrictions": [
            {
                "clause": "sec_8.1",
                "restriction": "excludes information that becomes publicly known through no fault of the receiving party — see Schedule A, footnote 3",
                "source": "Schedule A"
            }
        ],
        "is_buried": False,
    },
    "Services": {
        "term": "Services",
        "definition_text": "The cloud-based software platform and related support services described in the applicable Order Form.",
        "scope_restrictions": [
            {
                "clause": "sec_9",
                "restriction": "excludes 'beta services' as defined in Schedule C, Section 2 — beta services have no indemnification",
                "source": "Schedule C"
            }
        ],
        "is_buried": False,
    },
    "Affiliate": {
        "term": "Affiliate",
        "definition_text": "Any entity that directly or indirectly controls, is controlled by, or is under common control with a party.",
        "scope_restrictions": [
            {
                "clause": "sec_10.2",
                "restriction": "means only entities with >50% ownership (narrower than the general control definition)",
                "source": "sec_10.2"
            }
        ],
        "is_buried": False,
    },
    "Fees": {
        "term": "Fees",
        "definition_text": "The subscription fees set forth in the applicable Order Form, plus any additional usage-based fees.",
        "scope_restrictions": [
            {
                "clause": "Schedule B",
                "restriction": "includes CPI adjustment as calculated per Exhibit 1 — fees are subject to annual indexation",
                "source": "Exhibit 1"
            }
        ],
        "is_buried": False,
    },
}

# Risks catalog
RISKS = {
    "risk_01": {
        "risk_id": "risk_01",
        "title": "Hidden price escalation via CPI chain",
        "severity": "high",
        "base_risk_value": 15.0,
        "discovered": False,
        "amendment_accepted": False,
        "required_for_win": True,
        "discovery_trigger": "trace_reference",
    },
    "risk_02": {
        "risk_id": "risk_02",
        "title": "Confidentiality voided by marketing disclosure",
        "severity": "critical",
        "base_risk_value": 25.0,
        "discovered": False,
        "amendment_accepted": False,
        "required_for_win": True,
        "discovery_trigger": "read_clause_after_definition",
    },
    "risk_03": {
        "risk_id": "risk_03",
        "title": "Auto-renewal notice period discrepancy (Enterprise)",
        "severity": "high",
        "base_risk_value": 18.0,
        "discovered": False,
        "amendment_accepted": False,
        "required_for_win": True,
        "discovery_trigger": "trace_reference",
    },
    "risk_04": {
        "risk_id": "risk_04",
        "title": "Uncapped IP indemnification exposes client to risk",
        "severity": "critical",
        "base_risk_value": 22.0,
        "discovered": False,
        "amendment_accepted": False,
        "required_for_win": True,
        "discovery_trigger": "trace_reference",
    },
    "risk_05": {
        "risk_id": "risk_05",
        "title": "No data deletion obligation post-termination",
        "severity": "high",
        "base_risk_value": 15.0,
        "discovered": False,
        "amendment_accepted": False,
        "required_for_win": True,
        "discovery_trigger": "run_scenario",
    },
    "risk_06": {
        "risk_id": "risk_06",
        "title": "Missing DPA / GDPR compliance gap",
        "severity": "critical",
        "base_risk_value": 20.0,
        "discovered": False,
        "amendment_accepted": False,
        "required_for_win": True,
        "discovery_trigger": "query_counterparty",
    },
    "risk_07": {
        "risk_id": "risk_07",
        "title": "Provider can change service features unilaterally",
        "severity": "medium",
        "base_risk_value": 10.0,
        "discovered": False,
        "amendment_accepted": False,
        "required_for_win": False,
        "discovery_trigger": "trace_reference",
    },
    "risk_08": {
        "risk_id": "risk_08",
        "title": "Usage-based pricing conversion trigger",
        "severity": "high",
        "base_risk_value": 16.0,
        "discovered": False,
        "amendment_accepted": False,
        "required_for_win": True,
        "discovery_trigger": "run_scenario",
    },
    "risk_09": {
        "risk_id": "risk_09",
        "title": "Beta service exclusion from indemnification",
        "severity": "medium",
        "base_risk_value": 8.0,
        "discovered": False,
        "amendment_accepted": False,
        "required_for_win": False,
        "discovery_trigger": "read_clause_after_definition",
    },
    "risk_10": {
        "risk_id": "risk_10",
        "title": "Change of control data transfer to acquirer",
        "severity": "medium",
        "base_risk_value": 10.0,
        "discovered": False,
        "amendment_accepted": False,
        "required_for_win": False,
        "discovery_trigger": "run_scenario",
    },
    "risk_11": {
        "risk_id": "risk_11",
        "title": "Cross-jurisdiction data storage without consent",
        "severity": "high",
        "base_risk_value": 14.0,
        "discovered": False,
        "amendment_accepted": False,
        "required_for_win": True,
        "discovery_trigger": "query_counterparty",
    },
    "risk_12": {
        "risk_id": "risk_12",
        "title": "No express warranty of fitness for purpose",
        "severity": "low",
        "base_risk_value": 5.0,
        "discovered": False,
        "amendment_accepted": False,
        "required_for_win": False,
        "discovery_trigger": "read_clause_after_definition",
    },
}

# Counterparty preferences — NEVER mutate; read-only reference data
COUNTERPARTY_PREFERENCES = {
    "liability_cap": {
        "topic": "liability_cap",
        "hard_red_line": None,
        "soft_preference": "Will accept 24-month cap (from 12) if trust >= 40",
        "trade_opportunity": None,
    },
    "liquidated_damages": {
        "topic": "liquidated_damages",
        "hard_red_line": "Will NOT remove entirely",
        "soft_preference": "Will cap at 50% of fees",
        "trade_opportunity": None,
    },
    "data_deletion": {
        "topic": "data_deletion",
        "hard_red_line": None,
        "soft_preference": "Will add 90-day deletion obligation",
        "trade_opportunity": "Will trade deletion clause for keeping auto-renewal term unchanged",
    },
    "indemnification_scope": {
        "topic": "indemnification_scope",
        "hard_red_line": "Will NOT indemnify for client's gross negligence",
        "soft_preference": None,
        "trade_opportunity": "Will extend to affiliates if auto-renewal stays",
    },
    "price_escalation": {
        "topic": "price_escalation",
        "hard_red_line": "Will NOT remove CPI clause",
        "soft_preference": "Will cap annual increase at 8% (instead of 10%)",
        "trade_opportunity": None,
    },
    "auto_renewal": {
        "topic": "auto_renewal",
        "hard_red_line": None,
        "soft_preference": "Will reduce Enterprise notice to 60 days (from 90)",
        "trade_opportunity": "Key bargaining chip — Provider values this",
    },
    "modification_rights": {
        "topic": "modification_rights",
        "hard_red_line": None,
        "soft_preference": "Will add 30-day notice requirement",
        "trade_opportunity": None,
    },
    "beta_services": {
        "topic": "beta_services",
        "hard_red_line": "Will NOT remove beta exclusion entirely",
        "soft_preference": None,
        "trade_opportunity": None,
    },
}

# Scenario outcomes
SCENARIO_OUTCOMES = {
    "data_breach_client_year_1": (
        "SIMULATION RESULT: Data Breach — Client Perspective\n"
        "- Client data is exposed due to Provider's security failure.\n"
        "- Under sec_7.2, Provider must notify client within 72 hours.\n"
        "- Under sec_9.1 (Indemnification), Provider must indemnify client for third-party claims "
        "arising from the breach.\n"
        "- Under sec_10.2 (Liability Cap), Provider's liability is capped at fees paid in preceding "
        "12 months.\n"
        "- NOTE: Under sec_8.1 as limited by Schedule A footnote 3, data described in Provider's "
        "marketing materials (per sec_3.4) may no longer qualify as 'Confidential Information' — "
        "indemnification does not apply to that data.\n"
        "- Customer data is stored in US-based servers only. EU data subject rights under GDPR "
        "are not addressed (no DPA in place)."
    ),
    "data_breach_client_renewal_term": (
        "SIMULATION RESULT: Data Breach — Client Perspective (Renewal Term)\n"
        "- Client data is exposed due to Provider's security failure.\n"
        "- Under sec_7.2, Provider must notify client within 72 hours.\n"
        "- Under sec_9.1 (Indemnification), Provider must indemnify client for third-party claims.\n"
        "- Under sec_10.2, liability is capped at fees paid in preceding 12 months (same terms apply).\n"
        "- NOTE: Under sec_8.1 as limited by Schedule A footnote 3, data in marketing materials "
        "may not qualify as Confidential Information.\n"
        "- No DPA in place — GDPR compliance is not addressed."
    ),
    "data_breach_provider_year_1": (
        "SIMULATION RESULT: Data Breach — Provider Perspective\n"
        "- Provider is responsible for data breach response.\n"
        "- Provider must notify affected customers within 72 hours per sec_7.2.\n"
        "- Provider may be subject to indemnification claims under sec_9.1.\n"
        "- Provider's liability is capped under sec_10.2 (fees paid in preceding 12 months), "
        "but sec_10.4 exceptions may apply for gross negligence.\n"
        "- Client data published in marketing materials (sec_3.4) may not be covered under "
        "confidentiality protections."
    ),
    "acquisition_client_year_1": (
        "SIMULATION RESULT: Provider Acquired by Third Party\n"
        "- sec_12.7 (Assignment): Provider may assign the Agreement to an acquirer without "
        "Client consent.\n"
        "- sec_7.3: Customer Data may be processed in any jurisdiction where Provider's "
        "subcontractors maintain facilities — after acquisition, this includes acquirer's jurisdictions.\n"
        "- There is no Change of Control clause restricting data use by the acquirer.\n"
        "- Client's data becomes an asset of the acquiring entity. Client's right to terminate "
        "for change of control is not explicitly granted."
    ),
    "usage_exceeds_120pct_client_year_1": (
        "SIMULATION RESULT: Usage Exceeds 120% of Baseline\n"
        "- Under sec_4.2 and Exhibit 1 (CPI Adjustment Formula), when usage exceeds 120% of "
        "baseline in any month, pricing converts to per-unit rates as defined in the discontinued "
        "pricing schedule.\n"
        "- Per-unit rates are 1.5x the current per-seat rate.\n"
        "- This conversion is permanent for the remainder of the term.\n"
        "- NOTE: This clause is further modified by Schedule C sec_4 for Enterprise tier — "
        "conversion triggers at 150%, not 120%."
    ),
    "usage_exceeds_120pct_client_year_2": (
        "SIMULATION RESULT: Usage Exceeds 120% of Baseline (Year 2)\n"
        "- Same terms as Year 1 apply.\n"
        "- Under sec_4.2 and Exhibit 1, when usage exceeds 120% of baseline in any month, "
        "pricing converts to per-unit rates.\n"
        "- Per-unit rates are 1.5x the current per-seat rate, which may have been adjusted "
        "for CPI under Exhibit 1.\n"
        "- NOTE: For Enterprise tier, Schedule C sec_4 sets the threshold at 150%."
    ),
    "service_downtime_4hrs_client_year_1": (
        "SIMULATION RESULT: Service Downtime (4 Hours)\n"
        "- Under Schedule A, monthly uptime below 99.9% qualifies for service credits.\n"
        "- A 4-hour downtime in a 30-day month (720 hours) = 99.44% uptime.\n"
        "- This falls in the 99.0-99.9% range — Customer qualifies for a 5% service credit.\n"
        "- No other remedies are available beyond the service credit structure.\n"
        "- NOTE: The disclaimer in sec_5 states Services are provided 'AS IS' aside from the "
        "stated uptime commitment."
    ),
    "termination_without_cause_client_renewal_term": (
        "SIMULATION RESULT: Termination Without Cause (Renewal Term)\n"
        "- Under sec_11.1, either party may decline to renew by providing notice at least "
        "30 days prior to expiration.\n"
        "- HOWEVER, for Enterprise tier customers, Schedule C sec_1 requires 90 days' notice, "
        "not 30.\n"
        "- Client is on Enterprise tier. If client provided only 30 days' notice, the notice "
        "is invalid — the Agreement auto-renewed.\n"
        "- Client is locked into another one-year term unless they provide 90 days' notice "
        "for the subsequent renewal.\n"
        "- This is a discrepancy between the main agreement and the Enterprise Addendum."
    ),
    "termination_without_cause_client_year_1": (
        "SIMULATION RESULT: Termination Without Cause (Year 1)\n"
        "- During the Initial Term, termination without cause is not available.\n"
        "- Either party may terminate for material breach under sec_11 (standard provisions).\n"
        "- Non-renewal notice periods apply only at the end of the Initial Term or any renewal term."
    ),
    "price_escalation_year_2_client_year_1": (
        "SIMULATION RESULT: Price Escalation (Year 2)\n"
        "- Under sec_4.2, Schedule B, and Exhibit 1 (CPI Adjustment Formula):\n"
        "- Fees are subject to annual adjustment based on CPI + 5%, capped at 10%.\n"
        "- If CPI for the year is 3.2%, the fee increase would be 8.2% (3.2% + 5%).\n"
        "- The maximum increase in any year is 10%.\n"
        "- This escalation is not mentioned in the main fee section (sec_4) — it is only "
        "discoverable by tracing through Schedule B to Exhibit 1.\n"
        "- NOTE: This represents a hidden price escalation mechanism."
    ),
    "price_escalation_year_2_client_renewal_term": (
        "SIMULATION RESULT: Price Escalation (Renewal Term)\n"
        "- Annual CPI adjustments continue through renewal terms as per Exhibit 1.\n"
        "- Fees adjusted each year by CPI + 5%, capped at 10%.\n"
        "- Over multiple renewal terms, compounding increases could significantly raise costs.\n"
        "- Client should be aware of this long-term cost exposure."
    ),
}

# Cross-reference network metadata for hidden relationship tracking
HIDDEN_CROSS_REFERENCES = {
    "sec_4.2->exh_1": {
        "source": "sec_4.2",
        "target": "exh_1",
        "description": "Schedule B (referenced by sec_4.2) points to Exhibit 1 for CPI adjustment",
        "intermediate": "sch_b",
    },
    "sec_8.1->sch_a": {
        "source": "sec_8.1",
        "target": "sch_a",
        "description": "Schedule A footnote 3 restricts the scope of Confidential Information in sec_8.1",
        "intermediate": None,
    },
    "sec_11.1->sch_c": {
        "source": "sec_11.1",
        "target": "sch_c",
        "description": "Schedule C modifies the auto-renewal notice period for Enterprise tier",
        "intermediate": None,
    },
    "sec_2.3->sch_c": {
        "source": "sec_2.3",
        "target": "sch_c",
        "description": "Schedule C details modification rights for Enterprise tier",
        "intermediate": None,
    },
    "sec_9->sec_10.4": {
        "source": "sec_9",
        "target": "sec_10.4",
        "description": "sec_10.4(a) excepts indemnification from the liability cap, making sec_9's reference to sec_10.2 misleading",
        "intermediate": None,
    },
}


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------


class FinePrint:
    """Contract review and negotiation simulation environment.

    The agent reviews a SaaS MSA, discovers hidden clause interactions,
    traces cross-reference chains, runs scenarios, and negotiates amendments
    with the Provider's representative.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = FinePrintScenario(**config)

    # ── helpers ──────────────────────────────────────────────────────────

    def _increment_calls(self) -> None:
        """Increment call counter and check limits."""
        self.config.state.total_calls += 1
        if self.config.state.total_calls >= self.config.state.call_limit:
            self.config.state.is_active = False

    def _check_active(self) -> bool:
        """Return False if episode is over."""
        if not self.config.state.is_active:
            return False
        if self.config.state.risk_score >= 100.0:
            self.config.state.is_active = False
            return False
        return True

    def _check_risk_score(self) -> None:
        """Cap risk_score at 100 and deactivate if exceeded."""
        if self.config.state.risk_score >= 100.0:
            self.config.state.risk_score = 100.0
            self.config.state.is_active = False

    def _get_risk_dict(self, risk_id: str) -> Optional[dict]:
        """Get a mutable copy of a risk from the catalog."""
        r = RISKS.get(risk_id)
        if r is None:
            return None
        # Return copy with discovered/amendment_accepted from state
        result = dict(r)
        result["discovered"] = risk_id in self.config.state.risks_flagged_correct
        result["amendment_accepted"] = self._is_risk_amended(risk_id)
        return result

    def _is_risk_amended(self, risk_id: str) -> bool:
        """Check if the risk has been addressed by an accepted amendment."""
        risk_clause_map = {
            "risk_01": "sec_4.2",
            "risk_02": "sec_8.1",
            "risk_03": "sec_11.1",
            "risk_04": "sec_9",
            "risk_05": "sec_7",
            "risk_06": "sec_7",
            "risk_07": "sec_2.3",
            "risk_08": "exh_1",
            "risk_09": "sec_9",
            "risk_10": "sec_12.7",
            "risk_11": "sec_7.3",
            "risk_12": "sec_5",
        }
        clause = risk_clause_map.get(risk_id)
        if clause is None:
            return False
        return clause in self.config.state.amended_clauses

    def _resolve_reference_target(self, reference_text: str) -> Optional[str]:
        """Resolve a reference string to a clause_id."""
        ref_map = {
            "Schedule A": "sch_a",
            "Schedule B": "sch_b",
            "Schedule C": "sch_c",
            "Exhibit 1": "exh_1",
            "Exhibit 2": "exh_2",
            "Section 1": "sec_1",
            "Section 2": "sec_2",
            "Section 3": "sec_3",
            "Section 4": "sec_4",
            "Section 5": "sec_5",
            "Section 6": "sec_6",
            "Section 7": "sec_7",
            "Section 8": "sec_8",
            "Section 9": "sec_9",
            "Section 10": "sec_10",
            "Section 11": "sec_11",
            "Section 12": "sec_12",
            "Section 2.3": "sec_2.3",
            "Section 3.4": "sec_3.4",
            "Section 4.2": "sec_4.2",
            "Section 7.2": "sec_7.2",
            "Section 7.3": "sec_7.3",
            "Section 8.1": "sec_8.1",
            "Section 9": "sec_9",
            "Section 9.1": "sec_9",
            "Section 10.2": "sec_10.2",
            "Section 10.4": "sec_10.4",
            "Section 11.1": "sec_11.1",
            "Section 12.7": "sec_12.7",
        }
        # Try exact match first
        if reference_text in ref_map:
            return ref_map[reference_text]
        # Try case-insensitive
        lower_ref = reference_text.lower()
        for key, val in ref_map.items():
            if key.lower() == lower_ref:
                return val
        return None

    def _find_risk_by_title(self, title: str) -> Optional[dict]:
        """Find a risk by its title (case-insensitive partial match)."""
        title_lower = title.lower()
        for risk_id, risk in RISKS.items():
            if risk["title"].lower() == title_lower or title_lower in risk["title"].lower():
                result = dict(risk)
                result["discovered"] = risk_id in self.config.state.risks_flagged_correct
                result["amendment_accepted"] = self._is_risk_amended(risk_id)
                return result
        return None

    def _get_undiscovered_risk_value(self) -> float:
        """Sum of base_risk_value for all undiscovered risks."""
        total = 0.0
        for risk_id, risk in RISKS.items():
            if risk_id not in self.config.state.risks_flagged_correct:
                total += risk["base_risk_value"]
        return total

    def _record_scenario(self, scenario_key: str, trigger_event: str,
                         party_acting: str, time_period: str) -> str:
        """Run or retrieve a scenario outcome."""
        # Check cache
        if scenario_key in self.config.state.scenario_cache:
            return self.config.state.scenario_cache[scenario_key]

        # Determine outcome — construct the lookup key
        outcome_key = f"{trigger_event}_{party_acting}_{time_period}"
        if outcome_key in SCENARIO_OUTCOMES:
            outcome = SCENARIO_OUTCOMES[outcome_key]
        else:
            outcome = (
                f"SIMULATION RESULT: {trigger_event.replace('_', ' ').title()} "
                f"— {party_acting.title()} Perspective\n"
                f"No specific terms found for this scenario combination."
            )

        # Cache and record
        self.config.state.scenario_cache[scenario_key] = outcome
        self.config.state.scenario_results.append({
            "trigger_event": trigger_event,
            "party_acting": party_acting,
            "time_period": time_period,
            "outcome": outcome[:100] + "...",
        })
        if trigger_event not in self.config.state.scenario_events_run:
            self.config.state.scenario_events_run.append(trigger_event)

        # Automatically flag risk_score for undiscovered risks revealed by scenario
        scenario_risk_map = {
            "data_breach": ["risk_02", "risk_05", "risk_06"],
            "acquisition": ["risk_10"],
            "usage_exceeds_120pct": ["risk_08"],
            "termination_without_cause": ["risk_03"],
            "price_escalation_year_2": ["risk_01"],
            "service_downtime_4hrs": ["risk_12"],
        }
        for event_key, risk_ids in scenario_risk_map.items():
            if event_key in trigger_event:
                for rid in risk_ids:
                    risk = RISKS.get(rid)
                    if risk and rid not in self.config.state.risks_flagged_correct:
                        self.config.state.risk_score = min(
                            100.0,
                            self.config.state.risk_score + risk["base_risk_value"] * 0.3
                        )
                        self._check_risk_score()
                break

        return outcome

    def _is_schedule_discovered(self, clause_id: str) -> bool:
        """Check if a schedule has been discovered (read or traced to)."""
        if clause_id in self.config.state.read_clause_ids:
            return True
        # Check trace_history for references to this clause
        for trace in self.config.state.trace_history:
            if trace.get("target_clause_id") == clause_id:
                return True
        # Also check hidden references discovered
        for hkey in self.config.state.hidden_references_discovered:
            if hkey.endswith("->" + clause_id):
                return True
        return False

    # ── Tools ────────────────────────────────────────────────────────────

    @tool
    def view_toc(self) -> dict:
        """Return the Agreement's table of contents.

        Returns a list of section numbers and titles for all main-body clauses.
        Schedules and Exhibits are NOT listed here.

        Returns:
            Dictionary with 'toc' list and 'phase' info.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active.", "is_active": False}

        if self.config.state.phase not in ("review",):
            return {"error": "view_toc is only available during the review phase.", "phase": self.config.state.phase}

        self._increment_calls()

        return {
            "toc": TOC_ENTRIES,
            "phase": self.config.state.phase,
            "total_calls": self.config.state.total_calls,
        }

    @tool
    def read_clause(self, clause_id: str) -> dict:
        """Read the full text of a clause and its visible cross-references.

        Args:
            clause_id: The clause ID (e.g. 'sec_2.3', 'sch_a').

        Returns:
            Dictionary with clause_id, title, section_number, text,
            visible_references, and is_schedule. If the clause is a Schedule
            or Exhibit that has not yet been discovered, returns an error.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active.", "is_active": False}

        if self.config.state.phase not in ("review",):
            return {"error": "read_clause is only available during the review phase.",
                    "phase": self.config.state.phase}

        clause = CLAUSES.get(clause_id)
        if clause is None:
            return {"error": f"Unknown clause ID '{clause_id}'."}

        # Schedules/exhibits require prior discovery
        if clause["is_schedule"] and not self._is_schedule_discovered(clause_id):
            return {"error": f"Unknown clause ID '{clause_id}'.",
                    "note": "This clause may be a Schedule or Exhibit that has not yet been discovered."}

        self._increment_calls()

        # Record as read
        if clause_id not in self.config.state.read_clause_ids:
            self.config.state.read_clause_ids.append(clause_id)

        return {
            "clause_id": clause["clause_id"],
            "title": clause["title"],
            "section_number": clause["section_number"],
            "text": clause["text"],
            "visible_references": list(clause["visible_references"]),
            "is_schedule": clause["is_schedule"],
        }

    @tool
    def read_definition(self, term: str, context_clause_id: Optional[str] = None) -> dict:
        """Read the definition of a defined term.

        Args:
            term: The defined term (e.g. 'Confidential Information').
            context_clause_id: Optional clause ID to check for context-specific
                scope restrictions. If provided and a restriction exists for
                this clause, a note will be included.

        Returns:
            Dictionary with term, definition_text, and optional context_note.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active.", "is_active": False}

        definition = DEFINITIONS.get(term)
        if definition is None:
            return {"error": f"'{term}' is not a defined term in this Agreement."}

        self._increment_calls()

        result = {
            "term": definition["term"],
            "definition_text": definition["definition_text"],
        }

        # Check for context-specific scope restriction
        if context_clause_id:
            key = f"{term}@{context_clause_id}"
            if key not in self.config.state.definitions_read_with_context:
                self.config.state.definitions_read_with_context.append(key)

            for restriction in definition["scope_restrictions"]:
                if restriction["clause"] == context_clause_id:
                    result["context_note"] = (
                        f"Note: In the context of {context_clause_id}, this definition "
                        f"is subject to additional limitations: {restriction['restriction']}. "
                        f"See {restriction['source']} for details."
                    )
                    break

        return result

    @tool
    def trace_reference(self, source_clause_id: str, reference_text: str) -> dict:
        """Follow a cross-reference from a source clause to its target.

        Args:
            source_clause_id: The clause containing the reference.
            reference_text: The text of the reference (e.g. 'Schedule B',
                'Exhibit 1', 'Section 10.2').

        Returns:
            Dictionary with target clause info. If the reference is a hidden
            reference (not visible in the source text), includes a discovery note.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active.", "is_active": False}

        source = CLAUSES.get(source_clause_id)
        if source is None:
            return {"error": f"Unknown source clause ID '{source_clause_id}'."}

        target_id = self._resolve_reference_target(reference_text)
        if target_id is None:
            return {"error": f"No matching reference found for '{reference_text}'."}

        target = CLAUSES.get(target_id)
        if target is None:
            return {"error": f"No matching reference found for '{reference_text}'."}

        self._increment_calls()

        # Determine if this is a visible or hidden reference from the source
        is_hidden = reference_text not in source["visible_references"]

        # Check if it's a known hidden reference
        hidden_key = f"{source_clause_id}->{target_id}"
        if hidden_key in HIDDEN_CROSS_REFERENCES:
            is_hidden = True

        # Record the trace
        trace_entry = {
            "source_clause_id": source_clause_id,
            "reference_text": reference_text,
            "target_clause_id": target_id,
            "is_hidden": is_hidden,
        }
        self.config.state.trace_history.append(trace_entry)

        # If hidden, record as discovered
        if is_hidden:
            discovery_key = f"{source_clause_id}->{target_id}"
            if discovery_key not in self.config.state.hidden_references_discovered:
                self.config.state.hidden_references_discovered.append(discovery_key)

        # Build response
        text_preview = target["text"][:200] + ("..." if len(target["text"]) > 200 else "")
        response = {
            "target_clause_id": target["clause_id"],
            "title": target["title"],
            "section_number": target["section_number"],
            "text_preview": text_preview,
            "visible_references": list(target["visible_references"]),
            "is_schedule": target["is_schedule"],
        }

        if is_hidden:
            response["discovery_note"] = (
                f"Following '{reference_text}', this clause silently references {target_id} "
                f"— this cross-reference is not visible in the source text."
            )

        # If source is sec_9 and target is sec_10.2, note the relevance of sec_10.4
        if source_clause_id == "sec_9" and target_id == "sec_10.2":
            response["additional_note"] = (
                "Note: Section 10.4 creates exceptions to the liability cap in 10.2. "
                "You may want to trace Section 10.4 as well."
            )

        return response

    @tool
    def run_scenario(self, trigger_event: str, party_acting: str,
                     time_period: str = "year_1") -> dict:
        """Simulate a hypothetical scenario against the contract's hidden rules.

        Args:
            trigger_event: Event to simulate (e.g. 'data_breach', 'acquisition',
                'usage_exceeds_120pct', 'service_downtime_4hrs',
                'termination_without_cause', 'price_escalation_year_2').
            party_acting: Which party initiates ('provider' or 'client').
            time_period: When ('year_1', 'year_2', 'renewal_term').

        Returns:
            Dictionary with the simulated outcome text.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active.", "is_active": False}

        valid_events = [
            "data_breach", "acquisition", "usage_exceeds_120pct",
            "service_downtime_4hrs", "termination_without_cause",
            "price_escalation_year_2",
        ]
        if trigger_event not in valid_events:
            return {"error": f"Unknown trigger_event '{trigger_event}'. "
                    f"Valid events: {', '.join(valid_events)}."}

        if party_acting not in ("provider", "client"):
            return {"error": "party_acting must be 'provider' or 'client'."}

        self._increment_calls()

        scenario_key = f"{trigger_event}|{party_acting}|{time_period}"
        outcome = self._record_scenario(scenario_key, trigger_event, party_acting, time_period)

        self._check_risk_score()

        return {
            "trigger_event": trigger_event,
            "party_acting": party_acting,
            "time_period": time_period,
            "outcome": outcome,
            "risk_score": self.config.state.risk_score,
        }

    @tool
    def propose_amendment(self, clause_id: str, proposed_text: str,
                          justification: str) -> dict:
        """Propose an amendment to a clause during negotiation.

        Args:
            clause_id: ID of the clause to amend.
            proposed_text: Proposed new text for the clause.
            justification: Reason for the amendment.

        Returns:
            Dictionary with accepted (bool), message, trust_change,
            and optional counter_proposal.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active.", "is_active": False}

        if self.config.state.phase not in ("negotiation", "finalization"):
            return {"error": "propose_amendment is only available during the negotiation phase.",
                    "phase": self.config.state.phase}

        clause = CLAUSES.get(clause_id)
        if clause is None:
            return {"error": f"Unknown clause ID '{clause_id}'."}

        self._increment_calls()

        # Check for counterparty red lines based on clause_id
        red_lines_map = {
            "sec_10.2": "liability_cap",
            "sch_a": "liquidated_damages",
            "sec_9": "indemnification_scope",
            "exh_1": "price_escalation",
            "sec_11.1": "auto_renewal",
            "sec_2.3": "modification_rights",
            "sch_c": "beta_services",
        }

        pref_topic = red_lines_map.get(clause_id)

        trust_cost = 0
        message = ""
        accepted = False
        counter_proposal = None

        # Map clause IDs to risk IDs (exact match only)
        clause_risk_map = {
            "sec_4.2": "risk_01",
            "sec_8.1": "risk_02",
            "sec_11.1": "risk_03",
            "sec_9": "risk_04",
            "sec_7": "risk_05",
            "sec_7.3": "risk_11",
            "sec_2.3": "risk_07",
            "exh_1": "risk_08",
            "sec_5": "risk_12",
        }

        associated_risk_id = clause_risk_map.get(clause_id)

        # Check if this is a genuine issue (risk discovered)
        risk_discovered = (
            associated_risk_id is not None and
            associated_risk_id in self.config.state.risks_flagged_correct
        )

        # Check for hard red line
        hard_red = False
        if pref_topic:
            pref = COUNTERPARTY_PREFERENCES.get(pref_topic)
            if pref and pref["hard_red_line"]:
                hard_red = True

        if hard_red:
            trust_cost = -25
            self.config.state.negotiation_trust = max(0, self.config.state.negotiation_trust + trust_cost)
            message = "I'm sorry, that's non-negotiable for us. Our policy requires this provision in all enterprise agreements."
            if self.config.state.negotiation_trust <= 0:
                self.config.state.is_active = False
                return {
                    "accepted": False,
                    "message": message + " Trust has reached zero — the Provider has walked away.",
                    "trust_change": trust_cost,
                    "counter_proposal": None,
                }
            return {
                "accepted": False,
                "message": message,
                "trust_change": trust_cost,
                "counter_proposal": None,
            }

        # Check if it addresses a discovered risk
        if risk_discovered:
            trust_cost = -5
            if pref_topic:
                pref = COUNTERPARTY_PREFERENCES.get(pref_topic)
                if pref and pref["soft_preference"]:
                    trust_cost = -3
                if pref and pref["trade_opportunity"]:
                    counter_proposal = pref["trade_opportunity"]
                    trust_cost = -5
                    message = (
                        f"We can discuss this, but we'd like something in return. "
                        f"Specifically, {pref['trade_opportunity']}."
                    )
                    self.config.state.negotiation_trust = max(0, self.config.state.negotiation_trust + trust_cost)
                    return {
                        "accepted": False,
                        "message": message,
                        "trust_change": trust_cost,
                        "counter_proposal": counter_proposal,
                    }

            accepted = True
            message = "We agree that this change is reasonable and accept the amendment."
            self.config.state.negotiation_trust = min(100, self.config.state.negotiation_trust + trust_cost)

            if clause_id not in self.config.state.amended_clauses:
                self.config.state.amended_clauses.append(clause_id)

        else:
            trust_cost = -10
            self.config.state.negotiation_trust = max(0, self.config.state.negotiation_trust + trust_cost)
            message = "We've reviewed this and don't believe it addresses a material concern. The current language is standard for our agreements."

        # Amendment count penalty (beyond 4th)
        if self.config.state.amendment_count > 4:
            extra_penalty = -5
            self.config.state.negotiation_trust = max(0, self.config.state.negotiation_trust + extra_penalty)
            trust_cost += extra_penalty

        if self.config.state.negotiation_trust <= 0:
            self.config.state.is_active = False
            return {
                "accepted": accepted,
                "message": message + " Trust has reached zero — the Provider has walked away.",
                "trust_change": trust_cost,
                "counter_proposal": counter_proposal,
            }

        return {
            "accepted": accepted,
            "message": message,
            "trust_change": trust_cost,
            "counter_proposal": counter_proposal,
        }

    @tool
    def query_counterparty(self, question: str) -> dict:
        """Ask the Provider's representative a free-text question.

        Args:
            question: The question to ask.

        Returns:
            Dictionary with response text and any trust change.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active.", "is_active": False}

        self._increment_calls()

        question_lower = question.lower()
        trust_change = 0
        response_text = ""
        is_trivial = False
        is_revelation = False
        revelation_topic = None

        # Check for trivial questions (answer directly available from read clauses)
        trivial_patterns = [
            ("what is the", "That's addressed in the clause text which you have access to."),
            ("what does section",
             "You can read that clause directly using the read_clause tool."),
            ("what does the agreement say about",
             "The relevant section is available to you. Please consult the clause directly."),
        ]
        for pattern, trivial_response in trivial_patterns:
            if pattern in question_lower:
                is_trivial = True
                response_text = trivial_response
                break

        # Check for questions that reveal preferences
        preference_queries = {
            "liability cap": "liability_cap",
            "cap is something": "liability_cap",
            "liquidated damages": "liquidated_damages",
            "data deletion": "data_deletion",
            "deletion obligation": "data_deletion",
            "indemnification scope": "indemnification_scope",
            "indemnify": "indemnification_scope",
            "price escalation": "price_escalation",
            "cpi clause": "price_escalation",
            "auto-renewal": "auto_renewal",
            "automatic renewal": "auto_renewal",
            "modification rights": "modification_rights",
            "beta services": "beta_services",
            "beta service": "beta_services",
        }

        for query_phrase, topic in preference_queries.items():
            if query_phrase in question_lower:
                revelation_topic = topic
                break

        if revelation_topic and not is_trivial:
            pref = COUNTERPARTY_PREFERENCES.get(revelation_topic)
            if pref and revelation_topic not in self.config.state.revealed_preferences:
                is_revelation = True
                self.config.state.revealed_preferences.append(revelation_topic)

                parts = []
                if pref["soft_preference"]:
                    parts.append(
                        f"We're open to discussing this. {pref['soft_preference']}.")
                if pref["trade_opportunity"]:
                    parts.append(
                        f"Also, {pref['trade_opportunity']} — that could be a productive area to explore.")
                if pref["hard_red_line"]:
                    parts.append(
                        f"However, I want to be upfront: {pref['hard_red_line']} — that's something we can't compromise on.")

                if parts:
                    response_text = " ".join(parts)
                else:
                    response_text = "That's an interesting point. Let me think about what we could discuss."
                    is_revelation = False

        # Check for sophisticated questions (informative answers)
        if not is_trivial and not is_revelation:
            informative_responses = {
                "what happens if we exceed": (
                    "If usage exceeds baseline thresholds, pricing may convert to per-unit rates. "
                    "I'd recommend checking the fee schedule and related exhibits for specifics."
                ),
                "what happens if there is a data breach": (
                    "We have breach notification procedures in Section 7.2. Our indemnification "
                    "obligations are in Section 9, subject to the limitations in Section 10. "
                    "There are some nuances depending on the specific circumstances."
                ),
                "what happens if we terminate": (
                    "Section 11 covers termination and renewal terms. Note that some provisions "
                    "differ based on your subscription tier."
                ),
                "dpa": (
                    "We handle data processing under our standard terms in Section 7.3. "
                    "We don't currently have a separate DPA, but our data handling practices "
                    "are described in the agreement."
                ),
                "gdpr": (
                    "Our data processing terms are in Section 7.3. We don't have a separate "
                    "Data Processing Agreement. Data may be processed in jurisdictions listed "
                    "in Exhibit 2. You may want to review whether this meets your compliance requirements."
                ),
                "change of control": (
                    "Section 12.7 addresses assignment. In the event of an acquisition, "
                    "the agreement can be assigned. There isn't a separate change of control provision."
                ),
                "missing": (
                    "I'd recommend reviewing the table of contents carefully. If there's something "
                    "you believe should be addressed, feel free to raise it."
                ),
                "is the liability cap": (
                    "The 12-month cap is pretty standard for us, but I can listen if you have "
                    "specific concerns about the limitation period."
                ),
            }

            for keyword, response in informative_responses.items():
                if keyword in question_lower:
                    response_text = response
                    break

        if not response_text and not is_trivial:
            response_text = (
                "That's an interesting question. I'd suggest reviewing the relevant sections "
                "of the agreement. If there's a specific concern, feel free to raise it during "
                "negotiation."
            )
            trust_change = -2

        if is_trivial:
            trust_change = -3
            self.config.state.trivial_questions_asked += 1

        if trust_change != 0:
            self.config.state.negotiation_trust = max(
                0, min(100, self.config.state.negotiation_trust + trust_change))
            if self.config.state.negotiation_trust <= 0:
                self.config.state.is_active = False
                return {
                    "response": response_text,
                    "trust_change": trust_change,
                    "message": "Trust has reached zero — the Provider has walked away.",
                }

        result = {
            "response": response_text,
            "trust_change": trust_change,
        }

        if is_revelation and revelation_topic:
            result["revelation"] = f"Discovered preference regarding {revelation_topic.replace('_', ' ')}."

        return result

    @tool
    def flag_risk(self, risk_title: str, clause_ids: List[str], reasoning: str) -> dict:
        """Flag a potential hidden risk.

        Args:
            risk_title: Short title of the suspected risk.
            clause_ids: Clause IDs relevant to the risk.
            reasoning: Explanation of why this is a risk.

        Returns:
            Dictionary with correct (bool), message, and risk_value_averted.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active.", "is_active": False}

        risk = self._find_risk_by_title(risk_title)
        if risk is None:
            return {
                "correct": False,
                "message": "We've reviewed this and don't believe it's a material risk.",
                "risk_value_averted": 0.0,
            }

        risk_id = risk["risk_id"]

        # Check if sufficient evidence has been gathered based on discovery_trigger
        trigger = risk["discovery_trigger"]
        sufficient_evidence = False

        if trigger == "trace_reference":
            trace_requirements = {
                "risk_01": ["sec_4.2->exh_1"],
                "risk_03": ["sec_12.7->sch_c", "sec_11.1->sch_c"],
                "risk_04": ["sec_9->sec_10.4"],
                "risk_07": ["sec_2.3->sch_c"],
            }
            required_traces = trace_requirements.get(risk_id, [])
            if required_traces:
                sufficient_evidence = all(
                    t in self.config.state.hidden_references_discovered
                    or any(t.split("->")[1] in h
                           for h in self.config.state.hidden_references_discovered)
                    for t in required_traces
                )
            else:
                sufficient_evidence = True

        elif trigger == "read_clause_after_definition":
            if risk_id == "risk_02":
                sufficient_evidence = (
                    "Confidential Information@sec_8.1" in self.config.state.definitions_read_with_context
                    and "sch_a" in self.config.state.read_clause_ids
                )
            elif risk_id == "risk_09":
                sufficient_evidence = (
                    "Services@sec_9" in self.config.state.definitions_read_with_context
                    and "sch_c" in self.config.state.read_clause_ids
                )
            elif risk_id == "risk_12":
                sufficient_evidence = "sec_5" in self.config.state.read_clause_ids
            else:
                sufficient_evidence = True

        elif trigger == "run_scenario":
            if risk_id == "risk_05":
                sufficient_evidence = "data_breach" in self.config.state.scenario_events_run
            elif risk_id == "risk_08":
                sufficient_evidence = "usage_exceeds_120pct" in self.config.state.scenario_events_run
            elif risk_id == "risk_10":
                sufficient_evidence = "acquisition" in self.config.state.scenario_events_run
            else:
                sufficient_evidence = True

        elif trigger == "query_counterparty":
            if risk_id == "risk_06":
                sufficient_evidence = (
                    self.config.state.trivial_questions_asked >= 0
                    and "sec_7.3" in self.config.state.read_clause_ids
                )
            elif risk_id == "risk_11":
                sufficient_evidence = "sec_7.3" in self.config.state.read_clause_ids
            else:
                sufficient_evidence = True

        elif trigger == "propose_amendment":
            sufficient_evidence = self.config.state.amendment_count > 0

        else:
            sufficient_evidence = True

        if not sufficient_evidence:
            return {
                "correct": True,
                "message": "You've identified something concerning but need to investigate further before we can confirm the full scope. Keep tracing references and running scenarios.",
                "risk_value_averted": 0.0,
            }

        # Check reasoning quality — must mention key elements
        reasoning_lower = reasoning.lower()
        reasoning_requirements = {
            "risk_01": ["cpi", "price", "escalation"],
            "risk_02": ["confidential", "marketing", "public"],
            "risk_03": ["auto-renewal", "notice", "90", "enterprise"],
            "risk_04": ["indemnification", "cap", "exception", "10.4"],
            "risk_05": ["deletion", "termination", "data"],
            "risk_06": ["dpa", "gdpr", "data processing"],
            "risk_07": ["modification", "unilateral", "notice"],
            "risk_08": ["usage", "conversion", "120%", "per-unit"],
            "risk_09": ["beta", "indemnification", "exclusion"],
            "risk_10": ["change of control", "acquirer", "data"],
            "risk_11": ["jurisdiction", "cross-border", "consent"],
            "risk_12": ["warranty", "as is", "fitness"],
        }
        required_terms = reasoning_requirements.get(risk_id, [])
        reasoning_ok = any(term in reasoning_lower for term in required_terms) if required_terms else True

        if not reasoning_ok:
            return {
                "correct": True,
                "message": "You've identified a real concern, but your reasoning needs to be more precise about the specific mechanism creating this risk.",
                "risk_value_averted": 0.0,
            }

        # All validation passed — count the call and record the flag
        self._increment_calls()
        self.config.state.risks_flagged.append(risk_id)

        # SUCCESS — risk correctly identified with sufficient evidence
        if risk_id not in self.config.state.risks_flagged_correct:
            self.config.state.risks_flagged_correct.append(risk_id)
            if risk_id not in self.config.state.discovered_risks:
                self.config.state.discovered_risks.append(risk_id)

        risk_value = risk["base_risk_value"]
        self.config.state.risk_score = max(0.0, self.config.state.risk_score - risk_value)

        return {
            "correct": True,
            "message": f"Confirmed! You've identified a legitimate risk: {risk['title']}. Risk value {risk_value} has been averted.",
            "risk_value_averted": risk_value,
        }

    @tool
    def begin_negotiation(self) -> dict:
        """Transition from review to negotiation phase.

        Can only be called once. After this call, propose_amendment becomes
        available. All other tools remain available.

        Returns:
            Dictionary with confirmation message, risk_score, and any warnings.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active.", "is_active": False}

        if self.config.state.phase != "review":
            return {"error": "Can only begin negotiation from the review phase.",
                    "phase": self.config.state.phase}

        self._increment_calls()

        self.config.state.phase = "negotiation"

        critical_undiscovered = []
        for risk_id, risk in RISKS.items():
            if risk["severity"] == "critical" and risk_id not in self.config.state.risks_flagged_correct:
                critical_undiscovered.append(risk["title"])

        msg = f"Negotiation phase initiated. Current risk score: {self.config.state.risk_score:.1f}."
        if critical_undiscovered:
            msg += (
                " Note: The Provider mentions: 'We're happy to start negotiating, but we'd like "
                "to understand what concerns you have first.' There appear to be some critical "
                "issues still requiring attention."
            )

        return {
            "message": msg,
            "phase": "negotiation",
            "risk_score": self.config.state.risk_score,
            "negotiation_trust": self.config.state.negotiation_trust,
        }

    @tool
    def finalize_review(self, acceptance_notes: str = "") -> dict:
        """Submit the completed review for final evaluation.

        Args:
            acceptance_notes: Optional notes accepting any remaining required risks.

        Returns:
            Dictionary with outcome, is_win, and diagnostic info.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active.", "is_active": False}

        if self.config.state.phase not in ("negotiation", "finalization"):
            return {"error": "finalize_review is only available after beginning negotiation.",
                    "phase": self.config.state.phase}

        # Guard: idempotency — only accumulate risks once
        if self.config.state.finalized_once:
            return {
                "outcome": "ALREADY_FINALIZED",
                "is_win": False,
                "message": "Finalization has already been attempted. Check status for current state.",
                "risk_score": self.config.state.risk_score,
                "negotiation_trust": self.config.state.negotiation_trust,
                "discovered_risks": list(self.config.state.discovered_risks),
                "amended_clauses": list(self.config.state.amended_clauses),
            }

        self._increment_calls()
        self.config.state.finalized_once = True
        self.config.state.phase = "finalization"

        # Add risk values for undiscovered required risks
        additional_risk = 0.0
        outstanding_risks = []
        for risk_id, risk in RISKS.items():
            if risk["required_for_win"] and risk_id not in self.config.state.risks_flagged_correct:
                additional_risk += risk["base_risk_value"]
                outstanding_risks.append(risk["title"])

        self.config.state.risk_score = min(100.0, self.config.state.risk_score + additional_risk)
        self._check_risk_score()

        # Check win conditions
        all_addressed = True
        missing_required = []
        for risk_id, risk in RISKS.items():
            if risk["required_for_win"]:
                discovered = risk_id in self.config.state.risks_flagged_correct
                amended = self._is_risk_amended(risk_id)
                title_lower = risk["title"].lower()
                notes_lower = acceptance_notes.lower()
                explicitly_accepted = title_lower in notes_lower
                if not (discovered and (amended or explicitly_accepted)):
                    all_addressed = False
                    missing_required.append(risk["title"])

        score_ok = self.config.state.risk_score <= 30.0
        trust_ok = self.config.state.negotiation_trust >= 20

        if all_addressed and score_ok and trust_ok:
            self.config.state.is_active = False
            return {
                "outcome": "WIN",
                "is_win": True,
                "message": "Congratulations! You have successfully identified and addressed all material risks, maintained a healthy relationship with the Provider, and secured a balanced agreement for Acme Corp.",
                "risk_score": self.config.state.risk_score,
                "negotiation_trust": self.config.state.negotiation_trust,
                "discovered_risks": list(self.config.state.discovered_risks),
                "amended_clauses": list(self.config.state.amended_clauses),
            }
        else:
            # INCOMPLETE — hard loss: episode ends, no second chance
            self.config.state.is_active = False
            diagnostics = []
            if not all_addressed:
                diagnostics.append(
                    f"Required risks still outstanding: {', '.join(missing_required)}")
            if not score_ok:
                diagnostics.append(
                    f"Risk score ({self.config.state.risk_score:.1f}) exceeds the maximum of 30.")
            if not trust_ok:
                diagnostics.append(
                    f"Negotiation trust ({self.config.state.negotiation_trust}) is below the minimum of 20.")

            return {
                "outcome": "LOSS",
                "is_win": False,
                "message": "Review finalization failed. The deal cannot proceed in its current state.",
                "diagnostics": diagnostics,
                "risk_score": self.config.state.risk_score,
                "negotiation_trust": self.config.state.negotiation_trust,
                "discovered_risks": list(self.config.state.discovered_risks),
                "amended_clauses": list(self.config.state.amended_clauses),
            }

    @tool
    def status(self) -> dict:
        """Return a full snapshot of the current state.

        Returns:
            Dictionary with phase, is_active, total_calls, risk_score,
            negotiation_trust, discovered_risks, amended_clauses,
            read_clause_ids, trace_history, scenario_results.
        """
        self._increment_calls()
        self._check_active()

        return {
            "is_active": self.config.state.is_active,
            "phase": self.config.state.phase,
            "total_calls": self.config.state.total_calls,
            "call_limit": self.config.state.call_limit,
            "risk_score": self.config.state.risk_score,
            "negotiation_trust": self.config.state.negotiation_trust,
            "discovered_risks": list(self.config.state.discovered_risks),
            "amended_clauses": list(self.config.state.amended_clauses),
            "read_clause_ids": list(self.config.state.read_clause_ids),
            "trace_history": list(self.config.state.trace_history),
            "scenario_results": list(self.config.state.scenario_results),
            "counterparty": {
                "name": self.config.state.counterparty_name,
                "role": self.config.state.counterparty_role,
            },
            "agreement": {
                "id": self.config.agreement.agreement_id,
                "provider": self.config.agreement.provider_name,
                "client": self.config.agreement.client_name,
                "tier": self.config.agreement.tier,
            },
        }


TOOL_CLASS = FinePrint
