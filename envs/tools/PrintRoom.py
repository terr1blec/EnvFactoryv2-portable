"""PrintRoom: a document-preparation and print environment.

Creates and formats Google-Docs-style documents, embeds images and audio/video
media, exports to PDF, and submits, monitors, holds, and cancels IPP-style
print jobs on networked printers.
"""

from __future__ import annotations

import base64
import hashlib
import re
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------

_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


def _base62(n: int) -> str:
    """Encode a non-negative integer as a short base-62 string (deterministic)."""
    if n <= 0:
        return _ALPHABET[0]
    out = []
    while n > 0:
        n, r = divmod(n, 62)
        out.append(_ALPHABET[r])
    return "".join(reversed(out))


def _utf16_len(s: str) -> int:
    """Length of a string measured in UTF-16 code units."""
    return len(s.encode("utf-16-le")) // 2


def _utf16_offset_to_py(s: str, offset: int) -> Optional[int]:
    """Map a UTF-16 code-unit offset to a Python char index.

    Returns None when the offset falls inside a surrogate pair (not a valid
    character boundary).
    """
    if offset < 0:
        return None
    total = 0
    for idx, ch in enumerate(s):
        cu = 2 if ord(ch) > 0xFFFF else 1
        if offset == total:
            return idx
        if offset < total + cu:
            return None
        total += cu
    if offset == total:
        return len(s)
    return None


def _format_duration(seconds: Optional[float]) -> str:
    """Format seconds as m:ss, e.g. 134 -> '2:14'."""
    if seconds is None:
        return "0:00"
    total = int(seconds)
    m, s = divmod(total, 60)
    return f"{m}:{s:02d}"


def _kind_for_mime(mime_type: str) -> str:
    """Derive the media kind from a MIME type."""
    if mime_type.startswith("image/"):
        return "image"
    if mime_type.startswith("audio/"):
        return "audio"
    if mime_type.startswith("video/"):
        return "video"
    return "unknown"


_FIELD_MAP = {
    "namedStyleType": "named_style_type",
    "alignment": "alignment",
    "lineSpacing": "line_spacing",
    "indentFirstLine": "indent_first_line",
    "indentStart": "indent_start",
    "spaceAbove": "space_above",
    "spaceBelow": "space_below",
    "direction": "direction",
    "keepWithNext": "keep_with_next",
    "bold": "bold",
    "italic": "italic",
    "underline": "underline",
    "strikethrough": "strikethrough",
    "smallCaps": "small_caps",
    "fontSize": "font_size",
    "weightedFontFamily": "weighted_font_family",
    "baselineOffset": "baseline_offset",
    "pageSize": "page_size",
    "marginTop": "margin_top",
    "marginBottom": "margin_bottom",
    "marginLeft": "margin_left",
    "marginRight": "margin_right",
    "pageNumberStart": "page_number_start",
}


def _job_matches_which(job: "PrintJob", which: str) -> bool:
    """CUPS-style which-jobs filter."""
    state = job.job_state
    if which == "all":
        return True
    if which == "not-completed":
        return state != "completed"
    if which == "completed":
        return state == "completed"
    if which == "canceled":
        return state == "canceled"
    if which == "aborted":
        return state == "aborted"
    if which == "pending":
        return state in ("pending", "pending-held")
    if which == "pending-held":
        return state == "pending-held"
    if which == "processing":
        return state in ("processing", "processing-stopped")
    if which == "processing-stopped":
        return state == "processing-stopped"
    return True


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class Dimension(BaseModel):
    """A length expressed in points (1/72 inch)."""

    magnitude: float = Field(default=0.0, ge=0, description="Numeric magnitude of the dimension.")
    unit: str = Field(default="PT", description="Unit of the dimension; always PT.")


class WeightedFontFamily(BaseModel):
    """A font family paired with a numeric weight."""

    font_family: Optional[str] = Field(default=None, description="Font family name, e.g. Arial.")
    weight: Optional[int] = Field(default=None, ge=100, le=900, description="Font weight (100-900).")


class TextStyle(BaseModel):
    """Google Docs TextStyle applied to a run of text."""

    bold: Optional[bool] = Field(default=None, description="Whether the text is bold.")
    italic: Optional[bool] = Field(default=None, description="Whether the text is italic.")
    underline: Optional[bool] = Field(default=None, description="Whether the text is underlined.")
    strikethrough: Optional[bool] = Field(default=None, description="Whether the text has a strikethrough.")
    small_caps: Optional[bool] = Field(default=None, description="Whether the text is rendered in small caps.")
    font_size: Optional[Dimension] = Field(default=None, description="Font size as a Dimension.")
    weighted_font_family: Optional[WeightedFontFamily] = Field(default=None, description="Font family and weight.")
    baseline_offset: Optional[str] = Field(default=None, description="Baseline offset: NONE, SUPERSCRIPT, or SUBSCRIPT.")


class ParagraphStyle(BaseModel):
    """Google Docs ParagraphStyle."""

    named_style_type: Optional[str] = Field(default=None, description="Named style type, e.g. NORMAL_TEXT or HEADING_1.")
    alignment: Optional[str] = Field(default=None, description="Text alignment: START, CENTER, END, or JUSTIFIED.")
    line_spacing: Optional[float] = Field(default=None, description="Line spacing as a percentage; 100 equals 1.0.")
    indent_first_line: Optional[Dimension] = Field(default=None, description="First-line indent.")
    indent_start: Optional[Dimension] = Field(default=None, description="Left indent.")
    space_above: Optional[Dimension] = Field(default=None, description="Space above the paragraph.")
    space_below: Optional[Dimension] = Field(default=None, description="Space below the paragraph.")
    direction: Optional[str] = Field(default=None, description="Text direction: LEFT_TO_RIGHT or RIGHT_TO_LEFT.")
    keep_with_next: Optional[bool] = Field(default=None, description="Whether the paragraph stays with the next one.")


class Bullet(BaseModel):
    """Bullet information attached to a paragraph."""

    list_id: Optional[str] = Field(default=None, description="ID of the list this bullet belongs to.")
    nesting_level: Optional[int] = Field(default=None, ge=0, description="Nesting level of the bullet.")
    text_style: Optional[TextStyle] = Field(default=None, description="Text style applied to the bullet glyph.")


class TextRun(BaseModel):
    """A run of text inside a paragraph."""

    content: str = Field(default="", description="Run text; a paragraph's final run ends with a newline.")
    text_style: Optional[TextStyle] = Field(default=None, description="Text style for this run.")


class PageBreak(BaseModel):
    """A page break element."""

    text_style: Optional[TextStyle] = Field(default=None, description="Text style of the page break.")


class AutoText(BaseModel):
    """An auto-text element such as a page number."""

    type: Optional[str] = Field(default=None, description="Auto-text type, e.g. PAGE_NUMBER.")
    text_style: Optional[TextStyle] = Field(default=None, description="Text style of the auto text.")


class ObjectSize(BaseModel):
    """Width and height of an embedded object."""

    height: Optional[Dimension] = Field(default=None, description="Object height.")
    width: Optional[Dimension] = Field(default=None, description="Object width.")


class EmbeddedObject(BaseModel):
    """An image, audio, or video object embedded in a document."""

    kind: Optional[str] = Field(default=None, description="Object kind: IMAGE, AUDIO, or VIDEO.")
    title: Optional[str] = Field(default=None, description="Optional title.")
    description: Optional[str] = Field(default=None, description="Optional description.")
    uri: Optional[str] = Field(default=None, description="Source URI for an inline image.")
    file_id: Optional[str] = Field(default=None, description="MediaFile id for embedded media.")
    content_uri: Optional[str] = Field(default=None, description="Content URI of the embedded object.")
    mime_type: Optional[str] = Field(default=None, description="MIME type of the embedded object.")
    size_bytes: Optional[int] = Field(default=None, ge=0, description="Size of the embedded object in bytes.")
    duration_seconds: Optional[float] = Field(default=None, ge=0, description="Playback duration for audio/video.")
    object_size: Optional[ObjectSize] = Field(default=None, description="Rendered size of the object.")


class InlineObjectProperties(BaseModel):
    """Properties of an inline object."""

    embedded_object: Optional[EmbeddedObject] = Field(default=None, description="The embedded object.")


class InlineObjectElement(BaseModel):
    """An inline object element inside a paragraph."""

    inline_object_id: Optional[str] = Field(default=None, description="ID of the inline object, kix.*.")
    inline_object_properties: Optional[InlineObjectProperties] = Field(default=None, description="Properties of the object.")


class ParagraphElement(BaseModel):
    """A single element inside a paragraph: text run, inline object, page break, or auto text."""

    start_index: Optional[int] = Field(default=None, ge=0, description="Start index (UTF-16 code units).")
    end_index: Optional[int] = Field(default=None, ge=0, description="End index (UTF-16 code units).")
    text_run: Optional[TextRun] = Field(default=None, description="Text run element.")
    inline_object_element: Optional[InlineObjectElement] = Field(default=None, description="Inline object element.")
    page_break: Optional[PageBreak] = Field(default=None, description="Page break element.")
    auto_text: Optional[AutoText] = Field(default=None, description="Auto text element.")


class SectionStyle(BaseModel):
    """Style of a section break."""

    section_type: Optional[str] = Field(default=None, description="Section type, e.g. CONTINUOUS.")
    content_direction: Optional[str] = Field(default=None, description="Content direction, e.g. LEFT_TO_RIGHT.")


class SectionBreak(BaseModel):
    """A section break structural element."""

    section_style: Optional[SectionStyle] = Field(default=None, description="Style of the section break.")


class Paragraph(BaseModel):
    """A paragraph structural element."""

    elements: List[ParagraphElement] = Field(default_factory=list, description="Paragraph elements.")
    paragraph_style: Optional[ParagraphStyle] = Field(default=None, description="Paragraph style.")
    bullet: Optional[Bullet] = Field(default=None, description="Bullet information.")


class TableCell(BaseModel):
    """A cell inside a table."""

    start_index: Optional[int] = Field(default=None, ge=0, description="Start index of the cell.")
    end_index: Optional[int] = Field(default=None, ge=0, description="End index of the cell.")
    content: List["StructuralElement"] = Field(default_factory=list, description="Cell content (paragraphs).")


class TableRow(BaseModel):
    """A row inside a table."""

    start_index: Optional[int] = Field(default=None, ge=0, description="Start index of the row.")
    end_index: Optional[int] = Field(default=None, ge=0, description="End index of the row.")
    table_cells: List[TableCell] = Field(default_factory=list, description="Cells in the row.")


class Table(BaseModel):
    """A table structural element."""

    start_index: Optional[int] = Field(default=None, ge=0, description="Start index of the table.")
    end_index: Optional[int] = Field(default=None, ge=0, description="End index of the table.")
    rows: int = Field(default=0, ge=0, description="Number of rows.")
    columns: int = Field(default=0, ge=0, description="Number of columns.")
    table_rows: List[TableRow] = Field(default_factory=list, description="Rows of the table.")


class StructuralElement(BaseModel):
    """An ordered element of the body: section break, paragraph, or table."""

    start_index: Optional[int] = Field(default=None, ge=0, description="Start index (UTF-16 code units).")
    end_index: Optional[int] = Field(default=None, ge=0, description="End index (UTF-16 code units).")
    paragraph: Optional[Paragraph] = Field(default=None, description="Paragraph element.")
    section_break: Optional[SectionBreak] = Field(default=None, description="Section break element.")
    table: Optional[Table] = Field(default=None, description="Table element.")


TableCell.model_rebuild()


class Body(BaseModel):
    """The body of a document tab."""

    content: List[StructuralElement] = Field(default_factory=list, description="Ordered structural elements.")


class PageSize(BaseModel):
    """Page width and height."""

    height: Optional[Dimension] = Field(default=None, description="Page height.")
    width: Optional[Dimension] = Field(default=None, description="Page width.")


class DocumentStyle(BaseModel):
    """Page setup for a document."""

    page_size: Optional[PageSize] = Field(default=None, description="Page size.")
    margin_top: Optional[Dimension] = Field(default=None, description="Top margin.")
    margin_bottom: Optional[Dimension] = Field(default=None, description="Bottom margin.")
    margin_left: Optional[Dimension] = Field(default=None, description="Left margin.")
    margin_right: Optional[Dimension] = Field(default=None, description="Right margin.")
    page_number_start: Optional[int] = Field(default=None, ge=0, description="Page number start.")


class NamedStyle(BaseModel):
    """A named style entry."""

    named_style_type: Optional[str] = Field(default=None, description="Named style type.")
    paragraph_style: Optional[ParagraphStyle] = Field(default=None, description="Paragraph style for the named style.")
    text_style: Optional[TextStyle] = Field(default=None, description="Text style for the named style.")


class NamedStyles(BaseModel):
    """The collection of named styles on a document."""

    styles: List[NamedStyle] = Field(default_factory=list, description="Named styles in the document.")


class NestedListProperties(BaseModel):
    """Properties for one nesting level of a list."""

    glyph_type: Optional[str] = Field(default=None, description="Glyph type, e.g. GLYPH_TYPE_BULLET.")
    glyph_preset: Optional[str] = Field(default=None, description="Glyph preset, e.g. BULLET_DISC_CIRCLE_SQUARE.")
    start_number: Optional[int] = Field(default=None, ge=0, description="Start number for numbered lists.")


class ListDef(BaseModel):
    """A list definition keyed by a kix.* list id."""

    list_id: Optional[str] = Field(default=None, description="List ID, e.g. kix.list1.")
    glyph_preset: Optional[str] = Field(default=None, description="Default glyph preset.")
    nesting_levels: Dict[str, NestedListProperties] = Field(default_factory=dict, description="Nesting level properties.")


class TabProperties(BaseModel):
    """Properties of a document tab."""

    tab_id: str = Field(default="t.0", description="Tab ID.")
    title: str = Field(default="", description="Tab title.")
    index: int = Field(default=0, ge=0, description="Tab index.")


class DocumentTab(BaseModel):
    """The body and document style of a tab."""

    body: Body = Field(default_factory=Body, description="Body of the tab.")
    document_style: DocumentStyle = Field(default_factory=DocumentStyle, description="Document style.")


class Tab(BaseModel):
    """A tab within a document."""

    tab_properties: TabProperties = Field(default_factory=TabProperties, description="Tab properties.")
    document_tab: DocumentTab = Field(default_factory=DocumentTab, description="Tab document content.")


class Document(BaseModel):
    """A word-processing document modeled on the Google Docs API documents resource."""

    document_id: str = Field(..., description="Server-assigned unique document ID.")
    title: str = Field(..., description="Document title.")
    revision_id: str = Field(..., description="Opaque revision token; changes on every update.")
    tabs: List[Tab] = Field(default_factory=list, description="Document tabs.")
    named_styles: NamedStyles = Field(default_factory=NamedStyles, description="Named styles.")
    lists: Dict[str, ListDef] = Field(default_factory=dict, description="List definitions keyed by list id.")
    created_time: str = Field(default="", description="ISO 8601 creation time.")
    modified_time: str = Field(default="", description="ISO 8601 modification time.")


class MediaFile(BaseModel):
    """An uploaded media asset modeled on the Google Drive API files resource."""

    file_id: str = Field(..., description="Server-assigned file ID.")
    name: str = Field(..., description="File name including extension.")
    mime_type: str = Field(..., description="MIME type of the file.")
    kind: str = Field(..., description="Derived kind: image, audio, or video.")
    size_bytes: int = Field(..., ge=0, description="File size in bytes.")
    duration_seconds: Optional[float] = Field(default=None, ge=0, description="Playback duration for audio/video.")
    md5_checksum: str = Field(default="", description="MD5 checksum of the content.")
    created_time: str = Field(default="", description="ISO 8601 upload time.")
    content_uri: str = Field(default="", description="Public content URI.")


class Printer(BaseModel):
    """An IPP printer object with capabilities and state."""

    printer_id: str = Field(..., description="Stable printer identifier.")
    printer_uri: str = Field(..., description="IPP URI.")
    printer_name: str = Field(..., description="Human-readable printer name.")
    printer_location: Optional[str] = Field(default="", description="Physical location.")
    printer_make_and_model: str = Field(..., description="Make and model.")
    printer_state: str = Field(default="idle", description="idle, processing, or stopped.")
    printer_state_reasons: List[str] = Field(default_factory=lambda: ["none"], description="RFC 8011 state reasons.")
    printer_is_accepting_jobs: bool = Field(default=True, description="Whether the printer accepts new jobs.")
    queued_job_count: int = Field(default=0, ge=0, description="Number of non-terminating jobs.")
    color_supported: bool = Field(..., description="Whether the printer supports color.")
    document_format_supported: List[str] = Field(default_factory=list, description="Accepted document formats.")
    media_supported: List[str] = Field(default_factory=list, description="PWG media names supported.")
    media_ready: List[str] = Field(default_factory=list, description="Currently loaded media.")
    sides_supported: List[str] = Field(default_factory=list, description="Supported sides values.")
    print_quality_supported: List[str] = Field(default_factory=list, description="Supported print qualities.")
    copies_supported: str = Field(default="1-999", description="Supported copies range.")
    printer_resolution: str = Field(default="600dpi", description="Output resolution.")
    pages_per_minute: int = Field(default=40, gt=0, description="Throughput in pages per minute.")
    multiple_document_jobs_supported: bool = Field(default=True, description="Whether multiple documents per job are supported.")


class PrintJob(BaseModel):
    """An IPP print job with lifecycle state and progress counters."""

    job_id: int = Field(..., ge=1, description="Monotonic job number.")
    job_uri: str = Field(..., description="IPP job URI.")
    job_printer_uri: str = Field(..., description="URI of the assigned printer.")
    job_name: str = Field(..., description="Human-readable job name.")
    job_originating_user_name: str = Field(default="ching", description="User who submitted the job.")
    number_of_documents: int = Field(default=0, ge=0, description="Number of attached documents.")
    job_state: str = Field(default="pending", description="Lifecycle state.")
    job_state_reasons: List[str] = Field(default_factory=lambda: ["none"], description="RFC 8011 state reasons.")
    job_state_message: Optional[str] = Field(default=None, description="Optional progress message.")
    document_format: str = Field(default="application/pdf", description="Format of the attached document data.")
    copies: int = Field(default=1, ge=1, description="Requested copies.")
    sides: str = Field(default="one-sided", description="Requested sides.")
    media: str = Field(default="na_letter_8.5x11in", description="Requested media.")
    print_quality: str = Field(default="normal", description="Requested print quality.")
    orientation_requested: str = Field(default="portrait", description="Requested orientation.")
    job_priority: int = Field(default=50, ge=1, le=100, description="Scheduling priority 1..100.")
    job_k_octets: int = Field(default=0, ge=0, description="Job size in kilobytes.")
    job_impressions: int = Field(default=0, ge=0, description="Impressions (sides) per document.")
    job_media_sheets: int = Field(default=1, ge=1, description="Total media sheets for the job.")
    job_impressions_completed: int = Field(default=0, ge=0, description="Impressions completed.")
    job_media_sheets_completed: int = Field(default=0, ge=0, description="Media sheets completed.")
    time_at_creation: Optional[int] = Field(default=None, description="Epoch seconds at creation.")
    time_at_processing: Optional[int] = Field(default=None, description="Epoch seconds when processing began.")
    time_at_completed: Optional[int] = Field(default=None, description="Epoch seconds when completed.")
    source_document_id: Optional[str] = Field(default=None, description="Source document ID.")


# ---------------------------------------------------------------------------
# Model-constructing helpers
# ---------------------------------------------------------------------------


def _element_length(pe: ParagraphElement) -> int:
    """Length in UTF-16 code units of a paragraph element."""
    if pe.text_run is not None:
        return _utf16_len(pe.text_run.content)
    return 1


def _paragraph_length(p: Paragraph) -> int:
    return sum(_element_length(pe) for pe in p.elements)


def _ensure_ends_with_newline(elements: List[ParagraphElement]) -> None:
    """Ensure the last text run of a paragraph ends with a newline."""
    if elements and elements[-1].text_run is not None:
        if not elements[-1].text_run.content.endswith("\n"):
            elements[-1].text_run.content += "\n"
    else:
        elements.append(ParagraphElement(text_run=TextRun(content="\n", text_style=None)))


def _paragraph_ends_with_newline(p: Paragraph) -> bool:
    return bool(p.elements) and p.elements[-1].text_run is not None and p.elements[-1].text_run.content.endswith("\n")


def _copy_style(style: Optional[ParagraphStyle]) -> Optional[ParagraphStyle]:
    if style is None:
        return None
    return style.model_copy(deep=True)


def _copy_bullet(bullet: Optional[Bullet]) -> Optional[Bullet]:
    if bullet is None:
        return None
    return bullet.model_copy(deep=True)


def _new_empty_paragraph_element() -> StructuralElement:
    """A body-level empty paragraph (a single text run containing a newline)."""
    return StructuralElement(
        paragraph=Paragraph(
            elements=[ParagraphElement(text_run=TextRun(content="\n", text_style=None))],
            paragraph_style=ParagraphStyle(named_style_type="NORMAL_TEXT", direction="LEFT_TO_RIGHT"),
        )
    )


def _split_paragraph_elements(elements: List[ParagraphElement], offset: int):
    """Split a paragraph's elements at a UTF-16 offset.

    Returns (prefix, suffix); prefix is None when the offset is not a valid
    character boundary.
    """
    prefix = []
    suffix = []
    remaining = offset
    for elem in elements:
        length = _element_length(elem)
        if remaining >= length:
            prefix.append(elem)
            remaining -= length
        elif remaining == 0:
            suffix.append(elem)
        else:
            if elem.text_run is not None:
                content = elem.text_run.content
                py_off = _utf16_offset_to_py(content, remaining)
                if py_off is None:
                    return None, None
                style = elem.text_run.text_style
                prefix.append(ParagraphElement(text_run=TextRun(content=content[:py_off], text_style=style)))
                suffix.append(ParagraphElement(text_run=TextRun(content=content[py_off:], text_style=style)))
            else:
                return None, None
            remaining = 0
    return prefix, suffix


def _delete_from_elements(elements: List[ParagraphElement], del_start: int, del_end: int):
    """Remove the UTF-16 range [del_start, del_end) from paragraph elements.

    Returns (new_elements, ok). ok is False when the range splits a surrogate
    pair or an inline object (invalid deletion).
    """
    if del_start >= del_end:
        return list(elements), True
    result = []
    cum = 0
    ok = True
    for elem in elements:
        length = _element_length(elem)
        elem_start = cum
        elem_end = cum + length
        cum = elem_end
        ov_start = max(del_start, elem_start)
        ov_end = min(del_end, elem_end)
        if ov_end <= ov_start:
            result.append(elem)
            continue
        if elem.text_run is None:
            if ov_start == elem_start and ov_end == elem_end:
                continue
            ok = False
            continue
        content = elem.text_run.content
        py_start = _utf16_offset_to_py(content, ov_start - elem_start)
        py_end = _utf16_offset_to_py(content, ov_end - elem_start)
        if py_start is None or py_end is None:
            ok = False
            continue
        new_content = content[:py_start] + content[py_end:]
        if new_content:
            result.append(ParagraphElement(text_run=TextRun(content=new_content, text_style=elem.text_run.text_style)))
    return result, ok


def _post_process_deletion(content: List[StructuralElement]) -> List[StructuralElement]:
    """Clean up after text deletion: drop emptied paragraphs and merge split ones."""
    content = [e for e in content if not (e.paragraph is not None and not e.paragraph.elements)]
    result = []
    i = 0
    while i < len(content):
        element = content[i]
        if element.paragraph is None or _paragraph_ends_with_newline(element.paragraph):
            result.append(element)
            i += 1
            continue
        para = element.paragraph
        if i + 1 < len(content) and content[i + 1].paragraph is not None:
            next_para = content[i + 1].paragraph
            para.elements.extend(next_para.elements)
            _ensure_ends_with_newline(para.elements)
            result.append(element)
            i += 2
        else:
            _ensure_ends_with_newline(para.elements)
            result.append(element)
            i += 1
    if not result or result[-1].paragraph is None or not result[-1].paragraph.elements:
        result.append(_new_empty_paragraph_element())
    return result


def _recompute_indexes(body: Body) -> int:
    """Recompute start/end indexes for every element in a body; returns body end index."""
    idx = 1
    for element in body.content:
        if element.section_break is not None:
            element.start_index = None
            element.end_index = 1
            continue
        if element.table is not None:
            element.start_index = idx
            element.end_index = idx + 1
            idx += 1
            continue
        if element.paragraph is not None:
            element.start_index = idx
            for pe in element.paragraph.elements:
                pe.start_index = idx
                length = _element_length(pe)
                pe.end_index = idx + length
                idx += length
            element.end_index = idx
    return idx


def _body_end(body: Body) -> int:
    if not body.content:
        return 1
    last = body.content[-1]
    if last.end_index is not None:
        return last.end_index
    return _recompute_indexes(body)


def _find_insert_target(body: Body, index: int):
    """Find the paragraph and in-paragraph offset for an insertion index.

    Returns (structural_element, offset) or None when the index is invalid
    (outside a paragraph or at a table boundary).
    """
    content = body.content
    match_idx = -1
    match_offset = -1
    for i, element in enumerate(content):
        if element.paragraph is None:
            continue
        if element.start_index is not None and element.end_index is not None:
            if element.start_index <= index <= element.end_index:
                match_idx = i
                match_offset = index - element.start_index
    if match_idx == -1:
        return None
    element = content[match_idx]
    p_len = _paragraph_length(element.paragraph)
    if index == element.end_index and match_offset >= p_len:
        nxt = None
        for e in content[match_idx + 1:]:
            if e.section_break is None:
                nxt = e
                break
        if nxt is not None and nxt.table is not None:
            return None
        if nxt is None:
            match_offset = max(0, match_offset - 1)
    return (content[match_idx], match_offset)


def _apply_style_to_range(body: Body, start: int, end: int, apply_func) -> None:
    """Split runs at range boundaries and call apply_func(element) on the overlapping runs."""
    for element in body.content:
        if element.paragraph is None:
            continue
        p = element.paragraph
        p_start = element.start_index
        p_end = element.end_index
        if p_end <= start or p_start >= end:
            continue
        new_elements = []
        for pe in p.elements:
            pe_start = pe.start_index
            pe_end = pe.end_index
            if pe.text_run is None:
                new_elements.append(pe)
                continue
            ov_start = max(start, pe_start)
            ov_end = min(end, pe_end)
            if ov_end <= ov_start:
                new_elements.append(pe)
                continue
            content = pe.text_run.content
            style = pe.text_run.text_style
            pre_off = ov_start - pe_start
            post_off = ov_end - ov_start
            py_pre = _utf16_offset_to_py(content, pre_off)
            py_mid = _utf16_offset_to_py(content, pre_off + post_off)
            if py_pre is None or py_mid is None:
                new_elements.append(pe)
                continue
            prefix = content[:py_pre]
            mid = content[py_pre:py_mid]
            suffix = content[py_mid:]
            if prefix:
                new_elements.append(ParagraphElement(text_run=TextRun(content=prefix, text_style=style)))
            if mid:
                mid_elem = ParagraphElement(text_run=TextRun(content=mid, text_style=style))
                apply_func(mid_elem)
                new_elements.append(mid_elem)
            if suffix:
                new_elements.append(ParagraphElement(text_run=TextRun(content=suffix, text_style=style)))
        p.elements = new_elements


def _update_with_fields(model: BaseModel, updates: dict, fields: str) -> BaseModel:
    """Return a new model of the same type with the given camelCase fields applied."""
    names = [f.strip() for f in fields.split(",") if f.strip()] if fields else list(updates.keys())
    data = model.model_dump()
    for f in names:
        if f not in updates:
            continue
        field_name = _FIELD_MAP.get(f, f)
        if field_name not in model.model_fields:
            continue
        data[field_name] = updates[f]
    return type(model)(**data)


def _default_named_styles() -> NamedStyles:
    """Google default named styles plus the environment accessibility presets."""

    def ns(named, font_size, weight=400, bold=False, line_spacing=115.0, alignment="START"):
        return NamedStyle(
            named_style_type=named,
            paragraph_style=ParagraphStyle(
                named_style_type=named,
                alignment=alignment,
                line_spacing=line_spacing,
                direction="LEFT_TO_RIGHT",
            ),
            text_style=TextStyle(
                font_size=Dimension(magnitude=float(font_size), unit="PT"),
                weighted_font_family=WeightedFontFamily(font_family="Arial", weight=weight),
                bold=True if bold else None,
            ),
        )

    return NamedStyles(styles=[
        ns("NORMAL_TEXT", 11, weight=400),
        ns("HEADING_1", 20, weight=700, bold=True),
        ns("HEADING_2", 16, weight=700, bold=True),
        ns("HEADING_3", 14, weight=700, bold=True),
        ns("HEADING_4", 12, weight=700, bold=True),
        ns("HEADING_5", 11, weight=700, bold=True),
        ns("HEADING_6", 11, weight=400),
        ns("TITLE", 24, weight=700, bold=True),
        ns("SUBTITLE", 18, weight=400),
        ns("DEFAULT", 11, weight=400),
        ns("CLEAR_PRINT", 14, weight=400, line_spacing=150.0),
        ns("LARGE_PRINT", 18, weight=400),
        ns("GIANT_PRINT", 22, weight=400),
    ])


def _default_media() -> Dict[str, MediaFile]:
    return {
        "media_flood_story": MediaFile(
            file_id="media_flood_story",
            name="Flood Story Recording (Ching).mp3",
            mime_type="audio/mpeg",
            kind="audio",
            size_bytes=2147483,
            duration_seconds=134.0,
            md5_checksum="d41d8cd98f00b204e9800998ecf8427e",
            created_time="2024-06-01T14:30:00Z",
            content_uri="https://printroom.local/media/media_flood_story",
        ),
        "media_flood_story_alt": MediaFile(
            file_id="media_flood_story_alt",
            name="Flood Story — Slow Version.wav",
            mime_type="audio/wav",
            kind="audio",
            size_bytes=3355443,
            duration_seconds=168.0,
            md5_checksum="d41d8cd98f00b204e9800998ecf8427e",
            created_time="2024-06-01T14:30:00Z",
            content_uri="https://printroom.local/media/media_flood_story_alt",
        ),
        "media_smartphone_photo": MediaFile(
            file_id="media_smartphone_photo",
            name="Smartphone Basics.jpg",
            mime_type="image/jpeg",
            kind="image",
            size_bytes=1048576,
            duration_seconds=None,
            md5_checksum="d41d8cd98f00b204e9800998ecf8427e",
            created_time="2024-06-01T14:30:00Z",
            content_uri="https://printroom.local/media/media_smartphone_photo",
        ),
        "media_wifi_diagram": MediaFile(
            file_id="media_wifi_diagram",
            name="Wi-Fi Router Diagram.png",
            mime_type="image/png",
            kind="image",
            size_bytes=524288,
            duration_seconds=None,
            md5_checksum="d41d8cd98f00b204e9800998ecf8427e",
            created_time="2024-06-01T14:30:00Z",
            content_uri="https://printroom.local/media/media_wifi_diagram",
        ),
        "media_safety_video": MediaFile(
            file_id="media_safety_video",
            name="Internet Safety Basics.mp4",
            mime_type="video/mp4",
            kind="video",
            size_bytes=4194304,
            duration_seconds=302.0,
            md5_checksum="d41d8cd98f00b204e9800998ecf8427e",
            created_time="2024-06-01T14:30:00Z",
            content_uri="https://printroom.local/media/media_safety_video",
        ),
    }


def _default_printers() -> Dict[str, Printer]:
    def p(pid, name, model, color, media, ready, ppm, res, location=""):
        return Printer(
            printer_id=pid,
            printer_uri="ipp://printroom.local/printers/" + pid.replace("printer_", ""),
            printer_name=name,
            printer_location=location,
            printer_make_and_model=model,
            color_supported=color,
            document_format_supported=["application/pdf", "image/jpeg", "image/png", "text/plain"],
            media_supported=media,
            media_ready=ready,
            sides_supported=["one-sided", "two-sided-long-edge"],
            print_quality_supported=["draft", "normal", "high"],
            copies_supported="1-999",
            printer_resolution=res,
            pages_per_minute=ppm,
            multiple_document_jobs_supported=True,
        )

    return {
        "printer_front_desk_laserjet": p(
            "printer_front_desk_laserjet",
            "Front Desk LaserJet",
            "HP LaserJet Pro M404dn",
            False,
            ["na_letter_8.5x11in", "na_legal_8.5x14in", "iso_a4_210x297mm"],
            ["na_letter_8.5x11in", "iso_a4_210x297mm"],
            40,
            "600dpi",
            "Community Room, Building 2",
        ),
        "printer_classroom_brother": p(
            "printer_classroom_brother",
            "Classroom Brother",
            "Brother HL-L2350DW",
            False,
            ["na_letter_8.5x11in", "na_legal_8.5x14in", "iso_a4_210x297mm", "na_executive_7.25x10.5in"],
            ["na_letter_8.5x11in", "iso_a4_210x297mm"],
            32,
            "600dpi",
            "Classroom 3",
        ),
        "printer_color_ecotank": p(
            "printer_color_ecotank",
            "Color EcoTank",
            "Epson EcoTank ET-2760",
            True,
            ["na_letter_8.5x11in", "na_legal_8.5x14in", "iso_a4_210x297mm", "na_index-4x6_4x6in", "na_5x7_5x7in"],
            ["na_letter_8.5x11in", "iso_a4_210x297mm"],
            10,
            "5760dpi",
            "Art Room",
        ),
        "printer_officejet": p(
            "printer_officejet",
            "OfficeJet Pro",
            "HP OfficeJet Pro 9015e",
            True,
            ["na_letter_8.5x11in", "na_legal_8.5x14in", "iso_a4_210x297mm", "na_number-10_4.125x9.5in"],
            ["na_letter_8.5x11in", "iso_a4_210x297mm"],
            22,
            "4800dpi",
            "Front Office",
        ),
        "printer_copier_canon": p(
            "printer_copier_canon",
            "Copier Canon",
            "Canon imageCLASS MF445dw",
            False,
            ["na_letter_8.5x11in", "na_legal_8.5x14in", "iso_a4_210x297mm"],
            ["na_letter_8.5x11in", "iso_a4_210x297mm"],
            38,
            "600dpi",
            "Copy Room",
        ),
    }


def _default_media_sizes() -> Dict[str, List[float]]:
    """PWG media sizes in points (width, height)."""
    return {
        "na_letter_8.5x11in": [612.0, 792.0],
        "na_legal_8.5x14in": [612.0, 1008.0],
        "na_executive_7.25x10.5in": [522.0, 756.0],
        "na_govt-letter_8x10in": [576.0, 720.0],
        "na_index-4x6_4x6in": [288.0, 432.0],
        "na_index-5x8_5x8in": [360.0, 576.0],
        "na_number-10_4.125x9.5in": [297.0, 684.0],
        "na_5x7_5x7in": [360.0, 504.0],
        "iso_a4_210x297mm": [595.0, 842.0],
        "iso_a5_148x210mm": [420.0, 595.0],
        "iso_a3_297x420mm": [842.0, 1191.0],
    }


class PrintRoomScenario(BaseModel):
    """Top-level scenario model holding the complete PrintRoom state."""

    current_time: str = Field(default="2024-06-01T14:30:00Z", description="Current simulated wall-clock time.")
    current_epoch: int = Field(default=1717252200, description="Current simulated epoch seconds.")
    user_name: str = Field(default="ching", description="Current user.")
    next_document_id: int = Field(default=1, ge=1, description="Counter for document IDs.")
    next_media_id: int = Field(default=1, ge=1, description="Counter for media IDs.")
    next_job_id: int = Field(default=1, ge=1, description="Counter for job IDs.")
    next_object_id: int = Field(default=1, ge=1, description="Counter for inline object IDs.")
    next_list_id: int = Field(default=1, ge=1, description="Counter for list IDs.")
    next_revision_id: int = Field(default=1, ge=1, description="Counter for revision tokens.")
    documents: Dict[str, Document] = Field(default_factory=dict, description="Documents by document_id.")
    media_files: Dict[str, MediaFile] = Field(default_factory=_default_media, description="Media files by file_id.")
    printers: Dict[str, Printer] = Field(default_factory=_default_printers, description="Printers by printer_id.")
    jobs: Dict[int, PrintJob] = Field(default_factory=dict, description="Print jobs by job_id.")
    media_sizes_map: Dict[str, List[float]] = Field(default_factory=_default_media_sizes, description="PWG media sizes in points.")
    supported_mime_types: List[str] = Field(
        default_factory=lambda: ["image/png", "image/jpeg", "image/gif", "audio/mpeg", "audio/wav", "video/mp4"],
        description="Supported media MIME types.",
    )


DATABASE_SCHEMA = [
    Dimension, WeightedFontFamily, TextStyle, ParagraphStyle, Bullet, TextRun,
    PageBreak, AutoText, ObjectSize, EmbeddedObject, InlineObjectProperties,
    InlineObjectElement, ParagraphElement, SectionStyle, SectionBreak, Paragraph,
    TableCell, TableRow, Table, StructuralElement, Body, PageSize, DocumentStyle,
    NamedStyle, NamedStyles, NestedListProperties, ListDef, TabProperties,
    DocumentTab, Tab, Document, MediaFile, Printer, PrintJob, PrintRoomScenario,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

_SUPPORTED_REQUESTS = (
    "insert_text",
    "update_text_style",
    "update_paragraph_style",
    "update_document_style",
    "insert_inline_image",
    "insert_media",
    "create_paragraph_bullets",
    "insert_page_break",
    "delete_content_range",
    "replace_all_text",
    "insert_table",
)


def _request_type(request: dict) -> Optional[str]:
    keys = [k for k in _SUPPORTED_REQUESTS if k in request]
    if len(keys) != 1:
        return None
    return keys[0]


class PrintRoom:
    """Document preparation and printing environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = PrintRoomScenario(**config)

    # -- error helpers ------------------------------------------------------

    def _err(self, code: int, status: str) -> dict:
        return {"error": {"code": code, "status": status}}

    # -- id helpers ---------------------------------------------------------

    def _next_revision(self) -> str:
        rev = "np_" + _base62(1000 + self.config.next_revision_id)
        self.config.next_revision_id += 1
        return rev

    def _next_object_id(self) -> str:
        oid = "kix.object." + str(self.config.next_object_id)
        self.config.next_object_id += 1
        return oid

    def _next_list_id(self) -> str:
        lid = "kix.list" + str(self.config.next_list_id)
        self.config.next_list_id += 1
        return lid

    # -- document helpers ---------------------------------------------------

    def _new_document(self, title: str) -> Document:
        doc_id = "1" + _base62(1000 + self.config.next_document_id)
        self.config.next_document_id += 1
        body = Body(content=[
            StructuralElement(
                end_index=1,
                section_break=SectionBreak(
                    section_style=SectionStyle(section_type="CONTINUOUS", content_direction="LEFT_TO_RIGHT")
                ),
            ),
            _new_empty_paragraph_element(),
        ])
        doc_style = DocumentStyle(
            page_size=PageSize(
                height=Dimension(magnitude=792.0, unit="PT"),
                width=Dimension(magnitude=612.0, unit="PT"),
            ),
            margin_top=Dimension(magnitude=72.0, unit="PT"),
            margin_bottom=Dimension(magnitude=72.0, unit="PT"),
            margin_left=Dimension(magnitude=72.0, unit="PT"),
            margin_right=Dimension(magnitude=72.0, unit="PT"),
            page_number_start=1,
        )
        _recompute_indexes(body)
        return Document(
            document_id=doc_id,
            title=title,
            revision_id=self._next_revision(),
            tabs=[Tab(
                tab_properties=TabProperties(tab_id="t.0", title=title, index=0),
                document_tab=DocumentTab(body=body, document_style=doc_style),
            )],
            named_styles=_default_named_styles(),
            lists={},
            created_time=self.config.current_time,
            modified_time=self.config.current_time,
        )

    def _location_index(self, body: Body, location: dict) -> Optional[int]:
        if "index" in location:
            return location["index"]
        if "end_of_segment_location" in location:
            return _body_end(body)
        return None

    def _apply_insert_text(self, body: Body, text: str, index: int) -> bool:
        target = _find_insert_target(body, index)
        if target is None:
            return False
        element, offset = target
        paragraph = element.paragraph
        prefix, suffix = _split_paragraph_elements(paragraph.elements, offset)
        if prefix is None:
            return False
        parts = text.split("\n")
        if len(parts) == 1:
            new_elements = list(prefix)
            if parts[0]:
                new_elements.append(ParagraphElement(text_run=TextRun(content=parts[0], text_style=None)))
            new_elements.extend(suffix)
            _ensure_ends_with_newline(new_elements)
            paragraph.elements = new_elements
            return True
        new_elements = list(prefix)
        if parts[0]:
            new_elements.append(ParagraphElement(text_run=TextRun(content=parts[0], text_style=None)))
        _ensure_ends_with_newline(new_elements)
        paragraph.elements = new_elements
        style = paragraph.paragraph_style
        bullet = paragraph.bullet
        new_paragraphs = []
        for i in range(1, len(parts)):
            pe_list = []
            if parts[i]:
                pe_list.append(ParagraphElement(text_run=TextRun(content=parts[i], text_style=None)))
            if i == len(parts) - 1:
                pe_list.extend(suffix)
            _ensure_ends_with_newline(pe_list)
            new_paragraphs.append(Paragraph(
                elements=pe_list,
                paragraph_style=_copy_style(style),
                bullet=_copy_bullet(bullet),
            ))
        pos = -1
        for i, e in enumerate(body.content):
            if e is element:
                pos = i
                break
        if pos == -1:
            return False
        insert_at = pos + 1
        for np in new_paragraphs:
            body.content.insert(insert_at, StructuralElement(paragraph=np))
            insert_at += 1
        return True

    def _insert_inline_element(self, body: Body, index: int, new_pe: ParagraphElement) -> bool:
        target = _find_insert_target(body, index)
        if target is None:
            return False
        element, offset = target
        new_elems = _split_paragraph_elements(element.paragraph.elements, offset)
        if new_elems[0] is None:
            return False
        prefix, suffix = new_elems
        element.paragraph.elements = prefix + [new_pe] + suffix
        return True

    def _coerce_object_size(self, size: Optional[dict]) -> Optional[ObjectSize]:
        if not size:
            return None
        data = {}
        if "height" in size and isinstance(size["height"], dict):
            data["height"] = Dimension(**size["height"])
        if "width" in size and isinstance(size["width"], dict):
            data["width"] = Dimension(**size["width"])
        if not data:
            return None
        return ObjectSize(**data)

    def _apply_delete_range(self, body: Body, start: int, end: int) -> bool:
        body_end = _body_end(body)
        if start < 1 or end < start or end > body_end - 1:
            return False
        new_content = []
        for element in body.content:
            if element.section_break is not None:
                new_content.append(element)
                continue
            if element.table is not None:
                t_start = element.start_index
                t_end = element.end_index
                if t_end > start and t_start < end:
                    if not (t_start >= start and t_end <= end):
                        return False
                    continue
                new_content.append(element)
                continue
            if element.paragraph is not None:
                p = element.paragraph
                p_start = element.start_index
                p_end = element.end_index
                if p_end <= start or p_start >= end:
                    new_content.append(element)
                    continue
                del_start = max(start, p_start) - p_start
                del_end = min(end, p_end) - p_start
                p.elements, ok = _delete_from_elements(p.elements, del_start, del_end)
                if not ok:
                    return False
                new_content.append(element)
        body.content = _post_process_deletion(new_content)
        return True

    def _apply_request(self, doc: Document, request: dict):
        """Apply one request to a document clone. Returns (ok, reply, error)."""
        rtype = _request_type(request)
        if rtype is None:
            return False, None, self._err(400, "INVALID_ARGUMENT")
        payload = request[rtype]
        body = doc.tabs[0].document_tab.body
        doc_style = doc.tabs[0].document_tab.document_style

        if rtype == "insert_text":
            text = payload.get("text", "")
            if not text:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            location = payload.get("location")
            if location is None:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            index = self._location_index(body, location)
            if index is None:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            if not self._apply_insert_text(body, text, index):
                return False, None, self._err(400, "INVALID_ARGUMENT")
            _recompute_indexes(body)
            return True, {"insert_text": {}}, None

        if rtype == "update_text_style":
            range_ = payload.get("range")
            if not range_ or "start_index" not in range_ or "end_index" not in range_:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            start, end = range_["start_index"], range_["end_index"]
            body_end = _body_end(body)
            if start < 1 or end <= start or end > body_end:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            text_style = payload.get("text_style") or {}
            fields = payload.get("fields", "")

            def apply_style(pe):
                pe.text_run.text_style = _update_with_fields(
                    pe.text_run.text_style or TextStyle(), text_style, fields
                )

            _apply_style_to_range(body, start, end, apply_style)
            _recompute_indexes(body)
            return True, {}, None

        if rtype == "update_paragraph_style":
            range_ = payload.get("range")
            if not range_ or "start_index" not in range_ or "end_index" not in range_:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            start, end = range_["start_index"], range_["end_index"]
            body_end = _body_end(body)
            if start < 1 or end <= start or end > body_end:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            paragraph_style = payload.get("paragraph_style") or {}
            fields = payload.get("fields", "")
            for element in body.content:
                if element.paragraph is None:
                    continue
                if element.end_index <= start or element.start_index >= end:
                    continue
                existing = element.paragraph.paragraph_style or ParagraphStyle()
                element.paragraph.paragraph_style = _update_with_fields(existing, paragraph_style, fields)
            _recompute_indexes(body)
            return True, {}, None

        if rtype == "update_document_style":
            style_dict = payload.get("document_style") or {}
            fields = payload.get("fields", "")
            doc.tabs[0].document_tab.document_style = _update_with_fields(doc_style, style_dict, fields)
            return True, {}, None

        if rtype == "insert_inline_image":
            uri = payload.get("uri", "")
            if len(uri) > 2048:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            if not uri.startswith(("http://", "https://")):
                return False, None, self._err(400, "INVALID_ARGUMENT")
            ext = uri.rsplit(".", 1)[-1].lower() if "." in uri else ""
            if ext not in ("png", "jpg", "jpeg", "gif"):
                return False, None, self._err(400, "INVALID_ARGUMENT")
            location = payload.get("location")
            if location is None:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            index = self._location_index(body, location)
            if index is None:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            obj_id = self._next_object_id()
            embedded = EmbeddedObject(
                kind="IMAGE",
                title=uri.rsplit("/", 1)[-1],
                uri=uri,
                object_size=self._coerce_object_size(payload.get("object_size")),
            )
            inline_pe = ParagraphElement(
                inline_object_element=InlineObjectElement(
                    inline_object_id=obj_id,
                    inline_object_properties=InlineObjectProperties(embedded_object=embedded),
                )
            )
            if not self._insert_inline_element(body, index, inline_pe):
                return False, None, self._err(400, "INVALID_ARGUMENT")
            _recompute_indexes(body)
            return True, {"insert_inline_image": {"object_id": obj_id}}, None

        if rtype == "insert_media":
            media_file_id = payload.get("media_file_id")
            if media_file_id not in self.config.media_files:
                return False, None, self._err(404, "NOT_FOUND")
            media = self.config.media_files[media_file_id]
            location = payload.get("location")
            if location is None:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            index = self._location_index(body, location)
            if index is None:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            target = _find_insert_target(body, index)
            if target is None:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            element, offset = target
            obj_id = self._next_object_id()
            embedded = EmbeddedObject(
                kind=media.kind.upper(),
                title=media.name,
                file_id=media.file_id,
                content_uri=media.content_uri,
                mime_type=media.mime_type,
                size_bytes=media.size_bytes,
                duration_seconds=media.duration_seconds,
                object_size=self._coerce_object_size(payload.get("object_size")),
            )
            inline_pe = ParagraphElement(
                inline_object_element=InlineObjectElement(
                    inline_object_id=obj_id,
                    inline_object_properties=InlineObjectProperties(embedded_object=embedded),
                )
            )
            prefix, suffix = _split_paragraph_elements(element.paragraph.elements, offset)
            if prefix is None:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            element.paragraph.elements = prefix + [inline_pe] + suffix
            if media.kind in ("audio", "video"):
                if media.kind == "audio":
                    caption = "🎧 Demonstration: {} ({})".format(media.name, _format_duration(media.duration_seconds))
                else:
                    caption = "🎬 Video: {} ({})".format(media.name, _format_duration(media.duration_seconds))
                caption_para = Paragraph(
                    elements=[ParagraphElement(text_run=TextRun(content=caption + "\n", text_style=None))],
                    paragraph_style=ParagraphStyle(named_style_type="NORMAL_TEXT", direction="LEFT_TO_RIGHT"),
                )
                pos = -1
                for i, e in enumerate(body.content):
                    if e is element:
                        pos = i
                        break
                if pos == -1:
                    return False, None, self._err(400, "INVALID_ARGUMENT")
                body.content.insert(pos + 1, StructuralElement(paragraph=caption_para))
            _recompute_indexes(body)
            return True, {"insert_inline_image": {"object_id": obj_id}}, None

        if rtype == "create_paragraph_bullets":
            range_ = payload.get("range")
            if not range_ or "start_index" not in range_ or "end_index" not in range_:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            start, end = range_["start_index"], range_["end_index"]
            bullet_preset = payload.get("bullet_preset", "BULLET_DISC_CIRCLE_SQUARE")
            list_id = self._next_list_id()
            doc.lists[list_id] = ListDef(list_id=list_id, glyph_preset=bullet_preset, nesting_levels={})
            for element in body.content:
                if element.paragraph is None:
                    continue
                if element.end_index <= start or element.start_index >= end:
                    continue
                element.paragraph.bullet = Bullet(list_id=list_id, nesting_level=0, text_style=None)
            return True, {}, None

        if rtype == "insert_page_break":
            location = payload.get("location")
            if location is None:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            index = self._location_index(body, location)
            if index is None:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            pe = ParagraphElement(page_break=PageBreak(text_style=None))
            if not self._insert_inline_element(body, index, pe):
                return False, None, self._err(400, "INVALID_ARGUMENT")
            _recompute_indexes(body)
            return True, {}, None

        if rtype == "delete_content_range":
            range_ = payload.get("range")
            if not range_ or "start_index" not in range_ or "end_index" not in range_:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            start, end = range_["start_index"], range_["end_index"]
            if start == end:
                return True, {}, None
            if not self._apply_delete_range(body, start, end):
                return False, None, self._err(400, "INVALID_ARGUMENT")
            _recompute_indexes(body)
            return True, {}, None

        if rtype == "replace_all_text":
            replace_text = payload.get("replace_text", "")
            contains = payload.get("contains_text") or {}
            old = contains.get("text", "")
            if not old:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            match_case = contains.get("match_case", False)
            total = 0
            if match_case:
                for element in body.content:
                    if element.paragraph is None:
                        continue
                    for pe in element.paragraph.elements:
                        if pe.text_run is None:
                            continue
                        content = pe.text_run.content
                        count = content.count(old)
                        if count:
                            pe.text_run.content = content.replace(old, replace_text)
                            total += count
            else:
                pattern = re.compile(re.escape(old), re.IGNORECASE)
                for element in body.content:
                    if element.paragraph is None:
                        continue
                    for pe in element.paragraph.elements:
                        if pe.text_run is None:
                            continue
                        content = pe.text_run.content
                        matches = pattern.findall(content)
                        if matches:
                            pe.text_run.content = pattern.sub(lambda m: replace_text, content)
                            total += len(matches)
            _recompute_indexes(body)
            return True, {"replace_all_text": {"occurrences_changed": total}}, None

        if rtype == "insert_table":
            rows = payload.get("rows", 0)
            columns = payload.get("columns", 0)
            if rows < 1 or columns < 1:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            location = payload.get("location")
            if location is None:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            index = self._location_index(body, location)
            if index is None:
                return False, None, self._err(400, "INVALID_ARGUMENT")
            pos = None
            for i, element in enumerate(body.content):
                if element.paragraph is not None and element.start_index == index:
                    pos = i
                    break
            if pos is None:
                if index == _body_end(body):
                    pos = len(body.content)
                else:
                    return False, None, self._err(400, "INVALID_ARGUMENT")
            table_rows = []
            for _ in range(rows):
                cells = [TableCell(content=[_new_empty_paragraph_element()]) for _ in range(columns)]
                table_rows.append(TableRow(table_cells=cells))
            table = Table(rows=rows, columns=columns, table_rows=table_rows)
            body.content.insert(pos, StructuralElement(table=table))
            if body.content and body.content[-1].table is not None:
                body.content.append(_new_empty_paragraph_element())
            _recompute_indexes(body)
            return True, {}, None

        return False, None, self._err(400, "INVALID_ARGUMENT")

    def _estimate_pages(self, doc: Document) -> int:
        body = doc.tabs[0].document_tab.body
        pages = 1
        for element in body.content:
            if element.table is not None:
                pages += 1
                continue
            if element.paragraph is None:
                continue
            p = element.paragraph
            has_page_break = any(pe.page_break is not None for pe in p.elements)
            if has_page_break:
                pages += 1
            text_len = 0
            object_units = 0
            for pe in p.elements:
                if pe.text_run is not None:
                    text_len += _utf16_len(pe.text_run.content.rstrip("\n"))
                elif pe.inline_object_element is not None:
                    object_units += 1
            lines = (text_len + object_units * 3 + 89) // 90
            pages += max(0, (lines + 35) // 36 - 1)
            pages += object_units // 3
        return max(1, pages)

    def _plain_text(self, doc: Document) -> str:
        body = doc.tabs[0].document_tab.body
        parts = []
        for element in body.content:
            if element.paragraph is None:
                continue
            for pe in element.paragraph.elements:
                if pe.text_run is not None:
                    parts.append(pe.text_run.content)
        return "".join(parts)

    def _large_print_warnings(self, doc: Document) -> List[str]:
        warnings = []
        body = doc.tabs[0].document_tab.body
        doc_style = doc.tabs[0].document_tab.document_style
        for element in body.content:
            if element.paragraph is None:
                continue
            p = element.paragraph
            line_spacing = p.paragraph_style.line_spacing if p.paragraph_style else None
            if line_spacing is not None and line_spacing < 115:
                warnings.append(
                    f"Paragraph starting at index {element.start_index} has line spacing below 115 ({line_spacing})."
                )
            for pe in p.elements:
                if pe.text_run is None:
                    continue
                ts = pe.text_run.text_style
                if ts is None:
                    continue
                if ts.font_size is not None and ts.font_size.magnitude < 16:
                    warnings.append(
                        f"Text run at index {pe.start_index} uses font size {ts.font_size.magnitude} pt "
                        "(below the 16 pt large-print floor)."
                    )
                if (
                    ts.weighted_font_family is not None
                    and ts.weighted_font_family.font_family
                    and ts.weighted_font_family.font_family.lower() != "arial"
                ):
                    warnings.append(
                        f"Text run at index {pe.start_index} uses non-Arial font {ts.weighted_font_family.font_family}."
                    )
        if doc_style.margin_top is not None and doc_style.margin_top.magnitude < 72:
            warnings.append("Top margin is below 72 pt.")
        if doc_style.margin_left is not None and doc_style.margin_left.magnitude < 72:
            warnings.append("Left margin is below 72 pt.")
        if doc_style.margin_right is not None and doc_style.margin_right.magnitude < 72:
            warnings.append("Right margin is below 72 pt.")
        return warnings

    # -- print job helpers --------------------------------------------------

    def _printer_for_job(self, job: PrintJob) -> Optional[Printer]:
        for printer in self.config.printers.values():
            if printer.printer_uri == job.job_printer_uri:
                return printer
        return None

    def _copies_supported(self, printer: Printer, copies: int) -> bool:
        try:
            lo, hi = printer.copies_supported.split("-")
            return int(lo) <= int(copies) <= int(hi)
        except Exception:
            return int(copies) >= 1

    def _validate_template(self, printer: Printer, template: dict) -> List[str]:
        rejected = []
        if template.get("copies") is not None and not self._copies_supported(printer, template["copies"]):
            rejected.append("copies")
        if template.get("sides") is not None and template["sides"] not in printer.sides_supported:
            rejected.append("sides")
        if template.get("media") is not None and template["media"] not in printer.media_supported:
            rejected.append("media")
        if template.get("print_quality") is not None and template["print_quality"] not in printer.print_quality_supported:
            rejected.append("print_quality")
        if template.get("orientation_requested") is not None and template["orientation_requested"] not in (
            "portrait", "landscape", "reverse-landscape", "reverse-portrait"
        ):
            rejected.append("orientation_requested")
        if template.get("job_priority") is not None and not (1 <= int(template["job_priority"]) <= 100):
            rejected.append("job_priority")
        return rejected

    def _apply_page_ranges(self, page_ranges: Optional[list], total_pages: int) -> int:
        if not page_ranges:
            return total_pages
        pages = 0
        for r in page_ranges:
            if not isinstance(r, dict):
                continue
            try:
                start = int(r.get("start", 1))
                end = int(r.get("end", start))
            except (TypeError, ValueError):
                continue
            pages += max(0, end - start + 1)
        return max(1, min(pages, total_pages))

    def _create_job(
        self,
        printer: Printer,
        doc: Optional[Document],
        copies: int,
        sides: str,
        media: str,
        print_quality: str,
        job_name: Optional[str],
        impressions: int,
        source_document_id: Optional[str],
        k_octets: int,
        number_of_documents: int = 0,
        orientation_requested: str = "portrait",
        job_priority: int = 50,
    ) -> PrintJob:
        job_id = self.config.next_job_id
        self.config.next_job_id += 1
        per_sheet = 1 if sides == "one-sided" else 2
        per_copy_sheets = max(1, (impressions + per_sheet - 1) // per_sheet)
        media_sheets = max(1, copies * per_copy_sheets)
        held = media not in printer.media_ready
        name = job_name if job_name else (doc.title if doc is not None else "Print Job")
        return PrintJob(
            job_id=job_id,
            job_uri="ipp://printroom.local/jobs/" + str(job_id),
            job_printer_uri=printer.printer_uri,
            job_name=name,
            job_originating_user_name=self.config.user_name,
            number_of_documents=number_of_documents,
            job_state="pending-held" if held else "pending",
            job_state_reasons=["media-needed"] if held else ["none"],
            job_state_message=None,
            document_format="application/pdf",
            copies=copies,
            sides=sides,
            media=media,
            print_quality=print_quality,
            orientation_requested=orientation_requested,
            job_priority=job_priority,
            job_k_octets=k_octets,
            job_impressions=impressions,
            job_media_sheets=media_sheets,
            job_impressions_completed=0,
            job_media_sheets_completed=0,
            time_at_creation=self.config.current_epoch,
            time_at_processing=None,
            time_at_completed=None,
            source_document_id=source_document_id,
        )

    def _job_progress_message(self, job: PrintJob) -> str:
        total_pages = job.job_impressions if job.job_impressions else 1
        page = min(job.job_impressions_completed, total_pages)
        if page == 0:
            page = 1
        percent = int(100 * job.job_media_sheets_completed / max(1, job.job_media_sheets))
        return f"Printing page {page} of {total_pages}, {percent}% complete."

    def _start_next_job(self, printer: Printer) -> None:
        if printer.printer_state == "stopped":
            return
        eligible = [
            job
            for job in self.config.jobs.values()
            if job.job_printer_uri == printer.printer_uri
            and job.job_state == "pending"
            and job.number_of_documents > 0
            and job.media in printer.media_ready
        ]
        if not eligible:
            return
        job = sorted(eligible, key=lambda j: (-j.job_priority, j.job_id))[0]
        job.job_state = "processing"
        job.job_state_reasons = ["none"]
        job.time_at_processing = self.config.current_epoch
        job.job_state_message = self._job_progress_message(job)
        printer.printer_state = "processing"

    def _advance_job(self, job: PrintJob) -> None:
        printer = self._printer_for_job(job)
        if printer is None:
            return
        job.job_media_sheets_completed = min(job.job_media_sheets, job.job_media_sheets_completed + 1)
        per_sheet = 2 if job.sides.startswith("two-sided") else 1
        job.job_impressions_completed = min(job.job_impressions, job.job_impressions_completed + per_sheet)
        if job.job_media_sheets_completed >= job.job_media_sheets:
            job.job_state = "completed"
            job.job_state_reasons = ["job-completed-successfully"]
            job.job_state_message = None
            job.time_at_completed = self.config.current_epoch
            printer.printer_state = "idle"
            self._start_next_job(printer)
        else:
            job.job_state_message = self._job_progress_message(job)

    def _tick(self) -> None:
        """Advance simulated time by 2 seconds (one sheet) per processing job."""
        self.config.current_epoch += 2
        for printer in self.config.printers.values():
            active = [
                job
                for job in self.config.jobs.values()
                if job.job_printer_uri == printer.printer_uri and job.job_state == "processing"
            ]
            if active:
                self._advance_job(sorted(active, key=lambda j: j.job_id)[0])
            else:
                self._start_next_job(printer)
        self._refresh_printer_state()

    def _refresh_printer_state(self) -> None:
        for printer in self.config.printers.values():
            jobs = [j for j in self.config.jobs.values() if j.job_printer_uri == printer.printer_uri]
            non_term = [j for j in jobs if j.job_state not in ("completed", "canceled", "aborted")]
            printer.queued_job_count = len(non_term)
            if printer.printer_state == "stopped":
                continue
            if any(j.job_state == "processing" for j in non_term):
                printer.printer_state = "processing"
            else:
                printer.printer_state = "idle"

    # -- document tools -----------------------------------------------------

    @tool
    def create_document(self, title: str, initial_content: Optional[list] = None) -> dict:
        """Create a new document with a title and optional initial content.

        Args:
            title: Document title; must be non-empty.
            initial_content: Optional list of update request objects applied as an initial batch.

        Returns:
            Dictionary with the new document_id, or an INVALID_ARGUMENT error.
        """
        if not title or not title.strip():
            return self._err(400, "INVALID_ARGUMENT")
        doc = self._new_document(title)
        for request in initial_content or []:
            ok, _reply, error = self._apply_request(doc, request)
            if not ok:
                return error
        self.config.documents[doc.document_id] = doc
        return {"document_id": doc.document_id}

    @tool
    def get_document(self, document_id: str) -> dict:
        """Return the full Document JSON for a document.

        Args:
            document_id: Identifier of the document to fetch.

        Returns:
            The Document object, or a NOT_FOUND error.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._err(404, "NOT_FOUND")
        return doc.model_dump(exclude_none=True)

    @tool
    def update_document(self, document_id: str, requests: list) -> dict:
        """Apply a batch of structural requests to a document.

        Args:
            document_id: Identifier of the document to update.
            requests: One or more request objects, each with exactly one supported key.

        Returns:
            Dictionary with document_id and one reply per request, or an error.
        """
        if document_id not in self.config.documents:
            return self._err(404, "NOT_FOUND")
        if not requests:
            return self._err(400, "INVALID_ARGUMENT")
        doc = self.config.documents[document_id].model_copy(deep=True)
        saved_object_id = self.config.next_object_id
        saved_list_id = self.config.next_list_id
        saved_revision_id = self.config.next_revision_id
        replies = []
        for request in requests:
            ok, reply, error = self._apply_request(doc, request)
            if not ok:
                self.config.next_object_id = saved_object_id
                self.config.next_list_id = saved_list_id
                self.config.next_revision_id = saved_revision_id
                return error
            replies.append(reply if reply is not None else {})
        doc.revision_id = self._next_revision()
        doc.modified_time = self.config.current_time
        self.config.documents[document_id] = doc
        return {"document_id": document_id, "replies": replies}

    @tool
    def export_document(self, document_id: str, mime_type: str = "application/pdf") -> dict:
        """Render a document to PDF (default) or plain text.

        Args:
            document_id: Identifier of the document to export.
            mime_type: Export format; application/pdf or text/plain.

        Returns:
            Export metadata, or an INVALID_ARGUMENT / NOT_FOUND error.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._err(404, "NOT_FOUND")
        if mime_type not in ("application/pdf", "text/plain"):
            return self._err(400, "INVALID_ARGUMENT")
        warnings = self._large_print_warnings(doc)
        if mime_type == "application/pdf":
            page_count = self._estimate_pages(doc)
            size_bytes = page_count * 51200
            export_id = "export_" + document_id + "_pdf"
            name = doc.title + ".pdf"
        else:
            plain = self._plain_text(doc)
            size_bytes = len(plain.encode("utf-8"))
            page_count = 1
            export_id = "export_" + document_id + "_txt"
            name = doc.title + ".txt"
        result = {
            "export_id": export_id,
            "name": name,
            "mime_type": mime_type,
            "page_count": page_count,
            "size_bytes": size_bytes,
        }
        if warnings:
            result["warnings"] = warnings
        return result

    # -- media tools --------------------------------------------------------

    @tool
    def upload_media(
        self,
        name: str,
        mime_type: str,
        size_bytes: int,
        duration_seconds: Optional[float] = None,
        content: Optional[str] = None,
    ) -> dict:
        """Upload a media asset and create a MediaFile.

        Args:
            name: File name including extension.
            mime_type: One of the supported media MIME types.
            size_bytes: File size in bytes; must be at most 5 MB.
            duration_seconds: Optional playback duration for audio/video.
            content: Optional base64 placeholder content for checksum computation.

        Returns:
            The created MediaFile, or an INVALID_ARGUMENT / QUOTA_EXCEEDED error.
        """
        if not name or "." not in name:
            return self._err(400, "INVALID_ARGUMENT")
        if mime_type not in self.config.supported_mime_types:
            return self._err(400, "INVALID_ARGUMENT")
        if size_bytes > 5 * 1024 * 1024:
            return {"error": {"code": 403, "status": "QUOTA_EXCEEDED"}}
        file_id = "media_upload_" + str(self.config.next_media_id)
        self.config.next_media_id += 1
        if content:
            try:
                raw = base64.b64decode(content, validate=True)
            except Exception:
                raw = content.encode("utf-8")
            checksum = hashlib.md5(raw).hexdigest()
        else:
            checksum = hashlib.md5(b"").hexdigest()
        media = MediaFile(
            file_id=file_id,
            name=name,
            mime_type=mime_type,
            kind=_kind_for_mime(mime_type),
            size_bytes=size_bytes,
            duration_seconds=duration_seconds,
            md5_checksum=checksum,
            created_time=self.config.current_time,
            content_uri="https://printroom.local/media/" + file_id,
        )
        self.config.media_files[file_id] = media
        return media.model_dump(exclude_none=True)

    @tool
    def list_media(self, kind: Optional[str] = None, page_size: int = 20) -> dict:
        """List MediaFiles, optionally filtered by kind.

        Args:
            kind: Optional filter: image, audio, or video.
            page_size: Maximum number of files to return.

        Returns:
            Dictionary with a files array and next_page_token.
        """
        if kind is not None and kind not in ("image", "audio", "video"):
            return self._err(400, "INVALID_ARGUMENT")
        files = [m for m in self.config.media_files.values() if kind is None or m.kind == kind]
        files = sorted(files, key=lambda m: m.file_id)
        page_size = max(1, int(page_size))
        files = files[:page_size]
        return {"files": [f.model_dump(exclude_none=True) for f in files], "next_page_token": None}

    # -- printer tools ------------------------------------------------------

    @tool
    def list_printers(self, accepting_jobs_only: bool = False) -> dict:
        """List known Printer objects.

        Args:
            accepting_jobs_only: If true, only printers accepting jobs are returned.

        Returns:
            Dictionary with a printers array.
        """
        printers = sorted(self.config.printers.values(), key=lambda p: p.printer_id)
        if accepting_jobs_only:
            printers = [p for p in printers if p.printer_is_accepting_jobs]
        self._refresh_printer_state()
        return {"printers": [p.model_dump() for p in printers]}

    @tool
    def get_printer(self, printer_id: str) -> dict:
        """Return all attributes of a Printer object.

        Args:
            printer_id: Identifier of the printer to fetch.

        Returns:
            The Printer object, or a client-error-not-found response.
        """
        printer = self.config.printers.get(printer_id)
        if printer is None:
            return {"status_code": "client-error-not-found"}
        self._refresh_printer_state()
        return printer.model_dump()

    # -- print-job tools ----------------------------------------------------

    @tool
    def validate_print_job(self, printer_id: str, job_template: Optional[dict] = None) -> dict:
        """Validate a job template against a printer's capabilities.

        Args:
            printer_id: Identifier of the target printer.
            job_template: Optional job-template attributes: copies, sides, media,
                print_quality, orientation_requested, job_priority.

        Returns:
            Validation result, or a client-error-not-found response.
        """
        printer = self.config.printers.get(printer_id)
        if printer is None:
            return {"status_code": "client-error-not-found"}
        rejected = self._validate_template(printer, job_template or {})
        if rejected:
            return {
                "valid": False,
                "status_code": "client-error-attributes-or-values-not-supported",
                "rejected_attributes": rejected,
            }
        return {"valid": True, "status_code": "successful-ok"}

    @tool
    def print_document(
        self,
        document_id: str,
        printer_id: str,
        copies: int = 1,
        sides: str = "one-sided",
        media: Optional[str] = None,
        print_quality: str = "normal",
        job_name: Optional[str] = None,
        page_ranges: Optional[list] = None,
    ) -> dict:
        """One-shot print of a document to a printer.

        Args:
            document_id: Identifier of the document to print.
            printer_id: Identifier of the target printer.
            copies: Number of copies.
            sides: one-sided, two-sided-long-edge, or two-sided-short-edge.
            media: PWG media name; None uses the printer default.
            print_quality: draft, normal, or high.
            job_name: Optional job name; defaults to the document title.
            page_ranges: Optional list of {start, end} page ranges.

        Returns:
            The created PrintJob with status_code, or an IPP-style error.
        """
        if document_id not in self.config.documents:
            return {"status_code": "client-error-not-found"}
        printer = self.config.printers.get(printer_id)
        if printer is None:
            return {"status_code": "client-error-not-found"}
        if not printer.printer_is_accepting_jobs:
            return {"status_code": "server-error-not-accepting-jobs"}
        effective_media = media or (printer.media_supported[0] if printer.media_supported else "na_letter_8.5x11in")
        template = {
            "copies": copies,
            "sides": sides,
            "media": effective_media,
            "print_quality": print_quality,
            "orientation_requested": "portrait",
            "job_priority": 50,
        }
        rejected = self._validate_template(printer, template)
        if rejected:
            return {
                "status_code": "client-error-attributes-or-values-not-supported",
                "rejected_attributes": rejected,
            }
        doc = self.config.documents[document_id]
        page_count = self._estimate_pages(doc)
        export_size = page_count * 51200
        selected_pages = self._apply_page_ranges(page_ranges, page_count)
        job = self._create_job(
            printer,
            doc,
            copies=copies,
            sides=sides,
            media=effective_media,
            print_quality=print_quality,
            job_name=job_name,
            impressions=selected_pages,
            source_document_id=document_id,
            k_octets=export_size // 1024,
            number_of_documents=1,
        )
        self.config.jobs[job.job_id] = job
        self._refresh_printer_state()
        return {"status_code": "successful-ok", **job.model_dump()}

    @tool
    def create_print_job(
        self,
        printer_id: str,
        job_name: Optional[str] = None,
        copies: int = 1,
        sides: str = "one-sided",
        media: Optional[str] = None,
        print_quality: str = "normal",
        orientation_requested: str = "portrait",
        job_priority: int = 50,
    ) -> dict:
        """Create a PrintJob without document data (two-step print).

        Args:
            printer_id: Identifier of the target printer.
            job_name: Optional job name.
            copies: Number of copies.
            sides: one-sided, two-sided-long-edge, or two-sided-short-edge.
            media: PWG media name; None uses the printer default.
            print_quality: draft, normal, or high.
            orientation_requested: portrait, landscape, reverse-landscape, or reverse-portrait.
            job_priority: Scheduling priority 1..100.

        Returns:
            The created PrintJob, or an IPP-style error.
        """
        printer = self.config.printers.get(printer_id)
        if printer is None:
            return {"status_code": "client-error-not-found"}
        if not printer.printer_is_accepting_jobs:
            return {"status_code": "server-error-not-accepting-jobs"}
        effective_media = media or (printer.media_supported[0] if printer.media_supported else "na_letter_8.5x11in")
        template = {
            "copies": copies,
            "sides": sides,
            "media": effective_media,
            "print_quality": print_quality,
            "orientation_requested": orientation_requested,
            "job_priority": job_priority,
        }
        rejected = self._validate_template(printer, template)
        if rejected:
            return {
                "status_code": "client-error-attributes-or-values-not-supported",
                "rejected_attributes": rejected,
            }
        job = self._create_job(
            printer,
            None,
            copies=copies,
            sides=sides,
            media=effective_media,
            print_quality=print_quality,
            job_name=job_name,
            impressions=0,
            source_document_id=None,
            k_octets=0,
            number_of_documents=0,
            orientation_requested=orientation_requested,
            job_priority=job_priority,
        )
        self.config.jobs[job.job_id] = job
        self._refresh_printer_state()
        return job.model_dump()

    @tool
    def send_document(self, job_id: int, document_id: str, last_document: bool = True) -> dict:
        """Attach the exported PDF of a document to an existing print job.

        Args:
            job_id: Identifier of the job to receive the document.
            document_id: Identifier of the document whose PDF is attached.
            last_document: If true, marks the last document so the job becomes eligible.

        Returns:
            The updated PrintJob, or an IPP-style error.
        """
        try:
            job_id = int(job_id)
        except (TypeError, ValueError):
            return {"status_code": "client-error-not-found"}
        job = self.config.jobs.get(job_id)
        if job is None:
            return {"status_code": "client-error-not-found"}
        if document_id not in self.config.documents:
            return {"status_code": "client-error-not-found"}
        if job.job_state not in ("pending", "pending-held"):
            return {"status_code": "client-error-not-possible"}
        printer = self._printer_for_job(job)
        if printer is None:
            return {"status_code": "client-error-not-found"}
        if not printer.printer_is_accepting_jobs:
            return {"status_code": "server-error-not-accepting-jobs"}
        if job.number_of_documents > 0 and not printer.multiple_document_jobs_supported:
            return {"status_code": "server-error-multiple-document-jobs-not-supported"}
        doc = self.config.documents[document_id]
        page_count = self._estimate_pages(doc)
        export_size = page_count * 51200
        job.number_of_documents += 1
        job.source_document_id = document_id
        job.document_format = "application/pdf"
        job.job_impressions += page_count
        job.job_k_octets += export_size // 1024
        per_sheet = 1 if job.sides == "one-sided" else 2
        per_copy_sheets = max(1, (job.job_impressions + per_sheet - 1) // per_sheet)
        job.job_media_sheets = max(1, job.copies * per_copy_sheets)
        self._refresh_printer_state()
        return job.model_dump()

    @tool
    def get_print_job(self, job_id: int) -> dict:
        """Return all attributes of a PrintJob, including progress counters.

        Args:
            job_id: Identifier of the job to fetch.

        Returns:
            The PrintJob object, or a client-error-not-found response.
        """
        try:
            job_id = int(job_id)
        except (TypeError, ValueError):
            return {"status_code": "client-error-not-found"}
        job = self.config.jobs.get(job_id)
        if job is None:
            return {"status_code": "client-error-not-found"}
        self._tick()
        return job.model_dump()

    @tool
    def list_print_jobs(
        self,
        printer_id: str,
        which_jobs: str = "not-completed",
        my_jobs_only: bool = False,
        limit: int = 100,
    ) -> dict:
        """List jobs on a printer.

        Args:
            printer_id: Identifier of the printer whose jobs are listed.
            which_jobs: Filter keyword: aborted, all, canceled, completed,
                not-completed, pending, pending-held, processing, or processing-stopped.
            my_jobs_only: If true, only jobs submitted by the current user are returned.
            limit: Maximum number of jobs to return.

        Returns:
            Dictionary with a jobs array, or a client-error-not-found response.
        """
        printer = self.config.printers.get(printer_id)
        if printer is None:
            return {"status_code": "client-error-not-found"}
        self._tick()
        jobs = [j for j in self.config.jobs.values() if j.job_printer_uri == printer.printer_uri]
        jobs = [j for j in jobs if _job_matches_which(j, which_jobs)]
        if my_jobs_only:
            jobs = [j for j in jobs if j.job_originating_user_name == self.config.user_name]
        jobs = sorted(jobs, key=lambda j: j.job_id)
        limit = max(0, int(limit))
        if limit:
            jobs = jobs[:limit]
        return {"jobs": [j.model_dump() for j in jobs]}

    @tool
    def cancel_print_job(self, job_id: int) -> dict:
        """Cancel a print job that is not in a terminating state.

        Args:
            job_id: Identifier of the job to cancel.

        Returns:
            Dictionary with status_code, job_id, and canceled state, or an error.
        """
        try:
            job_id = int(job_id)
        except (TypeError, ValueError):
            return {"status_code": "client-error-not-found"}
        job = self.config.jobs.get(job_id)
        if job is None:
            return {"status_code": "client-error-not-found"}
        if job.job_state in ("completed", "aborted"):
            return {"status_code": "client-error-not-possible"}
        self._tick()
        job.job_state = "canceled"
        job.job_state_reasons = ["job-canceled-by-user"]
        job.job_state_message = None
        self._refresh_printer_state()
        return {"status_code": "successful-ok", "job_id": job_id, "job_state": "canceled"}

    @tool
    def hold_print_job(self, job_id: int, hold_until: str = "indefinite") -> dict:
        """Hold a pending print job.

        Args:
            job_id: Identifier of the job to hold.
            hold_until: Hold policy: no-hold, indefinite, day-time, evening, or weekend.

        Returns:
            Dictionary with job_id and the pending-held state, or an error.
        """
        try:
            job_id = int(job_id)
        except (TypeError, ValueError):
            return {"status_code": "client-error-not-found"}
        job = self.config.jobs.get(job_id)
        if job is None:
            return {"status_code": "client-error-not-found"}
        if hold_until not in ("no-hold", "indefinite", "day-time", "evening", "weekend"):
            return {"status_code": "client-error-attributes-or-values-not-supported"}
        if job.job_state != "pending":
            return {"status_code": "client-error-not-possible"}
        job.job_state = "pending-held"
        job.job_state_reasons = ["job-hold-until-specified"]
        return {"job_id": job_id, "job_state": "pending-held"}

    @tool
    def release_print_job(self, job_id: int) -> dict:
        """Release a pending-held print job back to pending.

        Args:
            job_id: Identifier of the job to release.

        Returns:
            Dictionary with job_id and the pending state, or an error.
        """
        try:
            job_id = int(job_id)
        except (TypeError, ValueError):
            return {"status_code": "client-error-not-found"}
        job = self.config.jobs.get(job_id)
        if job is None:
            return {"status_code": "client-error-not-found"}
        if job.job_state != "pending-held":
            return {"status_code": "client-error-not-possible"}
        job.job_state = "pending"
        job.job_state_reasons = ["none"]
        return {"job_id": job_id, "job_state": "pending"}


TOOL_CLASS = PrintRoom
