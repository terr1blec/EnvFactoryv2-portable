## 1. Direction

**BlueHeronDistribution** fills the distributor-side gap in the EasternShoreOyster chain: the quality manager receives Cape Charles Dealer’s shipment manifest, records dock cold-chain and tag-verification evidence, and issues a versioned market disposition. It is the only member that decides whether a received lot is accepted, held, rejected or released for market; it does not issue harvest authorizations, alter tags or close growing areas.

## 2. Overview

The signed-in operator is the quality manager at BlueHeron Distribution’s Eastern Shore receiving dock during **ESVA-OYSTER-2026**. The facility location is simulation-local; the shared setting only fixes Machipongo/Cape Charles, Northampton County, Virginia, and the dealer license **VA-DLR-0217**. Two connected workflows are in scope: (1) import a dealer manifest version and record a dock receipt with cold-chain, seal, quantity, condition and tag-identity evidence; (2) prepare and export a versioned market disposition, including a **HOLD → RELEASED** exception path, corrections and terminal **VOID**. 

The source basis is the FDA/ISSC **National Shellfish Sanitation Program Guide for the Control of Molluscan Shellfish: 2023 Revision**, Virginia’s shellfish and retail-food regulations, and the seafood HACCP framework in **21 CFR Part 123**. The NSSP is the federal-state cooperative program for the sanitary control of shellfish moving in interstate commerce; its current guide is the 2023 Revision ([FDA NSSP](https://www.fda.gov/food/federal-state-local-tribal-and-territorial-cooperative-human-food-programs/national-shellfish-sanitation-program-nssp)). BlueHeronDistribution is a private distributor console, not a public vendor API, so no vendor endpoint or response envelope is asserted. Local tool names, signatures, pagination and error bodies are left to Draft.

Excluded: farm, hatchery, authority, laboratory and dealer operations; harvest-area classification; harvest decisions; tag issuance or alteration; dealer receipt/tag verification against the authority decision; customer orders, inventory allocation and outbound distributor shipments; state closure or enforcement. The distributor’s decision is a market-quality decision only.

## 3. Entities

### 3.1 ReceivedDealerManifest

Purpose: a verbatim local copy of each dealer-authored shipment-manifest version. It is the distributor’s source record for lot identity and the only record that may be cited by a market disposition.

Consequential fields:

| Field | Type / constraint |
|---|---|
| `manifest_id` | string business ID; stable across versions |
| `version` | positive integer; highest version is current |
| `predecessor_version` | integer or null; null only for version 1 |
| `dealer_license_id` | string, preserved verbatim; e.g. `VA-DLR-0217` |
| `harvest_lot_id` | string, preserved verbatim |
| `tag_number` | string, preserved verbatim; never rewritten by BlueHeron |
| `quantity_bushels` | decimal bushels, one decimal place, greater than zero |
| `ship_date` | calendar date evaluated in America/New_York |
| `carrier` | string, preserved verbatim |
| `status` | `SHIPPED`, `RECEIVED`, `ON_HOLD`, `RETURNED` |
| local `imported_at` | UTC timestamp; local audit only |

Relationships: many versions share one `manifest_id`; all prior versions remain read-only. `manifest_version` on receipts and dispositions names one exact version. A manifest ID is a wire identifier, not a closed local catalog row. The manifest does **not** carry `species`, `size_grade`, `growing_area_id`, `farm_lease_id` or harvest authorization; BlueHeron must not invent them. The shared program fixes species as `CRASSOSTREA_VIRGINICA`, but that value is not on this wire and is not added by the distributor.

### 3.2 DockReceipt

Purpose: the distributor-local custody and receiving record created when the physical lot is received at BlueHeron’s dock. Custody begins at this receipt; the dealer manifest alone does not transfer custody.

Consequential fields:

| Field | Type / constraint |
|---|---|
| `receipt_id` | local ID |
| `receipt_version` | positive integer; local version chain |
| `predecessor_version` | integer or null; null only for version 1 |
| `manifest_id`, `manifest_version` | exact source manifest business ID and version |
| `received_at` | ISO 8601 UTC timestamp of physical dock receipt |
| `dock_id` | local facility/dock reference |
| `seal_status` | `INTACT`, `BROKEN`, `NOT_SEALED` |
| `trailer_air_temp_f` | decimal °F |
| `shellstock_internal_temp_f` | decimal °F |
| `cold_chain_log_present` | boolean |
| `tag_present` | boolean |
| `tag_number_observed` | string, preserved verbatim |
| `tag_matches_manifest` | boolean |
| `quantity_received_bushels` | decimal bushels, one decimal place, nonnegative |
| `dead_shellstock_observed` | boolean |
| `broken_shellstock_observed` | boolean |
| `status` | `RECORDED`, `VOID` |
| local `recorded_at` | UTC timestamp |

Relationships: one active current receipt per manifest version; a correction is a new receipt version with the same `receipt_id`. A receipt may support a disposition citing a later manifest version only when the lot-identity fields (`dealer_license_id`, `harvest_lot_id`, `tag_number`) are unchanged; if any of those changed, a new receipt is required. The receipt does not alter the physical harvest tag; it records what was observed.

### 3.3 ColdChainRecheck

Purpose: a later physical re-examination of a held lot, kept separate from the original intake evidence. It is not a correction of the intake record.

Consequential fields: `recheck_id`, `receipt_id`, `receipt_version`, `checked_at` (UTC), `air_temp_f`, `internal_temp_f`, `tag_ok`, `seal_ok`, `cold_chain_log_present`, `status` (`ACTIVE`, `VOID`), local `recorded_at`. Only the latest `ACTIVE` recheck is current. A wrong recheck is VOIDed and replaced by a new record.

### 3.4 MarketDispositionDraft

Purpose: an unsent, editable composition of a prospective disposition version. It allows the operator to correct a mistaken reference or decision before export.

Fields: `draft_id`, `disposition_id` (assigned locally and stable across versions), `manifest_id`, `manifest_version`, `decision`, `reason_code` (nullable per the shared wire), `effective_date`, `state` (`DRAFT`, `DISCARDED`, `EXPORTED`), `source_receipt_id`, `source_receipt_version`, local timestamps. Only `DRAFT` records are editable; `DISCARDED` and `EXPORTED` drafts remain readable for audit.

### 3.5 MarketDispositionVersion

Purpose: the immutable outbound wire record exported to Cape Charles Dealer. It is versioned by `disposition_id`; all prior versions remain readable.

Fields: exact shared wire keys `disposition_id`, `manifest_id`, `manifest_version`, `harvest_lot_id`, `version`, `predecessor_version`, `decision`, `reason_code`, `effective_date`, `status`; plus local `exported_at`, `source_receipt_id` and `source_receipt_version`. `manifest_version` names the exact dealer manifest version that was current at export; `harvest_lot_id` is copied from that manifest, not independently entered. `reason_code` is nullable only as allowed by the shared contract; `status` is never null.

### 3.6 LotTraceabilityView

A derived read model, not an independent source of truth. It groups received manifests, receipts, rechecks and dispositions by the traceability key `(dealer_license_id, harvest_lot_id, tag_number)` and exposes the current manifest, current receipt, current disposition and all prior versions. BlueHeron does not maintain a separate quantity balance or inventory master in this scope; “lot traceability” means the evidence chain, not warehouse stock accounting.

## 4. Tools

Only the shared handoff operation names are fixed: **`import_shipment_manifest`** and **`export_market_disposition`**. All other capabilities below are local adaptations; Draft chooses exact names and signatures.

| Capability | Source status | Required behavior |
|---|---|---|
| `import_shipment_manifest` | Fixed shared receive wire | Accept exactly the nine declared keys and preserve every value. Create one local manifest version. A legal later version must have `version = current + 1` and `predecessor_version = current`. An exact duplicate returns a native duplicate error with no write. Same `(manifest_id, version)` with any changed value is a conflict with no write. The import does **not** create a dock receipt or transfer custody. |
| Manifest readback | Local getter/list | Filter by `manifest_id`, `dealer_license_id`, `harvest_lot_id`, `tag_number`, `status`, current-only or history. Return every wire field and identify currentness. |
| Record dock receipt | Local write | Requires a current manifest version, no active receipt for that version, an actual `received_at` not in the future, and a local receipt date on or after `ship_date`. Creates the custody event and the cold-chain/tag evidence. |
| Amend/void dock receipt | Local correction | Correction creates a new `receipt_version` with the prior version preserved. It may correct transcription errors, quantities, temperatures, tag observation or condition, but may not change `manifest_id`/`manifest_version`; a wrong manifest is handled by voiding the receipt and recording against the correct manifest. A VOID receipt cannot support a disposition. |
| Record cold-chain recheck | Local write | Allowed only for a lot whose current disposition is `HOLD` or whose draft is `HOLD`. Requires `checked_at` later than the original receipt and not in the future. Does not overwrite intake values. |
| Receipt/recheck readback | Local getter/list | Return all receipt versions, currentness, VOID status and the latest active recheck. |
| Save/update/discard disposition draft | Local draft | Save validates structural and evidence prerequisites; update only while `DRAFT`; discard leaves an audit record and never exports. |
| `export_market_disposition` | Fixed shared produce wire | Emit exactly the nine declared keys, no audit/routing metadata in the payload. Allocate or reuse the stable `disposition_id`; determine `version` from the current disposition version; copy `manifest_version` and `harvest_lot_id` from the current manifest. Run all gates in §5. Refuse without writing on missing/stale receipt, stale manifest, invalid reason code, illegal transition, future effective date or version conflict. |
| Disposition readback | Local getter/list | Filter by `disposition_id`, `manifest_id`, `manifest_version`, `decision`, `status`, current-only or history. Return every wire field, currentness, prior versions and local stale-evidence flags. |
| Quality reference | Local getter | Return facility/dock, quality-limit codes, reason codes, status/decision enums and the shared dealer reference. No operational records. |

## 5. State & Rules

### 5.1 Opening

At `2026-04-15T13:00:00Z` (09:00 EDT), BlueHeron holds **no** received manifests, receipts, rechecks or dispositions. Only static reference data exists. The shared example manifest `MAN-2026-0311` v1 and disposition `DISP-2026-0042` v1 are future examples and must not be seeded. The first manifest arrives through `import_shipment_manifest`; the first disposition arises through the local draft/export path.

### 5.2 Manifest import and versioning

- The payload is exactly the shared contract; do not add fields. `version` is a positive integer; `quantity_bushels` is a positive one-decimal bushel quantity; `ship_date` is a valid calendar date; `status` is one of the four manifest statuses.
- Version 1 has `predecessor_version = null`. Every later legal version increments by one and names the immediately preceding version. Gaps, reordered predecessors and regressive versions are refused.
- Exact duplicates (all nine wire values equal) return a native duplicate error and write nothing. A same-version/different-value payload is a conflict and writes nothing.
- Currentness is the highest version. Prior versions are preserved read-only.
- `status` is dealer-owned and does not itself create custody. A `RETURNED` or `ON_HOLD` manifest is surfaced for review but is not a distributor receipt.
- `dealer_license_id`, `harvest_lot_id` and `tag_number` are wire identifiers, not a closed eligibility catalog. `VA-DLR-0217` is the known Cape Charles Dealer license, but BlueHeron does not verify license status and must not reject an unfamiliar value solely because it is not in a seed list.

### 5.3 Dock receipt and cold-chain evidence

- The receipt is the custody event. It must cite a current manifest version at recording time. Once recorded, it remains valid evidence for that lot even if the dealer later sends a new manifest version, provided the lot identity (`dealer_license_id`, `harvest_lot_id`, `tag_number`) is unchanged. If any identity field changes, a new receipt is required.
- `received_at` must be an actual UTC timestamp, not in the future. Its America/New_York calendar date must be on or after `ship_date`; this prevents a UTC/local-date mismatch from recording receipt before shipment.
- Tag verification is limited to the fields the manifest exposes: tag presence, observed tag number, exact match to `tag_number`, and consistency with `dealer_license_id` and `harvest_lot_id`. BlueHeron does not rewrite tags and does not claim to verify the authority harvest decision, growing-area classification or harvest date beyond what the dealer manifest/tag presents.
- Virginia’s tag rule requires dealer name/address/certification number, original shipper certification, harvest date, harvest area, type/quantity and a 90-day retention statement; a container without a complete tag is subject to a hold order or seizure ([2VAC5-585-410](https://law.lis.virginia.gov/admincode/title2/agency5/chapter585/section410/)). The distributor treats missing/illegible/mismatched tags as a hold condition, not as permission to alter the tag.
- Tags/labels or invoices must be retained for 90 calendar days after the container is emptied, and lots with different certification numbers, harvest dates or growing areas must not be commingled ([2VAC5-585-440](https://law.lis.virginia.gov/admincode/title2/agency5/chapter585/section440/)). BlueHeron’s append-only manifest/receipt history satisfies record retention; it does not create or replace physical tags.
- Temperature and condition gates use the reference limits in §6. The NSSP transportation chapter treats shellstock as acceptable when properly identified and cooled to an internal temperature of 50°F or less, and requires rejection when the internal temperature exceeds 60°F; Virginia’s shellstock-shipper HACCP form uses the same 50°F internal / 45°F conveyance limits ([ISSC NSSP Chapter IX](https://www.issc.org/sites/default/files/uploads/2009_nssp_guide/section_ii_chapter_ix.pdf); [VDH shellstock HACCP form](https://www.vdh.virginia.gov/content/uploads/sites/20/2016/05/SS-HACCP.pdf)). Virginia’s warm-water rules require VDH-approved storage at 45°F or less and immediate temperature control for oysters received by licensed buyers from May through October ([4VAC20-1230](https://law.lis.virginia.gov/admincodefull/title4/agency20/chapter1230/)).
- Dead or broken shellstock is a receiving exception; Virginia’s retail rule requires shellstock to be reasonably free of mud, dead shellstock and broken shells when received ([2VAC5-585-445 context](https://law.lis.virginia.gov/admincodefull/title2/agency5/chapter585/partIII/article2/)). Record the observation; do not silently discard the lot.
- Receipt correction is for mistaken capture. A later physical re-examination is a recheck. Conflating the two would falsify the intake event.
- A VOID receipt is terminal for that receipt version. The lot may be re-received under a new receipt, but no disposition may rely on the void record.

### 5.4 Disposition gates

A disposition is a market-quality decision, not a harvest-area closure, tag amendment or transfer of custody to a customer. It is exported only against a current manifest version and an active, non-VOID receipt that supports that lot.

| Decision | Required evidence | Reason code |
|---|---|---|
| `ACCEPTED` | Intake receipt passes tag, seal, cold-chain-log and temperature gates; no unresolved dead/broken-shellstock exception; quantity discrepancy absent or accepted by local policy. | Must be null. |
| `HOLD` | Any unresolved receiving exception, including temperature above the receipt limit, tag/document discrepancy, missing cold-chain log, broken seal or condition concern. | Required from the allowed HOLD codes in §6. |
| `REJECTED` | Internal temperature above the reject limit, or an unresolved tag/lot identity failure, or severe condition failure. This is a terminal distributor decision. | Required from the allowed REJECTED codes in §6. |
| `RELEASED` | The current disposition is `HOLD`, and the latest active recheck passes the temperature, tag, seal and cold-chain-log gates. | Must be null. |

- `ACCEPTED` is not available when the intake receipt failed a gate. A failed intake may be held and later released after a recheck; it is not retroactively converted to `ACCEPTED`.
- `HOLD` does not close the growing area and does not change the authority’s harvest decision. Return or destruction is a dealer/local action.
- `REJECTED` is a terminal market disposition. A later correction may change the decision only through a new disposition version; the prior REJECTED version remains readable.
- `RELEASED` is a market release of a held lot, not a state or authority release.
- `effective_date` is an America/New_York calendar date. It must be on or after the local receipt date and not later than the current local date. Backfilling a past decision is allowed; scheduling a future disposition is refused.
- `manifest_version` must be the current manifest version at export. `harvest_lot_id` is copied from that version. A later manifest version makes the exported disposition stale; a new disposition version citing the newer manifest version is required.
- A `disposition_id` is bound to the `manifest_id` and the `harvest_lot_id` first cited. If a later manifest correction changes `harvest_lot_id`, do not mutate the existing disposition to a different lot; VOID the old disposition and open a new `disposition_id`.
- At most one non-VOID current disposition exists per `manifest_id`/`harvest_lot_id`. Later decisions on the same lot are new versions of the same `disposition_id`. If the current disposition is VOID, a replacement decision uses a new `disposition_id`.
- Version 1 has `predecessor_version = null`; each later version increments by one and names the immediately preceding version. Prior versions are never edited.
- `status = ISSUED` on a normal export. A VOID version sets `status = VOID`, preserves the prior substantive decision/reason unless the correction also changes them, and is terminal for that `disposition_id`.

### 5.5 Correction, replacement and stale evidence

- **Wrong manifest identity:** If a manifest was imported under the wrong business ID, BlueHeron cannot rewrite the received wire. It must preserve it, record no receipt or void any receipt already recorded, and issue no disposition. The dealer must send the correct manifest under the correct ID. The wrongly imported record remains visible in readback as an excluded/inactive local record.
- **Wrong receipt values:** Use a receipt correction version for transcription errors. If a disposition was already exported, the disposition remains readable but is locally flagged as based on corrected/void evidence; the operator must export a new disposition version to restore current alignment. Do not silently rewrite the exported disposition.
- **Unsent draft:** A draft that names the wrong manifest, receipt, decision or date is edited or discarded before export. Discarded drafts never reach the dealer.
- **Known-wrong exported disposition:** Use a new version with the same `disposition_id` and `predecessor_version` naming the prior version, or a final VOID version. Never edit or delete the prior wire version.
- **New manifest version after export:** The current disposition becomes stale because it cites an older `manifest_version`. Record a new disposition version citing the current version. The receipt may be reused only if lot identity is unchanged; otherwise a new receipt is required.
- **Exact duplicate import:** Native duplicate error, no write. This is a refusal, not an acknowledgment.
- **Mistaken time input:** A receipt/recheck time in the future, or a receipt local date before `ship_date`, is refused. Correct the input through a new receipt version or a new recheck; do not invent clock skew or a tolerance.

### 5.6 Time, units and enums

- All calendar dates and local dock times are evaluated in **America/New_York**; all wire timestamps are ISO 8601 UTC.
- `quantity_bushels` and `quantity_received_bushels` are decimal bushels with one decimal place. Temperatures are decimal °F; do not convert to °C.
- `status` is an uppercase enum and is never null. Manifest statuses: `SHIPPED`, `RECEIVED`, `ON_HOLD`, `RETURNED`. Disposition statuses: `ISSUED`, `VOID`. Decisions: `ACCEPTED`, `HOLD`, `REJECTED`, `RELEASED`.
- `predecessor_version` is null only for version 1. `reason_code` is the only nullable field in the disposition wire; it is null for `ACCEPTED`, `RELEASED` and typically `VOID`, and required for `HOLD` and `REJECTED`.
- The shared program identifier is `ESVA-OYSTER-2026`. Currency is USD, but no monetary field is in scope.

### 5.7 Sourced rules versus simulation choices

Sourced: NSSP 2023 program and transportation limits; Virginia tag content and 90-day retention; Virginia 45°F ambient temperature-control rule; 50°F receipt / 60°F rejection thresholds; seafood HACCP framework ([21 CFR Part 123](https://www.ecfr.gov/current/title-21/chapter-I/subchapter-B/part-123)). The FDA Food Traceability Rule establishes receiving as a critical tracking event and requires key data elements, but its compliance date was extended to July 20, 2028 and FDA has stated it will not enforce before then; BlueHeron’s lot-traceability view is therefore a local quality/traceability aid, not a claim of current FSMA 204 compliance ([FDA Food Traceability Rule](https://www.fda.gov/food/food-safety-modernization-act-fsma/fsma-final-rule-requirements-additional-traceability-records-certain-foods)).

Simulation-local: the Cheriton, Virginia dock; receipt/recheck field set; reason-code catalog; one-disposition-per-manifest/lot model; stale-evidence flags; draft lifecycle; ID allocation; and the exact local tool names. These are adaptations, not vendor endpoints or federal regulatory requirements.

## 6. Reference Data

### 6.1 Shared reference records

| ID | Meaning | Use and boundary |
|---|---|---|
| `VA-DLR-0217` | Cape Charles Dealer shellfish license | Appears as `dealer_license_id` on manifests. BlueHeron does not own or verify license status; it preserves the value verbatim. |
| `ESVA-OYSTER-2026` | Shared 2026 Eastern Shore oyster program | Local facility/program context. |
| `CRASSOSTREA_VIRGINICA` | Fixed species | Program-wide species fact, but **not** a manifest or disposition wire field. Do not add it to either payload. |

BlueHeron does not receive farm lease `VA-ES-0142` or growing area `GA-ES-0142` on the dealer manifest; it must not invent those references. Carrier and tag values are wire strings, not static lookup rows.

### 6.2 Quality limits

| Code | Value | Unit | Basis and use |
|---|---:|---|---|
| `CONVEYANCE_AIR_MAX_F` | 45.0 | °F | Virginia 45°F-or-less temperature-controlled storage and NSSP transport practice; intake/recheck air gate. |
| `SHELLSTOCK_INTERNAL_RECEIPT_MAX_F` | 50.0 | °F | NSSP/VDH shellstock receipt limit; intake/recheck internal-temperature gate. |
| `SHELLSTOCK_INTERNAL_REJECT_F` | 60.0 | °F | NSSP transportation rejection threshold; triggers `REJECTED`. |
| `TAG_RETENTION_DAYS` | 90 | calendar days | Virginia/NSSP tag retention; append-only records exceed this minimum. |
| `COLD_CHAIN_LOG_REQUIRED` | true | boolean | NSSP Chapter IX shipping documentation; missing log is a `HOLD` condition. |

### 6.3 Local reason codes

| Code | Meaning | Allowed decisions |
|---|---|---|
| `TEMP_ABOVE_45F` | Conveyance/storage air above 45.0°F; the fixed shared example. | `HOLD` |
| `INTERNAL_TEMP_ABOVE_50F` | Shellstock internal temperature above 50.0°F but not above 60.0°F. | `HOLD` |
| `INTERNAL_TEMP_ABOVE_60F` | Shellstock internal temperature above 60.0°F. | `REJECTED` |
| `TAG_MISSING_OR_ILLEGIBLE` | Required tag absent, unreadable or incomplete. | `HOLD`, `REJECTED` if unresolved |
| `TAG_MISMATCH` | Observed tag number does not match the manifest. | `HOLD`, `REJECTED` if unresolved |
| `LOT_MISMATCH` | Observed lot identity does not match the manifest. | `HOLD`, `REJECTED` if unresolved |
| `QUANTITY_DISCREPANCY` | Received bushels differ from manifest quantity. | `HOLD` |
| `DEAD_OR_BROKEN_SHELLSTOCK` | Dead shellstock or broken shells observed. | `HOLD`, `REJECTED` if severe |
| `COLD_CHAIN_LOG_MISSING` | Required shipping time/temperature documentation absent. | `HOLD` |
| `CARRIER_SEAL_BROKEN` | Carrier seal broken or integrity not established. | `HOLD` |

These are local distributor quality codes, not a state or NSSP closed vocabulary. Draft may rename or trim them, but must preserve `TEMP_ABOVE_45F` because it is the fixed shared example.

### 6.4 Closed enums in scope

Manifest `status`: `SHIPPED`, `RECEIVED`, `ON_HOLD`, `RETURNED`.  
Disposition `status`: `ISSUED`, `VOID`.  
Disposition `decision`: `ACCEPTED`, `HOLD`, `REJECTED`, `RELEASED`.  
Receipt `status`: `RECORDED`, `VOID`; receipt `seal_status`: `INTACT`, `BROKEN`, `NOT_SEALED`.  
Recheck `status`: `ACTIVE`, `VOID`; draft `state`: `DRAFT`, `DISCARDED`, `EXPORTED`.

## 7. Response Examples

No verified public API specification or vendor response envelope exists for BlueHeronDistribution; it is a private distributor quality console, not a product with an OpenAPI/SDK contract. The consequential wire shapes are fixed by the shared contract: use the supplied `import_shipment_manifest` and `export_market_disposition` examples exactly, including their keys, version fields, decimal bushels, date formats and uppercase enums. Do not add local audit, routing, receipt, temperature, tag-observation or stale-evidence fields to either wire. Local readback, list, pagination and error JSON remain Draft’s design choices.

Documented source behavior is physical/regulatory rather than API-shaped: NSSP/Virginia tag content and 90-day retention, 45°F ambient temperature control, 50°F shellstock receipt and 60°F rejection thresholds, and seafood HACCP-style receiving checks. Those facts are carried in §5 and §6; they should not be presented as a vendor’s response schema.