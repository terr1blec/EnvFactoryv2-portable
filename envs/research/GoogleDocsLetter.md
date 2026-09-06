# Document-Writing Environment: Google Docs API — Letter Draft & Print

## 1. Direction
A document-writing environment that faithfully reproduces the **Google Docs REST API v1** (`docs.googleapis.com`) — `documents.create`, `documents.get`, `documents.batchUpdate` — plus the **Google Drive `files.export`** endpoint for printing a document as a paginated PDF. It fills the gap of a word-processing/letter-drafting domain in which an agent must write, format, keep to a single page, and print a letter (here: a one-page letter of interest for a volunteer coordinator role).

## 2. Overview
The environment models a Google Docs document: a `Document` whose `body` is a sequence of structural elements (`Paragraph`s made of `TextRun`s), governed by `documentStyle` (page size, margins) and `namedStyles` (paragraph defaults). The agent drafts content by calling `batch_update` with atomic request objects (`insertText`, `deleteContentRange`, `replaceAllText`, `updateTextStyle`, `updateParagraphStyle`, `updateDocumentStyle`, `insertPageBreak`, `createParagraphBullets`, `deleteParagraphBullets`), inspects the result with `get_document`, and prints by exporting to `application/pdf` (`print_document`), which returns the rendered PDF plus its page count so the one-page requirement can be verified. Indexes, inheritance, and atomicity rules reproduce the real API exactly; printing is faithful to the real-world flow (Google Docs has no print endpoint — users export to PDF and print).

**Authoritative sources:** Google Docs API reference ([documents resource](https://developers.google.com/workspace/docs/api/reference/rest/v1/documents), [documents.create](https://developers.google.com/workspace/docs/api/reference/rest/v1/documents/create), [documents.get](https://developers.google.com/workspace/docs/api/reference/rest/v1/documents/get), [documents.batchUpdate](https://developers.google.com/workspace/docs/api/reference/rest/v1/documents/batchUpdate), [Request types](https://developers.google.com/workspace/docs/api/reference/rest/v1/documents/request), [Response types](https://developers.google.com/workspace/docs/api/reference/rest/v1/documents/response)); [document structure guide](https://developers.google.com/workspace/docs/api/concepts/structure); [requests and responses guide](https://developers.google.com/workspace/docs/api/concepts/request-response); [Drive files.export](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/export); [export MIME types](https://developers.google.com/workspace/drive/api/guides/ref-export-formats); [JSON output sample](https://developers.google.com/workspace/docs/api/samples/output-json). Page counting derives from the PDF page tree `/Count` (ISO 32000-1 §7.7.3.2).

## 3. Entities
Field names reproduce the API wire format (lowerCamelCase, as returned by the real API). Single-tab legacy shape is used (top-level `body`, `documentStyle`, `namedStyles`), matching Google's published sample JSON. Only entities required by the core use cases are listed.

### 3.1 Document
Top-level resource; a letter.
| name | type | constraints | default | description |
|---|---|---|---|---|
| documentId | string | output-only; immutable | – | ID of the document |
| title | string | up to a few hundred chars | `""` | Document title; the only field honored by `documents.create` (all others ignored) |
| revisionId | string | output-only; opaque, valid ~24h | – | Changes whenever the document changes; usable in `writeControl.requiredRevisionId` |
| body | Body | output-only | – | Document body content |
| documentStyle | DocumentStyle | output-only | Letter size, 72 PT margins | Page-level style (set via `updateDocumentStyle`) |
| namedStyles | NamedStyles | output-only | Google defaults (see Reference Data) | Named paragraph styles |
| lists | map string→List | output-only | – | Present only when `createParagraphBullets` created bullets; maps listId → list properties |

Excluded from the entity (always absent here): `tabs`, `headers`, `footers`, `footnotes`, `comments`, `suggestions`, `suggestedDocumentStyleChanges`, `suggestedNamedStylesChanges`, `namedRanges`, `inlineObjects`, `positionedObjects`.

### 3.2 Body
| name | type | constraints | description |
|---|---|---|---|
| content | StructuralElement[] | non-empty | Sequence of structural elements; first element is the body `SectionBreak` (index 0..1) |

### 3.3 StructuralElement (union)
| name | type | constraints | description |
|---|---|---|---|
| startIndex | integer | ≥ 0 | Zero-based offset in UTF-16 code units from body start |
| endIndex | integer | > startIndex | Exclusive end |
| paragraph | Paragraph | exactly one union member | Supported |
| sectionBreak | SectionBreak | — | Output-only; the leading body section break (sectionType `CONTINUOUS`) is present but never created/edited by tools |
| table / tableOfContents | object | — | Not produced in this environment |

### 3.4 Paragraph
| name | type | description |
|---|---|---|
| elements | ParagraphElement[] | Paragraph content; always ends with a newline `\n` (index endIndex-1) |
| paragraphStyle | ParagraphStyle | Explicit paragraph formatting (inherits named style defaults when unset) |
| bullet | Bullet | Present iff created via `createParagraphBullets`; `{listId, textStyle}` |

### 3.5 ParagraphElement (union)
| name | type | description |
|---|---|---|
| startIndex, endIndex | integer | Bounds within body |
| textRun | TextRun | Supported — a run of text with uniform textStyle; runs never cross paragraph boundaries |
| pageBreak | PageBreak | Supported via `insertPageBreak` |
| autoText | AutoText | Not produced (used for page numbers) |

### 3.6 TextRun
| name | type | constraints | description |
|---|---|---|---|
| content | string | ends with `\n` iff last run in paragraph | The text |
| textStyle | TextStyle | – | Character formatting; empty `{}` means inherit |

### 3.7 TextStyle
| name | type | description |
|---|---|---|
| bold / italic / underline / strikethrough / smallCaps | boolean | Character toggles; unset = inherit |
| foregroundColor / backgroundColor | OptionalColor | `{color:{rgbColor:{red,green,blue}}}` floats 0..1 |
| fontSize | Dimension | e.g. `{magnitude: 11.0, unit: "PT"}` |
| weightedFontFamily | WeightedFontFamily | `{fontFamily, weight}` e.g. Arial / 400 |
| baselineOffset | BaselineOffset | `NONE` \| `SUPERSCRIPT` \| `SUBSCRIPT` |

### 3.8 ParagraphStyle
| name | type | description |
|---|---|---|
| namedStyleType | NamedStyleType | `NORMAL_TEXT`, `TITLE`, `SUBTITLE`, `HEADING_1`…`HEADING_6` |
| alignment | Alignment | `START` \| `CENTER` \| `END` \| `JUSTIFIED` |
| direction | ContentDirection | `LEFT_TO_RIGHT` \| `RIGHT_TO_LEFT` |
| spacingMode | SpacingMode | `NEVER_COLLAPSE` \| `COLLAPSE_LISTS` |
| spaceAbove / spaceBelow | Dimension | Space before/after paragraph |
| indentFirstLine / indentStart / indentEnd | Dimension | Indents |
| lineSpacing | number | Percent of single spacing (115 = 1.15) |
| keepLinesTogether / keepWithNext / avoidWidowAndOrphan / pageBreakBefore | boolean | Pagination controls |
| headingId | string | Output-only for heading paragraphs |

### 3.9 DocumentStyle
| name | type | default | description |
|---|---|---|---|
| pageSize | Size `{width, height}` | 612 × 792 PT (US Letter) | Page dimensions (PT) |
| marginTop / marginBottom / marginLeft / marginRight | Dimension | 72 PT | Page margins |
| pageNumberStart | integer | 1 | First page number |
| marginHeader / marginFooter | Dimension | 36 PT | Header/footer insets |
| useCustomHeaderFooterMargins | boolean | true | If header/footer margins differ |
| background | Background | `{color:{}}` | Page background |

### 3.10 Dimension
| name | type | constraints |
|---|---|---|
| magnitude | number | > 0 when set |
| unit | Unit | `PT` (points) — the only unit used by text layout here |

### 3.11 Range / Location (request addressing)
| name | type | description |
|---|---|---|
| startIndex / endIndex | integer | Range bounds (UTF-16 code units) |
| index | integer | Location index (Location only) |
| segmentId | string | Optional; omitted = body (headers/footers/footnotes excluded) |

### 3.12 Request (union — exactly one member per request object)
See §4.3 for member schemas: `replaceAllText`, `insertText`, `updateTextStyle`, `updateParagraphStyle`, `deleteContentRange`, `insertPageBreak`, `createParagraphBullets`, `deleteParagraphBullets`, `updateDocumentStyle`.

### 3.13 Response (union — one member per request in `replies`)
`replaceAllText` → `{occurrencesChanged: integer}`; every other supported request type returns an empty `{}` reply. (Source: [Response types](https://developers.google.com/workspace/docs/api/reference/rest/v1/documents/response).)

## 4. Tools
Four tools, all traced to authentic endpoints. The tool surface stays at 4 (well under 30); request sub-shapes inside `batch_update` are the API's own request union.

### 4.1 create_document
- **Source:** `POST https://docs.googleapis.com/v1/documents` ([documents.create](https://developers.google.com/workspace/docs/api/reference/rest/v1/documents/create))
- **Core use case:** start the letter.
- **Parameters:** `title` (string, required).
- **Behavior:** Creates a blank document with the given title. "Other fields in the request, including any provided content, are ignored." Initial body = leading `SectionBreak` (index 0..1, `sectionType: "CONTINUOUS"`) + one empty paragraph `"\n"` (indices 1..2, `NORMAL_TEXT`, `LEFT_TO_RIGHT`).
- **Returns:** a `Document` instance (full JSON, with `documentId`, `revisionId`, defaults for `documentStyle`/`namedStyles`).
- **Errors:** `400 INVALID_ARGUMENT`, `403 PERMISSION_DENIED` (HTTP error body per §7.6).

### 4.2 get_document
- **Source:** `GET https://docs.googleapis.com/v1/documents/{documentId}` ([documents.get](https://developers.google.com/workspace/docs/api/reference/rest/v1/documents/get))
- **Core use case:** read current document state; discover indices before editing; verify content/styles after edits.
- **Parameters:** `documentId` (string, required). (`suggestionsViewMode`, `commentsViewMode`, `includeTabsContent` excluded — no suggestions/comments, single tab.)
- **Behavior:** Returns the latest version of the document as JSON. Read-only; does not change the document.
- **Returns:** a `Document` instance.
- **Errors:** `404 NOT_FOUND` (unknown/published document), `403 PERMISSION_DENIED`.

### 4.3 batch_update
- **Source:** `POST https://docs.googleapis.com/v1/documents/{documentId}:batchUpdate` ([documents.batchUpdate](https://developers.google.com/workspace/docs/api/reference/rest/v1/documents/batchUpdate))
- **Core use case:** all editing — write letter content, delete/replace text, apply character/paragraph/page formatting, create the scope bullet list.
- **Parameters:**
  - `documentId` (string, required)
  - `requests` (array of Request objects, required; 1..N). Each object sets **exactly one** of:
    - `insertText`: `{text: string, location?: {index, segmentId?}, endOfSegmentLocation?: {segmentId?}}` — insert at index or end of body (before final `\n`); a `\n` in `text` implicitly creates a new `Paragraph` inheriting style at insertion point; control chars U+0000-U+0008, U+000C-U+001F, and U+E000-U+F8FF stripped.
    - `deleteContentRange`: `{range: {startIndex, endIndex, segmentId?}}` — delete content; cannot delete the body's final `\n`, half a surrogate pair, or partial tables (n/a).
    - `replaceAllText`: `{replaceText: string, containsText: {text, matchCase, searchByRegex?}}` — replace every matching instance (substring or regex).
    - `updateTextStyle`: `{textStyle: TextStyle, fields: string, range: Range}` — `fields` is a field-mask (e.g. `"bold"`), at least one field; `"*"` = all; unset field in mask resets to inherit.
    - `updateParagraphStyle`: `{paragraphStyle: ParagraphStyle, fields: string, range: Range}` — same field-mask semantics.
    - `updateDocumentStyle`: `{documentStyle: DocumentStyle, fields: string}` — set page size, margins, pageNumberStart.
    - `insertPageBreak`: `{location?: {index, segmentId?}, endOfSegmentLocation?: {segmentId?}}` — inserts a page break followed by `\n`; body only.
    - `createParagraphBullets`: `{range: Range, bulletPreset: BulletGlyphPreset}` — applies a bullet preset to all overlapping paragraphs; leading tabs removed.
    - `deleteParagraphBullets`: `{range: Range}` — removes bullets, preserves indentation.
  - `writeControl` (object, optional): `{requiredRevisionId: string}` — if provided and not the latest revision, the whole batch fails with `400`.
- **Behavior:** Requests are validated first and applied in order, **atomically**: "If any request is not valid, then the entire request will fail and nothing will be applied." Replies are returned 1:1 with requests (empty for most).
- **Returns:** `{documentId, replies: Response[], writeControl}`.
- **Errors:** `400 INVALID_ARGUMENT` (invalid request, stale `requiredRevisionId`, illegal deletion, index out of bounds, >1 request field set), `404 NOT_FOUND`, `403 PERMISSION_DENIED`.

### 4.4 print_document
- **Source:** `GET https://www.googleapis.com/drive/v3/files/{fileId}/export?mimeType=application/pdf` ([files.export](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/export); export formats per [ref-export-formats](https://developers.google.com/workspace/drive/api/guides/ref-export-formats)). Google Docs has no print endpoint — printing is export-to-PDF; this tool reproduces that flow and adds PDF page-count verification (PDF page tree `/Count`, ISO 32000-1).
- **Core use case:** produce the printable one-page letter artifact and verify the one-page constraint.
- **Parameters:**
  - `documentId` (string, required)
  - `mimeType` (string, default `"application/pdf"`) — allowed values from the Docs export table: `application/pdf`, `application/vnd.openxmlformats-officedocument.wordprocessingml.document`, `application/vnd.oasis.opendocument.text`, `application/rtf`, `text/plain`, `application/zip` (HTML), `application/epub+zip`, `text/markdown`
  - `maxPages` (integer, default `1`) — environment-level guard for the letter job.
- **Behavior:** Renders the document paginated (page size + margins from `documentStyle`, line layout from `namedStyles`/`TextStyle`/`ParagraphStyle`, page breaks from `PageBreak` elements) into a PDF; reads the PDF page tree count; returns the artifact and metadata. The PDF is produced regardless of length (matching real export); `printable` reports whether it fits.
- **Returns:** `{documentId, mimeType, pageCount, printable, pdf}` where `printable = (pageCount ≤ maxPages)`; `pdf` is the base64-encoded PDF artifact. When `printable=false`, adds `warning: "Document is N pages; maxPages is M"`.
- **Errors:** `404 NOT_FOUND`, `400 INVALID_ARGUMENT` (unsupported `mimeType`), `403 PERMISSION_DENIED`.

**Excluded source operations (redundant/peripheral for the core use cases):** all table/image/header/footer/footnote requests (`insertTable*`, `deleteTable*`, `updateTableCellStyle`, `insertInlineImage`, `replaceImage`, `createHeader/Footer/Footnote`, `insertSectionBreak`, `updateSectionStyle`, `deletePositionedObject`); tabs (`addDocumentTab`, `deleteTab`, `updateDocumentTabProperties`); named ranges (`createNamedRange`, `deleteNamedRange`, `replaceNamedRangeContent`); suggestions/comments (`acceptSuggestion`, `rejectSuggestion`, `deleteSuggestion`, `insertComment`, `addCommentReply`, …); people/rich-links/dates (`insertPerson`, `insertRichLink`, `insertDate`); `updateNamedStyle`; Drive file management (`files.copy`, `files.list`, permissions); `writeControl.writeMode=SUGGEST` (EDIT only); get query modes for suggestions/comments.

## 5. State & Rules
- **Lifecycle:** `create_document` → (edit via `batch_update`, inspect via `get_document`) → `print_document` → optional further edits → print again. Printing does not mutate the document; there is no delete/copy. A document's `revisionId` changes after every successful `batch_update`.
- **Index model:** indexes are zero-based UTF-16 code-unit offsets relative to the body start; the body always begins with a `SectionBreak` structural element (index 0..1); every `Paragraph` ends with `\n`; `TextRun`s never cross paragraph boundaries; emoji (surrogate pairs) occupy 2 units.
- **Body invariant:** the body always ends with a final `\n` paragraph; deleting it or the leading section break is invalid (`400`).
- **Insertion semantics:** `insertText` must target a location inside an existing paragraph (e.g. index 1, the start of the initial empty paragraph, or `endOfSegmentLocation`); inserting `\n` splits/creates paragraphs; inserted text adopts adjacent formatting (style of the char before the insertion point).
- **Atomicity:** every request in a batch is validated before any is applied; any invalid request fails the whole batch with no changes. Replies are positionally aligned with requests.
- **Style inheritance:** a `TextStyle`/`ParagraphStyle` field that is unset (or reset via field-mask with unset value) inherits from the paragraph style, then from the named style (`NORMAL_TEXT` default: Arial 400, 11 PT, alignment START, lineSpacing 115, spacingMode COLLAPSE_LISTS, avoidWidowAndOrphan true), then document defaults.
- **Document style rules:** changing `pageSize`/margins re-flows all content; `updateDocumentStyle` requires a `fields` mask; `pageNumberStart` defaults to 1; default page is US Letter 612×792 PT with 72 PT margins.
- **Pagination rule (environment-enforced):** page breaks are explicit; `page_count` is computed from the rendered PDF page tree. A letter satisfies the one-page job only when `printable == true` (`pageCount ≤ maxPages`, default maxPages=1). Shrinking font size, tightening paragraph spacing (`spaceAbove`/`spaceBelow`), reducing margins, or shortening text are the available recovery moves; inserting a `PageBreak` guarantees `pageCount ≥ 2`.
- **Concurrency:** optional `writeControl.requiredRevisionId` implements optimistic concurrency — a stale revision fails the batch with `400`; the returned `revisionId` after a successful batch is the new revision.

## 6. Reference Data
The environment ships these lookup tables.

### 6.1 NamedStyleType defaults (verbatim from [output-json sample](https://developers.google.com/workspace/docs/api/samples/output-json); font family Arial weight 400 unless noted)
| namedStyleType | fontSize (PT) | spaceAbove (PT) | spaceBelow (PT) | other |
|---|---|---|---|---|
| NORMAL_TEXT | 11 | 0 | 0 | lineSpacing 115, alignment START, avoidWidowAndOrphan true |
| TITLE | 26 | 0 | 3 | keepLinesTogether/keepWithNext true |
| SUBTITLE | 15 | 0 | 16 | foregroundColor rgb(0.4,0.4,0.4) |
| HEADING_1 | 20 | 20 | 6 | keepLinesTogether/keepWithNext true |
| HEADING_2 | 16 | 18 | 6 | keepLinesTogether/keepWithNext true |
| HEADING_3 | 14 | 16 | 4 | foregroundColor rgb(0.2627451,0.2627451,0.2627451) |
| HEADING_4 | 12 | 14 | 4 | foregroundColor rgb(0.4,0.4,0.4) |
| HEADING_5 | 11 | 12 | 4 | foregroundColor rgb(0.4,0.4,0.4) |
| HEADING_6 | 11 | 12 | 4 | italic true, foregroundColor rgb(0.4,0.4,0.4) |

### 6.2 Alignment (ParagraphStyle.Alignment)
`ALIGNMENT_UNSPECIFIED`, `START`, `CENTER`, `END`, `JUSTIFIED`.

### 6.3 BaselineOffset (TextStyle)
`BASELINE_OFFSET_UNSPECIFIED`, `NONE`, `SUPERSCRIPT`, `SUBSCRIPT`.

### 6.4 SpacingMode (ParagraphStyle)
`SPACING_MODE_UNSPECIFIED`, `NEVER_COLLAPSE`, `COLLAPSE_LISTS`.

### 6.5 Google Docs export MIME types (from [ref-export-formats](https://developers.google.com/workspace/drive/api/guides/ref-export-formats))
| format | MIME type | extension |
|---|---|---|
| Microsoft Word | application/vnd.openxmlformats-officedocument.wordprocessingml.document | .docx |
| OpenDocument | application/vnd.oasis.opendocument.text | .odt |
| RTF | application/rtf | .rtf |
| PDF | application/pdf | .pdf |
| Plain text | text/plain | .txt |
| Web page (HTML) | application/zip | .zip |
| EPUB | application/epub+zip | .epub |
| Markdown | text/markdown | .md |

### 6.6 BulletGlyphPreset (from [Request types](https://developers.google.com/workspace/docs/api/reference/rest/v1/documents/request))
`BULLET_DISC_CIRCLE_SQUARE`, `BULLET_DIAMONDX_ARROW3D_SQUARE`, `BULLET_CHECKBOX`, `BULLET_ARROW_DIAMOND_DISC`, `BULLET_STAR_CIRCLE_SQUARE`, `BULLET_ARROW3D_CIRCLE_SQUARE`, `BULLET_LEFTTRIANGLE_DIAMOND_DISC`, `BULLET_DIAMONDX_HOLLOWDIAMOND_SQUARE`, `BULLET_DIAMOND_CIRCLE_SQUARE`, `NUMBERED_DECIMAL_ALPHA_ROMAN`, `NUMBERED_DECIMAL_ALPHA_ROMAN_PARENS`, `NUMBERED_DECIMAL_NESTED`, `NUMBERED_UPPERALPHA_ALPHA_ROMAN`, `NUMBERED_UPPERROMAN_UPPERALPHA_DECIMAL`, `NUMBERED_ZERODECIMAL_ALPHA_ROMAN`.

### 6.7 Application context (task facts provided; must appear in the letter — not invented)
| fact | value |
|---|---|
| Experience | thirty years of maintenance experience |
| Building | a 200-unit building in Jamaica |
| Languages | bilingual skills |
| Role | volunteer coordinator |
| Scope | proposed scope for the volunteer coordinator role |
| Format | one-page letter of interest, printed |

## 7. Response Examples
### 7.1 create_document — request and response
Request: `POST https://docs.googleapis.com/v1/documents` with body `{"title": "Letter of Interest - Volunteer Coordinator"}`.

Response (`Document`):
```json
{
  "documentId": "1sQbXyZLetterExample000111222333",
  "title": "Letter of Interest - Volunteer Coordinator",
  "revisionId": "np_INheZiecEMA",
  "suggestionsViewMode": "SUGGESTIONS_INLINE",
  "body": {
    "content": [
      { "endIndex": 1, "sectionBreak": { "sectionStyle": { "columnSeparatorStyle": "NONE", "contentDirection": "LEFT_TO_RIGHT", "sectionType": "CONTINUOUS" } } },
      { "startIndex": 1, "endIndex": 2, "paragraph": { "elements": [ { "startIndex": 1, "endIndex": 2, "textRun": { "content": "\n", "textStyle": {} } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "direction": "LEFT_TO_RIGHT" } } }
    ]
  },
  "documentStyle": { "background": { "color": {} }, "pageNumberStart": 1, "marginTop": { "magnitude": 72.0, "unit": "PT" }, "marginBottom": { "magnitude": 72.0, "unit": "PT" }, "marginRight": { "magnitude": 72.0, "unit": "PT" }, "marginLeft": { "magnitude": 72.0, "unit": "PT" }, "pageSize": { "height": { "magnitude": 792.0, "unit": "PT" }, "width": { "magnitude": 612.0, "unit": "PT" } }, "marginHeader": { "magnitude": 36.0, "unit": "PT" }, "marginFooter": { "magnitude": 36.0, "unit": "PT" }, "useCustomHeaderFooterMargins": true },
  "namedStyles": { "styles": [ { "namedStyleType": "NORMAL_TEXT", "textStyle": { "bold": false, "italic": false, "underline": false, "strikethrough": false, "smallCaps": false, "backgroundColor": {}, "foregroundColor": { "color": { "rgbColor": {} } }, "fontSize": { "magnitude": 11.0, "unit": "PT" }, "weightedFontFamily": { "fontFamily": "Arial", "weight": 400 }, "baselineOffset": "NONE" }, "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "alignment": "START", "lineSpacing": 115.0, "direction": "LEFT_TO_RIGHT", "spacingMode": "COLLAPSE_LISTS", "spaceAbove": { "unit": "PT" }, "spaceBelow": { "unit": "PT" }, "indentFirstLine": { "unit": "PT" }, "indentStart": { "unit": "PT" }, "indentEnd": { "unit": "PT" }, "keepLinesTogether": false, "keepWithNext": false, "avoidWidowAndOrphan": true, "pageBreakBefore": false } }, { "namedStyleType": "TITLE", "textStyle": { "fontSize": { "magnitude": 26.0, "unit": "PT" } }, "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "direction": "LEFT_TO_RIGHT", "spaceAbove": { "unit": "PT" }, "spaceBelow": { "magnitude": 3.0, "unit": "PT" }, "keepLinesTogether": true, "keepWithNext": true, "pageBreakBefore": false } } ] }
}
```
(The `namedStyles` block above is the verbatim shape from Google's [output-json sample](https://developers.google.com/workspace/docs/api/samples/output-json), abridged to two entries; the full table is §6.1.)

### 7.2 get_document — drafted one-page letter (illustrative, exact index math)
After drafting, `GET https://docs.googleapis.com/v1/documents/1sQbXyZLetterExample000111222333` returns a `Document` whose body is shown below. Every paragraph ends with `\n`; the leading section break occupies 0..1. (Formatting fields shown as applied by the agent: centered, 12 PT letterhead, bold name, `JUSTIFIED` body, bullets on the scope list.)

```json
{
  "documentId": "1sQbXyZLetterExample000111222333",
  "title": "Letter of Interest - Volunteer Coordinator",
  "revisionId": "g9KpQ2rTuvWxYz123456789",
  "body": {
    "content": [
      { "endIndex": 1, "sectionBreak": { "sectionStyle": { "columnSeparatorStyle": "NONE", "contentDirection": "LEFT_TO_RIGHT", "sectionType": "CONTINUOUS" } } },
      { "startIndex": 1, "endIndex": 15, "paragraph": { "elements": [ { "startIndex": 1, "endIndex": 15, "textRun": { "content": "Clive Bennett\n", "textStyle": { "bold": true, "fontSize": { "magnitude": 12.0, "unit": "PT" } } } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "alignment": "CENTER", "direction": "LEFT_TO_RIGHT", "spaceAfter": { "magnitude": 0.0, "unit": "PT" } } } },
      { "startIndex": 15, "endIndex": 34, "paragraph": { "elements": [ { "startIndex": 15, "endIndex": 34, "textRun": { "content": "123 Harbour Street\n", "textStyle": {} } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "alignment": "CENTER", "direction": "LEFT_TO_RIGHT" } } },
      { "startIndex": 34, "endIndex": 52, "paragraph": { "elements": [ { "startIndex": 34, "endIndex": 52, "textRun": { "content": "Kingston, Jamaica\n", "textStyle": {} } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "alignment": "CENTER", "direction": "LEFT_TO_RIGHT" } } },
      { "startIndex": 52, "endIndex": 67, "paragraph": { "elements": [ { "startIndex": 52, "endIndex": 67, "textRun": { "content": "March 15, 2026\n", "textStyle": {} } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "direction": "LEFT_TO_RIGHT" } } },
      { "startIndex": 67, "endIndex": 86, "paragraph": { "elements": [ { "startIndex": 67, "endIndex": 86, "textRun": { "content": "Board of Directors\n", "textStyle": {} } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "direction": "LEFT_TO_RIGHT" } } },
      { "startIndex": 86, "endIndex": 115, "paragraph": { "elements": [ { "startIndex": 86, "endIndex": 115, "textRun": { "content": "Jamaica Housing Cooperative\n", "textStyle": {} } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "direction": "LEFT_TO_RIGHT" } } },
      { "startIndex": 115, "endIndex": 133, "paragraph": { "elements": [ { "startIndex": 115, "endIndex": 133, "textRun": { "content": "Kingston, Jamaica\n", "textStyle": {} } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "direction": "LEFT_TO_RIGHT" } } },
      { "startIndex": 133, "endIndex": 178, "paragraph": { "elements": [ { "startIndex": 133, "endIndex": 178, "textRun": { "content": "Dear Volunteer Coordinator Hiring Committee,\n", "textStyle": {} } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "direction": "LEFT_TO_RIGHT" } } },
      { "startIndex": 178, "endIndex": 439, "paragraph": { "elements": [ { "startIndex": 178, "endIndex": 439, "textRun": { "content": "I am writing to express my interest in the Volunteer Coordinator role. For thirty years I have maintained a 200-unit building in Jamaica, overseeing plumbing, electrical, and structural repairs while coordinating resident move-ins, inspections, and work orders.\n", "textStyle": {} } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "alignment": "JUSTIFIED", "direction": "LEFT_TO_RIGHT" } } },
      { "startIndex": 439, "endIndex": 637, "paragraph": { "elements": [ { "startIndex": 439, "endIndex": 637, "textRun": { "content": "I am fully bilingual in English and Spanish, which allows me to communicate with residents, contractors, and community partners. In the volunteer coordinator role, I propose to focus on the following:\n", "textStyle": {} } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "alignment": "JUSTIFIED", "direction": "LEFT_TO_RIGHT" } } },
      { "startIndex": 637, "endIndex": 699, "paragraph": { "elements": [ { "startIndex": 637, "endIndex": 699, "textRun": { "content": "Coordinate volunteer recruitment, onboarding, and scheduling.\n", "textStyle": {} } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "direction": "LEFT_TO_RIGHT", "indentFirstLine": { "magnitude": 18.0, "unit": "PT" }, "indentStart": { "magnitude": 36.0, "unit": "PT" } }, "bullet": { "listId": "kix.letterbullets0001", "textStyle": { "underline": false } } } },
      { "startIndex": 699, "endIndex": 760, "paragraph": { "elements": [ { "startIndex": 699, "endIndex": 760, "textRun": { "content": "Lead bilingual outreach to residents and community partners.\n", "textStyle": {} } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "direction": "LEFT_TO_RIGHT", "indentFirstLine": { "magnitude": 18.0, "unit": "PT" }, "indentStart": { "magnitude": 36.0, "unit": "PT" } }, "bullet": { "listId": "kix.letterbullets0001", "textStyle": { "underline": false } } } },
      { "startIndex": 760, "endIndex": 862, "paragraph": { "elements": [ { "startIndex": 760, "endIndex": 862, "textRun": { "content": "Apply thirty years of maintenance and coordination experience to keep the building safe and well-run.\n", "textStyle": {} } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "direction": "LEFT_TO_RIGHT", "indentFirstLine": { "magnitude": 18.0, "unit": "PT" }, "indentStart": { "magnitude": 36.0, "unit": "PT" } }, "bullet": { "listId": "kix.letterbullets0001", "textStyle": { "underline": false } } } },
      { "startIndex": 862, "endIndex": 1014, "paragraph": { "elements": [ { "startIndex": 862, "endIndex": 1014, "textRun": { "content": "Thank you for your consideration. I would welcome the opportunity to discuss how my maintenance and coordination experience can support your residents.\n", "textStyle": {} } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "alignment": "JUSTIFIED", "direction": "LEFT_TO_RIGHT" } } },
      { "startIndex": 1014, "endIndex": 1025, "paragraph": { "elements": [ { "startIndex": 1014, "endIndex": 1025, "textRun": { "content": "Sincerely,\n", "textStyle": {} } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "direction": "LEFT_TO_RIGHT" } } },
      { "startIndex": 1025, "endIndex": 1039, "paragraph": { "elements": [ { "startIndex": 1025, "endIndex": 1039, "textRun": { "content": "Clive Bennett\n", "textStyle": {} } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "direction": "LEFT_TO_RIGHT" } } },
      { "startIndex": 1039, "endIndex": 1040, "paragraph": { "elements": [ { "startIndex": 1039, "endIndex": 1040, "textRun": { "content": "\n", "textStyle": {} } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "direction": "LEFT_TO_RIGHT" } } }
    ]
  },
  "documentStyle": { "background": { "color": {} }, "pageNumberStart": 1, "marginTop": { "magnitude": 72.0, "unit": "PT" }, "marginBottom": { "magnitude": 72.0, "unit": "PT" }, "marginRight": { "magnitude": 72.0, "unit": "PT" }, "marginLeft": { "magnitude": 72.0, "unit": "PT" }, "pageSize": { "height": { "magnitude": 792.0, "unit": "PT" }, "width": { "magnitude": 612.0, "unit": "PT" } }, "marginHeader": { "magnitude": 36.0, "unit": "PT" }, "marginFooter": { "magnitude": 36.0, "unit": "PT" }, "useCustomHeaderFooterMargins": true }
}
```

### 7.3 batch_update — request and response
Request: `POST https://docs.googleapis.com/v1/documents/1sQbXyZLetterExample000111222333:batchUpdate`

```json
{
  "requests": [
    { "insertText": { "endOfSegmentLocation": {}, "text": "Clive Bennett\n" } },
    { "insertText": { "endOfSegmentLocation": {}, "text": "123 Harbour Street\nKingston, Jamaica\n" } },
    { "insertText": { "endOfSegmentLocation": {}, "text": "March 15, 2026\nBoard of Directors\nJamaica Housing Cooperative\nKingston, Jamaica\n" } },
    { "insertText": { "endOfSegmentLocation": {}, "text": "Dear Volunteer Coordinator Hiring Committee,\n" } },
    { "insertText": { "endOfSegmentLocation": {}, "text": "I am writing to express my interest in the Volunteer Coordinator role. For thirty years I have maintained a 200-unit building in Jamaica, overseeing plumbing, electrical, and structural repairs while coordinating resident move-ins, inspections, and work orders.\n" } },
    { "updateTextStyle": { "range": { "startIndex": 1, "endIndex": 15 }, "textStyle": { "bold": true, "fontSize": { "magnitude": 12.0, "unit": "PT" } }, "fields": "bold,fontSize" } },
    { "updateParagraphStyle": { "range": { "startIndex": 1, "endIndex": 15 }, "paragraphStyle": { "alignment": "CENTER" }, "fields": "alignment" } },
    { "updateParagraphStyle": { "range": { "startIndex": 178, "endIndex": 439 }, "paragraphStyle": { "alignment": "JUSTIFIED" }, "fields": "alignment" } },
    { "createParagraphBullets": { "range": { "startIndex": 637, "endIndex": 862 }, "bulletPreset": "BULLET_DISC_CIRCLE_SQUARE" } },
    { "replaceAllText": { "containsText": { "text": "coordinator", "matchCase": false }, "replaceText": "Coordinator" } }
  ]
}
```

Response (`BatchUpdateDocumentResponse`):
```json
{
  "documentId": "1sQbXyZLetterExample000111222333",
  "replies": [
    {}, {}, {}, {}, {},
    {}, {}, {}, {},
    { "replaceAllText": { "occurrencesChanged": 2 } }
  ],
  "writeControl": {}
}
```
Replies are positional; only `replaceAllText` produces a non-empty reply (`occurrencesChanged`), exactly as documented in [Response types](https://developers.google.com/workspace/docs/api/reference/rest/v1/documents/response).

### 7.4 print_document — successful one-page print
`GET https://www.googleapis.com/drive/v3/files/1sQbXyZLetterExample000111222333/export?mimeType=application/pdf` → raw PDF bytes; environment wrapper returns:
```json
{
  "documentId": "1sQbXyZLetterExample000111222333",
  "mimeType": "application/pdf",
  "pageCount": 1,
  "printable": true,
  "pdf": "JVBERi0xLjQKJeLjz9MKMyAwIG9iago8PCAvVHlwZSAvUGFnZSAvUGFyZW50IDEgMCBSIC9NZWRpYUJveCBbMCAwIDYxMiA3OTJdIC9SZXNvdXJjZXMgMiAwIFIgL0NvbnRlbnRzIDQgMCBSID4+CmVuZG9iago=..."
}
```

### 7.5 print_document — over one page (warning, artifact still produced)
```json
{
  "documentId": "1sQbXyZLetterExample000111222333",
  "mimeType": "application/pdf",
  "pageCount": 2,
  "printable": false,
  "warning": "Document is 2 pages; maxPages is 1. Shorten the letter or adjust page size, margins, or paragraph spacing, then print again.",
  "pdf": "JVBERi0xLjQK..."
}
```

### 7.6 Error responses (Google API standard error body)
`400 INVALID_ARGUMENT` — e.g. deleting the body's final newline:
```json
{
  "error": {
    "code": 400,
    "message": "Request contains an invalid argument.",
    "status": "INVALID_ARGUMENT",
    "details": [ { "@type": "type.googleapis.com/google.rpc.BadRequest", "fieldViolations": [ { "field": "requests[0].deleteContentRange.range", "description": "Cannot delete the final newline of the body." } ] } ]
  }
}
```
`404 NOT_FOUND` — unknown document id: `{ "error": { "code": 404, "message": "Requested entity was not found.", "status": "NOT_FOUND" } }`.
`403 PERMISSION_DENIED` — no access: `{ "error": { "code": 403, "message": "The caller does not have permission", "status": "PERMISSION_DENIED" } }`.