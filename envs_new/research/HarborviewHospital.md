# HarborviewHospital — Research Handoff

## 1. Direction

HarborviewHospital is the hospital-side linen-exchange console for Harborview Regional Medical Center in the 2026 NSL-2026 summer programme. It covers the customer-side gap: the hospital issues versioned soiled-and-clean exchange requests to NorthshoreLinen and records acceptance of clean-linen deliveries evidenced by TwinPortsLinenCourier confirmations.

## 2. Overview

The signed-in operator is the hospital linen-services coordinator. Two connected workflows are in scope: **(A)** compose, version, export, correct or cancel an exchange request for a future pickup window; and **(B)** import courier delivery confirmations, preserve every received version, and record the hospital’s local clean-linen receipt acceptance, including shortages, damage or other exceptions.

**Source/API limitation.** No verifiable public API specification or vendor developer contract was found for this hospital-laundry exchange and courier-confirmation workflow. The fixed NSL-2026 payloads, enums and version rules are the authoritative wire contract; this report does not substitute a vendor endpoint or invent an API response envelope. The business basis is healthcare-laundry practice: soiled and clean linen are kept separate, and soiled handling is minimized (CDC, *Guideline for Environmental Infection Control in Health-Care Facilities*, 2003, “Laundry and Bedding”; OSHA 29 CFR 1910.1030(d)(4)(iv)). Healthcare laundry accreditation standards likewise address separation and documented processing controls (Healthcare Laundry Accreditation Council, *Accreditation Standards*, https://www.hlacnet.org/standards).

**Opening state.** At `2026-06-15T13:00:00Z`, the hospital holds sent `EXC-HARB-2026-0042` v1 and reference rows only. The request is current, `supersedes_version` is null, status is `REQUESTED`, service date is `2026-06-16`, the pickup window is `2026-06-16T13:00:00Z`–`2026-06-16T15:00:00Z`, and it carries 12 soiled carts / 840.5 lb / `BED_LINEN`, `TERRY`, `PATIENT_GOWNS` / 12 clean carts requested, with `requested_at` `2026-06-15T12:30:00Z`. No transport request, delivery confirmation or receipt acceptance exists.

**Scope exclusions.** The hospital does not wash linen, own the rental pool, assign courier routes, record carrier custody, submit pretreatment reports, determine pretreatment compliance, or perform payment. A delivery confirmation is courier custody evidence; it does not make the hospital the carrier. An exchange request is not evidence that pickup or delivery occurred.

## 3. Entities

### 3.1 ExchangeRequestVersion — hospital-owned, outbound

Purpose: the hospital’s versioned request for a soiled pickup and a stated number of clean carts at `SITE-HARB-01`. The wire object is fixed by the supplied contract; local draft/export metadata stays outside the payload.

- `exchange_id` — string business ID; unique per exchange, not a reference row.
- `version` — integer ≥ 1; current record is the highest version for the `exchange_id`.
- `supersedes_version` — integer or null; null on v1, otherwise the immediately previous version of the same `exchange_id`.
- `site_id` — fixed `SITE-HARB-01`.
- `site_name` — fixed `Harborview Regional Medical Center`.
- `service_date` — `YYYY-MM-DD`, interpreted in `America/Chicago`.
- `pickup_window_start`, `pickup_window_end` — ISO 8601 UTC instants representing the site-local pickup window.
- `soiled_cart_count` — integer cart count.
- `soiled_estimated_weight_lb` — decimal pounds; an estimate, not a scale result.
- `linen_categories` — non-empty array drawn from `BED_LINEN`, `TERRY`, `PATIENT_GOWNS`, `SCRUBS`, `TABLE_LINEN`; duplicates are not meaningful.
- `clean_cart_count_requested` — integer cart count.
- `status` — `REQUESTED` or `CANCELLED`.
- `requested_at` — ISO 8601 UTC timestamp. It may be corrected by a later version if the recorded request time was wrong; local export time remains outside the wire.

Local metadata may include draft/sent state, creation and export timestamps, discarded state and the superseding local version, but must not be added to the fixed payload. Sent versions are immutable; corrections and cancellations are new versions. A `CANCELLED` version is a terminal business path for that `exchange_id`; recovery is a new exchange ID, not resurrection of the cancelled one. This terminal treatment is a simulator choice.

### 3.2 DeliveryConfirmation — courier-owned, received verbatim

Purpose: TwinPortsLinenCourier’s signed evidence of linen custody and movement. Harborview preserves the exact received payload and every version; it never locally edits a received confirmation.

- `confirmation_id` — string business ID.
- `version` — integer ≥ 1; current record is the highest version received for that `confirmation_id`.
- `supersedes_version` — integer or null; null on v1, otherwise the immediately previous version.
- `movement_id`, `movement_version` — courier/transport references; opaque to Harborview because it does not hold transport requests.
- `exchange_id`, `exchange_version` — the hospital request and version cited by the courier.
- `leg` — `SOILED_TO_PLANT` or `CLEAN_TO_SITE`.
- `service_date` — `YYYY-MM-DD`.
- `pickup_site_id`, `pickup_site_name`, `delivery_site_id`, `delivery_site_name` — fixed shared site/plant mappings.
- `cart_count` — integer; for a clean leg this is the number of clean carts delivered.
- `pickup_event_time`, `delivery_event_time` — ISO 8601 UTC event instants.
- `pickup_weight_lb`, `delivery_weight_lb` — decimal pounds recorded by the courier.
- `signed_by` — printed name of the site representative who released or received custody; for `CLEAN_TO_SITE` this is the hospital-side custody signature, not a local acceptance decision.
- `condition` — `OK`, `DAMAGED`, `SHORT`, `OVER` or `EXCEPTION`.
- `status` — `DELIVERED` or `EXCEPTION`.
- `recorded_at` — ISO 8601 UTC courier recording time.

A Harborview-relevant confirmation is one naming Harborview at the correct end of the leg: `CLEAN_TO_SITE` must run from `PLANT-NSL-01` to `SITE-HARB-01`; `SOILED_TO_PLANT` must run from `SITE-HARB-01` to `PLANT-NSL-01`. Both may be retained as custody evidence, but only a current clean-leg confirmation supports clean-linen receipt acceptance. This is a local routing constraint, not a change to the wire.

### 3.3 CleanLinenReceiptAcceptance — hospital-owned, local

Purpose: the coordinator’s operational acceptance decision for a specific clean delivery. It is not a wire record and never mutates the courier confirmation.

Suggested local fields:
- `acceptance_id` — local identifier.
- `confirmation_id`, `confirmation_version` — the exact courier evidence accepted or disputed.
- `exchange_id`, `exchange_version` — the request version cited by that confirmation.
- `service_date`.
- `accepted_at` — ISO 8601 UTC; must not precede `delivery_event_time`.
- `accepted_by` — hospital coordinator name; do not equate this with the wire’s `signed_by`.
- `outcome` — local vocabulary such as `ACCEPTED`, `ACCEPTED_WITH_EXCEPTION`, `REJECTED`; Draft may rename.
- `accepted_cart_count`, `accepted_weight_lb` — defaults may be the courier’s `cart_count` and `delivery_weight_lb`; the hospital is not required to reweigh.
- `cart_count_variance` — integer difference against the cited request’s `clean_cart_count_requested`.
- `exception_reason` — null on full acceptance; required on exception or rejection.
- Local void/supersession metadata for audit.

A later courier confirmation version makes the prior acceptance historical for current operational purposes; the hospital must record a new acceptance against the new current version. A mistaken acceptance is voided and re-recorded, never silently edited.

## 4. Tools

Draft chooses final tool names and signatures. The public surface needs these capabilities, with no payment, wash-processing or courier-dispatch endpoints:

1. **Exchange-request authoring** — create an unsent draft for `SITE-HARB-01`, update its operational fields, and discard it without producing a wire. Draft validation follows the field rules in §5.3.
2. **Version preparation** — from the current sent request, prepare a corrective or `CANCELLED` successor version before pickup. This allocates `version = current + 1` and `supersedes_version = current`; it does not edit the sent predecessor.
3. **Export** — transmit the exact fixed payload to NorthshoreLinen and mark that version sent. Refuse export of an unchanged duplicate, a non-current base version, an illegal version chain, or a correction/cancellation after known pickup. The export result must expose the exact wire values.
4. **Exchange readback** — get/list exchange requests by `exchange_id`, version, status, service date and current/superseded state; retain every sent version and its predecessor link.
5. **Delivery-confirmation import** — accept the exact fixed payload from TwinPortsLinenCourier, validate recipient/leg references, version chain, duplicate status and temporal order, and store it verbatim. An exact duplicate import returns a native error without any write. A later version is a new record, not an overwrite.
6. **Delivery-confirmation readback** — get/list by `confirmation_id`, version, `exchange_id`, `movement_id`, service date, leg and current/historical state; superseded versions remain retrievable as retired evidence.
7. **Receipt acceptance** — record a local acceptance against a current clean-leg confirmation, with full acceptance, accepted-with-exception or rejection and a reason. Refuse acceptance of a soiled-leg confirmation, a non-current confirmation version, an unknown exchange reference, or a confirmation whose status/condition does not evidence clean delivery.
8. **Acceptance readback and correction** — get/list acceptances and void/re-record a mistaken acceptance. A courier correction to weight, condition or event time requires re-acceptance against the new current version.

## 5. State & Rules

### 5.1 Time, season and units

- Shared clock: `2026-06-15T13:00:00Z`, which is `2026-06-15 08:00` in `America/Chicago`.
- `service_date`, reporting periods and local pickup windows use `America/Chicago`; wire timestamps are ISO 8601 UTC. For example, `2026-06-16 08:00` CDT is `2026-06-16T13:00:00Z`.
- The programme season is `2026-06-01` through `2026-09-30` inclusive. A new request’s service date must fall in that range.
- Weights are decimal pounds; cart counts and versions are integers. Currency and payment are out of scope.
- A future-dated delivery confirmation is not opening evidence and must not be processed before its event time. The illustrative `DC-TPLC-2026-0913` is not present at `2026-06-15T13:00:00Z`; it becomes receivable only when its `recorded_at`/delivery event is reached.

### 5.2 Version and currentness rules

- A versioned object is current by highest version. A predecessor names the immediately previous version: v1 has `supersedes_version = null`; vN > 1 has `supersedes_version = N - 1`.
- The hospital produces exchange requests sequentially with no skipped version and no branching.
- The hospital accepts legal later courier corrections even if an intermediate version is not held locally; currentness remains highest version, and the missing predecessor is a visible history gap rather than a reason to overwrite or reject the later record.
- Exact duplicate import of the same `confirmation_id` + `version` with identical values is a native error and writes nothing. Reuse of the same ID/version with different values is a conflicting duplicate and is also refused.
- A late-arriving lower confirmation version is stored as historical evidence if not already held; it does not become current.

### 5.3 Exchange-request validation

- `site_id`/`site_name` are fixed to `SITE-HARB-01` / `Harborview Regional Medical Center`; this environment does not create requests for other sites.
- `version` is a positive integer; `supersedes_version` follows §5.2.
- `service_date` is a valid local date within the 2026 season and is not before the local export date.
- `pickup_window_start` and `pickup_window_end` are UTC instants with end after start; both must fall on the stated `service_date` in `America/Chicago`.
- `requested_at` is a UTC timestamp, not later than export, and not later than `pickup_window_start`. A corrective version may correct a mistaken `requested_at`; a correction not concerning request time should carry the prior value forward.
- `soiled_cart_count` and `clean_cart_count_requested` are integers ≥ 0; at least one of the two must be greater than zero.
- `soiled_estimated_weight_lb` is decimal pounds ≥ 0.
- `linen_categories` is a non-empty subset of the five shared categories; no duplicates. The hospital typically uses `BED_LINEN`, `TERRY`, `PATIENT_GOWNS` and `SCRUBS`, but `TABLE_LINEN` remains a valid category if requested.
- There is no requirement that `clean_cart_count_requested` equal `soiled_cart_count`; the shared examples happen to match, but the contract keeps them independent.
- `status` is `REQUESTED` or `CANCELLED`.

### 5.4 Correction and cancellation before pickup

- A customer may issue a corrective or `CANCELLED` version only before courier pickup. Known custody evidence controls: if an imported confirmation for the exchange records a `pickup_event_time`, later correction/cancellation export is refused.
- When no pickup evidence is held, the simulator may use the scheduled `pickup_window_end` in `America/Chicago` as a conservative local cutoff. This is a simulator choice, not proof that pickup occurred; a delayed pickup may require a new request rather than a late correction.
- Cancellation is a new version with status `CANCELLED`; it does not delete the prior request. A `CANCELLED` exchange is terminal for that ID.
- A correction may change service date, window, cart counts, estimated soiled weight, categories or a mistaken `requested_at`. It may not change `exchange_id` or `site_id`; a wrong identity requires cancelling the wrong request and creating a new one before pickup.
- If a confirmation arrives after cancellation or after a corrected version, it is still imported as courier evidence. The conflict is recorded; the peer record is not deleted and the request is not silently “un-cancelled.”

### 5.5 Delivery-confirmation import rules

- The exact fixed payload is stored; no local field is added inside the wire.
- `leg` must be `SOILED_TO_PLANT` or `CLEAN_TO_SITE`; `condition` and `status` must use their closed vocabularies.
- `movement_id`/`movement_version` are opaque references. The hospital must not require a local transport request, because it does not own or hold one.
- `exchange_id` must identify a hospital exchange request, and `exchange_version` must be one of its sent versions. Unknown or never-exported references are refused as misdirected data.
- Harborview holds a confirmation only when it is the correct party to the leg:
  - `CLEAN_TO_SITE`: pickup from `PLANT-NSL-01`, delivery to `SITE-HARB-01`.
  - `SOILED_TO_PLANT`: pickup from `SITE-HARB-01`, delivery to `PLANT-NSL-01`.
- Site and plant IDs/names must match their shared mappings; a mismatched known-name pair is refused for courier correction rather than normalized locally.
- `cart_count` is an integer ≥ 0; weights are decimal pounds ≥ 0; `signed_by` is non-empty.
- `pickup_event_time` precedes `delivery_event_time`; `recorded_at` is not earlier than `delivery_event_time`; timestamps must not be in the future relative to the receiving clock.
- `service_date` is a valid local date. The confirmation’s cited exchange version may be superseded; that is preserved and flagged, not rewritten.
- A confirmation with `status = EXCEPTION` is still evidence of a delivery event with an exception; it does not become a non-event.

### 5.6 Clean-linen receipt acceptance

- Acceptance requires the **current** `CLEAN_TO_SITE` confirmation for `SITE-HARB-01`, with status `DELIVERED` or `EXCEPTION`, and a known exchange/version reference.
- Full `ACCEPTED` is appropriate only when all of the following hold: `condition = OK`, `status = DELIVERED`, `cart_count` equals the cited request’s `clean_cart_count_requested`, and the cited exchange version is the current exchange version.
- If the confirmation is `EXCEPTION`, `condition` is not `OK`, the delivered cart count differs from the requested clean count, the cited exchange version is superseded, or the exchange was `CANCELLED`, the hospital records `ACCEPTED_WITH_EXCEPTION` or `REJECTED` with a reason. The physical courier event remains unchanged.
- The hospital does not compare `delivery_weight_lb` to an expected clean weight: the exchange-request wire contains no clean weight, and the hospital does not hold the transport request’s `clean_weight_lb`. It also does not compare actual weights to `soiled_estimated_weight_lb`. No numeric weight tolerance is invented.
- A delivery outside the planned pickup window is informational, not by itself a rejection. The supplied clean example records delivery at `2026-06-16T15:05:00Z`, five minutes after a `15:00:00Z` window end, with `condition = OK`; a local rule must not treat that as a hard failure.
- `accepted_at` must be at or after `delivery_event_time` and not later than the receiving clock. `accepted_by` is local; `signed_by` remains the courier-wire custody name.
- A later courier correction to weight, condition or event time requires re-acceptance against the new current version. The prior acceptance remains historical and must not be silently mutated.
- Mistaken acceptance references or times are handled by voiding and re-recording the local acceptance, never by editing the received confirmation.

### 5.7 Correction coverage and unknowns

- **Unsent drafts:** fully editable or discardable; no wire, version chain or peer effect.
- **Sent wrong request identity/site:** cancel the wrong exchange before pickup and create a new exchange ID; do not reuse the wrong ID for a different site.
- **Sent wrong service date/window/count/category/request time:** issue a corrective version before pickup; after pickup, the original event evidence cannot be rewritten and the discrepancy belongs in receipt acceptance or a new request.
- **Wrong or corrected courier event:** only the courier can issue a new confirmation version; the hospital preserves both versions and re-accepts against the current one.
- **Unknown:** the exact local acceptance vocabulary, whether `requested_at` is carried forward or corrected in a particular correction, and the conservative pickup cutoff are simulator choices. The fixed wire fields, version identity, statuses and units are not.

## 6. Reference Data

| Table | Entries needed | Why |
|---|---|---|
| Shared site | `SITE-HARB-01` / `Harborview Regional Medical Center`, `America/Chicago` | Request `site_id`/`site_name`; confirmation delivery or pickup site. |
| Shared plant | `PLANT-NSL-01` / `Northshore Textile Services Plant` | `CLEAN_TO_SITE` pickup origin and `SOILED_TO_PLANT` destination. |
| Shared carrier | `CARRIER-TPLC-01` / `Twin Ports Linen Courier` | Local display and confirmation provenance. |
| Programme season | `NSL-2026`; `2026-06-01` through `2026-09-30` | Service-date eligibility. Not a wire key. |
| Linen categories | `BED_LINEN`, `TERRY`, `PATIENT_GOWNS`, `SCRUBS`, `TABLE_LINEN` | Closed `linen_categories` vocabulary. |
| Exchange status | `REQUESTED`, `CANCELLED` | Closed exchange-request status vocabulary. |
| Delivery leg | `SOILED_TO_PLANT`, `CLEAN_TO_SITE` | Closed leg vocabulary; only clean leg supports acceptance. |
| Condition | `OK`, `DAMAGED`, `SHORT`, `OVER`, `EXCEPTION` | Closed courier condition vocabulary. |
| Confirmation status | `DELIVERED`, `EXCEPTION` | Closed courier status vocabulary. |
| Local acceptance outcome | e.g. `ACCEPTED`, `ACCEPTED_WITH_EXCEPTION`, `REJECTED` | Draft-local vocabulary for receipt acceptance, not a peer wire. |

A representative hospital dock window is `08:00`–`10:00` `America/Chicago`, matching the opening request’s `13:00Z`–`15:00Z` window; it is operational reference, not a closed eligibility rule. No item-level linen catalog, par-location roster or rate table is required because the exchange wire carries aggregate cart counts and no payment is in scope. `ACCT-PRET-0142`, pretreatment parameters and compliance determinations belong to other members and are excluded.

## 7. Response Examples

No verified public API, SDK model or OpenAPI schema exists for this workflow, so there is no vendor response shape to reproduce. The fixed exchange-request and delivery-confirmation payloads are supplied in the shared handoffs; use those exact examples rather than copying or replacing them here.

At opening, the only exchange record is current `EXC-HARB-2026-0042` v1 with `supersedes_version: null` and `status: REQUESTED`; there is no delivery confirmation, transport record or receipt acceptance. `DC-TPLC-2026-0913` is an illustrative future clean-leg confirmation, not an opening record, and must not be created or accepted until its event time is reached. Local readback, list, pagination and error envelopes remain Draft’s design.