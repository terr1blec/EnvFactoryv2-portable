1. **Direction** — HudsonWineMerchants is the missing buy-side purchase-order and acknowledgment desk in the KeukaHarvest network: account HWM-014 drafts, versions and exports purchase orders to Keuka Crush House, then imports the crush house’s versioned CONFIRMED, PARTIAL or CANCELLED confirmations. It fills the counterpart gap left by the grower, crush house, laboratory and SLA members, which own blocks, lots, sample evidence and registrations but not the distributor’s order book.

2. **Overview**

HudsonWineMerchants is a single-operator console for the wholesale buyer at Hudson Wine Merchants. The operator works two connected workflows: (1) build and export a purchase order for the seeded Keuka Crush House Dry Riesling product, with vintage, cases, bottle size, case price and requested ship date, then correct or cancel it by a higher `po_version`; and (2) receive the crush house’s order-confirmation versions, including partial allocations and corrected cancellations, and read back every received version. The environment owns only HWM-014, its product reference and its purchase-order versions. Confirmations are peer-owned records held verbatim; registrations, lots, lab evidence, wine and custody remain outside.

No public B2B ordering API for Hudson Wine Merchants was found; its public site describes a retail wine shop. The local JSON wire is the supplied KeukaHarvest contract. The general B2B document semantics are grounded in X12 004010 850/855: buyer purchase order, seller acknowledgment with header-level acceptance/change/reject and line-level accepted/backordered/rejected quantities, and the `CA` case unit ([X12 850, ediFabric](https://www.edifabric.com/docs/transactions/x12-850.html); [X12 855 guide, Stedi](https://portal.stedi.com/app/guides/view/amerisource-bergen/purchase-order-acknowledgment/01H5N5CW4HYAN3H6W1CVPVQGP0)). The three-year New York brand-label registration horizon, and the fact that distributor information is not part of a New York brand-label registration, are grounded in NY SLA/Sovos guidance ([Sovos PRO, New York](https://docs.sovos.com/en/regulated-shipping/pro/register-products-in-new-york)); Hudson does not own or verify those registrations. The JSON status set and version fields are simulator adaptations, not a vendor endpoint.

Scope exclusions: no wine or lot inventory, no lab results, no registration applications or decisions, no carrier or custody, no title, payment or invoice, and no allocation engine beyond reading `cases_confirmed`. The 2026 harvest window is context, not a PO eligibility rule. The core slice uses one product/vintage/bottle-size line per order; the `items` array shape remains, but Draft should not invent per-line registration semantics.

There is a source/brief identity difference worth recording: the real Hudson Wine Merchants is a retail wine shop in Hudson, New York ([hudsonwines.com](https://www.hudsonwines.com/)), while the ecosystem casts HWM-014 as a wholesale buyer/distributor account. This report preserves the supplied role and does not assert a real B2B API, license class or registration obligation for Hudson.

3. **Entities**

**Account**
- `account_id`: exact string `HWM-014`.
- `name`: `Hudson Wine Merchants`.
- Role: wholesale buyer; currency USD.
- Single account; no credit limit, license class, registration data or ship-to records are established by the supplied facts. Every local PO uses HWM-014.

**ProductReference**
- `product_code`: exact string `KCH-DRY-RIESLING`.
- `brand_name`: `Keuka Crush House`; `product_name`: `Dry Riesling`; `varietal`: `Riesling`; `appellation`: `Finger Lakes`.
- `bottle_size_ml`: 750; `bottles_per_case`: 12.
- Vintage is not part of the product code. It is a purchase-order line input, a four-digit integer. No price, stock, allocation, registration status or supplier cost is part of this reference; `case_price_usd` is carried on the order line.

**PurchaseOrderDraft**
- Local unsent working copy: `draft_id`, `kind` (`NEW` | `CORRECTION` | `CANCELLATION`), `base_po_id` and `base_po_version` for corrections/cancellations, `account_id`, `items` and `requested_ship_date`.
- It is invisible to Keuka Crush House and consumes no peer-visible `po_id` or `po_version` until export. Discarding it has no wire effect.
- A cancellation draft preserves the current order’s account, items and requested ship date; only the status becomes `CANCELLED` on export.

**PurchaseOrder**
- Wire record owned by Hudson: `po_id`, `po_version` (integer ≥ 1), `previous_version` (null only on version 1; otherwise the immediately preceding version of the same `po_id`), `status` (`SUBMITTED` | `CANCELLED`), `account_id`, `items`, `requested_ship_date`, `submitted_at`.
- `items` line: `product_code` (string), `vintage` (four-digit integer), `cases` (integer ≥ 1), `bottle_size_ml` (integer), `case_price_usd` (decimal with two places, USD).
- Each exported version is immutable. The highest `po_version` is current. A higher version supersedes earlier versions only for the fields it changes; the public wire is still a complete snapshot.
- `submitted_at` is the instant that version was exported. `status` is buyer-owned: a confirmation never changes `SUBMITTED` to anything else; only buyer cancellation emits `CANCELLED`.
- `requested_ship_date` is an America/New_York calendar date and is a request, not a commitment. A confirmation may set a different `ship_date`.
- No title, possession or custody is represented.

**ReceivedOrderConfirmation**
- Peer-owned wire record held verbatim: `confirmation_id`, `confirmation_version` (integer ≥ 1), `previous_version` (null only on version 1; otherwise the immediately preceding version of the same `confirmation_id`), `po_id`, `po_version`, `status` (`CONFIRMED` | `PARTIAL` | `CANCELLED`), `items`, `ship_date`, `registration_id`, `registration_decision_id`, `confirmed_at`.
- `items` line: `product_code` (string), `vintage` (four-digit integer), `cases_confirmed` (integer from 0 through the ordered cases).
- `registration_id` and `registration_decision_id` are opaque peer references. They are both null only when `status` is `CANCELLED` and no current decision exists; otherwise both name the received decision the confirmation relies on. Hudson keeps no local registration or decision foreign key and does not resolve these strings.
- `ship_date` is a committed calendar date, not a custody or shipment event. `confirmed_at` is a timezone-aware ISO 8601 instant.
- Every received version is retained. The highest `confirmation_version` for a `confirmation_id` is current; `CANCELLED` is terminal.

**Relationships**
- One purchase order has one or more versions; one confirmation has one or more versions. A confirmation version cites an exact `po_id` and `po_version`; its lines match the ordered lines by `product_code` and `vintage`.
- The PO’s current version is its highest `po_version`. A confirmation is effective for the current order only if it names that current `po_version` and has status `CONFIRMED` or `PARTIAL`. A confirmation naming an earlier PO version is retained as history but is not current.
- The PO wire status remains `SUBMITTED` or `CANCELLED`; any “confirmed” or “partially confirmed” presentation is a derived local view, not a PO wire status.

4. **Tools**

The two fixed handoff edges are `export_purchase_order` (Hudson → Keuka Crush House) and `import_order_confirmation` (Keuka Crush House → Hudson). Other tool names below are descriptive; Draft may rename local tools but must preserve the fixed handoff tools and payload keys.

**Reference discovery**
- `list_reference_data` — read the account and product rows so the operator can discover HWM-014, `KCH-DRY-RIESLING`, the 750 ml bottle size and the 12-bottle case. This is the opening workflow because only reference rows exist at `2026-09-09T13:00:00Z`.

**Drafting**
- `create_purchase_order_draft` — create an unsent `NEW` draft for HWM-014 with one or more lines and a requested ship date. Validate product code, vintage, positive integer cases, supported bottle size and two-decimal USD price. No peer visibility and no `po_id`/`po_version` consumed until export.
- `update_purchase_order_draft` — edit any unsent field and revalidate the complete resulting order. A draft may be edited repeatedly; the peer sees nothing.
- `discard_purchase_order_draft` — delete an unsent draft without peer effect or version consumption.
- `prepare_purchase_order_correction` — copy the current `SUBMITTED` order into a correction draft with the same `po_id`; at export the new version names the prior version through `previous_version`. The operator may change lines or the requested ship date, but not the account or PO identity.
- `prepare_purchase_order_cancellation` — copy the current `SUBMITTED` order into a cancellation draft. The cancellation preserves the commercial values and becomes terminal on export.

**Export**
- `export_purchase_order` — the only produce edge. A `NEW` draft becomes version 1 with `previous_version: null`; a correction or cancellation becomes the next version with `previous_version` naming the current version. The tool stamps `submitted_at` at the export instant, not a caller-supplied historical time. It refuses if the current order is already `CANCELLED`, the draft’s base is not current, or validation fails. Only exported versions are visible to the crush house.

**Readback**
- `list_purchase_orders` / `get_purchase_order` — discover by `po_id`, status and `current_only`; return every version and the current marker. Readback must retain all wire values, including `items`, `requested_ship_date` and `submitted_at`. Local database IDs may differ but must not replace `po_id`, `po_version` or line business keys.
- `list_purchase_order_drafts` — find draft IDs and inspect unsent `NEW`, `CORRECTION` and `CANCELLATION` content.
- `list_order_confirmations` / `get_order_confirmation` — discover by `confirmation_id`, `po_id` and `current_only`; return every received version with all wire values, including `registration_id`, `registration_decision_id`, `items`, `ship_date`, `confirmed_at` and `previous_version`. These are readbacks of peer records, not local registration lookups.

**Import**
- `import_order_confirmation` — the only receive edge. It accepts the supplied confirmation payload exactly and appends a version. Operation-specific preconditions and refusals:
  - `po_id` must exist locally and `po_version` must be an exported version of that order.
  - Version 1 requires `previous_version: null`; a higher version requires `previous_version` to equal the current highest version for that `confirmation_id`, and the predecessor must exist. A missing predecessor, a skipped version or a lower/equal version is refused.
  - An exact duplicate import returns a native error and writes nothing.
  - `po_id` cannot change within a `confirmation_id`. `po_version` may change in a higher confirmation version when the seller is acknowledging a corrected PO, but the cited PO version must exist.
  - Every confirmation line must match an ordered line by `product_code` and `vintage`; extra, duplicate or unmatched lines are refused. `cases_confirmed` must be an integer from 0 through the ordered `cases`.
  - `CONFIRMED` and `PARTIAL` require both registration fields to be non-null. A both-null pair is accepted only for `CANCELLED`; one-null/one-non-null is refused.
  - `confirmed_at` must not precede the cited PO version’s `submitted_at`, and must not be later than the simulator’s current time. A future-dated confirmation is a future event, not a present receipt; no clock-skew tolerance is warranted.
  - The tool does not validate or resolve `registration_id` or `registration_decision_id` against local records. Hudson holds no SLA data.
  - A structurally valid confirmation naming a superseded PO version is retained as history but is not current. The import never rewrites the PO status and never creates title, custody, shipment or inventory.

5. **State & Rules**

**Versioning and currentness**
- Each business ID’s current version is its highest version number. `previous_version` is null only on version 1; otherwise it names the immediately preceding version of the same business ID. All versions are immutable and retained.
- A higher version supersedes earlier versions only for the fields it changes. The public wire remains a complete snapshot, so unchanged fields are repeated rather than omitted.
- The PO’s current version is its highest `po_version`. A confirmation’s current version is its highest `confirmation_version` for that `confirmation_id`.
- `CANCELLED` is terminal for a PO and for a confirmation. No higher version may follow a terminal record.
- A confirmation correction may change `po_version` to acknowledge a later PO version, but not `po_id`. A new `confirmation_id` starts at version 1 and is a separate response chain. A new PO version does not automatically create a confirmation version; the seller must send one.

**Purchase-order lifecycle**
- Draft → exported `SUBMITTED` version 1 → optional corrections as higher versions → optional `CANCELLED` version, which is terminal.
- The PO status is buyer-owned. A `CONFIRMED` or `PARTIAL` confirmation does not change `SUBMITTED`; a fully acknowledged order remains `SUBMITTED` on the wire.
- A PO correction invalidates prior confirmation coverage for the current order. The old confirmation is retained but is not current; the seller must acknowledge the new `po_version`. Do not carry forward `cases_confirmed` from the prior confirmation.
- A PO cancellation is terminal and is the buyer’s notice to the crush house. Prior confirmations remain historical; a later seller `CANCELLED` confirmation may be retained, but a `CONFIRMED` or `PARTIAL` response must not reactivate the order.
- A wrong `po_id` discovered after export cannot be corrected by a version. Cancel the mistaken order and create a new `po_id`; the mistaken identity remains in history.
- `requested_ship_date` is a request. A confirmation’s `ship_date` may differ; no equality or lead-time constraint is established by the supplied facts.

**Confirmation lifecycle and authority**
- Received version 1 → optional higher versions → `CANCELLED` terminal. A `CANCELLED` version may be version 1 (a rejection/cancellation without prior allocation) or a higher version correcting an earlier `CONFIRMED` or `PARTIAL`.
- A confirmation is effective only when it names the current PO version and has status `CONFIRMED` or `PARTIAL`. A `CANCELLED` or stale-version confirmation allocates nothing.
- A corrected `CANCELLED` confirmation version is the distributor’s only native notice that the seller’s registration basis was withdrawn or corrected before `ship_date`. Prior `CONFIRMED` or `PARTIAL` versions are superseded and retained. Hudson must not rewrite the PO, mark wine as shipped, or infer custody.
- For `CANCELLED`, the registration pair is both null only when no current decision exists; otherwise preserve the cited pair exactly. Do not null, resolve or reinterpret it.
- For `CONFIRMED` and `PARTIAL`, both registration fields are required. Their presence is the seller’s assertion that the confirmation relies on that decision; it is not proof to Hudson that the decision is approved. Hudson holds no registration table, decision status, effective date or expiration date.
- `cases_confirmed: 0` means the line is not confirmed. It is not a backorder promise, allocation date or future commitment. A `PARTIAL` confirmation therefore allocates only the positive quantities it states.
- Proposed local consistency rule: `CONFIRMED` should have every line at the ordered quantity; `PARTIAL` should have at least one reduced line and at least one positive line; `CANCELLED` should have all lines at zero. This follows the status names and the supplied `0 through ordered cases` range; Draft may enforce it at import or flag it, but should not invent a separate backorder status.
- A confirmation allocates cases and sets a ship date only. It transfers no title, possession, custody or release.

**Registration authority**
- Hudson owns no registration applications, registration decisions, effective dates, expiration dates or conditions. It cannot approve, deny, condition, withdraw or expire a registration.
- The crush house’s confirmation gate is peer-owned. Hudson must not add a local gate that requires a registration row, a decision status, an effective date or an expiration date before accepting a confirmation.
- If an SLA decision is later withdrawn or corrected, Hudson learns of it only through a higher or `CANCELLED` confirmation version. It does not poll the SLA, derive a decision from `registration_id`, or silently update the confirmation.
- The supplied contract makes vintage part of `registration_id` identity. New York guidance states that a wine brand-label name differing only by vintage year does not constitute a new brand label, and that distributor information is not required for New York brand-label registration ([Sovos PRO, New York](https://docs.sovos.com/en/regulated-shipping/pro/register-products-in-new-york)). This is a source/contract difference in the peer’s registration model. Hudson never creates or verifies registration identities; the supplied contract governs the simulator, and Draft should not add a Hudson-side registration gate or “correct” the peer’s registration identity rule.

**Temporal rules and units**
- Calendar dates use America/New_York: `requested_ship_date` and `ship_date` are dates, not instants. A future ship date is a legitimate future commitment.
- Wire timestamps are timezone-aware ISO 8601 instants: `submitted_at` and `confirmed_at`. Readback may normalize an equivalent offset while preserving the instant; IDs and ordinary strings remain exact.
- `submitted_at` is the export instant. `confirmed_at` is the seller’s event instant and must not precede the cited PO version’s `submitted_at`. A `confirmed_at` after the simulator’s current time is a future event and must not be processed early; do not invent clock skew.
- `cases` and `cases_confirmed` are integers; one case is 12 bottles. `bottle_size_ml` is an integer. `case_price_usd` is USD with two decimals. `vintage` is a four-digit integer. Do not convert cases to bottles or invent package conversions.
- HWM-014 and `KCH-DRY-RIESLING` are fixed for this slice. The seeded product supports 750 ml. The operator supplies vintage, cases, price and requested ship date.

**Correction coverage**
- Errors in an unsent draft — wrong product, vintage, cases, price or requested ship date — are corrected by editing or discarding the draft; no peer record or version is created.
- Errors in an exported PO are corrected by a higher `po_version`; the prior version remains visible but is not current. A wrong PO identity is handled by cancellation plus a new `po_id`, not by changing identity in a version.
- Hudson cannot edit, delete or void a received confirmation. A wrong confirmation is corrected only by the seller’s higher `confirmation_version` or terminal `CANCELLED`; the current received version stays until that arrives.
- An exact duplicate import is a native error with no write. A stale or late confirmation is retained but not current; it does not silently update the PO or another peer record.
- Unsent drafts are absent from the crush house. Valid local prerequisites, drafts and received history may exist without a later export, confirmation or correction having occurred.

**Source vs simulator**
- X12 004010 850/855 establishes the buyer-order/seller-acknowledgment direction, header-level acceptance/change/reject types, line-level accepted/backordered/rejected concepts, acknowledgment quantities and the `CA` case unit.
- The local `CONFIRMED` / `PARTIAL` / `CANCELLED` statuses, integer version fields, `previous_version` chains and JSON payloads are the supplied KeukaHarvest contract, not a vendor REST API. The local `CANCELLED` status collapses seller rejection, cancellation and later withdrawal; X12 has separate `RD`/`IR` and 865 paths.
- The confirmation header carries one `registration_id` / `registration_decision_id` pair while `items` may contain multiple product/vintage lines. The core slice should use one line per order, or require all confirmed lines to share the cited registration. Draft should not invent per-line registration fields; if multi-line orders are allowed, separate confirmations per registration are the coherent path.

6. **Reference Data**

| `ref_type` | `ref_id` | Required values | Workflow need |
|---|---|---|---|
| `account` | `HWM-014` | name `Hudson Wine Merchants`; role wholesale buyer; currency USD | Every PO; account filter and identity check |
| `product` | `KCH-DRY-RIESLING` | brand `Keuka Crush House`; product_name `Dry Riesling`; varietal `Riesling`; appellation `Finger Lakes`; `bottle_size_ml` 750; `bottles_per_case` 12 | Every PO line; product lookup and line validation |
| `unit` | `CASE` | 1 case = 12 bottles | `cases` and `cases_confirmed` interpretation |

- At opening, seed only these reference rows. Do not seed PO-2026-0451, OC-2026-0088, any draft, or any confirmation; the supplied facts state that no distributor purchase order or order confirmation exists at `2026-09-09T13:00:00Z`.
- Do not seed REG-2025-0033 or DEC-2025-0190. Those completed records are held by NewYorkSLA and Keuka Crush House, not by Hudson. If a later received confirmation cites them, preserve them as opaque strings on that confirmation; they are not local reference rows.
- No vintage catalog, price list, stock, allocation, ship-to address, carrier or registration status is required. The operator enters vintage, cases, supported bottle size, case price and requested ship date. The supplied examples’ `$96.00` price is illustrative, not a seeded list price.
- Product-reference maintenance is not a core 2026 workflow. If Draft exposes maintenance, it must not invent supplier cost, available vintages or stock.

7. **Response Examples**

**Verified X12 004010 purchase-order shape (ediFabric sample, key segments; `...` marks omitted segments)**  
`ST*850*0001~`  
`BEG*00*SA*XX-1234**20170301**NA~`  
`...`  
`PO1*1*25*EA*36*PE*MG*XYZ-1234~`  
`...`  
`SCH*25*EA***106*20170615~`  
`CTT*1~`  
`AMT*TT*900~`  
`SE*15*0001~`

`BEG01` `00` is the original transaction purpose; `BEG03` carries the buyer’s PO number and `BEG05` the PO date. `PO1` carries quantity, unit, unit price and product ID. ediFabric notes that an 850 can be cancelled by resending with `BEG01` `01`, or changed through an 860 ([X12 850, ediFabric](https://www.edifabric.com/docs/transactions/x12-850.html)). The local contract instead uses a higher `po_version` for corrections and a terminal `CANCELLED` version; that is a simulator adaptation.

**Verified X12 004010 purchase-order acknowledgment shape (AmerisourceBergen sample via Stedi)**  
`ST|855|1001~`  
`BAK|00|AC|ABC12345|20150901|||||20150901~`  
`DTM|067|20150930~`  
`N1|ST|ABC CHICAGO DIVISION|11|RA0322824~`  
`PO1|1|10|CA|72.95||ND|1234567890~`  
`ACK|IA|10|CA|067|20150930||ND|1234567890~`  
`CTT|1~`  
`SE|08|1001`

`BAK02` `AC` means “Acknowledge – With Detail and Change”; `AD` is “With Detail, No Change” and `RD` is “Reject with Detail.” `ACK01` `IA` means “Item Accepted”; other standard line statuses include `IB` (backordered) and `IR` (rejected). The `CA` unit is case, and `ACK02`/`ACK03` carry the acknowledged quantity and unit. `DTM 067` and `ACK05` carry the current scheduled delivery date ([X12 855 guide, Stedi](https://portal.stedi.com/app/guides/view/amerisource-bergen/purchase-order-acknowledgment/01H5N5CW4HYAN3H6W1CVPVQGP0); [ACK line status codes, EDI Academy](https://ediacademy.com/blog/x12-855-ack-line-item-status-code/)).

**Adaptation mapping**

| X12 concept | Local contract |
|---|---|
| 850 `BEG01 00` original / `01` cancellation | PO version 1 `SUBMITTED` / higher `CANCELLED` version |
| 855 `BAK02 AD` / `AC` / `RD` | Local `CONFIRMED` / `PARTIAL` / `CANCELLED` (collapsed adaptation) |
| `ACK01 IA` / `IB` / `IR` | Local `cases_confirmed`; 0 means not confirmed; no separate backorder promise |
| `PO1` / `ACK` quantity with `CA` | Integer `cases` / `cases_confirmed`, one case = 12 bottles |
| `DTM 067` / `ACK05` | `ship_date` |

The supplied JSON payloads for `PO-2026-0451` and `OC-2026-0088` are the authoritative local wire examples and are not repeated or replaced here. They are future illustrative records, not opening facts. No public Hudson Wine Merchants B2B API response exists; local list, pagination and error JSON remain Draft’s design. Preserve the contract’s nullability: `previous_version` is null only on version 1; `registration_id` and `registration_decision_id` are both null only for a `CANCELLED` confirmation with no current decision, and both non-null otherwise. A `CANCELLED` confirmation may therefore carry a cited decision that has since been withdrawn; do not null it locally.