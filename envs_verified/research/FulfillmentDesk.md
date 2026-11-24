## 1. Direction

**FulfillmentDesk** — the fulfillment coordinator's closed-deal intake desk for Marlow Equipment's Spokane inside-sales office: it mirrors the handoff package DealDesk issues, independently re-checks the named account, opportunity and terms version against the standings currently on file, accepts (opening a fulfillment case with target delivery and installation dates) or rejects with a coded reason, and keeps cases correctable through reschedule, hold, close and cancel.

Gap filled: every existing SalesOffice-adjacent member stops at approval; nothing downstream consumes an approved close, so the ecosystem currently has no order-intake / install-scheduling surface where a *peer-issued* package can be independently validated and turned into an executable case.

## 2. Overview

The operator is the fulfillment coordinator at Marlow Equipment, a commercial kitchen and laundry equipment dealer, working Monday 20 July 2026 from 09:00 America/Los_Angeles (16:00Z) inside office hours 08:00–17:30 local, Mon–Fri. Two connected workflows:

1. **Package intake and verification** — record the DealDesk handoff package by its peer reference together with the peer standings it must be checked against, then run a named, repeatable verification of account / opportunity / opportunity-version / terms-version standing and USD totals, and either accept or reject with a reason code.
2. **Fulfillment case** — accepting opens exactly one case per accepted package carrying the approved terms version, USD totals, target delivery date and target installation date; the coordinator then reschedules with a reason, holds and releases, closes with actual dates, or cancels.

Source grounding: the intake record corresponds to the **Salesforce Platform order model** — `Order`, `OrderItem`, `OrderSummary` (*Object Reference for the Salesforce Platform*, API v60.0) — and the install scheduling corresponds to **Salesforce Field Service** `WorkOrder` / `WorkType` semantics (*Field Service Developer Guide*). Marlow's internal "handoff package" and the verification/rejection catalogs have **no public API specification**; they are simulator adaptations of the supplied ecosystem contract, and are labelled as such throughout. This run had no network access, so sources are named, not linked, and any field I am not certain of is marked uncertain.

Scope exclusions (deliberate, one operator): no lead intake or deduplication (LeadInbox), no qualification (LeadDesk), no organization/contact/opportunity creation or stage history (AccountBook), no campaign membership or consent (CampaignRoster), no demo booking or attendance (DemoCalendar), no pricing, discount-band approval or close-won recording (DealDesk), and no shipping execution, carrier tracking, inventory, invoicing or payment. FulfillmentDesk does not re-price anything: it compares USD totals it was handed.

## 3. Entities

All records are local mirrors or local records owned by this desk; peer references are opaque strings supplied by the peer and are never re-minted here. Amounts are USD with 2 decimals; dates are America/Los_Angeles calendar dates unless stated as instants (ISO-8601 with offset). ID allocation, storage layout and event numbering are left to Draft.

**OpportunityStanding** (read-only mirror of AccountBook's opportunity standing; version-chained, earlier versions stay readable)
- `opportunity_reference` (peer id), `organization_reference` (peer account id), `contact_reference`
- `stage` — peer stage label; the consequential value is the closed-won stage
- `version_number` — integer, the opportunity version this standing describes (AccountBook's numbered version chain)
- `usd_estimate` — decimal 2dp
- `account_standing` — local mirror attribute `active | credit_hold | inactive`, used only for the account check below
- `as_of` (peer instant the standing was read), `recorded_at` (local instant), `recorded_by`
- Owner/rep is carried as a peer-supplied label; it authorises nothing here.

**TermsStanding** (read-only mirror of DealDesk's terms version and its decision; version-chained)
- `terms_version_reference` (peer id of one numbered terms version)
- `opportunity_reference`, `bound_opportunity_version` (integer — the opportunity version the terms version is bound to)
- `status` — `submitted | approved | refused | withdrawn | superseded` (peer vocabulary; the consequential values are `approved`, `withdrawn`, `superseded`)
- `decided_at` (peer instant), `decided_by` (sales manager label)
- USD amounts, all decimal 2dp: `usd_list_price`, `usd_discount`, `usd_freight`, `usd_installation`, `usd_net_total`
- `payment_terms` — e.g. `Net 30`; `freight_included`, `installation_included` — booleans
- `superseded_by_terms_version` — optional peer reference when status is `superseded`
- `as_of`, `recorded_at`

**HandoffPackage** (mirror of the package DealDesk issues for a closed-won deal)
- `package_reference` — **peer-issued identifier** that names the package; the only required lookup key for intake
- Peer-named contents preserved exactly as supplied by the ecosystem contract: `account_reference`, `opportunity_reference`, `opportunity_version`, `terms_version_reference`, and the USD totals (`usd_list_price`, `usd_discount`, `usd_freight`, `usd_installation`, `usd_net_total`)
- Local intake metadata (recorded by this desk, not re-emitted to the peer): `attended_appointment_reference` (cited for traceability), `closed_won_at` (peer instant or date), `issued_at` (peer instant), `received_at` (local instant), `site_count` (integer, e.g. 2 for a two-site deal), `coordinator`
- `status` — `received | verified | accepted | rejected`
- `verification` — `{checked_at, passed, checks: [{code, passed, detail, evidence_refs}]}`; the most recent run only, prior runs appended to the event trail
- `decision` — `{outcome, reason_code, note, decided_at, case_reference?}`; `reason_code` from the rejection catalog
- `corrections[]` — append-only `{field, from, to, reason, corrected_at, corrected_by}`

**FulfillmentCase** (local record; the Salesforce `Order` + `OrderSummary` + install `WorkOrder` analogue)
- `case_reference` — local, stable, issued on acceptance
- `package_reference`, `account_reference`, `opportunity_reference`, `terms_version_reference`, USD totals (copied from the accepted package, not recomputed)
- `target_delivery_date` (date) — corresponds to `Order.EffectiveDate`; `target_install_date` (date) — corresponds to the install `WorkOrder.StartDate`
- `install_duration_minutes` — optional integer, minutes (Field Service `WorkOrder.Duration` is expressed in minutes with a duration type)
- `site_note` — free text naming the install sites (per-site scheduling is out of scope, see §5)
- `status` — `open | on_hold | closed | cancelled`
- `hold` — `{reason_code, note, held_at}` when on hold; `actual_delivery_date`, `actual_install_date` when closed; `cancel` — `{reason_code, note, cancelled_at}` when cancelled
- `created_at`, `coordinator`
- **CaseEvent** — append-only trail (recorded package, corrected package, verified, accepted, rejected, case opened, rescheduled, held, released, closed, cancelled) with actor and instant.

Documented source mapping (Salesforce): `Order` carries `OrderNumber` (system-generated, unique), required `AccountId` and `EffectiveDate`, `OpportunityId`, `Status` whose standard picklist values are `Draft` and `Activated`, `ActivatedDate`, and read-only `TotalAmount` rolled up from `OrderItem.TotalPrice`; `OrderItem` carries required `Quantity`, `UnitPrice`, read-only `TotalPrice`, and `ServiceDate`; `OrderSummary` is created when an order is activated and carries its own `Status` and `TotalAmount` (*Object Reference*, Order / OrderItem / OrderSummary). In this simulator the package record is the pre-order intake (there is no `Order` until acceptance), the accepted case is the activated order, and the install visit is the work-order part. `OrderItem` line-level `ServiceDate` is the source analogue for per-line delivery dates; this member deliberately holds totals rather than priced lines, and Draft may add lines if it wants that fidelity.

## 4. Tools

Capabilities the coordinator needs; local names/signatures/envelopes are Draft's. Each write appends to the case/package event trail.

**Reference and discovery**
- `get_reference_data` — returns the closed catalogs in §6 (package statuses, rejection/hold/cancel/change reason codes, verification check codes, scheduling policy, currency/units).
- `list_handoff_packages` — filter by status (`received | verified | accepted | rejected`), by `opportunity_reference`, or by received-date window; returns package references and status only.
- `get_handoff_package` — full package record: peer-named contents, status, latest verification with per-check detail, decision, corrections, and (once accepted) the case reference.
- `list_fulfillment_cases` — filter by status and by opportunity/account reference; returns case references, status and target dates.
- `get_fulfillment_case` — full case record plus its event trail and a derived `terms_standing` read (`current | not_current`) computed against the latest recorded TermsStanding.
- `get_deal_standing` — reads the current OpportunityStanding and current TermsStanding for one opportunity reference, with their `as_of` instants, so the coordinator can see what will be checked before verifying.

**Mirrors of peer facts (the only way peer facts enter this desk)**
- `record_opportunity_standing` — appends a new standing version: opportunity reference, organization reference, contact reference, stage, version number, USD estimate, account standing, peer `as_of`. A later record for the same opportunity becomes the current standing; earlier ones stay readable. Refuses a version number that is lower than one already recorded for that opportunity.
- `record_terms_standing` — appends a terms-version standing: terms version reference, opportunity reference, bound opportunity version, status, decision instant/actor, the five USD amounts, payment terms, inclusion flags, optional superseding reference, peer `as_of`. Later records for the same terms version replace it as current (this is how a `withdrawn`/`superseded` status arrives).
- `record_handoff_package` — records a package by `package_reference` with the peer-named fields plus local intake metadata. Idempotent on `package_reference`: identical re-record returns the existing record; differing values are refused with `package_reference_conflict` (use the correction path or ask the peer for a new package). Creates the package in `received`.

**Core lifecycle**
- `verify_handoff_package` — runs the §5 check set against the *current* standings and stores the outcome with the standing versions used; makes no decision. Allowed from `received` or `verified`; refused from `accepted`/`rejected` (`package_already_decided`).
- `accept_handoff_package` — inputs: package reference, `target_delivery_date`, `target_install_date`, optional `install_duration_minutes`, optional `site_note`. Re-runs verification; on pass, marks the package `accepted`, records the decision and opens one `open` fulfillment case, returning the case reference. Idempotent per package (a repeat returns the same case reference). Refusals: `verification_failed` (with the failing check codes), `invalid_target_delivery_date`, `invalid_target_install_date`, `package_already_rejected`, `duplicate_case_exists`.
- `reject_handoff_package` — inputs: package reference, `reason_code` from the catalog, optional note. Sets `rejected`, opens no case, leaves any prior verification visible. Refusals: `package_already_accepted` (the case must be cancelled instead), `unknown_reason_code`. Repeat rejection of the same package is idempotent.
- `correct_handoff_package` — corrects a transcription error (wrong package/account/opportunity/terms reference, wrong amount, wrong cited appointment, wrong closed-won instant) while status is `received` or `verified`; requires a reason and appends a correction. Refused once a decision exists (`package_already_decided`).
- `correct_fulfillment_case` — changes `target_delivery_date`, `target_install_date`, `install_duration_minutes` or `site_note` with a `change_reason_code`; allowed while `open` or `on_hold`; re-applies the §5 date rules; earlier targets remain in the event trail. Refused on `closed`/`cancelled`.
- `hold_fulfillment_case` — `open` → `on_hold` with a hold reason code and note (e.g. awaiting stock, site not ready).
- `release_fulfillment_case` — `on_hold` → `open` with a note.
- `close_fulfillment_case` — records `actual_delivery_date` and `actual_install_date` and closes; refused while on hold, if actual install precedes actual delivery, if either actual date is in the future relative to the close instant, or if the case's terms standing is `not_current`.
- `cancel_fulfillment_case` — `open`/`on_hold` → `cancelled` with a cancel reason code and note; terminal.

Deliberately omitted: package deletion, case reopening, per-line order items, invoice/payment, and any tool that would let this desk edit a peer-owned fact (stage, terms status, consent, attendance).

## 5. State & Rules

**Intake identity and idempotency.** A package is identified solely by its peer `package_reference`. Re-recording the same reference with identical values is a no-op returning the existing record; conflicting values are refused (`package_reference_conflict`) because peer evidence must not be silently overwritten — the coordinator either corrects a genuine transcription error before any decision, or asks DealDesk to issue a new package. (Simulator choice, consistent with the ecosystem's mirror-then-verify pattern.)

**Verification check set** (simulator adaptation; codes are the closed catalog in §6). Each check is evaluated against the *current* OpportunityStanding and TermsStanding on file and reports the standing records it used:
1. `account_standing` — package `account_reference` equals the current opportunity standing's `organization_reference`, and that account standing is `active`.
2. `opportunity_current` — package `opportunity_version` equals the current opportunity `version_number`.
3. `opportunity_closed_won` — current opportunity `stage` is the closed-won stage.
4. `terms_current` — package `terms_version_reference` is the opportunity's current terms version, its `status` is not `superseded`, and its `bound_opportunity_version` equals the package `opportunity_version`.
5. `terms_approved` — that terms version's `status` is `approved` (a `refused`, `withdrawn` or `submitted` version fails).
6. `totals_match` — the package's five USD amounts equal the approved terms version's amounts field-for-field (no re-pricing, no tolerance; 2dp exact).
7. `evidence_cited` — the package cites a non-empty `attended_appointment_reference` and a `closed_won_at` that is not in the future.

Verification is a point-in-time read. **Acceptance re-runs the whole check set** and refuses if any check now fails, so a package verified against standings that have since changed cannot be accepted on the stale result (`verification_failed` naming the failing codes). Demo attendance itself is DealDesk's precondition to closing, not re-adjudicated here; this desk only requires that the evidence is cited (check 7).

**Acceptance.** Passes only with a passing verification, valid target dates, a package not already rejected, and no existing case for the same opportunity + terms version (a second package naming the same pair is refused `duplicate_case_exists`; a package naming a *newer* approved terms version is a legitimate new intake after the earlier case was cancelled). Acceptance is terminal for the package — mirroring Salesforce, where an activated `Order` is effectively read-only and quantity reductions require a reduction order rather than an edit (*Object Reference*, Order). Every later change happens on the fulfillment case.

**Rejection.** Requires a reason code from the closed catalog; no case is opened; the package stays readable with its verification detail and decision. A rejected package reference is never revived — recovery is a fresh package from DealDesk naming the now-standing terms version, recorded and verified as a new intake. This is the alternate path the ecosystem requires: refused/superseded terms ⇒ no case for that account.

**Date and time rules** (local policy, values in §6; America/Los_Angeles calendar dates):
- `target_delivery_date` must be a weekday, on or after the acceptance date plus the minimum delivery lead (3 business days ⇒ earliest 2026-07-23 for a 2026-07-20 acceptance), and not earlier than the package's `closed_won_at` date.
- `target_install_date` must be a weekday and at least the minimum install lag after `target_delivery_date` (1 day ⇒ at least the next weekday). Equipment is installed after it is delivered.
- Actual dates on close follow the same weekday and ordering rules but need not equal the targets; variance is expected and is exactly why rescheduling exists.
- No clock skew, no early processing: nothing dated after 2026-07-20T16:00:00Z is treated as having happened. The Q3 2026 selling period ending 2026-09-30 bounds the selling side, not installation dates; a target install after 2026-09-30 is allowed.

**Case lifecycle.** `open` → (`on_hold` ↔ `open`) → `closed` | `cancelled`; `closed` and `cancelled` are terminal. Hold requires a hold reason; release requires a note; cancel requires a cancel reason; close requires both actual dates. Reschedule is allowed only while `open` or `on_hold`, requires a change reason, and never erases the previous targets.

**Standing can lapse after acceptance** (simulator adaptation, driven by the peer contract that DealDesk can withdraw an approval or supersede a terms version). When a later TermsStanding record for the case's `terms_version_reference` shows `withdrawn` or `superseded`, `get_fulfillment_case` reports `terms_standing: not_current` and `close_fulfillment_case` is refused; the coordinator's supported paths are hold (pending a fresh package) or cancel with `terms_withdrawn`. A later *package* cannot silently replace the accepted one.

**Correction coverage for mistaken inputs.**
- *Wrong reference or amount keyed at intake*: `correct_handoff_package` before any decision; after a decision, cancel the case with `mis_keyed_package` and re-intake a fresh peer package.
- *Wrong account/opportunity on an accepted package*: not correctable in place (the case names the account and opportunity the fulfillment team will ship against) — cancel and re-intake.
- *Wrong target dates*: `correct_fulfillment_case` with a reason; history readable.
- *Unsent/pending state*: there are no drafts here; a package in `received` or `verified` is the explicit not-yet-decided state, and it must never be treated as an accepted deal.

Caller assertions cannot contradict recorded predecessor facts: a coordinator cannot accept a package whose recorded standings fail the checks, cannot record a stage of closed-won alongside a terms version it marks `refused`, and cannot close a case whose terms version has lapsed.

## 6. Reference Data

Closed catalogs (simulator-owned; Draft should implement each as a full closed set, not the samples shown). No product, price-list or eligibility catalog is needed: the desk compares USD totals it was handed and never re-prices, so no static item master is required.

**Package status** — `received`, `verified`, `accepted`, `rejected`. Needed by intake, listing and every lifecycle refusal.

**Rejection reason codes** (`reason_code` on reject; 10 entries, samples): `terms_version_superseded`, `terms_approval_withdrawn`, `opportunity_version_stale`, `deal_not_closed_won`, `amount_mismatch`, `account_mismatch`, `duplicate_case_exists`, `evidence_missing`, `package_incomplete`, `other` (note required).

**Verification check codes** — the seven codes in §5, each with a human label and the field pair it compares; returned by `verify_handoff_package` and by the refusal detail of `accept_handoff_package`.

**Case status** — `open`, `on_hold`, `closed`, `cancelled`.

**Hold reason codes** — `awaiting_stock`, `site_not_ready`, `customer_request`, `credit_review`, `permit_pending`.

**Cancel reason codes** — `customer_cancelled`, `terms_withdrawn`, `duplicate_case`, `mis_keyed_package`, `unable_to_schedule`, `other`.

**Case change (reschedule) reason codes** — `customer_request`, `stock_delay`, `site_not_ready`, `permit_delay`, `other`.

**Scheduling policy** — timezone `America/Los_Angeles`; office hours 08:00–17:30 Mon–Fri; delivery and install weekdays Mon–Fri; `min_delivery_lead_business_days = 3`; `min_install_lag_days = 1`; currency `USD`, 2 decimals; amounts and durations (`install_duration_minutes`, integer minutes) as stated.

**Prerequisite data for a reachable workflow** — the peer values the coordinator must record first: one opportunity standing at a closed-won stage with version number and USD estimate, one approved terms standing bound to that version with the five USD amounts and `Net 30`, and one handoff package naming them with a cited attended appointment and a closed-won instant on or before 2026-07-20. These are peer-owned facts that arrive by the coordinator's recording step, not fixtures this desk invents.

## 7. Response Examples

**Limitation.** The Marlow handoff package, its verification result and the fulfillment-case record have no public API specification; their JSON envelopes, list pagination and error bodies are Draft's design and are intentionally not specified here. The peer-named package contents (account reference, opportunity reference, opportunity version, approved terms version, USD totals) are fixed by the supplied ecosystem contract and must be preserved as given.

Documented source shapes I can cite with confidence, field names only (values illustrative; this is not a vendor response envelope and no endpoint is asserted for Marlow):

| Source object | Documented fields relevant here |
|---|---|
| Salesforce `Order` | `Id`, `OrderNumber` (system-generated unique), `AccountId` (required), `EffectiveDate` (required date), `OpportunityId`, `Status` (standard picklist `Draft`, `Activated`; default `Draft`), `ActivatedDate`, `TotalAmount` (read-only rollup of `OrderItem.TotalPrice`), `OriginalOrderId` / `ReductionOrderId` |
| Salesforce `OrderItem` | `OrderId`, `PricebookEntryId` (required), `Quantity` (required), `UnitPrice`, `TotalPrice` (read-only), `ServiceDate` (date), `Description` |
| Salesforce `OrderSummary` | created on order activation; `OrderId`, `OriginalOrderId`, `Status`, `TotalAmount` |
| Salesforce Field Service `WorkOrder` | `WorkOrderNumber`, `AccountId`, `Subject`, `Status` (`New`, `In Progress`, `Completed`, `Cannot Complete`, `Closed`, `Canceled` — status list moderately confident), `StartDate` / `EndDate` (date-time), `Duration` (numeric, minutes) with duration type, `WorkTypeId`, `ServiceTerritoryId` |
| Salesforce REST query response | `totalSize`, `done`, `records`, `nextRecordsUrl` (pagination shape only; local list paging is Draft's choice) |
| Salesforce REST error response | array of objects with `message`, `errorCode`, `fields` (used only as the source error *shape*; local error codes are the closed catalogs above) |

Uncertain / unresolved for Draft: the exact Field Service `WorkOrder.Status` picklist and whether a standard `Order` may be activated without a `ContractId` are version- and org-configuration-dependent; neither is load-bearing here because acceptance and case status use the local catalogs in §6, and the Salesforce mapping is only the modelling basis for "accepted order + install work order". Salesforce has no standard order-rejection status, which is why rejection is recorded on the intake package before any order exists.

**Sources named inline:** *Object Reference for the Salesforce Platform* (Order, OrderItem, OrderSummary, API v60.0); *Field Service Developer Guide* (WorkOrder, WorkType); *REST API Developer Guide* (query and error response bodies). Ecosystem handoff contract as supplied by the SalesOffice brief.