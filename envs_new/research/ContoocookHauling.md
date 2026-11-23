1. **Direction**

**ContoocookHauling** — the signed-in dispatch supervisor’s console for Contoocook Log Transport (`HAUL-0009`) on the 42.5-acre Cold Brook Tract 7 pay-as-cut sale. It fills the transport-custody and mill-scale reconciliation gap between North Branch Logging’s load tickets and Kearsarge Sawmill’s scale tickets; no existing environment owns the hauler’s fleet assignment, landing pickup custody, outbound delivery confirmation, or scale-ticket variance findings.

2. **Overview**

ContoocookHauling is a single-operator log-transport dispatch workspace. The supervisor imports a logger’s versioned load ticket, assigns an active truck/trailer/driver, records pickup custody at the landing, exports a versioned delivery confirmation to Kearsarge Sawmill, then imports the mill’s versioned scale ticket and reconciles declared versus scaled volume, weight and disposition. The scope is sale `TS-2026-014`, tract `MR-07`, logger `LOG-0018`, hauler `HAUL-0009`, mill `MILL-0003`, during the 2026-06-15 through 2026-08-31 harvest window. It does not own the harvest work order, town intent/decision, logger production reports, timber title, mill scale measurement or grading, settlement, payment, or invoicing.  

No public API specification for a log-hauling dispatch product was verified. The authoritative wire contract is the supplied ColdBrookTimber handoff contract; the workflow is corroborated by real forestry trip-ticket/scale-ticket practice such as Trimble CFXchange (load transactions, mobile trip ticketing, log load and scale information, contract reconciliation) and Waldo (digital trip tickets created by truckers at pickup, scale-slip scanning, trip/scale reconciliation) (https://www.trimble.com/en/products/forestry/cfxchange; https://www.waldologs.com/forestry/mills). The HVI reconciliation guide corroborates the four-record match — load/dispatch ticket, scale record, delivery receipt and hauler invoice — and the gross/tare/net distinction, but it is industry guidance, not a vendor API for this member (https://heavyvehicleinspection.com/industries/forestry/load-ticket-and-scale-reconciliation-for-log-haul).  

Opening is `2026-06-15T11:00:00Z`. The hauler holds reference and fleet records only: no load tickets, delivery confirmations, or scale tickets exist. The illustrative `LT-2026-0001`, `DEL-2026-0001`, `ST-2026-0042` and later production/settlement wires are future examples, not opening records. Meaningful exclusions: no town road permit/bond, no overweight permit, no timber-tax report of cut, no settlement/payment/invoice, no harvest-completion declaration, and no direct peer database writes.

3. **Entities**

- **LoadTicketVersion** — peer-owned by North Branch Logging; imported verbatim. Every received version of the load-ticket wire: `load_ticket_id`, `ticket_version`, `sale_id`, `tract_id`, `logger_id`, `hauler_id`, `mill_id`, `species_code`, `product_code`, `volume_bf` (integer board feet, International 1/4-inch rule), `loaded_at` (ISO 8601 UTC), `load_status` (`LOADED` or `VOID`). Current = highest `ticket_version`. The wire has no truck, driver, landowner, town, grade, weight, seal, or work-order reference. The load ticket transfers physical custody to the hauler at the landing; it is the hauler’s only inbound demand/custody record and the source of the delivery confirmation’s volume, species, product and party values (supplied ecosystem contract).

- **HaulAssignment** — local dispatch record binding one current load-ticket version to one `truck_id`, `trailer_id` and `driver_id`. Fields: local `assignment_id`, `load_ticket_id`, `ticket_version`, `truck_id`, `trailer_id`, `driver_id`, `assigned_at`, status (`ACTIVE`/`CANCELLED`), `cancelled_at`, `cancel_reason`. Not a wire. It authorizes pickup and prevents the same truck/driver/trailer from being committed to overlapping hauls. A load should have one active assignment; reassignment is allowed only before pickup.

- **PickupCustody** — local evidence that the hauler took physical custody at the landing. Fields: local `custody_id`, `assignment_id`, `load_ticket_id`, `ticket_version` (the version current at pickup), `picked_up_at` (UTC), `seal_number` (string or null), truck/trailer/driver snapshot, status/currentness, `recorded_at`, correction/supersession metadata. Not a wire. It is the prerequisite for a delivery confirmation and is correctable only before a delivery confirmation is exported; after export, a changed pickup fact must flow through a new delivery version.

- **DeliveryConfirmation** — hauler-owned, versioned outbound wire to Kearsarge Sawmill. Exact wire fields: `delivery_id`, `delivery_version`, `load_ticket_id`, `load_ticket_version`, `sale_id`, `tract_id`, `logger_id`, `hauler_id`, `mill_id`, `species_code`, `product_code`, `volume_bf` (integer), `weight_tons` (decimal US short tons, one decimal), `seal_number` (string or null), `delivered_at` (UTC), `custody_status` (`DELIVERED`, `REJECTED`, or `SHORT`). Current = highest exported `delivery_version` for that `delivery_id`; unsent drafts are local and not current; a correction is a new version of the same `delivery_id`. The delivery confirmation transfers custody to the mill at the scale house, but it is not proof of title or payment.

- **ScaleTicketVersion** — peer-owned by Kearsarge Sawmill; imported verbatim. Exact wire fields: `scale_ticket_id`, `scale_version`, `delivery_id`, `delivery_version`, `load_ticket_id`, `load_ticket_version`, `sale_id`, `tract_id`, `logger_id`, `hauler_id`, `mill_id`, `species_code`, `product_code`, `scale_volume_bf` (integer), `weight_tons` (one decimal), `grade_code` (`F1`, `F2`, `F3`, or `PULP`), `disposition` (`ACCEPTED`, `DOWNGRADED`, or `REJECTED`), `rejection_reason` (null unless `REJECTED` or `DOWNGRADED`), `scaled_at` (UTC). Current = highest `scale_version`. It is an authoritative measurement, not proof of payment or title.

- **ReconciliationFinding** — local derived comparison of one delivery-confirmation version with the current scale-ticket version for the same load/delivery. Fields: local `finding_id`, `delivery_id`/`delivery_version`, `scale_ticket_id`/`scale_version`, `load_ticket_id`/`load_ticket_version`, declared and scaled `volume_bf`, declared and scaled `weight_tons`, volume/weight variance, species/product match, `grade_code`, `disposition`, `rejection_reason`, flags (`MISSING_SCALE`, `STALE_DELIVERY_VERSION`, `VOLUME_VARIANCE`, `WEIGHT_VARIANCE`, `SPECIES_MISMATCH`, `PRODUCT_MISMATCH`, `DOWNGRADED`, `REJECTED`, `DUPLICATE_SCALE`), `created_at`, `is_stale`, `stale_reasons`. Not a wire; never asserts payment, title, or harvest completion.

- **Truck**, **Trailer**, **Driver** — local reference records used for dispatch eligibility. Truck: `truck_id`, `plate`, description/configuration, `active`, optional local payload/weight attribute. Trailer: `trailer_id`, `plate`, `trailer_type` (e.g., log pole), `active`. Driver: `driver_id`, `name`, `cdl_class`, `cdl_expires_on` (calendar date), `active`/duty status. These IDs and attributes are simulator-local; the shared contract fixes only `hauler_id = HAUL-0009`.

- **MillReference** — local reference for `MILL-0003` / Kearsarge Sawmill: name, `America/New_York` time zone, scale-house/contact information, and the accepted destination scope. Used to validate that a load ticket and delivery confirmation name the correct mill.

- **SaleReference** — local reference copy of shared facts, not an owned sale record: `sale_id` `TS-2026-014` (Cold Brook Tract 7 Timber Sale), `tract_id` `MR-07` (Cold Brook Tract 7), `landowner_id` `OWN-0042` (Maple Ridge Land Trust), `logger_id` `LOG-0018` (North Branch Logging LLC), `hauler_id` `HAUL-0009` (Contoocook Log Transport), `mill_id` `MILL-0003` (Kearsarge Sawmill), `town_id` `TOWN-MAPLE-RIDGE` (Town of Maple Ridge Assessing Office), `acres` 42.5, `harvest_start_date` 2026-06-15, `harvest_end_date` 2026-08-31, authorized species `[SPF, HEM, HWD]`, authorized products `[SAWLOG, PULP]`, `currency` USD, and a local landing/origin description. Used only to validate load-ticket scope; the hauler does not own or mutate the sale.

- **Optional local WeighScale** — if the hauler records its own delivered weight, a local scale reference (`scale_id`, location, capacity, last calibration date) can make the source auditable. It is outside the wire; the mill’s scale remains authoritative.

4. **Tools**

The three handoff operations are fixed by the ecosystem contract and use `payload_path: []` — the whole return/payload is the wire object, not a nested envelope:

- **`import_load_ticket`** — receive the exact North Branch Logging load-ticket wire as flat top-level parameters. Effect: immutable receipt, current by highest `ticket_version`, queued for dispatch. Operation-specific exceptions: exact duplicate `load_ticket_id` + `ticket_version` returns a native error with no write; same ID/version with different values is an immutability conflict; wrong hauler/sale/tract/logger/mill, unauthorized species/product, invalid enum/unit/time, or a `VOID` version arriving after recorded pickup is refused. No edit/delete.

- **`export_delivery_confirmation`** — produce the exact Contoocook Hauling to Kearsarge Sawmill delivery-confirmation wire. Effect: sends the current unsent delivery draft/version; returns the wire object with all fixed keys. Operation-specific exceptions: no active pickup custody; `delivered_at` earlier than pickup; invalid one-decimal weight; seal mismatch; current load-ticket version missing, superseded, or `VOID`; wrong parties/mill; or an already-exported version for a different physical delivery event. Corrections are new versions, not edits.

- **`import_scale_ticket`** — receive the exact Kearsarge Sawmill scale-ticket wire as flat top-level parameters. Effect: immutable receipt, current by highest `scale_version`, available for reconciliation. Operation-specific exceptions: no matching exported delivery confirmation, wrong hauler, malformed `disposition`/`rejection_reason` combination, `scaled_at` earlier than the delivery’s `delivered_at`, or exact duplicate. A scale ticket citing a superseded delivery/load version is accepted and flagged stale; it is still peer evidence.

Local operations needed to complete the workflow (Draft chooses names/signatures/envelopes):

- **Dispatch assignment / cancellation** — bind a current `LOADED` load ticket to an active truck, trailer and qualified driver; prevent double-booking; cancel or reassign before pickup. No wire. Refuse non-current/`VOID` tickets, inactive or over-booked resources, and any load already picked up or delivered.

- **Pickup-custody record / correction** — record the actual landing pickup after assignment, UTC and not before `loaded_at`; capture optional `seal_number` and the resource snapshot. Correct before a delivery draft/export, retaining the prior local version. No wire. Refuse pickup without an active assignment, pickup before loading, a ticket no longer current `LOADED`, or pickup after delivery.

- **Delivery draft / discard / correction** — create the first delivery draft from pickup custody, update or discard it before export, and prepare a later version after export. The draft must copy the current load ticket’s `volume_bf`, species, product and party fields, and add the hauler’s `delivered_at`, `weight_tons`, `seal_number` and `custody_status`. Discarding an unsent draft produces no wire and does not consume a sent version. A sent correction uses a new `delivery_version`; the affected mill must receive it.

- **Reconciliation** — match a delivery confirmation to its current scale ticket, compute declared-versus-scaled volume/weight variance, and flag missing, stale, mismatched, downgraded or rejected evidence. Create/read a local finding. Re-running after a correction creates a new finding; prior findings remain audit. No payment/title/settlement output.

- **Readback/discovery** — list/read load tickets, assignments, pickup custody, delivery confirmations (drafts and exported versions), scale tickets, findings and reference data. Filters should include business ID/version, status, and relevant date range. Readback must retain every received/exported wire value, including nulls, and expose currentness and predecessor metadata outside the wire. Local database IDs may differ and must not replace the shared business keys.

**Excluded capabilities:** no load-ticket creation, no work-order or town-decision authoring, no scale measurement/grading, no settlement/payment/invoice, no harvest-production reporting, no title transfer, no direct peer database writes, and no automatic integration. Only the two peer wires enter and the one delivery wire leaves.

5. **State & Rules**

### Currentness and versioning

For each business ID, the highest version number is current; every prior version remains auditable. This applies to `load_ticket_id` + `ticket_version`, `delivery_id` + `delivery_version`, and `scale_ticket_id` + `scale_version` (supplied contract). The predecessor is the immediately lower version of the same business ID. The hauler stores exact received wire values and never edits a peer’s load or scale ticket.

- Exact duplicate import: native error, no write. Same business ID/version with different values: immutable conflict, no write. A lower/equal version does not become current; if unseen, it may be retained as audit history. A later version may arrive out of order; retain it and flag a missing predecessor, but currentness still follows the highest version.
- A correction that changes a measurement preserves the original event time unless the event time itself was wrong. A wrong event time, subject, or location requires a new version that retires the prior contribution while retaining it for audit; the affected peer must receive the new version. Local changes never silently update a peer.
- Unsent drafts may be discarded. Sent delivery confirmations are corrected only by a new version. The supplied delivery-confirmation enum has no `VOID` value; do not invent one. A true “this delivery never happened” void is therefore not representable on this wire — a known contract limitation for Draft, not permission to extend the enum.

### Scope and authority

- This member handles only sale `TS-2026-014`, tract `MR-07`, logger `LOG-0018`, hauler `HAUL-0009`, mill `MILL-0003`, town `TOWN-MAPLE-RIDGE`. A load or scale ticket naming another hauler/sale/tract/logger/mill is not this hauler’s record and is refused. Species must be one of `SPF`, `HEM`, `HWD`; product one of `SAWLOG`, `PULP` — the sets authorized by `WO-2026-014` v1. `WP` and `VENEER` exist in the shared lookup catalogue but are not authorized for this sale; the catalogue is not an eligibility list. `grade_code` is scale-ticket-only.
- The town intent/decision and the forester’s work order are outside this environment. The load-ticket wire carries no work-order, intent, or decision reference. The hauler must not invent one or gate on authority it never receives; the authority chain remains with ColdBrookForestry and NorthBranchLogging. This is a scope boundary, not a claim that the hauler has no real-world due diligence. NH’s intent-to-cut and report-of-cut process (RSA 79:10 / 79:11) is a landowner/town process; it does not make the hauler the permit applicant or timber-tax filer (Town of Dover, NH, https://dover.nh.gov/government/city-operations/finance/tax-assessment/applications/timber-excavation/).
- The hauler does not own timber title. Title passes to the mill only when the mill accepts the load and issues a scale ticket. The delivery confirmation is custody evidence, not title. Scale acceptance is not proof of payment; settlement is a payment obligation, not proof of payment. This member has no settlement/payment/invoice tools and must not assert payment.

### Time, units and event chain

- Wire timestamps `loaded_at`, `delivered_at`, and `scaled_at` are ISO 8601 UTC. Calendar dates are evaluated in `America/New_York`; the harvest window 2026-06-15 through 2026-08-31 is checked on the local calendar date of `loaded_at`, not `delivered_at`. Opening `2026-06-15T11:00:00Z` is 07:00 EDT.
- For one physical load: `loaded_at` ≤ `picked_up_at` ≤ `delivered_at` ≤ `scaled_at`. A delivery cannot be exported before pickup; a scale ticket cannot be reconciled before delivery. A correction that breaks this chain is refused or flagged, and the hauler must not silently accept a peer event that contradicts recorded custody.
- `volume_bf` / `scale_volume_bf` are integer board feet under the International 1/4-inch rule (USDA Forest Service Handbook 2409.11, https://www.usda.gov/sites/default/files/guidance-documents/ForestService.Handbook%202409.11%2070%20Use%20of%20International%20Log%20Rules.pdf). `weight_tons` are decimal US short tons to one decimal place. No amount_usd fields exist in this member’s wires; no acres except the shared sale reference. `seal_number` is null when no seal is applied. `rejection_reason` is null unless disposition is `REJECTED` or `DOWNGRADED`.
- Do not convert board feet to tons or tons to board feet. The load ticket carries volume but no weight; the hauler’s `weight_tons` must be an independent declared/measured weight, and the mill’s `scale_ticket.weight_tons` is authoritative. The contract does not define the hauler’s weight source; it is a local choice (platform or on-board scale) and should be labeled as such. Do not convert International 1/4 to another log rule or short tons to metric tonnes.

### Custody, assignment and pickup

- The logger’s load ticket transfers physical custody to the hauler at the landing; the hauler’s delivery confirmation transfers custody to the mill at the scale house. The hauler’s assignment and pickup records are local evidence; they do not alter either peer wire.
- Assign only a current `LOADED` load ticket. The assignment binds the exact `ticket_version`. A load should have one active assignment; a truck, trailer, or driver should not be committed to overlapping hauls. Reassign/cancel only before pickup. After pickup, correct pickup custody or issue a new delivery version; do not rewrite the assignment as if the original dispatch never happened.
- Pickup is the physical landing event at/after `loaded_at`. The `ticket_version` current at pickup is retained as audit evidence even if the logger later corrects the load. If a later load version changes volume/species/product, the delivery must cite the current version and the hauler should flag `LOAD_VERSION_CHANGED_AFTER_PICKUP` for review. If a later version changes the hauler, mill, sale or tract, the hauler must not deliver under the old record; treat it as a subject/location change and stop.
- A `VOID` load version before pickup cancels the haul: no assignment may remain active and no delivery may be exported. A `VOID` version arriving after recorded pickup contradicts the custody event and is refused; the logger must correct with a new `LOADED` version, not a void. This applies the shared “void only before the next custody event” rule to the hauler’s evidence.

### Delivery confirmation

- A first delivery version can be prepared only from active pickup custody. It cites the current load-ticket version and copies `volume_bf`, `species_code`, `product_code`, `sale_id`, `tract_id`, `logger_id`, `hauler_id` and `mill_id` from that load ticket. It records `delivered_at` (not before pickup), the hauler’s `weight_tons`, `seal_number` (same as pickup or null), and `custody_status`.
- `DELIVERED` means the load was handed over at the scale house; `REJECTED` means the mill refused the load/custody at the scale house; `SHORT` means custody was handed over short. The wire has no reason field, so any explanation is local. A `REJECTED` custody status does not itself pass title; the mill’s scale-ticket `disposition` controls acceptance.
- Update or discard a delivery draft before export. After export, corrections use a new `delivery_version`; the original remains. Preserve the original `delivered_at` unless the event time itself was wrong. If the load ticket is corrected after export, issue a new delivery version citing the current load version and ensure the mill receives it. If a corrected `delivered_at` becomes later than the mill’s `scaled_at`, the scale ticket is temporally inconsistent; flag it and require a mill correction. The delivery wire has no `VOID` status; do not add one.
- A `custody_status = REJECTED` or `SHORT` delivery may still receive a scale ticket. Reconciliation must compare the current delivery to the current scale ticket and flag any apparent inconsistency, rather than assuming that custody status and mill disposition must match.

### Scale-ticket intake

- Accept only a scale ticket that references a delivery confirmation this hauler exported. Validate `delivery_id`/`delivery_version`, `load_ticket_id`/`load_ticket_version`, parties, species and product. A scale ticket for an unknown delivery, another hauler, or a load this hauler never delivered is refused; a scale ticket citing a superseded delivery/load version is retained and flagged `STALE_DELIVERY_VERSION`.
- `disposition = ACCEPTED` requires `rejection_reason = null`; `DOWNGRADED` or `REJECTED` requires a non-null reason. `grade_code` must be `F1`, `F2`, `F3`, or `PULP`. `scale_volume_bf` is an integer, `weight_tons` one decimal, and `scaled_at` UTC not earlier than the delivery’s `delivered_at`.
- A later `scale_version` supersedes lower versions. A correction to a measurement preserves `scaled_at` unless the event time was wrong. A voided scale ticket is a mill/settlement event; the supplied scale wire has no void status, so the hauler treats the highest version as current and flags a later correction when received. Do not invent a `VOID` disposition. How the mill communicates a void without a new version is an unresolved peer-wire limitation.

### Reconciliation

- Model the hauler’s unit as one load ticket → one delivery confirmation → one current scale ticket. A second `scale_ticket_id` for the same delivery is an exception/duplicate flag; a delivered load with no scale ticket is `MISSING_SCALE`. A split load with multiple scale tickets is not represented by this contract and should not be invented silently.
- Compare declared `volume_bf` with `scale_volume_bf`, declared `weight_tons` with the scale ticket’s `weight_tons`, and species/product. Report variance values (and, if Draft chooses, percentages) and disposition flags. No variance tolerance is fixed by the shared contract; any tolerance is a local threshold and must be labeled. A variance is not proof of fraud or a reason to withhold payment.
- A finding is a local derived snapshot. It never writes to the mill or logger. It becomes stale when the delivery or scale ticket is superseded, or when a load-ticket correction changes the delivery. Re-running creates a new finding; prior findings remain audit. A scale ticket is an authoritative measurement, not proof of payment; a settlement is a payment obligation, not proof of payment. This member does not assert either.

### Corrections and retirement

- Wrong truck/driver/trailer before pickup: cancel and reassign. After pickup: correct pickup custody before delivery export; after export, a changed wire fact requires a new delivery version.
- Wrong load ticket/version: import the logger’s new version; rebind the assignment before pickup; refresh the delivery before export; after export, issue a new delivery version citing the new load version. If the new version is `VOID` or changes the hauler/mill/sale/tract, stop and do not deliver under the old record.
- Wrong delivery time/weight/seal/status: update the draft before export; after export, a new version, preserving the original event time unless it was wrong. The mill must receive the new version; scale tickets citing the old delivery version are flagged stale. A delivery that never happened should not be exported; because the wire has no `VOID` custody status, a mistaken export has no clean “never happened” representation — coordinate a corrected version with the mill rather than inventing an enum.
- Wrong scale ticket reference/value: the hauler cannot edit it. Import the mill’s new version; mark prior findings stale; do not create a local scale ticket. A wrong `scale_ticket_id` reference is refused if it does not match a delivery this hauler exported.
- Unsent drafts: discard; no wire and no sent version consumed. Sent records: new version only; no silent edits. A known-wrong unsent record must not be exported; a sent wrong original needs a replacement version or the peer’s native withdrawal/void where the wire supports it.

### Opening, future records and unknowns

- Opening `2026-06-15T11:00:00Z`: reference/fleet data only. No load tickets, delivery confirmations, or scale tickets. `WO-2026-014` v1 is in North Branch Logging’s inbox, not here. The illustrative `LT-2026-0001` (`loaded_at` 2026-06-18T12:30:00Z), `DEL-2026-0001` (16:00Z) and `ST-2026-0042` (16:05Z) are future examples; do not seed them. The first import must occur after the load’s `loaded_at`; do not treat future events as already occurred. Draft chooses the clock/advance mechanics.
- The harvest-window end 2026-08-31 is a future reference attribute, not an expiry action. Whether an out-of-window `loaded_at` is refused or merely flagged is a local policy; the hauler is not the town permitting authority. Do not add a town decision or work-order gate.
- Unknowns to leave to Draft: the hauler’s weight source (platform vs on-board scale); whether a scale reference is seeded; whether a rejected load can be re-delivered under the same `delivery_id` or needs a new delivery; how the mill communicates a scale-ticket void without a new version; exact local double-booking/qualification rules, variance tolerances and pagination. These are local design choices, not vendor or contract facts.

6. **Reference Data**

**Shared sale/party reference** (one stable row; use the exact shared IDs and names):

- `sale_id` `TS-2026-014` — Cold Brook Tract 7 Timber Sale; `tract_id` `MR-07` — Cold Brook Tract 7; `landowner_id` `OWN-0042` — Maple Ridge Land Trust; `logger_id` `LOG-0018` — North Branch Logging LLC; `hauler_id` `HAUL-0009` — Contoocook Log Transport; `mill_id` `MILL-0003` — Kearsarge Sawmill; `town_id` `TOWN-MAPLE-RIDGE` — Town of Maple Ridge Assessing Office; `acres` 42.5; `harvest_start_date` 2026-06-15; `harvest_end_date` 2026-08-31; authorized species `SPF`, `HEM`, `HWD`; authorized products `SAWLOG`, `PULP`; `currency` USD. This row is used by load-ticket scope validation and mill destination validation. It is a local reference copy, not an owned sale record.

**Closed lookup codes** (shared catalogues; only the authorized subset is eligible for this sale):

| Species code | Meaning |
|---|---|
| SPF | spruce-pine-fir |
| HEM | eastern hemlock |
| HWD | hardwood |
| WP | white pine (catalogue only; not authorized by WO-2026-014 v1) |

| Product code | Meaning |
|---|---|
| SAWLOG | sawlog |
| PULP | pulpwood |
| VENEER | veneer (catalogue only; not authorized by WO-2026-014 v1) |

| Grade code | Meaning |
|---|---|
| F1 | grade F1 |
| F2 | grade F2 |
| F3 | grade F3 |
| PULP | pulp grade |

These are used by load-ticket import (species/product), scale-ticket readback (grade), and reconciliation matching. The hauler must not add codes or treat the full catalogue as authorization.

**Mill reference:** `MILL-0003` — Kearsarge Sawmill; `America/New_York`; scale-house destination; accepted scope limited to this sale/tract. Used to validate `mill_id` on load and delivery wires.

**Local fleet reference — representative seed, not exhaustive** (Draft may seed additional active rows; every assignment must use a seeded active row):

| Record | Representative entries | Use |
|---|---|---|
| Truck | `T-101`, `T-102`, `T-103`; active; local plate/configuration | Assignment eligibility |
| Trailer | `TR-21`, `TR-22`; log-pole type; active | Assignment eligibility |
| Driver | `D-07` Marcus Hale, CDL A, expires 2028-04-30; `D-08` Elena Pratt, CDL A, expires 2027-11-15; active | Assignment eligibility |

These are simulator-local operational records, not shared business identities. A future wire’s truck/driver values do not create reference rows. The hauler does not receive the logger’s work order or the town decision, so neither is a reference table here; do not seed a stale work-order authority record.

7. **Response Examples**

No public API/OpenAPI/SDK response shape was verified for a log-hauling dispatch product, and no named vendor/version is assigned to Contoocook Hauling. The authoritative response shapes are the supplied ColdBrookTimber handoff payloads; do not add a vendor envelope, pagination wrapper or local metadata inside them. In particular:

- The inbound load ticket must be stored exactly as the supplied `NorthBranchLogging → ContoocookHauling` payload (`payload_path: []`), including `ticket_version`, `load_status`, integer `volume_bf`, UTC `loaded_at`, and the fixed party/scope keys.
- The outbound delivery confirmation must be exactly the supplied `ContoocookHauling → KearsargeSawmill` payload (`payload_path: []`), including `delivery_version`, `load_ticket_version`, one-decimal `weight_tons`, nullable `seal_number`, UTC `delivered_at`, and the `custody_status` enum. See the contract’s `DEL-2026-0001` v1 example; it is illustrative, not an opening record.
- The inbound scale ticket must be stored exactly as the supplied `KearsargeSawmill → ContoocookHauling` payload (`payload_path: []`), including `scale_version`, `delivery_version`, `load_ticket_version`, `scale_volume_bf`, one-decimal `weight_tons`, `grade_code`, `disposition`, nullable `rejection_reason`, and UTC `scaled_at`. See the contract’s `ST-2026-0042` v1 example.
- The contract’s example values are coherent for a later fresh case: `LT-2026-0001` v1 declares 4,200 bf SPF SAWLOG; `DEL-2026-0001` v1 declares the same volume, 24.8 short tons and seal `SEAL-8842`; `ST-2026-0042` v1 measures 4,120 bf and 24.6 tons, grade `F2`, disposition `ACCEPTED`, `rejection_reason` null. A reconciliation finding should show the 80 bf / 0.2 ton variance and must not assert payment. Do not pre-create these as opening records.
- Local readback/list/pagination/error envelopes are Draft’s choice. They should return every wire value exactly, including nulls and the fixed keys, plus local metadata such as `received_at`, `exported_at`, `is_current`, `predecessor_version` and draft status outside the wire. Exact duplicate/immutability errors are native simulator errors, not vendor JSON; no source error envelope exists.

**Evidence limitations:** Trimble CFXchange, Waldo, TRACT and HVI are real forestry/transport products or industry guidance corroborating digital trip tickets, scale-slip capture, load/scale matching and reconciliation; they are not the source API for this member. USDA Forest Service scaling guidance establishes that scaling determines gross/net volume and may be expressed in board feet or tons (https://www.fs.fed.us/forestmanagement/products/measurement/scaling/index.shtml); the International 1/4-inch rule is fixed by the shared contract and USDA Handbook 2409.11. NH RSA 79:10/79:11 context supports the town/landowner intent and report-of-cut process, not a hauler permit. The unresolved items are the delivery-confirmation void representation (no `VOID` in `custody_status`) and the scale-ticket void representation (no void status in the scale wire); Draft should preserve these as documented limitations rather than extending either wire.