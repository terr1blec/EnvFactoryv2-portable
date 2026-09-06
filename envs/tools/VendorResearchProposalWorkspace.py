"""Vendor-research + proposal-drafting workspace for a P&C insurance carrier.

The analyst researches AI claims-triage vendors (Shift Technology, Tractable, CCC
Intelligent Solutions) with live web search/fetch, saves evidence-backed Findings,
compares vendors on triage accuracy / integration / pricing, and drafts a one-page
DPC business-case proposal anchored to internal Q2 cycle-time and reopen-rate KPIs.
"""

import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional
from urllib.parse import quote, urlparse

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

BASE_TIME = datetime(2025, 7, 8, 0, 0, 0, tzinfo=timezone.utc)

DIMENSIONS = ["triage_accuracy", "integration", "pricing", "deployment", "general"]
VALID_CONFIDENCE = ["high", "medium", "low"]
POSITIONS = ["recommended", "alternative"]
SEEDED_PERIODS = ["Q2 2024", "Q1 2025", "Q2 2025"]
TOTAL_CAP = 550
SEARCH_LIMIT = 30

SECTION_ORDER = [
    "executive_summary",
    "problem_statement",
    "background_and_context",
    "options",
    "implementation_plan",
    "benefits",
    "risks",
    "resourcing_financial_analysis",
    "cost_benefit_analysis",
]

SECTION_CAPS = {
    "executive_summary": 60,
    "problem_statement": 80,
    "background_and_context": 70,
    "options": 80,
    "implementation_plan": 70,
    "benefits": 80,
    "risks": 80,
    "resourcing_financial_analysis": 70,
    "cost_benefit_analysis": 80,
}

REQUIRED_SECTIONS = [
    "executive_summary",
    "problem_statement",
    "options",
    "implementation_plan",
    "benefits",
    "risks",
    "resourcing_financial_analysis",
    "cost_benefit_analysis",
]

DIMENSION_DISPLAY = {
    "triage_accuracy": "Triage accuracy",
    "integration": "Integration",
    "pricing": "Pricing",
    "deployment": "Deployment",
    "general": "General",
}

DIMENSION_ALIASES = {
    "triage_accuracy": "triage_accuracy",
    "triage accuracy": "triage_accuracy",
    "accuracy": "triage_accuracy",
    "integration": "integration",
    "xactimate/claims-system integration": "integration",
    "xactimate integration": "integration",
    "claims-system integration": "integration",
    "claims system integration": "integration",
    "pricing": "pricing",
    "cost": "pricing",
    "deployment": "deployment",
    "general": "general",
}

# ---------------------------------------------------------------------------
# URL constants
# ---------------------------------------------------------------------------

SHIFT_HOME = "https://www.shift-technology.com/"
SHIFT_LAUNCH = "https://www.shift-technology.com/resources/news/shift-technology-launches-shift-claims-to-power-claims-transformation-with-agentic-ai"
SHIFT_ABOUT = "https://www.shift-technology.com/about"
SHIFT_GUIDEWIRE_MARKETPLACE = "https://www.shift-technology.com/resources/news/shift-technologys-force-add-on-for-claimcenter-now-available-in-guidewire-marketplace"
DUCK_SHIFT = "https://www.duckcreek.com/partner/shift-technology/"
CAPTERRA_FORCE = "https://www.capterra.ca/software/162606/force"
GUIDEWIRE_SHIFT_PARTNER = "https://www.guidewire.com/about/press-center/press-releases/20241112/guidewire-names-shift-its-strategic-partner-to-help-mitigate-insurance-fraud"
INSURTECH_SHIFT = "https://www.insurtechinsights.com/new-unicorn-in-town-paris-based-shift-technology-raises-220m-at-a-valuation-of-1b/"
MICROSOFT_SHIFT = "https://www.microsoft.com/en-us/industry/microsoft-in-business/customer-stories/shift-technology"

TRACTABLE_HOME = "https://tractable.ai/"
TRACTABLE_INSURERS = "https://tractable.ai/insurers/"
TRACTABLE_DEMO = "https://tractable.ai/demo-request"
GUIDEWIRE_TRACTABLE = "https://www.guidewire.com/about/press-center/press-releases/20220125/tractable-joins-guidewire-partnerconnect-solution-alliance-ecosystem-to-help"
DUCK_TRACTABLE = "https://www.duckcreek.com/resource/in-the-news/tractable-and-duck-creek-technologies-partner-to-transform-pc-claims-with-industry-leading-ai/"
RDN_AMFAM = "https://www.repairerdrivennews.com/2022/07/13/american-family-to-use-tractable-ai-in-claims-settlement-process/"
CLAIMSPAGES = "https://www.claimspages.com/news/2017/tractable-ai-claims-pilots"
APIS_TRACTABLE = "https://apis.io/providers/tractable/"

CCC_HOME = "https://www.cccis.com/"
CCC_CLAIMS_MGMT = "https://www.cccis.com/insurance-carriers/apd/claims-management"
CCC_ESTIMATING = "https://www.cccis.com/insurance-carriers/apd/claims-estimating"
CCC_2022_AI = "https://www.cccis.com/news-and-insights/posts/auto-insurers-taking-ai-broader-deeper-across-claims-in-2022"
NVIDIA_CCC = "https://resources.nvidia.com/en-us-dgx-cloud/ccc-ai-insurance-claims"
RDN_FIRSTLOOK = "https://www.repairerdrivennews.com/2023/11/08/ccc-first-look-ai-triage"
CCC_ZENDESK = "https://cccis.zendesk.com/hc/en-us/articles/360042511111-total-loss-prediction"
SOFTWAREFINDER = "https://softwarefinder.com/auto-repair-software/ccc-intelligent-solutions"

VERISK_XACTIMATE = "https://www.verisk.com/products/xactimate/"
XACTWARE = "https://www.xactware.com/home/"
HOVER = "https://hover.to/blog/hover-and-verisk-streamline-property-claims-with-new-integration"
LOVELAND = "https://www.lovelandinnovations.com/news/verisk-and-loveland-innovations-integration-streamlines-property-claims-handling/"

VCA = "https://vcasoftware.com/insurance-kpis/"
ASSURED = "https://www.assured.com/blog/claims-cycle-time-benchmarks"
MATTERPORT = "https://matterport.com/blog/claims-cycle-time"
MOXO = "https://www.moxo.com/blog/moxo-claims-templates-kpis"
GIVA = "https://www.givainc.com/blog/ticket-reopen-rate-causes/"
INSURNEST = "https://insurnest.com/blog/reopened-claims-and-adverse-development/"

DPC = "https://www.dpconline.org/digipres/implement-digipres/business-case-toolkit/template-business-case"
PROJECTMANAGER = "https://www.projectmanager.com/blog/business-case-template"
SMARTSHEET = "https://www.smartsheet.com/content/business-case-templates"
RFP_WIKI = "https://rfp.wiki/ai-claims-triage-platforms"

ROBOTS_BLOCKED_URLS = [MICROSOFT_SHIFT]

# ---------------------------------------------------------------------------
# Short source labels used in rendered tables / proposal
# ---------------------------------------------------------------------------

SHORT_SOURCE = {
    SHIFT_HOME: "shift-technology.com",
    SHIFT_LAUNCH: "launch PR, Sep 16 2025",
    SHIFT_ABOUT: "shift-technology.com/about",
    SHIFT_GUIDEWIRE_MARKETPLACE: "Guidewire Marketplace press release",
    DUCK_SHIFT: "duckcreek.com",
    CAPTERRA_FORCE: "Capterra",
    GUIDEWIRE_SHIFT_PARTNER: "Guidewire press release, Nov 12 2024",
    INSURTECH_SHIFT: "insurtechinsights.com",
    MICROSOFT_SHIFT: "Microsoft",
    TRACTABLE_HOME: "tractable.ai",
    TRACTABLE_INSURERS: "tractable.ai/insurers/",
    TRACTABLE_DEMO: "tractable.ai/demo-request",
    GUIDEWIRE_TRACTABLE: "Guidewire press release, Jan 25 2022",
    DUCK_TRACTABLE: "Duck Creek news, Apr 5 2022",
    RDN_AMFAM: "repairerdrivennews.com",
    CLAIMSPAGES: "claimspages.com",
    APIS_TRACTABLE: "apis.io",
    CCC_HOME: "cccis.com",
    CCC_CLAIMS_MGMT: "cccis.com (claims management)",
    CCC_ESTIMATING: "cccis.com (claims estimating)",
    CCC_2022_AI: "cccis.com (2022 AI report)",
    NVIDIA_CCC: "NVIDIA",
    RDN_FIRSTLOOK: "repairerdrivennews.com (Nov 2023)",
    CCC_ZENDESK: "CCCS help center",
    SOFTWAREFINDER: "softwarefinder.com",
    VERISK_XACTIMATE: "verisk.com",
    XACTWARE: "xactware.com",
    HOVER: "hover.to",
    LOVELAND: "lovelandinnovations.com",
    VCA: "vcasoftware.com",
    ASSURED: "assured.com",
    MATTERPORT: "matterport.com",
    MOXO: "moxo.com",
    GIVA: "givainc.com",
    INSURNEST: "insurnest.com",
    DPC: "dpconline.org",
    PROJECTMANAGER: "projectmanager.com",
    SMARTSHEET: "smartsheet.com",
    RFP_WIKI: "rfp.wiki",
}


def _short_source(url: str) -> str:
    """Return a short human label for a known source URL."""
    if url in SHORT_SOURCE:
        return SHORT_SOURCE[url]
    try:
        domain = (urlparse(url).netloc or url).replace("www.", "")
        return domain
    except Exception:
        return url


def _first_domain(text: str) -> str:
    """Extract the first domain-ish token from free text (for metric citations)."""
    m = re.search(r"(?:https?://)?([a-zA-Z0-9.-]+\.[a-zA-Z]{2,})", text)
    return m.group(1).lower() if m else text


def _tokenize(text: str) -> set:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _word_count(text: Optional[str]) -> int:
    if not isinstance(text, str):
        return 0
    return len(text.split())


def _fmt_time(tick: int) -> str:
    return (BASE_TIME + timedelta(seconds=tick)).strftime("%Y-%m-%dT%H:%M:%S") + "Z"


# ---------------------------------------------------------------------------
# Seeded vendor reference data
# ---------------------------------------------------------------------------

VENDOR_DATA: Dict[str, dict] = {
    "shift_technology": {
        "id": "shift_technology",
        "name": "Shift Technology",
        "hq": "Boston & Paris",
        "founded_year": 2014,
        "status": "private",
        "website": SHIFT_HOME,
        "segments": ["fraud", "claims_ops", "underwriting"],
        "products": [
            {
                "name": "Shift Claims",
                "description": "Agentic-AI claims transformation: assess complexity, classify/prioritize/assign, assist & advise handlers, automate tasks (launched Sep 16, 2025)",
                "segment": "claims_ops",
            },
            {
                "name": "Force",
                "description": "Fraud-detection decisioning platform (aka Shift Claims Fraud Detection)",
                "segment": "fraud",
            },
        ],
        "published_impact": [
            {"label": "Claims losses", "value": "3% lower claims losses", "source_url": SHIFT_LAUNCH},
            {"label": "Claims handling speed", "value": "30% faster claims handling", "source_url": SHIFT_LAUNCH},
            {"label": "Automation rate", "value": "60% overall automation rate", "source_url": SHIFT_LAUNCH},
            {"label": "Accuracy", "value": ">99% accuracy in claims assessment", "source_url": SHIFT_LAUNCH},
        ],
        "integration_facts": [
            {
                "system": "Guidewire ClaimCenter",
                "fact": "Force Add-on Ready for Guidewire, available in Guidewire Marketplace; Guidewire named Shift a strategic partner for fraud mitigation Nov 12, 2024",
                "source_url": GUIDEWIRE_SHIFT_PARTNER,
            },
            {
                "system": "Duck Creek",
                "fact": "Duck Creek partner (Shift Claims Fraud Detection)",
                "source_url": DUCK_SHIFT,
            },
            {
                "system": "Xactimate (Verisk)",
                "fact": "No public documentation of a native Xactimate integration",
                "source_url": VERISK_XACTIMATE,
            },
        ],
        "pricing_model": "Not publicly disclosed; enterprise custom quote (Capterra)",
        "triage_accuracy_claims": [
            {
                "claim": ">99% accuracy in claims assessment; agentic AI reviews all claim documentation to evaluate coverage exclusion, liability, damage, injury, subrogation, and litigation exposure",
                "source_url": SHIFT_LAUNCH,
            },
            {
                "claim": "An AI agent classifies the claim and scores it for complexity, urgency or priority, and exposure level",
                "source_url": SHIFT_LAUNCH,
            },
        ],
    },
    "tractable": {
        "id": "tractable",
        "name": "Tractable",
        "hq": "London",
        "founded_year": 2014,
        "status": "private",
        "website": TRACTABLE_HOME,
        "segments": ["auto_apd", "fraud", "claims_ops"],
        "products": [
            {
                "name": "FNOL Triage",
                "description": "Instant claim classification: total loss / repairable / cash settlement",
                "segment": "auto_apd",
            },
            {
                "name": "AI-generated Preliminary Estimate",
                "description": "AI-verified estimates with pre-filled repair costs",
                "segment": "auto_apd",
            },
            {
                "name": "Claim Review",
                "description": "AI fraud/error detection",
                "segment": "fraud",
            },
            {
                "name": "Subrogation",
                "description": "Automated contention reports",
                "segment": "claims_ops",
            },
        ],
        "published_impact": [
            {"label": "Cycle-time reduction", "value": "8 days reduction in cycle times with FNOL Triage", "source_url": TRACTABLE_INSURERS},
            {"label": "Estimate writing time", "value": "50% reduction in estimate writing time", "source_url": TRACTABLE_INSURERS},
            {"label": "Claims reviewed", "value": "70% of claims reviewed without human involvement", "source_url": TRACTABLE_INSURERS},
            {"label": "Contention report time", "value": "50% reduction in time to create a contention report", "source_url": TRACTABLE_INSURERS},
        ],
        "integration_facts": [
            {
                "system": "Guidewire",
                "fact": "Guidewire PartnerConnect Solution Alliance; Ready for Guidewire for AI Review and AI Estimating",
                "source_url": GUIDEWIRE_TRACTABLE,
            },
            {
                "system": "Duck Creek",
                "fact": "Partnership for photo-based auto damage appraisal",
                "source_url": DUCK_TRACTABLE,
            },
            {
                "system": "FNOL/estimatics/claim review",
                "fact": "Flexible desktop and API solutions integrating with FNOL, estimatics, and claim review systems",
                "source_url": TRACTABLE_INSURERS,
            },
            {
                "system": "Xactimate (Verisk)",
                "fact": "No public documentation of a native Xactimate integration",
                "source_url": VERISK_XACTIMATE,
            },
        ],
        "pricing_model": "Not publicly disclosed; demo-gated custom quote (tractable.ai/demo-request)",
        "triage_accuracy_claims": [
            {
                "claim": "Capture FNOL photos to instantly classify claims as total loss, repairable, or cash settlement",
                "source_url": TRACTABLE_INSURERS,
            },
            {
                "claim": "8 days reduction in cycle times with FNOL Triage",
                "source_url": TRACTABLE_INSURERS,
            },
        ],
    },
    "ccc_intelligent_solutions": {
        "id": "ccc_intelligent_solutions",
        "name": "CCC Intelligent Solutions",
        "hq": "Chicago",
        "founded_year": 1980,
        "status": "public Nasdaq: CCCS",
        "website": CCC_HOME,
        "segments": ["auto_apd", "fraud", "claims_ops", "payments"],
        "products": [
            {
                "name": "CCC First Look",
                "description": "Claims triage: AI predictions of repairable vs total loss and primary point of impact from vehicle-damage photos",
                "segment": "auto_apd",
            },
            {
                "name": "CCC Intelligent Estimating",
                "description": "Line-level estimates in seconds; AI-built estimates and parts sourcing",
                "segment": "auto_apd",
            },
            {
                "name": "CCC Advanced Estimating",
                "description": "Advanced estimating capability",
                "segment": "auto_apd",
            },
            {
                "name": "CCC ONE Estimating - IQ",
                "description": "Estimating workflow intelligence",
                "segment": "auto_apd",
            },
        ],
        "published_impact": [
            {
                "label": "Efficiency gains",
                "value": "30% efficiency gains / time savings per estimate for a national insurer",
                "source_url": CCC_ESTIMATING,
            },
            {
                "label": "Estimate speed",
                "value": "Estimates in seconds instead of days",
                "source_url": NVIDIA_CCC,
            },
            {
                "label": "Claims processed",
                "value": "14M+ unique claims processed with advanced AI in 2022",
                "source_url": CCC_2022_AI,
            },
        ],
        "integration_facts": [
            {
                "system": "Own network",
                "fact": "Operates its own network connecting insurers, repairers, OEMs, and parts suppliers",
                "source_url": CCC_HOME,
            },
            {
                "system": "Xactimate (Verisk)",
                "fact": "No public documentation of a native Xactimate integration; Xactimate is Verisk's competing property estimating standard",
                "source_url": VERISK_XACTIMATE,
            },
        ],
        "pricing_model": "Customizable cost according to organization type and needs (softwarefinder.com); public co. (Nasdaq: CCCS)",
        "triage_accuracy_claims": [
            {
                "claim": "First Look predicts repairable vs total loss and primary point of impact from vehicle-damage photos",
                "source_url": CCC_CLAIMS_MGMT,
            },
            {
                "claim": "Estimates in seconds instead of days",
                "source_url": NVIDIA_CCC,
            },
        ],
    },
}

# ---------------------------------------------------------------------------
# Seeded metric reference data
# ---------------------------------------------------------------------------

CYCLE_DEF = "Number of days from first notice of loss (FNOL) to claim closure. Source: vcasoftware.com/insurance-kpis/."
CYCLE_BENCH_SRC = "Industry average; policyholders expect ~11 days (assured.com/blog/claims-cycle-time-benchmarks); typical range 10-30 days (matterport.com/blog/claims-cycle-time)"
REOPEN_DEF = "Share of closed claims that get reopened; indicator of quality of initial investigations. Sources: moxo.com, vcasoftware.com."
REOPEN_BENCH_SRC = "No public insurance standard published; <5% indicates strong resolution quality (givainc.com); reinsurance GL reopen rates 4-11% context (insurnest.com)"

METRIC_DATA: Dict[str, Dict[str, dict]] = {
    "cycle_time_days": {
        "Q2 2024": {
            "name": "cycle_time_days", "period": "Q2 2024", "definition": CYCLE_DEF,
            "carrier_value": 24.8, "benchmark_value": 23.9, "benchmark_source": CYCLE_BENCH_SRC,
            "target": 16.0, "unit": "days",
        },
        "Q1 2025": {
            "name": "cycle_time_days", "period": "Q1 2025", "definition": CYCLE_DEF,
            "carrier_value": 23.1, "benchmark_value": 23.9, "benchmark_source": CYCLE_BENCH_SRC,
            "target": 16.0, "unit": "days",
        },
        "Q2 2025": {
            "name": "cycle_time_days", "period": "Q2 2025", "definition": CYCLE_DEF,
            "carrier_value": 21.6, "benchmark_value": 23.9, "benchmark_source": CYCLE_BENCH_SRC,
            "target": 16.0, "unit": "days",
        },
    },
    "reopen_rate_pct": {
        "Q2 2024": {
            "name": "reopen_rate_pct", "period": "Q2 2024", "definition": REOPEN_DEF,
            "carrier_value": 4.1, "benchmark_value": None, "benchmark_source": REOPEN_BENCH_SRC,
            "target": 2.5, "unit": "%",
        },
        "Q1 2025": {
            "name": "reopen_rate_pct", "period": "Q1 2025", "definition": REOPEN_DEF,
            "carrier_value": 3.8, "benchmark_value": None, "benchmark_source": REOPEN_BENCH_SRC,
            "target": 2.5, "unit": "%",
        },
        "Q2 2025": {
            "name": "reopen_rate_pct", "period": "Q2 2025", "definition": REOPEN_DEF,
            "carrier_value": 3.4, "benchmark_value": None, "benchmark_source": REOPEN_BENCH_SRC,
            "target": 2.5, "unit": "%",
        },
    },
}

# ---------------------------------------------------------------------------
# Known fetchable pages (Jina-Reader-style markdown)
# ---------------------------------------------------------------------------

PAGE_CONTENTS: Dict[str, str] = {
    SHIFT_HOME: """Title: Shift Technology | Agents that transform insurers' most critical workflows
URL Source: https://www.shift-technology.com/
Published Time: 2025-09-16T00:00:00.000Z

# Shift Technology

Discover how Shift Technology empowers insurers' most critical work with AI agents that detect more fraud, streamline claims processing, and transform the insurance lifecycle.""",
    SHIFT_LAUNCH: """Title: Shift Technology Launches Shift Claims to Power Claims Transformation with Agentic AI
URL Source: https://www.shift-technology.com/resources/news/shift-technology-launches-shift-claims-to-power-claims-transformation-with-agentic-ai
Published Time: 2025-09-16T00:00:00.000Z

# Shift Technology Launches Shift Claims to Power Claims Transformation with Agentic AI

**BOSTON & PARIS, September 16, 2025** - Shift Technology, the leading AI platform for insurance, today launched Shift Claims. Powered by agentic artificial intelligence (AI), Shift Claims helps transform claims operations by assessing and prioritizing cases, guiding and assisting claim handlers and automating tasks across the claims lifecycle.

Early adopters of the solution report 3% lower claims losses, 30% faster claims handling, a 60% overall automation rate, and greater than 99% accuracy in claims assessment.

Shift Claims transforms four key areas of claim management:
- **Assess claims complexity:** Agentic AI reviews all claim documentation to evaluate for coverage exclusion, liability, damage, injury, subrogation, and litigation exposure.
- **Classify, prioritize, and assign claims:** An AI agent classifies the claim and scores it for complexity, urgency or priority, and exposure level.
- **Assist and advise claims handlers:** an agent dynamically guides document review, decision-making, communication, negotiation.
- **Automate claims and tasks:** An STP agent automates claims processing and individual tasks.""",
    SHIFT_ABOUT: """Title: About Shift Technology
URL Source: https://www.shift-technology.com/about
Published Time: 2021-05-12T00:00:00.000Z

# About Shift Technology

Shift Technology, headquartered in Boston and Paris, was founded in Paris in 2014. The company has raised $320M as of May 2021, including a Series D of $220M at a valuation of about $1B.""",
    SHIFT_GUIDEWIRE_MARKETPLACE: """Title: Shift Technology's Force Add-on for ClaimCenter Now Available in Guidewire Marketplace
URL Source: https://www.shift-technology.com/resources/news/shift-technologys-force-add-on-for-claimcenter-now-available-in-guidewire-marketplace
Published Time: 2024-11-12T00:00:00.000Z

# Shift Technology's Force Add-on for ClaimCenter Now Available in Guidewire Marketplace

The Force Add-on is Ready for Guidewire and is now available in the Guidewire Marketplace.""",
    DUCK_SHIFT: """Title: Partner: Shift Technology
URL Source: https://www.duckcreek.com/partner/shift-technology/
Published Time: 2024-01-01T00:00:00.000Z

# Partner: Shift Technology

Shift Claims Fraud Detection uses artificial intelligence to effectively identify suspicious claims with a high degree of accuracy.""",
    CAPTERRA_FORCE: """Title: Shift Claims Fraud Detection Pricing, Reviews & Features
URL Source: https://www.capterra.ca/software/162606/force
Published Time: 2023-06-01T00:00:00.000Z

# Shift Claims Fraud Detection (Force)

Our fraud detection solution Force provides a decision-making platform specifically designed for insurance fraud handlers. Pricing is not publicly disclosed; enterprise custom quote.""",
    GUIDEWIRE_SHIFT_PARTNER: """Title: Guidewire Names Shift Technology Its Strategic Partner to Help Mitigate Insurance Fraud
URL Source: https://www.guidewire.com/about/press-center/press-releases/20241112/guidewire-names-shift-its-strategic-partner-to-help-mitigate-insurance-fraud
Published Time: 2024-11-12T00:00:00.000Z

# Guidewire Names Shift Technology Its Strategic Partner

Guidewire has named Shift Technology a strategic partner to help mitigate insurance fraud.""",
    INSURTECH_SHIFT: """Title: New Unicorn in Town: Paris-Based Shift Technology Raises $220M at a Valuation of $1B
URL Source: https://www.insurtechinsights.com/new-unicorn-in-town-paris-based-shift-technology-raises-220m-at-a-valuation-of-1b/
Published Time: 2021-05-13T00:00:00.000Z

# New Unicorn in Town

Paris-based Shift Technology has raised $220M at a valuation of $1B.""",
    MICROSOFT_SHIFT: """Title: Shift Technology Customer Story | Microsoft
URL Source: https://www.microsoft.com/en-us/industry/microsoft-in-business/customer-stories/shift-technology
Published Time: 2023-01-01T00:00:00.000Z

# Shift Technology Customer Story

How Shift Technology uses Microsoft Azure to scale its AI platform for insurers.""",
    TRACTABLE_HOME: """Title: Tractable | AI for Insurance
URL Source: https://tractable.ai/
Published Time: 2024-01-01T00:00:00.000Z

# Tractable

Tractable applies computer vision and AI to auto and property insurance claims.""",
    TRACTABLE_INSURERS: """Title: Tractable | AI for Insurance
URL Source: https://tractable.ai/insurers/
Published Time: 2024-01-01T00:00:00.000Z

# Tractable for Insurers

Capture FNOL photos to instantly classify claims as total loss, repairable, or cash settlement.

- **FNOL Triage:** Instant claim classification - total loss / repairable / cash settlement.
- **AI-generated Preliminary Estimate:** AI-verified estimates with pre-filled repair costs.
- **Claim Review:** AI fraud/error detection.
- **Subrogation:** Automated contention reports.

Results: 8 days reduction in cycle times with FNOL Triage; 50% reduction in estimate writing time; 70% of claims reviewed without human involvement; 50% reduction in time to create a contention report.""",
    TRACTABLE_DEMO: """Title: Request a Demo | Tractable
URL Source: https://tractable.ai/demo-request
Published Time: 2024-01-01T00:00:00.000Z

# Request a Demo

Tractable pricing is not publicly disclosed; it is demo-gated and provided as a custom quote after a demonstration.""",
    GUIDEWIRE_TRACTABLE: """Title: Tractable Joins Guidewire PartnerConnect Solution Alliance Ecosystem to Help Property & Casualty Insurers Reduce Claims Cycle Time
URL Source: https://www.guidewire.com/about/press-center/press-releases/20220125/tractable-joins-guidewire-partnerconnect-solution-alliance-ecosystem-to-help
Published Time: 2022-01-25T00:00:00.000Z

# Tractable Joins Guidewire PartnerConnect

Tractable has joined the Guidewire PartnerConnect Solution Alliance ecosystem. Its AI Review and AI Estimating solutions are Ready for Guidewire.""",
    DUCK_TRACTABLE: """Title: Tractable and Duck Creek Technologies Partner to Transform P&C Claims with Industry-Leading AI
URL Source: https://www.duckcreek.com/resource/in-the-news/tractable-and-duck-creek-technologies-partner-to-transform-pc-claims-with-industry-leading-ai/
Published Time: 2022-04-05T00:00:00.000Z

# Tractable and Duck Creek Technologies Partner

Tractable and Duck Creek Technologies have partnered to enable photo-based auto damage appraisal within Duck Creek Claims.""",
    RDN_AMFAM: """Title: American Family to Use Tractable AI in Claims Settlement Process
URL Source: https://www.repairerdrivennews.com/2022/07/13/american-family-to-use-tractable-ai-in-claims-settlement-process/
Published Time: 2022-07-13T00:00:00.000Z

# American Family to Use Tractable AI

American Family will use Tractable's AI for subrogation and claims settlement.""",
    CLAIMSPAGES: """Title: Tractable Pilots AI Claims Triage with Insurers (2017)
URL Source: https://www.claimspages.com/news/2017/tractable-ai-claims-pilots
Published Time: 2017-06-01T00:00:00.000Z

# Tractable Pilots

Tractable ran early pilots applying AI to auto damage assessment and claim triage.""",
    APIS_TRACTABLE: """Title: Tractable API Provider
URL Source: https://apis.io/providers/tractable/
Published Time: 2023-01-01T00:00:00.000Z

# Tractable API

Tractable offers API solutions for integrating AI damage assessment into FNOL, estimatics, and claim review systems.""",
    CCC_HOME: """Title: CCC Intelligent Solutions | Leading SaaS Platform for the P&C Insurance Economy
URL Source: https://www.cccis.com/
Published Time: 2024-01-01T00:00:00.000Z

# CCC Intelligent Solutions

CCC operates its own network connecting insurers, repairers, OEMs, and parts suppliers across the P&C insurance economy.""",
    CCC_CLAIMS_MGMT: """Title: CCC First Look | Claims Management
URL Source: https://www.cccis.com/insurance-carriers/apd/claims-management
Published Time: 2024-01-01T00:00:00.000Z

# CCC First Look

CCC First Look provides AI-powered claims triage: predictions of repairable vs total loss and primary point of impact from vehicle-damage photos.""",
    CCC_ESTIMATING: """Title: CCC Intelligent Estimating | Claims Estimating
URL Source: https://www.cccis.com/insurance-carriers/apd/claims-estimating
Published Time: 2024-01-01T00:00:00.000Z

# CCC Intelligent Estimating

CCC Intelligent Estimating delivers line-level estimates in seconds using AI-built estimates and parts sourcing. A national insurer reported 30% efficiency gains and time savings per estimate.""",
    CCC_2022_AI: """Title: Auto Insurers Taking AI Broader, Deeper Across Claims in 2022
URL Source: https://www.cccis.com/news-and-insights/posts/auto-insurers-taking-ai-broader-deeper-across-claims-in-2022
Published Time: 2022-03-01T00:00:00.000Z

# Auto Insurers Taking AI Broader, Deeper Across Claims

CCC processed 14M+ unique claims with advanced AI in 2022.""",
    NVIDIA_CCC: """Title: CCC AI for Insurance Claims | NVIDIA
URL Source: https://resources.nvidia.com/en-us-dgx-cloud/ccc-ai-insurance-claims
Published Time: 2023-01-01T00:00:00.000Z

# CCC AI for Insurance Claims

CCC delivers estimates in seconds instead of days using AI on NVIDIA DGX Cloud.""",
    RDN_FIRSTLOOK: """Title: CCC First Look Aims AI at Auto Claims Triage
URL Source: https://www.repairerdrivennews.com/2023/11/08/ccc-first-look-ai-triage
Published Time: 2023-11-08T00:00:00.000Z

# CCC First Look

CCC First Look applies AI to predict repairable vs total loss and primary point of impact from photos at intake.""",
    CCC_ZENDESK: """Title: Total Loss Prediction | CCC Help Center
URL Source: https://cccis.zendesk.com/hc/en-us/articles/360042511111-total-loss-prediction
Published Time: 2023-01-01T00:00:00.000Z

# Total Loss Prediction

CCC First Look includes AI predictions for total loss determination from vehicle-damage photos.""",
    SOFTWAREFINDER: """Title: CCC Intelligent Solutions Pricing
URL Source: https://softwarefinder.com/auto-repair-software/ccc-intelligent-solutions
Published Time: 2023-01-01T00:00:00.000Z

# CCC Intelligent Solutions Pricing

Cost is customizable according to your organization's type and needs.""",
    VERISK_XACTIMATE: """Title: Xactimate | Verisk
URL Source: https://www.verisk.com/products/xactimate/
Published Time: 2024-01-01T00:00:00.000Z

# Xactimate

Xactimate is Verisk's property-claims estimating software, part of Verisk Property & Restoration Solutions (Xactware).""",
    XACTWARE: """Title: Xactware | Verisk
URL Source: https://www.xactware.com/home/
Published Time: 2024-01-01T00:00:00.000Z

# Xactware

Xactware, a Verisk business, provides Xactimate and XactAnalysis, the network for exchanging property estimates.""",
    HOVER: """Title: HOVER and Verisk Streamline Property Claims with New Integration
URL Source: https://hover.to/blog/hover-and-verisk-streamline-property-claims-with-new-integration
Published Time: 2022-03-02T00:00:00.000Z

# HOVER and Verisk

HOVER measurement models can be imported into Xactimate and XactAnalysis, streamlining property claims.""",
    LOVELAND: """Title: Verisk and Loveland Innovations Integration Streamlines Property Claims Handling
URL Source: https://www.lovelandinnovations.com/news/verisk-and-loveland-innovations-integration-streamlines-property-claims-handling/
Published Time: 2022-06-01T00:00:00.000Z

# Verisk and Loveland Innovations

Loveland Innovations IMGING 3D models and property data can be brought into Xactimate and XactAnalysis.""",
    VCA: """Title: Insurance KPIs | VCA Software
URL Source: https://vcasoftware.com/insurance-kpis/
Published Time: 2024-01-01T00:00:00.000Z

# Insurance KPIs

Number of days from first notice of loss (FNOL) to claim closure is a core claims cycle-time KPI.""",
    ASSURED: """Title: Claims Cycle Time Benchmarks
URL Source: https://www.assured.com/blog/claims-cycle-time-benchmarks
Published Time: 2024-01-01T00:00:00.000Z

# Claims Cycle Time Benchmarks

Policyholders expect claims to be resolved in about 11 days; the industry average cycle time is 23.9 days.""",
    MATTERPORT: """Title: Claims Cycle Time: What It Is and How to Improve It
URL Source: https://matterport.com/blog/claims-cycle-time
Published Time: 2024-01-01T00:00:00.000Z

# Claims Cycle Time

Typical claims cycle times range from 10 to 30 days; one study reported an average of 32.4 days.""",
    MOXO: """Title: Moxo Claims Templates and KPIs
URL Source: https://www.moxo.com/blog/moxo-claims-templates-kpis
Published Time: 2024-01-01T00:00:00.000Z

# Moxo Claims KPIs

Reopen rate - the share of closed claims that get reopened - is an indicator of the quality of initial investigations.""",
    GIVA: """Title: Ticket Reopen Rate: Causes and Benchmarks
URL Source: https://www.givainc.com/blog/ticket-reopen-rate-causes/
Published Time: 2024-01-01T00:00:00.000Z

# Ticket Reopen Rate

A reopen rate below 5% indicates strong resolution quality; rates above 10% warrant investigation.""",
    INSURNEST: """Title: Reopened Claims and Adverse Development
URL Source: https://insurnest.com/blog/reopened-claims-and-adverse-development/
Published Time: 2024-01-01T00:00:00.000Z

# Reopened Claims

Reinsurance general liability reopen rates range from 4% to 11%.""",
    DPC: """Title: Template Business Case | DPC Business Case Toolkit
URL Source: https://www.dpconline.org/digipres/implement-digipres/business-case-toolkit/template-business-case
Published Time: 2024-01-01T00:00:00.000Z

# Template Business Case

The DPC business-case template has nine sections: Executive Summary, Problem Statement, Background and Context, Options, Implementation Plan, Benefits, Risks, Resourcing/Financial Analysis, and Cost/Benefit Analysis.""",
    PROJECTMANAGER: """Title: Business Case Template | ProjectManager
URL Source: https://www.projectmanager.com/blog/business-case-template
Published Time: 2024-01-01T00:00:00.000Z

# Business Case Template

A one-page business case should fit a single page, with each section concise and evidence-backed.""",
    SMARTSHEET: """Title: Business Case Templates | Smartsheet
URL Source: https://www.smartsheet.com/content/business-case-templates
Published Time: 2024-01-01T00:00:00.000Z

# Business Case Templates

Smartsheet provides one-page business case templates with word-budget guidance.""",
    RFP_WIKI: """Title: AI Claims Triage Platform Comparison
URL Source: https://rfp.wiki/ai-claims-triage-platforms
Published Time: 2024-01-01T00:00:00.000Z

# AI Claims Triage Platforms

A comparison of AI claims-triage vendors including Shift Technology, Tractable, and CCC Intelligent Solutions on triage accuracy, integration, and pricing.""",
}

# ---------------------------------------------------------------------------
# Seeded canonical search index (SerpAPI-shaped organic results)
# ---------------------------------------------------------------------------

SEARCH_INDEX: Dict[str, dict] = {
    "Shift Technology AI claims triage": {
        "total_results": "3,100,000",
        "results": [
            {
                "title": "Shift Technology | Agents that transform insurers' most critical workflows",
                "link": SHIFT_HOME,
                "displayed_link": "https://www.shift-technology.com",
                "snippet": "Discover how Shift Technology empowers insurers' most critical work with AI agents that detect more fraud, streamline claims processing, ...",
                "snippet_highlighted_words": ["Shift Technology"],
                "about_this_result": {
                    "source": {
                        "description": "Shift Technology is an AI platform for insurance...",
                        "security": "secure",
                        "icon": "...",
                    }
                },
                "source": "Shift Technology",
            },
            {
                "title": "Shift Technology Launches Shift Claims to Power Claims Transformation with Agentic AI",
                "link": SHIFT_LAUNCH,
                "displayed_link": "https://www.shift-technology.com \u203a resources \u203a news",
                "snippet": "New Solution Helps Insurers Reduce Claims Leakage, Speed Resolution, and Improve Customer Satisfaction... early adopters report 3% lower claims losses, 30% faster claims handling, a 60% overall automation rate, and greater than 99% accuracy in claims assessment.",
                "snippet_highlighted_words": ["Shift Claims"],
                "date": "Sep 16, 2025",
                "source": "Shift Technology",
            },
            {
                "title": "Partner: Shift Technology",
                "link": DUCK_SHIFT,
                "displayed_link": "https://www.duckcreek.com \u203a partner",
                "snippet": "Shift Claims Fraud Detection uses artificial intelligence to effectively identify suspicious claims with a high degree of accuracy.",
                "snippet_highlighted_words": ["Shift Technology"],
                "source": "Duck Creek Technologies",
            },
            {
                "title": "Shift Claims Fraud Detection Pricing, Reviews & Features",
                "link": CAPTERRA_FORCE,
                "displayed_link": "https://www.capterra.ca \u203a software",
                "snippet": "Our fraud detection solution Force provides a decision-making platform specifically designed for insurance fraud handlers...",
                "snippet_highlighted_words": [],
                "source": "Capterra",
            },
            {
                "title": "Shift Technology Customer Story | Microsoft",
                "link": MICROSOFT_SHIFT,
                "displayed_link": "https://www.microsoft.com \u203a ...",
                "snippet": "How Shift Technology uses Microsoft Azure to scale its AI platform for insurers.",
                "snippet_highlighted_words": ["Shift Technology"],
                "source": "Microsoft",
            },
            {
                "title": "Guidewire Names Shift Technology Its Strategic Partner to Help Mitigate Insurance Fraud",
                "link": GUIDEWIRE_SHIFT_PARTNER,
                "displayed_link": "https://www.guidewire.com \u203a press-center",
                "snippet": "Guidewire has named Shift Technology a strategic partner to help mitigate insurance fraud.",
                "snippet_highlighted_words": ["Shift Technology"],
                "date": "Nov 12, 2024",
                "source": "Guidewire",
            },
        ],
    },
    "Shift Technology Shift Claims launch": {
        "total_results": "412,000",
        "results": [
            {
                "title": "Shift Technology Launches Shift Claims to Power Claims Transformation with Agentic AI",
                "link": SHIFT_LAUNCH,
                "displayed_link": "https://www.shift-technology.com \u203a resources \u203a news",
                "snippet": "New Solution Helps Insurers Reduce Claims Leakage, Speed Resolution, and Improve Customer Satisfaction... early adopters report 3% lower claims losses, 30% faster claims handling, a 60% overall automation rate, and greater than 99% accuracy in claims assessment.",
                "snippet_highlighted_words": ["Shift Claims"],
                "date": "Sep 16, 2025",
                "source": "Shift Technology",
            },
            {
                "title": "Shift Technology | Agents that transform insurers' most critical workflows",
                "link": SHIFT_HOME,
                "displayed_link": "https://www.shift-technology.com",
                "snippet": "Discover how Shift Technology empowers insurers' most critical work with AI agents that detect more fraud, streamline claims processing, ...",
                "snippet_highlighted_words": ["Shift Technology"],
                "source": "Shift Technology",
            },
            {
                "title": "New Unicorn in Town: Paris-Based Shift Technology Raises $220M at a Valuation of $1B",
                "link": INSURTECH_SHIFT,
                "displayed_link": "https://www.insurtechinsights.com",
                "snippet": "Paris-based Shift Technology has raised $220M at a valuation of $1B.",
                "snippet_highlighted_words": ["Shift Technology"],
                "date": "May 13, 2021",
                "source": "Insurtech Insights",
            },
            {
                "title": "Shift Technology's Force Add-on for ClaimCenter Now Available in Guidewire Marketplace",
                "link": SHIFT_GUIDEWIRE_MARKETPLACE,
                "displayed_link": "https://www.shift-technology.com \u203a resources \u203a news",
                "snippet": "The Force Add-on is Ready for Guidewire and is now available in the Guidewire Marketplace.",
                "snippet_highlighted_words": ["Force", "Guidewire"],
                "source": "Shift Technology",
            },
        ],
    },
    "Shift Technology Force fraud detection": {
        "total_results": "318,000",
        "results": [
            {
                "title": "Shift Claims Fraud Detection Pricing, Reviews & Features",
                "link": CAPTERRA_FORCE,
                "displayed_link": "https://www.capterra.ca \u203a software",
                "snippet": "Our fraud detection solution Force provides a decision-making platform specifically designed for insurance fraud handlers...",
                "snippet_highlighted_words": ["Force"],
                "source": "Capterra",
            },
            {
                "title": "Partner: Shift Technology",
                "link": DUCK_SHIFT,
                "displayed_link": "https://www.duckcreek.com \u203a partner",
                "snippet": "Shift Claims Fraud Detection uses artificial intelligence to effectively identify suspicious claims with a high degree of accuracy.",
                "snippet_highlighted_words": ["Fraud Detection"],
                "source": "Duck Creek Technologies",
            },
            {
                "title": "Shift Technology's Force Add-on for ClaimCenter Now Available in Guidewire Marketplace",
                "link": SHIFT_GUIDEWIRE_MARKETPLACE,
                "displayed_link": "https://www.shift-technology.com \u203a resources \u203a news",
                "snippet": "The Force Add-on is Ready for Guidewire and is now available in the Guidewire Marketplace.",
                "snippet_highlighted_words": ["Force", "Guidewire"],
                "source": "Shift Technology",
            },
        ],
    },
    "Tractable AI triage": {
        "total_results": "890,000",
        "results": [
            {
                "title": "Tractable | AI for Insurance",
                "link": TRACTABLE_INSURERS,
                "displayed_link": "https://tractable.ai \u203a insurers",
                "snippet": "Capture FNOL photos to instantly classify claims as total loss, repairable, or cash settlement. 8 days reduction in cycle times with FNOL Triage.",
                "snippet_highlighted_words": ["FNOL", "Triage"],
                "source": "Tractable",
            },
            {
                "title": "Tractable Pilots AI Claims Triage with Insurers (2017)",
                "link": CLAIMSPAGES,
                "displayed_link": "https://www.claimspages.com",
                "snippet": "Tractable ran early pilots applying AI to auto damage assessment and claim triage.",
                "snippet_highlighted_words": ["Tractable", "triage"],
                "date": "2017",
                "source": "Claims Pages",
            },
            {
                "title": "Tractable API Provider",
                "link": APIS_TRACTABLE,
                "displayed_link": "https://apis.io \u203a providers",
                "snippet": "Tractable offers API solutions for integrating AI damage assessment into FNOL, estimatics, and claim review systems.",
                "snippet_highlighted_words": ["Tractable"],
                "source": "APIs.io",
            },
            {
                "title": "American Family to Use Tractable AI in Claims Settlement Process",
                "link": RDN_AMFAM,
                "displayed_link": "https://www.repairerdrivennews.com",
                "snippet": "American Family will use Tractable's AI for subrogation and claims settlement.",
                "snippet_highlighted_words": ["Tractable"],
                "date": "Jul 13, 2022",
                "source": "Repairer Driven News",
            },
        ],
    },
    "Tractable Guidewire Duck Creek": {
        "total_results": "148,000",
        "results": [
            {
                "title": "Tractable Joins Guidewire PartnerConnect Solution Alliance Ecosystem to Help Property & Casualty Insurers Reduce Claims Cycle Time",
                "link": GUIDEWIRE_TRACTABLE,
                "displayed_link": "https://www.guidewire.com \u203a press-center",
                "snippet": "Tractable's AI Review and AI Estimating are Ready for Guidewire.",
                "snippet_highlighted_words": ["Tractable", "Guidewire"],
                "date": "Jan 25, 2022",
                "source": "Guidewire",
            },
            {
                "title": "Tractable and Duck Creek Technologies Partner to Transform P&C Claims with Industry-Leading AI",
                "link": DUCK_TRACTABLE,
                "displayed_link": "https://www.duckcreek.com \u203a in-the-news",
                "snippet": "Partnership for photo-based auto damage appraisal within Duck Creek Claims.",
                "snippet_highlighted_words": ["Tractable", "Duck Creek"],
                "date": "Apr 5, 2022",
                "source": "Duck Creek Technologies",
            },
            {
                "title": "Tractable | AI for Insurance",
                "link": TRACTABLE_INSURERS,
                "displayed_link": "https://tractable.ai \u203a insurers",
                "snippet": "Flexible desktop and API solutions integrating with FNOL, estimatics, and claim review systems.",
                "snippet_highlighted_words": ["Tractable"],
                "source": "Tractable",
            },
        ],
    },
    "CCC Intelligent Estimating": {
        "total_results": "2,400,000",
        "results": [
            {
                "title": "CCC Intelligent Estimating | Claims Estimating",
                "link": CCC_ESTIMATING,
                "displayed_link": "https://www.cccis.com \u203a insurance-carriers \u203a apd",
                "snippet": "AI-built estimates in seconds; a national insurer reported 30% efficiency gains and time savings per estimate.",
                "snippet_highlighted_words": ["CCC", "Estimating"],
                "source": "CCC Intelligent Solutions",
            },
            {
                "title": "CCC AI for Insurance Claims | NVIDIA",
                "link": NVIDIA_CCC,
                "displayed_link": "https://resources.nvidia.com",
                "snippet": "CCC delivers estimates in seconds instead of days using AI.",
                "snippet_highlighted_words": ["CCC"],
                "source": "NVIDIA",
            },
            {
                "title": "CCC First Look Aims AI at Auto Claims Triage",
                "link": RDN_FIRSTLOOK,
                "displayed_link": "https://www.repairerdrivennews.com",
                "snippet": "CCC First Look applies AI to predict repairable vs total loss from photos at intake.",
                "snippet_highlighted_words": ["CCC First Look"],
                "date": "Nov 8, 2023",
                "source": "Repairer Driven News",
            },
            {
                "title": "Auto Insurers Taking AI Broader, Deeper Across Claims in 2022",
                "link": CCC_2022_AI,
                "displayed_link": "https://www.cccis.com \u203a news-and-insights",
                "snippet": "CCC processed 14M+ unique claims with advanced AI in 2022.",
                "snippet_highlighted_words": ["CCC"],
                "date": "2022",
                "source": "CCC Intelligent Solutions",
            },
        ],
    },
    "CCC First Look": {
        "total_results": "1,050,000",
        "results": [
            {
                "title": "CCC First Look | Claims Management",
                "link": CCC_CLAIMS_MGMT,
                "displayed_link": "https://www.cccis.com \u203a insurance-carriers \u203a apd",
                "snippet": "AI predictions of repairable vs total loss and primary point of impact from vehicle-damage photos.",
                "snippet_highlighted_words": ["CCC First Look"],
                "source": "CCC Intelligent Solutions",
            },
            {
                "title": "Total Loss Prediction | CCC Help Center",
                "link": CCC_ZENDESK,
                "displayed_link": "https://cccis.zendesk.com",
                "snippet": "CCC First Look includes AI predictions for total loss determination from vehicle-damage photos.",
                "snippet_highlighted_words": ["Total Loss"],
                "source": "CCC Help Center",
            },
            {
                "title": "CCC First Look Aims AI at Auto Claims Triage",
                "link": RDN_FIRSTLOOK,
                "displayed_link": "https://www.repairerdrivennews.com",
                "snippet": "CCC First Look applies AI to predict repairable vs total loss from photos at intake.",
                "snippet_highlighted_words": ["CCC First Look"],
                "date": "Nov 8, 2023",
                "source": "Repairer Driven News",
            },
        ],
    },
    "Xactimate Verisk integration": {
        "total_results": "530,000",
        "results": [
            {
                "title": "Xactimate | Verisk",
                "link": VERISK_XACTIMATE,
                "displayed_link": "https://www.verisk.com \u203a products",
                "snippet": "Xactimate is Verisk's property-claims estimating software.",
                "snippet_highlighted_words": ["Xactimate"],
                "source": "Verisk",
            },
            {
                "title": "HOVER and Verisk Streamline Property Claims with New Integration",
                "link": HOVER,
                "displayed_link": "https://hover.to \u203a blog",
                "snippet": "HOVER measurement models can be imported into Xactimate and XactAnalysis.",
                "snippet_highlighted_words": ["Verisk", "Xactimate"],
                "date": "Mar 2022",
                "source": "HOVER",
            },
            {
                "title": "Verisk and Loveland Innovations Integration Streamlines Property Claims Handling",
                "link": LOVELAND,
                "displayed_link": "https://www.lovelandinnovations.com \u203a news",
                "snippet": "Loveland IMGING 3D models and property data can be brought into Xactimate and XactAnalysis.",
                "snippet_highlighted_words": ["Verisk", "Loveland"],
                "date": "Jun 2022",
                "source": "Loveland Innovations",
            },
            {
                "title": "Xactware | Verisk",
                "link": XACTWARE,
                "displayed_link": "https://www.xactware.com",
                "snippet": "Xactware provides Xactimate and XactAnalysis for property estimating.",
                "snippet_highlighted_words": ["Xactware"],
                "source": "Xactware",
            },
        ],
    },
    "claims cycle time benchmark": {
        "total_results": "3,900,000",
        "results": [
            {
                "title": "Claims Cycle Time Benchmarks",
                "link": ASSURED,
                "displayed_link": "https://www.assured.com \u203a blog",
                "snippet": "Policyholders expect claims to be resolved in about 11 days; the industry average cycle time is 23.9 days.",
                "snippet_highlighted_words": ["cycle time"],
                "source": "Assured",
            },
            {
                "title": "Claims Cycle Time: What It Is and How to Improve It",
                "link": MATTERPORT,
                "displayed_link": "https://matterport.com \u203a blog",
                "snippet": "Typical claims cycle times range from 10 to 30 days; one study reported 32.4 days.",
                "snippet_highlighted_words": ["cycle time"],
                "source": "Matterport",
            },
            {
                "title": "Insurance KPIs | VCA Software",
                "link": VCA,
                "displayed_link": "https://vcasoftware.com \u203a insurance-kpis",
                "snippet": "Number of days from FNOL to claim closure is a core claims cycle-time KPI.",
                "snippet_highlighted_words": ["cycle-time"],
                "source": "VCA Software",
            },
        ],
    },
    "reopen rate claims": {
        "total_results": "620,000",
        "results": [
            {
                "title": "Moxo Claims Templates and KPIs",
                "link": MOXO,
                "displayed_link": "https://www.moxo.com \u203a blog",
                "snippet": "Reopen rate - the share of closed claims that get reopened - is an indicator of the quality of initial investigations.",
                "snippet_highlighted_words": ["reopen rate"],
                "source": "Moxo",
            },
            {
                "title": "Insurance KPIs | VCA Software",
                "link": VCA,
                "displayed_link": "https://vcasoftware.com \u203a insurance-kpis",
                "snippet": "Claims KPIs include cycle time and reopen rate.",
                "snippet_highlighted_words": ["reopen rate"],
                "source": "VCA Software",
            },
            {
                "title": "Reopened Claims and Adverse Development",
                "link": INSURNEST,
                "displayed_link": "https://insurnest.com \u203a blog",
                "snippet": "Reinsurance general liability reopen rates range from 4% to 11%.",
                "snippet_highlighted_words": ["reopen"],
                "source": "InsurNest",
            },
            {
                "title": "Ticket Reopen Rate: Causes and Benchmarks",
                "link": GIVA,
                "displayed_link": "https://www.givainc.com \u203a blog",
                "snippet": "A reopen rate below 5% indicates strong resolution quality.",
                "snippet_highlighted_words": ["reopen rate"],
                "source": "Giva",
            },
        ],
    },
    "AI claims triage pricing": {
        "total_results": "310,000",
        "results": [
            {
                "title": "CCC Intelligent Solutions Pricing",
                "link": SOFTWAREFINDER,
                "displayed_link": "https://softwarefinder.com",
                "snippet": "Cost is customizable according to your organization's type and needs.",
                "snippet_highlighted_words": ["pricing"],
                "source": "Software Finder",
            },
            {
                "title": "AI Claims Triage Platform Comparison",
                "link": RFP_WIKI,
                "displayed_link": "https://rfp.wiki",
                "snippet": "A comparison of AI claims-triage vendors including Shift Technology, Tractable, and CCC Intelligent Solutions.",
                "snippet_highlighted_words": ["claims-triage"],
                "source": "RFP Wiki",
            },
            {
                "title": "Shift Claims Fraud Detection Pricing, Reviews & Features",
                "link": CAPTERRA_FORCE,
                "displayed_link": "https://www.capterra.ca \u203a software",
                "snippet": "Force provides a decision-making platform for insurance fraud handlers; enterprise custom quote.",
                "snippet_highlighted_words": ["pricing"],
                "source": "Capterra",
            },
            {
                "title": "Request a Demo | Tractable",
                "link": TRACTABLE_DEMO,
                "displayed_link": "https://tractable.ai \u203a demo-request",
                "snippet": "Tractable pricing is demo-gated; custom quote after a demonstration.",
                "snippet_highlighted_words": ["demo"],
                "source": "Tractable",
            },
        ],
    },
    "one page business case template": {
        "total_results": "18,000,000",
        "results": [
            {
                "title": "Template Business Case | DPC Business Case Toolkit",
                "link": DPC,
                "displayed_link": "https://www.dpconline.org",
                "snippet": "The DPC business-case template has nine sections for building a one-page business case.",
                "snippet_highlighted_words": ["business case", "template"],
                "source": "Digital Preservation Coalition",
            },
            {
                "title": "Business Case Template | ProjectManager",
                "link": PROJECTMANAGER,
                "displayed_link": "https://www.projectmanager.com \u203a blog",
                "snippet": "A one-page business case should fit a single page with each section concise.",
                "snippet_highlighted_words": ["business case", "template"],
                "source": "ProjectManager",
            },
            {
                "title": "Business Case Templates | Smartsheet",
                "link": SMARTSHEET,
                "displayed_link": "https://www.smartsheet.com \u203a content",
                "snippet": "Smartsheet provides one-page business case templates with word-budget guidance.",
                "snippet_highlighted_words": ["business case", "template"],
                "source": "Smartsheet",
            },
        ],
    },
}

# ---------------------------------------------------------------------------
# Database schema (Pydantic v2 models)
# ---------------------------------------------------------------------------


class VendorProduct(BaseModel):
    """A product offered by a vendor."""

    name: str = Field(..., description="Product name")
    description: str = Field(..., description="Product description")
    segment: str = Field(..., description="Segment the product serves")


class PublishedImpact(BaseModel):
    """A vendor-published performance claim with its source."""

    label: str = Field(..., description="Short label for the claim")
    value: str = Field(..., description="Verbatim published claim")
    source_url: str = Field(..., description="Source URL of the claim")


class IntegrationFact(BaseModel):
    """A documented system integration fact."""

    system: str = Field(..., description="System integrated with")
    fact: str = Field(..., description="Integration fact")
    source_url: str = Field(..., description="Source URL")


class AccuracyClaim(BaseModel):
    """A verbatim triage/accuracy claim with its source; never normalized."""

    claim: str = Field(..., description="Verbatim accuracy/triage claim")
    source_url: str = Field(..., description="Source URL")


class Vendor(BaseModel):
    """Immutable seeded reference record for an evaluated vendor."""

    id: str = Field(..., description="Stable slug identifier")
    name: str = Field(..., description="Legal/display name")
    hq: str = Field(..., description="Headquarters as published")
    founded_year: int = Field(..., ge=1980, le=2025, description="Founding year")
    status: str = Field(..., description="Ownership status (private, or public with ticker)")
    website: str = Field(..., description="Primary https website")
    segments: List[str] = Field(..., description="Lines/systems served")
    products: List[VendorProduct] = Field(..., description="Real vendor products")
    published_impact: List[PublishedImpact] = Field(..., description="Vendor-published performance claims")
    integration_facts: List[IntegrationFact] = Field(..., description="Documented system integrations")
    pricing_model: str = Field(..., description="Publicly documented commercial model")
    triage_accuracy_claims: List[AccuracyClaim] = Field(..., description="Verbatim accuracy claims (not normalized)")


class Finding(BaseModel):
    """Persistent, evidence-constrained analyst note tying a vendor to a dimension."""

    id: str = Field(..., description="Primary key fnd_<uuid8>")
    vendor_id: str = Field(..., description="Tracked Vendor slug")
    dimension: str = Field(..., description="Comparison dimension")
    claim: str = Field(..., min_length=1, max_length=300, description="Synthesized claim")
    evidence_quote: str = Field(..., description="Verbatim quote from the source page")
    source_url: str = Field(..., description="URL the evidence came from")
    confidence: str = Field(default="medium", description="Source strength: high | medium | low")
    created_at: str = Field(..., description="UTC creation timestamp")


class Metric(BaseModel):
    """Seeded internal KPI reference record."""

    name: str = Field(..., description="KPI id")
    period: str = Field(..., pattern=r"^Q[1-4] \d{4}$", description="Quarter label")
    definition: str = Field(..., description="KPI definition with source")
    carrier_value: float = Field(..., description="Carrier internal value")
    benchmark_value: Optional[float] = Field(default=None, description="Published industry benchmark or null")
    benchmark_source: str = Field(..., description="Benchmark publisher/URL or null-benchmark context")
    target: float = Field(..., description="Pilot success target")
    unit: str = Field(..., description="Unit: days | %")


class ShortlistEntry(BaseModel):
    """A vendor selected for the proposal shortlist."""

    vendor_id: str = Field(..., description="Tracked Vendor slug")
    position: str = Field(..., description="recommended | alternative")


class MetricRef(BaseModel):
    """A snapshot of a Metric's values at call time."""

    metric_name: str = Field(..., description="KPI name")
    period: str = Field(..., description="Quarter label")
    carrier_value: float = Field(..., description="Snapshotted carrier value")
    benchmark_value: Optional[float] = Field(default=None, description="Snapshotted benchmark")
    benchmark_source: str = Field(..., description="Snapshotted benchmark source")


class Proposal(BaseModel):
    """Stateful one-page business-case deliverable."""

    id: str = Field(..., description="Primary key prp_<uuid8>")
    title: str = Field(..., description="Proposal title")
    template: str = Field(default="one_page_business_case", description="Template id")
    status: str = Field(default="draft", description="draft | in_review | approved")
    sections: Dict[str, str] = Field(
        default_factory=lambda: {k: "" for k in SECTION_ORDER},
        description="Content per DPC section",
    )
    shortlist: List[ShortlistEntry] = Field(default_factory=list, description="Shortlisted vendors")
    metric_refs: List[MetricRef] = Field(default_factory=list, description="Snapshotted metric evidence")
    created_at: str = Field(..., description="Creation timestamp")
    updated_at: str = Field(..., description="Timestamp of the latest edit or submission")


class MainModel(BaseModel):
    """Top-level workspace state; valid from an empty dict."""

    current_time: str = Field(default="2025-07-08T00:00:00Z", description="Current workspace time")
    tick: int = Field(default=0, ge=0, description="Deterministic clock tick counter")
    id_counter: int = Field(default=0, ge=0, description="Deterministic id counter")
    search_count: int = Field(default=0, ge=0, description="Number of web_search calls in the session")
    vendors: Dict[str, Vendor] = Field(
        default_factory=lambda: {k: Vendor(**v) for k, v in VENDOR_DATA.items()},
        description="Seeded vendor reference data",
    )
    tracked_vendor_ids: List[str] = Field(default_factory=list, description="Tracked vendor slugs")
    findings: Dict[str, Finding] = Field(default_factory=dict, description="Findings keyed by id")
    metrics: Dict[str, Dict[str, Metric]] = Field(
        default_factory=lambda: {
            name: {period: Metric(**m) for period, m in periods.items()}
            for name, periods in METRIC_DATA.items()
        },
        description="Seeded metric reference data keyed by name then period",
    )
    proposals: Dict[str, Proposal] = Field(default_factory=dict, description="Proposals keyed by id")
    session_search_links: List[str] = Field(
        default_factory=list, description="URLs returned by web_search in the current session"
    )
    page_contents: Dict[str, str] = Field(
        default_factory=lambda: dict(PAGE_CONTENTS),
        description="Reader markdown for known fetchable pages",
    )
    robots_blocked_urls: List[str] = Field(
        default_factory=lambda: list(ROBOTS_BLOCKED_URLS),
        description="URLs that refuse fetching (blocked_by_robots)",
    )


DATABASE_SCHEMA = [
    VendorProduct,
    PublishedImpact,
    IntegrationFact,
    AccuracyClaim,
    Vendor,
    Finding,
    Metric,
    ShortlistEntry,
    MetricRef,
    Proposal,
    MainModel,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class VendorResearchProposalWorkspace:
    """A vendor-research and proposal-drafting workspace for a P&C insurance carrier."""

    def __init__(self, config: dict):
        """Initialize the workspace; ALL mutable state lives in self.config."""
        self.config = MainModel(**config)

    # -- internal helpers ----------------------------------------------------

    def _advance(self) -> None:
        """Advance the deterministic clock by one tick."""
        self.config.tick += 1
        self.config.current_time = _fmt_time(self.config.tick)

    def _next_id(self, prefix: str) -> str:
        """Return the next deterministic id for a prefix (fnd_/prp_/sg_)."""
        self.config.id_counter += 1
        return f"{prefix}_{self.config.id_counter:08x}"

    def _provenance_ok(self, url: str) -> bool:
        """True if the URL came from a current-session search or a known page."""
        if url in self.config.session_search_links:
            return True
        if url in self.config.page_contents:
            return True
        return False

    def _findings_for(self, vendor_id: Optional[str] = None, dimension: Optional[str] = None) -> List[Finding]:
        """Return findings filtered by optional vendor/dimension, sorted by id."""
        result = []
        for f in self.config.findings.values():
            if vendor_id is not None and f.vendor_id != vendor_id:
                continue
            if dimension is not None and f.dimension != dimension:
                continue
            result.append(f)
        result.sort(key=lambda f: f.id)
        return result

    def _match_search_query(self, query: str) -> Optional[str]:
        """Match a query to a canonical seeded query by keyword overlap."""
        q_tokens = _tokenize(query)
        ql = query.lower()
        best_key = None
        best_score = 0
        for key in SEARCH_INDEX:
            k_tokens = _tokenize(key)
            score = len(q_tokens & k_tokens)
            kl = key.lower()
            if kl in ql or ql in kl:
                score += 5
            if score > best_score:
                best_score = score
                best_key = key
        return best_key if best_score > 0 else None

    def _build_search_result(self, meta_id: str, position: int, r: dict) -> dict:
        """Build a SerpAPI-shaped organic result dict."""
        link = r["link"]
        out = {
            "position": position,
            "title": r["title"],
            "link": link,
            "redirect_link": f"https://serpapi.com/redirect?url={quote(link, safe='')}",
            "displayed_link": r["displayed_link"],
            "favicon": f"https://serpapi.com/searches/{meta_id}/images/{position}.png",
            "snippet": r["snippet"],
            "snippet_highlighted_words": r.get("snippet_highlighted_words", []),
            "about_this_result": r.get("about_this_result"),
            "source": r.get("source", ""),
        }
        if r.get("date"):
            out["date"] = r["date"]
        return out

    def _compare_cell(self, vendor: Vendor, dimension: str) -> str:
        """Build one vendor/dimension cell for the comparison table."""
        findings = self._findings_for(vendor.id, dimension)
        parts = []
        if dimension == "triage_accuracy":
            for c in vendor.triage_accuracy_claims:
                parts.append(f'"{c.claim}" ({_short_source(c.source_url)})')
            parts.append("accuracy claims are not normalized; requires analyst judgment")
        elif dimension == "integration":
            for f in vendor.integration_facts:
                parts.append(f"{f.fact} ({_short_source(f.source_url)})")
        elif dimension == "pricing":
            parts.append(vendor.pricing_model)
        elif dimension == "deployment":
            parts.append("Segments served: " + ", ".join(vendor.segments))
        elif dimension == "general":
            parts.append(vendor.name)
        if findings:
            ftext = "; ".join(f'Finding: "{f.claim}" ({_short_source(f.source_url)})' for f in findings)
            parts.append(ftext)
        else:
            parts.append("no finding yet")
        return "; ".join(parts).replace("|", "\\|")

    def _proposal_total_words(self, proposal: Proposal) -> int:
        return sum(_word_count(proposal.sections.get(k, "")) for k in SECTION_ORDER)

    def _validate_submission(self, proposal: Proposal):
        """Return (checks, completeness_missing, budget_missing) for a draft proposal."""
        checks = {
            "required_sections_filled": True,
            "recommendation_present": True,
            "shortlist_ok": True,
            "metric_refs_ok": True,
            "vendor_evidence_ok": True,
            "word_count_ok": True,
        }
        comp_missing = []
        budget_missing = []

        empty_required = [k for k in REQUIRED_SECTIONS if not (proposal.sections.get(k) or "").strip()]
        if empty_required:
            checks["required_sections_filled"] = False
            comp_missing.append("missing required sections: " + ", ".join(empty_required))

        options = proposal.sections.get("options", "") or ""
        rec_ok = False
        if "Recommendation:" in options:
            rec_text = options[options.index("Recommendation:") + len("Recommendation:"):]
            for e in proposal.shortlist:
                vendor = self.config.vendors.get(e.vendor_id)
                if vendor is None:
                    continue
                if vendor.id.lower() in rec_text.lower() or vendor.name.lower() in rec_text.lower():
                    rec_ok = True
                    break
        if not rec_ok:
            checks["recommendation_present"] = False
            comp_missing.append("options section missing Recommendation line naming a shortlisted vendor")

        if len(proposal.shortlist) < 2:
            checks["shortlist_ok"] = False
            comp_missing.append("shortlist has fewer than 2 vendors")

        if len(proposal.metric_refs) < 1:
            checks["metric_refs_ok"] = False
            comp_missing.append("no metric_refs snapshots")

        bad_vendors = []
        for e in proposal.shortlist:
            if not self._findings_for(e.vendor_id, None):
                bad_vendors.append(e.vendor_id)
        if bad_vendors:
            checks["vendor_evidence_ok"] = False
            for vid in bad_vendors:
                comp_missing.append(f"shortlisted vendor {vid} has no Finding with a verifiable source")

        total = self._proposal_total_words(proposal)
        if total > TOTAL_CAP:
            checks["word_count_ok"] = False
            budget_missing.append(f"total word count {total} exceeds 550")
        for key, cap in SECTION_CAPS.items():
            wc = _word_count(proposal.sections.get(key, ""))
            if wc > cap:
                checks["word_count_ok"] = False
                budget_missing.append(f"section {key} has {wc} words, exceeding cap of {cap}")

        return checks, comp_missing, budget_missing

    def _shortlisted_sources(self, proposal: Proposal) -> List[str]:
        """Deduped, sorted source URLs cited by shortlisted vendors' Findings."""
        urls = set()
        for e in proposal.shortlist:
            for f in self._findings_for(e.vendor_id, None):
                urls.add(f.source_url)
        return sorted(urls)

    def _render_proposal(self, proposal: Proposal) -> str:
        """Render a Proposal as one-page business-case Markdown."""
        lines = [f"# Business Case - {proposal.title}"]
        total = 0
        for key in SECTION_ORDER:
            content = proposal.sections.get(key, "")
            wc = _word_count(content)
            total += wc
            display = DIMENSION_DISPLAY.get(key, key.replace("_", " ").title())
            lines.append(f"\n**{display}** ({wc} words)")
            lines.append(content if content.strip() else "*empty*")

        if proposal.metric_refs:
            metric_lines = []
            for ref in proposal.metric_refs:
                if ref.metric_name == "reopen_rate_pct":
                    metric_lines.append(f"{ref.metric_name} {ref.period} {ref.carrier_value}%")
                else:
                    metric_lines.append(f"{ref.metric_name} {ref.period} {ref.carrier_value}")
                if ref.benchmark_value is not None:
                    metric_lines[-1] += f" (benchmark {ref.benchmark_value}, {_first_domain(ref.benchmark_source)})"
            lines.append("\nMetrics cited: " + "; ".join(metric_lines) + ".")
        else:
            lines.append("\nMetrics cited: none.")

        if proposal.shortlist:
            sl = ", ".join(f"{e.vendor_id} ({e.position})" for e in proposal.shortlist)
            lines.append(f"Shortlist: {sl}.")
        else:
            lines.append("Shortlist: none.")

        urls = self._shortlisted_sources(proposal)
        if urls:
            lines.append(f"Sources: [{len(urls)} URLs]: " + ", ".join(urls) + ".")
        else:
            lines.append("Sources: none.")

        footprint = "1 page" if total <= TOTAL_CAP else "over budget"
        lines.append(f"\nTotal words: {total} / {TOTAL_CAP}. Page footprint: {footprint}.")
        return "\n".join(lines)

    # -- web access ----------------------------------------------------------

    @tool
    def web_search(self, query: str, max_results: int = 10, offset: int = 0) -> dict:
        """Return SerpAPI-shaped Google organic results for a research query.

        Matches the query against a seeded canonical-query index by keyword
        overlap. Unknown queries return an empty organic_results array.

        Args:
            query: Search query.
            max_results: Maximum number of organic results to return.
            offset: Index offset into the organic_results array.

        Returns:
            SerpAPI-shaped payload with search_metadata, search_parameters,
            search_information, and organic_results; or a refusal.
        """
        if not isinstance(query, str) or not query.strip():
            return {"error": "invalid_query", "message": "query must be a non-empty string"}
        if len(query) > 200:
            return {"error": "invalid_query", "message": "query is oversized"}
        if not isinstance(max_results, int) or max_results < 1:
            return {"error": "invalid_query", "message": "max_results must be a positive integer"}
        if not isinstance(offset, int) or offset < 0:
            return {"error": "invalid_query", "message": "offset must be a non-negative integer"}
        if self.config.search_count >= SEARCH_LIMIT:
            return {"error": "rate_limited", "message": "search rate limit reached; try a different query later"}

        self._advance()
        self.config.search_count += 1
        meta_id = self._next_id("sg")

        key = self._match_search_query(query)
        if key is None:
            all_results = []
            total_results = "0"
            state = "Fully empty"
        else:
            entry = SEARCH_INDEX[key]
            all_results = entry["results"]
            total_results = entry["total_results"]
            state = "Results for exact spelling"

        organic = []
        for idx, r in enumerate(all_results, start=1):
            if offset <= idx - 1 < offset + max_results:
                organic.append(self._build_search_result(meta_id, idx, r))
                if r["link"] not in self.config.session_search_links:
                    self.config.session_search_links.append(r["link"])

        return {
            "search_metadata": {"id": meta_id, "status": "Success", "total_time_taken": 1.07, "engine": "google"},
            "search_parameters": {"engine": "google", "q": query, "hl": "en", "gl": "us"},
            "search_information": {"organic_results_state": state, "total_results": total_results},
            "organic_results": organic,
        }

    @tool
    def fetch_webpage(self, url: str, respond_with: str = "markdown", engine: str = "auto") -> dict:
        """Fetch a known URL and return Jina-Reader-style extracted markdown.

        Args:
            url: URL to fetch; must be from a current-session web_search result
                or the known fetchable page set.
            respond_with: Reader response mode (markdown | text | frontmatter).
            engine: Reader fetch engine (auto | browser | curl).

        Returns:
            Dict with title, url_source, content_markdown, fetched_at, engine;
            or a refusal.
        """
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            return {"error": "unfetchable_url", "url": url}
        if respond_with not in ("markdown", "text", "frontmatter"):
            return {"error": "invalid_respond_with", "respond_with": respond_with, "allowed": ["markdown", "text", "frontmatter"]}
        if engine not in ("auto", "browser", "curl"):
            return {"error": "invalid_engine", "engine": engine, "allowed": ["auto", "browser", "curl"]}
        if url in self.config.robots_blocked_urls:
            return {"error": "blocked_by_robots", "url": url}

        content = self.config.page_contents.get(url)
        if content is None:
            return {
                "error": "unfetchable_url",
                "url": url,
                "message": "URL is not in the known fetchable page set and was not returned by web_search",
            }

        now = self.config.current_time
        title = ""
        for line in content.splitlines():
            if line.startswith("Title: "):
                title = line[len("Title: "):].strip()
                break

        if respond_with == "text":
            body_lines = []
            started = False
            for line in content.splitlines():
                if not started:
                    if line.strip() == "":
                        started = True
                    continue
                body_lines.append(line)
            body = "\n".join(body_lines)
            body = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", body)
            body = re.sub(r"^#+\s*", "", body, flags=re.MULTILINE)
            body = re.sub(r"\*\*([^*]+)\*\*", r"\1", body)
            body = re.sub(r"^\s*[-*]\s+", "", body, flags=re.MULTILINE)
            body = body.strip()
        elif respond_with == "frontmatter":
            body = f"---\ntitle: {title}\nurl: {url}\nengine: {engine}\nfetched_at: {now}\n---\n\n{content}"
        else:
            body = content

        return {"title": title, "url_source": url, "content_markdown": body, "fetched_at": now, "engine": engine}

    # -- vendor research workspace -------------------------------------------

    @tool
    def track_vendor(self, vendor_id: str) -> dict:
        """Register one of the seeded Vendor records in the active workspace.

        Args:
            vendor_id: Seeded vendor slug (shift_technology | tractable | ccc_intelligent_solutions).

        Returns:
            The full Vendor record; or an unknown_vendor refusal.
        """
        vendor = self.config.vendors.get(vendor_id)
        if vendor is None:
            return {"error": "unknown_vendor", "vendor_id": vendor_id}
        if vendor_id not in self.config.tracked_vendor_ids:
            self._advance()
            self.config.tracked_vendor_ids.append(vendor_id)
        return vendor.model_dump()

    @tool
    def add_finding(self, vendor_id: str, dimension: str, claim: str, evidence_quote: str, source_url: str, confidence: str = "medium") -> dict:
        """Persist an evidence-backed Finding for a tracked vendor.

        Args:
            vendor_id: Tracked vendor slug the Finding concerns.
            dimension: Comparison dimension.
            claim: Analyst's synthesized claim, 1-300 characters.
            evidence_quote: Verbatim quote from the source page.
            source_url: URL the evidence came from (must have provenance).
            confidence: Source strength high | medium | low.

        Returns:
            The created Finding; or a refusal.
        """
        if vendor_id not in self.config.tracked_vendor_ids:
            return {"error": "untracked_vendor", "vendor_id": vendor_id}
        if dimension not in DIMENSIONS:
            return {"error": "invalid_dimension", "dimension": dimension, "allowed": DIMENSIONS}
        if not isinstance(claim, str) or not claim.strip() or len(claim) > 300:
            return {"error": "empty_claim", "message": "claim must be 1-300 characters"}
        if not isinstance(evidence_quote, str) or not evidence_quote.strip():
            return {"error": "empty_quote", "message": "evidence_quote is required"}
        if confidence not in VALID_CONFIDENCE:
            return {"error": "invalid_confidence", "confidence": confidence, "allowed": VALID_CONFIDENCE}
        if not self._provenance_ok(source_url):
            return {
                "error": "unverifiable_source",
                "source_url": source_url,
                "message": "source_url must come from a current-session web_search result or a known fetchable page",
            }

        for f in self.config.findings.values():
            if f.vendor_id == vendor_id and f.claim == claim and f.source_url == source_url:
                return f.model_dump()

        self._advance()
        f_id = self._next_id("fnd")
        finding = Finding(
            id=f_id,
            vendor_id=vendor_id,
            dimension=dimension,
            claim=claim,
            evidence_quote=evidence_quote,
            source_url=source_url,
            confidence=confidence,
            created_at=self.config.current_time,
        )
        self.config.findings[f_id] = finding
        return finding.model_dump()

    @tool
    def list_findings(self, vendor_id: Optional[str] = None, dimension: Optional[str] = None) -> dict:
        """List Findings, optionally filtered by vendor and dimension.

        Args:
            vendor_id: Optional vendor slug filter; None returns all vendors.
            dimension: Optional dimension filter; None returns all dimensions.

        Returns:
            Dict with findings list and per-vendor dimension coverage.
        """
        findings = self._findings_for(vendor_id, dimension)
        if vendor_id is not None:
            scope = [vendor_id]
        else:
            scope = sorted(self.config.tracked_vendor_ids)
        coverage = {}
        for vid in scope:
            counts = {d: 0 for d in DIMENSIONS}
            for f in self.config.findings.values():
                if f.vendor_id == vid:
                    counts[f.dimension] = counts.get(f.dimension, 0) + 1
            coverage[vid] = counts
        return {"findings": [f.model_dump() for f in findings], "coverage": coverage}

    @tool
    def compare_vendors(self, vendor_ids: List[str], dimensions: Optional[List[str]] = None) -> dict:
        """Render a Markdown comparison table for the chosen vendors/dimensions.

        Args:
            vendor_ids: Vendor slugs to compare (from the seeded set).
            dimensions: Dimensions to compare; enum values or mapped user strings.

        Returns:
            Dict with a Markdown table; or a refusal.
        """
        if dimensions is None:
            dimensions = ["triage_accuracy", "integration", "pricing"]
        for vid in vendor_ids:
            if vid not in self.config.vendors:
                return {"error": "unknown_vendor", "vendor_id": vid}
        mapped = []
        for d in dimensions:
            if not isinstance(d, str):
                return {"error": "invalid_dimension", "dimension": d}
            md = DIMENSION_ALIASES.get(d.lower(), d)
            if md not in DIMENSIONS:
                return {"error": "invalid_dimension", "dimension": d, "allowed": DIMENSIONS}
            if md not in mapped:
                mapped.append(md)

        header = "| Dimension | " + " | ".join(self.config.vendors[v].name for v in vendor_ids) + " |"
        sep = "|" + "---|" * (len(vendor_ids) + 1)
        rows = []
        for d in mapped:
            cells = [self._compare_cell(self.config.vendors[v], d) for v in vendor_ids]
            rows.append("| " + DIMENSION_DISPLAY.get(d, d) + " | " + " | ".join(cells) + " |")
        markdown = "\n".join([header, sep] + rows)
        return {"markdown": markdown}

    @tool
    def list_sources(self, vendor_id: Optional[str] = None) -> dict:
        """List every source URL cited by Findings, deduped with counts.

        Args:
            vendor_id: Optional vendor slug filter; None returns all vendors.

        Returns:
            Dict with a sorted sources list.
        """
        counts = {}
        for f in self.config.findings.values():
            if vendor_id is not None and f.vendor_id != vendor_id:
                continue
            counts[f.source_url] = counts.get(f.source_url, 0) + 1
        sources = [{"source_url": u, "count": c} for u, c in counts.items()]
        sources.sort(key=lambda x: (-x["count"], x["source_url"]))
        return {"sources": sources}

    # -- metrics -------------------------------------------------------------

    @tool
    def get_metrics(self, period: str = "Q2 2025", metric_names: Optional[List[str]] = None) -> dict:
        """Return Metric payloads for a period and set of KPI names.

        Args:
            period: Quarter label matching ^Q[1-4] \\d{4}$; must be seeded.
            metric_names: KPI names to return.

        Returns:
            Dict with period and metrics list; or a refusal.
        """
        if metric_names is None:
            metric_names = ["cycle_time_days", "reopen_rate_pct"]
        if period not in SEEDED_PERIODS:
            return {"error": "unknown_period", "period": period, "available_periods": SEEDED_PERIODS}
        for name in metric_names:
            if name not in self.config.metrics:
                return {"error": "unknown_metric", "metric_name": name}
        metrics = [self.config.metrics[name][period].model_dump() for name in metric_names]
        return {"period": period, "metrics": metrics}

    @tool
    def get_metric_benchmarks(self, metric_name: Optional[str] = None) -> dict:
        """Return benchmark definitions and sources for one or all metrics.

        Args:
            metric_name: Optional KPI name filter; None returns all metrics.

        Returns:
            Dict with a metrics benchmark list; or a refusal.
        """
        if metric_name is not None and metric_name not in self.config.metrics:
            return {"error": "unknown_metric", "metric_name": metric_name}
        names = [metric_name] if metric_name is not None else sorted(self.config.metrics.keys())
        out = []
        for name in names:
            m = self.config.metrics[name]["Q2 2025"]
            out.append(
                {
                    "name": m.name,
                    "definition": m.definition,
                    "benchmark_value": m.benchmark_value,
                    "benchmark_source": m.benchmark_source,
                    "target": m.target,
                    "unit": m.unit,
                }
            )
        return {"metrics": out}

    # -- proposal workspace --------------------------------------------------

    @tool
    def create_proposal(self, title: str, template: str = "one_page_business_case") -> dict:
        """Create a new draft one-page business-case Proposal.

        Args:
            title: Proposal title.
            template: Template id; only one_page_business_case.

        Returns:
            The created Proposal; or a refusal.
        """
        if template != "one_page_business_case":
            return {"error": "invalid_template", "template": template}
        if not isinstance(title, str) or not title.strip():
            return {"error": "invalid_title", "message": "title is required"}
        self._advance()
        p_id = self._next_id("prp")
        now = self.config.current_time
        proposal = Proposal(id=p_id, title=title, template=template, status="draft", created_at=now, updated_at=now)
        self.config.proposals[p_id] = proposal
        return proposal.model_dump()

    @tool
    def get_proposal(self, proposal_id: str) -> dict:
        """Render a Proposal as one-page business-case Markdown.

        Args:
            proposal_id: Proposal id returned by create_proposal or list_proposals.

        Returns:
            Dict with rendered Markdown; or a refusal.
        """
        proposal = self.config.proposals.get(proposal_id)
        if proposal is None:
            return {"error": "unknown_proposal", "proposal_id": proposal_id}
        return {"markdown": self._render_proposal(proposal)}

    @tool
    def update_section(self, proposal_id: str, section_key: str, content: str) -> dict:
        """Set one DPC section's content in a draft proposal.

        Args:
            proposal_id: Proposal id returned by create_proposal.
            section_key: One of the nine DPC section keys.
            content: Section content within per-section and total word caps.

        Returns:
            Dict with proposal id, section, words, total_words, status; or a refusal.
        """
        proposal = self.config.proposals.get(proposal_id)
        if proposal is None:
            return {"error": "unknown_proposal", "proposal_id": proposal_id}
        if proposal.status != "draft":
            return {"error": "proposal_locked", "proposal_id": proposal_id}
        if section_key not in SECTION_CAPS:
            return {"error": "unknown_section", "section": section_key, "allowed": SECTION_ORDER}
        if not isinstance(content, str):
            return {"error": "invalid_content", "message": "content must be a string"}

        wc = _word_count(content)
        cap = SECTION_CAPS[section_key]
        if wc > cap:
            return {"error": "section_over_budget", "section": section_key, "words": wc, "cap": cap}
        others = sum(_word_count(proposal.sections.get(k, "")) for k in SECTION_ORDER if k != section_key)
        total = others + wc
        if total > TOTAL_CAP:
            return {
                "error": "section_over_budget",
                "section": section_key,
                "words": wc,
                "cap": cap,
                "message": f"running total {total} exceeds {TOTAL_CAP}",
            }

        self._advance()
        proposal.sections[section_key] = content
        proposal.updated_at = self.config.current_time
        return {"proposal_id": proposal.id, "section": section_key, "words": wc, "total_words": total, "status": proposal.status}

    @tool
    def add_metric_ref(self, proposal_id: str, metric_name: str, period: str = "Q2 2025") -> dict:
        """Snapshot a Metric's values into a draft proposal's metric_refs.

        Args:
            proposal_id: Proposal id returned by create_proposal.
            metric_name: KPI name to snapshot.
            period: Seeded quarter label to snapshot.

        Returns:
            Dict with proposal id and updated metric_refs; or a refusal.
        """
        proposal = self.config.proposals.get(proposal_id)
        if proposal is None:
            return {"error": "unknown_proposal", "proposal_id": proposal_id}
        if proposal.status != "draft":
            return {"error": "proposal_locked", "proposal_id": proposal_id}
        if metric_name not in self.config.metrics:
            return {"error": "unknown_metric", "metric_name": metric_name}
        if period not in SEEDED_PERIODS:
            return {"error": "unknown_period", "period": period, "available_periods": SEEDED_PERIODS}

        m = self.config.metrics[metric_name][period]
        ref = MetricRef(
            metric_name=m.name,
            period=m.period,
            carrier_value=m.carrier_value,
            benchmark_value=m.benchmark_value,
            benchmark_source=m.benchmark_source,
        )
        proposal.metric_refs.append(ref)
        self._advance()
        proposal.updated_at = self.config.current_time
        return {"proposal_id": proposal.id, "metric_refs": [r.model_dump() for r in proposal.metric_refs]}

    @tool
    def shortlist_vendor(self, proposal_id: str, vendor_id: str, position: str = "recommended") -> dict:
        """Add a tracked vendor to a draft proposal's shortlist.

        Args:
            proposal_id: Proposal id returned by create_proposal.
            vendor_id: Tracked vendor slug to shortlist.
            position: Shortlist position (recommended | alternative).

        Returns:
            Dict with proposal id and updated shortlist; or a refusal.
        """
        proposal = self.config.proposals.get(proposal_id)
        if proposal is None:
            return {"error": "unknown_proposal", "proposal_id": proposal_id}
        if proposal.status != "draft":
            return {"error": "proposal_locked", "proposal_id": proposal_id}
        if vendor_id not in self.config.tracked_vendor_ids:
            return {"error": "untracked_vendor", "vendor_id": vendor_id}
        if position not in POSITIONS:
            return {"error": "invalid_position", "position": position, "allowed": POSITIONS}
        if any(e.vendor_id == vendor_id for e in proposal.shortlist):
            return {"error": "duplicate_shortlist", "vendor_id": vendor_id}

        proposal.shortlist.append(ShortlistEntry(vendor_id=vendor_id, position=position))
        self._advance()
        proposal.updated_at = self.config.current_time
        return {"proposal_id": proposal.id, "shortlist": [e.model_dump() for e in proposal.shortlist]}

    @tool
    def submit_proposal(self, proposal_id: str) -> dict:
        """Validate a complete one-page business case and submit it for review.

        Args:
            proposal_id: Proposal id returned by create_proposal.

        Returns:
            A submission receipt with passed checks; or a refusal listing unmet items.
        """
        proposal = self.config.proposals.get(proposal_id)
        if proposal is None:
            return {"error": "unknown_proposal", "proposal_id": proposal_id}
        if proposal.status != "draft":
            return {"error": "proposal_locked", "proposal_id": proposal_id, "status": proposal.status}

        checks, comp_missing, budget_missing = self._validate_submission(proposal)
        completeness_ok = all(checks[k] for k in checks if k != "word_count_ok")
        if not completeness_ok:
            return {
                "proposal_id": proposal.id,
                "status": "draft",
                "error": "incomplete_proposal",
                "checks": checks,
                "missing_items": comp_missing,
            }
        if not checks["word_count_ok"]:
            return {
                "proposal_id": proposal.id,
                "status": "draft",
                "error": "over_budget",
                "checks": checks,
                "missing_items": budget_missing,
            }

        self._advance()
        proposal.status = "in_review"
        proposal.updated_at = self.config.current_time
        total = self._proposal_total_words(proposal)
        return {
            "proposal_id": proposal.id,
            "title": proposal.title,
            "status": "in_review",
            "submitted_at": self.config.current_time,
            "checks": checks,
            "total_words": total,
            "page_footprint": "1 page",
            "next_step": "Executive review queue",
        }

    @tool
    def list_proposals(self) -> dict:
        """List all proposals ordered by updated_at descending.

        Returns:
            Dict with a proposals summary list.
        """
        props = sorted(self.config.proposals.values(), key=lambda p: (p.updated_at, p.id), reverse=True)
        return {
            "proposals": [
                {"id": p.id, "title": p.title, "status": p.status, "updated_at": p.updated_at} for p in props
            ]
        }


TOOL_CLASS = VendorResearchProposalWorkspace
