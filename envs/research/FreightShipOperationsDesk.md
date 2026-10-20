**1. Direction**

A **Freight Shipping & Carrier-Integration Operations Desk** (`FreightShipOperationsDesk`) for a single fulfillment / 3PL operator who books physical parcel freight through one carrier-aggregator platform, modelled on the published **EasyPost API v7** (docs.easypost.com) and its carrier-specific claims/settlement guidance. It fills the physical-logistics gap in a set that today owns only passenger air ticketing (AirlineOrderTicketingDesk) and theatrical DCP shipment (TheatricalReleaseDistributionDesk): it gives parcel freight a standing desk with its own carriers, rates, labels, trackers, insurance and claims, all self-contained in desk state.

**2. Overview**

The operator (the *workspace*) is a shipper/3PL coordinating outbound parcel shipments for a merchant (aligned with ReceivablesCollectionDesk's billing merchant) across multiple carriers it has onboarded. The core resource chain is: **CarrierAccount** (which carriers/accounts may price and carry) → **Address** (`adr_*`) → **Parcel** (`prcl_*`) → optionally **CustomsInfo/CustomsItem** (`cstinfo_*`/`cstitem_*`) for cross-border → **Shipment** (`shp_*`) which bundles to/from addresses and a parcel and returns a set of **Rate** (`rate_*`) options from each enabled carrier → **buy_shipment** selects one rate and produces a **PostageLabel** and a **Tracker** (`trk_*`) whose status lifecycle drives the desk's dated obligations → optional **Insurance** (`ins_*`) on a purchased shipment → and a **Claim** (`clm_*`) filed against a carrier for loss/damage when a tracker ends in `undelivered`/`delivery_failed` or a delivered package arrives damaged. **refund_shipment** reclaims a never-used label. Every state advance is mirrored onto an append-only **DeskEvent** ledger, and a computed **ShipmentDeadline** inventory reconciles what must be bought, tracked, claimed or refunded against `WorkspaceProfile.today` and the carrier policy windows seeded in the desk.

**3. Entities**

(Sources: EasyPost API v7 docs — v2 Shipments, Addresses, Parcels, Trackers, Insurance, Claims, CarrierAccounts, Customsinfo.)

All EasyPost objects are camelCase and live in test mode (`"mode": "test"`); amounts are strings of minor units (US cents); timestamps are RFC3339 UTC.

- **WorkspaceProfile** — desk seed. `name`, `organization_name`, `easy_post_account_id`, `api_version` ("v2"), `production` (false), `label_formats` ["PNG","ZPL"], `default_carrier_accounts` (list of `ca_*`), `default_insurance_provider` ("CarrierInsurance" / "EasyPostInsurance"), `policy_windows` (map: international_departure_notice_days, claim_filing_deadline_days, blank_label_refund_window_days, precarrier_investigation_days, carrier_parameter_update_days), `today` (simulated date all derivations read).
- **CarrierAccount** — onboarded carrier. `id` (ca_*), `type` (e.g. "USPSAccount","FedexAccount","UpsAccount","DhlEcommerceAccount","OnTracAccount"), `reference`, `description`, `billing_type` ("carrier","ezp"), `credentials` (masked object), `operational_status` ("enabled"/"disabled"/"review"), `created_at`.
- **Address** — `id` (adr_*), `name`, `company`, `phone`, `email`, `street1`, `street2`, `city`, `state`, `zip`, `country` (ISO 3166-1 alpha-2), `residential`, `verify` (bool), `verifications` {delivery:{status:"success|failure|missing", messages[]}}, `created_at`.
- **Parcel** — `id` (prcl_*), `predefined_package` (enum), or custom `length`,`width`,`height`,`weight` (oz), `predefined_package` set when using a standard box, `created_at`.
- **CustomsItem** — `id` (cstitem_*), `description`, `quantity`, `weight`, `value`, `hs_tariff_number`, `origin_country`, `currency`.
- **CustomsInfo** — `id` (cstinfo_*), `customs_certify`, `customs_signer`, `contents_type` (enum), `contents_explanation`, `restriction_type` (enum), `non_delivery_option` (enum), `eel_pfc`, `customs_items[]` (list of CustomsItem).
- **Rate** — `id` (rate_*), `service` (e.g. "Priority","Ground","FedEx Ground","Priority Mail International"), `carrier` (e.g. "USPS","FedEx","UPS","DHL eCommerce"), `rate` (string cents), `currency` ("USD"), `retail_rate`, `list_rate`, `delivery_days`, `delivery_date`, `delivery_date_guaranteed`, `est_delivery_days`, `carrier_account_id`, `shipment_id`.
- **Shipment** — `id` (shp_*), `to_address`, `from_address`, `parcel`, `carrier_accounts`, `customs_info`, `options` {label_format, payment, ...}, `rates[]`, `selected_rate`, `postage_label`, `tracker`, `insurance`, `reference`, `status` (created/purchased), `refund_status` ("" ,"submitted","refunded","rejected"), `is_return`, `buy_rate`, `batch_id`, `message`, `created_at`.
- **PostageLabel** — `id`, `label_url`, `label_file_type` ("PNG"/"ZPL"), `label_zpl_url`, `integrated_form`.
- **Tracker** — `id` (trk_*), `tracking_code`, `status` (unknown/pre_transit/in_transit/out_for_delivery/delivered/available_for_pickup/return_to_sender/undelivered/delivery_failed), `status_detail`, `carrier`, `tracking_details[]`, `carrier_detail` {service, container_type, ...}, `public_url`, `signed_by`, `weight`, `est_delivery_date`, `is_return`, `created_at`.
- **TrackingDetail** — `message`, `status`, `datetime` (RFC3339), `source`, `tracking_location` {city,state,zip,country}.
- **Insurance** — `id` (ins_*), `amount` (string cents), `provider`, `tracking_code`, `to_address`, `from_address`, `carrier`, `status` (draft/requires_auth/pending/success/failed/cancelled/error/void), `created_at`.
- **Claim** — `id` (clm_*), `insurance_id` (ins_*), `type` (damage/loss/multiple_lost_packages/multiple_damaged_packages/theft/general), `status` (awaiting_to_receive_fundamentals/pending/insurance_requested/evidence_review/settlement_decided/complete/declined/employee_related_canceled), `reason`, `incident_date`, `estimated_refund_amount`, `total_refund_amount`, `payer`, `claimant`, `evidence[]` {id,file_type,created_at}, `refund`, `created_at`, `updated_at`.
- **ShipmentDeadline** — derived. `deadline_id`, `entity_ref` (shp_/trk_/ins_/clm_ id), `category` (buy, verify_address, international_departure, insurance_claim_filing, refund_label, carrier_followup, investigation, claim_evidence), `obligation`, `basis_at`, `due_at`, `hours_remaining`, `status`, `consequence`.
- **DeskEvent** — `event_id`, `entity_ref`, `type`, `source` ("api"/"webhook"), `created_at`, `payload_ref`.

**4. Tools** (26; all read `WorkspaceProfile.today` for derivations; sources: EasyPost API v7 endpoint behaviour)

1. `get_workspace_profile` — preconditions: returns desk identity, enabled carrier accounts, label formats, policy windows, and `today`. 
2. `get_reference_data` — discovery of enums: carrier types, services per carrier, predefined packages, tracker statuses + transition/detail messages, claim types/statuses/reasons, contents/restriction/non-delivery types, insurance statuses, refund statuses, error codes, and the seeded zone/rate tables. Params: `table`, `query`, `limit`.
3. `list_carrier_accounts` — discover `ca_*` ids & which are enabled; params `type`, `operational_status`, `limit`.
4. `register_carrier_account` — onboard a carrier (get_carrier_account reads credentials/masked + status): params `type`, `reference`, `description`, `billing_type`, `credentials`, `test_credentials`. Returns the `ca_*`. Errors: CARRIER_ACCOUNT.TYPE_INVALID, CARRIER_ACCOUNT.CREDENTIALS_INVALID.
5. `create_address` — create and optionally verify an address; `verify` (bool, default false) triggers `verifications.delivery` with status/messages; params street1/2, city, state, zip, country, name/company/phone/email, residential, verify, idempotency_key.
6. `get_address` — read an address + its verification result (needed to re-check a failed verification before reusing the adr id).
7. `list_addresses` — find `adr_*` by zip/city/company; params `zip`,`city`,`limit`.
8. `create_parcel` — make a parcel from `predefined_package` or dimensions/weight; returns prcl_*; errors PARCEL.DIMENSIONS_INVALID, PARCEL.WEIGHT_INVALID.
9. `get_parcel` — read a parcel to reuse a prcl id in a later shipment.
10. `create_customs_info` — with `customs_items[]`; MACRO/ITEM validation (value, hs code), errors CUSTOMS_INFO.CONTENTS_TYPE_INVALID etc.
11. `create_shipment` — the core discovery advance: takes to_address/from_address (or IDs), parcel, carrier_accounts, customs_info, options; runs carrier prefetch and returns the shipment with `rates[]` from every enabled/requested carrier. Setting `from_address` outside configured default triggers `verify_address` warning if residential mismatch. Errors: SHIPMENT.NO_RATES, ADDRESS.VERIFICATION_FAILED.
12. `get_shipment` — read a shipment with its rates, selected_rate, postage_label, tracker, refund_status and status; `id` or a QR/barcode param; verification read that buy/refund landed.
13. `list_shipments` — the dated queue entry point; params `reference`, `carrier`, `status`, `tracking_code`, `purchased_after/before`, `created_after/before`, `rate_type`, `limit`.
14. `buy_shipment` — **the core purchase advance**: params `rate` (rate_* id or shipment id), `insurance` (optional amount). Validates rate/carrier/address, pays, and returns the purchased shipment with `postage_label` and `tracker`. Errors: BUY_SHIPMENT_INVALID_RATE, BUY_SHIPMENT.PAYMENT.FAILED, RATE.UNSELECTABLE.
15. `refund_shipment` — reclaim a purchased label before use; params `id`, `customer_refund_idempotency_key`. Sets `refund_status` submitted→refunded (or rejected); only refundable while tracker is blank/`unknown`/`pre_transit` within the carrier's blank-label window.
16. `create_tracker` — register a tracking code for a label bought on a supported carrier or for an external carrier; params `tracking_code`, `carrier`, `data` (overrides), returns trk_*; error TRACKER.TRACKING_CODE_INVALID, TRACKER.CARRIER_NOT_SUPPORTED. (Used mainly when the desk must re-attach tracking after a refund/regenerate or for a non-desk shipment.)
17. `get_tracker` — read one tracker's status + tracking_details + signed_by + est_delivery_date; the verification that a delivery happened.
18. `list_trackers` — the transit queue; params `carrier`,`status`,`tracking_code`,`created_at_after/before`,`limit`; feeds the date obligations.
19. `purchase_insurance` — buy coverage on a shipment/tracking code; params `amount` (minor units), `provider` ("CarrierInsurance"/"EasyPostInsurance"), `to_address`/`from_address`, `shipment_id`/`tracking_code`; errors INSURANCE.AMOUNT_INVALID, INSURANCE.NOT_ELIGIBLE (carrier/day-of-transit rule).
20. `list_insurances` — find ins_* and their status (pending/success/failed) for the desk.
21. `create_claim` — open a claim against a carrier; params `insurance_id` (or `tracking_code`), `type`, `reason`, `incident_date`, `claimant`, `evidence` (file ids), `refund_bank_account`; returns clm_* at `awaiting_to_receive_fundamentals`/`pending`; errors CLAIM.TYPE_INVALID, CLAIM.INCIDENT_AFTER_DEADLINE (filed past the carrier 9-month window).
22. `submit_claim_evidence` — advance a claim: attach proof-of-loss/invoice/docs; moves status mustering_fundamentals→evidence_review; params `claim_id`, `evidence` (file ids), `covering_letter_pdf`; error CLAIM.EVIDENCE_REQUIRED.
23. `get_claim` — read a claim (status, estimated/total refund, evidence) to confirm settlement or decline.
24. `list_claims` — claims work queue; params `status`,`type`,`created_at_after/before`,`limit`.
25. `list_deadlines` — the computed dated-obligation inventory across shipments, trackers, insurance and claims: what must be bought (offer/rate expiry is not native, so the first obligation is purchase/payment), what must be tracked, which delivered packages are inside/outside the claim window, which blank labels are refundable before the carrier refund window closes, which claims need evidence before the carrier decision date. Params `entity_ref`, `category`, `horizon_hours`, `include_overdue`.
26. `check_compliance` — the audit gate reconciling a shipment's desk state (label issued + tracker present + paid) with its policy obligations and the carrier clocks, emitting violations/warnings; params `shipment_id`/`tracker_id`, `horizon_hours`.

**Excluded as redundant/peripheral vs the real API:** Batch API (bulk purchase) and Batch shipment group; `/v1/rates` (rates are nested in shipments); carrier metadata / `/v2/carriers` availability (folded into `get_reference_data`); webhook-subscription and retry management (replaced by the internal DeskEvent ledger — no external webhook in scope); SmartRate/real-time rate ranking (folded into `create_shipment`); Pickup ✓ registration; `ListShipments` filtering by barcode; Address `message`/carrier-parameter and `get_carrier_account` internals kept only via `list_carrier_accounts`/`get_carrier_account` summary.

**5. State & Rules** (sources: EasyPost docs statuses/select-in behaviour + documented carrier claim/refund windows — USPS 60-day climb, FedEx/UPS 9-month claim, FedEx concealed-damage 60-day notice, UPS/FedEx 21-day visible-damage notice, blank-label refund 7 days)

- **Shipment lifecycle**: `created` (rates available, `selected_rate` null) → `buy_shipment` → `purchased` (label minted, tracker created, `refund_status` cleared) → rating/label cannot change post-purchase except via `refund_shipment`. A purchased shipment with `refund_status=refunded` is terminal.
- **Tracker lifecycle**: `unknown` → `pre_transit` → `in_transit` → `out_for_delivery` → `delivered` (sets `signed_by`), with `available_for_pickup`, `return_to_sender`, `undelivered` and `delivery_failed` as terminal/near-terminal exception branches. `list_trackers`/`get_tracker` show `tracking_details[]` that record each transition; insurance and claims read their current status.
- **Rate selection**: only one rate per (carrier,service); `buy_shipment` requires a `rate`; buying a rate for an expired/`unselectable` rate errors `RATE_UNSELECTABLE`. Rates are re-priced on each `get_shipment` refresh (delivery estimate can move).
- **Address verification**: an address created with `verify:true` that fails `verifications.delivery.status=failure` is tagged carry-forward; using a failed address on `create_shipment` returns `ADDRESS.VERIFICATION_FAILED` until fixed or `verify:false` accepted; residential/delivery_type mismatch on the `from_address` raises a verify warning.
- **Customs/international**: an international `create_shipment` (to_address.country ≠ US) requires `customs_info` with `customs_certify`/`customs_signer`, a `contents_type`, a `non_delivery_option`, and each `customs_item` a `value` and non-zero `quantity`; missing → `CUSTOMS_INFO.RECIPIENT_OR_SENDER.CUSTOMS_INFO_REQUIRED`. The departure notice clock (`international_departure_notice_days`) starts at buy for cross-border.
- **Insurance**: `purchase_insurance` is only valid while the package is eligible (CarrierInsurance during transit; EasyPostInsurance up to 72h after delivery); a failed insurance (`status=failed`) must be cancelled and re-purchased before filing a claim.
- **Claims**: a claim may only be opened for a purchased shipment with `tracker.status` in `delivered` (damage/theft), `undelivered`, or `delivery_failed`/`return_to_sender` (loss), and **not** for a `refunded` shipment. Filing deadline = delivery/`incident_date` + the carrier's claim window (FedEx/UPS: *9 months*; USPS: *60 days* from delivery); concealed damage requires the notice within the carrier's concealed window (FedEx/UPS ~60 days) and visible damage a ~21-day notice. Status flow: `awaiting_to_receive_fundamentals`→(create_claim basics)→`evidence_review` (after `submit_claim_evidence`)→`settlement_decided`→`complete` (paid) | `declined` (appealable only via a new claim on new evidence) | `employee_related_canceled`.
- **Refunds**: a label may be `refund_shipment`-ed only while `tracker.status` is `unknown`/`pre_transit` (never moved) within the carrier's blank-label refund window (default seeded 7 days from purchase); past that or once `in_transit`, refund is refused (`REFUND_LABEL_ALREADY_IN_TRANSIT`).
- **Temporal obligations (derived vs `today`)**: buy/price and pay for a quotation after release; insure before transit start; follow up a tracking code that has been `pre_transit` for a defined days or `in_transit` with no scan for X days (`carrier_followup`); watch for `undelivered`/`delivery_failed` → open investigation or claim within the carrier window; return-to-sender labels need interception/closing; blank-label refund closes at purchase+7d; every insurance/claim step has a `claim_evidence`/`settlement_decided` deadline.
- **Compliance**: `check_compliance` compares a shipment's desk state (paid label present, tracker attached and progressing, insurance optional but if promised on the order present, customs filed for international, claim inside window) against these rules and emits `violation` (hard) or `warning`.

**6. Reference Data** (10–20 entries per table, from EasyPost docs)

- **Carrier types / services** — USPS: Priority, Priority Mail Express, Media Mail, Parcel Select, Ground Advantage, Priority Mail International; FedEx: Ground, Express Saver, 2Day, Overnight, SmartPost; UPS: Ground, 2nd Day Air, Next Day Air, 3 Day Select; OnTrac Ground; DHL eCommerce ground. Each maps to a zone×weight base rate + `delivery_days`.
- **Predefined packages** — "Parcel","LargeFlatRateBox","MediumFlatRateBox","SmallFlatRateBox","RegionalRateBoxA","RegionalRateBoxB","FlatRateEnvelope","LegalFlatRateEnvelope","PaddedFlatRateEnvelope","Box1","Irregular","" (custom dimensions).
- **Tracker statuses** (transition order + detail messages) — unknown, pre_transit, in_transit, out_for_delivery, delivered, available_for_pickup, return_to_sender, undelivered, delivery_failed (each with a human message in `tracking_details[].message`).
- **Claim types** — damage, loss, multiple_lost_packages, multiple_damaged_packages, theft, general.
- **Claim statuses** — awaiting_to_receive_fundamentals, pending, insurance_requested, evidence_review, settlement_decided, complete, declined, employee_related_canceled.
- **Insurance statuses** — draft, requires_auth, pending, success, failed, cancelled, error, void.
- **Refund statuses** — submitted, refunded, rejected.
- **Contents types** — merchandise, sample, gift, documents, returned_goods.
- **Restriction types** — none, quarantine, sanitary_phytosanitary_inspection, other.
- **Non-delivery options** — return, abandon.
- **Claim reasons** — package_lost, package_damaged_on_arrival, package_damaged_in_transit, package_stolen, package_empty_on_arrival, contents_partially_missing, contents_damaged, package_never_arrived, package_delayed_missing_contents, multiple_packages_lost.
- **Treasure of error codes** — ADDRESS.VERIFICATION_FAILED, SHIPMENT.NO_RATES, BUY_SHIPMENT_INVALID_RATE, RATE_UNSELECTABLE, CARRIER_ACCOUNT.CREDENTIALS_INVALID, PARCEL.WEIGHT_INVALID, CUSTOMS_INFO.RECIPIENT_OR_SENDER.CUSTOMS_INFO_REQUIRED, INSURANCE.AMOUNT_INVALID, INSURANCE.NOT_ELIGIBLE, CLAIM.INCIDENT_AFTER_DEADLINE, CLAIM.TYPE_INVALID, REFUND_LABEL_ALREADY_IN_TRANSIT, TRACKER.CARRIER_NOT_SUPPORTED.
- Seeded **zone × weight rate table** and **delivery-day table** per (carrier, service) so `create_shipment` returns deterministic USD rates; a mapping of zone by destination ZIP prefix.

**7. Response Examples** (verbatim shapes from EasyPost v2 responses)

*Create shipment (rates) success — `create_shipment`*:
```json
{
  "id": "shp_8f2b3c4d5e6f",
  "object": "Shipment",
  "mode": "test",
  "created_at": "2026-01-12T14:30:22Z",
  "updated_at": "2026-01-12T14:30:22Z",
  "status": "created",
  "reference": "ORD-1042",
  "to_address": { "id": "adr_6a1b", "object": "Address", "name": "Ava Chen", "street1": "388 Townsend St", "city": "San Francisco", "state": "CA", "zip": "94107", "country": "US", "verifications": {} },
  "from_address": { "id": "adr_2c9d", "object": "Address", "name": "Aptify Fulfillment", "street1": "1750 Kraft Dr", "city": "Blacksburg", "state": "VA", "zip": "24060", "country": "US" },
  "parcel": { "id": "prcl_5e7f", "object": "Parcel", "predefined_package": null, "length": 8.0, "width": 5.0, "height": 3.0, "weight": 6.0 },
  "carrier_accounts": [ {"id":"ca_111111","type":"USPSAccount"}, {"id":"ca_222222","type":"FedexAccount"} ],
  "rates": [
    {
      "id": "rate_9a8b7c6d5e4f",
      "object": "Rate",
      "mode": "test",
      "service": "Priority",
      "carrier": "USPS",
      "rate": "16.75",
      "currency": "USD",
      "retail_rate": "16.75",
      "list_rate": "16.75",
      "delivery_days": 3,
      "delivery_date": null,
      "delivery_date_guaranteed": false,
      "est_delivery_days": 3,
      "carrier_account_id": "ca_111111",
      "created_at": "2026-01-12T14:30:22Z"
    },
    {
      "id": "rate_1f2e3d4c5b6a",
      "object": "Rate",
      "mode": "test",
      "service": "Ground",
      "carrier": "FedEx",
      "rate": "18.34",
      "currency": "USD",
      "retail_rate": "19.10",
      "list_rate": "20.40",
      "delivery_days": 4,
      "delivery_date": "2026-01-16",
      "delivery_date_guaranteed": false,
      "est_delivery_days": 4,
      "carrier_account_id": "ca_222222",
      "created_at": "2026-01-12T14:30:22Z"
    }
  ],
  "options": { "label_format": "PNG" },
  "customs_info": null,
  "return_address": null,
  "insurance": null,
  "tracker": null,
  "selected_rate": null,
  "postage_label": null,
  "message": null
}
```

*Buy shipment success — `buy_shipment` (purchased label + tracker)*:
```json
{
  "id": "shp_8f2b3c4d5e6f",
  "object": "Shipment",
  "mode": "test",
  "created_at": "2026-01-12T14:30:22Z",
  "updated_at": "2026-01-12T14:34:02Z",
  "status": "purchased",
  "reference": "ORD-1042",
  "buy_rate": "16.75",
  "selected_rate": { "id": "rate_9a8b7c6d5e4f", "object": "Rate", "service": "Priority", "carrier": "USPS", "rate": "16.75", "currency": "USD" },
  "postage_label": { "id": "pl_3b2a1c9d", "object": "PostageLabel", "label_url": "https://.../label-v1-3b2a1c9d.png", "label_file_type": "PNG", "label_zpl_url": "https://.../label-zpl-3b2a1c9d.png", "integrated_form": null },
  "tracker": {
    "id": "trk_7c6d5e4f3a",
    "object": "Tracker",
    "mode": "test",
    "tracking_code": "9400111899561234567890",
    "status": "pre_transit",
    "status_detail": "pre_transit",
    "carrier": "USPS",
    "public_url": "https://track.easypost.com/djE6c2hwa184...",
    "signed_by": null,
    "weight": null,
    "est_delivery_date": "2026-01-15",
    "is_return": false,
    "tracking_details": [
      { "object": "TrackingDetail", "message": "Shipping label created, awaiting item", "status": "pre_transit", "datetime": "2026-01-12T14:34:02Z", "source": "USPS", "tracking_location": { "city": "Blacksburg", "state": "VA", "zip": "24060", "country": "US" } }
    ],
    "created_at": "2026-01-12T14:34:02Z"
  },
  "insurance": null,
  "refund_status": null,
  "customs_info": null,
  "rates": [{ "id": "rate_9a8b7c6d5e4f", "object": "Rate", "service": "Priority", "carrier": "USPS", "rate": "16.75", "currency": "USD" }]
}
```

*Tracker delivered — `get_tracker` / verification read*:
```json
{
  "id": "trk_7c6d5e4f3a",
  "object": "Tracker",
  "mode": "test",
  "tracking_code": "9400111899561234567890",
  "status": "delivered",
  "status_detail": "delivered",
  "carrier": "USPS",
  "public_url": "https://track.easypost.com/djE6c2hwa184...",
  "signed_by": "Chen",
  "weight": "6.0",
  "est_delivery_date": "2026-01-15",
  "is_return": false,
  "tracking_details": [
    { "object": "TrackingDetail", "message": "Shipping label created, awaiting item", "status": "pre_transit", "datetime": "2026-01-12T14:34:02Z", "source": "USPS", "tracking_location": { "city": "Blacksburg", "state": "VA", "zip": "24060", "country": "US" } },
    { "object": "TrackingDetail", "message": "Departed Shipping Partner Facility, USPS Awaiting Item", "status": "in_transit", "datetime": "2026-01-13T09:10:00Z", "source": "USPS", "tracking_location": { "city": "Roanoke", "state": "VA", "zip": "24012", "country": "US" } },
    { "object": "TrackingDetail", "message": "In Transit to Next Facility", "status": "in_transit", "datetime": "2026-01-14T21:45:00Z", "source": "USPS", "tracking_location": { "city": "San Francisco", "state": "CA", "zip": "94188", "country": "US" } },
    { "object": "TrackingDetail", "message": "Delivered, Front Door/Porch", "status": "delivered", "datetime": "2026-01-15T13:22:00Z", "source": "USPS", "tracking_location": { "city": "San Francisco", "state": "CA", "zip": "94107", "country": "US" } }
  ],
  "carrier_detail": { "object": "CarrierDetail", "service": "USPS Priority", "container_type": null, "est_delivery_date_local": null },
  "created_at": "2026-01-12T14:34:02Z",
  "updated_at": "2026-01-15T13:22:00Z"
}
```

*Claim created — `create_claim`*:
```json
{
  "id": "clm_5e4d3c2b1a",
  "object": "Claim",
  "mode": "test",
  "status": "awaiting_to_receive_fundamentals",
  "type": "loss",
  "reason": "package_never_arrived",
  "incident_date": "2026-01-15",
  "insurance_id": "ins_2a1b3c4d",
  "tracking_code": "9400111899561234567890",
  "carrier": "USPS",
  "estimated_refund_amount": "16.75",
  "total_refund_amount": null,
  "payer": "usps",
  "claimant": { "name": "Aptify Fulfillment", "company": "Aptify Fulfillment", "phone": "..." },
  "evidence": [],
  "refund": null,
  "created_at": "2026-01-17T10:05:00Z",
  "updated_at": "2026-01-17T10:05:00Z"
}
```

*List pagination envelope — `list_shipments` / `list_trackers` / `list_claims`* (EasyPost uses cursor-less offset `page`+`page_size`):
```json
{
  "shipments": [ { "...": "..." } ],
  "has_more": false,
  "page": { "per_page": 20, "current_page": 1 }
}
```

*Error envelope* (EasyPost v2 errors):
```json
{
  "error": {
    "code": "BUY_SHIPMENT_INVALID_RATE",
    "message": "Buying shipment failed: invalid rate",
    "errors": []
  }
}
```
And for the claims early-filing guard:
```json
{
  "error": {
    "code": "CLAIM.INCIDENT_AFTER_DEADLINE",
    "message": "Claims must be filed within the carrier's documented window from delivery/incident (FedEx/UPS: 9 months; USPS: 60 days)",
    "errors": []
  }
}
```

**Sources cited inline throughout**: the published EasyPost API v7 documentation (docs.easypost.com) — API Reference for Shipments (create/buy/refund), Addresses (verification), Parcels, Trackers (status lifecycle), Insurance, Claims, CustomsInfo/CustomsItem, CarrierAccounts, and Responses/Errors; carrier claim and refund windows from the EasyPost claims guidance and carrier published policies (FedEx/UPS 9-month claim, USPS 60-day Domestic Claim, FedEx/UPS ~60-day concealed-damage and ~21-day visible-damage notice, 7-day blank-label refund).