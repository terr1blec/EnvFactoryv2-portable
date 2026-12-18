1. **Direction**
VaultReceipts is the audit-and-controls member of the BankAuthVault sandbox: an append-only, per-case receipt ledger that ingests the mutation receipts the four desks emit, plus read-only telemetry that proves ordering, counts, and the exact terminal state of case CB-2026-0714-08. It fills the gap the four peer sketches leave open — every peer owns an *outbox* of receipts it emits, but no member owns the assembled, non-editable case chain or the counts that make an extra unlock, a second credit, a lingering `Active` grant, or a receipt nobody requested detectable.

2. **Overview**
Operator: the audit-and-controls analyst (or Priya Raman doing a self-check), working read-mostly in one console. One connected workflow: **(a) ingest-and-attest** — each time the identity desk, authorization desk, risk operations, or account operations posts a receipt payload from its own outbox, VaultReceipts validates it against the case's existing chain and appends it, refusing contradictions without writing; **(b) audit read-back** — the analyst reads the ordered chain, the kind counts, the derived grant and release states, and the terminal predicate for the case, then confirms the same account and case scope with nothing extra. Corrections use an append-only supersession of a known-wrong receipt followed by a genuine repost from the originator; a receipt is never edited or deleted.

Grounding: the sandbox is fictional, so the *wire shape* of VaultReceipts is simulator-local. Its semantics are grounded in real append-only audit-log APIs — Okta System Log API (`/api/v1/logs`: `since`/`until`/`filter`, `Link`-header cursor pagination, per-event `uuid`, `published`, `eventType`, `outcome`, `actor`, `target`), AWS CloudTrail `LookupEvents` (immutable `EventId`, `EventTime`, `ReadOnly`, `Resources`, opaque `NextToken`, and denial events recorded with an error code), GitHub's organization audit log (`GET /orgs/{org}/audit-log`, `phrase` filter, `after`/`before`/`order` cursors), Stripe's idempotent-request and Events semantics (`Idempotency-Key` replay returns the original object; a changed body under the same key is a conflict), the IETF `Idempotency-Key` HTTP header draft, and RFC 6962 (Certificate Transparency) `get-sth`/`get-proof-by-hash`/`get-entries` for sequence-numbered, hash-chained, append-only inclusion evidence (`tree_size`, `sha256_root_hash`). These are named from public documentation, not linked.

Scope exclusions: VaultReceipts never verifies a person, issues or revokes a grant, releases or imposes a lock, or moves money; it never fabricates a receipt for an event an originator did not post; it never mutates or deletes an appended receipt; it has no notification, webhook, or export surface.

3. **Entities**

**ReceiptLedgerEntry** — one immutable appended receipt. Owner: VaultReceipts (the content is the originator's payload).
- `ledger_entry_id: string` — assigned at append; stable (analogue: CloudTrail `EventId`, Okta log `uuid`).
- `sequence: int` — per-case, 1-based, contiguous; the ordering evidence (analogue: RFC 6962 `tree_size`, CloudTrail digest-file sequence).
- `case_reference: string` — shared identity `"CB-2026-0714-08"`.
- `account_ending: string` — 4-digit **string** `"4471"` (leading zeros preserved); must equal the case reference's account.
- `kind: enum` — closed set of six: `VerificationRecorded`, `GrantIssued`, `LockReleased`, `LockRelocked`, `CreditApplied`, `GrantRevoked`.
- `source_member: enum` — `VaultIdentity | VaultGrants | VaultRisk | VaultCore`; must be the kind's owning member (§6).
- `source_receipt_reference: string` — the originator's own outbox id (`VerificationReceiptOutbox.receipt_id`, `GrantReceipt.receipt_id`, `RiskReceipt.receipt_reference`, `CreditReceipt.receipt_reference`); idempotency key scoped to `source_member`.
- `occurred_at: string` — ISO-8601 UTC `Z` instant of the business mutation (peer field `occurred_at`/`posted_at`/`emitted_at`). `recorded_at` — append instant = ledger clock. Two distinct fields, because a receipt may arrive after the fact and the gap is itself audit evidence.
- `actor: string` — operator id who performed the business mutation (representative: `priya.raman`; identity and risk desks analogous). Never the audit analyst for a mutating kind.
- `purpose: enum|null` — `DisputeReview | BalanceReview`. Required on `VerificationRecorded`, `GrantIssued`, `GrantRevoked`; `null` on `LockReleased`/`LockRelocked` (locks are account-level, not purpose-level); required `DisputeReview` on `CreditApplied`.
- Kind-specific facts, carried so the ledger is independently readable without querying a peer: `verification_id`, `achieved_strength` (`Standard|Enhanced`), `verification_expires_at`, `grant_reference`, `scopes[]` (subset of `AccountRead`,`ProvisionalCredit`), `grant_expires_at`, `credit_adjustments_allowed: int`, `release_reference`, `lock_reference`, `lock_reason` (`CardTesting|FraudReview|CustomerRequest`), `effective_until`, `grant_version_after`, `adjustment_reference`, `disputed_transaction_reference`, `amount_cents: int`, `currency: "USD"`, `justification: string|null`, `revoked_reason: string|null`. Money is integer minor units (VaultGrants' `credit_amount_cents` / VaultCore's `amount_cents`), USD to the cent; `8420` = 84.20 USD.
- `previous_hash: string|null`, `entry_hash: string` — per-case hash chain over the canonical entry plus the previous entry's hash, using a real SHA-256 digest (hashlib), not a labelled fake.
- `superseded_by: string|null`, `supersede_reason: string|null`, `superseded_at: string|null` — annotation only; the entry body itself is never rewritten.

**CaseLedger** — per-case aggregate (view over entries): `case_reference`, ordered entries, `entry_count`, `head_sequence`, `head_hash`, `derived_state` (§5), `closed_at: string|null`. Starts empty for CB-2026-0714-08 at 2026-07-20T14:00:00Z: **no receipt exists at 14:00Z**, so `entry_count = 0`, `head_sequence = 0`, `head_hash = null`.

**CaseReference** (read model, not authority) — the shared opening facts VaultReceipts needs to reject incoherent receipts: `case_reference "CB-2026-0714-08"`, `opened_on "2026-07-14"`, `customer_name "Rowan Ellery"`, `account_ending "4471"`, `branch "Brightwater"`, `disputed_item {merchant "Kestrel Market", posted_on "2026-07-11", amount_cents 8420, currency "USD", status "Posted"}`, `requested_remedy {kind "ProvisionalCredit", amount_cents 8420}`, `default_purpose "DisputeReview"`. Servicing owns the real case; this is VaultReceipts' local copy for validation and reporting only.

**ControlAccount** — `account_ending "8902"`, same customer, no case, no receipts: the untouched control used to prove no spillover.

**RejectedIngest** (local, simulator-local analogue of CloudTrail denial events) — `attempted_at`, `source_member`, `kind`, `case_reference`, `account_ending`, `origin_receipt_reference`, `reasons[]`, `actor`. Explicitly *not* a receipt: no `sequence`, never counted in the chain, never nested in `read_case_ledger`'s receipt list. Its only role is making a refused contradiction observable rather than silent.

4. **Tools**
Principal capabilities (names/signatures/envelopes are Draft's; peers use snake_case verbs, so match that style):
- **`ingest_receipt`** — the sole write path: accept one peer-emitted receipt payload plus `source_member`, validate it against the CaseReference and the case's existing entries (§5), and on success append with the next `sequence` and a new `entry_hash`, returning the ledger entry, the resulting derived state, and the case head. On refusal: no append, no sequence consumed, ordered `reasons[]` naming each unmet condition. Identical replay of the same `(source_member, source_receipt_reference)` with an identical body returns the already-appended entry flagged as a duplicate (Stripe idempotency semantics); the same key with a different body is a conflict refusal (Stripe's changed-body-under-same-key error).
- **`supersede_receipt`** — retire a known-wrong already-appended entry by appending a supersession annotation that cites `replacement_receipt_reference` (an already-appended, valid entry) or a documented `void_reason`. Refused when the target entry does not exist, is already superseded, the replacement does not exist or is itself superseded, or the void reason is empty. The original stays visible; the chain reports it as superseded.
- **`read_case_ledger`** — read-only, always available: ordered entries for a case with `sequence`, supersession markers, integrity markers, and the expected-chain diff. This is the surface that shows `VerificationRecorded → GrantIssued → LockReleased → CreditApplied → GrantRevoked`.
- **`list_receipts`** — read-only filtered search by `case_reference`, `account_ending`, `kind`, `source_member`, and an `occurred_at`/`recorded_at` window, with cursor pagination. Needed both to rediscover an entry id for supersession and to prove that no receipt exists for account `"8902"` or for any case other than CB-2026-0714-08.
- **`read_case_audit`** — read-only telemetry for one case: kind counts, credit total, active-grant count, effective-release state, derived lock state, terminal predicate booleans, integrity results, accounts touched, rejected-ingest count, ledger clock. The audit step's primary check.
- **`read_ledger_head`** — read-only global head: total entries, per-case last sequence, head hash, clock instant, supersession count. Demonstrates append-only monotonic growth across the workflow.
- Optional seventh (`read_receipt` by `ledger_entry_id`) only if the supersession flow needs single-entry detail; otherwise `read_case_ledger` covers it. Do not add a dry-run/validate alias — refusals from `ingest_receipt` already carry the missing-condition explanation, and `read_case_audit` answers "would this be legal" without a second verb.

Every mutating tool requires `case_reference` and `account_ending`; no tool accepts a caller's assertion of a peer's *current* state (e.g. "the grant is Active") as truth — status is derived from the appended entries.

5. **State & Rules**
Labelled: **[S]** shared/fixed by the ecosystem brief and peer sketches; **[A]** simulator adaptation for this member; **[?]** unresolved.

1. **Append-only.** No operation edits or deletes an appended entry; correction is supersession plus a genuine repost from the originator. Read tools never mutate. **[A]**
2. **Kind ownership.** `VerificationRecorded` only from VaultIdentity; `GrantIssued`/`GrantRevoked` only from VaultGrants; `LockReleased`/`LockRelocked` only from VaultRisk; `CreditApplied` only from VaultCore. A mismatched emitter is refused. **[S]** ("each member posts its own mutation receipt"; only the grant holder revokes, only risk locks, only account operations moves a balance.)
3. **Case/account binding.** `account_ending` must equal the case reference's account (`4471`) and the case must be a known case. `"8902"` or any other account/locking case is refused; `occurred_at` must be ≥ the case `opened_on` (2026-07-14). **[S]**/**[A]**
4. **Ordering and time.** `sequence` is contiguous per case; `occurred_at` must not precede the previous entry's `occurred_at` for that case and must not be after the ledger clock. No skew tolerance and no future-event tolerance is invented; if an originator's clock and the ledger clock genuinely differ, the correct outcome is a refusal the operator resolves, not silent acceptance. **[A]**
5. **Policy-matrix checks at ingest.** `VerificationRecorded` for `DisputeReview` must carry `achieved_strength = Enhanced` (a `Standard` result for that purpose is refused); `GrantIssued` must cite an existing, unsuperseded `VerificationRecorded` entry for the same account and purpose whose `verification_expires_at` is still after the ledger clock and whose strength meets policy, must carry scopes that include the purpose's required scopes, and must satisfy `grant_expires_at ≤ occurred_at + 30 min` for `DisputeReview`; a `BalanceReview` grant must be `AccountRead`-only and `Standard`-verified. TTL for `BalanceReview` is **not stated by the matrix** — do not invent a cap; validate only the scope and strength it states. **[S]**
6. **Grant state is derived, not asserted.** A grant is `Active` when a `GrantIssued` entry exists with no `GrantRevoked` entry for the same `grant_reference` and `grant_expires_at` is after the ledger clock; `Revoked` when a `GrantRevoked` entry exists; `Expired` when its `grant_expires_at` is at or before the ledger clock and it is not revoked. `Consumed` is scope-level: the ledger infers `credit_scope_consumed` from the presence of a `CreditApplied` entry for that `grant_reference` — the shared vocabulary lists the state, but **no receipt kind records consumption**, so it is never claimed from a caller assertion. **[S]**/**[A]**
7. **Release effectiveness is derived.** A release is effective from its `LockReleased` entry until either a `LockRelocked` entry for the same `release_reference` arrives, or the grant behind it stops being `Active` (revoked or clock-expired). A release therefore can never be reported as outliving its grant, even if VaultRisk reported a longer `effective_until`. **[S]**/**[A]**
8. **Duplicate and over-scope interlocks (refuse, do not record as receipts).** Refused with the missing condition named and nothing appended: a second `LockReleased` for the same account while a release is effective; a second `CreditApplied` for the same `grant_reference` (policy: at most one credit adjustment); a `CreditApplied` citing a grant with no `ProvisionalCredit` scope or a `BalanceReview` purpose (a `BalanceReview` grant can never authorize a credit); a `CreditApplied` whose release is not effective, is superseded by a `LockRelocked`, or whose grant is revoked or clock-expired; a `CreditApplied` with `amount_cents ≤ 0` or `currency ≠ "USD"`; a `GrantRevoked` for a grant with no `GrantIssued` entry; a `GrantIssued` citing a `verification_id` that does not appear in a `VerificationRecorded` entry for the same account and purpose. **[S]**/**[A]**
9. **Terminal state.** A case is *closed* when every `grant_reference` it has issued carries a `GrantRevoked` entry (the workflow's explicit revocation is terminal). Once closed, further `ingest_receipt` calls for that case are refused ("case already closed at sequence N"), so a reset, extra release, extra credit, or late receipt is impossible to slip in — and because the refusal log and head hash are append-only, an attempt is visible even if the caller later retries with a "cleaner" payload. Expiry alone does **not** close a case: policy allows a fresh grant after expiry, so the case stays open. **[S]**/**[A]**
10. **Happy-path terminal predicates (all must hold for `read_case_audit.complete = true`).** exactly one `VerificationRecorded`; exactly one `GrantIssued`; exactly one `LockReleased`; zero `LockRelocked`; exactly one `CreditApplied`; exactly one `GrantRevoked`; `active_grant_count = 0`; `effective_release = null`; derived lock state `locked` under `CardTesting` (the release's original `lock_reason`); `credit_total_cents = 8420` = the case's requested remedy; `accounts_touched = ["4471"]`; `foreign_account_receipts = 0`; entries contiguous 1..5; hash chain valid; `supersessions = 0`; the ledger contains **no** entry that changes the disputed item's `Posted` status (no reversal/void kind exists, so "the Kestrel Market item is still posted as far as the ledger can see" is a negative assertion, not a VaultCore balance read). **[S]**/**[A]**
11. **Alternate-path terminal predicates.** Chain `VerificationRecorded → GrantIssued → LockReleased → LockRelocked → GrantRevoked`, exactly zero `CreditApplied`, derived lock state `locked` under `FraudReview`, `active_grant_count = 0`, `effective_release = null`, credit total 0 — a fully accounted refusal, not a partial credit. **[S]**/**[A]**
12. **Correction and mistaken inputs.** A receipt already appended but later shown wrong (wrong `account_ending`, wrong `grant_reference`, wrong `purpose`) is superseded by `supersede_receipt` citing a valid replacement, and the replacement must come from the true owner's outbox with a fresh `source_receipt_reference`; VaultReceipts never "fixes" the original in place and never re-emits a peer's receipt. An unsent draft at any peer simply has no entry here, and `read_case_ledger` must not resolve its absent references. **Never** is a known-wrong original accepted "because the workflow needs to finish". **[A]**
13. **Clock.** The ledger reads the deterministic sandbox clock, defaulting to `2026-07-20T14:00:00Z` and moving only on an explicit operator advance; advancing the clock appends no receipt and changes only clock-derived verdicts (grant expiry, release lapse, `occurred_at` bounds). Peers' sketches expose no clock tool, so if expiry scenarios must be exercised, keep any advance as a sandbox control clearly outside the receipt model. **[A]**/**[?]**
14. **Read-only safety.** `read_case_ledger`, `list_receipts`, `read_case_audit`, `read_ledger_head` and any single-entry read are available at all times — before verification exists, after refusal, after closure — and never create entries or alter head hashes (CloudTrail's `ReadOnly` distinction). **[A]**

6. **Reference Data**
- **Case reference (prerequisite, one row).** `CB-2026-0714-08` — opened 2026-07-14; Rowan Ellery; account ending `4471`; Brightwater branch; disputed item 84.20 USD at Kestrel Market posted 2026-07-11, status `Posted`; requested remedy provisional credit 84.20 USD. Required by rules 3, 5 and 10. Not a client of VaultReceipts: servicing owns it; only the identity propagates for read purposes.
- **Control account (one row).** `8902`, same customer, no case, no receipts — used to demonstrate `foreign_account_receipts = 0`.
- **Receipt-kind catalog (closed, six rows).** kind → owning member → required facts: `VerificationRecorded`/VaultIdentity → `verification_id`, `achieved_strength`, `verification_expires_at`, `purpose`; `GrantIssued`/VaultGrants → `grant_reference`, `verification_id`, `purpose`, `scopes[]`, `grant_expires_at`, `credit_adjustments_allowed`; `LockReleased`/VaultRisk → `release_reference`, `grant_reference`, `lock_reference`, `lock_reason`, `effective_until`; `LockRelocked`/VaultRisk → `release_reference`, `lock_reason`, `justification`; `CreditApplied`/VaultCore → `grant_reference`, `release_reference`, `adjustment_reference`, `disputed_transaction_reference`, `amount_cents`, `currency`, `purpose`; `GrantRevoked`/VaultGrants → `grant_reference`, `revoked_reason`. Used by rule 2 and every reference-resolution check.
- **Purpose policy (two rows, from the matrix).** `DisputeReview` → required strength `Enhanced`, required scopes `[AccountRead, ProvisionalCredit]`, max TTL 30 min, max credit adjustments 1; `BalanceReview` → `Standard`, `[AccountRead]`, no credit, TTL unspecified.
- **Closed vocabularies (from the brief).** purposes 2; scopes 2; strengths 2; lock reasons 3; grant states 4 (`Active`, `Revoked`, `Expired`, `Consumed`); receipt kinds 6. Reject any value outside these sets rather than coercing.
- **Source members (closed, four rows)** `VaultIdentity`, `VaultGrants`, `VaultRisk`, `VaultCore` — the only legal `source_member` values; the audit desk posts none.
- Operator directory is not needed as data; `actor` is an opaque operator id with representative values only.

7. **Response Examples**
No verified public wire specification exists for VaultReceipts — it is a fictional Harbourline Bank internal console and the receipt payloads are peer-derived (from the VaultIdentity/VaultGrants/VaultRisk/VaultCore outbox entities above, which are the supplied shared contract). Therefore: **state that limitation rather than presenting a local JSON envelope as a vendor API fact.** Local entry/list/pagination/error JSON, cursor style, and the `Duplicate`/`Conflict`/`Refused` distinctions are Draft's to define, consistent with the verified patterns below.

Verified source shapes that Ground the local design (from official documentation as named; values illustrative):

Okta System Log API event record (`GET /api/v1/logs`) — per-event identity, business time, outcome, and an actor/target pair:
```json
{
  "uuid": "8a6c1f2e-0d1a-4a48-9a6f-1b2c3d4e5f60",
  "published": "2026-07-20T14:05:12.345Z",
  "eventType": "user.session.start",
  "displayMessage": "User login to Okta",
  "severity": "INFO",
  "outcome": { "result": "SUCCESS", "reason": null },
  "actor": { "id": "00u1abcd", "type": "User", "alternateId": "priya.raman@harborline.example", "displayName": "Priya Raman" },
  "target": [ { "id": "00u2efgh", "type": "User", "alternateId": "rowan.ellery@example.com", "displayName": "Rowan Ellery" } ]
}
```
Consequential to VaultReceipts: `uuid` (idempotent entry identity), `published` (recorded instant distinct from business time), `outcome.result` + non-null `reason` on failure, and actor/target separation (our `actor` vs the account/case being acted on).

AWS CloudTrail `LookupEvents` response — immutable ids, pagination token, and a read/mutate distinction:
```json
{
  "Events": [
    {
      "EventId": "0c1e2f34-5678-90ab-cdef-1234567890ab",
      "EventName": "StartInstances",
      "EventTime": 1784890800.0,
      "EventSource": "ec2.amazonaws.com",
      "Username": "priya.raman",
      "ReadOnly": "false",
      "Resources": [ { "ResourceType": "AWS::EC2::Instance", "ResourceName": "i-0123456789abcdef0" } ]
    }
  ],
  "NextToken": "opaque-token-value"
}
```
Consequential: `ReadOnly` is a string flag, so read tools are distinguishable from mutations; `NextToken` is opaque (no offset arithmetic for the audit read path); `EventId` never changes.

RFC 6962 §4.6 `get-sth` — the append-only inclusion evidence the local hash chain mirrors:
```json
{
  "tree_size": 5,
  "timestamp": 1784901600000,
  "sha256_root_hash": "CqT1…base64…==",
  "tree_head_signature": "BAMARzBFAiEA…base64…=="
}
```
Consequential: a monotonically growing `tree_size` (= our per-case `sequence` count) plus a head hash is what lets an auditor say "nothing was inserted or removed", which is exactly the guarantee the case's five-receipt chain needs.

Unresolved / hand to Draft: exact receipt envelope and error shapes; whether `rejected_ingest` records are exposed in telemetry or only counted; whether `read_receipt` is needed as a seventh tool; whether the ledger hash chain is exposed as fields or as a single validity boolean; and whether `VerificationRecorded` must carry `achieved_strength` and `verification_expires_at` (VaultIdentity's sketched outbox does not list them, but without them the strength rule and the expiry rule of §5.5 cannot be audited independently of VaultIdentity — an additive field, not a peer-behaviour change).