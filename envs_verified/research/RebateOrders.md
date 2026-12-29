## 1. Direction

**RebateOrders** — the read-only purchase-order book that is the single authority for *what Halbrook ordered from each supplier, at what price, and whether the order is open or cancelled* in the Q2 2026 rebate window. It fills the gap between a raw ERP purchasing document and rebate reconciliation: other desks (receiving, sheet, disputes) know nothing about ordered quantity, contract unit price or PO cancellation, so without this member a reconciliation cannot tell a cancelled line from a pending one, a returned unit from a short shipment, or vendor `NEG` from the identically named `NEG-F` supplier.

## 2. Overview

Operator: a procurement analyst on Halbrook Components' buying desk in Cedar Rapids, Iowa, working the `NRB-2026-Q2` vendor rebate program for Negley Industrial Supply (`NEG`, USD) at the pinned opening clock `2026-07-20T14:00:00Z` (Mon 2026‑07‑20 09:00 CDT, America/Chicago).

Two connected workflows: (a) **line discovery for the reconciliation** — enumerate the exact `NEG` purchase-order lines in the Q2 window and hand `po_line`, `po_number`, `vendor_code`, `sku`, `unit_price_usd`, `ordered_qty`, `po_status` to RebateGrid; (b) **status and price attestation** — establish which lines are cancelled (`POL-4502-01/-02`) or open-but-unreceived (`POL-4488-03`, `POL-4515-01`) and what each line's contract price is, so the grid's zero rows and net-rebate rows can be typed and then verified by range readback.

Source anchor (**documented**): SAP S/4HANA Cloud purchasing API `API_PURCHASEORDER_PROCESS_SRV` (OData V2; entity types `A_PurchaseOrder`, `A_PurchaseOrderItem`, `A_PurchaseOrderScheduleLine`), as published in SAP Business Accelerator Hub / SAP API Business Hub documentation, plus the OData V2 specification for `$filter`/`$top`/`$skip` and `__next` server paging, and the standard SAP Gateway error envelope. This run had no web access, so field names are given from that documentation as known, and anything not certain is marked **unverified**. The vendor entities, PO numbers, quantities and prices are Halbrook fixtures, not SAP data.

Scope: seven PO headers / twelve lines, read-only, one vendor dimension and one status dimension. Excluded: creating or changing POs, goods receipts (RebateReceipts owns them), invoices and invoice matching, pricing conditions, approvals/PO release strategy, and every write into another member.

## 3. Entities

**Purchase order header** (`A_PurchaseOrder`)
- `po_number` (SAP `PurchaseOrder`, character, 10) — natural key; fixture values `POL-4471`, `POL-4488`, `POL-4502`, `POL-4515`, `POL-NF-4471`, `POL-NF-4488`, `POL-HX-2201`.
- `vendor_code` (SAP `Supplier`) — exact-match vendor account; fixture `NEG`, `NEG-F`, `HLX`. This is the **only** legitimate scope discriminator.
- `vendor_name` (SAP `SupplierName`) — `Negley Industrial Supply` (fixed by brief); `Negley Fasteners LLC` and `Halvex Fluid Products` are *proposed fixtures* for `NEG-F` / `HLX`.
- `order_date` (SAP `PurchaseOrderDate`, date, no time component) — used for the program-window filter.
- `po_status` — `open` | `cancelled`. **Adaptation:** SAP expresses cancellation as a header processing/deletion state and an item-level deletion indicator `PurchasingDocumentDeletionCode` (`L` = deletion indicator; **code list unverified offline**). The simulator collapses this to one PO-level status that every one of its lines inherits, because the supplied handoff payload is a flat line with `po_status` ∈ {`open`,`cancelled`}. Cancellation timestamp `cancelled_on` is local metadata and must not be emitted on the handoff payload.
- `document_currency` = `USD` (SAP `DocumentCurrency`); `purchasing_organization` / `purchasing_group` / `company_code` are optional local SAP-shaped attributes (`1000` / `001`), not workflow-relevant.

**Purchase order line** (`A_PurchaseOrderItem`)
- `po_line` — public join key `POL-4471-01` = `po_number` + `-` + two-digit item. Source-side the key is the composite (`PurchaseOrder`, `PurchaseOrderItem`); SAP item numbers are five-digit (`00010`), so the two-digit form is an **adaptation** documented once here.
- `po_number`, `po_item` (`01`,`02`,`03`,`05`), `vendor_code`, `po_status`, `order_date` (inherited from header so the line payload is self-contained).
- `sku` (SAP `Material`) — `NEG-BRG-220`, `NEG-SLT-118`, `NEG-VLV-330`, `NF-WSH-010`, `NF-BLT-044`, `HX-GSK-077`.
- `ordered_qty` (SAP `OrderQuantity`, Edm.Decimal) — whole units, integer in the simulator; fixture 600/220/1200/700/150/300/400/250 and decoys 5000/8800/1000/800.
- `unit_price_usd` (from SAP `NetPriceAmount` + `NetPriceQuantity`) — number, two decimals. **Documented hazard:** `NetPriceAmount` is priced *per price unit* `NetPriceQuantity`; unit price = amount ÷ price unit. Fixture sets every line's price unit to `1`, so `48.00`, `12.50`, `84.00`, `3.20`, `0.85`, `5.40` are already per-unit values and no conversion is applied.
- `unit_of_measure` (SAP `PurchaseOrderQuantityUnit`) = `EA` on every line (SAP does not convert quantities implicitly; the desk counts whole units).
- `plant` (SAP `Plant`) = `CR01` (local), `is_completely_delivered` (SAP `IsCompletelyDelivered`, boolean) — optional context, not a rebate input.
- Line identity is **not** the SKU: `NEG-BRG-220` appears on two open lines, `NEG-SLT-118` on two open plus one cancelled line, `NEG-VLV-330` on one open-unreceived and one cancelled line.

**Receipt facts appear nowhere in this member.** Ordered ≠ accepted; `POL-4471-02` is ordered 220 and only ever accepted 200, and `POL-4488-03` / `POL-4515-01` have no receiving record at all. Orders must not expose an accepted quantity, a receipt ID, or a `pending_receipt` status.

## 4. Tools

Read-only member: no write tool, no cross-member write, no accrual calculation. Three focused operations (Draft may rename; the source analogue and information content are the contract):

1. **Enumerate a vendor's program lines** — source analogue `GET A_PurchaseOrderItem` with `$filter=Supplier eq 'NEG' …&$expand=to_PurchaseOrderItem` (*nav property name unverified*). Inputs: `vendor_code` (exact match, required), `order_date_from` / `order_date_to` (inclusive dates, default = program window `2026-04-01`..`2026-06-30`), optional `po_status` filter, `limit`/`offset` (default page small, e.g. 50; OData V2 `__next` skiptoken equivalent). Effect: returns the flat line records that carry the full RebateOrders→RebateGrid payload plus `total_count`. Refusal: unknown `vendor_code` → empty page, not an error; malformed date range (`from > to`) → HTTP-style 400 with the standard error envelope. **Must not** treat `NEG` as a prefix: `NEG-F` lines are a separate vendor.
2. **Read one PO line by its public key** — `po_line` required. Returns the same line record plus schedule lines (`ScheduleLineDeliveryDate`, `ScheduledQuantity`) if modelled. Unknown key → 404-style not-found; never fuzzy-match `POL-4471-01` to `POL-4471-02` or `POL-NF-4471-01`.
3. **Read one PO header with all its lines** — `po_number` required. Returns header (`vendor_code`, `vendor_name`, `order_date`, `po_status`, `document_currency`, `cancelled_on`) and the ordered list of its lines, so the analyst can prove a cancelled PO carries *all* its lines and a pending PO is genuinely open with no cancellation. Unknown `po_number` → 404-style; `POL-4471` and `POL-NF-4471` are distinct.

Not provided: PO create/change/release, goods-receipt or invoice lookups, cross-vendor search, or any tool that "confirms rebate eligibility" — eligibility arithmetic belongs to RebateGrid/Disputes.

## 5. State & Rules

- **Read-only lifecycle.** PO `open` → `cancelled` is a source-side purchasing event; in the simulator all seven headers are static at the opening clock (history: `POL-4502` cancelled `2026-05-04`, before `2026-07-20T14:00:00Z`). No tool changes it, so no replacement/version path exists inside this member.
- **Cancelled lines stay in the book with their ordered quantities.** `POL-4502-01` (400 @ 84.00) and `POL-4502-02` (250 @ 12.50) must still be returned by enumeration with `po_status = "cancelled"`. This mirrors SAP deletion-indicator semantics (the item is flagged, not blanked) and is what lets the analyst *type* the zeroes on sheet rows 8–9 instead of the member silently dropping them. Dropping them is a failure mode; the row would then stay at its seeded `Cancelled` status with no PO evidence behind it.
- **Program-window rule.** A line is in the Q2 2026 window iff its header `order_date` lies in `2026-04-01`..`2026-06-30` (inclusive, date-only, America/Chicago business dates). All twelve pinned lines satisfy this; the filter exists so the analyst cannot silently import a prior-quarter PO. `POL-4515` is ordered `2026-06-22`, i.e. legitimately inside the window and legitimately open with no receipt.
- **Vendor identity rule.** Scope is `vendor_code = "NEG"` by exact equality. `NEG-F` (rows 10–11 of the sheet) and `HLX` (rows 12–13) are different suppliers with their own POs; they share numeric fragments with NEG documents (`POL-NF-4471`, `POL-HX-2201`) and NEG-F even shares invoice `INV-88120`, so neither name prefix, numeric fragment, nor invoice number may be used as a join. Only `po_line` / `po_number` and `vendor_code` join.
- **Price rule.** `unit_price_usd` is per single unit, USD, two decimals, and is the figure sheet column F carries; it feeds `net_rebate = round_half_up(eligible_units × unit_price_usd × rate)`. This member performs no rounding, no tiering and no multiplication — it publishes the multiplicand only. Percent rates (`2.0/3.5/5.0`) and the tier table belong to RebateGrid.
- **Ordered ≠ eligible.** `ordered_qty` is what was bought; eligible units are `accepted − returned`, duplicate postings counted once, disputed units excluded until attested. Copying `ordered_qty` into sheet column L (e.g. 220 for `POL-4471-02`, where Receipts shows 200 accepted and one duplicated posting) is the classic cross-member error; Orders deliberately cannot observe accepted quantity, so it cannot rescue that mistake.
- **Authorizing evidence.** The only decisions this member authorizes are (a) which lines exist for `NEG` in the window, (b) their contract price, (c) the open/cancelled split that justifies a zero. It authorizes nothing about receipt, return, duplication or dispute; absence of receiving data here is not evidence of absence of a receipt.
- **Temporal evidence.** Every read is evaluated at the caller-supplied clock; with a static book, later timestamps change nothing. Downstream, a grid row written before the analyst re-read the PO keeps whatever was typed — recovery is a fresh enumeration plus a restricted `A1:N13` readback, not an Orders-side change.
- **Correction coverage.** Mistaken identity (`NEG-F` line taken for `NEG`, `POL-NF-4471` for `POL-4471`, SKU used as key, `POL-4488-03` confused with `POL-4502-01` because both are `NEG-VLV-330`) is corrected by re-querying with exact keys; a wrongly-typed sheet cell is corrected on the sheet. A wrong `po_line` lookup yields not-found rather than a neighbouring line, so the member cannot silently confirm a bad reference. There is no draft state in this member.

## 6. Reference Data

**Supplier master** (static lookup; needed only to resolve names and to prove that three vendors exist — eligibility is *not* derived from this table):

| vendor_code | vendor_name | role in program |
|---|---|---|
| NEG | Negley Industrial Supply | in scope, the only rebate vendor for `NRB-2026-Q2` |
| NEG-F | Negley Fasteners LLC *(proposed)* | out of scope; shares coordinator name and invoice `INV-88120` |
| HLX | Halvex Fluid Products *(proposed)* | out of scope; carries the decoy dispute `DSP-2026-011` |

**PO header fixtures** (7 headers; lines inherit `vendor_code`, `order_date`, `po_status`). Header dates are *proposed simulation values* consistent with the fixed inspection dates (every receipt is inspected after its PO date) and with the Q2 window:

| po_number | vendor_code | order_date | po_status | lines |
|---|---|---|---|---|
| POL-4471 | NEG | 2026-04-02 | open | 01, 02, 03 |
| POL-4488 | NEG | 2026-05-08 | open | 02, 03 |
| POL-4502 | NEG | 2026-04-20 | cancelled (2026-05-04) | 01, 02 |
| POL-4515 | NEG | 2026-06-22 | open | 01 |
| POL-NF-4471 | NEG-F | 2026-04-02 | open | 01 |
| POL-NF-4488 | NEG-F | 2026-05-08 | open | 02 |
| POL-HX-2201 | HLX | 2026-04-11 | open | 02, 05 |

Line attributes are exactly the pinned canonical table (SKU, unit price, ordered quantity per `po_line`); that table is the single source and is not re-transcribed here. Codes needed by the workflows: currency `USD`; unit of measure `EA`; item numbers as two-character strings (`01`, `02`, `03`, `05`) so `po_line` concatenation is stable; program window `2026-04-01`..`2026-06-30`. Nothing else is looked up.

## 7. Response Examples

**Limitation.** With no web access I could not re-open SAP Business Accelerator Hub, so the payloads below are the documented SAP OData V2 shapes *as known from that documentation*, not freshly verified for a specific S/4HANA Cloud release. Field names should be treated as the source shape to mirror; exact release/version labels and all coded-value meanings are unverified. Simulator-local list envelopes, pagination, IDs and error bodies for *this* member are for Draft to settle — the business fields and consequences are fixed in §3–§5.

Header (documented shape, fixture values):
```json
{ "d": {
    "PurchaseOrder": "4471",
    "PurchaseOrderType": "NB",
    "CompanyCode": "1000",
    "PurchasingOrganization": "1000",
    "PurchasingGroup": "001",
    "Supplier": "NEG",
    "SupplierName": "Negley Industrial Supply",
    "PurchaseOrderDate": "/Date(1775088000000)/",
    "DocumentCurrency": "USD",
    "PurchaseOrderProcessingStatus": "02"
} }
```
(`/Date(…)/` is the OData V2 JSON date form; `PurchaseOrderProcessingStatus` is included as a documented processing-status field, but its code values — and the item-level `PurchasingDocumentDeletionCode` code list — are **unverified**; the simulator's `open`/`cancelled` is an adaptation.)

Line, carrying the handoff fields (`NEG-BRG-220` on `POL-4471-02`, the duplicated-posting / short-shipment line):
```json
{ "d": { "results": [ {
    "PurchaseOrder": "4471",
    "PurchaseOrderItem": "00020",
    "Material": "NEG-BRG-220",
    "OrderQuantity": "220.000",
    "PurchaseOrderQuantityUnit": "EA",
    "NetPriceAmount": "48.00",
    "NetPriceQuantity": "1.000",
    "DocumentCurrency": "USD",
    "Plant": "CR01",
    "PurchasingDocumentDeletionCode": "",
    "IsCompletelyDelivered": true
} ] } }
```
Note the consequential contrast with `POL-4471-01` (`OrderQuantity` `"600.000"`, `PurchasingDocumentDeletionCode` `""`) and with the cancelled `POL-4502-01` (`"400.000"`, deletion indicator set) — the ordered quantity survives cancellation. Decimals serialize as strings in OData V2, which is why the simulator's numeric `unit_price_usd` / `ordered_qty` are an adaptation that must be typed consistently with column F (number, 2 dp) and G (integer) on the sheet.

Query/error shapes (documented OData V2 conventions):
```text
GET A_PurchaseOrderItem?$filter=Supplier eq 'NEG' and PurchaseOrderDate ge datetime'2026-04-01T00:00:00' and PurchaseOrderDate le datetime'2026-06-30T23:59:59'
                         &$expand=to_PurchaseOrderItem&$top=50
→ server-side paging continues via "d": { "__next": "...$skiptoken=50" }
```
```json
{ "error": { "code": "/IWFND/CM_MGW/005",
             "message": { "lang": "en", "value": "Resource not found" },
             "innererror": { "transactionid": "…", "timestamp": "…" } } }
```

**Note for Draft (brief inconsistency, not blocking this member).** The shared rules line "2,470 units / Tier 2 / 2.0% -> USD 2,037.36" mislabels the rate: the tier table puts 1,500–2,499 at Tier 2 = 3.5%, and 2,037.36 is exactly the 3.5% result (957.60 + 336.00 + 441.88 + 301.88), as the workflow and alternate-path sections also state. RebateGrid/RebateApproval must use 3.5% for 2,470 units and 5.0% for 2,530 units; RebateOrders is unaffected because it publishes prices and quantities only (48.00 × 600/220/1200/700; 12.50 × 1200/700/250; 84.00 × 150/400; plus the NEG-F/HLX decoy prices).