## 1. Direction

**SentinelArmored** — the dispatch supervisor's console for an armored cash-in-transit carrier in the Saginaw Valley (MI) 2026 fall currency cycle. It fills the custody-leg gap between the bank's treasury desk, the cash-center vault and the ATM operator: it is the only member that holds truck/guard assignment and signed pickup-and-delivery custody for sealed currency shipments and branch deposit bags.

## 2. Overview

The signed-in operator is Sentinel Armored Transport's dispatch supervisor. Two connected workflows run on it: (a) **vault dispatch leg** — import a cash-center dispatch order, assign truck and guards, record pickup at VLT-SAG-01 against the dispatch version and seal, record destination receipt, and export a versioned delivery confirmation to whichever peer owns the destination (SaginawCommerce for BRANCH, MeridianATM for ATM); (b) **deposit leg** — import a bank deposit pickup request, assign a run, record branch pickup of sealed bags, and export a versioned deposit delivery to SaginawCashCenter.

**Source-product limitation (material).** No armored carrier (Brink's, Loomis, GardaWorld, regional carriers) publishes a public API specification, OpenAPI document or SDK for dispatch/custody confirmation; their public web presence is service marketing. There is therefore **no verified vendor contract, response envelope, error catalog or pagination scheme** for this environment. The wire keys, version policy and status enums come from the supplied ecosystem contract and are **simulator-local**, not a vendor endpoint. Sector practice is used only for *why* the workflow has the steps it has: dual control, seal verification, manifest/bag-count reconciliation, and signed handoff acknowledgment ([Armored Car Pickup and Delivery Dual Control SOP](https://www.mangoapps.com/templates/sop/armored-car-pickup-and-delivery-dual-control-sop)); sealed full-cassette ATM swaps with tracked seals and no open-street counting ([Exspeedite CIT/ATM float model](https://exspeedite.com/cit-atm-cash-replenishment-float-recon-model)); two-to-three-person crews with the driver normally remaining with the vehicle ([Armored car (valuables)](https://en.wikipedia.org/wiki/Armored_car_(valuables))); carrier as a hired service provider rather than the currency's owner ([FinCEN administrative ruling on armored car service transactions](https://www.fincen.gov/resources/statutes-regulations/administrative-rulings/treatment-armored-car-service-transactions)); custody versus credit separation at the moment cash is loaded onto the armored car ([Minneapolis Fed](https://www.minneapolisfed.org/article/1990/meeting-the-districts-currency-needs)).

**Scope/exclusions (stated once).** In scope: assignment of TRK-208/TRK-311 and GRD-041/GRD-058, pickup and delivery custody evidence, seal and bag-count recording, versioned delivery confirmations and deposit deliveries, local corrections/voids. Out of scope: currency ownership, vault balances, denomination manifests, counting, bank or ATM acceptance, carrier invoicing/insurance claims, and any peer's records. The operator acts on peer wires; it receives no external callers and needs no credential, webhook or external service.

## 3. Entities

**DispatchOrder** — received wire from SaginawCashCenter; immutable per version, read-only to this operator, and the sole authority to collect a sealed vault shipment. Fields: `dispatch_id`, `version` (int ≥1), `predecessor_version` (null at v1, else the replaced version), `order_id`, `order_version` (the pinned cash-order version — carried, never inferred), `vault_id`, `destination_type` (`BRANCH`|`ATM`), `destination_id`, `currency` (`USD`), `total_amount_cents` (int cents), `bag_count` (int), `seal_number` (exact string), `scheduled_pickup_at`, `scheduled_delivery_at` (UTC instants), `status` (`READY`|`CORRECTED`|`CANCELLED`). It carries no denomination lines, so SentinelArmored performs no amount arithmetic.

**DepositPickupRequest** — received wire from SaginawCommerce authorizing collection only of the named branch bags. Fields: `pickup_id`, `version`, `predecessor_version`, `branch_id`, `declared_amount_cents`, `currency`, `bag_count`, `scheduled_pickup_at`, `status` (`REQUESTED`|`CANCELLED`). The carrier does not count the bag contents; `declared_amount_cents` is the branch's figure and is carried forward unchanged.

**RunAssignment** (local) — the operator's own scheduling record binding one authorizing wire version to a truck and guard(s) for a pickup/delivery window. Consequential fields: assignment id, reference type + business id + exact pinned version, `truck_id`, assigned guard id(s), scheduled window, state (assigned / cancelled / completed), cancellation reason and time.

**PickupCustodyRecord** (local) — the signed custody event: which authorizing wire version, custody origin (`VLT-SAG-01` for dispatches, `branch_id` for deposit pickups), truck, guards present, actual pickup instant, observed `bag_count`, observed `seal_number`, seal-integrity result, counterparty signer/receipt reference, and a local record version with `RECORDED`/`VOID` state. Corrections and voids are new local versions that preserve the prior entry.

**DeliveryCustodyRecord** (local) — the destination-side custody event: source pickup record and dispatch/pickup version, actual delivery instant, destination id (must equal the authorizing destination), observed seal, `bag_count`, destination-reported counted/declared amount, signer/receipt reference, and local record state including exceptions.

**DeliveryConfirmation** — exported wire to the destination-side peer (SaginawCommerce when `destination_type=BRANCH`, MeridianATM when `ATM`). Fields: `confirmation_id`, `version`, `predecessor_version`, `dispatch_id`, `dispatch_version`, `order_id`, `order_version`, `destination_type`, `destination_id`, `delivered_amount_cents`, `currency`, `seal_number`, `delivered_at`, `discrepancy_amount_cents` (counted minus expected; signed), `status` (`DELIVERED`|`CORRECTED`|`VOID`).

**DepositDelivery** — exported wire to SaginawCashCenter. Fields: `deposit_delivery_id`, `version`, `predecessor_version`, `pickup_id`, `pickup_version`, `branch_id`, `bag_count`, `declared_amount_cents` (carried, not re-counted), `currency`, `seal_number`, `delivered_at`, `status` (`DELIVERED`|`CORRECTED`|`VOID`). No discrepancy field exists on this document; counting variance is the cash center's advice.

**Reference records** — truck, guard, location (branch/ATM/vault) and denomination-code rows (see §6). Denominations are not referenced by any SentinelArmored wire.

## 4. Tools

**Receiving (contract-fixed names).**
- `import_dispatch_order` — preserve the whole wire version verbatim; make a current `READY` version eligible for assignment and pickup, and a `CANCELLED` version ineligible. Accept every declared status, not just the example's. Refuse an exact duplicate (`dispatch_id`+`version`) with a native error and no write; refuse a version whose `predecessor_version` is not the locally current version of that `dispatch_id` (gap/out-of-order) so an acknowledged chain cannot be silently reordered. Unknown `vault_id`, non-`USD` currency, non-integer or negative `bag_count`, and a `destination_type`/`destination_id` mismatch against reference rows are refused.
- `import_deposit_pickup_request` — same preservation, duplicate, predecessor-chain and reference checks; current `REQUESTED` versions become collectible, `CANCELLED` versions are terminal for collection.

**Assignment (local).** Create, update and cancel a run assignment for one authorizing wire version. Preconditions: the pinned wire version is currently `READY`/`REQUESTED` and not cancelled or superseded; truck and guard(s) exist and are not already committed to an overlapping window. A cancellation is permitted only while no pickup custody exists for that version; afterwards the recovery path is a custody void, not an assignment cancel.

**Custody recording (local).** Record pickup custody against one assignment and pinned wire version (custody transfers at VLT-SAG-01 or at the branch), and record delivery custody at the destination. Correct or void either record as a new local version. Operation-specific refusals: no assignment; authorizing version superseded or cancelled; a pickup already recorded for that version; delivery without a live pickup for the same pinned version; delivery to a destination other than the wire's; `delivered_at` earlier than the recorded pickup instant; seal or bag count silently recorded as matching when observed values differ (a mismatch must be stored and flagged as an exception — the SOP's stop-and-escalate condition); unknown seal/bag evidence on a sealed shipment.

**Exporting (contract-fixed names).**
- `export_delivery_confirmation` — emits v1 `DELIVERED`, a later `CORRECTED` version, or a `VOID` version; requires a completed delivery custody record and a current dispatch version; selects the recipient from `destination_type`; passes through `dispatch_id`, `dispatch_version`, `order_id`, `order_version`, seal, `delivered_at`, `delivered_amount_cents` and signed `discrepancy_amount_cents`.
- `export_deposit_delivery` — emits v1 `DELIVERED`, a later `CORRECTED` version, or `VOID`; requires completed branch pickup custody and a current `REQUESTED` pickup version; carries `pickup_version`, `bag_count`, `declared_amount_cents`, seal and `delivered_at`.

**Readback.** List/get imported dispatch orders, imported deposit pickup requests, run assignments, pickup and delivery custody records, exported delivery confirmations and exported deposit deliveries by business ID and exact version, with filters for reference ids, destination, status and `current_only`; a derived transport status view (unassigned / assigned / picked up / delivered / voided) for one wire id; and reference-data listing. Offset/`limit` paging and envelope shape are Draft's choice (no source analogue).

## 5. State & Rules

**Currentness and versions** (contract, all wire types): every business ID has an integer version chain starting at 1; `predecessor_version` is null at v1 and otherwise names the replaced version; current = highest version; `CORRECTED`/`CANCELLED`/`VOID` are new versions that preserve the prior audit record. A correction keeps the business ID and increments the version; a wire version whose named predecessor is not the locally current version is refused as a gap rather than stored out of order. State this as enforcement of the supplied policy; the underlying transfer mechanism is simulator-local.

**Authority and custody** (contract):
- A dispatch order authorizes collection of *only* the named dispatch version and seal; it transfers no ownership. Custody transfers at carrier pickup at `VLT-SAG-01` and again at destination receipt.
- A deposit pickup request authorizes collection of *only* the named branch bags; a cash-center deposit advice is a counting result, not a transfer of ownership.
- Delivery confirmations record physical custody, not bank or ATM acceptance; a local receipt or correction never silently updates a peer.
- Cash center dispatches only against a current `CONFIRMED` cash order, and the carrier only against a current `READY` dispatch order; the delivery path requires a current dispatch version; deposit counting requires a received deposit delivery.

**Cross-member check this operator cannot fully perform (explicit limitation).** The ecosystem rule "the dispatch order's `order_version` matches the received cash order" binds the *producer*: SentinelArmored never receives a cash order (no such handoff exists), so it cannot compare against one. Locally it can only preserve `order_id`/`order_version` verbatim, require them present and integer, and — as a stated local choice — refuse a later version of the same `dispatch_id` that regresses the cited `order_version` below a previously stored version for that `order_id`. Do not invent a cash-order copy or an allocation check inside this member.

**Custody sequencing.** One active custody leg per pinned authorizing version: pickup only after assignment, delivery only after pickup, `delivered_at ≥ picked_up_at`. A redelivery requires a new version or a fresh custody event on a still-current dispatch version, never a second pickup silently overwriting the first. If a shipment cannot be delivered, the supported recovery is: void the pickup custody with a documented reason (custody returned to origin), then re-assign and re-record against the same current dispatch version, or wait for a corrected dispatch version.

**Seals and bag counts.** Seal numbers are exact strings compared literally; bag counts are integer counts. Documented practice is independent verification of each container, seal numbers and container count against the manifest, with a broken/missing/unreadable seal isolating the shipment as a non-conformance ([dual-control SOP](https://www.mangoapps.com/templates/sop/armored-car-pickup-and-delivery-dual-control-sop)). Simulator consequence: observed pickup values are stored, and a difference from the wire is an exception the operator must record — it may not be recorded as a match. Whether an exception blocks the leg or proceeds under escalation is Draft's local choice; do not invent a numeric tolerance, since none is supplied.

**Amounts and discrepancies.** `delivered_amount_cents` and `discrepancy_amount_cents` are integer USD cents; the discrepancy is counted minus declared/expected and may be negative, zero or positive. Carrier practice for sealed ATM work is full-cassette swap with residual reconciliation by seal/barcode matching rather than open counting ([Exspeedite](https://exspeedite.com/cit-atm-cash-replenishment-float-recon-model)); therefore the counted figure entering a delivery confirmation is destination-reported, and for an intact sealed shipment the ordinary outcome is `delivered_amount_cents` equal to the dispatch total with a zero discrepancy. Which party states the count at handoff is a scenario choice for Draft; the carrier never performs vault counting.

**Corrections, voids and terminal states.** Mistaken truck/guard assignment: update or cancel the assignment before pickup. Mistaken seal or bag count at pickup: new local pickup version (or void plus re-record) before delivery, then a `CORRECTED` delivery confirmation if a confirmation was already sent. Wrong `delivered_at`, wrong seal observed at destination, or wrong destination-reported amount: `CORRECTED` confirmation version naming the current predecessor. A delivery that did not physically happen: `VOID` version (terminal for that chain) plus void of the underlying delivery custody record. Peer-side acceptance already recorded by SaginawCommerce or MeridianATM is never retracted by this member. Unsent local records can be freely corrected or discarded; sent wires are corrected only by new versions.

**Time and calendar.** `scheduled_pickup_at`, `scheduled_delivery_at`, `delivered_at`, and pickup instants are timezone-aware ISO 8601 instants in UTC, with equivalent offset spellings accepted on readback (declare `format: date-time`). Calendar dates, if any are introduced locally, are America/Detroit. The activity window is 2026-09-08 … 2026-11-25; opening instant is 2026-09-14T13:00:00Z. Refusing runs scheduled outside the cycle is a defensible local rule, not a sourced one.

**Opening state.** All shared reference rows exist; **no dispatch order, deposit pickup request, assignment, custody record, delivery confirmation or deposit delivery exists** at opening. In particular DSP-2026-09-15-0042, DSP-2026-09-15-0043, DEL-2026-09-15-0042, DEL-2026-09-16-0043, PICK-2026-09-16-0187 and DEPDEL-2026-09-16-0187 in the shared examples are illustrative later values created through the normal workflow, not opening records. SentinelArmored also never sees ATMREQ-2026-09-14-0142 or ATMALLOC-2026-09-14-0142 directly; the ATM leg reaches it only as a dispatch order for CASH-2026-09-14-002.

## 6. Reference Data

All rows are supplied shared facts; SentinelArmored adds no classification of its own.

| Row | Values | Used by |
|---|---|---|
| Locations (BRANCH) | BR-0142 Saginaw Main; BR-0187 Bay City; BR-0210 Midland | dispatch `destination_id`, deposit `branch_id`, deposit pickup origin |
| Locations (ATM) | ATM-0142 Saginaw Main ATM; ATM-0207 Bay City Plaza ATM | dispatch `destination_id` when `destination_type=ATM` |
| Vault | VLT-SAG-01 Saginaw Vault | dispatch `vault_id`, cash pickup origin |
| Trucks | TRK-208; TRK-311 | run assignment |
| Guards | GRD-041; GRD-058 | run assignment |
| Denomination codes | USD_20_NOTE 2000¢; USD_10_NOTE 1000¢; USD_QUARTER_ROLL 1000¢ (roll unit) | not used — no SentinelArmored wire carries `lines`; supplied for ecosystem-wide arithmetic only |
| Currency | USD | every wire's `currency`; any other value refused |

The brief supplies no truck capacity, guard credential, crew-size or seal-stock attribute. Do not invent one: assignment validation is limited to existence and non-overlap, and no licensing or capacity gate is fabricated (Michigan regulates private security guard businesses under the Private Security Business and Security Alarm Act, 1968 PA 330, and some states separately license armored carriers and register armed guards — see the [NY DOS armored-car-carrier memorandum](https://dos.ny.gov/legal-memorandum-li06-armored-car-carriers-and-armed-guards) — but the brief fixes no credential fields, so this remains unknown rather than modelled). Reference rows are static lookups owned by this member's configuration; no peer write updates them.

## 7. Response Examples

**No verified source response shapes exist** for this domain (no public carrier API). Use the ecosystem contract's wire payloads verbatim; do not copy or reshape them:

- `import_dispatch_order` ← SaginawCashCenter `export_dispatch_order` (vault-sealed dispatch, `status: READY`, `bag_count`, `seal_number`, scheduled instants).
- `import_deposit_pickup_request` ← SaginawCommerce `export_deposit_pickup_request` (`status: REQUESTED`, `branch_id`, `declared_amount_cents`, `bag_count`).
- `export_delivery_confirmation` → SaginawCommerce for the BRANCH case (`destination_id: BR-0142`, `discrepancy_amount_cents: 0`) and → MeridianATM for the ATM case (`destination_id: ATM-0142`, `delivered_amount_cents: 6000000`); identical key set, recipient chosen by `destination_type`.
- `export_deposit_delivery` → SaginawCashCenter (`pickup_id`/`pickup_version` pinned, `declared_amount_cents: 7450000`, `status: DELIVERED`).

Local record, list, pagination, transport-status and error JSON are simulator-local and are Draft's choice, since no source analogue exists; keep established business fields and consequences in §3–§5 rather than in a new envelope design.