## 1. Direction

**HeartlandLivestockAuction** is the auction manager’s sale console for the 2026 Cedar County Fair market-livestock sale. It fills the gap between the fair board’s sale-eligibility authorization and the hauler’s custody record: intake eligibility, catalog only eligible lots, record and version sale results, export SOLD/NO_SALE/VOID results to the fair board, export transport requests to PrairieHaul, and retain delivery confirmations.

## 2. Overview

The signed-in operator is the auction manager at the Cedar County Fairgrounds in Hartington, Nebraska, working the 2026 fair sale. Two connected workflows are in scope:

1. **Catalog-and-sell:** receive CedarCountyFairBoard’s versioned sale-eligibility wire, catalog only a lot whose current version is `ELIGIBLE`, record the buyer and sale outcome, and export the versioned sale result back to the fair board.
2. **Transport handoff:** for a current `SOLD` result whose sale eligibility is still current and `ELIGIBLE`, export a versioned transport request to PrairieHaul; later import PrairieHaul’s versioned delivery confirmation and preserve every version.

The console does **not** own fair entry, stalls, health inspection or clearance, sale eligibility, physical transport custody, or payment settlement. Health inspection requests and clearances are CedarCountyShowVet/fair-board records; entry and sale eligibility are fair-board records; pickup and delivery custody are PrairieHaul records.

**Source status.** No public vendor API specification exists for this county-fair auction console. Targeted discovery through the available search/extract tools returned a daily quota error at the start of this session, so no primary-source URL could be opened or cited. The shared ecosystem brief and handoff contracts below are the authoritative fixed inputs; domain background from Nebraska livestock-auction practice is identified as unverified and is not converted into simulator rules. Local response envelopes, local database IDs, local catalog status vocabulary, and error JSON are left to Draft.

**Scope exclusions:** no brand inspection or certificate-of-veterinary-inspection field is present in the supplied wires, so the console must not invent one; no species field is present on the sale-eligibility wire; no health `valid_through` field is present, so the auction cannot independently evaluate health expiry; no payment, commission, buyer settlement, or remittance capability is supplied.

## 3. Entities

### ReceivedSaleEligibilityVersion
Peer-owned CedarCountyFairBoard record, retained verbatim by the auction. It is the authoritative permission to catalog and sell one lot. Business object key is `sale_lot_id`; all versions with the same `sale_lot_id` form the history. Current version is the highest `version`. The auction does not edit or replace it; corrections arrive only as new versions from the fair board. [brief: handoff 4; currentness rules]

Fields:
- `sale_lot_id` — exact, case-sensitive string.
- `version` — integer, version 1 or later.
- `supersedes_version` — integer or null; null only on version 1, otherwise the immediate predecessor version.
- `fair_id` — must be `FAIR-2026-CEDAR`.
- `roster_id`, `roster_version`, `animal_id`, `exhibitor_id` — exact identifiers; the auction preserves them but does not own the roster.
- `division_code` — closed enum: `MARKET_STEER`, `MARKET_HOG`, `MARKET_LAMB`, `MARKET_GOAT`.
- `weigh_in_weight_lb` — decimal pounds rounded to 0.1 lb.
- `weight_unit` — exactly `lb`.
- `clearance_id`, `clearance_version` — identifiers of the veterinary clearance cited by the fair board.
- `clearance_status` — `CLEARED`, `HOLD`, `REJECTED`, or `WITHDRAWN`.
- `sale_lot_status` — `ELIGIBLE`, `BLOCKED`, or `WITHDRAWN`.
- `blocked_reason` — null when `sale_lot_status` is `ELIGIBLE`; otherwise producer-supplied text. [brief: null meanings]
- `generated_at` — ISO 8601 timezone-aware instant.

Consequential relationship: the auction receives the clearance **citation and status**, not the clearance object. It has no `valid_through` and no inspection evidence of its own, so it must rely on the current sale-eligibility version and must not re-adjudicate health. A wire that says `ELIGIBLE` while its own `clearance_status` is not `CLEARED` is internally inconsistent with the brief’s gate; reject or flag it rather than treating the lot as sellable.

### CatalogLot
Local auction record. One per `sale_lot_id`. It records the auction manager’s catalog decision, not the fair board’s authorization.

Fields:
- `sale_lot_id` — unique local key.
- `fair_id`, `animal_id`, `exhibitor_id`, `division_code`, `weigh_in_weight_lb`, `weight_unit` — copied from the eligibility version relied on.
- `cataloged_eligibility_version` — the exact `sale_lot_id` version evaluated when the lot was cataloged.
- `cataloged_at` — ISO 8601 instant.
- `catalog_state` — local, Draft-defined. It must at minimum distinguish cataloged-and-sellable, blocked/withdrawn by a later eligibility version, and sold. Do not add `SOLD` to the shared `sale_lot_status` wire enum; sold state belongs to the sale-result record.

The wire does not carry `species`, `breed`, or `exhibitor_display_name`. The auction must not infer species from `division_code` without a sourced mapping; if a local catalog needs it, Draft should treat it as local reference data, not a wire-derived fact.

### Buyer
Local party record used to identify the winning bidder. `buyer_id` is an exact, case-sensitive string; a display name is local. No payment credentials, accounts, or settlement authority are part of this record. `BUY-3081` appears only in a future wire example and must not be seeded as an opening reference row. [brief: “Future business IDs are not automatically reference rows”]

### SaleResultVersion
Outbound HeartlandLivestockAuction record exported to CedarCountyFairBoard. Business object key is `sale_result_id`; highest `version` is current.

Fields:
- `sale_result_id` — exact string.
- `version`, `supersedes_version` — same version policy as above.
- `sale_id` — auction sale transaction identifier; distinct from `sale_result_id`. The brief does not fix the cardinality between sales and lots.
- `sale_lot_id`, `sale_eligibility_version` — the lot and the exact eligibility version relied on.
- `fair_id`, `animal_id`, `exhibitor_id`.
- `buyer_id` — string or null; null when `sale_outcome` is `NO_SALE`.
- `sale_price_usd` — USD amount with two-decimal precision; `0.00` when `sale_outcome` is `NO_SALE`.
- `sale_outcome` — `SOLD`, `NO_SALE`, or `VOID`.
- `sold_at` — ISO 8601 instant or null; null when `sale_outcome` is `NO_SALE`.
- `settlement_status` — `PENDING`, `SETTLED`, or `VOID`.

Special semantics: `sale_outcome = VOID` **preserves the prior sold values** (`buyer_id`, `sale_price_usd`, `sold_at`) and sets `settlement_status = VOID`. It does not blank the prior sale values. [brief: correction/currentness and null rules]

### TransportRequestVersion
Outbound HeartlandLivestockAuction record exported to PrairieHaul. Business object key is `transport_request_id`; highest `version` is current.

Fields:
- `transport_request_id`, `version`, `supersedes_version`.
- `sale_id`, `sale_result_id`, `sale_result_version`, `sale_lot_id`, `sale_eligibility_version`.
- `animal_id`, `buyer_id`.
- `head_count` — integer.
- `pickup_location` — reference code; `LOADING-DOCK` is the shared fairgrounds pickup location.
- `delivery_location` — reference code; `HARTINGTON-FEEDLOT` is the shared buyer delivery location.
- `pickup_window_start`, `pickup_window_end` — ISO 8601 instants; start before end.
- `transport_status` — `REQUESTED` or `CANCELLED`.
- `cancellation_reason` — null unless `CANCELLED`.
- `special_handling` — string or null.
- `requested_at` — ISO 8601 instant.

### DeliveryConfirmationVersion
Inbound PrairieHaul record, retained verbatim. Business object key is `delivery_confirmation_id`; highest `version` is current.

Fields:
- `delivery_confirmation_id`, `version`, `supersedes_version`.
- `transport_request_id`, `transport_request_version`.
- `sale_lot_id`, `animal_id`.
- `pickup_at` — ISO 8601 instant.
- `delivered_at` — ISO 8601 instant or null; null when `delivery_status` is `EXCEPTION` or `VOID`.
- `delivery_status` — `DELIVERED`, `EXCEPTION`, or `VOID`.
- `exception_code` — null when `delivery_status` is `DELIVERED`; otherwise a hauler-supplied code.
- `driver_id`, `trailer_id`.
- `head_count_delivered` — integer.

The delivery confirmation documents custody only. It does not settle payment, change the sale result, or convert an exception into a sale result correction.

## 4. Tools

Tool names, signatures, defaults, and response envelopes are left to Draft. The following capabilities are required by the two workflows; each refers to the shared record definitions above rather than restating their fields.

### Intake and catalog
- **`import_sale_eligibility`** — accept the received sale-eligibility wire exactly as emitted by CedarCountyFairBoard, preserving every version and value. Validate `fair_id`, version-chain shape, closed enums, `weight_unit`, and the `ELIGIBLE`/`clearance_status` consistency described above. An exact duplicate import returns a native error without any write; the same ID/version with different values is a version conflict and must not overwrite the prior record. Effect: the highest received version becomes current for that `sale_lot_id`; if it is `BLOCKED` or `WITHDRAWN`, the lot becomes immediately unsellable.
- **`list_sale_eligibility`** — public readback by `sale_lot_id`, `animal_id`, `exhibitor_id`, `sale_lot_status`, or `version`, returning all wire values and computed currentness.
- **`catalog_sale_lot`** — create the local catalog entry for one lot. Preconditions: the lot’s **current** eligibility version is `ELIGIBLE`; the lot is not already cataloged under the same version (re-cataloging the same version may be a successful no-op or an error, Draft’s choice). Records `cataloged_at` and `cataloged_eligibility_version`. Refuses unknown lots, non-ELIGIBLE current versions, and internally inconsistent eligibility wires. It does not create or alter eligibility.
- **`list_sale_lots`** — public readback of cataloged lots, their catalog state, the eligibility version relied on, and current eligibility status. Filter by `sale_lot_id`, `animal_id`, `exhibitor_id`, `division_code`, or state.

### Sale
- **`record_sale_result`** — create the first version of a sale result for a cataloged lot. Preconditions: current eligibility is `ELIGIBLE`; the result cites that exact current eligibility version; `sale_lot_id` and `animal_id` match the eligibility record; `SOLD` supplies a `buyer_id` and `sold_at`; `NO_SALE` supplies null buyer, null `sold_at`, and `0.00`; `sale_price_usd` is a two-decimal USD amount. The initial `settlement_status` should be `PENDING`; the console must not fabricate `SETTLED`. Refuses if a current sale result already exists for the lot (use a correction/void version), if eligibility is not current `ELIGIBLE`, or if the buyer/price/outcome fields violate the null rules. The result remains local until exported.
- **`revise_sale_result`** — create a new version of the same `sale_result_id` with `supersedes_version` naming the immediate predecessor. A correction changes buyer/price/outcome/time within the same null rules. A void sets `sale_outcome = VOID`, preserves the prior `buyer_id`, `sale_price_usd`, and `sold_at`, and sets `settlement_status = VOID`. Prior versions are immutable. Refuses a version chain that skips the immediate predecessor or attempts to edit a prior version in place.
- **`export_sale_result`** — emit the exact current sale-result wire to CedarCountyFairBoard. It does not mutate the result. A local result that has never been exported is not visible to the fair board and may still be corrected/discarded by the owner; after export, changes require `revise_sale_result` and a new export. If a correction or void is recorded but not exported, the peer still holds the prior version.
- **`list_sale_results`** — public readback by `sale_result_id`, `sale_id`, `sale_lot_id`, `animal_id`, `exhibitor_id`, `sale_outcome`, or `settlement_status`, returning all wire values and currentness.

### Transport and delivery
- **`export_transport_request`** — create and export a transport-request version to PrairieHaul. Preconditions: the current sale result is `SOLD`; the current sale eligibility is `ELIGIBLE`; `sale_result_version` and `sale_eligibility_version` name the versions actually evaluated and are consistent with the sale result; `sale_id`, `sale_lot_id`, `animal_id`, and `buyer_id` match; `head_count` is a positive integer; pickup and delivery locations are known reference codes; `pickup_window_start < pickup_window_end`. Refuses `NO_SALE`, `VOID`, non-ELIGIBLE eligibility, stale citations, and contradictory lot/animal/buyer references. A cancellation is a new version of the same `transport_request_id` with `transport_status = CANCELLED`, a non-null `cancellation_reason`, and the prior identifying fields preserved.
- **`import_delivery_confirmation`** — accept PrairieHaul’s wire exactly, preserving every version. Validate `fair`-independent references, the cited `transport_request_id`/`transport_request_version`, the status/null rules, and integer head counts. An exact duplicate returns a native error without a write; a same-ID/version conflict must not overwrite. A delivery confirmation for an older transport version is retained and marked non-current; it is not silently applied to the latest version. A `head_count_delivered` different from `head_count`, an `EXCEPTION`, or a `VOID` should be surfaced as a discrepancy for follow-up, not used to rewrite the sale result.
- **`list_transport_requests`** — public readback by `transport_request_id`, `sale_result_id`, `sale_lot_id`, `buyer_id`, `transport_status`, or `version`, with currentness and cited versions.
- **`list_delivery_confirmations`** — public readback by `delivery_confirmation_id`, `transport_request_id`, `sale_lot_id`, `delivery_status`, or `version`, with currentness.

### Reference/local support
- **`list_reference_data`** — expose the shared fair, site, location, division, currency, and time-zone values listed below.
- **Optional local buyer capability** — if Draft wants a buyer registry, a minimal create/list capability keyed by `buyer_id` is sufficient. It is local, not a peer wire, and must not be pre-populated with future-example buyers.

## 5. State & Rules

### Version and currentness
1. Every versioned business object uses a stable business ID plus an integer `version`; `supersedes_version` is null only on version 1 and otherwise names the immediate predecessor. The highest received version is current. Prior versions are immutable and remain readable. [brief: correction/currentness]
2. Incoming records are accepted as legal later producer versions even if an intermediate version is not present; currentness is highest received, and the missing predecessor may be flagged for audit. Do not reject a later legal version merely because an earlier one is absent.
3. An exact duplicate import returns a native error and writes nothing. A same-ID/same-version record with different values is a conflict and must not replace the stored wire.
4. Public readback must retain all wire values and identify currentness. Local database IDs, routing hints, and audit notes stay outside the wire. Readback may normalize an offset spelling while preserving the instant. [brief: shared timestamps]

### Eligibility and catalog gating
1. The auction may catalog a lot only when the **current** sale-eligibility version is `ELIGIBLE`. An older `ELIGIBLE` version does not authorize cataloging after a newer `BLOCKED` or `WITHDRAWN` version exists.
2. A later `BLOCKED` or `WITHDRAWN` version makes the lot immediately unsellable. The local catalog must reflect that state; whether the catalog entry is marked blocked, withdrawn, or removed is a local choice, but no sale may be recorded against it.
3. The auction has no independent health record and no `valid_through` on the eligibility wire. It must not add an expiry check, a species inference, a brand-inspection check, or a certificate-of-veterinary-inspection check that the supplied wire does not carry. The fair board’s current `sale_lot_status` is the authoritative sale gate.
4. A re-clearance that produces a newer `ELIGIBLE` version may make the lot catalogable again. The brief does not require automatic re-cataloging; Draft may require the manager to re-catalog against the newer version.
5. The auction never edits or “corrects” a received eligibility wire and never sends eligibility back to the fair board. Local disagreement is handled by not cataloging/selling and by following up outside the wire.

### Sale-result rules
1. A sale result may be recorded only for a cataloged lot whose current eligibility is `ELIGIBLE`; it cites the exact current eligibility version relied on. A caller assertion cannot contradict the current eligibility record. [brief: “A recipient must evaluate the cited upstream version, not merely the object ID”]
2. `SOLD` requires `buyer_id` and `sold_at`. `NO_SALE` requires `buyer_id = null`, `sold_at = null`, and `sale_price_usd = 0.00`. `VOID` preserves the prior sold values and sets `settlement_status = VOID`. The null rules are part of the wire contract, not optional formatting. [brief: null meanings]
3. `sale_price_usd` is a USD amount with two-decimal precision; there is no currency field, and no other currency is supported. `weigh_in_weight_lb` is pounds to 0.1 lb with `weight_unit = "lb"`; do not convert units.
4. `settlement_status` starts at `PENDING`. The console does **not** settle payment, and no payment/remittance handoff is supplied. `SETTLED` should not be fabricated by the auction operator; it is unreachable unless Draft defines a separate, explicit settlement-status event outside the supplied contract. This is an unresolved design point, not a reason to weaken the wire enum.
5. A sale result correction or void is a new version of the same `sale_result_id`, not an edit. If a result has not yet been exported, it remains local and may be corrected/discarded without peer effect; once exported, the peer holds the prior version until the new version is exported.
6. The brief does not state whether a `NO_SALE` lot may be re-offered, or whether a later eligibility withdrawal requires voiding an already-recorded sale result. Draft must decide these local policies without adding wire fields or obligating the fair board to send a new eligibility version.

### Transport-request rules
1. A transport request may be exported only when the current sale result is `SOLD` and the current sale eligibility is `ELIGIBLE`; it cites `sale_result_id`, `sale_result_version`, and `sale_eligibility_version`. `NO_SALE` and `VOID` results cannot generate a live transport request. [brief: local prerequisites]
2. The transport request’s `sale_id`, `sale_lot_id`, `animal_id`, and `buyer_id` must match the sale result it cites. Its `sale_eligibility_version` should align with the sale result’s cited eligibility version; if a newer eligibility version exists, re-evaluate the sale result rather than silently citing a different version.
3. `head_count` is an integer; the market-livestock divisions normally imply one animal per lot, but the brief does not fix that cardinality, so do not hard-code `1` as a universal rule.
4. `pickup_location` and `delivery_location` must be known reference codes; the shared values are `LOADING-DOCK` and `HARTINGTON-FEEDLOT`. `pickup_window_start` must precede `pickup_window_end`.
5. A cancellation is a new version with `transport_status = CANCELLED` and a non-null `cancellation_reason`; the prior request is not deleted or silently rewritten.
6. If the sale result is corrected or voided after a transport request was exported, the auction must cancel or reissue the transport request via a new version. It must not silently mutate the prior request, and it must not require PrairieHaul to infer the change. Whether the sale result must first be voided when eligibility later becomes non-ELIGIBLE is unresolved.
7. `pickup_window_end` bounds pickup planning, not delivery. The supplied example has pickup within the window and delivery after it; do not reject a delivery confirmation merely because `delivered_at` is later than `pickup_window_end`. Whether a pickup outside the window is an exception is a local policy not fixed by the brief.

### Delivery-confirmation rules
1. Delivery confirmations are imported as immutable versions; highest `version` per `delivery_confirmation_id` is current. Exact duplicates error without a write; conflicts do not overwrite.
2. `DELIVERED` requires `delivered_at` non-null and `exception_code = null`. `EXCEPTION` and `VOID` have `delivered_at = null`; `EXCEPTION` supplies an `exception_code`. The brief does not define the exception-code vocabulary, so preserve the string as received.
3. `head_count_delivered` is an integer. A mismatch with the transport request’s `head_count`, an `EXCEPTION`, or a `VOID` is a custody discrepancy to surface; it does not automatically change the sale result, settlement status, or eligibility.
4. A delivery confirmation citing an older `transport_request_version` is retained with that citation and marked non-current; it is not retroactively attached to the latest request version.

### Time, money, and authority
1. The shared opening instant is `2026-07-20T13:00:00Z`; the fair runs `2026-07-21` through `2026-07-25` in `America/Chicago`. At opening the auction holds **no** sale eligibility, catalog lot, sale result, transport request, or delivery confirmation; only static reference data. The opening roster belongs to the fair board and does not create auction records. [brief: opening facts]
2. All wire timestamps are timezone-aware ISO 8601 instants; date windows and local deadlines are evaluated in `America/Chicago`. Readback may display an equivalent UTC offset without changing the instant.
3. Currency is USD. Weight is pounds. Head counts are integers. IDs and ordinary strings are exact and case-sensitive; enums are exact uppercase.
4. Authority boundaries: the youth coordinator authorizes division eligibility; the fair board authorizes inspection requests and sale eligibility; the show veterinarian authorizes clearance; the auction manager authorizes catalog inclusion and records sale results but does not settle payment; PrairieHaul records physical custody. A local change never silently updates a peer; corrections use the declared versioned or cancellation wire. [brief: authority and custody]

## 6. Reference Data

Only static shared reference values are needed at opening. No buyer, lot, sale, or transport reference rows are pre-seeded.

| Code | Meaning | Used by |
|---|---|---|
| `FAIR-2026-CEDAR` | Cedar County Fair 2026 | Every wire’s `fair_id` |
| `SITE-CEDAR-FAIRGROUNDS` | Cedar County Fairgrounds, Hartington, Nebraska | Local sale/site context |
| `LOADING-DOCK` | Fairgrounds Livestock Loading Dock | Transport `pickup_location` |
| `HARTINGTON-FEEDLOT` | Hartington Feedlot, Hartington, Nebraska | Transport `delivery_location` |
| `MARKET_STEER` | Market Steer | Sale eligibility/catalog division |
| `MARKET_HOG` | Market Hog | Sale eligibility/catalog division |
| `MARKET_LAMB` | Market Lamb | Sale eligibility/catalog division |
| `MARKET_GOAT` | Market Goat | Sale eligibility/catalog division |
| `BEEF`, `SWINE`, `SHEEP`, `GOAT` | Shared species codes | Reference only; the sale-eligibility wire does not carry `species`, so do not infer a division-to-species mapping without a sourced rule |
| `America/Chicago` | IANA time zone for fair dates and local deadlines | Local display and date-window evaluation |
| `USD` | Sale currency | `sale_price_usd` |

`BARN-C` is a shared fairgrounds location used by the fair board/veterinarian; it is not a field in the auction’s transport wire and should not be added to it. Buyers are mutable local records, not static lookup codes. The future example buyer `BUY-3081` is illustrative and must not be treated as an opening fixture.

## 7. Response Examples

No verified public source response shapes exist for this console, because no public vendor API specification was available or retrievable in this session. The fixed wire payloads are the ecosystem’s handoff contracts, not vendor API examples; refer to those supplied payloads rather than replacing their keys, types, nullability, status vocabulary, or version/citation rules. Local record, list, pagination, and native-error JSON remain Draft’s design. In particular:

- Do not invent a different sale-result or transport-request envelope.
- Do not add species, brand-inspection, CVI, commission, payment, or health-expiry fields to the supplied wires.
- Preserve nulls exactly as specified: `supersedes_version` only null on version 1; `blocked_reason` null on `ELIGIBLE`; `cancellation_reason` null unless cancelled; `buyer_id`/`sold_at` null and price `0.00` on `NO_SALE`; `delivered_at` null on `EXCEPTION`/`VOID`; `exception_code` null on `DELIVERED`.

**Unresolved items for Draft:** the reachable source of `settlement_status = SETTLED`; whether a sale result must be voided when eligibility is later withdrawn; whether a `NO_SALE` lot may be re-offered; the exception-code vocabulary; whether pickup must fall inside the pickup window; whether catalog entries auto-block or require an operator action; and any local buyer-registry shape. These are simulator-local decisions, not verified source behavior.