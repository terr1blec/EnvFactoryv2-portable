1. **Direction** — Build **SummitDmeManufacturer**, the manufacturer-side fulfillment console for the BHDME-2026 home-medical-equipment network. It fills the serialized-stock and outbound shipment leg between Prairie DME Supply’s purchase order and Prairie’s later receipt/delivery work, without duplicating hospital, payer, delivery, or home-setup state.

2. **Overview** — The signed-in operator is the order-fulfillment coordinator at Summit DME Manufacturing (`SUM-DME-04`). The two connected workflows are: receive a versioned Prairie DME Supply purchase order, record local acceptance and register/allocate serialized units; then prepare and export a versioned shipment confirmation carrying serial numbers, carrier, tracking, ship date, estimated delivery date and UTC ship timestamp, with correction and void versions. The setting is a fictional network member, so there is no public vendor API or OpenAPI/SDK to reproduce; the fixed BHDME-2026 wire contract is authoritative for payloads, and local record/list/error shapes are simulator adaptations. The design is informed by the business content of X12 855 Purchase Order Acknowledgment and X12 856 Ship Notice/Manifest, and by FDA unique-device-identification serialization requirements ([X12 transaction sets](https://x12.org/products/transaction-sets); [FDA UDI Basics](https://www.fda.gov/medical-devices/unique-device-identification-system-udi-system/udi-basics); [21 CFR Part 830](https://www.ecfr.gov/current/title-21/chapter-I/subchapter-H/part-830)). Scope excludes patient delivery, payer medical-necessity decisions, billing, hospital case management, and the home setup visit.

   At `2026-09-14T14:00:00Z`, Summit holds reference data only: no purchase order, acceptance record, serialized unit, shipment, or draft. The network order `DME-2026-0042` is held by Prairie, not Summit. The future `DME-2026-0043`/`SHP-2026-4473` handoff examples are illustrative, not opening records.

3. **Entities**

   - **EquipmentItem** — Fixed equipment catalog used to validate the incoming `item_code` and local stock registrations. Fields: `code` (string, closed season catalog), `description` (string). The incoming PO also carries `item_description`; preserve that wire value rather than replacing it from the catalog. Representative codes: `E0470` Bi-level PAP device; `E1390` Oxygen concentrator; `E0601` CPAP device; `E0302` Bariatric hospital bed.

   - **SerializedUnit** — Local manufacturer inventory record for one physical unit. Fields: `item_code` (FK to EquipmentItem), `serial_number` (non-empty opaque string), `inventory_status` (local enum such as `AVAILABLE`, `RESERVED`, `SHIPPED`, `RETIRED`), optional reservation link (`purchase_order_id`, `purchase_order_version`, `draft_id`), optional shipment link (`shipment_id`, `shipment_version`), and local timestamps. `(item_code, serial_number)` is unique. The wire treats serials as opaque strings; do not invent a format validation beyond non-empty uniqueness. One serialized unit equals one unit of `quantity`.

   - **ReceivedPurchaseOrder** — Verbatim local copy of one Prairie DME Supply `purchase_order` wire version. All wire fields are retained exactly: `network_id`, `purchase_order_id`, `purchase_order_version`, `purchase_order_status`, `supplier_id`, `manufacturer_id`, `auth_decision_id`, `auth_decision_version`, `item_code`, `item_description`, `quantity` (positive integer each), `ship_to_name`, `ship_to_street`, `ship_to_city`, `ship_to_state`, `ship_to_postal_code`, `needed_by_date`, `created_at`, `supersedes_version`. Add local `received_at` and `is_current`. `purchase_order_status` is producer-owned and is never rewritten by Summit. The auth-decision fields are preserved citations only; Summit does not evaluate or store payer decisions.

   - **PurchaseOrderAcceptance** — Local, non-wire acceptance record for one exact received PO version. Fields: `purchase_order_id`, `purchase_order_version`, `acceptance_status` (`ACCEPTED`, `BACKORDERED`, or `REJECTED`), `accepted_at` (UTC), optional local `note`. It is not a PO version and is not exported to Prairie. A new PO version makes the prior acceptance historical and requires a new acceptance before shipment.

   - **Shipment** — Verbatim exported `shipment_confirmation` record. All wire fields are retained exactly: `network_id`, `shipment_id`, `shipment_version`, `shipment_status`, `purchase_order_id`, `purchase_order_version`, `manufacturer_id`, `item_code`, `quantity`, `serial_numbers` (array of strings, one per unit), `carrier`, `tracking_number`, `ship_date`, `estimated_delivery_date`, `shipped_at`, `supersedes_version`. Add local `exported_at` and `is_current`. `shipment_status` is limited for this producer to `SHIPPED` and `VOID`; `DELIVERED` remains in the shared enum but is not authorized here because Summit receives no carrier or Prairie delivery evidence. Prior versions remain readable.

   - **ShipmentDraft** — Local unsent working copy. Fields: `draft_id`; `purpose` (`FIRST`, `CORRECTION`, `VOID`); `purchase_order_id` and `purchase_order_version`; `base_shipment_id` and `base_shipment_version` for corrections/voids; planned `shipment_id`, `shipment_version`, `supersedes_version`; candidate wire values for serials, carrier, tracking, dates and timestamp; and reserved serial set. Drafts are discardable and never visible to Prairie.

4. **Tools**

   - **`import_purchase_order`** — Receive one Prairie-to-Summit `purchase_order` wire. Validate `network_id = BHDME-2026`, `manufacturer_id = SUM-DME-04`, `supplier_id = PRA-DME-01`, positive integer `quantity`, catalog `item_code`, ISO dates/timestamps, and version rules: `purchase_order_version >= 1`; `supersedes_version` null iff version 1, otherwise equal to `version - 1`. Store every wire value verbatim and make the highest version current. An exact duplicate import returns a native error without any write; the same business ID and version with different values is a version collision and is also refused without a write. Importing a higher version does not require the predecessor to be present.

   - **`get_purchase_order` / `list_purchase_orders`** — Public readback by `purchase_order_id`, optional version, supplier, item code, status, and `current_only`. Return all retained wire values plus local `received_at`, currentness, and a summary of local acceptance. Never synthesize a missing PO version.

   - **`record_purchase_order_acceptance`** — Record or replace Summit’s local acceptance for one exact current PO version. Only a current PO whose producer-owned status is `OPEN` or `CONFIRMED` may be accepted; `CANCELLED` and `SHIPPED` are refusal states. `ACCEPTED` enables shipment drafting; `BACKORDERED` and `REJECTED` do not. This operation emits no wire and does not reserve serials.

   - **`register_serialized_units`** — Add locally manufactured/available units for an `item_code` and array of serial numbers. Validate catalog code, non-empty unique serials, and uniqueness of `(item_code, serial_number)` across local inventory. Atomic: a duplicate serial refuses the whole registration. This is a local stock-intake capability, not a peer handoff. At opening the inventory is empty; the first shipment therefore needs units registered through this path.

   - **`list_serialized_inventory`** — Read stock by item code, serial number, inventory status, reservation, or shipment. Expose serial-level availability so the operator can allocate the exact `quantity` required.

   - **`create_shipment_draft`** — Start a first shipment for a current PO version. Require a current `ACCEPTED` local acceptance for that exact PO version, a producer PO status of `OPEN` or `CONFIRMED`, and no non-void current shipment already covering that PO version. Generate the operational `shipment_id` locally, set planned version 1 and `supersedes_version` null, and fix `item_code` and `quantity` from the PO. Serials, carrier, tracking and dates remain to be filled.

   - **`update_shipment_draft`** — Set serial numbers, carrier, tracking number, ship date, estimated delivery date and shipped-at timestamp. Require `serial_numbers.length == quantity`; reserve the selected available serials for this draft and release the draft’s prior reservation if the selection changes. Reject stale drafts whose PO version is no longer current, and refuse known-invalid values rather than exporting them.

   - **`create_shipment_correction_draft`** — Clone a current non-void shipment into a new draft with the same `shipment_id`, the next integer version, and `supersedes_version` equal to the base version. Permit correction of serial numbers, carrier, tracking, ship date, estimated delivery date, and shipped-at time. Do not permit independent correction of `purchase_order_id`, `purchase_order_version`, `item_code`, or `quantity`; a wrong PO or item requires voiding the shipment and creating a new shipment ID.

   - **`create_shipment_void_draft`** — Clone a current non-void shipment into a terminal `VOID` version with the same `shipment_id`, next integer version, and prior version as `supersedes_version`. All wire fields remain populated and non-null; the status changes to `VOID`. Once voided, that shipment ID has no further version; a replacement shipment uses a new `shipment_id` at version 1.

   - **`discard_shipment_draft`** — Delete an unsent draft and release any reserved serials. No wire is produced and no prior shipment version changes.

   - **`export_shipment_confirmation`** — The only outbound handoff to Prairie DME Supply. Validate the complete draft, current PO version, current `ACCEPTED` acceptance, PO status not `CANCELLED`/`SHIPPED`, serial count equal to quantity, all serials available/reserved for this draft, version/supersedes integrity, fixed `network_id`/`manufacturer_id`, non-empty carrier/tracking, and date/timestamp consistency. On success, write an immutable shipment version, mark it current, mark its serials `SHIPPED`, and for a correction release serials no longer used. For a void, write status `VOID` and release the serials because the void asserts no valid shipment; physical reconciliation remains outside this console. Refuse stale or incomplete drafts without emitting a wire.

   - **`get_shipment` / `list_shipments`** — Public readback by `shipment_id`, optional version, purchase order, currentness and status. Return every exact wire value and the full version history.

   - **`list_reference_data`** — Return network members, equipment catalog and carrier labels. No patient, address, diagnosis, payer-decision or billing lookup is part of this console.

5. **State & Rules**

   - **Opening state.** At `2026-09-14T14:00:00Z` Summit has reference data only. It holds no `DME-2026-0042`, no `DME-2026-0043`, no acceptance, no serialized unit, no shipment and no draft. The illustrative future shipment values are not events and must not be preloaded.

   - **PO version currentness.** For one `purchase_order_id`, current means the highest `purchase_order_version`. A higher version supersedes without mutating the prior row. Prior acceptance and prior draft work remain historical but cannot authorize a shipment against the new version. Summit accepts legal later producer versions even if it does not hold the predecessor; it still enforces `supersedes_version` as null for v1 and `version - 1` for later versions. Exact duplicates and version collisions are refused without writes.

   - **Producer-owned PO status.** Summit never writes `purchase_order_status` and never exports a PO acknowledgment or revised PO. The only Summit export is the shipment confirmation. A current PO marked `CANCELLED` cannot be accepted or shipped; a current PO marked `SHIPPED` is treated as already dispatched by the producer and is likewise refused for a new shipment.

   - **Local acceptance gate.** Shipment drafting requires a current local `ACCEPTED` record for the exact current PO version. This is a local control, not a shared wire rule; `BACKORDERED` and `REJECTED` block shipment. Acceptance does not itself reserve stock or prove physical completion.

   - **Serial inventory.** Stock starts empty under the opening facts. Units become available only through local registration. A serial is reserved when selected on a draft, released when the draft is discarded or corrected away, and marked shipped on export. A correction with changed serials releases the prior serials and ships the replacement serials. A void releases the shipment’s serials for a later new shipment. Serial values are opaque; `serial_numbers` must contain exactly `quantity` entries and each entry must be unique within the shipment.

   - **Shipment lifecycle.** First shipment: version 1, `supersedes_version = null`, status `SHIPPED`. Correction: same `shipment_id`, next integer version, `supersedes_version = previous version`, status `SHIPPED`; base must be current and non-void. Void: same `shipment_id`, next integer version, `supersedes_version = previous version`, status `VOID`; base must be current and non-void. A voided ID is terminal. A replacement shipment gets a new `shipment_id` at version 1. Prior versions remain readable.

   - **Correction scope.** A shipment correction may fix wrong serials, carrier, tracking number, ship date, estimated delivery date or shipped-at time. Because a shipment must match the PO it cites, it may not independently change `purchase_order_id`, `purchase_order_version`, `item_code` or `quantity`; use a void plus a new shipment for a wrong order or item. Unsent wrong drafts must be discarded, not exported.

   - **Time and units.** `ship_date`, `needed_by_date` and `estimated_delivery_date` are ISO calendar dates interpreted in `America/Denver`; `created_at`, `shipped_at`, `received_at` and `exported_at` are ISO 8601 UTC. A shipment’s `shipped_at` must fall on its `ship_date` in `America/Denver`, and `estimated_delivery_date` must not precede `ship_date`. `needed_by_date` is a planning date; a past due date may be flagged but is not a hard export refusal. Quantities are positive integers in each. The season window `2026-09-01`–`2027-03-31` is shared reference context; the shared contract does not impose a manufacturer shipment-date deadline beyond the PO/date checks above.

   - **Authority and separation.** Summit must hold the current received PO before shipping, and its shipment confirmation transfers custody to the carrier and then to Prairie on receipt; it is not patient delivery, payer approval or billing. Summit does not receive or validate the payer decision, does not see `patient_reference`, and does not set `DELIVERED`. A caller cannot assert a PO version Summit has not received, change the fixed manufacturer identity, mark a shipment delivered, or rewrite a received PO.

   - **Wire invariants.** No shipment wire field is null; `serial_numbers` is an array of strings with one entry per unit; `quantity` is integer each; `shipment_status` is only `SHIPPED` or `VOID` for this producer; `supersedes_version` is null only for version 1. Local audit fields such as `exported_at`, acceptance notes and reservation IDs stay outside the wire.

6. **Reference Data**

   **Network members** — required to validate identities and display the counterparty.

   | ID | Name | Relevant role |
   |---|---|---|
   | `BHDME-2026` | Black Hills DME Network | Shared network identifier |
   | `BH-HOSP-01` | Black Hills Regional Hospital | Hospital/ordering context |
   | `PRA-DME-01` | Prairie DME Supply | PO producer and shipment-confirmation recipient |
   | `GPA-2026` | Great Plains Advantage | Payer referenced on PO auth citation |
   | `SUM-DME-04` | Summit DME Manufacturing | This console’s fixed manufacturer identity |
   | `FHR-07` | Frontier Home Respiratory | Home-health agency, context only |

   **Equipment catalog** — validates `item_code` and stock registration.

   | Code | Description |
   |---|---|---|
   | `E0470` | Bi-level PAP device |
   | `E1390` | Oxygen concentrator |
   | `E0601` | CPAP device |
   | `E0302` | Bariatric hospital bed |

   **Carrier labels** — local convenience list; the wire `carrier` is a non-empty string, not a closed enum.

   | Carrier |
   |---|
   | `UPS` |
   | `FedEx` |
   | `USPS` |

   **Prerequisite stock.** No serialized unit is a shared reference row. The opening facts leave Summit’s inventory empty, so a reachable first shipment requires local registration of units, for example two `E0470` units with opaque unique serials such as `BPAP-26-005101` and `BPAP-26-005102`. These are simulator-local stock examples, not opening records; do not reuse the illustrative future serial `BPAP-26-004872` as a committed opening value.

7. **Response Examples** — No public vendor API, OpenAPI specification or SDK exists for the fictional Summit DME Manufacturing, so there are no verified source response shapes to reproduce. The authoritative payloads are the supplied fixed handoff objects: Summit consumes `purchase_order` and produces `shipment_confirmation`; the supplied future examples are not opening records. Do not add a vendor envelope, `data` wrapper, alternate field names, or an X12 855/856 envelope. Local list/readback/pagination/error JSON is left to Draft.

   The standards relationship is conceptual, not an exact vendor mapping: X12 856 informs the shipment-notice business content (carrier, tracking, item/serial and shipment dates); X12 855 informs the purpose of purchase-order acknowledgment, but Summit emits no 855; FDA UDI/GS1 serialization informs unique serial handling ([GS1 General Specifications](https://www.gs1.org/standards/general-specifications)). The flat JSON wire, local acceptance, serial inventory and version/void semantics are BHDME-2026 simulator adaptations, not an X12 or vendor API. Exact current text of the cited standards was not re-opened in this pass; unresolved local choices are the operational ID format, pagination/error envelopes and whether Draft seeds local stock or requires registration before the first shipment.