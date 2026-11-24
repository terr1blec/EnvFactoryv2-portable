1. **Direction**
SummitPlumbing is the licensed plumbing service manager console for the City of Brookhaven’s BWD-CC-2026 commercial backflow cycle. It fills the repair-execution and parts-procurement gap between MarketStreetProperties’ compliance-notice-driven repair work orders and ValveWorksSupply’s parts shipments, ending in a versioned repair completion back to the property manager.

2. **Overview**
The signed-in operator is the service manager at Summit Plumbing, a licensed plumbing contractor in Brookhaven, Ohio. The operator works two connected workflows: (a) receive a versioned repair work order from MarketStreetProperties, order the specified replacement part from ValveWorksSupply, receive the shipment confirmation, and record local receipt; and (b) record the repair against assembly BF-1042 at 400 Market Street and export a versioned repair completion to MarketStreetProperties. The operator does not test assemblies, issue or revise city test orders or compliance notices, accept repair evidence for the city, schedule retests, clear compliance, or act as a carrier or warehouse.

No vendor API exists for this member; it is a business-document workflow, not a product endpoint. Assembly definitions and repair/retest practice are grounded in the USC Foundation for Cross-Connection Control and Hydraulic Research, *Manual of Cross-Connection Control*, 10th ed. (2009); the US EPA *Cross-Connection Control Manual* (EPA 816-R-03-002, 2003); and AWWA Manual M14, *Backflow Prevention and Cross-Connection Control: Recommended Practices*, 4th ed. (2021). Ohio’s public water system framework is Ohio Admin. Code Ch. 3745-3. The BWD-CC-2026 program rules and all wire keys/enums are scenario facts from the supplied contract. Live documentation could not be retrieved before the research-tool quota was exhausted; section-level verification of the standards remains for Draft.

At 2026-09-14T13:00:00Z Summit holds only the shared reference rows below. It has no repair work order, part order, shipment confirmation, local receipt or repair completion. The city-to-TriCounty test order TO-2026-0142 is not visible to Summit. The brief’s later RW/PO/SH/RC examples are future illustrations, not opening records.

3. **Entities**

**RepairWorkOrder — received, MarketStreetProperties-owned**
- Business key: `repair_work_order_id` + `repair_work_order_version`.
- Consequential fields: `notice_id`, `notice_version`, `assembly_id`, `service_address_id`, `repair_scope` (`REPLACE_RELIEF_VALVE` | `REPLACE_CHECK_VALVE` | `REPLACE_ASSEMBLY`), `requested_by_date` (YYYY-MM-DD, America/New_York), `status` (`ISSUED`, then `SUPERSEDED` or `VOID`).
- The supplied wire has no `issued_at`; do not invent one. Summit preserves every received version and never edits a peer payload. The work order is Summit’s only authority to perform work; Summit does not receive the underlying compliance notice.

**PartOrder — Summit-owned outbound**
- Business key: `part_order_id` + `part_order_version`.
- Fields: `repair_work_order_id`/version, `part_number`, `description`, `quantity` (integer each), `unit` (`each`), `requested_ship_date` (date), `status` (`ORDERED`, then `SUPERSEDED` or `VOID` by version).
- Exactly the contract’s keys. No price, currency, assembly or service-address key is in this wire. One part line per order; multi-part work needs separate orders or remains local.

**ShipmentConfirmation — received, ValveWorksSupply-owned**
- Business key: `shipment_id` + `shipment_version`.
- Fields: `part_order_id`/version, `part_number`, `quantity_shipped` (integer each), `unit`, `carrier`, `tracking_number`, `ship_date` (date), `estimated_delivery_date` (date; preserve null/omission rather than synthesize), `status` (`SHIPPED`, then `SUPERSEDED` or `VOID`).
- Dispatch evidence only. It is not physical receipt and does not change Summit’s custody.

**PartReceipt — local, not a wire**
- Links `shipment_id`/version and `part_order_id`/version; records `quantity_received` (integer each), `received_at` (UTC), accepted/damaged condition, and who recorded it. This is the moment custody changes to Summit.
- It is not exported to ValveWorks and does not alter the shipment confirmation. It needs a local correct/void path for wrong shipment, quantity or condition; never edit the received wire.

**RepairCompletion — Summit-owned outbound**
- Business key: `repair_completion_id` + `repair_completion_version`.
- Fields: `repair_work_order_id`/version, `assembly_id`, `work_completed_at` (UTC), `part_number`, `part_quantity` (integer each), `part_unit` (`each`), `repair_result` (`REPAIRED` | `REPLACED`), `status` (`COMPLETE`, then `SUPERSEDED` or `VOID`).
- Exactly the contract’s keys. No `service_address_id`, `notice_id`, price or tester field is added. Local audit may retain a predecessor pointer, export time and address snapshot outside the payload.
- One part line only. If a repair uses no catalog part or multiple part numbers, the fixed schema cannot represent it; keep the core case to one part line and do not add keys.

**ReferenceAssembly / ServiceAddress — shared read-only**
- SA-4001 / 400 Market Street, Brookhaven, OH 44122; BF-1042 / `RPZ` / `2.0` in. Summit uses these to validate the work order and completion and to select an applicable part. It cannot add or edit assemblies.

**PartCatalogItem — shared read-only**
- RV-2-RPZ / “2-inch RPZ relief valve cartridge” / `each`. Used to validate part orders, shipment matches and completion part lines. The brief supplies one row; it is not a complete parts catalog. Do not fabricate check-valve or full-assembly part numbers.

**[Source] Assembly-type context.** The USC FCCCHR manual and EPA manual define an RPZ as two independently acting check valves with a differential-pressure relief valve between them; a DCVA as two internally loaded check valves; a DCDA as a DCVA with a bypass detector meter; and a PVB as a check valve with an air inlet, installed above the highest downstream outlet. BF-1042 is an RPZ, so RV-2-RPZ is applicable to a relief-valve scope, not to a check-valve, DCVA, DCDA or PVB scope.

4. **Tools**

**Intake and readback**
- `import_repair_work_order`: accepts exactly the supplied contract payload. Preconditions: well-formed keys/types, known assembly/address reference, valid enum and date. Effect: stores a received version; a later version of the same business ID becomes current and the prior current version becomes `SUPERSEDED` (or the business record is retired by a `VOID` version). Refusals: exact duplicate (same ID, version and payload) returns a native error with no write; same ID/version with a different payload is a version collision and is refused; malformed payload or unknown assembly/address is refused. An unseen lower version may be stored as history but never becomes current or actionable.
- `get_repair_work_order` / `list_repair_work_orders`: readback by business ID; return every received version with raw payload, `received_at`, current flag and predecessor. No vendor-style pagination is required.

**Parts procurement**
- `save_part_order_draft` / `update_part_order_draft` / `discard_part_order_draft`: local unsent draft, no peer effect. Inputs: current work order ID/version, catalog part, quantity, requested ship date. Validation: work order is current and actionable; part is applicable to the assembly type/size and scope; quantity is a positive integer in `each`; date is valid. Drafts may be freely edited or discarded before export.
- `export_part_order`: assigns the next version (v1 first), status `ORDERED`, and sends through the declared handoff. Refuses if the cited work order version is not current, the part is not catalog-applicable, or quantity/unit is invalid. A correction exports a new version with the same business ID; the prior version becomes `SUPERSEDED`. A `VOID` version retires the order. Do not add price or currency.
- `get_part_order` / `list_part_orders`: all versions, current version, predecessor and export time.
- `import_shipment_confirmation`: matches the current part order ID/version, part number, unit and quantity. Stores every version; exact duplicate returns a native error with no write; mismatch or a superseded/void part order is refused. A later version supersedes the prior; a `VOID` version retires the shipment.
- `get_shipment_confirmation` / `list_shipment_confirmations`: readback of every received version.
- `record_part_receipt`: local only. Preconditions: current shipment and current part order, receipt time not before `ship_date`, positive integer quantity not exceeding shipped-minus-already-received. Effect: custody changes to Summit. No peer write. Provide local correct/void capability for mistakes; never edit the shipment wire.

**Repair and completion**
- `save_repair_completion_draft` / `update_repair_completion_draft` / `discard_repair_completion_draft`: local draft. Inputs: current work order ID/version, assembly, `work_completed_at`, part number/quantity/unit, `repair_result`. Validation: work order is current; assembly matches; part was received and is applicable; quantity is supported by receipt; time is not in the future; result is consistent with scope. A future planned time may exist in a draft but is not exportable until the work is done.
- `export_repair_completion`: assigns the next version (v1 first), status `COMPLETE`, and sends to MarketStreetProperties. Refuses if prerequisites fail or the work order has been superseded. No additional keys.
- `get_repair_completion` / `list_repair_completions`: all versions, current version, predecessor and export time.
- `prepare_repair_completion_correction`: creates a new draft version of the same business ID; preserves `work_completed_at` unless that is the corrected field; on export the prior version becomes `SUPERSEDED`. `prepare_repair_completion_void`: creates a terminal `VOID` version while retaining all prior history.
- `get_reference_data`: assembly/address and parts catalog. TST-07 is not loaded for Summit; tester roster data belongs to the city and TriCounty.

There is no property-manager acceptance or rejection wire in this contract. Export is not acceptance; do not model an acknowledgment. Summit can read back its own exported version and react to a later work order version.

5. **State & Rules**

**Currentness and version discipline [Contract]**
- Every operational wire carries a business ID and integer version starting at 1. Currentness is the highest non-VOID version. A `VOID` version is terminal for that business ID; no earlier version becomes actionable again. `SUPERSEDED` versions are historical only.
- Importing an exact duplicate of an already-stored ID/version/payload is a native error with no write. Same ID/version with different values is a version collision and is refused. A legal later version is accepted and supersedes the prior current version. An unseen lower version may be preserved as history but cannot authorize work.
- No hard deletion of received or exported versions. Corrections travel through the same declared handoff that produced the wire. No member silently edits a peer’s received record.

**Authority and actionability [Contract]**
- Summit may perform work and order parts only against the current repair work order version it has received. It does not receive the city’s compliance notice or test order and cannot validate them; the work order is its authority.
- A work order must cite the known assembly/address reference and a valid scope. An unknown assembly, address or scope is refused rather than guessed.
- A part order may cite only the current work order version. A shipment may be accepted only against the current part order version. A part receipt may be recorded only against the current shipment and current part order. A repair completion may cite only the current work order version and matching assembly, and may use only parts actually received.
- Summit’s completion is not compliance clearance. The property manager must export repair evidence; the city must issue a RETEST test order; TriCounty must test; the city must accept a passing report. Summit must not mark the assembly compliant or schedule the retest.

**Parts and repair rules [Source / Simulator]**
- **[Source]** Backflow assemblies are approved as manufactured assemblies, and replacement parts must be the manufacturer-approved parts for that assembly. A relief-valve cartridge is not interchangeable with a check-valve part, and RV-2-RPZ is specific to a 2-inch RPZ relief valve. Substituting an unapproved part can invalidate the assembly’s approval and is not a compliant repair.
- **[Simulator]** `repair_result` is a fixed two-value enum but the brief does not define its boundary. A feasible reading is `REPAIRED` when the existing assembly is restored by component work, including replacing a relief valve cartridge, and `REPLACED` when the entire assembly is replaced. Do not infer `REPLACED` from the word “replacement” in a component scope.
- **[Simulator]** Scope/result consistency: `REPLACE_RELIEF_VALVE` and `REPLACE_CHECK_VALVE` normally pair with `REPAIRED`; `REPLACE_ASSEMBLY` normally pairs with `REPLACED`. If the received work order’s scope and the available catalog part cannot support the result, refuse the completion and seek a corrected work order rather than substituting a part.
- **[Brief inconsistency to correct]** The brief’s illustrative test report shows `check_valve_1_psid: 0.8` with `result: FAIL`, while the illustrative work order scopes `REPLACE_RELIEF_VALVE`. Summit does not receive the test report and cannot adjudicate it. The work order remains authoritative for Summit, but Draft should not build a scenario asserting that a relief-valve-only repair cures a check-valve failure without a retest. Use a failure attributable to the relief valve, or keep the completion as a repair step and let the city’s retest determine compliance.

**Time and units [Contract / Simulator]**
- Calendar dates are YYYY-MM-DD in America/New_York. Wire timestamps are ISO 8601 UTC. `work_completed_at` and `received_at` are UTC; `requested_by_date`, `requested_ship_date`, `ship_date` and `estimated_delivery_date` are local calendar dates.
- A completion cannot be exported with `work_completed_at` later than current time. At opening 2026-09-14T13:00:00Z, the illustrative 2026-09-26T16:45:00Z completion is future and must not be processed early. A completion using parts cannot precede the local receipt of those parts.
- `SHIPPED` means dispatch has occurred; a `ship_date` after current local date is inconsistent for that status. `estimated_delivery_date` may be future. `requested_by_date` is a target, not a statutory deadline; a late completion is visible but is not by itself a refusal.
- `quantity`, `quantity_shipped` and `part_quantity` are positive integers in `each`; no fractional each. `assembly_size_in` is decimal inches, preserving `2.0` rather than coercing to integer. No monetary fields exist in these wires.

**Correction and recovery [Contract / Simulator]**
- Unsent drafts are local and may be edited or discarded freely; they are absent from the peer. Export assigns v1. A draft does not consume a wire version.
- An exported completion with a wrong part quantity or result is corrected by a new version of the same business ID; `work_completed_at` is preserved exactly unless the time itself is being corrected. The prior version becomes `SUPERSEDED`.
- A wrong completion time or assembly identity is corrected by a replacement version of the same business ID, with the predecessor link retained in local audit metadata because the fixed wire has no predecessor key. The old version remains in history and is not silently changed. A `VOID` version is terminal; if a wholly new record is needed after a void, it uses a new business ID and locally references the voided one.
- If the work order is superseded after Summit has ordered parts or completed work, Summit must re-baseline to the current work order version. A part order or completion citing the old version is stale. If the work itself is unchanged, a new completion version preserves the original completion time; if scope changed, Summit must reassess and not claim the old work satisfies the new scope.
- If a part order is superseded after shipment, the shipment confirmation citing the old order is stale. Summit must quarantine or reconcile the parts and obtain a corrected shipment confirmation or a new order before using them in a completion. Do not double-count local receipts.
- A wrong local receipt is corrected or voided locally; the shipment confirmation is never edited. A wrong shipment confirmation is corrected by ValveWorks through a new version of the same shipment ID.
- Summit cannot force a peer to accept a correction. It can only export the current version and preserve its own audit history.

**Ambiguities/unknowns**
- Exact RPZ test thresholds and pass/fail criteria are not fixed in the brief and are not Summit’s to calculate. The city/TriCounty own `result`; Summit must not recompute it from `psid` values.
- The `repair_result` boundary and the status transition of a part order to `COMPLETE` are not defined. Keep local fulfillment state separate from the wire status; do not export a `COMPLETE` part-order version merely to acknowledge shipment, because that would supersede the version the shipment cites.
- The brief’s phrase “highest non-VOID version” combined with “a VOID version retires it” is implemented here as terminal VOID. Draft should keep that interpretation explicit.
- Nullability of `tracking_number` or `estimated_delivery_date` on a `SHIPPED` confirmation is not specified; preserve what ValveWorks sends and do not synthesize missing values.

6. **Reference Data**

| Table | Key | Values | Workflow use |
|---|---|---|---|
| Service address | SA-4001 | 400 Market Street, Brookhaven, OH 44122 | Validates work-order address and local audit; not repeated in the completion wire |
| Assembly | BF-1042 | `service_address_id` SA-4001; `assembly_type` RPZ; `assembly_size_in` 2.0 | Validates assembly identity and selects an RPZ-compatible part |
| Parts catalog | RV-2-RPZ | “2-inch RPZ relief valve cartridge”; unit `each` | Part-order line, shipment match and completion part line |
| Program | BWD-CC-2026 | Brookhaven Water Department Cross-Connection Program, 2026 cycle | Local context only; not a wire field |

These are stable shared reference rows, not transaction records. The single catalog row supports the relief-valve scope; it is not a closed catalog. Do not invent check-valve or full-assembly part numbers. TST-07 / Dana Whitfield is shared by the city and TriCounty, not Summit, and is intentionally not loaded here.

7. **Response Examples**

No public vendor API or OpenAPI specification exists for a plumbing service manager’s work-order console. The handoff payloads are the supplied contract’s business documents, and their keys/enums are fixed there; they are not vendor response envelopes. Live source response shapes were not verified, so no vendor-style JSON is reproduced or invented. Draft should use the supplied wire examples only as the schema contract, not as opening records, and should leave local record/list/pagination/error JSON to its own design.

A successful import stores and returns the received record with all wire values plus local receipt metadata; an exact duplicate returns a native error with no write. A successful export returns the newly exported version. Local readback should expose every version by business ID, including raw payload, current flag, predecessor and timestamps, so a superseded or void record cannot be mistaken for current.