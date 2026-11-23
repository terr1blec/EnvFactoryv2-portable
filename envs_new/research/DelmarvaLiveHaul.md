## 1. Direction

**DelmarvaLiveHaul** — the catching-and-live-haul dispatcher console that converts Nanticoke Poultry's versioned live-haul release into plant-scale custody evidence. It fills the custody gap between the grower's house and Broadkill Processing's kill lot: nobody in the catalogue currently records *catching, loading, trailer/seal custody, plant arrival, DOA and certified live weight* for broilers.

## 2. Overview

The signed-in operator is the dispatch supervisor at Delmarva Live Haul, the contract catching-and-trucking carrier serving Nanticoke Poultry's Nanticoke Complex (NTK-04) on the Delmarva Peninsula. Two connected workflows: (a) **release-to-load** — receive a versioned `live_haul_request`, plan a catching crew plus trailer/driver/truck, record the crew's pickup (which freezes the authorizing request version and transfers custody), then record the plant's certified-scale receipt (arrival, birds delivered, DOA, live weight, scale ticket); (b) **delivery confirmation issue and repair** — export the fixed `delivery_confirmation` wire to Broadkill Processing, then correct counts/weights by new version or VOID-and-replace it when the flock or plant identity was wrong.

**Source status.** Delmarva Live Haul is a contract live-haul carrier; there is no public vendor API or OpenAPI specification for live-haul dispatch. The wire contract here is the **ecosystem-supplied `delivery_confirmation` / `live_haul_request` contract**, which is authoritative for this build. Real-world grounding comes from USDA FSIS poultry ante-mortem regulation and directives, and from published live-haul/catching practice; those sources inform the *business* fields (DOA handling, live weight at the plant, crew/module practices) but are **not** vendor endpoints. Scope exclusions: the carrier owns no flock, feed, inspection, processing, settlement or product record; it does not gate on the producer's readiness or withdrawal evidence (those are cited by the request), and it never decides plant acceptance or inspection outcome.

## 3. Entities

**Received `live_haul_request` version (peer-owned, verbatim).** Nanticoke Poultry's release; the carrier's only authority to catch a named population. Preserve every wire key/value: `request_id`, `request_version`, `status` (OPEN, CANCELLED), `supersedes_version`, `flock_id`, `grower_id`, `house_ids`, `plant_establishment`, `requested_catch_date`, `catch_window_start`/`catch_window_end` (instants), `bird_count` (integer head), `projected_live_weight_lb` (decimal lb), `withdrawal_clear_date` (calendar date; null when no medicated feed applies), `trailer_type`, `issued_at`. Currentness = highest `request_version`; `CANCELLED` is terminal. The carrier never re-derives readiness or withdrawal; it copies `withdrawal_clear_date` onward.

**Dispatch assignment (local plan).** Binds one exact request version to a catching crew, trailer, driver and truck with a planned catch start/end. A plan only — no custody. Cancellable while no pickup exists.

**Pickup custody (local custody event).** The catching crew's record that live birds were loaded: catch date (America/New_York), pickup instant, `birds_loaded` (integer head), `trailer_id`, `seal_number`, driver/crew. This event is the custody transfer point in the ecosystem contract ("live birds pass to Delmarva Live Haul when the catching crew records pickup") and it freezes the authorizing `request_version`.

**Plant receipt custody (local custody event).** Evidence of what the plant took at its scale: `arrived_at`, `birds_delivered` (integer head), `doa_count` (integer head), `live_weight_lb` (decimal lb, plant certified-scale reading), `scale_ticket_number`. This event is the second custody transfer ("to Broadkill Processing at the plant scale, which the delivery confirmation records").

**Delivery confirmation version (outbound, versioned).** Exactly the fixed `delivery_confirmation` keys; status DELIVERED / CORRECTED / VOID; `supersedes_version` for count/weight corrections, `replaces_confirmation_id` + `void_reason` for void-and-replace. Current = highest `confirmation_version` not VOID.

**Local reference records.** Trailer fleet (`trailer_id`, `trailer_type`, bird capacity in head, plate, active), catching crews (`crew_id`, name, member count, active), drivers (`driver_id`, CDL class/expiry, active), trucks/tractors (`truck_id`, plate, active), optional seal stock (`seal_number`, status). Plus shared reference rows the carrier must resolve: grower/farm, houses HOUSE-1…HOUSE-4, complex NTK-04, plant establishment P-0142, trailer-type catalog. ID allocation, surrogate row IDs and internal layout are Draft's.

## 4. Tools (capabilities; local names/signatures are Draft's)

**`import_live_haul_request`** — receive one complete fixed-key wire; store verbatim per `request_id`+`request_version`. Accepts legal later producer records: OPEN v1, superseding OPEN/CANCELLED versions, and CORRECTED-style supersession while OPEN. Refusals: an **exact duplicate import returns a native error with no write**; a re-import of an existing id+version with *different* values is refused as a version-identity conflict; a superseding version whose `supersedes_version` does not name the sender's prior version is refused. Must not require any peer field to behave in ways the facts do not state (e.g. do not demand that `bird_count` equal the grower's live-bird count).

**`list_live_haul_requests` / `get_transport_status`** — public readback of every received version with all wire values, receipt metadata, currentness, and the "frozen at pickup" flag; composite view of one `request_id` across versions, assignment, pickup, plant receipt and confirmation versions.

**`assign_dispatch`** — bind the **current OPEN** request version to an active crew, trailer, driver and truck with planned catch start/end. Refuse when: no current version, current version CANCELLED, pickup already recorded for that request version, or an inactive resource / trailer capacity below the request `bird_count`. Replacement assignment supersedes the prior plan while no pickup exists.

**`cancel_dispatch_assignment`** — release a plan before pickup; custody records unaffected.

**`record_pickup_custody`** — record the crew's load against the assignment's exact request version: `catch_date`, pickup instant, `birds_loaded`, `trailer_id`, `seal_number`, driver/crew. Effects: transfers custody, freezes the authorizing version, makes confirmations cite it. Refusals: no current OPEN version; CANCELLED current version; a second pickup for the same authorizing version; pickup instant outside… — see State & Rules: window deviations are **warned, not refused** (catching routinely runs long; the facts state no hard window gate).

**`correct_pickup_custody` / `void_pickup_custody`** — repair or retire mistaken local pickup evidence (wrong count, trailer, seal, time, or wrong request identity) **while no non-VOID confirmation exists for it**, so a known-wrong load never crosses the wire.

**`record_plant_receipt`** — record arrival at P-0142: `arrived_at`, `birds_delivered`, `doa_count`, `live_weight_lb`, `scale_ticket_number`. Enforces the fixed arithmetic `doa_count = birds_loaded − birds_delivered` and non-negative counts. Refusals: no pickup exists; arithmetic violated; `arrived_at` earlier than pickup.

**`export_delivery_confirmation`** — emit the exact flat handoff (`payload_path: []`) to Broadkill Processing in three modes: first version (DELIVERED, `supersedes_version` null, `replaces_confirmation_id` null, `void_reason` null); correction version (CORRECTED, `supersedes_version` = prior version, `catch_date` and `arrived_at` unchanged); VOID (`void_reason` set) — for a wrong plant or flock the terminal VOID is followed by a **new `confirmation_id`** whose `replaces_confirmation_id` names the voided record and whose identity fields and `request_id`/`request_version` name the request that actually authorized the correct flock/plant. Requires pickup + plant receipt; refuses to invent weights or DOA. Optional pre-export preview of the candidate wire is legitimate (verifies arithmetic and identity), but no preview value may cross the wire.

**`list_delivery_confirmations`** — readback of all versions with every wire value, predecessor/replacement chain and current flag, by confirmation id, request id, flock or status.

**`list_reference_data`** — trailers, crews, drivers, trucks, seals, plus grower/house/plant/complex/trailer-type rows so the operator can discover IDs without external help.

## 5. State & Rules

**Authority and freeze.** Only the current OPEN request version authorizes catching; `CANCELLED` is terminal and blocks pickup. At pickup the cited `request_version` becomes the authorizing version and is frozen: a later OPEN correction or cancellation received after pickup is stored and shown, but the confirmation continues to cite the pickup version. Corrections and cancellation by the producer are only legal before the carrier records pickup — the carrier enforces the consequence, not a reinterpretation of the request.

**Custody and identity.** Pickup = transfer of live birds to the carrier; plant certified scale = transfer to the plant; a delivery confirmation is custody evidence only. It is **not** an inspection finding, acceptance, or payment event; `feed_withdrawal_clear_date` on the plant's later presentation is the plant's copy of the request's date and the carrier asserts nothing about regulatory clearance.

**DOA semantics (grounded).** Dead-on-arrival birds are birds that died before slaughter; under the PPIA regulations birds condemned on ante-mortem inspection are not dressed and are disposed of under supervision (9 CFR 381.71, incl. § 381.95 disposal; 9 CFR 381.70 for when ante-mortem inspection is performed). FSIS poultry disposition reporting distinguishes a **DOA weight** reported by the establishment on FSIS Form 6510-7 (Poultry Lot Information) from ante-mortem-condemned weight, i.e. DOAs are counted and reported separately and are not part of the presented/processed population (summary of the FSIS Notice 61-16 revision adding PHIS "Dead on Arrival (Weight)" fields; primary notice not retrieved first-hand). This matches the supplied contract: `doa_count = birds_loaded − birds_delivered`, and downstream presentation/processing counts equal `birds_delivered`, not `birds_loaded`.

**Live weight.** `live_weight_lb` is the plant's certified-scale reading at arrival — one reading per load, tied to `scale_ticket_number`. USDA slaughter reporting counts "live weight of poultry inspected," confirming live weight is a plant-recorded quantity, not a farm estimate (NASS Poultry Slaughter reporting, as summarized by The Poultry Site; secondary source). The carrier must never substitute the request's `projected_live_weight_lb` for the actual reading.

**Correction, replacement, terminal paths.** (a) *Unsent local evidence* — pickup/receipt facts may be corrected or voided before a non-VOID confirmation exists. (b) *Exported confirmation, counts/weights/DOA/scale ticket* — a new `confirmation_version` with status CORRECTED naming `supersedes_version`, preserving `catch_date` and `arrived_at`. (c) *Exported confirmation, wrong plant or flock* — terminal VOID with `void_reason`, then a fresh `confirmation_id` citing `replaces_confirmation_id` and the correct request/flock/plant. (d) *Known-wrong original never dispatched* — VOID or discard rather than sending the wrong version. Mistaken identity/reference inputs (wrong request version, wrong trailer, wrong seal, wrong catch date) must be repaired through (a) whenever possible.

**Interpretation flagged for Draft (contract gap).** The supplied contract preserves `catch_date`/`arrived_at` on corrections and names only *plant/flock* as VOID triggers. It does not state a path for a *time* error discovered after export. Safest reading: correct the local custody time before export; if already exported, retire by VOID with `void_reason` and a replacement naming the same plant/flock. Likewise, `trailer_id`, `seal_number` and `scale_ticket_number` are not in the preserve-on-correction set, so they may be corrected by new version — an interpretation, not stated vendor behavior.

**Temporal and unit rules.** `catch_date` is an America/New_York calendar date and equals the local date of pickup; `arrived_at` must be ≥ pickup instant and is typically later the same calendar day (overnight catches legitimately arrive on the next date — do not force equality). All wire date-times are timezone-aware ISO 8601 instants; an equivalent offset spelling is acceptable only on date-time readback, preserving the instant. Bird counts are integer head; weights decimal lb; no money fields exist in this member.

**No re-adjudication.** The carrier must not gate pickup on the producer's readiness or withdrawal evidence beyond the request's own status: the request's `withdrawal_clear_date`, basis report ids and versions are evidence to display and copy, never local eligibility tests (the ecosystem states the integrator performs that gate).

**Opening state.** 2026-09-07T13:00:00Z: the carrier holds **reference rows only** — no live-haul request, assignment, pickup, plant receipt or confirmation. `LH-2026-0142`, `DC-2026-1019-04`, `TRL-2214` and `SEAL-449021` in the supplied wire examples are future/illustrative business values and must not be pre-created as events; the request enters only when Nanticoke Poultry issues it (example timestamp 2026-10-14T16:30Z) and the confirmation only after the 2026-10-19 catch.

## 6. Reference Data

| Catalog | Representative entries | Needed for |
|---|---|---|
| Grower/farm | `GROWER-0142` Willow Bend Farm, Sussex County, DE | resolving `grower_id`; routing |
| Houses | `HOUSE-1`…`HOUSE-4` | interpreting request `house_ids` for crew staging |
| Complex | `NTK-04` Nanticoke Complex | context/readback |
| Plant establishment | `P-0142` Broadkill Processing | validating `plant_establishment`; confirmation recipient |
| Trailer type | `LIVE_HAUL_MODULE` (exact wire spelling) | assignment eligibility / `trailer_type` cross-check |
| Trailers | e.g. `TRL-2214`, type LIVE_HAUL_MODULE, capacity head, active | dispatch assignment, pickup evidence |
| Catching crews | e.g. `CREW-07`, member count (industry crews run ~6–8 people) | dispatch assignment |
| Drivers / trucks | carrier's own CDL drivers and tractors | dispatch assignment |
| Seal stock (optional) | e.g. `SEAL-449021` | pickup seal evidence |

Notes: `TRK-27` and `DRV-118` in the supplied facts are **Broad Creek Feed Mill's** feed-delivery truck and driver — the hauler must not reuse them as live-haul resources. A business ID appearing in a future wire (e.g. `TRL-2214`, `SEAL-449021`) does not itself create a reference row or an eligibility decision; seeding the carrier's own trailer/seal fleet with those IDs is consistent because they are the carrier's assets, but seeding must not imply any dispatch already occurred. Certainty of the trailer-type catalog beyond `LIVE_HAUL_MODULE` is unknown; additional local values are Draft's choice.

## 7. Response Examples

The wire shapes for both directions are the ecosystem-supplied handoffs (`import_live_haul_request` and `export_delivery_confirmation`, `payload_path: []`); refer to those literal examples rather than restating or extending them. Two verified-by-contract consequences worth preserving in any local serialization:

- The `delivery_confirmation` example is internally consistent with the fixed arithmetic and units: 46,050 loaded − 45,960 delivered = 90 DOA; 303,336.0 lb ÷ 45,960 = 6.6 lb average; the request's `projected_live_weight_lb` 303,930.0 = 46,050 × 6.6.
- The example's times are ordered and all in UTC: request issued 2026-10-14T16:30Z; catch window 2026-10-19T08:00Z–14:00Z; plant arrival 2026-10-19T13:42Z; confirmation issued 2026-10-19T14:05Z; plant presentation 15:05Z.

**Limitation.** No source product/vendor API specification exists for this carrier, so no vendor JSON envelope, pagination shape, or vendor error body can be cited. Local record/list/readback/error JSON, default values, ID allocation, and any draft staging are Draft's decisions; established business fields, units, nullability and correction/void consequences are fixed by Entities and State & Rules above.

**Source/brief conflicts.** None found: FSIS DOA semantics, plant-recorded live weight, and modular live-haul practice are all consistent with the supplied contract. The only open item is the post-export *time-correction* path noted in §5, left to Draft within the contract's VOID-and-replace mechanism.

**Sources.** 9 CFR 381.70 and 381.71 (Cornell LII, `law.cornell.edu/cfr/text/9/381.70`, `/381.71`); FSIS Directive 6100.3 Rev. 2 "Ante-Mortem and Post-Mortem Poultry Inspection" (fsis.usda.gov/policy/fsis-directives/6100.3, page body not retrievable; summarized via ThePoultrySite 2009 report of Rev. 1); FSIS Notice 61-16 revision on poultry disposition reporting (PHIS ADR "Dead on Arrival (Weight)", FSIS Form 6510-7), as summarized at news.foodmate.net/2017/12/452649.html; NASS Poultry Slaughter "live weight of poultry inspected," summarized at thepoultrysite.com/news/2003/11; UGA Cooperative Extension Bulletin 1156 *Cooping and Transporting Live Broilers* (sections "Cooping and Transporting Live Broilers," "Receiving, Holding and Unloading Live Broilers"; body partially retrievable); *Canadian Journal of Animal Science* review "Injury and mortality in broilers during handling, transport, lairage" (doi 10.1139/cjas-2017-0076) for modular transport, lairage and duration risk; Modern Poultry, "Improving the welfare of turkeys during live haul," for live-haul crew size 6–8 (turkey context, adapted).