## 1. Direction

A U.S. residential **title & escrow closing-and-settlement desk** for a single licensed settlement agency / escrow officer, modelled on the Qualia closing platform object model (Order, Party, Document, SigningAppointment, TitleCommitment, funds) and the ALTA / CFPB TRID closing-document conventions. It fills the largest absent subject in the catalogue — there is no real-estate/property closing or settlement desk despite dense adjacent finance coverage.

## 2. Overview

The operator is a licensed title agent / escrow officer who runs one closing file (an **Order**) through the full settlement lifecycle: open escrow → title search → ALTA **TitleCommitment** (Schedule B‑1 requirements to clear, B‑2 exceptions excluded) → closing **Documents** → **SettlementStatement** (TRID Closing Disclosure or ALTA statement) that must balance debits to credits to zero → earnest money and **wire funding** in the escrow ledger → notary **SigningAppointment** → **clear to close** gated on §1026.19(e)(1) Closing Disclosure delivery ≥ 3 business days before closing, title clearance, funds-in, and verified wiring → county **Recording** → final **disbursement** → **close** (or **cancel**). All counterparties (buyer, seller, lender, title company, county recorder, prior lienholders) are records in state whose actions arrive as updated records; every deadline is derived on demand against `DeskProfile.today` and `policy_windows`.

## 3. Entities

**DeskProfile** — agency identity and clock. `desk_id` (str PK); `company_name`; `license_number`(str, state title-agent license); `escrow_account_number` (str, trust/IOLTA); `base_currency`="USD"; `policy_windows` (obj: earnest_money_due_days=2, financing_contingency_days=15, inspection_contingency_days=7, trid_delivery_business_days=3, title_commitment_effective_months=6, wire_cutoff_time="15:00", recording_cutoff_time="16:00"); `today` (date, simulated).

**Order** — the closing/escrow file. `order_id` (str PK); `order_number`; `status` (new, opened, title_ordered, commitment_received, preparing_to_close, ready_for_signing, ready_to_fund, recorded, closed, cancelled); `property_address`; `county`; `parcel_id`; `purchase_price`; `contract_date`; `closing_date`; party FKs (buyer/co_buyer/seller/co_seller/buyer_agent/seller_agent/lender); `title_commitment_id`; `settlement_statement_id`; `escrow_balance`; `cleared_to_close`; `closing_disclosure_delivered_on`; `recorded`/`recorded_on`/`recording_numbers`; `cancelled_reason`; `created_at`/`modified_at`.

**Party** — `party_id`; `order_id`; `role` (buyer, co_buyer, seller, co_seller, borrower, buyer_agent, seller_agent, lender, title_company, escrow_officer); `name`; `email`; `phone`; `entity_type` (person/company); `mailing_address`; `bank` (bank_name, bank_account_last4, routing_verified); `wire_instructions` (bank_name, account_number, routing_number); `wire_verified` (default false); `verified_at`; `notary_required`.

**TitleCommitment** — `commitment_id`; `order_id`; `commitment_number`; `title_company`; `status` (issued/continued/expired/cleared); `effective_date`; `continuation_expires` (effective + 6 months); `proposed_insured`; `purchase_price`; `title_amount`; `schedule_a` (estate, vested_owner, legal_description); child `requirements`, `exceptions`.

**TitleRequirement** (Schedule B‑1) — `requirement_id`; `commitment_id`; `order_id`; `description`; `category` (mortgage_payoff, lien_release, prior_taxes, judgment, hoa_dues, easement, mechanics_lien, bankruptcy, missing_heir); `status` (open/satisfied/waived); `satisfied_at`; `satisfied_by`; `satisfaction_document_id`; `note`.

**TitleException** (B‑2) — `exception_id`; `commitment_id`; `order_id`; `description`; `category` (easement, encroachment, mineral_rights, cloud_on_title, hoa_restrictions, judgment, lien, access); `note`.

**Document** — `document_id`; `order_id`; `doc_type` (purchase_contract, deed, mortgage_deed_of_trust, closing_disclosure, alta_settlement_statement, seller_affidavit, earnest_money_receipt, payoff_letter, release_of_lien, title_commitment, recordable_instrument); `title`; `status` (draft/needs_signature/signed/filed); `signed_at`; `requires_notary`; `e_sign_ready`.

**SettlementStatement** — `statement_id`; `order_id`; `statement_type` (closing_disclosure/alta_settlement_statement); `status` (draft/finalized); `lines[]`; `debits_total`; `credits_total`; `balance`; `is_balanced`; `finalized_at`; `delivered_to_borrower_on`; `loan_tied`.

**StatementLine** — `line_id`; `statement_id`; `order_id`; `party_id`; `party_role`; `kind` (debit/credit); `category` (purchase_price, earnest_money, loan_proceeds, seller_proceeds, prior_mortgage_payoff, prorated_taxes, prorated_assessments, title_premium, recording_fee, transfer_tax, commission, escrow_reserve, attorney_fee, notary_fee); `description`; `amount`.

**EscrowLedgerEntry** — `entry_id`; `order_id`; `type` (deposit/receipt/disbursement/retained); `amount`; `party_id`; `description`; `posted_at`; `status` (posted/cleared/rejected); `reference`.

**SigningAppointment** — `appointment_id`; `order_id`; `scheduled_at`; `notary`; `location`; `status` (scheduled/completed/cancelled); `documents_signed[]`; `signed_at`; `outcome`.

**Recording** — `recording_id`; `order_id`; `instrument` (deed/mortgage/release/aff); `recording_number`; `recorded_at`; `fees_paid`; `county`; `status` (submitted/recorded/rejected).

**Deadline** — `deadline_id`; `kind` (earnest_money_due, financing_contingency, inspection_contingency, cd_delivery, closing, title_continuation_expiry, wire_cutoff, recording_cutoff); `order_id`; `due_at`; `status` (open/satisfied/overdue); `basis`.

**ReferenceTable** — closed vocabularies returned by `get_reference_data`.

## 4. Tools

- `get_desk_profile` — seed agency identity, escrow account, policy_windows, today.
- `get_reference_data` — discovery of party roles, requirement/exception categories, statement categories, doc types, counties/recorders (with fees), enums.
- `create_order` — open a closing file (property, county, parcel, price, contract & closing dates); returns derived dates.
- `get_order` — full order state (parties, commitment, statement, escrow, gates).
- `update_order` — set/update parties, closing date, price, property; promotes to `opened`.
- `list_orders` — work queue by status/county/closing window.
- `add_party` — add a buyer/seller/lender/agent; returns party_id.
- `get_order_parties` — list the order's parties.
- `update_party` — set contact/bank/wire_instructions.
- `record_earnest_money` — post the buyer's earnest deposit; increments escrow_balance.
- `run_title_search` — the title company responds by issuing the TitleCommitment; order → `commitment_received`.
- `get_title_commitment` — read commitment with Schedules A/B‑1/B‑2.
- `list_title_requirements` — B‑1 requirements by status/category.
- `satisfy_title_requirement` — mark satisfied/waived with a source; clears title.
- `verify_wire_instructions` — out-of-band wiring verification (fraud control); sets wire_verified.
- `add_document` — attach a closing document (draft).
- `list_documents` — documents by order/status.
- `prepare_settlement_statement` — compute lines/totals; returns balance & is_balanced.
- `get_settlement_statement` — read a statement and lines.
- `finalize_settlement_statement` — validate/lock; rejects unbalanced with penny imbalance.
- `post_escrow_fund` — record inbound wire/ACH receipt; increments escrow_balance.
- `disburse_escrow_fund` — pay out funds post clear-to-close/recording; refuses unverified wiring or negative balance.
- `schedule_signing_appointment` — book the notary signing.
- `record_signing_completed` — mark documents signed; order → `ready_to_fund`.
- `clear_to_close` — run all gates; sets cleared_to_close and `ready_to_fund` or returns violations.
- `record_recording` — submit deed then mortgage to county; order → `recorded`.
- `close_order` — after recording and full disbursement, close the order; also `cancel_order`.
- `list_deadlines` — the derived date-obligation inventory across orders.
- `check_compliance` — desk sweep recomputing all clocks/gates.

Excluded as redundant/peripheral: shared contacts, per-order activity/email thread, forms library, e-closing portal invitations, resale/in[[surer admin endpoints, and the legacy HUD‑1 form (superseded by the CD/ALTA statement).

## 5. State & Rules

Order machine `new → opened → title_ordered → commitment_received → preparing_to_close → ready_for_signing → ready_to_fund → recorded → closed` (cancelled from any pre-closed state). `cleared_to_close` is derived/revocable.

**Clear-to-close gate** (all must hold): (1) if loan-tied, Closing Disclosure delivered ≥ 3 business days before closing (Reg Z §1026.19(e)(1)(iii)); redisclosure (APR > ⅛ pt, product change, prepay-penalty) restarts the clock. (2) all TitleRequirements satisfied/waived. (3) statement finalized and balanced (debits = credits). (4) escrow receipts ≥ borrower cash-to-close. (5) `wire_verified` for every disbursement recipient.

**Disbursement rules**: only after clear-to-close; seller proceeds & prior-mortgage payoff require the deed recorded (lien priority); only verified wiring; never drive escrow_balance negative.

**Balancing**: `prepare` computes debits vs credits; `finalize` rejects unbalanced.

**Recording**: deed before mortgage; refused if not clear-to-close or funds not received.

**Temporal rules** (derived on demand): earnest_money_due = add_business_days(contract_date, 2); financing_contingency = +15; inspection_contingency = +7; latest_cd_delivery = closing_date − 3 business days; title_continuation_expiry = effective_date + 6 months; wire_cutoff = closing_date 15:00; recording_cutoff = closing_date 16:00 — each surfaced as a Deadline.

## 6. Reference Data

`party_roles`, `requirement_categories`, `exception_categories`, `doc_types`, `statement_categories`, `counties_recorders` (Travis TX, Bexar TX, Harris TX, Dallas TX, Tarrant TX, Maricopa AZ, Clark NV, Cook IL, King WA, Fulton GA, Wake NC, Orange FL, ... with recording-fee basis), `order_status`, `statement_status`, `deadline_kinds`, `error_codes` — 10–20 entries each.

## 7. Response Examples

**Success — `create_order`** (conventions: USD numbers, ISO-8601 timestamps, prefixed IDs):
```json
{
  "order_id": "ORD-1042", "order_number": "2947", "status": "new",
  "property_address": {"street": "1812 Larkspur Ln", "city": "Austin", "state": "TX", "zip": "78704"},
  "county": "Travis", "parcel_id": "R-14523-001", "purchase_price": 425000.00,
  "contract_date": "2026-03-09", "closing_date": "2026-04-17",
  "due_diligence": {"earnest_money_due": "2026-03-11", "financing_contingency": "2026-03-30",
    "inspection_contingency": "2026-03-18", "latest_cd_delivery": "2026-04-14",
    "wire_cutoff": "2026-04-17T15:00:00Z", "recording_cutoff": "2026-04-17T16:00:00Z"},
  "escrow_balance": 0.00, "cleared_to_close": false,
  "created_at": "2026-03-09T09:12:00Z", "modified_at": "2026-03-09T09:12:00Z"
}
```

**List — `get_title_commitment`**:
```json
{
  "commitment_id": "TCM-1007", "order_id": "ORD-1042", "commitment_number": "TC-99123",
  "status": "issued", "effective_date": "2026-03-12", "continuation_expires": "2026-09-12",
  "proposed_insured": "Elena Alvarez", "purchase_price": 425000.00, "title_amount": 425000.00,
  "schedule_a": {"estate": "FEE SIMPLE", "vested_owner": "Marcus & Tanya Reed", "legal_description": "LOT 7, BLK 12, LARKSPUR RANCH SUBD"},
  "requirements": [
    {"requirement_id": "REQ-501", "category": "mortgage_payoff", "description": "Payoff & release of DOT recorded 2023 Doc 2023-000881", "status": "open"},
    {"requirement_id": "REQ-502", "category": "prior_taxes", "description": "Satisfy Travis County ad valorem taxes", "status": "open"}],
  "exceptions": [{"exception_id": "EXC-19", "category": "easement", "description": "Utility easement over south 10 ft"}]
}
```

**Statement (draft, unbalanced) — `prepare_settlement_statement`**:
```json
{
  "statement_id": "STM-314", "order_id": "ORD-1042", "statement_type": "closing_disclosure", "status": "draft",
  "cash_to_close_from_borrower": 87364.21,
  "lines": [
    {"line_id": "LN-1", "kind": "debit",  "category": "purchase_price", "party_role": "buyer",  "description": "Purchase price", "amount": 425000.00},
    {"line_id": "LN-2", "kind": "credit", "category": "earnest_money",  "party_role": "buyer",  "description": "Earnest money deposit", "amount": 10000.00},
    {"line_id": "LN-3", "kind": "credit", "category": "loan_proceeds",  "party_role": "lender", "description": "New loan proceeds", "amount": 340000.00}],
  "debits_total": 425000.00, "credits_total": 419000.00, "balance": 6000.00, "is_balanced": false
}
```

**Error (gate) — `clear_to_close`**:
```json
{
  "order_id": "ORD-1042", "allowed": false, "cleared_to_close": false,
  "violations": [
    {"gate": "disclosure_delivery", "ok": false, "detail": "Closing Disclosure delivered 0 business days before closing; 3 required (Reg Z §1026.19(e)(1))"},
    {"gate": "title", "ok": false, "detail": "2 Schedule B-1 requirements open: REQ-501, REQ-502"},
    {"gate": "settlement", "ok": false, "detail": "Statement STM-314 unbalanced by $6,000.00"},
    {"gate": "funds", "ok": false, "detail": "Cash to close $87,364.21; received $0.00"},
    {"gate": "wiring", "ok": false, "detail": "Unverified wire instructions: seller party"}]
}
```

**List envelope — `list_deadlines`**:
```json
{"deadlines": [
  {"deadline_id": "DLN-71", "kind": "earnest_money_due", "order_id": "ORD-1042", "due_at": "2026-03-11T17:00:00Z", "status": "open", "basis": "contract_date + 2 business days"},
  {"deadline_id": "DLN-72", "kind": "closing", "order_id": "ORD-1042", "due_at": "2026-04-17T23:59:59Z", "status": "open", "basis": "closing_date"},
  {"deadline_id": "DLN-73", "kind": "title_continuation_expiry", "order_id": "ORD-1042", "due_at": "2026-09-12T23:59:59Z", "status": "open", "basis": "effective_date + 6 months"}
], "total_results": 3, "page": 1, "limit": 20}
```

**Error envelope** (any tool):
```json
{"error": {"code": "STATEMENT_UNBALANCED",
  "message": "Statement STM-314 debits 425000.00 do not equal credits 419000.00 (imbalance 6000.00)",
  "field_errors": [{"field": "balance", "reason": "must be zero to finalize"}],
  "request_id": "req_9123"}}
```

Authoritative sources relied on (no web access — own knowledge): Qualia Closing/Title API public developer docs (Order, Party, Document, SigningAppointment, TitleCommitment object model); ALTA Commitment for Title Insurance (Schedules A/B‑1/B‑2); ALTA Settlement Statement & legacy HUD‑1 debits=credits balancing; CFPB Regulation Z §1026.19(e)(1) TRID Closing Disclosure three-business-day rule; county recording and bank wire-funding cut-off conventions; industry wire-fraud verification controls.