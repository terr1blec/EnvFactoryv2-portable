1. **Direction**
ReceiptDrawer — the document-clerk's receipt and delivery-note file for the AccountsOffice July 2026 close: it registers scanned delivery evidence with its own receipt IDs, indexes it by vendor bill number and bill line with received quantities, and keeps mis-keyed, re-scanned and voided documents inspectable. It fills the one missing member in the close: the ecosystems have a supplier channel (VendorPortal), a book of record (LedgerBooks), a reconciliation workbook, a sign-off desk and a payment run, but no file of the physical delivery evidence the bookkeeper matches line 7 against.

2. **Overview**
Operator: the document clerk of an accounts office in Riverton, Oregon (America/Los_Angeles, PDT, UTC−7; all amounts USD). Two connected workflows: (a) intake — register a scanned delivery note/packing slip as a draft with file identity (name, content type, size, SHA-256), index it to a supplier's vendor bill number and bill line numbers with received quantities, then file it so the bookkeeper can retrieve per-line received quantity and receipt references; (b) correction — re-key a misfiled scan to the right bill number/period, correct a recounted quantity, append a missed line, replace an illegible scan, or void a duplicate with a reason, all leaving an append-only event trail.
Source grounding: the file/attachment layer follows **Intuit QuickBooks Online Accounting API v3 — Attachable entity and `/upload` endpoint** (Intuit Developer documentation; relied on from knowledge, no web access this run — field-level items marked uncertain). No verified public vendor specification exists for *line-level goods-receipt indexing keyed to a vendor bill line*; that layer is a simulator-local model with a business basis in standard three-way match (bill / receipt / delivery note) and goods-received-note practice, and is labelled as adaptation throughout.
Scope exclusions: the drawer records no money, no tax, no payable amount, no approval and no payment — amounts payable stay in LedgerBooks/ApprovalDesk/PayRun. It does not post to the ledger, does not decide whether a line is reconcilable, and holds no shared internal IDs: the vendor bill number (e.g. `NW-4471`) and the calendar-month period (e.g. `2026-07`) are the only cross-member keys, and the drawer's receipt references are copied downstream as text.

3. **Entities**

**Receipt** — one scanned delivery-evidence document, owned by the drawer, indexed to exactly one vendor bill number + period once filed. Fields:
- `receipt_reference` (drawer display ID, e.g. `RCPT-2026-0412`; text, stable, quoted downstream) and a local internal `id` (never shared).
- `status`: local lifecycle `draft` → `filed` → `voided`; `discarded` for an abandoned draft (see State & Rules).
- `vendor_name` (text, as printed; the drawer keeps no vendor master and no vendor ID), `supplier_account_number` (optional text as printed).
- `vendor_bill_number` (text business key, e.g. `NW-4471`; required before filing, optional on a draft), `period` (calendar month `YYYY-MM`, e.g. `2026-07`; the workbook's period columns are calendar months).
- `document_type` (closed local catalog: `DELIVERY_NOTE`, `PACKING_SLIP`, `RECEIPT`, `BILL_OF_LADING`), `supplier_document_number` (the supplier's own note number, e.g. `DN-88214`; text, not unique across suppliers).
- `received_date` (business date the goods arrived, America/Los_Angeles, date only), `filed_at`/`filed_by` (server clock at commit), `page_count`, `notes`.
- Concurrency token (`sync_token`/version integer) required on every mutating call, mirroring QuickBooks' `SyncToken` optimistic-concurrency behaviour and its stale-object refusal (Intuit error 5010) [source: QBO Attachable / SyncToken semantics, from knowledge].
- `void_reason_code`, `voided_at`, `voided_by`, `void_note`; `superseded_by_receipt_reference` (optional, when a replacement receipt supersedes this one).

**ReceiptLine** — one indexed line of the scanned document, joined downstream by `vendor_bill_number` + `bill_line_number`. Fields:
- `line_number` (drawer sequence within the receipt, integer ≥ 1), `bill_line_number` (integer ≥ 1 — the supplier bill line this evidence line matches; this is the join key the bookkeeper uses, e.g. line 7), `supplier_line_reference` (optional text as printed, e.g. `DN line 7`).
- `description` (text as read from the scan), `sku` (optional text).
- `received_quantity` (decimal ≥ 0, in `unit_of_measure`; 0 permitted only with condition `SHORT`), `unit_of_measure` (closed catalog: `EA`, `CS`, `BX`, `PK`, `KG`, `LB`, `M`), `stated_ordered_quantity` (optional decimal as printed on the note — used only for a local shortfall display, never asserted against the bill).
- `condition_code` (closed catalog: `GOOD`, `SHORT`, `DAMAGED`, `OVER`, `SUBSTITUTED`, `RETURNED`), `line_notes`.
- Line identity: `(receipt_reference, line_number)` unique; `bill_line_number` may not repeat within one receipt (a second partial delivery is a second receipt, not a duplicate line).

**ReceiptFile** — the immutable scan binary record attached to a receipt. Fields: `file_id`, `file_name`, `content_type` (`application/pdf`, `image/jpeg`, `image/png`, `image/tiff`), `size_bytes`, `checksum_sha256` (file content identity, used for duplicate detection and later verification), `uploaded_at`, `uploaded_by`, `status` (`current`, `superseded`, `withdrawn`), `supersedes_file_id`, plus a short-lived `download_uri`/`file_access_uri` returned on read. Modelled on QuickBooks Online `Attachable` (`FileName`, `ContentType`, `Size`, `TempDownloadUri`, `FileAccessUri`, `AttachableRef`, `MetaData.CreateTime/LastUpdatedTime`) — the upload is immutable; corrections are new records, not edits of the binary [source: QBO Attachable entity reference, from knowledge; exact `TempDownloadUri` lifetime and the 100 MB per-file ceiling are uncertain].

**ReceiptEvent** — append-only audit row: `event_id`, `receipt_reference`, `event_type` (`SCAN_REGISTERED`, `INDEXED_TO_BILL`, `FILED`, `INDEX_CORRECTED`, `LINE_CORRECTED`, `LINE_ADDED`, `LINE_VOIDED`, `FILE_REPLACED`, `RECEIPT_VOIDED`, `DRAFT_DISCARDED`), `occurred_at`, `actor`, `summary`, and before/after values for the changed field only.

**Bill-line coverage read view (derived, not stored)** — per `vendor_bill_number` + `period` + `bill_line_number`: current total `received_quantity` across filed (non-voided) receipts, the contributing `receipt_reference`s, condition summary, latest `received_date`. This is the drawer's downstream fact; it aggregates only, it does not decide reconcilability.

4. **Tools** (capabilities; local names/signatures/envelopes left to Draft)
- **Register scan (draft)** — inputs: file metadata (`file_name`, `content_type`, `size_bytes`, `checksum_sha256`, `page_count`), `document_type`, optional `supplier_document_number`, `received_date`, `received_by`, optional `vendor_name`/`vendor_bill_number`/`period`, optional extracted `lines[]`. Effect: creates a `draft` receipt with `receipt_reference` and one `current` file; a draft is not visible in bill-line coverage. Refusals: unsupported content type, non-positive size, `received_date` later than the drawer's current date, duplicate `checksum_sha256` already filed (see State & Rules).
- **Index receipt to bill** — inputs: `receipt_reference`, `vendor_bill_number`, `period`, `vendor_name`, optional `supplier_document_number`, `sync_token`. Effect: writes the cross-member key on a draft (or re-keys a filed receipt, which is the misfiled-scan correction path); emits `INDEXED_TO_BILL`/`INDEX_CORRECTED` with the previous values.
- **File receipt** — inputs: `receipt_reference`, `sync_token`. Effect: `draft` → `filed`, sets `filed_at` from the server clock; the receipt becomes retrievable and counts in coverage. Refusals: missing `vendor_bill_number` or `period`, no lines, duplicate line numbers, a second filed receipt for the same `vendor_bill_number` + `supplier_document_number` + `checksum_sha256`; stale `sync_token`.
- **Discard receipt draft** — inputs: `receipt_reference`, `reason`. Effect: `draft` → `discarded`; never retrievable by the bookkeeper; retained in the event trail.
- **Add receipt line** — inputs: `receipt_reference`, `bill_line_number`, `received_quantity`, `unit_of_measure`, `condition_code`, `description`, optional `sku`/`supplier_line_reference`/`stated_ordered_quantity`/`line_notes`, `sync_token`. Effect: appends a line missed during indexing (e.g. the twelfth line); emits `LINE_ADDED`.
- **Correct receipt line** — inputs: `receipt_reference`, `line_number`, the corrected subset of quantity/UoM/condition/description/`bill_line_number`, `correction_reason`, `sync_token`. Effect: updates the current line in place, keeps the previous values in `ReceiptEvent`; recomputes coverage. Refusals: `received_quantity` < 0, `received_quantity` = 0 without `SHORT`, condition outside the catalog, `bill_line_number` already used in that receipt.
- **Void receipt line** — inputs: `receipt_reference`, `line_number`, `reason_code`, `note`. Effect: line excluded from coverage but still readable with its void metadata.
- **Replace receipt file** — inputs: `receipt_reference`, new file metadata (`file_name`, `content_type`, `size_bytes`, `checksum_sha256`), `replacement_reason`, `sync_token`. Effect: prior file → `superseded`, new file → `current`; receipt reference and lines unchanged; emits `FILE_REPLACED`.
- **Void receipt** — inputs: `receipt_reference`, `reason_code`, `note`, `sync_token`. Effect: `filed` → `voided`; excluded from coverage, still readable; emits `RECEIPT_VOIDED`. Used for duplicate scans and for evidence superseded by a corrected delivery notice — not for a wrong quantity (that is a line correction).
- **Get receipt** — inputs: `receipt_reference`. Returns the receipt with lines, current and superseded files (metadata + `download_uri`), void metadata and `sync_token`.
- **List receipts** — filters: `vendor_bill_number`, `period`, `vendor_name`, `status`, `received_from`/`received_to`, `supplier_document_number`, pagination (`start_position`, `max_results`). Default excludes `discarded`.
- **List receipt lines for a bill** — inputs: `vendor_bill_number`, `period`, optional `bill_line_number`, `include_voided`. Returns per line: current received quantity, contributing receipt references and condition summary — the exact readback the bookkeeper copies into the July block (line 7 → 8 of 10 units).
- **Get receipt file** — inputs: `receipt_reference`, optional `file_id`. Returns file metadata plus a short-lived `download_uri` and an integrity check of `checksum_sha256` against the stored file.
- **List receipt events** — inputs: `receipt_reference` or `vendor_bill_number`, optional `event_type`, date window. Append-only history for the drawer.
- **Get reference data** — returns the closed catalogs (document types, units of measure, condition codes, void/correction reason codes) plus the drawer's timezone and current date.
Peripheral CRUD (bulk import, tag management, per-file re-download lists) is deliberately omitted.

5. **State & Rules**
- **Lifecycle.** `draft` (registered, not yet relied on) → `filed` (indexed and committed; counts in coverage; retrievable) → `voided` (excluded from coverage, readable with reason). `discarded` is terminal for abandoned drafts. Only `filed` receipts contribute to bill-line coverage. (Simulator choice; the source product only supplies the immutable-attachment/optimistic-concurrency pattern.)
- **Required inputs at filing.** `vendor_bill_number`, `period` (`YYYY-MM`), `vendor_name`, `received_date`, `document_type`, at least one line with `bill_line_number` ≥ 1 and a valid `unit_of_measure`/`condition_code`. Quantities are decimals in the line's UoM; the drawer stores no money fields at all.
- **Temporal rules.** `filed_at`/event times come from the drawer's server clock (fixed at 2026-07-20T14:00:00Z / 07:00 PDT on open); a `received_date` later than the drawer's current Pacific date is refused — no future tolerance and no clock-skew allowance. A `received_date` before the period end is normal for the July close; a receipt received in July may be filed in July even if the supplier's note is dated June.
- **Duplicate evidence.** A filed receipt whose (`vendor_bill_number`, `supplier_document_number`, `checksum_sha256`) triple already exists is refused; the clerk either voids the older duplicate or, if it is genuinely a second delivery, registers it under the new delivery-note number. A second delivery notice for the same bill (the CN-124 damaged-units case) is therefore a **second receipt** against `NW-4471`, contributing additional lines/quantities; it does not overwrite the first.
- **Correction vs. replacement vs. void.** Wrong quantity/UoM/condition/line mapping → line correction (audited, current values change). Wrong scan image → file replacement (lines unchanged). Wrong bill number/period (misfiled against the wrong supplier's bill) → re-key the index, which moves the whole receipt's contribution to the correct bill and records the before/after in `INDEX_CORRECTED`. Wrong document entirely or a duplicate scan → void with a reason code. Every mutating call requires the receipt's current `sync_token`; a stale token is refused and the operator must re-read (QBO stale-object pattern).
- **Evidence immutability.** Uploaded file identity (`checksum_sha256`, `size_bytes`) is never edited; a corrected or clearer scan is a new file that supersedes the old one, and the old file stays readable. `receipt_reference` never changes, so a reference already copied into the workbook remains resolvable even after correction or voiding — the downstream reader sees the void/current status.
- **What the drawer does not decide.** It never approves an amount, never computes an amount payable, never asserts a shortfall against the supplier bill (the ordered quantity on the bill belongs to VendorPortal/LedgerBooks; `stated_ordered_quantity` is only what the note prints), and never marks a line reconciled. Downstream joins are by vendor bill number + period + bill line number only.
- **Contract boundary.** The shared wire facts — vendor bill number, calendar-month period, USD, Net 30, PDT — are fixed inputs, referenced once here; the drawer emits none of them as a new contract, and its own IDs, statuses, versions and event vocabulary are local.

6. **Reference Data**
Needed so the clerk can index and later correct consistently; each is a closed local catalog returned by `get reference data`.

| Catalog | Representative entries | Used by |
|---|---|---|
| Document types | `DELIVERY_NOTE`, `PACKING_SLIP`, `RECEIPT`, `BILL_OF_LADING` | Register scan |
| Units of measure | `EA`, `CS` (case), `BX`, `PK`, `KG`, `LB`, `M` | Receipt lines, coverage totals |
| Condition codes | `GOOD`, `SHORT`, `DAMAGED`, `OVER`, `SUBSTITUTED`, `RETURNED` | Receipt lines (line 7 = `SHORT`, 8 of 10) |
| Void reason codes | `MISFILED`, `DUPLICATE_SCAN`, `SUPERSEDED`, `ILLEGIBLE`, `WRONG_BILL` | Void receipt / void line |
| Correction reason codes | `RECOUNT`, `MISREAD_SCAN`, `WRONG_LINE`, `WRONG_UNIT`, `DAMAGE_FOUND` | Correct line / re-key index |
| Accepted content types | `application/pdf`, `image/jpeg`, `image/png`, `image/tiff` | Register scan, replace file |

Prerequisite/opening data (representative, not a fixture database): one filed receipt `RCPT-2026-0412` for Northwind Supplies, `NW-4471`, period `2026-07`, delivery note `DN-88214`, `received_date` 2026-07-15, filed before the opening instant, twelve lines with line 7 `received_quantity` 8, `stated_ordered_quantity` 10, `EA`, `SHORT` — this is the upstream fact the bookkeeper reads in step 3. One `draft` scan awaiting indexing (a packing slip with no bill number yet) and one `voided` duplicate scan of `DN-88214` (`DUPLICATE_SCAN`) give the intake and correction paths a reachable starting point. `vendor_name` values are free text; there is no vendor catalog and no vendor ID, because the vendor bill number is the business key.

7. Response Examples
Verified source shape (QuickBooks Online Accounting API v3, `Attachable` created through `POST /v3/company/{realmId}/upload` with multipart parts `file_content_01` and `file_metadata_01`; retrieved via `SELECT * FROM Attachable` or `GET /v3/company/{realmId}/attachable/{id}`). Field presence is documented; `Lat`/`Long` are optional, `TempDownloadUri` is short-lived (lifetime uncertain) and `SyncToken` changes on each update:

```json
{
  "Attachable": {
    "Id": "5000000000000412871",
    "SyncToken": "0",
    "FileName": "delivery-note-DN-88214.pdf",
    "Note": "Delivery note for NW-4471",
    "ContentType": "application/pdf",
    "Size": 184320,
    "AttachableRef": [
      { "EntityRef": { "type": "Bill", "value": "412" }, "IncludeOnSend": false }
    ],
    "FileAccessUri": "/v3/company/123456789/upload/5000000000000412871",
    "TempDownloadUri": "https://quickbooks.api.intuit.com/v3/company/123456789/upload/5000000000000412871",
    "MetaData": { "CreateTime": "2026-07-16T16:40:12-07:00", "LastUpdatedTime": "2026-07-16T16:40:12-07:00" }
  },
  "time": "2026-07-20T07:00:00.000-07:00"
}
```
Refusals observed in that API and mirrored locally: a stale `SyncToken` returns the stale-object error (code 5010) rather than overwriting; deleting an attachment is a separate operation with an explicit body rather than an in-place edit.

**Limitation to record:** no public, verifiable vendor specification was found (or is available to me without web access this run) for the drawer's core record — a scan indexed to a *vendor bill line* with a received quantity, receipt reference and condition. Receipt/line/coverage/event JSON shapes, pagination (`start_position`/`max_results` style), local error envelopes and status catalogs are therefore left to Draft as simulator-local records built on the entities and rules above; they must not be presented as any vendor's endpoint. The supplied shared facts (vendor bill number `NW-4471`, period `2026-07`, USD, PDT, initial time 2026-07-20T14:00:00+00:00) are referenced, not redefined.