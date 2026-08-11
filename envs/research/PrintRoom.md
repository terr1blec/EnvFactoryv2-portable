# Research Report — PrintRoom: a document-preparation and print environment

## 1. Direction
**PrintRoom** is a document-preparation environment for a community tech-literacy classroom. It lets one person (Ching) write a lesson plan, format accessible **large-print handouts**, embed a recorded **audio demonstration** (the flood story), and **print copies** on networked printers. It fills the gap of a full create → format → embed → print pipeline, combining an authentic Google Docs-style document API, a Drive-style media library, and an IPP/CUPS-style printing service.

## 2. Overview
PrintRoom models the real-world workflow of preparing and reproducing classroom materials. Its core resources are:
- **Document** — a word-processing document (modeled on the Google Docs API `documents` resource): a body of paragraphs, text runs, inline objects (images and embedded audio/video), plus document style (margins, page size) and named styles.
- **MediaFile** — an uploaded media asset (modeled on the Google Drive API `files` resource and PptxGenJS/OneNote media-embed semantics): images, audio (the flood-story recording), and video that can be embedded into documents.
- **Printer** — an IPP Printer object (RFC 8011): capabilities (media sizes, color, duplex, resolution), state, and acceptance of jobs.
- **PrintJob** — an IPP Job object (RFC 8011): a submitted print job with lifecycle state, job-template attributes (copies, sides, media, print-quality), and progress counters.

The flow: `create_document` → `update_document` (insert text, style for large print, embed media) → `export_document` (to PDF) → `print_document`/`create_print_job`+`send_document` → monitor with `get_print_job`/`list_print_jobs` → `cancel_print_job`.

---

## 3. Entities

### 3.1 Document
Purpose: the word-processor file Ching writes and formats. Modeled on the Google Docs API `documents` resource (https://developers.google.com/workspace/docs/api/reference/rest/v1/documents) and the canonical JSON dump at https://developers.google.com/workspace/docs/api/samples/output-json.

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `document_id` | string | required, server-assigned (e.g. `1AbCdEfGhIjKlMnOpQrStUvWxYz`) | Unique document ID. |
| `title` | string | required on create | Document title, e.g. "Everyday Tech Without Fear — Lesson Plan". |
| `revision_id` | string | server-assigned | Revision token; changes on every `update_document`. |
| `tabs` | list | default `[tab_0]` | Array of `Tab`; each has `tab_properties` (`tab_id`, `title`, `index`) and `document_tab`. |
| `body.content` | list of StructuralElement | default `[section_break, empty_paragraph]` | Ordered content: `paragraph`, `table`, or `section_break` elements. |
| `document_style` | DocumentStyle | default Letter, 72pt margins (see 6.2) | `page_size` (Dimension), `margin_top/bottom/right/left` (Dimension), `page_number_start`. |
| `named_styles` | NamedStyles | default Google defaults (see 6.2) | Named style map: NORMAL_TEXT, HEADING_1..6, TITLE, SUBTITLE with text/paragraph styles. |
| `lists` | map | empty | List definitions keyed by `list_id` (`kix.*`), with glyph presets. |
| `created_time`, `modified_time` | datetime | server-set | Timestamps. |

**StructuralElement** (one of):
- `paragraph`: `elements` (list of ParagraphElement), `paragraph_style` (named_style_type, alignment, line_spacing (100 = 1.0, 115 = 1.15), indent_first_line, indent_start, space_above, space_below, direction), `bullet` (list_id, nesting_level, text_style).
- `section_break`: `section_style`.
- `table`: rows/columns with cells.

**ParagraphElement** (one of), each with `start_index`, `end_index`:
- `text_run`: `content` (string ending in `\n`) and `text_style`.
- `inline_object_element`: `inline_object_id`, `inline_object_properties` → `embedded_object` (image, audio, or video object).
- `page_break`, `auto_text`.

**TextStyle** (Google Docs `TextStyle`): `bold`, `italic`, `underline`, `strikethrough`, `small_caps`, `foreground_color`, `background_color`, `font_size` (Dimension: `magnitude` pt, `unit` = `PT`), `weighted_font_family` (`font_family`, `weight`), `baseline_offset`.

**Dimension**: `{ "magnitude": number, "unit": "PT" }` — points (1/72 inch), per Google Docs API (https://developers.google.com/workspace/docs/api/reference/rest/v1/documents#Dimension).

### 3.2 MediaFile
Purpose: uploaded media that can be embedded in documents. Modeled on the Google Drive API `files` resource (https://developers.google.com/workspace/drive/api/reference/rest/v3/files) and document media-embedding (PptxGenJS `slide.addMedia`, https://gitbrent.github.io/PptxGenJS/docs/api-media/; Microsoft OneNote API `object data-attachment`, https://learn.microsoft.com/en-us/graph/onenote-images-files).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `file_id` | string | required, server-assigned | Unique file ID. |
| `name` | string | required; include extension | e.g. `flood_story_recording.mp3`. |
| `mime_type` | string | must be in supported set (6.4) | e.g. `audio/mpeg`. |
| `kind` | enum | image / audio / video, derived from mime_type | Category used by embed rules. |
| `size_bytes` | integer | ≥ 0 | File size. |
| `duration_seconds` | number | optional; audio/video only | Playback duration (used for captions, e.g. "2:14"). |
| `md5_checksum` | string | server-computed | Integrity checksum. |
| `created_time` | datetime | server-set | Upload time. |
| `content_uri` | string | server-assigned, ≤ 2 KB | Publicly fetchable URI used by `insert_inline_image`. |

### 3.3 Printer
Purpose: a print queue with capabilities. Modeled on IPP Printer objects (RFC 8011 §3.1, §5.4, https://datatracker.ietf.org/doc/html/rfc8011).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `printer_id` | string | required | e.g. `printer_hp_laserjet_m404dn`. |
| `printer_uri` | string | required | e.g. `ipp://printroom.local/printers/hp_laserjet_m404dn` (CUPS URI scheme, https://openprinting.github.io/cups/doc/spec-ipp.html). |
| `printer_name` | string | required | Human name, e.g. "Front Desk LaserJet". |
| `printer_location` | string | optional | e.g. "Community Room, Building 2". |
| `printer_make_and_model` | string | required | e.g. "HP LaserJet Pro M404dn". |
| `printer_state` | enum | idle / processing / stopped (RFC 8011 §5.4.11) | 3=idle, 4=processing, 5=stopped. |
| `printer_state_reasons` | list | default `["none"]` | RFC 8011 §5.4.12 keywords, e.g. `none`, `media-empty`, `toner-low`, `paused`, `cover-open`. |
| `printer_is_accepting_jobs` | bool | default true | RFC 8011 §5.4.23. |
| `queued_job_count` | integer | ≥ 0 | RFC 8011 §5.4.24. |
| `color_supported` | bool | required | RFC 8011 §5.4.26. |
| `document_format_supported` | list | includes `application/pdf` | RFC 8011 §5.4.22. |
| `media_supported` | list | PWG media names (6.1) | RFC 8011 §5.4 (media-supported). |
| `media_ready` | list | subset of media_supported | Currently loaded media. |
| `sides_supported` | list | subset of one-sided / two-sided-long-edge / two-sided-short-edge | RFC 8011 §5.2.8. |
| `print_quality_supported` | list | subset of draft / normal / high | RFC 8011 §5.2.13 (3/4/5). |
| `copies_supported` | string | e.g. `1-999` (rangeOfInteger) | RFC 8011 §5.2.5. |
| `printer_resolution` | string | e.g. `600dpi` | RFC 8011 §5.2.12. |
| `pages_per_minute` | integer | > 0 | RFC 8011 §5.4.36. |
| `multiple_document_jobs_supported` | bool | default true | RFC 8011 §5.4.16. |

### 3.4 PrintJob
Purpose: a submitted print job with lifecycle and progress. Modeled on IPP Job objects (RFC 8011 §3.2, §5.3).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `job_id` | integer | server-assigned, 1..MAX | Monotonic per printer. |
| `job_uri` | string | server-assigned | e.g. `ipp://printroom.local/jobs/42`. |
| `job_printer_uri` | string | required | Printer this job is assigned to (RFC 8011 §5.3.3). |
| `job_name` | string | required | e.g. "Lesson Plan — Large Print (PDF)". |
| `job_originating_user_name` | string | required | e.g. `ching`. |
| `job_state` | enum | pending / pending-held / processing / processing-stopped / canceled / aborted / completed (RFC 8011 §5.3.7) | 3/4/5/6/7/8/9. |
| `job_state_reasons` | list | default `["none"]` | RFC 8011 §5.3.8 keywords: `none`, `job-hold-until-specified`, `job-canceled-by-user`, `job-completed-successfully`, `job-completed-with-warnings`, `processing-to-stop-point`, `printer-stopped`, `media-needed`. |
| `document_format` | string | default `application/pdf` | Job Template attribute (RFC 8011 §5.2). |
| `copies` | integer | default 1, 1..MAX | RFC 8011 §5.2.5. |
| `sides` | keyword | default `one-sided` | RFC 8011 §5.2.8. |
| `media` | keyword | default printer default (na_letter_8.5x11in) | RFC 8011 §5.2.11. |
| `print_quality` | enum | draft / normal / high (default normal) | RFC 8011 §5.2.13. |
| `orientation_requested` | enum | portrait(3) / landscape(4) / reverse-landscape(5) / reverse-portrait(6), default portrait | RFC 8011 §5.2.10. |
| `job_priority` | integer | 1..100, default 50 | RFC 8011 §5.2.1. |
| `job_k_octets` | integer | ≥ 0 | Job size in KB (RFC 8011 §5.3.17.1). |
| `job_impressions` | integer | ≥ 0 | Number of sides (RFC 8011 §5.3.17.2). |
| `job_media_sheets` | integer | ≥ 1 | Sheets required (RFC 8011 §5.3.17.3). |
| `job_impressions_completed` | integer | ≥ 0, ≤ job_impressions | Progress counter (RFC 8011 §5.3.18.2). |
| `job_media_sheets_completed` | integer | ≥ 0, ≤ job_media_sheets | Progress counter (RFC 8011 §5.3.18.3). |
| `time_at_creation`, `time_at_processing`, `time_at_completed` | integer (epoch) | optional | Event times (RFC 8011 §5.3.14). |
| `source_document_id` | string | optional | The Document whose exported PDF backs this job. |

---

## 4. Tools

### 4.1 Document tools (modeled on the Google Docs API)
Sources: https://developers.google.com/workspace/docs/api/reference/rest/v1/documents/request and https://developers.google.com/workspace/docs/api/concepts/request-response.

#### create_document
- Params: `title` (string, required), `initial_content` (optional list of request objects, default [])
- Behavior: creates an empty Document with one empty paragraph and default Letter/72pt-margin DocumentStyle. If `initial_content` given, applies it as a batch.
- Returns: `{ "document_id": string }` (mirrors `documents.create` response, https://developers.google.com/workspace/docs/api/reference/rest/v1/documents/create).
- Errors: `INVALID_ARGUMENT` (title empty); `PERMISSION_DENIED`.

#### get_document
- Params: `document_id` (string, required)
- Behavior: returns the full Document JSON (mirrors `documents.get`).
- Returns: `Document` (see 3.1 / 7.2).
- Errors: `NOT_FOUND` (unknown id).

#### update_document
- Params: `document_id` (string), `requests` (list of request objects, required, 1..N; mirrors `documents.batchUpdate` body `{ "requests": [...] }`)
- Request objects supported (each a union, exactly one field set):
  - `insert_text` — `{ "text": string, "location": {"index": int, "segment_id": ""} | "end_of_segment_location": {...} }`
  - `update_text_style` — `{ "text_style": TextStyle, "fields": "fontSize,bold,...", "range": {"start_index": int, "end_index": int} }` (fields is a FieldMask, e.g. `"bold"` or `"fontSize,fontFamily"`)
  - `update_paragraph_style` — `{ "paragraph_style": ParagraphStyle, "fields": "alignment,lineSpacing,...", "range": {...} }`
  - `update_document_style` — `{ "document_style": DocumentStyle, "fields": "marginTop,pageSize,..." }`
  - `insert_inline_image` — `{ "uri": string, "object_size": {"height": Dimension, "width": Dimension}, "location": {...} }`
  - `insert_media` — `{ "media_file_id": string, "object_size": {...}, "location": {...} }` (embeds a MediaFile; audio/video become an embedded audio/video InlineObject with a caption paragraph appended — see State & Rules 5.4)
  - `create_paragraph_bullets` — `{ "range": {...}, "bullet_preset": "BULLET_DISC_CIRCLE_SQUARE" }`
  - `insert_page_break` — `{ "location": {...} }`
  - `delete_content_range` — `{ "range": {"start_index": int, "end_index": int} }`
  - `replace_all_text` — `{ "replace_text": string, "contains_text": {"text": string, "match_case": bool} }`
  - `insert_table` — `{ "rows": int, "columns": int, "location": {...} }`
- Behavior: applies requests sequentially; replies are returned in request order. Inserting `\n` implicitly creates a new Paragraph (Google structural edit rules, https://developers.google.com/workspace/docs/api/concepts/rules-behavior).
- Returns: `{ "replies": [ per-request reply ], "document_id": string }` — reply shapes: `insert_text` → `{"insert_text": {}}`; `insert_inline_image`/`insert_media` → `{"insert_inline_image": {"object_id": "kix.*"}}`; `replace_all_text` → `{"replace_all_text": {"occurrences_changed": int}}`; others → `{}`.
- Errors: `INVALID_ARGUMENT` (bad index, invalid structure — see 5.1/5.2), `NOT_FOUND`.

#### export_document
- Params: `document_id` (string), `mime_type` (string, default `application/pdf`, allowed: `application/pdf`, `text/plain`)
- Behavior: renders the document (mirrors Google Drive `files.export`, https://developers.google.com/workspace/drive/api/reference/rest/v3/files/export). Embedded audio/video render as labeled placeholder boxes with caption text (they cannot print).
- Returns: `{ "export_id": string, "name": "<title>.pdf", "mime_type": "application/pdf", "page_count": int, "size_bytes": int }`.
- Errors: `INVALID_ARGUMENT` (unsupported export mime type).

### 4.2 Media tools (modeled on Google Drive files)
Sources: https://developers.google.com/workspace/drive/api/reference/rest/v3/files, https://developers.google.com/workspace/drive/api/guides/manage-uploads.

#### upload_media
- Params: `name` (string, required, include extension), `mime_type` (string, required, see 6.4), `size_bytes` (int, required), `duration_seconds` (number, optional), `content` (base64 string, optional placeholder)
- Behavior: creates a MediaFile. Enforces size limit 5 MB for simple uploads (Google Drive simple upload limit, https://developers.google.com/workspace/drive/api/guides/manage-uploads).
- Returns: `MediaFile` (see 7.5).
- Errors: `INVALID_ARGUMENT` (unsupported mime type), `QUOTA_EXCEEDED` (> 5 MB).

#### list_media
- Params: `kind` (optional filter: image/audio/video), `page_size` (int, default 20)
- Returns: `{ "files": [MediaFile], "next_page_token": string|null }`.
- Errors: `INVALID_ARGUMENT`.

### 4.3 Printer tools (modeled on IPP operations)
Sources: RFC 8011 §4.2 (https://datatracker.ietf.org/doc/html/rfc8011), CUPS IPP operations table (https://openprinting.github.io/cups/doc/spec-ipp.html).

#### list_printers
- Params: `accepting_jobs_only` (bool, default false)
- Behavior: enumerates printer objects (mirrors Get-Printer-Attributes against each discovered printer; cf. `ippfind` in CUPS docs).
- Returns: `{ "printers": [Printer] }`.

#### get_printer
- Params: `printer_id` (string, required)
- Behavior: returns full printer attributes (mirrors IPP Get-Printer-Attributes, RFC 8011 §4.2.5; response shape per `get-printer-attributes.test`).
- Returns: `Printer` (see 7.4).
- Errors: `NOT_FOUND`.

### 4.4 Print-job tools (modeled on IPP operations)
Sources: RFC 8011 §4.2/§4.3; CUPS operation list at https://openprinting.github.io/cups/doc/spec-ipp.html.

#### validate_print_job
- Params: `printer_id`, `job_template` (copies, sides, media, print_quality, orientation_requested, job_priority — all optional)
- Behavior: validates job-template attributes against printer capabilities without creating a job (mirrors IPP Validate-Job, RFC 8011 §4.2.3).
- Returns: `{ "valid": true, "status_code": "successful-ok" }` or list of rejected attributes.
- Errors: `client-error-attributes-or-values-not-supported` (0x040B) style errors with offending attribute names.

#### print_document
- Params: `document_id` (string, required), `printer_id` (string, required), `copies` (int, default 1), `sides` (keyword, default `one-sided`), `media` (keyword, default printer default), `print_quality` (enum, default `normal`), `job_name` (string, optional; defaults to document title), `page_ranges` (optional list of `{start,end}`)
- Behavior: one-shot print (mirrors IPP Print-Job, RFC 8011 §4.2.1): exports the document to PDF, validates the job template, creates a Job in `pending`, then processes it (see 5.3). Returns job in `pending` state with `job_id`.
- Returns: `PrintJob` (see 7.6).
- Errors (IPP status-code values, RFC 8011 App. B): `client-error-document-format-not-supported` (0x040A), `client-error-attributes-or-values-not-supported` (0x040B), `client-error-not-found` (0x0406), `server-error-not-accepting-jobs` (0x0506), `server-error-busy` (0x0507).

#### create_print_job
- Params: `printer_id`, same job_template fields as `print_document` (all optional), `job_name` (string, optional)
- Behavior: two-step print (mirrors IPP Create-Job, RFC 8011 §4.2.4): creates the Job (`pending`) without data; a later `send_document` attaches the PDF.
- Returns: `PrintJob` with `job_state: pending`, `number_of_documents: 0`.

#### send_document
- Params: `job_id` (int, required), `document_id` (string, required), `last_document` (bool, default true)
- Behavior: attaches the exported PDF to an existing job (mirrors IPP Send-Document, RFC 8011 §4.3.1). If `last_document` and no further docs, the job becomes eligible for processing.
- Returns: `PrintJob`.
- Errors: `client-error-not-found` (no such job), `client-error-not-possible` (job not in pending/pending-held state).

#### get_print_job
- Params: `job_id` (int, required)
- Behavior: returns job attributes incl. progress (mirrors IPP Get-Job-Attributes, RFC 8011 §4.3.4).
- Returns: `PrintJob` (see 7.7).
- Errors: `client-error-not-found`.

#### list_print_jobs
- Params: `printer_id` (string, required), `which_jobs` (keyword, default `not-completed`; allowed: `aborted`, `all`, `canceled`, `completed`, `not-completed`, `pending`, `pending-held`, `processing`, `processing-stopped` — per CUPS `which-jobs`), `my_jobs_only` (bool, default false), `limit` (int, default 100)
- Behavior: lists jobs on a printer (mirrors IPP Get-Jobs, RFC 8011 §4.2.6; e.g. `get-jobs.test` from CUPS).
- Returns: `{ "jobs": [PrintJob] }` (see 7.8).
- Errors: `client-error-not-found` (bad printer).

#### cancel_print_job
- Params: `job_id` (int, required)
- Behavior: cancels a job not in a terminating state (mirrors IPP Cancel-Job, RFC 8011 §4.3.3). Job transitions to `canceled`; printer stops after the current sheet.
- Returns: `{ "status_code": "successful-ok", "job_id": int, "job_state": "canceled" }`.
- Errors: `client-error-not-possible` (job already completed/aborted).

#### hold_print_job / release_print_job
- Params: `job_id` (int, required), `hold_until` (keyword, optional: `no-hold`, `indefinite`, `day-time`, `evening`, `weekend`, default `indefinite`) for hold
- Behavior: hold puts job in `pending-held` (RFC 8011 §4.3.5); release returns it to `pending` (RFC 8011 §4.3.6).
- Returns: `{ "job_id": int, "job_state": "pending-held" | "pending" }`.

---

## 5. State & Rules

### 5.1 Document index model (Google Docs structural rules)
Source: https://developers.google.com/workspace/docs/api/concepts/structure, https://developers.google.com/workspace/docs/api/concepts/rules-behavior.
- All indexes are **zero-based UTF-16 code units** relative to the body segment start; surrogate pairs (emoji) count as 2.
- The body always begins with a `section_break` element (endIndex 1) and a default empty paragraph; new content is inserted at index 1.
- Every paragraph's text ends with `\n`; a text run never crosses a paragraph boundary.
- Inserting a `\n` via `insert_text` implicitly creates a new Paragraph whose style copies the paragraph at the insertion index.
- Text must be inserted **within the bounds of an existing Paragraph** (e.g., not at a table's start index, not between a table and its preceding paragraph). Invalid → 400 `INVALID_ARGUMENT`.
- `delete_content_range` may not delete: one code unit of a surrogate pair, the final newline of a segment, or a Table/Equation boundary without the whole element. Invalid deletes → 400.

### 5.2 Inline image / media rules (Google Docs)
Source: https://developers.google.com/workspace/docs/api/how-tos/images, rules-behavior page.
- `insert_inline_image`: image must be PNG, JPEG, or GIF; < 50 MB; ≤ 25 megapixels; URI publicly accessible and ≤ 2 KB. Must insert within an existing paragraph; cannot insert inside a footnote or equation.
- `object_size`: if one dimension given, the other is computed to preserve aspect ratio; if both, image scales to fit while keeping ratio.
- `insert_media` (environment extension, patterned on PptxGenJS `addMedia` audio/video semantics — https://gitbrent.github.io/PptxGenJS/docs/api-media/ — and OneNote `object data-attachment`): allowed kinds/mime types are audio (`audio/mpeg`, `audio/wav`) and video (`video/mp4`). Audio/video embeds create an `inline_object_element` with kind `AUDIO`/`VIDEO`, and automatically append a following caption paragraph `"🎧 Demonstration: <file name> (<m:ss>)"` / `"🎬 Video: <file name> (<m:ss>)"`. Embedded audio/video do not render on paper; `export_document` renders them as a labeled box with the caption.

### 5.3 Print job lifecycle (IPP state machine)
Source: RFC 8011 §3.2, §5.3.7 (https://datatracker.ietf.org/doc/html/rfc8011).
- States (values): `pending`(3) → `processing`(5) → `completed`(9); `pending` ↔ `pending-held`(4) via hold/release; `processing` → `processing-stopped`(6) on recoverable error; terminating states: `canceled`(7), `aborted`(8), `completed`(9).
- When a job is created via `create_print_job`/`print_document`, it starts `pending`. It becomes `processing` once data is attached and a printer is idle; processing advances `job_impressions_completed` and `job_media_sheets_completed` (about 2 seconds per sheet at `pages_per_minute`; simulated ticks).
- On completion: state `completed`, reasons `job-completed-successfully` (or `job-completed-with-warnings` if toner-low etc.), `time_at_completed` set.
- `cancel_print_job` from pending/processing → `canceled`, reasons `job-canceled-by-user`.
- Printer errors (paper out `media-empty`, `toner-empty`, `cover-open`) pause progress; after a configurable recovery the job either resumes or transitions `processing-stopped` → `aborted` (reasons `printer-stopped`).
- Cancel/abort/completed are terminating: no further state changes (RFC 8011 §2.3.12).

### 5.4 Print job validation rules (IPP job-template semantics)
Source: RFC 8011 §5.2, App. C; CUPS scheduler validation (https://github.com/apple/cups/blob/master/scheduler/job.h).
- Printer must have `printer_is_accepting_jobs = true`, else `server-error-not-accepting-jobs` (0x0506).
- `media` must be in `media_supported`; if only `media_ready` is checked and media is not ready, job goes `pending-held` with reason `media-needed`.
- `sides` must be in `sides_supported`; `print_quality` in `print_quality_supported`; `copies` within `copies_supported` range; unsupported values → `client-error-attributes-or-values-not-supported` (0x040B).
- `job-priority` range 1..100, default 50 (RFC 8011 §5.2.1); higher value = sooner scheduling.
- A multi-document job requires `multiple_document_jobs_supported = true` (RFC 8011 §5.4.16); otherwise `server-error-multiple-document-jobs-not-supported` (0x0509).

### 5.5 Large-print formatting rules
Sources: American Council of the Blind Large Print Guidelines (2022) https://www.acb.org/large-print-guidelines; RNIB large & giant print https://www.rnib.org.uk/living-with-sight-loss/independent-living/leisure/reading-and-books/large-and-giant-print/; UKAAF MS03/G003 https://www.ukaaf.org/standards/.
- The environment ships a `LARGE_PRINT` named-style preset (Reference Data 6.2) implementing ACB rules: base Arial 18 pt, headings 22 pt (H1) / 20 pt (H2) bold, flush left, ragged right, line spacing 115 (1.15), 1-inch (72 pt) top/left/right margins, single column, emphasis via underline (ACB: "Emphasis — Underline").
- UKAAF/RNIB floor: body text must be ≥ 16 pt for large print; RNIB: "Large print is generally 16 to 18 point size" (https://www.rnib.org.uk/.../large-and-giant-print/). `validate_large_print` returns warnings for any body text run with `font_size < 16` PT, non-Arial families, line spacing < 115, or margins < 72 pt. Warnings never block printing but are surfaced on export.
- `CLEAR_PRINT` preset: 12–14 pt body, 1.5 line spacing (RNIB/AbilityNet guidance). `GIANT_PRINT` preset: body > 18 pt (RNIB: "Giant print is anything larger than this [18pt]").

---

## 6. Reference Data

### 6.1 Media sizes (PWG Media Standardized Names; from CUPS `pwg-media.c` table, https://github.com/apple/cups/blob/master/cups/pwg-media.c, and PWG 5101.1)
| PWG name | Common name | inches | mm | points (WxH) |
|---|---|---|---|---|
| na_letter_8.5x11in | Letter | 8.5 x 11 | 215.9 x 279.4 | 612 x 792 |
| na_legal_8.5x14in | Legal | 8.5 x 14 | 215.9 x 355.6 | 612 x 1008 |
| na_executive_7.25x10.5in | Executive | 7.25 x 10.5 | 184.15 x 266.7 | 522 x 756 |
| na_govt-letter_8x10in | Gov Letter | 8 x 10 | 203.2 x 254 | 576 x 720 |
| na_index-4x6_4x6in | Index 4x6 | 4 x 6 | 101.6 x 152.4 | 288 x 432 |
| na_index-5x8_5x8in | Index 5x8 | 5 x 8 | 127 x 203.2 | 360 x 576 |
| na_number-10_4.125x9.5in | Env #10 | 4.125 x 9.5 | 104.8 x 241.3 | 297 x 684 |
| na_5x7_5x7in | 5x7 | 5 x 7 | 127 x 177.8 | 360 x 504 |
| iso_a4_210x297mm | A4 | 8.27 x 11.69 | 210 x 297 | 595 x 842 |
| iso_a5_148x210mm | A5 | 5.83 x 8.27 | 148 x 210 | 420 x 595 |
| iso_a3_297x420mm | A3 | 11.69 x 16.54 | 297 x 420 | 842 x 1191 |

### 6.2 Named style presets (Google Docs named styles + accessibility standards)
| Preset | NORMAL_TEXT | HEADING_1 | HEADING_2 | Line spacing | Margins |
|---|---|---|---|---|---|
| DEFAULT | Arial 11 pt | 20 pt | 16 pt | 115 | 72 pt all |
| CLEAR_PRINT | Arial 14 pt | 18 pt bold | 16 pt bold | 150 | 72 pt |
| LARGE_PRINT (ACB 2022) | Arial 18 pt, not bold | 22 pt bold, flush left | 20 pt bold, flush left | 115 | 72 pt top/left/right |
| GIANT_PRINT (RNIB) | Arial 22 pt | 26 pt bold | 24 pt bold | 115 | 72 pt |

### 6.3 Printers (seed data)
| printer_id | make_and_model | color | duplex | media_supported | ppm | resolution |
|---|---|---|---|---|---|---|
| printer_front_desk_laserjet | HP LaserJet Pro M404dn | no | yes | letter, legal, a4 | 40 | 600dpi |
| printer_classroom_brother | Brother HL-L2350DW | no | yes | letter, legal, a4, executive | 32 | 600dpi |
| printer_color_ecotank | Epson EcoTank ET-2760 | yes | yes | letter, legal, a4, 4x6, 5x7 | 10 (color) | 5760dpi |
| printer_officejet | HP OfficeJet Pro 9015e | yes | yes | letter, legal, a4, envelope10 | 22 (black) | 4800dpi |
| printer_copier_canon | Canon imageCLASS MF445dw | no | yes | letter, legal, a4 | 38 | 600dpi |

### 6.4 Supported media MIME types (uploads and embeds)
`image/png`, `image/jpeg`, `image/gif` (insertable inline, Google image rules), `audio/mpeg`, `audio/wav` (embeddable audio), `video/mp4` (embeddable video). Document format for print: `application/pdf` (export) and `application/vnd.google-apps.document` (native).

### 6.5 Starter media library (seed state)
| file_id | name | mime_type | kind | duration |
|---|---|---|---|---|
| media_flood_story | Flood Story Recording (Ching).mp3 | audio/mpeg | audio | 134 s |
| media_flood_story_alt | Flood Story — Slow Version.wav | audio/wav | audio | 168 s |
| media_smartphone_photo | Smartphone Basics.jpg | image/jpeg | image | — |
| media_wifi_diagram | Wi-Fi Router Diagram.png | image/png | image | — |
| media_safety_video | Internet Safety Basics.mp4 | video/mp4 | video | 302 s |

### 6.6 job-state-reasons / printer-state-reasons seed vocabulary (RFC 8011 §5.3.8, §5.4.12)
Job: `none`, `job-hold-until-specified`, `job-canceled-by-user`, `job-completed-successfully`, `job-completed-with-warnings`, `processing-to-stop-point`, `printer-stopped`, `media-needed`, `job-password-wait`.
Printer: `none`, `media-empty`, `media-needed`, `toner-low`, `toner-empty`, `cover-open`, `paused`, `input-tray-missing`, `door-open`.

---

## 7. Response Examples

### 7.1 create_document request & response
Request: `POST /v1/documents` body `{"title": "Everyday Tech Without Fear — Lesson Plan"}`
Response (mirrors `documents.create`, https://developers.google.com/workspace/docs/api/reference/rest/v1/documents/create):
```json
{
  "document_id": "1ChingLessonPlan2024AbC123"
}
```

### 7.2 get_document response (Document JSON; shape from https://developers.google.com/workspace/docs/api/samples/output-json)
```json
{
  "title": "Everyday Tech Without Fear — Lesson Plan",
  "revision_id": "np_INheZiecEMA",
  "document_id": "1ChingLessonPlan2024AbC123",
  "tabs": [
    {
      "tab_properties": { "tab_id": "t.0", "title": "Lesson Plan", "index": 0 },
      "document_tab": {
        "body": {
          "content": [
            { "end_index": 1, "section_break": { "section_style": { "section_type": "CONTINUOUS", "content_direction": "LEFT_TO_RIGHT" } } },
            {
              "start_index": 1, "end_index": 42,
              "paragraph": {
                "elements": [
                  { "start_index": 1, "end_index": 42, "text_run": {
                      "content": "Everyday Tech Without Fear\n",
                      "text_style": { "bold": true, "font_size": { "magnitude": 22.0, "unit": "PT" }, "weighted_font_family": { "font_family": "Arial", "weight": 700 } } } }
                ],
                "paragraph_style": { "named_style_type": "HEADING_1", "alignment": "START", "direction": "LEFT_TO_RIGHT" }
              }
            },
            {
              "start_index": 42, "end_index": 97,
              "paragraph": {
                "elements": [
                  { "start_index": 42, "end_index": 97, "text_run": {
                      "content": "Lesson 1: Smartphones and the flood story\n",
                      "text_style": { "font_size": { "magnitude": 18.0, "unit": "PT" }, "weighted_font_family": { "font_family": "Arial", "weight": 400 } } } }
                ],
                "paragraph_style": { "named_style_type": "NORMAL_TEXT", "alignment": "START", "line_spacing": 115.0, "direction": "LEFT_TO_RIGHT" }
              }
            }
          ]
        },
        "document_style": {
          "page_size": { "height": { "magnitude": 792.0, "unit": "PT" }, "width": { "magnitude": 612.0, "unit": "PT" } },
          "margin_top": { "magnitude": 72.0, "unit": "PT" },
          "margin_bottom": { "magnitude": 72.0, "unit": "PT" },
          "margin_left": { "magnitude": 72.0, "unit": "PT" },
          "margin_right": { "magnitude": 72.0, "unit": "PT" },
          "page_number_start": 1
        }
      }
    }
  ]
}
```

### 7.3 update_document — batchUpdate request & reply (embed flood story + style)
Request body (`POST /v1/documents/{id}:batchUpdate`, per https://developers.google.com/workspace/docs/api/reference/rest/v1/documents/request):
```json
{
  "requests": [
    { "insert_media": {
        "media_file_id": "media_flood_story",
        "object_size": { "height": { "magnitude": 80.0, "unit": "PT" }, "width": { "magnitude": 240.0, "unit": "PT" } },
        "location": { "index": 97 } } },
    { "update_text_style": {
        "range": { "start_index": 98, "end_index": 138 },
        "text_style": { "font_size": { "magnitude": 18.0, "unit": "PT" }, "weighted_font_family": { "font_family": "Arial", "weight": 400 } },
        "fields": "fontSize,weightedFontFamily" } }
  ]
}
```
Response (`documents.batchUpdate` reply list; `insert_inline_image` reply shape per https://developers.google.com/workspace/docs/api/how-tos/images):
```json
{
  "document_id": "1ChingLessonPlan2024AbC123",
  "replies": [
    { "insert_inline_image": { "object_id": "kix.floodstory.audio.1" } },
    {}
  ]
}
```
Document now contains, after the caption paragraph: `"🎧 Demonstration: Flood Story Recording (Ching).mp3 (2:14)\n"` (caption auto-appended by `insert_media`).

### 7.4 get_printer response (Get-Printer-Attributes; attribute names per RFC 8011 §5.4 and CUPS `get-printer-attributes.test`)
```json
{
  "printer_id": "printer_front_desk_laserjet",
  "printer_uri": "ipp://printroom.local/printers/front_desk_laserjet",
  "printer_name": "Front Desk LaserJet",
  "printer_location": "Community Room, Building 2",
  "printer_make_and_model": "HP LaserJet Pro M404dn",
  "printer_state": "idle",
  "printer_state_reasons": ["none"],
  "printer_is_accepting_jobs": true,
  "queued_job_count": 0,
  "color_supported": false,
  "document_format_supported": ["application/pdf", "image/jpeg", "image/png", "text/plain"],
  "media_supported": ["na_letter_8.5x11in", "na_legal_8.5x14in", "iso_a4_210x297mm"],
  "media_ready": ["na_letter_8.5x11in", "iso_a4_210x297mm"],
  "sides_supported": ["one-sided", "two-sided-long-edge"],
  "print_quality_supported": ["draft", "normal", "high"],
  "copies_supported": "1-999",
  "printer_resolution": "600dpi",
  "pages_per_minute": 40,
  "multiple_document_jobs_supported": true
}
```

### 7.5 upload_media response (Google Drive `files.create` shape, https://developers.google.com/workspace/drive/api/reference/rest/v3/files)
```json
{
  "file_id": "media_flood_story",
  "name": "Flood Story Recording (Ching).mp3",
  "mime_type": "audio/mpeg",
  "kind": "audio",
  "size_bytes": 2147483,
  "duration_seconds": 134.0,
  "md5_checksum": "d41d8cd98f00b204e9800998ecf8427e",
  "created_time": "2024-06-01T14:30:00Z",
  "content_uri": "https://printroom.local/media/media_flood_story"
}
```

### 7.6 print_document response (Print-Job response; job attributes per RFC 8011 §4.2.1.2, §5.3)
```json
{
  "status_code": "successful-ok",
  "job_id": 42,
  "job_uri": "ipp://printroom.local/jobs/42",
  "job_printer_uri": "ipp://printroom.local/printers/front_desk_laserjet",
  "job_name": "Lesson Plan — Large Print (PDF)",
  "job_originating_user_name": "ching",
  "job_state": "pending",
  "job_state_reasons": ["none"],
  "document_format": "application/pdf",
  "copies": 12,
  "sides": "one-sided",
  "media": "na_letter_8.5x11in",
  "print_quality": "normal",
  "orientation_requested": "portrait",
  "job_priority": 50,
  "job_k_octets": 428,
  "job_impressions": 3,
  "job_media_sheets": 36,
  "job_impressions_completed": 0,
  "job_media_sheets_completed": 0,
  "time_at_creation": 1717252200,
  "source_document_id": "1ChingLessonPlan2024AbC123"
}
```
(12 copies × 3 sheets = 36 media sheets; per RFC 8011 §5.3.17.3, `job-media-sheets` is copies × sheets.)

### 7.7 get_print_job response mid-processing (Get-Job-Attributes; cf. CUPS control-file dump from https://stackoverflow.com/questions/53688075)
```json
{
  "job_id": 42,
  "job_uri": "ipp://printroom.local/jobs/42",
  "job_name": "Lesson Plan — Large Print (PDF)",
  "job_state": "processing",
  "job_state_reasons": ["none"],
  "job_state_message": "Printing page 2 of 3, 18% complete.",
  "job_impressions_completed": 2,
  "job_media_sheets_completed": 2,
  "job_media_sheets": 36,
  "time_at_creation": 1717252200,
  "time_at_processing": 1717252210,
  "time_at_completed": null
}
```

### 7.8 list_print_jobs response (Get-Jobs; shape mirrors CUPS `get-jobs.test`, https://android.googlesource.com/platform/external/libcups/+/refs/heads/aml_hef_341811030/examples/get-jobs.test)
```json
{
  "jobs": [
    { "job_id": 42, "job_uri": "ipp://printroom.local/jobs/42", "job_name": "Lesson Plan — Large Print (PDF)", "job_state": "processing", "job_state_reasons": ["none"], "job_originating_user_name": "ching", "job_media_sheets": 36, "job_media_sheets_completed": 2 },
    { "job_id": 41, "job_uri": "ipp://printroom.local/jobs/41", "job_name": "Wi-Fi Router Diagram.png", "job_state": "pending-held", "job_state_reasons": ["job-hold-until-specified"], "job_originating_user_name": "ching", "job_media_sheets": 1, "job_media_sheets_completed": 0 }
  ]
}
```

### 7.9 export_document response
```json
{
  "export_id": "export_1ChingLessonPlan2024AbC123_pdf",
  "name": "Everyday Tech Without Fear — Lesson Plan.pdf",
  "mime_type": "application/pdf",
  "page_count": 3,
  "size_bytes": 153600
}
```
The PDF renders the embedded flood-story object as a labeled box with caption `"🎧 Demonstration: Flood Story Recording (Ching).mp3 (2:14)"` (audio cannot print).