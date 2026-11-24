1. **Direction**
DealDesk — the sales manager and representative's terms-and-close desk for Marlow Equipment's Spokane inside-sales office. It fills the gap between a staged opportunity and fulfillment: it binds USD deal terms to one exact opportunity version, records a manager discount decision inside a band, records close-won against an *approved* terms version and an *attended* demo, and issues the handoff package a fulfillment desk verifies.

2. **Overview**
One signed-in operator (rep or sales manager, same desk, different permitted actions) works a single commercial case: the rep submits numbered terms versions for an opportunity it has mirrored from AccountBook, citing the DemoCalendar appointment that justified them; the sales manager approves, approves at a revised figure, or refuses within a discount band; the rep records close-won against the standing approved version and DealDesk issues a handoff package carrying the account, opportunity, opportunity version, terms version and USD totals. Terms versions, decisions, closes and packages are never edited — they are superseded, withdrawn and re-issued, so a close that no longer stands leaves a readable trail and no package for fulfillment.

Source basis and limitation: the vocabulary used here (quote with line items, status Draft/Needs Review/In Review/Approved/Rejected, a submitted approval request with an approver decision, and an order created from an approved quote) follows the publicly documented **Salesforce Revenue Cloud (CPQ) `SBQQ__Quote__c` / Quote Line Editor object model** and the **Salesforce REST API Developer Guide — Approvals (`/services/data/vXX.X/process/approvals/`, `ProcessResult`, `ProcessInstance`)** and **Sales Cloud `Order`/`OrderItem` object reference**, as published in the Spring '24 / API v60.0 era. This run had no web access, so those shapes are recalled from the public documentation and are *not re-verified*; no vendor endpoint is reproduced, and the desk is a simulator-local record set. The "handoff package", the discount band table and the fulfillment intake are **simulator-local adaptations** — Salesforce has no single handoff-package object (its nearest analogue is an activated Order created from an approved quote). Scope exclusions: DealDesk does not own opportunity stages or estimates (AccountBook), demo booking or attendance capture (DemoCalendar), consent (CampaignRoster), contract signature, invoicing, payment, or the fulfillment case itself (FulfillmentDesk). Lost deals and disqualifications stop upstream; this desk records closed-won only.

3. **Entities**

- **OpportunityStanding** (local mirror of AccountBook's standing read; the basis every terms version is validated against). Fields: `opportunity_standing_reference`, `opportunity_reference`, `opportunity_version_number` (integer, monotonic), `organization_reference`, `contact_reference`, `owner_user_reference`, `stage_code` (opaque AccountBook value), `deal_state` (`open|closed|stale`, as reported by AccountBook), `estimated_value_usd`, `expected_close_date`, `source_read_at` (instant the read was taken upstream), `recorded_at`, `superseded_by_version_number`. The highest recorded `opportunity_version_number` for an opportunity is the *current* version; every lower one is superseded.
- **AppointmentEvidence** (local mirror of DemoCalendar's appointment standing read). Fields: `appointment_evidence_reference`, `appointment_reference`, `opportunity_reference`, `contact_reference`, `appointment_type_code`, `start_time` (UTC instant), `attendance_code` (`attended|no_show|not_held`), `appointment_status` (`scheduled|rescheduled|cancelled|completed`), `source_read_at`, `recorded_at`, `supersedes_read_reference`. Only the latest read per appointment is standing; `attended` is the only citable value, and the read must not predate the appointment's `start_time`.
- **TermsVersion** (the numbered requested-terms record for one opportunity; the thing the manager decides and the close cites). Fields: `terms_version_reference` (stable desk reference), `opportunity_reference`, `opportunity_version_cited`, `version_number` (1..n per opportunity), `status` (`SUBMITTED|APPROVED|REFUSED|WITHDRAWN|SUPERSEDED`), `binding_state` (`current|lapsed_opportunity_version|lapsed_appointment_evidence|withdrawn`), `equipment_category_code`, `discount_band_code` (resolved at submission), `lines[]` (see TermsLine), `equipment_list_total_usd`, `requested_discount_percent` (decimal, 2dp), `requested_discount_usd`, `net_equipment_usd`, `freight_basis` (`INCLUDED|SEPARATE_CHARGE`), `freight_usd`, `installation_basis`, `installation_usd`, `total_contract_value_usd`, `payment_terms_code` (Net 30), `appointment_reference` (the attended demo cited), `requested_install_date` (optional future date), `submitted_by_user_reference`, `submitted_at`, `supersedes_terms_version_reference`, `superseded_by_terms_version_reference`, `currency` (`USD`), `note`.
- **TermsLine** (ordered equipment lines; discount is applied uniformly at the version level, mirroring a quote-level discount distributing to lines). Fields: `line_number`, `item_code`, `description`, `quantity` (integer ≥ 1), `list_unit_price_usd`, `line_extension_usd` (= quantity × list unit price), `net_line_usd`.
- **ApprovalDecision** (immutable; one per decided version). Fields: `decision_reference`, `terms_version_reference`, `decision_code` (`APPROVED_AS_REQUESTED|APPROVED_AT_REVISED_FIGURE|REFUSED|WITHDRAWN`), `approved_discount_percent`, `approved_discount_usd`, `approved_total_contract_value_usd`, `discount_band_code`, `band_check` (`within_band|exceeds_percent_ceiling|exceeds_usd_ceiling`), `refusal_reason_code`, `decision_note`, `decided_by_user_reference`, `decided_at`, `withdrawal_reason_code`, `withdrawn_at`.
- **CloseRecord** (closed-won standing for one opportunity). Fields: `close_reference`, `opportunity_reference`, `opportunity_version_cited`, `terms_version_reference`, `appointment_reference`, `close_outcome` (`CLOSED_WON`), `total_contract_value_usd`, `closed_at`, `recorded_by_user_reference`, `status` (`STANDING|WITHDRAWN`), `withdrawal_reason_code`, `withdrawn_at`.
- **HandoffPackage** (the artifact FulfillmentDesk receives by reference and verifies independently). Fields: `package_reference`, `close_reference`, `organization_reference`, `opportunity_reference`, `opportunity_version_number`, `terms_version_reference`, `approval_decision_reference`, `currency` (`USD`), `equipment_list_total_usd`, `discount_usd`, `net_equipment_usd`, `freight_usd`, `installation_usd`, `total_contract_value_usd`, `payment_terms_code`, `requested_install_date`, `approved_at`, `issued_at`, `status` (`ISSUED|WITHDRAWN`; acceptance/rejection is FulfillmentDesk's), `withdrawal_reason_code`.
- **DeskEvent** (append-only audit): `event_reference`, `entity_kind`, `entity_reference`, `event_type`, `occurred_at`, `occurred_at_local`, `reason_code`, `note`, `changed_fields`.

4. **Tools**
Operation-specific inputs, effects and refusals only; shared field definitions are in §3 and shared rules in §5.

- **get_reference_data** — returns desk identity, desk clock and America/Los_Angeles projection, office hours 08:00–17:30 Mon–Fri, USD currency, the discount band table, status/decision/refusal/withdrawal catalogs, payment-terms catalog and freight/installation bases. Prerequisite for every write.
- **record_opportunity_standing** — mirrors AccountBook's `get_opportunity_standing` read (opportunity reference, cited version number, organization, contact, owner, stage, deal state, estimate, expected close, `source_read_at`). Effects: the highest version becomes current; older versions become superseded; any `SUBMITTED` or `APPROVED` terms version citing an older version is set `binding_state = lapsed_opportunity_version`, and any standing close + issued package for that opportunity is withdrawn with `OPPORTUNITY_VERSION_SUPERSEDED`. Refuses a version number not greater than the recorded current one, and a `source_read_at` in the future.
- **get_opportunity_standing** — answers "is version *n* still current and is the deal open", plus which terms versions lapsed because of it.
- **record_appointment_evidence** — mirrors DemoCalendar's `get_appointment_standing` (appointment reference, opportunity, contact, type, start time, attendance code, status, `source_read_at`). Effects: supersedes the earlier read; an `attended`→`no_show`/`not_held` correction sets terms versions citing it to `lapsed_appointment_evidence` and withdraws any standing close/package with `DEMO_EVIDENCE_LAPSED`. Refuses a read whose `source_read_at` precedes the appointment `start_time`, and a cancelled appointment reported as `attended` without a recorded correction.
- **get_appointment_evidence** — reads the current and superseded reads for one appointment.
- **submit_terms** — creates `version_number` 1 (or the next after a withdrawal) in `SUBMITTED` status: opportunity reference + `opportunity_version_cited`, lines, `requested_discount_percent`, freight/installation basis and USD, `payment_terms_code = NET30`, cited `appointment_reference`, optional `requested_install_date`, note. Resolves `discount_band_code` from the equipment category and computes all USD totals. Refusals: no current standing for the cited opportunity version; deal state not `open`; no standing `attended` evidence for that appointment and opportunity, or evidence read taken before the appointment start; another `SUBMITTED` or `APPROVED` current version already exists for the opportunity (returns that reference instead of creating a duplicate); quantity < 1, non-positive list price, discount outside 0–100%, non-USD currency, payment terms other than Net 30.
- **revise_terms** — supersedes a `SUBMITTED`, `REFUSED` or `WITHDRAWN` version with the next numbered version carrying corrected lines, discount, freight/installation, appointment citation or opportunity binding; requires the new version to satisfy all `submit_terms` preconditions. Effects: prior version `SUPERSEDED` with `superseded_by_terms_version_reference` set; the correction path for a mis-keyed opportunity reference, wrong appointment or wrong quantities. An `APPROVED` version cannot be revised directly — the approval must be withdrawn first.
- **withdraw_terms** — retires a version built in error (`SUBMITTED`/`REFUSED`) with a reason code, so it can never be approved or closed against, while the chain stays readable.
- **decide_terms** — the manager's decision on one `SUBMITTED` version: `approve` (with optional `approved_discount_percent` ≤ requested) or `refuse` with a refusal reason code and note. Refusals: version not `SUBMITTED`; version lapsed (opportunity version or demo evidence no longer standing); decider is the submitting user (self-approval); an approve whose figure exceeds either band ceiling (`discount_band_code` percent ceiling or USD ceiling) — the desk refuses the *approval attempt* with `EXCEEDS_APPROVAL_BAND` and the manager must approve a lower figure or refuse. Effects: records an `ApprovalDecision`; `approve` at the requested figure sets the version `APPROVED`; `approve` at a lower figure sets the requested version `SUPERSEDED` and creates the next numbered `APPROVED` version carrying the approved figures (this is the version a close must cite); `refuse` sets the version `REFUSED` and leaves the opportunity open.
- **withdraw_approval** — the manager retires an approval recorded in error or after renegotiation: the decision becomes `WITHDRAWN`, the version becomes `APPROVAL_WITHDRAWN` (revisable via `revise_terms`, not closeable), and any standing close + issued package resting on it is withdrawn with `APPROVAL_WITHDRAWN`.
- **record_close_won** — records closed-won naming the approved terms version and the current opportunity version, citing the attended appointment; atomically issues the handoff package and returns both references. Refusals (no close, no package): terms version not `APPROVED` or lapsed; cited opportunity version no longer current; appointment evidence not standing `attended`; a standing close already exists for the opportunity; the approved total ≠ the package totals (internal consistency check).
- **withdraw_close** — correction path for a close recorded against the wrong opportunity, wrong terms version or duplicated close: sets `CloseRecord.status = WITHDRAWN` and `HandoffPackage.status = WITHDRAWN` with a reason code, leaving both readable; the rep then records a fresh close once a current approved version exists (and, in AccountBook, reopens the opportunity through its own withdraw path).
- **get_terms_version**, **list_terms_versions** — read one version with its full chain, band resolution, totals and decision, or discover versions by opportunity, status, binding state, decision code or submission window.
- **get_close**, **list_closes** — read a close with its package, or discover closes by opportunity, status, closed-date window and selling period.
- **get_handoff_package** — the downstream read FulfillmentDesk performs by package reference: identifiers, USD totals, approval basis and package status.
- **list_terms_events** — the append-only trail across standings, terms versions, decisions, closes and packages, filterable by entity, event type and time window, so lapses, withdrawals and re-issues are inspectable.

5. **State & Rules**

Opening state (fixed): at 2026-07-20T16:00:00+00:00 (09:00 America/Los_Angeles) DealDesk holds **no** opportunity standings, appointment evidence, terms versions, decisions, closes or packages — only the static reference catalogs. Any standing record later in the workflow is created through the tools above; the shared workflow's demo, opportunity and terms do not pre-exist.

- **Evidence-before-reliance.** A terms version may only cite an appointment whose standing evidence read is `attended` for the same opportunity and contact, with `source_read_at` at or after the appointment start and before `submitted_at`. A scheduled, cancelled, no-show or not-held appointment is never citable as the demo that justified a deal (the brief's DemoCalendar→DealDesk handoff rule). *Sourced behaviour analogue: Salesforce CPQ/approval records reference the object that justified them; the attended-demo precondition is a simulator rule.*
- **Version currency.** DealDesk trusts only its mirrored opportunity standing. Citing an opportunity version lower than the highest recorded one, or a deal state other than `open`, blocks submission and decision; when a newer standing is recorded, versions citing the older one lapse and the standing close/package is withdrawn (`OPPORTUNITY_VERSION_SUPERSEDED`) — matching AccountBook's rule that a superseded opportunity version cannot carry terms or a close.
- **Discount band arithmetic (simulator policy, USD).** `equipment_list_total_usd = Σ (quantity × list_unit_price_usd)`; `discount_usd = round(equipment_list_total_usd × requested_discount_percent / 100, 2)`; `net_equipment_usd = equipment_list_total_usd − discount_usd`; freight and installation are added at their stated USD amount (0 when `INCLUDED`); `total_contract_value_usd = net_equipment_usd + freight_usd + installation_usd`. The discount never applies to freight or installation. Band approval requires **both** `effective_discount_percent ≤ max_discount_percent` **and** `discount_usd ≤ max_discount_usd` for the resolved band; exceeding either blocks approval but does not block submission.
- **Segregation of duty.** The operator who submitted a version cannot decide it; a self-approval attempt is refused. (Grounded in the common approval-process configuration documented for Salesforce Approvals, where submitter approval is off by default; simulator policy here.)
- **Approval ≠ requested figure.** An approval at a lower figure always produces a *new* numbered approved version; the requested version becomes `SUPERSEDED`. Close-won must cite the approved (possibly revised) version — citing the refused or superseded version is refused, no package is issued, and the opportunity stays open in AccountBook.
- **One live version, one standing close.** At most one `SUBMITTED`/`APPROVED` current version per opportunity, and at most one `STANDING` close per opportunity; duplicates are refused naming the existing record. Re-closing requires withdrawing the prior close.
- **Lapse and recovery paths.** (a) opportunity version superseded → terms lapse, close+package withdrawn; (b) attendance corrected to no-show/cancelled/not-held → terms lapse, close+package withdrawn; (c) approval withdrawn → close+package withdrawn; (d) close recorded against the wrong reference → `withdraw_close`. Each path leaves the earlier records readable, and recovery is always "record a current standing, revise or resubmit terms, re-decide, re-close".
- **Immutability and time.** Submitted and decided records are never edited; corrections are supersessions or withdrawals. All timestamps come from the desk clock at the shared instant (UTC stored, America/Los_Angeles projected for display); back-dated submissions or decisions are not accepted, and clock skew between peers is not modelled. A mistaken *identity* input (wrong opportunity, contact or appointment reference) is corrected by `revise_terms` before a decision, or by `withdraw_approval` then `revise_terms` after one — never by editing a decided version.
- **Handoff standing.** A package is `ISSUED` only while its close stands; any withdrawal makes it `WITHDRAWN`, so FulfillmentDesk's independent verification fails with a reason and no case opens. Acceptance/rejection is recorded by FulfillmentDesk, not here; DealDesk may keep a read-only mirror of the receipt (Draft's choice). DealDesk never creates a fulfillment case or a target install date — it only carries `requested_install_date` if the rep supplied one.
- **Selling period.** `closed_at` falling on or before 2026-09-30 is a Q3 2026 reporting attribute derived from the close, not a gate on recording a close.

6. **Reference Data**
Static, seeded catalogs (Draft may rename codes but should keep the sets closed):

| `equipment_category_code` | use |
|---|---|
| `KITCHEN` | commercial kitchen lines; selects the kitchen band |
| `LAUNDRY` | laundry lines; selects the laundry band |
| `MIXED` | one deal spanning both lines; selects the mixed band |

| `discount_band_code` | category | `max_discount_percent` | `max_discount_usd` | approver role |
|---|---|---|---|---|
| `BAND-KITCHEN-SM` | KITCHEN | 15.0 | 25000.00 | sales manager |
| `BAND-LAUNDRY-SM` | LAUNDRY | 12.0 | 18000.00 | sales manager |
| `BAND-MIXED-SM` | MIXED | 12.0 | 20000.00 | sales manager |

These ceilings are **simulator-local office policy**, not a vendor or regulatory figure; they must be seeded so the example below is reachable.

| `payment_terms_code` | use |
|---|---|
| `NET30` | the only supported terms (30 days from invoice) |

| `decision_code` | meaning |
|---|---|
| `APPROVED_AS_REQUESTED` / `APPROVED_AT_REVISED_FIGURE` / `REFUSED` / `WITHDRAWN` | manager outcome |

| `refusal_reason_code` | use |
|---|---|
| `MARGIN_TOO_LOW` | approved price would fall below the manager's acceptable margin |
| `DISCOUNT_OUT_OF_BAND` | requested figure exceeds what this office may approve |
| `TERMS_NOT_ACCEPTABLE` | freight, installation or payment terms unsuitable |
| `COMPETITIVE_REVIEW_REQUIRED` | pricing needs a comparison before approval |
| `EVIDENCE_INSUFFICIENT` | the attended demo did not establish the requirement |
| `OTHER_WITH_NOTE` | free-text reason required |

Also required: `terms_version_status` (`SUBMITTED|APPROVED|REFUSED|WITHDRAWN|SUPERSEDED|APPROVAL_WITHDRAWN`), `binding_state` (`current|lapsed_opportunity_version|lapsed_appointment_evidence|withdrawn`), `close_outcome` (`CLOSED_WON`), `close_status` (`STANDING|WITHDRAWN`), `package_status` (`ISSUED|WITHDRAWN`), `freight_basis`/`installation_basis` (`INCLUDED|SEPARATE_CHARGE`), withdrawal reason codes (`OPPORTUNITY_VERSION_SUPERSEDED`, `DEMO_EVIDENCE_LAPSED`, `APPROVAL_WITHDRAWN`, `TERMS_CORRECTED`, `WRONG_REFERENCE`, `DUPLICATE_CLOSE`).

Reachable example (feasible, fresh values — not opening records): a laundry deal of 6 units at USD 24,500.00 list = USD 147,000.00 with an 18% multi-unit discount request (USD 26,460.00) resolves to `BAND-LAUNDRY-SM`; 18% exceeds both the 12% and USD 18,000 ceilings, so the manager cannot approve it as requested and instead approves 12% (USD 17,640.00), producing an approved revised version at USD 129,360.00 with freight and installation included and Net 30; the close cites that revised version, and the package carries USD 129,360.00.

7. **Response Examples**
Verified-source shapes below are quoted from public documentation as recalled (Salesforce REST API Developer Guide — Approvals; Revenue Cloud CPQ Quote/QuoteLine fields); **they were not re-verified in this no-web run** and are indicative of field names/types, not of a version this desk reproduces.

Approval submit/approve result (`ProcessResult`; `action` is `Submit`/`Approve`/`Reject`/`Recall`, `contextId` is the quote id on submit and the work-item id on a decision):

```json
[{ "actorId": "005...", "errors": [], "instanceId": "04g...", "instanceStatus": "Pending",
   "newWorkitemIds": ["04i..."], "success": true }]
```

CPQ quote (fields DealDesk's TermsVersion echoes in adapted form — `SBQQ__Status__c` picklist Draft/Needs Review/In Review/Approved/Rejected, `SBQQ__NetAmount__c`, `SBQQ__GrandTotal__c`, `SBQQ__Discount__c`, `SBQQ__PaymentTerms__c`, `SBQQ__ExpirationDate__c`):

```json
{ "Id": "a0X...", "SBQQ__QuoteNumber__c": "Q-00042", "SBQQ__Opportunity2__c": "006...",
  "SBQQ__Status__c": "Approved", "SBQQ__NetAmount__c": 129360.00,
  "SBQQ__GrandTotal__c": 129360.00, "SBQQ__Discount__c": 12.0, "CurrencyIsoCode": "USD" }
```

Order created from an approved quote (`Order.OrderNumber`, `Status` `Draft`/`Activated`, `TotalAmount`, CPQ's `SBQQ__Quote__c` lookup) — the nearest vendor analogue to this desk's handoff package:

```json
{ "Id": "801...", "OrderNumber": "00000123", "AccountId": "001...", "SBQQ__Quote__c": "a0X...",
  "Status": "Draft", "OrderedDate": "2026-07-24", "TotalAmount": 129360.00, "CurrencyIsoCode": "USD" }
```

Local response shapes are **unverified**: DealDesk's own terms-version, decision, close, package and event JSON, its list envelopes and its error/refusal payloads (including the `EXCEEDS_APPROVAL_BAND` refusal and the lapse/withdrawal reasons) are simulator-local and left to Draft, which must keep the identifiers and USD totals in §3 and the arithmetic in §5 intact so FulfillmentDesk can verify a package independently.