"""
ThePatentExaminer — USPTO patent examination simulation environment.

State schema (Pydantic v2) and tool class implementing hidden mechanics:
claim dependency cascades, classification-constrained prior art search,
restriction requirement gating, analogous-art constraints, new-matter
prohibition, and applicant-patience budgeting.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 Models
# ---------------------------------------------------------------------------


class Claim(BaseModel):
    """A single patent claim within the application."""

    claim_id: str = Field(..., description="Unique claim identifier, e.g. 'CLM-01'")
    number: int = Field(..., ge=1, le=20, description="Claim number as drafted (1-20)")
    type: str = Field(..., description="'independent' or 'dependent'")
    parent_claim_id: Optional[str] = Field(
        default=None,
        description="If dependent, the claim_id of the parent claim; null otherwise",
    )
    category: str = Field(
        ...,
        description="One of: 'composition', 'method_of_making', 'method_of_using', 'vector', 'kit'",
    )
    text: str = Field(..., max_length=1000, description="Current claim text")
    status: str = Field(
        default="pending",
        description="One of: 'pending', 'allowed', 'rejected', 'objected', 'canceled', 'withdrawn'",
    )
    rejection_basis: Optional[str] = Field(
        default=None,
        description="Basis of rejection if status='rejected'",
    )
    rejection_references: List[str] = Field(
        default_factory=list,
        description="Prior art reference ref_ids cited in the rejection",
    )
    amended_text: Optional[str] = Field(
        default=None, description="Text of this claim as last amended by applicant"
    )
    originally_filed_text: str = Field(
        ..., max_length=1000, description="Original claim text as filed"
    )
    is_elected: bool = Field(
        default=True,
        description="If restriction required, true only for the elected group",
    )


class PriorArtReference(BaseModel):
    """A prior art document discovered by search."""

    ref_id: str = Field(..., description="Unique reference identifier, e.g. 'REF-001'")
    title: str = Field(..., max_length=300, description="Title of the prior art document")
    authors: str = Field(..., max_length=200, description="Author list")
    publication_date: str = Field(
        ..., description="Publication date in 'YYYY-MM-DD' format"
    )
    abstract: str = Field(..., max_length=1000, description="Summary of the reference")
    cpc_classification: str = Field(
        ..., description="CPC classification string, e.g. 'C12N15/00'"
    )
    field_of_endeavor: str = Field(
        ...,
        description="Hidden. Technical field: 'biotechnology','pharmaceutical','chemical','medical_device','mechanical','software','materials','agriculture'",
    )
    relevance_to_claim: Dict[str, int] = Field(
        default_factory=dict,
        description="Hidden. Maps claim_id → relevance score (0-10)",
    )
    full_text: str = Field(
        ..., max_length=2000, description="Detailed disclosure of the reference"
    )
    is_prior_art: bool = Field(
        default=True, description="Whether this qualifies as prior art"
    )


class OfficeAction(BaseModel):
    """A communication from the examiner to the applicant."""

    oa_id: str = Field(..., description="Sequential identifier, e.g. 'OA-01'")
    oa_type: str = Field(
        ...,
        description="One of: 'restriction_requirement', 'non_final_rejection', 'final_rejection', 'notice_of_allowance', 'advisory_action'",
    )
    issue_day: int = Field(..., ge=1, le=200, description="Simulation day when issued")
    issued_claims_rejected: List[str] = Field(
        default_factory=list, description="Claim IDs rejected in this action"
    )
    issued_claims_allowed: List[str] = Field(
        default_factory=list, description="Claim IDs allowed in this action"
    )
    oa_summary: str = Field(
        ..., max_length=2000, description="Narrative explanation of the action"
    )


class ApplicantResponse(BaseModel):
    """A response from the applicant to an office action."""

    response_id: str = Field(..., description="Sequential identifier, e.g. 'RESP-01'")
    responding_to_oa: str = Field(
        ..., description="OA ID this responds to"
    )
    response_type: str = Field(
        ...,
        description="One of: 'amendment', 'argument', 'amendment_and_argument', 'election', 'abandonment'",
    )
    amendments: Dict[str, str] = Field(
        default_factory=dict,
        description="Maps claim_id → amended text",
    )
    arguments: str = Field(
        default="", max_length=2000, description="Applicant's legal arguments"
    )
    contains_new_matter: bool = Field(
        default=False,
        description="Hidden. True if amendments add elements not in original specification",
    )
    election_group: Optional[str] = Field(
        default=None,
        description="Which invention group applicant elected (if restriction required)",
    )


class ExaminationState(BaseModel):
    """Tracks overall examination progress and hidden counters."""

    phase: str = Field(
        default="pre_examination",
        description="Current procedural stage: 'pre_examination', 'examination', 'final'",
    )
    restriction_required: bool = Field(
        default=False,
        description="True if claims span ≥2 independent invention categories",
    )
    restriction_issued: bool = Field(
        default=False, description="True once restriction requirement is sent"
    )
    election_received: bool = Field(
        default=False, description="True once applicant elects a group"
    )
    applicant_patience: int = Field(
        default=10, ge=0, le=12, description="Hidden. Applicant patience budget"
    )
    analogous_art_violations: int = Field(
        default=0, ge=0, le=5, description="Hidden. Count of non-analogous art combinations"
    )
    prosecution_history_estoppel: Dict[str, List[str]] = Field(
        default_factory=dict,
        description="Hidden. Tracks arguments that narrowed claim scope",
    )
    total_search_queries: int = Field(
        default=0, ge=0, le=50, description="Count of search_prior_art calls"
    )
    total_oa_count: int = Field(
        default=0, ge=0, description="Count of office actions issued"
    )
    claims_allowed_final: List[str] = Field(
        default_factory=list, description="Claims allowed at final disposition"
    )
    win_condition_met: bool = Field(
        default=False,
        description="True when: claims allowed, patient > 0, no improper rejections",
    )
    loss_condition_met: bool = Field(
        default=False,
        description="True when: patient=0, or 200 calls exhausted, or all claims canceled",
    )


class PatentApplication(BaseModel):
    """The application under examination."""

    application_number: str = Field(
        default="APP-10001",
        pattern=r"^APP-\d{5}$",
        description="Unique application identifier",
    )
    title: str = Field(
        default="Recombinant IL-2 Fusion Protein for Cancer Therapy",
        max_length=200,
        description="Invention title",
    )
    filing_date: str = Field(
        default="2024-01-15",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Filing date in YYYY-MM-DD format",
    )
    status: str = Field(
        default="filed",
        description="One of: filed, under_examination, allowed, abandoned",
    )
    specification_text: str = Field(
        default=(
            "BACKGROUND: Interleukin-2 (IL-2) is a cytokine that stimulates T-cell proliferation "
            "and has been used in cancer immunotherapy. However, native IL-2 has a short half-life "
            "and stimulates regulatory T-cells via CD25 binding, limiting its efficacy.\n\n"
            "SUMMARY: The invention provides a recombinant fusion protein comprising an IL-2 variant "
            "fused to a tumor-targeting antibody fragment. The IL-2 variant has mutations that reduce "
            "its binding affinity to CD25, thereby reducing regulatory T-cell stimulation while "
            "maintaining effector T-cell activation. The fusion protein may be expressed in E. coli "
            "using a periplasmic secretion signal and purified by protein A and size-exclusion "
            "chromatography.\n\n"
            "DETAILED DESCRIPTION: The IL-2 variant comprises amino acid substitutions at positions "
            "35, 38, and 42 relative to wild-type IL-2, resulting in at least 50% reduced CD25 "
            "binding affinity. The tumor-targeting antibody fragment is selected from scFv, Fab, "
            "or F(ab')2 fragments specific for tumor-associated antigens including HER2, EGFR, "
            "or PD-L1. A polynucleotide encoding the fusion protein is operably linked to a "
            "T7 promoter and a pelB secretion signal for expression in E. coli BL21(DE3). "
            "The fusion protein is purified from the periplasmic fraction using protein A "
            "affinity chromatography followed by size-exclusion chromatography.\n\n"
            "WORKING EXAMPLES: Example 1 demonstrates expression and purification of the "
            "IL-2-scFv fusion protein in E. coli with a yield of 25 mg/L. Example 2 shows "
            "the fusion protein binds to HER2-positive SK-BR-3 cells with an EC50 of 2 nM "
            "and stimulates CD8+ T-cell proliferation in vitro. Example 3 demonstrates "
            "efficacy in a murine B16-F10 melanoma model showing 60% tumor growth inhibition "
            "compared to control. Example 4 presents pharmacokinetic data in cynomolgus "
            "monkeys showing a 12-hour serum half-life after intravenous administration."
        ),
        description="Full specification describing the invention",
    )
    field_of_invention: str = Field(
        default="biotechnology",
        description="Hidden. Determines which CPC classes yield relevant prior art",
    )
    correct_cpc_class: str = Field(
        default="C12N15/00",
        description="Hidden. The CPC classification that yields relevant prior art",
    )
    is_active: bool = Field(
        default=True,
        description="Whether the application is still active/not abandoned",
    )


class PatientExaminerState(BaseModel):
    """Top-level model holding the complete patent examination state."""

    application: PatentApplication = Field(
        default_factory=PatentApplication,
        description="The patent application under examination",
    )
    claims: Dict[str, Claim] = Field(
        default_factory=dict,
        description="Claims keyed by claim_id",
    )
    prior_art_references: Dict[str, PriorArtReference] = Field(
        default_factory=dict,
        description="Prior art references keyed by ref_id",
    )
    office_actions: List[OfficeAction] = Field(
        default_factory=list,
        description="Office actions issued in chronological order",
    )
    applicant_responses: List[ApplicantResponse] = Field(
        default_factory=list,
        description="Applicant responses received",
    )
    examination_state: ExaminationState = Field(
        default_factory=ExaminationState,
        description="Examination progress and hidden counters",
    )
    day_counter: int = Field(
        default=1, ge=1, le=200, description="Simulation day counter"
    )
    call_counter: int = Field(
        default=0, ge=0, le=200, description="Cumulative tool call counter"
    )
    current_oa_number: int = Field(
        default=0, ge=0, description="Sequential office action counter"
    )
    current_response_number: int = Field(
        default=0, ge=0, description="Sequential response counter"
    )
    last_oa_id: Optional[str] = Field(
        default=None, description="ID of the most recent office action awaiting response"
    )
    last_oa_type: Optional[str] = Field(
        default=None,
        description="Type of the most recent office action awaiting response",
    )
    application_assigned: bool = Field(
        default=False,
        description="Whether an application has been assigned",
    )

    @field_validator("day_counter")
    @classmethod
    def day_counter_max(cls, v: int) -> int:
        if v > 200:
            raise ValueError("Day counter cannot exceed 200")
        return v


# ---------------------------------------------------------------------------
# Reference Data — Prior Art Pool
# ---------------------------------------------------------------------------

_PRIOR_ART_DATA: List[dict] = [
    {
        "ref_id": "REF-001",
        "title": "Recombinant IL-2 Variants for Enhanced T-Cell Activation",
        "authors": "Smith JA et al.",
        "publication_date": "2022-03-15",
        "abstract": "Disclosed are recombinant IL-2 variants with modified receptor binding profiles "
        "for enhanced T-cell activation in cancer immunotherapy. The variants show reduced "
        "regulatory T-cell stimulation while maintaining effector T-cell proliferation.",
        "cpc_classification": "C12N15/00",
        "field_of_endeavor": "biotechnology",
        "relevance_to_claim": {"CLM-01": 9, "CLM-02": 9, "CLM-03": 9},
        "full_text": "The present invention provides recombinant IL-2 variants having amino acid "
        "substitutions that reduce binding to the high-affinity IL-2 receptor (CD25) while "
        "retaining binding to the intermediate-affinity receptor (CD122/CD132). Variants "
        "include substitutions at positions 35, 38, 42, and 45. These variants stimulate "
        "CD8+ T-cell and NK-cell proliferation with reduced Treg activation. The variants "
        "may be fused to targeting moieties including antibody fragments for tumor-specific "
        "delivery. Expression in E. coli yields properly folded protein.",
        "is_prior_art": True,
    },
    {
        "ref_id": "REF-002",
        "title": "Expression Vectors for Secreted Fusion Proteins in E. coli",
        "authors": "Chen L, Patel R.",
        "publication_date": "2021-07-20",
        "abstract": "Described are expression vectors incorporating pelB and ompA secretion "
        "signals for periplasmic expression of recombinant fusion proteins in E. coli. "
        "Includes T7 promoter systems for high-yield production.",
        "cpc_classification": "C12N15/00",
        "field_of_endeavor": "biotechnology",
        "relevance_to_claim": {"CLM-04": 8, "CLM-05": 8},
        "full_text": "Expression vectors for periplasmic secretion of fusion proteins in "
        "E. coli are provided. The vectors comprise a T7 promoter, a pelB secretion signal, "
        "a multiple cloning site, and a hexahistidine tag. Protein yields of 20-50 mg/L "
        "are achieved after IPTG induction. The system is suitable for production of "
        "therapeutic proteins including antibody fragments and cytokine fusions.",
        "is_prior_art": True,
    },
    {
        "ref_id": "REF-003",
        "title": "Affinity Purification of Recombinant Cytokine Fusions",
        "authors": "Wang Y, Johnson K.",
        "publication_date": "2022-01-10",
        "abstract": "Methods for affinity purification of recombinant cytokine fusion proteins "
        "using protein A chromatography, including optimized buffer conditions for high "
        "recovery and purity exceeding 95%.",
        "cpc_classification": "C12N15/00",
        "field_of_endeavor": "biotechnology",
        "relevance_to_claim": {"CLM-05": 7},
        "full_text": "Affinity purification methods for recombinant cytokine-antibody fusion "
        "proteins are disclosed. Protein A chromatography captures fusion proteins via "
        "the Fc or antibody fragment domain. Elution at low pH yields high-purity product. "
        "A subsequent size-exclusion polishing step removes aggregates. Overall recovery "
        "exceeds 70% with purity above 95%.",
        "is_prior_art": True,
    },
    {
        "ref_id": "REF-004",
        "title": "Methods for PEGylation of Therapeutic Proteins",
        "authors": "Brown AD, Miller S.",
        "publication_date": "2021-11-05",
        "abstract": "Site-specific PEGylation methods for therapeutic proteins using maleimide "
        "chemistry targeting cysteine residues, extending serum half-life while maintaining "
        "biological activity.",
        "cpc_classification": "C12N15/00",
        "field_of_endeavor": "biotechnology",
        "relevance_to_claim": {"CLM-03": 6},
        "full_text": "Site-specific PEGylation of therapeutic proteins is achieved by "
        "introducing cysteine residues at defined positions and reacting with maleimide-PEG "
        "reagents. PEG sizes from 5-40 kDa are described. PEGylated proteins show 3-5 fold "
        "extended half-life in vivo while retaining target binding affinity.",
        "is_prior_art": True,
    },
    {
        "ref_id": "REF-005",
        "title": "Engineered Cytokine Receptors for Cancer Immunotherapy",
        "authors": "Garcia ML et al.",
        "publication_date": "2023-02-28",
        "abstract": "Engineered cytokine-antibody fusion proteins for targeted cancer "
        "immunotherapy, demonstrating efficacy in murine tumor models and reduced "
        "systemic toxicity compared to native cytokines.",
        "cpc_classification": "C12N15/00",
        "field_of_endeavor": "biotechnology",
        "relevance_to_claim": {"CLM-06": 8, "CLM-07": 8, "CLM-08": 8},
        "full_text": "Engineered fusion proteins comprising cytokines (IL-2, IL-12, IL-15) "
        "and tumor-targeting antibodies are described. The fusion proteins show selective "
        "accumulation in tumor tissue and potent anti-tumor activity in murine melanoma "
        "and carcinoma models. Reduced systemic cytokine levels result in lower toxicity "
        "compared to free cytokine administration. The proteins are administered "
        "intravenously at doses ranging from 0.05-5 mg/kg.",
        "is_prior_art": True,
    },
    {
        "ref_id": "REF-006",
        "title": "Stable Formulations of Interleukin-2 for Subcutaneous Administration",
        "authors": "Kim HK, Davis R.",
        "publication_date": "2022-06-15",
        "abstract": "Pharmaceutical formulations of IL-2 for subcutaneous administration "
        "with improved stability and bioavailability, including buffer systems and "
        "excipients for long-term storage.",
        "cpc_classification": "A61K38/00",
        "field_of_endeavor": "pharmaceutical",
        "relevance_to_claim": {"CLM-06": 7, "CLM-08": 7},
        "full_text": "Stable pharmaceutical formulations of IL-2 for subcutaneous "
        "administration are provided. Formulations include histidine buffer pH 6.0, "
        "sucrose as a stabilizer, and polysorbate 80 as a surfactant. The formulations "
        "maintain stability for at least 24 months at 2-8°C. Pharmacokinetic studies "
        "show sustained absorption with a Tmax of 4-8 hours.",
        "is_prior_art": True,
    },
    {
        "ref_id": "REF-007",
        "title": "Dose-Escalation Regimens for Immunocytokine Therapy",
        "authors": "Patel SJ, Thompson L.",
        "publication_date": "2021-09-01",
        "abstract": "Dose-escalation and dosing regimens for immunocytokine therapy in "
        "oncology, including maximum tolerated dose determination and efficacy "
        "correlations in Phase I clinical trials.",
        "cpc_classification": "A61K38/00",
        "field_of_endeavor": "pharmaceutical",
        "relevance_to_claim": {"CLM-07": 6, "CLM-08": 6},
        "full_text": "Phase I clinical trial results for immunocytokine therapy in "
        "patients with advanced solid tumors. Dose-escalation from 0.01 to 10 mg/kg "
        "identified the MTD at 3 mg/kg. Dose-limiting toxicities included hypotension "
        "and transaminitis. Objective responses were observed in melanoma patients "
        "at doses above 1 mg/kg.",
        "is_prior_art": True,
    },
    {
        "ref_id": "REF-008",
        "title": "Liposomal Delivery of Protein Therapeutics",
        "authors": "Zhang W et al.",
        "publication_date": "2023-01-20",
        "abstract": "Liposomal encapsulation methods for protein therapeutics providing "
        "controlled release and improved pharmacokinetics, including formulations for "
        "intravenous administration.",
        "cpc_classification": "A61K38/00",
        "field_of_endeavor": "pharmaceutical",
        "relevance_to_claim": {"CLM-08": 4},
        "full_text": "Liposomal delivery systems for therapeutic proteins are described. "
        "Proteins are encapsulated in PEGylated liposomes (80-120 nm diameter) with "
        "high encapsulation efficiency. In vivo studies show extended circulation "
        "time and altered biodistribution. The platform is applicable to cytokine "
        "therapeutics for cancer treatment.",
        "is_prior_art": True,
    },
    {
        "ref_id": "REF-009",
        "title": "Solid-Phase Synthesis of Peptide Hormones",
        "authors": "Anderson PR, Lee SH.",
        "publication_date": "2020-12-10",
        "abstract": "Solid-phase peptide synthesis methods for production of peptide "
        "hormones and small proteins, including Fmoc chemistry and purification strategies.",
        "cpc_classification": "C07K14/00",
        "field_of_endeavor": "chemical",
        "relevance_to_claim": {"CLM-04": 3},
        "full_text": "Solid-phase peptide synthesis methods using Fmoc chemistry for "
        "production of peptide hormones up to 50 amino acids in length. Methods include "
        "resin selection, coupling conditions, deprotection, and cleavage. Purification "
        "by preparative HPLC yields products with >98% purity.",
        "is_prior_art": True,
    },
    {
        "ref_id": "REF-010",
        "title": "Structure-Activity Relationships of Antimicrobial Peptides",
        "authors": "Nguyen TP, Cooper M.",
        "publication_date": "2021-04-15",
        "abstract": "Structure-activity relationship studies of antimicrobial peptides "
        "examining the impact of amino acid substitutions on helical content and "
        "membrane permeabilization activity.",
        "cpc_classification": "C07K14/00",
        "field_of_endeavor": "chemical",
        "relevance_to_claim": {"CLM-01": 2},
        "full_text": "Systematic SAR study of antimicrobial peptides examining how "
        "amino acid substitutions affect secondary structure and biological activity. "
        "CD spectroscopy shows that helix-forming residues promote membrane disruption. "
        "The findings have implications for design of membrane-active peptides but are "
        "not directly applicable to cytokine receptor binding.",
        "is_prior_art": True,
    },
    {
        "ref_id": "REF-011",
        "title": "Microfluidic Devices for High-Throughput Drug Screening",
        "authors": "Liu X, Fernandez G.",
        "publication_date": "2022-08-01",
        "abstract": "Microfluidic platforms for high-throughput drug screening and "
        "cell-based assays, enabling low-volume compound testing with integrated "
        "sensor readouts.",
        "cpc_classification": "A61B5/00",
        "field_of_endeavor": "medical_device",
        "relevance_to_claim": {},
        "full_text": "Microfluidic devices incorporating cell culture chambers, "
        "gradient generators, and optical detection for drug screening applications. "
        "Devices are fabricated from PDMS using soft lithography. No disclosure of "
        "protein therapeutics, cytokines, or fusion proteins.",
        "is_prior_art": True,
    },
    {
        "ref_id": "REF-012",
        "title": "Wearable Sensor Arrays for Continuous Glucose Monitoring",
        "authors": "Roberts KL et al.",
        "publication_date": "2023-03-01",
        "abstract": "Wearable electrochemical sensor arrays for continuous glucose "
        "monitoring in diabetes management, with wireless data transmission and "
        "machine learning-based calibration.",
        "cpc_classification": "A61B5/00",
        "field_of_endeavor": "medical_device",
        "relevance_to_claim": {},
        "full_text": "Wearable continuous glucose monitors with microneedle-based "
        "sensors and Bluetooth data transmission. Sensors detect glucose via "
        "enzyme-coupled amperometric detection. No relation to protein therapeutics "
        "or cancer immunotherapy.",
        "is_prior_art": True,
    },
    {
        "ref_id": "REF-013",
        "title": "Herbicide-Resistant Crop Varieties via Genome Editing",
        "authors": "Park JH, Singh A.",
        "publication_date": "2022-05-15",
        "abstract": "Development of herbicide-resistant crop varieties using CRISPR-based "
        "genome editing to introduce point mutations in target genes conferring "
        "herbicide tolerance.",
        "cpc_classification": "C12N15/00",
        "field_of_endeavor": "agriculture",
        "relevance_to_claim": {"CLM-01": 1},
        "full_text": "CRISPR-Cas9 genome editing of crop plants to introduce herbicide "
        "resistance mutations. The methods are specific to plant biotechnology and "
        "agricultural applications. No disclosure of therapeutic proteins or "
        "mammalian cell targeting.",
        "is_prior_art": True,
    },
    {
        "ref_id": "REF-014",
        "title": "Soil Microbiome Engineering for Nitrogen Fixation",
        "authors": "Martinez R et al.",
        "publication_date": "2021-12-20",
        "abstract": "Engineering soil microbiomes to enhance biological nitrogen "
        "fixation in agricultural systems using synthetic biology approaches.",
        "cpc_classification": "C12N15/00",
        "field_of_endeavor": "agriculture",
        "relevance_to_claim": {},
        "full_text": "Methods for engineering soil bacterial communities to enhance "
        "nitrogen fixation. Includes design of synthetic gene circuits for "
        "regulation of nitrogenase expression. No disclosure of mammalian "
        "therapeutics or cancer treatment.",
        "is_prior_art": True,
    },
    {
        "ref_id": "REF-015",
        "title": "Blockchain-Based Supply Chain Tracking for Pharmaceuticals",
        "authors": "Chen XY, Williams B.",
        "publication_date": "2023-05-01",
        "abstract": "Blockchain-based tracking systems for pharmaceutical supply "
        "chains providing end-to-end traceability and tamper-evident record keeping.",
        "cpc_classification": "G06Q50/00",
        "field_of_endeavor": "software",
        "relevance_to_claim": {},
        "full_text": "Blockchain-based supply chain management system for tracking "
        "pharmaceutical products from manufacturing to patient. Uses distributed "
        "ledger technology with smart contracts for automated verification. No "
        "disclosure of therapeutic proteins or biological compositions.",
        "is_prior_art": True,
    },
    {
        "ref_id": "REF-016",
        "title": "Predictive Maintenance Algorithms for Centrifuge Equipment",
        "authors": "Taylor M, Kim JS.",
        "publication_date": "2022-10-01",
        "abstract": "Machine learning algorithms for predictive maintenance of "
        "industrial centrifuge equipment, using vibration analysis and operational "
        "data to predict equipment failure.",
        "cpc_classification": "G05B23/00",
        "field_of_endeavor": "mechanical",
        "relevance_to_claim": {},
        "full_text": "Predictive maintenance system for industrial centrifuges using "
        "sensor data and machine learning models to predict bearing failure and "
        "imbalance conditions. No relation to protein therapeutics or biotechnology.",
        "is_prior_art": True,
    },
]

# ---------------------------------------------------------------------------
# Initial claim data
# ---------------------------------------------------------------------------

_INITIAL_CLAIMS: List[dict] = [
    {
        "claim_id": "CLM-01",
        "number": 1,
        "type": "independent",
        "parent_claim_id": None,
        "category": "composition",
        "text": "A recombinant fusion protein comprising an IL-2 variant and a tumor-targeting antibody fragment.",
        "originally_filed_text": "A recombinant fusion protein comprising an IL-2 variant and a tumor-targeting antibody fragment.",
    },
    {
        "claim_id": "CLM-02",
        "number": 2,
        "type": "dependent",
        "parent_claim_id": "CLM-01",
        "category": "composition",
        "text": "The fusion protein of claim 1, wherein the IL-2 variant has reduced CD25 binding affinity.",
        "originally_filed_text": "The fusion protein of claim 1, wherein the IL-2 variant has reduced CD25 binding affinity.",
    },
    {
        "claim_id": "CLM-03",
        "number": 3,
        "type": "dependent",
        "parent_claim_id": "CLM-01",
        "category": "composition",
        "text": "The fusion protein of claim 1, further comprising a polyethylene glycol moiety conjugated to the antibody fragment.",
        "originally_filed_text": "The fusion protein of claim 1, further comprising a polyethylene glycol moiety conjugated to the antibody fragment.",
    },
    {
        "claim_id": "CLM-04",
        "number": 4,
        "type": "independent",
        "parent_claim_id": None,
        "category": "method_of_making",
        "text": "A method of producing the fusion protein of claim 1, comprising expressing a polynucleotide encoding said fusion protein in a bacterial host cell.",
        "originally_filed_text": "A method of producing the fusion protein of claim 1, comprising expressing a polynucleotide encoding said fusion protein in a bacterial host cell.",
    },
    {
        "claim_id": "CLM-05",
        "number": 5,
        "type": "dependent",
        "parent_claim_id": "CLM-04",
        "category": "method_of_making",
        "text": "The method of claim 4, further comprising purifying the fusion protein by affinity chromatography.",
        "originally_filed_text": "The method of claim 4, further comprising purifying the fusion protein by affinity chromatography.",
    },
    {
        "claim_id": "CLM-06",
        "number": 6,
        "type": "independent",
        "parent_claim_id": None,
        "category": "method_of_using",
        "text": "A method of treating cancer in a subject, comprising administering the fusion protein of claim 1.",
        "originally_filed_text": "A method of treating cancer in a subject, comprising administering the fusion protein of claim 1.",
    },
    {
        "claim_id": "CLM-07",
        "number": 7,
        "type": "dependent",
        "parent_claim_id": "CLM-06",
        "category": "method_of_using",
        "text": "The method of claim 6, wherein the cancer is melanoma.",
        "originally_filed_text": "The method of claim 6, wherein the cancer is melanoma.",
    },
    {
        "claim_id": "CLM-08",
        "number": 8,
        "type": "dependent",
        "parent_claim_id": "CLM-06",
        "category": "method_of_using",
        "text": "The method of claim 6, wherein the fusion protein is administered intravenously at a dose of 0.1-10 mg/kg.",
        "originally_filed_text": "The method of claim 6, wherein the fusion protein is administered intravenously at a dose of 0.1-10 mg/kg.",
    },
]

# ---------------------------------------------------------------------------
# Specification-based amendment data (for applicant response generation)
# Each key is a claim_id; each value is a list of (amended_text, is_new_matter)
# ---------------------------------------------------------------------------

_AMENDMENT_OPTIONS: Dict[str, List[tuple]] = {
    "CLM-01": [
        (
            "A recombinant fusion protein comprising an IL-2 variant having amino acid substitutions at positions 35, 38, and 42 relative to wild-type IL-2 that reduce CD25 binding affinity by at least 50%, and a tumor-targeting antibody fragment selected from the group consisting of scFv, Fab, and F(ab')2.",
            False,
        ),
        (
            "A recombinant fusion protein comprising an IL-2 variant and a tumor-targeting antibody fragment, wherein the fusion protein is expressed in E. coli with a periplasmic secretion signal.",
            False,
        ),
        (
            "A recombinant fusion protein comprising an IL-2 variant and a tumor-targeting antibody fragment, wherein the fusion protein is administered in a phosphate-buffered saline formulation at pH 7.4.",
            True,
        ),
    ],
    "CLM-02": [
        (
            "The fusion protein of claim 1, wherein the IL-2 variant has at least 50% reduced CD25 binding affinity compared to wild-type IL-2 as measured by surface plasmon resonance.",
            False,
        ),
    ],
    "CLM-03": [
        (
            "The fusion protein of claim 1, further comprising a polyethylene glycol moiety of 5-40 kDa conjugated to the antibody fragment via a maleimide linkage.",
            False,
        ),
    ],
    "CLM-04": [
        (
            "A method of producing the fusion protein of claim 1, comprising expressing a polynucleotide encoding said fusion protein operably linked to a T7 promoter and a pelB secretion signal in E. coli BL21(DE3).",
            False,
        ),
        (
            "A method of producing the fusion protein of claim 1, comprising expressing a polynucleotide encoding said fusion protein in a bacterial host cell and purifying by protein A chromatography.",
            False,
        ),
    ],
    "CLM-05": [
        (
            "The method of claim 4, further comprising purifying the fusion protein by protein A affinity chromatography followed by size-exclusion chromatography.",
            False,
        ),
    ],
    "CLM-06": [
        (
            "A method of treating cancer in a subject, comprising administering the fusion protein of claim 1, wherein the fusion protein binds to a tumor-associated antigen selected from the group consisting of HER2, EGFR, and PD-L1.",
            False,
        ),
        (
            "A method of treating melanoma in a subject, comprising intravenously administering 0.1-10 mg/kg of the fusion protein of claim 1.",
            False,
        ),
    ],
    "CLM-07": [
        (
            "The method of claim 6, wherein the cancer is melanoma and the method results in at least 50% tumor growth inhibition.",
            False,
        ),
    ],
    "CLM-08": [
        (
            "The method of claim 6, wherein the fusion protein is administered intravenously at a dose of 0.1-10 mg/kg once weekly.",
            False,
        ),
        (
            "The method of claim 6, wherein the fusion protein is administered intravenously at a dose of 1 mg/kg in a histidine buffer formulation.",
            True,
        ),
    ],
}

# Argument templates for applicant responses
_ARGUMENT_TEMPLATES: Dict[str, str] = {
    "102_irrelevant": (
        "The rejection under 35 U.S.C. §102 is improper because the cited reference does not "
        "disclose all limitations of the claimed invention. Specifically, the reference fails to "
        "teach or suggest [key element], which is an essential feature of the claimed invention. "
        "The examiner is respectfully requested to withdraw the rejection."
    ),
    "103_non_analogous": (
        "The combination of references cited in the 35 U.S.C. §103 rejection is improper because "
        "the references are from non-analogous arts. A person of ordinary skill in the art would "
        "not have reason to combine teachings from [field A] with teachings from [field B] to "
        "arrive at the claimed invention. There is no motivation to combine these disparate references."
    ),
    "103_general": (
        "The 35 U.S.C. §103 obviousness rejection is traversed. The cited references, even when "
        "combined, do not teach or suggest all elements of the claimed invention. Furthermore, "
        "there is no reasonable expectation of success in combining the references to achieve "
        "the claimed invention. The invention exhibits unexpected properties, including "
        "superior tumor growth inhibition and reduced regulatory T-cell activation."
    ),
    "101": (
        "The 35 U.S.C. §101 eligibility rejection is traversed. The claimed invention is "
        "directed to a composition of matter and methods of treatment, which are statutory "
        "categories of invention. The claims are not directed to a natural phenomenon or "
        "abstract idea, and they include additional elements that amount to significantly "
        "more than any judicial exception."
    ),
    "112": (
        "The 35 U.S.C. §112 rejection is traversed. The written description provides adequate "
        "support for the claimed invention, as demonstrated by the working examples and detailed "
        "description. A person of ordinary skill would understand the scope of the invention "
        "based on the disclosure provided. The applicant respectfully submits that the claim "
        "language is sufficiently definite and enabled."
    ),
    "general_amendment": (
        "The applicant has amended the claims to further clarify the scope of the invention "
        "and to distinctly point out the subject matter regarded as the invention. The amendments "
        "are supported by the original specification. In view of the amendments and arguments, "
        "reconsideration and withdrawal of the rejection is respectfully requested."
    ),
}

# Specification snippets for checking new matter support
_SPECIFICATION_SNIPPETS = [
    "IL-2 variant comprises amino acid substitutions at positions 35, 38, and 42",
    "reduced CD25 binding affinity",
    "tumor-targeting antibody fragment is selected from scFv, Fab, or F(ab')2",
    "T7 promoter and a pelB secretion signal",
    "E. coli BL21(DE3)",
    "protein A affinity chromatography followed by size-exclusion chromatography",
    "HER2-positive SK-BR-3 cells",
    "murine B16-F10 melanoma model",
    "12-hour serum half-life after intravenous administration",
    "recombinant fusion protein comprising an IL-2 variant",
    "stimulates CD8+ T-cell proliferation",
    "60% tumor growth inhibition",
]

# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------


class ThePatentExaminer:
    """USPTO patent examination simulation environment."""

    # ---- Class-level constants ------------------------------------------------
    CPC_PATTERN = re.compile(r"^[A-Z]\d{2}[A-Z]\d+/\d+$")

    # Fields of endeavor for analogous-art checking
    ANALOGOUS_ART_GROUPS = {
        "biotechnology": {"biotechnology", "pharmaceutical", "chemical"},
        "pharmaceutical": {"pharmaceutical", "biotechnology", "chemical"},
        "chemical": {"chemical", "biotechnology", "pharmaceutical"},
        "medical_device": {"medical_device"},
        "mechanical": {"mechanical"},
        "software": {"software"},
        "materials": {"materials"},
        "agriculture": {"agriculture"},
    }

    def __init__(self, config: dict) -> None:
        """Initialize the environment; ALL state lives in self.config."""
        # Build initial claims and prior art always
        claims_data = {}
        for c in _INITIAL_CLAIMS:
            claims_data[c["claim_id"]] = Claim(**c)

        prior_art_data = {}
        for p in _PRIOR_ART_DATA:
            prior_art_data[p["ref_id"]] = PriorArtReference(**p)

        # Merge config with defaults
        merged = dict(config)

        # If config has no 'claims' key, use defaults
        if "claims" not in merged:
            merged["claims"] = {}
            for cid, clm in claims_data.items():
                merged["claims"][cid] = clm.model_dump()

        if "prior_art_references" not in merged:
            merged["prior_art_references"] = {}
            for rid, ref in prior_art_data.items():
                merged["prior_art_references"][rid] = ref.model_dump()

        self.config = PatientExaminerState(**merged)

        # If already assigned, populate claims/prior art from config
        if self.config.application_assigned:
            # Restore claim and prior art objects from dicts
            claims = {}
            for cid, cdict in merged.get("claims", {}).items():
                if isinstance(cdict, dict):
                    claims[cid] = Claim(**cdict)
                else:
                    claims[cid] = cdict
            self.config.claims = claims

            prior_art = {}
            for rid, pdict in merged.get("prior_art_references", {}).items():
                if isinstance(pdict, dict):
                    prior_art[rid] = PriorArtReference(**pdict)
                else:
                    prior_art[rid] = pdict
            self.config.prior_art_references = prior_art
        else:
            # Populate default claims and prior art
            self.config.claims = claims_data
            self.config.prior_art_references = prior_art_data

    # ------------------------------------------------------------------
    #   Internal helpers
    # ------------------------------------------------------------------

    def _check_abandoned(self) -> Optional[str]:
        """Return error message if application is abandoned, else None."""
        if self.config.examination_state.loss_condition_met:
            return "The application has been abandoned."
        if self.config.examination_state.applicant_patience <= 0:
            self.config.examination_state.loss_condition_met = True
            self.config.application.status = "abandoned"
            self.config.application.is_active = False
            return "The application has been abandoned."
        return None

    def _check_assigned(self) -> Optional[str]:
        """Return error message if no application assigned, else None."""
        if not self.config.application_assigned:
            return "No application assigned. Call assign_application first."
        return None

    def _increment_calls(self) -> bool:
        """Increment call counter; return True if still under 200, else False."""
        self.config.call_counter += 1
        if self.config.call_counter >= 200:
            self.config.examination_state.loss_condition_met = True
            self.config.application.status = "abandoned"
            self.config.application.is_active = False
            return False
        return True

    def _get_claim_by_number(self, number: int) -> Optional[Claim]:
        """Find a claim by its claim number."""
        for c in self.config.claims.values():
            if c.number == number:
                return c
        return None

    def _get_claim_id_by_number(self, number: int) -> Optional[str]:
        """Get claim_id for a claim number."""
        c = self._get_claim_by_number(number)
        return c.claim_id if c else None

    def _get_dependent_claim_ids(self, claim_id: str) -> List[str]:
        """Get all claim_ids that directly depend on the given claim_id."""
        return [cid for cid, c in self.config.claims.items()
                if c.parent_claim_id == claim_id]

    def _get_all_descendant_claim_ids(self, claim_id: str) -> List[str]:
        """Get all claim_ids that depend on the given claim_id (direct or indirect)."""
        result = []
        direct = self._get_dependent_claim_ids(claim_id)
        result.extend(direct)
        for d in direct:
            result.extend(self._get_all_descendant_claim_ids(d))
        return result

    def _get_elected_claim_numbers(self) -> List[int]:
        """Get claim numbers of elected claims."""
        return [c.number for c in self.config.claims.values() if c.is_elected]

    def _get_pending_claim_numbers(self) -> List[int]:
        """Get claim numbers of claims with pending status."""
        return [c.number for c in self.config.claims.values()
                if c.status == "pending"]

    def _deduct_patience(self, cost: int) -> None:
        """Deduct from applicant patience."""
        self.config.examination_state.applicant_patience = max(
            0,
            self.config.examination_state.applicant_patience - cost,
        )
        if self.config.examination_state.applicant_patience <= 0:
            self.config.examination_state.loss_condition_met = True
            self.config.application.status = "abandoned"
            self.config.application.is_active = False

    def _patience_label(self) -> str:
        """Return qualitative patience label (never numeric)."""
        p = self.config.examination_state.applicant_patience
        if p >= 8:
            return "patient"
        elif p >= 5:
            return "cooperative"
        elif p >= 2:
            return "impatient"
        elif p == 1:
            return "critical"
        else:
            return "abandoned"

    def _get_claim_numbers_by_category(self, category: str) -> List[int]:
        """Get claim numbers for a specific category."""
        return sorted([c.number for c in self.config.claims.values()
                       if c.category == category])

    def _has_multiple_independent_categories(self) -> bool:
        """Check if claims span ≥2 independent invention categories."""
        independent_categories = set()
        for c in self.config.claims.values():
            if c.type == "independent" and c.status not in ("canceled", "withdrawn"):
                independent_categories.add(c.category)
        return len(independent_categories) >= 2

    def _create_oa(self, oa_type: str, rejected_ids: List[str],
                   allowed_ids: List[str], summary: str) -> OfficeAction:
        """Create and store a new OfficeAction.

        Validates all preconditions before committing any state mutations.
        """
        # Increment counters FIRST (safe operations)
        self.config.current_oa_number += 1
        self.config.examination_state.total_oa_count += 1
        oa_id = f"OA-{self.config.current_oa_number:02d}"
        # Build the OA object
        oa = OfficeAction(
            oa_id=oa_id,
            oa_type=oa_type,
            issue_day=self.config.day_counter,
            issued_claims_rejected=rejected_ids,
            issued_claims_allowed=allowed_ids,
            oa_summary=summary,
        )
        # Commit state changes
        self.config.office_actions.append(oa)
        self.config.last_oa_id = oa_id
        self.config.last_oa_type = oa_type
        self.config.day_counter += 1
        return oa

    def _check_reference_relevance(self, ref_id: str, claim_ids: List[str]) -> Dict[str, bool]:
        """Check if a reference is relevant to given claims (relevance >= 7)."""
        ref = self.config.prior_art_references.get(ref_id)
        if not ref:
            return {cid: False for cid in claim_ids}
        result = {}
        for cid in claim_ids:
            score = ref.relevance_to_claim.get(cid, 0)
            result[cid] = score >= 7
        return result

    def _check_analogous_art(self, ref_ids: List[str]) -> tuple:
        """Check if all refs are from analogous art fields. Returns (is_analogous, fields_set)."""
        if len(ref_ids) <= 1:
            return True, set()

        fields = set()
        for rid in ref_ids:
            ref = self.config.prior_art_references.get(rid)
            if ref:
                fields.add(ref.field_of_endeavor)

        if len(fields) <= 1:
            return True, fields

        # Check if any field is in the analogous group of another
        for f in fields:
            if f in self.ANALOGOUS_ART_GROUPS:
                group = self.ANALOGOUS_ART_GROUPS[f]
                if fields.issubset(group):
                    return True, fields

        return False, fields

    def _is_new_matter(self, claim_id: str, amended_text: str) -> bool:
        """Check if amended text introduces new matter not supported by specification."""
        # First check if this amendment exactly matches an _AMENDMENT_OPTIONS entry
        # with is_new_matter=False — if so, it's clean per the reference data
        options = _AMENDMENT_OPTIONS.get(claim_id, [])
        for am_text, is_nm in options:
            if am_text == amended_text and not is_nm:
                return False
            if am_text == amended_text and is_nm:
                return True

        spec = self.config.application.specification_text.lower()
        original = self.config.claims[claim_id].originally_filed_text.lower()
        amended_lower = amended_text.lower()

        # Check for specific new matter indicators
        new_matter_indicators = [
            "phosphate-buffered saline",
            "pbs",
            "ph 7.4",
            "histidine buffer",
            "polysorbate",
            "once weekly",
            "subcutaneous",
        ]

        for indicator in new_matter_indicators:
            if indicator in amended_lower and indicator not in spec and indicator not in original:
                return True

        # Also check for specific specification-supported terms
        # If amendment uses terms not in spec or original claims, flag it
        words_added = set(amended_lower.split()) - set(original.lower().split())
        # Filter common words (including patent phraseology)
        common_words = {"a", "an", "the", "is", "of", "in", "to", "and", "or", "for",
                        "by", "with", "at", "from", "as", "on", "are", "be", "has",
                        "have", "been", "was", "were", "said", "wherein", "comprising",
                        "further", "that", "this", "which", "not", "no", "any", "all",
                        "each", "than", "then", "into", "over", "also", "its", "per",
                        "mg", "kg", "ml", "cells", "cell", "protein", "method", "claim",
                        "group", "consisting", "selected", "least", "more", "after",
                        "before", "between", "during", "without", "having", "does",
                        "their", "there", "these", "those", "some", "such", "other",
                        "about", "above", "below", "under", "upon", "while", "where",
                        "who", "whom", "why", "how", "when", "what", "both", "each",
                        "few", "many", "much", "several", "can", "may", "will", "must",
                        "should", "would", "could", "might", "shall", "than", "then",
                        "now", "here", "there", "thus", "hence", "hereby", "herein",
                        "thereof", "therein", "thereto", "thereby", "therefor"}
        significant_words = words_added - common_words

        # Check if significant new technical terms are in the specification
        unsupported = []
        for word in significant_words:
            if len(word) > 4 and word not in spec and word not in original:
                unsupported.append(word)

        # Only flag if there are multiple unsupported technical terms
        if len(unsupported) >= 5:
            # Check if they're genuinely technical terms not in spec
            spec_terms = set()
            for snippet in _SPECIFICATION_SNIPPETS:
                spec_terms.update(snippet.lower().split())
            technical_unsupported = [w for w in unsupported if w not in spec_terms
                                     and not w.isdigit()]
            if len(technical_unsupported) >= 3:
                return True

        return False

    def _generate_applicant_response(self) -> dict:
        """
        Generate the applicant's response to the most recent office action.
        Called by receive_applicant_response.
        """
        last_oa = self.config.office_actions[-1] if self.config.office_actions else None
        if not last_oa:
            return {"error": "No outstanding office action."}

        oa_type = last_oa.oa_type
        response_type = "argument"
        amendments = {}
        arguments = ""
        contains_new_matter = False
        election_group = None
        rejection_overcome = {}
        new_matter_flag = False
        new_matter_msg = ""
        dependency_impact = ""

        if oa_type == "restriction_requirement":
            # Applicant elects Group I (composition claims - broadest scope)
            response_type = "election"
            election_group = "Group I"
            arguments = "The applicant elects Group I (composition claims) for examination."
            return {
                "response_type": response_type,
                "amendments": amendments,
                "arguments": arguments,
                "election_group": election_group,
                "contains_new_matter": False,
                "evaluation": {
                    "new_matter_flag": False,
                    "new_matter_message": "",
                    "rejection_overcome": {},
                    "dependency_impact": "Election received. Non-elected claims withdrawn.",
                },
            }

        elif oa_type == "non_final_rejection":
            rejected_ids = last_oa.issued_claims_rejected
            has_amendments = False
            arg_parts = []

            # Build amendments for rejected claims
            for cid in rejected_ids:
                claim = self.config.claims.get(cid)
                if not claim or claim.status not in ("rejected", "pending"):
                    continue

                # Check what rejection basis was used
                basis = claim.rejection_basis
                refs = claim.rejection_references

                # Determine if the rejection used relevant references
                rejection_valid = True
                if basis in ("102", "103") and refs:
                    for rid in refs:
                        relevance = self._check_reference_relevance(rid, [cid])
                        if not relevance.get(cid, False):
                            rejection_valid = False
                            break

                # Check if 103 with non-analogous art
                if basis == "103" and len(refs) > 1:
                    is_analogous, fields = self._check_analogous_art(refs)
                    if not is_analogous:
                        rejection_valid = False
                        arg_parts.append(
                            f"The combination of references in the rejection of {claim.claim_id} "
                            "is improper as they are from non-analogous arts."
                        )

                if rejection_valid:
                    # Applicant amends with specification-supported text
                    options = _AMENDMENT_OPTIONS.get(cid, [])
                    if options:
                        # Pick the first non-new-matter option if available
                        chosen_amendment = None
                        for am_text, is_nm in options:
                            if not is_nm:
                                chosen_amendment = am_text
                                break
                        if chosen_amendment is None and options:
                            chosen_amendment = options[0][0]
                            contains_new_matter = options[0][1]

                        if chosen_amendment:
                            amendments[cid] = chosen_amendment
                            has_amendments = True
                            # Check if this amendment actually overcomes the rejection
                            # For a valid rejection with high-relevance refs, amendment needed
                            rejection_overcome[cid] = True
                            if contains_new_matter:
                                new_matter_flag = True
                                new_matter_msg += (
                                    f"NEW MATTER FLAG: The proposed amendment to {cid} introduces "
                                    f"new matter not supported by the original specification."
                                )
                else:
                    # Applicant argues, no amendment needed
                    rejection_overcome[cid] = False
                    if basis == "102":
                        arg_parts.append(
                            _ARGUMENT_TEMPLATES["102_irrelevant"].replace(
                                "[key element]",
                                "the claimed fusion protein structure",
                            )
                        )
                    elif basis == "103":
                        arg_parts.append(_ARGUMENT_TEMPLATES["103_general"])
                    else:
                        arg_parts.append(_ARGUMENT_TEMPLATES["general_amendment"])

            if has_amendments:
                if arg_parts:
                    response_type = "amendment_and_argument"
                else:
                    response_type = "amendment"
            else:
                response_type = "argument"

            arguments = " ".join(arg_parts) if arg_parts else _ARGUMENT_TEMPLATES["general_amendment"]

            # Dependency impact
            dep_claims = set()
            for cid in rejected_ids:
                deps = self._get_all_descendant_claim_ids(cid)
                dep_claims.update(deps)
            if dep_claims:
                dep_numbers = sorted(
                    [self.config.claims[d].number for d in dep_claims if d in self.config.claims]
                )
                dependency_impact = (
                    f"Claims {', '.join(str(n) for n in dep_numbers)} are dependent on "
                    f"rejected claims and their status is affected."
                )

            return {
                "response_type": response_type,
                "amendments": amendments,
                "arguments": arguments,
                "election_group": None,
                "contains_new_matter": contains_new_matter,
                "evaluation": {
                    "new_matter_flag": new_matter_flag,
                    "new_matter_message": new_matter_msg,
                    "rejection_overcome": rejection_overcome,
                    "dependency_impact": dependency_impact,
                },
            }

        elif oa_type == "notice_of_allowance":
            response_type = "argument"
            arguments = "The applicant thanks the examiner for the notice of allowance."

        return {
            "response_type": response_type,
            "amendments": amendments,
            "arguments": arguments,
            "election_group": None,
            "contains_new_matter": contains_new_matter,
            "evaluation": {
                "new_matter_flag": False,
                "new_matter_message": "",
                "rejection_overcome": rejection_overcome,
                "dependency_impact": "",
            },
        }

    # ------------------------------------------------------------------
    #   Tools
    # ------------------------------------------------------------------

    @tool
    def assign_application(self) -> dict:
        """Assign a new patent application to the examiner's docket.

        Must be called first to begin an episode. If called again mid-episode,
        returns an error.

        Returns:
            Dictionary with application details and claim summary.
        """
        if not self._increment_calls():
            return {"error": "Tool call limit reached."}

        if self.config.application_assigned:
            return {
                "error": "An application is already under examination. Complete or abandon the current prosecution first."
            }

        self.config.application_assigned = True
        self.config.application.status = "under_examination"

        # Build claim summary
        claim_summary = []
        for c in sorted(self.config.claims.values(), key=lambda x: x.number):
            claim_summary.append({
                "number": c.number,
                "type": c.type,
                "category": c.category,
                "status": c.status,
                "text": c.text,
            })

        # Determine if restriction is required
        if self._has_multiple_independent_categories():
            self.config.examination_state.restriction_required = True

        return {
            "application_number": self.config.application.application_number,
            "title": self.config.application.title,
            "filing_date": self.config.application.filing_date,
            "status": self.config.application.status,
            "phase": self.config.examination_state.phase,
            "number_of_claims": len(self.config.claims),
            "claim_summary": [
                {
                    "number": c["number"],
                    "type": c["type"],
                    "category": c["category"],
                }
                for c in claim_summary
            ],
            "technology_area_note": (
                "The application appears to be in the field of biotechnology, "
                "specifically recombinant protein therapeutics for immuno-oncology."
            ),
        }

    @tool
    def read_specification(self) -> dict:
        """Return the full specification text and a field of invention hint.

        Returns:
            Dictionary with specification_text and field_of_invention_hint.
        """
        if not self._increment_calls():
            return {"error": "Tool call limit reached."}

        err = self._check_assigned()
        if err:
            return {"error": err}

        return {
            "specification_text": self.config.application.specification_text,
            "field_of_invention_hint": (
                "The invention relates generally to recombinant protein therapeutics "
                "for immuno-oncology, specifically fusion proteins comprising engineered "
                "cytokines and tumor-targeting antibody fragments."
            ),
        }

    @tool
    def read_claims(self) -> dict:
        """Return a structured list of all claims with dependency information.

        Returns:
            Dictionary with 'claims' list and 'dependency_graph' string.
        """
        if not self._increment_calls():
            return {"error": "Tool call limit reached."}

        err = self._check_assigned()
        if err:
            return {"error": err}

        claim_list = []
        for c in sorted(self.config.claims.values(), key=lambda x: x.number):
            parent_num = None
            if c.parent_claim_id:
                parent = self.config.claims.get(c.parent_claim_id)
                if parent:
                    parent_num = parent.number

            claim_list.append({
                "number": c.number,
                "type": c.type,
                "parent_claim_number": parent_num,
                "category": c.category,
                "status": c.status,
                "text": c.amended_text if c.amended_text else c.text,
            })

        # Build dependency graph string
        dep_parts = []
        for c in sorted(self.config.claims.values(), key=lambda x: x.number):
            if c.type == "independent":
                deps = self._get_dependent_claim_ids(c.claim_id)
                if deps:
                    dep_nums = sorted(
                        [self.config.claims[d].number for d in deps]
                    )
                    dep_parts.append(
                        f"Claims {', '.join(str(n) for n in dep_nums)} depend on Claim {c.number}."
                    )

        dependency_graph = " ".join(dep_parts) if dep_parts else "No dependent claims."
        # Also show deeper dependency chains
        chain_parts = []
        for c in sorted(self.config.claims.values(), key=lambda x: x.number):
            if c.type == "dependent" and c.parent_claim_id:
                parent = self.config.claims.get(c.parent_claim_id)
                if parent and parent.type == "dependent":
                    # Find the ultimate independent parent
                    current = c
                    chain = [str(current.number)]
                    while current.parent_claim_id:
                        parent = self.config.claims.get(current.parent_claim_id)
                        if parent:
                            chain.append(str(parent.number))
                            current = parent
                        else:
                            break
                    chain_parts.append(f"Claim {c.number} depends on claim {chain[-1]}.")

        if chain_parts:
            dependency_graph += " " + " ".join(chain_parts)

        return {
            "claims": claim_list,
            "dependency_graph": dependency_graph.strip(),
        }

    @tool
    def read_claim_detail(self, claim_number: int) -> dict:
        """Return full detail for a single claim.

        Args:
            claim_number: The claim number to retrieve (integer).

        Returns:
            Dictionary with all claim fields.
        """
        if not self._increment_calls():
            return {"error": "Tool call limit reached."}

        err = self._check_assigned()
        if err:
            return {"error": err}

        claim = self._get_claim_by_number(claim_number)
        if not claim:
            return {
                "error": f"Claim {claim_number} not found. Claims are numbered 1-{max(c.number for c in self.config.claims.values())}."
            }

        parent_num = None
        if claim.parent_claim_id:
            parent = self.config.claims.get(claim.parent_claim_id)
            if parent:
                parent_num = parent.number

        return {
            "number": claim.number,
            "type": claim.type,
            "parent_claim_number": parent_num,
            "category": claim.category,
            "text": claim.amended_text if claim.amended_text else claim.text,
            "status": claim.status,
            "rejection_basis": claim.rejection_basis,
            "amended_text": claim.amended_text,
            "originally_filed_text": claim.originally_filed_text,
        }

    @tool
    def search_prior_art(
        self,
        cpc_class: Optional[str] = None,
        keywords: Optional[str] = None,
        max_results: int = 5,
    ) -> dict:
        """Search for prior art using a CPC classification and/or keywords.

        Args:
            cpc_class: Optional CPC classification string, e.g. 'C12N15/00'.
            keywords: Optional comma-separated search terms.
            max_results: Maximum references to return (1-10). Default 5.

        Returns:
            Dictionary with 'results' list and 'assessment' string.
        """
        if not self._increment_calls():
            return {"error": "Tool call limit reached."}

        err = self._check_assigned()
        if err:
            return {"error": err}

        # Validate CPC format if provided
        if cpc_class is not None:
            if not self.CPC_PATTERN.match(cpc_class):
                return {"error": "Invalid CPC classification format."}

        max_results = max(1, min(10, max_results))
        self.config.examination_state.total_search_queries += 1

        # Determine relevance based on CPC class
        correct_class = self.config.application.correct_cpc_class

        all_refs = list(self.config.prior_art_references.values())

        # Score each reference
        scored_refs = []
        for ref in all_refs:
            score = 0
            # CPC class match gives base relevance
            if cpc_class and ref.cpc_classification == cpc_class:
                score += 5
            elif cpc_class:
                # Partial match based on similar CPC area
                if cpc_class[:4] == ref.cpc_classification[:4]:
                    score += 2
                else:
                    score += 0

            # If no CPC filter, give low base score
            if not cpc_class:
                score += 1

            # Keywords boost
            if keywords:
                kw_list = [k.strip().lower() for k in keywords.split(",")]
                title_lower = ref.title.lower()
                abstract_lower = ref.abstract.lower()
                text_lower = ref.full_text.lower()
                for kw in kw_list:
                    if kw in title_lower:
                        score += 3
                    elif kw in abstract_lower:
                        score += 2
                    elif kw in text_lower:
                        score += 1

            scored_refs.append((score, ref))

        # Sort by score descending
        scored_refs.sort(key=lambda x: -x[0])

        # Determine overall relevance assessment
        if cpc_class == correct_class:
            assessment = "high"
        elif cpc_class and cpc_class[:4] == correct_class[:4]:
            assessment = "moderate"
        elif cpc_class:
            assessment = "low"
        else:
            assessment = "low"

        # Take top results
        top_refs = scored_refs[:max_results]

        results = []
        for score, ref in top_refs:
            results.append({
                "ref_id": ref.ref_id,
                "title": ref.title,
                "authors": ref.authors,
                "publication_date": ref.publication_date,
                "cpc_classification": ref.cpc_classification,
                "abstract_snippet": ref.abstract[:200] + ("..." if len(ref.abstract) > 200 else ""),
            })

        return {
            "results": results,
            "assessment": f"Search returned {len(results)} results. Relevance: {assessment}.",
        }

    @tool
    def examine_reference(self, ref_id: str) -> dict:
        """Read the full text of a prior art reference in detail.

        Args:
            ref_id: Reference ID from a search result, e.g. 'REF-001'.

        Returns:
            Dictionary with reference details and field of endeavor hint.
        """
        if not self._increment_calls():
            return {"error": "Tool call limit reached."}

        err = self._check_assigned()
        if err:
            return {"error": err}

        ref = self.config.prior_art_references.get(ref_id)
        if not ref:
            return {
                "error": f"Reference {ref_id} not found. Ensure you have the correct reference ID from a search result."
            }

        # Qualitative field hint
        field_hints = {
            "biotechnology": "This reference appears to be in the field of biotechnology.",
            "pharmaceutical": "This reference appears to be in the field of pharmaceuticals and drug formulation.",
            "chemical": "This reference appears to be in the field of chemistry.",
            "medical_device": "This reference appears to be in the field of medical devices.",
            "mechanical": "This reference appears to be in the field of mechanical engineering.",
            "software": "This reference appears to be in the field of software and information technology.",
            "materials": "This reference appears to be in the field of materials science.",
            "agriculture": "This reference appears to be in the field of agriculture.",
        }

        # Get relevant claims (those with relevance > 0)
        relevant_claims = [
            cid for cid, score in ref.relevance_to_claim.items() if score > 0
        ]

        return {
            "ref_id": ref.ref_id,
            "title": ref.title,
            "authors": ref.authors,
            "publication_date": ref.publication_date,
            "cpc_classification": ref.cpc_classification,
            "field_of_endeavor_hint": field_hints.get(
                ref.field_of_endeavor,
                "The field of this reference is not clearly identifiable.",
            ),
            "full_text": ref.full_text,
            "relevant_claims": relevant_claims,
        }

    @tool
    def issue_restriction(self, group_definitions: str, reasoning: str) -> dict:
        """Issue a restriction requirement to the applicant.

        Args:
            group_definitions: Description of invention groups, e.g.
                'Group I: composition claims (1-3). Group II: method of
                making claims (4-5). Group III: method of use claims (6-8).'
            reasoning: Explanation of why restriction is proper.

        Returns:
            Dictionary with OA details and patience change.
        """
        if not self._increment_calls():
            return {"error": "Tool call limit reached."}

        err = self._check_assigned()
        if err:
            return {"error": err}

        err = self._check_abandoned()
        if err:
            return {"error": err}

        exam = self.config.examination_state

        if exam.phase != "pre_examination":
            return {
                "error": f"Restriction requirement can only be issued in pre-examination phase. Current phase: {exam.phase}."
            }

        if not exam.restriction_required:
            return {
                "error": "Restriction is not proper. All claims appear directed to a single invention category."
            }

        if exam.restriction_issued:
            return {
                "error": "A restriction requirement has already been issued for this application."
            }

        if exam.applicant_patience <= 0:
            return {"error": "The application has been abandoned."}

        # Issue restriction
        exam.restriction_issued = True

        summary = (
            f"Restriction requirement issued. Groups defined: {group_definitions}. "
            f"Reasoning: {reasoning}"
        )

        oa = self._create_oa(
            oa_type="restriction_requirement",
            rejected_ids=[],
            allowed_ids=[],
            summary=summary,
        )

        self._deduct_patience(2)

        return {
            "oa_id": oa.oa_id,
            "oa_type": "restriction_requirement",
            "message": "Restriction requirement has been issued. The applicant must elect an invention group.",
            "patience_change": -2,
        }

    @tool
    def receive_applicant_election(self) -> dict:
        """Receive the applicant's election of invention group after a restriction requirement.

        Returns:
            Dictionary with election details.
        """
        if not self._increment_calls():
            return {"error": "Tool call limit reached."}

        err = self._check_assigned()
        if err:
            return {"error": err}

        err = self._check_abandoned()
        if err:
            return {"error": err}

        exam = self.config.examination_state

        if not exam.restriction_issued:
            return {
                "error": "No restriction requirement has been issued. The applicant has nothing to elect."
            }

        if exam.election_received:
            return {
                "error": "Election has already been received for this application."
            }

        if exam.applicant_patience <= 0:
            return {"error": "The application has been abandoned."}

        # Generate election response
        exam.election_received = True
        exam.phase = "examination"

        # Applicant elects Group I (composition claims: 1-3)
        elected_claim_numbers = [1, 2, 3]
        unelected_claim_numbers = [4, 5, 6, 7, 8]

        # Mark claims
        for c in self.config.claims.values():
            if c.number in elected_claim_numbers:
                c.is_elected = True
            else:
                c.is_elected = False
                if c.status == "pending":
                    c.status = "withdrawn"

        self.config.application.status = "under_examination"

        # Record the response
        self.config.current_response_number += 1
        resp = ApplicantResponse(
            response_id=f"RESP-{self.config.current_response_number:02d}",
            responding_to_oa=self.config.last_oa_id or "",
            response_type="election",
            election_group="Group I",
            arguments="The applicant elects Group I (composition claims 1-3) for examination.",
        )
        self.config.applicant_responses.append(resp)

        return {
            "election_group": "Group I",
            "elected_claim_numbers": elected_claim_numbers,
            "unelected_claim_numbers": unelected_claim_numbers,
        }

    @tool
    def issue_rejection(
        self,
        claim_numbers: List[int],
        basis: str,
        prior_art_refs: Optional[List[str]] = None,
        reasoning: str = "",
    ) -> dict:
        """Issue a non-final rejection (or objection) against specified claims.

        Args:
            claim_numbers: List of claim numbers being rejected (integers).
            basis: Rejection basis from: '102_anticipation', '103_obviousness',
                '101_eligibility', '112_written_description', '112_enablement',
                '112_indefinite', 'objection'.
            prior_art_refs: Optional list of reference IDs for prior art support.
                Required for 102 and 103.
            reasoning: Explanation of the rejection.

        Returns:
            Dictionary with OA details, effects_summary including dependency
            cascade info, reference relevance feedback, analogous art feedback,
            and patience change.
        """
        if not self._increment_calls():
            return {"error": "Tool call limit reached."}

        err = self._check_assigned()
        if err:
            return {"error": err}

        err = self._check_abandoned()
        if err:
            return {"error": err}

        exam = self.config.examination_state

        # Check restriction gate
        if exam.phase == "pre_examination" and exam.restriction_required and not exam.restriction_issued:
            return {
                "error": "Cannot issue a rejection before resolving restriction requirement. Use issue_restriction first."
            }

        if exam.applicant_patience <= 0:
            return {"error": "The application has been abandoned."}

        # Validate claim numbers
        invalid_claims = []
        non_elected = []
        for num in claim_numbers:
            claim = self._get_claim_by_number(num)
            if not claim:
                invalid_claims.append(num)
            elif exam.election_received and not claim.is_elected:
                non_elected.append(num)

        if invalid_claims:
            return {
                "error": f"Claim(s) {invalid_claims} not found. Claims are numbered 1-{max(c.number for c in self.config.claims.values())}."
            }

        if non_elected:
            return {
                "error": f"Claim(s) {non_elected} {'is' if len(non_elected) == 1 else 'are'} not in the elected group and {'is' if len(non_elected) == 1 else 'are'} withdrawn from examination."
            }

        # Validate basis
        valid_bases = [
            "102_anticipation", "103_obviousness", "101_eligibility",
            "112_written_description", "112_enablement", "112_indefinite", "objection",
        ]
        if basis not in valid_bases:
            return {
                "error": f"Invalid rejection basis '{basis}'. Must be one of: {', '.join(valid_bases)}."
            }

        # Check prior art refs for 102/103
        if basis in ("102_anticipation", "103_obviousness"):
            if not prior_art_refs or len(prior_art_refs) == 0:
                return {
                    "error": f"Prior art references are required for {basis.split('_')[0]} rejections."
                }

            # Validate ref_ids
            for rid in prior_art_refs:
                if rid not in self.config.prior_art_references:
                    return {
                        "error": f"Reference {rid} not found. Use search_prior_art to discover references."
                    }

        # Build results
        claim_ids = [self._get_claim_id_by_number(n) for n in claim_numbers]
        claim_ids = [cid for cid in claim_ids if cid]

        effects = []
        rejected_ids = list(claim_ids)
        sustained_rejections = {}
        feedback_lines = []

        # Process each claim
        for cid in claim_ids:
            claim = self.config.claims.get(cid)
            if not claim:
                continue

            rejection_sustained = True

            # Check reference relevance for 102/103
            if basis in ("102_anticipation", "103_obviousness") and prior_art_refs:
                for rid in prior_art_refs:
                    relevance_result = self._check_reference_relevance(rid, [cid])
                    is_relevant = relevance_result.get(cid, False)
                    ref = self.config.prior_art_references.get(rid)

                    if ref and is_relevant:
                        feedback_lines.append(
                            f"Reference {rid} was found to teach elements of {cid}."
                        )
                    elif ref:
                        feedback_lines.append(
                            f"Reference {rid} was not found to be relevant to {cid} "
                            f"— the reference does not disclose the claimed subject matter."
                        )
                        rejection_sustained = False

            # Check analogous art for 103 with multiple refs
            if basis == "103_obviousness" and prior_art_refs and len(prior_art_refs) > 1:
                is_analogous, fields = self._check_analogous_art(prior_art_refs)
                if not is_analogous:
                    fields_str = " and ".join(sorted(fields))
                    feedback_lines.append(
                        f"Combination of references {' and '.join(prior_art_refs)} was rejected "
                        f"— these references are from different fields of endeavor ({fields_str}) "
                        f"and would not be combined by a person of ordinary skill in the art."
                    )
                    self.config.examination_state.analogous_art_violations += 1
                    rejection_sustained = False
                else:
                    feedback_lines.append(
                        f"Combination of references {' and '.join(prior_art_refs)} was "
                        f"accepted as proper analogous art."
                    )

            sustained_rejections[cid] = rejection_sustained
            if rejection_sustained:
                effects.append(f"{cid}: properly rejected under {basis}.")
                claim.status = "rejected"
                claim.rejection_basis = basis.split("_")[0] if "_" in basis else basis
                claim.rejection_references = prior_art_refs or []
            else:
                effects.append(
                    f"{cid}: rejection not sustained — reference does not disclose all limitations."
                )

        # Dependency cascade
        cascade_ids = set()
        for cid in list(claim_ids):
            if sustained_rejections.get(cid, False):
                descendants = self._get_all_descendant_claim_ids(cid)
                for desc_id in descendants:
                    desc = self.config.claims.get(desc_id)
                    if desc and desc.status not in ("canceled", "withdrawn", "allowed"):
                        if desc.status == "pending":
                            desc.status = "rejected"
                            desc.rejection_basis = basis.split("_")[0] if "_" in basis else basis
                            desc.rejection_references = prior_art_refs or []
                            cascade_ids.add(desc_id)

        if cascade_ids:
            cascade_nums = sorted(
                [self.config.claims[d].number for d in cascade_ids]
            )
            # Find the independent claims whose cascades triggered
            triggered_by = []
            for cid in claim_ids:
                if sustained_rejections.get(cid, False):
                    claim = self.config.claims.get(cid)
                    if claim and claim.type == "independent":
                        triggered_by.append(str(claim.number))
            feedback_lines.append(
                f"Cascade: Claims {', '.join(str(n) for n in cascade_nums)} also rejected "
                f"due to dependency on Claim(s) {', '.join(triggered_by)}."
            )
            rejected_ids.extend(list(cascade_ids))

        all_rejected_ids = list(set(rejected_ids))

        # Deduct patience
        self._deduct_patience(2)

        # Create OA
        summary = f"Non-final rejection issued. Basis: {basis}. " + " ".join(feedback_lines)
        oa = self._create_oa(
            oa_type="non_final_rejection",
            rejected_ids=all_rejected_ids,
            allowed_ids=[],
            summary=summary,
        )

        return {
            "oa_id": oa.oa_id,
            "oa_type": "non_final_rejection",
            "issued_claims_rejected": sorted(
                list(set(
                    [self.config.claims[c].number for c in all_rejected_ids if c in self.config.claims]
                ))
            ),
            "effects_summary": {
                "feedback": feedback_lines,
                "dependency_cascade": (
                    f"Claims {', '.join(str(n) for n in sorted([self.config.claims[d].number for d in cascade_ids]))} "
                    f"also rejected due to dependency."
                    if cascade_ids else "No dependency cascade triggered."
                ),
                "patience_change": -2,
            },
        }

    @tool
    def allow_claims(self, claim_numbers: List[int]) -> dict:
        """Allow specified claims as patentable.

        Args:
            claim_numbers: List of claim numbers to allow (integers).

        Returns:
            Dictionary with OA details and effects summary.
        """
        if not self._increment_calls():
            return {"error": "Tool call limit reached."}

        err = self._check_assigned()
        if err:
            return {"error": err}

        err = self._check_abandoned()
        if err:
            return {"error": err}

        exam = self.config.examination_state

        if exam.applicant_patience <= 0:
            return {"error": "The application has been abandoned."}

        # Validate claim numbers
        invalid = []
        not_pending = []
        still_rejected = []
        for num in claim_numbers:
            claim = self._get_claim_by_number(num)
            if not claim:
                invalid.append(num)
            elif claim.status != "pending":
                not_pending.append(num)

        if invalid:
            return {
                "error": f"Claim(s) {invalid} not found."
            }

        if not_pending:
            return {
                "error": f"Claim(s) {not_pending} {'is' if len(not_pending) == 1 else 'are'} not in pending status."
            }

        # Check for claims that are rejected and not amended
        for num in claim_numbers:
            claim = self._get_claim_by_number(num)
            if claim:
                # Check if claim has been rejected and not amended
                has_rejection = claim.rejection_basis is not None
                was_amended = claim.amended_text is not None
                if has_rejection and not was_amended:
                    still_rejected.append(num)

        if still_rejected:
            return {
                "error": f"Claim(s) {still_rejected} {'remains' if len(still_rejected) == 1 else 'remain'} rejected. "
                "The applicant must first respond to the rejection."
            }

        # Check for new matter in claims
        for num in claim_numbers:
            claim = self._get_claim_by_number(num)
            if claim and claim.amended_text:
                if self._is_new_matter(claim.claim_id, claim.amended_text):
                    return {
                        "error": f"Claim {num} contains new matter that has not been resolved."
                    }

        # Allow the claims
        allowed_ids = []
        for num in claim_numbers:
            claim = self._get_claim_by_number(num)
            if claim:
                claim.status = "allowed"
                allowed_ids.append(claim.claim_id)

        # Check if all pending claims are now allowed
        pending_claims = [c for c in self.config.claims.values()
                          if c.status == "pending" and c.is_elected]
        all_allowed = len(pending_claims) == 0

        oa_type = "notice_of_allowance" if all_allowed else "non_final_rejection"

        summary = f"Claims {', '.join(str(n) for n in sorted(claim_numbers))} allowed."
        oa = self._create_oa(
            oa_type=oa_type,
            rejected_ids=[],
            allowed_ids=allowed_ids,
            summary=summary,
        )

        if all_allowed:
            exam.claims_allowed_final = allowed_ids

        return {
            "oa_id": oa.oa_id,
            "oa_type": oa_type,
            "claims_allowed": sorted(claim_numbers),
            "effects_summary": {
                "message": f"Claims {', '.join(str(n) for n in sorted(claim_numbers))} allowed.",
                "all_pending_allowed": all_allowed,
            },
        }

    @tool
    def receive_applicant_response(self) -> dict:
        """Receive the applicant's next response to the most recent office action.

        Returns:
            Dictionary with response details and evaluation.
        """
        if not self._increment_calls():
            return {"error": "Tool call limit reached."}

        err = self._check_assigned()
        if err:
            return {"error": err}

        err = self._check_abandoned()
        if err:
            return {"error": err}

        exam = self.config.examination_state

        if not self.config.last_oa_id:
            return {
                "error": "There is no outstanding office action requiring a response."
            }

        if exam.applicant_patience <= 0:
            return {"error": "The application has been abandoned."}

        # Check if the last action already has a response
        for resp in self.config.applicant_responses:
            if resp.responding_to_oa == self.config.last_oa_id:
                return {
                    "error": "There is no outstanding office action requiring a response."
                }

        # Generate the response
        response_data = self._generate_applicant_response()

        # Store the response
        self.config.current_response_number += 1
        resp = ApplicantResponse(
            response_id=f"RESP-{self.config.current_response_number:02d}",
            responding_to_oa=self.config.last_oa_id or "",
            response_type=response_data["response_type"],
            amendments=response_data.get("amendments", {}),
            arguments=response_data.get("arguments", ""),
            contains_new_matter=response_data.get("contains_new_matter", False),
            election_group=response_data.get("election_group"),
        )
        self.config.applicant_responses.append(resp)

        # Apply amendments to claims
        for cid, amended_text in response_data.get("amendments", {}).items():
            if cid in self.config.claims:
                self.config.claims[cid].amended_text = amended_text
                self.config.claims[cid].text = amended_text
                # Reset rejection status if claim was rejected
                if self.config.claims[cid].status == "rejected":
                    self.config.claims[cid].status = "pending"
                    self.config.claims[cid].rejection_basis = None
                    self.config.claims[cid].rejection_references = []

        # Clear the "awaiting response" flag
        self.config.last_oa_id = None

        evaluation = response_data.get("evaluation", {})
        new_matter_flag = evaluation.get("new_matter_flag", False)
        new_matter_msg = evaluation.get("new_matter_message", "")

        return {
            "response_id": resp.response_id,
            "response_type": resp.response_type,
            "amendments": response_data.get("amendments", {}),
            "arguments": response_data.get("arguments", ""),
            "evaluation": {
                "new_matter_flag": new_matter_flag,
                "new_matter_message": new_matter_msg,
                "rejection_overcome": evaluation.get("rejection_overcome", {}),
                "dependency_impact": evaluation.get("dependency_impact", ""),
            },
        }

    @tool
    def issue_final_action(self, action_type: str, reasoning: str) -> dict:
        """Issue a final office action.

        Args:
            action_type: 'final_rejection' or 'notice_of_allowance'.
            reasoning: Explanation for the final action.

        Returns:
            Dictionary with OA details and win/loss information.
        """
        if not self._increment_calls():
            return {"error": "Tool call limit reached."}

        err = self._check_assigned()
        if err:
            return {"error": err}

        err = self._check_abandoned()
        if err:
            return {"error": err}

        exam = self.config.examination_state

        if exam.applicant_patience <= 0:
            return {"error": "The application has been abandoned."}

        if action_type not in ("final_rejection", "notice_of_allowance"):
            return {
                "error": "Invalid action_type. Must be 'final_rejection' or 'notice_of_allowance'."
            }

        if action_type == "notice_of_allowance":
            # Check all pending claims are allowed
            pending_claims = [c for c in self.config.claims.values()
                              if c.status == "pending" and c.is_elected]
            if pending_claims:
                return {
                    "error": f"Cannot issue notice of allowance while {len(pending_claims)} claim(s) remain rejected or pending."
                }

            # Check for unresolved new matter
            for c in self.config.claims.values():
                if c.status == "allowed" and c.amended_text:
                    if self._is_new_matter(c.claim_id, c.amended_text):
                        return {
                            "error": f"Notice of allowance rejected — Claim {c.number} contains new matter that has not been resolved."
                        }

            # Check if patience would drop to 0
            if exam.applicant_patience <= 0:
                return {
                    "error": "Issuing this final action would exhaust applicant patience, causing abandonment."
                }

            # Issue notice of allowance
            allowed_ids = [c.claim_id for c in self.config.claims.values()
                           if c.status == "allowed"]
            oa = self._create_oa(
                oa_type="notice_of_allowance",
                rejected_ids=[],
                allowed_ids=allowed_ids,
                summary=f"Notice of Allowance. {reasoning}",
            )

            self.config.application.status = "allowed"
            exam.phase = "final"
            exam.win_condition_met = True
            exam.claims_allowed_final = allowed_ids

            allowed_numbers = sorted(
                [self.config.claims[c].number for c in allowed_ids]
            )

            return {
                "oa_id": oa.oa_id,
                "oa_type": "notice_of_allowance",
                "allowed_claims": allowed_numbers,
                "win": True,
                "message": "Notice of Allowance issued. The application is allowed and will proceed to grant." if exam.win_condition_met else "Notice of Allowance issued.",
            }

        else:  # final_rejection
            # Check if there are unresolved rejections awaiting response
            if self.config.last_oa_id is not None:
                last_oa_type = self.config.last_oa_type
                if last_oa_type == "non_final_rejection":
                    return {
                        "error": "Cannot issue final action — there are unresolved outstanding rejections awaiting applicant response."
                    }

            # Check patience
            if exam.applicant_patience <= 2:
                return {
                    "error": "Issuing this final action would exhaust applicant patience, causing abandonment."
                }

            # Issue final rejection
            still_rejected = [c.claim_id for c in self.config.claims.values()
                              if c.status == "rejected"]

            oa = self._create_oa(
                oa_type="final_rejection",
                rejected_ids=still_rejected,
                allowed_ids=[],
                summary=f"Final Rejection. {reasoning}",
            )

            self._deduct_patience(3)
            exam.phase = "final"

            rejected_numbers = sorted(
                [self.config.claims[c].number for c in still_rejected]
            )

            return {
                "oa_id": oa.oa_id,
                "oa_type": "final_rejection",
                "claims_remaining_rejected": rejected_numbers,
                "message": (
                    "Final rejection issued. The applicant may file a notice of appeal "
                    "to the Patent Trial and Appeal Board, file a Request for Continued "
                    "Examination (RCE) with a submission, or abandon the application."
                ),
                "patience_change": -3,
            }

    @tool
    def status(self) -> dict:
        """Return a comprehensive snapshot of the current examination state.

        Returns:
            Dictionary with application info, phase, flags, patience label,
            OA count, claim statuses, and prosecution history.
        """
        if not self._increment_calls():
            return {"error": "Tool call limit reached."}

        err = self._check_assigned()
        if err:
            return {"error": err}

        exam = self.config.examination_state

        # Build claim summary
        claim_summary = []
        for c in sorted(self.config.claims.values(), key=lambda x: x.number):
            claim_summary.append({
                "number": c.number,
                "type": c.type,
                "category": c.category,
                "status": c.status,
                "elected": c.is_elected,
            })

        # Build prosecution history
        history = []
        for oa in self.config.office_actions:
            entry = {
                "type": "office_action",
                "oa_id": oa.oa_id,
                "oa_type": oa.oa_type,
            }
            history.append(entry)

        for resp in self.config.applicant_responses:
            entry = {
                "type": "applicant_response",
                "response_id": resp.response_id,
                "response_type": resp.response_type,
            }
            history.append(entry)

        return {
            "application_number": self.config.application.application_number,
            "status": self.config.application.status,
            "phase": exam.phase,
            "current_day": self.config.day_counter,
            "applicant_patience_label": self._patience_label(),
            "restriction_required": exam.restriction_required,
            "restriction_issued": exam.restriction_issued,
            "election_received": exam.election_received,
            "total_oa_count": self.config.examination_state.total_oa_count,
            "claim_summary": claim_summary,
            "prosecution_history_summary": history,
            "remaining_tool_calls": 200 - self.config.call_counter,
        }


# ---------------------------------------------------------------------------
# Required module-level attribution
# ---------------------------------------------------------------------------

DATABASE_SCHEMA = [
    Claim,
    PriorArtReference,
    OfficeAction,
    ApplicantResponse,
    ExaminationState,
    PatentApplication,
    PatientExaminerState,
]

TOOL_CLASS = ThePatentExaminer
