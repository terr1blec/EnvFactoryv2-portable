## 1. Direction

**AccountLedger** — the household treasurer's checking-account ledger for Maplewood, Minnesota: it mirrors PayQueue's released payment reference, records the cleared bank debits and credits that actually posted to checking ending **2210**, matches each cleared line to the peer payment reference, and owns per-transaction match status plus period-level statement reconciliation. It fills the ecosystem's missing "did the money actually leave the bank, and does the statement agree" member; it holds no card statements and no disputes.

## 2. Overview

One signed-in operator — the household treasurer — works two connected workflows inside AccountLedger during the 2026-07-01 → 2026-07-31 budget period, at the shared opening instant 2026-07-20T14:00:00+00:00 (09:00 America/Chicago):

1. **Payment clearing.** PayQueue releases the USD 142.80 Northline Electric pending payment and returns a *payment reference* and *settlement date*. The treasurer mirrors that reference here, records the bank's cleared debit (USD 142.80, posted 2026-07-27), and matches the two. That pair — bank line ↔ payment reference — is what the workflow's "cleared USD 142.80 debit by its payment reference in AccountLedger" outcome names.
2. **Statement reconciliation.** The treasurer opens a statement-period reconciliation for checking 2210 with the statement's beginning and ending balances, previews cleared debits/credits and the difference, records explanations for any residual difference, and completes the reconciliation; a late or mis-keyed line forces a reopen → correct → re-complete cycle. The later-cycle path (revised Northline bill of USD 151.20 → PayQueue next amount 151.20 → next cleared debit of 151.20) must reconcile on its own while the settled 142.80 line stays untouched.

**Source grounding and limitation.** AccountLedger is a simulator-local ledger over a real-world checking account; no vendor product's JSON API is being reproduced, and this run has no web access, so no endpoint or response envelope is asserted. The *data semantics* it must honour are those of documented bank-statement interchange: **Open Financial Exchange (OFX) 2.x banking statement download** (`STMTRS/BANKTRANLIST/STMTTRN`, `TRNTYPE`, `DTPOSTED`, `DTAVAIL`, `TRNAMT`, `FITID`, `CHECKNUM`, `NAME`, `MEMO`, `LEDGERBAL/BALAMT/DTASOF`) and its QFX Web-Connect profile, with **ISO 20022 camt.053** (`Ntry`, `CdtDbtInd`, `Sts` BOOK/PDNG, `BookgDt`/`ValDt`, `AcctSvcrRef`, `Bal` OPBD/CLBD) as the alternative documented convention; ACH-specific facts (effective vs settlement date, trace number, return reason codes, return deadlines) follow the **NACHA Operating Rules**, and consumer error timing on a deposit account follows **Regulation E (12 CFR Part 1005)**. Per-transaction and period reconciliation method follows standard two-sided bank reconciliation (adjusted bank balance vs adjusted book balance).

**Scope and exclusions (stated once).** In scope: the checking account ending 2210 only; cleared (posted) debits and credits; matching to PayQueue payment references; match/variance status; period reconciliations; reversals of returned items; correction and void paths; readback of balances. Out of scope: pending or pre-settlement payments (PayQueue owns those); bill amounts and due dates (BillDesk); payee identity and funding-account choice (PayeeBook); card accounts 4412/9087, card statements and card disputes (CardBook/CardGuard); the 18th-of-month card cycle; any Reg E consumer error claim or provisional-credit workflow for the checking account (a real obligation of a bank, not of this treasurer's desk — recorded here as an explicit exclusion, not a modelled tool); cash-flow forecasting, budgeting and tax categorisation.

## 3. Entities

### CheckingAccount (the ledger's account of record)
Purpose: the single account whose cleared lines this desk owns. Fixed by the shared facts: institution-agnostic checking account, **last4 "2210"**, currency **USD**, operating timezone **America/Chicago**. Fields: local `account_id`; `account_last4` = "2210"; `account_type` = "checking"; `currency` = "USD"; `status` (open|closed); readback balances derived, not stored: `cleared_balance` (sum of credits − debits over non-void, non-reversed lines), `unmatched_line_count`, `last_completed_reconciliation_id`, `last_statement_ending_balance`. No card accounts, no second checking account, and no statement-cycle date are modelled here (the shared 18th-of-month cycle belongs to CardBook). *Local choice to be settled by Draft:* whether the ledger opens with an explicit opening balance of 0.00 or with none; no opening balance is fixed by the brief and none should be invented.

### LedgerTransaction (a cleared bank line — the core record)
Purpose: one line that has actually posted to the bank account, transcribed from the statement, plus its match and reconciliation state. Ownership: AccountLedger owns the record, its match status and its reconciliation status; the *amount, merchant/description and posted date* are bank-sourced evidence and must not be silently rewritten. Consequential fields (names/mappings grounded in OFX `STMTTRN`, camt.053 `Ntry`):

- `transaction_id` — local identifier.
- `account` — reference to CheckingAccount (always 2210).
- `bank_reference` — the bank's own unique line identifier: OFX **`FITID`** / camt.053 **`AcctSvcrRef`**. **Unique per account**; OFX documents `FITID` precisely so a re-download can detect duplicates rather than re-insert them. May be operator-supplied (from the statement) and is required for dedupe.
- `posted_date` — the bank's posting date, local date (OFX `DTPOSTED` `YYYYMMDD`; camt.053 `BookgDt`). Not in the future relative to the current local date.
- `value_date` — optional (OFX `DTAVAIL`, camt.053 `ValDt`); may differ from `posted_date`.
- `direction` — `debit` | `credit` (OFX sign convention: negative `TRNAMT` = debit; camt.053 `CdtDbtInd` = DBIT/CRDT). Amount is stored **positive, USD, 2 decimals**.
- `amount` — USD decimal, 2 dp, > 0.
- `description` — bank narrative / merchant or counterparty name (OFX `NAME`).
- `memo` — optional free text (OFX `MEMO`).
- `check_number` — optional (OFX `CHECKNUM`).
- `line_type` — closed catalog, see Reference Data (ACH debit, ACH credit, check, card payment, fee, interest, ATM, transfer, other) — a local classification derived from OFX `TRNTYPE`.
- `status` — `cleared` | `reversed` | `void`.
- `payment_reference` — the opaque **PayQueue** payment reference this line is matched to, when matched. Peer-owned value; AccountLedger stores it, never derives or re-issues it.
- `peer_amount` and `peer_settlement_date` — the amount and settlement date PayQueue stated for that payment reference, captured at match time.
- `variance_amount` — `amount − peer_amount` (signed, USD 2 dp); `0.00` when they agree.
- `match_status` — `unmatched` | `matched` | `matched_with_variance` (closed local catalog).
- `reconciliation_id` — set when the line is included in a completed reconciliation; cleared on reopen.
- `recorded_at` — UTC timestamp; append-only history of matches, corrections, reversals and voids (readback may expose it; local audit metadata stays off any peer payload).

### PaymentReference (mirrored PayQueue release)
Purpose: the upstream business fact the treasurer must be able to obtain *inside* AccountLedger, since no cross-environment call exists. Ownership: **PayQueue** owns the payment reference, the released state, the settlement date and the payment amount; AccountLedger only mirrors it for matching and reads it back. Fields: `payment_reference` (opaque peer key, unique here); `funding_account_last4` (must be "2210" for a match); `amount` (USD 2 dp, peer-stated); `settlement_date` (peer-stated local date); `payee_name`; `instruction_reference` (optional peer value, e.g. the recurring instruction); `standing` — `released` | `withdrawn` (mirror of a PayQueue void/withdrawal, supplied by the operator, never inferred); `released_at` (peer-stated or local capture time); `matched_transaction_id` (set when consumed). Re-recording the same `payment_reference` with identical facts is idempotent; conflicting facts are refused so the mirror cannot drift from the peer.

### Reconciliation (statement-period reconciliation)
Purpose: one statement period's proof that the ledger agrees with the bank. Ownership: AccountLedger. Fields: `reconciliation_id`; `account`; `statement_period_start`, `statement_period_end` (local dates; end ≥ start; end not after the current local date); `statement_date` (optional); `statement_beginning_balance`, `statement_ending_balance` (USD 2 dp, supplied from the bank statement — never inferred); `status` — `open` | `completed` | `reopened`; computed readback: `cleared_debits_total`, `cleared_credits_total`, `computed_ending_balance` (= beginning + credits − debits), `difference` (= statement ending − computed ending), `included_transaction_count`, `unmatched_payment_reference_count`; `explanations` — ordered list of `{code, amount, note}` (codes in Reference Data); `difference_explained` (true when explanations account for the whole difference); `completed_at`, `reopened_at`, `reopen_reason`.

### LedgerEvent (audit trail)
Append-only record of `payment_reference_recorded`, `transaction_recorded`, `matched`, `unmatched`, `details_corrected`, `reversed`, `voided`, `reconciliation_opened`, `reconciliation_completed`, `reconciliation_reopened`. Layout and identifiers are left to Draft.

## 4. Tools

Necessary workflow capabilities only; local names, signatures and envelopes are Draft's to choose. Every tool operates on the single signed-in treasurer's desk and requires no external credential or service.

**Discovery / readback**
- **Reference and account discovery** — return the ledger's closed catalogs (line types, match statuses, reconciliation statuses, explanation codes, amount tolerance), the one checking account with its derived balances, and the reconciliation history. Needed first: the operator must learn that 2210 is the only account and what the current cleared balance and last statement are.
- **List / get ledger transactions** — filters by account, posted-date window, direction, `match_status`, `status`, `reconciliation_id`, `payment_reference`, and amount range; ordered by `posted_date` then `transaction_id`; paged. `get` returns one line with its match facts, variance, reconciliation membership and event history. This is the "unmatched cleared debits" worklist and the per-line readback the workflow's outcome names.
- **List / get mirrored payment references** — filter by `standing`, `settlement_date` window, `matched_transaction_id` empty/present, and `payment_reference`. This is how the treasurer obtains the PayQueue fact downstream and finds references still awaiting a bank line.
- **Get reconciliation** — one reconciliation with all computed figures, explanations and included lines.

**Core lifecycle writes**
- **Record payment reference** (mirror) — inputs: `payment_reference`, `amount`, `settlement_date`, `funding_account_last4`, `payee_name`, optional `instruction_reference`, optional `standing`, optional `released_at`. Effects: creates or idempotently confirms the mirror. Refusals: unknown/blank `payment_reference`; non-USD or non-2-dp amount; `funding_account_last4` ≠ 2210 is accepted as a *record* but is not matchable here (see State & Rules); conflicting re-record; a `payment_reference` already matched cannot have its amount or settlement date rewritten (withdraw + re-record or unmatch first).
- **Record cleared transaction** — inputs: `account` (2210), `bank_reference`, `posted_date`, `direction`, `amount`, `description`, optional `memo`, `check_number`, `value_date`, `line_type`. Effects: inserts a `cleared`, `unmatched` line. Refusals: duplicate `bank_reference` for the account (returns/points at the existing line rather than inserting — the OFX duplicate-download rule); `posted_date` after the current local date; non-positive or non-2-dp amount; missing `description` or `bank_reference`; a `posted_date` inside a *completed* reconciliation period (that period must be reopened first).
- **Match payment reference** — inputs: `transaction_id`, `payment_reference`, optional `peer_amount` and `peer_settlement_date` (transcribed from PayQueue when not already mirrored — if the mirror exists, the mirrored values are authoritative). Effects: sets `match_status` = `matched` when `variance_amount` is 0.00, else `matched_with_variance`; sets `payment_reference` on the line and `matched_transaction_id` on the mirror; appends an event. Refusals: unknown or withdrawn payment reference; already matched to a different reference (unmatch first); `status` ≠ `cleared`; direction ≠ `debit` for a payment reference (a payment reference is an outgoing payment); mirror's funding account ≠ 2210; a non-zero variance larger than the configured tolerance is *allowed but must be surfaced* — it is a real bank/queue disagreement, not a caller error.
- **Unmatch payment reference** — inputs: `transaction_id`, `reason`. Effects: returns the line to `unmatched`, clears the mirror's `matched_transaction_id`, keeps the previous match in event history. Refusal: line is inside a completed reconciliation (reopen first). This is the mistaken-identity/reference recovery path (right amount, wrong payment reference).
- **Correct transaction details** — inputs: `transaction_id`, and any of `description`, `memo`, `check_number`, `value_date`, `line_type`, with `reason`. Effects: append-only correction of descriptive facts. Refusals: attempting to change `amount`, `direction`, `posted_date` or `bank_reference` here (those are bank evidence — use a reversal, or void-and-re-record a mis-keyed line); line inside a completed reconciliation (reopen first).
- **Record reversal** — inputs: `transaction_id`, `posted_date` (of the reversal), `reason_code`, optional `memo`, `bank_reference`. Effects: records an offsetting line in the opposite direction for the same amount (NACHA return / bank reversal), sets the original to `status = reversed` (its amount, description and date stay readable), carries the reason code, and leaves both lines unmatched unless the operator matches them. Refusal: original already reversed or void; reversal `posted_date` before the original's `posted_date`; duplicate `bank_reference`.
- **Void cleared transaction** — inputs: `transaction_id`, `reason`. Effects: `status = void` for a line the treasurer mis-keyed or that never existed at the bank; excluded from balances. Refusals: line is matched (unmatch first); line is inside a completed reconciliation (reopen first); line already void or reversed. Distinct from a reversal: a void says "this line was never real", a reversal says "the bank took it back".

**Reconciliation lifecycle**
- **Open reconciliation** — inputs: `account`, `statement_period_start`, `statement_period_end`, `statement_beginning_balance`, `statement_ending_balance`, optional `statement_date`, `note`. Effects: creates an `open` reconciliation. Refusals: another `open` reconciliation on the account; period overlapping a `completed` one; end < start; end after the current local date; missing either balance.
- **Preview reconciliation** — inputs: `reconciliation_id` (optionally a candidate period). Effects: returns cleared debits total, cleared credits total, computed ending balance, difference, the lines that would be included, unmatched payment references whose `settlement_date` falls in the period, and lines already inside another reconciliation. Read-only; safe to repeat.
- **Record reconciliation explanation** — inputs: `reconciliation_id`, `code`, `amount`, `note`. Effects: appends a reconciling item so a residual difference is documented rather than hidden. Refusal: reconciliation not `open`/`reopened`.
- **Complete reconciliation** — inputs: `reconciliation_id`. Effects: recomputes; on success sets `status = completed`, stamps `completed_at`, and writes `reconciliation_id` onto every included line (leaving their `match_status` unchanged). Refusals: difference ≠ 0.00 and not fully covered by explanations; a payment reference whose `settlement_date` is in the period but which has no cleared line (an unreceived/outstanding item must be explained, not skipped); reconciliation not open.
- **Reopen reconciliation** — inputs: `reconciliation_id`, `reason`. Effects: `status = reopened`, clears `reconciliation_id` from included lines so they can be corrected, unmatched, reversed or voided again, and requires a fresh complete. Refusal: already `open`; no reason supplied.

## 5. State & Rules

**Boundaries.** AccountLedger holds **cleared/posted** lines only (camt.053 `Sts = BOOK`, OFX statement lines). Pending, pre-settlement and released-but-unposted payments are PayQueue's; the mirror here begins at release. Card lines, card statements and disputes never appear. Nothing in this desk may create, alter or re-issue a PayQueue reference, a BillDesk bill amount or a PayeeBook funding choice.

**Match rules.** A cleared line is matched to at most one payment reference and a payment reference to at most one line. A match requires: same funding account (2210); the line `status = cleared` and `direction = debit`; the mirrored reference `standing = released`; no existing conflicting match. The bank's `posted_date` need not equal the peer's `settlement_date` — ACH distinguishes the effective date from the posting/settlement date, and a one-to-two-day difference is normal, so a date difference is recorded as an attribute, not a refusal. The **amount** comparison is the material one: `variance_amount = amount − peer_amount`; zero ⇒ `matched`, non-zero ⇒ `matched_with_variance`, which is visible in every readback and must be resolved (the treasurer reconciles the discrepancy with PayQueue; AccountLedger never rewrites either side). *Simulator choice:* a small absolute tolerance (for example USD 0.00) may be configured; the tolerance value is local reference data, not a bank rule.

**Duplicate detection.** `bank_reference` is unique per account, following OFX's `FITID` duplicate-download contract: re-recording the same statement line must not create a second line or double-count the balance. *Simulator choice:* refuse with a pointer to the existing line rather than silently updating it.

**Temporal rules.** `posted_date`, `value_date`, reversal dates and `statement_period_end` are America/Chicago local dates and must not be later than the current local date (2026-07-20 on the opening clock); no clock skew and no future tolerance is modelled. `released_at`, `recorded_at`, `completed_at` are UTC instants. A statement period may not overlap an already-completed period on the same account.

**Eligibility for completion.** A reconciliation completes only when `difference = statement_ending_balance − (statement_beginning_balance + credits − debits) = 0.00`, or when recorded explanations sum exactly to the difference and every explanation carries a code from the closed catalog plus a note. Completing is refused while any payment reference with `settlement_date` inside the period has no cleared line — an outstanding/unreceived item must be explained, not omitted. Completing does **not** require every line to be matched to a payment reference: bank fees, interest and transfers are legitimately cleared-only lines (a local, non-payment line type), and their presence is what the explanation codes are for.

**Correction, reversal and terminal paths.** (a) *Wrong payment reference, right amount* — unmatch, then match the correct reference; history keeps both. (b) *Wrong description, memo, check number or value date* — correct details, append-only. (c) *Mis-keyed amount, date or direction* — void the line and record the true line under its own `bank_reference`; the voided line stays readable and out of balances. (d) *The bank took the money back* (NACHA return such as R01 insufficient funds or R02 account closed, or a bank reversal) — record a reversal linked to the original with a reason code; the original becomes `reversed`, both lines remain readable, and the payment reference is no longer considered settled by that line. (e) *Line discovered after the statement was reconciled* — reopen, record, re-complete; never edit a completed period in place. (f) *Peer withdrawal* — re-record the payment reference with `standing = withdrawn`; if it is already matched, the treasurer must unmatch first, because a withdrawn payment cannot stay matched to a cleared debit without a human decision. Caller-supplied assertions that contradict already-recorded facts (for example a "matched" claim for a voided line, or a settlement date that precedes the release) are refused rather than absorbed.

**Known unknowns (for Draft).** The exact `difference` tolerance, whether the opening ledger starts at 0.00, the exact explanation-code list, and whether reopening is allowed more than once are local design choices, not sourced rules. Reg E error-resolution timing for an unrecognised checking-account debit is deliberately **not** modelled here; if Draft wants a flag on a suspicious line it must be a plain note, not a dispute or claim workflow.

## 6. Reference Data

Small closed catalogs; needed by the tools above and by no other member. Representative entries only.

| Catalog | Values (≤10) | Used by |
|---|---|---|
| Accounts | `{account_id, last4 "2210", "checking", "USD", America/Chicago}` | every tool; the only matchable funding account |
| Direction | `debit`, `credit` | record, match (debit only), reversal |
| Line types (local classification of OFX `TRNTYPE`) | `ach_debit` (DIRECTDEBIT), `ach_credit` (DIRECTDEP), `check` (CHECK), `card_payment` (XFER to 4412/9087), `bank_fee` (FEE), `interest` (INT), `atm_withdrawal` (ATM), `transfer` (XFER), `other` (OTHER) | record, correct details, reconciliation explanation |
| Match statuses | `unmatched`, `matched`, `matched_with_variance` | list filters, readback |
| Transaction statuses | `cleared`, `reversed`, `void` | balances, match/void refusals |
| Payment-reference standing | `released`, `withdrawn` (mirrored from PayQueue) | match refusal, list filters |
| Reconciliation statuses | `open`, `completed`, `reopened` | reconciliation lifecycle |
| Reconciliation explanation codes | `bank_fee_not_recorded`, `interest_not_recorded`, `outstanding_item`, `bank_error`, `local_keying_error`, `other` | record explanation, completion check |
| Reversal reason codes | `ach_return_insufficient_funds` (R01), `ach_return_account_closed` (R02), `ach_return_unauthorized` (R10), `bank_reversal`, `other` | record reversal |

**Prerequisite data.** Before a reconciliation can complete, the statement's beginning and ending balances must be supplied by the operator from the bank statement, and at least one mirrored PayQueue payment reference must exist for the period being reconciled in the primary workflow. Payee, bill and instruction records are *not* prerequisites here — the treasurer only needs the opaque `payment_reference`, its amount and its settlement date. Seeded examples are illustrative; the mirror is not a closed catalogue of PayQueue's payments, since new references legitimately arrive through `record payment reference` as PayQueue releases them.

## 7. Response Examples

**Verified source shape (bank statement interchange, not AccountLedger's own JSON).** OFX 2.x banking statement, `STMTRS` → `BANKTRANLIST` → `STMTTRN`, per the Open Financial Exchange specification; `FITID` is the per-account unique transaction identifier used to detect duplicate downloads, `TRNAMT` is signed (negative = debit), `DTPOSTED` is `YYYYMMDD[HHMMSS…]`:

```xml
<STMTTRN>
  <TRNTYPE>DIRECTDEBIT</TRNTYPE>
  <DTPOSTED>20260727</DTPOSTED>
  <TRNAMT>-142.80</TRNAMT>
  <FITID>202607270001</FITID>
  <NAME>NORTHLINE ELECTRIC</NAME>
  <MEMO>ACH DEBIT</MEMO>
</STMTTRN>
<LEDGERBAL><BALAMT>1842.55</BALAMT><DTASOF>20260731</DTASOF></LEDGERBAL>
```

The equivalent ISO 20022 camt.053 convention (a *different* documented format — do not blend the two in one payload): `<Ntry><Amt Ccy="USD">142.80</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts>BOOK</Sts><BookgDt><Dt>2026-07-27</Dt></BookgDt><ValDt><Dt>2026-07-27</Dt></ValDt><AcctSvcrRef>…</AcctSvcrRef></Ntry>`. ACH-side facts come from NACHA Operating Rules (15-digit trace number, effective vs settlement date, return reason codes and banking-day return deadlines) and Regulation E, 12 CFR Part 1005, for consumer error timing — none of these define AccountLedger's request/response envelope.

**AccountLedger's own JSON is unverified and simulator-local.** No public specification exists for this desk, and this run has no web access to look for one. Draft should therefore design the record, list, pagination and error envelopes itself, preserving the established business fields and consequences fixed above: the opaque `payment_reference` and peer-stated amount/settlement date; `bank_reference` uniqueness per account; positive USD 2-dp amounts with explicit `debit`/`credit` direction; `variance_amount` surfaced on every matched-line readback; reconciliation `difference`, explanations and `status`; and append-only visibility of unmatched, corrected, reversed and voided lines. Card statement lines, card dispute references and any PayQueue pending-payment state must not appear in any AccountLedger payload.