**Evidence basis (no live web access this run):** facts below are drawn from my knowledge of published vendor documentation — the **QuickBooks Online Accounting API reference** (Vendor entity, "Vendor" and "Delete an entity / deactivate" topics, error codes 6240 and 5010), the **Bill.com v3 API reference** (`Payees` and `Payee Bank Accounts` resources), and the **NACHA Operating Rules** plus **Regulation E, 12 CFR 1005.10** for consumer recurring-debit authorization. No verbatim response body could be captured offline; anything below marked *unverified* must be confirmed against the live reference before Code hard-codes it. No single public API covers PayeeBook's whole local record, so PayeeBook's contract is an **adaptation**: two documented resources inform distinct aspects and are cited separately, never presented as one vendor's endpoint set.

---

## 1. Direction

**PayeeBook** — the household treasurer's payee directory for the Maplewood household: it establishes the stable payee reference that BillDesk attaches bills to and PayQueue ties recurring instructions to, and it is the only place the biller account number, default funding account and autopay authorization are owned and corrected. It fills the ecosystem's missing upstream identity gap: without a payee reference, neither the July bill nor the recurring instruction can be created.

## 2. Overview

One signed-in operator (the household treasurer) maintains billers for one household in Maplewood, Minnesota, working in America/Chicago on Monday 20 July 2026, 09:00 CDT (14:00Z), budget period 2026-07-01 → 2026-07-31, all amounts USD. Two connected workflows:

1. **Establish a payee and hand its reference downstream.** Add Northline Electric with biller account number and default funding account (checking ending 2210) → obtain payee reference → BillDesk records the July bill (USD 142.80, due 2026-07-28) against it → PayQueue creates the monthly instruction citing the same reference and account.
2. **Maintain the payee without breaking citations.** Correct the biller account number or display name after the reference has already been cited, change the default funding account for future payments, grant or revoke an autopay authorization with an optional maximum amount, and archive/restore a biller while every prior value and the original reference stay readable.

**Scope/exclusions (state once):** payee identity, biller account number, funding-account selection and autopay authorization only. PayeeBook holds **no bill amounts or due dates** (BillDesk), **no schedule, pending/released state or payment reference** (PayQueue), **no cleared bank transactions or reconciliation** (AccountLedger), **no card transactions, statements or disputes** (CardBook/CardGuard). It does not send, schedule or settle payments, does not compute due dates, and does not store bank routing/account credentials — the biller account number is a merchant account identifier (a utility account number), not payment credentials.

**Source basis and its limits.** Two documented resources inform the local record, cited for different aspects:

- **QuickBooks Online `Vendor`** — a stable `Id`, a required unique `DisplayName`, `AcctNum` ("name or number of the vendor's account"), `Active` boolean used instead of deletion, `SyncToken` optimistic concurrency with a *stale object* refusal (error 5010), and a *duplicate name* refusal (error 6240). QBO refuses to delete a vendor that is referenced by transactions and expects deactivation instead. This is the closest documented analogue to "biller account number + unique identity + archive instead of delete".
- **Bill.com v3 `Payee`** — a payee `id` that bills and payments cite, an `autoPay` sub-object (`enabled` plus a maximum amount), an `archived` flag, `paymentMethods`, and `createdTime`/`updatedTime`. This is the closest documented analogue to "the stable payee reference downstream payment records cite, plus an autopay enrollment with a cap".
- **NACHA Operating Rules / Regulation E 12 CFR 1005.10** — a consumer recurring-debit authorization must be obtained from the account holder and must be revocable; revocation stops *future* debits but cannot unmake a debit already originated. This is a regulation, not a vendor API fact, and it grounds the autopay permission as a dated, revocable authorization with a retained history.

**Unresolved / unverified:** Bill.com's exact enum spellings for payee type and payment-method type, the update verb (`PATCH` vs `PUT`) on `/v3/payees/{payeeId}`, and the exact `autoPay` max-amount type (string decimal vs number). QBO `Vendor` has no funding-account or autopay field, so the default-funding-account concept is a **PayeeBook local addition** required by the ecosystem brief, not a vendor field. Do not present any of these as a verified vendor field without re-checking.

## 3. Entities

### Payee (primary record; the thing whose reference is cited)
Purpose: one biller the household pays, addressed to one biller account. Ownership: PayeeBook owns identity, biller account number, default funding account and status; it owns nothing about amounts, dates or schedules.

| Field | Type / constraint | Basis |
|---|---|---|
| `payee_reference` | string, stable, immutable, unique, never reissued | QBO `Id` / Bill.com `id` semantics: the identifier downstream records carry |
| `display_name` | string, required, non-blank, unique per normalized form | QBO `DisplayName` required + unique (error 6240 on duplicate) |
| `payee_type` | closed catalog, e.g. `UTILITY`, `MUNICIPAL`, `INSURANCE`, `LOAN`, `OTHER` | **local catalog**; Bill.com's `payeeType` values unverified, do not copy them |
| `biller_account_number` | string, required, printed as stored; unique together with normalized `display_name` | QBO `AcctNum` analogue; a merchant account number, not bank credentials |
| `biller_account_status` | `ACTIVE` / `RETIRED` | local; supports a closed/transferred utility account without deleting the payee |
| `default_funding_account_reference` | string, must exist in the funding-account catalog, `ACTIVE` | **local addition** required by the brief; no QBO/Bill.com equivalent |
| `contact_email`, `contact_phone` | string, nullable | QBO `PrimaryEmailAddr`, `PrimaryPhone`; Bill.com `email` |
| `mailing_address` | structured, nullable | QBO `BillAddr` |
| `status` | `ACTIVE` / `ARCHIVED` | QBO `Active`, Bill.com `archived` |
| `revision` | integer, monotonic; the optimistic-concurrency token callers echo | QBO `SyncToken` analogue (stale write refused) |
| `autopay_permission_reference` | nullable; current permission only | derived from the AutopayPermission record |
| `created_at`, `updated_at` | instant, UTC, rendered America/Chicago | Bill.com `createdTime`/`updatedTime` |
| `archived_at`, `archive_reason_code`, `archive_note` | nullable | local |

Relationships: one Payee has zero-or-more PayeeRevision records and zero-or-more (usually zero-or-one current) AutopayPermission records. A second biller account at the same utility is a **second Payee record** (local choice; keeps `biller_account_number` single-valued and the downstream citation unambiguous).

### AutopayPermission (dated, revocable authorization)
Purpose: records that the household authorized this biller to be paid automatically from the default funding account, with an optional cap. Fields: `permission_reference` (stable), `payee_reference`, `status` (`ENROLLED` / `REVOKED`), `max_amount` (USD decimal, **nullable = no cap**; a cap is a ceiling on a single payment, not a monthly total), `effective_from` (date, America/Chicago), `authorization_reference` (free-text evidence of the household's authorization, e.g. the biller's autopay confirmation number), `enrolled_at`, `revoked_at`, `revoke_reason_code`, `revoke_note`, `recorded_by`. Basis: Bill.com `autoPay {enabled, maxAmount}` for the shape; NACHA/Reg E for the requirement that it be authorization-based and revocable. Local: the version history, cap semantics and evidence reference.

### PayeeRevision (append-only retained-prior-values trail)
Purpose: makes every correction explainable on readback so a downstream record citing an older value can be reconciled. Fields: `revision_reference`, `payee_reference`, `changed_fields` (list), `prior_values` (object of the same field names), `new_values`, `reason_code`, `reason_note`, `changed_at`, `changed_by`, `supersedes_revision_reference`. Basis: QBO's expectation that entity changes are auditable and concurrency-checked; the retained-prior-values shape is local.

### FundingAccount (reference data, not a workflow record)
Read-only catalog of accounts the household may pay from: `funding_account_reference`, `label`, `account_type` (`CHECKING`), `last4` (`2210`), `currency` (`USD`), `status` (`ACTIVE`). PayeeBook does **not** open, close, verify or hold balances for funding accounts; the catalog is fixed reference data.

## 4. Tools

Source operations cited where a documented analogue exists; local names/signatures/envelopes are left to Draft.

| Capability | Source analogue | Inputs / effects / refusals |
|---|---|---|
| Read catalogs and clock | QBO/Bill.com `get` on reference endpoints | Returns closed catalogs (`payee_type`, `reason_code`, `funding_accounts`, `status`) and the current instant rendered in America/Chicago. No parameters. |
| **Add payee** (core) | `POST /v3/payees`; QBO `Vendor` create | Requires `display_name`, `biller_account_number`, `default_funding_account_reference`; accepts `payee_type`, contact fields, address. Returns the **new `payee_reference`** and `revision`. Refuses: blank/missing required fields; unknown or inactive funding account; duplicate `display_name` + `biller_account_number` (name the existing `payee_reference` in the refusal — QBO 6240 analogue). Autopay is *not* set here; see grant. |
| Get payee (readback) | `GET /v3/payees/{payeeId}`; QBO `Vendor` read | By `payee_reference`. Returns identity, biller account number and status, default funding account, status/archive facts, current autopay permission summary, `revision`, timestamps. This is what BillDesk/PayQueue read to confirm a cited reference. |
| List / search payees | `GET /v3/payees` (paged); QBO `Vendor` query | Filters: name fragment, `biller_account_number`, `status`, `payee_type`, funding account; paged. Must be able to answer "does Northline Electric exist yet?" with an empty result at opening. |
| Check payee reference (downstream validation) | local | By `payee_reference`: returns `found`, `status`, `usable_for_new_bills` (false when `ARCHIVED` or when `biller_account_status = RETIRED`), and the current biller account number. Gives a peer a single cheap validity read without exposing the whole record. |
| Correct payee details | `PATCH`/`PUT /v3/payees/{payeeId}` (verb unverified); QBO sparse `Vendor` update | Corrects `display_name`, contact fields, address, `payee_type`, `biller_account_status`. Requires `reason_code` + `reason_note` and the caller's `revision`. **Never changes `payee_reference`.** Refuses on stale `revision` (QBO 5010 analogue) and on a name collision. |
| Correct biller account number | QBO `AcctNum` update | Changes `biller_account_number` only, with reason and `revision`. Prior number retained in a PayeeRevision. Explicitly a *future* fact: bills already recorded downstream keep the number they captured, and PayeeBook must not claim to rewrite them. |
| Change default funding account | local addition | Sets `default_funding_account_reference` to an `ACTIVE` catalog account, with reason and `revision`. Future payments only; instructions PayQueue already holds keep the account they captured. |
| Grant autopay permission | Bill.com `autoPay.enabled` + max amount | Requires an `ACTIVE` payee, `authorization_reference`, `effective_from`, optional `max_amount` (USD, > 0, nullable). Refuses when a permission is already `ENROLLED` (revoke first), when `effective_from` precedes the recorded authorization, and — local choice — when `contact_email` is empty (a biller-side autopay confirmation needs a delivery address). Returns `permission_reference`. |
| Revoke autopay permission | Bill.com `autoPay.enabled = false` | Sets `REVOKED` with `revoked_at`, `revoke_reason_code`, note. Takes effect for future automatic payments only; it does not recall anything already released. Idempotent-safe: revoking a revoked permission is refused as already revoked rather than silently re-dated. |
| List permission history | local | Permission versions and their enroll/revoke events for one payee, so a revocation and a re-grant are distinguishable. |
| Archive payee | QBO deactivate (`Active = false`) instead of delete | Requires a reason. **Refused while an `ENROLLED` autopay permission exists** (revoke first). Archived payees remain readable by `payee_reference` and remain listable with `status = ARCHIVED`. PayeeBook never hard-deletes a payee that has been cited. |
| Restore payee | QBO reactivate | Returns `status` to `ACTIVE`, retaining the archive and restore events. Refuses when the funding account is no longer `ACTIVE`. |
| List revisions | local | Append-only change history for one payee, oldest-first, with prior and new values and the reason. |

Deliberately omitted: bank-account/credential storage, payment-method enrollment, delete-payee, bulk import, and any bill/schedule read — those belong to peers or are out of scope.

## 5. State & Rules

**Identity and citation (grounded in QBO `Id`/Bill.com `id` practice; local rules labelled).**
- `payee_reference` is allocated once at add-payee and is **immutable for the life of the record**. Corrections, archive and restore never re-issue it. BillDesk's bill reference and PayQueue's instruction reference cite this value, so a re-issued reference would orphan them.
- `display_name` uniqueness is enforced on the normalized form (trim, collapse whitespace, case-insensitive). A duplicate name alone is refused as a likely duplicate; duplicate *name plus biller account number* is refused outright. *(QBO error 6240 analogue; QBO enforces name uniqueness alone — the looser name-only rule is a simulator choice.)*
- Concurrency: every mutating call echoes the `revision` the caller read. A stale revision is refused with the current `revision` and current values so the treasurer re-reads. *(QBO 5010 stale-object analogue; no silent last-write-wins.)*
- Corrections are **append-only supersession**: prior values are retained in a PayeeRevision; the payee record shows only current values. There is no destructive edit and no "delete".

**Archival instead of deletion (grounded: QBO refuses to delete a referenced vendor and expects deactivation).**
- A payee that has been cited is never removed; `archive_payee` sets `status = ARCHIVED`, `archived_at`, reason. `get_payee` and `check_payee_reference` still resolve the reference; `check_payee_reference` reports `usable_for_new_bills = false`.
- Archive is refused while an autopay permission is `ENROLLED` — the household must revoke first, so the record never shows "autopay on, payee archived". *(Local rule; neither source product enforces it, but it keeps the state machine honest.)*
- Restore is the terminal-reversal path for a mistaken archive; it keeps both events.

**Autopay permission (Bill.com shape; NACHA / Reg E 12 CFR 1005.10 basis for the permission semantics).**
- A permission is a dated authorization, not a toggle: `effective_from` is a date in America/Chicago, and the enrolled record carries the evidence reference for the household's authorization. *(Reg E: the consumer's authorization for preauthorized recurring debits must be obtained and be revocable.)*
- Only one `ENROLLED` permission per payee. Revoking then re-granting creates a new `permission_reference`; the old one stays readable as `REVOKED`.
- `max_amount` is nullable (no cap) and, when set, is a **per-payment ceiling in USD**, not a monthly total. A payment above the cap is not "autopay"; that decision belongs to PayQueue, and PayeeBook states only the ceiling.
- Revocation stops future automatic payments and cannot unwind one already released. *(Reg E/NACHA: revocation binds future debits; PayeeBook has no recall power and must not imply one.)*
- A permission is bound to the payee, not to a funding account: changing the default funding account does **not** revoke autopay, but the change is recorded in the revision trail so the change of account is attributable.

**Temporal rules.** `current_time` for every member is 2026-07-20T14:00:00Z (09:00 CDT). All `*_at` fields are instants stored in UTC and rendered America/Chicago in responses; all `*_on` fields are calendar dates in America/Chicago. `effective_from` may be today or a future date; a date before the recorded authorization is refused. No clock skew, no future-event tolerance.

**Opening state (fixed by shared facts).** No Northline Electric payee exists; therefore no payee reference, autopay permission, bill, instruction, pending payment, cleared debit or dispute exists. PayeeBook may open with an **empty payee directory** — recommended, because it makes "add a payee and get a reference" the first observable act. The funding-account catalog is seeded (it is reference data, not a record). Any seeded example billers beyond that must not include Northline Electric and must not imply bills or schedules.

**Correction coverage / known-wrong inputs.** Wrong biller account number (mis-keyed digits), wrong display name (duplicate or misspelled), wrong default funding account, and a mistakenly archived payee are all correctable through the append-only paths above. A permission enrolled by mistake is revoked, not edited in place. PayeeBook cannot repair a wrong *bill amount* (BillDesk) or a wrong *scheduled amount* (PayQueue); it only supplies corrected payee facts and states that downstream must re-read them.

**Peer obligations.** None imposed on peers beyond the declared handoffs: BillDesk and PayQueue read `payee_reference` + biller account number + default funding account. PayeeBook does not assert what PayQueue does with a changed default funding account; it records the change and leaves already-captured payment facts to PayQueue.

## 6. Reference Data

Needed because add-payee, change-funding-account and grant-autopay all take closed-catalog values; without them the treasurer cannot form a valid input.

**Funding accounts** (read-only; workflow prerequisite for every payee):

| funding_account_reference | label | account_type | last4 | currency | status |
|---|---|---|---|---|---|
| (Draft-assigned, e.g. `FA-CHK-2210`) | Household checking …2210 | CHECKING | 2210 | USD | ACTIVE |

Only the checking account ending 2210 is a bill-pay funding source in this ecosystem's scope. Cards ending 4412 and 9087 are CardBook-owned card accounts, not funding accounts — do **not** add them to this catalog or invent a "pay by card" conversion; a card-funded bill is out of scope for this workflow.

**Payee type** (local catalog; representative values): `UTILITY` (Northline Electric), `MUNICIPAL`, `INSURANCE`, `LOAN`, `OTHER`. Do not reuse Bill.com's `payeeType` strings — their spelling is unverified.

**Payee status:** `ACTIVE`, `ARCHIVED`. **Biller account status:** `ACTIVE`, `RETIRED`. **Permission status:** `ENROLLED`, `REVOKED`.

**Reason codes** (local, closed; each mutation requires one): e.g. `ACCOUNT_NUMBER_CORRECTION`, `NAME_CORRECTION`, `FUNDING_ACCOUNT_CHANGE`, `DUPLICATE_PAYEE`, `BILLER_CLOSED_ACCOUNT`, `AUTOPAY_ENROLLED`, `AUTOPAY_HOUSEHOLD_REQUEST`, `PAYEE_NO_LONGER_USED`, `ARCHIVED_IN_ERROR`. Keep the set small and reuse it across archive/restore/revoke so the revision trail stays filterable.

**Prerequisite data:** none beyond the funding-account catalog. There is no biller master to import and no household entity inside PayeeBook — the household is the single implicit owner.

## 7. Response Examples

**Limitation.** No live documentation fetch was possible this run, so I cannot reproduce a verbatim vendor response body. Do not copy the shapes below as captured source JSON. Local record/list/pagination/error envelopes are Draft's to define.

*Documented source shapes, as recalled (reconstructed, not captured):*

QuickBooks Online `Vendor` (fields I am confident are documented):
```json
{ "Id": "58", "SyncToken": "3", "DisplayName": "Northline Electric",
  "Active": true, "AcctNum": "NL-8842190",
  "PrimaryEmailAddr": { "Address": "billing@northline.example" },
  "PrimaryPhone": { "FreeFormNumber": "651-555-0148" },
  "BillAddr": { "Line1": "…", "City": "Maplewood", "CountrySubDivisionCode": "MN", "PostalCode": "55109" },
  "CurrencyRef": { "value": "USD" },
  "MetaData": { "CreateTime": "…", "LastUpdatedTime": "…" } }
```
Consequential facts from this resource: `DisplayName` is required and unique (duplicate refused, error 6240); `AcctNum` holds the vendor account number; `Active=false` is the deactivation path because a referenced vendor cannot be deleted; `SyncToken` must match on update or the write is refused as stale (error 5010).

Bill.com v3 `Payee` (structure recalled; **field spellings and enums unverified**):
```json
{ "id": "…", "name": "Northline Electric", "email": "…",
  "autoPay": { "enabled": true, "maxAmount": "150.00" },
  "archived": false,
  "paymentMethods": [ { "id": "…", "type": "ACH" } ],
  "createdTime": "…", "updatedTime": "…" }
```
Consequential facts: a payee `id` is what bills and payments cite; `autoPay` carries `enabled` and a maximum amount; `archived` is the retirement flag. The `paymentMethods` array and its `type` enum are out of scope for this member — PayeeBook holds no bank credentials.

**Local record/response envelope** (payee reference, revision, funding-account reference, permission reference, error bodies, list pagination) is unverified and deliberately left to Draft. Keep the consequential local facts in Entities and State & Rules: the stable `payee_reference`, the `revision` concurrency token, `biller_account_number` + its status, `default_funding_account_reference`, `status`/`archived_at`, the nullable `max_amount` on an autopay permission, and the append-only revision trail.