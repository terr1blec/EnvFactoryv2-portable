# HowellPilotProposalWorkspace — Research Report (Specification)

## 1. Direction

A county-workstation **document and presentation environment** for drafting the **Fire Marshal Howell pilot proposal memo and slide deck**. It fills the one missing layer between the existing Travis County data environments (`TravisCountyFMD` building/alarm records, `FireCodeReference` compliance corpus) and the decision-maker: a faithful **Google Slides API v1** reproduction (the natural counterpart to the already-covered Google Docs API in `GoogleDocsLetter`) plus **Google Docs v1** memo drafting and **Google Drive** PDF export, bound together by a thin proposal tracker.

## 2. Overview

The environment reproduces the Google Workspace editing surface on a county workstation. A seeded **Google Docs document** (`documents.create/get/batchUpdate`, Drive `files.export`) holds the standard-format memo to Fire Marshal Howell — purpose, three site gaps, the *supplement-not-replace* compliance story, cost, funding, and success metrics. A seeded **Google Slides presentation** (`presentations.create/get/batchUpdate`, `presentations.pages.get/getThumbnail`, Drive `files.export`) holds a 10-slide pilot deck covering the same content. Both artifacts are backed by seeded workspace reference data derived from the `TravisCountyFMD`/`FireCodeReference` world: the three site gaps (10th-floor false alarms at 700 Lavaca, SLC loop 2 continuity at 700 Lavaca, Elroy Library single-zone coverage), a 10-line cost build-up, four funding sources, and six baseline-to-target success metrics. A thin app-layer **Proposal** record links the two artifacts and enforces a draft→review→approved→submitted lifecycle. Core workflow: read reference data → draft/format the memo → draft/format the deck → verify via `get`/thumbnail/PDF export → advance the proposal.

## 3. Entities

### 3.1 Document (the memo) — Google Docs REST resource
Purpose: the pilot proposal memo; the entire state an agent edits and exports.
(source: https://developers.google.com/docs/api/reference/rest/v1/documents)

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `documentId` | string | immutable, env-assigned | Opaque doc id; input to get/batchUpdate/export. |
| `title` | string | set at create; only field honored by create | Memo title. |
| `revisionId` | string | changes on every successful batchUpdate | Optimistic-concurrency token for `write_control.required_revision_id`. |
| `body` | Body | always ends with final newline paragraph; leading SectionBreak at 0..1 | `content[]` of StructuralElements (Paragraph, SectionBreak). All indices are 0-based UTF-16 body offsets. |
| `documentStyle` | DocumentStyle | US Letter 612×792 PT, 72 PT margins, pageNumberStart 1 | Page geometry consumed by PDF export. |
| `namedStyles` | dict | NORMAL_TEXT, TITLE, SUBTITLE, HEADING_1..6 | Defaults inherited by unset fields. |
| `lists` | dict | present only after createParagraphBullets | Bullet list properties. |

Nested formatting objects (same shapes as `GoogleDocsLetter`, source: https://developers.google.com/docs/api/reference/rest/v1/documents#TextStyle): **TextRun** (`content`, `textStyle`), **ParagraphStyle** (`namedStyleType`, `alignment` START/CENTER/END/JUSTIFIED, `lineSpacing`, `spaceAbove`, `spaceBelow`, `indentFirstLine`, `indentStart`, `indentEnd`, `keepWithNext`, `avoidWidowAndOrphan`, `pageBreakBefore`, `headingId`), **TextStyle** (`bold`, `italic`, `underline`, `fontSize{magnitude,unit}`, `foregroundColor`, `weightedFontFamily`, `baselineOffset`), **DocumentStyle** (`pageSize`, `marginTop/Bottom/Left/Right`, `pageNumberStart`, `marginHeader`, `marginFooter`).

### 3.2 Presentation (the deck) — Google Slides REST resource
Purpose: the 10-slide pilot deck; whole state an agent creates, reads, edits, and exports.
(source: https://developers.google.com/slides/api/reference/rest/v1/presentations)

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `presentationId` | string | immutable, env-assigned | Opaque id; input to get/batchUpdate/export. |
| `mimeType` | string | output | Always `application/vnd.google-apps.presentation`. |
| `title` | string | set at create | Deck title. |
| `pageSize` | Size | default theme 16:9: 12192000×6858000 EMU | `width`/`height` Dimension with `unit` EMU. Output-only at create. |
| `revisionId` | string | changes on every successful batchUpdate | Concurrency token. |
| `slides` | Page[] | ≥1 slide always | The deck's slides (pageType SLIDE). |
| `layouts` | Page[] | output | Default theme layouts; read-only, used for slideLayoutReference and placeholder discovery. |
| `masters` | Page[] | output | Default theme masters; read-only. |
| `notesProperties` | dict | output | `speakerNotesPlaceholderId`. |

### 3.3 Page (slide/layout/master) — presentations.pages resource
Purpose: a slide an agent edits, or a read-only layout/master used as a template.
(source: https://developers.google.com/slides/api/reference/rest/v1/presentations.pages)

| Field | Type | Description |
|---|---|---|
| `objectId` | string | Env-assigned; first slide is `"p"`; later slides `slide_*`. |
| `pageType` | string | `SLIDE`, `MASTER`, `LAYOUT`, `NOTES`, `SPEAKER_NOTES`. |
| `pageElements` | PageElement[] | Shapes, tables, lines, groups on the page. |
| `pageProperties` | PageProperties | `pageBackgroundFill`. |
| `slideProperties` | SlideProperties | `layoutObjectId` of the layout a slide is based on. |
| `revisionId` | string | Output. |

### 3.4 PageElement — the atomic editable object
Purpose: everything placed on a slide; the primary editing unit.
(source: https://developers.google.com/slides/api/reference/rest/v1/presentations.pages#PageElement)

| Field | Type | Description |
|---|---|---|
| `objectId` | string | Unique per presentation; supplied on create or env-assigned. |
| `size` | Size | `{width,height}` in EMU. |
| `transform` | AffineTransform | `{scaleX, scaleY, shearX, shearY, translateX, translateY, unit: "EMU"}`. |
| `title`, `description` | string | Alt text (updatePageElementAltText). |
| `shape` | Shape | `shapeType` (TEXT_BOX, RECTANGLE, ROUND_RECTANGLE, OVAL, …), `shapeProperties` (`shapeBackgroundFill`), `placeholder {type, index, parentObjectId}`, `text`. |
| `table` | Table | `rows`, `columns`, `tableRows[].tableCells[].text` + `tableCellProperties` (`verticalAlignment` TOP/MIDDLE/BOTTOM, `padding`, `backgroundColorFill`). |
| `line` | Line | `lineProperties`, `lineType`, `category` (STRAIGHT/BENT/CURVED). |
| `groupedObjects` | Group | `children`, `childrenObjectIds`. |

Text inside a shape/table cell is `TextContent` (`textElements[]`), each element a `TextRun {content, style}` or `paragraphMarker {style, bullet}` — mirroring the Docs text model but with Slides `TextStyle` (adds `link`; same bold/italic/underline/fontSize/foregroundColor fields) and Slides `ParagraphStyle` (`alignment`, `lineSpacing`, `namedStyleType`, `spaceAbove/Below`, `indent*`, `direction`). (source: https://developers.google.com/slides/api/reference/rest/v1/presentations.pages#TextContent)

### 3.5 Proposal (workspace app-layer state)
Purpose: link the memo and deck into one proposal and track its lifecycle (workspace state, analogous to `AICFieldNotes` itineraries; not a Google API resource).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | env-assigned, e.g. `prop_howell_pilot_2026` | Proposal key. |
| `title` | string | required | e.g. "Fire Marshal Howell Pilot Proposal". |
| `memo_document_id` | string | nullable; must reference an existing Document | The memo artifact. |
| `presentation_id` | string | nullable; must reference an existing Presentation | The deck artifact. |
| `status` | string | `draft` (default) → `review` → `approved` → `submitted` | Lifecycle (see State & Rules). |
| `created_at`, `updated_at` | string | ISO datetime | Timestamps. |
| `readiness` | dict | derived | `memo_page_count`, `deck_slide_count`, `memo_exported`, `deck_exported`, and content flags (`gaps_covered`, `compliance_story_covered`, `cost_covered`, `funding_covered`, `metrics_covered`). |

## 4. Tools

19 tools. All Google-faithful tools return the standard API error envelope `{"error": {"code", "message", "status"}}` with statuses `INVALID_ARGUMENT` (400), `NOT_FOUND` (404), `PERMISSION_DENIED` (403). Sources: https://developers.google.com/slides/api/reference/rest, https://developers.google.com/docs/api/reference/rest, https://developers.google.com/drive/api/guides/ref-export-formats.

### Memo (Google Docs v1 + Drive export)

**1. `memo_create(title)`** — `documents.create`; creates a blank Document honoring only `title` (any other request fields ignored). Returns full Document with initial `revisionId`, leading SectionBreak at 0..1, one empty `"\n"` paragraph (1..2). Errors: 400 INVALID_ARGUMENT, 403 PERMISSION_DENIED. (source: https://developers.google.com/docs/api/reference/rest/v1/documents/create)

**2. `memo_get(document_id)`** — `documents.get`; returns the full current Document (body with exact indices, documentStyle, namedStyles, lists, revisionId). Read-only; the discovery/verification tool. Errors: 404, 403. (source: https://developers.google.com/docs/api/reference/rest/v1/documents/get)

**3. `memo_update(document_id, requests, write_control)`** — `documents.batchUpdate`; atomic all-or-nothing: any invalid request (illegal index, deleting body's final newline or leading section break, >1 union member set, bad fields mask, stale `write_control.required_revision_id`) fails the whole call with 400 and no change. Supported request members: `insertText` (location/endOfSegmentLocation; embedded `\n` creates new paragraphs), `deleteContentRange`, `replaceAllText` (containsText{matchCase, searchByRegex?}), `updateTextStyle`, `updateParagraphStyle`, `updateDocumentStyle`, `insertPageBreak`, `createParagraphBullets` (bulletPreset), `deleteParagraphBullets`. Returns `{documentId, replies, writeControl}`; replies positional, only `replaceAllText` yields `{occurrencesChanged}`. Errors: 400/404/403. (source: https://developers.google.com/docs/api/reference/rest/v1/documents/batchUpdate)

**4. `memo_export_pdf(document_id, mime_type="application/pdf", max_pages=3)`** — Drive `files.export`; renders PDF from documentStyle/namedStyles/PageBreaks, computes `pageCount`, `printable = pageCount <= max_pages`. Supported mime types: application/pdf, docx, odt, rtf, text/plain, application/zip, application/epub+zip, text/markdown. Returns `{documentId, mimeType, pageCount, printable, pdf}` (+ `warning` when over limit). Errors: 400/404/403. (source: https://developers.google.com/drive/api/guides/ref-export-formats)

### Deck (Google Slides v1 + Drive export)

**5. `deck_create(title)`** — `presentations.create`; creates a Presentation with title, default theme (16:9 pageSize 12192000×6858000 EMU), one blank slide `"p"`, and the theme's layouts/masters. Returns full Presentation. Errors: 400/403. (source: https://developers.google.com/slides/api/reference/rest/v1/presentations/create)

**6. `deck_get(presentation_id)`** — `presentations.get`; returns full Presentation including `slides[]` (object model with pageElements/text), `layouts[]`, `masters[]`, `revisionId`. Primary discovery tool for layout ids, placeholder ids, and verification of edits. Errors: 404/403. (source: https://developers.google.com/slides/api/reference/rest/v1/presentations/get)

**7. `deck_update(presentation_id, requests, write_control)`** — `presentations.batchUpdate`; atomic: invalid request or stale `requiredRevisionId` fails all with 400. Supported request members (the subset a proposal deck needs; images/videos/Sheets charts/refresh are excluded as peripheral): `createSlide` (slideLayoutReference{predefinedLayout|layoutId}, placeholderIdMappings, insertionIndex), `createShape` (shapeType, size, transform, shapeProperties), `createTable` (rows, columns, size, transform), `createLine` (category, lineProperties), `insertText` (objectId, insertionIndex, text), `deleteText` (textRange{type: ALL|FROM_START_INDEX|ALL_FROM_START_INDEX, startIndex, endIndex}, cellLocation), `replaceAllText` (containsText, replaceText, pageObjectIds), `insertTableRows`, `insertTableColumns` (tableObjectId, cellLocation, insertBelow/Right, number), `deleteTableRow`, `deleteTableColumn`, `mergeTableCells`, `unmergeTableCells` (range{location,rowSpan,columnSpan}), `updateTableCellProperties` (fields mask, tableCellProperties), `updateTextStyle`, `updateParagraphStyle` (fields mask, textRange/cellLocation), `updateShapeProperties` (fields, shapeProperties), `updateLineProperties`, `updatePageElementTransform` (applyMode ABSOLUTE/RELATIVE, transform), `updatePageProperties`, `updateSlideProperties` (layoutObjectId), `deleteObject`, `duplicateObject` (objectIds map, insertionIndex), `groupObjects`, `ungroupObjects`, `updatePageElementAltText`. Returns `{presentationId, replies, writeControl}` with the new `requiredRevisionId`; replies carry `{createSlide:{objectId}}`, `{createShape:{objectId}}`, `{createTable:{objectId}}`, `{replaceAllText:{occurrencesChanged}}`, `{duplicateObject:{objectId}}`, `{}` for text/style/delete ops. Errors: 400/404/403. (source: https://developers.google.com/slides/api/reference/rest/v1/presentations/batchUpdate)

**8. `deck_get_slide(presentation_id, page_object_id)`** — `presentations.pages.get`; returns one Page with full pageElements/text object model; used to verify a slide after edits and discover text indices. Errors: 404/403. (source: https://developers.google.com/slides/api/reference/rest/v1/presentations.pages/get)

**9. `deck_get_thumbnail(presentation_id, page_object_id, thumbnail_size="LARGE", mime_type="PNG")`** — `presentations.pages.getThumbnail`; returns `{contentUrl, contentType, width, height}` (LARGE=1600×900, MEDIUM=800×450, SMALL=320×180; PNG/JPEG) for visual verification. Errors: 404/403. (source: https://developers.google.com/slides/api/reference/rest/v1/presentations.pages/getThumbnail)

**10. `deck_export_pdf(presentation_id, mime_type="application/pdf", max_pages=12)`** — Drive `files.export`; renders PDF from pageSize/elements; returns `{presentationId, mimeType, pageCount, slideCount, printable, pdf}` (+ `warning` if over limit). Supported: application/pdf, pptx, odp, text/plain, application/zip. Errors: 400/404/403. (source: https://developers.google.com/drive/api/guides/ref-export-formats)

### Proposal tracker (app layer)

**11. `proposal_create(title, memo_document_id=None, presentation_id=None)`** — creates a Proposal in `draft`; validates referenced ids exist. Returns the Proposal. Errors: conflict (duplicate title), not_found (bad artifact id).

**12. `proposal_get(proposal_id)`** — returns Proposal with computed `readiness`: exports the linked memo/deck (page/slide counts, printable flags) and scans memo text + deck text for coverage keywords (gap names, "supplement", cost total, funding sources, metric terms) to set the five content flags. Errors: not_found.

**13. `proposal_update(proposal_id, memo_document_id=None, presentation_id=None, status=None)`** — assigns artifact ids (validating existence) and advances `status` per the state machine below. Errors: state_error, not_found, validation_error.

### Reference data (seeded workspace facts; discovery + input sources)

**14. `get_pilot_gaps()`** — returns the three seeded site gaps (id, site, title, description, evidence refs to `TravisCountyFMD` device/zone records, code refs) — the factual basis for memo section 2 and deck slides 4–6.

**15. `get_pilot_cost()`** — returns the 10-line cost build-up with `line_item`, `qty`, `unit_cost`, `amount`, `category`, `basis` and the computed `total` ($24,167).

**16. `get_funding_sources()`** — returns the funding table (source, amount, status, notes) and the computed `funded_total`, `requested_total`, `gap`.

**17. `get_success_metrics()`** — returns the six baseline→target metrics with `measure`, `baseline`, `target`, `data_source`, `code_ref` (NFPA 72 §26.2.2 etc.).

**18. `memo_template_get()`** — returns the memo skeleton: header block (TO/FROM/DATE/SUBJECT/CC/ATTACHMENT) and six body sections with one-line guidance each (standard memo format; source: https://owl.purdue.edu/owl/subject_specific_writing/professional_technical_writing/memos.html).

**19. `list_slide_layouts()`** — returns the 11 predefined layouts of the seeded theme with their placeholder types (TITLE/BODY/SUBTITLE/…), so agents can pick `predefinedLayout` for `createSlide` and know which placeholder ids to target.

**Excluded as redundant/peripheral** (per the fidelity bar): Docs comments/suggestions and `documents.operations`; Slides image/video/Sheets-chart creation, `rerouteLine`, `updateImageProperties`, `updateVideoProperties`, `replaceAllShapesWithImage`, master/layout mutation (read-only in the API), thumbnail for masters; Drive `files.list`/metadata/`get`; spreadsheet ops.

## 5. State & Rules

**Docs rules** (source: https://developers.google.com/docs/api/reference/rest/v1/documents/batchUpdate): every successful `memo_update` bumps `revisionId`; subsequent edits must pass the latest revision via `write_control.required_revision_id` or the batch is refused (400). The body's leading SectionBreak and final newline paragraph are undeletable. `replaceAllText` supports `matchCase` and regex (`searchByRegex`). Control characters U+0000–U+0008, U+000C–U+001F, U+E000–U+F8FF are stripped on insert. Seeded template memo: header block filled (TO: C. Howell, Travis County Fire Marshal; FROM: A. Whitfield, Fire Alarm Systems Manager, FMD; DATE: September 14, 2026; SUBJECT: Pilot Proposal — Supplemental IoT Detection and Remote Diagnostics for County Fire Alarm Systems; CC: FMD Director, County CIO; ATTACHMENT: 10-slide deck), six body headings present, body paragraphs empty with bracketed placeholders (`[PURPOSE]`, `[GAP SUMMARY]`, `[COMPLIANCE STORY]`, `[COST]`, `[FUNDING]`, `[METRICS]`, `[RECOMMENDED ACTION]`) for the agent to fill.

**Slides rules** (source: https://developers.google.com/slides/api/reference/rest/v1/presentations/batchUpdate): `revisionId`/`write_control` semantics identical to Docs. `objectId`s are unique per presentation — `createSlide/createShape/createTable` with an existing id → 400. The presentation must always retain ≥1 slide; `deleteObject` on the last slide is refused (400). Text indices are 0-based UTF-16 offsets within a shape's `text`; `insertText` at `insertionIndex` equal to current length appends. `updateTextStyle`/`updateParagraphStyle`/`updateShapeProperties`/`updateTableCellProperties` require a `fields` mask; an unset mask value resets to inherit/empty. Masters and layouts are read-only — `deck_update` cannot create or modify them, only reference them. Batches are validated before application (all-or-nothing). Transforms/positions are in EMU (unit `"EMU"`).

**Proposal lifecycle**: `draft → review → approved → submitted`. Rules: any status may move to `review`; `review → approved` requires both `memo_document_id` and `presentation_id` set; `approved → submitted` requires `memo_exported == true` with `memo_page_count ≤ 3`, `deck_exported == true` with `deck_slide_count ≥ 6`, and all five readiness content flags true; illegal transitions and unmet preconditions → `state_error`. `draft` can be returned to only from `review`.

**Temporal rules**: environment date is **2026-09-14** (clock in the county workstation). The pilot period is **2026-10-01 → 2027-03-31** (6 months). Baseline metrics are measured over the trailing 12 months to **2026-08-31**. The memo date must be the environment date; metrics compare baseline vs. pilot-end targets. These dates make the 2026 annual full-system tests recorded in `TravisCountyFMD` (700 Lavaca next test 2026-08-14; Elroy next test 2026-07-22) the natural discovery events for the gaps.

## 6. Reference Data

All tables seeded in the environment (workspace facts derived from the `TravisCountyFMD`/`FireCodeReference` world; code citations from the real NFPA 72 / IFC provisions reproduced there).

### 6.1 Pilot gaps (3) — source of deck slides 4–6, memo section 2
| id | site | gap | evidence (FMD refs) | code ref |
|---|---|---|---|---|
| `gap_false_alarms` | Travis County Administration Building, 700 Lavaca St (15 floors, Notifier NFS2-3030 addressable) | **10th-floor false alarms**: 14 unwanted alarms in 12 months; HVAC dust at duct detectors; alarm verification not reducing nuisance | FACP history log; devices SLC1-014 area; 2026-08-14 annual test | NFPA 72 (2022) §26.2.2* (alarm verification ≤ 90 s at supervising station); Travis Fire Code §907.6.5 (monitoring) |
| `gap_slc2` | 700 Lavaca, SLC loop 2 | **SLC loop 2 continuity**: 11 trouble events / 38 device-hours offline over 12 months; intermittent open on SLC2 degrades supervision of ~90 devices | FACP trouble log; device_addresses `SLC2-*`; loop field in `list_alarm_devices` | NFPA 72 (2022) Ch 12 (circuits & pathways, Class A/B; pathway survivability) |
| `gap_library` | Elroy Community Library (Fire-Lite MS-5UD conventional) | **Library single-zone coverage**: only Z1 (Reading Room/Stacks, 7 devices) protected; Z2 (Program Room & Offices) partial (4); Z3 (Mechanical/HVAC) none (0) | `detection_zones` Z1/Z2/Z3 in `get_building_alarm_report` (b_elroy) | NFPA 72 (2022) Ch 17 (initiating-device spacing); IFC §907; Travis Fire Code §907.6.5 |

### 6.2 Pilot cost build-up (10 line items) — source for deck slide 8, memo section 4
| # | line_item | qty | unit_cost | amount | category |
|---|---|---|---|---|---|
| 1 | Wireless initiating device (mesh, battery-monitored) | 48 | $90 | $4,320 | hardware |
| 2 | Mesh gateway / access point | 3 | $450 | $1,350 | hardware |
| 3 | IP communication module (primary + cellular backup) | 2 | $1,200 | $2,400 | hardware |
| 4 | Remote diagnostics & analytics SaaS license (12 mo) | 1 | $1,800 | $1,800 | software |
| 5 | Dashboard & data integration (FMD IT) | 1 | $2,500 | $2,500 | services |
| 6 | Installation & commissioning (service contract vendor) | 1 | $7,500 | $7,500 | services |
| 7 | Staff training (FMD technicians) | 1 | $1,200 | $1,200 | services |
| 8 | NFPA 72 record updates / as-built drawings | 1 | $900 | $900 | services |
| 9 | Contingency (10%) | 1 | $2,197 | $2,197 | reserve |
| 10 | **Total** | | | **$24,167** | |

### 6.3 Funding sources (4 + summary) — source for deck slide 8, memo section 4
| source | amount | status | note |
|---|---|---|---|
| FMD Maintenance & Repairs operating budget (FY2027) | $12,000 | committed | FMD allocation |
| County Technology & Innovation Fund | $6,000 | committed | TNR/IT allocation |
| Vendor in-kind (SaaS pilot license) | $1,000 | in-kind | vendor agreement |
| FEMA AFG grant request (Assistance to Firefighters Grant) | $5,167 | pending | competitive application, Q4 2026 — source: https://www.fema.gov/grants/preparedness/firefighters |
| **Summary** | funded **$19,000** / requested **$5,167** / gap **$0** | | cost $24,167 = funded + requested |

### 6.4 Success metrics (6, baseline→target) — source for deck slide 9, memo section 5
| metric | baseline (12 mo to 2026-08-31) | target (pilot end) | measure | code ref |
|---|---|---|---|---|
| Unwanted alarm events, 700 Lavaca | 14 | ≤ 7 (≥50% reduction) | FACP history log | NFPA 72 §26.2.2* |
| Remote alarm verification time (receipt → dispatch decision) | 6.2 min avg | ≤ 2.0 min | monitoring dashboard | NFPA 72 §26.2.2* (90 s supervising-station verification) |
| SLC2 trouble events / offline device-hours | 11 events / 38 hrs | 0 sustained | FACP trouble log | NFPA 72 Ch 12 |
| Elroy Library zones protected | 1 of 3 | 3 of 3 | detection zone report | NFPA 72 Ch 17; IFC §907 |
| Monitoring dashboard availability | n/a | ≥ 99% | SaaS uptime | — |
| Unplanned impairment / fire-watch hours | 6 hrs | 0 | FMD fire-watch log | NFPA 72 Ch 14; IFC §901.7 |

### 6.5 Memo sections (standard memo format) — source: https://owl.purdue.edu/owl/subject_specific_writing/professional_technical_writing/memos.html
| block | content |
|---|---|
| Header | `MEMORANDUM` (centered); TO: C. Howell, Travis County Fire Marshal; FROM: A. Whitfield, Fire Alarm Systems Manager, FMD; DATE: September 14, 2026; SUBJECT: Pilot Proposal — Supplemental IoT Detection and Remote Diagnostics; CC: FMD Director, County CIO; ATTACHMENT: 10-slide deck |
| 1 PURPOSE | One paragraph: request approval of a 6-month pilot |
| 2 BACKGROUND — SITE GAPS | Three bullets: 10th-floor false alarms; SLC2 continuity; library single-zone coverage |
| 3 PROPOSED PILOT — SUPPLEMENT, NOT REPLACE | The IoT layer supplements (never replaces) code-required systems; monitoring stays with the approved supervising station per Travis Fire Code §907.6.5 |
| 4 COST AND FUNDING | $24,167 total; $19,000 committed; $5,167 FEMA AFG request |
| 5 SUCCESS METRICS AND EVALUATION | Six baseline→target metrics; quarterly review |
| 6 RECOMMENDED ACTION | Approve pilot; authorize FY2027 FMD funds; submit AFG application; report at 6 months |

### 6.6 Predefined slide layouts (11) — source: `PredefinedLayout` enum, https://developers.google.com/slides/api/reference/rest/v1/presentations.pages#PredefinedLayout
`BLANK`, `CAPTION_ONLY` (CAPTION, BODY), `TITLE` (TITLE, SUBTITLE), `TITLE_AND_BODY` (TITLE, BODY), `TITLE_AND_TWO_COLUMNS` (TITLE, BODY×2), `TITLE_ONLY` (TITLE), `SECTION_HEADER` (TITLE, BODY), `TWO_COLUMNS` (TITLE, BODY×2), `MAIN_POINT`, `BIG_NUMBER`, `QUOTE`. Seeded theme maps these to concrete layout pages (`layout_0`…`layout_10`) with placeholder object ids (env-determined, e.g. `layout_4_title`, `layout_4_body`).

### 6.7 Deck outline (10 slides) — source for the deck build
| # | layout | slide | content source |
|---|---|---|---|
| 1 | TITLE | Fire Marshal Howell Pilot Proposal — Supplemental IoT Detection & Remote Diagnostics (subtitle: Travis County FMD • Sept 14, 2026) | — |
| 2 | TITLE_AND_BODY | Executive summary | 6.1, 6.2, 6.3, 6.4 |
| 3 | SECTION_HEADER | Why now: three site gaps | 6.1 |
| 4 | TITLE_AND_BODY | Gap 1 — 10th-floor false alarms (700 Lavaca) | gap_false_alarms |
| 5 | TITLE_AND_BODY | Gap 2 — SLC loop 2 continuity (700 Lavaca) | gap_slc2 |
| 6 | TITLE_AND_BODY | Gap 3 — Library single-zone coverage (Elroy) | gap_library |
| 7 | TITLE_AND_BODY | Compliance: supplement, not replace | NFPA 72 Ch 12/23/26; Travis §907.6.5 |
| 8 | TITLE_ONLY + table | Cost & funding | 6.2, 6.3 |
| 9 | TITLE_ONLY + table | Success metrics | 6.4 |
| 10 | TITLE_AND_BODY | Next steps / recommended action | 6.5 §6 |

## 7. Response Examples

Output contracts reproduced from the API reference shapes (sources: https://developers.google.com/slides/api/reference/rest/v1/presentations, /presentations/batchUpdate, /presentations.pages, https://developers.google.com/docs/api/reference/rest/v1/documents, https://developers.google.com/drive/api/guides/ref-export-formats). Ids are environment-determined.

### 7.1 `deck_create` — presentations.create
```json
{
  "presentationId": "1DeckHowellPilot2026",
  "mimeType": "application/vnd.google-apps.presentation",
  "title": "Fire Marshal Howell Pilot Proposal",
  "pageSize": {
    "width":  { "magnitude": 12192000.0, "unit": "EMU" },
    "height": { "magnitude": 6858000.0,  "unit": "EMU" }
  },
  "revisionId": "f7KdPq2vYx8abc",
  "slides": [
    { "objectId": "p", "pageType": "SLIDE", "revisionId": "f7KdPq2vYx8abc" }
  ],
  "layouts": [
    { "objectId": "layout_0",  "pageType": "LAYOUT", "layoutProperties": { "name": "layout_0", "displayName": "Blank", "masterObjectId": "MSTR_default" } },
    { "objectId": "layout_4",  "pageType": "LAYOUT", "layoutProperties": { "name": "layout_4", "displayName": "Title and body", "masterObjectId": "MSTR_default" },
      "pageElements": [
        { "objectId": "layout_4_title", "shape": { "shapeType": "TEXT_BOX", "placeholder": { "type": "TITLE",  "index": 0, "parentObjectId": "layout_4" } } },
        { "objectId": "layout_4_body",  "shape": { "shapeType": "TEXT_BOX", "placeholder": { "type": "BODY",   "index": 0, "parentObjectId": "layout_4" } } }
      ] }
  ],
  "masters": [ { "objectId": "MSTR_default", "pageType": "MASTER" } ]
}
```

### 7.2 `deck_update` — presentations.batchUpdate (create slides, insert text, build cost table)
Request (abridged):
```json
{
  "requests": [
    { "createSlide": { "objectId": "slide_3", "insertionIndex": 2,
        "slideLayoutReference": { "predefinedLayout": "SECTION_HEADER" },
        "placeholderIdMappings": [
          { "layoutPlaceholder": { "type": "TITLE", "index": 0 }, "objectId": "slide_3_title" }
        ] } },
    { "insertText": { "objectId": "slide_3_title", "insertionIndex": 0, "text": "Why Now: Three Site Gaps" } },
    { "replaceAllText": { "containsText": { "text": "[GAP SUMMARY]", "matchCase": true },
        "replaceText": "10th-floor false alarms; SLC2 continuity; library single-zone coverage" } },
    { "createTable": { "objectId": "table_cost", "rows": 11, "columns": 4,
        "size": { "width": { "magnitude": 9000000, "unit": "EMU" }, "height": { "magnitude": 3000000, "unit": "EMU" } } } }
  ]
}
```
Response:
```json
{
  "presentationId": "1DeckHowellPilot2026",
  "replies": [
    { "createSlide": { "objectId": "slide_3" } },
    {},
    { "replaceAllText": { "occurrencesChanged": 1 } },
    { "createTable": { "objectId": "table_cost" } }
  ],
  "writeControl": { "requiredRevisionId": "n9LmRt3uWx5def" }
}
```

### 7.3 `deck_get_slide` — presentations.pages.get
```json
{
  "objectId": "slide_4",
  "pageType": "SLIDE",
  "pageElements": [
    { "objectId": "slide_4_title", "size": { "width": { "magnitude": 9000000, "unit": "EMU" }, "height": { "magnitude": 700000, "unit": "EMU" } },
      "shape": { "shapeType": "TEXT_BOX", "placeholder": { "type": "TITLE", "index": 0, "parentObjectId": "layout_4" },
        "text": { "textElements": [
          { "startIndex": 0, "endIndex": 35, "textRun": { "content": "Gap 1: 10th-Floor False Alarms (700 Lavaca)", "style": { "bold": true, "fontSize": { "magnitude": 40, "unit": "PT" } } } }
        ] } } },
    { "objectId": "slide_4_body",
      "shape": { "shapeType": "TEXT_BOX", "placeholder": { "type": "BODY", "index": 0, "parentObjectId": "layout_4" },
        "text": { "textElements": [
          { "startIndex": 0, "endIndex": 93, "textRun": { "content": "14 unwanted alarms in 12 months; HVAC dust at duct detectors; verification not reducing nuisance.\n", "style": { "fontSize": { "magnitude": 18, "unit": "PT" } } } },
          { "startIndex": 93, "endIndex": 130, "paragraphMarker": { "style": { "namedStyleType": "BODY", "alignment": "START" }, "bullet": { "listId": "list_metric", "glyph": "\u2022", "nestingLevel": 0 } },
            "textRun": { "content": "NFPA 72 \u00a726.2.2* alarm verification: \u2264 90 seconds.\n", "style": {} } }
        ] } } }
  ],
  "slideProperties": { "layoutObjectId": "layout_4" },
  "revisionId": "n9LmRt3uWx5def"
}
```

### 7.4 `deck_get_thumbnail` — presentations.pages.getThumbnail
```json
{
  "contentUrl": "https://slides.googleapis.com/v1/presentations/1DeckHowellPilot2026/pages/slide_4/thumbnail?thumbnailProperties.mimeType=PNG&thumbnailProperties.thumbnailSize=LARGE&access_token=...",
  "contentType": "image/png",
  "width": 1600,
  "height": 900
}
```

### 7.5 `deck_export_pdf` — Drive files.export
```json
{
  "presentationId": "1DeckHowellPilot2026",
  "mimeType": "application/pdf",
  "pageCount": 10,
  "slideCount": 10,
  "printable": true,
  "pdf": "JVBERi0xLjQKJeLjz9MKMTAgMCBvYmoKPDwgL1R5cGUgL1BhZ2UgL1BhcmVudCAxIDAgUiAvTWVkaWFCb3ggWzAgMCAxMjE5MiA2ODU4XSAvUmVzb3VyY2VzIDExIDAgUiAvQ29udGVudHMgMTIgMCBSID4+CmVuZG9iago=..."
}
```

### 7.6 `memo_get` — documents.get (seeded template, abridged header + section)
```json
{
  "documentId": "1MemoHowellPilotTemplate2026",
  "title": "Pilot Proposal Memo — Fire Marshal Howell",
  "revisionId": "a1B2c3D4e5F6",
  "body": { "content": [
    { "endIndex": 1, "sectionBreak": { "sectionStyle": { "sectionType": "CONTINUOUS" } } },
    { "startIndex": 1, "endIndex": 14, "paragraph": { "elements": [ { "startIndex": 1, "endIndex": 14, "textRun": { "content": "MEMORANDUM\n", "textStyle": { "bold": true, "fontSize": { "magnitude": 16, "unit": "PT" } } } } ],
        "paragraphStyle": { "namedStyleType": "NORMAL_TEXT", "alignment": "CENTER" } } },
    { "startIndex": 14, "endIndex": 46, "paragraph": { "elements": [ { "startIndex": 14, "endIndex": 46, "textRun": { "content": "TO:  C. Howell, Travis County Fire Marshal\n", "textStyle": { "bold": true } } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT" } } },
    { "startIndex": 46, "endIndex": 89, "paragraph": { "elements": [ { "startIndex": 46, "endIndex": 89, "textRun": { "content": "FROM:  A. Whitfield, Fire Alarm Systems Manager, FMD\n", "textStyle": { "bold": true } } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT" } } },
    { "startIndex": 89, "endIndex": 113, "paragraph": { "elements": [ { "startIndex": 89, "endIndex": 113, "textRun": { "content": "DATE:  September 14, 2026\n", "textStyle": { "bold": true } } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT" } } },
    { "startIndex": 113, "endIndex": 113, "paragraph": { "elements": [ { "startIndex": 113, "endIndex": 113, "textRun": { "content": "SUBJECT:  [SUBJECT]\n" } } ], "paragraphStyle": { "namedStyleType": "NORMAL_TEXT" } } },
    { "startIndex": 113, "endIndex": 128, "paragraph": { "elements": [ { "startIndex": 113, "endIndex": 128, "textRun": { "content": "1. PURPOSE\n" } } ], "paragraphStyle": { "namedStyleType": "HEADING_1" } } }
  ] },
  "documentStyle": { "pageSize": { "width": { "magnitude": 612.0, "unit": "PT" }, "height": { "magnitude": 792.0, "unit": "PT" } }, "marginTop": { "magnitude": 72.0, "unit": "PT" }, "marginBottom": { "magnitude": 72.0, "unit": "PT" }, "marginLeft": { "magnitude": 72.0, "unit": "PT" }, "marginRight": { "magnitude": 72.0, "unit": "PT" } }
}
```

### 7.7 `memo_update` — documents.batchUpdate (fill subject, format heading) + refusal
```json
{
  "documentId": "1MemoHowellPilotTemplate2026",
  "replies": [ {}, {}, { "replaceAllText": { "occurrencesChanged": 1 } } ],
  "writeControl": {}
}
```
Refusal:
```json
{ "error": { "code": 400, "message": "Request contains an invalid argument.", "status": "INVALID_ARGUMENT",
  "details": [ { "@type": "type.googleapis.com/google.rpc.BadRequest",
    "fieldViolations": [ { "field": "requests[0].deleteContentRange.range", "description": "Cannot delete the final newline of the body." } ] } ] } }
```

### 7.8 `proposal_get` — app layer
```json
{
  "id": "prop_howell_pilot_2026",
  "title": "Fire Marshal Howell Pilot Proposal",
  "status": "review",
  "memo_document_id": "1MemoHowellPilotTemplate2026",
  "presentation_id": "1DeckHowellPilot2026",
  "readiness": {
    "memo_page_count": 2, "memo_exported": true,
    "deck_slide_count": 10, "deck_exported": true,
    "gaps_covered": true, "compliance_story_covered": true,
    "cost_covered": true, "funding_covered": true, "metrics_covered": true
  },
  "created_at": "2026-09-14T09:00:00Z",
  "updated_at": "2026-09-14T16:30:00Z"
}
```

### 7.9 `get_pilot_gaps` — seeded reference data
```json
{
  "gaps": [
    { "id": "gap_false_alarms", "site": "Travis County Administration Building (700 Lavaca St)", "title": "10th-floor false alarms",
      "description": "14 unwanted alarms in trailing 12 months; HVAC dust at duct detectors; alarm verification not reducing nuisance.",
      "evidence": ["FACP history log 2025-09..2026-08", "2026-08-14 annual full-system test"],
      "code_refs": ["NFPA 72 (2022) 26.2.2*", "Travis Fire Code 907.6.5"] },
    { "id": "gap_slc2", "site": "Travis County Administration Building (700 Lavaca St)", "title": "SLC loop 2 continuity",
      "description": "11 trouble events and 38 device-hours offline over 12 months from an intermittent open on SLC2 (~90 devices).",
      "evidence": ["FACP trouble log; device_addresses SLC2-*"], "code_refs": ["NFPA 72 (2022) Ch 12"] },
    { "id": "gap_library", "site": "Elroy Community Library", "title": "Library single-zone coverage",
      "description": "Only Z1 (Reading Room/Stacks) is fully protected; Z2 partial; Z3 none.",
      "evidence": ["Detection zone report b_elroy: Z1 protected/7, Z2 partial/4, Z3 none/0"],
      "code_refs": ["NFPA 72 (2022) Ch 17", "IFC 907", "Travis Fire Code 907.6.5"] }
  ]
}
```