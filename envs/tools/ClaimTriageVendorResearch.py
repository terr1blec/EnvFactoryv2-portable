"""ClaimTriageVendorResearch: bounded web-research + vendor-evaluation workspace.

Compares three AI claim-triage vendors (Shift Technology, Tractable, CCC
Intelligent Solutions) on triage accuracy, Xactimate integration, claims-system
integration, and pricing, with a source-cited notes store and a demo-request
tracker. All state lives in MainModel; all timestamps use the fixed clock.
"""

import hashlib
import re
from datetime import datetime, timedelta
from typing import Dict, List, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

VENDOR_ORDER = ["shift-technology", "tractable", "ccc"]

DEMO_STATUSES = [
    "requested",
    "scheduling",
    "scheduled",
    "attended",
    "decision_pending",
    "won",
    "lost",
    "declined",
    "cancelled",
]

NOTE_DIMENSIONS = [
    "triage_accuracy",
    "xactimate_integration",
    "claims_system_integration",
    "pricing",
    "general",
]

COMPARE_DIMENSIONS = [
    "triage_accuracy",
    "xactimate_integration",
    "claims_system_integration",
    "pricing",
]

TERMINAL_DEMO_STATUSES = ("won", "lost", "cancelled", "declined")

XACTIMATE_SCORES = {"none": 0, "export_compatible": 2, "native_export": 3}

LEGAL_TRANSITIONS = {
    "requested": ["scheduling", "declined"],
    "scheduling": ["scheduled", "declined"],
    "scheduled": ["attended", "declined"],
    "attended": ["decision_pending"],
    "decision_pending": [],
    "won": [],
    "lost": [],
    "declined": [],
    "cancelled": [],
}

ALLOWED_DOMAINS = {
    "shift-technology.com",
    "tractable.ai",
    "cccis.com",
    "businesswire.com",
    "insurancejournal.com",
}

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _valid_email(email: str) -> bool:
    return bool(_EMAIL_RE.match(email or ""))


def _parse(iso: str) -> datetime:
    return datetime.fromisoformat(iso)


def _add_business_days(iso: str, days: int) -> str:
    """Add `days` business days (skip Sat/Sun) to an ISO datetime, preserving tz."""
    dt = _parse(iso)
    added = 0
    while added < days:
        dt = dt + timedelta(days=1)
        if dt.weekday() < 5:
            added += 1
    return dt.isoformat()


def _add_calendar_days(iso: str, days: int) -> str:
    return (_parse(iso) + timedelta(days=days)).isoformat()


def _is_after(iso: str, base_iso: str) -> bool:
    return _parse(iso) > _parse(base_iso)


def _hash_id(prefix: str, parts: List[str]) -> str:
    """Deterministic short id derived from inputs (no builtin hash, no RNG)."""
    raw = "|".join(parts)
    digest = hashlib.md5(raw.encode("utf-8")).hexdigest()
    return f"{prefix}-{digest[:4]}"


def _note_id_from_seq(seq: int) -> str:
    """Deterministic pseudo-random-looking note id, unique for consecutive seqs."""
    return "note-" + format((seq * 2654435761) % 65536, "04x")


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class ClaimSystemIntegration(BaseModel):
    """A pre-built or API integration with a claims-management platform."""

    system: str = Field(..., description="Claims-management platform name")
    integration_type: str = Field(
        ...,
        description="Integration type: pre-built connector, native (self), API integration, estimate-format export, or REST API",
    )
    source_url: str = Field(..., description="Indexed corpus URL documenting the integration")


class PageFact(BaseModel):
    """A structured fact embedded in a WebPage."""

    fact_id: str = Field(..., description="Stable fact identifier")
    dimension: str = Field(..., description="Dimension the fact supports")
    value: str = Field(..., description="Fact value")
    note: str = Field(default="", description="Contextual note for the fact")


class Vendor(BaseModel):
    """Normalized static profile of one AI claim-triage platform."""

    vendor_id: str = Field(..., description="Primary key: shift-technology, tractable, or ccc")
    name: str = Field(..., description="Display name")
    hq_location: str = Field(..., description="Headquarters location")
    founded_year: int = Field(..., ge=1800, le=2100, description="Founding year")
    ownership: str = Field(..., description="private, public, or private_equity_owned")
    primary_focus: str = Field(..., description="One-line platform focus")
    flagship_products: List[str] = Field(default_factory=list, description="Publicly named flagship products")
    triage_accuracy_claim: str = Field(default="", description="Short sourced summary of triage/accuracy positioning")
    triage_accuracy_source_url: str = Field(default="", description="Indexed corpus URL cited for the accuracy claim")
    xactimate_integration: str = Field(default="none", description="none, export_compatible, or native_export")
    xactimate_integration_detail: str = Field(default="", description="Explanation of Xactimate support or documented absence")
    claims_system_integrations: List[ClaimSystemIntegration] = Field(
        default_factory=list, description="Claims-management platform integrations"
    )
    pricing_model: str = Field(default="quote_only", description="quote_only, per_claim_usage, subscription, or platform_fee")
    pricing_detail: str = Field(default="", description="Published pricing statements")
    pricing_source_url: str = Field(default="", description="Indexed corpus URL cited for pricing facts")
    demo_request_url: str = Field(default="", description="Demo-request or contact URL")
    demo_form_fields: List[str] = Field(default_factory=list, description="Fields the vendor's real demo form requests")
    website: str = Field(default="", description="Vendor root domain")


class WebPage(BaseModel):
    """An indexed public corpus page behind web_search and fetch_page."""

    url: str = Field(..., description="Primary key; real public URL")
    site: str = Field(..., description="Domain")
    vendor_id: Optional[str] = Field(
        default=None,
        description="Owning vendor for vendor pages; covered vendor for third-party pages; null when no vendor association",
    )
    page_type: str = Field(default="product", description="product, case_study, press_release, integration, pricing, or news_analysis")
    title: str = Field(default="", description="Page title")
    content_markdown: str = Field(default="", description="Page body in markdown")
    facts: List[PageFact] = Field(default_factory=list, description="Structured facts embedded in product pages")
    related_links: List[str] = Field(default_factory=list, description="Related corpus URLs")
    last_updated: Optional[str] = Field(default=None, description="Published last-updated date; null when absent")


class SearchResult(BaseModel):
    """Transient ranked result row returned by web_search."""

    rank: int = Field(..., ge=1, description="1-based result rank")
    title: str = Field(..., description="Result page title")
    url: str = Field(..., description="Indexed corpus URL")
    site: str = Field(..., description="Result page domain")
    snippet: str = Field(..., description="Roughly 200-character snippet around best keyword match")
    page_type: str = Field(..., description="Page type")
    last_updated: Optional[str] = Field(default=None, description="Published last-updated date; null otherwise")


class VendorNote(BaseModel):
    """Persisted source-cited research finding per vendor per dimension."""

    note_id: str = Field(..., description="Key, e.g. note-91c2")
    vendor_id: str = Field(..., description="Foreign key to Vendor")
    dimension: str = Field(..., description="triage_accuracy, xactimate_integration, claims_system_integration, pricing, or general")
    finding: str = Field(..., description="Finding text")
    source_url: str = Field(..., description="URL fetched via fetch_page in the current session")
    created_at: str = Field(..., description="ISO-8601 timestamp when created")
    updated_at: str = Field(..., description="ISO-8601 timestamp when last updated")


class DemoRequest(BaseModel):
    """Demo-request tracker modeling a real vendor demo journey."""

    demo_id: str = Field(..., description="Key, e.g. DEMO-2026-0001")
    vendor_id: str = Field(..., description="Foreign key to Vendor")
    contact_name: str = Field(..., description="Requester name")
    contact_email: str = Field(..., description="Requester email")
    company_name: str = Field(..., description="Requester company")
    role: Optional[str] = Field(default=None, description="Requester role")
    requested_at: str = Field(..., description="ISO timestamp when created")
    status: str = Field(default="requested", description="Demo lifecycle status")
    scheduled_at: Optional[str] = Field(default=None, description="Demo datetime; must be after the environment clock")
    follow_up_at: Optional[str] = Field(default=None, description="Computed or overridable follow-up datetime")
    overdue: bool = Field(
        default=False,
        description="Derived at read time: true iff follow_up_at is earlier than the fixed environment clock",
    )
    notes: str = Field(default="", description="Free-text notes")
    outcome_notes: Optional[str] = Field(default=None, description="Notes set by record_demo_outcome; null before outcome recording")


class ComparisonRow(BaseModel):
    """One per-dimension row of a Comparison deliverable."""

    dimension: str = Field(..., description="Comparison dimension")
    values: Dict[str, str] = Field(default_factory=dict, description="Per-vendor formatted values")
    evidence: List[Dict[str, str]] = Field(default_factory=list, description="Evidence citations")


class Comparison(BaseModel):
    """Derived side-by-side comparison deliverable."""

    comparison_id: str = Field(..., description="Key")
    generated_at: str = Field(..., description="ISO timestamp")
    vendors: List[Dict[str, str]] = Field(default_factory=list, description="List of {vendor_id, name}")
    dimensions: List[str] = Field(default_factory=list, description="Selected dimensions")
    rows: List[ComparisonRow] = Field(default_factory=list, description="Per-dimension rows")
    notes: List[Dict[str, str]] = Field(default_factory=list, description="Current user notes included with the comparison")


class ChecklistItem(BaseModel):
    """Readiness checklist item."""

    item: str = Field(..., description="Readiness item name")
    ok: bool = Field(..., description="Whether the item is satisfied")


class ResearchDashboard(BaseModel):
    """Derived workspace status deliverable."""

    clock: str = Field(..., description="Fixed environment clock")
    notes: Dict[str, int] = Field(default_factory=dict, description="Per-vendor note counts")
    demos: Dict[str, int] = Field(default_factory=dict, description="Demo pipeline counts")
    checklist: List[ChecklistItem] = Field(default_factory=list, description="Readiness checklist items")


# ---------------------------------------------------------------------------
# Seed data builders
# ---------------------------------------------------------------------------


def _build_vendors() -> Dict[str, Vendor]:
    shift = Vendor(
        vendor_id="shift-technology",
        name="Shift Technology",
        hq_location="Paris, France",
        founded_year=2014,
        ownership="private",
        primary_focus="AI decisioning for insurance claims",
        flagship_products=["Force", "Fraud Detection"],
        triage_accuracy_claim=(
            "Force performs AI-driven claims triage and decisioning with explainability; "
            "eligible simple claims handled end-to-end with ROI metrics in case studies."
        ),
        triage_accuracy_source_url="https://www.shift-technology.com/products/force/",
        xactimate_integration="none",
        xactimate_integration_detail=(
            "Not publicly documented. Shift focuses on AI decisioning and fraud analytics over claim "
            "data rather than property estimating; Xactimate is not part of the published integration surface."
        ),
        claims_system_integrations=[
            ClaimSystemIntegration(system="Guidewire ClaimCenter", integration_type="pre-built connector", source_url="https://www.shift-technology.com/products/"),
            ClaimSystemIntegration(system="Duck Creek Claims", integration_type="pre-built connector", source_url="https://www.shift-technology.com/products/"),
            ClaimSystemIntegration(system="Sapiens", integration_type="pre-built connector", source_url="https://www.shift-technology.com/products/"),
            ClaimSystemIntegration(system="OneShield", integration_type="pre-built connector", source_url="https://www.shift-technology.com/products/"),
            ClaimSystemIntegration(system="Majesco", integration_type="pre-built connector", source_url="https://www.shift-technology.com/products/"),
            ClaimSystemIntegration(system="Policy/admin core (API)", integration_type="REST API", source_url="https://www.shift-technology.com/products/"),
        ],
        pricing_model="per_claim_usage",
        pricing_detail="Not publicly published; terms via demo. Usage-based per claim/decision.",
        pricing_source_url="https://www.shift-technology.com/contact/",
        demo_request_url="https://www.shift-technology.com/contact/",
        demo_form_fields=["contact_name", "contact_email", "company_name", "role"],
        website="https://www.shift-technology.com",
    )
    tractable = Vendor(
        vendor_id="tractable",
        name="Tractable",
        hq_location="London, UK",
        founded_year=2014,
        ownership="private",
        primary_focus="AI for auto & property claims",
        flagship_products=["Photo Estimation (Auto)", "Photo Estimation (Property)", "Review"],
        triage_accuracy_claim=(
            "AI reviews vehicle photos and produces repair estimates with accuracy on par with human "
            "appraisers; case studies report faster cycle times."
        ),
        triage_accuracy_source_url="https://www.tractable.ai/auto",
        xactimate_integration="export_compatible",
        xactimate_integration_detail=(
            "Property Photo Estimation produces Xactimate-compatible estimates; aligned with Xactimate "
            "line items used by US property carriers (source: tractable.ai/property + Business Wire announcement)."
        ),
        claims_system_integrations=[
            ClaimSystemIntegration(system="Guidewire ClaimCenter", integration_type="pre-built connector", source_url="https://www.tractable.ai/auto"),
            ClaimSystemIntegration(system="Duck Creek Claims", integration_type="pre-built connector", source_url="https://www.tractable.ai/auto"),
            ClaimSystemIntegration(system="Sapiens", integration_type="pre-built connector", source_url="https://www.tractable.ai/auto"),
            ClaimSystemIntegration(system="EIS Group", integration_type="pre-built connector", source_url="https://www.tractable.ai/auto"),
            ClaimSystemIntegration(system="Xactimate / XactAnalysis (Verisk)", integration_type="estimate-format export (property)", source_url="https://www.tractable.ai/property"),
            ClaimSystemIntegration(system="Policy/admin core (API)", integration_type="REST API", source_url="https://www.tractable.ai/auto"),
        ],
        pricing_model="per_claim_usage",
        pricing_detail="Not publicly published; terms via demo. Usage-based per claim/estimate.",
        pricing_source_url="https://www.tractable.ai/book-a-demo",
        demo_request_url="https://www.tractable.ai/book-a-demo",
        demo_form_fields=["contact_name", "contact_email", "company_name", "role"],
        website="https://www.tractable.ai",
    )
    ccc = Vendor(
        vendor_id="ccc",
        name="CCC Intelligent Solutions",
        hq_location="Chicago, IL, USA",
        founded_year=1980,
        ownership="private_equity_owned",
        primary_focus="P&C cloud platform (auto-led)",
        flagship_products=["CCC Impact", "CCC Intelligent Experience", "CCC Claims", "CCC ONE", "CCC Vision"],
        triage_accuracy_claim=(
            "CCC Impact and CCC Intelligent Experience deliver AI-first triage and policyholder "
            "self-service across the claims lifecycle with published operational metrics in case studies."
        ),
        triage_accuracy_source_url="https://cccis.com/solutions/claims/ccc-impact/",
        xactimate_integration="none",
        xactimate_integration_detail=(
            "None — CCC provides proprietary estimating (CCC ONE / CCC Estimate); Xactimate is a Verisk "
            "competitor, so no native Xactimate export is documented."
        ),
        claims_system_integrations=[
            ClaimSystemIntegration(system="Guidewire ClaimCenter", integration_type="pre-built connector", source_url="https://cccis.com/solutions/claims/"),
            ClaimSystemIntegration(system="Duck Creek Claims", integration_type="pre-built connector", source_url="https://cccis.com/solutions/claims/"),
            ClaimSystemIntegration(system="CCC Claims (native platform)", integration_type="native (self)", source_url="https://cccis.com/solutions/claims/"),
            ClaimSystemIntegration(system="CCC ONE / CCC Estimate (estimating)", integration_type="native (self)", source_url="https://cccis.com/solutions/claims/"),
            ClaimSystemIntegration(system="Pegasystems", integration_type="API integration", source_url="https://cccis.com/solutions/claims/"),
            ClaimSystemIntegration(system="Insurity", integration_type="API integration", source_url="https://cccis.com/solutions/claims/"),
            ClaimSystemIntegration(system="Policy/admin core (API)", integration_type="REST API", source_url="https://cccis.com/solutions/claims/"),
        ],
        pricing_model="platform_fee",
        pricing_detail="Not publicly published. Enterprise platform subscription with per-transaction components; pricing available through the contact/demo process.",
        pricing_source_url="https://cccis.com/contact-us/",
        demo_request_url="https://cccis.com/contact-us/",
        demo_form_fields=["contact_name", "contact_email", "company_name", "role"],
        website="https://cccis.com",
    )
    return {v.vendor_id: v for v in [shift, tractable, ccc]}


def _build_web_pages() -> Dict[str, WebPage]:
    pages = [
        WebPage(
            url="https://www.shift-technology.com/",
            site="shift-technology.com",
            vendor_id="shift-technology",
            page_type="product",
            title="Shift Technology — AI Decisioning for Insurance",
            content_markdown=(
                "# Shift Technology — AI Decisioning for Insurance\n"
                "Shift Technology is the AI-native decisioning provider for the insurance industry. "
                "Carriers use Shift to detect fraud, abuse, and error and to automate claims decisions. "
                "Shift's solutions cover P&C, health, and life insurance and are used by insurers worldwide."
            ),
            facts=[],
            related_links=[
                "https://www.shift-technology.com/products/",
                "https://www.shift-technology.com/products/fraud-detection/",
                "https://www.shift-technology.com/products/force/",
                "https://www.shift-technology.com/case-studies/",
                "https://www.shift-technology.com/press-releases/",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://www.shift-technology.com/products/",
            site="shift-technology.com",
            vendor_id="shift-technology",
            page_type="product",
            title="Products | Shift Technology",
            content_markdown=(
                "# Shift Technology Products\n"
                "Shift offers AI decisioning products for the insurance lifecycle: Force for AI claims "
                "decisioning and Fraud Detection for explainable risk scores. Both integrate with major "
                "claims systems such as Guidewire ClaimCenter, Duck Creek Claims, Sapiens, OneShield, and "
                "Majesco, and expose REST APIs for policy and admin cores."
            ),
            facts=[
                PageFact(
                    fact_id="shift-products-integrations",
                    dimension="claims_system_integration",
                    value="pre-built connectors",
                    note="Guidewire ClaimCenter, Duck Creek Claims, Sapiens, OneShield, Majesco.",
                )
            ],
            related_links=[
                "https://www.shift-technology.com/products/force/",
                "https://www.shift-technology.com/products/fraud-detection/",
                "https://www.shift-technology.com/",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://www.shift-technology.com/products/fraud-detection/",
            site="shift-technology.com",
            vendor_id="shift-technology",
            page_type="product",
            title="Fraud Detection | Shift Technology",
            content_markdown=(
                "# Fraud Detection\n"
                "Shift's Fraud Detection applies explainable AI to detect fraud, abuse, and error across "
                "P&C, health, and life insurance. Risk scores are delivered in real time with explanations, "
                "and client case studies document ROI."
            ),
            facts=[
                PageFact(
                    fact_id="shift-fraud-detection-triage",
                    dimension="triage_accuracy",
                    value="Explainable risk scores detect fraud, abuse, and error",
                    note="Covers P&C, health, and life; client ROI case studies.",
                )
            ],
            related_links=[
                "https://www.shift-technology.com/products/force/",
                "https://www.shift-technology.com/",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://www.shift-technology.com/products/force/",
            site="shift-technology.com",
            vendor_id="shift-technology",
            page_type="product",
            title="Force — AI Claims Decisioning | Shift Technology",
            content_markdown=(
                "# Force — AI Claims Decisioning\n"
                "Force is Shift's AI claims decisioning product. It performs AI-driven claims triage with "
                "explainability, handles eligible simple claims end-to-end, and returns ROI metrics in case studies."
            ),
            facts=[
                PageFact(
                    fact_id="shift-force-triage",
                    dimension="triage_accuracy",
                    value="AI-driven claims triage and decisioning with explainability",
                    note="Eligible simple claims handled end-to-end; ROI metrics in case studies.",
                )
            ],
            related_links=[
                "https://www.shift-technology.com/products/fraud-detection/",
                "https://www.shift-technology.com/",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://www.shift-technology.com/case-studies/",
            site="shift-technology.com",
            vendor_id="shift-technology",
            page_type="case_study",
            title="Case Studies | Shift Technology",
            content_markdown=(
                "# Shift Technology Case Studies\n"
                "Case studies feature insurers including AXA and MS&AD. Clients report reduced claims "
                "leakage, faster triage, and measurable ROI from Force and Fraud Detection deployments."
            ),
            facts=[],
            related_links=[
                "https://www.shift-technology.com/products/force/",
                "https://www.shift-technology.com/products/fraud-detection/",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://www.shift-technology.com/press-releases/",
            site="shift-technology.com",
            vendor_id="shift-technology",
            page_type="press_release",
            title="Press Releases | Shift Technology",
            content_markdown=(
                "# Shift Technology Press Releases\n"
                "Newsroom for Shift Technology: Force launch announcements, funding rounds, and partnership "
                "news. Recent coverage: Shift launches Force for AI claims decisioning."
            ),
            facts=[],
            related_links=[
                "https://www.shift-technology.com/products/force/",
                "https://www.shift-technology.com/",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://www.tractable.ai/",
            site="tractable.ai",
            vendor_id="tractable",
            page_type="product",
            title="Tractable — AI for Insurance",
            content_markdown=(
                "# Tractable — AI for Insurance\n"
                "Tractable applies AI to auto and property claims. Photo Estimation reviews photos and "
                "produces repair estimates in minutes; Review accelerates subrogation. Used by leading "
                "carriers and repair networks worldwide."
            ),
            facts=[],
            related_links=[
                "https://www.tractable.ai/auto",
                "https://www.tractable.ai/property",
                "https://www.tractable.ai/review",
                "https://www.tractable.ai/resources",
                "https://www.tractable.ai/about-us",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://www.tractable.ai/auto",
            site="tractable.ai",
            vendor_id="tractable",
            page_type="product",
            title="AI for Auto Claims | Tractable",
            content_markdown=(
                "# AI for Auto Claims — Photo Estimation\n"
                "Tractable's AI reviews vehicle photos and produces repair estimates with accuracy on par "
                "with human appraisers. Case studies report faster cycle times and reduced costs. Integrates "
                "with claims systems including Guidewire ClaimCenter, Duck Creek Claims, Sapiens, and EIS Group."
            ),
            facts=[
                PageFact(
                    fact_id="tractable-auto-estimation",
                    dimension="triage_accuracy",
                    value="AI reviews vehicle photos and produces repair estimates on par with human appraisers",
                    note="Case studies report faster cycle times.",
                )
            ],
            related_links=[
                "https://www.tractable.ai/",
                "https://www.tractable.ai/property",
                "https://www.tractable.ai/review",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://www.tractable.ai/property",
            site="tractable.ai",
            vendor_id="tractable",
            page_type="product",
            title="AI for Property Claims | Tractable",
            content_markdown=(
                "# AI for Property Claims\n"
                "Tractable applies AI to property claims. Its AI reviews photos of property damage — roofs, "
                "siding, interiors — and produces repair estimates in minutes, aligned to Xactimate line "
                "items for US property claims."
            ),
            facts=[
                PageFact(
                    fact_id="tractable-property-xactimate",
                    dimension="xactimate_integration",
                    value="export_compatible",
                    note="Property estimates produced in Xactimate-compatible line-item format for US carriers.",
                ),
                PageFact(
                    fact_id="tractable-property-triage",
                    dimension="triage_accuracy",
                    value="AI triages property damage from photos",
                    note="Roofs, siding, interiors; faster triage vs manual review.",
                ),
            ],
            related_links=[
                "https://www.tractable.ai/auto",
                "https://www.tractable.ai/review",
                "https://www.tractable.ai/resources",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://www.tractable.ai/review",
            site="tractable.ai",
            vendor_id="tractable",
            page_type="product",
            title="Review — Subrogation | Tractable",
            content_markdown=(
                "# Review — Subrogation\n"
                "Tractable Review uses AI to review repair estimates and identify subrogation opportunities, "
                "helping carriers recover costs faster."
            ),
            facts=[],
            related_links=[
                "https://www.tractable.ai/auto",
                "https://www.tractable.ai/property",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://www.tractable.ai/resources",
            site="tractable.ai",
            vendor_id="tractable",
            page_type="case_study",
            title="Resources & Case Studies | Tractable",
            content_markdown=(
                "# Tractable Resources\n"
                "Case studies and resources feature insurers including Ageas, Covéa, and Tokio Marine. "
                "Clients report faster cycle times and improved customer experience from AI photo estimation."
            ),
            facts=[],
            related_links=[
                "https://www.tractable.ai/auto",
                "https://www.tractable.ai/property",
                "https://www.tractable.ai/about-us",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://www.tractable.ai/about-us",
            site="tractable.ai",
            vendor_id="tractable",
            page_type="press_release",
            title="About Tractable",
            content_markdown=(
                "# About Tractable\n"
                "Tractable is a private, VC-backed AI company founded in 2014 and headquartered in London, "
                "UK. Its mission is to make the world's recovery more productive. Tractable is funded by "
                "leading technology investors."
            ),
            facts=[],
            related_links=[
                "https://www.tractable.ai/",
                "https://www.tractable.ai/resources",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://cccis.com/",
            site="cccis.com",
            vendor_id="ccc",
            page_type="product",
            title="CCC Intelligent Solutions — P&C Cloud Platform",
            content_markdown=(
                "# CCC Intelligent Solutions\n"
                "CCC is the P&C cloud platform for the automotive and insurance industries. CCC connects "
                "more than 30,000 businesses and processes millions of transactions, with AI at the core of "
                "claims, estimating, and customer experience."
            ),
            facts=[],
            related_links=[
                "https://cccis.com/solutions/claims/",
                "https://cccis.com/solutions/claims/ccc-impact/",
                "https://cccis.com/solutions/claims/ccc-intelligent-experience/",
                "https://cccis.com/about/",
                "https://cccis.com/newsroom/",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://cccis.com/solutions/claims/",
            site="cccis.com",
            vendor_id="ccc",
            page_type="product",
            title="CCC Claims | CCC Intelligent Solutions",
            content_markdown=(
                "# CCC Claims\n"
                "CCC Claims digitizes the end-to-end claims workflow — first notice of loss through repair "
                "and payment. The platform connects carriers, repairers, and parts suppliers and includes "
                "native estimating with CCC ONE / CCC Estimate. CCC Claims integrates with Guidewire "
                "ClaimCenter and Duck Creek Claims, and offers API integrations with Pegasystems and Insurity."
            ),
            facts=[
                PageFact(
                    fact_id="ccc-claims-native",
                    dimension="claims_system_integration",
                    value="CCC Claims is the native claims platform",
                    note="Native platform with connectors to Guidewire, Duck Creek, Pega, and Insurity.",
                )
            ],
            related_links=[
                "https://cccis.com/solutions/claims/ccc-impact/",
                "https://cccis.com/solutions/claims/ccc-intelligent-experience/",
                "https://cccis.com/",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://cccis.com/solutions/claims/ccc-impact/",
            site="cccis.com",
            vendor_id="ccc",
            page_type="product",
            title="CCC Impact | CCC Intelligent Solutions",
            content_markdown=(
                "# CCC Impact\n"
                "CCC Impact applies AI to claims triage and workflow automation across the claims lifecycle. "
                "Published operational metrics include reduced cycle time and higher straight-through "
                "processing in carrier case studies."
            ),
            facts=[
                PageFact(
                    fact_id="ccc-impact-triage",
                    dimension="triage_accuracy",
                    value="AI-first triage and automation across the claims lifecycle",
                    note="Published operational metrics (cycle time, straight-through processing) in case studies.",
                )
            ],
            related_links=[
                "https://cccis.com/solutions/claims/",
                "https://cccis.com/solutions/claims/ccc-intelligent-experience/",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://cccis.com/solutions/claims/ccc-intelligent-experience/",
            site="cccis.com",
            vendor_id="ccc",
            page_type="product",
            title="CCC Intelligent Experience | CCC Intelligent Solutions",
            content_markdown=(
                "# CCC Intelligent Experience\n"
                "CCC Intelligent Experience delivers an AI assistant for policyholder self-service and triage "
                "across the claims journey, improving first-contact resolution and customer satisfaction."
            ),
            facts=[
                PageFact(
                    fact_id="ccc-ix-triage",
                    dimension="triage_accuracy",
                    value="AI-first policyholder self-service and triage",
                    note="AI assistant across the claims journey.",
                )
            ],
            related_links=[
                "https://cccis.com/solutions/claims/",
                "https://cccis.com/solutions/claims/ccc-impact/",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://cccis.com/about/",
            site="cccis.com",
            vendor_id="ccc",
            page_type="press_release",
            title="About CCC Intelligent Solutions",
            content_markdown=(
                "# About CCC Intelligent Solutions\n"
                "CCC Intelligent Solutions, headquartered in Chicago, IL, was founded in 1980. In July 2024, "
                "Advent International announced an agreement to acquire CCC Intelligent Solutions (private "
                "equity ownership)."
            ),
            facts=[],
            related_links=[
                "https://cccis.com/",
                "https://cccis.com/newsroom/",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://cccis.com/newsroom/",
            site="cccis.com",
            vendor_id="ccc",
            page_type="press_release",
            title="CCC Newsroom | CCC Intelligent Solutions",
            content_markdown=(
                "# CCC Newsroom\n"
                "CCC newsroom: AI announcements, product launches, and published operational metrics from "
                "carrier deployments. Recent announcements cover CCC Impact AI features and the Advent "
                "International acquisition."
            ),
            facts=[],
            related_links=[
                "https://cccis.com/solutions/claims/ccc-impact/",
                "https://cccis.com/about/",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://www.businesswire.com/news/home/20221108005213/en/Tractable-Brings-AI-Photo-Estimation-to-US-Property-Claims/",
            site="businesswire.com",
            vendor_id="tractable",
            page_type="news_analysis",
            title="Tractable Brings AI Photo Estimation to U.S. Property Claims",
            content_markdown=(
                "# Tractable Brings AI Photo Estimation to U.S. Property Claims\n"
                "Tractable announced the expansion of its AI photo estimation to U.S. property claims. The "
                "AI generates estimates that align with Xactimate line items used by U.S. property carriers "
                "and their repair networks."
            ),
            facts=[
                PageFact(
                    fact_id="bw-tractable-xactimate",
                    dimension="xactimate_integration",
                    value="export_compatible",
                    note="Third-party confirmation of Xactimate-compatible estimates.",
                )
            ],
            related_links=[
                "https://www.tractable.ai/property",
                "https://www.tractable.ai/",
            ],
            last_updated="2022-11-08",
        ),
        WebPage(
            url="https://www.insurancejournal.com/news/international/2023/01/05/700000.htm",
            site="insurancejournal.com",
            vendor_id="shift-technology",
            page_type="news_analysis",
            title="Shift Technology Launches Force for AI Claims Decisioning",
            content_markdown=(
                "# Shift Technology Launches Force for AI Claims Decisioning\n"
                "Insurance Journal reports on Shift Technology's Force, an AI claims decisioning product for "
                "triage and automation. The coverage describes Force as AI-driven claims triage with "
                "explainable decisions for P&C carriers."
            ),
            facts=[
                PageFact(
                    fact_id="ij-shift-force",
                    dimension="triage_accuracy",
                    value="Third-party confirmation of Force AI claims decisioning",
                    note="Insurance Journal coverage of Shift's Force launch.",
                )
            ],
            related_links=[
                "https://www.shift-technology.com/products/force/",
                "https://www.shift-technology.com/",
            ],
            last_updated="2023-01-05",
        ),
        WebPage(
            url="https://www.shift-technology.com/contact/",
            site="shift-technology.com",
            vendor_id="shift-technology",
            page_type="pricing",
            title="Contact Shift Technology — Request a Demo",
            content_markdown=(
                "# Contact Shift Technology — Request a Demo\n"
                "Request a demo of Shift Technology's AI decisioning solutions. Pricing is available through "
                "the sales process; complete the form with your name, email, company, and role."
            ),
            facts=[
                PageFact(
                    fact_id="shift-contact-pricing",
                    dimension="pricing",
                    value="per_claim_usage",
                    note="Usage-based per claim/decision; terms via demo.",
                )
            ],
            related_links=[
                "https://www.shift-technology.com/products/",
                "https://www.shift-technology.com/",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://www.tractable.ai/book-a-demo",
            site="tractable.ai",
            vendor_id="tractable",
            page_type="pricing",
            title="Book a Demo | Tractable",
            content_markdown=(
                "# Book a Demo — Tractable\n"
                "Book a demo of Tractable's AI photo estimation and review products. Complete the form with "
                "your name, email, company, and role. Pricing is quoted per claim/estimate through the demo process."
            ),
            facts=[
                PageFact(
                    fact_id="tractable-contact-pricing",
                    dimension="pricing",
                    value="per_claim_usage",
                    note="Usage-based per claim/estimate; terms via demo.",
                )
            ],
            related_links=[
                "https://www.tractable.ai/auto",
                "https://www.tractable.ai/property",
            ],
            last_updated=None,
        ),
        WebPage(
            url="https://cccis.com/contact-us/",
            site="cccis.com",
            vendor_id="ccc",
            page_type="pricing",
            title="Contact CCC Intelligent Solutions",
            content_markdown=(
                "# Contact CCC Intelligent Solutions\n"
                "Contact CCC to discuss AI claims triage, estimating, and the CCC platform. Pricing is "
                "provided through the enterprise sales process; complete the form with your name, email, "
                "company, and role."
            ),
            facts=[
                PageFact(
                    fact_id="ccc-contact-pricing",
                    dimension="pricing",
                    value="platform_fee",
                    note="Enterprise platform subscription with per-transaction components; via contact/demo.",
                )
            ],
            related_links=[
                "https://cccis.com/solutions/claims/",
                "https://cccis.com/",
            ],
            last_updated=None,
        ),
    ]
    return {p.url: p for p in pages}


class MainModel(BaseModel):
    """Top-level state model holding the complete workspace state."""

    current_time: str = Field(default="2026-06-15T09:00:00-05:00", description="Fixed environment clock (America/Chicago)")
    vendors: Dict[str, Vendor] = Field(default_factory=_build_vendors, description="Seeded vendor reference data")
    web_pages: Dict[str, WebPage] = Field(default_factory=_build_web_pages, description="Seeded indexed web corpus")
    notes: Dict[str, VendorNote] = Field(default_factory=dict, description="VendorNotes keyed by note_id")
    demo_requests: Dict[str, DemoRequest] = Field(default_factory=dict, description="DemoRequests keyed by demo_id")
    fetched_pages: List[str] = Field(default_factory=list, description="URLs fetched via fetch_page in the current session")
    note_seq: int = Field(default=1, ge=1, description="Deterministic note-id counter")
    demo_seq: int = Field(default=1, ge=1, description="Deterministic demo-id counter")
    report_seq: int = Field(default=1, ge=1, description="Deterministic report-id counter")
    report_generated: bool = Field(default=False, description="Whether a comparison report has been generated")


DATABASE_SCHEMA = [
    ClaimSystemIntegration,
    PageFact,
    Vendor,
    WebPage,
    SearchResult,
    VendorNote,
    DemoRequest,
    ComparisonRow,
    Comparison,
    ChecklistItem,
    ResearchDashboard,
    MainModel,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class ClaimTriageVendorResearch:
    """Bounded web-research + vendor-evaluation workspace for AI claim triage."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- private helpers -----------------------------------------------------

    @staticmethod
    def _short_name(name: str) -> str:
        if " (" in name:
            return name.split(" (", 1)[0]
        return name

    def _make_snippet(self, page: WebPage, terms: List[str]) -> str:
        content = page.content_markdown
        lower = content.lower()
        best_pos = None
        for t in terms:
            pos = lower.find(t)
            if pos != -1 and (best_pos is None or pos < best_pos):
                best_pos = pos
        if best_pos is None:
            return content[:200]
        start = max(0, best_pos - 80)
        end = min(len(content), start + 220)
        snippet = content[start:end].strip()
        if start > 0:
            snippet = "..." + snippet
        if end < len(content):
            snippet = snippet + "..."
        return snippet

    def _suggest(self, url: str) -> List[dict]:
        path = urlparse(url).path
        tokens = [
            t
            for t in re.split(r"[/_.\-]+", path.lower())
            if t and len(t) > 2 and t not in ("https", "http", "www", "com", "html", "htm", "en")
        ]
        if not tokens:
            tokens = ["claims", "triage"]
        query = " ".join(tokens[:8])
        res = self.web_search(query, max_results=3)
        if isinstance(res, dict) and "error" in res:
            return []
        return res.get("results", [])

    def _is_overdue(self, demo: DemoRequest) -> bool:
        if not demo.follow_up_at:
            return False
        try:
            return _parse(demo.follow_up_at) < _parse(self.config.current_time)
        except ValueError:
            return False

    def _demo_output(self, demo: DemoRequest) -> dict:
        demo.overdue = self._is_overdue(demo)
        return demo.model_dump()

    def _notes_for(self, vendor_id: str, dimension: str) -> List[dict]:
        out = []
        for n in sorted(self.config.notes.values(), key=lambda x: (x.created_at, x.note_id)):
            if n.vendor_id == vendor_id and n.dimension == dimension:
                out.append(n.model_dump())
        return out

    def _notes_for_dimensions(self, vendor_id: str, dims: List[str]) -> List[dict]:
        out = []
        for n in sorted(self.config.notes.values(), key=lambda x: (x.created_at, x.note_id)):
            if n.vendor_id == vendor_id and n.dimension in dims:
                out.append(n.model_dump())
        return out

    def _all_notes_for_vendors(self, vids: List[str]) -> List[dict]:
        out = []
        for n in sorted(self.config.notes.values(), key=lambda x: (x.created_at, x.note_id)):
            if n.vendor_id in vids:
                out.append({"vendor_id": n.vendor_id, "note_id": n.note_id, "finding": n.finding})
        return out

    def _claims_score(self, vendor_id: str) -> int:
        score = 0
        for c in self.config.vendors[vendor_id].claims_system_integrations:
            if (
                c.system in ("Guidewire ClaimCenter", "Duck Creek Claims", "Sapiens")
                and "pre-built" in c.integration_type.lower()
            ):
                score += 1
        return score

    def _xactimate_value(self, v: Vendor) -> str:
        if v.vendor_id == "shift-technology":
            return "None documented (property focus is fraud analytics on claim data)"
        if v.vendor_id == "ccc":
            return "None — proprietary estimating (CCC ONE / CCC Estimate); Xactimate is a Verisk competitor"
        if v.vendor_id == "tractable":
            return "export_compatible — property estimates in Xactimate-compatible line items"
        return v.xactimate_integration

    def _claims_value(self, v: Vendor) -> str:
        prebuilt = []
        native = []
        has_api = False
        for c in v.claims_system_integrations:
            itype = c.integration_type.lower()
            if "pre-built" in itype:
                prebuilt.append(self._short_name(c.system))
            elif "native" in itype:
                native.append(self._short_name(c.system))
            elif "api" in itype or itype == "rest api":
                has_api = True
        parts = []
        if native:
            parts.append("Native platform (" + ", ".join(native) + ")")
        if prebuilt:
            parts.append(", ".join(prebuilt))
        if has_api:
            parts.append("+ API")
        return " + ".join(parts)

    def _pricing_value(self, v: Vendor) -> str:
        if v.pricing_model == "per_claim_usage":
            return "per_claim_usage — not published; via demo"
        if v.pricing_model == "platform_fee":
            return "platform_fee — not published; platform subscription + per-transaction"
        if v.pricing_model == "subscription":
            return "subscription — not published; via demo"
        return "quote_only — price only via sales; no published pricing"

    def _triage_value(self, v: Vendor) -> str:
        if v.vendor_id == "shift-technology":
            return "Force: AI decisioning with explainability; fraud detection with client ROI case studies"
        if v.vendor_id == "tractable":
            return "Photo Estimation: AI on par with human appraisers (company case studies); property triage from photos"
        if v.vendor_id == "ccc":
            return "CCC Impact / IX: AI-first triage with published operational metrics in case studies"
        return v.triage_accuracy_claim

    def _row_evidence(self, dim: str, vids: List[str]) -> List[dict]:
        evidence = []
        for page in sorted(self.config.web_pages.values(), key=lambda p: p.url):
            if page.vendor_id in vids:
                for f in page.facts:
                    if f.dimension == dim:
                        evidence.append(
                            {
                                "vendor_id": page.vendor_id,
                                "fact_id": f.fact_id,
                                "value": f.value,
                                "source_url": page.url,
                            }
                        )
        if dim == "claims_system_integration":
            for vid in vids:
                for c in self.config.vendors[vid].claims_system_integrations:
                    evidence.append(
                        {
                            "vendor_id": vid,
                            "system": c.system,
                            "integration_type": c.integration_type,
                            "source_url": c.source_url,
                        }
                    )
        for n in sorted(self.config.notes.values(), key=lambda x: (x.created_at, x.note_id)):
            if n.vendor_id in vids and n.dimension == dim:
                evidence.append(
                    {
                        "vendor_id": n.vendor_id,
                        "note_id": n.note_id,
                        "finding": n.finding,
                        "source_url": n.source_url,
                    }
                )
        return evidence

    def _build_row(self, dim: str, vids: List[str]) -> dict:
        values = {}
        if dim == "xactimate_integration":
            for vid in vids:
                values[vid] = self._xactimate_value(self.config.vendors[vid])
        elif dim == "claims_system_integration":
            for vid in vids:
                values[vid] = self._claims_value(self.config.vendors[vid])
        elif dim == "pricing":
            for vid in vids:
                values[vid] = self._pricing_value(self.config.vendors[vid])
        elif dim == "triage_accuracy":
            for vid in vids:
                values[vid] = self._triage_value(self.config.vendors[vid])
        else:
            for vid in vids:
                values[vid] = ""
        return {"dimension": dim, "values": values, "evidence": self._row_evidence(dim, vids)}

    def _company_name(self) -> str:
        if self.config.demo_requests:
            d = sorted(self.config.demo_requests.values(), key=lambda x: x.demo_id)[0]
            if d.company_name:
                return d.company_name
        return "Sunbelt Mutual Insurance"

    def _executive_summary(self, vids: List[str]) -> str:
        parts = []
        if "tractable" in vids:
            parts.append("Tractable leads on Xactimate integration (export_compatible)")
        if "ccc" in vids:
            parts.append("CCC offers the deepest native claims workflow")
        if "shift-technology" in vids:
            parts.append("Shift leads on fraud/decisioning breadth")
        if not parts:
            parts.append("No clear leader across the evaluated dimensions")
        return "; ".join(parts) + "."

    def _dimension_rows_markdown(self, rows: List[dict]) -> str:
        lines = []
        for row in rows:
            lines.append(f"### {row['dimension']}")
            lines.append("| vendor | value | evidence |")
            lines.append("|---|---|---|")
            for vid in sorted(row["values"].keys()):
                labels = []
                for e in row["evidence"]:
                    if e.get("vendor_id") == vid:
                        label = e.get("fact_id") or e.get("note_id") or e.get("system") or e.get("value") or "source"
                        labels.append(f"{label} ({e['source_url']})")
                ev = "; ".join(labels) or "—"
                lines.append(f"| {vid} | {row['values'][vid]} | {ev} |")
            lines.append("")
        return "\n".join(lines).strip()

    def _scorecard_section(self, vids: List[str]) -> str:
        x_lines = []
        c_lines = []
        for vid in sorted(vids):
            v = self.config.vendors[vid]
            x_lines.append(f"{vid} {XACTIMATE_SCORES.get(v.xactimate_integration, 0)}")
            c_lines.append(f"{vid} {self._claims_score(vid)}")
        return " | ".join(
            [
                "xactimate: " + ", ".join(x_lines),
                "claims_system_integration: " + ", ".join(c_lines),
                "triage_accuracy: qualitative (mature published claims)",
                "pricing: qualitative (no public pricing)",
            ]
        )

    def _demo_pipeline_section(self, vids: List[str]) -> str:
        parts = []
        for vid in vids:
            v = self.config.vendors[vid]
            demos = sorted(
                [d for d in self.config.demo_requests.values() if d.vendor_id == vid],
                key=lambda d: d.demo_id,
            )
            if not demos:
                parts.append(f"{v.name} demo not yet requested")
                continue
            d = demos[-1]
            if d.status == "scheduled":
                when = d.scheduled_at or d.follow_up_at or ""
                parts.append(f"{v.name} {d.demo_id} scheduled {when[:10]}")
            elif d.status == "requested":
                fu = d.follow_up_at[:10] if d.follow_up_at else "n/a"
                parts.append(f"{v.name} {d.demo_id} requested (follow-up {fu})")
            else:
                parts.append(f"{v.name} {d.demo_id} {d.status}")
        return "; ".join(parts)

    def _appendix_sources(self) -> str:
        urls = sorted(self.config.web_pages.keys())
        lines = [f"{len(urls)} indexed corpus URLs cited per evidence row:"]
        lines.extend("- " + u for u in urls)
        return "\n".join(lines)

    # -- web research ---------------------------------------------------------

    @tool
    def web_search(self, query: str, max_results: int = 10) -> dict:
        """Search the indexed web corpus for pages matching a keyword query.

        Args:
            query: Keyword query over the indexed corpus.
            max_results: Maximum number of result rows to return.

        Returns:
            Dictionary with the query, total result count, and ranked results.
        """
        q = (query or "").strip()
        if not q:
            return {"error": "INVALID_QUERY"}
        terms = [t.lower() for t in q.split() if t]
        if not terms:
            return {"error": "INVALID_QUERY"}
        try:
            max_results = max(1, int(max_results))
        except (TypeError, ValueError):
            max_results = 10
        scored = []
        for page in sorted(self.config.web_pages.values(), key=lambda p: p.url):
            title_l = page.title.lower()
            content_l = page.content_markdown.lower()
            title_hits = sum(1 for t in terms if t in title_l)
            content_hits = sum(1 for t in terms if t in content_l)
            if title_hits > 0 or content_hits > 0:
                scored.append((title_hits, content_hits, page.url, page))
        if not scored:
            return {"error": "NO_RESULTS"}
        scored.sort(key=lambda x: (-x[0], -x[1], x[2]))
        results = []
        for rank, (title_hits, content_hits, url, page) in enumerate(scored[:max_results], start=1):
            results.append(
                {
                    "rank": rank,
                    "title": page.title,
                    "url": page.url,
                    "site": page.site,
                    "snippet": self._make_snippet(page, terms),
                    "page_type": page.page_type,
                    "last_updated": page.last_updated,
                }
            )
        return {"query": query, "total_results": len(scored), "results": results}

    @tool
    def fetch_page(self, url: str) -> dict:
        """Fetch an indexed corpus page and record the fetch for note-source validation.

        Args:
            url: Indexed corpus URL to fetch.

        Returns:
            The page contents with retrieved_at and embedded facts.
        """
        url = (url or "").strip()
        if not url:
            return {"error": "URL_NOT_ALLOWED"}
        host = urlparse(url).netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        if host not in ALLOWED_DOMAINS:
            return {"error": "URL_NOT_ALLOWED"}
        page = self.config.web_pages.get(url)
        if page is None:
            return {"error": "PAGE_NOT_FOUND", "suggested_results": self._suggest(url)}
        if url not in self.config.fetched_pages:
            self.config.fetched_pages.append(url)
        return {
            "url": page.url,
            "site": page.site,
            "vendor_id": page.vendor_id,
            "page_type": page.page_type,
            "title": page.title,
            "retrieved_at": self.config.current_time,
            "content_markdown": page.content_markdown,
            "facts": [f.model_dump() for f in page.facts],
            "related_links": list(page.related_links),
            "last_updated": page.last_updated,
        }

    # -- vendor profiles ------------------------------------------------------

    @tool
    def list_vendors(self) -> dict:
        """List the three seeded vendors as summaries.

        Args:
            None.

        Returns:
            Dictionary with a list of vendor summaries.
        """
        vendors = []
        for vid in VENDOR_ORDER:
            v = self.config.vendors[vid]
            vendors.append(
                {
                    "vendor_id": v.vendor_id,
                    "name": v.name,
                    "hq_location": v.hq_location,
                    "primary_focus": v.primary_focus,
                    "flagship_products": list(v.flagship_products),
                    "demo_request_url": v.demo_request_url,
                }
            )
        return {"vendors": vendors}

    @tool
    def get_vendor(self, vendor_id: str) -> dict:
        """Return the complete seeded Vendor profile.

        Args:
            vendor_id: One of shift-technology, tractable, ccc.

        Returns:
            The full Vendor profile as a dictionary.
        """
        v = self.config.vendors.get(vendor_id)
        if v is None:
            return {"error": "UNKNOWN_VENDOR"}
        return v.model_dump()

    @tool
    def get_vendor_triage_accuracy(self, vendor_id: str) -> dict:
        """Return a vendor's sourced triage-accuracy claim, corpus evidence, and user notes.

        Args:
            vendor_id: One of shift-technology, tractable, ccc.

        Returns:
            Dictionary with the claim, source URL, evidence rows, and user notes.
        """
        v = self.config.vendors.get(vendor_id)
        if v is None:
            return {"error": "UNKNOWN_VENDOR"}
        evidence = []
        for page in sorted(self.config.web_pages.values(), key=lambda p: p.url):
            if page.vendor_id == vendor_id:
                for f in page.facts:
                    if f.dimension == "triage_accuracy":
                        evidence.append(
                            {
                                "fact_id": f.fact_id,
                                "dimension": f.dimension,
                                "value": f.value,
                                "note": f.note,
                                "source_url": page.url,
                            }
                        )
        return {
            "vendor_id": vendor_id,
            "triage_accuracy_claim": v.triage_accuracy_claim,
            "source_url": v.triage_accuracy_source_url,
            "evidence": evidence,
            "user_notes": self._notes_for(vendor_id, "triage_accuracy"),
        }

    @tool
    def get_vendor_integrations(self, vendor_id: str) -> dict:
        """Return a vendor's Xactimate level, claims-system integrations, and notes.

        Args:
            vendor_id: One of shift-technology, tractable, ccc.

        Returns:
            Dictionary with xactimate fields, integration list, and user notes.
        """
        v = self.config.vendors.get(vendor_id)
        if v is None:
            return {"error": "UNKNOWN_VENDOR"}
        return {
            "vendor_id": vendor_id,
            "xactimate_integration": v.xactimate_integration,
            "xactimate_integration_detail": v.xactimate_integration_detail,
            "claims_system_integrations": [c.model_dump() for c in v.claims_system_integrations],
            "user_notes": self._notes_for_dimensions(
                vendor_id, ["xactimate_integration", "claims_system_integration"]
            ),
        }

    @tool
    def get_vendor_pricing(self, vendor_id: str) -> dict:
        """Return a vendor's pricing model, detail, source URL, and user notes.

        Args:
            vendor_id: One of shift-technology, tractable, ccc.

        Returns:
            Dictionary with pricing fields and user notes.
        """
        v = self.config.vendors.get(vendor_id)
        if v is None:
            return {"error": "UNKNOWN_VENDOR"}
        return {
            "vendor_id": vendor_id,
            "pricing_model": v.pricing_model,
            "pricing_detail": v.pricing_detail,
            "pricing_source_url": v.pricing_source_url,
            "user_notes": self._notes_for(vendor_id, "pricing"),
        }

    # -- research notes -------------------------------------------------------

    @tool
    def save_vendor_note(self, vendor_id: str, dimension: str, finding: str, source_url: str) -> dict:
        """Persist a source-cited research finding for one vendor and dimension.

        Args:
            vendor_id: One of shift-technology, tractable, ccc.
            dimension: triage_accuracy, xactimate_integration, claims_system_integration, pricing, or general.
            finding: Finding text to persist.
            source_url: URL previously fetched via fetch_page in this session.

        Returns:
            The created note with note_id and timestamps.
        """
        if vendor_id not in self.config.vendors:
            return {"error": "UNKNOWN_VENDOR"}
        if dimension not in NOTE_DIMENSIONS:
            return {"error": "INVALID_DIMENSION"}
        if not finding or not finding.strip():
            return {"error": "INVALID_FINDING"}
        if source_url not in self.config.fetched_pages:
            return {"error": "SOURCE_NOT_FETCHED"}
        note_id = _note_id_from_seq(self.config.note_seq)
        self.config.note_seq += 1
        now = self.config.current_time
        note = VendorNote(
            note_id=note_id,
            vendor_id=vendor_id,
            dimension=dimension,
            finding=finding.strip(),
            source_url=source_url,
            created_at=now,
            updated_at=now,
        )
        self.config.notes[note_id] = note
        return note.model_dump()

    @tool
    def list_vendor_notes(self, vendor_id: Optional[str] = None, dimension: Optional[str] = None) -> dict:
        """List persisted VendorNotes, optionally filtered by vendor and/or dimension.

        Args:
            vendor_id: Optional vendor filter; null for all vendors.
            dimension: Optional dimension filter; null for all dimensions.

        Returns:
            Dictionary with the matching notes ordered by created_at.
        """
        if vendor_id is not None and vendor_id not in self.config.vendors:
            return {"error": "UNKNOWN_VENDOR"}
        if dimension is not None and dimension not in NOTE_DIMENSIONS:
            return {"error": "INVALID_DIMENSION"}
        notes = []
        for n in sorted(self.config.notes.values(), key=lambda x: (x.created_at, x.note_id)):
            if vendor_id is not None and n.vendor_id != vendor_id:
                continue
            if dimension is not None and n.dimension != dimension:
                continue
            notes.append(n.model_dump())
        return {"notes": notes}

    @tool
    def update_vendor_note(self, note_id: str, finding: str) -> dict:
        """Replace a note's finding text and refresh updated_at.

        Args:
            note_id: Existing note identifier.
            finding: New finding text.

        Returns:
            The updated note.
        """
        note = self.config.notes.get(note_id)
        if note is None:
            return {"error": "NOTE_NOT_FOUND"}
        if not finding or not finding.strip():
            return {"error": "INVALID_FINDING"}
        note.finding = finding.strip()
        note.updated_at = self.config.current_time
        return note.model_dump()

    @tool
    def delete_vendor_note(self, note_id: str) -> dict:
        """Remove a single VendorNote from the workspace.

        Args:
            note_id: Existing note identifier to delete.

        Returns:
            Confirmation with the removed note_id.
        """
        if note_id not in self.config.notes:
            return {"error": "NOTE_NOT_FOUND"}
        del self.config.notes[note_id]
        return {"deleted": True, "note_id": note_id}

    @tool
    def clear_research(self) -> dict:
        """Remove all VendorNotes and reset the fetched-page session set.

        Args:
            None.

        Returns:
            Number of notes removed and confirmation the fetch set was cleared.
        """
        count = len(self.config.notes)
        self.config.notes = {}
        self.config.fetched_pages = []
        return {"notes_removed": count, "fetched_pages_cleared": True}

    # -- demo-request tracker -------------------------------------------------

    @tool
    def request_demo(
        self,
        vendor_id: str,
        contact_name: str,
        contact_email: str,
        company_name: str,
        role: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Create a DemoRequest in requested status for a vendor.

        Args:
            vendor_id: One of shift-technology, tractable, ccc.
            contact_name: Requester name.
            contact_email: Requester email.
            company_name: Requester company.
            role: Requester role (required when the vendor's demo form asks for it).
            notes: Optional free-text notes.

        Returns:
            The created DemoRequest with a validation object.
        """
        v = self.config.vendors.get(vendor_id)
        if v is None:
            return {"error": "UNKNOWN_VENDOR"}
        if not _valid_email(contact_email or ""):
            return {"error": "INVALID_EMAIL"}
        provided = {
            "contact_name": contact_name,
            "contact_email": contact_email,
            "company_name": company_name,
        }
        if role is not None:
            provided["role"] = role
        missing = [f for f in v.demo_form_fields if not provided.get(f)]
        if missing:
            return {"error": "MISSING_FORM_FIELD", "missing_fields": missing}
        for d in self.config.demo_requests.values():
            if d.vendor_id == vendor_id and d.status not in TERMINAL_DEMO_STATUSES:
                return {"error": "OPEN_DEMO_EXISTS"}
        demo_id = "DEMO-2026-%04d" % self.config.demo_seq
        self.config.demo_seq += 1
        now = self.config.current_time
        demo = DemoRequest(
            demo_id=demo_id,
            vendor_id=vendor_id,
            contact_name=contact_name,
            contact_email=contact_email,
            company_name=company_name,
            role=role,
            requested_at=now,
            status="requested",
            scheduled_at=None,
            follow_up_at=_add_business_days(now, 3),
            overdue=False,
            notes=notes or "",
            outcome_notes=None,
        )
        self.config.demo_requests[demo_id] = demo
        out = self._demo_output(demo)
        out["validation"] = {"form_fields": list(v.demo_form_fields), "complete": True}
        return out

    @tool
    def list_demo_requests(self, status: Optional[str] = None, vendor_id: Optional[str] = None) -> dict:
        """List DemoRequests with optional status and vendor filters.

        Args:
            status: Optional status filter; null for all statuses.
            vendor_id: Optional vendor filter; null for all vendors.

        Returns:
            Dictionary with matching demos, each with computed overdue.
        """
        if status is not None and status not in DEMO_STATUSES:
            return {"error": "INVALID_STATUS"}
        if vendor_id is not None and vendor_id not in self.config.vendors:
            return {"error": "UNKNOWN_VENDOR"}
        demos = []
        for d in sorted(self.config.demo_requests.values(), key=lambda x: x.demo_id):
            if status is not None and d.status != status:
                continue
            if vendor_id is not None and d.vendor_id != vendor_id:
                continue
            demos.append(self._demo_output(d))
        return {"demos": demos}

    @tool
    def get_demo_request(self, demo_id: str) -> dict:
        """Return the full record for one DemoRequest.

        Args:
            demo_id: Existing demo identifier.

        Returns:
            The DemoRequest with computed overdue.
        """
        d = self.config.demo_requests.get(demo_id)
        if d is None:
            return {"error": "DEMO_NOT_FOUND"}
        return self._demo_output(d)

    @tool
    def update_demo_request(
        self,
        demo_id: str,
        status: Optional[str] = None,
        scheduled_at: Optional[str] = None,
        follow_up_at: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Advance or override DemoRequest lifecycle fields.

        Args:
            demo_id: Existing demo identifier.
            status: New status; must be a legal next state.
            scheduled_at: Future demo datetime; required when transitioning to scheduled.
            follow_up_at: Override follow-up datetime; auto-computed for the scheduling transition.
            notes: New notes text; null leaves notes unchanged.

        Returns:
            The updated DemoRequest with computed overdue.
        """
        d = self.config.demo_requests.get(demo_id)
        if d is None:
            return {"error": "DEMO_NOT_FOUND"}
        if scheduled_at is not None and not _is_after(scheduled_at, self.config.current_time):
            return {"error": "DATE_IN_PAST"}
        if status is not None:
            if status not in DEMO_STATUSES:
                return {"error": "INVALID_TRANSITION"}
            if status not in LEGAL_TRANSITIONS.get(d.status, []):
                return {"error": "INVALID_TRANSITION"}
            if status == "scheduled" and scheduled_at is None and d.status != "scheduled":
                return {"error": "INVALID_TRANSITION"}
            d.status = status
        if d.status == "scheduled":
            if scheduled_at is not None:
                d.scheduled_at = scheduled_at
                d.follow_up_at = _add_business_days(scheduled_at, 1)
        else:
            if scheduled_at is not None:
                d.scheduled_at = scheduled_at
            if follow_up_at is not None:
                d.follow_up_at = follow_up_at
        if notes is not None:
            d.notes = notes
        return self._demo_output(d)

    @tool
    def cancel_demo_request(self, demo_id: str) -> dict:
        """Move a non-terminal demo request to cancelled status.

        Args:
            demo_id: Existing demo identifier.

        Returns:
            The updated demo.
        """
        d = self.config.demo_requests.get(demo_id)
        if d is None:
            return {"error": "DEMO_NOT_FOUND"}
        if d.status not in ("requested", "scheduling", "scheduled"):
            return {"error": "CANCELLATION_NOT_ALLOWED"}
        d.status = "cancelled"
        return self._demo_output(d)

    @tool
    def record_demo_outcome(self, demo_id: str, outcome: Optional[str] = None, outcome_notes: Optional[str] = None) -> dict:
        """Record a terminal won/lost outcome or set decision_pending after attendance.

        Args:
            demo_id: Existing demo identifier.
            outcome: won, lost, or null to set decision_pending.
            outcome_notes: Free-text outcome notes.

        Returns:
            The updated DemoRequest.
        """
        d = self.config.demo_requests.get(demo_id)
        if d is None:
            return {"error": "DEMO_NOT_FOUND"}
        if d.status not in ("attended", "decision_pending"):
            return {"error": "DEMO_NOT_ATTENDED"}
        if outcome is None:
            d.status = "decision_pending"
            d.follow_up_at = _add_calendar_days(self.config.current_time, 7)
            if outcome_notes is not None:
                d.outcome_notes = outcome_notes
            return self._demo_output(d)
        if outcome not in ("won", "lost"):
            return {"error": "INVALID_OUTCOME"}
        d.status = outcome
        d.follow_up_at = None
        if outcome_notes is not None:
            d.outcome_notes = outcome_notes
        return self._demo_output(d)

    # -- comparison & verification ---------------------------------------------

    @tool
    def compare_vendors(self, vendor_ids: List[str], dimensions: Optional[List[str]] = None) -> dict:
        """Build the side-by-side comparison deliverable across evaluation dimensions.

        Args:
            vendor_ids: At least two vendor_ids.
            dimensions: Subset of triage_accuracy, xactimate_integration, claims_system_integration, pricing.

        Returns:
            The Comparison object as a dictionary.
        """
        if not isinstance(vendor_ids, list) or not vendor_ids:
            return {"error": "TOO_FEW_VENDORS"}
        vids = []
        for vid in vendor_ids:
            if vid not in self.config.vendors:
                return {"error": "UNKNOWN_VENDOR"}
            if vid not in vids:
                vids.append(vid)
        if len(vids) < 2:
            return {"error": "TOO_FEW_VENDORS"}
        if dimensions is None:
            dims = list(COMPARE_DIMENSIONS)
        elif not isinstance(dimensions, list) or not dimensions:
            return {"error": "INVALID_DIMENSION"}
        else:
            dims = []
            for dim in dimensions:
                if dim not in COMPARE_DIMENSIONS:
                    return {"error": "INVALID_DIMENSION"}
                if dim not in dims:
                    dims.append(dim)
        comparison_id = _hash_id("cmp", list(vids) + dims)
        rows = [self._build_row(dim, vids) for dim in dims]
        return {
            "comparison_id": comparison_id,
            "generated_at": self.config.current_time,
            "vendors": [{"vendor_id": vid, "name": self.config.vendors[vid].name} for vid in vids],
            "dimensions": dims,
            "rows": rows,
            "notes": self._all_notes_for_vendors(vids),
        }

    @tool
    def generate_comparison_report(self, vendor_ids: List[str], dimensions: Optional[List[str]] = None) -> dict:
        """Produce the final scorecard deliverable and mark the report as generated.

        Args:
            vendor_ids: At least two vendor_ids.
            dimensions: Optional dimension subset; defaults to all four.

        Returns:
            The report object with sections and content.
        """
        if not isinstance(vendor_ids, list) or not vendor_ids:
            return {"error": "TOO_FEW_VENDORS"}
        vids = []
        for vid in vendor_ids:
            if vid not in self.config.vendors:
                return {"error": "UNKNOWN_VENDOR"}
            if vid not in vids:
                vids.append(vid)
        if len(vids) < 2:
            return {"error": "TOO_FEW_VENDORS"}
        if dimensions is None:
            dims = list(COMPARE_DIMENSIONS)
        elif not isinstance(dimensions, list) or not dimensions:
            return {"error": "INVALID_DIMENSION"}
        else:
            dims = []
            for dim in dimensions:
                if dim not in COMPARE_DIMENSIONS:
                    return {"error": "INVALID_DIMENSION"}
                if dim not in dims:
                    dims.append(dim)
        report_id = "RPT-2026-%03d" % self.config.report_seq
        self.config.report_seq += 1
        self.config.report_generated = True
        generated_at = self.config.current_time
        company = self._company_name()
        title = f"AI Claim-Triage Platform Comparison — {company}"
        cmp_result = self.compare_vendors(vids, dims)
        sections = [
            {"key": "executive_summary", "content": self._executive_summary(vids)},
            {"key": "dimension_rows", "content": self._dimension_rows_markdown(cmp_result["rows"])},
            {"key": "scorecard", "content": self._scorecard_section(vids)},
            {"key": "demo_pipeline", "content": self._demo_pipeline_section(vids)},
            {"key": "appendix_sources", "content": self._appendix_sources()},
        ]
        content = f"{title} | generated {generated_at[:10]}"
        return {
            "report_id": report_id,
            "generated_at": generated_at,
            "title": title,
            "sections": sections,
            "content": content,
        }

    @tool
    def get_research_dashboard(self) -> dict:
        """Return workspace status: note counts, demo pipeline, clock, and readiness.

        Args:
            None.

        Returns:
            The ResearchDashboard object as a dictionary.
        """
        notes_counts = {vid: 0 for vid in VENDOR_ORDER}
        for n in self.config.notes.values():
            if n.vendor_id in notes_counts:
                notes_counts[n.vendor_id] += 1
        demo_counts = {"requested": 0, "scheduled": 0, "overdue": 0, "won": 0, "lost": 0}
        for d in self.config.demo_requests.values():
            if d.status in demo_counts:
                demo_counts[d.status] += 1
            if self._is_overdue(d):
                demo_counts["overdue"] += 1
        checklist = [
            {"item": "vendors_researched", "ok": all(notes_counts[vid] > 0 for vid in VENDOR_ORDER)},
            {"item": "pricing_captured", "ok": any(n.dimension == "pricing" for n in self.config.notes.values())},
            {
                "item": "integration_captured",
                "ok": any(
                    n.dimension in ("xactimate_integration", "claims_system_integration")
                    for n in self.config.notes.values()
                ),
            },
            {"item": "demos_requested", "ok": len(self.config.demo_requests) > 0},
            {"item": "comparison_report_generated", "ok": self.config.report_generated},
        ]
        return {
            "clock": self.config.current_time,
            "notes": notes_counts,
            "demos": demo_counts,
            "checklist": checklist,
        }


TOOL_CLASS = ClaimTriageVendorResearch
