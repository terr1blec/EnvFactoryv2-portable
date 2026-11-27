1. **Direction** — `CardLedger` is Harlow Foods' benefits-card transaction register: the card program administrator's record of posted benefits-card charges and credits per employee card, with corrections and voids, and the dated per-employee read that ClaimDesk pins and ReviewDesk reconciles against the billed USD amount.

2. **Overview** — One signed-in operator, the benefits card program administrator, works two connected workflows in its own state: (a) **settlement intake and repair** — record a posted card transaction from the processor's settlement file (merchant, transaction date, posted date, USD amount, purchase or refund), correct a mis-keyed amount/merchant/date/employee card by a new numbered version, void a duplicate or misposted line, and reinstate a mistaken void; and (b) **the reconciliation read** — mint a dated, immutable read for one employee number, provider name and service date, returning the posted transactions, the posted count and the posted total, which the claim coordinator pins onto a claim and the reviewer offsets against the billed amount. The opening case is employee 2481's single USD 148.00 posted charge at Riverbend Urgent Care on 2026-06-29.

   **Source basis and limitation.** No vendor API is named in the brief, and this run has no web access, so no exact vendor endpoint is claimed. The business rules are grounded in the US health-FSA/benefits debit-card substantiation regime — IRS Notice 2011-5 (debit-card substantiation), Rev. Rul. 2003-43 (IIAS merchant substantiation), and IRS Publication 969 (health FSA; an expense already paid by card or reimbursed cannot be reimbursed twice) — and the record shape is adapted from publicly documented card-transaction reporting APIs: the **Stripe Issuing API** transaction object (`GET /v1/issuing/transactions`, `amount` in integer minor units, `merchant_data`, `created`, `type`, `currency`) and the **Marqeta Core API v3** transactions resource (`type`, `state`, `amount`, `currency_code`, `merchant`, `created_time`). Field-level details below that are marked *unverified* should be treated as indicative, not as a quoted vendor contract; the simulator's own record, read and error envelopes are local design left to Draft.

   **Scope and exclusions (stated once).** In scope: employee cards, posted transactions, transaction versions, voids/reinstatements, reads, audit events. Out of scope and left to peers: eligibility and elections (CoverageBook), claim state and documents-due dates (ClaimDesk), receipt acceptance (ReceiptVault), eligible amount, determinations and deadlines (ReviewDesk), prior reimbursements, payment runs and payment references (PayoutBook), and the employee-facing projection (EmployeePortal). Also out of scope: card issuing, freeze/block controls, disputes and chargebacks, merchant master data and interchange.

3. **Entities**

   **EmployeeCard** — the benefits-card account for one employee, owned here.
   - `card_reference` (minted by this desk, the id used on every transaction and read), `employee_number` (shared cross-desk key, e.g. `"2481"`; a string, never re-derived from a name), `cardholder_display_name` (display label only, **not** authoritative — CoverageBook owns identity), `plan_code` (the plan the card draws on; `FSA-HLTH` for the opening card, drawn from the shared plan codes MED-CHOICE / FSA-HLTH / FSA-DEP), `card_program_code` (see Reference Data), `pan_last_four` (local fixture value; never a full PAN), `card_status` ∈ {ACTIVE, SUSPENDED, CLOSED} (local catalog; only used to refuse intake of new charges), `issued_date`, `closed_date` (nullable), timestamps.
   - Relationship: one employee may hold one card per plan code; a duplicate active card for the same employee and plan code is refused.

   **CardTransaction** — one posted card line, the record the reviewer sees. Effective values are those of the latest non-superseded version.
   - `transaction_reference` (minted, stable across versions), `card_reference`, `employee_number` (denormalised so a misposted line can be moved by correction), `processor_transaction_id` (the processor/settlement-file id; unique, used for idempotent intake), `merchant_name`, `merchant_city`, `merchant_state`, `merchant_category_code` (MCC, 4-digit string), `transaction_date` (America/New_York calendar date the charge occurred at the merchant), `posted_date` (America/New_York calendar date it settled into the register), `amount_usd` (decimal USD to the cent, positive magnitude; sign is carried by `transaction_type`), `transaction_type` ∈ {PURCHASE, REFUND} (a REFUND is a merchant credit posted as its own line), `status` ∈ {POSTED, VOIDED}, `current_version`, `void_reason_code`, `void_note`, `voided_at`, `recorded_at`, `recorded_by`.
   - Constraints: `amount_usd > 0`; `posted_date ≥ transaction_date` (settlement cannot precede the charge; same-day settlement is allowed and is the opening case); neither date may be later than the operator's current America/New_York date; a VOIDED line is excluded from posted totals but stays fully readable.
   - `processor_transaction_id` uniqueness is what makes a re-delivered settlement file line a refusal (`DUPLICATE-PROCESSOR-ID`) rather than a second charge — the real-world reason a register can prove "no second charge that day".

   **CardTransactionVersion** — immutable numbered snapshot produced by every correction: `transaction_reference`, `version_number`, `supersedes_version`, the full effective field set above plus `change_reason_code`, `change_note`, `recorded_at`, `recorded_by`. Version 1 is the intake snapshot. No field is edited in place.

   **CardTransactionRead** — the dated, immutable per-employee answer the claim coordinator pins.
   - `read_reference` (minted), `employee_number`, `provider_name` (as supplied by the caller, echoed verbatim), `service_date`, `read_at` (instant, America/New_York date recorded too), `transactions` (ordered snapshot array: `transaction_reference`, `version_number`, `merchant_name`, `merchant_category_code`, `transaction_date`, `posted_date`, `amount_usd`, `transaction_type`, `status`), `posted_count`, `voided_count`, `total_posted_amount` (USD to the cent), `total_purchases`, `total_refunds`, `excluded_same_day` (same-employee, same-date lines whose merchant did not match the supplied provider name, each with a reason code), `standing` ∈ {CURRENT, STALE}, `staleness_reasons`.
   - `total_posted_amount` = sum of POSTED PURCHASE amounts minus sum of POSTED REFUND amounts. VOIDED lines are listed with status VOIDED and excluded from the totals, so the reviewer can see both what stands and what was withdrawn.

   **TransactionEvent** — append-only trail per transaction and per read: `event_id`, subject (`transaction_reference` or `read_reference`), `event_type` (RECORDED, CORRECTED, VOIDED, REINSTATED, READ-ISSUED), `occurred_at`, `local_date`, `reason_code`, `changed_fields`, `summary`. This is how the coordinator answers "why did the read say something different last week".

4. **Tools** (capabilities and preconditions; local names, signatures and envelopes are Draft's)

   - **`get_reference_data`** — the closed catalogs below plus plan codes, card program codes, the register's currency (USD), timezone (America/New_York) and the operator's current instant. Needed before any intake so no code or date is guessed.
   - **`register_employee_card`** — mint a card for an `employee_number` and `plan_code` with program code, last four, issued date, status ACTIVE. Refuses an unknown-format employee number or a second ACTIVE card for the same employee and plan code.
   - **`get_employee_card`** — one card with its status and its transactions (current version, status, amounts, dates). This is how the administrator confirms a processor file line belongs to a real card before intake.
   - **`record_card_transaction`** — intake one posted line: employee_number (or card_reference), merchant_name/city/state, MCC, transaction_date, posted_date, amount_usd, transaction_type, processor_transaction_id. Effects: creates the transaction at version 1 with status POSTED. Refusals: unknown card/employee, card not ACTIVE, `amount_usd ≤ 0`, non-USD/invalid precision, `posted_date < transaction_date`, date after the current local date, unknown MCC, duplicate `processor_transaction_id`. This is the only operation that creates posted evidence.
   - **`correct_card_transaction`** — mint the next numbered version with a required `change_reason_code` and note; correctable fields: employee_number/card (misposting to the wrong employee), merchant name/city/state/MCC, transaction_date, posted_date, amount_usd, transaction_type. Effect: earlier versions and any read taken from them become STALE; nothing is erased. Refusal: correcting a VOIDED line (use reinstate) or a no-op correction with no changed field.
   - **`void_card_transaction`** — withdraw a posted line with a required reason code and note; keeps the record and its versions readable, sets status VOIDED, records `voided_at`, and flips any read that included it to STALE. Refusal: already VOIDED.
   - **`reinstate_card_transaction`** — the recovery path for a mistaken void: sets status back to POSTED with reason code and note, mints a new version, and flips dependent reads to STALE. Refusal: line is not VOIDED.
   - **`read_employee_card_transactions`** — the handoff operation: `employee_number`, `service_date`, optional `provider_name`. Matches the employee's transactions whose `transaction_date` **or** `posted_date` equals the service date; when `provider_name` is supplied, only merchant-matching lines are included in `transactions`/`posted_count`/`total_posted_amount`, and same-day lines at other merchants are surfaced in `excluded_same_day` with reason `MERCHANT-MISMATCH` — nothing is silently dropped. Mints and returns `read_reference`, `read_at`, the snapshot, counts and totals. Returns an empty-but-valid read (`posted_count` 0, `total_posted_amount` 0.00) when the employee has no matching line, which is itself evidence the reviewer needs. Refuses only an unknown employee number.
   - **`get_card_transaction_read`** — resolve a `read_reference` the claim pinned and report `standing`: CURRENT, or STALE with the specific changes since `read_at` (a corrected version, a void, a reinstatement, or a newly posted matching line). This is the desk's answer to "is the pinned card read still the picture".
   - **`get_card_transaction`** — one transaction with every version, void history and events, for the administrator's own readback and for explaining a stale read.
   - **`list_card_transactions`** — find work by employee_number, merchant_name, transaction-date or posted-date window, status, transaction_type or processor id, with paging.
   - **`list_card_transaction_events`** — the append-only trail for one transaction or one read.

   Deliberately omitted as peripheral: merchant master maintenance, card issuing/activation, freeze/block, disputes/chargebacks, statement generation, and any operation that decides eligibility, eligible amount, prior reimbursement or payout.

5. **State & Rules**

   - **Posted vs. authorized.** This register holds only transactions that **posted** (settled). It does not model authorizations, holds or declines; a charge that never settles never appears. The processor's own lifecycle vocabulary (Stripe Issuing `type`/`created`; Marqeta `state` values such as PENDING/CLEARED) is the source of the *posted* concept, but the two-value local `status` catalog {POSTED, VOIDED} is a simulator choice, not a vendor enum. *(Source-verified: card processors distinguish an unsettled authorization from a settled transaction and issue a merchant credit/refund after settlement. Unverified/adapted: this register's ability to mark a settled line VOIDED — in real card processing a settled transaction is reversed by a refund or dispute, not voided. The local VOIDED status is therefore a **register-level withdrawal of a posted line**, always with a reason code, always readable, always excluded from posted totals. It is not a network void and is never presented as one.)*
   - **Why the register matters to the plan.** Under IRS Notice 2011-5 / Rev. Rul. 2003-43 a benefits card charge is either substantiated at the point of sale by an IIAS/health-care merchant, or must be substantiated by the employee's documentation; either way, an expense the card already paid may not be reimbursed again (IRS Pub. 969). That is the sole business reason the reviewer needs `total_posted_amount` beside the billed amount — CardLedger supplies the offset fact and makes no eligibility decision.
   - **Reconciliation semantics.** The read's `total_posted_amount` is what the card already paid for that employee, provider and service date; `total_purchases` and `total_refunds` are exposed separately so a netted figure is never mistaken for a single charge. A REFUND is a separate posted line, never a negative amount on the purchase (adaptation note: Stripe encodes refunds as negative `amount` on a `type: refund` transaction, Marqeta as a distinct transaction type; the local model uses a positive magnitude plus `transaction_type`, and Draft must not mix the two conventions).
   - **Immutability and correction.** Intake creates version 1; every correction mints the next version with a reason code; the effective record is the latest non-superseded version. Void and reinstate are also versioned. A pinned read is never rewritten — it is re-evaluated as CURRENT or STALE.
   - **Temporal rules.** `transaction_date` is the merchant-side date, `posted_date` the settlement date; the read matches on either, because a charge can settle after the service date. Settlement lag is expected to be 0–3 days; no rule rejects a longer lag, but no date may exceed the operator's current America/New_York date. `read_at` is the operator's current instant (opening: 2026-07-20T14:00:00Z = 10:00 local, EDT). Deadlines and filing windows (the 90-day rule, the 2026-08-19 review deadline, the 2026-08-03 documents due date) belong to peers and are **not** computed or stored here.
   - **Correction coverage (mistaken inputs).** Covered: wrong employee card (charge posted to 2481 that belongs to another employee — correction moves it and both employees' reads change), wrong merchant name/MCC, wrong transaction or posted date, wrong amount, wrong type (purchase recorded for a refund), duplicate posting of the same processor line (intake refusal on `processor_transaction_id`, or a second line voided as `DUPLICATE-POSTING`), and a mistaken void (reinstated with a reason). There are no unsent drafts in this register: intake is a single posted-record operation, so a "draft charge" cannot exist — stated explicitly so Draft does not invent one.
   - **Effect on a consequential decision.** A read pinned by ClaimDesk becomes STALE the moment a constituent line is corrected, voided, reinstated, or a new matching line posts after `read_at`. The claim coordinator must then re-read; the reviewer must never reconcile against a STALE read. CardLedger's part is to make that visible, never to force a dispatch of known-wrong evidence and never to alter the claim.
   - **Unknowns left to Draft.** Whether reads are addressable per claim, whether a read may be voided (recommended: no — reads are evidence and are superseded by a newer read), and the exact pagination/error envelope. No vendor-specific behavior is asserted for these.

6. **Reference Data**

   | Catalog | Entries (representative, ≤10) | Needed by |
   |---|---|---|
   | `transaction_status` | POSTED, VOIDED | intake, void, read |
   | `transaction_type` | PURCHASE, REFUND | intake, totals |
   | `card_status` | ACTIVE, SUSPENDED, CLOSED | card registration, intake refusal |
   | `card_program_code` | `FSA-HLTH-CARD` (health FSA debit card, plan FSA-HLTH), `HRA-CARD` (plan MED-CHOICE), `FSA-DEP-CARD` (plan FSA-DEP) | card registration |
   | `change_reason_code` (correction) | `WRONG-EMPLOYEE-CARD`, `WRONG-MERCHANT`, `WRONG-SERVICE-DATE`, `WRONG-POSTED-DATE`, `WRONG-AMOUNT`, `WRONG-TYPE`, `PROCESSOR-FILE-ERROR` | correction |
   | `void_reason_code` | `DUPLICATE-POSTING`, `MISPOSTED-EMPLOYEE`, `CHARGE-REVERSED-BY-MERCHANT`, `ENTERED-IN-ERROR`, `CARDHOLDER-DISPUTE` | void |
   | `reinstate_reason_code` | `VOID-ENTERED-IN-ERROR`, `DISPUTE-RESOLVED-IN-FAVOR-OF-CHARGE` | reinstate |
   | `merchant_category_code` (MCC, real ISO 18245 codes) | `8011` Doctors/physicians, `8021` Dentists, `8042` Optometrists, `8062` Hospitals, `8071` Medical/dental labs, `8099` Medical services NEC, `5912` Drug stores/pharmacies | intake (Riverbend Urgent Care is plausibly `8011` or `8099`; the brief does not fix it — Draft picks one and states it as a fixture choice) |
   | `read_exclusion_reason` | `MERCHANT-MISMATCH` | read |

   **Prerequisite data.** One `EmployeeCard` for employee 2481 on plan `FSA-HLTH` (last four is a local fixture value, e.g. `7731`) and one posted PURCHASE for it — Riverbend Urgent Care, transaction date and posted date both 2026-06-29, USD 148.00, MCC per the choice above, status POSTED. These are the only opening records; there are no reads, no voids and no other employees' transactions at 2026-07-20T14:00:00Z. `employee_number` and the provider name are the shared keys with ClaimDesk; plan codes and status vocabularies above are closed and must match the shared facts. CardLedger does **not** hold the eligibility standing, the claim state or prior reimbursements, and must not derive them.

7. **Response Examples**

   **Source limitation.** No exact vendor response is claimed for this environment: the brief names no card processor, and this run had no documentation access. What follows is the publicly documented *shape family* the local records are adapted from, with field confidence marked; the simulator's own record, list, read and error JSON are Draft's to design and must not be presented as a vendor payload.

   *Stripe Issuing transaction object (documented fields I am confident of; enum lists trimmed, `type`/`wallet` enumerations unverified) — API reference `GET /v1/issuing/transactions/{id}`, Stripe API versioning by dated header:*

   ```json
   {
     "id": "ipi_1M…",
     "object": "issuing.transaction",
     "amount": 14800,
     "currency": "usd",
     "created": 1782691200,
     "type": "capture",
     "card": "ic_1M…",
     "cardholder": "ich_1M…",
     "merchant_amount": 14800,
     "merchant_currency": "usd",
     "merchant_data": {
       "name": "RIVERBEND URGENT CARE",
       "city": "ITHACA",
       "state": "NY",
       "country": "US",
       "category": "8011"
     },
     "authorization": "iauth_1M…",
     "dispute": null,
     "metadata": {}
   }
   ```
   Consequential details: amounts are **integer minor units** (14800 = USD 148.00) — the local register uses USD decimals to the cent per the shared facts, an adaptation; `created` is a Unix timestamp, not a calendar date, so the local `transaction_date`/`posted_date` split is a local model; a settled charge is corrected by refund or dispute, not by editing the object (the local VOIDED status is an adaptation, see State & Rules).

   *Marqeta Core API v3 transaction (indicative; exact field names and `state` enum values unverified):* `token`, `type`, `state`, `amount` (minor units), `currency_code`, `card_token`, `user_token`, `merchant{mid,name,city,state,country}`, `created_time`, `settlement_date`.

   **Handoff shape (this environment's own contract, not vendor JSON).** `read_employee_card_transactions` must supply what `ClaimDesk.pin_card_read` and `ReviewPackage` consume: `employee_number`, `provider_name`, `service_date`, `read_at`, `transactions[]`, `posted_count`, `total_posted_amount`. For the opening case the consequential values are: one POSTED PURCHASE, merchant "Riverbend Urgent Care", transaction date and posted date 2026-06-29, USD 148.00, `posted_count` 1, `voided_count` 0, `total_posted_amount` 148.00, `excluded_same_day` empty. A read reference minted at 2026-07-20T14:00:00Z and any local record/list/error envelope remain Draft's design.