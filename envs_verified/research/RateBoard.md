## 1. Direction

**RateBoard** — the pricing coordinator's desk of the Alder Commons car-sharing cooperative: it owns the published hourly rate codes, the priced protection (insurance) options and the return terms that the reservations coordinator reads, quotes and copies into a booking request. The gap it fills is the missing **published-tariff layer** in the CarShare ecosystem: MemberDesk owns *which protection option a member elected* but explicitly holds no prices, BookingBoard owns the *quote snapshot* but must not invent terms, and ChargeSheet must settle against *the terms quoted at booking*. Nothing in the ecosystem currently publishes those terms.

## 2. Overview

The operator is the cooperative's pricing coordinator. Two connected workflows are in scope: (a) **publish and revise the tariff** — create a rate code for a vehicle class, revise its hourly price or any return/mileage term, archive it when withdrawn, and add or re-price the protection options that mirror MemberDesk's protection catalogue; (b) **quote and resolve terms** — compare the published offers, protection options and return terms for the requested pickup, produce a member-readable estimate in USD, and later resolve the exact rate code *and version* that a booking's quote snapshot cites so the reservations coordinator can confirm what the quoted terms were.

**Source grounding and its limit.** There is no public vendor API for a car-share cooperative's rate publishing, and no web access in this run, so no vendor endpoint is claimed. Two real sources are used, separately labelled:

* **Price-catalogue contract semantics** are grounded in the **Stripe API reference for the Prices and Products objects** (list pagination, errors, idempotency, as published for the 2024-era API versions; the exact version pin was not re-verified here). Stripe is the only widely documented public contract that models exactly what RateBoard needs: an immutable price with a lookup key, an integer minor-unit amount, a lowercase ISO currency, an `active`/archived flag, and the rule that a changed price is a *new price object*, never an edit. RateBoard is **not** Stripe and exposes no Stripe endpoint; those fields only inform local field design and behaviour.
* **Tariff terms** (hourly rate, included mileage with a daily cap and per-mile overage, late-return grace and per-started-hour penalty, fuel/charge return policy, cleaning fee, protection option with a per-hour price and a deductible tier) follow the pattern published by real car-share operators (Zipcar and Enterprise CarShare hourly plans with daily mileage allowances and overage charges; Turo and Zipcar protection/damage-waiver products priced per rental period with deductible tiers and stated exclusions). Those published figures are **not** reproduced or attributed here; the numeric values below are Alder Commons tariff fixtures and are marked as local policy.

**Exclusions.** RateBoard does not check availability, reserve or hold a vehicle, unlock anything, record returns, compute the settled charge, or decide maintenance. Its offers are *tariff rows, not availability* — VehicleYard's advisory fleet list and its pickup inspection are the only statements of availability. RateBoard never sees a booking; the join key downstream is the **rate code plus version** that BookingBoard stores in its quote snapshot (and, if quoting is persisted, the quote reference).

## 3. Entities

**RateOffer** — one member-facing hourly offer, i.e. a rate code.
Fields: `rate_code` (short stable key, the value BookingBoard stores in the quote snapshot; analogous to Stripe `lookup_key`), `label` (human-readable, e.g. "Compact hourly"), `description`, `applies_to_vehicle_classes` (list drawn from a closed local class vocabulary — see Reference Data), `status` (`published` | `archived`), `current_version` (integer), `created_at`, `updated_at`, `archived_at`, `archive_reason`. Ownership: RateBoard only; one record per rate code, never deleted.

**RateOfferVersion** — the immutable quote-terms version of a rate code. This is the record whose values are copied into the booking request, so it must be complete and self-contained.
Fields: `rate_code`, `version` (integer, starts at 1, monotonic per code), `effective_from` (timestamptz, PDT, the instant this version governs quotes for pickups at or after it), `published_at`, `published_by`, `reason_for_change` (required for version ≥ 2), `superseded_by_version` (nullable integer), `superseded_reason` (nullable), and the terms:
* `hourly_price_cents` (integer, USD minor units — Stripe's `unit_amount` convention), `currency` (`"USD"`),
* `minimum_hours` (integer ≥ 1; billable hours = max(estimated hours, minimum_hours)),
* `included_miles_per_hour` (integer), `daily_mileage_cap_miles` (integer; total included mileage for one rental day is capped at this),
* `excess_mile_price_cents` (integer, per mile),
* `daily_rate_cap_cents` (nullable integer; maximum time+mileage charge for one rental day),
* `late_grace_minutes` (integer), `late_charge_basis` (closed enum, see Reference Data),
* `fuel_return_policy` (closed enum, see Reference Data), `cleaning_fee_cents` (nullable integer).
A published version is never edited. Stripe's documented rule — "prices are immutable; you can't change `unit_amount` or `currency`, instead create a new price and archive the old one" (Stripe API reference, Prices) — is the model: only `superseded_by_version`, `superseded_reason` and status markers may be written after publication. Consequence to preserve: **the hourly unit is not a Stripe `recurring` price**, because Stripe's `recurring.interval` closed enum is `day | week | month | year` with no hourly interval; an hourly tariff is a `type: "one_time"` price whose unit is stated in the product's `unit_label` ("hour"). RateBoard should therefore state the unit explicitly (`hourly_price_cents` + "per hour") rather than borrow a recurring-interval shape.

**ProtectionOffer** (insurance option) — one priced protection option, keyed by the **MemberDesk protection option code**. MemberDesk's `list_protection_options` publishes the code/label/coverage catalogue and *deliberately contains no prices*; RateBoard prices each of those codes and must not mint a competing code vocabulary.
Fields: `protection_option_code` (must exist in MemberDesk's catalogue), `label`, `status` (`published` | `archived`), `current_version`, `created_at`, `updated_at`.

**ProtectionOfferVersion** — immutable priced version of a protection option.
Fields: `protection_option_code`, `version`, `per_hour_price_cents` (integer, USD minor units), `deductible_cents` (integer, may be 0), `coverage_summary` (member-readable text), `exclusions` (list of short strings), `effective_from`, `published_at`, `published_by`, `reason_for_change`, `superseded_by_version`, `superseded_reason`. No liability-limit or statutory-coverage figures are modelled — no verifiable Washington-specific car-share coverage rule was established in this run, and inventing one would be a regulation claim.

**OfferQuote** *(proposed; simulator choice — Draft may make quoting read-only instead)* — an immutable, explicitly **non-binding** estimate issued to the reservations coordinator so the case can be re-identified and re-read.
Fields: `quote_reference`, `rate_code`, `rate_version`, `protection_option_code`, `protection_version`, `pickup_at` (timestamptz PDT), `estimated_hours` (integer ≥ 1), `estimated_miles` (integer ≥ 0), `hourly_subtotal_cents`, `included_mileage_miles`, `estimated_excess_miles`, `estimated_excess_mile_charge_cents`, `protection_subtotal_cents`, `estimated_total_cents`, `currency` (`"USD"`), `quoted_at`, `valid_through` (nullable), `superseded_by_quote_reference` (nullable). It holds no vehicle and expires nothing.

**PricingAuditEntry** *(optional)* — append-only record per rate code / protection code: action, occurred_at, reason, prior and new values. Mirrors the append-only audit habit already used elsewhere in the ecosystem.

## 4. Tools

Source mappings are to the **Stripe Prices/Products API** as a semantic reference only (adaptation, not a vendor endpoint of RateBoard).

*Publish / revise the tariff*
* **`publish_rate_offer`** — creates a rate code with version 1 and makes it quotable. Inputs: `rate_code`, `label`, `description`, `applies_to_vehicle_classes`, all version-1 terms, `effective_from` (defaults to now; **may not precede now**). Source analogue: `POST /v1/products` (`type: "service"`, `unit_label: "hour"`) then `POST /v1/prices` (`type: "one_time"`, `unit_amount`, `currency: "usd"`, `lookup_key`, `active: true`). Refusals: duplicate `rate_code` among non-archived offers; unknown vehicle class; `hourly_price_cents` ≤ 0; `effective_from` in the past.
* **`revise_rate_offer`** — appends version *n+1* with a mandatory `reason_for_change` and `effective_from`, marks the prior version `superseded_by_version`, and leaves the prior version readable. Source analogue: `POST /v1/prices` (new price) + `POST /v1/prices/{old}` with `active: false`; where a stable code must keep resolving, `transfer_lookup_key: true` moves the `lookup_key` to the new price. Refusals: unknown or archived rate code; `effective_from` before now or overlapping an existing version's start; a revision that changes nothing.
* **`archive_rate_offer`** — withdraws a rate code so it cannot be quoted for new trips, with `archive_reason`. Past versions and already-issued quotes remain readable. Source analogue: `POST /v1/prices/{id}` with `active: false`.
* **`publish_protection_offer`** — adds the priced version 1 for an existing MemberDesk `protection_option_code` (per-hour price, deductible, coverage summary, exclusions, effective_from). Refusals: a code not present in MemberDesk's catalogue (report it as a missing mapping rather than creating a code); a second active option for the same code.
* **`revise_protection_offer`** — new priced version with reason and effective_from; prior version superseded but readable. Used for both re-pricing and a corrected deductible/coverage description.
* **`archive_protection_offer`** — withdraws a priced option so no new quote can select it.

*Discovery and comparison*
* **`list_rate_offers`** — the public offer list the coordinator compares: current version terms per rate code, filterable by `vehicle_class`, `rate_code` text, `pickup_at` (resolves the version **in force at that pickup instant**), `include_archived` (default false), `page`/`per_page`. Returns the comparable row set (hourly price, minimum hours, included miles, daily cap, excess-mile price, late terms, fuel policy, cleaning fee) so a separate compare tool is optional. Source analogue: `GET /v1/prices?active=true&type=one_time&currency=usd` with `lookup_keys[]` filtering and `limit`/`starting_after` pagination.
* **`get_rate_offer`** — full readback of one rate code **at a specified `version` (default: current)**, with version history newest first. This is the downstream identification tool: the reservations coordinator resolves the `rate_code` + `version` stored in a booking's quote snapshot and sees the exact terms plus whether that version is still current or superseded and why.
* **`list_protection_offers`** — priced protection options with current per-hour price, deductible and exclusions; filters `protection_option_code`, `pickup_at`, `include_archived`/`include_history`.

*Quote*
* **`quote_trip`** — computes and (if persisted) records an immutable estimate for `rate_code` (+ optional pinned `version`), `protection_option_code`, `estimated_hours`, `estimated_miles`, `pickup_at`. Returns the hourly price, included-mileage terms, return conditions and the USD amounts, i.e. exactly the values the coordinator maps into the BookingBoard request. It does not reserve, hold, expire or check availability, and must not be presented as a booking.
* **`get_quote`** / **`list_quotes`** *(only if quoting is persisted)* — readback by quote reference and recent-quote listing filtered by rate code or date, so a superseded estimate and its replacement are both visible.

Omit: any vehicle, availability, lock, return, charge or member endpoint — those belong to VehicleYard, ReturnBay, ChargeSheet and MemberDesk.

## 5. State & Rules

**Versioning and immutability (source-grounded: Stripe Prices).** A published version's price and terms are never edited; any change — including correcting a mistyped `hourly_price_cents`, a wrong included-mileage figure or a wrong deductible — is a **new version** with a `reason_for_change`, and the old version is marked superseded but stays readable with its reason. This mirrors Stripe's documented immutability rule and its `active: false` archiving. Simulator adaptation: the "version" concept replaces Stripe's separate `price_…` object ids, so downstream can cite `rate_code` + `version` instead of an opaque id.

**Effective dating (simulator rule).** `effective_from` is required and may not precede the current instant: RateBoard cannot backdate a tariff, so it cannot retroactively change what a past quote should have cost. A version governs quotes whose `pickup_at` falls at or after its `effective_from` and before the next version's `effective_from`; at most one version of a code may be in force at any instant (refuse overlaps). A version with a future `effective_from` is legitimate and must not be applied to an earlier pickup — the Saturday 2026-07-25 pickup uses the version in force on that date, not a version effective 2026-08-01.

**Selection and eligibility.** Quotes may only be produced from a `published`, non-archived rate code and a `published`, non-archived protection option. An archived code/option is refused for new quotes but remains fully readable, and quotes already issued from it remain valid records. RateBoard has no say over member eligibility: whether the member may book at all is MemberDesk's eligibility result, and RateBoard must not imply otherwise.

**Protection-code alignment (cross-member constraint, brief-grounded).** MemberDesk owns the closed protection-option catalogue and publishes it without prices; RateBoard prices *those* codes. Rules: exactly one active priced option per MemberDesk code; RateBoard must not invent a protection code MemberDesk does not publish, and when a MemberDesk code has no priced option the coordinator must see a clear "not priced" gap rather than a guessed price. The concrete code strings must be taken from MemberDesk's seeded `list_protection_options` values at build time — the codes used in Reference Data below are placeholders, not an authority. (Open item for Draft.)

**Quote arithmetic (simulator policy, USD minor units).**
`billable_hours = max(estimated_hours, minimum_hours)`; `hourly_subtotal = hourly_price_cents × billable_hours`;
`included_mileage = min(included_miles_per_hour × billable_hours, daily_mileage_cap_miles × ceil(billable_hours / 24))` (for a single Saturday errand run this is simply `included_miles_per_hour × billable_hours`, capped at the daily cap);
`excess_charge = max(0, estimated_miles − included_mileage) × excess_mile_price_cents`;
`protection_subtotal = per_hour_price_cents × billable_hours`;
`estimated_total = hourly_subtotal + excess_charge + protection_subtotal`, with `daily_rate_cap_cents` (if set) limiting the time+mileage component only — the cap's interaction with protection pricing is a local choice Draft must fix and state once. All amounts are integer cents in USD; do not use floats.
The quote is an estimate, not a settlement: the actual billable hours and miles come from ReturnBay's return time and odometer, and ChargeSheet applies the snapshot terms. RateBoard must not compute or post a charge.

**What the terms can and cannot settle.** ChargeSheet's documented inputs are the booking's rate snapshot plus ReturnBay's return time and odometer reading. Therefore only time-based and mileage-based terms (`hourly_price_cents`, `minimum_hours`, `included_miles_per_hour`, `daily_mileage_cap_miles`, `excess_mile_price_cents`, `late_grace_minutes`, `late_charge_basis`, `daily_rate_cap_cents`) are settlement-bearing. `fuel_return_policy` and `cleaning_fee_cents` are **published member-readable return conditions only**; they are not inputs ChargeSheet is documented to consume, so they must not be described as automatically charged. Draft should keep that distinction visible rather than silently widening ChargeSheet's inputs.

**Correction, supersession and staleness.** A defective published version is corrected by publishing a new version that names the superseded version and states the reason (e.g. "hourly price keyed as 11.50 instead of 15.10"); the defective version is marked superseded, can no longer be selected for a new quote, and remains readable with its `superseded_reason`. RateBoard's correction reaches downstream **only as a published fact** — a superseded code+version with an effective instant — because RateBoard holds no bookings. It must never rewrite, void or reprice a snapshot that BookingBoard already stored: the ecosystem rule is that ChargeSheet reads the rate snapshot and does not reprice from a later RateBoard offer. Whether a booking quoted from the superseded version is honoured, re-quoted or reassigned is BookingBoard's and ChargeSheet's decision; RateBoard only makes the supersession visible via `get_rate_offer(rate_code, version)` and the offer list. If quoting is persisted, an estimate taken from a defective version is superseded by a fresh estimate from the corrected version, and both remain readable.

**Mistaken inputs and unsent drafts.** Wrong vehicle class, wrong protection code, wrong effective date, transposed cents, and an offer created for the wrong vehicle class are all repaired by a new version or an archive plus a new offer — never by editing a published version. No draft state is required: publication is atomic. If Draft introduces a draft state, an unsent draft must be invisible to `list_rate_offers` and unquotable, and abandoning it must leave no published version.

**Time and currency.** All timestamps are Pacific local time with a stored UTC-7 offset; `current_time` is the shared 2026-07-24T16:00:00-07:00. All money is USD. RateBoard has no future-event tolerance and must not process anything at an earlier instant than the clock.

## 6. Reference Data

Small, static lookups plus a minimal opening tariff. All figures are **Alder Commons local policy fixtures**, not vendor facts.

**Vehicle class vocabulary** (closed local list; used to match an offer to the vehicle the coordinator picked from VehicleYard's advisory fleet list). Representative values: `compact`, `hatchback`, `midsize_sedan`, `wagon`, `cargo_van`, `pickup`. **Open item:** the authoritative class labels belong to VehicleYard's published fleet list; RateBoard must reuse VehicleYard's class vocabulary rather than define a competing one, and Draft should align the strings. (If a coded classification is wanted, the industry vocabulary is the ACRISS car classification code — category/type/transmission-fuel letters such as `C` compact, `E` economy, `I` intermediate, `S` standard, `F` fullsize, `W` wagon, `V` van — but the exact published table was not re-verified here, so do not assert ACRISS codes without checking.)

**`late_charge_basis`** (closed enum): `hourly_rate_per_started_hour` — the late charge accrues at the offer's own hourly price for each started hour beyond `late_grace_minutes`; `flat_late_fee` — a single stated fee. Needed because ChargeSheet derives a late amount from return time, so the basis must be quoted explicitly.

**`fuel_return_policy`** (closed enum): `same_level` (return at the same fuel/charge level as at pickup), `full_to_full`, `prepaid`. Industry-standard fuel-policy names adapted for a cooperative with both petrol and electric vehicles; informational to the member, not a ChargeSheet input.

**`currency`**: `USD` (display) / `usd` (Stripe's lowercase ISO convention). Every amount is an integer count of cents.

**Opening tariff fixtures (published before opening, so `effective_from` must be ≤ 2026-07-24 16:00 PDT; no quotes exist at open):**

| rate_code | label | class | hourly | min hrs | incl mi/hr | daily cap mi | excess ¢/mi | daily cap ¢ | late grace | late basis | fuel policy |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `ECO-HR` | Compact hourly | compact | 1 150 | 1 | 20 | 180 | 45 | 8 900 | 15 min | hourly_rate_per_started_hour | same_level |
| `WAGON-HR` | Midsize wagon hourly | wagon | 1 475 | 1 | 25 | 200 | 50 | 11 500 | 15 min | hourly_rate_per_started_hour | same_level |
| `VAN-HR` | Cargo van hourly | cargo_van | 1 900 | 2 | 20 | 150 | 60 | 13 900 | 15 min | hourly_rate_per_started_hour | same_level |

**Protection option fixtures** (codes are placeholders — must be replaced with MemberDesk's seeded `protection_option_code` values):

| protection_option_code | label | per hour ¢ | deductible ¢ | exclusions (examples) |
|---|---|---|---|---|
| `PROTECT_STANDARD` | Standard protection | 250 | 100 000 | personal belongings; use outside the cooperative's operating area |
| `PROTECT_REDUCED` | Reduced deductible | 600 | 25 000 | personal belongings; driving by an unlisted driver |
| `PROTECT_ZERO` | Zero deductible | 1 100 | 0 | personal belongings; deliberate damage; unauthorised off-road use |

The workflow needs these three tables because step 2 of the shared workflow compares "the public offer list, insurance options and return terms" and step 3 copies one rate code plus one protection option into the booking request. No member, vehicle, booking, return or charge data belongs here.

## 7. Response Examples

**Source limitation.** No public API specification exists for a car-share cooperative's rate publisher, so there is no vendor response envelope for RateBoard itself. The shapes below are the **verified Stripe contract semantics** that inform RateBoard's price-catalogue behaviour (Stripe API reference: Prices, Products, list pagination, errors). They are the source contract, not RateBoard wire output; local RateBoard record, list, quote and error JSON is left to Draft.

Stripe `Price` (documented fields; `recurring` is `null` for a one-time price, and there is no hourly interval in `recurring.interval`):

```json
{
  "id": "price_1PExample",
  "object": "price",
  "active": true,
  "billing_scheme": "per_unit",
  "created": 1750000000,
  "currency": "usd",
  "lookup_key": "ECO-HR",
  "livemode": false,
  "metadata": {},
  "nickname": "Compact hourly",
  "product": "prod_Example",
  "recurring": null,
  "tax_behavior": "exclusive",
  "type": "one_time",
  "unit_amount": 1150,
  "unit_amount_decimal": "1150"
}
```

Stripe `Product` (supplies the human-readable label and the unit label "hour", since Stripe has no hourly recurring price):

```json
{
  "id": "prod_Example",
  "object": "product",
  "active": true,
  "created": 1750000000,
  "default_price": "price_1PExample",
  "description": "Hourly use of a cooperative compact car",
  "livemode": false,
  "metadata": {},
  "name": "Compact hourly",
  "type": "service",
  "unit_label": "hour",
  "updated": 1750000000
}
```

Stripe list envelope (documented pagination: `limit` default 10, maximum 100, `starting_after` / `ending_before`, `has_more`; filter params include `active`, `type`, `currency`, `product`, `lookup_keys[]`):

```json
{
  "object": "list",
  "url": "/v1/prices",
  "has_more": false,
  "data": [ { "id": "price_1PExample", "object": "price", "active": true, "type": "one_time", "currency": "usd", "lookup_key": "ECO-HR", "unit_amount": 1150 } ]
}
```

Stripe error envelope (documented: `type` includes `invalid_request_error` and `api_error`; `code` e.g. `resource_missing`; `param` names the offending input; `doc_url`):

```json
{
  "error": {
    "type": "invalid_request_error",
    "code": "resource_missing",
    "message": "No such price: 'price_unknown'",
    "param": "id",
    "doc_url": "https://stripe.com/docs/error-codes/resource-missing"
  }
}
```

Two further documented Stripe behaviours RateBoard should mirror rather than re-derive: `metadata` is string-only key/value (unsuitable for typed numeric terms such as cents or mile allowances — hence explicit typed fields on the version record), and mutating POSTs accept an `Idempotency-Key` header so a retried `publish_rate_offer` does not create a duplicate version. Idempotency and retry semantics for the local tools, and the local quote/version/archive JSON, are Draft's to specify.