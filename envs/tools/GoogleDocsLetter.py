"""Google Docs letter drafting environment.

Reproduces the Google Docs REST API v1 (documents.create, documents.get,
documents.batchUpdate) plus Google Drive files.export (PDF) so an agent can
draft, format, inspect, and print a one-page letter of interest.
"""

import base64
import math
import re
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, ValidationError, model_validator

from src.utils.decorator import tool

SECTION_SENTINEL = "\x00"
PAGEBREAK_SENTINEL = "\uE000"

REQUEST_MEMBERS = (
    "insertText",
    "deleteContentRange",
    "replaceAllText",
    "updateTextStyle",
    "updateParagraphStyle",
    "updateDocumentStyle",
    "insertPageBreak",
    "createParagraphBullets",
    "deleteParagraphBullets",
)

TEXT_STYLE_FIELDS = [
    "bold", "italic", "underline", "strikethrough", "smallCaps",
    "foregroundColor", "backgroundColor", "fontSize", "weightedFontFamily",
    "baselineOffset",
]

PARAGRAPH_STYLE_FIELDS = [
    "namedStyleType", "alignment", "direction", "spacingMode", "spaceAbove",
    "spaceBelow", "indentFirstLine", "indentStart", "indentEnd", "lineSpacing",
    "keepLinesTogether", "keepWithNext", "avoidWidowAndOrphan",
    "pageBreakBefore", "headingId",
]

DOCUMENT_STYLE_FIELDS = [
    "pageSize", "marginTop", "marginBottom", "marginLeft", "marginRight",
    "pageNumberStart", "marginHeader", "marginFooter",
    "useCustomHeaderFooterMargins", "background",
]

EXPORT_MIME_TYPES = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.oasis.opendocument.text",
    "application/rtf",
    "text/plain",
    "application/zip",
    "application/epub+zip",
    "text/markdown",
}

BULLET_GLYPHS = {
    "BULLET_DISC_CIRCLE_SQUARE": "\u2022",
    "BULLET_DIAMONDX_ARROW3D_SQUARE": "\u2756",
    "BULLET_CHECKBOX": "\u2610",
    "BULLET_ARROW_DIAMOND_DISC": "\u27A2",
    "BULLET_STAR_CIRCLE_SQUARE": "\u2726",
    "BULLET_ARROW3D_CIRCLE_SQUARE": "\u27A4",
    "BULLET_LEFTTRIANGLE_DIAMOND_DISC": "\u25C4",
    "BULLET_DIAMONDX_HOLLOWDIAMOND_SQUARE": "\u25C7",
    "BULLET_DIAMOND_CIRCLE_SQUARE": "\u25C6",
    "NUMBERED_DECIMAL_ALPHA_ROMAN": "1.",
    "NUMBERED_DECIMAL_ALPHA_ROMAN_PARENS": "1)",
    "NUMBERED_DECIMAL_NESTED": "1.",
    "NUMBERED_UPPERALPHA_ALPHA_ROMAN": "A.",
    "NUMBERED_UPPERROMAN_UPPERALPHA_DECIMAL": "I.",
    "NUMBERED_ZERODECIMAL_ALPHA_ROMAN": "0.",
}

MSG_400 = "Request contains an invalid argument."
MSG_404 = "Requested entity was not found."
MSG_403 = "The caller does not have permission"


# ---------------------------------------------------------------------------
# Deterministic string / index helpers (UTF-16 code-unit model)
# ---------------------------------------------------------------------------

def _to_units(text: str) -> List[str]:
    """Split a Python string into UTF-16 code units (1-element strings)."""
    try:
        encoded = text.encode("utf-16-le")
    except UnicodeEncodeError:
        # Drop lone surrogates (invalid UTF-16) deterministically.
        cleaned = "".join(ch for ch in text if not (0xD800 <= ord(ch) <= 0xDFFF))
        encoded = cleaned.encode("utf-16-le")
    return [encoded[i:i + 2].decode("utf-16-le") for i in range(0, len(encoded), 2)]


def _is_control(ch: str) -> bool:
    o = ord(ch)
    return (0x0000 <= o <= 0x0008) or (0x000C <= o <= 0x001F) or (0xE000 <= o <= 0xF8FF)


def _strip_control(text: str) -> str:
    return "".join(ch for ch in text if not _is_control(ch))


def _is_high_surrogate(u: str) -> bool:
    return 0xD800 <= ord(u) <= 0xDBFF


def _is_low_surrogate(u: str) -> bool:
    return 0xDC00 <= ord(u) <= 0xDFFF


def _splice_inplace(units, styles, para_styles, bullets, pagebreak_flags,
                    start, end, new_text, style, para_style, bullet):
    """Replace units[start:end] with the UTF-16 units of new_text."""
    new_units = _to_units(_strip_control(new_text))
    units[start:end] = new_units
    styles[start:end] = [style] * len(new_units)
    para_styles[start:end] = [para_style] * len(new_units)
    bullets[start:end] = [bullet] * len(new_units)
    pagebreak_flags[start:end] = [False] * len(new_units)


def _style_before(units, styles, index):
    if index <= 1:
        return styles[1] if len(styles) > 1 else {}
    return styles[index - 1]


def _search_helpers(units, start, end):
    """Build a searchable string plus code-point -> unit-index mappings."""
    text_parts = []
    cp_to_unit = []
    unit_after = []
    i = start
    while i < end:
        u = units[i]
        cp_to_unit.append(i)
        if _is_high_surrogate(u) and i + 1 < end and _is_low_surrogate(units[i + 1]):
            text_parts.append(units[i] + units[i + 1])
            unit_after.append(i + 2)
            i += 2
        else:
            text_parts.append(u)
            unit_after.append(i + 1)
            i += 1
    return "".join(text_parts), cp_to_unit, unit_after


def _paragraph_ranges(units):
    """Return [(start, end_exclusive), ...] for every paragraph (incl. newline)."""
    ranges = []
    start = 1
    for i in range(1, len(units)):
        if units[i] == "\n":
            ranges.append((start, i + 1))
            start = i + 1
    return ranges


def _parse_fields(fields, allowed):
    if fields == "*":
        return list(allowed)
    names = [f.strip() for f in fields.split(",") if f.strip()]
    if not names:
        return None
    for name in names:
        if name not in allowed:
            return None
    return names


# ---------------------------------------------------------------------------
# Database schema: Google wire-format models
# ---------------------------------------------------------------------------

class WireModel(BaseModel):
    """Base model that omits unset (None) fields, matching the Google wire format."""

    def model_dump(self, *args, **kwargs):
        kwargs.setdefault("exclude_none", True)
        return super().model_dump(*args, **kwargs)


class Dimension(WireModel):
    magnitude: Optional[float] = Field(default=None, ge=0.0, description="Size in the given unit; omitted when unset.")
    unit: str = Field(default="PT", description="Unit of measure (PT is the only unit used here).")


class Size(WireModel):
    width: Dimension = Field(default_factory=lambda: Dimension(magnitude=612.0), description="Page width.")
    height: Dimension = Field(default_factory=lambda: Dimension(magnitude=792.0), description="Page height.")


class WeightedFontFamily(WireModel):
    fontFamily: str = Field(default="Arial", description="Font family name.")
    weight: int = Field(default=400, ge=0, description="Font weight (400 = regular).")


class RgbColor(WireModel):
    red: Optional[float] = Field(default=None, ge=0.0, le=1.0, description="Red component 0..1.")
    green: Optional[float] = Field(default=None, ge=0.0, le=1.0, description="Green component 0..1.")
    blue: Optional[float] = Field(default=None, ge=0.0, le=1.0, description="Blue component 0..1.")


class Color(WireModel):
    rgbColor: Optional[RgbColor] = Field(default=None, description="RGB color; empty means inherit.")


class OptionalColor(WireModel):
    color: Optional[Color] = Field(default=None, description="Optional color wrapper; empty means unset.")


class TextStyle(WireModel):
    bold: Optional[bool] = Field(default=None, description="Bold toggle; unset means inherit.")
    italic: Optional[bool] = Field(default=None, description="Italic toggle; unset means inherit.")
    underline: Optional[bool] = Field(default=None, description="Underline toggle; unset means inherit.")
    strikethrough: Optional[bool] = Field(default=None, description="Strikethrough toggle; unset means inherit.")
    smallCaps: Optional[bool] = Field(default=None, description="Small caps toggle; unset means inherit.")
    foregroundColor: Optional[OptionalColor] = Field(default=None, description="Text foreground color.")
    backgroundColor: Optional[OptionalColor] = Field(default=None, description="Text background color.")
    fontSize: Optional[Dimension] = Field(default=None, description="Font size as a Dimension.")
    weightedFontFamily: Optional[WeightedFontFamily] = Field(default=None, description="Font family and weight.")
    baselineOffset: Optional[str] = Field(default=None, description="NONE, SUPERSCRIPT, or SUBSCRIPT.")


class ParagraphStyle(WireModel):
    namedStyleType: str = Field(default="NORMAL_TEXT", description="Named style type (NORMAL_TEXT, TITLE, ...).")
    alignment: Optional[str] = Field(default=None, description="START, CENTER, END, or JUSTIFIED.")
    direction: str = Field(default="LEFT_TO_RIGHT", description="Content direction.")
    spacingMode: Optional[str] = Field(default=None, description="NEVER_COLLAPSE or COLLAPSE_LISTS.")
    spaceAbove: Optional[Dimension] = Field(default=None, description="Space before the paragraph.")
    spaceBelow: Optional[Dimension] = Field(default=None, description="Space after the paragraph.")
    indentFirstLine: Optional[Dimension] = Field(default=None, description="First-line indent.")
    indentStart: Optional[Dimension] = Field(default=None, description="Start indent.")
    indentEnd: Optional[Dimension] = Field(default=None, description="End indent.")
    lineSpacing: Optional[float] = Field(default=None, ge=0.0, description="Percent of single spacing (115 = 1.15).")
    keepLinesTogether: Optional[bool] = Field(default=None, description="Keep paragraph lines together.")
    keepWithNext: Optional[bool] = Field(default=None, description="Keep with next paragraph.")
    avoidWidowAndOrphan: Optional[bool] = Field(default=None, description="Avoid widow/orphan lines.")
    pageBreakBefore: Optional[bool] = Field(default=None, description="Start paragraph on a new page.")
    headingId: Optional[str] = Field(default=None, description="Output-only heading id.")


class DocumentStyle(WireModel):
    pageSize: Size = Field(default_factory=lambda: Size(width=Dimension(magnitude=612.0), height=Dimension(magnitude=792.0)), description="Page dimensions in PT (default US Letter).")
    marginTop: Dimension = Field(default_factory=lambda: Dimension(magnitude=72.0), description="Top margin.")
    marginBottom: Dimension = Field(default_factory=lambda: Dimension(magnitude=72.0), description="Bottom margin.")
    marginLeft: Dimension = Field(default_factory=lambda: Dimension(magnitude=72.0), description="Left margin.")
    marginRight: Dimension = Field(default_factory=lambda: Dimension(magnitude=72.0), description="Right margin.")
    pageNumberStart: int = Field(default=1, ge=1, description="First page number.")
    marginHeader: Dimension = Field(default_factory=lambda: Dimension(magnitude=36.0), description="Header margin.")
    marginFooter: Dimension = Field(default_factory=lambda: Dimension(magnitude=36.0), description="Footer margin.")
    useCustomHeaderFooterMargins: bool = Field(default=True, description="Whether header/footer margins differ.")
    background: OptionalColor = Field(default_factory=lambda: OptionalColor(color=Color()), description="Page background.")


class SectionStyle(WireModel):
    columnSeparatorStyle: str = Field(default="NONE", description="Column separator style.")
    contentDirection: str = Field(default="LEFT_TO_RIGHT", description="Content direction.")
    sectionType: str = Field(default="CONTINUOUS", description="Section type.")


class SectionBreak(WireModel):
    sectionStyle: SectionStyle = Field(default_factory=SectionStyle, description="Section style.")


class TextRun(WireModel):
    content: str = Field(default="", description="Run text; ends with a newline for the last run in a paragraph.")
    textStyle: TextStyle = Field(default_factory=TextStyle, description="Character formatting; empty means inherit.")


class PageBreak(WireModel):
    pass


class ParagraphElement(WireModel):
    startIndex: int = Field(..., ge=0, description="Start index in UTF-16 code units.")
    endIndex: int = Field(..., ge=0, description="Exclusive end index.")
    textRun: Optional[TextRun] = Field(default=None, description="Text run member.")
    pageBreak: Optional[PageBreak] = Field(default=None, description="Page break member.")

    @model_validator(mode="after")
    def _exactly_one(self):
        if (self.textRun is not None) + (self.pageBreak is not None) != 1:
            raise ValueError("Exactly one of textRun or pageBreak must be set.")
        return self


class Bullet(WireModel):
    listId: str = Field(..., description="Bullet list identifier.")
    textStyle: TextStyle = Field(default_factory=TextStyle, description="Bullet glyph text style.")


class Paragraph(WireModel):
    elements: List[ParagraphElement] = Field(..., description="Paragraph elements (runs and page breaks).")
    paragraphStyle: ParagraphStyle = Field(default_factory=ParagraphStyle, description="Paragraph formatting.")
    bullet: Optional[Bullet] = Field(default=None, description="Bullet information when present.")


class StructuralElement(WireModel):
    startIndex: Optional[int] = Field(default=None, ge=0, description="Start index (omitted for the leading section break).")
    endIndex: int = Field(..., ge=0, description="Exclusive end index.")
    sectionBreak: Optional[SectionBreak] = Field(default=None, description="Section break member.")
    paragraph: Optional[Paragraph] = Field(default=None, description="Paragraph member.")

    @model_validator(mode="after")
    def _exactly_one(self):
        if (self.sectionBreak is not None) + (self.paragraph is not None) != 1:
            raise ValueError("Exactly one of sectionBreak or paragraph must be set.")
        return self


class Body(WireModel):
    content: List[StructuralElement] = Field(..., description="Structural elements; first is the leading section break.")


class NestingLevel(WireModel):
    glyphSymbol: str = Field(default="\u2022", description="Bullet glyph symbol.")
    indentFirstLine: Dimension = Field(default_factory=lambda: Dimension(magnitude=18.0), description="First-line indent.")
    indentStart: Dimension = Field(default_factory=lambda: Dimension(magnitude=36.0), description="Start indent.")
    textStyle: TextStyle = Field(default_factory=TextStyle, description="Glyph text style.")


class ListProperties(WireModel):
    nestingLevels: List[NestingLevel] = Field(default=[], description="Nesting levels.")


class ListModel(WireModel):
    listProperties: ListProperties = Field(default_factory=ListProperties, description="List properties.")


class NamedStyle(WireModel):
    namedStyleType: str = Field(..., description="Style type name.")
    textStyle: TextStyle = Field(default_factory=TextStyle, description="Default character formatting.")
    paragraphStyle: ParagraphStyle = Field(default_factory=ParagraphStyle, description="Default paragraph formatting.")


class NamedStyles(WireModel):
    styles: List[NamedStyle] = Field(..., description="Named styles.")


def _dim(magnitude=None):
    if magnitude is None:
        return Dimension()
    return Dimension(magnitude=magnitude)


def _rgb_color(red, green, blue):
    return OptionalColor(color=Color(rgbColor=RgbColor(red=red, green=green, blue=blue)))


def _build_named_styles():
    normal_text_para = ParagraphStyle(
        namedStyleType="NORMAL_TEXT",
        alignment="START",
        lineSpacing=115.0,
        direction="LEFT_TO_RIGHT",
        spacingMode="COLLAPSE_LISTS",
        spaceAbove=_dim(),
        spaceBelow=_dim(),
        indentFirstLine=_dim(),
        indentStart=_dim(),
        indentEnd=_dim(),
        keepLinesTogether=False,
        keepWithNext=False,
        avoidWidowAndOrphan=True,
        pageBreakBefore=False,
    )
    normal_text_text = TextStyle(
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        smallCaps=False,
        backgroundColor=OptionalColor(),
        foregroundColor=OptionalColor(color=Color(rgbColor=RgbColor())),
        fontSize=_dim(11.0),
        weightedFontFamily=WeightedFontFamily(fontFamily="Arial", weight=400),
        baselineOffset="NONE",
    )
    return NamedStyles(styles=[
        NamedStyle(namedStyleType="NORMAL_TEXT", textStyle=normal_text_text, paragraphStyle=normal_text_para),
        NamedStyle(
            namedStyleType="TITLE",
            textStyle=TextStyle(fontSize=_dim(26.0)),
            paragraphStyle=ParagraphStyle(
                namedStyleType="NORMAL_TEXT", direction="LEFT_TO_RIGHT", spaceAbove=_dim(),
                spaceBelow=_dim(3.0), keepLinesTogether=True, keepWithNext=True, pageBreakBefore=False,
            ),
        ),
        NamedStyle(
            namedStyleType="SUBTITLE",
            textStyle=TextStyle(fontSize=_dim(15.0), foregroundColor=_rgb_color(0.4, 0.4, 0.4)),
            paragraphStyle=ParagraphStyle(
                namedStyleType="NORMAL_TEXT", direction="LEFT_TO_RIGHT", spaceAbove=_dim(),
                spaceBelow=_dim(16.0), keepLinesTogether=True, keepWithNext=True, pageBreakBefore=False,
            ),
        ),
        NamedStyle(
            namedStyleType="HEADING_1",
            textStyle=TextStyle(fontSize=_dim(20.0)),
            paragraphStyle=ParagraphStyle(
                namedStyleType="NORMAL_TEXT", direction="LEFT_TO_RIGHT", spaceAbove=_dim(20.0),
                spaceBelow=_dim(6.0), keepLinesTogether=True, keepWithNext=True, pageBreakBefore=False,
            ),
        ),
        NamedStyle(
            namedStyleType="HEADING_2",
            textStyle=TextStyle(fontSize=_dim(16.0)),
            paragraphStyle=ParagraphStyle(
                namedStyleType="NORMAL_TEXT", direction="LEFT_TO_RIGHT", spaceAbove=_dim(18.0),
                spaceBelow=_dim(6.0), keepLinesTogether=True, keepWithNext=True, pageBreakBefore=False,
            ),
        ),
        NamedStyle(
            namedStyleType="HEADING_3",
            textStyle=TextStyle(fontSize=_dim(14.0), foregroundColor=_rgb_color(0.2627451, 0.2627451, 0.2627451)),
            paragraphStyle=ParagraphStyle(
                namedStyleType="NORMAL_TEXT", direction="LEFT_TO_RIGHT", spaceAbove=_dim(16.0),
                spaceBelow=_dim(4.0), pageBreakBefore=False,
            ),
        ),
        NamedStyle(
            namedStyleType="HEADING_4",
            textStyle=TextStyle(fontSize=_dim(12.0), foregroundColor=_rgb_color(0.4, 0.4, 0.4)),
            paragraphStyle=ParagraphStyle(
                namedStyleType="NORMAL_TEXT", direction="LEFT_TO_RIGHT", spaceAbove=_dim(14.0),
                spaceBelow=_dim(4.0), pageBreakBefore=False,
            ),
        ),
        NamedStyle(
            namedStyleType="HEADING_5",
            textStyle=TextStyle(fontSize=_dim(11.0), foregroundColor=_rgb_color(0.4, 0.4, 0.4)),
            paragraphStyle=ParagraphStyle(
                namedStyleType="NORMAL_TEXT", direction="LEFT_TO_RIGHT", spaceAbove=_dim(12.0),
                spaceBelow=_dim(4.0), pageBreakBefore=False,
            ),
        ),
        NamedStyle(
            namedStyleType="HEADING_6",
            textStyle=TextStyle(fontSize=_dim(11.0), italic=True, foregroundColor=_rgb_color(0.4, 0.4, 0.4)),
            paragraphStyle=ParagraphStyle(
                namedStyleType="NORMAL_TEXT", direction="LEFT_TO_RIGHT", spaceAbove=_dim(12.0),
                spaceBelow=_dim(4.0), pageBreakBefore=False,
            ),
        ),
    ])


class Document(WireModel):
    documentId: str = Field(..., description="Opaque, immutable document id.")
    title: str = Field(default="", description="Document title.")
    revisionId: str = Field(..., description="Opaque revision token; changes after every successful batch_update.")
    body: Body = Field(..., description="Document body content.")
    documentStyle: DocumentStyle = Field(default_factory=DocumentStyle, description="Page-level style.")
    namedStyles: NamedStyles = Field(default_factory=_build_named_styles, description="Named paragraph style defaults.")
    lists: Optional[Dict[str, ListModel]] = Field(default=None, description="Bullet lists, present after createParagraphBullets.")


class GoogleDocsScenario(WireModel):
    """Top-level scenario holding the full Google Docs state."""
    documents: Dict[str, Document] = Field(default={}, description="Documents keyed by document id.")
    next_document_number: int = Field(default=0, ge=0, description="Counter for deterministic document ids.")
    next_revision_number: int = Field(default=0, ge=0, description="Counter for deterministic revision ids.")
    next_list_number: int = Field(default=1, ge=0, description="Counter for deterministic bullet list ids.")


def _initial_content():
    return [
        StructuralElement(endIndex=1, sectionBreak=SectionBreak()),
        StructuralElement(
            startIndex=1,
            endIndex=2,
            paragraph=Paragraph(
                elements=[ParagraphElement(startIndex=1, endIndex=2, textRun=TextRun(content="\n", textStyle=TextStyle()))],
                paragraphStyle=ParagraphStyle(namedStyleType="NORMAL_TEXT", direction="LEFT_TO_RIGHT"),
            ),
        ),
    ]


def _flatten_document(doc):
    """Convert a Document body into parallel UTF-16-unit arrays."""
    units = [SECTION_SENTINEL]
    styles = [{}]
    para_styles = [{}]
    bullets = [None]
    pagebreak_flags = [False]
    for elem in doc.body.content:
        para = elem.paragraph
        if para is None:
            continue
        ps = para.paragraphStyle.model_dump(exclude_none=True)
        bullet = para.bullet.model_dump(exclude_none=True) if para.bullet is not None else None
        for pel in para.elements:
            if pel.textRun is not None:
                ts = pel.textRun.textStyle.model_dump(exclude_none=True)
                for u in _to_units(pel.textRun.content):
                    units.append(u)
                    styles.append(ts)
                    para_styles.append(ps)
                    bullets.append(bullet)
                    pagebreak_flags.append(False)
            elif pel.pageBreak is not None:
                units.append(PAGEBREAK_SENTINEL)
                styles.append({})
                para_styles.append(ps)
                bullets.append(bullet)
                pagebreak_flags.append(True)
    return units, styles, para_styles, bullets, pagebreak_flags


def _rebuild_content(units, styles, para_styles, bullets, pagebreak_flags):
    """Rebuild structural-element list from the flat UTF-16-unit arrays."""
    content = [StructuralElement(endIndex=1, sectionBreak=SectionBreak())]
    n = len(units)
    pos = 1
    while pos < n:
        start = pos
        pes = []
        while pos < n and units[pos] != "\n":
            if pagebreak_flags[pos]:
                pes.append(ParagraphElement(startIndex=pos, endIndex=pos + 1, pageBreak=PageBreak()))
                pos += 1
            else:
                ts = styles[pos]
                run_start = pos
                run_units = []
                while pos < n and units[pos] != "\n" and not pagebreak_flags[pos] and styles[pos] == ts:
                    run_units.append(units[pos])
                    pos += 1
                pes.append(ParagraphElement(startIndex=run_start, endIndex=pos,
                                            textRun=TextRun(content="".join(run_units), textStyle=TextStyle(**ts))))
        if pos >= n:
            nl_style = styles[pos - 1] if pos - 1 >= 1 else {}
            pes.append(ParagraphElement(startIndex=pos, endIndex=pos + 1,
                                        textRun=TextRun(content="\n", textStyle=TextStyle(**nl_style))))
            pos += 1
        else:
            if pes and pes[-1].textRun is not None:
                last = pes[-1]
                pes[-1] = ParagraphElement(
                    startIndex=last.startIndex,
                    endIndex=last.endIndex + 1,
                    textRun=TextRun(content=last.textRun.content + "\n", textStyle=last.textRun.textStyle),
                )
            else:
                nl_style = styles[pos] if pos < len(styles) else {}
                pes.append(ParagraphElement(startIndex=pos, endIndex=pos + 1,
                                            textRun=TextRun(content="\n", textStyle=TextStyle(**nl_style))))
            pos += 1
        ps = dict(para_styles[start])
        ps.setdefault("namedStyleType", "NORMAL_TEXT")
        ps.setdefault("direction", "LEFT_TO_RIGHT")
        bullet = bullets[start] if start < len(bullets) else None
        para = Paragraph(elements=pes, paragraphStyle=ParagraphStyle(**ps),
                         bullet=Bullet(**bullet) if bullet else None)
        content.append(StructuralElement(startIndex=start, endIndex=pos, paragraph=para))
    return content


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class GoogleDocsLetter:
    """A Google Docs letter drafting and printing environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = GoogleDocsScenario(**config)

    def _error(self, code, message, status, field=None, description=None):
        err = {"code": code, "message": message, "status": status}
        if field is not None:
            err["details"] = [{
                "@type": "type.googleapis.com/google.rpc.BadRequest",
                "fieldViolations": [{"field": field, "description": description}],
            }]
        return {"error": err}

    def _next_revision(self):
        rev = f"np_Rev{self.config.next_revision_number:08d}"
        self.config.next_revision_number += 1
        return rev

    # -- batch_update internals -------------------------------------------------

    def _apply_request(self, idx, req, units, styles, para_styles, bullets,
                       pagebreak_flags, doc_style, lists, list_counter):
        if not isinstance(req, dict):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}]", description="Each request must be an object.")
        members = [m for m in REQUEST_MEMBERS if m in req]
        if len(members) != 1:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}]", description="Exactly one request member must be set.")
        member = members[0]
        payload = req[member]
        if not isinstance(payload, dict):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].{member}", description="Request payload must be an object.")
        handler = getattr(self, "_req_" + member)
        return handler(idx, payload, units, styles, para_styles, bullets,
                       pagebreak_flags, doc_style, lists, list_counter)

    def _req_insertText(self, idx, payload, units, styles, para_styles, bullets,
                        pagebreak_flags, doc_style, lists, list_counter):
        if "text" not in payload or not isinstance(payload["text"], str):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].insertText.text", description="Inserted text must be a string.")
        has_loc = "location" in payload
        has_eosl = "endOfSegmentLocation" in payload
        if has_loc == has_eosl:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].insertText",
                               description="Exactly one of location or endOfSegmentLocation must be provided.")
        text = payload["text"]
        if has_loc:
            loc = payload["location"]
            if not isinstance(loc, dict) or "index" not in loc:
                return self._error(400, MSG_400, "INVALID_ARGUMENT",
                                   field=f"requests[{idx}].insertText.location",
                                   description="A valid location with an index must be provided.")
            if "segmentId" in loc:
                return self._error(400, MSG_400, "INVALID_ARGUMENT",
                                   field=f"requests[{idx}].insertText.location.segmentId",
                                   description="Only the body segment is supported.")
            index = loc["index"]
            if not isinstance(index, int) or index < 1 or index > len(units) - 1:
                return self._error(400, MSG_400, "INVALID_ARGUMENT",
                                   field=f"requests[{idx}].insertText.location.index",
                                   description="Index is out of bounds.")
        else:
            eosl = payload["endOfSegmentLocation"]
            if eosl is not None and not isinstance(eosl, dict):
                return self._error(400, MSG_400, "INVALID_ARGUMENT",
                                   field=f"requests[{idx}].insertText.endOfSegmentLocation",
                                   description="endOfSegmentLocation must be an object.")
            if isinstance(eosl, dict) and "segmentId" in eosl:
                return self._error(400, MSG_400, "INVALID_ARGUMENT",
                                   field=f"requests[{idx}].insertText.endOfSegmentLocation.segmentId",
                                   description="Only the body segment is supported.")
            index = len(units) - 1
        cleaned = _strip_control(text)
        if not cleaned:
            return ({}, list_counter)
        style = _style_before(units, styles, index)
        para_style = dict(para_styles[index])
        para_style.setdefault("namedStyleType", "NORMAL_TEXT")
        para_style.setdefault("direction", "LEFT_TO_RIGHT")
        bullet = bullets[index]
        _splice_inplace(units, styles, para_styles, bullets, pagebreak_flags,
                        index, index, cleaned, style, para_style, bullet)
        return ({}, list_counter)

    def _req_deleteContentRange(self, idx, payload, units, styles, para_styles, bullets,
                                pagebreak_flags, doc_style, lists, list_counter):
        if "range" not in payload or not isinstance(payload["range"], dict):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].deleteContentRange.range",
                               description="A valid range must be provided.")
        rng = payload["range"]
        if "segmentId" in rng:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].deleteContentRange.range.segmentId",
                               description="Only the body segment is supported.")
        start = rng.get("startIndex")
        end = rng.get("endIndex")
        if (not isinstance(start, int) or not isinstance(end, int) or start < 1
                or end > len(units) - 1 or start >= end):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].deleteContentRange.range",
                               description="Cannot delete the final newline of the body or the leading section break.")
        if _is_low_surrogate(units[start]) or _is_high_surrogate(units[end - 1]):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].deleteContentRange.range",
                               description="Range cannot split a surrogate pair.")
        _splice_inplace(units, styles, para_styles, bullets, pagebreak_flags,
                        start, end, "", {}, {}, None)
        return ({}, list_counter)

    def _req_replaceAllText(self, idx, payload, units, styles, para_styles, bullets,
                            pagebreak_flags, doc_style, lists, list_counter):
        if "containsText" not in payload or not isinstance(payload["containsText"], dict):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].replaceAllText.containsText",
                               description="A containsText object must be provided.")
        ct = payload["containsText"]
        if "text" not in ct or not isinstance(ct["text"], str) or ct["text"] == "":
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].replaceAllText.containsText.text",
                               description="containsText.text must be a non-empty string.")
        if "replaceText" not in payload or not isinstance(payload["replaceText"], str):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].replaceAllText.replaceText",
                               description="replaceText must be a string.")
        needle = ct["text"]
        replace_text = payload["replaceText"]
        match_case = bool(ct.get("matchCase", False))
        search_by_regex = bool(ct.get("searchByRegex", False))
        try:
            if search_by_regex:
                pattern = re.compile(needle, 0 if match_case else re.IGNORECASE)
            else:
                pattern = re.compile(re.escape(needle), 0 if match_case else re.IGNORECASE)
        except re.error:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].replaceAllText.containsText.text",
                               description="Invalid regular expression.")
        text, cp_to_unit, unit_after = _search_helpers(units, 1, len(units) - 1)
        matches = [m for m in pattern.finditer(text) if m.end() > m.start()]
        occurrences = len(matches)
        if occurrences == 0:
            return ({"replaceAllText": {"occurrencesChanged": 0}}, list_counter)
        for m in reversed(matches):
            s = cp_to_unit[m.start()]
            e = unit_after[m.end() - 1]
            style = styles[s]
            para_style = dict(para_styles[s])
            para_style.setdefault("namedStyleType", "NORMAL_TEXT")
            para_style.setdefault("direction", "LEFT_TO_RIGHT")
            bullet = bullets[s]
            _splice_inplace(units, styles, para_styles, bullets, pagebreak_flags,
                            s, e, replace_text, style, para_style, bullet)
        return ({"replaceAllText": {"occurrencesChanged": occurrences}}, list_counter)

    def _req_updateTextStyle(self, idx, payload, units, styles, para_styles, bullets,
                             pagebreak_flags, doc_style, lists, list_counter):
        if "range" not in payload or not isinstance(payload["range"], dict):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].updateTextStyle.range",
                               description="A valid range must be provided.")
        rng = payload["range"]
        if "segmentId" in rng:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].updateTextStyle.range.segmentId",
                               description="Only the body segment is supported.")
        start = rng.get("startIndex")
        end = rng.get("endIndex")
        if (not isinstance(start, int) or not isinstance(end, int) or start < 1
                or end > len(units) or start >= end):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].updateTextStyle.range",
                               description="Range is out of bounds.")
        fields = payload.get("fields")
        if not isinstance(fields, str) or fields == "":
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].updateTextStyle.fields",
                               description="A non-empty fields mask must be provided.")
        text_style = payload.get("textStyle", {})
        if not isinstance(text_style, dict):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].updateTextStyle.textStyle",
                               description="textStyle must be an object.")
        try:
            TextStyle(**text_style)
        except ValidationError:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].updateTextStyle.textStyle",
                               description="textStyle contains invalid fields or values.")
        mask = _parse_fields(fields, TEXT_STYLE_FIELDS)
        if mask is None:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].updateTextStyle.fields",
                               description="Invalid field mask.")
        for p in range(start, end):
            if p < 1 or p >= len(styles):
                continue
            if pagebreak_flags[p]:
                continue
            s = dict(styles[p])
            for field in mask:
                if field in text_style and text_style[field] is not None:
                    s[field] = text_style[field]
                else:
                    s.pop(field, None)
            styles[p] = s
        return ({}, list_counter)

    def _req_updateParagraphStyle(self, idx, payload, units, styles, para_styles, bullets,
                                  pagebreak_flags, doc_style, lists, list_counter):
        if "range" not in payload or not isinstance(payload["range"], dict):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].updateParagraphStyle.range",
                               description="A valid range must be provided.")
        rng = payload["range"]
        if "segmentId" in rng:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].updateParagraphStyle.range.segmentId",
                               description="Only the body segment is supported.")
        start = rng.get("startIndex")
        end = rng.get("endIndex")
        if (not isinstance(start, int) or not isinstance(end, int) or start < 1
                or end > len(units) or start >= end):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].updateParagraphStyle.range",
                               description="Range is out of bounds.")
        fields = payload.get("fields")
        if not isinstance(fields, str) or fields == "":
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].updateParagraphStyle.fields",
                               description="A non-empty fields mask must be provided.")
        paragraph_style = payload.get("paragraphStyle", {})
        if not isinstance(paragraph_style, dict):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].updateParagraphStyle.paragraphStyle",
                               description="paragraphStyle must be an object.")
        try:
            ParagraphStyle(**paragraph_style)
        except ValidationError:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].updateParagraphStyle.paragraphStyle",
                               description="paragraphStyle contains invalid fields or values.")
        mask = _parse_fields(fields, PARAGRAPH_STYLE_FIELDS)
        if mask is None:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].updateParagraphStyle.fields",
                               description="Invalid field mask.")
        for ps_start, ps_end in _paragraph_ranges(units):
            if ps_end <= start or ps_start >= end:
                continue
            for p in range(ps_start, ps_end):
                if p >= len(para_styles):
                    continue
                s = dict(para_styles[p])
                for field in mask:
                    if field in paragraph_style and paragraph_style[field] is not None:
                        s[field] = paragraph_style[field]
                    else:
                        s.pop(field, None)
                s.setdefault("namedStyleType", "NORMAL_TEXT")
                s.setdefault("direction", "LEFT_TO_RIGHT")
                para_styles[p] = s
        return ({}, list_counter)

    def _req_updateDocumentStyle(self, idx, payload, units, styles, para_styles, bullets,
                                 pagebreak_flags, doc_style, lists, list_counter):
        fields = payload.get("fields")
        if not isinstance(fields, str) or fields == "":
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].updateDocumentStyle.fields",
                               description="A non-empty fields mask must be provided.")
        document_style = payload.get("documentStyle", {})
        if not isinstance(document_style, dict):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].updateDocumentStyle.documentStyle",
                               description="documentStyle must be an object.")
        mask = _parse_fields(fields, DOCUMENT_STYLE_FIELDS)
        if mask is None:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].updateDocumentStyle.fields",
                               description="Invalid field mask.")
        for field in mask:
            if field in document_style and document_style[field] is not None:
                doc_style[field] = document_style[field]
            else:
                doc_style.pop(field, None)
        try:
            DocumentStyle(**doc_style)
        except ValidationError:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].updateDocumentStyle.documentStyle",
                               description="documentStyle contains invalid fields or values.")
        return ({}, list_counter)

    def _req_insertPageBreak(self, idx, payload, units, styles, para_styles, bullets,
                             pagebreak_flags, doc_style, lists, list_counter):
        has_loc = "location" in payload
        has_eosl = "endOfSegmentLocation" in payload
        if has_loc == has_eosl:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].insertPageBreak",
                               description="Exactly one of location or endOfSegmentLocation must be provided.")
        if has_loc:
            loc = payload["location"]
            if not isinstance(loc, dict) or "index" not in loc:
                return self._error(400, MSG_400, "INVALID_ARGUMENT",
                                   field=f"requests[{idx}].insertPageBreak.location",
                                   description="A valid location with an index must be provided.")
            if "segmentId" in loc:
                return self._error(400, MSG_400, "INVALID_ARGUMENT",
                                   field=f"requests[{idx}].insertPageBreak.location.segmentId",
                                   description="Only the body segment is supported.")
            index = loc["index"]
            if not isinstance(index, int) or index < 1 or index > len(units) - 1:
                return self._error(400, MSG_400, "INVALID_ARGUMENT",
                                   field=f"requests[{idx}].insertPageBreak.location.index",
                                   description="Index is out of bounds.")
        else:
            eosl = payload["endOfSegmentLocation"]
            if eosl is not None and not isinstance(eosl, dict):
                return self._error(400, MSG_400, "INVALID_ARGUMENT",
                                   field=f"requests[{idx}].insertPageBreak.endOfSegmentLocation",
                                   description="endOfSegmentLocation must be an object.")
            if isinstance(eosl, dict) and "segmentId" in eosl:
                return self._error(400, MSG_400, "INVALID_ARGUMENT",
                                   field=f"requests[{idx}].insertPageBreak.endOfSegmentLocation.segmentId",
                                   description="Only the body segment is supported.")
            index = len(units) - 1
        style = _style_before(units, styles, index)
        para_style = dict(para_styles[index])
        para_style.setdefault("namedStyleType", "NORMAL_TEXT")
        para_style.setdefault("direction", "LEFT_TO_RIGHT")
        bullet = bullets[index]
        units[index:index] = [PAGEBREAK_SENTINEL, "\n"]
        styles[index:index] = [style, style]
        para_styles[index:index] = [para_style, para_style]
        bullets[index:index] = [bullet, bullet]
        pagebreak_flags[index:index] = [True, False]
        return ({}, list_counter)

    def _req_createParagraphBullets(self, idx, payload, units, styles, para_styles, bullets,
                                    pagebreak_flags, doc_style, lists, list_counter):
        if "range" not in payload or not isinstance(payload["range"], dict):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].createParagraphBullets.range",
                               description="A valid range must be provided.")
        rng = payload["range"]
        if "segmentId" in rng:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].createParagraphBullets.range.segmentId",
                               description="Only the body segment is supported.")
        start = rng.get("startIndex")
        end = rng.get("endIndex")
        if (not isinstance(start, int) or not isinstance(end, int) or start < 1
                or end > len(units) or start >= end):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].createParagraphBullets.range",
                               description="Range is out of bounds.")
        preset = payload.get("bulletPreset")
        if not isinstance(preset, str) or preset not in BULLET_GLYPHS:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].createParagraphBullets.bulletPreset",
                               description="Unknown bullet preset.")
        paras = [(ps, pe) for (ps, pe) in _paragraph_ranges(units) if pe > start and ps < end]
        pending = [p for p in paras if bullets[p[0]] is None]
        if not pending:
            return ({}, list_counter)
        list_id = f"kix.letterbullets{list_counter[0]:04d}"
        list_counter[0] += 1
        glyph = BULLET_GLYPHS[preset]
        if list_id not in lists:
            lists[list_id] = {
                "listProperties": {
                    "nestingLevels": [{
                        "glyphSymbol": glyph,
                        "indentFirstLine": {"magnitude": 18.0, "unit": "PT"},
                        "indentStart": {"magnitude": 36.0, "unit": "PT"},
                        "textStyle": {},
                    }]
                }
            }
        bullet = {"listId": list_id, "textStyle": {}}
        for ps, pe in reversed(pending):
            while ps < pe and units[ps] == "\t":
                _splice_inplace(units, styles, para_styles, bullets, pagebreak_flags,
                                ps, ps + 1, "", {}, {}, None)
                pe -= 1
            for p in range(ps, pe):
                if p >= len(bullets):
                    continue
                bullets[p] = dict(bullet)
                s = dict(para_styles[p])
                s.setdefault("indentStart", {"magnitude": 36.0, "unit": "PT"})
                s.setdefault("indentFirstLine", {"magnitude": 18.0, "unit": "PT"})
                s.setdefault("namedStyleType", "NORMAL_TEXT")
                s.setdefault("direction", "LEFT_TO_RIGHT")
                para_styles[p] = s
        return ({}, list_counter)

    def _req_deleteParagraphBullets(self, idx, payload, units, styles, para_styles, bullets,
                                    pagebreak_flags, doc_style, lists, list_counter):
        if "range" not in payload or not isinstance(payload["range"], dict):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].deleteParagraphBullets.range",
                               description="A valid range must be provided.")
        rng = payload["range"]
        if "segmentId" in rng:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].deleteParagraphBullets.range.segmentId",
                               description="Only the body segment is supported.")
        start = rng.get("startIndex")
        end = rng.get("endIndex")
        if (not isinstance(start, int) or not isinstance(end, int) or start < 1
                or end > len(units) or start >= end):
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field=f"requests[{idx}].deleteParagraphBullets.range",
                               description="Range is out of bounds.")
        for ps, pe in _paragraph_ranges(units):
            if pe <= start or ps >= end:
                continue
            for p in range(ps, pe):
                if p < len(bullets):
                    bullets[p] = None
        return ({}, list_counter)

    # -- print_document pagination helpers ---------------------------------------

    def _dim_mag(self, dim, default_dim, default_val):
        if dim is not None and dim.magnitude is not None:
            return dim.magnitude
        if default_dim is not None and default_dim.magnitude is not None:
            return default_dim.magnitude
        return default_val

    def _paragraph_text(self, para):
        parts = []
        for pel in para.elements:
            if pel.textRun is not None:
                parts.append(pel.textRun.content)
        text = "".join(parts)
        if text.endswith("\n"):
            text = text[:-1]
        return text

    def _paragraph_font_size(self, para, nstyle):
        best = None
        for pel in para.elements:
            if pel.textRun is not None:
                fs = pel.textRun.textStyle.fontSize
                if fs is not None and fs.magnitude is not None:
                    best = fs.magnitude if best is None else max(best, fs.magnitude)
        if best is not None:
            return best
        if nstyle is not None and nstyle.textStyle.fontSize is not None and nstyle.textStyle.fontSize.magnitude is not None:
            return nstyle.textStyle.fontSize.magnitude
        return 11.0

    def _compute_page_count(self, doc):
        ds = doc.documentStyle
        page_w = ds.pageSize.width.magnitude if ds.pageSize.width.magnitude is not None else 612.0
        page_h = ds.pageSize.height.magnitude if ds.pageSize.height.magnitude is not None else 792.0
        ml = ds.marginLeft.magnitude if ds.marginLeft.magnitude is not None else 0.0
        mr = ds.marginRight.magnitude if ds.marginRight.magnitude is not None else 0.0
        mt = ds.marginTop.magnitude if ds.marginTop.magnitude is not None else 0.0
        mb = ds.marginBottom.magnitude if ds.marginBottom.magnitude is not None else 0.0
        avail_w = max(1.0, page_w - ml - mr)
        avail_h = max(1.0, page_h - mt - mb)
        named = {s.namedStyleType: s for s in doc.namedStyles.styles}
        y = 0.0
        pages = 1
        for elem in doc.body.content:
            para = elem.paragraph
            if para is None:
                continue
            ps = para.paragraphStyle
            ntype = ps.namedStyleType or "NORMAL_TEXT"
            nstyle = named.get(ntype)
            nps = nstyle.paragraphStyle if nstyle else None
            line_spacing = ps.lineSpacing if ps.lineSpacing is not None else (nps.lineSpacing if nps and nps.lineSpacing is not None else 115.0)
            space_above = self._dim_mag(ps.spaceAbove, nps.spaceAbove if nps else None, 0.0)
            space_below = self._dim_mag(ps.spaceBelow, nps.spaceBelow if nps else None, 0.0)
            font_size = self._paragraph_font_size(para, nstyle)
            text = self._paragraph_text(para)
            text_len = len(_to_units(text))
            has_pagebreak = any(pel.pageBreak is not None for pel in para.elements)
            if has_pagebreak and text_len == 0:
                pages += 1
                y = 0.0
                continue
            char_w = font_size * 0.5
            if text_len == 0:
                lines = 1
            else:
                lines = max(1, int(math.ceil(text_len * char_w / avail_w)))
            line_h = font_size * 1.2 * (line_spacing / 100.0)
            height = lines * line_h + space_above + space_below
            if has_pagebreak:
                if y > 0 and y + height > avail_h:
                    pages += 1
                    y = 0.0
                y += height
                pages += 1
                y = 0.0
            else:
                if y > 0 and y + height > avail_h:
                    pages += 1
                    y = 0.0
                y += height
        return pages

    def _make_pdf_artifact(self, page_count, page_w, page_h):
        objects = []
        objects.append("<< /Type /Catalog /Pages 2 0 R >>")
        kids = " ".join(f"{3 + i} 0 R" for i in range(page_count))
        objects.append(f"<< /Type /Pages /Count {page_count} /Kids [{kids}] >>")
        for i in range(page_count):
            objects.append(
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page_w:.0f} {page_h:.0f}] "
                f"/Resources << >> /Contents {3 + page_count + i} 0 R >>"
            )
        for i in range(page_count):
            objects.append("<< /Length 0 >>\nstream\n\nendstream")
        parts = ["%PDF-1.4"]
        for i, obj in enumerate(objects):
            parts.append(f"{i + 1} 0 obj\n{obj}\nendobj")
        parts.append(f"trailer\n<< /Root 1 0 R /Size {len(objects) + 1} >>")
        parts.append("%%EOF")
        pdf_bytes = "\n".join(parts).encode("utf-8")
        return base64.b64encode(pdf_bytes).decode("ascii")

    # -- agent tools ---------------------------------------------------------------

    @tool
    def create_document(self, title: str) -> dict:
        """Create a blank document with the given title.

        Args:
            title: Document title, e.g. 'Letter of Interest - Volunteer Coordinator'.

        Returns:
            The created Document as JSON, including documentId, revisionId,
            initial body, documentStyle, and namedStyles.
        """
        if not isinstance(title, str) or title.strip() == "":
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field="title", description="A non-empty document title must be provided.")
        doc_id = f"1sQbXyZLetterExample{self.config.next_document_number:012d}"
        self.config.next_document_number += 1
        doc = Document(
            documentId=doc_id,
            title=title,
            revisionId=self._next_revision(),
            body=Body(content=_initial_content()),
            documentStyle=DocumentStyle(),
            namedStyles=_build_named_styles(),
            lists=None,
        )
        self.config.documents[doc_id] = doc
        return doc.model_dump()

    @tool
    def get_document(self, document_id: str) -> dict:
        """Read the current document state without modifying it.

        Args:
            document_id: Document id from create_document or a prior response.

        Returns:
            The latest Document as JSON, including current indices and styles.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._error(404, MSG_404, "NOT_FOUND")
        return doc.model_dump()

    @tool
    def batch_update(self, document_id: str, requests: list, write_control: Optional[dict] = None) -> dict:
        """Apply a batch of Google Docs request objects atomically.

        Args:
            document_id: Document id to edit.
            requests: 1..N request objects, each with exactly one member
                (insertText, deleteContentRange, replaceAllText, updateTextStyle,
                updateParagraphStyle, updateDocumentStyle, insertPageBreak,
                createParagraphBullets, deleteParagraphBullets).
            write_control: Optional optimistic concurrency control with
                requiredRevisionId matching the latest revision.

        Returns:
            {documentId, replies, writeControl}; replies are positional and only
            replaceAllText produces a non-empty {occurrencesChanged} reply.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._error(404, MSG_404, "NOT_FOUND")
        if not isinstance(requests, list) or not requests:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field="requests", description="At least one request must be provided.")
        if write_control is not None:
            if (not isinstance(write_control, dict)
                    or "requiredRevisionId" not in write_control
                    or not isinstance(write_control["requiredRevisionId"], str)):
                return self._error(400, MSG_400, "INVALID_ARGUMENT",
                                   field="writeControl.requiredRevisionId",
                                   description="A valid requiredRevisionId must be provided.")
            if write_control["requiredRevisionId"] != doc.revisionId:
                return self._error(400, MSG_400, "INVALID_ARGUMENT",
                                   field="writeControl.requiredRevisionId",
                                   description="The provided revisionId does not match the current revision of the document.")
        units, styles, para_styles, bullets, pagebreak_flags = _flatten_document(doc)
        doc_style = doc.documentStyle.model_dump(exclude_none=True)
        lists = {}
        if doc.lists is not None:
            for k, v in doc.lists.items():
                lists[k] = v.model_dump(exclude_none=True)
        list_counter = [self.config.next_list_number]
        replies = []
        for idx, req in enumerate(requests):
            result = self._apply_request(idx, req, units, styles, para_styles,
                                         bullets, pagebreak_flags, doc_style,
                                         lists, list_counter)
            if isinstance(result, dict) and "error" in result:
                return result
            reply, _box = result
            replies.append(reply)
        # Commit (atomic success path).
        doc.body = Body(content=_rebuild_content(units, styles, para_styles, bullets, pagebreak_flags))
        doc.documentStyle = DocumentStyle(**doc_style)
        if lists:
            doc.lists = {k: ListModel(**v) for k, v in lists.items()}
        else:
            doc.lists = None
        doc.revisionId = self._next_revision()
        self.config.next_list_number = list_counter[0]
        return {"documentId": document_id, "replies": replies, "writeControl": write_control or {}}

    @tool
    def print_document(self, document_id: str, mime_type: str = "application/pdf", max_pages: int = 1) -> dict:
        """Export the document to PDF and verify the page-count requirement.

        Args:
            document_id: Document id to export.
            mime_type: Export format (default application/pdf).
            max_pages: One-page guard; printable is pageCount <= max_pages.

        Returns:
            {documentId, mimeType, pageCount, printable, pdf}; when not
            printable, a warning is added.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._error(404, MSG_404, "NOT_FOUND")
        if mime_type not in EXPORT_MIME_TYPES:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field="mimeType", description=f"Unsupported export MIME type: {mime_type}")
        if not isinstance(max_pages, int) or max_pages < 1:
            return self._error(400, MSG_400, "INVALID_ARGUMENT",
                               field="maxPages", description="maxPages must be a positive integer.")
        page_count = self._compute_page_count(doc)
        page_w = doc.documentStyle.pageSize.width.magnitude if doc.documentStyle.pageSize.width.magnitude is not None else 612.0
        page_h = doc.documentStyle.pageSize.height.magnitude if doc.documentStyle.pageSize.height.magnitude is not None else 792.0
        pdf = self._make_pdf_artifact(page_count, page_w, page_h)
        printable = page_count <= max_pages
        result = {
            "documentId": document_id,
            "mimeType": mime_type,
            "pageCount": page_count,
            "printable": printable,
            "pdf": pdf,
        }
        if not printable:
            result["warning"] = (
                f"Document is {page_count} pages; maxPages is {max_pages}. "
                "Shorten the letter or adjust page size, margins, or paragraph spacing, then print again."
            )
        return result


DATABASE_SCHEMA = [
    Dimension,
    Size,
    WeightedFontFamily,
    RgbColor,
    Color,
    OptionalColor,
    TextStyle,
    ParagraphStyle,
    DocumentStyle,
    SectionStyle,
    SectionBreak,
    TextRun,
    PageBreak,
    ParagraphElement,
    Bullet,
    Paragraph,
    StructuralElement,
    Body,
    NestingLevel,
    ListProperties,
    ListModel,
    NamedStyle,
    NamedStyles,
    Document,
    GoogleDocsScenario,
]

TOOL_CLASS = GoogleDocsLetter
