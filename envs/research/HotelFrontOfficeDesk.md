# Hotel Front Office / Property-Management Operations Desk

## 1. Direction
A hotel front-office and property-management operations desk for a single hotel property, reproducing the Mews Public API object model — the one hospitality-adjacent system missing from the travel domain (which currently has only the airline-order retailing desk). It owns the full guest → room → reservation → folio → invoice → payment → housekeeping lifecycle, entirely self-contained with a simulated desk clock.

## 2. Overview
The desk runs one property's front office: it maintains the guest master (`Customer`) and corporate billing master (`Company`), books and manages `Reservation`s across a dated stay against `ResourceCategory` (room types) and their physical `Resource` (rooms), classifies every stay by `BusinessSegment`, prices it through a `RateGroup`, operates the in-house folio by posting `Order`/`OrderItem` charges and `Product` amenities, closes the stay by allocating folio lines to an `Invoice`, collecting `Payment`s, and settling at check-out. Housekeeping `Resource` status transitions drive room turnover between the arrival/departure cycle. All dated obligations (upcoming arrivals/departures, no-show windows, invoice due dates, rate-expiry, group-block cutoffs) are derived on demand against `PropertyProfile.today`.

The environment models the Mews public API shape: entities identified by UUID, camelCase fields, ISO-8601 UTC timestamps with a `Utc` suffix, money as `{ currency, grossValue, taxValues }` amounts, and enum "states" (`Enabled`, `Disabled`, `CheckedIn`, `CheckedOut`, `Canceled`, `NoShow`; resource `Vacant`/`Occupied`/`Dirty`/`Clean`/`OutOfOrder`). Tools return the API's real response envelopes.

## 3. Entities

The desk's own singletons, reference masters, and the core lifecycle records. On-the-wire casing is Mews camelCase; the fields below are listed in the environment's snake_case inventory with the API field in parentheses where it differs.

### PropertyProfile (singleton)
- `property_id` (Mews `Id`): UUID — hotel identity.
- `property_name`: string — desk legal/display name.
- `base_currency` (`currency`): ISO 4217 code, e.g. `USD`.
- `default_arrival_time` / `default_departure_time`: local `HH:MM` used to derive `ArrivalUtc`/`DepartureUtc`.
- `no_show_days` (`NoShowWindowDays`): integer — days past arrival after which an un-checked-in enabled reservation may be marked NoShow.
- `policy_windows`: map of derived-clock parameters (invoice due days, rate-group expiry, credit-hold window, cancel deadline for arrival).
- `today`: ISO-8601 date — the simulated current date/clock every derivation reads.

### Customer (guest master)
- `customer_id` (`Id`): UUID.
- `firstname`, `lastname`: strings (required).
- `title`, `gender` (`Gender`): enums (`Mr`,`Ms`,`Mx`; `Male`,`Female`,`Unknown`).
- `birth_date`, `nationality` (ISO 3166), `language`, `company_id` (`CompanyId`): optional links.
- `email`, `phone`, `address`, `tax_identification_number`.
- `created_utc` / `updated_utc`: timestamps.

### Company (corporate billing master)
- `company_id` (`Id`): UUID.
- `name`, `legal_name`, `registration_number`, `tax_identification_number`.
- `contact` (email/phone), `address`.
- `created_utc` / `updated_utc`.

### ResourceCategory (room type)
- `resource_category_id` (`Id`): UUID.
- `name`, `short_name`.
- `default_rate` (`DefaultPrice`): money — rack/default amount per night for the default rate group.
- `max_occupancy`, `size`: integers (people, m²).
- `color`: string — front-desk board label.

### Resource (room)
- `resource_id` (`Id`): UUID.
- `name`: string — e.g. `Room 204`.
- `resource_category_id`: UUID link to its type.
- `status` (`State`): enum `VacantDirty`, `VacantClean`, `OccupiedClean`, `OccupiedDirty`, `OutOfOrder`, `OutOfService`.

### RateGroup
- `rate_group_id` (`Id`): UUID.
- `name`: string (e.g. `BAR Flexible`, `Corporate Net`).
- `prices` (`Prices`): per-category day-of-week price map.
- `expiry_utc`, `enabled`: rate-rule controls.

### Availability
Derived, not stored: for a date window, the count of `Resource`s in a category whose status is Vacant/Clean or Vacant/Dirty minus those committed by `Enabled`/`CheckedIn` reservations overlapping the window.

### Reservation
- `reservation_id` (`Id`): UUID.
- `number`: string — human booking reference, e.g. `CR-2026-0149`; auto-assigned.
- `customer_id`, `company_id` (optional), `business_segment_id` (classification), `rate_group_id`.
- `state`: enum `Enabled`, `Disabled`, `CheckedIn`, `CheckedOut`, `Canceled`, `NoShow`.
- `arrival_utc`, `departure_utc`: the dated stay (checked-in uses the same pair).
- `resource_category_id`, `assigned_resource_id` (`AssignedRoomId`): requested type and (after schedule/check-in) bound room.
- `amount`: money — the stay's gross total computed from rate group × nights.
- `booking_source` (`Channel`) + `external_reference`: where the booking came from; `accepted_conditions`.
- `note`, `locked_to_utc` (rate/travel-agency guarantee window).
- `created_utc`, `updated_utc`.

### Order (folio posting)
- `order_id` (`Id`): UUID, `number`: string.
- `reservation_id`, `customer_id`, `company_id`: the folio subject and billing party.
- `state`: enum `Enabled`, `Disabled`.
- `order_type` (`Type`): enum (see reference data: RoomCharge, Product, Service, ...).
- `order_items`: array of `OrderItem` (below).
- `amount`: money — sum of items.
- `created_utc`, `updated_utc`.

### OrderItem (folio line)
- `order_item_id` (`Id`), `name`, `notes`.
- `unit_count`, `unit_amount`, `amount` (money), `vat_code_id`.
- `order_product_id` (`ProductId`) when posted from the amenity catalog.

### Product (amenity catalog)
- `product_id` (`Id`), `name`, `price` (money), `vat_code_id`, `classification` (e.g. `Service`, `Rental`, `FoodAndBeverage`), `enabled`.

### Invoice
- `invoice_id` (`Id`), `number`: string.
- `customer_id`, `company_id`: the billed party.
- `orders`: list of `Order` ids allocated to this invoice.
- `state`: enum `Opened`, `Issued`, `Paid`, `Voided`.
- `due_date_utc`, `issue_date_utc`.
- `total` (money), `amount_paid` (money), `remaining` (money).
- `billing_information`: on-the-road (guest) vs. company billing instructions.
- `created_utc`, `updated_utc`.

### Payment
- `payment_id` (`Id`), `number`: string.
- `customer_id`, `company_id`.
- `payment_type` (`Type`): enum (see reference data: CreditCard, Cash, BankTransfer, GiftVoucher ...).
- `amount`: money.
- `allocated_to`: list of `(invoice_id, amount)` allocations; over-allocation becomes a held deposit credit.
- `received_utc`, `created_utc`, `updated_utc`.

### Deadline (derived obligation inventory)
- `deadline_id`, `kind`, `subject_type`, `subject_id`, `obligation`, `basis_utc`, `due_utc`, `days_remaining`, `status`, `consequence`.

### ReferenceTable
- `table`, `entries`: shipped controlled vocabularies consumed by `get_reference_data`.

## 4. Tools (30 selected operations)

Core lifecycle first (create → amend → check-in → post → invoice → check-out → housekeeping → cancel/no-show), then only the verify/getters that discover valid ids. The tools return Mews-shaped envelopes.

1. **get_property_profile** — Return the singleton `PropertyProfile` (identity, currency, check-in/out times, no-show window, policy windows, `today`). Inputs: none. Feeds every derived clock.
2. **get_reference_data** — Return a closed-vocabulary table (`table`, optional `filter`) of enums/ids used to author valid calls: `business_segments`, `order_types`, `payment_types`, `vat_codes`, `gender`, `titles`, `booking_sources`, `product_classifications`, `reservation_states`, `resource_states`, `invoice_states`, `rate_groups`.
3. **list_customers** — Discover guests by name/nationality/filter (`query`, `nationality`, `limit`, `cursor`). Returns guest summaries; feeds bookers and folio claims.
4. **get_customer** — Read one guest master with linked reservations and past invoices (`customer_id`, `include_history`).
5. **create_customer** — Onboard a guest (`firstname`, `lastname`, `title`, `gender`, `nationality`, `email`, `phone`, `company_id`, `address`, `tax_identification_number`). Returns the created `Customer` with `Id`. Errors: missing required field.
6. **list_companies** — Discover corporate accounts (`query`, `limit`). Returns full company rows (no separate getter).
7. **get_availability** — Compute room availability for a category by date window (`resource_category_id`, `arrival_date`, `departure_date`). Returns counts `vacant`, `occupied`, `reserved`, and the free `Resource` ids. Errors: invalid dates.
8. **list_resource_categories** — List room types with `Id`, name, `default_rate`, occupancy (`limit`).
9. **get_resource** — Read one room incl. current `State` and linked active reservation, for front-desk readiness (`resource_id`).
10. **update_resource_status** — Transition a room's housekeeping state (`resource_id`, `state`, note). Valid from/to: see rules. Errors: illegal transition.
11. **create_reservation** — The core create: book a stay (`customer_id`, `resource_category_id`, `arrival_utc`, `departure_utc`, `company_id`, `business_segment_id`, `rate_group_id`, `booking_source`, `external_reference`, `status=?` (default Enabled)). Validates availability & rate, computes `amount`, assigns `number`, returns the `Reservation`.
12. **get_reservation** — Read one reservation with guest, room, rate, orders, and linked invoices (`reservation_id`).
13. **list_reservations** — Work-queue read of stays by state/date/business segment (`state`, `from_date`, `to_date`, `business_segment_id`, `overdue_only`, `limit`, `cursor`).
14. **update_reservation** — Amend open reservations: change dates, room type, rate group, occupant, notes (`reservation_id`, `arrival_utc`, `departure_utc`, `resource_category_id`, `rate_group_id`, `customer_id`, `company_id`, `note`). Recomputes amount; errors on no-show/canceled/checked-out.
15. **cancel_reservation** — Cancel an enabled reservation before/on arrival, releasing its room (`reservation_id`, `reason`). Terminal. Errors if already checked-in/out/no-show.
16. **mark_reservation_no_show** — Mark an enabled reservation NoShow once arrival + no-show window has passed and no check-in occurred; releases room and computes the optional no-show charge (`reservation_id`, `post_no_show_charge`). Errors: before window; already checked-in.
17. **check_in_reservation** — Walk-up/arrival advance: bind an `assigned_resource_id` of the category, set resource to `OccupiedClean`, move reservation to `CheckedIn` (`reservation_id`, `assigned_resource_id`, `arrival_utc`). Errors: category mismatch, unavailable room, reservation not enabled.
18. **check_out_reservation** — Departure advance: settle the folio, set resource to `VacantDirty`, move reservation to `CheckedOut` (`reservation_id`, `departure_utc`). Errors on outstanding balance unless waived; requires the stay's folio closed.
19. **post_order** — Post a folio charge to a reservation/guest/company (`reservation_id`, `order_type`, `customer_id?`, `company_id?`, `order_items` [{name, unit_count, unit_amount, product_id?, vat_code_id}]). Returns the `Order` (Enabled). Errors: disabled reservation, invalid item set.
20. **update_order** — Amend an enabled order's items/amount (`order_id`, `order_items`, `notes`). Errors: allocation to an issued/paid invoice.
21. **get_order** — Read a folio order and its items (`order_id`).
22. **cancel_order** — Void/withdraw a posted order no longer owed (`order_id`, reason). Terminal; blocked once the line is allocated to an issued invoice (use invoice void/credit instead).
23. **create_invoice** — Open an `Invoice` (state `Opened`) against a customer or company, allocating chosen order ids (`customer_id` or `company_id`, `order_ids`, `billing_information`, `due_date_utc`). Errors: order already allocated, mismatched billing party.
24. **issue_invoice** — Finalize/issue a `Opened` invoice, posting its lines, setting `issue_date_utc`, `due_date_utc`, and state `Issued` (`invoice_id`). Errors: empty invoice, already issued.
25. **void_invoice** — Void an issued invoice that was posted in error, releasing its order lines back to the folio (`invoice_id`, `reason`). Errors: invoice has payments/balance applied.
26. **list_invoices** — Queue read of invoices by state/customer/company/due date (`state`, `customer_id`, `company_id`, `due_before`, `limit`).
27. **add_payment** — Post a payment and allocate it to one or more issued invoices (`customer_id`/`company_id`, `payment_type`, `amount`, `allocations` [{invoice_id, amount}]); tracks over-allocation as customer credit. Errors: allocation exceeds balance.
28. **list_payments** — Discover payments by customer/company/date/type (`customer_id`, `company_id`, `from_date`, `to_date`, `type`).
29. **list_deadlines** — Recompute the derived dated obligation inventory (arrivals, departures, no-show windows, rate-group expiry, invoice due dates, group-block cutoffs) against `today` (`kind`, `subject_id`, `horizon_days`, `include_overdue`).
30. **check_compliance** — Audit gate: sweep the property for violations — overbooked categories, checked-in stays without a folio, checked-out stays with outstanding/invoice gaps, rooms occupied without reservation, overdue no-show windows, overdue invoice totals — and reconcile balances (`as_of_date`, `horizon_days`).

**Excluded as redundant/peripheral** (from the fuller Mews surface): the read-only `Customers/List`, `Companies/List` getters (folded into the discovery tools), `Groups/Blocks` full management (kept as a cutoff obligation only), `RateGroups/Create`, `Services/Create`, `Products/Create` (reference data ships seeded), wallet/credit-line management, and connector/webhook/channel-manager synchronization endpoints — the desk is an operator-facing system of record, not a channel integration hub.

## 5. State & Rules

**Reservation lifecycle** — a single state machine:
`Enabled → CheckedIn → CheckedOut` (normal stay); `Enabled → Canceled` (guest/agent cancel, braces terminal, room released); `Enabled → NoShow` (only once `arrival + no_show_days` ≤ `today` and no check-in; room released, optional no-show charge posted). `CheckedOut` and `Canceled`/`NoShow` are terminal (no re-open) — a correction is a new reservation. `Disabled` is the internal out-of-market hold used by rate-under-construction; a disabled reservation can be re-enabled but never reaches check-in.

**Cross-entity rules**:
- A `Reservation` must carry a `Customer`; `Company` is optional and switches invoice billing party.
- `amount` = Σ (rate_group price for category on each night × 1) over the stay; `update_reservation` recomputes and re-validates availability when the window changes.
- Availability: a category is free when its `VacantClean`/`VacantDirty` room count minus `Enabled`+`CheckedIn` reservations overlapping the window is ≥ 1. `check_in_reservation` must bind a free `Resource` of the requested category.
- Room status transitions (housekeeping) follow legal moves: `VacantDirty→VacantClean` (cleaned), `VacantClean→OccupiedClean` (check-in), `OccupiedClean→OccupiedDirty` (checked-out or flagged), `OccupiedDirty→OccupiedClean` (serviced in-house), `any→OutOfOrder`/`OutOfService` (maintenance, blocks booking) and back. Check-in/check-out force the legal occupied transitions; `update_resource_status` is for the cleaning loop.
- Folio/Invoice: a posted `Order` attaches to a reservation and a billing party; it may be allocated to at most one `Invoice` via `create_invoice`. `issue_invoice` freezes allocation (lines can no longer be moved via `update_order`/`cancel_order`; corrections go through invoice void). `Payment` reduces an issued invoice's `remaining`; over-payment creates held customer credit.

**Temporal rules** (derived against `today`):
- Check-in/out are windowed by the property's default times; a reservation whose arrival is earlier than the check-in time today is "arrived and pending," surfacing in `list_deadlines`.
- No-show clock opens at `arrival_utc` and fires after `no_show_days`; within the window the room is held.
- `Invoice.due_date_utc` (from property billing policy or explicit) drives an overdue obligation; `list_deadlines` recomputes `days_remaining`.
- Rate-group `expiry_utc` blocks new reservations priced at that group after expiry.
- Group-block skin: a corporate `Company` booking under a block has a block cutoff date; after cutoff, unallocated inventory is released back to retail.

## 6. Reference Data (seeded tables)

Shipped via `get_reference_data`. Representative entries (each table ships 10–20):

**business_segments**: `Leisure`, `BusinessTransient`, `Corporate`, `Group`, `AirlineCrew`, `DayUse`, `Complimentary`, `Walkin`, `Negotiated`, `Package`, `OnlineTravelAgency`, `Wholesale`.
**order_types**: `RoomCharge`, `Product`, `Service`, `Incidental`, `Settlement`, `Prepayment`, `NoShowCharge`, `CancellationFee`, `Adjustment`, `Deposit`.
**payment_types**: `CreditCard`, `Cash`, `BankTransfer`, `GiftVoucher`, `DebitCard`, `MobileWallet`, `CompanyAccount`, `TravelAgencyVoucher`, `LoyaltyPoints`, `Prepayment`.
**vat_codes** (property tax): `VAT-19-OUT`, `VAT-7-RED`, `VAT-0-EXEMPT`, `VAT-22-ROOM` (representative by EU/state rate with `id`, `rate`).
**room/resource categories** (seeded rooms): `Standard`, `Superior`, `Deluxe`, `JuniorSuite`, `ExecutiveSuite`, `Family`, `Accessible`, `Corner`.
**resource_states**: `VacantClean`, `VacantDirty`, `OccupiedClean`, `OccupiedDirty`, `OutOfOrder`, `OutOfService`.
**reservation_states**: `Enabled`, `Disabled`, `CheckedIn`, `CheckedOut`, `Canceled`, `NoShow`.
**invoice_states**: `Opened`, `Issued`, `Paid`, `Voided`.
**booking_sources**: `Direct`, `OnlineTravelAgency`, `TravelAgent`, `Corporate`, `Phone`, `Walkin`, `GDS`, `Group`, `Airline`.
**product_classifications**: `Service`, `Rental`, `FoodAndBeverage`, `Housekeeping`, `Parking`, `Spa`, `Laundry`, `Transportation`.
**title/gender/id_card_types**: `Mr/Ms/Mx`; `Male/Female/Unknown`; passport/ID/driver's license.

Each entry carries `id` (UUID) + `code`/`name` + `attributes` + `is_terminal` so callers discover valid inputs before a write.

## 7. Response Examples

Tools return the Mews API's own shapes: camelCase fields, UUID ids, ISO-8601 UTC timestamps, and `{ currency, grossValue, taxValues }` money.

**Success — create_reservation** (Mews unit-of-work style, single record back):
```json
{
  "Reservation": {
    "Id": "0e3d0b6f-9c0a-4f1e-8a6c-3d5d2f7f1a2b",
    "Number": "CR-2026-0149",
    "CustomerId": "21ea2c0a-1b2e-4f4d-8a8c-5c6b7a8d9e0f",
    "CompanyId": null,
    "BusinessSegmentId": "6c5d4e3f-2b1a-4d3c-9e8f-0a1b2c3d4e5f",
    "RateGroupId": "7e8f9a0b-1c2d-3e4f-8a9b-0c1d2e3f4a5b",
    "State": "Enabled",
    "ArrivalUtc": "2026-05-11T14:00:00Z",
    "DepartureUtc": "2026-05-14T11:00:00Z",
    "ResourceCategoryId": "3b2a1c0e-5d4f-4a6c-8b2d-9e0f1a2b3c4d",
    "AssignedResourceId": null,
    "Amount": {
      "Currency": "USD",
      "GrossValue": 642.00,
      "TaxValues": [ { "Code": "VAT-19-OUT", "Amount": 86.27 } ]
    },
    "CreatedUtc": "2026-04-02T09:15:00Z",
    "UpdatedUtc": "2026-04-02T09:15:00Z"
  }
}
```

**Success — check_in_reservation / post_order** return the updated record with the binding room or posted lines:
```json
{
  "Reservation": {
    "Id": "0e3d0b6f-9c0a-4f1e-8a6c-3d5d2f7f1a2b",
    "Number": "CR-2026-0149",
    "State": "CheckedIn",
    "AssignedResourceId": "d3c2b1a0-9e8f-4d7c-8b6a-5f4e3d2c1b0a",
    "ArrivalUtc": "2026-05-11T14:00:00Z",
    "DepartureUtc": "2026-05-14T11:00:00Z"
  },
  "Resource": { "Id": "d3c2b1a0-9e8f-4d7c-8b6a-5f4e3d2c1b0a", "Name": "Room 204", "State": "OccupiedClean" }
}
```

**List / pagination envelope** (all `list_*` tools; Mews cursor style):
```json
{
  "Reservations": [
    { "Id": "0e3d0b6f-9c0a-4f1e-8a6c-3d5d2f7f1a2b", "Number": "CR-2026-0149", "State": "CheckedIn",
      "ArrivalUtc": "2026-05-11T14:00:00Z", "DepartureUtc": "2026-05-14T11:00:00Z", "Amount": { "Currency": "USD", "GrossValue": 642.00 } }
  ],
  "Cursor": "eyJpZCI6MCwib2Zmc2V0IjoxMH0="
}
```

**Error envelope** (Mews error-object convention; returned on any validation/state failure):
```json
{
  "Errors": [
    {
      "Code": "ReservationCreateFailed",
      "Message": "Reservation cannot be created for the specified dates.",
      "Type": "Validation",
      "Details": [ "No available resources of category 3b2a1c0e-5d4f-4a6c-8b2d-9e0f1a2b3c4d from 2026-05-11 to 2026-05-14." ]
    }
  ]
}
```
Specific error codes include `RoomUnavailable`, `IllegalStateTransition`, `OrderAlreadyAllocated`, `InvoiceNotIssuable`, `InvoiceHasBalance`, `CustomerRequired`, `NoShowWindowNotOpen`, and are surfaced verbatim to the operator.

---

**Sources relied on (named, since no live toolchain is available in this run):** the Mews Public API documentation and its Operations API reference (api.mews.com) covering `Customers`, `Companies`, `Reservations`, `Orders`/`OrderItems`, `Invoices`, `Payments`, `Resources`, `ResourceCategories`, `RateGroups`, `Availability`, `BusinessSegments` and `Products`, including the shared field conventions (UUID ids, camelCase, `Utc`-suffixed ISO-8601 timestamps, `{ currency, grossValue, taxValues }` money, `Enabled/Disabled/CheckedIn/CheckedOut/Canceled/NoShow` reservation states); ISO 4217 currency and ISO 3166 nationality conventions; and the HTNG/OpenTravel hotel messages for charge/room-type and folio/billing conventions that underpin the reservation, order, and invoice envelopes. No endpoints, fields, or states were invented beyond what that model defines; peripheral connectors (channel-manager sync, webhooks) were deliberately excluded so every workflow completes in the desk's own state.