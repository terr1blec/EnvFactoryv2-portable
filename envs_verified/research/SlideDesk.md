## 1. Direction

**SlideDesk** — the briefing-deck owner at Tilden Survey for study case CVT-2026-07: an analyst builds the six-slide deck in the client-requested order, binds slide 4's headline figure and zone table to a named cell range of one exact workbook version, edits slide text and tables in place, and saves numbered deck versions that StudyDesk cites. No gap discovery was performed: the ecosystem member, its responsibility and its handoff to StudyDesk are fixed by the supplied brief.

## 2. Overview

SlideDesk is worked by one signed-in analyst at Tilden Survey, Corvallis, Oregon, on Monday 20 July 2026 (09:00 America/Los_Angeles = 16:00Z). Two connected workflows: (a) **build** — mirror the engagement manager's brief-v2 deck requirement (six slides in a fixed order, slide 4 carrying a headline figure and a zone table) and the workbook version SheetDesk hands over, author the deck, bind slide 4 to a named range of that workbook version, verify the binding, and freeze **deck version 1**; (b) **revise** — when a corrected/withdrawn response produces response-set version 3 → new result sets → workbook version 2, the analyst saves **deck version 2** whose only changes are the affected figures, leaving version 1 readable and superseded. StudyDesk then names deck version 1 or 2 in a deliverable version.

Verified source basis for the wire semantics: **Google Slides API v1** (`presentations.get`, `presentations.batchUpdate`, request types `CreateSlideRequest`, `CreateTableRequest`, `InsertTextRequest`, `UpdateTextStyleRequest`, `DeleteObjectRequest`, `UpdateSlidesPositionRequest`, `ReplaceAllTextRequest`, `RefreshSheetsChartRequest`; resources `Presentation`, `Page`, `PageElement`, `Shape`, `Table`, `TableCell`, `WriteControl`), with **Google Sheets API v4** (`spreadsheets.values.batchGet`, `namedRanges`) for the named-range read that grounds the slide-4 binding, and **Google Drive API v3** `revisions` as the closest real analog of "earlier deck versions stay readable".

Scope and exclusions, stated once: SlideDesk owns deck content, slide order, in-place editing, bindings and numbered deck versions. It does **not** own responses, response sets, the reference table, result sets, the workbook, the deliverable, delivery or client acceptance. It computes no figures of its own: every number it shows is read from a cited result set or from a named range of a cited workbook version. No currency amounts appear anywhere (brief: counts, percentages, 1–5 rating means only).

**Documented vs. adapted, stated once and not repeated below.** Documented source behavior: slide/page/table/text object model, 0-based `insertionIndex` and `TableCellLocation`, `objectId` uniqueness, `writeControl.requiredRevisionId` concurrency, `batchUpdate` positional `replies`, EMU geometry, predefined layouts and placeholder types, Sheets A1-range reads. Simulation adaptations (not vendor capabilities): *numbered immutable deck versions* (Google Slides presentations are mutable and only carry a monotonically changing `revisionId`; Drive keeps file revisions, not a numbered publish chain); *binding a table or a headline figure to a named spreadsheet range* (Slides supports only **linked Sheets charts** with `linkingMode: LINKED` and `refreshSheetsChart`, not range-bound tables); *per-slide "content keys" and an editable-handover compliance check*. This run had no search or extract tools; facts below come from my knowledge of the named public documentation, and anything I could not confirm is flagged.

## 3. Entities

- **DeckSpec (mirror of the brief's deck requirement).** Purpose: the only authority for slide order and required content. Fields: `case_reference` (CVT-2026-07), `brief_version` (2, issued 2026-07-02), `slide_count` (6), ordered `required_slides[]` each with `position` (1–6), `content_key`, `title_hint`, and `required_elements` (`HEADLINE_FIGURE`, `TABLE`, `TEXT`), `editable_required` (true), and the `bound_workbook_named_range` names slide 4 must cite. Relationships: mirrors StudyDesk's brief; every draft and version cites one brief version. The brief fixes *that* there are six slides in a fixed order and *that* slide 4 holds the headline figure and zone table; the specific per-position content keys are the brief's content, so Draft must take them from the mirrored spec rather than inventing a different set locally.
- **WorkbookVersionMirror (from SheetDesk).** Purpose: the exact figures slide 4 is bound to. Fields: `workbook_version_reference`, `version_number`, `sheet_names_in_order` (`Zone Summary`, `Q3 Frequency`, `Q5 Ratings`), `named_ranges[]` (`name`, `sheet_name`, `a1_range`), the **values read from those named ranges** at record time (`majorDimension: ROWS`, cell strings as rendered), `file_checksum`, `declares_currency_amounts` (false). Relationship: one deck version binds to exactly one workbook version; a newer workbook version does not retroactively change an old deck version — it makes it stale.
- **ResultSetCitation (from TabDesk).** Purpose: traceability of each figure to a checksummed result-set version and exact group label. Fields: `tabulation_reference`, `version_number`, `question_code` (Q1–Q8) where applicable, `group_labels` (`Z1`/`Z2`/`Z3` or an answer-option code), `base_count`, `checksum_value`. Used for the deck's per-slide citations and for StudyDesk's `result_set_citations`.
- **DeckDraft.** Purpose: the mutable working deck for the next version number. Fields: `case_reference`, `draft_version_number`, `brief_version`, `bound_workbook_version_reference`, ordered `slides[]`, `last_edited_at`, `last_edited_at_local`. Only one open draft per case.
- **Slide (within a draft or a frozen version).** Fields: `position` (1-based, 1–6), `layout` (predefined layout code), `title_text`, `body_blocks[]` (`kind`: `TEXT`/`BULLET`, `text`), `table` (`rows`, `columns`, header row labels, `cells[][]` with row/column indices 0-based), `editable` (true only when title/body/table are native text and table elements, not flattened images), `bindings[]` (`element`: `HEADLINE_FIGURE`|`TABLE`, `workbook_version_reference`, `named_range_name`, `named_range_a1`, `result_set_citation`), and `source_note`. Relationships: belongs to exactly one draft or version; positions are unique and contiguous 1..6 in a saved version.
- **DeckVersion.** Purpose: the immutable, numbered object StudyDesk cites. Consequential fields, matching the supplied shared contract once: `deck_version_reference`, `version_number`, `case_reference`, `slide_count`, `slides[]` (per position: `title`, `content_keys`, `editable`, `bindings`), `bound_workbook_version_reference`, `result_set_citations[]`, `declares_currency_amounts` (false), `supersedes_deck_version_reference`, `saved_at`, `saved_at_local` (America/Los_Angeles), `status` (`CURRENT`/`SUPERSEDED`/`WITHDRAWN`), `withdrawal_reason_code`. Immutable after save: no field of a saved version is ever edited; a correction is a new version.
- **DeckVersionEvent.** Append-only audit of each act (draft created, slide added/moved/deleted, text or cell changed, binding set, verification failed/passed, version saved, version superseded, version withdrawn), with the actor's local instant and the cited workbook/result-set versions.
- **BindingCheck.** The verification result for one draft: per-slide findings with codes (e.g. figure ≠ bound cell, table row missing a zone code, base count absent, currency formatting present, slide count/order mismatch against the brief, non-editable element). Recorded inside the saved version so StudyDesk's handover check has evidence; SlideDesk does not perform StudyDesk's check.

## 4. Tools

Capabilities, with the documented source operation each rests on. Local names, signatures, defaults and envelopes are Draft's.

**Discovery / mirroring (prerequisites before authoring)**
- Read the deck requirement it must satisfy: the mirrored brief-v2 slide count, fixed per-position content keys, required elements and the named range slide 4 must bind — the local analog of reading `Presentation.layouts`/`slideProperties.layoutObjectId` to know which layout governs a position; there is no vendor equivalent for a client spec, so this is a local mirror write (`record_deck_spec`) plus a read (`get_deck_spec`).
- Record the handed-over workbook version and its named-range values (`record_workbook_version`, grounded in Sheets `spreadsheets.values.batchGet` over `namedRanges`); refuse a workbook version that declares currency amounts or whose sheet order is not the requested `Zone Summary`, `Q3 Frequency`, `Q5 Ratings`.
- Record the result-set citations used on slides (`record_result_set_citation`); refuse a citation whose `tabulation_reference`/`version_number` is not a current, citeable TabDesk version (a superseded or voided result set may not be newly cited).
- `get_reference_data`: the closed catalogs (predefined layout codes, placeholder types, content keys, position range 1–6, binding element kinds, finding codes, EMU units) so no code is invented.

**Authoring (all in-place edits on the open draft, `presentations.batchUpdate` semantics)**
- `create_deck_draft`: opens the next version number and pre-creates the six slides in the brief's order (the analog of six `CreateSlideRequest`s with `insertionIndex` 0..5 and `slideLayoutReference.predefinedLayout`). Refuses when a draft is already open or the brief spec has not been mirrored.
- `add_slide_at_position` / `move_slide` / `delete_slide`: maintain exactly six slides in fixed order (`CreateSlideRequest.insertionIndex`, `UpdateSlidesPositionRequest` with `slideObjectIds` + `insertionIndex`, `DeleteObjectRequest`). Deleting or moving away from the brief's order is refused at verification, not silently accepted; a deck with fewer than six positions cannot be saved.
- `set_slide_title`, `set_slide_body`: write/replace title and body text on a positioned slide (`InsertTextRequest`, `DeleteTextRequest`/`UpdateTextStyleRequest`). Text is native text so the client can edit it in place — this is the "editable" requirement; a slide whose title or body is an image element is not editable.
- `set_slide_table` / `update_table_cell`: create or rewrite the zone table (`CreateTableRequest` with `rows`/`columns`, then `InsertTextRequest` at `cellLocation {rowIndex, columnIndex}` 0-based). Tables are native table elements, never images, and must carry one row per zone code plus a header.
- `bind_slide_element_to_named_range`: binds slide 4's `HEADLINE_FIGURE` and `TABLE` to a named range of the cited workbook version, storing the workbook version reference, range name, A1 range and the values read. Adaptation note: Google Slides has no range-bound table; the nearest real mechanism is a LINKED Sheets chart refreshed with `RefreshSheetsChartRequest`, so the binding is a SlideDesk concept whose *evidence* (named range + values at a workbook version) is real.
- `discard_deck_draft`: discards the open draft without minting a version (equivalent to deleting the scratch presentation); the version number is not consumed.

**Verification and freezing**
- `verify_deck_bindings`: dry run before saving — recompute every bound figure against the named-range values of the bound workbook version, confirm slide count and order equal the brief spec, confirm every slide's title/body/table is editable, confirm base counts travel with means, confirm no currency. Returns coded findings so the analyst fixes the draft instead of saving a bad version (mirrors the fact that `batchUpdate` validates each request and rejects the whole batch with a coded error).
- `save_deck_version`: freezes the draft into the next numbered immutable version, records the binding check result and citations, sets `supersedes_deck_version_reference` when it replaces an earlier version, and returns the `deck_version_reference`, `version_number`, `slide_count` and per-position declaration StudyDesk mirrors. Refuses if the binding check has blocking findings, if the bound workbook version is not the one whose values were read, or if a slide is non-editable.
- `get_deck_version`, `list_deck_versions`: read one exact version (including superseded/withdrawn) and the version history with status, so a peer can confirm that slide 4's numbers equal the workbook cells they name and that earlier versions remain readable.
- `withdraw_deck_version`: withdraws a saved version that was never cited by an assembled deliverable (wrong workbook version, wrong order) with a coded reason, keeping it readable; once a deliverable cites it, the only path is a new superseding version plus StudyDesk superseding the deliverable.

Omitted deliberately: slide-image uploads, video/Sheets-chart elements, notes pages, masters/layout authoring, text styling beyond what editability requires, and any export/PDF step (the deliverable owner assembles; SlideDesk only declares its version).

## 5. State & Rules

1. **Fixed order and count.** A saved deck version has exactly six slides at positions 1–6 in the order the mirrored brief-v2 spec declares; slide 4 is the position that carries the headline figure and the zone table. `position` is 1-based in SlideDesk records while the underlying edit indices are 0-based (`insertionIndex`, `TableCellLocation`) — the mapping must be explicit and consistent. Source-grounded: order is expressed by index in the Slides API; the specific six-position requirement is the client's, fixed by the brief.
2. **Binding authority.** Slide 4's headline figure and zone table take their values from exactly one named cell range of exactly one workbook version, read at record time. The deck never recomputes a figure, never re-rounds: a mean shown as `3.4` is the workbook/result-set rendering (the brief's revision outcome states Z2's mean moves 3.1 → 3.4 and Z3's base 120 → 118, one-decimal means). If the workbook version cited by a draft is superseded before the deck version is saved, saving is refused until the analyst re-reads and re-binds — the deck cannot be frozen against a stale workbook.
3. **Staleness, not retroactive change.** A saved deck version is immutable: when workbook version 2 arrives, deck version 1 keeps its original figures and is marked superseded by deck version 2. Deck version 2 must change only the cells/slides affected by the corrected response (slide 4's headline and the Z2 row / Z3 base row), leaving other positions byte-identical in content. StudyDesk then supersedes deliverable version 1 with version 2 naming the new deck version.
4. **Editability is a hard gate.** Every title, body and table must be a native text/table element so the client can edit it after handover; a flattened image, a linked-chart image (`linkingMode: NOT_LINKED_IMAGE`) or an empty placeholder fails the check with a coded finding. Editable-handover elements reported to StudyDesk are per position: title present, table present and editable, and the named binding.
5. **Object identity and concurrency.** Slide, table and cell identities are unique within a deck; re-using an existing object id is refused (documented `INVALID_ARGUMENT` on duplicate object id). A save carries the deck revision it was built on; if the deck changed underneath (revision mismatch), the save is refused rather than applied — the documented `writeControl.requiredRevisionId` behavior (the API documents a 400-level failure with `FAILED_PRECONDITION` for a mismatched required revision; the exact status string should be re-verified against the current WriteControl docs).
6. **No currency.** Counts, percentages and 1–5 rating means only; any currency-formatted value or symbol in a draft is a blocking finding and the version is not saved. `declares_currency_amounts` is always false on a saved version.
7. **Bases travel with figures.** Any mean or percentage shown on a slide must name the base count of respondents who answered that question (from the cited result set); a slide figure without a base is a blocking finding, so `3.4` over 118 is never presented as if over 120. Zone grouping uses only Z1/Z2/Z3; a site absent from the pinned reference version is TabDesk's unmatched report, and the deck may not re-map it to another zone.
8. **Correction and terminal paths.** Wrong draft content → edit the draft. Wrong saved version never cited by a deliverable → withdraw it (coded reason) and save a replacement. Wrong saved version already cited → save a superseding version and let StudyDesk supersede the deliverable. Never edit a saved version's fields; never delete a version. A deck version that is withdrawn or superseded stays readable.
9. **Temporal scope.** All deck instants are recorded in America/Los_Angeles and must be at or after 2026-07-20 09:00 local; deck version 1 is built before the Wednesday 2026-07-22 deliverable due date. SlideDesk records no delivery and no acceptance.
10. **Simulator choices vs. sourced rules.** Rules 1 (six fixed positions), 2 (named-range binding), 3 (numbered supersession), 4 (editability gate), 6–8 are local policies implementing the supplied brief and shared contract; the object model, index bases, revision control and error semantics in rules 5 are documented Slides API behavior.

## 6. Reference Data

Needed lookups, at most ten entries each:

- **Predefined slide layouts** (Slides API `PredefinedLayout`, used when pre-creating the six positions): `TITLE`, `SECTION_HEADER`, `TITLE_AND_BODY`, `TITLE_ONLY`, `BLANK`, `ONE_COLUMN_TEXT`, `MAIN_POINT`, `BIG_NUMBER`, `SECTION_TITLE_AND_DESCRIPTION`, `CAPTION_ONLY`. The first five suffice for a briefing deck.
- **Placeholder types** (`PlaceholderType`, used to identify the title element on each slide): `CENTERED_TITLE`, `TITLE`, `SUBTITLE`, `BODY`, `OBJECT`, `TABLE`, `SLIDE_NUMBER`, `DATE`, `FOOTER`, `PICTURE`. A shape with no `placeholder` is a plain text box.
- **Content keys** (local, from the mirrored brief spec): the six per-position keys, e.g. `TITLE`, `SCOPE`, `METHOD`, `ZONE_RESULTS`, `QUESTION_RESULTS`, `NEXT_STEPS` — the *set* is the brief's, and Draft must take it from the spec mirror rather than closing it in research. Slide 4's key is the zone-results key carrying `HEADLINE_FIGURE` + `TABLE`.
- **Binding element kinds**: `HEADLINE_FIGURE`, `TABLE` (only these two are bindable).
- **Unit constants** (Slides API geometry): 914400 EMU per inch, 12700 EMU per point; default 16:9 page size 12192000 × 6858000 EMU (a common default; the exact default depends on how the presentation was created, so SlideDesk should read `pageSize` rather than assume).
- **Named ranges required from the workbook**: `Zone Summary` named range covering the zone table (headers + Z1/Z2/Z3 rows with usable counts, mean Q5 and base), and a single-cell named range for the slide-4 headline figure. Names are SheetDesk's to publish; SlideDesk stores whatever names the workbook version declares and refuses a binding to a range that does not exist in that version.
- **Workflow prerequisites (not a closed catalog):** deck spec mirror for brief version 2; workbook version 1 (later 2) with the three sheets in order; result-set versions from TabDesk with checksums; zone codes Z1 North / Z2 Central / Z3 South; question codes Q1–Q8; rating scale 1–5. These arrive through the normal mirroring tools above; seed values are examples, not an eligibility catalog.

No currency codes, tax rates or calendar tables are needed.

## 7. Response Examples

Shapes below are the documented Google Slides API v1 / Sheets API v4 shapes, trimmed to consequential fields. Numeric fixture values are **illustrative of the shape only** — they are not opening records; the actual figures come from the cited workbook version at build time.

**`presentations.get` (documented).** Omitted optional fields: `size`, `transform`, `masters`, `layouts`, `notesPage`, `notesProperties`. `placeholder` is absent on plain shapes; `text` is absent on images and lines; `revisionId` is the write-control anchor.

```json
{
  "presentationId": "deck-cvt-2026-07-v1",
  "title": "Summer 2026 Rider Survey — Briefing",
  "locale": "en",
  "revisionId": "7",
  "pageSize": {
    "width":  {"magnitude": 12192000, "unit": "EMU"},
    "height": {"magnitude": 6858000,  "unit": "EMU"}
  },
  "slides": [
    {
      "objectId": "slide_01",
      "pageType": "SLIDE",
      "slideProperties": {"layoutObjectId": "layout_centered_title", "masterObjectId": "master_1", "isSkipped": false},
      "pageElements": [
        {
          "objectId": "title_01",
          "shape": {
            "shapeType": "TEXT_BOX",
            "placeholder": {"type": "CENTERED_TITLE", "index": 0},
            "text": {"textElements": [{"textRun": {"content": "Summer 2026 Rider Survey"}}]}
          }
        }
      ]
    }
  ]
}
```

**`presentations.batchUpdate` request (documented request types).** One batch creating slide 4 at index 3 (0-based = position 4), a 4×4 zone table, and a header cell; `writeControl.requiredRevisionId` pins the base revision.

```json
{
  "presentationId": "deck-cvt-2026-07-v1",
  "writeControl": {"requiredRevisionId": "7"},
  "requests": [
    {"createSlide": {"objectId": "slide_04", "insertionIndex": 3,
                     "slideLayoutReference": {"predefinedLayout": "TITLE_ONLY"}}},
    {"createTable": {"objectId": "zone_tbl",
                     "elementProperties": {"pageObjectId": "slide_04"},
                     "rows": 4, "columns": 4}},
    {"insertText": {"objectId": "zone_tbl",
                    "cellLocation": {"rowIndex": 0, "columnIndex": 0},
                    "text": "Zone"}}
  ]
}
```

**Response (documented).** `replies` are positional — one entry per request; requests with no documented reply yield `{}`. `writeControl` echoes the resulting revision.

```json
{
  "presentationId": "deck-cvt-2026-07-v1",
  "writeControl": {"requiredRevisionId": "8"},
  "replies": [
    {"createSlide": {"objectId": "slide_04"}},
    {"createTable": {"objectId": "zone_tbl"}},
    {}
  ]
}
```

**Error (documented envelope; message text illustrative).** Standard Google API error body; a duplicate `objectId` is `400 INVALID_ARGUMENT`, an unknown presentation is `404 NOT_FOUND`, and a `requiredRevisionId` mismatch is refused rather than applied.

```json
{
  "error": {
    "code": 400,
    "message": "Invalid requests[0].createSlide: The object ID 'slide_04' already exists.",
    "status": "INVALID_ARGUMENT",
    "details": [{"@type": "type.googleapis.com/google.rpc.BadRequest"}]
  }
}
```

**Sheets `spreadsheets.values.batchGet` over named ranges (documented).** This is the read that grounds slide 4's binding evidence; `majorDimension: ROWS`, values as rendered strings. Fixture numbers shown are shape-illustrative and consistent with the shared facts (412 usable; Z2 mean 3.1 at version 1; Z3 base 120 before the withdrawal): they must be replaced by the real workbook version's values.

```json
{
  "spreadsheetId": "wb-cvt-2026-07-v1",
  "valueRanges": [
    {
      "range": "'Zone Summary'!A1:D4",
      "majorDimension": "ROWS",
      "values": [
        ["Zone", "Usable responses", "Mean Q5 rating", "Base (answered Q5)"],
        ["Z1", "140", "4.1", "132"],
        ["Z2", "152", "3.1", "147"],
        ["Z3", "120", "3.6", "118"]
      ]
    }
  ]
}
```

**Local record/list JSON is unverified and left to Draft.** No vendor endpoint publishes a numbered deck version, a per-slide "content key", an editable-handover finding list or a named-range table binding, so the deck-version, draft, binding-check and version-list envelopes are simulator-local. Their established business fields are fixed above (DeckVersion fields in Entities; the StudyDesk-facing handoff fields in the supplied shared contract, referenced once and not restated here).

**Unresolved / for Draft:** the exact six content keys and the brief's per-slide titles (belong to StudyDesk's brief v2 and must be mirrored, not invented); the exact named-range names SheetDesk publishes; the precise HTTP status string documented for a `requiredRevisionId` mismatch; and whether the deck should also mirror the unmatched-site note from TabDesk. This run had no search access, so no source could be re-verified live.