1. **Direction** — A single property-management company's residential leasing, rent/billing, maintenance, and security-deposit-operations desk, modelled on the Buildium Public API resource model and overlaid with common U.S. landlord–tenant statutory clocks. It fills the real-estate operations gap: every shipping/construction/loan environment stops at closing or servicing, and none owns the ongoing lease-to-move-out commercial lifecycle of rental housing.

2. **Overview** — The environment is the operations desk of one multi-family / small-portfolio property-management company. It owns the full rental lifecycle of every unit: onboarding the building portfolio (Property → Unit), tenant onboarding (Tenant), the leasing lifecycle (Lease with a recurring rent schedule and security deposit, renewal, move-out), the money ledger (recurring RentCharge, one-time Charge, Payment posted against charges), the maintenance channel (WorkOrder against a Vendor), and the landlord–tenant notification layer (Notice) whose deadlines and the security-deposit disposition are driven by statutory clocks derived on demand against `DeskProfile.today`. All tenant and vendor counterparties live in desk state, so every workflow completes self-contained. IDs, pagination, field casing, and the error envelope follow the Buildium Public API conventions (resource-prefixed `Id` strings, PascalCase JSON, `x-pagination-*` response headers).

3. **Entities**

- **DeskProfile** — The management company's identity and the single simulated clock. `company_name` (str), `company_id` (str, e.g. `PM-1`), `base_currency` (str, `USD`), `policy_windows` (object: `deposit_return_days`, `late_fee_grace_days`, `rent_due_day`, `good_faith_estimate_days`, `pay_or_quit_days`, `rent_increase_days`, `nonrenewal_days`, `work_order_response_days`), `jurisdiction` (str, e.g. `"CA"`), `today` (iso date). Every deadline since derived against `today`.

- **Property** — A managed building (Buildium `properties`). `id` (int, PK), `name`, `address` (object), `property_type` (ref), `status` (ref: Active/On-Course-Hold), `unit_count` (derived), `created_at`.

- **Unit** — A rentable, addressable space inside a Property (Buildium `units`). `id` (`Unit-{n}`), `property_id` (int), `unit_number`, `status` (ref: Rented/Vacant/Off Market/Ready), `beds`, `baths`, `square_footage`, `market_rent` (decimal USD), `current_lease_id` (nullable), `rent_status` (On Market/Not On Market). `create_unit` seeds vacancy; `create_lease` flips status to Rented.

- **Tenant** — A person renting (Buildium `tenants`). `id` (`Tenant-{n}`), `firstname`, `lastname`, `email`, `mobile_phone`, `status` (ref: Active/Former/Prospect/Pending), `move_in_date` (from lease), `created_at`. Screen is recorded as intake only; no credit bureaus outside desk state.

- **Lease** — The agreement binding tenants to a unit (Buildium `leases`). `id` (`Lease-{n}`), `unit_id`, `tenant_ids` (array), `start_date`, `end_date`, `move_in_date`, `rent` (base monthly decimal), `rent_frequency` (ref), `security_deposit` (decimal USD), `status` (ref: Draft/Current/Past), `renewal_of_lease_id` (nullable), `move_out_date` (nullable), `deposit_disposition` (nullable object), `created_at`. Flipping a unit to Rented and a tenant to Active.

- **RentCharge** — A single scheduled rent period of a lease (the Buildium lease's embedded rent schedule materialised as rows). `id` (`RentCharge-{n}`), `lease_id`, `period_start`, `period_end`, `due_date` (derived from `rent_due_day` and lease start), `amount`, `status` (ref: Due/Partial/Paid/Void), `paid_amount`, `grace_through`.

- **Charge** — A one-time financial obligation posted to a lease/unit (Buildium `other-charges` / rent charges): late fees, pet fees, repair bills, utility pass-throughs. `id` (`Charge-{n}`), `lease_id`, `charge_type` (ref), `amount`, `posted_date`, `due_date`, `status` (ref: Unpaid/Partial/Paid/Void), `applied_balance`. `create_charge` with `charge_type="Late Fee"` is gated by the grace window; `charge_type="Move-out"` posts at `process_move_out`.

- **Payment** — Money received from a tenant and applied to charges (Buildium `payments`). `id` (`Payment-{n}`), `lease_id`, `amount`, `method` (ref), `received_date`, `allocation` (array of `{charge_id, amount}`), `overpayment` (decimal), `status` (ref: Posted/Refunded), `created_at`. Recording a payment settles the referenced charges in order (oldest due first) and partials rent charges.

- **WorkOrder** — A maintenance request or task on a unit (Buildium `work-orders`). `id` (`WorkOrder-{n}`), `unit_id`, `tenant_id`, `description`, `priority` (ref: Low/Normal/High/Emergency), `status` (ref: Open/In Progress/Completed/Cancelled), `trade` (ref), `vendor_id` (nullable), `estimated_cost`, `due_date` (derived from priority via `work_order_response_days`), `completed_by`, `actual_cost`, `created_at`, `closed_at`.

- **Vendor** — A contractor/service provider (Buildium `vendors`). `id` (`Vendor-{n}`), `company_name`, `trade` (ref), `email`, `phone`, `status` (ref: Active/Inactive), `created_at`. Chosen and attached to a WorkOrder to close it.

- **Notice** — A formal landlord–tenant communication that starts a statutory clock (Buildium's notice/rent-increase concepts; wording per common landlord-tenant statutes). `id` (`Notice-{n}`), `notice_type` (ref: Pay-or-Quit, Cure-or-Quit, Rent-Increase, Non-Renewal, Deposit-Disposition), `lease_id`, `issued_date`, `dated_for`, `response_due` (derived), `status` (ref: Issued/Served/Withdrawn), `body`, `created_at`. Issuing a Pay-or-Quit also opens a `Deadline` and a follow-up eviction/move-out track the desk must act on before expiry.

- **Deadline** — Derived, never-stored dated-obligation inventory row (shared shape with the other desks). `deadline_id`, `category` (deposit_return, late_fee, pay_or_quit, rent_increase, work_order, nonrenewal, charge_due), `subject_type`, `subject_id`, `obligation`, `basis_at`, `due_at`, `days_remaining`, `status` (Due/Met/At-Risk/Missed), `consequence`. Computed on demand from `DeskProfile.today` and `policy_windows`.

4. **Tools** (each: name — use case; params; behaviour; returns; errors)

- **get_desk_profile** — setup; (none) — returns DeskProfile including `policy_windows` and `today`. Errors: none.
- **get_reference_data** — discovery; (`table`, `filter`) — returns rows from `property_types`, `unit_status`, `lease_status`, `rent_frequencies`, `charge_types`, `payment_methods`, `work_order_status`, `work_order_priority`, `trades`, `notice_types`, `tenant_status`, `vendor_status`, `deadline_categories`, `error_codes`. Errors: `UnknownReferenceTable`.
- **list_properties** — discovery; (`property_type`, `status`, `limit`, `offset`) — returns `Property` array + `x-pagination-*` headers. Errors: none.
- **create_property** — portfolio setup; (`name`, `address`, `property_type`, `status`) — creates a Property and returns its id. Errors: `AddressValidation`.
- **list_units** — discovery; (`property_id`, `status`, `current_lease_id`, `limit`, `offset`) — returns `Unit` array + pagination headers. Errors: none.
- **get_unit** — verification; (`id`) — returns full Unit with `current_lease_id`, `market_rent`, `status`. Errors: `UnitNotFound`.
- **create_unit** — setup; (`property_id`, `unit_number`, `beds`, `baths`, `square_footage`, `market_rent`, `status`) — creates a vacant Unit. Errors: `DuplicateUnitNumber`, `InvalidStatus`.
- **list_tenants** — discovery; (`status`, `lease_id`, `search`, `limit`, `offset`) — returns Tenant array + pagination headers. Errors: none.
- **create_tenant** — tenant onboarding; (`firstname`, `lastname`, `email`, `mobile_phone`, `status`) — creates a Tenant. Errors: `InvalidEmail`.
- **list_leases** — discovery; (`unit_id`, `status`, `tenant_id`, `limit`, `offset`) — returns Lease array + pagination headers. Errors: none.
- **get_lease** — verification; (`id`) — returns full Lease with embedded rent schedule, current Unpaid charges, payments, deposit disposition, and derived deadlines. Errors: `LeaseNotFound`.
- **create_lease** — core create; (`unit_id`, `tenant_ids`, `start_date`, `end_date`, `move_in_date`, `rent`, `rent_frequency`, `security_deposit`) — validates the unit is Vacant and tenants are not already on a current lease, generates the RentCharge schedule, marks unit Rented and tenants Active, and returns the Lease with its first deadline set. Errors: `UnitOccupied`, `TenantConflict`, `InvalidDateRange`, `DepositExceedsLimits`.
- **renew_lease** — lifecycle advance; (`lease_id`, `new_end_date`, `new_rent`, `rent_frequency`) — closes a Current lease as Past with its move-out/deposit disposition optional, and opens a renewal Lease linked by `renewal_of_lease_id` with a new rent schedule; returns the new Lease id. Errors: `LeaseNotCurrent`.
- **list_rent_schedule** — reading; (`lease_id`, `due_from`, `due_to`, `limit`, `offset`) — returns the RentCharge rows of a lease with status and due/grace dates. Errors: none.
- **create_charge** — billing advance; (`lease_id`, `charge_type`, `amount`, `posted_date`, `due_date`) — posts a one-time Charge; if `charge_type="Late Fee"` it validates the grace window has lapsed for an overdue RentCharge, and caps the late fee per the window cap (e.g. ≤5% of rent). Errors: `ChargeTypeInvalid`, `LateFeeNotYetDue`, `LateFeeCapExceeded`.
- **list_charges** — work queue; (`lease_id`, `status`, `charge_type`, `due_before`, `limit`, `offset`) — returns Charge array + pagination headers. Errors: none.
- **get_charge** — verification; (`id`) — returns a Charge with `status` and `applied_balance`. Errors: `ChargeNotFound`.
- **record_payment** — money advance; (`lease_id`, `amount`, `method`, `received_date`, `allocation`) — allocates against charges (default oldest-due-first), marks RentCharges Paid/Partial, posts the Payment, and stores any overpayment on the lease; returns the Payment id and updated charge statuses. Errors: `PaymentExceedsDue`, `NoOutstandingCharges`, `AllocationMismatch`.
- **list_payments** — discovery; (`lease_id`, `status`, `received_from`, `received_to`, `limit`, `offset`) — returns Payment array + pagination headers. Errors: none.
- **process_move_out** — lifecycle advance; (`lease_id`, `move_out_date`) — sets the lease Past and unit's `move_out_date`, posts a Move-out Charge for unpaid balances, flips the unit to Vacant and tenant to Former, and starts the deposit-return clock. Returns the move-out summary and `deposit_due` derived from `deposit_return_days`. Errors: `LeaseNotCurrent`, `MoveOutDateInFuture`.
- **return_security_deposit** — statutory advance; (`lease_id`, `deductions` array `{charge_type, amount, note}`, `refund_amount`, `refund_method`) — closes the deposit disposition: returns the portion of `security_deposit` not covered by itemized deductions, and voids any remaining unpaid move-out charges against it; returns a DepositDisposition summary with the number of days used against the clock. Errors: `DepositAlreadyReturned`, `DeductionsExceedDeposit`.
- **list_work_orders** — discovery; (`unit_id`, `status`, `priority`, `due_before`, `limit`, `offset`) — returns WorkOrder array + pagination headers. Errors: none.
- **create_work_order** — maintenance create; (`unit_id`, `tenant_id`, `description`, `priority`, `trade`, `estimated_cost`) — creates an Open WorkOrder (an Emergency order is not required to wait) with a derived `due_date` from `work_order_response_days`. Errors: `UnitVacant` (non-emergency requests on vacant units rejected), `TenantMismatch`.
- **update_work_order_status** — maintenance advance; (`id`, `status`, `vendor_id`, `actual_cost`) — moves Open→In Progress→Completed (Completed requires an Active vendor and records actual cost) or Cancelled; returns the WorkOrder. Errors: `WorkOrderNotFound`, `VendorRequired`, `VendorInactive`, `InvalidTransition`.
- **list_vendors** — discovery; (`trade`, `status`, `limit`, `offset`) — returns Vendor array. Errors: none.
- **create_vendor** — setup; (`company_name`, `trade`, `email`, `phone`) — creates an Active Vendor. Errors: `DuplicateVendor`.
- **issue_notice** — statutory create; (`notice_type`, `lease_id`, `issued_date`, `dated_for`, `body`) — issues a Notice and opens the matching derived Deadline (Pay-or-Quit → `pay_or_quit_days`; Rent-Increase → `rent_increase_days`; Non-Renewal → `nonrenewal_days`; Deposit-Disposition is informational and must precede the deposit-return window); returns the Notice id and due date. Errors: `NoticeTypeInvalid`, `LeaseInactive`.
- **list_notices** — discovery; (`lease_id`, `notice_type`, `status`, `due_before`, `limit`, `offset`) — returns Notice array + pagination headers. Errors: none.
- **list_deadlines** — obligations; (`category`, `subject_id`, `horizon_days`, `include_overdue`) — derived Deadline inventory across leases, charges, deposits, work orders, and notices. Errors: none.
- **check_compliance** — audit gate; (`as_of_date`, `horizon_days`, `lease_id`) — recomputes every clock and cross-checks: deposit returned within `deposit_return_days`, late fee only after grace, Pay-or-Quit action taken before expiry, vacancy work-order completion, lease expiry vs renewal, unreturned deposit exposure. Returns violations/warnings with consequences. Errors: none. Errors common to all read tools follow the Buildium error envelope.

Representative source operations excluded as redundant or peripheral: Buildium's owners/contacts and general-ledger/journal accounting, asset (bank-account) management, message/discussion threads, document uploads, and report-generation endpoints are out of scope because they do not advance the unit→lease→payment→deposit→maintenance core lifecycle. Buildium's dozens of thin `PATCH` CRUD getters are collapsed into the discovery list tools.

5. **State & Rules**

- **Lease state machine**: `Draft → Current → Past`. `create_lease` directly creates Current from a Vacant unit; `renew_lease` moves a Current lease to Past and opens a new Current lease (`renewal_of_lease_id` links them). `process_move_out` moves Current → Past and requires the unit to be Vacant. No lease may overlap on a unit.
- **Unit state machine**: `Vacant ↔ Rented`; `create_lease` → Rented; `process_move_out` → Vacant; `create_unit` starts Vacant; statuses `Off Market` and `Ready` only via `create_unit`/internal transitions.
- **Money ledger**: RentCharge is generated automatically at lease start for the full term (due on `rent_due_day` of each period). A Payment allocates oldest-due-first (or per explicit `allocation`), marking charges Partially/Paid. A Charge of `Late Fee` is only postable after the grace window (`late_fee_grace_days`) has elapsed on an overdue RentCharge and is capped at the window cap. Overpayment accrues on the lease and offsets the next due charge.
- **Security deposit (statutory)**: `process_move_out` starts the deposit-return clock (`deposit_return_days`, default 30; the CA desk uses 21 and NYC 14 as reference variants). The desk must call `return_security_deposit` (itemized statement) before expiry; act only on deductions against real unpaid move-out charges. Missing the window yields a `Missed` deadline with consequence of full deposit liability; `check_compliance` flags it.
- **Notice clocks**: `Pay-or-Quit` (default 3 days) — the desk must take a follow-on action (move-out, eviction referral record) before expiry or self-harm. `Rent-Increase` (default 30 days; CA month-to-month variant 60). `Non-Renewal` (default 30 days). Each opens a `Deadline` measured from `today`.
- **Maintenance clocks**: non-emergency WorkOrder `due_date` = created + `work_order_response_days` (default 3); Emergency orders are immediate and flag as At-Risk if not completed next day. Completed requires an Active Vendor and writes `actual_cost`. Vacant-unit work orders are rejected.
- **Cross-entity rules**: a tenant cannot be on two current leases; a unit with an unresolved deposit disposition cannot be re-leased; a Pay-or-Quit notice on a lease stops automatic `renew_lease` until resolved; all monies reconcile (sum of Payments = sum of settled charge balances, deposit = deductions + refund).
- **Temporal rules**: all obligation `due_at` values are derived on demand from `DeskProfile.today`; no deadline is stored. Late-fee and deposit windows count calendar days from the triggering date; notice windows count from `dated_for`. A date that falls on a weekend/holiday rolls to the next business day per the desk calendar.

6. **Reference Data**

- `property_types`: Apartment Building, Multi-Family Complex, House, Duplex, Condominium, Townhouse, Commercial, Mixed-Use.
- `unit_status`: Rented, Vacant, Off Market, Ready.
- `rent_frequencies`: Monthly, Semi-Monthly, Weekly, Quarterly.
- `charge_types`: Rent, Late Fee, Pet Fee, Utilities, Repair, Other, Move-out, Deposit Deduction.
- `payment_methods`: Credit Card, ACH, Cash, Check, Money Order.
- `work_order_status`: Open, In Progress, Completed, Cancelled.
- `work_order_priority`: Low, Normal, High, Emergency.
- `trades`: Plumbing, Electrical, HVAC, Carpentry, Locksmith, Pest Control, Painting, Appliance Repair, Landscaping, Cleaning.
- `tenant_status`: Prospect, Pending, Active, Former.
- `vendor_status`: Active, Inactive.
- `notice_types`: Pay-or-Quit, Cure-or-Quit, Rent-Increase, Non-Renewal, Deposit-Disposition.
- `deadline_categories`: deposit_return, late_fee, pay_or_quit, rent_increase, nonrenewal, work_order, charge_due.
- `error_codes`: UnitNotFound, LeaseNotFound, ChargeNotFound, WorkOrderNotFound, TenantConflict, UnitOccupied, InvalidDateRange, LateFeeNotYetDue, LateFeeCapExceeded, DepositAlreadyReturned, VendorRequired, InvalidTransition, PaymentExceedsDue, NoticeTypeInvalid, UnknownReferenceTable, AddressValidation.

7. **Response Examples** — Bodies in Buildium Public API conventions (PascalCase JSON keys, resource-prefixed `Id`, `x-pagination-*` headers for lists, ISO-8601 dates, USD decimals as numbers).

**GET a single Unit (success)** — `get_unit`:
```json
{
  "Id": "Unit-7",
  "PropertyId": 2,
  "UnitNumber": "B1",
  "Status": "Rented",
  "RentStatus": "On Market",
  "Beds": 2,
  "Baths": 1,
  "SquareFootage": 920,
  "MarketRent": 1850.00,
  "CurrentLeaseId": "Lease-12",
  "PhysicalAddress": {
    "AddressLine1": "1200 Harbor Ave",
    "City": "San Diego",
    "State": "CA",
    "PostalCode": "92101",
    "Country": "US"
  }
}
```

**List a collection (list response with pagination headers)** — `list_tenants`:
```
HTTP/1.1 200 OK
x-pagination-limit: 25
x-pagination-offset: 0
x-pagination-total: 2
```
```json
[
  {
    "Id": "Tenant-3",
    "Firstname": "Jordan",
    "Lastname": "Reese",
    "Email": "jordan@example.com",
    "MobilePhone": "+15551234567",
    "Status": "Active",
    "MoveInDate": "2024-02-01"
  },
  {
    "Id": "Tenant-8",
    "Firstname": "Priya",
    "Lastname": "Nair",
    "Email": "priya@example.com",
    "MobilePhone": "+15558765432",
    "Status": "Former",
    "MoveInDate": "2023-06-15"
  }
]
```

**Create Lease (success with derived deadline)** — `create_lease`:
```json
{
  "Id": "Lease-12",
  "UnitId": "Unit-7",
  "Tenants": ["Tenant-3"],
  "StartDate": "2024-02-01",
  "EndDate": "2025-01-31",
  "MoveInDate": "2024-02-01",
  "Rent": 1850.00,
  "RentFrequency": "Monthly",
  "SecurityDeposit": 1850.00,
  "Status": "Current",
  "CreatedAt": "2024-01-10",
  "Deadlines": [
    {
      "DeadlineId": "dl-201",
      "Category": "late_fee",
      "SubjectType": "RentCharge",
      "SubjectId": "RentCharge-88",
      "Obligation": "Rent due; grace ends and late fee postable",
      "BasisAt": "2024-02-01",
      "DueAt": "2024-02-05",
      "DaysRemaining": 21,
      "Status": "Due",
      "Consequence": "Late fee cap 5% of rent"
    }
  ]
}
```

**Error envelope (Buildium convention)** — `list_units` on a bad property id:
```json
{
  "Message": "The requested unit was not found.",
  "ErrorType": "UnitNotFound",
  "ErrorCode": "UNIT_NOT_FOUND"
}
```

**Derived deadline row** — `return_security_deposit` legacy clock view via `list_deadlines`:
```json
{
  "DeadlineId": "dl-310",
  "Category": "deposit_return",
  "SubjectType": "Lease",
  "SubjectId": "Lease-12",
  "Obligation": "Return security deposit or provide itemized statement",
  "BasisAt": "2025-01-31",
  "DueAt": "2025-03-02",
  "DaysRemaining": 9,
  "Status": "At-Risk",
  "Consequence": "Full deposit liability if not returned"
}
```

Authoritative sources relied on (by name, per the no-web-access caveat): the **Buildium Public API** documentation and its published OpenAPI resource model (`properties`, `units`, `tenants`, `leases`, `other-charges`, `payments`, `work-orders`, `vendors`; resource-prefixed integer-string IDs; PascalCase JSON; `x-pagination-limit`/`offset`/`total` list headers), and standard U.S. landlord–tenant deposit/notice statutes (common 30-day deposit-return rule; 21-day California and 14-day NYC variants; 3-day pay-or-quit; 30/60-day rent-increase notices) encoded as configurable `policy_windows`. Where a body could not be verified verbatim it is reproduced in the API's own documented conventions rather than invented.