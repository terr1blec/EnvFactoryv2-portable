1. **Direction**

SeasideHatchery fills the seed-supply and hatchery-production gap in the EasternShoreOyster ecosystem: the one console where Machipongo Oyster Farm’s 2026 *Crassostrea virginica* seed order is received, traced through broodstock, spawn, larval and hatchery-lot records, and fulfilled by a versioned seed shipment carrying hatchery lot, count, grade and disease-certificate reference.

2. **Overview**

The signed-in operator is the production manager at the fictional SeasideHatchery in Cape Charles, Virginia, serving the 2026 Eastern Shore oyster aquaculture season under program `ESVA-OYSTER-2026`. The connected workflow is: import a grower seed order; review and accept it locally; trace or create the producing broodstock/spawn/larval/hatchery lot; record the disease/health certificate reference; export a versioned seed shipment confirmation; and correct or void that shipment by new version. The farm is a customer record keyed by lease `VA-ES-0142`, not a caller with its own permissions.

No public vendor API specification exists for this hatchery console. The wire fields are the supplied `ESVA-OYSTER-2026` handoff contract. Operational and regulatory evidence is drawn from VIMS’s description of eastern-oyster hatchery practice, the Regional Shellfish Seed Biosecurity Program’s hatchery BMPs, and Virginia’s shellfish importation regulation, which is the closest public anchor for oyster-seed disease certification. The console does **not** own farm leases, harvest applications, harvest decisions, growing-area classifications, water-sample orders, dealer receipt/tag verification, dealer manifests, carrier custody or distributor dispositions. It also does not price, invoice or track seed after export.

3. **Entities**

### Received seed order

Purpose: the farm’s order, held read-only by the hatchery. The farm owns and versions it; SeasideHatchery preserves every received version and never edits one.

Wire fields (fixed names and types):

| Field | Type / constraint |
|---|---|
| `order_id` | string business ID |
| `version` | positive integer; highest version is current |
| `predecessor_version` | integer or null; null only for version 1, otherwise exactly `version - 1` |
| `farm_lease_id` | string; preserves the farm/customer reference, e.g. `VA-ES-0142` |
| `species` | constant `CRASSOSTREA_VIRGINICA` |
| `seed_count` | integer count of seed, not bushels |
| `size_grade` | `SEED`, `SMALL` or `MARKET` |
| `requested_ship_date` | calendar date in `America/New_York` |
| `status` | `SUBMITTED`, `ACCEPTED` or `CANCELLED` |

Relationships: one order business ID has one or more versions; a shipment may cite the order by `order_id` only. Local processing metadata—received timestamp, operator review state, notes—is outside the wire and must not be written back into the received payload.

### Seed shipment

Purpose: the hatchery’s outbound confirmation of a seed dispatch. SeasideHatchery owns and versions it; Machipongo Oyster Farm is the recipient.

Wire fields:

| Field | Type / constraint |
|---|---|
| `shipment_id` | string business ID |
| `order_id` | string; must identify a received seed order |
| `version` | positive integer; highest version is current |
| `predecessor_version` | integer or null; null only for version 1 |
| `hatchery_lot_id` | string; identifies the producing hatchery seed lot |
| `species` | constant `CRASSOSTREA_VIRGINICA` |
| `seed_count` | integer count, not bushels |
| `size_grade` | `SEED`, `SMALL` or `MARKET` |
| `ship_date` | calendar date in `America/New_York` |
| `disease_certificate_id` | string or null; the only optional identity field besides `predecessor_version` |
| `status` | `IN_TRANSIT`, `RECEIVED` or `VOID`; the hatchery export path produces `IN_TRANSIT` or a later `VOID` version, not `RECEIVED` |

Relationships: each shipment version cites one order and one hatchery lot. The shipment wire has no `order_version`, `farm_lease_id`, carrier, price, tag number or delivery address; those must not be added. Local audit can record which order version was current when the shipment was exported.

### Broodstock lot

Purpose: adult oysters held and conditioned for spawning. Local record, not a wire object.

Consequential fields: `broodstock_lot_id`, species, source location, genetic background/line, collection date, adult count, conditioning start date, and local status. RSSBP BMPs require broodstock records documenting source location, genetic background and collection date; VIMS describes spring conditioning over four to eight weeks before spawning. A representative opening record could be `BROOD-2026-004`, wild diploid, 1,500 adults, collected 2025-11-18, conditioning started 2026-03-02.

### Spawn / larval lot

Purpose: trace one spawn and its larval rearing to a shippable seed lot. Local record.

Consequential fields: `larval_lot_id`, `spawn_code`, spawn date, broodstock lot reference(s), tank volume, initial larval count, local stage, set date and status. RSSBP BMPs require spawning records identifying the specific broodstock used, the spawn code and the spawn date to allow traceback from health certification. VIMS describes 60 L and 200 L larval tanks, a two-to-three-week larval period, setting on shell, and ten to fourteen days of post-set culture before nursery. A representative 200 L tank may yield roughly 400,000–600,000 mature larvae.

### Hatchery seed lot

Purpose: the post-set/nursery lot that is graded and shipped; its ID appears as `hatchery_lot_id` in the shipment wire.

Consequential fields: `hatchery_lot_id`, species, source larval lot(s)/spawn code, set date, grade date, `size_grade`, initial count, available count, local status and disease-certificate reference. It must trace back to broodstock and spawn. VIMS describes plantable seed at roughly 8–10 mm shell length; Virginia’s import rule uses 15 mm as the upper bound for “oyster hatchery-produced seed” ([4VAC20-754-30](https://law.lis.virginia.gov/admincodefull/title4/agency20/chapter754/)). Only `SEED` has a public size anchor; `SMALL` and `MARKET` are commercial grades whose exact thresholds are not established by the sources reviewed.

### Disease / health certificate

Purpose: the document reference carried by `disease_certificate_id`. Local record; the wire carries only the ID.

The public anchor is Virginia’s import regulation for oyster seed under 15 mm: a certified statement from an approved shellfish pathologist as to the absence of clinical disease, based on a random sample of 60 individuals examined by histology and fluid thioglycollate methods, or histology and PCR for small seed, within 30 days of importation; alternatively, documentation of hatchery-facility certification under a VIMS-supported biosecurity program may be accepted ([4VAC20-754-30](https://law.lis.virginia.gov/admincodefull/title4/agency20/chapter754/)). RSSBP identifies the VIMS-supported biosecurity route and distinguishes an enrolled facility, a BMP-compliant facility, and biosecure product supported by three-year health-history records ([RSSBP Participating Hatcheries](https://rssbp.org/participating-hatchery-list/)).

A local certificate record should therefore support either:

- `BATCH_HEALTH`: issuing approved pathologist/laboratory, sample date, sample size (60), methods (histology + FTM, or histology + PCR), result and species/lot reference; or
- `FACILITY_BIOSECURITY`: the VIMS-supported program status and the facility/health-history basis.

This regulation governs importation into Virginia waters, not necessarily this intrastate Cape Charles-to-Machipongo movement. The simulator carries the certificate reference as commercial/traceability evidence and must not assert that the regulation legally requires it for this shipment.

### Customer / facility reference

Purpose: local customer and hatchery identity. The hatchery holds a customer record keyed by `farm_lease_id = VA-ES-0142` for Machipongo Oyster Farm, Machipongo, VA. It does not own the lease or validate it as a closed eligibility catalog. The hatchery’s own facility reference is fictional SeasideHatchery, Cape Charles, VA; any local license/permit reference is local metadata, not a wire field.

4. **Tools**

Tool names below are descriptive; Draft owns the final surface, signatures and envelopes. Because this is a simulator-local console rather than a vendor API, the operations are defined by the fixed wire contract and the business evidence above.

**Order intake and readback**

- **Import seed order** — accept the exact supplied seed-order payload. Validate the species, version chain, integer `seed_count`, grade and status vocabulary. Preserve every received wire value verbatim. A new higher version becomes current and reopens local review; an exact duplicate of an existing version must return the environment’s native conflict/validation error with no write; the same version with different values is also a conflict, not a correction. Do not require the lease ID to exist in a local customer table, and do not create or export a seed-order acceptance wire—none is declared.
- **Read seed orders** — lookup by `order_id`, optional version, and current/all versions. Return every wire value plus local receipt/review metadata. Support a list of current orders and a version history.

**Hatchery production records**

- **Create/update broodstock lot** — record source location, genetic background, collection date, adult count and conditioning start. Preserve the RSSBP-required traceability fields.
- **Record spawn / create larval lot** — record spawn code, spawn date, specific broodstock lot(s), tank volume, initial count and set date; update local stage/status.
- **Create/grade hatchery lot** — link one or more larval lots/spawn codes to a shippable seed lot; record set date, grade date, size grade and count. Do not allow a shipment to cite a lot with no broodstock/spawn trace.
- **Record disease/health certificate** — create the local certificate metadata and make its ID available for shipment selection. A certificate ID may be null in the wire; a local certificate record is not universally mandatory.

**Shipment preparation and export**

- **Preview seed shipment** — check that the current order version is ship-eligible, the lot exists and has sufficient available count, species and grade match, the ship date is within the season and not before lot availability, and any selected certificate reference is locally valid. Preview is advisory; export revalidates.
- **Export seed shipment** — create version 1 (`predecessor_version = null`) with status `IN_TRANSIT`, or export a later version through the correction/void path. Consume or reserve the lot count according to local policy. Do not emit `RECEIVED`; farm receipt is downstream custody and is not a hatchery wire operation.
- **Prepare/discard unsent shipment draft** — an editable local draft is not a wire record and has no shipment version; discarding it releases any reserved lot count. If drafts are omitted, the export operation must still validate before writing.
- **Create shipment correction / void** — same `shipment_id`, `version` increased by 1, `predecessor_version` naming the immediately prior version, prior versions preserved read-only. Revalidate all gates. A `VOID` version retires the shipment; do not unvoid it by a later version—use a new `shipment_id` if a replacement physical shipment is needed.
- **Read seed shipments** — lookup by `shipment_id`, optional version, current/all versions; list current shipments and version histories. Return every wire value and local audit metadata.

5. **State & Rules**

**Opening state and time**

- Default `current_time` is exactly `2026-04-15T13:00:00+00:00` (09:00 EDT). All calendar dates—`requested_ship_date`, `ship_date`, season windows—are evaluated in `America/New_York`; wire timestamps, where locally recorded, are ISO 8601 UTC.
- The hatchery already holds, verbatim, seed order `SEED-ORD-2026-0003`, version 1, `predecessor_version` null, `farm_lease_id` `VA-ES-0142`, species `CRASSOSTREA_VIRGINICA`, `seed_count` 250000, `size_grade` `SEED`, `requested_ship_date` `2026-05-04`, status `SUBMITTED`. It is unprocessed locally; the handoff is sent.
- No seed shipment exists at opening. No larval lot, hatchery seed lot or disease certificate should be preloaded as an operational record. Broodstock records and local customer/facility reference records may exist. The first seed shipment, larval/hatchery lot and certificate arise through the declared create/record/export paths.
- The `2026-05-04` shipment in the supplied example is a future business event, not opening presence. Do not create or treat it as already dispatched at `2026-04-15`.

**Seed-order currentness and duplicate handling**

- The highest `version` for an `order_id` is current. All older versions remain readable and immutable.
- A version is legal only if `predecessor_version` is null for version 1 and otherwise exactly the immediately preceding version. Reject gaps, wrong predecessors and attempts to overwrite an existing version.
- Exact duplicate import of the same business ID, version and payload is a native error with no write. Same version with different payload is a conflict, not a new version.
- A new order version reopens local review. Do not silently carry a prior acceptance forward to changed `seed_count`, `size_grade`, `requested_ship_date` or `status`.
- The hatchery has no tool to amend the farm’s order. If the order is wrong, record a local exception and wait for the farm’s next version; do not create a local substitute order or rewrite received evidence.
- A current `CANCELLED` order blocks new shipment exports. A later version is evaluated on its own current status. An already-exported shipment is not retroactively erased by a later farm cancellation; the hatchery may void it only through a new shipment version, and physical custody remains governed by the farm’s receipt.

**Shipment lifecycle and eligibility**

- Version 1 is the initial export, `predecessor_version = null`. Each correction/replacement is a new version of the same `shipment_id`, with `predecessor_version = version - 1`; all prior versions are read-only. Currentness is the highest version.
- Export requires a received order whose current version is `SUBMITTED` or `ACCEPTED`, not `CANCELLED`; a hatchery lot with matching `CRASSOSTREA_VIRGINICA` and matching `size_grade`; and sufficient available count. `seed_count` must be a positive integer.
- Partial shipments are allowed locally. As a simulator policy, the sum of `seed_count` across current non-`VOID` shipments for an order should not exceed the current order’s `seed_count`; a correction that increases an order count creates new capacity, while a decrease does not rewrite history. This order-cap rule is an adaptation, not a source-stated vendor rule.
- `ship_date` must fall within the shared activity window `2026-03-01` through `2026-11-30`, must not precede the order’s local receipt or the hatchery lot’s availability/grade date, and may differ from `requested_ship_date`. The requested date is a request, not a hard equality constraint.
- Species is fixed to `CRASSOSTREA_VIRGINICA`; do not accept another species.
- The hatchery’s export path produces `IN_TRANSIT` or a later `VOID` version. `RECEIVED` is a farm-side custody/receipt state and must not be asserted by this console.

**Disease-certificate rule**

- `disease_certificate_id` may be null. The console must not turn the Virginia import rule into a universal hard gate for this intrastate shipment.
- If a non-null ID is supplied, it should identify a local certificate record or an external certificate reference preserved verbatim. For `SEED` grade, the preview should warn when there is neither a batch-health certificate nor a facility biosecurity reference.
- For a `BATCH_HEALTH` certificate, the local evidence fields should reflect the public anchor: approved shellfish pathologist, 60-individual random sample, histology + FTM or histology + PCR for small seed, and a sample date within 30 days of the shipment if the operator is applying the import-standard check. For `FACILITY_BIOSECURITY`, record the VIMS-supported program status and the three-year health-history basis. These are local checks; the console does not adjudicate legal importability.
- A corrected certificate is a new certificate record or a new shipment version citing it; do not overwrite the prior certificate or prior shipment version.

**Correction, mistaken input and terminal paths**

- Wrong count, grade, date, lot, order reference or certificate: export a new shipment version with the same `shipment_id`, incrementing version and naming the prior version. The prior values remain readable. If the wrong business identity was used for a different physical shipment, void the old `shipment_id` and create a new one rather than stretching the correction model.
- A `VOID` shipment version is terminal. Do not export a later version to reinstate it; create a new shipment ID for a replacement dispatch. A void is a record retirement, not proof of physical return; lot count should be restored only when the operator records that the seed did not leave the hatchery.
- Unsent drafts may be edited or discarded freely; once exported, the wire version is immutable.
- A correction after the farm has received the seed does not retract the physical event; it corrects the hatchery’s record only. The farm’s receipt/custody evidence remains authoritative on its side.
- Caller assertions cannot contradict known predecessor events: do not export a shipment dated before the order was received or before the lot existed, and do not claim a farm receipt or a harvest authorization that this console does not own.

**Custody and scope boundary**

- Exporting a seed shipment is dispatch evidence. Custody transfers only when the farm records receipt of the seed shipment; that receipt is not a SeasideHatchery tool or wire. The hatchery must not mark a shipment `RECEIVED`, issue a farm tag, or create dealer/manifest records.
- No prices, invoices, carrier assignments, tracking numbers, bushel conversions or dealer-license fields belong in this console.

6. **Reference Data**

Representative values, not a closed fixture catalog.

| Category | Values | Workflow use |
|---|---|---|
| Program | `ESVA-OYSTER-2026` | Local program context for all records |
| Species | `CRASSOSTREA_VIRGINICA` | Fixed on orders, lots and shipments |
| Size grades | `SEED` (<15 mm shell height per 4VAC20-754-30), `SMALL`, `MARKET` | Order, lot and shipment grade |
| Farm/customer | `VA-ES-0142`; Machipongo Oyster Farm; Machipongo, VA | Seed-order customer reference; not a closed eligibility list |
| Hatchery facility | SeasideHatchery, Cape Charles, VA (fictional); local facility/license reference | Shipment origin and local licensing context |
| Biosecurity program | Regional Shellfish Seed Biosecurity Program (RSSBP), VIMS-supported; stages Enrolled, BMP-Compliant, Biosecure Product | Facility and certificate reference ([RSSBP](https://rssbp.org/); [RSSBP BMPs](https://rssbp.org/hatchery-compliance-program/rssbp-best-management-practices/)) |
| Certificate types | `BATCH_HEALTH`, `FACILITY_BIOSECURITY` | Disease-certificate record |
| Batch test methods | `HISTOLOGY_FTM`, `HISTOLOGY_PCR`; sample size 60 | Batch-health certificate evidence |
| Broodstock examples | `BROOD-2026-004`: wild diploid, 1,500 adults, collected 2025-11-18, conditioning 2026-03-02; `BROOD-2026-005`: selected diploid, 800 adults, collected 2025-12-02, conditioning 2026-03-16 | Opening broodstock records; illustrative only |
| Season / time | `2026-03-01` through `2026-11-30`; `America/New_York`; UTC wire timestamps | Date validation and audit |

Only `SEED` has a public numeric anchor. Do not invent precise `SMALL`/`MARKET` millimeter cutoffs. `HAT-2026-0088`, `SEED-SHIP-2026-0012` and `VA-DC-2026-0411` are future business IDs in the supplied examples, not opening reference rows or mandatory first values.

7. **Response Examples**

No public vendor API or OpenAPI specification was found for a hatchery production-management console, so there are no verified source HTTP status codes, envelopes, pagination shapes or field-level response schemas to reproduce. The authoritative wire shapes are the supplied `ESVA-OYSTER-2026` seed-order and seed-shipment payloads; do not copy, rename, add or replace their keys. In particular, do not add `order_version`, `farm_lease_id`, `carrier`, `tag_number` or price fields to the seed shipment.

Local readback should retain all received/exported wire values, all versions, currentness, and local receipt/review and audit metadata outside the wire payload. Local list/pagination, draft, validation-error and native duplicate-error JSON is simulator-local and is left to Draft. The opening seed order is exactly the supplied payload and must remain `SEED-ORD-2026-0003` v1, `VA-ES-0142`, 250000, `SEED`, `2026-05-04`, `SUBMITTED`; no seed shipment or certificate should be fabricated as opening evidence.