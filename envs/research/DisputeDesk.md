1. **Direction** — A card-acquiring chargeback/dispute desk for one payments platform (PSP) operator, reproducing the Stripe Disputes API object model (Dispute, Evidence, EvidenceDetails, File, balance-transaction chargebacks) overlaid with the Visa and Mastercard dispute-mitigation lifecycle (presentment, representment/evidence submission, won/lost, pre-arbitration, arbitration) and their response clocks. It fills two gaps at once: none of the existing finance desks owns the card-network dispute/chargeback surface (all existing desks cover invoice collection, treasury rails, payroll, or brokerage settlement), and the parcle/corrier claims desks model loss/damage claims against parcel carriers, not card-network chargebacks with representment and arbitration.

2. **Overview** — The desk is the acquiring-side dispute-management system of record for one payments platform. A card transaction is first recorded as a Charge (the Stripe Charge object). The issuing bank's chargeback is presented by the card network and materialises as a central Dispute (Stripe Dispute) in `needs_response`; the operator gathers evidence (text fields plus uploaded Files with `purpose=dispute_evidence`), amends the Evidence object, submits representment to the network (`under_review`), and the network ultimately resolves it `won` or `lost` (with a Mastercard pre-arbitration and an arbitration escalation available as failure branches). Every presentment posts a chargeback balance transaction (amount + fee) that is reversed in full on a win. Network response deadlines surface as `evidence_details.due_by` on each dispute and are re-derivable on demand against DeskProfile.today. The desk owns Charges, Disputes, Evidence, Files, and chargeback balance transactions; the issuing banks and card networks are counterparty records whose decisions arrive as simulated `record_network_outcome` updates.

3. **Entities**

- **DeskProfile** — the platform's acquiring identity and the seed that every derived deadline and network rule reads.
  - profile_id (string) — desk id.
  - platform_name (string) — PSP/merchant-of-record name.
  - default_currency (string, default "usd").
  - merchant_id (string) — the acquirer merchant descriptor reference.
  - policy_windows (object) — response/arbitration windows in days; see State & Rules.
  - today (datetime) — the simulated current time that `evidence_details.due_by`, presentment windows, deadline status and past-due auto-loss are all computed from.

- **Charge** — the transaction the dispute hangs off; a read-mostly projection of the paid card transaction.
  - id (string, e.g. "ch_1MbQn92eZvKYlo2CwX0jR6pE") — Charge id.
  - object (string, "charge").
  - amount (integer, cents), currency (string).
  - created (unix ts).
  - payment_intent_id (string, e.g. "pi_1MbQn92eZvKYlo2CwX0jR6pE").
  - customer (string), customer_email (string), customer_name (string).
  - billing_details (object) — address, email, name, phone.
  - payment_method_details (object) — card brand, last4, exp month/year, network, funding, country.
  - captured (bool) — whether funds were captured.
  - amount_captured (integer).
  - refunded (bool), amount_refunded (integer).
  - status (string) — succeeded/refunded.
  - dispute_ids (array) — disputes presented against this charge.
  - metadata (object).

- **Dispute** — the central entity; the chargeback state machine.
  - id (string, e.g. "dp_1MbQnA2eZvKYlo2CvJQ3s0mN") — Dispute id.
  - object (string, "dispute").
  - amount (integer, cents), currency (string).
  - charge (string) — Charge id.
  - payment (string) — PaymentIntent id.
  - created (unix ts) — presentment date; the anchor of the response clock.
  - reason (string) — chargeback reason from the reference enum.
  - status (string) — needs_response | under_review | won | lost | warning_needs_response | warning_closed | charge_refunded.
  - cycle (integer, default 1) — dispute cycle (a follow-on presentment after a failed first dispute).
  - evidence (object) — the nested Evidence entity.
  - evidence_details (object) — the nested EvidenceDetails entity.
  - is_charge_refundable (bool) — true while the disputed funds are still recoverable on a win.
  - balance_transaction_ids (array) — the chargeback and reversal balance transactions.
  - livemode (bool, false).
  - metadata (object).

- **Evidence** — the representment payload; nested inside a Dispute.
  - product_description (string), product_type (string) — "service" | "product".
  - customer_name (string), customer_email_address (string), customer_purchase_ip (string), customer_signature (string).
  - billing_address (string), shipping_address (string).
  - shipping_carrier (string), shipping_tracking_number (string), shipping_date (string), shipping_documentation (file id).
  - receipt (string, file id) — the transaction receipt.
  - service_date (string), service_documentation (string, file id).
  - cancellation_policy (string), cancellation_policy_disclosure (string), cancellation_rebuttal (string), refund_policy (string), refund_policy_disclosure (string), refund_refusal_explanation (string).
  - customer_communication (string, file id) — emails/chat log proving contact.
  - duplicate_charge_id (string), duplicate_charge_explanation (string), duplicate_charge_documentation (string, file id).
  - access_activity_log (string, file id), uncategorized_file (string, file id), uncategorized_text (string).
  - All fields optional; at least one substantive piece is required to submit.

- **EvidenceDetails** — the response-clock and submission state nested in a Dispute.
  - due_by (unix ts) — the network response deadline; the derived clock.
  - has_evidence (bool).
  - past_due (bool) — true once today > due_by with nothing submitted.
  - submission_count (integer) — number of representments submitted.
  - submission_status (string) — not_specified | submitted | verified.

- **File** — a Stripe File used as evidence documentation.
  - id (string, e.g. "file_1MbQ4e2eZvKYlo2Cvh1xPp2A").
  - object (string, "file").
  - created (unix ts), filename (string).
  - purpose (string) — "dispute_evidence" (only purpose relevant here).
  - size (integer, bytes), type (string) — pdf | png | jpg.
  - title (string), url (string) — a downloadable reference.

- **DisputeBalanceTransaction** — the funds ledger movement (Stripe Balance Transaction of type `chargeback` and `chargeback_reversal`).
  - id (string, e.g. "txn_1MbQnB2eZvKYlo2CwFkJ8x2q"), object (string, "balance_transaction").
  - type (string) — "chargeback" on presentment, "chargeback_reversal" on win.
  - amount (integer, cents, signed) — negative debit on presentment, positive reversal on win.
  - fee (integer, cents) — the network/chargeback fee.
  - currency (string), net (integer).
  - status (string) — available | pending.
  - report_category (string) — accounting classification.
  - dispute_id (string) — link to the Dispute.

- **Deadline** — derived dated-obligation inventory (never stored).
  - deadline_id, kind (evidence_response | pre_arbitration_response | arbitration_filed | presentment_window | past_due_auto_loss), subject_type ("dispute"), subject_id (dispute id), obligation (string), basis_at, due_at, hours_remaining, status (due | due_soon | at_risk | overdue | met), consequence (string).

- **ReferenceTable** — controlled vocabularies shipped for building valid requests and interpreting responses.

- **DisputeEvent** — append-only ledger mirroring every transition (Stripe event types).
  - event_id, type (string — "charge.dispute.created", "charge.dispute.updated", "charge.dispute.funds_withdrawn", "charge.dispute.funds_reinstated", "charge.dispute.closed", "charge.dispute.won", "charge.dispute.lost"), created (unix ts), dispute_id, data (object).

4. **Tools**

- **get_desk_profile** — discover account identity, default currency and policy_windows; seed for every derivation. () → DeskProfile.
- **get_reference_data** — resolve enums and windows: dispute reasons, dispute statuses, evidence fields, file purposes, network response windows, chargeback reason codes, error codes. (table, query, limit) → ReferenceTable.
- **list_charges** — work/discovery: find payer charges to watch for disputes or to inspect before responding. (charge_status, created_after, created_before, amount, customer, limit) → list envelope of Charge.
- **get_charge** — read one Charge with its nested dispute ids and payment details; verification that presentment targeted the right transaction. (charge_id) → Charge.
- **present_dispute** — the counterparty event: the issuing bank's chargeback arrives against a captured Charge, creating a Dispute in `needs_response` (or `warning_needs_response`), posting the `chargeback` balance transaction, and starting the response clock (`evidence_details.due_by`). Gated: the Charge must be captured and not already have an open resolved dispute in the current cycle. (charge_id, reason, amount, cycle) → Dispute.
- **list_disputes** — the core work queue, filterable by status/reason/cycle/due window. (status, reason, due_before, cycle, created_after, limit) → list envelope of Dispute.
- **get_dispute** — full read-back: dispute plus nested evidence, evidence_details and balance transactions; verification for update/submit. (dispute_id) → Dispute.
- **upload_evidence_file** — create a File (`purpose=dispute_evidence`) from a named/local document to attach to the Evidence object via update_dispute_evidence. (filename, purpose, type, size, title, content_ref) → File.
- **list_evidence_files** — discover uploaded evidence Files by purpose/title/type. (purpose, created_after, limit) → list envelope of File.
- **get_evidence_file** — read one File (url/size/type) to confirm it exists before referencing it in evidence. (file_id) → File.
- **update_dispute_evidence** — amend the Evidence object on a `needs_response` dispute (add text fields or file ids). Recomputed: has_evidence, and no-op once submitted/past_due. Fails with `dispute_evidence_invalid` on malformed field values. (dispute_id, evidence_update) → Dispute.
- **submit_dispute** — submit the representment to the card network. Validates that evidence is substantive (else errors `dispute_evidence_missing`), increments submission_count, sets status to `under_review` (or opens the next cycle / pre-arbitration per the network rules). (dispute_id) → Dispute.
- **close_dispute** — close a `needs_response`/`under_review` dispute without further submission, treating it as accepted loss; terminal for that cycle. (dispute_id) → Dispute.
- **list_dispute_balance_transactions** — the funds queue: all `chargeback` / `chargeback_reversal` balance transactions across disputes (the desk's money-movement view). (dispute_id, type, limit) → list envelope of DisputeBalanceTransaction.
- **get_dispute_balance_transaction** — read one chargeback balance transaction (amount, fee, net, status) for reconciliation. (bt_id) → DisputeBalanceTransaction.
- **record_network_outcome** — the counterparty decision: the card network resolves a submitted dispute → `won` (posts a `chargeback_reversal` balance transaction for the full amount, `is_charge_refundable=false`) or `lost` (finalizes the debit and fee, `is_charge_refundable=false`); on a `withdrawn`/disallowed representment it opens a Mastercard pre-arbitration or the next Visa cycle is implicit. (dispute_id, outcome, ruled_at) → Dispute.
- **list_dispute_events** — audit/verification ledger: events by type/dispute created range, proving transitions happened (`.created`, `.updated`, `.won`, `.lost`, `.closed`, `.funds_withdrawn`, `.funds_reinstated`). (type, dispute_id, created, limit) → list envelope of DisputeEvent.
- **get_dispute_event** — read one event's payload for audit. (event_id) → DisputeEvent.
- **list_deadlines** — the derived dated-obligation inventory across disputes: evidence due, past-due auto-loss, pre-arbitration response, arbitration filing, presentment window. (kind, subject_id, horizon_hours, include_overdue, as_of) → Deadline list.
- **check_dispute_compliance** — the audit gate recomputing every clock and cross-checking evidence substance, submission counts, due windows, and that funds post/reverse consistently. (as_of_date, horizon_hours) → compliance report (violations/warnings with consequence).

Representative source operations excluded as redundant or peripheral: Stripe's `POST /v1/disputes/{id}` tied to metadata-only changes, the `/v1/balance` aggregate (we expose the specific chargeback history), per-dispute dispute-acceptance endpoints, and admin/account-level endpoints. Only the operations that advance one coherent dispute lifecycle (present → evidence → submit → outcome → funds) are selected.

5. **State & Rules**

- **Lifecycle**: `warning_needs_response` / `needs_response` → (evidence assembled) → `submit_dispute` → `under_review` → (network) → `won` | `lost`, or escalation `pre_arbitration` → `arbitration` → binding `won`/`lost`. `close_dispute` moves any open status to the closed/lost outcome for that cycle. A lost or closed dispute may be re-presented by the issuer in a later `cycle` (first-presentment rework), starting a new `needs_response` clock with `cycle` incremented.
- **Presentment window**: a chargeback may be presented up to 120 days after the original transaction date (Visa core rules; equivalent Mastercard). A presentment requested beyond that is rejected as out of window.
- **Response (representment) window**: `evidence_details.due_by` = presentment `created` + the network response window (Visa ~30 days for most reason codes under the 2023/24 rule scenario; Mastercard ~45 days). The desk derives it per reason and network and exposes hours remaining.
- **Past-due auto-loss**: if today > `due_by` with `submission_count == 0`, the dispute is auto-resolved `lost` (Stripe + network behaviour): the chargeback debit and fee are finalized, `is_charge_refundable=false`, a `.lost` event is written.
- **Submission rules**: `submit_dispute` requires substantive evidence (else `dispute_evidence_missing`); each submission increments `submission_count`; after submission the status moves to `under_review`; a successfully verified representment flips submission_status to `verified`; a disallowed representment re-opens the cycle or escalation.
- **Escalations (Mastercard)**: after a representment is disallowed, a pre-arbitration cycle opens with a ~20-day pre-arb response window; failing that, arbitration is filed within ~45 days and is binding. These are first-class deadline kinds.
- **Funds**: presentment posts a `chargeback` balance transaction of `-(amount + fee)` and status `available`. A win posts a `chargeback_reversal` of `+amount` (up to the disputed amount), `is_charge_refundable=false`. A loss finalizes the original debit (no reversal). Every state advance cross-checks funds consistency in `check_dispute_compliance`.
- **Temporal rules measured from today**: all windows are derived on demand against DeskProfile.today; `due_by`, `past_due`, dead/at-risk status and auto-loss fire purely from that simulated date.

6. **Reference Data**

- **dispute_reasons** — 15 entries: bank_cannot_process, check_returned, credit_not_processed, customer_initiated, debit_not_authorized, duplicate, fraudulent, general, incorrect_account_details, insufficient_funds, product_not_received, product_unacceptable, subscription_canceled, unrecognized, (plus data_store_deficient where applicable). Each tagged with typical Visa/Mastercard reason codes.
- **dispute_statuses** — charge_refunded, lost, needs_response, under_review, warning_closed, warning_needs_response, won.
- **evidence_submission_status** — not_specified, submitted, verified.
- **file_purposes** — dispute_evidence (primary), plus account_requirement, company_logo, customer_signature, identity_document, pci_document, tax_document_user_upload.
- **evidence_fields** — the full Evidence field surface (the ~30 fields listed under the Evidence entity) with whether each accepts a file id or plain text.
- **network_response_windows** — presentment_limit_days=120, visa_first_response_days=30, mastercard_first_response_days=45, mastercard_prearb_response_days=20, arbitration_filing_days=45.
- **chargeback_reason_codes** — Visa: 10.4 (No Cardholder Authorization), 13.1 (Merchandise/Services Not Received), 13.6 (Not As Described or Defective), 30.1 (Credit Not Processed), 12.3 (Debit Not Authorized); Mastercard: 4837 (No Cardholder Authorization), 4853 (Cardholder Dispute — not as described/defective), 4841 (Cancelled Recurring Transaction), 4863 (Cardholder Does Not Recognize — potential fraud), 4855 (Goods/Services Not Provided).
- **event_types** — charge.dispute.created, charge.dispute.updated, charge.dispute.funds_withdrawn, charge.dispute.funds_reinstated, charge.dispute.closed, charge.dispute.won, charge.dispute.lost.

7. **Response Examples**

Success — single Dispute (GET /v1/disputes/{id}):

```json
{
  "id": "dp_1MbQnA2eZvKYlo2CvJQ3s0mN",
  "object": "dispute",
  "amount": 150000,
  "balance_transactions": [
    {
      "id": "txn_1MbQnB2eZvKYlo2CwFkJ8x2q",
      "object": "balance_transaction",
      "amount": -150000,
      "currency": "usd",
      "fee": 1500,
      "net": -151500,
      "status": "available",
      "type": "chargeback",
      "report_category": "chargeback_with_fee",
      "dispute_id": "dp_1MbQnA2eZvKYlo2CvJQ3s0mN",
      "created": 1665445589
    }
  ],
  "charge": "ch_1MbQn92eZvKYlo2CwX0jR6pE",
  "created": 1665445589,
  "currency": "usd",
  "evidence": {
    "product_description": "Wireless mechanical keyboard model KB-87",
    "customer_email_address": "c.reyes@example.com",
    "customer_name": "Carlos Reyes",
    "customer_purchase_ip": "198.51.100.44",
    "receipt": "file_1MbQ4e2eZvKYlo2Cvh1xPp2A",
    "shipping_tracking_number": "9400111899222312345678",
    "shipping_carrier": "USPS",
    "uncategorized_text": "Package delivered and signed for on 2022-10-03"
  },
  "evidence_details": {
    "due_by": 1666050389,
    "has_evidence": true,
    "past_due": false,
    "submission_count": 0,
    "submission_status": "not_specified"
  },
  "is_charge_refundable": true,
  "livemode": false,
  "metadata": {},
  "payment": "pi_1MbQn92eZvKYlo2CwX0jR6pE",
  "reason": "fraudulent",
  "status": "needs_response"
}
```

List envelope (GET /v1/disputes):

```json
{
  "object": "list",
  "url": "/v1/disputes",
  "has_more": false,
  "data": [ { "id": "dp_1MbQnA2eZvKYlo2CvJQ3s0mN", "object": "dispute", "amount": 150000, "currency": "usd", "charge": "ch_1MbQn92eZvKYlo2CwX0jR6pE", "created": 1665445589, "is_charge_refundable": true, "status": "needs_response", "reason": "fraudulent" } ]
}
```

File (POST /v1/files):

```json
{
  "id": "file_1MbQ4e2eZvKYlo2Cvh1xPp2A",
  "object": "file",
  "created": 1665000000,
  "expires_at": null,
  "filename": "shipping_receipt.pdf",
  "links": [],
  "purpose": "dispute_evidence",
  "size": 204800,
  "title": "Delivery confirmation receipt",
  "type": "pdf",
  "url": "https://files.stripe.com/v1/files/file_1MbQ4e2eZvKYlo2Cvh1xPp2A"
}
```

Error envelope (POST /v1/disputes/{id}/submit with incomplete evidence):

```json
{
  "error": {
    "code": "dispute_evidence_missing",
    "doc_url": "https://stripe.com/docs/error-codes/dispute_evidence_missing",
    "message": "The evidence for this dispute is missing a required submit condition; you must provide at least one substantive evidence field (e.g. receivable receipt, tracking documentation) before submitting.",
    "param": "evidence_details",
    "type": "invalid_request_error"
  }
}
```

Error envelope (unknown dispute id):

```json
{
  "error": {
    "code": "resource_missing",
    "doc_url": "https://stripe.com/docs/error-codes/resource_missing",
    "message": "No such dispute: 'dp_1MbQnA2eZvKYlo2C9zzzzzzz'",
    "param": "dispute",
    "type": "invalid_request_error"
  }
}
```

Authoritative grounding relied on (from published documentation, not live links): the Stripe Disputes API reference (Dispute, Evidence, EvidenceDetails, Files, Balance Transactions, dispute event types, `POST /v1/disputes/{id}/submit` and `/close`, and the `resource_missing` / `dispute_evidence_missing` error shape), the Stripe Charges API (Charge fields referenced by disputes), the Visa International Operating Regulations (cardholder dispute presentment limit and representment response timeline), and the Mastercard Chargeback Guide (chargeback response window, pre-arbitration cycle, and arbitration escalation). Field names, casing, ID prefixes (`dp_`, `ch_`, `pi_`, `txn_`, `file_`), integer-cent amounts, unix timestamps and status enumerations follow Stripe's conventions so the desk's tools return the real API's shapes.