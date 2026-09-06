"""
HowellPilotProposalWorkspace — county-workstation document and presentation environment.

Reproduces Google Docs v1 (memo), Google Slides v1 (10-slide deck), and Drive PDF
export, bound by a thin Proposal tracker with a draft -> review -> approved ->
submitted lifecycle and seeded reference data for the three site gaps, cost,
funding, and success metrics.
"""

import base64
import hashlib
import math
import re
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, TypeAdapter

from src.utils.decorator import tool

# =============================================================================
# Shared geometry / style models
# =============================================================================


class Dimension(BaseModel):
    """A magnitude with a unit (PT or EMU)."""
    magnitude: float = Field(default=0.0, description="Magnitude of the dimension.")
    unit: str = Field(default="PT", description="Unit of the dimension (PT or EMU).")


class Size(BaseModel):
    """Width and height as Dimensions."""
    width: Dimension = Field(default_factory=lambda: Dimension(magnitude=0.0, unit="EMU"), description="Width.")
    height: Dimension = Field(default_factory=lambda: Dimension(magnitude=0.0, unit="EMU"), description="Height.")


class RgbColor(BaseModel):
    """An RGB color."""
    red: float = Field(default=0.0, ge=0.0, le=1.0, description="Red component.")
    green: float = Field(default=0.0, ge=0.0, le=1.0, description="Green component.")
    blue: float = Field(default=0.0, ge=0.0, le=1.0, description="Blue component.")


class Color(BaseModel):
    """A color value."""
    rgbColor: Optional[RgbColor] = Field(default=None, description="RGB color.")


class WeightedFontFamily(BaseModel):
    """Font family with a weight."""
    fontFamily: str = Field(default="", description="Font family name.")
    weight: int = Field(default=400, description="Font weight.")


class AffineTransform(BaseModel):
    """An affine transform for page elements (EMU units)."""
    scaleX: float = Field(default=1.0, description="X scale.")
    scaleY: float = Field(default=1.0, description="Y scale.")
    shearX: float = Field(default=0.0, description="X shear.")
    shearY: float = Field(default=0.0, description="Y shear.")
    translateX: float = Field(default=0.0, description="X translation.")
    translateY: float = Field(default=0.0, description="Y translation.")
    unit: str = Field(default="EMU", description="Unit of the transform.")


# =============================================================================
# Google Docs v1 models
# =============================================================================


class TextStyle(BaseModel):
    """Text style for a Docs text run."""
    bold: Optional[bool] = Field(default=None, description="Bold flag.")
    italic: Optional[bool] = Field(default=None, description="Italic flag.")
    underline: Optional[bool] = Field(default=None, description="Underline flag.")
    fontSize: Optional[Dimension] = Field(default=None, description="Font size.")
    foregroundColor: Optional[Color] = Field(default=None, description="Foreground color.")
    weightedFontFamily: Optional[WeightedFontFamily] = Field(default=None, description="Font family and weight.")
    baselineOffset: Optional[str] = Field(default=None, description="Baseline offset type.")


class ParagraphStyle(BaseModel):
    """Paragraph style for a Docs paragraph."""
    namedStyleType: str = Field(default="NORMAL_TEXT", description="Named style type.")
    alignment: Optional[str] = Field(default=None, description="Text alignment.")
    lineSpacing: Optional[float] = Field(default=None, description="Line spacing.")
    spaceAbove: Optional[Dimension] = Field(default=None, description="Space above.")
    spaceBelow: Optional[Dimension] = Field(default=None, description="Space below.")
    indentFirstLine: Optional[Dimension] = Field(default=None, description="First-line indent.")
    indentStart: Optional[Dimension] = Field(default=None, description="Start indent.")
    indentEnd: Optional[Dimension] = Field(default=None, description="End indent.")
    keepWithNext: Optional[bool] = Field(default=None, description="Keep with next.")
    avoidWidowAndOrphan: Optional[bool] = Field(default=None, description="Avoid widow/orphan.")
    pageBreakBefore: Optional[bool] = Field(default=None, description="Page break before paragraph.")
    headingId: Optional[str] = Field(default=None, description="Heading id.")


class TextRun(BaseModel):
    """A Docs text run (content + style)."""
    content: str = Field(default="", description="Run text.")
    textStyle: Optional[TextStyle] = Field(default=None, description="Run text style.")


class ParagraphElement(BaseModel):
    """A structural element inside a Docs paragraph (a text run)."""
    startIndex: Optional[int] = Field(default=None, description="Start offset.")
    endIndex: Optional[int] = Field(default=None, description="End offset.")
    textRun: Optional[TextRun] = Field(default=None, description="Text run.")


class Bullet(BaseModel):
    """Bullet metadata attached to a paragraph."""
    listId: Optional[str] = Field(default=None, description="List id.")
    nestingLevel: Optional[int] = Field(default=None, description="Nesting level.")
    glyph: Optional[str] = Field(default=None, description="Glyph.")


class Paragraph(BaseModel):
    """A Docs paragraph."""
    elements: List[ParagraphElement] = Field(default_factory=list, description="Paragraph elements.")
    paragraphStyle: Optional[ParagraphStyle] = Field(default=None, description="Paragraph style.")
    bullet: Optional[Bullet] = Field(default=None, description="Bullet.")


class SectionStyle(BaseModel):
    """Section style for a section break."""
    sectionType: str = Field(default="CONTINUOUS", description="Section type.")
    columnSeparatorStyle: Optional[str] = Field(default=None, description="Column separator style.")
    contentDirection: Optional[str] = Field(default=None, description="Content direction.")


class SectionBreak(BaseModel):
    """A Docs section break."""
    sectionStyle: Optional[SectionStyle] = Field(default=None, description="Section style.")


class StructuralElement(BaseModel):
    """A top-level body element: a Paragraph or a SectionBreak."""
    startIndex: Optional[int] = Field(default=None, description="Start offset.")
    endIndex: Optional[int] = Field(default=None, description="End offset.")
    paragraph: Optional[Paragraph] = Field(default=None, description="Paragraph element.")
    sectionBreak: Optional[SectionBreak] = Field(default=None, description="Section break.")


class Body(BaseModel):
    """The body of a Docs document."""
    content: List[StructuralElement] = Field(default_factory=list, description="Body structural elements.")


class DocumentStyle(BaseModel):
    """Page geometry of a Docs document."""
    pageSize: Size = Field(
        default_factory=lambda: Size(
            width=Dimension(magnitude=612.0, unit="PT"),
            height=Dimension(magnitude=792.0, unit="PT"),
        ),
        description="Page size.",
    )
    marginTop: Dimension = Field(default_factory=lambda: Dimension(magnitude=72.0, unit="PT"), description="Top margin.")
    marginBottom: Dimension = Field(default_factory=lambda: Dimension(magnitude=72.0, unit="PT"), description="Bottom margin.")
    marginLeft: Dimension = Field(default_factory=lambda: Dimension(magnitude=72.0, unit="PT"), description="Left margin.")
    marginRight: Dimension = Field(default_factory=lambda: Dimension(magnitude=72.0, unit="PT"), description="Right margin.")
    pageNumberStart: int = Field(default=1, ge=1, description="Page number start.")
    marginHeader: Optional[Dimension] = Field(default=None, description="Header margin.")
    marginFooter: Optional[Dimension] = Field(default=None, description="Footer margin.")


class NamedStyle(BaseModel):
    """One named style default."""
    namedStyleType: str = Field(default="NORMAL_TEXT", description="Named style type.")
    textStyle: Optional[TextStyle] = Field(default=None, description="Text style.")
    paragraphStyle: Optional[ParagraphStyle] = Field(default=None, description="Paragraph style.")


class NamedStyles(BaseModel):
    """Named style defaults for a Docs document."""
    styles: List[NamedStyle] = Field(default_factory=list, description="Named styles.")


class NestingLevel(BaseModel):
    """A bullet nesting level definition."""
    bulletAlignment: Optional[str] = Field(default=None, description="Bullet alignment.")
    glyphFormat: Optional[str] = Field(default=None, description="Glyph format.")
    indentFirstLine: Optional[Dimension] = Field(default=None, description="First-line indent.")
    indentStart: Optional[Dimension] = Field(default=None, description="Start indent.")


class ListProperties(BaseModel):
    """Bullet list properties."""
    nestingLevels: List[NestingLevel] = Field(default_factory=list, description="Nesting levels.")


class ListResource(BaseModel):
    """A bullet list resource."""
    listProperties: Optional[ListProperties] = Field(default=None, description="List properties.")


class Document(BaseModel):
    """A full Google Docs REST resource."""
    documentId: str = Field(default="", description="Document id.")
    title: str = Field(default="", description="Document title.")
    revisionId: str = Field(default="", description="Revision id.")
    body: Body = Field(default_factory=Body, description="Document body.")
    documentStyle: DocumentStyle = Field(default_factory=DocumentStyle, description="Document style.")
    namedStyles: NamedStyles = Field(default_factory=NamedStyles, description="Named styles.")
    lists: Dict[str, ListResource] = Field(default_factory=dict, description="Bullet lists.")


# =============================================================================
# Google Slides v1 models
# =============================================================================


class Link(BaseModel):
    """A hyperlink."""
    url: str = Field(default="", description="Link URL.")


class SlidesTextStyle(BaseModel):
    """Text style for a Slides text run (adds link to the Docs style)."""
    bold: Optional[bool] = Field(default=None, description="Bold flag.")
    italic: Optional[bool] = Field(default=None, description="Italic flag.")
    underline: Optional[bool] = Field(default=None, description="Underline flag.")
    fontSize: Optional[Dimension] = Field(default=None, description="Font size.")
    foregroundColor: Optional[Color] = Field(default=None, description="Foreground color.")
    link: Optional[Link] = Field(default=None, description="Link.")
    weightedFontFamily: Optional[WeightedFontFamily] = Field(default=None, description="Font family and weight.")
    baselineOffset: Optional[str] = Field(default=None, description="Baseline offset.")


class SlidesParagraphStyle(BaseModel):
    """Paragraph style for a Slides text container."""
    alignment: Optional[str] = Field(default=None, description="Alignment.")
    lineSpacing: Optional[float] = Field(default=None, description="Line spacing.")
    namedStyleType: Optional[str] = Field(default=None, description="Named style type.")
    spaceAbove: Optional[Dimension] = Field(default=None, description="Space above.")
    spaceBelow: Optional[Dimension] = Field(default=None, description="Space below.")
    indentFirstLine: Optional[Dimension] = Field(default=None, description="First-line indent.")
    indentStart: Optional[Dimension] = Field(default=None, description="Start indent.")
    indentEnd: Optional[Dimension] = Field(default=None, description="End indent.")
    direction: Optional[str] = Field(default=None, description="Text direction.")


class SlidesTextRun(BaseModel):
    """A Slides text run."""
    content: str = Field(default="", description="Run text.")
    style: Optional[SlidesTextStyle] = Field(default=None, description="Run style.")


class ParagraphMarker(BaseModel):
    """A Slides paragraph marker."""
    style: Optional[SlidesParagraphStyle] = Field(default=None, description="Paragraph style.")
    bullet: Optional[Bullet] = Field(default=None, description="Bullet.")


class TextElement(BaseModel):
    """A Slides text element (text run or paragraph marker)."""
    startIndex: Optional[int] = Field(default=None, description="Start offset.")
    endIndex: Optional[int] = Field(default=None, description="End offset.")
    textRun: Optional[SlidesTextRun] = Field(default=None, description="Text run.")
    paragraphMarker: Optional[ParagraphMarker] = Field(default=None, description="Paragraph marker.")


class TextContent(BaseModel):
    """Text content inside a shape or table cell."""
    textElements: List[TextElement] = Field(default_factory=list, description="Text elements.")


class Placeholder(BaseModel):
    """Placeholder metadata on a shape."""
    type: str = Field(default="", description="Placeholder type.")
    index: Optional[int] = Field(default=None, description="Placeholder index.")
    parentObjectId: Optional[str] = Field(default=None, description="Parent layout id.")


class SolidFill(BaseModel):
    """A solid fill."""
    color: Optional[Color] = Field(default=None, description="Fill color.")
    alpha: Optional[float] = Field(default=None, description="Alpha.")


class ShapeBackgroundFill(BaseModel):
    """Shape background fill."""
    solidFill: Optional[SolidFill] = Field(default=None, description="Solid fill.")


class OutlineFill(BaseModel):
    """Outline fill."""
    solidFill: Optional[SolidFill] = Field(default=None, description="Solid fill.")


class Outline(BaseModel):
    """Shape outline."""
    outlineFill: Optional[OutlineFill] = Field(default=None, description="Outline fill.")
    weight: Optional[Dimension] = Field(default=None, description="Outline weight.")
    dashStyle: Optional[str] = Field(default=None, description="Dash style.")


class Shadow(BaseModel):
    """Shape shadow."""
    type: Optional[str] = Field(default=None, description="Shadow type.")


class ShapeProperties(BaseModel):
    """Properties of a shape."""
    shapeBackgroundFill: Optional[ShapeBackgroundFill] = Field(default=None, description="Background fill.")
    outline: Optional[Outline] = Field(default=None, description="Outline.")
    shadow: Optional[Shadow] = Field(default=None, description="Shadow.")
    link: Optional[Link] = Field(default=None, description="Link.")


class Shape(BaseModel):
    """A shape page element detail."""
    shapeType: str = Field(default="", description="Shape type.")
    shapeProperties: Optional[ShapeProperties] = Field(default=None, description="Shape properties.")
    placeholder: Optional[Placeholder] = Field(default=None, description="Placeholder metadata.")
    text: Optional[TextContent] = Field(default=None, description="Shape text.")


class TableCellLocation(BaseModel):
    """Location of a table cell."""
    rowIndex: int = Field(default=0, ge=0, description="Row index.")
    columnIndex: int = Field(default=0, ge=0, description="Column index.")


class Padding(BaseModel):
    """Cell padding."""
    top: Optional[Dimension] = Field(default=None, description="Top padding.")
    bottom: Optional[Dimension] = Field(default=None, description="Bottom padding.")
    left: Optional[Dimension] = Field(default=None, description="Left padding.")
    right: Optional[Dimension] = Field(default=None, description="Right padding.")


class TableCellProperties(BaseModel):
    """Properties of a table cell."""
    verticalAlignment: Optional[str] = Field(default=None, description="Vertical alignment.")
    padding: Optional[Padding] = Field(default=None, description="Cell padding.")
    backgroundColorFill: Optional[ShapeBackgroundFill] = Field(default=None, description="Background fill.")
    rowSpan: Optional[int] = Field(default=None, description="Row span for merged cells.")
    columnSpan: Optional[int] = Field(default=None, description="Column span for merged cells.")


class TableCell(BaseModel):
    """A table cell."""
    location: Optional[TableCellLocation] = Field(default=None, description="Cell location.")
    text: Optional[TextContent] = Field(default=None, description="Cell text.")
    tableCellProperties: Optional[TableCellProperties] = Field(default=None, description="Cell properties.")


class TableRow(BaseModel):
    """A row of a table."""
    rowHeight: Optional[Dimension] = Field(default=None, description="Row height.")
    tableCells: List[TableCell] = Field(default_factory=list, description="Cells in the row.")


class TableColumnProperties(BaseModel):
    """Column properties of a table."""
    width: Optional[Dimension] = Field(default=None, description="Column width.")


class Table(BaseModel):
    """A table page element detail."""
    rows: int = Field(default=0, ge=0, description="Number of rows.")
    columns: int = Field(default=0, ge=0, description="Number of columns.")
    tableRows: List[TableRow] = Field(default_factory=list, description="Table rows.")
    tableColumnProperties: List[TableColumnProperties] = Field(default_factory=list, description="Column properties.")


class ArrowStyle(BaseModel):
    """Arrow style for a line."""
    type: Optional[str] = Field(default=None, description="Arrow type.")


class LineFill(BaseModel):
    """Line fill."""
    solidFill: Optional[SolidFill] = Field(default=None, description="Solid fill.")


class LineProperties(BaseModel):
    """Properties of a line."""
    weight: Optional[Dimension] = Field(default=None, description="Line weight.")
    dashStyle: Optional[str] = Field(default=None, description="Dash style.")
    startArrow: Optional[ArrowStyle] = Field(default=None, description="Start arrow.")
    endArrow: Optional[ArrowStyle] = Field(default=None, description="End arrow.")
    lineFill: Optional[LineFill] = Field(default=None, description="Line fill.")
    link: Optional[Link] = Field(default=None, description="Link.")


class Line(BaseModel):
    """A line page element detail."""
    lineProperties: Optional[LineProperties] = Field(default=None, description="Line properties.")
    lineType: Optional[str] = Field(default=None, description="Line type.")
    category: Optional[str] = Field(default=None, description="Line category.")


class Group(BaseModel):
    """A group page element detail."""
    children: List["PageElement"] = Field(default_factory=list, description="Child page elements.")
    childrenObjectIds: List[str] = Field(default_factory=list, description="Child object ids.")


class PageElement(BaseModel):
    """The atomic editable object on a slide."""
    objectId: str = Field(default="", description="Element object id.")
    size: Optional[Size] = Field(default=None, description="Element size.")
    transform: Optional[AffineTransform] = Field(default=None, description="Element transform.")
    title: Optional[str] = Field(default=None, description="Alt-text title.")
    description: Optional[str] = Field(default=None, description="Alt-text description.")
    shape: Optional[Shape] = Field(default=None, description="Shape details.")
    table: Optional[Table] = Field(default=None, description="Table details.")
    line: Optional[Line] = Field(default=None, description="Line details.")
    groupedObjects: Optional[Group] = Field(default=None, description="Group details.")


class PageProperties(BaseModel):
    """Properties of a page."""
    pageBackgroundFill: Optional[ShapeBackgroundFill] = Field(default=None, description="Page background.")


class SlideProperties(BaseModel):
    """Properties of a slide page."""
    layoutObjectId: Optional[str] = Field(default=None, description="Layout object id.")
    masterObjectId: Optional[str] = Field(default=None, description="Master object id.")


class LayoutProperties(BaseModel):
    """Properties of a layout page."""
    name: str = Field(default="", description="Layout name.")
    displayName: str = Field(default="", description="Display name.")
    masterObjectId: str = Field(default="", description="Master object id.")


class Page(BaseModel):
    """A page: SLIDE, LAYOUT, or MASTER."""
    objectId: str = Field(default="", description="Page object id.")
    pageType: str = Field(default="SLIDE", description="Page type.")
    pageElements: List[PageElement] = Field(default_factory=list, description="Page elements.")
    pageProperties: Optional[PageProperties] = Field(default=None, description="Page properties.")
    slideProperties: Optional[SlideProperties] = Field(default=None, description="Slide properties.")
    layoutProperties: Optional[LayoutProperties] = Field(default=None, description="Layout properties.")
    revisionId: str = Field(default="", description="Page revision id.")


class NotesProperties(BaseModel):
    """Speaker notes metadata."""
    speakerNotesPlaceholderId: str = Field(default="", description="Speaker notes placeholder id.")


class Presentation(BaseModel):
    """A full Google Slides REST resource."""
    presentationId: str = Field(default="", description="Presentation id.")
    mimeType: str = Field(default="application/vnd.google-apps.presentation", description="Mime type.")
    title: str = Field(default="", description="Presentation title.")
    pageSize: Size = Field(
        default_factory=lambda: Size(
            width=Dimension(magnitude=12192000.0, unit="EMU"),
            height=Dimension(magnitude=6858000.0, unit="EMU"),
        ),
        description="Page size.",
    )
    revisionId: str = Field(default="", description="Revision id.")
    slides: List[Page] = Field(default_factory=list, description="Slides.")
    layouts: List[Page] = Field(default_factory=list, description="Layouts.")
    masters: List[Page] = Field(default_factory=list, description="Masters.")
    notesProperties: Optional[NotesProperties] = Field(default=None, description="Notes properties.")


# =============================================================================
# Proposal tracker models
# =============================================================================


class Readiness(BaseModel):
    """Derived readiness of a Proposal from its live linked artifacts."""
    memo_page_count: int = Field(default=0, ge=0, description="Memo PDF page count.")
    memo_exported: bool = Field(default=False, description="Memo exported and printable.")
    deck_slide_count: int = Field(default=0, ge=0, description="Deck slide count.")
    deck_exported: bool = Field(default=False, description="Deck exported and printable.")
    gaps_covered: bool = Field(default=False, description="All three site gaps covered.")
    compliance_story_covered: bool = Field(default=False, description="Supplement-not-replace story covered.")
    cost_covered: bool = Field(default=False, description="Cost total covered.")
    funding_covered: bool = Field(default=False, description="Funding sources covered.")
    metrics_covered: bool = Field(default=False, description="Success metrics covered.")


class Proposal(BaseModel):
    """App-layer record linking a memo and deck through the lifecycle."""
    id: str = Field(default="", description="Proposal id.")
    title: str = Field(default="", description="Proposal title.")
    status: str = Field(default="draft", description="Lifecycle status.")
    memo_document_id: Optional[str] = Field(default=None, description="Linked memo document id.")
    presentation_id: Optional[str] = Field(default=None, description="Linked presentation id.")
    readiness: Readiness = Field(default_factory=Readiness, description="Computed readiness.")
    created_at: str = Field(default="", description="Creation timestamp.")
    updated_at: str = Field(default="", description="Last update timestamp.")


# =============================================================================
# Main state model
# =============================================================================


class HowellPilotProposalWorkspaceState(BaseModel):
    """Top-level scenario model holding the full workspace state."""
    current_time: str = Field(default="2026-09-14T09:00:00Z", description="Environment clock (ISO-8601 UTC).")
    next_document_seq: int = Field(default=1, ge=1, description="Document id sequence.")
    next_presentation_seq: int = Field(default=1, ge=1, description="Presentation id sequence.")
    next_proposal_seq: int = Field(default=1, ge=1, description="Proposal id sequence.")
    next_slide_seq: int = Field(default=2, ge=1, description="Slide object id sequence.")
    next_object_seq: int = Field(default=1, ge=1, description="Page element object id sequence.")
    next_revision_seq: int = Field(default=1, ge=1, description="Revision id sequence.")
    next_list_seq: int = Field(default=1, ge=1, description="Bullet list id sequence.")
    documents: Dict[str, Document] = Field(default_factory=dict, description="Documents by id.")
    presentations: Dict[str, Presentation] = Field(default_factory=dict, description="Presentations by id.")
    proposals: Dict[str, Proposal] = Field(default_factory=dict, description="Proposals by id.")


Group.model_rebuild()
PageElement.model_rebuild()

DATABASE_SCHEMA = [
    Dimension, Size, RgbColor, Color, WeightedFontFamily, AffineTransform,
    TextStyle, ParagraphStyle, TextRun, ParagraphElement, Bullet, Paragraph,
    SectionStyle, SectionBreak, StructuralElement, Body, DocumentStyle,
    NamedStyle, NamedStyles, NestingLevel, ListProperties, ListResource, Document,
    Link, SlidesTextStyle, SlidesParagraphStyle, SlidesTextRun, ParagraphMarker,
    TextElement, TextContent, Placeholder, SolidFill, ShapeBackgroundFill,
    OutlineFill, Outline, Shadow, ShapeProperties, Shape, TableCellLocation,
    Padding, TableCellProperties, TableCell, TableRow, TableColumnProperties,
    Table, ArrowStyle, LineFill, LineProperties, Line, Group, PageElement,
    PageProperties, SlideProperties, LayoutProperties, Page, NotesProperties,
    Presentation, Readiness, Proposal, HowellPilotProposalWorkspaceState,
]

# =============================================================================
# Seeded reference data
# =============================================================================

_PILOT_GAPS = {
    "gaps": [
        {
            "id": "gap_false_alarms",
            "site": "Travis County Administration Building (700 Lavaca St)",
            "title": "10th-floor false alarms",
            "description": "14 unwanted alarms in trailing 12 months; HVAC dust at duct detectors; alarm verification not reducing nuisance.",
            "evidence": ["FACP history log 2025-09..2026-08", "2026-08-14 annual full-system test"],
            "code_refs": ["NFPA 72 (2022) 26.2.2*", "Travis Fire Code 907.6.5"],
        },
        {
            "id": "gap_slc2",
            "site": "Travis County Administration Building (700 Lavaca St)",
            "title": "SLC loop 2 continuity",
            "description": "11 trouble events and 38 device-hours offline over 12 months from an intermittent open on SLC2 (~90 devices).",
            "evidence": ["FACP trouble log; device_addresses SLC2-*"],
            "code_refs": ["NFPA 72 (2022) Ch 12"],
        },
        {
            "id": "gap_library",
            "site": "Elroy Community Library",
            "title": "Library single-zone coverage",
            "description": "Only Z1 (Reading Room/Stacks) is fully protected; Z2 partial; Z3 none.",
            "evidence": ["Detection zone report b_elroy: Z1 protected/7, Z2 partial/4, Z3 none/0"],
            "code_refs": ["NFPA 72 (2022) Ch 17", "IFC 907", "Travis Fire Code 907.6.5"],
        },
    ]
}

_PILOT_COST = {
    "total": 24167,
    "line_items": [
        {"line_item": "Wireless initiating device (mesh, battery-monitored)", "qty": 48, "unit_cost": 90, "amount": 4320, "category": "hardware", "basis": "FMD FY2027 estimate"},
        {"line_item": "Mesh gateway / access point", "qty": 3, "unit_cost": 450, "amount": 1350, "category": "hardware", "basis": "FMD FY2027 estimate"},
        {"line_item": "IP communication module (primary + cellular backup)", "qty": 2, "unit_cost": 1200, "amount": 2400, "category": "hardware", "basis": "FMD FY2027 estimate"},
        {"line_item": "Remote diagnostics & analytics SaaS license (12 mo)", "qty": 1, "unit_cost": 1800, "amount": 1800, "category": "software", "basis": "FMD FY2027 estimate"},
        {"line_item": "Dashboard & data integration (FMD IT)", "qty": 1, "unit_cost": 2500, "amount": 2500, "category": "services", "basis": "FMD FY2027 estimate"},
        {"line_item": "Installation & commissioning (service contract vendor)", "qty": 1, "unit_cost": 7500, "amount": 7500, "category": "services", "basis": "FMD FY2027 estimate"},
        {"line_item": "Staff training (FMD technicians)", "qty": 1, "unit_cost": 1200, "amount": 1200, "category": "services", "basis": "FMD FY2027 estimate"},
        {"line_item": "NFPA 72 record updates / as-built drawings", "qty": 1, "unit_cost": 900, "amount": 900, "category": "services", "basis": "FMD FY2027 estimate"},
        {"line_item": "Contingency (10%)", "qty": 1, "unit_cost": 2197, "amount": 2197, "category": "reserve", "basis": "FMD FY2027 estimate"},
        {"line_item": "Total", "qty": None, "unit_cost": None, "amount": 24167, "category": None, "basis": None},
    ],
}

_FUNDING = {
    "funding_sources": [
        {"source": "FMD Maintenance & Repairs operating budget (FY2027)", "amount": 12000, "status": "committed", "notes": "FMD allocation"},
        {"source": "County Technology & Innovation Fund", "amount": 6000, "status": "committed", "notes": "TNR/IT allocation"},
        {"source": "Vendor in-kind (SaaS pilot license)", "amount": 1000, "status": "in-kind", "notes": "vendor agreement"},
        {"source": "FEMA AFG grant request (Assistance to Firefighters Grant)", "amount": 5167, "status": "pending", "notes": "competitive application, Q4 2026"},
    ],
    "funded_total": 19000,
    "requested_total": 5167,
    "gap": 0,
}

_METRICS = {
    "metrics": [
        {"measure": "Unwanted alarm events, 700 Lavaca", "baseline": 14, "target": "≤ 7 (≥50% reduction)", "data_source": "FACP history log", "code_ref": "NFPA 72 §26.2.2*"},
        {"measure": "Remote alarm verification time (receipt → dispatch decision)", "baseline": "6.2 min avg", "target": "≤ 2.0 min", "data_source": "monitoring dashboard", "code_ref": "NFPA 72 §26.2.2* (90 s supervising-station verification)"},
        {"measure": "SLC2 trouble events / offline device-hours", "baseline": "11 events / 38 hrs", "target": "0 sustained", "data_source": "FACP trouble log", "code_ref": "NFPA 72 Ch 12"},
        {"measure": "Elroy Library zones protected", "baseline": "1 of 3", "target": "3 of 3", "data_source": "detection zone report", "code_ref": "NFPA 72 Ch 17; IFC §907"},
        {"measure": "Monitoring dashboard availability", "baseline": "n/a", "target": "≥ 99%", "data_source": "SaaS uptime", "code_ref": ""},
        {"measure": "Unplanned impairment / fire-watch hours", "baseline": "6 hrs", "target": "0", "data_source": "FMD fire-watch log", "code_ref": "NFPA 72 Ch 14; IFC §901.7"},
    ]
}

_MEMO_TEMPLATE = {
    "header": {
        "to": "C. Howell, Travis County Fire Marshal",
        "from": "A. Whitfield, Fire Alarm Systems Manager, FMD",
        "date": "September 14, 2026",
        "subject": "Pilot Proposal — Supplemental IoT Detection and Remote Diagnostics",
        "cc": "FMD Director, County CIO",
        "attachment": "10-slide deck",
    },
    "sections": [
        {"id": "1", "heading": "PURPOSE", "guidance": "One paragraph: request approval of a 6-month pilot.", "placeholders": ["[PURPOSE]"]},
        {"id": "2", "heading": "BACKGROUND — SITE GAPS", "guidance": "Three bullets: 10th-floor false alarms; SLC2 continuity; library single-zone coverage.", "placeholders": ["[GAP SUMMARY]"]},
        {"id": "3", "heading": "PROPOSED PILOT — SUPPLEMENT, NOT REPLACE", "guidance": "The IoT layer supplements (never replaces) code-required systems; monitoring stays with the approved supervising station per Travis Fire Code §907.6.5.", "placeholders": ["[COMPLIANCE STORY]"]},
        {"id": "4", "heading": "COST AND FUNDING", "guidance": "$24,167 total; $19,000 committed; $5,167 FEMA AFG request.", "placeholders": ["[COST]", "[FUNDING]"]},
        {"id": "5", "heading": "SUCCESS METRICS AND EVALUATION", "guidance": "Six baseline→target metrics; quarterly review.", "placeholders": ["[METRICS]"]},
        {"id": "6", "heading": "RECOMMENDED ACTION", "guidance": "Approve pilot; authorize FY2027 FMD funds; submit AFG application; report at 6 months.", "placeholders": ["[RECOMMENDED ACTION]"]},
    ],
}

# (predefinedLayout, displayName, [(placeholderType, index), ...])
_LAYOUT_DEFS = [
    ("BLANK", "Blank", []),
    ("CAPTION_ONLY", "Caption only", [("CAPTION", 0), ("BODY", 0)]),
    ("TITLE", "Title", [("TITLE", 0), ("SUBTITLE", 0)]),
    ("TITLE_AND_BODY", "Title and body", [("TITLE", 0), ("BODY", 0)]),
    ("TITLE_AND_TWO_COLUMNS", "Title and two columns", [("TITLE", 0), ("BODY", 0), ("BODY", 1)]),
    ("TITLE_ONLY", "Title only", [("TITLE", 0)]),
    ("SECTION_HEADER", "Section header", [("TITLE", 0), ("BODY", 0)]),
    ("TWO_COLUMNS", "Two columns", [("TITLE", 0), ("BODY", 0), ("BODY", 1)]),
    ("MAIN_POINT", "Main point", []),
    ("BIG_NUMBER", "Big number", []),
    ("QUOTE", "Quote", []),
]

_BULLET_GLYPHS = {
    "BULLET_DISC_CIRCLE_SQUARE": "•",
    "BULLET_DIAMONDX_ARROW3D_SQUARE": "◆",
    "BULLET_CHECKBOX": "☑",
    "BULLET_ARROW_DIAMOND_DISC": "➢",
    "BULLET_STAR_CIRCLE_SQUARE": "★",
    "BULLET_SPADE_HOLLOWCLUB_SQUARE": "♠",
}

_LEGAL_SHAPE_TYPES = {
    "TEXT_BOX", "RECTANGLE", "ROUND_RECTANGLE", "ELLIPSE", "DIAMOND",
    "TRIANGLE", "RIGHT_TRIANGLE", "PARALLELOGRAM", "TRAPEZOID", "RHOMBUS",
    "PENTAGON", "HEXAGON", "OCTAGON", "STAR", "CHEVRON", "ARC", "ARROW",
    "ARROW_LEFT", "ARROW_UP", "ARROW_DOWN", "ARROW_LEFT_RIGHT",
    "ARROW_UP_DOWN", "BENT_ARROW", "CURVED_LEFT_ARROW", "CURVED_RIGHT_ARROW",
    "CURVED_UP_ARROW", "CURVED_DOWN_ARROW", "LEFT_RIGHT_ARROW",
    "UP_DOWN_ARROW", "QUARTER_CIRCLE", "SMILEY_FACE", "HEART", "CLOUD",
    "LIGHTNING_BOLT", "SUN", "MOON", "BALLOON", "DONUT", "GEAR_1",
    "GEAR_2", "GEAR_3", "GEAR_4", "GEAR_5", "GEAR_6", "GEAR_7", "GEAR_8",
    "GEAR_9", "GEAR_10", "FOLDED_CORNER", "BEVEL", "CHAMFER", "FRAME",
    "HALF_FRAME", "CORNER", "PLAQUE", "PLAQUE_TILED", "STARBURST",
    "NO_SMOKING", "BLOCK_ARC", "CAN", "CHORD", "CIRCLE", "CIRCLE_ARROW",
    "CLOUD_CALLOUT", "CROSS", "CUBE", "DECAGON", "DODECAGON", "HEPTAGON",
    "HEXAGON_CALLOUT", "HORIZONTAL_SCROLL", "IRREGULAR_1", "IRREGULAR_2",
    "LEFT_BRACE", "LEFT_BRACKET", "RIGHT_BRACE", "RIGHT_BRACKET",
    "NOTCHED_RIGHT_ARROW", "NOTCHED_LEFT_ARROW", "NOTCHED_UP_ARROW",
    "NOTCHED_DOWN_ARROW", "OPEN_CHEVRON", "OPEN_PARALLELOGRAM",
    "OPEN_PENTAGON", "OPEN_RIGHT_ARROW", "OPEN_TRIANGLE", "OVAL",
    "OVAL_CALLOUT", "PENTAGON_CALLOUT", "QUAD_ARROW", "QUAD_ARROW_CALLOUT",
    "REGULAR_PENTAGON", "ROUND_CALLOUT", "ROUND_DIAMOND", "ROUND_LEFT_ARROW",
    "ROUND_RIGHT_ARROW", "ROUND_UP_ARROW", "ROUND_DOWN_ARROW", "SEAL",
    "SHIELD", "SIX_POINTED_STAR", "SQUARE", "SQUARE_CALLOUT", "STAR_CALLOUT",
    "STRAIGHT_CONNECTOR", "TEAR", "TRAPEZOID_CALLOUT", "UTURN_ARROW",
    "VERTICAL_SCROLL", "WAVE", "WEDGE_ELLIPSE_CALLOUT",
    "WEDGE_PENTAGON_CALLOUT", "WEDGE_TRIANGLE_CALLOUT",
    "WEDGE_RECTANGLE_CALLOUT", "WEDGE_ROUND_RECTANGLE_CALLOUT",
    "WEDGE_OVAL_CALLOUT", "WEDGE_DIAMOND_CALLOUT",
}

_MEMO_SUPPORTED_MIMES = {
    "application/pdf", "docx", "odt", "rtf", "text/plain",
    "application/zip", "application/epub+zip", "text/markdown",
}
_DECK_SUPPORTED_MIMES = {"application/pdf", "pptx", "odp", "text/plain", "application/zip"}

_TEMPLATE_DOCUMENT_ID = "1MemoHowellPilotTemplate2026"


class _RequestError(Exception):
    """Internal error carrying a message and optional field for API refusals."""

    def __init__(self, message, field=None):
        super().__init__(message)
        self.message = message
        self.field = field


# =============================================================================
# Free helpers for text / run manipulation (operate on plain dicts)
# =============================================================================


def _body_text(paragraphs):
    """Concatenate the body text (each paragraph contributes line + '\\n')."""
    return "".join(p["text"] + "\n" for p in paragraphs)


def _body_length(paragraphs):
    return 1 + sum(len(p["text"]) + 1 for p in paragraphs)


def _runs_text(runs):
    return "".join(r["content"] for r in runs)


def _runs_truncate(runs, start, end):
    result = []
    pos = 0
    for run in runs:
        run_start = pos
        run_end = pos + len(run["content"])
        pos = run_end
        if run_end <= start or run_start >= end:
            continue
        cs = max(start, run_start)
        ce = min(end, run_end)
        content = run["content"][cs - run_start: ce - run_start]
        if content:
            result.append({"content": content, "style": run.get("style", {})})
    return result


def _runs_insert(runs, offset, text, style=None):
    if not text:
        return list(runs)
    text_len = _runs_text_len(runs)
    before = _runs_truncate(runs, 0, offset)
    after = _runs_truncate(runs, offset, text_len)
    return before + [{"content": text, "style": style or {}}] + after


def _runs_text_len(runs):
    return sum(len(r["content"]) for r in runs)


def _runs_delete(runs, start, end):
    if start == end:
        return list(runs)
    text_len = _runs_text_len(runs)
    return _runs_truncate(runs, 0, start) + _runs_truncate(runs, end, text_len)


def _runs_apply_style(runs, start, end, style_fields):
    result = []
    pos = 0
    for run in runs:
        run_start = pos
        run_end = pos + len(run["content"])
        pos = run_end
        if run_end <= start or run_start >= end or not style_fields:
            result.append(run)
            continue
        merged = {**run.get("style", {}), **style_fields}
        pieces = []
        if run_start < start and run_end > end:
            pieces.append({"content": run["content"][:start - run_start], "style": run.get("style", {})})
            pieces.append({"content": run["content"][start - run_start: end - run_start], "style": merged})
            pieces.append({"content": run["content"][end - run_start:], "style": run.get("style", {})})
        elif run_start < start:
            pieces.append({"content": run["content"][:start - run_start], "style": run.get("style", {})})
            pieces.append({"content": run["content"][start - run_start:], "style": merged})
        elif run_end > end:
            pieces.append({"content": run["content"][:end - run_start], "style": merged})
            pieces.append({"content": run["content"][end - run_start:], "style": run.get("style", {})})
        else:
            pieces.append({"content": run["content"], "style": merged})
        result.extend(pc for pc in pieces if pc["content"])
    return result


def _runs_replace_all(runs, old, new, match_case=False, search_by_regex=False):
    total = 0
    new_runs = []
    for run in runs:
        content = run["content"]
        if search_by_regex:
            flags = 0 if match_case else re.IGNORECASE
            try:
                pattern = re.compile(old, flags)
            except re.error as exc:
                raise _RequestError("Invalid regular expression in replaceAllText.") from exc
            new_content, n = pattern.subn(new, content)
        elif match_case:
            new_content = content.replace(old, new)
            n = content.count(old)
        else:
            result = []
            idx = 0
            n = 0
            low = content.lower()
            old_low = old.lower()
            while True:
                pos = low.find(old_low, idx)
                if pos == -1:
                    result.append(content[idx:])
                    break
                result.append(content[idx:pos])
                result.append(new)
                n += 1
                idx = pos + len(old)
            new_content = "".join(result)
        total += n
        if new_content:
            new_runs.append({"content": new_content, "style": run.get("style", {})})
    return new_runs, total


def _split_runs(runs, offset):
    prefix = []
    suffix = []
    pos = 0
    for run in runs:
        run_start = pos
        run_end = pos + len(run["content"])
        pos = run_end
        if run_end <= offset:
            prefix.append(run)
        elif run_start >= offset:
            suffix.append(run)
        else:
            prefix.append({"content": run["content"][:offset - run_start], "style": run.get("style", {})})
            suffix.append({"content": run["content"][offset - run_start:], "style": run.get("style", {})})
    return prefix, suffix


def _offset_to_paragraph(paragraphs, text_offset):
    pos = 0
    for i, p in enumerate(paragraphs):
        plen = len(p["text"]) + 1
        if text_offset < pos + plen:
            off = text_offset - pos
            if off > len(p["text"]):
                off = len(p["text"])
            return i, off
        pos += plen
    last = len(paragraphs) - 1
    return last, len(paragraphs[last]["text"])


def _insert_into_paragraphs(paragraphs, text_offset, text):
    body_text = _body_text(paragraphs)
    if text_offset < 0:
        text_offset = 0
    if text_offset > len(body_text) - 1:
        text_offset = len(body_text) - 1
    pi, off = _offset_to_paragraph(paragraphs, text_offset)
    p = paragraphs[pi]
    prefix_runs, suffix_runs = _split_runs(p["runs"], off)
    parts = text.split("\n")
    base_style = dict(p.get("paragraph_style") or {})
    if len(parts) == 1:
        new_text = p["text"][:off] + parts[0] + p["text"][off:]
        new_runs = prefix_runs
        if parts[0]:
            new_runs = new_runs + [{"content": parts[0], "style": {}}]
        new_runs = new_runs + suffix_runs
        paragraphs[pi] = {
            "text": new_text,
            "runs": new_runs,
            "paragraph_style": base_style,
            "bullet": p.get("bullet"),
        }
    else:
        first_text = p["text"][:off] + parts[0]
        first_runs = prefix_runs
        if parts[0]:
            first_runs = first_runs + [{"content": parts[0], "style": {}}]
        middle = []
        for part in parts[1:-1]:
            middle.append({
                "text": part,
                "runs": [{"content": part, "style": {}}] if part else [],
                "paragraph_style": dict(base_style),
                "bullet": None,
            })
        last_text = parts[-1] + p["text"][off:]
        last_runs = ([{"content": parts[-1], "style": {}}] if parts[-1] else []) + suffix_runs
        first = {
            "text": first_text,
            "runs": first_runs,
            "paragraph_style": base_style,
            "bullet": p.get("bullet"),
        }
        last = {
            "text": last_text,
            "runs": last_runs,
            "paragraph_style": dict(base_style),
            "bullet": None,
        }
        paragraphs[pi:pi + 1] = [first] + middle + [last]


def _delete_range_from_paragraphs(paragraphs, start_text, end_text):
    if start_text == end_text:
        return
    pi, si = _offset_to_paragraph(paragraphs, start_text)
    pj, ej = _offset_to_paragraph(paragraphs, end_text)
    if pi == pj:
        p = paragraphs[pi]
        new_text = p["text"][:si] + p["text"][ej:]
        new_runs = _runs_truncate(p["runs"], 0, si) + _runs_truncate(p["runs"], ej, len(p["text"]))
        paragraphs[pi] = {
            "text": new_text,
            "runs": new_runs,
            "paragraph_style": dict(p.get("paragraph_style") or {}),
            "bullet": p.get("bullet"),
        }
    else:
        first = paragraphs[pi]
        last = paragraphs[pj]
        prefix_runs = _runs_truncate(first["runs"], 0, si)
        suffix_runs = _runs_truncate(last["runs"], ej, len(last["text"]))
        merged = {
            "text": first["text"][:si] + last["text"][ej:],
            "runs": prefix_runs + suffix_runs,
            "paragraph_style": dict(first.get("paragraph_style") or {}),
            "bullet": first.get("bullet"),
        }
        paragraphs[pi:pj + 1] = [merged]


def _paragraph_starts_from_text(text):
    if not text:
        return [0]
    starts = [0]
    for i, ch in enumerate(text):
        if ch == "\n" and i != len(text) - 1:
            starts.append(i + 1)
    return starts


def _old_para_style_at(paragraphs, start):
    for para in paragraphs:
        if para["start"] == start:
            return para.get("style", {}), para.get("bullet")
    return {}, None


def _paragraph_index_at(paragraphs, offset):
    if not paragraphs:
        return 0
    for i, para in enumerate(paragraphs):
        if i + 1 < len(paragraphs) and offset >= paragraphs[i + 1]["start"]:
            continue
        return i
    return len(paragraphs) - 1


def _slides_insert(tc, offset, text, style=None):
    old_text = tc["text"]
    if offset < 0 or offset > len(old_text):
        raise _RequestError("Invalid insertion index.")
    old_paragraphs = tc.get("paragraphs") or []
    pi = _paragraph_index_at(old_paragraphs, offset)
    old_style = old_paragraphs[pi].get("style", {}) if old_paragraphs else {}
    old_bullet = old_paragraphs[pi].get("bullet") if old_paragraphs else None
    tc["runs"] = _runs_insert(tc.get("runs") or [], offset, text, style or {})
    new_text = old_text[:offset] + text + old_text[offset:]
    tc["text"] = new_text
    starts = _paragraph_starts_from_text(new_text)
    insert_end = offset + len(text)
    new_paragraphs = []
    for s in starts:
        if s < offset:
            st, bu = _old_para_style_at(old_paragraphs, s)
        elif s >= insert_end:
            st, bu = _old_para_style_at(old_paragraphs, s - len(text))
        else:
            st, bu = old_style, old_bullet
        new_paragraphs.append({"start": s, "style": st, "bullet": bu})
    tc["paragraphs"] = new_paragraphs


def _slides_delete(tc, start, end):
    old_text = tc["text"]
    if start < 0 or end > len(old_text) or start > end:
        raise _RequestError("Invalid text range.")
    old_paragraphs = tc.get("paragraphs") or []
    tc["runs"] = _runs_delete(tc.get("runs") or [], start, end)
    new_text = old_text[:start] + old_text[end:]
    tc["text"] = new_text
    starts = _paragraph_starts_from_text(new_text)
    delta = end - start
    new_paragraphs = []
    for s in starts:
        if s < start:
            st, bu = _old_para_style_at(old_paragraphs, s)
        else:
            st, bu = _old_para_style_at(old_paragraphs, s + delta)
        new_paragraphs.append({"start": s, "style": st, "bullet": bu})
    tc["paragraphs"] = new_paragraphs


def _slides_replace_all(tc, old, new, match_case=False):
    old_paragraphs = tc.get("paragraphs") or []
    old_count = len(old_paragraphs)
    runs, count = _runs_replace_all(tc.get("runs") or [], old, new, match_case, False)
    tc["runs"] = runs
    tc["text"] = _runs_text(runs)
    starts = _paragraph_starts_from_text(tc["text"])
    if len(starts) == old_count and old_count > 0:
        new_paragraphs = [
            {"start": starts[i], "style": old_paragraphs[i].get("style", {}), "bullet": old_paragraphs[i].get("bullet")}
            for i in range(old_count)
        ]
    else:
        base_style = old_paragraphs[0].get("style", {}) if old_paragraphs else {}
        base_bullet = old_paragraphs[0].get("bullet") if old_paragraphs else None
        new_paragraphs = [{"start": s, "style": base_style, "bullet": base_bullet} for s in starts]
    tc["paragraphs"] = new_paragraphs
    return count


def _slides_apply_text_style(tc, start, end, style_fields):
    tc["runs"] = _runs_apply_style(tc.get("runs") or [], start, end, style_fields)


def _slides_apply_paragraph_style(tc, start, end, style_fields):
    paragraphs = tc.get("paragraphs") or []
    text = tc.get("text", "")
    for para in paragraphs:
        para_start = para["start"]
        para_end = next((p["start"] for p in paragraphs if p["start"] > para_start), len(text))
        if para_end > start and para_start < end:
            para["style"] = {**para.get("style", {}), **style_fields}


def _tc_to_internal(tc):
    text = "".join(el.textRun.content for el in tc.textElements if el.textRun is not None)
    runs = []
    for el in tc.textElements:
        if el.textRun is not None:
            runs.append({
                "content": el.textRun.content,
                "style": el.textRun.style.model_dump() if el.textRun.style else {},
            })
    markers = []
    for el in tc.textElements:
        if el.paragraphMarker is not None:
            markers.append({
                "pos": el.startIndex if el.startIndex is not None else 0,
                "style": el.paragraphMarker.style.model_dump() if el.paragraphMarker.style else {},
                "bullet": el.paragraphMarker.bullet.model_dump() if el.paragraphMarker.bullet else None,
            })
    starts = _paragraph_starts_from_text(text)
    ends = [starts[i + 1] if i + 1 < len(starts) else len(text) for i in range(len(starts))]
    paragraphs = []
    for i, end in enumerate(ends):
        start = starts[i]
        style = {}
        bullet = None
        for m in markers:
            if m["pos"] == end:
                style = m["style"]
                bullet = m["bullet"]
                break
        paragraphs.append({"start": start, "style": style, "bullet": bullet})
    if not paragraphs:
        for m in markers:
            if m["pos"] == 0:
                paragraphs.append({"start": 0, "style": m["style"], "bullet": m["bullet"]})
                break
    return {"text": text, "runs": runs, "paragraphs": paragraphs}


def _tc_from_internal(text, runs, paragraphs):
    elements = []
    offset = 0
    for run in runs:
        if not run["content"]:
            continue
        elements.append(TextElement(
            startIndex=offset,
            endIndex=offset + len(run["content"]),
            textRun=SlidesTextRun(
                content=run["content"],
                style=SlidesTextStyle(**run.get("style", {})) if run.get("style") else None,
            ),
        ))
        offset += len(run["content"])
    starts = _paragraph_starts_from_text(text)
    for i, para in enumerate(paragraphs or []):
        pos = starts[i + 1] if i + 1 < len(starts) else len(text)
        elements.append(TextElement(
            startIndex=pos,
            endIndex=pos,
            paragraphMarker=ParagraphMarker(
                style=SlidesParagraphStyle(**para.get("style", {})) if para.get("style") else None,
                bullet=Bullet(**para["bullet"]) if para.get("bullet") else None,
            ),
        ))
    return elements


def _rebuild_body_content(paragraphs):
    content = []
    content.append(StructuralElement(
        endIndex=1,
        sectionBreak=SectionBreak(sectionStyle=SectionStyle(sectionType="CONTINUOUS")),
    ))
    current = 1
    for p in paragraphs:
        para_start = current
        runs_clean = [run for run in p.get("runs", []) if run["content"]]
        elements = []
        if not runs_clean:
            elements.append(ParagraphElement(
                startIndex=current,
                endIndex=current + 1,
                textRun=TextRun(content="\n", textStyle=None),
            ))
            current += 1
        else:
            for i, run in enumerate(runs_clean):
                content_text = run["content"]
                if i == len(runs_clean) - 1:
                    content_text += "\n"
                elements.append(ParagraphElement(
                    startIndex=current,
                    endIndex=current + len(content_text),
                    textRun=TextRun(
                        content=content_text,
                        textStyle=TextStyle(**run.get("style", {})) if run.get("style") else None,
                    ),
                ))
                current += len(content_text)
        paragraph = Paragraph(
            elements=elements,
            paragraphStyle=ParagraphStyle(**p.get("paragraph_style", {})) if p.get("paragraph_style") else None,
            bullet=Bullet(**p["bullet"]) if p.get("bullet") else None,
        )
        content.append(StructuralElement(startIndex=para_start, endIndex=current, paragraph=paragraph))
    return content


def _content_to_paragraphs(body_content):
    paragraphs = []
    for elem in body_content:
        if elem.paragraph is None:
            continue
        p = elem.paragraph
        runs = []
        for i, run in enumerate(p.elements):
            if run.textRun is None:
                continue
            content = run.textRun.content
            if i == len(p.elements) - 1 and content.endswith("\n"):
                content = content[:-1]
            if content:
                runs.append({
                    "content": content,
                    "style": run.textRun.textStyle.model_dump() if run.textRun.textStyle else {},
                })
        text = _runs_text(runs)
        paragraphs.append({
            "text": text,
            "runs": runs,
            "paragraph_style": p.paragraphStyle.model_dump() if p.paragraphStyle else {},
            "bullet": p.bullet.model_dump() if p.bullet else None,
        })
    return paragraphs


def _placeholder_geometry(ptype, pindex):
    if ptype == "TITLE":
        return (
            Size(width=Dimension(magnitude=9000000.0, unit="EMU"), height=Dimension(magnitude=700000.0, unit="EMU")),
            AffineTransform(translateX=1596000.0, translateY=400000.0),
        )
    if ptype == "SUBTITLE":
        return (
            Size(width=Dimension(magnitude=9000000.0, unit="EMU"), height=Dimension(magnitude=500000.0, unit="EMU")),
            AffineTransform(translateX=1596000.0, translateY=1200000.0),
        )
    if ptype == "CAPTION":
        return (
            Size(width=Dimension(magnitude=9000000.0, unit="EMU"), height=Dimension(magnitude=400000.0, unit="EMU")),
            AffineTransform(translateX=1596000.0, translateY=6100000.0),
        )
    if ptype == "BODY":
        if pindex == 0:
            return (
                Size(width=Dimension(magnitude=9000000.0, unit="EMU"), height=Dimension(magnitude=4200000.0, unit="EMU")),
                AffineTransform(translateX=1596000.0, translateY=1800000.0),
            )
        return (
            Size(width=Dimension(magnitude=4300000.0, unit="EMU"), height=Dimension(magnitude=4200000.0, unit="EMU")),
            AffineTransform(translateX=6296000.0, translateY=1800000.0),
        )
    return (
        Size(width=Dimension(magnitude=9000000.0, unit="EMU"), height=Dimension(magnitude=3000000.0, unit="EMU")),
        AffineTransform(translateX=1596000.0, translateY=1800000.0),
    )


def _template_paragraphs():
    paragraphs = []

    def add(text, paragraph_style=None, text_style=None):
        paragraphs.append({
            "text": text,
            "runs": [{"content": text, "style": text_style or {}}],
            "paragraph_style": paragraph_style or {"namedStyleType": "NORMAL_TEXT"},
            "bullet": None,
        })

    bold = {"bold": True}
    h1 = {"namedStyleType": "HEADING_1"}
    normal = {"namedStyleType": "NORMAL_TEXT"}
    centered = {"namedStyleType": "NORMAL_TEXT", "alignment": "CENTER"}

    add("MEMORANDUM", centered, {"bold": True, "fontSize": {"magnitude": 16.0, "unit": "PT"}})
    add("TO:  C. Howell, Travis County Fire Marshal", normal, bold)
    add("FROM:  A. Whitfield, Fire Alarm Systems Manager, FMD", normal, bold)
    add("DATE:  September 14, 2026", normal, bold)
    add("SUBJECT:  Pilot Proposal — Supplemental IoT Detection and Remote Diagnostics", normal, {})
    add("CC:  FMD Director, County CIO", normal, bold)
    add("ATTACHMENT:  10-slide deck", normal, bold)
    add("", normal, {})
    add("1. PURPOSE", h1, {})
    add("[PURPOSE]", normal, {})
    add("2. BACKGROUND — SITE GAPS", h1, {})
    add("[GAP SUMMARY]", normal, {})
    add("3. PROPOSED PILOT — SUPPLEMENT, NOT REPLACE", h1, {})
    add("[COMPLIANCE STORY]", normal, {})
    add("4. COST AND FUNDING", h1, {})
    add("[COST]", normal, {})
    add("[FUNDING]", normal, {})
    add("5. SUCCESS METRICS AND EVALUATION", h1, {})
    add("[METRICS]", normal, {})
    add("6. RECOMMENDED ACTION", h1, {})
    add("[RECOMMENDED ACTION]", normal, {})
    return paragraphs


def _strip_control(text):
    return "".join(
        ch for ch in text
        if not (0x0000 <= ord(ch) <= 0x0008 or 0x000C <= ord(ch) <= 0x001F or 0xE000 <= ord(ch) <= 0xF8FF)
    )


def _fields_set(fields_mask, values):
    if fields_mask:
        return {f.strip() for f in fields_mask.split(",") if f.strip()}
    return set(values.keys())


# =============================================================================
# Environment class
# =============================================================================


class HowellPilotProposalWorkspace:
    """County-workstation document and presentation environment for the pilot proposal."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = HowellPilotProposalWorkspaceState(**config)
        if _TEMPLATE_DOCUMENT_ID not in self.config.documents:
            self._seed_template()

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _seed_template(self):
        rev = self._next_rev()
        paragraphs = _template_paragraphs()
        body_content = _rebuild_body_content(paragraphs)
        doc = Document(
            documentId=_TEMPLATE_DOCUMENT_ID,
            title="Pilot Proposal Memo — Fire Marshal Howell",
            revisionId=rev,
            body=Body(content=body_content),
            documentStyle=DocumentStyle(),
            namedStyles=NamedStyles(styles=[]),
            lists={},
        )
        self.config.documents[_TEMPLATE_DOCUMENT_ID] = doc

    def _next_rev(self):
        rev = f"rev_{self.config.next_revision_seq}"
        self.config.next_revision_seq += 1
        return rev

    def _advance_time(self, minutes: int = 1):
        try:
            dt = datetime.strptime(self.config.current_time, "%Y-%m-%dT%H:%M:%SZ")
            dt = dt + timedelta(minutes=minutes)
            self.config.current_time = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            # Deterministic fallback: keep a monotonic clock-safe string.
            parts = self.config.current_time.split("T")
            date_part = parts[0] if parts else "2026-09-14"
            time_part = parts[1].rstrip("Z") if len(parts) > 1 else "09:00:00"
            hh, mm, ss = time_part.split(":")
            total = int(hh) * 3600 + int(mm) * 60 + int(ss) + minutes * 60
            self.config.current_time = f"{date_part}T{total // 3600:02d}:{(total % 3600) // 60:02d}:{total % 60:02d}Z"

    def _api_error(self, code: int, status: str, message: str, field: str = None, description: str = None) -> dict:
        error = {"error": {"code": code, "message": message, "status": status}}
        if field and description:
            error["error"]["details"] = [{
                "@type": "type.googleapis.com/google.rpc.BadRequest",
                "fieldViolations": [{"field": field, "description": description}],
            }]
        return error

    def _bad_request(self, field=None, description=None) -> dict:
        return self._api_error(400, "INVALID_ARGUMENT", "Request contains an invalid argument.", field, description)

    def _not_found(self) -> dict:
        return self._api_error(404, "NOT_FOUND", "Requested entity was not found.")

    def _forbidden(self) -> dict:
        return self._api_error(403, "PERMISSION_DENIED", "The caller does not have permission.")

    def _memo_text(self, doc: Document) -> str:
        parts = []
        for elem in doc.body.content:
            if elem.paragraph is None:
                continue
            for el in elem.paragraph.elements:
                if el.textRun is not None:
                    parts.append(el.textRun.content)
        return "".join(parts)

    def _memo_page_count(self, doc: Document) -> int:
        chars = len(self._memo_text(doc))
        page_breaks = 0
        for elem in doc.body.content:
            if elem.paragraph is not None and elem.paragraph.paragraphStyle is not None:
                if elem.paragraph.paragraphStyle.pageBreakBefore:
                    page_breaks += 1
        base = math.ceil(chars / 2400.0) if chars else 1
        return max(1, base + page_breaks)

    def _element_text(self, element: PageElement) -> str:
        parts = []
        if element.shape is not None and element.shape.text is not None:
            parts.append("".join(te.textRun.content for te in element.shape.text.textElements if te.textRun is not None))
        if element.table is not None:
            for row in element.table.tableRows:
                for cell in row.tableCells:
                    if cell.text is not None:
                        parts.append("".join(te.textRun.content for te in cell.text.textElements if te.textRun is not None))
        return "\n".join(parts)

    def _deck_text(self, pres: Presentation) -> str:
        parts = []
        for slide in pres.slides:
            for el in slide.pageElements:
                parts.append(self._element_text(el))
                if el.groupedObjects is not None:
                    for child in el.groupedObjects.children:
                        parts.append(self._element_text(child))
        return "\n".join(parts)

    def _fake_pdf(self, seed: str) -> str:
        digest = hashlib.sha256(seed.encode("utf-8")).digest()
        return "JVBERi0xLjQKJeLjz9MK" + base64.b64encode(digest).decode("ascii")

    def _build_layouts(self) -> List[Page]:
        layouts = []
        for i, (predef, display, placeholders) in enumerate(_LAYOUT_DEFS):
            elements = []
            for ptype, pindex in placeholders:
                obj_id = f"layout_{i}_{ptype.lower()}" + ("" if pindex == 0 else f"_{pindex}")
                size, transform = _placeholder_geometry(ptype, pindex)
                elements.append(PageElement(
                    objectId=obj_id,
                    size=size,
                    transform=transform,
                    shape=Shape(
                        shapeType="TEXT_BOX",
                        placeholder=Placeholder(type=ptype, index=pindex, parentObjectId=f"layout_{i}"),
                    ),
                ))
            layouts.append(Page(
                objectId=f"layout_{i}",
                pageType="LAYOUT",
                pageElements=elements,
                layoutProperties=LayoutProperties(name=f"layout_{i}", displayName=display, masterObjectId="MSTR_default"),
                revisionId="",
            ))
        return layouts

    def _next_proposal_id(self, title: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")
        if not slug:
            slug = "proposal"
        pid = f"prop_{slug}_{self.config.next_proposal_seq}"
        self.config.next_proposal_seq += 1
        return pid

    def _compute_readiness(self, prop: Proposal) -> Readiness:
        r = Readiness()
        memo = self.config.documents.get(prop.memo_document_id) if prop.memo_document_id else None
        pres = self.config.presentations.get(prop.presentation_id) if prop.presentation_id else None
        if memo is not None:
            page_count = self._memo_page_count(memo)
            r.memo_page_count = page_count
            r.memo_exported = page_count <= 3
        if pres is not None:
            slide_count = len(pres.slides)
            r.deck_slide_count = slide_count
            r.deck_exported = slide_count <= 12
        text = ""
        if memo is not None:
            text += self._memo_text(memo)
        if pres is not None:
            text += self._deck_text(pres)
        tl = text.lower()
        r.gaps_covered = (
            ("false alarm" in tl or "10th-floor" in tl or "10th floor" in tl)
            and ("slc" in tl)
            and ("elroy" in tl or "library" in tl)
        )
        r.compliance_story_covered = ("supplement" in tl) and ("replace" in tl or "907.6.5" in tl)
        r.cost_covered = ("24,167" in text) or ("24167" in text)
        r.funding_covered = (("19,000" in text) or ("19000" in text)) and (("5,167" in text) or ("5167" in text))
        r.metrics_covered = ("baseline" in tl) and ("target" in tl)
        return r

    def _proposal_with_readiness(self, prop: Proposal) -> dict:
        prop.readiness = self._compute_readiness(prop)
        return prop.model_dump()

    def _allowed_transition(self, current: str, target: str, prop: Proposal) -> str:
        """Return None if allowed, else an error message string."""
        if target == current:
            return None
        if target == "review":
            return None  # any status may move to review
        if current == "review" and target == "draft":
            return None
        if current == "review" and target == "approved":
            if not (prop.memo_document_id and prop.presentation_id):
                return "Review to approved requires both memo_document_id and presentation_id."
            return None
        if current == "approved" and target == "submitted":
            r = self._compute_readiness(prop)
            problems = []
            if not r.memo_exported or r.memo_page_count > 3:
                problems.append("memo_exported (page count <= 3)")
            if not r.deck_exported or r.deck_slide_count < 6:
                problems.append("deck_exported (slide count >= 6)")
            if not r.gaps_covered:
                problems.append("gaps_covered")
            if not r.compliance_story_covered:
                problems.append("compliance_story_covered")
            if not r.cost_covered:
                problems.append("cost_covered")
            if not r.funding_covered:
                problems.append("funding_covered")
            if not r.metrics_covered:
                problems.append("metrics_covered")
            if problems:
                return "Approved to submitted requires readiness: " + ", ".join(problems) + "."
            return None
        return f"Illegal transition from {current} to {target}."

    # ------------------------------------------------------------------
    # Slides helper lookups
    # ------------------------------------------------------------------

    def _find_slide(self, pres: Presentation, page_object_id: str):
        for slide in pres.slides:
            if slide.objectId == page_object_id:
                return slide
        return None

    def _find_page_element(self, pres: Presentation, object_id: str):
        for slide in pres.slides:
            for i, el in enumerate(slide.pageElements):
                if el.objectId == object_id:
                    return slide, i, el
                if el.groupedObjects is not None:
                    for j, child in enumerate(el.groupedObjects.children):
                        if child.objectId == object_id:
                            return slide, ("group", i, j), child
        return None, None, None

    def _object_id_exists(self, pres: Presentation, object_id: str) -> bool:
        if any(s.objectId == object_id for s in pres.slides):
            return True
        for slide in pres.slides:
            for el in slide.pageElements:
                if el.objectId == object_id:
                    return True
                if el.groupedObjects is not None:
                    for child in el.groupedObjects.children:
                        if child.objectId == object_id:
                            return True
        if any(l.objectId == object_id for l in pres.layouts) or any(m.objectId == object_id for m in pres.masters):
            return True
        return False

    def _find_layout(self, pres: Presentation, layout_id: str = None, predefined: str = None):
        if layout_id is not None:
            for l in pres.layouts:
                if l.objectId == layout_id:
                    return l
            return None
        if predefined is not None:
            for i, (predef, _, _) in enumerate(_LAYOUT_DEFS):
                if predef == predefined:
                    return pres.layouts[i]
            return None
        return pres.layouts[0]

    def _find_text_content(self, pres: Presentation, object_id: str, cell_location: dict = None):
        slide, idx, element = self._find_page_element(pres, object_id)
        if element is None:
            return None
        if cell_location is not None:
            if element.table is None:
                return None
            row = cell_location.get("rowIndex", 0)
            col = cell_location.get("columnIndex", 0)
            cell = self._table_cell_at(element.table, row, col)
            if cell is None:
                return None
            return self._cell_text_content(cell)
        if element.shape is not None:
            if element.shape.text is None:
                element.shape.text = TextContent(textElements=[])
            return element.shape.text
        return None

    def _table_cell_at(self, table: Table, row: int, col: int):
        if row < 0 or row >= table.rows or col < 0 or col >= table.columns:
            return None
        r = table.tableRows[row]
        for cell in r.tableCells:
            if cell.location is not None and cell.location.rowIndex == row and cell.location.columnIndex == col:
                return cell
        return None

    def _table_cell_set(self, table: Table, row: int, col: int, cell: TableCell):
        r = table.tableRows[row]
        for i, c in enumerate(r.tableCells):
            if c.location is not None and c.location.rowIndex == row and c.location.columnIndex == col:
                r.tableCells[i] = cell
                return
        r.tableCells.append(cell)
        self._sort_table_row(r)

    def _table_cell_remove(self, table: Table, row: int, col: int):
        r = table.tableRows[row]
        r.tableCells = [
            c for c in r.tableCells
            if not (c.location is not None and c.location.rowIndex == row and c.location.columnIndex == col)
        ]

    def _sort_table_row(self, row: TableRow):
        row.tableCells.sort(key=lambda c: (c.location.columnIndex if c.location else 0))

    def _renumber_positions(self, table: Table):
        for r, row in enumerate(table.tableRows):
            for c, cell in enumerate(row.tableCells):
                cell.location = TableCellLocation(rowIndex=r, columnIndex=c)

    def _find_table(self, pres: Presentation, table_object_id: str):
        for slide in pres.slides:
            for el in slide.pageElements:
                if el.objectId == table_object_id and el.table is not None:
                    return el.table, el
                if el.groupedObjects is not None:
                    for child in el.groupedObjects.children:
                        if child.objectId == table_object_id and child.table is not None:
                            return child.table, child
        return None, None

    def _build_table(self, rows: int, columns: int) -> Table:
        table_rows = []
        for r in range(rows):
            cells = [
                TableCell(
                    location=TableCellLocation(rowIndex=r, columnIndex=c),
                    text=TextContent(textElements=[]),
                )
                for c in range(columns)
            ]
            table_rows.append(TableRow(tableCells=cells))
        return Table(rows=rows, columns=columns, tableRows=table_rows)

    def _apply_fields_to_model(self, model, fields_mask: str, values: dict):
        valid = set(type(model).model_fields.keys())
        field_set = _fields_set(fields_mask, values)
        unknown = field_set - valid
        if unknown:
            raise _RequestError(f"Invalid field mask: {', '.join(sorted(unknown))}.")
        for k, v in values.items():
            if k not in field_set or k not in valid:
                continue
            annotation = type(model).model_fields[k].annotation
            if annotation is None:
                setattr(model, k, v)
            else:
                setattr(model, k, TypeAdapter(annotation).validate_python(v))

    def _resolve_text_range(self, text_len: int, text_range: dict):
        if not text_range:
            return 0, text_len
        rtype = text_range.get("type")
        if rtype == "ALL":
            return 0, text_len
        start = text_range.get("startIndex", 0)
        end = text_range.get("endIndex", text_len)
        if rtype == "FROM_START_INDEX":
            start = text_range.get("startIndex", 0)
            end = text_len
        elif rtype == "ALL_FROM_START_INDEX":
            start = 0
            end = text_range.get("endIndex", text_len)
        if (not isinstance(start, int) or isinstance(start, bool)
                or not isinstance(end, int) or isinstance(end, bool)
                or start < 0 or end > text_len or start > end):
            raise _RequestError("Invalid text range.")
        return start, end

    def _replace_in_element(self, element: PageElement, old: str, new: str, match_case: bool) -> int:
        count = 0
        if element.shape is not None and element.shape.text is not None:
            internal = _tc_to_internal(element.shape.text)
            count += _slides_replace_all(internal, old, new, match_case)
            element.shape.text.textElements = _tc_from_internal(
                internal["text"], internal["runs"], internal["paragraphs"]
            )
        if element.table is not None:
            for row in element.table.tableRows:
                for cell in row.tableCells:
                    if cell.text is not None:
                        internal = _tc_to_internal(cell.text)
                        count += _slides_replace_all(internal, old, new, match_case)
                        cell.text.textElements = _tc_from_internal(
                            internal["text"], internal["runs"], internal["paragraphs"]
                        )
        return count

    def _cell_text_content(self, cell: TableCell) -> TextContent:
        if cell.text is None:
            cell.text = TextContent(textElements=[])
        return cell.text

    # ------------------------------------------------------------------
    # Memo tools (Google Docs v1 + Drive export)
    # ------------------------------------------------------------------

    @tool
    def memo_create(self, title: str) -> dict:
        """Create a new blank Google Docs memo document.

        Args:
            title: Memo title; the only request field honored by documents.create.

        Returns:
            The full Document with initial revisionId, leading SectionBreak, and
            one empty final newline paragraph.
        """
        if not isinstance(title, str) or not title.strip():
            return self._bad_request()
        did = f"1MemoHowellPilot{self.config.next_document_seq}"
        self.config.next_document_seq += 1
        rev = self._next_rev()
        paragraphs = [{"text": "", "runs": [], "paragraph_style": {"namedStyleType": "NORMAL_TEXT"}, "bullet": None}]
        body_content = _rebuild_body_content(paragraphs)
        doc = Document(
            documentId=did,
            title=title,
            revisionId=rev,
            body=Body(content=body_content),
            documentStyle=DocumentStyle(),
            namedStyles=NamedStyles(styles=[]),
            lists={},
        )
        self.config.documents[did] = doc
        return doc.model_dump()

    @tool
    def memo_get(self, document_id: str) -> dict:
        """Read the full current state of a memo document.

        Args:
            document_id: Document to read.

        Returns:
            The full Document with body content, styles, lists, and revisionId.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._not_found()
        return doc.model_dump()

    @tool
    def memo_update(self, document_id: str, requests: list, write_control: dict) -> dict:
        """Apply an atomic batch of edits to a memo document.

        Args:
            document_id: Document to edit.
            requests: List of Google Docs batchUpdate request objects.
            write_control: Optional dict with required_revision_id.

        Returns:
            {documentId, replies, writeControl} on success; an API error otherwise.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._not_found()
        if write_control and write_control.get("required_revision_id") and \
                write_control.get("required_revision_id") != doc.revisionId:
            return self._bad_request(
                field="writeControl.requiredRevisionId",
                description="The required revision id does not match the current revision.",
            )
        if not isinstance(requests, list):
            return self._bad_request()

        paragraphs = _content_to_paragraphs(doc.body.content)
        doc_style = doc.documentStyle.model_dump()
        lists = {k: v.model_dump() for k, v in doc.lists.items()}
        replies = []
        saved_list_seq = self.config.next_list_seq

        try:
            for req in requests:
                if not isinstance(req, dict) or len(req) != 1:
                    raise _RequestError("Each request must contain exactly one member.")
                kind, payload = next(iter(req.items()))
                if not isinstance(payload, dict):
                    raise _RequestError(f"Request {kind} must be an object.")

                if kind == "insertText":
                    text = payload.get("text")
                    if not isinstance(text, str):
                        raise _RequestError("insertText.text must be a string.")
                    text = _strip_control(text)
                    body_text = _body_text(paragraphs)
                    body_length = _body_length(paragraphs)
                    location = payload.get("location") or {}
                    has_end = "endOfSegmentLocation" in payload
                    if location and has_end:
                        raise _RequestError("insertText cannot set both location and endOfSegmentLocation.")
                    if location and "index" in location:
                        idx = location.get("index")
                        if not isinstance(idx, int) or isinstance(idx, bool) or idx < 1 or idx > body_length:
                            raise _RequestError("insertText index is out of bounds.")
                        text_offset = idx - 1
                        if text_offset > len(body_text) - 1:
                            text_offset = len(body_text) - 1
                        _insert_into_paragraphs(paragraphs, text_offset, text)
                    elif has_end:
                        text_offset = len(body_text) - 1 if body_text else 0
                        _insert_into_paragraphs(paragraphs, text_offset, text)
                    else:
                        raise _RequestError("insertText requires a location or endOfSegmentLocation.")
                    replies.append({})

                elif kind == "deleteContentRange":
                    range_ = payload.get("range") or {}
                    start = range_.get("startIndex")
                    end = range_.get("endIndex")
                    if not isinstance(start, int) or isinstance(start, bool) or \
                            not isinstance(end, int) or isinstance(end, bool):
                        raise _RequestError("deleteContentRange requires startIndex and endIndex.")
                    body_length = _body_length(paragraphs)
                    if start < 1:
                        raise _RequestError("Cannot delete the leading section break of the body.", "requests[].deleteContentRange.range")
                    if end > body_length - 1:
                        raise _RequestError("Cannot delete the final newline of the body.", "requests[].deleteContentRange.range")
                    if start > end:
                        raise _RequestError("deleteContentRange startIndex must not exceed endIndex.")
                    if start != end:
                        _delete_range_from_paragraphs(paragraphs, start - 1, end - 1)
                    replies.append({})

                elif kind == "replaceAllText":
                    contains = payload.get("containsText") or {}
                    old = contains.get("text")
                    if not isinstance(old, str) or not old:
                        raise _RequestError("replaceAllText.containsText.text must be a non-empty string.")
                    new = payload.get("replaceText")
                    if not isinstance(new, str):
                        raise _RequestError("replaceAllText.replaceText must be a string.")
                    match_case = bool(contains.get("matchCase", False))
                    search_by_regex = bool(payload.get("searchByRegex", False))
                    count = 0
                    for p in paragraphs:
                        runs, n = _runs_replace_all(p["runs"], old, new, match_case, search_by_regex)
                        p["runs"] = runs
                        p["text"] = _runs_text(runs)
                        count += n
                    replies.append({"replaceAllText": {"occurrencesChanged": count}})

                elif kind == "updateTextStyle":
                    style = payload.get("textStyle") or {}
                    fields = payload.get("fields", "")
                    range_ = payload.get("range") or {}
                    start = range_.get("startIndex")
                    end = range_.get("endIndex")
                    if not isinstance(start, int) or isinstance(start, bool) or \
                            not isinstance(end, int) or isinstance(end, bool):
                        raise _RequestError("updateTextStyle requires a range.")
                    body_length = _body_length(paragraphs)
                    if start < 1 or end > body_length or start > end:
                        raise _RequestError("updateTextStyle range is out of bounds.")
                    field_set = _fields_set(fields, style)
                    style_fields = {k: v for k, v in style.items() if k in field_set}
                    ts, te = start - 1, end - 1
                    line_start = 0
                    for p in paragraphs:
                        line_end = line_start + len(p["text"])
                        local_start = max(ts, line_start) - line_start
                        local_end = min(te, line_end) - line_start
                        if local_end > local_start:
                            p["runs"] = _runs_apply_style(
                                p["runs"], local_start, min(local_end, len(p["text"])), style_fields
                            )
                        line_start = line_end + 1
                    replies.append({})

                elif kind == "updateParagraphStyle":
                    style = payload.get("paragraphStyle") or {}
                    fields = payload.get("fields", "")
                    range_ = payload.get("range") or {}
                    start = range_.get("startIndex")
                    end = range_.get("endIndex")
                    if not isinstance(start, int) or isinstance(start, bool) or \
                            not isinstance(end, int) or isinstance(end, bool):
                        raise _RequestError("updateParagraphStyle requires a range.")
                    body_length = _body_length(paragraphs)
                    if start < 1 or end > body_length or start > end:
                        raise _RequestError("updateParagraphStyle range is out of bounds.")
                    field_set = _fields_set(fields, style)
                    style_fields = {k: v for k, v in style.items() if k in field_set}
                    ts, te = start - 1, end - 1
                    line_start = 0
                    for p in paragraphs:
                        line_end = line_start + len(p["text"])
                        if te > line_start and ts < line_end + 1:
                            p["paragraph_style"] = {**p.get("paragraph_style", {}), **style_fields}
                        line_start = line_end + 1
                    replies.append({})

                elif kind == "updateDocumentStyle":
                    style = payload.get("documentStyle") or {}
                    fields = payload.get("fields", "")
                    field_set = _fields_set(fields, style)
                    for k, v in style.items():
                        if k in field_set:
                            doc_style[k] = v
                    replies.append({})

                elif kind == "insertPageBreak":
                    location = payload.get("location") or {}
                    has_end = "endOfSegmentLocation" in payload
                    body_text = _body_text(paragraphs)
                    body_length = _body_length(paragraphs)
                    if location and "index" in location:
                        idx = location.get("index")
                        if not isinstance(idx, int) or isinstance(idx, bool) or idx < 1 or idx > body_length:
                            raise _RequestError("insertPageBreak index is out of bounds.")
                        text_offset = idx - 1
                        if text_offset > len(body_text) - 1:
                            text_offset = len(body_text) - 1
                    elif has_end:
                        text_offset = len(body_text) - 1 if body_text else 0
                    else:
                        raise _RequestError("insertPageBreak requires a location or endOfSegmentLocation.")
                    pi, _ = _offset_to_paragraph(paragraphs, text_offset)
                    paragraphs[pi]["paragraph_style"] = {
                        **paragraphs[pi].get("paragraph_style", {}),
                        "pageBreakBefore": True,
                    }
                    replies.append({})

                elif kind == "createParagraphBullets":
                    range_ = payload.get("range") or {}
                    start = range_.get("startIndex")
                    end = range_.get("endIndex")
                    if not isinstance(start, int) or isinstance(start, bool) or \
                            not isinstance(end, int) or isinstance(end, bool):
                        raise _RequestError("createParagraphBullets requires a range.")
                    body_length = _body_length(paragraphs)
                    if start < 1 or end > body_length or start > end:
                        raise _RequestError("createParagraphBullets range is out of bounds.")
                    bullet_preset = payload.get("bulletPreset", "BULLET_DISC_CIRCLE_SQUARE")
                    if bullet_preset not in _BULLET_GLYPHS:
                        raise _RequestError("createParagraphBullets.bulletPreset is not a supported bullet preset.")
                    glyph = _BULLET_GLYPHS[bullet_preset]
                    list_id = f"list_{self.config.next_list_seq}"
                    self.config.next_list_seq += 1
                    ts, te = start - 1, end - 1
                    line_start = 0
                    for p in paragraphs:
                        line_end = line_start + len(p["text"])
                        if te > line_start and ts < line_end + 1:
                            p["bullet"] = {"listId": list_id, "nestingLevel": 0, "glyph": glyph}
                        line_start = line_end + 1
                    if list_id not in lists:
                        lists[list_id] = {"listProperties": {"nestingLevels": []}}
                    replies.append({})

                elif kind == "deleteParagraphBullets":
                    range_ = payload.get("range") or {}
                    start = range_.get("startIndex")
                    end = range_.get("endIndex")
                    if not isinstance(start, int) or isinstance(start, bool) or \
                            not isinstance(end, int) or isinstance(end, bool):
                        raise _RequestError("deleteParagraphBullets requires a range.")
                    body_length = _body_length(paragraphs)
                    if start < 1 or end > body_length or start > end:
                        raise _RequestError("deleteParagraphBullets range is out of bounds.")
                    ts, te = start - 1, end - 1
                    line_start = 0
                    for p in paragraphs:
                        line_end = line_start + len(p["text"])
                        if te > line_start and ts < line_end + 1:
                            p["bullet"] = None
                        line_start = line_end + 1
                    replies.append({})

                else:
                    raise _RequestError(f"Unsupported request member: {kind}.")
        except _RequestError as exc:
            self.config.next_list_seq = saved_list_seq
            return self._bad_request(field=exc.field, description=exc.message)
        except Exception:
            self.config.next_list_seq = saved_list_seq
            return self._bad_request()

        doc.body.content = _rebuild_body_content(paragraphs)
        doc.documentStyle = DocumentStyle(**doc_style)
        doc.lists = {k: ListResource(**v) for k, v in lists.items()}
        doc.revisionId = self._next_rev()
        return {"documentId": document_id, "replies": replies, "writeControl": {}}

    @tool
    def memo_export_pdf(self, document_id: str, mime_type: str = "application/pdf", max_pages: int = 3) -> dict:
        """Render a memo to PDF and compute page count and printability.

        Args:
            document_id: Document to export.
            mime_type: Export format (default application/pdf).
            max_pages: Maximum acceptable page count for printable.

        Returns:
            {documentId, mimeType, pageCount, printable, pdf} with an optional warning.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._not_found()
        if mime_type not in _MEMO_SUPPORTED_MIMES:
            return self._bad_request(field="mimeType", description="Unsupported export mime type.")
        page_count = self._memo_page_count(doc)
        printable = page_count <= max_pages
        result = {
            "documentId": document_id,
            "mimeType": mime_type,
            "pageCount": page_count,
            "printable": printable,
            "pdf": self._fake_pdf(f"{document_id}:{doc.revisionId}:{page_count}"),
        }
        if not printable:
            result["warning"] = {"message": f"Page count {page_count} exceeds max_pages {max_pages}."}
        return result

    # ------------------------------------------------------------------
    # Deck tools (Google Slides v1 + Drive export)
    # ------------------------------------------------------------------

    @tool
    def deck_create(self, title: str) -> dict:
        """Create a new Google Slides presentation.

        Args:
            title: Presentation title.

        Returns:
            The full Presentation with one blank slide and the theme layouts/masters.
        """
        if not isinstance(title, str) or not title.strip():
            return self._bad_request()
        pid = f"1DeckHowellPilot{self.config.next_presentation_seq}"
        self.config.next_presentation_seq += 1
        rev = self._next_rev()
        slide_p = Page(
            objectId="p",
            pageType="SLIDE",
            slideProperties=SlideProperties(layoutObjectId="layout_0"),
            revisionId=rev,
        )
        layouts = self._build_layouts()
        for l in layouts:
            l.revisionId = rev
        pres = Presentation(
            presentationId=pid,
            title=title,
            pageSize=Size(
                width=Dimension(magnitude=12192000.0, unit="EMU"),
                height=Dimension(magnitude=6858000.0, unit="EMU"),
            ),
            revisionId=rev,
            slides=[slide_p],
            layouts=layouts,
            masters=[Page(objectId="MSTR_default", pageType="MASTER", revisionId=rev)],
            notesProperties=NotesProperties(speakerNotesPlaceholderId="speaker_notes"),
        )
        self.config.presentations[pid] = pres
        return pres.model_dump()

    @tool
    def deck_get(self, presentation_id: str) -> dict:
        """Read the full current presentation.

        Args:
            presentation_id: Presentation to read.

        Returns:
            The full Presentation including slides, layouts, masters, and revisionId.
        """
        pres = self.config.presentations.get(presentation_id)
        if pres is None:
            return self._not_found()
        return pres.model_dump()

    @tool
    def deck_update(self, presentation_id: str, requests: list, write_control: dict) -> dict:
        """Apply an atomic batch of edits to a presentation.

        Args:
            presentation_id: Presentation to edit.
            requests: List of Google Slides batchUpdate request objects.
            write_control: Optional dict with required_revision_id.

        Returns:
            {presentationId, replies, writeControl} on success; an API error otherwise.
        """
        pres = self.config.presentations.get(presentation_id)
        if pres is None:
            return self._not_found()
        if write_control and write_control.get("required_revision_id") and \
                write_control.get("required_revision_id") != pres.revisionId:
            return self._bad_request(
                field="writeControl.requiredRevisionId",
                description="The required revision id does not match the current revision.",
            )
        if not isinstance(requests, list):
            return self._bad_request()

        snapshot = pres.model_copy(deep=True)
        replies = []
        saved_slide_seq = self.config.next_slide_seq
        saved_object_seq = self.config.next_object_seq

        try:
            for req in requests:
                if not isinstance(req, dict) or len(req) != 1:
                    raise _RequestError("Each request must contain exactly one member.")
                kind, payload = next(iter(req.items()))
                if not isinstance(payload, dict):
                    raise _RequestError(f"Request {kind} must be an object.")

                if kind == "createSlide":
                    obj_id = payload.get("objectId")
                    auto_id = obj_id is None
                    if auto_id:
                        obj_id = f"slide_{self.config.next_slide_seq}"
                        self.config.next_slide_seq += 1
                    if self._object_id_exists(pres, obj_id):
                        raise _RequestError(f"Duplicate object id: {obj_id}.")
                    insertion_index = payload.get("insertionIndex")
                    if insertion_index is None:
                        insertion_index = len(pres.slides)
                    if not isinstance(insertion_index, int) or isinstance(insertion_index, bool) or \
                            insertion_index < 0 or insertion_index > len(pres.slides):
                        raise _RequestError("createSlide insertionIndex is out of bounds.")
                    ref = payload.get("slideLayoutReference") or {}
                    if not isinstance(ref, dict):
                        raise _RequestError("createSlide slideLayoutReference must be an object.")
                    layout = self._find_layout(
                        pres,
                        layout_id=ref.get("layoutId"),
                        predefined=ref.get("predefinedLayout"),
                    )
                    if layout is None:
                        raise _RequestError("Unknown slide layout in slideLayoutReference.")
                    slide = Page(
                        objectId=obj_id,
                        pageType="SLIDE",
                        slideProperties=SlideProperties(layoutObjectId=layout.objectId),
                        revisionId=pres.revisionId,
                    )
                    mappings = payload.get("placeholderIdMappings") or []
                    for le in layout.pageElements:
                        if le.shape is None or le.shape.placeholder is None:
                            continue
                        ph = le.shape.placeholder
                        mapped_id = None
                        for m in mappings:
                            lp = m.get("layoutPlaceholder") or {}
                            if lp.get("type") == ph.type and lp.get("index") == ph.index:
                                mapped_id = m.get("objectId")
                                break
                        if mapped_id is None:
                            suffix = "" if ph.index == 0 else f"_{ph.index}"
                            mapped_id = f"{obj_id}_{ph.type.lower()}{suffix}"
                        if self._object_id_exists(pres, mapped_id):
                            raise _RequestError(f"Duplicate object id: {mapped_id}.")
                        slide.pageElements.append(PageElement(
                            objectId=mapped_id,
                            size=le.size,
                            transform=le.transform,
                            shape=Shape(
                                shapeType="TEXT_BOX",
                                placeholder=Placeholder(type=ph.type, index=ph.index, parentObjectId=layout.objectId),
                                text=TextContent(textElements=[]),
                            ),
                        ))
                    pres.slides.insert(insertion_index, slide)
                    replies.append({"createSlide": {"objectId": obj_id}})

                elif kind == "createShape":
                    obj_id = payload.get("objectId")
                    if obj_id is None:
                        obj_id = f"shape_{self.config.next_object_seq}"
                        self.config.next_object_seq += 1
                    if self._object_id_exists(pres, obj_id):
                        raise _RequestError(f"Duplicate object id: {obj_id}.")
                    shape_type = payload.get("shapeType", "TEXT_BOX")
                    if shape_type not in _LEGAL_SHAPE_TYPES:
                        raise _RequestError(f"createShape.shapeType is not a legal shape type: {shape_type}.")
                    size_data = payload.get("size") or {
                        "width": {"magnitude": 2000000.0, "unit": "EMU"},
                        "height": {"magnitude": 2000000.0, "unit": "EMU"},
                    }
                    transform_data = payload.get("transform") or {
                        "scaleX": 1.0, "scaleY": 1.0, "shearX": 0.0, "shearY": 0.0,
                        "translateX": 0.0, "translateY": 0.0, "unit": "EMU",
                    }
                    shape_props_data = payload.get("shapeProperties")
                    element = PageElement(
                        objectId=obj_id,
                        size=Size(**size_data),
                        transform=AffineTransform(**transform_data),
                        shape=Shape(
                            shapeType=shape_type,
                            shapeProperties=ShapeProperties(**shape_props_data) if shape_props_data else None,
                            text=TextContent(textElements=[]),
                        ),
                    )
                    pres.slides[-1].pageElements.append(element)
                    replies.append({"createShape": {"objectId": obj_id}})

                elif kind == "createTable":
                    obj_id = payload.get("objectId")
                    if obj_id is None:
                        obj_id = f"table_{self.config.next_object_seq}"
                        self.config.next_object_seq += 1
                    if self._object_id_exists(pres, obj_id):
                        raise _RequestError(f"Duplicate object id: {obj_id}.")
                    rows = payload.get("rows")
                    columns = payload.get("columns")
                    if not isinstance(rows, int) or isinstance(rows, bool) or rows < 1 or \
                            not isinstance(columns, int) or isinstance(columns, bool) or columns < 1:
                        raise _RequestError("createTable requires positive rows and columns.")
                    size_data = payload.get("size") or {
                        "width": {"magnitude": 9000000.0, "unit": "EMU"},
                        "height": {"magnitude": 3000000.0, "unit": "EMU"},
                    }
                    transform_data = payload.get("transform")
                    element = PageElement(
                        objectId=obj_id,
                        size=Size(**size_data),
                        transform=AffineTransform(**transform_data) if transform_data else None,
                        table=self._build_table(rows, columns),
                    )
                    pres.slides[-1].pageElements.append(element)
                    replies.append({"createTable": {"objectId": obj_id}})

                elif kind == "createLine":
                    obj_id = payload.get("objectId")
                    if obj_id is None:
                        obj_id = f"line_{self.config.next_object_seq}"
                        self.config.next_object_seq += 1
                    if self._object_id_exists(pres, obj_id):
                        raise _RequestError(f"Duplicate object id: {obj_id}.")
                    category = payload.get("category", "STRAIGHT")
                    line_props_data = payload.get("lineProperties")
                    element = PageElement(
                        objectId=obj_id,
                        line=Line(
                            category=category,
                            lineProperties=LineProperties(**line_props_data) if line_props_data else None,
                        ),
                    )
                    pres.slides[-1].pageElements.append(element)
                    replies.append({})

                elif kind == "insertText":
                    obj_id = payload.get("objectId")
                    cell_location = payload.get("cellLocation")
                    insertion_index = payload.get("insertionIndex", 0)
                    text = payload.get("text", "")
                    if not isinstance(text, str):
                        raise _RequestError("insertText.text must be a string.")
                    text = _strip_control(text)
                    tc = self._find_text_content(pres, obj_id, cell_location)
                    if tc is None:
                        raise _RequestError("insertText target object or cell not found.")
                    if not isinstance(insertion_index, int) or isinstance(insertion_index, bool):
                        raise _RequestError("insertText insertionIndex must be an integer.")
                    internal = _tc_to_internal(tc)
                    _slides_insert(internal, insertion_index, text)
                    tc.textElements = _tc_from_internal(internal["text"], internal["runs"], internal["paragraphs"])
                    replies.append({})

                elif kind == "deleteText":
                    obj_id = payload.get("objectId")
                    cell_location = payload.get("cellLocation")
                    tc = self._find_text_content(pres, obj_id, cell_location)
                    if tc is None:
                        raise _RequestError("deleteText target object or cell not found.")
                    internal = _tc_to_internal(tc)
                    start, end = self._resolve_text_range(len(internal["text"]), payload.get("textRange"))
                    _slides_delete(internal, start, end)
                    tc.textElements = _tc_from_internal(internal["text"], internal["runs"], internal["paragraphs"])
                    replies.append({})

                elif kind == "replaceAllText":
                    contains = payload.get("containsText") or {}
                    old = contains.get("text")
                    if not isinstance(old, str) or not old:
                        raise _RequestError("replaceAllText.containsText.text must be a non-empty string.")
                    new = payload.get("replaceText")
                    if not isinstance(new, str):
                        raise _RequestError("replaceAllText.replaceText must be a string.")
                    match_case = bool(contains.get("matchCase", False))
                    page_ids = payload.get("pageObjectIds")
                    if page_ids is not None:
                        if not isinstance(page_ids, list):
                            raise _RequestError("replaceAllText.pageObjectIds must be a list.")
                        targets = []
                        for pid in page_ids:
                            slide = self._find_slide(pres, pid)
                            if slide is None:
                                raise _RequestError(f"Unknown page in pageObjectIds: {pid}.")
                            targets.append(slide)
                    else:
                        targets = list(pres.slides)
                    count = 0
                    for slide in targets:
                        for el in slide.pageElements:
                            count += self._replace_in_element(el, old, new, match_case)
                            if el.groupedObjects is not None:
                                for child in el.groupedObjects.children:
                                    count += self._replace_in_element(child, old, new, match_case)
                    replies.append({"replaceAllText": {"occurrencesChanged": count}})

                elif kind == "insertTableRows":
                    table, _ = self._find_table(pres, payload.get("tableObjectId"))
                    if table is None:
                        raise _RequestError("insertTableRows target table not found.")
                    cell_location = payload.get("cellLocation") or {}
                    row_index = cell_location.get("rowIndex", 0)
                    number = payload.get("number", 1)
                    insert_below = payload.get("insertBelow", True)
                    if not isinstance(row_index, int) or isinstance(row_index, bool) or row_index < 0 or row_index >= table.rows:
                        raise _RequestError("insertTableRows rowIndex is out of bounds.")
                    if not isinstance(number, int) or isinstance(number, bool) or number < 1:
                        raise _RequestError("insertTableRows number must be positive.")
                    insert_at = row_index + 1 if insert_below else row_index
                    for k in range(number):
                        new_row = TableRow(tableCells=[
                            TableCell(location=TableCellLocation(rowIndex=insert_at + k, columnIndex=c), text=TextContent(textElements=[]))
                            for c in range(table.columns)
                        ])
                        table.tableRows.insert(insert_at + k, new_row)
                        table.rows += 1
                    self._renumber_positions(table)
                    replies.append({})

                elif kind == "insertTableColumns":
                    table, _ = self._find_table(pres, payload.get("tableObjectId"))
                    if table is None:
                        raise _RequestError("insertTableColumns target table not found.")
                    cell_location = payload.get("cellLocation") or {}
                    col_index = cell_location.get("columnIndex", 0)
                    number = payload.get("number", 1)
                    insert_right = payload.get("insertRight", True)
                    if not isinstance(col_index, int) or isinstance(col_index, bool) or col_index < 0 or col_index >= table.columns:
                        raise _RequestError("insertTableColumns columnIndex is out of bounds.")
                    if not isinstance(number, int) or isinstance(number, bool) or number < 1:
                        raise _RequestError("insertTableColumns number must be positive.")
                    insert_at = col_index + 1 if insert_right else col_index
                    for row in table.tableRows:
                        for k in range(number):
                            row.tableCells.insert(insert_at + k, TableCell(text=TextContent(textElements=[])))
                    table.columns += number
                    self._renumber_positions(table)
                    replies.append({})

                elif kind == "deleteTableRow":
                    table, _ = self._find_table(pres, payload.get("tableObjectId"))
                    if table is None:
                        raise _RequestError("deleteTableRow target table not found.")
                    cell_location = payload.get("cellLocation") or {}
                    row_index = cell_location.get("rowIndex", 0)
                    if not isinstance(row_index, int) or isinstance(row_index, bool) or row_index < 0 or row_index >= table.rows:
                        raise _RequestError("deleteTableRow rowIndex is out of bounds.")
                    if table.rows <= 1:
                        raise _RequestError("Cannot delete the last row of a table.")
                    del table.tableRows[row_index]
                    table.rows -= 1
                    self._renumber_positions(table)
                    replies.append({})

                elif kind == "deleteTableColumn":
                    table, _ = self._find_table(pres, payload.get("tableObjectId"))
                    if table is None:
                        raise _RequestError("deleteTableColumn target table not found.")
                    cell_location = payload.get("cellLocation") or {}
                    col_index = cell_location.get("columnIndex", 0)
                    if not isinstance(col_index, int) or isinstance(col_index, bool) or col_index < 0 or col_index >= table.columns:
                        raise _RequestError("deleteTableColumn columnIndex is out of bounds.")
                    if table.columns <= 1:
                        raise _RequestError("Cannot delete the last column of a table.")
                    for row in table.tableRows:
                        del row.tableCells[col_index]
                    table.columns -= 1
                    self._renumber_positions(table)
                    replies.append({})

                elif kind == "mergeTableCells":
                    table, _ = self._find_table(pres, payload.get("tableObjectId"))
                    if table is None:
                        raise _RequestError("mergeTableCells target table not found.")
                    range_ = payload.get("range") or {}
                    loc = range_.get("location") or {}
                    row = loc.get("rowIndex", 0)
                    col = loc.get("columnIndex", 0)
                    row_span = range_.get("rowSpan", 1)
                    col_span = range_.get("columnSpan", 1)
                    if row < 0 or col < 0 or row + row_span > table.rows or col + col_span > table.columns or row_span < 1 or col_span < 1:
                        raise _RequestError("mergeTableCells range is out of bounds.")
                    if row_span == 1 and col_span == 1:
                        replies.append({})
                        continue
                    texts = []
                    for r in range(row, row + row_span):
                        for c in range(col, col + col_span):
                            cell = self._table_cell_at(table, r, c)
                            if cell is not None and cell.text is not None:
                                texts.append("".join(
                                    te.textRun.content for te in cell.text.textElements if te.textRun is not None
                                ))
                    merged_text = "\n".join(t for t in texts if t)
                    top = self._table_cell_at(table, row, col)
                    if top is None:
                        top = TableCell(location=TableCellLocation(rowIndex=row, columnIndex=col), text=TextContent(textElements=[]))
                        self._table_cell_set(table, row, col, top)
                    top.text = TextContent(textElements=_tc_from_internal(
                        merged_text,
                        [{"content": merged_text, "style": {}}] if merged_text else [],
                        [{"start": 0, "style": {}, "bullet": None}],
                    ))
                    if top.tableCellProperties is None:
                        top.tableCellProperties = TableCellProperties()
                    top.tableCellProperties.rowSpan = row_span
                    top.tableCellProperties.columnSpan = col_span
                    for r in range(row, row + row_span):
                        for c in range(col, col + col_span):
                            if r == row and c == col:
                                continue
                            self._table_cell_remove(table, r, c)
                    replies.append({})

                elif kind == "unmergeTableCells":
                    table, _ = self._find_table(pres, payload.get("tableObjectId"))
                    if table is None:
                        raise _RequestError("unmergeTableCells target table not found.")
                    range_ = payload.get("range") or {}
                    loc = range_.get("location") or {}
                    row = loc.get("rowIndex", 0)
                    col = loc.get("columnIndex", 0)
                    row_span = range_.get("rowSpan", 1)
                    col_span = range_.get("columnSpan", 1)
                    if row < 0 or col < 0 or row + row_span > table.rows or col + col_span > table.columns or row_span < 1 or col_span < 1:
                        raise _RequestError("unmergeTableCells range is out of bounds.")
                    for r in range(row, row + row_span):
                        for c in range(col, col + col_span):
                            if self._table_cell_at(table, r, c) is None:
                                self._table_cell_set(table, r, c, TableCell(
                                    location=TableCellLocation(rowIndex=r, columnIndex=c),
                                    text=TextContent(textElements=[]),
                                ))
                    top = self._table_cell_at(table, row, col)
                    if top is not None and top.tableCellProperties is not None:
                        top.tableCellProperties.rowSpan = None
                        top.tableCellProperties.columnSpan = None
                    replies.append({})

                elif kind == "updateTableCellProperties":
                    table, _ = self._find_table(pres, payload.get("tableObjectId"))
                    if table is None:
                        raise _RequestError("updateTableCellProperties target table not found.")
                    cell_location = payload.get("cellLocation") or {}
                    row = cell_location.get("rowIndex", 0)
                    col = cell_location.get("columnIndex", 0)
                    cell = self._table_cell_at(table, row, col)
                    if cell is None:
                        raise _RequestError("updateTableCellProperties cell not found.")
                    fields = payload.get("fields", "")
                    props = payload.get("tableCellProperties") or {}
                    if "verticalAlignment" in props and props["verticalAlignment"] not in ("TOP", "MIDDLE", "BOTTOM"):
                        raise _RequestError("updateTableCellProperties.verticalAlignment must be one of TOP, MIDDLE, BOTTOM.")
                    if cell.tableCellProperties is None:
                        cell.tableCellProperties = TableCellProperties()
                    self._apply_fields_to_model(cell.tableCellProperties, fields, props)
                    replies.append({})

                elif kind == "updateTextStyle":
                    obj_id = payload.get("objectId")
                    cell_location = payload.get("cellLocation")
                    tc = self._find_text_content(pres, obj_id, cell_location)
                    if tc is None:
                        raise _RequestError("updateTextStyle target object or cell not found.")
                    fields = payload.get("fields", "")
                    style = payload.get("style") or {}
                    field_set = _fields_set(fields, style)
                    style_fields = {k: v for k, v in style.items() if k in field_set}
                    internal = _tc_to_internal(tc)
                    start, end = self._resolve_text_range(len(internal["text"]), payload.get("textRange"))
                    _slides_apply_text_style(internal, start, end, style_fields)
                    tc.textElements = _tc_from_internal(internal["text"], internal["runs"], internal["paragraphs"])
                    replies.append({})

                elif kind == "updateParagraphStyle":
                    obj_id = payload.get("objectId")
                    cell_location = payload.get("cellLocation")
                    tc = self._find_text_content(pres, obj_id, cell_location)
                    if tc is None:
                        raise _RequestError("updateParagraphStyle target object or cell not found.")
                    fields = payload.get("fields", "")
                    style = payload.get("style") or {}
                    field_set = _fields_set(fields, style)
                    style_fields = {k: v for k, v in style.items() if k in field_set}
                    internal = _tc_to_internal(tc)
                    start, end = self._resolve_text_range(len(internal["text"]), payload.get("textRange"))
                    _slides_apply_paragraph_style(internal, start, end, style_fields)
                    tc.textElements = _tc_from_internal(internal["text"], internal["runs"], internal["paragraphs"])
                    replies.append({})

                elif kind == "updateShapeProperties":
                    obj_id = payload.get("objectId")
                    _, _, element = self._find_page_element(pres, obj_id)
                    if element is None or element.shape is None:
                        raise _RequestError("updateShapeProperties target shape not found.")
                    if element.shape.shapeProperties is None:
                        element.shape.shapeProperties = ShapeProperties()
                    self._apply_fields_to_model(element.shape.shapeProperties, payload.get("fields", ""), payload.get("shapeProperties") or {})
                    replies.append({})

                elif kind == "updateLineProperties":
                    obj_id = payload.get("objectId")
                    _, _, element = self._find_page_element(pres, obj_id)
                    if element is None or element.line is None:
                        raise _RequestError("updateLineProperties target line not found.")
                    if element.line.lineProperties is None:
                        element.line.lineProperties = LineProperties()
                    self._apply_fields_to_model(element.line.lineProperties, payload.get("fields", ""), payload.get("lineProperties") or {})
                    replies.append({})

                elif kind == "updatePageElementTransform":
                    obj_id = payload.get("objectId")
                    _, _, element = self._find_page_element(pres, obj_id)
                    if element is None:
                        raise _RequestError("updatePageElementTransform target not found.")
                    apply_mode = payload.get("applyMode", "ABSOLUTE")
                    transform_data = payload.get("transform") or {}
                    if apply_mode == "ABSOLUTE":
                        element.transform = AffineTransform(**transform_data)
                    elif apply_mode == "RELATIVE":
                        cur = element.transform or AffineTransform()
                        element.transform = AffineTransform(
                            scaleX=cur.scaleX * transform_data.get("scaleX", 1.0),
                            scaleY=cur.scaleY * transform_data.get("scaleY", 1.0),
                            shearX=cur.shearX + transform_data.get("shearX", 0.0),
                            shearY=cur.shearY + transform_data.get("shearY", 0.0),
                            translateX=cur.translateX + transform_data.get("translateX", 0.0),
                            translateY=cur.translateY + transform_data.get("translateY", 0.0),
                            unit="EMU",
                        )
                    else:
                        raise _RequestError("updatePageElementTransform applyMode must be ABSOLUTE or RELATIVE.")
                    replies.append({})

                elif kind == "updatePageProperties":
                    obj_id = payload.get("objectId")
                    slide = self._find_slide(pres, obj_id)
                    if slide is None:
                        raise _RequestError("updatePageProperties target page not found.")
                    if slide.pageProperties is None:
                        slide.pageProperties = PageProperties()
                    self._apply_fields_to_model(slide.pageProperties, payload.get("fields", ""), payload.get("pageProperties") or {})
                    replies.append({})

                elif kind == "updateSlideProperties":
                    obj_id = payload.get("objectId")
                    slide = self._find_slide(pres, obj_id)
                    if slide is None:
                        raise _RequestError("updateSlideProperties target slide not found.")
                    slide_props_data = payload.get("slideProperties") or {}
                    if "layoutObjectId" in slide_props_data and slide_props_data["layoutObjectId"] is not None:
                        layout = self._find_layout(pres, layout_id=slide_props_data["layoutObjectId"])
                        if layout is None:
                            raise _RequestError("updateSlideProperties references an unknown layout.")
                    if slide.slideProperties is None:
                        slide.slideProperties = SlideProperties()
                    self._apply_fields_to_model(slide.slideProperties, payload.get("fields", ""), slide_props_data)
                    replies.append({})

                elif kind == "deleteObject":
                    obj_id = payload.get("objectId")
                    if any(l.objectId == obj_id for l in pres.layouts) or any(m.objectId == obj_id for m in pres.masters):
                        raise _RequestError("Layouts and masters are read-only and cannot be deleted.")
                    slide = self._find_slide(pres, obj_id)
                    if slide is not None:
                        if len(pres.slides) <= 1:
                            raise _RequestError("Cannot delete the last slide of a presentation.")
                        pres.slides = [s for s in pres.slides if s.objectId != obj_id]
                        replies.append({})
                        continue
                    slide_host, idx, element = self._find_page_element(pres, obj_id)
                    if element is None:
                        raise _RequestError("deleteObject target not found.")
                    if isinstance(idx, tuple):
                        group_el = slide_host.pageElements[idx[1]]
                        del group_el.groupedObjects.children[idx[2]]
                    else:
                        del slide_host.pageElements[idx]
                    replies.append({})

                elif kind == "duplicateObject":
                    obj_id = payload.get("objectId")
                    object_ids_map = payload.get("objectIds") or {}
                    if not isinstance(object_ids_map, dict):
                        raise _RequestError("duplicateObject objectIds must be a map.")
                    slide = self._find_slide(pres, obj_id)
                    if slide is not None:
                        new_id = object_ids_map.get(obj_id) or f"slide_{self.config.next_slide_seq}"
                        if new_id == obj_id:
                            new_id = f"slide_{self.config.next_slide_seq}"
                        if self._object_id_exists(pres, new_id):
                            raise _RequestError(f"Duplicate object id: {new_id}.")
                        if object_ids_map.get(obj_id) is None:
                            self.config.next_slide_seq += 1
                        new_slide = slide.model_copy(deep=True)
                        new_slide.objectId = new_id
                        for el in new_slide.pageElements:
                            old_el = el.objectId
                            mapped = object_ids_map.get(old_el)
                            if mapped:
                                el.objectId = mapped
                            else:
                                el.objectId = f"shape_{self.config.next_object_seq}"
                                self.config.next_object_seq += 1
                        insertion_index = payload.get("insertionIndex")
                        if insertion_index is None or not isinstance(insertion_index, int) or isinstance(insertion_index, bool) or insertion_index < 0 or insertion_index > len(pres.slides):
                            insertion_index = len(pres.slides)
                        pres.slides.insert(insertion_index, new_slide)
                        replies.append({"duplicateObject": {"objectId": new_id}})
                        continue
                    host_slide, _, element = self._find_page_element(pres, obj_id)
                    if element is None:
                        raise _RequestError("duplicateObject target not found.")
                    new_id = object_ids_map.get(obj_id) or f"shape_{self.config.next_object_seq}"
                    if new_id == obj_id:
                        new_id = f"shape_{self.config.next_object_seq}"
                    if self._object_id_exists(pres, new_id):
                        raise _RequestError(f"Duplicate object id: {new_id}.")
                    if object_ids_map.get(obj_id) is None:
                        self.config.next_object_seq += 1
                    d = element.model_dump()
                    d["objectId"] = new_id
                    new_element = PageElement(**d)
                    host_slide.pageElements.append(new_element)
                    replies.append({"duplicateObject": {"objectId": new_id}})

                elif kind == "groupObjects":
                    children_ids = payload.get("childrenObjectIds") or []
                    group_id = payload.get("objectId")
                    if not isinstance(children_ids, list) or not children_ids:
                        raise _RequestError("groupObjects requires childrenObjectIds.")
                    if group_id and self._object_id_exists(pres, group_id):
                        raise _RequestError(f"Duplicate object id: {group_id}.")
                    if not group_id:
                        group_id = f"group_{self.config.next_object_seq}"
                        self.config.next_object_seq += 1
                    host = None
                    for s in pres.slides:
                        ids = {el.objectId for el in s.pageElements}
                        if all(cid in ids for cid in children_ids):
                            host = s
                            break
                    if host is None:
                        raise _RequestError("groupObjects children must be on the same slide.")
                    children = []
                    for cid in children_ids:
                        for i, el in enumerate(host.pageElements):
                            if el.objectId == cid:
                                children.append(el)
                                del host.pageElements[i]
                                break
                    host.pageElements.append(PageElement(
                        objectId=group_id,
                        groupedObjects=Group(children=children, childrenObjectIds=children_ids),
                    ))
                    replies.append({})

                elif kind == "ungroupObjects":
                    group_id = payload.get("objectId")
                    slide, idx, element = self._find_page_element(pres, group_id)
                    if element is None or element.groupedObjects is None:
                        raise _RequestError("ungroupObjects target is not a group.")
                    if isinstance(idx, tuple):
                        raise _RequestError("Cannot ungroup a nested group.")
                    children = element.groupedObjects.children
                    slide.pageElements[idx:idx + 1] = list(children)
                    replies.append({})

                elif kind == "updatePageElementAltText":
                    obj_id = payload.get("objectId")
                    _, _, element = self._find_page_element(pres, obj_id)
                    if element is None:
                        raise _RequestError("updatePageElementAltText target not found.")
                    if "title" in payload:
                        element.title = payload.get("title")
                    if "description" in payload:
                        element.description = payload.get("description")
                    replies.append({})

                else:
                    raise _RequestError(f"Unsupported request member: {kind}.")
        except _RequestError as exc:
            self.config.presentations[presentation_id] = snapshot
            self.config.next_slide_seq = saved_slide_seq
            self.config.next_object_seq = saved_object_seq
            return self._bad_request(field=exc.field, description=exc.message)
        except Exception:
            self.config.presentations[presentation_id] = snapshot
            self.config.next_slide_seq = saved_slide_seq
            self.config.next_object_seq = saved_object_seq
            return self._bad_request()

        new_rev = self._next_rev()
        pres.revisionId = new_rev
        for slide in pres.slides:
            slide.revisionId = new_rev
        return {
            "presentationId": presentation_id,
            "replies": replies,
            "writeControl": {"requiredRevisionId": new_rev},
        }

    @tool
    def deck_get_slide(self, presentation_id: str, page_object_id: str) -> dict:
        """Read one slide's full object model.

        Args:
            presentation_id: Presentation containing the slide.
            page_object_id: Slide object id.

        Returns:
            The Page with full pageElements/text object model.
        """
        pres = self.config.presentations.get(presentation_id)
        if pres is None:
            return self._not_found()
        slide = self._find_slide(pres, page_object_id)
        if slide is None:
            return self._not_found()
        return slide.model_dump()

    @tool
    def deck_get_thumbnail(self, presentation_id: str, page_object_id: str, thumbnail_size: str = "LARGE", mime_type: str = "PNG") -> dict:
        """Render a raster thumbnail of a slide.

        Args:
            presentation_id: Presentation containing the slide.
            page_object_id: Slide object id.
            thumbnail_size: LARGE, MEDIUM, or SMALL.
            mime_type: PNG or JPEG.

        Returns:
            {contentUrl, contentType, width, height}.
        """
        pres = self.config.presentations.get(presentation_id)
        if pres is None:
            return self._not_found()
        if self._find_slide(pres, page_object_id) is None:
            return self._not_found()
        sizes = {"LARGE": (1600, 900), "MEDIUM": (800, 450), "SMALL": (320, 180)}
        if thumbnail_size not in sizes:
            return self._bad_request(field="thumbnailSize", description="Invalid thumbnail size.")
        if mime_type not in ("PNG", "JPEG"):
            return self._bad_request(field="mimeType", description="Invalid thumbnail mime type.")
        width, height = sizes[thumbnail_size]
        content_type = "image/png" if mime_type == "PNG" else "image/jpeg"
        content_url = (
            f"https://slides.googleapis.com/v1/presentations/{presentation_id}/pages/{page_object_id}"
            f"/thumbnail?thumbnailProperties.mimeType={mime_type}&thumbnailProperties.thumbnailSize={thumbnail_size}"
            f"&access_token=..."
        )
        return {"contentUrl": content_url, "contentType": content_type, "width": width, "height": height}

    @tool
    def deck_export_pdf(self, presentation_id: str, mime_type: str = "application/pdf", max_pages: int = 12) -> dict:
        """Render the deck to PDF and compute page/slide counts and printability.

        Args:
            presentation_id: Presentation to export.
            mime_type: Export format (default application/pdf).
            max_pages: Maximum acceptable page count for printable.

        Returns:
            {presentationId, mimeType, pageCount, slideCount, printable, pdf}.
        """
        pres = self.config.presentations.get(presentation_id)
        if pres is None:
            return self._not_found()
        if mime_type not in _DECK_SUPPORTED_MIMES:
            return self._bad_request(field="mimeType", description="Unsupported export mime type.")
        slide_count = len(pres.slides)
        page_count = slide_count
        printable = page_count <= max_pages
        result = {
            "presentationId": presentation_id,
            "mimeType": mime_type,
            "pageCount": page_count,
            "slideCount": slide_count,
            "printable": printable,
            "pdf": self._fake_pdf(f"{presentation_id}:{pres.revisionId}:{page_count}"),
        }
        if not printable:
            result["warning"] = {"message": f"Page count {page_count} exceeds max_pages {max_pages}."}
        return result

    # ------------------------------------------------------------------
    # Proposal tracker (app layer)
    # ------------------------------------------------------------------

    @tool
    def proposal_create(self, title: str, memo_document_id: Optional[str] = None, presentation_id: Optional[str] = None) -> dict:
        """Create a Proposal that links a memo and deck and starts in draft.

        Args:
            title: Unique Proposal title.
            memo_document_id: Optional existing Document id to link.
            presentation_id: Optional existing Presentation id to link.

        Returns:
            The created Proposal with computed readiness.
        """
        if not isinstance(title, str) or not title.strip():
            return {"error": {"code": "validation_error", "message": "Title is required."}}
        if any(p.title == title for p in self.config.proposals.values()):
            return {"error": {"code": "conflict", "message": "A proposal with this title already exists."}}
        if memo_document_id is not None and memo_document_id not in self.config.documents:
            return {"error": {"code": "not_found", "message": "Memo document not found."}}
        if presentation_id is not None and presentation_id not in self.config.presentations:
            return {"error": {"code": "not_found", "message": "Presentation not found."}}
        pid = self._next_proposal_id(title)
        now = self.config.current_time
        prop = Proposal(
            id=pid,
            title=title,
            status="draft",
            memo_document_id=memo_document_id,
            presentation_id=presentation_id,
            readiness=Readiness(),
            created_at=now,
            updated_at=now,
        )
        self.config.proposals[pid] = prop
        self._advance_time()
        return self._proposal_with_readiness(prop)

    @tool
    def proposal_get(self, proposal_id: str) -> dict:
        """Return a Proposal with readiness recomputed from the live linked artifacts.

        Args:
            proposal_id: Proposal id.

        Returns:
            The Proposal with current computed readiness.
        """
        prop = self.config.proposals.get(proposal_id)
        if prop is None:
            return {"error": {"code": "not_found", "message": "Proposal not found."}}
        return self._proposal_with_readiness(prop)

    @tool
    def proposal_update(self, proposal_id: str, memo_document_id: Optional[str] = None, presentation_id: Optional[str] = None, status: Optional[str] = None) -> dict:
        """Update a Proposal's artifact links or advance its status.

        Args:
            proposal_id: Proposal id to update.
            memo_document_id: Optional Document id to assign.
            presentation_id: Optional Presentation id to assign.
            status: Optional target status: draft, review, approved, or submitted.

        Returns:
            The updated Proposal with recomputed readiness.
        """
        prop = self.config.proposals.get(proposal_id)
        if prop is None:
            return {"error": {"code": "not_found", "message": "Proposal not found."}}
        if memo_document_id is not None and memo_document_id not in self.config.documents:
            return {"error": {"code": "not_found", "message": "Memo document not found."}}
        if presentation_id is not None and presentation_id not in self.config.presentations:
            return {"error": {"code": "not_found", "message": "Presentation not found."}}
        if status is not None and status not in ("draft", "review", "approved", "submitted"):
            return {"error": {"code": "validation_error", "message": f"Invalid status: {status}."}}

        changed = False
        if memo_document_id is not None and memo_document_id != prop.memo_document_id:
            prop.memo_document_id = memo_document_id
            changed = True
        if presentation_id is not None and presentation_id != prop.presentation_id:
            prop.presentation_id = presentation_id
            changed = True
        if status is not None and status != prop.status:
            error_msg = self._allowed_transition(prop.status, status, prop)
            if error_msg is not None:
                return {"error": {"code": "state_error", "message": error_msg}}
            prop.status = status
            changed = True

        if changed:
            prop.updated_at = self.config.current_time
            self._advance_time()
        return self._proposal_with_readiness(prop)

    # ------------------------------------------------------------------
    # Reference data tools
    # ------------------------------------------------------------------

    @tool
    def get_pilot_gaps(self) -> dict:
        """Return the three seeded site gaps.

        Args:
            None.

        Returns:
            The three gap records with id, site, title, description, evidence, and code refs.
        """
        return {k: [dict(v) for v in vals] for k, vals in _PILOT_GAPS.items()}

    @tool
    def get_pilot_cost(self) -> dict:
        """Return the seeded 10-line pilot cost build-up.

        Args:
            None.

        Returns:
            line_items and the computed total.
        """
        return {
            "total": _PILOT_COST["total"],
            "line_items": [dict(v) for v in _PILOT_COST["line_items"]],
        }

    @tool
    def get_funding_sources(self) -> dict:
        """Return the seeded funding sources and summary.

        Args:
            None.

        Returns:
            funding_sources, funded_total, requested_total, and gap.
        """
        return {
            "funding_sources": [dict(v) for v in _FUNDING["funding_sources"]],
            "funded_total": _FUNDING["funded_total"],
            "requested_total": _FUNDING["requested_total"],
            "gap": _FUNDING["gap"],
        }

    @tool
    def get_success_metrics(self) -> dict:
        """Return the seeded six baseline-to-target success metrics.

        Args:
            None.

        Returns:
            The six metric rows.
        """
        return {"metrics": [dict(v) for v in _METRICS["metrics"]]}

    @tool
    def memo_template_get(self) -> dict:
        """Return the standard memo skeleton.

        Args:
            None.

        Returns:
            The header block and six body sections with guidance and placeholder tokens.
        """
        return {
            "header": dict(_MEMO_TEMPLATE["header"]),
            "sections": [
                {
                    "id": s["id"],
                    "heading": s["heading"],
                    "guidance": s["guidance"],
                    "placeholders": list(s["placeholders"]),
                }
                for s in _MEMO_TEMPLATE["sections"]
            ],
        }

    @tool
    def list_slide_layouts(self) -> dict:
        """Return the 11 predefined slide layouts of the seeded theme.

        Args:
            None.

        Returns:
            Each predefined layout with its layout id, display name, and placeholders.
        """
        layouts = []
        for i, (predef, display, placeholders) in enumerate(_LAYOUT_DEFS):
            ph_list = []
            for ptype, pindex in placeholders:
                obj_id = f"layout_{i}_{ptype.lower()}" + ("" if pindex == 0 else f"_{pindex}")
                ph_list.append({"type": ptype, "index": pindex, "objectId": obj_id})
            layouts.append({
                "predefinedLayout": predef,
                "layoutId": f"layout_{i}",
                "displayName": display,
                "placeholders": ph_list,
            })
        return {"layouts": layouts}


TOOL_CLASS = HowellPilotProposalWorkspace
