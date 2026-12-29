1. **Direction**
Build **TreasuryDesk**, the treasurer's case desk of the ClubTreasury ecosystem: the member that owns the expense case (payee, USD amount, itemized invoice evidence, fund/action codes, officer approvals), pins the ClubBylaws rule version verbatim, and records FundLedger standing as a claim. It fills the gap of an internal spend-control record where **policy resolution, approval evidence, and ledger execution are three separate, non-overlapping records** — none of the existing member responsibilities can substitute for it.

2. **Overview**
The operator is the volunteer treasurer of the Cohasset Rowing Club. TreasuryDesk is the console in which one treasury request is opened, approved, pinned to a ClubBylaws rule version, presented to FundLedger for verification/unlock, and closed as paid once a posted entry is reported back. Two connected workflows are in scope: (a) the opening `REQ-2026-0718-BUOYS` vendor payment for North Shore Marine LLC of USD 1,284.50 against fund `REGATTA`, action `VENDOR_PAYMENT`, invoice `INV-NSM-0719`, which at `2026-07-20T14:00:00+00:00` has approvals and invoice evidence but **no rule pin and no ledger standing**; and (b) the recovery path where a corrected invoice (USD 1,369.50) exceeds the recorded approval ceilings, driving the case back to approval-needed before a fresh verification and posting.

Scope: the case record, its immutable version history, approval records, the verbatim rule-version pin, advisory rule-line comparison notes, the handoff/presentation record, and read-only ledger observation claims. Explicit exclusions: TreasuryDesk does **not** store bylaws text as a catalog, does **not** decide policy sufficiency, does **not** verify or unlock ledger actions, does **not** post entries, and does **not** compute fund balances.

Source basis: no vendor product exposes a club-bylaws-driven "pin a policy version then unlock one ledger action" contract. The field-level semantics below are therefore grounded in two public accounting APIs — the **QuickBooks Online Accounting API** (`Bill`, `BillPayment`, `Attachable`, `SyncToken` optimistic concurrency, `Request-Id` idempotency; minor-versioned reference docs at Intuit Developer) and the **Modern Treasury API** (Ledger Accounts, Ledger Transactions/Ledger Entries, integer minor units, `Idempotency-Key`; `docs.moderntreasury.com`) — plus the documented time-bounded-authorization pattern of **Stripe Issuing authorizations** (hold valid for a limited window, then expires; Stripe API reference). The bylaws-pin, action-unlock and "approval ceiling" concepts themselves are **simulation adaptations of the club's business workflow**, not endpoints of any of those products. Where I could not verify an exact field name or path from public documentation, it is flagged.

3. **Entities**

**TreasuryRequest (case)** — the atomic unit of work; owned solely by TreasuryDesk.
- `case_reference` — the common business key, unique across the desk, immutable, supplied by the operator or issued by the desk on creation; the opening value `REQ-2026-0718-BUOYS` is fixed by shared facts. It is *not* a database key (shared brief).
- `requester` — name + requester role (e.g. `REGATTA_CHAIR`, Dana Whitcomb); `recorded_at` (timestamp with explicit offset, `America/New_York` local rendering).
- `request_date` — local date (2026-07-20 for the opening case); used as the governing-date input to ClubBylaws and to pin validity.
- `fund_code` — exact uppercase business code from the shared closed set (`GENERAL`, `REGATTA`, `EQUIPMENT`).
- `action_code` — exact uppercase business code (`VENDOR_PAYMENT`, `MEMBER_REIMBURSEMENT`, `FUND_TRANSFER`).
- `payee` — `name` (required, e.g. "North Shore Marine LLC"), optional stored vendor reference, optional address/e-mail. In QuickBooks Online a `Vendor.DisplayName` is unique per company and referenced by `VendorRef {value,name}` on the bill — the same discipline (one payee record per display name, referenced not re-typed) is a reasonable local adaptation, optional to Draft.
- `currency` — `USD` only (fixed by shared facts). Store amounts as decimal strings/decimals with exactly 2 fraction digits.
- `lines` — itemized expense lines, at least one: `{category_code, description, service_period?, amount}`. `category_code` comes from the desk's local expense-category lookup (recording taxonomy only, not an eligibility catalog). The opening case has two lines whose category codes are `BUOY_RENTAL` and `SAFETY_BOAT_FUEL` (fixed); their individual amounts are **not** fixed by shared facts — a representative split such as 940.00 + 344.50 is a local fixture choice for Draft, total fixed at **1,284.50**.
- `amount_total` — equals the exact sum of `lines[].amount`; treated as derived/read-only, mirroring QuickBooks Online's `Bill.TotalAmt`, which the service computes from line amounts rather than accepting from the client.
- `invoice_evidence` — the vendor document attached to the case: `{kind: INVOICE|RECEIPT|NOTE, document_number (e.g. INV-NSM-0719), document_date, received_at, evidence_ref}`. `document_number` is what makes an invoice "itemized" verifiable; the QBO analogue is `Bill.DocNumber` with `Attachable`/`AttachableRef` for the file, so an evidence reference of `{file_name, content_type, ref}` is source-shaped (do not invent a file-upload API).
- `case_version` — monotonically increasing; every correction creates a new immutable version and retains the prior one; a version carries the fact fingerprint used for pinning and presentation.
- `standing` — the business progression of the case, described in prose in State & Rules and named by Draft.
Relationships: 1 case → 0..n ApprovalRecord, 0..1 active RulePin (plus superseded pins), 0..n PresentationRecord, 0..n LedgerObservation, 0..n RuleCheckNote, 1..n case versions.

**ApprovalRecord** — an officer's recorded approval of a specific case amount. Fields: `approval_id`, `case_reference`, `role_code` (from the officer-role lookup), `approver_name`, `decided_at` (timestamp with offset), `approved_amount` + `currency` (the **ceiling** the officer approved), `note`, `status` (`ACTIVE` / `WITHDRAWN`), `withdrawn_at`, `withdrawal_reason`, `recorded_by`. Content is append-only: withdrawal is a status transition, never an edit or delete (consistent with the ecosystem rule that no member edits another's evidence and with QBO's `SyncToken`/stale-object discipline against silent overwrites). The shared correction scenario states that approvals "still cover only USD 1,284.50", which grounds the ceiling field: an approval of 1,284.50 does **not** cover a 1,369.50 case.

**RulePin** — the treasurer's snapshot of the single ClubBylaws rule version governing this case.
Fields: `pin_id`, `case_reference`, `case_version`, `rule_reference` (the ClubBylaws-issued identifier/version label, e.g. a version id plus effective window, exactly as returned), `effective_from` / `effective_to` (local dates; `effective_to` nullable = open-ended), `requirement_lines` — an ordered array of `{line_id, text}` stored **verbatim**, never paraphrased, summarized or re-thresholded; `resolved_at` (the time ClubBylaws resolved it, a caller-supplied claim), `pinned_at`, `pinned_by`, `source: "ClubBylaws"`, `fingerprint` of the facts submitted for resolution (`request_date`, `fund_code`, `action_code`, `amount_total`, `category_codes`), `status` (`ACTIVE` / `SUPERSEDED`), `supersedes_pin_id`, `superseded_reason`. TreasuryDesk keeps **no rule catalog and no threshold constants** — only pins.

**RuleCheckNote** — the treasurer's advisory comparison of case evidence to each pinned requirement line: `{line_id, outcome: MET|NOT_MET|UNDETERMINED, note, evidence_refs, recorded_by, recorded_at}`. Advisory only: it never changes authorization state and FundLedger performs its own verification (shared brief).

**PresentationRecord** — the auditable handoff attempt to FundLedger for one case version: `case_reference`, `case_version`, the packet actually presented (rule_reference, payee name, amount, fund_code, action_code, approval ids, invoice document_number), the readiness outcome (`READY` / `REFUSED` + reason codes), `presented_at`, `presented_by`. A refusal is returned atomically and does not move the case forward.

**LedgerObservation** — TreasuryDesk's record of what FundLedger reported. Explicitly a **claim**, never authoritative ledger state; fields: `observation_id`, `case_reference`, `case_version`, `kind` (`VERIFICATION_ACCEPTED` | `VERIFICATION_REFUSED` | `UNLOCK_CLOSED` | `EXECUTION_POSTED`), `source: "FundLedger"`, `observed_at`, `recorded_by`, and kind-specific values — unlock `{unlock_reference, expires_at, verified_at, echoed_fingerprint}`, refusal `{reason_codes[], reason_text}`, closure `{unlock_reference, closure: EXPIRED|REVOKED, closed_at, reason}`, execution `{ledger_entry_reference, posted_amount, currency, executed_at, fund_code, direction, available_balance_after?}`. Observations are append-only; a corrected standing is a **new** observation that supersedes the prior one with a reason, not an edit (immutable-source-evidence discipline).

4. **Tools**
Operation names/signatures/envelopes are Draft's; the required capabilities, inputs, effects and refusals follow.

- **Open a request.** Required: requester name and role, `request_date`, `fund_code`, `action_code`, payee name, at least one itemized line with category code + description + amount, invoice `document_number` + `document_date`, plus an optional operator-supplied `case_reference` (otherwise issued by the desk in the same `REQ-` shape as the opening case). Effects: creates version 1 with invoice evidence and no approvals; validates codes against the shared lookups, USD-only currency, and `amount_total = Σ lines`. Atomic refusals: unknown fund/action/category code; empty or non-positive line; total mismatch; malformed/missing document number; `case_reference` already used; the same payee + invoice `document_number` already cited by a non-withdrawn case (QBO-style duplicate-document refusal, e.g. its duplicate `DocNumber` validation). Retry with the same idempotency token returns the existing case rather than a second one (QBO `Request-Id` / Modern Treasury `Idempotency-Key` analogue).
- **Record an approval.** Required: `case_reference`, `role_code`, `approver_name`, `decided_at`, `approved_amount` (+ USD). Effect: appends an `ACTIVE` approval and recomputes readiness. Refusals: case withdrawn or already posted; role not in the officer lookup; `approved_amount` ≤ 0 or not 2-dp USD; `decided_at` later than the environment current time; case not found.
- **Withdraw an approval.** Required: `case_reference`, `approval_id`, `withdrawn_at`, reason. Effect: status → `WITHDRAWN` (record retained), readiness recomputed downward, any unlock claim now covering a fingerprint that includes that approval is marked stale and must be re-verified. Refusal: approval already withdrawn; case already posted.
- **Correct / supersede case facts.** Required: `case_reference`, expected `case_version` (optimistic concurrency), the corrected fields (lines/amount, payee, invoice number or date, fund/action code, request date, requester attribution), and a reason. Effects: new case version with a change log (`field, old, new, reason, changed_by, changed_at`); prior version retained immutable; readiness recomputed; approvals are **not** rewritten — they simply stop covering the new amount; a pin is marked `SUPERSEDED` only when the facts that determine applicability change (`request_date`, `fund_code`, `action_code`), while amount/category changes keep the pin but require a fresh comparison and a fresh presentation; any prior presentation and unlock claim are stale. Atomic refusals: stale `case_version`; case posted or withdrawn; empty correction.
- **Pin the ClubBylaws rule version.** Required: `case_reference`, expected `case_version`, `rule_reference`, `effective_from`, optional `effective_to`, `requirement_lines[]` with text as returned, `resolved_at`, `source`. Effects: stores the verbatim pin with its fingerprint and marks the case policy-resolved. Atomic refusals: `requirement_lines` empty or blank; `request_date` outside `[effective_from, effective_to]` (an inconsistent claim — refuse rather than store it); case version stale; case withdrawn or posted; the pin conflicts with an already-active pin for the same version (must be superseded explicitly). Re-pinning a corrected/retired rule version is the supported replacement path and preserves history.
- **Record rule-line comparison (advisory).** Required: `case_reference`, `pin_id`, per-line outcomes with notes. Effect: appends notes only; no status change, no authorization, no unlock.
- **Present the case to FundLedger.** Required: `case_reference`, expected `case_version`, optional note. Effect: runs the handoff-readiness check (State & Rules R6), records a `PresentationRecord` with the exact packet and fingerprint, and returns those handoff fields so the bookkeeper receives the same case reference, rule reference, payee, amount, fund code, action code and approvals. Refusal: atomic, listing every unmet condition, no packet emitted, case standing unchanged.
- **Record FundLedger verification outcome.** Required: `case_reference`, `case_version`, outcome, and for acceptance `unlock_reference` + `expires_at` + the echoed fingerprint; for refusal, reason codes/text. Atomic refusals: no presentation exists for that case version; the echoed fingerprint does not match the current case facts (an unlock for stale facts cannot be recorded as covering the case); `observed_at` earlier than the presentation time; case withdrawn.
- **Record posted execution.** Required: `case_reference`, `ledger_entry_reference`, `posted_amount` + currency, `executed_at`, optional `available_balance_after`. Effects: case reaches paid/closed with the ledger reference shown (shared observable outcome). Atomic refusals: no `ACTIVE` unlock claim, or `executed_at` outside the unlock validity window; `posted_amount` ≠ current case amount; wrong currency or fund; duplicate `ledger_entry_reference`; `executed_at` before the presentation record.
- **Record unlock closure.** Required: `case_reference`, `unlock_reference`, closure (`EXPIRED` | `REVOKED`), `closed_at`, reason. Effect: clears the unlock claim; the case returns to "must be verified again" (shared brief) and, where the refusal/expiry was caused by withdrawn approvals, to approval-needed.
- **Withdraw the case.** Required: `case_reference`, expected `case_version`, `withdrawn_at`, reason. Effect: standing → withdrawn; blocks further approvals, pins and presentations; records that any outstanding FundLedger unlock must be revoked by FundLedger. Refusal: an execution-posted observation exists — posted facts are frozen; recovery is a FundLedger reversal plus a new case, not an edit.
- **Read one case by reference (and, if needed, one narrow filtered search).** Required input: `case_reference`; the read returns the case, its versions, approvals, active pin, presentation records, observations and the computed readiness with reasons. Any search must be scoped (e.g. by `fund_code` or payee plus a bounded date range) — no unscoped listings.

5. **State & Rules**
R1 **Identity and concurrency.** `case_reference` is the sole cross-member business key; writes that name a case must carry the expected `case_version` and are refused if stale. This mirrors QuickBooks Online's `SyncToken` requirement on update and its stale-object error behavior (Intuit `Fault` with a stale-object code, commonly 5010) — a documented refusal shape, adapted locally. *[QBO reference; local adaptation]*

R2 **Amount integrity.** `amount_total` is always the exact sum of itemized lines, in USD, 2 dp; the operator supplies lines, not a total that can disagree with them (QBO computes `Bill.TotalAmt` from `Line[].Amount`). No rounding is applied when comparing a case amount to an approval ceiling or to a reported posted amount. *[QBO reference; local rule]*

R3 **Approval evidence.** Approvals are append-only records of role + named officer + decision time + approved **ceiling**. Coverage is reported, never judged: TreasuryDesk shows which approvals are active, their roles and ceilings, and whether the ceilings reach the current case amount — it explicitly cannot say whether the current bylaws require more than the two recorded approvals (shared brief, step 1). TreasuryDesk therefore never states "policy satisfied"; that judgement is FundLedger's, using ClubBylaws' meaning.

R4 **Policy ownership.** Thresholds, eligible categories and restricted-fund conditions exist only inside pinned `requirement_lines`. TreasuryDesk may not hard-code "over USD 1,000 needs two approvals", may not classify a fund as restricted, and may not edit or paraphrase rule text. A missing pin is a hard block on presentation. *[Shared brief; ecosystem responsibility split]*

R5 **Pin validity and replacement.** A pin is valid for a case whose `request_date` falls inside `[effective_from, effective_to]` and whose `fund_code`/`action_code` match the fingerprint submitted for resolution. Amount or category changes keep the pin but require a fresh advisory comparison and a fresh presentation; a change of `request_date`, `fund_code` or `action_code` supersedes it and requires re-resolution with ClubBylaws. If the secretary later issues a corrected or retired version, the desk supersedes the pin with a new pin and a reason, keeping the old text in history — immutable evidence is replaced, never mutated. *[Simulation choice; grounded in versioned-policy practice, no vendor API]*

R6 **Two readiness levels, both computed and explainable.**
- *Policy-check ready*: case not withdrawn, at least one invoice evidence with a `document_number`, itemized lines summing to the total, and at least one active approval. This is what the treasurer sees at opening for `REQ-2026-0718-BUOYS`.
- *Ledger-handoff ready*: the above **plus** an `ACTIVE` pin covering `request_date` with no superseded status, active approval ceilings covering the full current amount, and no posted execution.
Both are computed only from TreasuryDesk's own records; both return the unmet-reason list on failure and change nothing on refusal.

R7 **Ledger standing is a claim with scope.** Every FundLedger value is stored with `source`, `observed_at` and the fingerprint it was verified against. TreasuryDesk refuses to record an acceptance whose echoed fingerprint differs from current case facts, refuses a posted amount or payee that differs from the current case, and refuses an execution timestamp before presentation or at/after `expires_at`. Unlock validity is the half-open interval `[verified_at, expires_at)`; the **duration** of the unlock window is FundLedger-owned and not fixed here. Once expired or revoked, the action cannot execute and the case must be verified again (shared brief). The time-bounded-then-expire pattern is the documented Stripe Issuing authorization behavior (hold valid for a defined window, then expires); the specific duration is a local/peer choice. *[Brief + Stripe reference as pattern analogue]*

R8 **Correction and terminal paths.** Three distinct recoveries, not one mutation:
1. *Invoice corrected before posting* (USD 1,284.50 → 1,369.50 with unchanged approvals): correction supersedes the case version; existing approvals remain active but their ceilings no longer cover the amount; standing becomes approval-needed; the treasurer records revised Commodore and Treasurer approvals for the higher amount; then a fresh presentation, fresh verification and fresh unlock precede the posting (shared brief, "If the invoice changes").
2. *Approval withdrawn or case withdrawn before execution*: FundLedger revokes; TreasuryDesk records the revocation claim and shows the case as unverified/withdrawn.
3. *Posted in error / wrong payee*: the paid case is frozen; a reversal is FundLedger's record and the treasurer opens a **new** case rather than dispatching a known-wrong original.

R9 **Temporal rules.** All dates/times are `America/New_York` local (EDT, UTC−4) with an explicit offset on timestamps; `initial_time` is exactly `2026-07-20T14:00:00+00:00` (10:00 local). Decisions and observations dated after the current time are refused. If a fund/action/date change crosses a pin's effective window boundary, the pin must be re-resolved rather than stretched. Whether the bylaws' "payment within 30 days" counts from the service period (18–19 July 2026) or the invoice date is **ClubBylaws' meaning, unresolved here** — TreasuryDesk records `request_date`, service period and invoice date and stores the comparison outcome without choosing the anchor; it must not invent a rule.

R10 **No login, caller assertions bounded.** There is no sign-in and no session; each write carries a `recorded_by` operator name (the treasurer by default) purely as attribution. A caller may not assert a fact that contradicts known local events: e.g. an execution referencing a case version that was never presented, an unlock predating the presentation, or an approval for a case that is already withdrawn.

R11 **Opening fixture (fixed).** At `2026-07-20T14:00:00+00:00`: `REQ-2026-0718-BUOYS` exists as the current version, requester Dana Whitcomb (`REGATTA_CHAIR`), `request_date` 2026-07-20, payee North Shore Marine LLC, USD 1,284.50, `fund_code` `REGATTA`, `action_code` `VENDOR_PAYMENT`, invoice `INV-NSM-0719`, categories `BUOY_RENTAL` + `SAFETY_BOAT_FUEL`, two **active** approvals (`COMMODORE`, `TREASURER`) each with an approved ceiling of USD 1,284.50; **no** rule pin, **no** presentation record, **no** ledger observation, and therefore no ledger reference anywhere in the desk. Nothing later (an unlock, an entry, a refusal, a corrected invoice) may be pre-seeded.

6. **Reference Data**
Required so the operator can record a case without free-form drift. All are small, static local lookups except payees.

| Table | Entries (representative) | Needed by |
|---|---|---|
| Fund codes (shared closed set, exactly these three) | `GENERAL`, `REGATTA`, `EQUIPMENT` | case creation, readiness, handoff packet. Do **not** add a local "restricted" flag — restriction is ClubBylaws' meaning (R4) |
| Action codes (shared closed set) | `VENDOR_PAYMENT`, `MEMBER_REIMBURSEMENT`, `FUND_TRANSFER` | case creation, pin fingerprint, handoff packet |
| Expense categories (local recording taxonomy; not an eligibility catalog) | `BUOY_RENTAL`, `SAFETY_BOAT_FUEL`, `REGATTA_ENTRY_FEE`, `OFFICIALS_FEES`, `EQUIPMENT_MAINTENANCE`, `BOAT_STORAGE`, `COACHING`, `INSURANCE` | itemized lines; eligibility is judged from pinned rule text only |
| Officer roles (local club roster roles) | `COMMODORE`, `VICE_COMMODORE`, `TREASURER`, `SECRETARY`, `REAR_COMMODORE` | `role_code` on approvals. Whether a role counts as an "officer" for a bylaw line is ClubBylaws' meaning |
| Requester roles (descriptive) | `REGATTA_CHAIR`, `MEMBER`, `COACH`, `COMMODORE` | case attribution only |
| Payee records (mutable business records, not a closed catalog) | `North Shore Marine LLC` (opening); other payees created as requests arrive | payee reference on the case; FundLedger verifies the payee it is given — the seed list is **not** an eligibility list |

Not present in TreasuryDesk, by design: rule versions/thresholds (ClubBylaws owns them; only pinned snapshots exist), ledger accounts and balances (FundLedger owns them; only reported claims exist), unlock/expiry policy (FundLedger owns it).

7. **Response Examples**
TreasuryDesk is a simulator console; its own record/list/error JSON, pagination and envelope are Draft's to design. The shapes below are **external source evidence** for the field semantics used above — they are from different products and must not be blended into one "vendor API".

*QuickBooks Online `Bill` read (Intuit Accounting API, minor-versioned). Consequential: `TotalAmt`/`Balance` service-computed and read-only; `SyncToken` is the concurrency token; line amounts are per-line, `DetailType` selects the detail object:*
```json
{ "Bill": {
    "Id": "147", "SyncToken": "0", "DocNumber": "INV-NSM-0719",
    "TxnDate": "2026-07-20", "DueDate": "2026-08-19",
    "CurrencyRef": { "value": "USD", "name": "United States Dollar" },
    "VendorRef": { "value": "56", "name": "North Shore Marine LLC" },
    "Line": [
      { "Id": "1", "Amount": 940.00, "DetailType": "AccountBasedExpenseLineDetail",
        "Description": "Buoy rentals 18-19 Jul 2026",
        "AccountBasedExpenseLineDetail": { "AccountRef": { "value": "62", "name": "Regatta Expense" },
                                           "ClassRef": { "value": "3000000000000002", "name": "REGATTA" } } },
      { "Id": "2", "Amount": 344.50, "DetailType": "AccountBasedExpenseLineDetail",
        "Description": "Safety-boat fuel 18-19 Jul 2026",
        "AccountBasedExpenseLineDetail": { "AccountRef": { "value": "62", "name": "Regatta Expense" } } }
    ],
    "TotalAmt": 1284.50, "Balance": 1284.50, "LinkedTxn": [],
    "MetaData": { "CreateTime": "2026-07-20T09:58:11-07:00", "LastUpdatedTime": "2026-07-20T09:58:11-07:00" }
  }, "time": "2026-07-20T06:00:00.000-07:00" }
```
*(Line split and account names are illustrative; in QBO `ClassRef`/`LocationRef` are the documented dimension mechanism that a club would misuse for fund tracking — cited only as evidence that fund codes are a dimension, not a QBO field named "fund".)*

*QuickBooks validation fault (documented error envelope; codes hedged — 5010 stale object, duplicate-name and duplicate-document codes vary by endpoint):*
```json
{ "Fault": { "Error": [ { "Message": "Stale Object Error", "Detail": "You are attempting to update an object that you have not read.",
                          "code": "5010", "element": "" } ], "type": "ValidationFault" },
  "time": "2026-07-20T06:00:00.000-07:00" }
```

*Modern Treasury ledger account and posted ledger transaction (amounts are integers in minor units; account carries three balances and a normal balance; entries use `direction` credit/debit). Exact wrapper field names for balances vary by API version — treat `available`/`pending`/`posted` naming as **uncertain**:*
```json
{ "id": "la_1XyZ", "object": "ledger_account", "name": "REGATTA",
  "normal_balance": "debit", "currency": "USD", "lock_version": 3,
  "balances": { "available": { "amount": 421050, "currency": "USD" },
                "pending":   { "amount": 0,      "currency": "USD" },
                "posted":    { "amount": 421050, "currency": "USD" } } }
```
```json
{ "id": "lt_9AbC", "object": "ledger_transaction", "status": "posted",
  "external_id": "REQ-2026-0718-BUOYS",
  "ledger_entries": [
    { "id": "le_1", "object": "ledger_entry", "amount": 128450, "direction": "credit",
      "ledger_account_id": "la_1XyZ", "lock_version": 1 } ] }
```

Unverified/left to the peer contract: FundLedger's own unlock object fields, its expiry duration, and its verification-refusal envelope. TreasuryDesk must therefore store reported values generically (reference strings, decimal + reported unit, timestamps) rather than assume a vendor schema, and must never emit a Modern Treasury- or QuickBooks-shaped payload as if it were the peer's API.