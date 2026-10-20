# Research Report: OceanCargoFreightForwardingDesk

## 1. Direction
An **ocean freight forwarding operations desk** for a single forwarder that owns the international cargo-transport layer — commercial shipping documents, carrier bookings, house/master bills of lading, container equipment tracking, demurrage/detention free-time clocks, and the COGSA-driven cargo-claim/suit limitation — filling the gap between the parcel-shipping desks (small package) and the CBP entry desk (US import duty). Counterparties (shipper, consignee, notify party, carriers) live in desk state, so every workflow completes with this environment alone.

## 2. Overview
The desk models a freight forwarder / non-vessel operating common carrier (NVOCC) running ocean import/export cargo for its clients. The core resource is the **ShipmentFolder** (commercial invoice + packing list + cargo lines, with parties and Incoterm). The forwarder **books** that cargo onto a **CarrierSailing** projection (vessel/voyage, ports, cutoffs), issues a **BillOfLading** (house HBL the forwarder issues, and master MBL from the carrier), tracks the cargo and containers through **CargoMilestones**, computes **demurrage/detention** free-time obligations, and settles **freight invoices** against counterparties. All dated obligations (freight payment, cargo suit limitation, demurrage/detention empty-return, doc-cutoff) are computed on demand against `DeskProfile.today`.

Authoritative sources this report reproduces (by name, not link): **DCSA (Digital Container Shipping Association)** Industry Blueprint and eBL/event data model; **ICC Incoterms 2020**; **US Carriage of Goods by Sea Act (COGSA), 46 U.S.C. §30701 et seq.** and **Hague-Visby Rules**; **US Federal Maritime Commission** NVOCC/OTI rules and **SCAC** codes; **ISO 6346** container-equipment reference formatting; and standard ocean-carrier/terminal **demurrage & detention tariff** terms. No endpoints are invented that I am unsure exist.

## 3. Entities
All ids are desk-generated strings with domain prefixes (`cp_`, `sal_`, `sf_`, `ln_`, `bk_`, `cntr_`, `bl_`, `ms_`, `fi_`).

- **DeskProfile** — forwarder identity seed; all temporal derivations read `today`.
  - `forwarder_id` (string), `forwarder_name` (string)
  - `scac_code` (string, 4 letters, e.g. 4-letter forwarder SCAC)
  - `fmc_license_number` (string, FMC OTI/NVOCC license)
  - `nvo_cc_status` (string enum: `nvo_cc_registered` | `none`)
  - `contact` (object: email, phone)
  - `policy_windows` (map): `freight_payment_due_days` (int), `cargo_claim_notice_days` (int, 3 per COGSA), `suit_limitation_years` (int, 1 per COGSA), `demurrage_claim_window_days` (int), `detention_claim_window_days` (int)
  - `today` (datetime, simulated current date)

- **ReferenceTable** — controlled vocabularies and constants (Incoterms, container types, milestone codes, charge kinds, B/L types/statuses, freight terms, roles, currencies, error codes).

- **Counterparty** — trading/logistics partner.
  - `counterparty_id` (cp_), `name` (string), `role` (enum: `shipper`|`consignee`|`notify_party`|`carrier`|`forwarder`|`other`)
  - `scac_code` (string, required for role=carrier), `fmc_license_number` (string, optional)
  - `address` (object: line1, city, state, postal_code, country), `contact` (object)
  - `status` (enum: `active`|`inactive`), `created_at`

- **CarrierSailing** — read-only carrier projection (like the policy projection in the claims desk): the vessel/voyage/ports and its commercial terms.
  - `sailing_id` (sal_), `carrier_scac` (string), `carrier_name` (string), `service_code` (string)
  - `vessel_imo` (string), `vessel_name` (string), `voyage_number` (string)
  - `port_of_loading` (string, UN/LOCODE + name), `port_of_discharge` (string)
  - `cut_off_cargo` (datetime), `cut_off_docs` (datetime), `etd` (datetime), `eta` (datetime)
  - `free_time_demurrage_days` (int), `free_time_detention_days` (int)
  - `demurrage_rate_usd_per_day` (decimal), `detention_rate_usd_per_day` (decimal)
  - `freight_quote_usd` (decimal), `currency` (string, default USD)
  - `status` (enum: `open`|`closing`|`sailed`|`cancelled`)

- **ShipmentFolder** — the unit of work; the commercial bundle.
  - `folder_id` (sf_), `forwarder_reference` (string)
  - `mode` = `ocean`
  - `commercial_invoice` (object: number, date, total_value_usd, currency, exporter_name, buyer_name)
  - `packing_list` (object: number, date, package_units, gross_weight_kgs, measurement_cbm)
  - `shipper_id` (cp_), `consignee_id` (cp_), `notify_party_id` (cp_)
  - `incoterm` (enum, Incoterms 2020 list), `incoterm_place` (string)
  - `freight_terms` (enum: `prepaid`|`collect`)
  - `cargo_ready_date` (date), `status` (enum: `draft`|`booked`|`bl_issued`|`completed`), `created_at`

- **CargoLine** — one description/HTS/weight/volume/value line in the folder.
  - `line_id` (ln_), `folder_id`, `description` (string), `hs_code` (string)
  - `units` (int), `gross_weight_kgs` (decimal), `volume_cbm` (decimal), `value_usd` (decimal)

- **Booking** — the capacity request placed on a sailing; gated by cargo/doc cutoffs.
  - `booking_id` (bk_), `folder_id`, `sailing_id`, `carrier_booking_reference` (string, carrier-issued)
  - `confirmed` (bool), `equipment_type` (enum), `number_of_containers` (int)
  - `freight_quote_usd` (decimal), `currency`
  - `cut_off_cargo`, `cut_off_docs` (copied from sailing at booking time)
  - `status` (enum: `requested`|`confirmed`|`loaded`|`sailed`|`cancelled`), `created_at`

- **Container** — equipment assigned to a booking; drives demurrage/detention.
  - `equipment_reference` (string, ISO 6346 e.g. `MEDU4811237`), `equipment_type` (enum), `seal_number` (string)
  - `booking_id`, `milestone` (enum: `available`|`loaded`|`discharged`|`gate_out`|`empty_returned`)
  - `gate_out_at` (datetime), `empty_return_at` (datetime), `discharged_at` (datetime)

- **BillOfLading** — the transport document lifecycle (HBL/MBL).
  - `bl_id` (bl_), `bl_type` (enum: `HBL`|`MBL`), `bl_number` (string, e.g. HBL `FWX22088413`; MBL issued by carrier)
  - `folder_id`, `booking_id`
  - `shipper`, `consignee`, `notify_party` (counterparty snapshots)
  - `vessel`, `voyage`, `port_of_loading`, `port_of_discharge`
  - `marks_and_numbers` (string), cargo description summary, `gross_weight_kgs`, `measurement_cbm`
  - `freight_terms`, `freight_charge_usd` (decimal), `currency`
  - `number_of_originals` (int, 0-3), `originals_presented` (int, default 0)
  - `issue_date` (date), `place_of_issue` (string), `incoterm`
  - `status` (enum: `draft`|`issued`|`surrendered`|`delivered`), `surrendered_at`, `created_at`, `updated_at`

- **CargoMilestone** — one tracking event; the forwarder's evidence of movement.
  - `milestone_id` (ms_), `booking_id` (or `folder_id`), `container_id` (optional)
  - `event_classifier` (enum: `EST`|`ACT`|`REQ`), `event_code` (enum below), `event_datetime`
  - `location_unlocode` (string), `recorded_at`

- **FreightInvoice** — the forwarder's financial settlement.
  - `invoice_id` (fi_), `folder_id`, `booking_id`
  - `invoice_number` (string, M/N #), `kind` (enum: `receivable`|`payable`)
  - `payor_id`/`payee_id` (cp_), `issue_date`, `due_date`
  - `lines` (array of `{charge_kind, description, amount_usd}`), `total_usd` (decimal), `currency`
  - `status` (enum: `draft`|`issued`|`paid`|`overdue`), `paid_at`, `payment_reference`

- **Deadline** — derived dated-obligation inventory (like other desks' `list_deadlines`).
  - `deadline_id`, `kind`, `subject_type`, `subject_id`, `obligation`, `basis_at`, `due_at`, `hours_remaining`, `status` (`met`|`open`|`at_risk`|`missed`), `consequence`

- **DeskEvent** — append-only audit ledger mirroring every state advance.
  - `event_id`, `entity_ref`, `type`, `source`, `created_at`, `payload_ref`

## 4. Tools (30)
Name — goal — parameters (types); omitted validation errors are in §5.

1. `get_desk_profile` — seed forwarder identity, SCAC, FMC license, policy windows, and `today`. ()
2. `get_reference_data` — discover enums/constants. (`table`, `query`, `limit`)
3. `list_counterparties` — find cp_ ids by role/name/country. (`role`, `name_contains`, `limit`)
4. `get_counterparty` — read one; confirm carrier SCAC or shipper status. (`counterparty_id`)
5. `create_counterparty` — onboard a shipper/consignee/notify/carrier. (`name`, `role`, `scac_code`, `fmc_license_number`, `address`, `contact`)
6. `list_carrier_sailings` — find open sailings with ETD/ETA, cutoffs, free-time and rates, for booking. (`port_of_loading`, `port_of_discharge`, `status`, `limit`)
7. `get_carrier_sailing` — read one sailing (the carrier projection). (`sailing_id`)
8. `create_shipment_folder` — open the folder with parties, commercial invoice, packing list, Incoterm and freight terms. Returns generated `sf_` id. (`shipper_id`, `consignee_id`, `notify_party_id`, `commercial_invoice`, `packing_list`, `incoterm`, `incoterm_place`, `freight_terms`, `forwarder_reference`)
9. `get_shipment_folder` — read folder + cargo lines + linked booking/BL. (`folder_id`, `include_lines`)
10. `list_shipment_folders` — work queue by status/incoterm/cargo-ready window. (`status`, `incoterm`, `forecast`, `limit`)
11. `add_cargo_line` — append description/HTS/weight/volume/value. (`folder_id`, `description`, `hs_code`, `units`, `gross_weight_kgs`, `volume_cbm`, `value_usd`)
12. `create_booking` — place a booking on a sailing; errors if the sailing is `sailed/cancelled` or the folder isn't `draft`. Returns generated `bk_` id and the derived cargo/doc cutoff deadlines. (`folder_id`, `sailing_id`, `equipment_type`, `number_of_containers`)
13. `get_booking` — read a booking with equipment and cutoff clocks. (`booking_id`)
14. `list_bookings` — queue by status/carrier/sailing. (`status`, `carrier_scac`, `sailing_id`, `limit`)
15. `confirm_booking` — record the carrier confirmation and carrier_booking_reference; BL issuance and gate-in require `confirmed=true`. (`booking_id`, `carrier_booking_reference`)
16. `assign_containers` — attach ISO 6346 equipment references/seals to a confirmed booking; validates reference checksum. (`booking_id`, `equipment_references`, `seal_numbers`)
17. `get_container` — read equipment + derived free-time deadlines. (`equipment_reference`, `booking_id`)
18. `list_containers` — equipment queue by milestone/booking. (`booking_id`, `milestone`, `limit`)
19. `issue_bill_of_lading` — issue an HBL (forwarder-issued) or MBL; requires confirmed booking; in draft any cargo field can change; emitting sets status `issued`. Returns `bl_id` + number. (`booking_id`, `bl_type`, `bl_number`, `number_of_originals`, `freight_terms`, `freight_charge_usd`)
20. `get_bill_of_lading` — read a BL for verification/surrender/COGSA. (`bl_id`, `bl_number`)
21. `list_bills_of_lading` — BL work queue by type/status/carrier. (`bl_type`, `status`, `carrier_scac`, `limit`)
22. `surrender_bill_of_lading` — mark originals surrendered (telex release) so cargo may be delivered at destination; records `surrendered_at`. (`bl_id`, `present_originals`)
23. `record_cargo_milestone` — record a DCSA-style event (gate-in, loaded, sailed, arrived, discharged, gate-out, empty returned). Advancing into `gate_out`/`empty_returned` pins the demurrage/detention clocks. (`booking_id`, `container_id`, `event_code`, `event_classifier`, `event_datetime`, `location_unlocode`)
24. `list_cargo_milestones` — audit tracking events for a booking/folder. (`booking_id`, `container_id`, `event_code`, `limit`)
25. `compute_demurrage_detention` — materialise free-time balances and accrued charges for a booking's containers against `today`. (`booking_id`, `as_of`)
26. `create_freight_invoice` — raise a receivable to the payor (under the Incoterm/freight terms) or a payable to the carrier; computes `due_date` from the policy window. (`folder_id`, `king`→`kind`, `payor_id`, `lines`)
27. `record_freight_payment` — record settlement of an issued invoice (receivable collection or carrier payment); sets `paid`/`overdue`. (`invoice_id`, `payment_amount_usd`, `paid_at`, `payment_reference`)
28. `list_freight_invoices` — payables/receivables queue by status/kind/due window. (`kind`, `status`, `due_before`, `limit`)
29. `list_deadlines` — derived obligation inventory: freight payment, doc cutoff, cargo gate-in, suit limitation, demurrage/detention empty-return. (`kind`, `subject_id`, `horizon_hours`, `include_overdue`)
30. `check_compliance` — audit gate recomputing all clocks and cross-checking booking confirmation, BL issuance/surrender, freight settlement, equipment empty-return, COGSA notice/suit; returns violations/warnings with consequence. (`folder_id` or `booking_id`, `horizon_hours`)

**Representative source operations excluded as redundant/peripheral:** the full DCSA eBL amended/issued/amended-after-issue endpoint matrix (HBL amendment is handled in `draft` before issuance; post-issue amendment folds into surrender/reissue), the carrier's empty-depot/terminal placement APIs (folded into the CarriersSailing projection), a ledger/bank reconciliation (kept to the simple `record_freight_payment`), email/EDI message forwarding, tariff publication, insurance desk (owned by the parcel desks), and multi-leg multimodal waybills (out of scope for the ocean layer).

## 5. State & Rules
- **Booking**: `requested → confirmed → loaded → sailed` (or `cancelled`). `confirm_booking` is required before `assign_containers`, `issue_bill_of_lading`, or cargo gate-in. Confirmation before `cut_off_cargo` is a hard clock (list_deadlines exposes it).
- **Bill of Lading**: `draft → issued → surrendered → delivered`. Only a `draft` BL is mutable; issuing fixes cargo/parties (an `issued` BL must be surrendered/reissued, never edited). Conventional-statement "3/3 originals": set on issue; surrender requires presenting/telexing originals (`originals_presented`).
- **COGSA clocks** (46 U.S.C. §30701): written notice of loss/damage within **3 days** of delivery (`policy_windows.cargo_claim_notice_days`), and cargo suit within **1 year** of delivery or date goods should have been delivered (`suit_limitation_years`). These drive `list_deadlines`/`check_compliance` consequences once cargo reaches `delivered`.
- **Freight terms / Incoterms**: `prepaid` — freight due at origin before original BL release; `collect` — due at destination before cargo delivery. The `payor` is determined by the Incoterm (e.g., CIF/CFR/CIP/CPT → seller pays; FOB/FCA/EXW → buyer pays ocean freight); `create_freight_invoice` validates the payor role against the Incoterm and freight terms.
- **Demurrage & detention free time**: demurrage at the port/Terminal runs from discharge; detention on the chassis/container runs from `gate_out` to `empty_return`. Free-time days from the sailing's tariff (`free_time_demurrage_days`, `free_time_detention_days`); per-container-per-day charge rates apply after free time. `compute_demurrage_detention` and `list_deadlines` mark these as open/at-risk/missed against `DeskProfile.today`. Counterparties may dispute within the `demurrage_claim_window_days`/`detention_claim_window_days`.
- **Milestone sanity**: all `ACT` events share one booking; disjoint/late events (e.g., `discharged` before `loaded`) are rejected. `gate_out`/`empty_returned` must be chronologically ordered after `discharged` for the same container.
- **Cutoff**: cargo and document cutoffs are frozen at booking time and never mutate; sailing cancellation invalidates pending bookings.
- **Settlement**: an invoice is `draft → issued → paid/overdue`. `record_freight_payment` may over/under-settle; short-pay keeps the balance `issued` (→`overdue` at due date); the desk does not hold an internal bank ledger.
- All dates/obligations are derived on demand from `DeskProfile.today`; nothing is stored as overdue — status is computed at read time.

## 6. Reference Data (seeded)
- **Incoterms 2020** (11): EXW, FCA, FAS, FOB, CFR, CIF, CPT, CIP, DAP, DPU, DDP — with `mode` ("any" vs "sea/inland waterway") and `freight_payer` hint.
- **Container / equipment types**: 20GP, 40GP, 40HC, 45HC, 20RE, 40RH.
- **Milestone event codes** (DCSA-flavoured): CARGO_GATE_IN, CARGO_GATE_OUT, LOADED_ON_VESSEL, VESSEL_DEPARTED, VESSEL_ARRIVED, DISCHARGED, EMPTY_RETURNED, DELIVERED.
- **Charge kinds** (12): OCEAN_FREIGHT, BAF, THD (terminal handling), DTHC, DOC (documentation), ADMIN, CFS (container freight station), LOCAL_DELIVERY, CUSTOMS_CLEARANCE, DEMURRAGE, DETENTION, OTHER.
- **Bill of lading types**: HBL, MBL. **B/L statuses**: draft, issued, surrendered, delivered. **Freight terms**: prepaid, collect.
- **Counterparty roles**: shipper, consignee, notify_party, carrier, forwarder, other.
- **UN/LOCODE ports** (~12): INNSA Nhava Sheva, GBSOU Southampton, GBFSX Felixstowe, DEHAM Hamburg, NLRTM Rotterdam, USNYC New York/Newark, USLAX Los Angeles, CNSHA Shanghai, SGSIN Singapore, AESAE Jebel Ali, ESVLC Valencia, BRSSZ Santos.
- **Currencies**, **statuses**, **error codes** (e.g., `BOOKING_UNCONFIRMED`, `BL_NOT_DRAFT`, `EQUIPMENT_INVALID_CHECKSUM`, `FREIGHT_TERMS_MISMATCH`, `MILESTONE_OUT_OF_ORDER`).

## 7. Response Examples
Responses follow the real industry/DCSA conventions (camelCase HTTP bodies, ISO 8601 datetimes, UN/LOCODE ports, ISO 6346 equipment).

**create_booking success**
```json
{
  "booking_id": "bk_9f3a55c2",
  "carrier_booking_reference": null,
  "folder_id": "sf_7b1e90d4",
  "sailing_id": "sal_2026-06-14-MAERSK-AL8XF",
  "confirmed": false,
  "equipment_type": "40HC",
  "number_of_containers": 1,
  "freight_quote_usd": 5150.00,
  "currency": "USD",
  "cut_off_cargo": "2026-06-16T12:00:00Z",
  "cut_off_docs": "2026-06-16T16:00:00Z",
  "status": "requested",
  "created_at": "2026-06-09T14:03:11Z"
}
```

**list_carrier_sailings (list/pagination envelope)**
```json
{
  "sailings": [
    {
      "sailing_id": "sal_2026-06-14-MAERSK-AL8XF",
      "carrier_scac": "MAEU",
      "carrier_name": "Maersk Line",
      "vessel_name": "MSC TESSA",
      "voyage_number": "UK418E",
      "port_of_loading": "INNSA Nhava Sheva",
      "port_of_discharge": "GBSOU Southampton",
      "etd": "2026-06-18T02:00:00Z",
      "eta": "2026-07-03T06:00:00Z",
      "free_time_demurrage_days": 7,
      "free_time_detention_days": 4,
      "status": "open"
    }
  ],
  "total": 27,
  "page": 0,
  "next_page_token": "c2FsLTIwMjYtMDctMDEt..."
}
```

**get_bill_of_lading success**
```json
{
  "bl_id": "bl_2c1afe77",
  "bl_type": "HBL",
  "bl_number": "FWX22088413",
  "folder_id": "sf_7b1e90d4",
  "booking_id": "bk_9f3a55c2",
  "shipper": {"counterparty_id":"cp_11","name":"Anand Exports Pte"},
  "consignee": {"counterparty_id":"cp_12","name":"Norham Chemicals Ltd"},
  "notify_party": {"counterparty_id":"cp_14","name":"Norham Chemicals — Southampton"},
  "vessel": {"name":"MSC TESSA","imo":"9218444","voyage":"UK418E"},
  "ports": {"port_of_loading":"INNSA Nhava Sheva","port_of_discharge":"GBSOU Southampton"},
  "cargo": {"marks_and_numbers":"NH/2026\n13 CTNS","description":"CHEMICAL SPARE PARTS AS PER INV 2026-118","gross_weight_kgs":1310.00,"measurement_cbm":7.4},
  "freight": {"terms":"collect","charge_usd":1500.00,"currency":"USD"},
  "originals": {"number":3,"presented":0},
  "issue": {"date":"2026-06-18","place":"MUMBAI"},
  "incoterm":"CIF",
  "status":"issued",
  "created_at":"2026-06-18T09:00:00Z",
  "updated_at":"2026-06-18T09:00:00Z"
}
```

**compute_demurrage_detention (derived balances)**
```json
{
  "booking_id": "bk_9f3a55c2",
  "as_of": "2026-07-03T00:00:00Z",
  "equipment": [
    {
      "equipment_reference": "MEDU4811237",
      "equipment_type": "40HC",
      "milestone": "gate_out",
      "gate_out_at": "2026-07-02T10:00:00Z",
      "free_time_detention_days": 4,
      "detention_free_until": "2026-07-06T10:00:00Z",
      "empty_return_due_at": "2026-07-06T10:00:00Z",
      "accrued_detention_days": 0,
      "est_detention_charge_usd": 0.0
    }
  ],
  "demurrage": {"free_until":"2026-07-10T06:00:00Z","accrued_days":0,"est_charge_usd":0.0},
  "obligation_status": "open"
}
```

**error envelope (DCSA-style)**
```json
{
  "errors": [
    {
      "code": "BOOKING_UNCONFIRMED",
      "title": "Booking not confirmed",
      "detail": "Bill of lading cannot be issued against booking bk_9f3a55c2 before the carrier booking reference is confirmed.",
      "httpStatusCode": 409
    }
  ]
}
```