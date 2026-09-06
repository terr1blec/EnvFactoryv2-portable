"""ClaimTriageProposalWorkspace.

A proposal-drafting workspace for the AI-driven claim triage pilot that combines:
- a seeded, read-only Power BI dataset (Claims Operations Q2 2026) queried via a
  documented DAX subset,
- a Google Docs one-page business-case template that is copied, token-substituted,
  styled, and exported to PDF,
- a Google Calendar leadership meeting that receives the exported PDF as the
  final delivery step,
- a deterministic business-case sizing model stored as workspace state.
"""

import base64
import copy
import math
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class PowerBiDataset(BaseModel):
    """Seeded read-only Power BI dataset container."""

    id: str = Field(..., description="Power BI dataset GUID")
    name: str = Field(..., description="Dataset display name")
    add_rows_api_enabled: bool = Field(default=False, description="Push-row API flag")
    configured_by: str = Field(..., description="Dataset owner email")
    is_refreshable: bool = Field(default=True, description="Whether the dataset is refreshable")
    is_effective_identity_required: bool = Field(default=True, description="Power BI RLS identity flag")
    is_effective_identity_roles_required: bool = Field(default=True, description="Power BI RLS role flag")
    is_on_prem_gateway_required: bool = Field(default=False, description="Gateway requirement flag")
    target_storage_mode: str = Field(default="Abc", description="Power BI storage mode string")


class PowerBiColumn(BaseModel):
    """Column definition for a Power BI table."""

    name: str = Field(..., description="Column name")
    data_type: str = Field(..., description="Data type: string, int64, double, datetime, or boolean")


class PowerBiTable(BaseModel):
    """A seeded Power BI table with its schema and rows."""

    name: str = Field(..., description="Table name")
    columns: List[PowerBiColumn] = Field(..., description="Column definitions")
    rows: List[Dict[str, Union[str, int, float]]] = Field(
        default_factory=list, description="Data rows keyed by column name"
    )


class BenchmarkEvidence(BaseModel):
    """A citable industry-evidence row used to justify pilot assumptions."""

    source: str = Field(..., description="Source publication or study")
    org: str = Field(..., description="Publishing organization")
    year: int = Field(..., ge=1990, description="Publication year")
    topic: str = Field(..., description="Evidence topic")
    finding: str = Field(..., description="One-line finding")


class BusinessCaseTemplate(BaseModel):
    """Workspace catalog entry for the seeded one-page business-case template."""

    template_id: str = Field(..., description="Stable template key")
    name: str = Field(..., description="Template display name")
    document_id: str = Field(..., description="Seeded template Google Doc id")
    tokens: List[str] = Field(default_factory=list, description="All {{TOKEN}} placeholders in the template")


class ExportedPdf(BaseModel):
    """A PDF produced by print_document, tracked for calendar attachment validation."""

    document_id: str = Field(..., description="Source working document id (used as the fileId)")
    title: str = Field(..., description="Document title")
    mime_type: str = Field(..., description="Export MIME type")
    page_count: int = Field(..., ge=1, description="Computed page count")
    printable: bool = Field(..., description="Whether the document fits within max_pages")
    pdf: str = Field(..., description="Base64-encoded PDF payload")


class DocDimension(BaseModel):
    """A dimension (length in points)."""

    magnitude: float = Field(..., ge=0, description="Magnitude in the given unit")
    unit: str = Field(default="PT", description="Unit, typically PT")


class PageSize(BaseModel):
    """US Letter page size (612 x 792 PT)."""

    width: DocDimension = Field(
        default_factory=lambda: DocDimension(magnitude=612.0, unit="PT"), description="Page width"
    )
    height: DocDimension = Field(
        default_factory=lambda: DocDimension(magnitude=792.0, unit="PT"), description="Page height"
    )


class DocumentStyle(BaseModel):
    """Page geometry used by print_document for pagination."""

    page_size: PageSize = Field(default_factory=PageSize, description="Page size")
    margin_top: DocDimension = Field(
        default_factory=lambda: DocDimension(magnitude=72.0, unit="PT"), description="Top margin"
    )
    margin_bottom: DocDimension = Field(
        default_factory=lambda: DocDimension(magnitude=72.0, unit="PT"), description="Bottom margin"
    )
    margin_left: DocDimension = Field(
        default_factory=lambda: DocDimension(magnitude=72.0, unit="PT"), description="Left margin"
    )
    margin_right: DocDimension = Field(
        default_factory=lambda: DocDimension(magnitude=72.0, unit="PT"), description="Right margin"
    )


class DocElement(BaseModel):
    """A paragraph in the simulated Google Docs body."""

    text: str = Field(..., description="Paragraph text including trailing newline")
    text_style: Dict[str, Union[bool, float, str, Dict[str, Union[float, str]]]] = Field(
        default_factory=dict, description="Google Docs textStyle object"
    )
    paragraph_style: Dict[str, Union[bool, float, str, Dict[str, Union[float, str]]]] = Field(
        default_factory=dict, description="Google Docs paragraphStyle object"
    )
    page_break: bool = Field(default=False, description="Whether this paragraph starts on a new page")


class Document(BaseModel):
    """A working Google Docs document (template or copied draft)."""

    document_id: str = Field(..., description="Google Docs id")
    title: str = Field(..., description="Document title")
    revision_id: str = Field(..., description="Current revision id")
    revision_counter: int = Field(default=0, ge=0, description="Number of successful batch updates")
    body: List[DocElement] = Field(default_factory=list, description="Paragraph elements in document order")
    document_style: DocumentStyle = Field(default_factory=DocumentStyle, description="Page geometry")
    substituted_tokens: List[str] = Field(
        default_factory=list, description="Token names replaced by batch_update"
    )


class EventDateTime(BaseModel):
    """Calendar event date-time with timezone."""

    date_time: str = Field(..., description="RFC3339 datetime")
    time_zone: str = Field(default="America/New_York", description="IANA timezone")


class EventAttachment(BaseModel):
    """Google Calendar event attachment."""

    file_url: str = Field(..., description="Drive file URL")
    title: str = Field(..., description="Attachment title")
    mime_type: str = Field(..., description="MIME type")
    icon_link: str = Field(..., description="Drive thumbnail link")
    file_id: str = Field(..., description="Drive file id")


class EventAttendee(BaseModel):
    """Google Calendar event attendee."""

    email: str = Field(..., description="Attendee email")
    display_name: Optional[str] = Field(default=None, description="Attendee display name")
    response_status: Optional[str] = Field(default=None, description="RSVP status")
    organizer: bool = Field(default=False, description="Whether the attendee is the organizer")
    is_self: bool = Field(default=False, description="Whether the attendee is the requesting user")


class EventOrganizer(BaseModel):
    """Google Calendar event organizer."""

    email: str = Field(..., description="Organizer email")
    is_self: bool = Field(default=False, description="Whether the organizer is the requesting user")


class CalendarEvent(BaseModel):
    """A seeded Google Calendar event with attachment state."""

    id: str = Field(..., description="Event id")
    kind: str = Field(default="calendar#event", description="Calendar API resource kind")
    status: str = Field(default="confirmed", description="Event status")
    summary: str = Field(..., description="Event summary")
    start: EventDateTime = Field(..., description="Start date-time")
    end: EventDateTime = Field(..., description="End date-time")
    organizer: EventOrganizer = Field(..., description="Organizer")
    attendees: List[EventAttendee] = Field(default_factory=list, description="Attendees")
    attachments: List[EventAttachment] = Field(default_factory=list, description="Attachments")
    html_link: Optional[str] = Field(default=None, description="Calendar web link")
    created: str = Field(..., description="Creation timestamp")
    updated: str = Field(..., description="Last-updated timestamp")
    extended_properties: Dict[str, Dict[str, str]] = Field(
        default_factory=dict, description="Private/public extended properties"
    )


class BusinessCase(BaseModel):
    """Workspace sizing-model state."""

    case_id: str = Field(default="bc_ai_triage_2026", description="Stable case id")
    title: str = Field(default="AI-Driven Claim Triage Pilot – Business Case", description="Case title")
    status: str = Field(default="draft", pattern="^(draft|calculated)$", description="draft or calculated")
    baseline_metrics: Dict[str, Union[int, float]] = Field(
        default_factory=dict, description="Baseline Q2 metrics"
    )
    assumptions: Dict[str, Union[int, float]] = Field(
        default_factory=dict, description="Pilot parameters"
    )
    results: Dict[str, Union[int, float]] = Field(
        default_factory=dict, description="Computed model outputs"
    )
    created_at: str = Field(default="2026-07-09T09:00:00Z", description="ISO timestamp when first stored")
    updated_at: str = Field(default="2026-07-09T09:00:00Z", description="ISO timestamp of last change")


# ---------------------------------------------------------------------------
# Seeded reference data
# ---------------------------------------------------------------------------

_TEMPLATE_TOKENS = [
    "{{PROJECT_TITLE}}",
    "{{AUTHOR}}",
    "{{DATE}}",
    "{{STAKEHOLDER}}",
    "{{MEETING_DATE}}",
    "{{Q2_CLAIMS_CLOSED_AUTO}}",
    "{{Q2_AVG_CYCLE_TIME}}",
    "{{TARGET_CYCLE_TIME}}",
    "{{CYCLE_TIME_REDUCTION_PCT}}",
    "{{Q2_REOPEN_RATE}}",
    "{{TARGET_REOPEN_RATE}}",
    "{{REOPEN_REDUCTION_PCT}}",
    "{{PROJECTED_ANNUAL_SAVINGS}}",
    "{{PILOT_COST}}",
    "{{NET_SAVINGS}}",
    "{{ROI}}",
    "{{PAYBACK_MONTHS}}",
]

_DEFAULT_ASSUMPTIONS = {
    "pilot_coverage_pct": 1.0,
    "cycle_time_reduction_pct": 0.25,
    "reopen_reduction_pct": 0.30,
    "cost_per_claim_day": 120.0,
    "cost_per_reopen": 850.0,
    "adjuster_hourly_cost": 60.0,
    "pilot_licensing_per_year": 300000.0,
    "pilot_integration_cost": 120000.0,
    "pilot_change_mgmt_cost": 60000.0,
    "pilot_duration_months": 12,
}


def _seed_dataset() -> PowerBiDataset:
    return PowerBiDataset(
        id="cfafbeb1-8037-4d0c-896e-a46fb27ff229",
        name="Claims Operations Q2 2026",
        add_rows_api_enabled=False,
        configured_by="riley.chen@crestpoint.com",
        is_refreshable=True,
        is_effective_identity_required=True,
        is_effective_identity_roles_required=True,
        is_on_prem_gateway_required=False,
        target_storage_mode="Abc",
    )


def _seed_tables() -> Dict[str, PowerBiTable]:
    cycle_rows = [
        {"Month": "2026-04", "LineOfBusiness": "auto", "Complexity": "Simple", "ClaimsClosed": 310, "AvgCycleTimeDays": 8.2, "P90CycleTimeDays": 14.6},
        {"Month": "2026-05", "LineOfBusiness": "auto", "Complexity": "Simple", "ClaimsClosed": 325, "AvgCycleTimeDays": 8.6, "P90CycleTimeDays": 15.1},
        {"Month": "2026-06", "LineOfBusiness": "auto", "Complexity": "Simple", "ClaimsClosed": 338, "AvgCycleTimeDays": 8.9, "P90CycleTimeDays": 15.8},
        {"Month": "2026-04", "LineOfBusiness": "auto", "Complexity": "Complex", "ClaimsClosed": 100, "AvgCycleTimeDays": 16.8, "P90CycleTimeDays": 29.4},
        {"Month": "2026-05", "LineOfBusiness": "auto", "Complexity": "Complex", "ClaimsClosed": 104, "AvgCycleTimeDays": 17.4, "P90CycleTimeDays": 30.2},
        {"Month": "2026-06", "LineOfBusiness": "auto", "Complexity": "Complex", "ClaimsClosed": 107, "AvgCycleTimeDays": 18.1, "P90CycleTimeDays": 31.0},
        {"Month": "2026-04", "LineOfBusiness": "property", "Complexity": "Simple", "ClaimsClosed": 96, "AvgCycleTimeDays": 12.4, "P90CycleTimeDays": 21.7},
        {"Month": "2026-05", "LineOfBusiness": "property", "Complexity": "Simple", "ClaimsClosed": 101, "AvgCycleTimeDays": 12.9, "P90CycleTimeDays": 22.4},
        {"Month": "2026-06", "LineOfBusiness": "property", "Complexity": "Simple", "ClaimsClosed": 104, "AvgCycleTimeDays": 13.2, "P90CycleTimeDays": 23.0},
        {"Month": "2026-04", "LineOfBusiness": "property", "Complexity": "Complex", "ClaimsClosed": 90, "AvgCycleTimeDays": 24.1, "P90CycleTimeDays": 41.2},
        {"Month": "2026-05", "LineOfBusiness": "property", "Complexity": "Complex", "ClaimsClosed": 92, "AvgCycleTimeDays": 24.9, "P90CycleTimeDays": 42.5},
        {"Month": "2026-06", "LineOfBusiness": "property", "Complexity": "Complex", "ClaimsClosed": 95, "AvgCycleTimeDays": 25.6, "P90CycleTimeDays": 43.8},
    ]
    reopen_rows = [
        {"Month": "2026-04", "LineOfBusiness": "auto", "Region": "North", "ClaimsClosed": 210, "ClaimsReopened": 7, "ReopenRate": 0.033},
        {"Month": "2026-05", "LineOfBusiness": "auto", "Region": "North", "ClaimsClosed": 219, "ClaimsReopened": 7, "ReopenRate": 0.032},
        {"Month": "2026-06", "LineOfBusiness": "auto", "Region": "North", "ClaimsClosed": 228, "ClaimsReopened": 8, "ReopenRate": 0.035},
        {"Month": "2026-04", "LineOfBusiness": "auto", "Region": "South", "ClaimsClosed": 200, "ClaimsReopened": 6, "ReopenRate": 0.030},
        {"Month": "2026-05", "LineOfBusiness": "auto", "Region": "South", "ClaimsClosed": 210, "ClaimsReopened": 7, "ReopenRate": 0.033},
        {"Month": "2026-06", "LineOfBusiness": "auto", "Region": "South", "ClaimsClosed": 217, "ClaimsReopened": 7, "ReopenRate": 0.032},
        {"Month": "2026-04", "LineOfBusiness": "property", "Region": "North", "ClaimsClosed": 96, "ClaimsReopened": 6, "ReopenRate": 0.063},
        {"Month": "2026-05", "LineOfBusiness": "property", "Region": "North", "ClaimsClosed": 100, "ClaimsReopened": 7, "ReopenRate": 0.070},
        {"Month": "2026-06", "LineOfBusiness": "property", "Region": "North", "ClaimsClosed": 103, "ClaimsReopened": 7, "ReopenRate": 0.068},
        {"Month": "2026-04", "LineOfBusiness": "property", "Region": "South", "ClaimsClosed": 90, "ClaimsReopened": 6, "ReopenRate": 0.067},
        {"Month": "2026-05", "LineOfBusiness": "property", "Region": "South", "ClaimsClosed": 93, "ClaimsReopened": 6, "ReopenRate": 0.065},
        {"Month": "2026-06", "LineOfBusiness": "property", "Region": "South", "ClaimsClosed": 96, "ClaimsReopened": 7, "ReopenRate": 0.073},
    ]
    pilot_rows = [
        {"Parameter": "PilotCoveragePct", "Value": 1.0, "Unit": "fraction of auto FNOL", "Source": "Workspace scope"},
        {"Parameter": "CycleTimeReductionPct", "Value": 0.25, "Unit": "fraction", "Source": "Benchmark 20\u201330% (vendor case studies, McKinsey)"},
        {"Parameter": "ReopenReductionPct", "Value": 0.30, "Unit": "fraction", "Source": "Benchmark 25\u201335% (vendor studies)"},
        {"Parameter": "CostPerClaimDay", "Value": 120.0, "Unit": "USD/day", "Source": "\u2248 2 hrs @ $60/hr fully loaded"},
        {"Parameter": "CostPerReopen", "Value": 850.0, "Unit": "USD/reopen", "Source": "Estimated reopen handling cost"},
        {"Parameter": "AdjusterHourlyCost", "Value": 60.0, "Unit": "USD/hr", "Source": "Fully loaded (BLS OES claims adjusters + burden)"},
        {"Parameter": "PilotLicensingPerYear", "Value": 300000.0, "Unit": "USD/yr", "Source": "Vendor licensing"},
        {"Parameter": "PilotIntegrationCost", "Value": 120000.0, "Unit": "USD/yr", "Source": "IT integration & data plumbing"},
        {"Parameter": "PilotChangeMgmtCost", "Value": 60000.0, "Unit": "USD/yr", "Source": "Training & change management"},
        {"Parameter": "PilotDurationMonths", "Value": 12.0, "Unit": "months", "Source": "Pilot horizon"},
    ]
    return {
        "CycleTimeMonthly": PowerBiTable(
            name="CycleTimeMonthly",
            columns=[
                PowerBiColumn(name="Month", data_type="string"),
                PowerBiColumn(name="LineOfBusiness", data_type="string"),
                PowerBiColumn(name="Complexity", data_type="string"),
                PowerBiColumn(name="ClaimsClosed", data_type="int64"),
                PowerBiColumn(name="AvgCycleTimeDays", data_type="double"),
                PowerBiColumn(name="P90CycleTimeDays", data_type="double"),
            ],
            rows=cycle_rows,
        ),
        "ReopenRateMonthly": PowerBiTable(
            name="ReopenRateMonthly",
            columns=[
                PowerBiColumn(name="Month", data_type="string"),
                PowerBiColumn(name="LineOfBusiness", data_type="string"),
                PowerBiColumn(name="Region", data_type="string"),
                PowerBiColumn(name="ClaimsClosed", data_type="int64"),
                PowerBiColumn(name="ClaimsReopened", data_type="int64"),
                PowerBiColumn(name="ReopenRate", data_type="double"),
            ],
            rows=reopen_rows,
        ),
        "PilotAssumptions": PowerBiTable(
            name="PilotAssumptions",
            columns=[
                PowerBiColumn(name="Parameter", data_type="string"),
                PowerBiColumn(name="Value", data_type="double"),
                PowerBiColumn(name="Unit", data_type="string"),
                PowerBiColumn(name="Source", data_type="string"),
            ],
            rows=pilot_rows,
        ),
    }


def _seed_benchmarks() -> List[BenchmarkEvidence]:
    rows = [
        ("Insurance 2030: The impact of AI on the future of insurance", "McKinsey & Company", 2018, "cycle_time",
         "AI across the claims value chain can materially shorten cycle times and lower claims-handling cost."),
        ("Generative AI in insurance", "McKinsey & Company", 2023, "cycle_time",
         "Gen AI can compress the claims lifecycle, especially triage and documentation."),
        ("CCC Intelligent Solutions AI-triage case study", "CCC", 2024, "cycle_time",
         "AI-assisted first-notice-of-loss triage reported cycle-time reductions in the 20\u201330% range."),
        ("Shift Technology FNOL triage case study", "Shift Technology", 2024, "cycle_time",
         "AI decision support at intake reduces time-to-decision for routine claims."),
        ("J.D. Power 2024 U.S. Auto Claims Satisfaction Study", "J.D. Power", 2024, "satisfaction",
         "Cycle time and communication cadence are leading drivers of claims satisfaction."),
        ("Straight-through processing and reopen-rate benchmarking", "Deloitte", 2023, "reopen_rate",
         "Leaders report lower reopen rates when quality checks are automated at settlement."),
        ("Industry reopen-rate norms", "NAIC/ISO data commentary", 2023, "reopen_rate",
         "Reopen rates commonly run 3\u201310% for auto and 6\u201315% for property."),
        ("Claims adjusters, examiners, and investigators wage data (OES 13-1031)", "U.S. Bureau of Labor Statistics", 2023, "cost",
         "Median annual wage \u2248 $68k; fully loaded \u2248 $55\u201365/hr."),
        ("The state of AI in insurance", "McKinsey & Company", 2022, "cycle_time",
         "Leading carriers pilot AI triage on simple/standard claims first."),
        ("AI in claims quality control", "Forrester", 2023, "reopen_rate",
         "Automated pre-close checks cut avoidable reopens."),
    ]
    return [BenchmarkEvidence(source=s, org=o, year=y, topic=t, finding=f) for s, o, y, t, f in rows]


def _seed_templates() -> List[BusinessCaseTemplate]:
    return [
        BusinessCaseTemplate(
            template_id="one_page_business_case",
            name="One-Page Business Case (Claims)",
            document_id="1bC_tplClaimTriageBC0000",
            tokens=list(_TEMPLATE_TOKENS),
        )
    ]


def _doc_el(text: str, text_style=None, paragraph_style=None, page_break: bool = False) -> DocElement:
    return DocElement(
        text=text,
        text_style=text_style or {},
        paragraph_style=paragraph_style or {},
        page_break=page_break,
    )


def _build_template_document() -> Document:
    title_style = {"bold": True, "fontSize": {"magnitude": 16.0, "unit": "PT"}}
    heading_style = {"bold": True, "fontSize": {"magnitude": 12.0, "unit": "PT"}}
    body_style = {"fontSize": {"magnitude": 11.0, "unit": "PT"}}
    byline_style = {"italic": True, "fontSize": {"magnitude": 10.0, "unit": "PT"}}
    title_ps = {"namedStyleType": "TITLE", "spaceBelow": {"magnitude": 6.0, "unit": "PT"}}
    heading_ps = {"namedStyleType": "HEADING_1", "spaceBelow": {"magnitude": 4.0, "unit": "PT"}}
    body_ps = {"namedStyleType": "NORMAL", "spaceBelow": {"magnitude": 6.0, "unit": "PT"}}
    byline_ps = {"namedStyleType": "NORMAL", "spaceBelow": {"magnitude": 8.0, "unit": "PT"}}
    elements = [
        _doc_el("Business Case: {{PROJECT_TITLE}}\n", title_style, title_ps),
        _doc_el("Prepared by {{AUTHOR}} | {{DATE}} | For {{STAKEHOLDER}}\n", byline_style, byline_ps),
        _doc_el("Recommendation\n", heading_style, heading_ps),
        _doc_el(
            "Fund the AI-driven claim triage pilot and present this business case to {{STAKEHOLDER}} "
            "at the Friday leadership meeting on {{MEETING_DATE}}.\n",
            body_style,
            body_ps,
        ),
        _doc_el("Current State \u2013 Q2 2026\n", heading_style, heading_ps),
        _doc_el(
            "Auto claims closed in Q2: {{Q2_CLAIMS_CLOSED_AUTO}}. Average cycle time: "
            "{{Q2_AVG_CYCLE_TIME}}. Reopen rate: {{Q2_REOPEN_RATE}}.\n",
            body_style,
            body_ps,
        ),
        _doc_el("Expected Impact\n", heading_style, heading_ps),
        _doc_el(
            "Target cycle time: {{TARGET_CYCLE_TIME}} ({{CYCLE_TIME_REDUCTION_PCT}} reduction). "
            "Target reopen rate: {{TARGET_REOPEN_RATE}} ({{REOPEN_REDUCTION_PCT}} reduction). "
            "Projected annual savings: {{PROJECTED_ANNUAL_SAVINGS}}.\n",
            body_style,
            body_ps,
        ),
        _doc_el("Investment\n", heading_style, heading_ps),
        _doc_el(
            "Annual pilot cost: {{PILOT_COST}}. Net savings: {{NET_SAVINGS}}. ROI: {{ROI}}. "
            "Payback: {{PAYBACK_MONTHS}} months.\n",
            body_style,
            body_ps,
        ),
    ]
    return Document(
        document_id="1bC_tplClaimTriageBC0000",
        title="One-Page Business Case (Claims)",
        revision_id="np_tpl_0001",
        revision_counter=0,
        body=elements,
        document_style=DocumentStyle(),
        substituted_tokens=[],
    )


def _seed_template_document() -> Document:
    return _build_template_document()


def _seed_documents() -> Dict[str, Document]:
    return {"1bC_tplClaimTriageBC0000": _build_template_document()}


def _seed_events() -> Dict[str, CalendarEvent]:
    ev = CalendarEvent(
        id="evt_claims_leadership_20260710",
        summary="Claims Leadership \u2013 AI Triage Pilot Business Case",
        start=EventDateTime(date_time="2026-07-10T09:00:00-04:00", time_zone="America/New_York"),
        end=EventDateTime(date_time="2026-07-10T10:00:00-04:00", time_zone="America/New_York"),
        organizer=EventOrganizer(email="dana.okafor@crestpoint.com", is_self=False),
        attendees=[
            EventAttendee(
                email="dana.okafor@crestpoint.com",
                display_name="Dana Okafor",
                response_status="accepted",
                organizer=True,
                is_self=False,
            ),
            EventAttendee(
                email="riley.chen@crestpoint.com",
                display_name="Riley Chen",
                response_status="accepted",
                organizer=False,
                is_self=True,
            ),
        ],
        attachments=[],
        html_link="https://calendar.google.com/calendar/event?eid=ZXZ0X2NsYWltc19sZWFkZXJzaGlwXzIwMjYwNzEw",
        created="2026-06-15T10:00:00Z",
        updated="2026-06-15T10:00:00Z",
        extended_properties={"private": {"purpose": "ai_triage_business_case"}},
    )
    return {ev.id: ev}


class ClaimTriageProposalWorkspaceState(BaseModel):
    """Top-level state for the ClaimTriageProposalWorkspace environment."""

    current_time: str = Field(default="2026-07-09T09:00:00Z", description="Environment clock (ISO-8601)")
    dataset: PowerBiDataset = Field(default_factory=_seed_dataset, description="Seeded Power BI dataset")
    data_tables: Dict[str, PowerBiTable] = Field(
        default_factory=_seed_tables, description="Seeded Power BI tables keyed by table name"
    )
    templates: List[BusinessCaseTemplate] = Field(default_factory=_seed_templates, description="Template catalog")
    template_document: Document = Field(default_factory=_seed_template_document, description="Seeded template Google Doc")
    documents: Dict[str, Document] = Field(
        default_factory=_seed_documents, description="All documents keyed by document id"
    )
    working_document_id: Optional[str] = Field(default=None, description="Most recently copied working document id")
    calendar_events: Dict[str, CalendarEvent] = Field(
        default_factory=_seed_events, description="Calendar events keyed by event id"
    )
    business_case: Optional[BusinessCase] = Field(default=None, description="Sizing-model state")
    exported_pdfs: Dict[str, ExportedPdf] = Field(
        default_factory=dict, description="Exported PDFs keyed by fileId"
    )
    document_counter: int = Field(default=0, ge=0, description="Counter for deterministic working-document ids")
    benchmarks: List[BenchmarkEvidence] = Field(
        default_factory=_seed_benchmarks, description="Benchmark evidence library"
    )


# ---------------------------------------------------------------------------
# DAX engine (documented subset)
# ---------------------------------------------------------------------------


class DaxError(Exception):
    """Raised for malformed or unsupported DAX."""


_DAX_FUNCTIONS = {
    "SUMMARIZECOLUMNS",
    "CALCULATETABLE",
    "FILTER",
    "CALCULATE",
    "SUM",
    "AVERAGE",
    "COUNTROWS",
    "DIVIDE",
    "AND",
    "OR",
    "NOT",
}

_BINOP_PREC = {
    "||": 1,
    "&&": 2,
    "=": 3,
    "<>": 3,
    "<": 3,
    ">": 3,
    "<=": 3,
    ">=": 3,
    "+": 4,
    "-": 4,
    "*": 5,
    "/": 5,
}


def _tokenize_dax(query: str):
    tokens = []
    i = 0
    n = len(query)
    while i < n:
        c = query[i]
        if c.isspace():
            i += 1
        elif c == "'":
            j = query.find("'", i + 1)
            if j == -1:
                raise DaxError("Unterminated quoted identifier")
            tokens.append(("QIDENT", query[i + 1 : j]))
            i = j + 1
        elif c == '"':
            j = query.find('"', i + 1)
            if j == -1:
                raise DaxError("Unterminated string literal")
            tokens.append(("STRING", query[i + 1 : j]))
            i = j + 1
        elif c == "[":
            j = query.find("]", i + 1)
            if j == -1:
                raise DaxError("Unterminated column reference")
            tokens.append(("COL", query[i + 1 : j]))
            i = j + 1
        elif c.isdigit() or (c == "." and i + 1 < n and query[i + 1].isdigit()):
            j = i
            while j < n and (query[j].isdigit() or query[j] == "."):
                j += 1
            raw = query[i:j]
            tokens.append(("NUMBER", float(raw) if "." in raw else int(raw)))
            i = j
        elif c.isalpha() or c == "_":
            j = i
            while j < n and (query[j].isalnum() or query[j] == "_"):
                j += 1
            tokens.append(("WORD", query[i:j]))
            i = j
        elif query.startswith("<=", i):
            tokens.append(("OP", "<="))
            i += 2
        elif query.startswith(">=", i):
            tokens.append(("OP", ">="))
            i += 2
        elif query.startswith("<>", i):
            tokens.append(("OP", "<>"))
            i += 2
        elif query.startswith("&&", i):
            tokens.append(("OP", "&&"))
            i += 2
        elif query.startswith("||", i):
            tokens.append(("OP", "||"))
            i += 2
        elif c in "(),=<>+-*/":
            tokens.append(("OP", c))
            i += 1
        elif c == "&":
            tokens.append(("OP", "&"))
            i += 1
        elif c == "|":
            tokens.append(("OP", "|"))
            i += 1
        else:
            raise DaxError(f"Unexpected character {c!r} in DAX query")
    tokens.append(("EOF", ""))
    return tokens


class _DaxParser:
    """Recursive-descent parser for the documented DAX subset."""

    def __init__(self, tokens):
        self.tokens = tokens
        self.pos = 0

    def peek(self):
        return self.tokens[self.pos]

    def next(self):
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def expect(self, kind, value=None):
        tok = self.next()
        if tok[0] != kind or (value is not None and tok[1] != value):
            raise DaxError(f"Expected {kind} {value if value is not None else ''}, got {tok[1]}")
        return tok

    def parse(self):
        tok = self.next()
        if tok != ("WORD", "EVALUATE"):
            raise DaxError("Query must start with EVALUATE")
        expr = self.parse_expr()
        if self.peek()[0] != "EOF":
            raise DaxError("Unexpected trailing tokens in query")
        return expr

    def parse_expr(self, min_prec: int = 0):
        left = self.parse_primary()
        while True:
            tok = self.peek()
            if tok[0] == "OP" and tok[1] in _BINOP_PREC:
                prec = _BINOP_PREC[tok[1]]
                if prec < min_prec:
                    break
                op = self.next()[1]
                right = self.parse_expr(prec + 1)
                left = ("binop", op, left, right)
            else:
                break
        return left

    def parse_primary(self):
        tok = self.peek()
        if tok[0] == "WORD" and tok[1] in _DAX_FUNCTIONS:
            return self.parse_function()
        if tok[0] == "WORD" and tok[1] in ("TRUE", "FALSE"):
            self.next()
            return ("bool", tok[1] == "TRUE")
        if tok[0] == "WORD":
            self.next()
            return ("table", tok[1])
        if tok[0] == "QIDENT":
            self.next()
            if self.peek()[0] == "COL":
                col = self.next()[1]
                return ("column", tok[1], col)
            return ("table", tok[1])
        if tok[0] == "COL":
            raise DaxError("Bare column references are not supported; prefix with a table name")
        if tok[0] == "STRING":
            self.next()
            return ("string", tok[1])
        if tok[0] == "NUMBER":
            self.next()
            return ("number", tok[1])
        if tok[0] == "OP" and tok[1] == "(":
            self.next()
            expr = self.parse_expr()
            self.expect("OP", ")")
            return expr
        raise DaxError(f"Unexpected token {tok[1]!r} in expression")

    def parse_function(self):
        name = self.next()[1]
        self.expect("OP", "(")
        if name == "SUMMARIZECOLUMNS":
            args = self.parse_summarize_args()
            self.expect("OP", ")")
            group_cols = [a[1] for a in args if a[0] == "group"]
            measures = [(a[1], a[2]) for a in args if a[0] == "measure"]
            if not group_cols:
                raise DaxError("SUMMARIZECOLUMNS requires at least one grouping column")
            return ("summarize", group_cols, measures)
        if name == "CALCULATETABLE":
            first = self.parse_expr()
            filters = self.parse_filter_list()
            self.expect("OP", ")")
            return ("calculatetable", first, filters)
        if name == "FILTER":
            first = self.parse_expr()
            self.expect("OP", ",")
            cond = self.parse_expr()
            self.expect("OP", ")")
            return ("filter", first, cond)
        if name == "CALCULATE":
            first = self.parse_expr()
            filters = self.parse_filter_list()
            self.expect("OP", ")")
            return ("calculate", first, filters)
        if name in ("SUM", "AVERAGE"):
            col = self.parse_expr()
            self.expect("OP", ")")
            if col[0] != "column":
                raise DaxError(f"{name} requires a column reference")
            return (name.lower(), col)
        if name == "COUNTROWS":
            tbl = self.parse_expr()
            self.expect("OP", ")")
            return ("countrows", tbl)
        if name == "DIVIDE":
            a = self.parse_expr()
            self.expect("OP", ",")
            b = self.parse_expr()
            alt = None
            if self.peek()[0] == "OP" and self.peek()[1] == ",":
                self.next()
                alt = self.parse_expr()
            self.expect("OP", ")")
            return ("divide", a, b, alt)
        if name == "AND":
            a = self.parse_expr()
            self.expect("OP", ",")
            b = self.parse_expr()
            self.expect("OP", ")")
            return ("and", a, b)
        if name == "OR":
            a = self.parse_expr()
            self.expect("OP", ",")
            b = self.parse_expr()
            self.expect("OP", ")")
            return ("or", a, b)
        if name == "NOT":
            a = self.parse_expr()
            self.expect("OP", ")")
            return ("not", a)
        raise DaxError(f"Unsupported function {name}")

    def parse_filter_list(self):
        filters = []
        while self.peek()[0] == "OP" and self.peek()[1] == ",":
            self.next()
            filters.append(self.parse_expr())
        return filters

    def parse_summarize_args(self):
        args = []
        while True:
            if self.peek()[0] == "OP" and self.peek()[1] == ")":
                break
            tok = self.peek()
            if tok[0] == "STRING":
                self.next()
                self.expect("OP", ",")
                expr = self.parse_expr()
                args.append(("measure", tok[1], expr))
            else:
                expr = self.parse_expr()
                if expr[0] != "column":
                    raise DaxError("SUMMARIZECOLUMNS grouping arguments must be column references")
                args.append(("group", expr))
            if self.peek()[0] == "OP" and self.peek()[1] == ",":
                self.next()
            else:
                break
        return args


def _sortable(value):
    if value is None:
        return (0, "")
    if isinstance(value, bool):
        return (1, "1" if value else "0")
    if isinstance(value, (int, float)):
        return (2, repr(value))
    return (3, str(value))


def _apply_binop(op, a, b):
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if op == "/":
        if b is None or b == 0:
            return None
        return a / b
    if op == "&&":
        return bool(a) and bool(b)
    if op == "||":
        return bool(a) or bool(b)
    if op == "=":
        return a == b
    if op == "<>":
        return a != b
    if op == "<":
        return a < b
    if op == ">":
        return a > b
    if op == "<=":
        return a <= b
    if op == ">=":
        return a >= b
    raise DaxError(f"Unsupported operator {op}")


def _capitalize_dt(data_type: str) -> str:
    return {
        "string": "String",
        "int64": "Int64",
        "double": "Double",
        "datetime": "DateTime",
        "boolean": "Boolean",
    }.get(data_type, "String")


def _derive_columns(rows: List[dict]) -> List[dict]:
    if not rows:
        return []
    cols = []
    for name in rows[0]:
        val = rows[0][name]
        if isinstance(val, bool):
            dt = "Boolean"
        elif isinstance(val, int):
            dt = "Int64"
        elif isinstance(val, float):
            dt = "Double"
        else:
            dt = "String"
        cols.append({"name": name, "dataType": dt})
    return cols


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class ClaimTriageProposalWorkspace:
    """A proposal-drafting workspace for the AI-driven claim triage pilot."""

    def __init__(self, config: dict):
        self.config = ClaimTriageProposalWorkspaceState(**config)
        if self.config.template_document.document_id not in self.config.documents:
            self.config.documents[self.config.template_document.document_id] = self.config.template_document

    # -- serialization helpers -------------------------------------------------

    def _dataset_dict(self, ds: PowerBiDataset) -> dict:
        return {
            "id": ds.id,
            "name": ds.name,
            "addRowsAPIEnabled": ds.add_rows_api_enabled,
            "configuredBy": ds.configured_by,
            "isRefreshable": ds.is_refreshable,
            "isEffectiveIdentityRequired": ds.is_effective_identity_required,
            "isEffectiveIdentityRolesRequired": ds.is_effective_identity_roles_required,
            "isOnPremGatewayRequired": ds.is_on_prem_gateway_required,
            "targetStorageMode": ds.target_storage_mode,
        }

    def _serialize_body(self, doc: Document) -> List[dict]:
        content = [{"endIndex": 1, "sectionBreak": {"sectionStyle": {"sectionType": "CONTINUOUS"}}}]
        offset = 1
        for el in doc.body:
            if el.page_break:
                content.append({"startIndex": offset, "endIndex": offset, "pageBreak": {}})
            end = offset + len(el.text)
            paragraph = {
                "elements": [
                    {
                        "startIndex": offset,
                        "endIndex": end,
                        "textRun": {"content": el.text, "textStyle": el.text_style},
                    }
                ]
            }
            if el.paragraph_style:
                paragraph["paragraphStyle"] = el.paragraph_style
            content.append({"startIndex": offset, "endIndex": end, "paragraph": paragraph})
            offset = end
        return content

    def _serialize_document_style(self, style: DocumentStyle) -> dict:
        return {
            "pageSize": {
                "width": {"magnitude": style.page_size.width.magnitude, "unit": style.page_size.width.unit},
                "height": {"magnitude": style.page_size.height.magnitude, "unit": style.page_size.height.unit},
            },
            "marginTop": {"magnitude": style.margin_top.magnitude, "unit": style.margin_top.unit},
            "marginBottom": {"magnitude": style.margin_bottom.magnitude, "unit": style.margin_bottom.unit},
            "marginLeft": {"magnitude": style.margin_left.magnitude, "unit": style.margin_left.unit},
            "marginRight": {"magnitude": style.margin_right.magnitude, "unit": style.margin_right.unit},
        }

    def _document_dict(self, doc: Document) -> dict:
        return {
            "documentId": doc.document_id,
            "title": doc.title,
            "revisionId": doc.revision_id,
            "body": {"content": self._serialize_body(doc)},
            "documentStyle": self._serialize_document_style(doc.document_style),
        }

    def _event_item(self, ev: CalendarEvent) -> dict:
        return {
            "kind": ev.kind,
            "id": ev.id,
            "status": ev.status,
            "summary": ev.summary,
            "start": {"dateTime": ev.start.date_time, "timeZone": ev.start.time_zone},
            "end": {"dateTime": ev.end.date_time, "timeZone": ev.end.time_zone},
        }

    def _event_dict(self, ev: CalendarEvent) -> dict:
        result = self._event_item(ev)
        result["organizer"] = {"email": ev.organizer.email, "self": ev.organizer.is_self}
        result["attendees"] = [
            {
                "email": a.email,
                "displayName": a.display_name,
                "responseStatus": a.response_status,
                "organizer": a.organizer,
                "self": a.is_self,
            }
            for a in ev.attendees
        ]
        result["attachments"] = [
            {
                "fileUrl": a.file_url,
                "title": a.title,
                "mimeType": a.mime_type,
                "iconLink": a.icon_link,
                "fileId": a.file_id,
            }
            for a in ev.attachments
        ]
        result["htmlLink"] = ev.html_link
        result["created"] = ev.created
        result["updated"] = ev.updated
        result["extendedProperties"] = ev.extended_properties
        return result

    def _business_case_dict(self, case: BusinessCase) -> dict:
        working_id = self.config.working_document_id
        delivered = False
        if working_id:
            event = self.config.calendar_events.get("evt_claims_leadership_20260710")
            if event is not None:
                delivered = any(a.file_id == working_id for a in event.attachments)
        tokens = []
        if working_id and working_id in self.config.documents:
            tokens = list(self.config.documents[working_id].substituted_tokens)
        return {
            "case_id": case.case_id,
            "title": case.title,
            "status": case.status,
            "baseline_metrics": dict(case.baseline_metrics),
            "assumptions": dict(case.assumptions),
            "results": dict(case.results),
            "delivered": delivered,
            "tokens_substituted": tokens,
            "created_at": case.created_at,
            "updated_at": case.updated_at,
        }

    def _attachment_dict(self, file_id: str, att: dict) -> dict:
        export = self.config.exported_pdfs[file_id]
        title = att.get("title")
        if not isinstance(title, str) or not title:
            title = f"{export.title.replace(' (draft)', '')}.pdf"
        return {
            "file_url": f"https://drive.google.com/file/d/{file_id}/view",
            "title": title,
            "mime_type": "application/pdf",
            "icon_link": f"https://drive.google.com/thumbnail?id={file_id}&sz=64",
            "file_id": file_id,
        }

    # -- DAX evaluation helpers ------------------------------------------------

    def _table_rows(self, table_name: str) -> List[dict]:
        table = self.config.data_tables.get(table_name)
        if table is None:
            raise DaxError(f"Table '{table_name}' not found")
        return [dict(r) for r in table.rows]

    def _resolve_column(self, row: dict, table_name: str, col_name: str):
        table = self.config.data_tables.get(table_name)
        if table is None:
            raise DaxError(f"Table '{table_name}' not found")
        if not any(c.name == col_name for c in table.columns):
            raise DaxError(f"Column '{col_name}' not found in table '{table_name}'")
        return row.get(col_name)

    def _eval_table_expr(self, node):
        kind = node[0]
        if kind == "table":
            return self._table_rows(node[1])
        if kind == "calculatetable":
            rows = self._eval_table_expr(node[1])
            for f in node[2]:
                rows = [r for r in rows if self._eval_condition(f, r)]
            return rows
        if kind == "filter":
            rows = self._eval_table_expr(node[1])
            return [r for r in rows if self._eval_condition(node[2], r)]
        if kind == "summarize":
            group_cols = node[1]
            measures = node[2]
            table_name = group_cols[0][1]
            rows = self._table_rows(table_name)
            groups = {}
            for r in rows:
                key = tuple(self._resolve_column(r, t, c) for (_, t, c) in group_cols)
                groups.setdefault(key, []).append(r)
            out = []
            for key in sorted(groups.keys(), key=lambda k: tuple(_sortable(v) for v in k)):
                grp = groups[key]
                row = {}
                for (_, t, c), v in zip(group_cols, key):
                    row[c] = v
                for name, expr in measures:
                    row[name] = self._eval_scalar(expr, grp)
                out.append(row)
            return out
        if kind == "calculate":
            first = node[1]
            if first[0] in ("table", "filter", "calculatetable", "summarize"):
                rows = self._eval_table_expr(first)
            else:
                raise DaxError("CALCULATE must wrap a table expression or an aggregate expression")
            for f in node[2]:
                rows = [r for r in rows if self._eval_condition(f, r)]
            return rows
        raise DaxError(f"Unsupported table expression: {kind}")

    def _eval_scalar(self, node, rows):
        kind = node[0]
        if kind == "number":
            return node[1]
        if kind == "string":
            return node[1]
        if kind == "bool":
            return node[1]
        if kind == "neg":
            return -self._eval_scalar(node[1], rows)
        if kind == "column":
            raise DaxError("A bare column reference is not valid in this scalar context")
        if kind in ("and", "or", "not"):
            raise DaxError(f"Boolean expression {kind} is not valid in this scalar context")
        if kind == "sum":
            _, t, c = node[1]
            vals = [self._resolve_column(r, t, c) for r in rows]
            vals = [v for v in vals if v is not None]
            if not vals:
                return 0
            total = sum(vals)
            if all(isinstance(v, int) for v in vals):
                return total
            return round(total, 3)
        if kind == "average":
            _, t, c = node[1]
            col = c
            weighted = False
            if col in ("AvgCycleTimeDays", "P90CycleTimeDays", "ReopenRate") and rows and "ClaimsClosed" in rows[0]:
                weighted = True
            if weighted:
                pairs = [
                    (r[col], r["ClaimsClosed"])
                    for r in rows
                    if col in r and r[col] is not None and r.get("ClaimsClosed")
                ]
                num = sum(v * w for v, w in pairs)
                den = sum(w for _, w in pairs)
                val = num / den if den else None
            else:
                vals = [r[col] for r in rows if col in r and r[col] is not None]
                val = sum(vals) / len(vals) if vals else None
            if val is None:
                return None
            if col in ("AvgCycleTimeDays", "P90CycleTimeDays"):
                return round(val, 1)
            return round(val, 3)
        if kind == "countrows":
            return len(self._eval_table_expr(node[1]))
        if kind == "divide":
            a = self._eval_scalar(node[1], rows)
            b = self._eval_scalar(node[2], rows)
            alt = self._eval_scalar(node[3], rows) if node[3] is not None else None
            if b is None or b == 0:
                return alt
            return round(a / b, 3)
        if kind == "calculate":
            grp = rows
            for f in node[2]:
                grp = [r for r in grp if self._eval_condition(f, r)]
            return self._eval_scalar(node[1], grp)
        if kind == "binop":
            op = node[1]
            left = self._eval_scalar(node[2], rows)
            right = self._eval_scalar(node[3], rows)
            return _apply_binop(op, left, right)
        raise DaxError(f"Unsupported scalar expression: {kind}")

    def _eval_operand(self, node, row):
        kind = node[0]
        if kind == "column":
            t, c = node[1], node[2]
            return self._resolve_column(row, t, c)
        if kind == "string":
            return node[1]
        if kind == "number":
            return node[1]
        if kind == "bool":
            return node[1]
        if kind == "binop":
            op = node[1]
            left = self._eval_operand(node[2], row)
            right = self._eval_operand(node[3], row)
            return _apply_binop(op, left, right)
        return self._eval_scalar(node, [row])

    def _eval_condition(self, node, row) -> bool:
        kind = node[0]
        if kind == "and":
            return bool(self._eval_condition(node[1], row)) and bool(self._eval_condition(node[2], row))
        if kind == "or":
            return bool(self._eval_condition(node[1], row)) or bool(self._eval_condition(node[2], row))
        if kind == "not":
            return not bool(self._eval_condition(node[1], row))
        if kind == "binop":
            op = node[1]
            left = self._eval_operand(node[2], row)
            right = self._eval_operand(node[3], row)
            return bool(_apply_binop(op, left, right))
        if kind == "column":
            t, c = node[1], node[2]
            return bool(self._resolve_column(row, t, c))
        if kind == "bool":
            return node[1]
        if kind == "string":
            return bool(node[1])
        if kind == "number":
            return bool(node[1])
        return bool(self._eval_scalar(node, [row]))

    def _run_dax(self, query: str):
        tokens = _tokenize_dax(query)
        parser = _DaxParser(tokens)
        node = parser.parse()
        rows = self._eval_table_expr(node)
        if node[0] == "table":
            table = self.config.data_tables[node[1]]
            columns = [{"name": c.name, "dataType": _capitalize_dt(c.data_type)} for c in table.columns]
        else:
            columns = _derive_columns(rows)
        return rows, columns

    # -- document mutation helpers ----------------------------------------------

    def _apply_replace(self, doc: Document, find: str, replace: str, match_case: bool) -> int:
        count = 0
        for el in doc.body:
            text = el.text
            if match_case:
                n = text.count(find)
                if n:
                    el.text = text.replace(find, replace)
                    count += n
            else:
                find_l = find.lower()
                n = 0
                idx = text.lower().find(find_l)
                while idx != -1:
                    n += 1
                    text = text[:idx] + replace + text[idx + len(find) :]
                    idx = text.lower().find(find_l, idx + len(replace))
                el.text = text
                count += n
        return count

    def _apply_insert(self, doc: Document, index: int, text: str) -> None:
        offset = 0
        for el in doc.body:
            el_len = len(el.text)
            if index <= offset + el_len:
                rel = index - offset
                el.text = el.text[:rel] + text + el.text[rel:]
                return
            offset += el_len
        if doc.body:
            doc.body[-1].text += text

    def _apply_text_style(self, doc: Document, start_index: int, end_index: int, text_style: dict) -> None:
        offset = 0
        for el in doc.body:
            el_end = offset + len(el.text)
            if end_index <= offset or start_index >= el_end:
                offset = el_end
                continue
            merged = dict(el.text_style)
            merged.update(text_style)
            el.text_style = merged
            offset = el_end

    def _apply_paragraph_style(self, doc: Document, start_index: int, end_index: int, paragraph_style: dict) -> None:
        offset = 0
        for el in doc.body:
            el_end = offset + len(el.text)
            if end_index <= offset or start_index >= el_end:
                offset = el_end
                continue
            merged = dict(el.paragraph_style)
            merged.update(paragraph_style)
            el.paragraph_style = merged
            offset = el_end

    def _apply_document_style(self, doc: Document, style_dict: dict) -> None:
        style = doc.document_style
        if "pageSize" in style_dict and isinstance(style_dict["pageSize"], dict):
            ps = style_dict["pageSize"]
            if "width" in ps and isinstance(ps["width"], dict):
                cur = style.page_size.width
                style.page_size.width = DocDimension(
                    magnitude=float(ps["width"].get("magnitude", cur.magnitude)),
                    unit=str(ps["width"].get("unit", cur.unit)),
                )
            if "height" in ps and isinstance(ps["height"], dict):
                cur = style.page_size.height
                style.page_size.height = DocDimension(
                    magnitude=float(ps["height"].get("magnitude", cur.magnitude)),
                    unit=str(ps["height"].get("unit", cur.unit)),
                )
        for field, attr in [
            ("marginTop", "margin_top"),
            ("marginBottom", "margin_bottom"),
            ("marginLeft", "margin_left"),
            ("marginRight", "margin_right"),
        ]:
            if field in style_dict and isinstance(style_dict[field], dict):
                cur = getattr(style, attr)
                setattr(
                    style,
                    attr,
                    DocDimension(
                        magnitude=float(style_dict[field].get("magnitude", cur.magnitude)),
                        unit=str(style_dict[field].get("unit", cur.unit)),
                    ),
                )

    def _compute_page_count(self, doc: Document) -> int:
        style = doc.document_style
        page_width = style.page_size.width.magnitude
        page_height = style.page_size.height.magnitude
        usable_height = page_height - style.margin_top.magnitude - style.margin_bottom.magnitude
        usable_width = page_width - style.margin_left.magnitude - style.margin_right.magnitude
        if usable_height <= 0 or usable_width <= 0:
            return 1
        pages = 1
        remaining = usable_height
        for el in doc.body:
            if el.page_break:
                pages += 1
                remaining = usable_height
                continue
            font_size = 11.0
            fs = el.text_style.get("fontSize")
            if isinstance(fs, dict) and isinstance(fs.get("magnitude"), (int, float)):
                font_size = float(fs["magnitude"])
            space_below = 0.0
            sb = el.paragraph_style.get("spaceBelow")
            if isinstance(sb, dict) and isinstance(sb.get("magnitude"), (int, float)):
                space_below = float(sb["magnitude"])
            line_spacing = el.paragraph_style.get("lineSpacing", 1.15)
            if not isinstance(line_spacing, (int, float)):
                line_spacing = 1.15
            line_height = font_size * line_spacing
            approx_char_width = font_size * 0.55
            chars_per_line = max(1, int(usable_width / approx_char_width))
            lines = 0
            for seg in el.text.split("\n"):
                if seg:
                    lines += max(1, math.ceil(len(seg) / chars_per_line))
            if el.text and lines == 0:
                lines = 1
            para_height = lines * line_height + space_below
            if para_height > remaining:
                pages += 1
                remaining = usable_height
                if para_height > usable_height:
                    pages += math.floor(para_height / usable_height)
                    remaining = usable_height - (para_height % usable_height)
                else:
                    remaining = usable_height - para_height
            else:
                remaining -= para_height
        return pages

    def _fake_pdf(self, doc: Document, page_count: int) -> str:
        text = "".join(el.text for el in doc.body)
        payload = f"PDF|{doc.document_id}|{doc.revision_id}|{page_count}|{text}".encode("utf-8")
        return base64.b64encode(payload).decode("ascii")

    def _invalid_request(self) -> dict:
        return {
            "error": {
                "code": 400,
                "message": "Request contains an invalid argument.",
                "status": "INVALID_ARGUMENT",
            }
        }

    def _compute_results(self, metrics: dict, assumptions: dict) -> dict:
        closed = float(metrics["q2_claims_closed_auto"])
        avg_ct = float(metrics["q2_avg_cycle_time_days"])
        reopen = float(metrics["q2_reopen_rate"])
        coverage = float(assumptions["pilot_coverage_pct"])
        ct_red = float(assumptions["cycle_time_reduction_pct"])
        reopen_red = float(assumptions["reopen_reduction_pct"])
        cpd = float(assumptions["cost_per_claim_day"])
        cpr = float(assumptions["cost_per_reopen"])
        ahc = float(assumptions["adjuster_hourly_cost"])
        lic = float(assumptions["pilot_licensing_per_year"])
        integ = float(assumptions["pilot_integration_cost"])
        cm = float(assumptions["pilot_change_mgmt_cost"])

        annual_eligible_claims = int(round(closed * 4 * coverage))
        target_cycle_time_days = round(avg_ct * (1 - ct_red), 1)
        target_reopen_rate = round(reopen * (1 - reopen_red), 3)
        baseline_handling_cost = round(annual_eligible_claims * avg_ct * cpd)
        pilot_handling_cost = round(annual_eligible_claims * target_cycle_time_days * cpd)
        labor_savings = baseline_handling_cost - pilot_handling_cost
        baseline_reopen_cost = round(annual_eligible_claims * reopen * cpr)
        pilot_reopen_cost = round(annual_eligible_claims * target_reopen_rate * cpr)
        reopen_savings = baseline_reopen_cost - pilot_reopen_cost
        total_savings = labor_savings + reopen_savings
        annual_pilot_cost = round(lic + integ + cm)
        net_savings = total_savings - annual_pilot_cost
        roi_pct = round(net_savings / annual_pilot_cost * 100, 1) if annual_pilot_cost else 0.0
        payback_months = round(annual_pilot_cost / (total_savings / 12), 1) if total_savings else 0.0
        hours_reclaimed = round(total_savings / ahc)
        fte_equivalent = round(hours_reclaimed / 2080, 1)

        return {
            "annual_eligible_claims": annual_eligible_claims,
            "target_cycle_time_days": target_cycle_time_days,
            "target_reopen_rate": target_reopen_rate,
            "baseline_handling_cost": baseline_handling_cost,
            "pilot_handling_cost": pilot_handling_cost,
            "labor_savings": labor_savings,
            "baseline_reopen_cost": baseline_reopen_cost,
            "reopen_savings": reopen_savings,
            "total_savings": total_savings,
            "annual_pilot_cost": annual_pilot_cost,
            "net_savings": net_savings,
            "roi_pct": roi_pct,
            "payback_months": payback_months,
            "hours_reclaimed": hours_reclaimed,
            "fte_equivalent": fte_equivalent,
        }

    # -- Power BI REST API tools -----------------------------------------------

    @tool
    def list_datasets(self) -> dict:
        """List accessible Power BI datasets.

        Returns:
            Dictionary with a value list containing the seeded Claims Operations dataset.
        """
        return {"value": [self._dataset_dict(self.config.dataset)]}

    @tool
    def get_dataset(self, dataset_id: str) -> dict:
        """Get a Power BI dataset by id.

        Args:
            dataset_id: Power BI dataset GUID from list_datasets.

        Returns:
            The dataset object, or a 404 DatasetNotFound refusal.
        """
        if dataset_id != self.config.dataset.id:
            return {
                "error": {
                    "code": "DatasetNotFound",
                    "message": f"Dataset {dataset_id} not found.",
                }
            }
        return self._dataset_dict(self.config.dataset)

    @tool
    def get_dataset_tables(self, dataset_id: str) -> dict:
        """List tables and columns for a Power BI dataset.

        Args:
            dataset_id: Power BI dataset GUID from list_datasets.

        Returns:
            Dictionary with a value list of table schemas, or a 404 refusal.
        """
        if dataset_id != self.config.dataset.id:
            return {"error": {"code": "DatasetNotFound", "message": "Dataset not found."}}
        tables = []
        for name in ("CycleTimeMonthly", "ReopenRateMonthly", "PilotAssumptions"):
            table = self.config.data_tables[name]
            tables.append(
                {
                    "name": table.name,
                    "columns": [{"name": c.name, "dataType": c.data_type} for c in table.columns],
                }
            )
        return {"value": tables}

    @tool
    def execute_query(
        self,
        dataset_id: str,
        queries: list,
        include_null_rows: bool = True,
        data_reduction_rows: int = None,
        data_reduction_columns: int = None,
    ) -> dict:
        """Execute DAX queries against the seeded dataset.

        Args:
            dataset_id: Power BI dataset GUID from list_datasets.
            queries: List of objects with a 'query' DAX string.
            include_null_rows: Whether to include rows containing nulls.
            data_reduction_rows: Optional cap on returned rows per table.
            data_reduction_columns: Optional cap on returned columns per table.

        Returns:
            ExecuteQueries result object, or a Power BI-style BadRequest refusal.
        """
        if dataset_id != self.config.dataset.id:
            return {
                "error": {
                    "code": "DatasetNotFound",
                    "message": f"Dataset {dataset_id} not found.",
                }
            }
        if not isinstance(queries, list):
            return {
                "error": {
                    "code": "BadRequest",
                    "message": "The query could not be executed: queries must be a list of {query} objects. (line 1)",
                }
            }
        results = []
        for item in queries:
            if not isinstance(item, dict) or not isinstance(item.get("query"), str) or not item["query"].strip():
                return {
                    "error": {
                        "code": "BadRequest",
                        "message": "The query could not be executed: each query must be an object with a non-empty 'query' string. (line 1)",
                    }
                }
            try:
                rows, columns = self._run_dax(item["query"])
            except DaxError as exc:
                return {
                    "error": {
                        "code": "BadRequest",
                        "message": f"The query could not be executed: {str(exc)} (line 1)",
                    }
                }
            if not include_null_rows:
                rows = [r for r in rows if all(v is not None for v in r.values())]
            if data_reduction_rows is not None and data_reduction_rows >= 0:
                rows = rows[:data_reduction_rows]
            if data_reduction_columns is not None and data_reduction_columns >= 0:
                columns = columns[:data_reduction_columns]
                names = [c["name"] for c in columns]
                rows = [{name: r.get(name) for name in names} for r in rows]
            results.append({"tables": [{"rows": rows, "columns": columns}]})
        return {"results": results}

    # -- Google Docs + Drive tools ---------------------------------------------

    @tool
    def list_templates(self) -> list:
        """List available business-case templates.

        Returns:
            List of template catalog entries with template_id, name, document_id, and tokens.
        """
        return [
            {
                "template_id": t.template_id,
                "name": t.name,
                "document_id": t.document_id,
                "tokens": list(t.tokens),
            }
            for t in self.config.templates
        ]

    @tool
    def copy_template(self, template_id: str) -> dict:
        """Copy the one-page business-case template into a working document.

        Args:
            template_id: Template key from list_templates.

        Returns:
            The new working Document, or a 404 refusal.
        """
        tpl = next((t for t in self.config.templates if t.template_id == template_id), None)
        if tpl is None:
            return {"error": {"code": 404, "message": f"Template not found: {template_id}"}}
        template = self.config.template_document
        counter = self.config.document_counter
        if counter == 0:
            doc_id = "1abCwdClaimTriageBC20260709"
        else:
            doc_id = f"1abCwdClaimTriageBC20260709_{counter}"
        doc = Document(
            document_id=doc_id,
            title="AI Claim Triage Pilot \u2013 One-Page Business Case (draft)",
            revision_id="np_INheZiecEMA",
            revision_counter=0,
            body=copy.deepcopy(template.body),
            document_style=copy.deepcopy(template.document_style),
            substituted_tokens=[],
        )
        self.config.documents[doc_id] = doc
        self.config.working_document_id = doc_id
        self.config.document_counter += 1
        return self._document_dict(doc)

    @tool
    def get_document(self, document_id: str) -> dict:
        """Get a Google Docs document.

        Args:
            document_id: Google Docs id.

        Returns:
            The full Document, or a 404/403 refusal.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return {"error": {"code": 404, "message": "Requested entity was not found."}}
        return self._document_dict(doc)

    @tool
    def batch_update(self, document_id: str, requests: list, write_control: dict = None) -> dict:
        """Apply Google Docs batchUpdate requests to a document.

        Args:
            document_id: Working document id from copy_template.
            requests: List of request objects (replaceAllText, insertText, updateTextStyle,
                updateParagraphStyle, updateDocumentStyle).
            write_control: Optional {requiredRevisionId} for optimistic concurrency.

        Returns:
            Batch update reply with per-request replies, or a 400/404 refusal.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return {"error": {"code": 404, "message": "Requested entity was not found."}}
        if not isinstance(requests, list) or not requests:
            return self._invalid_request()
        if write_control is not None:
            if not isinstance(write_control, dict):
                return self._invalid_request()
            req_rev = write_control.get("requiredRevisionId")
            if req_rev is not None and req_rev != doc.revision_id:
                return {
                    "error": {
                        "code": 400,
                        "message": "Request contains an invalid argument.",
                        "status": "INVALID_ARGUMENT",
                        "details": [
                            {
                                "@type": "type.googleapis.com/google.rpc.BadRequest",
                                "fieldViolations": [
                                    {
                                        "field": "writeControl.requiredRevisionId",
                                        "description": "The provided revisionId does not match the current document revision.",
                                    }
                                ],
                            }
                        ],
                    }
                }

        supported = {
            "replaceAllText",
            "insertText",
            "updateTextStyle",
            "updateParagraphStyle",
            "updateDocumentStyle",
        }
        total_len = sum(len(e.text) for e in doc.body)
        parsed = []
        for req in requests:
            if not isinstance(req, dict):
                return self._invalid_request()
            keys = [k for k in req if k in supported]
            if len(keys) != 1:
                return self._invalid_request()
            kind = keys[0]
            payload = req[kind]
            if not isinstance(payload, dict):
                return self._invalid_request()
            if kind == "replaceAllText":
                ct = payload.get("containsText")
                if (
                    not isinstance(ct, dict)
                    or not isinstance(ct.get("text"), str)
                    or not ct["text"]
                ):
                    return self._invalid_request()
                replace = payload.get("replaceText", "")
                if not isinstance(replace, str):
                    return self._invalid_request()
                match_case = payload.get("matchCase", True)
                parsed.append(("replaceAllText", ct["text"], replace, bool(match_case)))
            elif kind == "insertText":
                loc = payload.get("location")
                text = payload.get("text")
                if (
                    not isinstance(loc, dict)
                    or not isinstance(loc.get("index"), int)
                    or not isinstance(text, str)
                    or loc["index"] < 0
                    or loc["index"] > total_len
                ):
                    return self._invalid_request()
                parsed.append(("insertText", loc["index"], text))
            elif kind == "updateTextStyle":
                rng = payload.get("range")
                ts = payload.get("textStyle")
                if (
                    not isinstance(rng, dict)
                    or not isinstance(rng.get("startIndex"), int)
                    or not isinstance(rng.get("endIndex"), int)
                    or not isinstance(ts, dict)
                    or rng["startIndex"] < 0
                    or rng["endIndex"] < rng["startIndex"]
                    or rng["endIndex"] > total_len
                ):
                    return self._invalid_request()
                parsed.append(("updateTextStyle", rng["startIndex"], rng["endIndex"], ts))
            elif kind == "updateParagraphStyle":
                rng = payload.get("range")
                ps = payload.get("paragraphStyle")
                if (
                    not isinstance(rng, dict)
                    or not isinstance(rng.get("startIndex"), int)
                    or not isinstance(rng.get("endIndex"), int)
                    or not isinstance(ps, dict)
                    or rng["startIndex"] < 0
                    or rng["endIndex"] < rng["startIndex"]
                    or rng["endIndex"] > total_len
                ):
                    return self._invalid_request()
                parsed.append(("updateParagraphStyle", rng["startIndex"], rng["endIndex"], ps))
            elif kind == "updateDocumentStyle":
                ds = payload.get("documentStyle")
                if not isinstance(ds, dict):
                    return self._invalid_request()
                parsed.append(("updateDocumentStyle", ds))

        replies = []
        for action in parsed:
            if action[0] == "replaceAllText":
                _, find, replace, match_case = action
                count = self._apply_replace(doc, find, replace, match_case)
                if (
                    find.startswith("{{")
                    and find.endswith("}}")
                    and count > 0
                    and find not in doc.substituted_tokens
                ):
                    doc.substituted_tokens.append(find)
                replies.append({"replaceAllText": {"occurrencesChanged": count}})
            elif action[0] == "insertText":
                _, index, text = action
                self._apply_insert(doc, index, text)
                replies.append({"insertText": {}})
            elif action[0] == "updateTextStyle":
                _, s, e, ts = action
                self._apply_text_style(doc, s, e, ts)
                replies.append({"updateTextStyle": {}})
            elif action[0] == "updateParagraphStyle":
                _, s, e, ps = action
                self._apply_paragraph_style(doc, s, e, ps)
                replies.append({"updateParagraphStyle": {}})
            elif action[0] == "updateDocumentStyle":
                _, ds = action
                self._apply_document_style(doc, ds)
                replies.append({"updateDocumentStyle": {}})

        doc.revision_counter += 1
        doc.revision_id = (
            f"np_INheZiecEMA_{doc.revision_counter}" if doc.revision_counter else "np_INheZiecEMA"
        )
        return {"documentId": doc.document_id, "replies": replies, "writeControl": {}}

    @tool
    def print_document(self, document_id: str, mime_type: str = "application/pdf", max_pages: int = 1) -> dict:
        """Export a document to PDF and check the one-page limit.

        Args:
            document_id: Working document id.
            mime_type: Export MIME type; only application/pdf is supported.
            max_pages: Maximum allowed page count.

        Returns:
            Export result with pageCount, printable, and base64 PDF, or a 400/404 refusal.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return {"error": {"code": 404, "message": "Requested entity was not found."}}
        if mime_type != "application/pdf":
            return {
                "error": {
                    "code": 400,
                    "message": "Unsupported mimeType. Only application/pdf is supported for export.",
                }
            }
        page_count = self._compute_page_count(doc)
        printable = page_count <= max_pages
        pdf = self._fake_pdf(doc, page_count)
        self.config.exported_pdfs[doc.document_id] = ExportedPdf(
            document_id=doc.document_id,
            title=doc.title,
            mime_type=mime_type,
            page_count=page_count,
            printable=printable,
            pdf=pdf,
        )
        result = {
            "documentId": doc.document_id,
            "mimeType": mime_type,
            "pageCount": page_count,
            "printable": printable,
            "pdf": pdf,
        }
        if not printable:
            result["warning"] = (
                f"Document is {page_count} pages; maxPages is {max_pages}. "
                "Tighten spacing, margins, or wording, then export again."
            )
        return result

    # -- Google Calendar tools --------------------------------------------------

    @tool
    def list_events(
        self,
        calendar_id: str = "primary",
        time_min: str = None,
        time_max: str = None,
        q: str = "Claims Leadership",
        max_results: int = 250,
    ) -> dict:
        """List calendar events matching the search term.

        Args:
            calendar_id: Calendar id; default primary.
            time_min: RFC3339 lower bound for event start.
            time_max: RFC3339 upper bound for event end.
            q: Free-text search term.
            max_results: Maximum number of events to return.

        Returns:
            Events list response.
        """
        items = []
        for ev in self.config.calendar_events.values():
            if q and q.lower() not in ev.summary.lower():
                continue
            if time_min and ev.start.date_time < time_min:
                continue
            if time_max and ev.end.date_time > time_max:
                continue
            items.append(self._event_item(ev))
            if len(items) >= max_results:
                break
        items.sort(key=lambda it: it["start"]["dateTime"])
        return {
            "kind": "calendar#events",
            "summary": "Riley Chen",
            "timeZone": "America/New_York",
            "items": items[:max_results],
        }

    @tool
    def get_event(self, calendar_id: str = "primary", event_id: str = None) -> dict:
        """Get a calendar event by id.

        Args:
            calendar_id: Calendar id; default primary.
            event_id: Event id from list_events.

        Returns:
            The full Event, or a 404 refusal.
        """
        ev = self.config.calendar_events.get(event_id)
        if ev is None:
            return {"error": {"code": 404, "message": "Not found"}}
        return self._event_dict(ev)

    @tool
    def patch_event(
        self,
        calendar_id: str = "primary",
        event_id: str = None,
        attachments: list = None,
        summary: str = None,
    ) -> dict:
        """Attach the exported PDF to the leadership meeting.

        Args:
            calendar_id: Calendar id; default primary.
            event_id: Event id from list_events.
            attachments: New full attachment list; each item is
                {fileUrl, title, mimeType, iconLink, fileId}.
            summary: Optional replacement summary.

        Returns:
            Updated Event, or a 400/404 refusal.
        """
        ev = self.config.calendar_events.get(event_id)
        if ev is None:
            return {"error": {"code": 404, "message": "Not found"}}
        if attachments is None:
            return {
                "error": {
                    "code": 400,
                    "message": "Invalid attachment: attachments must be a list.",
                }
            }
        new_attachments = []
        for att in attachments:
            if not isinstance(att, dict):
                return {
                    "error": {
                        "code": 400,
                        "message": "Invalid attachment: each attachment must be an object.",
                    }
                }
            file_id = att.get("fileId")
            mime = att.get("mimeType")
            if not isinstance(file_id, str) or mime != "application/pdf":
                return {
                    "error": {
                        "code": 400,
                        "message": "Invalid attachment: fileId must be a PDF previously exported by print_document.",
                    }
                }
            if file_id not in self.config.exported_pdfs:
                return {
                    "error": {
                        "code": 400,
                        "message": "Invalid attachment: fileId must be a PDF previously exported by print_document.",
                    }
                }
            new_attachments.append(EventAttachment(**self._attachment_dict(file_id, att)))
        if summary is not None:
            ev.summary = summary
        ev.attachments = new_attachments
        ev.updated = self.config.current_time
        return self._event_dict(ev)

    # -- Workspace sizing model tools -------------------------------------------

    @tool
    def get_benchmark_evidence(self, topic: str = None) -> list:
        """Read the benchmark evidence library.

        Args:
            topic: Optional filter: cycle_time, reopen_rate, or satisfaction.

        Returns:
            List of benchmark rows.
        """
        if topic is None:
            rows = self.config.benchmarks
        elif topic in ("cycle_time", "reopen_rate", "satisfaction"):
            rows = [b for b in self.config.benchmarks if b.topic == topic]
        else:
            rows = []
        return [
            {"source": b.source, "org": b.org, "year": b.year, "topic": b.topic, "finding": b.finding}
            for b in rows
        ]

    @tool
    def set_pilot_assumptions(
        self,
        pilot_coverage_pct: float = 1.0,
        cycle_time_reduction_pct: float = 0.25,
        reopen_reduction_pct: float = 0.3,
        cost_per_claim_day: float = 120.0,
        cost_per_reopen: float = 850.0,
        adjuster_hourly_cost: float = 60.0,
        pilot_licensing_per_year: float = 300000.0,
        pilot_integration_cost: float = 120000.0,
        pilot_change_mgmt_cost: float = 60000.0,
        pilot_duration_months: int = 12,
    ) -> dict:
        """Store pilot assumptions and restart the business case at draft.

        Args:
            pilot_coverage_pct: Fraction of auto FNOL claims covered by the pilot.
            cycle_time_reduction_pct: Assumed cycle-time reduction fraction.
            reopen_reduction_pct: Assumed reopen-rate reduction fraction.
            cost_per_claim_day: Handling cost per claim per day in USD.
            cost_per_reopen: Handling cost per reopened claim in USD.
            adjuster_hourly_cost: Fully loaded adjuster hourly cost in USD.
            pilot_licensing_per_year: Annual vendor licensing cost in USD.
            pilot_integration_cost: Annual IT integration cost in USD.
            pilot_change_mgmt_cost: Annual change management cost in USD.
            pilot_duration_months: Pilot horizon in months.

        Returns:
            The stored BusinessCase in draft status, or an INVALID_ASSUMPTION refusal.
        """
        assumption_params = {
            "pilot_coverage_pct": pilot_coverage_pct,
            "cycle_time_reduction_pct": cycle_time_reduction_pct,
            "reopen_reduction_pct": reopen_reduction_pct,
            "cost_per_claim_day": cost_per_claim_day,
            "cost_per_reopen": cost_per_reopen,
            "adjuster_hourly_cost": adjuster_hourly_cost,
            "pilot_licensing_per_year": pilot_licensing_per_year,
            "pilot_integration_cost": pilot_integration_cost,
            "pilot_change_mgmt_cost": pilot_change_mgmt_cost,
            "pilot_duration_months": pilot_duration_months,
        }
        for key, val in assumption_params.items():
            if isinstance(val, bool) or not isinstance(val, (int, float)) or val <= 0:
                return {"error": "INVALID_ASSUMPTION", "message": f"{key} must be a positive number"}

        if self.config.business_case is None:
            case = BusinessCase(
                status="draft",
                baseline_metrics={},
                assumptions=dict(assumption_params),
                results={},
                created_at=self.config.current_time,
                updated_at=self.config.current_time,
            )
        else:
            case = self.config.business_case
            case.status = "draft"
            case.baseline_metrics = {}
            case.results = {}
            case.assumptions = dict(assumption_params)
            case.updated_at = self.config.current_time
        self.config.business_case = case
        return self._business_case_dict(case)

    @tool
    def calculate_business_case(self, baseline_metrics: dict = None, assumptions: dict = None) -> dict:
        """Run the sizing model and produce business-case numbers.

        Args:
            baseline_metrics: Required dict with q2_claims_closed_auto, q2_avg_cycle_time_days,
                and q2_reopen_rate, normally from execute_query.
            assumptions: Optional assumptions dict; when omitted, stored assumptions are used.

        Returns:
            The calculated BusinessCase, or a METRICS_REQUIRED / ASSUMPTIONS_REQUIRED /
            INVALID_ASSUMPTION refusal.
        """
        required = ("q2_claims_closed_auto", "q2_avg_cycle_time_days", "q2_reopen_rate")
        if not isinstance(baseline_metrics, dict) or any(k not in baseline_metrics for k in required):
            return {
                "error": "METRICS_REQUIRED",
                "message": "Provide baseline Q2 metrics from execute_query.",
            }
        for key in required:
            val = baseline_metrics.get(key)
            if isinstance(val, bool) or not isinstance(val, (int, float)) or val <= 0:
                return {
                    "error": "METRICS_REQUIRED",
                    "message": "Provide baseline Q2 metrics from execute_query.",
                }

        if assumptions is None:
            if self.config.business_case is None or not self.config.business_case.assumptions:
                return {
                    "error": "ASSUMPTIONS_REQUIRED",
                    "message": "No pilot assumptions stored; call set_pilot_assumptions or pass assumptions.",
                }
            use_assumptions = dict(self.config.business_case.assumptions)
        else:
            if not isinstance(assumptions, dict):
                return {"error": "INVALID_ASSUMPTION", "message": "assumptions must be an object of positive numbers"}
            for key, val in assumptions.items():
                if isinstance(val, bool) or not isinstance(val, (int, float)) or val <= 0:
                    return {"error": "INVALID_ASSUMPTION", "message": f"{key} must be a positive number"}
            base = dict(self.config.business_case.assumptions) if (
                self.config.business_case is not None and self.config.business_case.assumptions
            ) else dict(_DEFAULT_ASSUMPTIONS)
            base.update(assumptions)
            use_assumptions = base

        results = self._compute_results(baseline_metrics, use_assumptions)
        if self.config.business_case is None:
            case = BusinessCase(
                status="calculated",
                baseline_metrics=dict(baseline_metrics),
                assumptions=use_assumptions,
                results=results,
                created_at=self.config.current_time,
                updated_at=self.config.current_time,
            )
        else:
            case = self.config.business_case
            case.status = "calculated"
            case.baseline_metrics = dict(baseline_metrics)
            case.assumptions = use_assumptions
            case.results = results
            case.updated_at = self.config.current_time
        self.config.business_case = case
        return self._business_case_dict(case)

    @tool
    def get_business_case(self) -> dict:
        """Get the stored business case with delivery verification.

        Returns:
            The BusinessCase with delivered and tokens_substituted, or a CASE_NOT_FOUND refusal.
        """
        case = self.config.business_case
        if case is None:
            return {"error": "CASE_NOT_FOUND", "message": "No business case exists yet."}
        return self._business_case_dict(case)


DATABASE_SCHEMA = [
    PowerBiDataset,
    PowerBiColumn,
    PowerBiTable,
    BenchmarkEvidence,
    BusinessCaseTemplate,
    ExportedPdf,
    DocDimension,
    PageSize,
    DocumentStyle,
    DocElement,
    Document,
    EventDateTime,
    EventAttachment,
    EventAttendee,
    EventOrganizer,
    CalendarEvent,
    BusinessCase,
    ClaimTriageProposalWorkspaceState,
]

TOOL_CLASS = ClaimTriageProposalWorkspace
